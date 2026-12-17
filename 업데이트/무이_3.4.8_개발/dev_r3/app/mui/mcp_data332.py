"""통합관리의 읽기 전용 도구. 계근 자료는 저장한 자료로만 집계한다."""
import datetime as dt
import hashlib
import json
import re
import sqlite3
import unicodedata
import zlib
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from . import cas331

_KST = dt.timezone(dt.timedelta(hours=9))
_ACTIVE = {'정상', '정상입고', '입고', '입고완료', '확정', '마감', '완료', 'ok', 'normal', 'confirmed', 'received', 'closed'}
_STATUSES = (('취소', ('취소', 'cancel', 'void')), ('예정', ('예정', 'planned', 'pending', '예약', '대기')),
             ('반품', ('반품', '반송', 'return')), ('중복 의심', ('중복', 'duplicate')), ('미연결', ('미연결', 'unlinked')))
_DAY = re.compile(r'\d{4}-\d{2}-\d{2}')
_TIME = re.compile(r'\d\d:\d\d(?::\d\d)?')
_NAME = re.compile(r'[가-힣a-zA-Z0-9㈜()（）&+. ·,_㈔\-]{1,120}')
_ERRORS = (OSError, ValueError, TypeError, OverflowError, KeyError, sqlite3.Error, zlib.error, RecursionError, AttributeError)


def _now():
    return dt.datetime.now(_KST)


def _date(value):
    if not isinstance(value,str) or not _DAY.fullmatch(value):
        raise ValueError()
    return dt.date.fromisoformat(value).isoformat()


def _clock(value):
    if isinstance(value,str) and _TIME.fullmatch(value):
        return dt.time.fromisoformat(value).isoformat(timespec='seconds')
    return ''


def _read(store):
    # cas331._open, snapshot, tick, settings.load는 읽기에도 초기화나 파일 쓰기가 가능하다.
    p = cas331.location(store if isinstance(store,(str,Path)) else store.root) / 'snapshots.db'
    if not p.is_file() or p.resolve()!=p.absolute() or p.is_symlink():
        raise ValueError()
    if any(Path(str(p)+x).exists() for x in ('-wal','-journal','-shm')):
        raise ValueError()
    with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('BEGIN')
        status = db.execute('SELECT payload FROM status WHERE id=1').fetchone()
        row = db.execute('SELECT payload FROM current WHERE id=1').fetchone()
        if not status or not row or not row[0]:
            raise ValueError()
        state = json.loads(status[0])
        # 대량·손상 사본이 프로세스 전체 메모리를 차지하지 않도록 제한한다.
        decoder=zlib.decompressobj()
        data=decoder.decompress(row[0],64*1024*1024)
        if not decoder.eof or decoder.unused_data:
            raise ValueError()
        cur=json.loads(data)
    if not isinstance(cur.get('tickets'),list) or not isinstance(cur.get('stocks'),dict):
        raise ValueError()
    checked=dt.datetime.fromisoformat(state['checked'])
    checked=checked.astimezone(_KST) if checked.tzinfo else checked.replace(tzinfo=_KST)
    return state,cur,checked


def _name(row):
    text=row.get('company')
    if not isinstance(text,str) or text!=text.strip() or not _NAME.fullmatch(text):
        return ''
    if text in ('미연결','미확인','미등록','미지정','전체','전체 업체','-','없음'):
        return ''
    return text


def _fold(value):
    return ''.join(unicodedata.normalize('NFKC',value).casefold().split())


def _approved(rows):
    names=defaultdict(set)
    entity_ids=defaultdict(set)
    for row in rows:
        n=_name(row)
        if not n or row.get('linked') is False or row.get('approved') is False:
            continue
        names[_fold(n)].add(n)
        ident=row.get('companyId') or row.get('supplierId')
        if ident is not None:
            entity_ids[n].add(str(ident))
    return {n for group in names.values() if len(group)==1 for n in group if len(entity_ids[n])<=1}


