"""접수 차수와 계근 전표로 기재 자료를 구분하고 15번 폴더 증명 신청서를 갱신한다."""
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import threading
from types import SimpleNamespace
from contextlib import closing

from . import filecatalog as fc, readers, weigh

DATA = Path(__file__).resolve().parents[1]/'data'/'archives'
_LOCK = threading.Lock()
_ROUND = re.compile(r'(?<!\d)0*([1-9]\d*)\s*차(?!\s*(?:년|시간|중량|량|입고|출고|계량|계근))')
_EXCEL = {'.xls','.xlsx','.xlsm'}


def batch(value):
    """회차 외의 1차시간·2차중량 같은 계근 항목을 제외한다."""
    text = str(value or '').strip()
    if re.fullmatch(r'[1-9]\d*',text):
        return text+'차'
    hits = _ROUND.findall(text)
    return hits[-1]+'차' if hits else ''


def upload_key(digest, relative):
    return digest, batch(relative)


def _cycle(path):
    folder = batch(Path(path).parent)
    name = batch(Path(path).name)
    if folder and name and folder != name:
        return f'{folder} 폴더 · {name} 파일'
    return folder or name


def _tidy(value):
    return re.sub(r'\s+', '', str(value or ''))


def _ticket_id(row):
    # 파일명, 순번, 현장 표기만 다른 전표도 식별한다. 번호판은 색인에 저장하지 않는다.
    fields = [row['date'], _tidy(row.get('vehicle'))]
    for key in ('t1','t2'):
        fields.append(_tidy(row.get(key))[-8:])
    for key in ('w1','w2','loss','net'):
        fields.append(row.get(key))
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()[:32]


def _application(path, relative):
    sheets = readers.workbook_sheets(path)
    from .numeric_history import find_sheet, find_measurements
    title = find_sheet(sheets, '1.발급신청서')
    form = sheets.get(title)
    measured = {n:sheets[n] for n in find_measurements(sheets)}
    if not form or not measured:
        return None
    cells = form['cells']

    def get(ref):
        return cells.get(ref,(None,))[0]

    site = str(get('U7') or '').strip()
    rows, _ = weigh.read_sheets(SimpleNamespace(sheets=measured,name=path.name))
    if not site or not rows:
        return None
    issues = []
    valid = [r for r in rows if r.get('date') and r.get('vehicle') and (r.get('net') or 0)>0]
    if len(valid) != len(rows):
        issues.append('계측일·차량·실중량 누락')
    if not valid:
        return None
    stamps = [_ticket_id(r) for r in valid]
    if len(set(stamps)) != len(valid):
        issues.append('신청서 안에서 전표 중복')
    if any(not (r.get('t1') and r.get('t2')) for r in valid):
        issues.append('계량시간 누락')
    qty = round(weigh.total_kg(valid)/1000, 3)
    line = 23 if _tidy(get('B21')) == '수집량' else 22
    requested, conifer, broadleaf = [weigh._num(get(col+str(line))) for col in 'FHJ']
    if requested is None or abs(requested-qty)>1e-6:
        issues.append('신청량과 계측 합계 확인')
    if None in (requested,conifer,broadleaf) or abs(requested-conifer-broadleaf)>1e-6:
        issues.append('침엽수·활엽수 중량 확인')
    permit = str(get('S4') or '').strip()
    if not permit:
        issues.append('수집 승인번호 확인')
    vendors = {str(x['vendor']).strip() for x in valid if x.get('vendor')}
    if len(vendors)!=1:
        issues.append('계근표 업체 확인')
    vendor = next(iter(vendors)) if len(vendors)==1 else ''
    start, end = weigh.period(valid)
    tag = _cycle(relative)
    if '폴더' in tag:
        issues.append('회차 표기 차이')
    from openpyxl.utils import get_column_letter
    spans = []
    for tab in measured:
        indexes = [r['row'] for r in valid if r['sheet']==tab]
        if indexes:
            _, cols = weigh.find_header(measured[tab]['cells'])
            col = get_column_letter(cols['net'])
            spans.append(f"{tab}!{col}{min(indexes)}:{col}{max(indexes)}")
    refs = f"{title}!F{line}·H{line}·J{line}, " + ', '.join(spans)
    details = {
        '신청서 기재 소재지':site, '차수':tag or '기재 없음', '벌채목적':get('U3'),
        '수집 승인번호':permit, '수집 승인일':weigh._date(get('S5')),
        '예정량 (t)':weigh._num(get('N5')), '신청량 (t)':requested,
        '신청 침엽수 (t)':conifer, '신청 활엽수 (t)':broadleaf,
        '기간':start+' ~ '+end, '계측 전표 수':len(valid), '계측 합계 (t)':qty,
        '수량 근거':refs, '확인할 사항':' · '.join(issues) or '신청서 계측 기준 · 발급 근거 별도 확인'
    }
    if conifer is not None and broadleaf is not None:
        details['역산 재적 (㎥)'] = round(conifer/0.85+broadleaf, 4)
    record = dict(title=(site+'  '+tag).strip(), company=vendor, date=end, path=relative, sheet=title,
                  status='검토 필요' if issues else '신청·계측 일치', counted=not issues,
                  review=bool(issues), tons=qty,
                  details={k:v for k,v in details.items() if v is not None and v!=''})
    return {'row':record, 'tickets':stamps}


