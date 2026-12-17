"""증명서 발급 원본 및 인쇄용 수집허가 대장의 읽기 전용 조회.

허가별 차이와 입고전표 배분은 다른 수량이다. 단순 신청·예정량은
발급량이나 확정 허가량에 더하지 않는다. 내보낸 자료에는 이 프로그램을
실행하는 PC의 파일에서 읽은 행만 포함한다.
"""
import hashlib
import io
import json
import os
import re
import threading
import time
import zipfile
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from functools import lru_cache

from . import hangul

_CERT = '15.미이용 인증서'
_PERMIT = '13.미이용 수집신청서'
_DIRS = {_CERT, _PERMIT, '5.이맥스시스템,이맥스파워', '6.알디엠산업개발', '8.에스지씨에너지'}
_EXTS = {'.pdf', '.hwp', '.hwpx', '.jpg', '.png', '.xlsx'}
_ARCHIVES = Path(__file__).resolve().parents[1] / 'data' / 'archives'
_LOCK = threading.Lock()
_CACHE = {}
_MAX = 96 * 1024 ** 2
_PROVINCE = re.compile(r'^(?:전남광주(?:통합)?특별시|전남광주|전북특별자치도|강원특별자치도|경기도|전라[남북]도|충청[남북]도|경상[남북]도|강원도|강원|전[남북]|충[남북]|경[남북]|경기)')
# 2쪽을 직접 판독한 스캔본. PDF 자체와 신청자료의 소재지·증명량을
# 각각 해시로 확인한 경우에만 읽는다. 주소·수량 데이터는 배포물에 넣지 않는다.
_SCAN = {
    '885a18455d8fe3a74ee46bcffd25e39505ee09a4a16f1c7624696f035a8bda27':
        ('d82ada2959814ea328710e418954da757f049ebffe8c5f7194f34d9928bf7ca5', '제2026-177호', '2026-12-07', ''),
    '4b4fa27aebd0147fb1eee1583a889e6557b589b4f20e3525082c861b0aef888a':
        ('61f40c679200df2f782313f8e5ba3d199043b2e053f47583b737d2dd03838c29', '제2026-50호', '2026-12-03', '2차')
}


def _text(value):
    if isinstance(value, datetime):
        return value.date().isoformat()
    return str(value if value is not None else '').strip()


def _compact(value):
    return re.sub(r'[\s<>]+', '', _text(value))


def _g(value):
    try:
        n = Decimal(_text(value).replace(',', '')) * 1000000
        if n.is_finite() and 0 <= n <= 10**15 and abs(n - n.to_integral_value()) < Decimal('0.001'):
            return int(n.to_integral_value())
    except (ValueError, InvalidOperation, OverflowError):
        pass
    return None


def _id(kind, *values):
    return kind + hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()[:24]


def _site(value):
    v = _PROVINCE.sub('', _compact(value)).replace('광역시', '')
    v = re.sub(r'^(?:울산|광주)(?=[가-힣]{1,4}(?:군|구))', '', v)
    v = re.sub(r'번지_?\d+소반|번지|[（(]\d+차분?[）)]', '', v)
    v = re.sub(r'(?<=\d)개동', '동', v)
    v = re.sub(r'(?<=구)전체$', '일원', v)
    v = re.sub(r'\(?(\d+사업구)\)?(?:-[가-힣]+)?$',r'\1', v.replace('일원방제','일원'))
    return re.sub(r'[·ㆍ，、]', ',', v).rstrip('.')


def _city(site):
    m = re.match(r'([가-힣]{1,5}?[시군구])', _site(site))
    return m.group(1) if m else ''


def _site_key(value):
    v = _site(value)
    m = re.match(r'(.+?(?:리|동|가)산?\d+(?:-\d+)?)', v)
    return m[1] if m else v


def _cert_key(authority, no, site, qty):
    m = re.search(r'(20\d{2})-0*(\d+)', _compact(no))
    return (_compact(authority).removesuffix('청'), (m[1] + '-' + m[2]) if m else _compact(no), _site_key(site), qty)


def _location(raw):
    raw = _text(raw).replace('\\', '/')
    parts = re.split(r'\s+::\s+(?:ZIP\s*>\s*)?|(?<=\.zip)#|\s+>\s+', raw, flags=re.I)
    return parts[0].strip(), tuple(m.strip() for m in parts[1:] if m.strip())


def _safe(desk, relative):
    rel = Path(relative)
    if rel.is_absolute() or rel.drive or '..' in rel.parts or len(rel.parts) < 2 or rel.parts[0] not in _DIRS:
        return None
    if rel.suffix.lower() not in (_EXTS | {'.zip'}) or any(':' in part for part in rel.parts):
        return None
    if re.search(r'샘플|연습용|시연용|업무 참고자료|민원으로 취소', str(rel)):
        return None
    try:
        target = desk / rel
        if not target.is_file() or target.resolve() != target.absolute() or not target.resolve().is_relative_to(desk):
            return None
        return target
    except (OSError, ValueError, RuntimeError):
        return None


def _zname(info):
    name = info.filename
    if not (info.flag_bits & 2048):
        try:
            name = name.encode('cp437').decode('cp949')
        except UnicodeError:
            pass
    return name.replace('\\', '/')