def companies(store):
    """이미 집계 사본에 등록된 정규 표기만 제공한다. 부분 일치와 유사명 자동 치환을 하지 않는다."""
    try:
        return sorted(_approved(_read(store)[1]['tickets']))
    except _ERRORS:
        return []



def info(store):
    """설정 화면에서 쓰는 자료 기준 시각 및 확인 가능한 거래처 목록."""
    try:
        _,cur,checked=_read(store)
        return dict(status='ok', checked=checked.strftime('%Y-%m-%d %H:%M:%S'),
                    lastTicket=max((_ticket_time(t) for t in cur['tickets']),default=''),
                    stockDay=max((_date(k) for k in cur['stocks']),default=''),
                    companies=sorted(_approved(cur['tickets'])))
    except _ERRORS:
        return dict(status='unavailable',checked='',lastTicket='',stockDay='',companies=[])


_AUDIT_REASONS = {
    'cancelled':'취소', 'planned':'예정', 'returned':'반품', 'unlinked':'미연결',
    'duplicate':'중복 의심', 'unknown':'판정 미확인', 'outbound':'2차 중량 초과',
    'other_group':'타 분류', 'invalid_weight':'중량 미확인', 'conflict':'수치 충돌',
    'superseded':'교체 전표'
}


def _exclusions(cur,out,start,end,company,excluded):
    audit=cur.get('ticketAudit')
    if isinstance(audit,dict) and audit.get('version')==1 and isinstance(audit.get('excluded'),list):
        unassigned=Counter()
        for row in audit['excluded']:
            n=row['count']
            if type(n) is not int or n<1:
                raise ValueError()
            reason=_AUDIT_REASONS.get(row.get('reason'),'판정 미확인')
            try:
                d=_date(row.get('date'))
            except ValueError:
                d=''
            if d and not start<=d<=end:
                continue
            if company and row.get('company') and row['company']!=company:
                continue
            if not d or (company and not row.get('company')):
                unassigned[reason]+=n
            else:
                excluded[reason]+=n
        out['unassignedExcluded']=dict(unassigned)
        observed=audit.get('rows')
        accounted=len(cur['tickets'])+sum(item['count'] for item in audit['excluded'])
        gap=observed-accounted if type(observed) is int else 0
        out['partial'] |= bool(unassigned or gap or audit.get('complete') is not True
                              or audit.get('accepted')!=len(cur['tickets']))
        return max(0,gap)
    return sum(src['excluded'] for src in cur.get('sources',[]) if src.get('kind')=='ticket'
               and type(src.get('excluded')) is int and src['excluded']>0)


def _base(status='unavailable',message='저장된 계근 집계 사본을 읽지 못했습니다.'):
    return dict(status=status,grams=None,count=None,checked='',lastTicket='',stockDay='',closed=None,
                excluded={},evidence=[],days=[],message=message,partial=False,stale=False,unclassifiedSourceCount=0,unassignedExcluded={},
                checkedStale=False,rangeStale=False)


def _result(out,status,msg):
    out['status']=status
    out['message']=msg
    if out['checkedStale']:
        out['message']+=' 마지막 자료 검사 후 3분이 지났거나 검사 시각이 올바르지 않습니다.'
    if out['rangeStale']:
        out['message']+=' 조회 종료일까지의 입고 전표가 없습니다.'
    return out


def _id(kind,*values):
    # 근거 ID에는 차량·이름·원본 경로·비고를 넣지 않는다.
    payload=json.dumps(values,separators=(',',':'),ensure_ascii=True).encode('ascii')
    return 'CAS-'+kind+'-'+hashlib.sha256(payload).hexdigest()[:20]


def _ticket_time(row):
    try:
        day=_date(row.get('date'))
        clock=_clock(row.get('time'))
        return day+' '+clock if clock else ''
    except ValueError:
        return ''