def _source(path):
    relative = Path(path)
    if relative.is_absolute():
        relative = relative.relative_to(fc.DESKTOP)
    if relative.drive or '..' in relative.parts or len(relative.parts)<2:
        return None
    if relative.parts[0]!=fc.FOLDERS[15] or relative.suffix.lower() not in _EXCEL:
        return None
    if not fc.allowed(relative) or any(x in str(relative) for x in ('샘플','참고자료','양식원본')):
        return None
    return relative.as_posix()


def _listed():
    uri = (DATA/'files.sqlite').as_uri()+'?mode=ro'
    with closing(sqlite3.connect(uri,uri=True)) as conn:
        return [row[0] for row in conn.execute(
            "SELECT path FROM docs WHERE folder=15 AND extension IN ('XLS','XLSX','XLSM')")]


def _save(data):
    with tempfile.NamedTemporaryFile('w', dir=DATA, encoding='utf-8',delete=False) as f:
        json.dump(data,f,ensure_ascii=False,separators=(',',':'),default=str)
    try:
        os.replace(f.name, DATA/'cert_index.json')
    finally:
        Path(f.name).unlink(missing_ok=True)


@lru_cache(maxsize=2)
def _cached(path,mtime):
    return json.loads(path.read_text('utf-8'))


def _index():
    path=DATA/'cert_index.json'
    if path.exists():
        return _cached(path,path.stat().st_mtime_ns)
    return {'entries':{},'baseline':{}}


def _read_one(rel, prior, baseline):
    path=fc.physical(fc.DESKTOP / rel)
    base=fc.physical(fc.DESKTOP / fc.FOLDERS[15]).resolve()
    if not path.resolve().is_relative_to(base):
        raise ValueError('지정 폴더 외부')
    stat=path.stat()
    stamp=[stat.st_mtime_ns,stat.st_size]
    if prior.get('stamp')==stamp and not prior.get('error') and (prior.get('tickets') or prior.get('readLayout')):
        return prior
    result={'stamp':stamp,'readLayout':True}
    with path.open('rb') as f:
        result['sha']=hashlib.file_digest(f,'sha256').hexdigest()
    form=_application(path,rel)
    if form:
        result['tickets']=form['tickets']
        if baseline.get(rel)!=result['sha']:
            result['row']=form['row']
    elif rel in baseline or prior.get('row') or '발급신청서' in _tidy(path.name):
        result['error']='증명 신청서 양식 또는 계측 내역 확인'
    latest=path.stat()
    if stamp!=[latest.st_mtime_ns,latest.st_size]:
        raise OSError('파일 변경 중')
    return result