def _zdata(z, info):
    if info.is_dir() or info.file_size > _MAX or info.flag_bits & 1:
        raise ValueError('압축 문서 크기 또는 보호 상태 확인')
    return z.read(info)


class _Bytes(io.BytesIO):
    def read_bytes(self):
        return self.getvalue()


def _read_source(path, members):
    if len(members) > 3 or (path.suffix.lower() == '.zip' and not members):
        raise ValueError('원본 문서 경로 확인')
    current = path
    name = path.name
    for member in members:
        name = member.replace('\\', '/')
        with zipfile.ZipFile(current) as z:
            matches = [x for x in z.infolist() if _zname(x) == name]
            if not matches:
                matches = [x for x in z.infolist() if _compact(_zname(x)) == _compact(name)]
            if len(matches) != 1:
                raise ValueError('압축 안 원본이 분명하지 않습니다.')
            name = _zname(matches[0])
            current = _Bytes(_zdata(z, matches[0]))
    if Path(name).suffix.lower() not in _EXTS or (not members and path.stat().st_size > _MAX):
        raise ValueError('지원되지 않는 원본 파일')
    return re.sub(r'[\r\n\x00-\x1f"]', '_', Path(name).name), current.read_bytes()


def _issued(authority, raw, site, issued, qty, owner, where, location, note='', external=False,
            cycle='', cap=None):
    key = _cert_key(authority, raw, site, qty)
    return dict(id=_id('c', *key), certNo=raw if raw.startswith(authority) else authority+' '+raw,
                rawNo=raw, authority=authority, issueDate=issued, site=site, company='', collector='',
                applicant=owner, qtyG=qty, permitNo='', permitG=None, issuedG=None, remainingG=None,
                round=cycle, source=where, location=location, note=note, matched=False, external=external,
                downloadable=False, periodStart='', periodEnd='', _cap=cap)


def _permit(no, site, owner, issued, qty, where, location, note=''):
    return dict(id=_id('p', no, _site(site), owner, issued, qty), permitNo=no, site=site, collector=owner,
                permitDate=issued, permitG=qty, issuedG=None, remainingG=None, certIds=[],
                source=where, location=location, note=note, downloadable=False)


def _apps(archives):
    try:
        items = json.loads((archives/'cert.json').read_text('utf-8-sig'))
        return {x['path'].replace('\\', '/'): x.get('details', {}) for x in items if x.get('status') != '중복 제외'}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def _sheet(wb, name, labels, required):
    if name not in wb.sheetnames:
        raise ValueError('시트 없음 · '+name)
    sheet = wb[name]
    if sheet.max_row and sheet.max_row > 100000:
        raise ValueError('행 수 확인 · '+name)
    rows = sheet.iter_rows(min_row=4, max_col=required, values_only=True)
    head = next(rows, ())
    if not all(_compact(head[k]) == _compact(v) for k,v in labels.items()):
        raise ValueError('열 확인 · '+name)
    return enumerate(rows, start=5)


def _workbook(path, details):
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    permits, certs, apps = [], [], []
    try:
        cutoff = date.fromtimestamp(path.stat().st_mtime).isoformat()
        if '현황 요약' in wb.sheetnames:
            m = re.search(r'(20\d\d)년(\d+)월(\d+)일기준', _compact(wb['현황 요약']['A2'].value))
            if m:
                cutoff = date(*map(int,m.groups())).isoformat()
        for i, x in _sheet(wb, '발급 확인', {0:'발급기관',1:'발급번호',4:'증명 원료 (톤)',10:'대표 근거 파일'},11):
            qty = _g(x[4])
            if not (x[0] and x[1] and x[2] and qty):
                continue
            note = _text(x[8])
            if note in ('발급대상','공급처','직인본 이미지 대조'):
                note = ''
            external = any(key in note for key in ('직접 발급분 또는 배정량으로 볼 수 없음', '타사 배정', '당사 배정 아님'))
            certs.append(_issued(_text(x[0]), _text(x[1]), _text(x[2]), _text(x[3]), qty, _text(x[5]),
                        _text(x[10]), f'발급 확인!{i}행 · {_text(x[9])}', note, external))
        for i, x in _sheet(wb, '수집허가', {1:'임산물 소재지',4:'허가량 (톤)',8:'공문·허가증 원본'},9):
            if x[1] and x[8]:
                permits.append(_permit(_text(x[3]), _text(x[1]), _text(x[0]), _text(x[2]),
                         _g(x[4]) if x[5] == '포함' else None, _text(x[8]), f'수집허가!{i}행 · {_text(x[7])}', _text(x[6])))
        for i, x in _sheet(wb, '증명 발급신청', {0:'자료 보관 업체',5:'신청서 수집량 (톤)',11:'신청서 원본'},12):
            if x[6] != '포함' or not x[1] or not _g(x[5]):
                continue
            src = _text(x[11]).replace('\\','/')
            info = details.get(src) or {}
            batch = _text(info.get('차수'))
            if not re.fullmatch(r'\d+차', batch):
                m = re.findall(r'(?<!\d)([1-9]\d*차)(?!량)', src)
                batch = m[-1] if m else ''
            apps.append(dict(company=_text(x[0]),site=_text(x[1]),periodStart=_text(x[3]),periodEnd=_text(x[4]),
                             qtyG=_g(x[5]),certNo=_text(x[7]),permitNo=_text(x[8]),source=src,round=batch,
                             approved=_text(info.get('수집 승인일')),planG=_g(info.get('예정량 (t)'))))
    finally:
        wb.close()
    return cutoff, certs, permits, apps


