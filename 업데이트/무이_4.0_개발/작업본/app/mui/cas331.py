"""CAS read-only export mirror. One local user, no passwords or posting to receipt ledgers."""
import datetime as dt
from collections import Counter
from contextlib import closing
from pathlib import Path
import io, json, sqlite3, threading, zipfile
from . import care33, settings

KST=dt.timezone(dt.timedelta(hours=9))
DB_NAME='카스 계근 DB(읽기 전용)'
_SCAN=threading.Lock()
_FORMATS={'.xls','.xlsx','.csv'}
def now():
    return dt.datetime.now(KST)
def location(store):
    return care33._base(store)/'cas331'
def folders(store):
    parent=Path(store).resolve().parent
    company=parent.parent.parent if parent.name=='루미무이' and parent.parent.name=='LUMI_16' else parent
    return (company/'카스 원료재고',Path.home()/'OneDrive'/'Desktop'/'3.에코에너지원 보고',Path('C:/Eco_TS2001'))

def read_config(store):
    return care33._json(location(store)/'source.json',{'path':'','unit':'auto'})

def _valid_file(p):
    return p.suffix.lower() in _FORMATS and not p.name.startswith(('~','$','.')) and not p.name.startswith('원료계근집계')

def _path(value):
    value=str(value or '').strip().strip('"')
    if not value:return ''
    p=Path(value)
    if not p.is_absolute() or len(value)>450 or value.startswith(('\\','//')) or ':' in value[2:] or '..' in p.parts or len(p.parts)<2:
        raise ValueError('이 PC의 폴더 또는 엑셀·CSV 파일 경로를 입력해 주세요.')
    if p.resolve()!=p.absolute() or not (p.is_dir() or p.is_file() and _valid_file(p)):
        raise ValueError('직접 접근 가능한 폴더나 .xls, .xlsx, .csv 파일을 확인해 주세요.')
    return str(p)

def _sources(store,cfg):
    folder,reports,cas=folders(store)
    found={}
    warnings=[]
    if not folder.exists():
        try:folder.mkdir(exist_ok=True)
        except OSError:warnings.append('계근 자료 폴더를 만들 수 없습니다.')
    def add(p,priority):
        if _valid_file(p) and p.is_file() and p.resolve()==p.absolute():
            found[p]=max(priority,found.get(p,0))
    for base,priority in [(reports,0),(cas,1),(cas/'Bin',1),(folder,2)]+([(Path(cfg['path']),3)] if cfg.get('path') else []):
        try:
            if not base.exists() or base.resolve()!=base.absolute():
                if priority==3:warnings.append('연결 경로가 없습니다. 자료 위치를 확인해 주세요.')
                continue
            if not base.is_dir():
                add(base,priority)
                continue
            for p in sorted(base.iterdir(),key=lambda p:p.name.casefold()):
                if not _valid_file(p):continue
                name=''.join(p.stem.split())
                if priority==0 and not any(k in name for k in ('원재료입고','원료입고','원료재고','원재료재고','차량계량데이타','원료계근')):continue
                if priority==1 and not any(k in name.lower() for k in ('report','계량','계근','재고','입고','잔량')):continue
                add(p,priority)
        except OSError:warnings.append(base.name+' · 자료 폴더를 열 수 없습니다.')
    if len(found)>500:
        raise ValueError('자동 연결 대상이 500개를 넘습니다. 원료 자료가 있는 하위 폴더를 지정해 주세요.')
    return found,warnings

def _open(store):
    base=location(store)
    base.mkdir(parents=True,exist_ok=True)
    path=base/'snapshots.db'
    if path.resolve()!=path.absolute():raise ValueError('계근 저장 경로를 확인해 주세요.')
    con=sqlite3.connect(str(path),timeout=6)
    con.executescript('''
    CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, stamp TEXT, priority INTEGER, payload BLOB);
    CREATE TABLE IF NOT EXISTS history(day TEXT, at TEXT, before_g INTEGER, after_g INTEGER, source TEXT);
    CREATE TABLE IF NOT EXISTS daily(day TEXT PRIMARY KEY, grams INTEGER, source TEXT, closed INTEGER);
    CREATE TABLE IF NOT EXISTS status(id INTEGER PRIMARY KEY, payload TEXT);
    ''')
    return con

