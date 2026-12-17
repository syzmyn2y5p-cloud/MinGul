"""발주 계약, 별도 공급계약, 월별 기성, 준공정산의 원본 연결 및 보고서."""
from contextlib import closing
from decimal import Decimal, ROUND_HALF_UP
from datetime import date
import sqlite3
import tempfile
import hashlib
import json
import mimetypes
from pathlib import Path
import re
import zipfile

from . import filecatalog

INDEX = Path(__file__).resolve().parents[1] / 'data' / 'archives' / 'contract_chain.json'
SCOPE = {'active':'발전사 공급', 'others':'매입·운송', 'reference':'과거 참고', 'all':'전체'}
STAGE = {'all':'전체 서류', 'first':'당초계약', 'changes':'변경·요청', 'progress':'기성·계량',
         'latest':'최근 납품·준공', 'closed':'준공정산', 'bookends':'당초·최근 납품·준공'}
FIRST = ('당초', '공급계약')
CHANGES = ('변경', '변경요청', '추가계약 확인')
PROGRESS = ('기성', '계량', '품질', '정산자료')
ORDER = FIRST + CHANGES + PROGRESS + ('준공정산', '보증', '과거 참고')


_STORE = None
NEW_STAGES = ('당초', '기성', '계량', '품질', '정산자료', '준공정산', '변경', '변경요청')
FILE_TYPES = {'.pdf', '.hwp', '.hwpx', '.xlsx', '.xls', '.xlsm', '.csv', '.doc', '.docx', '.png', '.jpg', '.jpeg'}
CUSTOMERS = {
    'KOEN':r'남동발전|영동에코|koen', 'SGC':r'에스지씨|sgc',
    'HAN':r'한화에너지|hanwha', 'CGN':r'씨지앤|cgn', 'CMB':r'씨엠바이오|cmb',
    'GREEN':r'그린숲', 'BK':r'부건', 'PW':r'피더블유', 'TK':r'티케이(물류|로지스)',
}


def configure(store):
    global _STORE
    _STORE = Path(store) / '_업무관리'


