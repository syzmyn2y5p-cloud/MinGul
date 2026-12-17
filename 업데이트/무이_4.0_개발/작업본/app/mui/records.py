"""검산 결과는 읽기 전용으로 두고 담당자의 업무기록은 별도 보관함에 저장한다."""
import datetime as dt
import json
from contextlib import closing, contextmanager
import os
import re
from functools import lru_cache
from pathlib import Path
import sqlite3
import threading
from collections import Counter
from . import filecatalog as fc
from . import sync, cert_review

DATA = Path(__file__).resolve().parents[1] / 'data' / 'archives'
KINDS = ('collect','cert','contracts','environment','inbound','shipments','cash','history','eco')
REPORTS = {'revision':'수집신청_역산과_차수별증명.xlsx','collect':'수집허가_현장별역산.xlsx','cert':'미이용증명_현장별역산.xlsx',
           'contracts':'거래처별_계약현황.xlsx','environment':'환경업무_상세현황.xlsx',
           'eco':'에코에너지원_경영운영자료.xlsx', 'marked':'수집허가_산입내역.xlsx', 'env_base':'환경업무_진행현황.xlsx',
           'operations':'에코에너지원_입출고와수금.xlsx'}
STATE = dict(busy=False, info='', checked='', changed='', added=0, updated=0, removed=0,
             recent=[], period=60, pendingCount=0, unavailable=[], contracts={}, syncError='', contractError='')
LOCK = threading.Lock()
_START = threading.Lock()
_MONITOR = None
_STOP = threading.Event()
_ON_CHANGE = None


def original(relative):
    p=Path(str(relative))
    if p.is_absolute() or p.drive or '..' in p.parts or not p.parts or p.parts[0] not in fc.FOLDERS.values():
        raise ValueError('지정된 원본 폴더를 확인해 주세요.')
    base=fc.physical(fc.DESKTOP / p.parts[0]).resolve()
    dest=(base / Path(*p.parts[1:])).resolve()
    if not dest.is_relative_to(base) or not fc.allowed(dest) or not dest.is_file():
        raise ValueError('원본 위치가 바뀌었거나 열 수 없는 파일입니다.')
    return dest


def report(kind):
    path=DATA/'reports'/REPORTS[kind]
    if not path.is_file():
        raise ValueError('엑셀 보고서 위치를 확인하세요.')
    return path


@lru_cache(maxsize=16)
def _load(kind,stamp):
    return json.loads((DATA/(kind+'.json')).read_text('utf-8-sig'))


def _base(kind):
    if kind not in KINDS+('flow',):
        raise ValueError('업무 구분을 확인하세요.')
    return _load(kind,(DATA/(kind+'.json')).stat().st_mtime_ns)