def _stamp(p,unit):
    s=p.stat()
    return str(s.st_mtime_ns)+':'+str(s.st_size)+':'+unit

def _parse(p,unit):
    from . import cas_tickets331,cas_stock331
    if not 0<p.stat().st_size<=64*1024*1024:raise ValueError('파일 크기 확인')
    if p.suffix.lower()=='.xlsx':
        with zipfile.ZipFile(p) as x:
            if sum(item.file_size for item in x.infolist())>192*1024*1024:
                raise ValueError('엑셀 압축 크기 확인')
    data=cas_tickets331.parse(p)
    stock=cas_stock331.parse(p,unit) if not data['recognized'] or p.suffix.lower()!='.csv' else {}
    if any('읽기 중단' in m for m in data['warnings']) or any('파일 읽기 실패' in m for m in stock.get('warnings',[])):
        raise ValueError('계근 자료 저장 중')
    if data['recognized'] or stock.get('recognized'):
        warnings=[]
        if data['recognized'] and data['rows']:warnings+=data['warnings']
        if stock.get('recognized'):warnings+=stock['warnings']
        return dict(kind='ticket' if data['recognized'] else 'stock',
                    rows=data['rows']+(stock.get('rows',0) if stock.get('recognized') else 0),
                    stocks=stock.get('stocks',[]),warnings=warnings,
                    tickets=data['tickets'],excluded=data['excluded'],rejected=data['rejected'],
                    auditComplete=data['auditComplete'],ticketRows=data['rows'])
    return dict(kind='',rows=0,stocks=[],warnings=[],tickets=[],excluded=0)

def _decode(b):
    import zlib
    return json.loads(zlib.decompress(b))
def _encode(data):
    import zlib
    return zlib.compress(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode(),2)
def _state(con):
    row=con.execute('SELECT payload FROM status WHERE id=1').fetchone()
    return json.loads(row[0]) if row else {}
def _summarize(con,warnings,today,audit=None):
    # A user-selected source takes priority over the historical workbook.
    # Equally ranked conflicting slips are held rather than added twice.
    picks={}
    db=False            # 4.0.5: 계근 DB를 읽고 있으면 전표는 DB 기준, 내보낸 파일에서는 재고만 쓴다
    conflicts=set()
    stocks={}
    stock_conflicts=set()
    sources=[]
    copies=0
    corrected=set()
    reasons=Counter()
    blocked={}
    observed=0
    complete=True
    def reject(row,reason):
        reasons[(row.get('date',''),row.get('company',''),reason)]+=1
    for path,priority,blob in con.execute("SELECT path, priority, payload FROM files WHERE stamp NOT LIKE 'pending:%' ORDER BY priority DESC, path"):
        p=Path(path)
        report=_decode(blob)
        if not report.get('kind'):
            if priority>=2:warnings.append(p.name+' · 계근 또는 원료재고 열 확인 필요')
            continue
        warnings.extend(p.name+' · '+str(w) for w in report['warnings'][:4])
        if not report['rows'] and priority<2:continue
        if db and report['kind']=='ticket' and priority<4:
            sources.append(dict(name=p.name,rows=report['rows'],day=max((r['date'] for r in report['tickets']),default=''),kind='ticket-db',excluded=report['rows']))
            continue
        if priority>=4 and report['kind']=='ticket':db=True
        rows=report['tickets'] or report['stocks']
        sources.append(dict(name=p.name,rows=report['rows'],day=max((r['date'] for r in rows),default=''),kind=report['kind'],excluded=report['excluded']))
        if report['kind']=='ticket':
            rejected=report.get('rejected',[])
            observed+=report.get('ticketRows',report['rows'])
            complete=complete and report.get('auditComplete') is True
            for r in rejected:
                reject(r,r['reason'])
                # A newer cancellation or withheld correction must not leave the
                # same slip active in a lower-priority export.
                if r.get('key') and r['reason']!='other_group':
                    blocked.setdefault(r['key'],priority)
        for t in report['tickets']:
            if t['date']>today:
                reject(t,'planned')
                warnings.append('기준일 이후 전표는 합계에서 보류했습니다.')
                continue
            key=t['key']
            if key in picks:
                prev=picks[key]
                if any(prev[f]!=t[f] for f in ('date','grams','company','group','item','time')):
                    if prev['priority']==priority:
                        conflicts.add(key)
                        reject(t,'conflict')
                    else:
                        corrected.add(key)
                        reject(t,'superseded')
                else:
                    copies+=1
                    reject(t,'duplicate')
                continue
            picks[key]=dict(t,source=p.name+(' · 이전 저장분' if t.get('archived') else ''),priority=priority)
        for row in report['stocks']:
            day=row['date']
            if day>today:
                warnings.append('기준일 이후 재고는 보류했습니다.')
                continue
            if day in stocks:
                if priority==stocks[day]['priority'] and (stocks[day]['grams'],stocks[day]['closed'])!=(row['grams'],row['closed']):
                    stock_conflicts.add(day)
                continue
            stocks[day]=dict(row,source=p.name+(' · 이전 저장분' if row.get('archived') else ''),priority=priority)
    if copies:warnings.append(f'겹치는 전표 {copies:,}건은 한 번만 반영했습니다.')
    if corrected:warnings.append(f'동일 전표 변경 {len(corrected):,}건은 연결한 원본을 우선했습니다.')
    if conflicts:warnings.append(f'원본 간 값이 다른 전표 {len(conflicts):,}건 보류')
    if stock_conflicts:warnings.append('서로 다른 재고가 있는 날짜 보류 · '+', '.join(sorted(stock_conflicts)[-5:]))
    for day in stock_conflicts:stocks.pop(day,None)
    for key in conflicts:reject(picks.pop(key),'conflict')
    for key,level in blocked.items():
        if key in picks and picks[key]['priority']<=level:
            reject(picks.pop(key),'conflict')
    if audit is not None:
        complete=bool(complete and observed==len(picks)+sum(reasons.values()))
        provisional=sum(t.get('verified') is not True for t in picks.values())
        audit.update(version=1,rows=observed,accepted=len(picks),complete=complete,
                     verified=bool(complete and picks and not provisional),provisional=provisional,
                     excluded=[dict(date=d,company=c,reason=r,count=n) for (d,c,r),n in sorted(reasons.items())])
    return sorted(picks.values(),key=lambda t:(t['date'],t['time'],t['row']),reverse=True),stocks,sources