def _day(s):
    m = re.search(r'(20\d\d)(?:년|\.)(\d{1,2})(?:월|\.)(\d{1,2})', s)
    if m:
        return date(*map(int,m.groups())).isoformat()
    return ''


def _new_cert(text, raw, location, filename):
    """발급 서식 11항의 원료량만 읽는다. 목재펠릿·칩 인정량은 읽지 않는다."""
    s = _compact(text)
    no = re.search(r'(제?20\d\d-\d+호)미이용산림바이오매스증(?:명서)?1[.]벌채', s)
    place = re.search(r'3\.임산물소재지[:：]?(.{2,190}?)4[.]벌채', s)
    amt = re.search(r'11\.증명수량[:：]?([\d,.]+)톤', s)
    body = s.partition('증명합니다.')[2] or s.partition('증명합니다')[2]
    agency = re.search(r'([가-힣]{1,18}(?:시|군|구|국유림관리소|산림청))[장수]', body)
    issued = _day(body[:120])
    if not (no and place and amt and agency and issued and _g(amt[1])):
        return None
    m = re.search(r'8\.발급대상자?[:：]?(.+?)9\.증명서', s)
    owner = '포레스트' if (m and '포레스트' in m[1]) else ''
    if not owner and '포레스트' not in s:
        return None
    scale = re.search(r'10\.수집허가량[:：]?([\d,.]+)톤', s)
    cap = _g(scale[1]) if scale else None
    period = re.search(r'6\.수집기간(.{0,100}?)7\.수종',s)
    cycle = re.search(r'(?<!\d)(\d+차)(?:분)?', (period[1] if period else '')+' '+filename)
    return _issued(agency[1].removeprefix('일'), no[1], place[1], issued, _g(amt[1]), owner, raw, location+' · 11항',
                   '' if owner else '공급처 포레스트 · 발급대상 별도 확인',
                   cycle=cycle[1] if cycle else '', cap=cap)


def _scan_cert(digest, apps, raw):
    expected, no, issued, cycle = _SCAN[digest]
    hits = [x for x in apps if hashlib.sha256((x['site']+'|'+str(x['qtyG'])).encode()).hexdigest()==expected]
    if len(hits)==1:
        x = hits[0]
        return _issued(_city(x['site']),no,x['site'],issued,x['qtyG'],'포레스트',raw,
                        'PDF 2쪽 · 11항', '스캔 원본 및 신청량 일치',cycle=cycle)
    return None


def _permit_table(text, raw, location):
    # 허가번호는 순서를 추정하지 않는다. 해당 시행 문서의 번호를 표시한다.
    if '【허가내역】' not in _compact(text) or '수집량(톤)' not in _compact(text):
        return []
    unit = re.search(r'([가-힣]{2,5}[시군])수신', _compact(text))
    ref = re.search(r'시행([가-힣]+-\d+)\((20\d{2}\.\d{1,2}\.\d{1,2})',_compact(text))
    if not (ref and unit):
        return []
    city = unit[1]
    pattern = (r'(?m)^([가-힣]{1,4})\s+([가-힣]{1,4})\s+([산\d,·-]+)\s+[\d,.]+\s+[\d,.]+\s+'
               r'([\d,.]+)\s+[가-힣]{2,5}\s+[가-힣]{2,5}\(([^)]+)\)')
    out = []
    for m in re.finditer(pattern, text):
        region = m[1]+('읍' if city[:-1]==m[1] else '면')
        site = f'{city} {region} {m[2]}리 {m[3]}'
        if _g(m[4]):
            out.append(_permit(ref[1],site,m[5],_day(ref[2]),_g(m[4]),raw,location+' · 허가 내역'))
    return out


def _permit_forms(text, raw, location):
    out = []
    for segment in re.split(r'미이용산림바이오매스수집(?:\[√\])?허가증',_compact(text))[1:]:
        owner = re.search(r'성명\(업체명\)[가-힣]{2,5}\(([^)]+)\)전화번호', segment)
        addr = re.search(r'임산물소재지(.+?)벌채면적',segment)
        dates = re.search(r'허가합니다[.](20\d{2}년\d+월\d+일)',segment)
        detail = re.search(r'허가수량(.{3,400}?)수집기간',segment)
        if not (owner and addr and dates and detail):
            continue
        tons = re.findall(r'(\d[\d,.]*)톤',detail[1])
        if len(tons)==1 and _g(tons[0]):
            out.append(_permit('',addr[1],owner[1],_day(dates[1]),_g(tons[0]),raw,location+' · 허가수량'))
    return out