def _reason(t, approved):
    state=str(t.get('status') or '').strip().lower()
    text=''.join(str(t.get(key,'')).lower() for key in ('status','item','note','remark','reason','비고'))
    for reason,words in _STATUSES:
        if any(w in text for w in words):
            return reason
    for flag,reason in (('cancelled','취소'),('canceled','취소'),('planned','예정'),('returned','반품'),('duplicate','중복 의심')):
        if t.get(flag):
            return reason
    if t.get('linked') is False or t.get('approved') is False or _name(t) not in approved:
        return '미연결'
    if type(t.get('grams')) is not int or t['grams']<=0:
        return '중량 미확인'
    if not isinstance(t.get('key'),str) or not t['key']:
        return '미연결'
    if not _ticket_time(t):
        return '시각 미확인'
    if t.get('verified') is False:
        return '기존 산식 검산' if t.get('verification') in ('missing_status','time_order') else '상태 미확인'
    if t.get('verified') is True and not state:
        return ''
    if state:
        return '' if state in _ACTIVE else '상태 미확인'
    # 3.3.1 사본은 순중량 산식·대분류·전표키 검사를 통과한 행만 보유한다.
    # 원본 취소/예정 플래그는 이 사본에서 복원할 수 없어 '잠정'으로만 합산한다.
    if ('status' not in t and re.fullmatch('[a-f0-9]{64}',t['key']) and
            t.get('group') in ('미이용','연료용','연료용펠릿') and t.get('item')
            and t.get('sheet') and t.get('row') and t.get('source') and type(t.get('priority')) is int):
        return '기존 산식 검산'
    return '상태 미확인'


def _receipts(cur, out, start, end, company, issues):
    rows=cur['tickets']
    approved=_approved(rows)
    if company and company not in approved:
        return _result(out,'ambiguous','정확한 거래처명을 선택하세요. 약칭·동명·미등록 업체는 자동으로 합치지 않습니다.')
    out.update(start=start,end=end)
    dates=[]
    groups=defaultdict(list)
    excluded=Counter()
    provisional=set()
    for t in rows:
        try:
            day=_date(t.get('date'))
        except ValueError:
            out['partial']=True
            continue
        dates.append(day)
        if not start<=day<=end:
            continue
        key=t.get('key')
        if not isinstance(key,str) or not key:
            if not company or t.get('company')==company:
                excluded['미연결']+=1
            continue
        groups[key].append(t)
    grams=count=0
    by_day={}
    keys=[]
    for key, group in groups.items():
        matching=[r for r in group if not company or r.get('company')==company]
        if not matching:
            continue
        t=matching[0]
        fields=('date','time','company','companyId','grams','status','item','group','note','remark','reason',
                'linked','approved','cancelled','canceled','planned','returned','duplicate')
        if any(any(r.get(k)!=t.get(k) for k in fields) for r in group):
            excluded['중복 의심']+=len(matching)
            continue
        if len(matching)>1:
            excluded['중복 의심']+=len(matching)-1
        reason=_reason(t,approved)
        if reason=='기존 산식 검산':
            provisional.add(t.get('verification','legacy'))
        elif reason:
            excluded[reason]+=1
            continue
        grams+=t['grams']
        count+=1
        point=by_day.setdefault(t['date'],dict(date=t['date'],count=0,grams=0))
        point['count']+=1
        point['grams']+=t['grams']
        keys.append((key,t['grams']))
    skipped=_exclusions(cur,out,start,end,company,excluded)
    out['unclassifiedSourceCount']=skipped
    out['excluded']=dict(excluded)
    out['partial'] |= bool(provisional or skipped or issues or (dates and min(dates)>start)
                           or any(k not in ('취소','예정','반품') for k in excluded))
    if dates and max(dates)<end:
        out['rangeStale']=True
        out['stale']=True
    notes=[]
    if provisional & {'legacy','missing_status'}:
        notes.append('상태 열이 없거나 보존되지 않아 산식 검산분을 잠정 집계했습니다. 취소·예정 여부는 추가 확인이 필요합니다.')
    if 'time_order' in provisional:
        notes.append('계량 시각 순서가 불분명한 전표를 원본 계량일 기준으로 잠정 집계했습니다.')
    if out['partial'] and not provisional:
        notes.append('누락 또는 판정 보류가 있어 확인된 범위만 집계했습니다.')
    if issues and not provisional:
        notes.append('계근 집계 원본에 확인 사항이 있습니다.')
    if dates and min(dates)>start:
        notes.append('조회 시작일보다 첫 입고 자료가 늦습니다.')
    if count:
        # 일별 근거는 기간 합계와 동일하게 필터·중복·제외 판정을 통과한 행만 사용한다.
        days=[by_day[d] for d in sorted(by_day)]
        if sum(x['count'] for x in days)!=count or sum(x['grams'] for x in days)!=grams:
            return _result(out,'unavailable','일별 입고량과 기간 총계가 일치하지 않아 결과를 보류했습니다.')
        out.update(grams=grams,count=count,days=days,evidence=[_id('R',start,end,sorted(keys))])
        status='stale' if out['stale'] else ('partial' if out['partial'] else 'ok')
        return _result(out,status,' '.join(notes) or '저장된 계근 전표를 조회했습니다.')
    if excluded or dates:
        out['count']=0
    return _result(out,'stale' if out['stale'] else 'empty',
                   '해당 기간에 집계 가능한 입고 전표가 없습니다. ' + ' '.join(notes))


