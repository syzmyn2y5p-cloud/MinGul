"""MCP queries over local read-only monthly plans, procurement records and permit balances."""
from collections import Counter
from contextlib import closing
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import re
import sqlite3
import unicodedata

TITLES = {'eco_cash_plan':'회사 수금계획', 'eco_awards':'발전사 낙찰', 'eco_permit_balance':'허가별 증명 잔량'}
BUYERS = ('한국남동발전', '한국남부발전')
_ALIASES = {
    '한국남동발전': ('한국남동발전','남동발전','남동','koen'),
    '한국남부발전': ('한국남부발전','남부발전','남부','kospo'),
    'SGC에너지': ('sgc에너지','에스지씨에너지','에스지씨','sgc'),
    '한화에너지': ('한화에너지','한화'),
    'CGN대산전력': ('씨지앤대산전력','씨지엔대산전력','cgn대산전력','cgn','대산전력'),
    '한국서부발전': ('한국서부발전','서부발전','서부','kowepo'),
}
_BY_ALIAS = {v:k for k, choices in _ALIASES.items() for v in choices}
_MONTH = re.compile(r'다다음달|다음달|다담달|이번달|저번달|지난달|이달|금월|전월|익월|담달|'
                    r'(?<!\d)(?:20\d{2}[년./-])?\d{1,2}월|(?<!\d)20\d{2}[./-]\d{1,2}(?!\d)')
_OFFSETS = {'다다음달':2, '다담달':2, '다음달':1, '담달':1, '익월':1, '지난달':-1, '저번달':-1, '전월':-1}
_CASH = re.compile(r'(?:수금|입금)(?:예상(?:액|금액)?|계획(?:표|액)?|예정(?:액|금액)?|예측)|예상수금(?:액)?')
_BID = re.compile(r'낙찰(?:자별|자|단가|수량|가|업체|내역|현황)?')
_BALANCE = re.compile(r'(?:허가|인증|증명)(?:서|별|발급)?(?:잔량|잔여량|잔여물량|잔여수량|남은양)')
_TRAILING = re.compile(r'(?>은|가|이|는|을|를|의|만|도|기준|현황|내역|목록|표|알려줘|보여줘|확인해줘|조회해줘|'
                       r'정리해줘|알려주세요|보여주세요|얼마야|얼마지|얼마예요|얼마인가요|얼마|얼만데|'
                       r'얼마나남았어|몇톤이야|몇톤|어떻게돼|조회|확인|좀|해줘|주세요|줘|있어|이야|야|이지|지|요|[?.!,。·])+$')
_EXCLUDE = re.compile(r'빼고|제외|말고|이상|이하|초과|미만|뿐|또는|만큼|비교|평균|입금완료|수금완료|미수금|실제|확정|미정산|중복|취소|추가|정정|변경|계약단가|예정일별|송금|신청|다운로드|올려줘|엑셀|저장|보내|만들|[~:]')
_COMMON = re.compile(r'^(?>우리회사|우리|회사|에코에너지원|각회사|전체거래처|전체업체|전체|전부|총|거래처별|업체별|회사별|발전사별|발전사|모든|합계|이번|현재|지금|미이용|오늘|기준)+')
_FIELDS = re.compile(r'^(?>총액|금액|합계|합산|내역|전체|총|업체별|거래처별|회사별|현황|목록|상세|표|계획표|예상액|별로|별|당|건수|보여줘|좀|[,.·/]|은|는|을|를|가|이나|이|과|와|의|알려줘|만|및|랑|하고|또|에|줘)*$')


def _company_key(value):
    text = ''.join(unicodedata.normalize('NFKC', value or '').casefold().split())
    text = re.sub(r'주식회사|\(주\)', '', text)
    return _BY_ALIAS.get(text,text)


def _name(value):
    val = _COMMON.sub('', value)
    val = re.sub(r'(?:에서|의|만|은|는|쪽|거래처|업체)$','',val)
    return _BY_ALIAS.get(val, val)


def _get_month(text, today):
    hits = _MONTH.findall(text)
    if len(hits)>1:raise ValueError('수금계획은 한 달씩 조회하세요.')
    if not hits:return today.strftime('%Y-%m'),text
    key=hits[0]
    parts=re.findall(r'\d+',key)
    if parts:
        year,month = (int(parts[0]) if len(parts)>1 else today.year),int(parts[-1])
        if not 1<=month<=12:raise ValueError('수금계획 월은 1~12월로 지정하세요.')
    else:
        year,m0=divmod(12*today.year+today.month-1+_OFFSETS.get(key,0),12)
        month=m0+1
    return f'{year:04d}-{month:02d}',text.replace(key,'',1)