def _changed(desk, cutoff):
    # 내용 전부를 읽지 않고 날짜와 유형을 먼저 확인한다.
    for folder in (_CERT, _PERMIT):
        base = desk / folder
        for parent, dirs, names in os.walk(base, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not re.search(r'참고자료|샘플|양식|연습용|시연용|^~',d))
            for name in sorted(names):
                suffix = Path(name).suffix.lower()
                if suffix not in {'.zip','.hwpx','.hwp','.pdf'} or re.search('샘플|시연용|연습용|취소|신고서|신청|허가신고|수집신고',name):
                    continue
                if suffix != '.zip' and not re.search('증명|허가|승인', name):
                    continue
                path = Path(parent)/name
                try:
                    stat = path.stat()
                    if not (date.fromtimestamp(stat.st_mtime).isoformat() >= cutoff or '효력 없음' in name):
                        continue
                    if stat.st_size > _MAX or getattr(stat,'st_file_attributes',0) & 0x1000:
                        continue
                    if _safe(desk,str(path.relative_to(desk))):
                        yield path
                except OSError:
                    continue


def _documents(path):
    if path.suffix.lower()!='.zip':
        yield path.name, path.read_bytes(), ''
        return
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        if len(infos)>1000:
            raise ValueError('압축파일 항목이 많습니다.')
        total = 0
        for info in infos:
            name = _zname(info)
            if info.is_dir() or Path(name).suffix.lower() not in {'.pdf','.hwp','.hwpx'} or re.search('신청|신고서|예시|샘플', name):
                continue
            total += info.file_size
            if total>_MAX:
                raise ValueError('압축파일 크기 확인')
            yield name, _zdata(z,info),' :: ZIP > '+name


def _read_pages(name, blob):
    if name.lower().endswith('.pdf'):
        from pypdf import PdfReader
        doc = PdfReader(_Bytes(blob),strict=False)
        if len(doc.pages)>60:
            raise ValueError('쪽수 확인')
        return [p.extract_text() or '' for p in doc.pages]
    return list(hangul.sections(_Bytes(blob)))


def _supplement(desk, cutoff, certs, permits, apps, issues):
    by_id = {x['id']:x for x in certs}
    grants = {x['id']:x for x in permits}
    original = len(by_id)
    fingerprints, pending, invalid = set(), set(), []
    added = 0
    for path in _changed(desk,cutoff):
        f = path.relative_to(desk).as_posix()
        try:
            local_grants = []
            for name,blob,suffix in _documents(path):
                digest = hashlib.sha256(blob).hexdigest()
                if digest in fingerprints:
                    continue
                fingerprints.add(digest)
                raw = f + suffix
                try:
                    parsed = []
                    if digest in _SCAN:
                        scanned = _scan_cert(digest,apps,raw)
                        if scanned:
                            parsed.append(scanned)
                        else:
                            pending.add(raw)
                    else:
                        pages = _read_pages(name,blob)
                        is_pdf = name.lower().endswith('.pdf')
                        if is_pdf and any('【허가내역】' in _compact(p) for p in pages):
                            local_grants.extend(_permit_table('\n'.join(pages),raw,'PDF'))
                        for i,text in enumerate(pages,1):
                            location = f'PDF {i}쪽' if is_pdf else f'한글 {i}구역'
                            s = _compact(text)
                            if '효력없음고지' in s:
                                no = re.search(r'발급번호[:：]?제?(20\d\d-\d+)호',s)
                                org = re.search(r'([가-힣]{2,5}[군시])수신',s)
                                if no and org and '효력이없음' in s:
                                    invalid.append((org[1],no[1],s,path.parent))
                                continue
                            if not is_pdf and ('수집허가증' in s or '수집[√]허가증' in s):
                                local_grants.extend(_permit_forms(text, raw, location))
                            if '증명수량' not in s:
                                continue
                            rec = _new_cert(text,raw,location,name)
                            if rec:
                                parsed.append(rec)
                            elif '증명합니다' in s:
                                pending.add(raw)
                        if not parsed and not any(_compact(p) for p in pages) and '증명' in name:
                            pending.add(raw)
                    for rec in parsed:
                        if rec['id'] in by_id:
                            continue
                        key = _cert_key(rec['authority'],rec['rawNo'],rec['site'],rec['qtyG'])
                        # 동명이 발급번호는 현장과 원료량이 분명히 다른 때에만 별도 건으로 본다.
                        similar = [_cert_key(r['authority'],r['rawNo'],r['site'],r['qtyG']) for r in by_id.values()
                                   if _compact(r['authority']).removesuffix('청') == key[0]]
                        if any(k[:2]==key[:2] and (k[2]==key[2] or k[3]==key[3]) for k in similar):
                            pending.add(raw)
                            continue
                        by_id[rec['id']] = rec
                        added += 1
                except Exception:
                    pending.add(raw)
            for record in local_grants:
                if not any((_site(p['site']),p['collector'],p['permitG'])==
                           (_site(record['site']),record['collector'],record['permitG']) for p in grants.values()):
                    grants[record['id']] = record
        except Exception:
            pending.add(f)
    for org,no,text,parent in invalid:
        revoked = [x for x in by_id.values() if x['authority']==org and _compact(x['rawNo']).strip('제호')==no
                   and _site_key(x['site']) in text]
        for old in revoked:
            by_id.pop(old['id'])
            found = False
            for sibling in parent.iterdir():
                if not sibling.is_file() or sibling.suffix.lower() not in {'.hwpx','.hwp'} or '증명서' not in sibling.name:
                    continue
                raw = sibling.relative_to(desk).as_posix()
                if not _safe(desk,raw) or sibling.stat().st_size>_MAX:
                    continue
                try:
                    for i,p in enumerate(_read_pages(sibling.name,sibling.read_bytes()),1):
                        rec = _new_cert(p,raw,f'한글 {i}구역',sibling.name)
                        if (rec and rec['authority']!=org and rec['qtyG']==old['qtyG'] and
                                _site_key(rec['site'])==_site_key(old['site']) and '국유림관리소' in rec['authority']):
                            rec['note']=f"{old['certNo']} 효력 없음 고지 · 관할 국유림관리소 원본 적용"
                            by_id[rec['id']] = rec
                            issues.append(f"{old['certNo']} 제외 · {rec['certNo']} 대체")
                            found=True
                except Exception:
                    continue
            if not found:
                issues.append(old['certNo']+' 효력 없음 고지에 따라 제외')
    if pending:
        issues.append(f'추가 원문 {len(pending)}개는 수량·문서 구분 확인 전까지 합계에서 제외')
    return list(by_id.values()), list(grants.values()), original, added, sorted(pending)


