"""허가·수리·증명 원문 목록. 원본을 이동하거나 덮어쓰지 않고 내용이 동일한 사본만 합친다."""
from datetime import date
import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import re
import stat
import tempfile
from threading import Lock
from time import monotonic
import unicodedata
import zipfile
import zlib

from .filecatalog import EXCLUDE

_DESKTOP = Path.home() / 'OneDrive' / 'Desktop'
_LOCK = Lock()
_CACHE = {}
_MAX = 64 * 1024 * 1024
_MIME = {
    '.pdf': 'application/pdf',
    '.hwp': 'application/x-hwp',
    '.hwpx': 'application/hwp+zip',
    '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png',
    '.tif': 'image/tiff', '.tiff': 'image/tiff',
}
_IGNORE = re.compile(
    r'샘플|시연|연습|예시|견본|양식|서식|참고자료|검토|테스트|작성예|교육용|발췌|취소|효력없|무효|'
    r'폐기|반려|개인정보|전자서명|인감|공동인증|금융인증|신용|사실증명|납세|국세|지방세|'
    r'가족관계|사업자등록|지급명세|건강보험|인사서류|통장|보험증|인증서비밀|인증서복사|'
    r'계근증명|계량증명|계측증명|거래증명|세금계산|sample|demo|(?:^|[^a-z])test(?:$|[^a-z])', re.I)
_BAD = re.compile(r'[\x00-\x1f\x7f<>:"|?*\u202a-\u202e\u2066-\u2069]')
_LOC = re.compile(r'(?:[가-힣]{1,7}(?:시|군|구|읍|면|리|동)(?=[\s,)\]_、]|산?\d|$)|산\s*\d+)')
_FAIL = (OSError, ValueError, RuntimeError, EOFError, IndexError, KeyError, OverflowError, zipfile.BadZipFile, zlib.error)


def _allowed(name):
    compact = re.sub(r'\s+', '', unicodedata.normalize('NFKC', name))
    return (bool(compact) and not name.startswith(('~', '.', '_')) and not name.endswith((' ', '.'))
            and not _BAD.search(name) and not EXCLUDE.search(name) and not EXCLUDE.search(compact)
            and not _IGNORE.search(compact))


def _kind(filename):
    p = Path(filename)
    if p.suffix.lower() not in _MIME or not _allowed(filename):
        return ''
    if p.suffix.lower() == '.xlsx' and not re.search(r'수집(?:허가증|확인서)', re.sub(r'\s+', '', p.stem)):
        return ''
    key = re.sub(r'[\s()·_()\[\]【】（）]+', '', p.stem)
    if re.search(r'신청(?!서?(?:승인|허가증|허가승인|수리))|허가신고(?!수리)|신고서(?!수리)|위임|업무지침|사유서|기준표|현황|처리기간|보완요청|발급요청|발급대장|반납', key):
        return ''
    if re.search(r'입목벌채허가|임목벌채허가|벌채허가증|벌채공문,?수리증|벌채신고수리', key):
        return '벌채허가증' if '허가증' in key else '벌채허가·수리공문'
    if re.search(r'경영계획|산림사업신고', key):
        return '산림사업 신고수리증' if '신고수리증' in key else ''
    if re.search(r'수집(?:변경)?(?:신고)?확인서|신고(?:수리|필증)|수집신고증', key):
        return '수집신고확인'
    if re.search(r'건축허가|개발행위허가|영업허가|등록증|근로증명|재직증명|졸업증명|성적증명|실적증명|원산지증명|기본증명|혼인증명|전자증명|경력증명|등기사항|재산증명|소득증명|병적증명|세목별|납부증명|완납증명|발급내역[0-9]|납품증명', key):
        return ''
    if re.search(r'허가증|수집허가서|^허가서', key):
        if re.search(r'허가증(?:공문|알림|통지|발급알림|발급통보)|신청허가증공문|본문', key) or ('허가증발급' in key and p.suffix.lower()=='.pdf'):
            return '수집승인공문'
        return '수집허가증'
    if re.search(r'수집(?:변경|기간연장|변경신고|허가신청|신청서?|변경신청서?)?(?:허가|승인|공문|알림)|허가공문', key):
        return '수집승인공문'
    if re.search(r'증명서|인증서|증명발급', key):
        if re.search(r'본문|공문|알림|통보|통지|내역|증명발급', key) or ('증명서발급' in key and p.suffix.lower()=='.pdf'):
            return '증명발급공문'
        return '증명서'
    return ''