def _stock(cur,out,day,issues):
    out['day']=day
    row=cur['stocks'].get(day)
    if not row:
        if any(day in i and ('다른 재고' in i or '중복' in i or '보류' in i) for i in issues):
            return _result(out,'ambiguous','해당 날짜에 재고가 중복되거나 원본 값이 달라 마감량을 보류했습니다.')
        return _result(out,'empty','해당 날짜의 공장 원료 재고가 없습니다. 입고량으로 역산하지 않습니다.')
    g=row.get('grams')
    closed=row.get('closed')
    if row.get('date')!=day or type(g) is not int or g<0 or type(closed) is not bool:
        return _result(out,'unavailable','재고 기준일·단위 또는 마감 상태를 확인할 수 없습니다.')
    out.update(count=1,closed=closed,evidence=[_id('S',day,g,closed)])
    if not closed:
        return _result(out,'open','해당 날짜의 공장 재고가 미마감입니다. 마감 잔량은 미확인입니다.')
    out['grams']=g
    out['partial']=any('재고' in issue and day in issue for issue in issues)
    return _result(out,'stale' if out['stale'] else ('partial' if out['partial'] else 'ok'),
                   '해당 날짜의 공장 전체 마감 재고입니다.')


def query(store,tool,args):
    """허용된 조회만 처리한다. 경로와 SQL은 인수로 허용하지 않는다."""
    if tool in ('eco_cash_plan','eco_awards','eco_permit_balance'):
        from . import mcp_business333
        return mcp_business333.query(store,tool,args)
    try:
        if not isinstance(args,dict):
            raise ValueError()
        if tool=='eco_receipts' and set(args) in ({'start','end'},{'start','end','company'}):
            start,end=_date(args['start']),_date(args['end'])
            company=args.get('company','')
            if (start>end or not isinstance(company,str) or (company and
                    (not _NAME.fullmatch(company) or not company.strip()))):
                raise ValueError()
        elif tool=='eco_stock' and set(args)=={'day'}:
            day=_date(args['day'])
        else:
            raise ValueError()
    except (ValueError,TypeError,KeyError):
        return _base('invalid','조회 도구와 날짜·업체 조건을 확인하세요.')
    try:
        state,cur,checked=_read(store)
        issues=[str(v) for v in state.get('issues',[])+state.get('scanIssues',[])]
        delta=(_now()-checked).total_seconds()
        out=_base()
        out.update(checked=checked.strftime('%Y-%m-%d %H:%M:%S'),stale=delta>180 or delta< -60,
                   lastTicket=max((_ticket_time(t) for t in cur['tickets']),default=''),
                   stockDay=max((_date(k) for k in cur['stocks']),default=''))
        out['checkedStale']=out['stale']
        if tool=='eco_stock':
            return _stock(cur,out,day,issues)
        return _receipts(cur,out,start,end,company,issues)
    except _ERRORS:
        return _base()