def parse(text, today):
    cash,bid,balance = (_CASH.search(text),_BID.search(text),_BALANCE.search(text))
    if not any((cash,bid,balance)):return None
    if sum(bool(x) for x in (cash,bid,balance))>1 or _EXCLUDE.search(text):
        return {'error':'수금계획·낙찰·허가 잔량은 각각 한 가지씩 조회하세요. 원본 수정은 지원하지 않습니다.'}
    if cash:
        try:month,rest=_get_month(text,today)
        except ValueError as e:return {'error':str(e)}
        if re.search(r'년|월|일자|일별|내일|어제|지난해|오늘|내년|작년|주간|지난주|이번주|이번분기|개월|분기|(?:\d+일)|(?:\d{4})',rest):
            return {'error':'수금계획은 연월을 지정하세요. 예) 2027년 1월 수금계획'}
        head,tail=_CASH.split(rest,1)
        if not _FIELDS.fullmatch(_TRAILING.sub('',tail)):
            return {'error':'한 거래처와 수금 예정 월을 지정하세요. 예) 이번 달 남동발전 수금계획'}
        return {'tool':'eco_cash_plan','args':{'month':month,'company':_name(head)}}
    if bid:
        years=re.findall(r'20\d{2}(?:년도|년)?|올해|작년|내년',text)
        year=years[0] if years else ''
        y=(int(year[:4]) if year[:4].isdigit() else today.year+{'작년':-1,'내년':1}.get(year,0))
        names=[name for name in BUYERS if any(key in text for key in _ALIASES[name])]
        rounds=re.findall(r'sp\d{1,3}(?:-\d{1,2})?',text)
        if len(years)>1 or len(names)>1 or len(rounds)>1:
            return {'error':'연도·발전사·회차는 각각 한 개만 선택하세요.'}
        rest=text.replace(year,'',1)
        if names:rest=re.sub('|'.join(_ALIASES[names[0]]),'',rest,count=1)
        if rounds:rest=rest.replace(rounds[0],'',1)
        rest=re.sub(r'입찰|낙찰자|낙찰|단가|가격|수량|물량|업체|거래처|계약량|회차|목재펠릿|목재펠렛','',rest)
        if not _FIELDS.fullmatch(_TRAILING.sub('',_COMMON.sub('',rest))):
            return {'error':'등록된 낙찰 단가·수량은 연도와 발전사, 선택 회차로 조회하세요. 예) 2026년 남동발전 SP17-2 낙찰 단가'}
        return {'tool':'eco_awards','args':{'year':str(y),'buyer':names[0] if names else '', 'round':rounds[0].upper() if rounds else ''}}
    head,tail=_BALANCE.split(text,1)
    if not _FIELDS.fullmatch(_TRAILING.sub('',tail)) or re.search(r'\d+(?:년|월|일)|올해|작년|지난|어제|이번',head):
        return {'error':'허가 잔량은 최근 연결된 전체 기간 기준입니다. 수집자 이름 한 곳만 지정하세요.'}
    return {'tool':'eco_permit_balance','args':{'company':_name(head)}}


def _result(status, metric, message, cols=(), rows=(), sources=()):
    refs=list(dict.fromkeys(s for s in sources if s))
    if len(rows)>200:
        message+=f'\n{len(rows):,}건 중 앞 200건을 표시합니다. 전체 내역은 원장 화면에서 확인하세요.'
    return dict(status=status,metric=metric,message=message,columns=list(cols),records=list(rows[:200]),
                evidence=[str(s)[:360] for s in refs[:120]])


def _filter(rows, field, company):
    if not company:return rows
    key=_company_key(company)
    if not key:raise ValueError()
    return [r for r in rows if _company_key(r.get(field))==key]


def _decimal(value):
    v=Decimal(str(value))
    if not v.is_finite() or abs(v)>=10**18:raise ValueError()
    return v


def _two(value):
    return format(_decimal(value).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP),',.2f')


def _grams(value):
    return _two(Decimal(value)/1000000) if type(value) is int else '—'


def _unit(price):
    if price is None or price=='':return '—'
    v=_decimal(price)
    return f'{int(v):,}' if v==int(v) else _two(v)