def _carry(previous,current):
    # Daily reports are often saved over the same file every morning. Only
    # retain dates before the newly issued period. Never add two versions of a day.
    for key in ('tickets','stocks'):
        rows=current[key]
        older=previous[key]
        dates=[t['date'] for t in rows]
        if key=='tickets':
            dates.extend(t['date'] for t in current.get('rejected',[]) if t.get('date'))
        if dates and (older or key=='tickets' and previous.get('rejected')):
            lo=min(dates)
            keep=[t for t in older if t['date']<lo]
            for t in keep:t['archived']=True
            current[key]=rows+keep
            if key=='tickets':
                skipped=[t for t in previous.get('rejected',[]) if t.get('date') and t['date']<lo]
                current.setdefault('rejected',[]).extend(skipped)
                current['ticketRows']=current.get('ticketRows',len(rows))+len(keep)+len(skipped)
                if (keep or skipped) and previous.get('auditComplete') is not True:
                    current['auditComplete']=False
    return current

def _refresh(store,clock,force):
    cfg=read_config(store)
    paths,warnings=_sources(store,cfg)
    today=clock.date().isoformat()
    phase=today+(' AM' if clock.hour<9 else ' PM')
    at=clock.strftime('%Y-%m-%d %H:%M:%S')
    with closing(_open(store)) as con,con:
        old=_state(con)
        recheck=force or old.get('phase')!=phase or old.get('ticketAuditVersion')!=1
        before={k:(v,r) for k,v,r in con.execute('SELECT path,stamp,priority FROM files')}
        stale=set(before)-{str(p) for p in paths}-{DB_NAME}
        changed=any(not before[name][0].startswith('pending:') for name in stale) or recheck
        # A spreadsheet saved by atomic rename may disappear briefly. Retain its
        # last complete payload for rollover, but never count it as a current input.
        for name in stale:
            if before[name][1]!=3 or old.get('path')==cfg.get('path'):
                warnings.append(Path(name).name+' · 연결된 파일이 없어 현재 집계에서 보류했습니다.')
            if before[name][1]==3 and old.get('path')!=cfg.get('path'):
                con.execute('DELETE FROM files WHERE path=?',(name,))
            elif not before[name][0].startswith('pending:'):
                con.execute('UPDATE files SET stamp=? WHERE path=?',('pending:'+before[name][0].split(':')[-1],name))
        for p,prio in paths.items():
            unit=cfg.get('unit','auto') if prio==3 else 'auto'
            try:
                stamp=_stamp(p,unit)
                if not recheck and before.get(str(p))==(stamp,prio):continue
                record=_parse(p,unit)
                if stamp!=_stamp(p,unit):raise OSError('변경 중')
                if str(p) in before and before[str(p)][0].split(':')[-1]==unit:
                    previous=con.execute('SELECT payload FROM files WHERE path=?',(str(p),)).fetchone()
                    if previous:
                        last=_decode(previous[0])
                        if not record.get('rows') and last.get('rows'):
                            raise ValueError('기존 원본이 비어 있음')
                        record=_carry(last,record)
                con.execute('INSERT OR REPLACE INTO files VALUES(?,?,?,?)',(str(p),stamp,prio,_encode(record)))
                changed=True
            except Exception as e:
                warnings.append(p.name+' · 읽기 실패, 다시 확인 예정 ('+type(e).__name__+')')
                if str(p) in before:
                    con.execute('UPDATE files SET stamp=? WHERE path=?',('pending:'+before[str(p)][0].split(':')[-1],str(p)))
                changed=True
        try:
            from . import cas_db405
            rec=cas_db405.record(store)
        except Exception as e:
            rec=None
            warnings.append('계근 DB 기록 읽기 실패 ('+type(e).__name__+')')
        if rec and before.get(DB_NAME,('',0))[0]!=rec['stamp']:
            con.execute('INSERT OR REPLACE INTO files VALUES(?,?,?,?)',(DB_NAME,rec['stamp'],4,_encode(rec['payload'])))
            changed=True
        elif not rec and DB_NAME in before:
            con.execute('DELETE FROM files WHERE path=?',(DB_NAME,))
            changed=True
        if changed:
            audit={}
            tickets,stocks,sources=_summarize(con,warnings,today,audit)
            if any(any(term in w for term in ('읽기 실패','자료 폴더를 열 수 없','연결 경로가 없','연결된 파일이 없어','계근 또는 원료재고 열 확인')) for w in warnings):
                audit['complete']=False
                audit['verified']=False
            for day,r in stocks.items():
                prior=con.execute('SELECT grams FROM daily WHERE day=?',(day,)).fetchone()
                if prior and prior[0]!=r['grams']:
                    con.execute('INSERT INTO history VALUES(?,?,?,?,?)',(day,at,prior[0],r['grams'],r['source']))
                con.execute('INSERT OR REPLACE INTO daily VALUES(?,?,?,?)',(day,r['grams'],r['source'],int(r['closed'])))
            con.execute('CREATE TABLE IF NOT EXISTS current(id INTEGER PRIMARY KEY, payload BLOB)')
            con.execute('INSERT OR REPLACE INTO current VALUES(1,?)',(_encode(dict(tickets=tickets,stocks=stocks,sources=sources,ticketAudit=audit)),))
            old=dict(phase=phase,parsed=at,ticketAuditVersion=1,issues=list(dict.fromkeys(warnings))[:20])
        old.update(checked=at,folder=str(folders(store)[0]),path=cfg.get('path',''),unit=cfg.get('unit','auto'),
                   scanIssues=list(dict.fromkeys(warnings))[:20] if not changed else [])
        con.execute('INSERT OR REPLACE INTO status VALUES(1,?)',(json.dumps(old,ensure_ascii=False),))