def _append(rec, note):
    if note and note not in rec['note']:
        rec['note']=' · '.join([x for x in (rec['note'],note) if x])


def _available(desk, row):
    outer, members = _location(row['source'])
    row['source'] = row['source'].replace('\\','/')
    path = _safe(desk,outer)
    row['downloadable'] = path is not None and (not members or Path(members[-1]).suffix.lower() in _EXTS)
    if not row['downloadable']:
        _append(row,'원본 위치 확인')


def _with_city(x):
    site = _site(x['site'])
    city = x['authority'].removesuffix('청')
    if city.endswith(('시','군','구')) and not site.startswith(city) and not _city(site):
        return _site(city+site)
    return site


@lru_cache(maxsize=800)
def _explicit_cap(path, stamp, members, num, qty, index):
    """Look up item 10 only if item 11 and the original issue number agree."""
    if stamp[1] > _MAX or (not members and stamp[1] > 4*1024*1024):
        return None
    try:
        name, data = _read_source(path,members)
        if len(data)>4*1024*1024:
            return None
        if name.lower().endswith('.pdf'):
            from pypdf import PdfReader
            pdf=PdfReader(_Bytes(data),strict=False)
            pages=[pdf.pages[index].extract_text() or '']
        elif name.lower().endswith(('.hwp','.hwpx')):
            pages=list(hangul.sections(_Bytes(data)))
        else:
            return None
        caps=set()
        for pg in pages:
            for blk in re.split(r'(?=제20\d\d-\d+호미이용산림바이오매스)',_compact(pg)):
                if '수집허가량' not in blk:
                    continue
                cap=re.search(r'10\.수집허가량[:：]?(\d[\d,.]*)톤',blk)
                no=re.search(r'(제?20\d\d-\d+호)미이용산림바이오매스',blk)
                amt=re.search(r'11\.증명수량[:：]?(\d[\d,.]*)톤',blk)
                if (cap and no and amt and _g(amt[1])==qty and
                        _cert_key('',no[1],'',0)==_cert_key('',num,'',0) and _g(cap[1])):
                    caps.add(_g(cap[1]))
        if len(caps)==1:
            return next(iter(caps))
    except Exception:
        pass
    return None


def _cap_for(desk,x):
    if x['_cap'] or not x['downloadable']:
        return x['_cap']
    outer,members=_location(x['source'])
    path=_safe(desk,outer)
    if not path:
        return None
    try:
        stat=path.stat()
        if getattr(stat,'st_file_attributes',0) & (0x1000|0x40000|0x400000):
            return None
        m = re.search(r'· (\d+)',x['location'])
        page=max(0,int(m[1])-1) if m else 0
        return _explicit_cap(path,(stat.st_mtime_ns,stat.st_size),members,x['rawNo'],x['qtyG'],page)
    except (OSError,ValueError):
        return None


def _ref_match(ref, no):
    return bool(ref and ref in _compact(no).split('/'))