def _format(name, data):
    """확장자가 hwpx인 한글 5 파일이 있어 형식은 서명으로 확인한다. 바이트는 그대로 둔다."""
    ext = Path(name).suffix.lower()
    if ext == '.pdf' and data.startswith(b'%PDF-'):
        return ext
    if ext in ('.jpg', '.jpeg') and data.startswith(b'\xff\xd8\xff'):
        return ext
    if ext == '.png' and data.startswith(b'\x89PNG\r\n\x1a\n'):
        return ext
    if ext in ('.tif', '.tiff') and data.startswith((b'II*\x00', b'MM\x00*')):
        return ext
    if ext not in ('.hwp', '.hwpx', '.xlsx'):
        return ''
    if ext != '.xlsx' and data.startswith(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1') and b'HWP Document File' in data:
        return '.hwp'
    if data.startswith(b'PK\x03\x04'):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            files = set(z.namelist())
            if ext == '.xlsx' and 'xl/workbook.xml' in files and 'xl/vbaProject.bin' not in files:
                return '.xlsx'
            if ext != '.xlsx' and {'Contents/header.xml', 'Contents/section0.xml'} <= files:
                return '.hwpx'
    return ''


def _roots(store):
    roots = [_DESKTOP / '15.미이용 인증서', _DESKTOP / '13.미이용 수집신청서']
    if store is not None:
        roots.append(Path(store).absolute())
    return tuple(roots)


def _safe(path, root, directory=False):
    if (not path.is_relative_to(root) or path.is_symlink() or path.resolve(strict=True) != path.absolute()
            or (hasattr(path, 'is_junction') and path.is_junction())):
        return False
    st = path.stat()
    if getattr(st, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_OFFLINE:
        return False
    if directory:
        return stat.S_ISDIR(st.st_mode)
    return stat.S_ISREG(st.st_mode) and all(_allowed(p) for p in path.relative_to(root).parts)


def _zipname(info):
    name = info.orig_filename
    if not info.flag_bits & 0x800:
        try:
            name = name.encode('cp437').decode('cp949')
        except UnicodeError:
            pass
    name = unicodedata.normalize('NFC', name.replace('\\', '/'))
    if (not name or name.startswith('/') or not all(_allowed(part) for part in name.split('/'))
            or info.flag_bits & 1 or not 0 < info.file_size <= _MAX
            or info.file_size > 500 * max(1, info.compress_size)
            or stat.S_ISLNK(info.external_attr >> 16)):
        return ()
    return PurePosixPath(name).parts


def _zip_members(z, stats, prefix=(), chain=(), budget=None):
    # 두 단계까지만 읽으며, 압축 안의 파일명은 임시 경로로 결코 쓰지 않는다.
    if budget is None:
        budget = [_MAX * 6]
    if len(z.infolist()) > 5000:
        stats['skipped'] += 1
        return
    for index, info in enumerate(z.infolist()):
        if info.is_dir():
            continue
        try:
            parts = _zipname(info)
            if not parts:
                continue
            nested = not chain and parts[-1].lower().endswith('.zip')
            if not nested and not _kind(parts[-1]):
                continue
            if info.file_size > budget[0]:
                stats['skipped'] += 1
                continue
            budget[0] -= info.file_size
            data = z.read(info)
            if nested:
                with zipfile.ZipFile(io.BytesIO(data)) as sub:
                    yield from _zip_members(sub, stats, prefix + parts[:-1], (index,), budget)
            else:
                yield prefix + parts, chain + (index,), data
        except _FAIL:
            stats['skipped'] += 1


def _metadata(parts, zip_title=''):
    folders = list(parts[:-1])
    while folders and re.match(r'수집신청(?:자료|[ _]소반)|\d+\.?미이용', folders[0]):
        folders.pop(0)
    vendor = ''
    if folders and not re.search(r'수집|미이용|산\d+|^\d|허가|증명|자료|신청', folders[0]):
        vendor = re.sub(r'^(전주원목)(?:[234]|\s+김제)$', r'\1', folders.pop(0))
    for candidate in [*reversed(folders), Path(parts[-1]).stem, zip_title]:
        if not _LOC.search(candidate):
            continue
        site = re.sub(r'^\d+(?:-\d+)?[. ]+\s*', '', candidate)
        site = re.sub(r'\s*\(전달\)\s*\(기사용량.*', '', site)
        site = re.sub(r'[_ ]+수집허가신청서.*', '', site)
        site = re.sub(r'^.*?(?:수집\s*(?:변경\s*|기간\s*연장\s*)?(?:허가\s*)?(?:신고|신청서?|허가증|허가|승인)|허가증|신고수리증|증명서|허가공문|승인공문|미이용신청)\s*(?:승인\s*)?(?:발급|알림)?\s*[-_:]?\s*', '', site)
        site = re.sub(r'^\s*(?:[\[(]?(?:[가-힣○0]{2,4}\([가-힣○0]{2,10}\)|제?20\d\d[-.]\d+호?)[,，]?\s+|[\[(]?[가-힣0]{1,5}(?:원목|우드)-)', '', site)
        site = re.sub(r'\s*_\d{4}[.\-]\d{1,2}[.\-]\d{1,2}$', '', site)
        site = re.sub(r'^\[(\S+?[시군구])\]\s*', r'\1 ', site)
        site = re.sub(r'^(\S+[시군구])\s+(전남|전북|경남|경북|충남|충북)\s+\1', r'\2 \1', site)
        site = re.sub(r'\s+-\s+[가-힣]{2,4}$', '', site.strip(' _'))
        site = re.sub(r'^[\[(]|\]$', '', site)
        if site.count(')') > site.count('('):
            site = site.rstrip(')')
        if _LOC.search(site):
            return vendor, site
    return vendor, ''

def _permit_site(data, filename):
    # 주소·인적사항은 수집하지 않는다. 임산물 소재지 항목이 명시된 경우에만 읽는다.
    try:
        from xlrd.compdoc import CompDoc
        preview = CompDoc(data, logfile=io.StringIO()).get_named_stream('PrvText')
        text = (preview or b'').decode('utf-16-le', 'replace')
    except Exception:
        return ''
    matches = re.findall(r'임산물\s*소재지\s*(?:><|[:：])\s*([^<>\r\n]{3,120}?)(?=>|\s+4[.]\s*벌채)', text)
    sites = []
    for value in matches:
        value = re.sub(r'\s*\(\d{4}년.*?산불피해지\)\s*$', '', value.strip())
        if re.search(r'[가-힣](?:시|군|구)\s.{0,45}[가-힣](?:읍|면|리|동)\s*산?\d', value) and _allowed(value):
            sites.append(value)
    if not sites:
        return ''
    # 한 문서에 여러 허가가 묶인 경우 미리보기에 일부만 나올 수 있다.
    if len(sites) > 1 or re.search(r'[(（]\d{1,3}[-~]\d{1,3}호', filename):
        return sites[0] + ' 등'
    return sites[0]


def _pair_key(name, path, kind, chain):
    # 똑같은 압축 첨부의 허가번호가 일치하거나, 같은 현장의 증명서명에서
    # '발급'만 다른 짝이 있는 경우에만 연결한다. 업체 폴더 전체에서 번호로 찾지 않는다.
    if kind in ('수집허가증', '수집승인공문') and chain:
        number = re.search(r'(?:20\d\d[-–]\d{1,4}|\d{1,3}[-~]\d{1,3}호)', name)
        if number:
            return path, '허가', number.group(0)
    if kind in ('증명서', '증명발급공문') and not chain and '증명' in path.parent.name:
        key = re.sub(r'발급|\s+', '', Path(name).stem)
        if len(key) >= 12:
            return path.parent, '증명', key
    return None


def _read(path):
    with path.open('rb') as f:
        size = os.fstat(f.fileno()).st_size
        if not 0 < size <= _MAX:
            raise ValueError('파일 크기를 확인하세요.')
        data = f.read(size + 1)
    if size != len(data):
        raise ValueError('파일 크기를 확인하세요.')
    return data


def _scan(roots):
    docs, refs, site_pairs = {}, {}, {}
    stats = dict(sourceCount=0, skipped=0, duplicates=0, missing=0)

    def skipped(_error):
        stats['skipped'] += 1

    def add(root, path, parts, chain, data, edited):
        kind = _kind(parts[-1])
        fmt = _format(parts[-1], data)
        if not kind or not fmt:
            stats['skipped'] += 1
            return
        doc_id = hashlib.sha256(data).hexdigest()
        stats['sourceCount'] += 1
        vendor, site = _metadata(parts, path.stem if chain else '')
        name = Path(parts[-1]).with_suffix(fmt).name
        basis = '경로' if site else ''
        if not site and fmt == '.hwp' and kind in ('수집허가증', '증명서'):
            site = _permit_site(data, name)
            if site:
                basis = '임산물 소재지'
                pair = _pair_key(name, path, kind, chain)
                if pair:
                    site_pairs.setdefault(pair, set()).add(site)
        # 같은 파일은 원본 폴더, 현장명이 있는 항목, 최신 수정일을 차례대로 우선한다.
        rank = (not chain, bool(site), bool(vendor), edited, name)
        item = dict(id=doc_id, name=name, kind=kind, vendor=vendor, site=site,
                    date=edited, size=len(data), source=root.name, archived=bool(chain), siteSource=basis)
        ref = (rank, root, path, chain)
        refs.setdefault(doc_id, []).append(ref)
        if doc_id not in docs:
            docs[doc_id] = (rank, item)
        else:
            stats['duplicates'] += 1
            best, prev = docs[doc_id]
            if rank > best:
                docs[doc_id] = (rank, item)
                prev, item = item, prev
            if not prev['site'] and item['site'] and prev['vendor'] == item['vendor']:
                prev['site'] = item['site']
                prev['siteSource'] = item['siteSource']

    for root in roots:
        try:
            if not root.is_dir() or not _safe(root, root, True):
                stats['missing'] += 1
                continue
        except _FAIL:
            stats['missing'] += 1
            continue
        for folder, dirs, files in os.walk(root, onerror=skipped, followlinks=False):
            base = Path(folder)
            keep = []
            for child in sorted(dirs):
                try:
                    if _allowed(child) and _safe(base / child, root, True):
                        keep.append(child)
                except _FAIL:
                    stats['skipped'] += 1
            dirs[:] = keep
            for name in sorted(files):
                path = base / name
                archive = path.suffix.lower() == '.zip'
                if not _allowed(name) or not (archive or _kind(name)):
                    continue
                try:
                    if not _safe(path, root):
                        stats['skipped'] += 1
                        continue
                    st = path.stat()
                    edited = date.fromtimestamp(st.st_mtime).isoformat()
                    parts = path.relative_to(root).parts
                    if archive:
                        with zipfile.ZipFile(path) as z:
                            for member, chain, data in _zip_members(z, stats):
                                try:
                                    add(root, path, parts[:-1] + member, chain, data, edited)
                                except _FAIL:
                                    stats['skipped'] += 1
                    else:
                        add(root, path, parts, (), _read(path), edited)
                except _FAIL:
                    stats['skipped'] += 1
    rows = []
    for key, (_, item) in docs.items():
        refs[key].sort(key=lambda r: r[0], reverse=True)
        item['copies'] = len(refs[key])
        if not item['site'] and item['kind'] in ('수집승인공문', '증명발급공문'):
            _, _, path, chain = refs[key][0]
            pair = _pair_key(item['name'], path, item['kind'], chain)
            found = site_pairs.get(pair, set())
            if len(found) == 1:
                item['site'] = next(iter(found))
                item['siteSource'] = '동일 첨부 허가번호' if chain else '동일 폴더 증명서명'
        rows.append(item)
    rows.sort(key=lambda row: (row['vendor'], row['site'], row['name']))
    rows.sort(key=lambda row: row['date'], reverse=True)
    return dict(rows=rows, count=len(rows), **stats), refs


def _index(store, refresh):
    roots = _roots(store)
    with _LOCK:
        if refresh or roots not in _CACHE or monotonic() - _CACHE[roots][0] > 300:
            result = _scan(roots)
            _CACHE.clear()
            _CACHE[roots] = (monotonic(), result)
        return _CACHE[roots][1]


def list_permits(store=None, refresh=False):
    result, _ = _index(store, refresh)
    return {**result, 'rows': [dict(row) for row in result['rows']]}


def _member(src, chain):
    if not chain:
        return _read(src)
    for index in chain:
        with zipfile.ZipFile(src) as z:
            info = z.infolist()[index]
            if not _zipname(info):
                raise ValueError('원문 경로를 확인하세요.')
            data = z.read(info)
            src = io.BytesIO(data)
    return data


def original(doc_id, store=None, temp=None):
    """서버가 부여한 원문 ID만 허용한다. 다운로드 순간 내용까지 확인하고 원본명과 MIME을 반환한다."""
    if not isinstance(doc_id, str) or not re.fullmatch(r'[0-9a-f]{64}', doc_id):
        raise ValueError('원문을 다시 선택하세요.')
    result, refs = _index(store, False)
    if doc_id not in refs:
        raise ValueError('목록을 새로고침한 뒤 원문을 선택하세요.')
    row = next(r for r in result['rows'] if r['id'] == doc_id)
    for _, root, path, chain in refs[doc_id]:
        try:
            if not _safe(path, root) or (chain and temp is None):
                continue
            data = _member(path, chain)
            if hashlib.sha256(data).hexdigest() != doc_id:
                continue
        except _FAIL:
            continue
        target = path
        ext = Path(row['name']).suffix.lower()
        if temp is not None:
            # 원본 교체와 다운로드가 겹쳐도 검사한 동일 바이트만 내려보낸다.
            with tempfile.NamedTemporaryFile(dir=temp, suffix=ext, delete=False) as f:
                f.write(data)
                target = Path(f.name)
        return target, row['name'], _MIME[ext]
    raise ValueError('원문이 이동 또는 변경되었습니다. 목록을 새로고침해 주세요.')