def tick(store,force=False,clock=None):
    if not _SCAN.acquire(blocking=False):return False
    try:
        try:
            from . import cas_db405
            cas_db405.tick(store,force=force)      # 4.0.5: 계근 DB 새 전표(4.0.8부터 1분 간격, 연결 전이면 건너뜀)
        except Exception as e:
            care33.report(store,'worker',e)
        _refresh(store,clock or now(),force)
        return True
    finally:_SCAN.release()
def background(store):
    try:tick(store)
    except Exception as e:
        care33.report(store,'worker',e)
        print('계근 파일 확인 보류',type(e).__name__)
def action(store,j):
    if not isinstance(j,dict):raise ValueError('계근 요청 형식을 확인해 주세요.')
    if j.get('action')=='config':
        unit=j.get('unit','auto')
        if unit not in ('auto','t','kg'):raise ValueError('지원하지 않는 단위입니다.')
        cfg=dict(path=_path(j.get('path')),unit=unit)
        with _SCAN:
            old=read_config(store)
            dest=location(store)/'source.json'
            care33._save(dest,cfg)
            try:_refresh(store,now(),True)
            except Exception:
                care33._save(dest,old)
                raise
        return dict(ok=True)
    if j.get('action')=='refresh':return dict(ok=tick(store,True))
    raise ValueError('지원하지 않는 계근 요청입니다.')