def _link(desk, certs, permits, apps):
    by_app, by_qty = defaultdict(list), defaultdict(list)
    by_site, by_id = defaultdict(list), defaultdict(list)
    issued = defaultdict(list)
    for app in apps:
        by_app[(app['certNo'],app['qtyG'])].append(app)
        by_qty[app['qtyG']].append(app)
    for p in permits:
        _available(desk,p)
        by_site[_site_key(p['site'])].append(p)
        if p['permitNo']:
            for key in _compact(p['permitNo']).split('/'):
                if key:
                    by_id[key].append(p)
    resolved=[]
    direct=set(by_site)
    for x in certs:
        _available(desk,x)
        if x['external']:
            x.pop('_cap',None)
            continue
        candidates=by_app.get((x['authority']+' '+x['rawNo'],x['qtyG']), [])
        if not candidates:
            candidates=[app for app in by_qty[x['qtyG']] if _site_key(app['site'])==_site_key(_with_city(x))
                        and ('미확인' in app['certNo'] or '효력 없음' in x['note'])]
        app=candidates[0] if len(candidates)==1 else None
        site = _with_city(x)
        plan = None
        if app:
            x.update({k:app[k] for k in ('company','periodStart','periodEnd','permitNo')})
            if x['round'] and app['round'] and x['round']!=app['round']:
                _append(x,'신청자료 '+app['round']+' · 증명서 '+x['round'])
            x['round']=x['round'] or app['round']
            plan=app['planG']
            if (_site(site)==_site(app['site'])+'1필지'):
                site=_site(app['site'])
                x['site']=app['site']
            if _site_key(site)==_site_key(app['site']):
                if _site(site)==_site(app['site']):
                    x['site']=app['site']
            else:
                _append(x,'신청서와 필지 표기 확인')
                # 보조 신청서의 지번이 달라도 발급 원본과 허가가 같으면 두 원본 기준으로 연결한다.
                plan=None
        k=_site_key(site)
        cap=_cap_for(desk,x)
        x.pop('_cap',None)
        ref=_compact(x['permitNo'])
        alt = []
        if cap and k not in direct and not by_site.get(k):
            # 주소 끝이 '일원'인 복수 리 허가증은 명시한 리와 허가량이 모두 같아야 한다.
            location=re.match(r'^(.+?[시군구].+?[면읍])([가-힣]+리)산?\d+',site)
            if location:
                alt=[p for p in permits if p['permitG']==cap and _site(p['site']).startswith(location[1])
                     and location[2] in _site(p['site']) and _site(p['site']).endswith('일원')]
            if len(alt)==1:
                by_site[k].append(alt[0])
            elif location:
                conflict=[p for p in permits if p['permitG']==cap and
                          _site(p['site']).startswith(location[1]+location[2])]
                if conflict:
                    _append(x,'같은 수량의 허가증과 지번 차이')
                    for p in conflict:
                        _append(p,'같은 수량의 증명서 허가란과 지번 차이')
                    continue
        if cap and k not in direct and not by_site.get(k):
            # 같은 폴더에 같은 시군·허가량의 다른 지번이 있으면 증명서에서 별도
            # 허가를 만들어 중복 합산하거나 임의로 잔량을 차감하지 않는다.
            parent = Path(_location(x['source'])[0]).parent
            ambiguous=[p for p in permits if p['permitG']==cap and
                _city(p['site'])==_city(k) and _city(k) and
                _site_key(p['site'])!=k and Path(_location(p['source'])[0]).parent==parent and
                '증명서 수집허가량' not in p['note']]
            if ambiguous:
                _append(x,'같은 수량의 허가와 지번 차이 · 잔량 연결 보류')
                for p in ambiguous:
                    _append(p,'증명서와 지번 차이 · 잔량 연결 보류')
                continue
            loc=x['location'].replace('11항','10항')
            p=_permit(x['permitNo'], x['site'], '', app['approved'] if app else '',cap,x['source'],
                      loc if '10항' in loc else loc+' · 10항','증명서 수집허가량')
            p['downloadable']=x['downloadable']
            permits.append(p)
            if ref:
                by_id[ref].append(p)
            by_site[k].append(p)
        resolved.append((x,site,k,cap,ref,plan))
    for x,site,k,cap,ref,plan in resolved:
        candidates=[p for p in by_id.get(ref,[]) if _site_key(p['site'])==k or
                    (_city(k) and _city(p['site'])==_city(k) and k[len(_city(k)):] in _site(p['site'])
                     and re.search(r'[리동]산?\d',k) and '개소 합계' in p['note'])]
        if not candidates:
            candidates=[p for p in by_site.get(k,[]) if not (ref and p['permitNo'] and not _ref_match(ref,p['permitNo']))
                        and (_site(p['site'])==site or
                            (cap and p['permitG']==cap) or
                            (p['permitG'] and p['permitG']==plan and x['company']==p['collector']))]
        if not candidates and ref and by_site.get(k):
            _append(x,'허가번호·필지 확인')
            for p in by_site[k]:
                if _site(p['site'])==site:
                    _append(p,'허가번호 확인 필요')
        if len(candidates)!=1:
            if candidates:
                _append(x,'동일 소재지 허가가 여러 건')
            continue
        p=candidates[0]
        if cap and p['permitG'] and cap!=p['permitG']:
            _append(x,'증명서와 수집허가 수량 차이')
            _append(p,'증명서와 수집허가 수량 차이')
            continue
        if len(x['issueDate'])==len(p['permitDate'])==10 and x['issueDate']<p['permitDate']:
            if not _ref_match(ref,p['permitNo']):
                continue
            _append(x,'허가·변경일 이전 발급')
        p['certIds'].append(x['id'])
        x.update(matched=True, collector=p['collector'], permitNo=p['permitNo'] or x['permitNo'],
                 permitG=p['permitG'],permitId=p['id'])
        issued[p['id']].append(x)
    for p in permits:
        members=issued[p['id']]
        if not members:
            continue
        cycle_nums=[int(v) for x in members for v in re.findall(r'(\d+)차',x['round'])]
        if cycle_nums and max(cycle_nums)>len(members):
            _append(p,'선행 차수 확인 필요')
        p['issuedG']=sum(x['qtyG'] for x in members)
        if p['permitG'] is not None and not re.search('증명서와 수집허가 수량 차이|허가번호 확인 필요|선행 차수 확인 필요|잔량 연결 보류',p['note']):
            p['remainingG']=p['permitG']-p['issuedG']
        if p['remainingG'] is not None and p['remainingG']<0:
            _append(p,'확인 발급량이 허가량 초과')
        for x in members:
            x.update(issuedG=p['issuedG'],remainingG=p['remainingG'])
            if p['remainingG'] is not None and p['remainingG']<0:
                _append(x,'확인 발급량이 허가량 초과')