def _cash(store,args):
    from . import cash332
    month,company=args['month'],args['company']
    data=cash332.snapshot(store,{'month':month},readonly=True)
    sync=data.get('sync') or {}
    warning=sync.get('warning') or ''
    rows=_filter(data['rows'],'company',company)
    complete=_filter(data.get('completed') or [],'company',company)
    if not rows:
        if warning:
            return _result('unavailable','수금계획 확인 필요',warning)
        detail='선택한 조건에 수금 예정 행이 없습니다. 실제 수금액은 별도입니다.'
        if complete:detail+=f'\n수금 완료로 표기된 {len(complete):,}건은 예정액에 넣지 않았습니다.'
        return _result('empty','수금 예정 자료 없음',detail,sources=sync.get('filenames') or [])
    if any(r.get('month')!=month or type(r.get('expected')) is not int or
           type(r.get('supply')) is not int or type(r.get('tax')) is not int or
           r['supply']+r['tax']!=r['expected'] for r in rows):
        raise ValueError()
    total=sum(r['expected'] for r in rows)
    if not company and total!=data['totals']['expected']:raise ValueError()
    cond=[r for r in rows if r.get('conditional')]
    notes=[f'수금 예정 {len(rows):,}건 · 부가세 포함 · 실제 입금과 구분']
    if cond:
        amount=sum(r['expected'] for r in cond)
        notes.extend([f'조건부 {len(cond):,}건 {amount:,}원 포함',f'조건부 제외 시 {total-amount:,}원'])
    dates=list(dict.fromkeys(d for src in (sync.get('sources') or []) for d in (src.get('headerDates') or [])))
    if dates:notes.append('원본 표기일 '+', '.join(dates[:3]))
    if complete:notes.append(f'완료로 기록된 {len(complete):,}건은 예정액에서 제외')
    if warning:notes.append(warning)
    refs=[]
    table=[]
    for r in rows:
        source=r.get('source') if r.get('imported') else '직접 입력'
        refs.append(str(source or '근거 확인 필요'))
        kind=' · '.join(dict.fromkeys(x for x in (r.get('item'),r.get('kind')) if x)) or '계획'
        if r.get('conditional'):kind+=' · 조건부'
        table.append([r.get('due') or '미지정',r['company'],kind,f"{r['expected']:,}"])
    return _result('partial' if warning else 'ok',f'{total:,}원','\n'.join(notes),
                   ['예정일','거래처','구분','예상액 (원)'],table,refs)


def _bids(store,args):
    from . import bids332
    p=bids332._root(store)
    if any(Path(str(p)+ext).exists() for ext in ('-wal','-shm','-journal')):
        raise ValueError()
    if p.is_file():
        with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('BEGIN')
            records=bids332._read(db).values()
    else:
        records=[bids332._public(row) for row in bids332.verified_rows().values()]
    year,buyer,cycle=int(args['year']),args['buyer'],args['round']
    records=[r for r in records if r['year']==year and (not buyer or r['buyer']==buyer)
             and (not cycle or r.get('round')==cycle or ('-' not in cycle and (r.get('round') or '').startswith(cycle+'-')))]
    rows=[r for r in records if bids332._verified(r)]
    other=Counter('낙찰 근거 확인 필요' if r['status']=='낙찰' else r['status'] for r in records if r not in rows)
    additional=' · '.join(f'{key} {count}건' for key,count in other.items())
    if not rows:
        refs=[' · '.join(x for x in [r['status'],r.get('round'),r.get('source'),r.get('ref')] if x) for r in records]
        return _result('partial' if '낙찰 근거 확인 필요' in other else 'empty','낙찰 수량·단가 미확인',
                       '등록된 자료만 확인했습니다. 낙찰 실적이 0건이라는 뜻은 아닙니다.'+('\n'+additional if additional else ''),sources=refs)
    rows.sort(key=bids332._sort)
    def exact(value,places=0):
        if value is None:return '—'
        number=_decimal(value)
        decimals=max(places,-number.normalize().as_tuple().exponent)
        return format(number,f',.{decimals}f')
    units=tuple(dict.fromkeys(r.get('qtyUnit') or 't' for r in rows))
    totals=' · '.join(exact(sum(_decimal(r['qty']) for r in rows if (r.get('qtyUnit') or 't')==unit),2)+' '+unit for unit in units)
    table,refs=[],[]
    notes=[f'등록 연도 기준 {len(rows):,}건 · 낙찰단가와 월별 적용단가 구분']
    if not buyer:
        for b in BUYERS:
            count=sum(1 for r in rows if r['buyer']==b)
            notes.append(b+(f' {count}건' if count else ' 낙찰 수량·단가 미확인'))
    if additional:notes.append('기타 등록 내역 · '+additional)
    for r in rows:
        label=r.get('round') or r.get('notice') or '회차 미확인'
        if r.get('manual'):label+=' (입력)'
        unit=r.get('qtyUnit') or 't'
        rank=f"{r['rank']}순위" if r.get('rank') else '미확인'
        if r.get('conflict'):
            contract_unit=(r.get('original') or {}).get('qtyUnit') or 't'
            notes.append(f"{label} · 낙찰 {exact(r['price'])}원/{unit} · 표준계약 {exact(r.get('contractPrice'))}원/{contract_unit} · 단가 차이 확인 필요")
        table.append([r['buyer'],label,rank,r['winner'],exact(r['qty'],2)+' '+unit,exact(r['price'])+' 원/'+unit,r.get('vat') or '미확인'])
        refs.append(' · '.join(v for v in [label,'직접 입력' if r.get('manual') else '',r.get('source'),r.get('ref')] if v))
    return _result('partial' if '낙찰 근거 확인 필요' in other or any(r.get('conflict') for r in rows) else 'ok',
                   totals,'\n'.join(notes),['발전사','차수','순위','낙찰자','수량','단가','부가세'],table,refs)