def changes(kind):
    # 분류한 문서는 후속 업무로 연결한다. 기준일 생산·판매·배출 실적에 합산하지 않는다.
    with closing(sqlite3.connect(_index().as_uri()+'?mode=ro', uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='work_changes'").fetchone():
            return []
        db.row_factory = sqlite3.Row
        records = db.execute('''SELECT d.*, c.action, c.detected FROM work_changes c
                    JOIN docs d ON d.id=c.id WHERE d.folder IN (?,?)
                    ORDER BY c.detected DESC, d.path''', (4,4) if kind=='environment' else (1,3))
        out=[]
        for r in records:
            state='추가된 파일' if r['action']=='added' else '수정된 파일'
            out.append(dict(title=r['name'], company=fc.FOLDERS[r['folder']], date=r['edited'][:10],
                status=state, path=r['path'], counted=False, review=False, change=r['mtime'],
                details={'분야':'파일 변경','구분':state,'업무 분류':r['topic'],'자료 형식':r['extension'],
                         '목록 반영일':r['detected'][:10], '집계':'원본 파일 연결 · 기준일 실적 합계 제외'}))
    return out


def read(kind):
    if kind=='cash':
        from . import cash_import333
        fresh=cash_import333.calendar_rows()
        if fresh is not None:
            return fresh
    base = _base(kind)
    if kind in ('environment','eco'):
        return changes(kind)+base
    if kind in ('collect','cert'):
        from . import site_archive
        return site_archive.overlay(kind, base)
    return base


def source_year(row):
    # 허가일·계측종료일·구매월 등 업무별 원장 기준일. 파일 수정일과 혼용하지 않는다.
    found = re.match(r'^\s*((?:19|20)\d{2})(?=\D|\d{4}$|$)', str(row.get('date') or ''))
    return int(found[1]) if found else None


def records(kind):
    seen=Counter()
    out=[]
    # 예전 기록은 차수나 제목 표시가 보완돼도 기존 메모와 연결한다.
    original_rows = {}
    if kind in ('collect', 'cert'):
        original_rows = {(r['path'], r['details']['원본 번호']): r for r in _base(kind)
                         if '원본 번호' in r['details']}
    marks = _load('marked',(DATA/'marked.json').stat().st_mtime_ns) if kind=='collect' else {}
    for source in read(kind):
        row=dict(source, sourceYear=source_year(source))
        if row.get('sourceKey') in marks:
            row['summaryHighlights']=marks[row['sourceKey']]
        # 검토 중인 건도 재계산한 값을 표시한다. 합산 여부는 counted로만 결정한다.
        if kind == 'collect' and row.get('tons') is None:
            row['tons'] = row['details'].get('신규 규칙 중량(t)')
        if kind == 'environment' and row['details'].get('구분') == '이전 기록':
            row['review'] = False
        if kind == 'cert':
            cert_review.enrich(row)
        if kind == 'cert' and row['status']=='중복 제외':
            row['review'] = False
        prior = original_rows.get((row['path'], row['details'].get('원본 번호')))
        identity = prior or row
        tag='|'.join(str(identity.get(k,'')) for k in ('path','company','title','date'))
        batch = row.get('batch') or row['details'].get('차수')
        if kind in ('collect', 'cert') and batch and not prior:
            tag+='|차수='+str(batch)
        if 'change' in row:
            tag+='|변경='+str(row['change'])
        seen[tag]+=1
        row['key']=fc.filekey(kind+'|'+tag+'|'+str(seen[tag]))
        out.append(row)
    return out


def _connect(store):
    d=Path(store)/'_업무관리'
    d.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(d/'진행기록.sqlite',timeout=10)
    c.row_factory=sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS notes(
              id TEXT PRIMARY KEY, status TEXT, due TEXT, memo TEXT, updated TEXT, version INTEGER)""")
    c.execute("""CREATE TABLE IF NOT EXISTS edits(
              id TEXT, status TEXT, due TEXT, memo TEXT, updated TEXT, version INTEGER)""")
    return c


def current(store):
    with closing(_connect(store)) as c:
        return {r['id']:dict(r) for r in c.execute('SELECT * FROM notes')}


def update(store,data):
    key=data['key']
    if not any(r['key']==key for r in records(data['kind'])):
        raise ValueError('목록을 새로 불러와 주세요.')
    status=data.get('status','')
    due=data.get('due') or ''
    if status not in ('','검토 중','진행 중','회신 대기','처리 완료','보류'):
        raise ValueError('진행 상태를 확인하세요.')
    if due:
        dt.date.fromisoformat(due)
    memo=str(data.get('memo','')).strip()
    if len(memo)>2000:
        raise ValueError('메모는 2,000자까지 저장할 수 있습니다.')
    with closing(_connect(store)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        before=c.execute('SELECT version FROM notes WHERE id=?',(key,)).fetchone()
        version=before[0] if before else 0
        if version!=data.get('version',0):
            raise ValueError('다른 창에서 수정했습니다. 다시 열어 최신 내용을 확인하세요.')
        when=dt.datetime.now().isoformat(timespec='seconds')
        fields=(key,status,due,memo,when,version+1)
        c.execute('INSERT INTO edits VALUES (?,?,?,?,?,?)',fields)
        c.execute('INSERT OR REPLACE INTO notes VALUES (?,?,?,?,?,?)',fields)
    return {'ok':True,'version':version+1}


def rows(kind,notes):
    data=records(kind)
    for row in data:
        row['task']=notes.get(row['key'],{})
        note=row['task']
        row['pending']=(note.get('status')!='처리 완료') and bool(row.get('review') or note.get('status') or note.get('due'))
    return data


def _index():
    return DATA/'files.sqlite'


def search(q, *, all_rows=False):
    size=50
    page=max(0,int(q.get('page') or 0))
    terms=[]
    args=[]
    for k in ('folder','extension','topic'):
        if q.get(k):
            terms.append(k+'=?')
            args.append(q[k])
    year=str(q.get('year') or '')
    if year=='current':
        terms.append("substr(edited,1,4) BETWEEN '2026' AND '2099' AND substr(edited,1,4) GLOB '20[0-9][0-9]'")
    elif year=='unknown':
        terms.append("coalesce(substr(edited,1,4),'') NOT GLOB '[12][0-9][0-9][0-9]'")
    elif year:
        if not re.fullmatch(r'[12][0-9]{3}',year):
            raise ValueError('파일 수정 연도를 확인하세요.')
        terms.append('substr(edited,1,4)=?')
        args.append(year)
    for word in (q.get('q') or '').split()[:8]:
        terms.append("instr(lower(path||' '||tags),lower(?))>0")
        args.append(word[:120])
    clause=(' WHERE '+' AND '.join(terms)) if terms else ''
    with closing(sqlite3.connect(_index().as_uri()+'?mode=ro',uri=True)) as c:
        c.row_factory=sqlite3.Row
        total=c.execute('SELECT count(*) FROM docs'+clause,args).fetchone()[0]
        names=c.execute('SELECT id,folder,path,name,extension,edited,size,topic,tags,units,level FROM docs'+clause+
                        ' ORDER BY edited DESC, path LIMIT ? OFFSET ?',args+([-1,0] if all_rows else [size,page*size]))
        return dict(total=total,page=page,size=size,rows=[dict(x) for x in names],state=STATE.copy())


def file_for(data):
    if data.get('kind')=='files':
        with closing(sqlite3.connect(_index().as_uri()+'?mode=ro',uri=True)) as c:
            res=c.execute('SELECT path FROM docs WHERE id=?',(data.get('key'),)).fetchone()
            if res:
                return original(res[0])
    else:
        for row in records(data['kind']):
            if row['key']==data.get('key'):
                if data['kind']=='cash' and row.get('cashOriginal'):
                    from . import cash_import333
                    return cash_import333.original_plan(row['path'])
                return original(row.get('path',''))
    raise ValueError('원본 파일을 찾을 수 없습니다.')


def _weigh_metrics(kind, rows, permits, year):
    if kind=='collect':
        from .balance_source import approval_rows
        grants=approval_rows(permits,year)
        values=[p['permitG'] for p in grants if p.get('permitG') is not None]
        linked=[r['details']['승인 수량(t)'] for r in rows if r['details'].get('승인 수량(t)') is not None]
        return dict(approved=len(values),approvedTons=sum(values)/1000000 if values else None,
                    permitTotal=len(grants),permitUnknown=len(grants)-len(values),
                    applicationLinked=len(linked),applicationLinkedTons=round(sum(linked),6) if linked else None)
    if kind=='inbound':
        kg=[r['details']['실중량(kg)'] for r in rows if r.get('counted') and
            (r.get('title') or '').split('·')[0].strip()=='미이용' and
            isinstance(r.get('details',{}).get('실중량(kg)'),(float,int))]
        return dict(biomassTons=sum(kg)/1000 if kg else None)
    return {}


def overview(store):
    from . import agenda
    actions = [item for item in agenda.entries(store) if item['status'] != '처리 완료']
    notes=current(store)
    result={}
    year_metrics={}
    pending=[]
    from . import balance_source
    try:
        approval_data=balance_source.snapshot()
        grants=approval_data['permits']
        permit_notice=list(approval_data.get('issues',[]))
    except Exception:
        # 연결이 안 된 경우 신청서 일부 수량을 전체 허가량으로 대체하지 않는다.
        grants=[]
        permit_notice=['수집 허가원장을 열 수 없습니다.']
    for kind in KINDS:
        data=rows(kind,notes)
        yearly={}
        for row in data:
            year=str(row['sourceYear'] or 'unknown')
            group=yearly.setdefault(year,dict(total=0,count=0,tons=None))
            group['total']+=1
            if row.get('counted'):
                group['count']+=1
                if isinstance(row.get('tons'),(int,float)):
                    group['tons']=(group['tons'] or 0)+row['tons']
        for group in yearly.values():
            if group['tons'] is not None:
                group['tons']=round(group['tons'],3)
        if kind=='collect':
            for p in balance_source.approval_rows(grants,year=None):
                y=str(p.get('permitDate') or '')[:4]
                yearly.setdefault(y if re.fullmatch(r'(?:19|20)\d{2}',y) else 'unknown',dict(total=0,count=0,tons=None))
        if kind in ('collect','inbound'):
            for year,group in yearly.items():
                items=[r for r in data if str(r['sourceYear'] or 'unknown')==year]
                group.update(_weigh_metrics(kind,items,grants,year))
        year_metrics[kind]=yearly
        # 이전 원본도 조회·출력할 수 있지만 현재 업무 합계에는 다시 섞지 않는다.
        data=[r for r in data if (r['sourceYear'] or 0)>=2026]
        valid=[r for r in data if r.get('counted')]
        amounts=[r['tons'] for r in valid if isinstance(r.get('tons'),(float,int))]
        grouped=Counter()
        for r in valid:
            if isinstance(r.get('tons'),(float,int)):
                grouped[r.get('company') or '기타']+=r['tons']
        result[kind]=dict(total=len(data),count=len(valid),tons=round(sum(amounts),3) if amounts else None,
            review=sum(bool(r['pending']) for r in data),groups=grouped.most_common())
        result[kind].update(_weigh_metrics(kind,data,grants,'2026+'))
        if kind=='collect':
            result[kind]['permitNotice']=permit_notice
        if kind == 'cert':
            evidence = [r['details']['발급 근거 수량 (t)'] for r in valid
                        if isinstance(r['details'].get('발급 근거 수량 (t)'), (int, float))]
            result[kind].update(matched=len(evidence), matchedTons=round(sum(evidence), 3))
        for r in data:
            if r['pending']:
                pending.append(dict(kind=kind,key=r['key'],title=r['title'],date=r['date'],company=r['company'],
                                    status=r['task'].get('status') or r['status'],due=r['task'].get('due','')))
    pending.sort(key=lambda x:(bool(x['due']),x['due'] or str(x['date'])),reverse=True)
    planned=sorted([r for r in pending if r['due']],key=lambda x:x['due'])
    with closing(sqlite3.connect(_index().as_uri()+'?mode=ro',uri=True)) as c:
        totals=c.execute('SELECT sum(total),sum(kept) FROM sizes').fetchone()
        counts={k:n for k,n in c.execute('SELECT folder,count(*) FROM docs GROUP BY folder')}
        topics=[r[0] for r in c.execute('SELECT DISTINCT topic FROM docs ORDER BY 1')]
        years=[r[0] for r in c.execute("""SELECT DISTINCT substr(edited,1,4) FROM docs
                      WHERE substr(edited,1,4) GLOB '[12][0-9][0-9][0-9]' ORDER BY 1 DESC""")]
    return dict(metrics=result,yearMetrics=year_metrics,years=years,pending=planned+[r for r in pending if not r['due']],flow=read('flow'),
                fileCount=totals[1],scanned=totals[0],folders=fc.FOLDERS,topics=topics,
                sourceCounts=counts, actionCount=len(actions),
                dueCount=sum(bool(a['due']) and a['due']<=dt.date.today().isoformat() for a in actions),
                sync=status(),asOf='2026.12.12')


def status():
    return STATE.copy()


def start(on_change=None):
    """서버 실행 중 한 개의 작업만 예약한다. 명시적 갱신도 같은 잠금을 사용한다."""
    global _MONITOR, _ON_CHANGE
    with _START:
        if _MONITOR and _MONITOR.is_alive():
            return
        _ON_CHANGE = on_change
        _STOP.clear()
        def monitor():
            while not _STOP.is_set():
                refresh()
                _STOP.wait(STATE['period'])
        _MONITOR = threading.Thread(target=monitor, name='mui-source-monitor', daemon=True)
        _MONITOR.start()


def stop():
    _STOP.set()
    if _MONITOR:
        _MONITOR.join()
    # 실행 중인 원장 쓰기가 끝난 뒤에만 창을 닫거나 일일 모드로 전환한다.
    with LOCK:
        return status()


@contextmanager
def _writer():
    """창이 떠 있는 동안 일일 예약이 겹쳐도 동일 색인은 한 프로세스만 갱신한다."""
    path = _index().with_suffix('.lock')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as lock:
        if os.name == 'nt':
            import msvcrt
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                yield False
                return
            try:
                yield True
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
                return
            try:
                yield True
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)


def _update(on_change):
    try:
        with _writer() as acquired:
            if not acquired:
                STATE['info']='다른 실행 창에서 파일 목록 갱신 중'
                return dict(STATE,busy=True)
            result=sync.scan(_index(),on_change)
            result.update(syncError='',contractError='')
            try:
                from . import contract_chain
                result['contracts']=contract_chain.sync()
            except Exception as exc:
                result['contractError']=str(exc)[:160] or type(exc).__name__
                result['info']+=' / 계약 서류 반영 재시도 예정'
            STATE.update(result)
    except Exception as exc:
        message=str(exc)[:160] or type(exc).__name__
        STATE.update(syncError=message,info='갱신 보류 · '+message)
    finally:
        STATE['busy']=False
        LOCK.release()
    return status()


def refresh_now(on_change=None):
    """예약 작업용 동기 실행. 상태를 반환한 뒤에만 프로세스를 종료한다."""
    if not LOCK.acquire(blocking=False):
        return dict(STATE,busy=True)
    STATE.update(busy=True,info='새 파일을 확인하고 있습니다.')
    return _update(on_change or _ON_CHANGE)


def refresh():
    if not LOCK.acquire(blocking=False):
        return dict(STATE,busy=True)
    STATE.update(busy=True,info='새 파일을 확인하고 있습니다.')
    try:
        threading.Thread(target=_update,args=(_ON_CHANGE,),daemon=True).start()
    except Exception:
        STATE['busy']=False
        LOCK.release()
        raise
    return status()