def _fallback(desk, details):
    certs={}
    for rel,info in details.items():
        raw=_text(info.get('발급 근거'))
        qty=_g(info.get('발급 근거 수량 (t)'))
        site=_text(info.get('신청서 기재 소재지'))
        num=_text(info.get('발급번호'))
        agency=_city(site)
        where=raw.split('  ',1)[0].replace(' → ',' :: ZIP > ',1).replace(' → ',' > ')
        if not (agency and num and qty and _safe(desk,_location(where)[0])):
            continue
        r=_issued(agency,num,site,_text(info.get('발급일')),qty,'',where,'증명 보관 이력',
                  '상세내역 없음 · 원본 발급기관 확인')
        if len(Path(rel).parts)>1:
            r['company']=Path(rel).parts[1]
        certs[r['id']]=r
    return list(certs.values())


# 2026-12-13 원문 판독. 기준 공문 JPG는 ㎥만 있고 같은 변경허가증에는 톤이 명시된다.
# 변경허가를 다른 행으로 추가하지 않는다. 두 원문이 그대로 있고 소재지·공문·일자가
# 모두 맞는 단일 행에만 별도 수량 근거를 붙인다. 수종계수로 재계산하지 않는다.
_AMENDMENT = ('64863913ebac4492a97766b1bc85534765b185f2e185d0b0c2c854ac359bf476',
              'e3e8cd3134e81f500562aab79ed85407701fa2c7e9693c6eb0ba11f56fae8751')


def _amendment_support(desk, permits, issues):
    active = [p for p in permits if _site_key(p['site'])=='구례군구례읍신월리산29']
    if len(active)!=1:
        return
    row=active[0]
    if row['permitG'] is not None or _site(row['site'])!='구례군구례읍신월리산29외23필지':
        return
    if row['permitNo']!='산림과-8205' or row['permitDate']!='2026-06-05':
        return
    rel,members=_location(row['source'])
    base=Path(rel)
    aux=base.with_name(base.name.replace('수집변경신청허가증 공문_', '수집변경허가증_'))
    if members or base==aux:
        return
    def digest(path):
        f=_safe(desk,path)
        return hashlib.sha256(f.read_bytes()).hexdigest() if f and f.stat().st_size<=_MAX else None
    try:
        if (digest(base),digest(aux))!=_AMENDMENT:
            issues.append('구례군 신월리 산29 변경 공문·허가증 원문 재확인')
            return
    except OSError:
        issues.append('구례군 신월리 산29 변경 공문·허가증 연결 확인')
        return
    row.update(permitG=2388700000,registryPermitG=None,registrySource=row['source'],
        registryNote=row['note'],registryLocation=row['location'],source=aux.as_posix(),
        location='변경허가증 1쪽 허가수량 · '+row['location'],
        note='변경허가증 2,388.70톤 · 2,745.65㎥ · 96,700㎡ · 2026.03.11~06.08 · 변경 공문 산림과-8205')


def _mark_approval_scope(desk, permits, issues):
    """공문·허가증 원장과 증명서 허가란을 구분한다. 같은 소재지의 소반은 보존한다."""
    refs, groups = {}, defaultdict(list)
    for row in permits:
        if '증명서 수집허가량' in row.get('note',''):
            row['approvalScope'] = 'certificate'
            continue
        key = row.get('source','')
        if key not in refs:
            try:
                rel, members = _location(key)
                path = _safe(desk,rel)
                refs[key] = bool(path and _read_source(path,members)[1])
            except (ValueError,OSError,RuntimeError,KeyError,zipfile.BadZipFile):
                refs[key] = False
        if not refs[key]:
            row.update(approvalScope='unavailable',downloadable=False)
            _append(row,'허가 원문 확인 필요')
            continue
        row['approvalScope']='direct'
        # _site_key()는 대표 지번까지만 보존하므로 소반이 다른 허가를 합치게 된다.
        # 전체 소재지·수집자가 같은 별개 행은 연장·변경 허가인지 확인될 때까지 중복 합산하지 않는다.
        groups[_site(row['site']), _compact(row['collector'])].append(row)
    for group in groups.values():
        if len(group)<2:
            continue
        for row in group:
            row['approvalScope']='conflict'
            _append(row,'동일 소재지·수집자 복수 허가 · 변경 여부 확인')
    unavailable = sum(r['approvalScope']=='unavailable' for r in permits)
    conflicts = sum(r['approvalScope']=='conflict' for r in permits)
    if unavailable:
        issues.append(f'허가 원문 연결이 끊긴 {unavailable}행은 허가량 집계 보류')
    if conflicts:
        issues.append(f'같은 소재지·수집자의 허가 {conflicts}행은 변경·중복 확인 전 집계 보류')