def tons(grams):
    return None if grams is None else grams/1000000
def _day(value):
    try:return dt.date.fromisoformat(value).isoformat()
    except (TypeError,ValueError):raise ValueError('날짜를 확인하세요.')

def snapshot(store,query,*,full=False,clock=None):
    clock=clock or now()
    today=clock.date().isoformat()
    yesterday=(clock.date()-dt.timedelta(days=1)).isoformat()
    with closing(_open(store)) as con:
        status=_state(con)
        if not status and not _SCAN.locked():
            tick(store,clock=clock)
            status=_state(con)
        snap=con.execute('SELECT payload FROM current WHERE id=1').fetchone() if status else None
        data=_decode(snap[0]) if snap else dict(tickets=[],stocks={},sources=[])
        revisions=[dict(date=day,at=at,before=tons(a),after=tons(b),source=source) for day,at,a,b,source in
                   con.execute('SELECT day,at,before_g,after_g,source FROM history ORDER BY rowid DESC LIMIT ?',(-1 if full else 20,))]
    tickets=data['tickets']
    stocks=data['stocks']
    latest=tickets[0]['date'] if tickets else ''
    first=tickets[-1]['date'] if tickets else ''
    all_days=query.get('from')=='all'
    a=min([first or today,*stocks]) if all_days else _day(query.get('from') or latest or today)
    b=max([latest or max(stocks,default=today),*stocks]) if all_days else _day(query.get('to') or a)
    if a>b:raise ValueError('조회 시작일이 종료일보다 늦습니다.')
    keyword=str(query.get('q') or '').strip()[:120]
    match=''.join(keyword.casefold().split())
    companies={}
    days={}
    all_totals=Counter()
    rows=[]
    total=count=0
    for t in tickets:
        d=t['date']
        g=t['grams']
        all_totals[d]+=g
        if not a<=d<=b or match not in ''.join(t['company'].casefold().split()):continue
        count+=1
        total+=g
        item=companies.setdefault(t['company'],dict(name=t['company'],count=0,grams=0,last=d+' '+t['time']))
        item['count']+=1
        item['grams']+=g
        perday=days.setdefault(d,dict(date=d,count=0,grams=0))
        perday['count']+=1
        perday['grams']+=g
        if full or len(rows)<30:
            rows.append(dict(date=d,time=t['time'],company=t['company'],item=t['item'],group=t['group'],tons=tons(g),
                             source=t['source'],sheet=t['sheet'],row=t['row']))
    company_rows=sorted(companies.values(),key=lambda c:(-c['grams'],c['name']))
    day_rows=[days[d] for d in sorted(days)]
    for item in company_rows+day_rows:item['tons']=tons(item.pop('grams'))
    # 4.0.11: 원료 재고 대신 원재료(나무) 누적 입고 — 이번 달·올해·작년 같은 기간, 미이용·연료용 나눔
    month0=today[:8]+'01';year0=today[:4]+'-01-01'
    ly=str(int(today[:4])-1);ly_to=ly+today[4:]
    acc=Counter()
    for t in tickets:
        d=t['date'];g=t['grams'];fuel=str(t.get('group') or '').startswith('연료용')
        if d[:4]==today[:4]and d<=today:
            acc['year']+=g;acc['yearFuel' if fuel else 'yearWood']+=g
            if d>=month0:acc['month']+=g;acc['monthFuel' if fuel else 'monthWood']+=g
        elif ly+'-01-01'<=d<=ly_to:acc['lastYear']+=g
    stockday=max(stocks,default='')
    stock=stocks.get(stockday,{})
    prior=stocks.get(yesterday,{})
    warnings=list(dict.fromkeys(status.get('issues',[])+status.get('scanIssues',[])))
    if not latest:warnings.append('인식한 원료 입고 전표가 없습니다.')
    if latest and latest<today:warnings.append(f'입고 자료는 {latest} {tickets[0]["time"]}까지입니다. 이후 입고량은 미확인입니다.')
    db_mode=any(x.get('name')==DB_NAME for x in data['sources'])
    if db_mode:pass                                     # 4.0.11: 계근 DB 기준이면 재고 파일 안내를 띄우지 않는다(재고는 원재료 입고 누계로 봄)
    elif not prior:warnings.append('전일 원료 재고 자료가 없습니다. 입고량으로 잔량을 계산하지 않습니다.')
    elif not prior['closed']:warnings.append('전일 재고는 원본에 마감 확정 표시가 없어 잠정 수치입니다.')
    if status.get('checked','') and status['checked']< (clock-dt.timedelta(minutes=3)).strftime('%Y-%m-%d %H:%M:%S'):
        warnings.append('마지막 자료 확인 후 3분 이상 지났습니다. 새로 읽어 주세요.')
    result=dict(today=today,yesterday=yesterday,latest=latest,first=first,to=b,checked=status.get('checked',''),
                lastTicket=(latest+' '+tickets[0]['time'] if tickets else ''),
                todayT=tons(all_totals.get(today)),yesterdayT=tons(all_totals.get(yesterday)),
                month0=month0,year0=year0,monthT=tons(acc['month']),monthWoodT=tons(acc['monthWood']),monthFuelT=tons(acc['monthFuel']),
                yearT=tons(acc['year']),yearWoodT=tons(acc['yearWood']),yearFuelT=tons(acc['yearFuel']),lastYearT=tons(acc['lastYear']) if acc['lastYear'] else None,
                stockDay=stockday,stockT=tons(stock.get('grams')),stockSource=stock.get('source',''),
                closeT=tons(prior.get('grams')),closed=bool(prior.get('closed')),stockClosed=bool(stock.get('closed')),
                totalT=tons(total) if count else None,count=count,companies=company_rows,days=day_rows,
                tickets=rows,revisions=revisions,folder=status.get('folder',str(folders(store)[0])),
                path=status.get('path',''),unit=status.get('unit','auto'),sources=data['sources'],warnings=warnings,
                busy=_SCAN.locked(),dailySync=bool(settings.load(store)['ui']['dailySync']),
                mode='db' if db_mode else 'file',q=keyword)
    try:
        from . import cas_db405
        result['db']=cas_db405.status(store)
    except Exception:
        result['db']=dict(configured=False,state='상태 확인 실패')
    result['from']=a
    if full:result['stocks']=[stocks[d] for d in sorted(stocks,reverse=True) if a<=d<=b or all_days]
    return result