def _db():
    _STORE.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(_STORE/'계약증빙.sqlite', timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS attachments(
        contract TEXT NOT NULL, digest TEXT UNIQUE NOT NULL, source TEXT NOT NULL,
        stamp TEXT NOT NULL, payload TEXT NOT NULL,
        UNIQUE (source, stamp))""")
    db.execute("""CREATE TABLE IF NOT EXISTS duplicates(
        source TEXT PRIMARY KEY, stamp TEXT NOT NULL)""")
    return db


def _rows():
    rows = json.loads(INDEX.read_text(encoding='utf-8-sig'))
    if _STORE is not None and (_STORE/'계약증빙.sqlite').is_file():
        by_id = {r['id']:r for r in rows}
        with closing(_db()) as db:
            for key, payload in db.execute('SELECT contract, payload FROM attachments ORDER BY rowid'):
                if key in by_id:
                    entry=by_id[key]
                    if not entry.get('updated'):
                        entry['updated']=True
                        entry['note']='2026.12.12 기준 · '+entry.get('note','')
                    entry['docs'].append(json.loads(payload))
    return rows


def _stage(name):
    name = re.sub(r"\s+","",name)
    if re.search(r'준공|완료정산', name):
        return '준공정산'
    if re.search(r'변경|연장', name):
        return '변경요청' if re.search('요청|신청',name) else '변경'
    if re.search('계약서|계약체결|원계약|공급계약|표준계약|당초계약|발주서|contract', name, re.I):
        return '당초'
    if re.search('인보이스|기성|대금청구|납품|계산서|invoice', name, re.I):
        return '기성'
    if re.search('계근|계량|수량확인|입고내역', name):
        return '계량'
    if re.search('품질|사후검사|성적서', name):
        return '품질'
    if re.search('정산|거래명세|대금계산', name):
        return '정산자료'
    return None


def _matching(path, rows):
    """권한을 파일명으로 판단하지 않는다. 후보는 계약번호·회사·품목이 충돌하면 제외한다."""
    text = path.lower()
    if (Path(path).suffix.lower() not in FILE_TYPES or
            re.search(r'202[0-5]|남부발전|kospo|하동|한화시스템|입찰|인증서|초안|서식|양식|참고용|예시|개인정보|견적|납품계획', text, re.I)):
        return []
    buyers = {name for name, pattern in CUSTOMERS.items() if re.search(pattern,text)}
    bidders = {name for name in ('알디엠','이맥스시스템','이맥스파워') if name in '/'.join(text.split('/')[1:])}
    if text.startswith('6.'):
        bidders.add('알디엠')
    if text.startswith('5.') and '알디엠' in bidders:
        return []
    projects = set(re.findall(r'(?<![a-z])sp[-_ ]?(\d{2})(?!\d)',text))
    codes = set(re.findall(r'r\d{9}(?!\d)',text))
    choices = []
    for row in rows:
        if row['scope']=='reference':
            continue
        key = row['id']
        supplier = 'KOEN' if key.startswith('SP') else ('SGC' if key=='CHIP10' else key.rstrip('0123456789'))
        if buyers and buyers!={supplier}:
            continue
        if codes and codes!={row['code'].lower()}:
            continue
        if bidders and not all(b in row['company'] for b in bidders):
            continue
        if projects and projects!={key[2:]}:
            continue
        if supplier=='KOEN':
            if re.search('당진|대산|군산|여수|삼천포|신영흥|영흥|남제주|부산|보령', text):
                continue
            if re.search(r'202[7-9][-_. ]?sp',text):
                continue
            if not (projects or codes):
                continue
            if not codes and not ('2026' in text or re.search(r'(?<!\d)26[-_ ]?sp',text)):
                continue
            if not codes and not (buyers or bidders or text.startswith(('5.','6.'))):
                continue
            suffix = re.findall(r'sp[-_ ]?\d{2}[-_](\d{1,2})(?!\d)',text)
            bid = re.search(r'SP\d{2}-(\d+)',row['title'])
            expected = int(bid[1]) if bid else 2
            if any(int(value)!=expected for value in suffix):
                continue
        elif not buyers or projects or codes:
            continue
        if supplier=='HAN' and ('2027' in text or not re.search(r'11월|2611|hec-f-261116|pc261100007',text)):
            continue
        if supplier=='SGC':
            chip = re.search(r'(목재칩|우드칩|p31|wcl)', text)
            if (key=='CHIP10') != bool(chip):
                continue
            if key!='CHIP10':
                if not re.search('펠릿|wpm|7월 대금청구|10월 대금청구',text):
                    continue
                if key=='SGC07' and not re.search(r'(?<!\d)0?7월|202607',text):
                    continue
                if key=='SGC10' and not re.search(r'1[012]월|20261[012]',text):
                    continue
        if supplier=='CMB' and row['code'].lower() not in text:
            continue
        choices.append({'id':key, 'label':row['company']+' · '+row['title']})
    return choices


def _period(path):
    """문서명에 표시된 한 개의 증빙 월만 사용한다. 수정일은 증빙 월이 아니다."""
    # SGCE 계약번호에 포함된 체결일은 기성 월이 아니다.
    name = re.sub(r'SGCE-W(?:PM|CL)-FOR\d{8}(?:-\d+)?','',Path(path).stem,flags=re.I)
    months = set()
    for m in re.finditer(r'(?<![a-zA-Z0-9])(20\d\d|\d\d(?=년|[.]\d\d[.]))[년./_ -]+(1[0-2]|0?[1-9])(?=월|[./_ -]|$)', name):
        year = m[1] if len(m[1])==4 else '20'+m[1]
        months.add(f'{year}-{int(m[2]):02d}')
    for m in re.finditer(r'(?<!\d)(20\d\d)(0[1-9]|1[0-2])(?:(?:0[1-9]|[12]\d|3[01]))?(?!\d)',name):
        months.add(m[1]+'-'+m[2])
    labels = {int(m) for m in re.findall(r'(?<!\d)(1[0-2]|0?[1-9])월',name)}
    if not labels and not months:
        # '대금청구/11월/인보이스.pdf'처럼 월이 마지막 폴더에만 있는 경우
        labels = {int(m) for m in re.findall(r'(?<!\d)(1[0-2]|0?[1-9])월',Path(path).parent.name)}
    if labels:
        years = {m[:4] for m in months} or set(re.findall(r'(?<!\d)(20\d\d)(?!\d)',path))
        if len(years)==1:
            months.update(f'{next(iter(years))}-{m:02d}' for m in labels)
    if len(months)!=1 or re.search(r'\d+\s*(?:월\s*)?[~∼]\s*\d+',name):
        return ''
    return months.pop()


def _source_year(entry):
    """연도 검색용. 명시된 파일명·폴더 연도가 없으면 수정 연도를 밝혀서 제공한다."""
    for label,value in [('문서명',entry['name']), ('폴더명',str(Path(entry['path']).parent))]:
        years=set(re.findall(r'(?<!\d)(20\d\d)(?!\s*(?:MT|톤|원))(?=\D|$|\d{2}(?:\d{2})?(?!\d))',value,re.I))
        years.update('20'+s for s in re.findall(r'(?<!\d)(\d\d)(?=년|[.](?:0?[1-9]|1[0-2])[.])',value))
        years={y for y in years if 2018<=int(y)<=date.today().year+1}
        if len(years)==1:
            return years.pop(),label
    return entry['edited'][:4],'수정일'


def _auto_contract(item, by_id):
    """거래처명 추정만으로 계약을 확정하지 않는다. 번호와 월이 모두 명확한 증빙만 연결한다."""
    if len(item['choices'])!=1 or item['period']<'2026-02':
        return None
    if item['stage'] not in PROGRESS:
        return None
    row = by_id[item['choices'][0]['id']]
    path = item['path'].lower()
    if re.search(r'초안|양식|검토|예시|미확정|수정전|폐기|draft|sample|취소|요청|예정|계획|견적|해지|계약서',Path(path).name):
        return None
    if item['period'] < row['date'][:7]:
        return None
    code=row['code'].lower()
    if code and re.search(r'\d',code) and re.search(r'(?<![a-z0-9])'+re.escape(code)+r'(?![a-z0-9-])',path):
        return row['id']
    if row['id'].startswith('SP') and item['period'].startswith(row['date'][:4]):
        number = row['id'][2:]
        year=row['date'][:4]
        if re.search(r'(?<!\d)'+year+r'[-_ ]+sp[-_ ]?'+number+r'(?!\d)',path):
            return row['id']
    return None


def _candidates(rows):
    catalog=INDEX.parent/'files.sqlite'
    if _STORE is None or not catalog.is_file():
        return []
    originals={(doc['path'],doc['size']) for row in rows for doc in row['docs'] if not doc.get('source')}
    attached={(doc['source'],doc['stamp']) for row in rows for doc in row['docs'] if doc.get('source')}
    if (_STORE/'계약증빙.sqlite').is_file():
        with closing(_db()) as db:
            attached.update((r[0],r[1]) for r in db.execute('SELECT source, stamp FROM duplicates'))
    items=[]
    with closing(sqlite3.connect(catalog.as_uri()+'?mode=ro',uri=True)) as db:
        db.row_factory=sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='work_changes'").fetchone():
            return []
        updates=db.execute("""SELECT d.*,c.action FROM docs d JOIN work_changes c ON c.id=d.id
            WHERE d.folder IN (1,3,5,6,8,9,10,11) ORDER BY c.detected DESC,d.path""")
        for entry in updates:
            stamp=str(entry['mtime'])+'-'+str(entry['size'])
            if entry['action']=='added' and (entry['path'],entry['size']) in originals:
                continue
            if (entry['id'],stamp) in attached or not _relevant(entry):
                continue
            year,basis=_source_year(entry)
            if year<'2026':
                continue
            stage=_stage(entry['name'])
            if not stage:
                continue
            choices=_matching(entry['path'],rows)
            if not choices and entry['folder'] in (1,3,11) and stage!='당초' and not re.search(
                    r'남동발전|알디엠|이맥스|에스지씨|한화에너지|대산전력|KOEN|SGC|CGN',entry['path'],re.I):
                continue
            items.append(dict(id=entry['id'],stamp=stamp,name=entry['name'],path=entry['path'],
                              stage=stage,period=_period(entry['path']),choices=choices,
                              year=year,yearBasis=basis))
    return items


def _relevant(entry):
    return (Path(entry['name']).suffix.lower() in FILE_TYPES
            and not re.search(r'초안|양식|서식|예시|샘플|공고|견적|입찰|등록증|인증서|운송계획|납품계획|계약특수조건|\(안\)',entry['name'])
            and not ('draft' in entry['name'].lower() and '날인' not in entry['name']))


def _historical(query):
    """기준 원장에 없는 옛 자료도 파일 연도별로 찾아 열 수 있도록 한다."""
    catalog=INDEX.parent/'files.sqlite'
    if not catalog.is_file():
        return {'items':[], 'years':{}}
    term = str(query.get('q') or '')[:180]
    year = _requested_year(term)
    def searchable(value):
        return value.casefold().replace('에스지씨','sgc').replace('한국남동발전','koen').replace('남동발전','koen')

    terms = [searchable(v) for v in re.split(r'[\s,·/]+',term)
             if v and v not in ('계약','계약서','서류','현황','자료','원본') and not _requested_year(v)]
    years={}
    items=[]
    with closing(sqlite3.connect(catalog.as_uri()+'?mode=ro',uri=True)) as db:
        db.row_factory=sqlite3.Row
        files=db.execute("""SELECT * FROM docs WHERE folder IN (1,3,5,6,8,9,10,11)
            AND (name LIKE '%계약%' OR name LIKE '%기성%' OR name LIKE '%합의서%'
              OR name LIKE '%인보이스%' OR name LIKE '%준공%' OR name LIKE '%정산%'
              OR name LIKE '%대금청구%' OR name LIKE '%납품%' OR name LIKE '%invoice%')
            ORDER BY edited DESC,path""")
        for entry in files:
            search=searchable(entry['path'])
            if not _relevant(entry) or not all(t in search for t in terms):
                continue
            fileyear,basis=_source_year(entry)
            if fileyear>='2026':
                continue
            years[fileyear]=years.get(fileyear,0)+1
            if year==fileyear:
                items.append(dict(id=entry['id'],path=entry['path'],name=entry['name'],
                                  year=fileyear,yearBasis=basis,choices=[]))
    return {'items':items, 'years':years}


def _requested_year(text):
    match=re.search(r'(?<!\d)(20[012]\d)(?!\d)',text)
    return match[1] if match else ''


def inbox(query=None):
    query=query or {}
    year=_requested_year(str(query.get('q') or ''))
    if query.get('scope')=='reference' or (year and year<'2026'):
        return _historical(query)
    items=_candidates(_rows())
    for word in str(query.get('q') or '').lower().split():
        if word in ('계약','계약서','현황','서류','자료','파일'):
            continue
        items=[item for item in items if word in (item['path']+' '+item['year']+'년 '+item['stage']+' '+
                ' '.join(c['label'] for c in item['choices'])).lower()]
    return {'items':items}


def sync():
    """파일 색인 갱신 직후 수행한다. 계약 금액·기성 수량은 사전 검산한 원장을 유지한다."""
    rows=_rows()
    by_id={r['id']:r for r in rows}
    counts={'linked':0,'pending':0,'unavailable':0}
    for item in _candidates(rows):
        key=_auto_contract(item,by_id)
        if not key:
            counts['pending']+=1
            continue
        try:
            mtime,size=map(int,item['stamp'].split('-'))
            if not filecatalog.local_source(item['path'],size,mtime):
                counts['unavailable']+=1
                continue
            result=_preserve(item,key,item['stage'],item['period'],automatic=True)
            if result:
                counts['linked']+=1
        except (OSError,ValueError,sqlite3.Error):
            counts['unavailable']+=1
    return counts


def _archive_path(digest, extension):
    folder = _STORE/'계약증빙'
    if not re.fullmatch('[0-9a-f]{64}',digest) or extension not in FILE_TYPES:
        raise ValueError('보관 경로를 확인하세요.')
    if not folder.resolve().is_relative_to(_STORE.resolve()):
        raise ValueError('보관 폴더 위치를 확인하세요.')
    dest=folder/(digest+extension)
    if dest.is_symlink():
        raise ValueError('보관 파일 위치를 확인하세요.')
    return dest


def attach(job):
    """목록을 다시 조회하고 현재 파일의 해시가 일치하는 보관본만 연결한다."""
    item = next((r for r in inbox()['items'] if r['id']==job.get('source')
                 and r['stamp']==job.get('stamp')),None)
    key = job.get('contract')
    if item is None or key not in {r['id'] for r in item['choices']}:
        raise ValueError('대상 계약 또는 새 문서가 바뀌었습니다. 목록을 다시 열어 주세요.')
    period = str(job.get('period') or '')
    if not re.fullmatch(r'20\d{2}-(0[1-9]|1[0-2])',period) or period<'2026-02':
        raise ValueError('증빙에 적힌 2026년 2월 이후의 기준 월을 선택하세요.')
    stage = job.get('stage')
    fixed = ('당초','준공정산','변경','변경요청')
    if stage not in NEW_STAGES or (stage!=item['stage'] and (stage in fixed or item['stage'] in fixed)):
        raise ValueError('준공·변경·연장 요청은 해당 문서로만 등록할 수 있습니다.')
    return _preserve(item,key,stage,period)


def _preserve(item,key,stage,period,automatic=False):
    from . import records
    source=records.original(item['path'])
    def stamp():
        info=source.stat()
        return str(info.st_mtime_ns)+'-'+str(info.st_size)
    if stamp()!=item['stamp'] or source.stat().st_size==0:
        raise ValueError('원본이 비어 있거나 변경되었습니다. 자료를 다시 불러오세요.')
    with closing(_db()) as db, db:
        folder = _STORE/'계약증빙'
        if not folder.resolve().is_relative_to(_STORE.resolve()):
            raise ValueError('보관 폴더 위치를 확인하세요.')
        folder.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            draft = Path(tmp)/'source.tmp'
            with source.open('rb') as original_file, draft.open('wb') as copy:
                digest = hashlib.sha256()
                for block in iter(lambda: original_file.read(1024*1024), b''):
                    digest.update(block)
                    copy.write(block)
            if stamp()!=item['stamp']:
                raise ValueError('복사 중 원본이 변경되었습니다. 다시 시도하세요.')
            sha=digest.hexdigest()
            if any(d['hash']==sha for r in _rows() for d in r['docs']):
                with db:
                    db.execute('INSERT OR REPLACE INTO duplicates VALUES(?,?)',(item['id'],item['stamp']))
                if automatic:
                    return None
                raise ValueError('이미 연결된 내용의 서류입니다.')
            doc=dict(id=sha[:24],name=item['name'],path=item['path'],period=period,
                     stage=stage,size=draft.stat().st_size,hash=sha,source=item['id'],
                     stamp=item['stamp'],automatic=automatic,
                     note=('자동 연결 · ' if automatic else '')+'보관일 '+date.today().isoformat())
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM attachments WHERE digest=? OR (source=? AND stamp=?)',
                          (sha,item['id'],item['stamp'])).fetchone():
                raise ValueError('이미 보관된 증빙입니다.')
            dest=_archive_path(sha,source.suffix.lower())
            if dest.exists():
                with dest.open('rb') as old:
                    if hashlib.file_digest(old,'sha256').hexdigest()!=sha:
                        raise ValueError('보관된 파일의 상태를 확인하세요.')
            else:
                draft.replace(dest)
            db.execute('INSERT INTO attachments VALUES(?,?,?,?,?)',
                       (key,sha,item['id'],item['stamp'],json.dumps(doc,ensure_ascii=False)))
    return {'contract':key,'id':doc['id']}


def _links(row, stage):
    last_period = max((d['period'] for d in row['docs'] if d['stage'] in PROGRESS), default='')
    last_invoice = max((d['period'] for d in row['docs'] if d['stage'] == '기성'), default='')
    result = []
    for doc in row['docs']:
        group = doc['stage']
        first = group in FIRST
        latest = group == '준공정산' or (
            group in PROGRESS and doc['period'] and
            doc['period'] == (last_invoice if group == '기성' else last_period))
        include = {'all': True, 'first': first, 'changes': group in CHANGES,
                   'progress': group in PROGRESS, 'latest': latest,
                   'closed': group == '준공정산', 'bookends': first or latest}
        if include[stage]:
            result.append(dict(doc, latest=bool(latest)))
    return sorted(result, key=lambda d: (ORDER.index(d['stage']), d['period']))


def _matches(row, query):
    values = [row[k] for k in ('id','title','company','code','status','date')]
    values.extend([row.get('supplier', ''), row.get('delivery', '')])
    values.extend(d['name'] for d in row['docs'])
    text = ' '.join(values).lower()
    aliases = {'sgc':'에스지씨', 'koen':'남동발전', 'rdm':'알디엠', '티케이물류':'티케이로지스',
               '씨지앤':'cgn', '남동':'남동발전'}
    skip = {'계약', '현황', '계약현황', '서류', '계약서', '계약별', '파일', '자료'}
    terms = re.split(r'[\s,·/]+', query.lower().strip())
    terms = [re.sub(r'^(20\d\d)년$', r'\1', s) for s in terms if s not in skip]
    for term in terms:
        if re.fullmatch(r'20\d\d(?:-\d\d)?',term):
            if not str(row['date']).startswith(term):
                return False
        elif aliases.get(term,term) not in text:
            return False
    return True


def _invoice_basis(rows):
    """정적 자료는 월 목록 파악에만 쓴다. 검증되지 않은 금액은 물품대로 표시하지 않는다."""
    by_code={r['id']:r for r in rows if r.get('scope')=='active' and '남동발전' in r['title']}
    if not by_code:
        return
    months={key:set(row.get('invoices') or {}) for key,row in by_code.items()}
    for key,row in by_code.items():
        row.update(invoiceBasis='날인 PDF',invoices={},invoiceSources={})
    try:
        from . import koen_index
        items=koen_index.snapshot()['rows']
    except Exception:
        items=[]
        for row in by_code.values():
            row['note']='인보이스 원본을 불러오지 못했습니다. '+(row.get('note') or '')
            row['invoiceError']=True
    candidates={}
    for item in items:
        key,month=item.get('id'),item.get('month')
        if key not in by_code or not re.fullmatch(r'20\d\d-(0[1-9]|1[0-2])',month or ''):
            continue
        months[key].add(month)
        candidates.setdefault((key,month),[]).append(item)
    for (key,month),group in candidates.items():
        if len(group)!=1:
            continue
        item=group[0]
        digest=item.get('sealedId')
        if item.get('confirmed') is not True or not re.fullmatch('[a-f0-9]{64}',digest or ''):
            continue
        if item.get('code')!=by_code[key]['code'] or not all(type(item.get(k)) in (int,float) for k in ('tons','amount','settled')):
            continue
        try:
            # 원문이 캐시 작성 이후 바뀐 경우에도 엑셀로 대체하지 않는다.
            if not koen_index.source(digest):
                continue
        except (OSError, ValueError):
            continue
        row=by_code[key]
        row['invoices'][month]=[item['tons'],item['amount']]
        row['invoiceSources'][month]=dict(sealedId=digest,settled=item['settled'],
            advance=item.get('advance'),payable=item.get('payable'),
            status=item['status'],discrepancy=bool(item.get('discrepancy')))
    for key,row in by_code.items():
        row['pendingInvoices']=sorted(months[key]-row['invoices'].keys())
        selected={v['sealedId']:m for m,v in row['invoiceSources'].items()}
        for doc in row['docs']:
            if doc['hash'] in selected:
                period=selected[doc['hash']]
                tons,amount=row['invoices'][period]
                doc['note']=f"날인 확정 · {period} · {_num(tons,'t',2)} · {_num(amount,'원')}"
                if row['invoiceSources'][period]['discrepancy']:
                    doc['note']+=' · 비교 자료와 차이'
            elif doc['stage']=='기성' and re.search(r'인보이스|invoice|D17.*G17',doc['name']+' '+(doc.get('note') or ''),re.I):
                doc['note']='참고용 인보이스 · 월별 물품대는 날인 PDF 기준'


def view(query):
    stage = query.get('stage') or 'all'
    scope = query.get('scope') or 'active'
    if stage not in STAGE or scope not in SCOPE:
        raise ValueError('계약 구분과 서류 단계를 확인해 주세요.')
    q = str(query.get('q') or '')[:180]
    year = _requested_year(q)
    if year and year<'2026' and scope=='active':
        scope='reference'
    contract = query.get('id')
    rows = []
    for row in _rows():
        if scope != 'all' and row['scope'] != scope:
            continue
        if (contract and row['id'] != contract) or not _matches(row, q):
            continue
        docs = _links(row, stage)
        if not docs:
            continue
        closed = any(d['stage'] == '준공정산' for d in row['docs'])
        latest = max((d['period'] for d in row['docs'] if d['stage'] in PROGRESS), default='')
        rows.append(dict(row, docs=docs, closed=closed, latest=latest))
    _invoice_basis(rows)
    active = [r for r in rows if r['scope']=='active']
    return dict(rows=rows, scope=scope, stage=stage, count=len(active),
                tons=sum(r['tons'] for r in active), files=len({doc['hash'] for r in rows for doc in r['docs']}),
                amount=sum(r['amount'] for r in active), closed=sum(r['closed'] for r in active))


def _resolve(doc):
    p = Path(doc['path'])
    if doc.get('source'):
        return _archive_path(doc['hash'],p.suffix.lower())
    names = set(filecatalog.FOLDERS.values()) | {'11.계약서'}
    if p.anchor or '..' in p.parts or not p.parts or p.parts[0] not in names:
        raise ValueError('지정된 계약 자료 폴더를 확인해 주세요.')
    root = filecatalog.physical(filecatalog.DESKTOP / p.parts[0]).resolve()
    path = (root / Path(*p.parts[1:])).resolve()
    if not path.is_relative_to(root) or not filecatalog.allowed(path) or not path.is_file():
        raise ValueError('원본 파일 위치를 확인해 주세요. ' + doc['name'])
    return path


def _checked_copy(doc, target=None):
    path = _resolve(doc)
    digest = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            digest.update(chunk)
            if target is not None:
                target.write(chunk)
    if digest.hexdigest() != doc['hash']:
        raise ValueError('원본이 변경되었습니다. 변경된 문서를 확인해 주세요. ' + doc['name'])
    return path


def original(query):
    for row in _rows():
        for doc in row['docs']:
            if doc['id'] == query.get('id'):
                path = _checked_copy(doc)
                return path, doc['name'], mimetypes.guess_type(doc['name'])[0] or 'application/octet-stream'
    raise ValueError('서류 목록을 다시 열어 주세요.')


def _num(value, suffix='', digits=None):
    if digits is None:
        digits=2 if suffix.strip()=='t' else 0
    if not isinstance(value, (int,float)):
        return value or '—'
    shown=Decimal(str(value)).quantize(Decimal(1).scaleb(-digits),rounding=ROUND_HALF_UP)
    return f'{shown or 0:,.{digits}f}' + suffix


def _documents(row):
    sealed={v['sealedId']:m for m,v in row.get('invoiceSources',{}).items()}
    for d in row['docs']:
        details={}
        if d['hash'] in sealed:
            month=sealed[d['hash']]
            source=row['invoiceSources'][month]
            qty,amount=row['invoices'][month]
            details={'납품월':month,'날인 인보이스 수량(t)':qty,'최종 단가(원/t)':source['settled'],
                     '물품대(원)':amount,'선금 정산액(원)':source['advance'],'실지급액(원)':source['payable']}
        yield {'title':row['id']+' · '+d['name'], 'company':row['company'], 'path':d['path'],
               'status':d['stage'], 'date':d['period'], 'memo':d['note'],
               'details':{'문서':d['period'] or d['stage'], '계약자·거래처':row['company'],
                          '계약번호':row['code'], '문서 성격':d['stage'],'근거':d['note'] or d['name'],
                          'SHA-256':d['hash'], **details}}


def _report(result):
    rows = result['rows']
    single = len(rows)==1
    title = (rows[0]['company']+' · '+rows[0]['id'] if single else SCOPE[result['scope']])+' 계약 현황'
    columns = ['계약자·거래처','발주처·계약','당초 문서일','계약량(t)','공급단가(원/t)','계약액(원)','진행·최근 자료','준공정산']
    widths = [17,22,15,11,13,18,17,12]
    lines = []
    for row in rows:
        is_active = row['scope']=='active'
        progress = row.get('progress')
        state = [row['status']]
        if isinstance(progress, (int,float)):
            state.append(_num(progress,'t')+' · '+row['proof'])
        if row['latest']:
            state.append(row['latest'])
        closed = ('서류 있음' if row['closed'] else '자료 없음') if is_active else '—'
        lines.append([row['company'],row['title']+'\n'+row['code'],row['date'],row.get('tons'),
                      row.get('unit'),row.get('amount'),'\n'.join(state),closed])
    if result['count']:
        metrics = [('발전사 계약',str(result['count'])+'건'), ('계약 수량',_num(result['tons'],' t')),
                   ('계약액 · VAT 포함',_num(result['amount'],'원')),('연결 원본',str(result['files'])+'개')]
    else:
        metrics = [('조회 내역',str(len(rows))+'건'),('연결 원본',str(result['files'])+'개')]
    if result['count']:
        notes = ['계약액은 부가세 포함. 단가와 수량으로 계산한 금액도 포함합니다.',
                 '수량은 원값 합계에서 소수점 둘째 자리까지 표시합니다.']
        if any(row['id']=='HAN11' for row in rows):
            notes.append('한화 11월 전자계약 435,600,000원은 동일 거래 여부 확인 전 별도 합산 보류.')
        if any(row['id']=='SP17' for row in rows):
            notes.append('SP17 발주 단가와 총액 환산 단가가 달라 원문 금액을 표시했습니다.')
    else:
        notes = ['매입·운송 및 과거 자료는 발전사 공급계약 합산에서 제외합니다.']
    if single and rows[0].get('note'):
        notes.append(rows[0]['note'])
    if single:
        row=rows[0]
        columns = ['거래처·구분','계약·서류','문서일·기성월','수량(t)','단가(원/t)','금액(원)','진행·근거','준공정산']
        sealed=row.get('invoiceBasis')=='날인 PDF'
        for period, invoice in sorted(row.get('invoices',{}).items()):
            if not sealed and not any(d['period']==period and d['stage']=='기성' for d in row['docs']):
                continue
            weight = row.get('weights',{}).get(period)
            origin = row.get('invoiceSources',{}).get(period,{})
            basis='인보이스\n날인 PDF' if sealed else '인보이스'
            info='수량확인증\n'+_num(weight,'t',2) if weight is not None else '날인 확정' if sealed else '청구 기준'
            if origin.get('discrepancy'):
                info+='\n비교 자료 차이'
            lines.append(['월별 기성',basis,period,invoice[0],origin.get('settled','—'),invoice[1],info,'—'])
        if sealed:
            notes.append('월별 기성은 날인 PDF의 품질 반영 단가와 물품대입니다. 실지급액·입금액은 별도입니다.')
            if row.get('pendingInvoices'):
                notes.append('날인 확인 대기 · '+', '.join(row['pendingInvoices']))
        for d in row['docs']:
            if d['note'] and d['stage'] in ('준공정산','변경','추가계약 확인') and d['name'].endswith('.pdf'):
                lines.append([d['stage'],d['name'],d['period'],'—','—','—',d['note'],'—'])
    period_label = {'all':'전체 기간', 'reference':'가동 이전 참고자료'}.get(result['scope'],'2026.02 가동 이후')
    basis = '계약 집계 2026.12.12'
    if any(r.get('updated') for r in rows):
        basis+=' · 추가 증빙 포함'
        notes.append('추가 증빙은 연결 목록에 반영하고 기존 금액 및 수량을 유지합니다.')
    report = dict(title=title, criteria=period_label+' · '+STAGE[result['stage']]+' · '+basis,
                  headers=columns, widths=widths, rows=lines, metrics=metrics, note=' '.join(notes))
    sources = [d for row in rows for d in _documents(row)]
    return report, sources


def export(query, folder):
    result = view(query)
    if not result['rows']:
        raise ValueError('해당 단계에 연결된 서류가 없습니다.')
    mode = query.get('format') or 'xlsx'
    if mode not in ('xlsx','pdf','zip'):
        raise ValueError('저장 형식을 확인해 주세요.')
    report, sources = _report(result)
    basename = re.sub(r'[^\w가-힣-]+', '_', report['title']+'_'+STAGE[result['stage']])
    name = basename+'_'+date.today().strftime('%Y%m%d')+'.'+mode
    output = folder / ('contracts.'+mode)
    if mode=='pdf':
        from .export_pdf import pdf
        pdf(output,report)
        return output,name,'application/pdf'
    from .export_report import xlsx
    book=folder/'contracts.xlsx'
    xlsx(book,report,sources)
    if mode=='xlsx':
        return book,name,'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    seen = set()
    with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_STORED) as archive:
        archive.write(book,basename+'.xlsx')
        for row in result['rows']:
            for i,doc in enumerate(row['docs'],1):
                if doc['hash'] in seen:
                    continue
                seen.add(doc['hash'])
                stem=Path(doc['name']).stem[:66]
                label=' '.join(filter(None, [f'{i:02}',doc['period'],stem]))
                path=f"{row['id']} {row['company']}/{doc['stage']}/{label}"+Path(doc['name']).suffix
                with archive.open(path,'w') as part:
                    _checked_copy(doc,part)
    return output,name,'application/zip'