def approval_rows(permits,year='2026+'):
    """수집 허가원장. 단위 미확정 허가도 보이되 permitG가 None이면 수량 합계에 넣지 않는다."""
    def accept(p):
        if p.get('approvalScope')!='direct':
            return False
        if year is None:
            return True
        y=_text(p.get('permitDate'))[:4]
        if year=='unknown':
            return not re.fullmatch(r'(?:19|20)\d{2}',y)
        if not re.fullmatch(r'(?:19|20)\d{2}',y):
            return False
        return y>='2026' if year=='2026+' else y==str(year)
    return [p for p in permits if accept(p)]


def _load(desk, archives, books):
    issues = []
    certs, permits, apps = [], [], []
    cutoff = ''
    details=_apps(archives)
    refs=[]
    for book in books:
        try:
            dt, cc, pp, aa = _workbook(book,details)
            cutoff = max(cutoff,dt)
            refs.append(book.name)
            certs.extend(cc)
            permits.extend(pp)
            apps.extend(aa)
        except Exception:
            issues.append(book.name+' · 파일 또는 열 확인')
    if not cutoff:
        certs=_fallback(desk,details)
        issues.append('상세내역 원장 미연결 · 보관 이력에 발급 근거가 있는 항목만 표시')
        cutoff=date.today().replace(month=1,day=1).isoformat()
    if not (desk/_CERT).is_dir():
        issues.append('15.미이용 인증서 폴더 확인')
    if not (desk/_PERMIT).is_dir():
        issues.append('13.미이용 수집신청서 폴더 확인')
    all_rows, grants, base, add, pending = _supplement(desk,cutoff,certs,permits,apps,issues)
    _amendment_support(desk,grants,issues)
    _link(desk,all_rows,grants,apps)
    _mark_approval_scope(desk,grants,issues)
    all_rows.sort(key=lambda x:x['issueDate'],reverse=True)
    grants.sort(key=lambda x:x['permitDate'],reverse=True)
    external = [x for x in all_rows if x['external']]
    diffs = [p['remainingG'] for p in grants if p['remainingG'] is not None]
    confirmed = [x['issueDate'] for x in all_rows if re.fullmatch(r'20\d\d-\d\d-\d\d',x['issueDate'])]
    stats = dict(count=len(all_rows),qtyG=sum(x['qtyG'] for x in all_rows),baseline=base,added=add,
                 permitCount=len(grants),matched=sum(x['matched'] for x in all_rows),
                 remainingG=sum(v for v in diffs if v>=0) if any(v>=0 for v in diffs) else None,
                 matchedPermits=len(diffs),excessG=sum(-v for v in diffs if v<0),
                 external=len(external),externalG=sum(x['qtyG'] for x in external),
                 excess=sum(v<0 for v in diffs),unprocessed=len(pending),
                 directPermits=len([p for p in grants if '증명서 수집허가량' not in p['note']]))
    return dict(asOf=max(confirmed,default=''),baselineDate=cutoff if refs else '',source=', '.join(refs),
                rows=all_rows, permits=grants, totals=stats, issues=issues, pending=pending)


def _paths(desktop,archives):
    if desktop is None:
        ds = [Path.home()/'OneDrive'/'Desktop', Path.home()/'Desktop']
        desktop=next((d for d in ds if (d/_CERT).is_dir()),ds[0])
    return Path(desktop).resolve(), Path(archives or _ARCHIVES).resolve()


def snapshot(desktop=None, archives=None, refresh=False):
    """Read-only view. Never create entries in the user's allocation ledger."""
    desk, folder = _paths(desktop,archives)
    key=(desk,folder)
    with _LOCK:
        now=time.monotonic()
        previous=_CACHE.get(key)
        books=sorted(b for b in desk.glob('20[0-9][0-9]년_미이용_수집신고와_증명서_상세내역.xlsx')
                     if b.is_file() and not b.is_symlink() and b.stat().st_size <= 16*1024**2)
        stamp=tuple((path.name,path.stat().st_mtime_ns,path.stat().st_size)
                    for path in [*books,folder/'cert.json'] if path.is_file())
        if not refresh and previous and previous[1]==stamp and now-previous[0]<300:
            return previous[2]
        result=_load(desk,folder,books)
        if len(_CACHE)>=8:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key]=(time.monotonic(),stamp,result)
        return result


def _source(ident,desktop,archives):
    desk,folder=_paths(desktop,archives)
    data=snapshot(desk,folder)
    item=next((r for seq in ('rows','permits') for r in data[seq] if r['id']==ident and r['downloadable']),None)
    if not item:
        return None, ()
    outer, members=_location(item['source'])
    return _safe(desk,outer), members


def source_file(id, desktop=None, archives=None):
    """원본 경로. 압축 안의 파일은 바깥쪽 파일을 반환한다."""
    return _source(id,desktop,archives)[0]


def source_download(id, desktop=None, archives=None):
    """원본 자료 한 건만 반환한다. 경로 문자열을 인수로 받지 않는다."""
    try:
        path,members=_source(id,desktop,archives)
        if path:
            return _read_source(path,members)
    except (OSError,ValueError,RuntimeError,zipfile.BadZipFile,NotImplementedError,KeyError):
        pass
    return None