def _permits(args):
    from . import balance_source
    data=balance_source.snapshot()
    rows=_filter(data['permits'],'collector',args['company'])
    if not rows:
        return _result('empty' if data['permits'] else 'unavailable','허가 자료 확인 필요',
                       '등록된 수집자명과 원본 폴더를 확인하세요. 자료 미확인은 잔량 0과 다릅니다.')
    linked=[r for r in rows if r['remainingG'] is not None]
    if any(any(type(r.get(k)) is not int for k in ('permitG','issuedG','remainingG')) or
           r['permitG']-r['issuedG']!=r['remainingG'] for r in linked):raise ValueError()
    eligible=[r for r in linked if r['remainingG']>=0]
    over=[r for r in linked if r['remainingG']<0]
    total=sum(r['remainingG'] for r in eligible) if eligible else None
    if not args['company'] and total!=data['totals']['remainingG']:raise ValueError()
    notes=['최근 발급일 '+(data.get('asOf') or '미확인')+' · 전체 기간',
           f'허가 {len(rows)}건 중 잔량 집계 {len(eligible)}건 · 발급 미연결 {len(rows)-len(linked)}건 · 초과 {len(over)}건']
    if over:notes.append('초과량 별도 '+_grams(-sum(r['remainingG'] for r in over))+' t')
    notes.append('동일 허가에 연결된 발급량만 차감했습니다. 추가 발급 가능 여부는 허가별로 확인하세요.')
    if data.get('issues'):notes.append(f"원장 참고사항 {len(data['issues'])}건")
    table,refs=[],[data.get('source')]
    for r in sorted(rows,key=lambda r:(r['remainingG'] is None,-(r['remainingG'] or 0))):
        rem=r['remainingG']
        if rem is not None or args['company']:refs.append(' · '.join(v for v in (r.get('permitNo'),Path(r.get('source') or '').name,r.get('location')) if v))
        table.append([r.get('collector') or '—',r.get('permitNo') or '—',r.get('site') or '—',
                      _grams(r.get('permitG')),_grams(r.get('issuedG')),'미연결' if rem is None else
                      ('초과 '+_grams(-rem) if rem<0 else _grams(rem))])
    return _result('partial' if over or len(rows)!=len(linked) or data.get('issues') else 'ok',
                   _grams(total)+' t' if total is not None else '잔량 미확인','\n'.join(notes),
                   ['수집자','허가번호','소재지','허가 (t)','연결 발급 (t)','잔량 (t)'],table,refs)


def query(store,tool,args):
    from .mcp_stdio332 import _validated
    try:
        args=_validated(tool,args)
    except (TypeError,ValueError,KeyError):
        return _result('invalid','조회 조건 확인','허용된 조건만 입력하세요.')
    try:
        if tool=='eco_cash_plan':return _cash(store,args)
        if tool=='eco_awards':return _bids(store,args)
        if tool=='eco_permit_balance':return _permits(args)
    except (ValueError,TypeError,KeyError,OSError,ArithmeticError,sqlite3.Error,AttributeError,RuntimeError):
        return _result('unavailable','조회 보류','원본 파일, 원장 연결 또는 합계 확인이 필요합니다. 원장 화면을 확인하세요.')
    return _result('invalid','조회 항목 확인','조회 도구를 다시 선택하세요.')