def sync_certificates(changed=None, *, original_hashes=None):
    """최초 또는 전체 갱신은 색인에서 조회하고, 변경 통지는 해당 파일만 다시 읽는다."""
    with _LOCK:
        cache=_index()
        baseline=original_hashes or cache['baseline']
        entries=cache['entries'].copy()
        if isinstance(changed,(str,Path)):
            changed=[changed]
        if changed is None or not entries:
            paths=_listed()+list(entries)+list(baseline)
        else:
            paths=changed
        touched=0
        retry=0
        for name in dict.fromkeys(paths):
            try:
                key=_source(name)
            except ValueError:
                continue
            if not key:
                continue
            prior=entries.get(key,{})
            try:
                result=_read_one(key,prior,baseline)
            except FileNotFoundError:
                if key not in baseline:
                    if entries.pop(key,None):
                        touched+=1
                    continue
                result={'error':'원본 경로 변경 또는 이동'}
            except OSError:
                retry+=1
                continue
            except Exception as exc:
                result={'error':'엑셀 판독 보류 · '+type(exc).__name__}
            if prior!=result:
                touched+=1
            entries[key]=result
        if entries!=cache['entries'] or baseline!=cache['baseline']:
            _save(dict(entries=entries,baseline=baseline))
        if retry:
            raise OSError(f'증명 신청서 {retry}개가 사용 중이거나 열리지 않습니다.')
        return dict(updated=touched,applications=sum('tickets' in e for e in entries.values()),
                    errors=sum('error' in e for e in entries.values()))


def _held(row, issue):
    details=dict(row['details'])
    details['확인할 사항']=issue
    return dict(row, review=True, counted=False, status='검토 필요',details=details)


def _round_label(row):
    tag = _cycle(row['path'])
    if '폴더' not in tag:
        return row
    details=dict(row['details'])
    details['차수']=tag
    details['차수 근거']='폴더명과 파일명 표기가 달라 원문을 모두 표시함'
    return dict(row,details=details,title=details['신청서 기재 소재지']+'  '+tag)


def _identity(row,tickets):
    """같은 차수·승인·수량·전체 전표를 가진 재저장본을 판별한다."""
    d=row['details']
    return (row['company'], _tidy(d.get('신청서 기재 소재지')), d.get('수집 승인번호'),
            d.get('차수'), d.get('신청량 (t)'), d.get('신청 침엽수 (t)'), d.get('신청 활엽수 (t)'),
            tuple(sorted(tickets)))


def archive_rows(kind,rows):
    """판정 완료 사본만 제외한다. 회차가 달라도 동일한 전표를 두 번 합산하지 않는다."""
    if kind not in ('cert','collect'):
        return rows
    active=[r for r in rows if r['status'] not in ('중복','중복 제외')]
    if kind=='collect':
        return active
    cache=_index()
    entries=cache['entries']
    result=[]
    seen={}
    sha=set()
    excluded=set()
    identities=set()
    for row in rows:
        rel=row['path']
        data=entries.get(rel,{})
        if data.get('row'):
            continue
        if data.get('sha'):
            sha.add(data['sha'])
        if row['status']=='중복 제외':
            excluded.update(data.get('tickets',[]))
            continue
        if data.get('error'):
            result.append(_held(row,data['error']))
            continue
        tickets=data.get('tickets',[])
        if tickets:
            identities.add(_identity(row,tickets))
        for key in tickets:
            seen[key]=row['title']
        result.append(_round_label(row))
    # 원장에 반영된 건부터 유지하고, 뒤에 붙은 전표 중첩은 자동 합산을 보류한다.
    for rel,data in entries.items():
        row=data.get('row')
        if not row:
            if data.get('error') and rel not in cache['baseline']:
                result.append(_held(dict(title=Path(rel).stem, path=rel, company='', date='',
                                         tons=None, details={'차수':_cycle(rel) or '기재 없음'}),data['error']))
            continue
        if data['sha'] in sha:
            continue
        sha.add(data['sha'])
        tickets=data['tickets']
        identity=_identity(row,tickets)
        if identity in identities:
            continue
        identities.add(identity)
        matches=sorted({seen[k] for k in tickets if k in seen})
        if matches:
            row=_held(row,'기존 계측 전표와 중첩 · '+', '.join(matches[:3]))
        elif excluded.intersection(tickets):
            row=_held(row,'중복 제외 판본과 계측 전표 중첩')
        if row['counted']:
            for key in tickets:
                seen[key]=row['title']
        result.append(row)
    return result