def workbook(data):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from decimal import Decimal
    from openpyxl.utils import get_column_letter
    wb=Workbook()
    wb.remove(wb.active)
    def table(title,header,widths,lines,numeric=(),totals=(),money=()):
        sh=wb.create_sheet(title)
        sh.sheet_view.showGridLines=False
        ncols=len(header)
        sh.append([title+'    '+data['from']+' ~ '+data['to']])
        sh.merge_cells(start_row=1,start_column=1,end_row=1,end_column=ncols)
        sh.append(['원본 확인 '+data['checked']+'    '+('거래처 '+data['q'] if data['q'] and title in ('거래처별 입고','거래처별 월간 입고','일별 입고','계근 전표') else '계근 저장 자료')])
        sh.merge_cells(start_row=2,start_column=1,end_row=2,end_column=ncols)
        sh.append(header)
        for line in lines:sh.append(list(line))
        end=sh.max_row
        if totals and end>3:
            sh.append(['합계']+[None]*(ncols-1))
            for c in totals:
                letter=get_column_letter(c)
                sh.cell(end+1,c,f'=SUM({letter}4:{letter}{end})')
        sh.freeze_panes='A4'
        sh.auto_filter.ref=f'A3:{get_column_letter(ncols)}{end}'
        sh.print_title_rows='1:3'
        sh.sheet_properties.tabColor='137779' if title in ('일별 입고','원료 재고') else '234A73'
        sh.sheet_properties.pageSetUpPr.fitToPage=True
        sh.page_setup.orientation='landscape' if ncols>=6 else 'portrait'
        sh.page_setup.paperSize=sh.PAPERSIZE_A4
        sh.page_setup.fitToWidth=1
        sh.page_setup.fitToHeight=0
        for col,width in enumerate(widths,1):sh.column_dimensions[get_column_letter(col)].width=width
        for idx,row in enumerate(sh,1):
            footer=idx>end
            sh.row_dimensions[idx].height=31 if idx==1 else 23
            if title=='자료 확인' and idx>=4:
                # Allow space for the four referenced source rows in a warning.
                length=sum(2 if ord(ch)>127 else 1 for ch in str(row[1].value or ''))
                sh.row_dimensions[idx].height=min(355,max(36,19*((length+77)//78)))
            for cell in row:
                j=cell.column
                if idx>=4 and not footer and isinstance(cell.value,str):
                    cell.data_type='s'
                packed=idx in (1,3) or footer
                color='193555' if idx==1 else '26737A' if idx==3 else 'D9F0F0' if footer else 'F0F5FA' if idx%2==0 else 'FFFFFF'
                cell.fill=PatternFill('solid',fgColor=color)
                cell.font=Font(name='맑은 고딕',size=15 if idx==1 else 11,bold=packed,
                               color='FFFFFF' if idx in (1,3) else ('165462' if footer else '1A324B'))
                cell.alignment=Alignment(vertical='center',horizontal=('left' if idx<3 else 'center' if idx==3 else
                    'right' if j in numeric else 'left' if title=='자료 확인' or widths[j-1]>30 else 'center'),
                    shrink_to_fit=title!='자료 확인',wrap_text=title=='자료 확인')
                if idx>=4 and j in numeric:cell.number_format='#,##0.00' if j in money else '#,##0'
        return sh
    table('거래처별 입고',['거래처','전표 수','실중량 (t)','마지막 계근'],[32,15,21,26],
          ((v['name'],v['count'],v['tons'],v['last']) for v in data['companies']),(2,3),(2,3),(3,))
    month={}
    for t in data['tickets']:
        key=(t['date'][:7],t['company'])
        item=month.setdefault(key,[0,Decimal(0)])
        item[0]+=1
        item[1]+=Decimal(str(t['tons']))
    table('거래처별 월간 입고',['계량월','거래처','전표 수','실중량 (t)'],[16,34,15,21],
          ((d,name,n,q) for (d,name),(n,q) in sorted(month.items(),key=lambda it:(it[0][0],-it[1][1],it[0][1]))),(3,4),(3,4),(4,))
    table('일별 입고',['계량일자','전표 수','실중량 (t)'],[29,21,24],
          ((v['date'],v['count'],v['tons']) for v in data['days']),(2,3),(2,3),(3,))
    table('계근 전표',['계량일자','2차 시각','거래처','분류','품목','실중량 (t)','파일','시트','행'],[17,13,25,16,22,17,55,17,9],
          ((t['date'],t['time'],t['company'],t['group'],t['item'],t['tons'],t['source'],t['sheet'],t['row']) for t in data['tickets']),(6,9),(6,),(6,))
    table('원료 재고',['기준일','잔량 (t)','원본 마감','파일','시트','행'],[16,19,14,56,18,10],
          ((s['date'],tons(s['grams']),'확정' if s['closed'] else '미확인',s['source'],s['sheet'],s['row']) for s in data['stocks']),(2,6),(),(2,))
    table('재고 수정 이력',['기준일','확인 시각','이전 (t)','변경 (t)','자료'],[16,25,17,17,50],
          ((s['date'],s['at'],s['before'],s['after'],s['source']) for s in data['revisions']
           if data['from']<=s['date']<=data['to']),(3,4),(),(3,4))
    table('자료 확인',['구분','내용'],[18,100],
          [('범위','원료 재고는 공장 전체 값입니다. 거래처 검색은 입고 전표에만 적용합니다.'),
           ('입고 기준','원료 도착분의 1차 중량에서 2차 중량과 감량을 빼서 실중량과 일치하는 전표만 집계합니다.'),
           ('입고 합계',f"{data['count']:,}건   {data['totalT']:,.2f} t" if data['count'] else '대상 자료 없음')]+
          [('자료',s['name']+'    '+str(s['rows'])+'행') for s in data['sources']]+[('확인 필요',w) for w in data['warnings']])
    out=io.BytesIO()
    wb.save(out)
    return out.getvalue()
