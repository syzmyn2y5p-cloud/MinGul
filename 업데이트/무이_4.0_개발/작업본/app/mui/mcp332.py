"""Local work assistant router. Read-only business tools, explicit grants, no model-written values."""
import datetime as dt
import threading
from decimal import Decimal, ROUND_HALF_UP
from . import care33, mcp_stdio332 as transport

from .mcp_business333 import TITLES

_ALLOW=('eco_receipts','eco_stock',*TITLES)
_LOCK=threading.RLock()
_MODEL=threading.BoundedSemaphore(1)
_QUERIES=threading.BoundedSemaphore(3)
_RECENT={}
_GENERATION={}
_KST=dt.timezone(dt.timedelta(hours=9))

def _now():
    return dt.datetime.now(_KST)

def _clock():
    return _now().strftime('%Y-%m-%d %H:%M:%S')

def _index(store):
    return care33._key(store)

def _file(store):
    p=care33._base(store)/'mcp332.json'
    if p.resolve()!=p.absolute():raise ValueError('AI 연결 설정의 저장 위치를 확인하세요.')
    return p

def _valid(values):
    return isinstance(values,list) and 0<len(values)<=len(_ALLOW) and all(x in _ALLOW for x in values) and len(set(values))==len(values)

def _grants(store):
    with _LOCK:
        obj=care33._json(_file(store),{})
        if not isinstance(obj,dict) or obj.get('enabled') is not True or not _valid(obj.get('allowed')):
            return ([], '', _GENERATION.get(_index(store),0))
        return (obj['allowed'],str(obj.get('lastSuccess','')),_GENERATION.get(_index(store),0))

def _info(store):
    from . import mcp_data332
    try:return mcp_data332.info(store)
    except Exception:return dict(status='unavailable')

def settings(store,notice=''):
    allowed,stamp,_=_grants(store)
    values=_info(store) if set(allowed).intersection(('eco_receipts','eco_stock')) else {}
    if not notice and allowed and values.get('status')=='unavailable':
        notice='연결 허용됨 · 계근 자료가 준비되지 않았습니다. 원재료 입고 화면에서 파일을 확인하세요.'
    return dict(enabled=bool(allowed),allowed=allowed,lastSuccess=_RECENT.get(_index(store),stamp),
                checked=values.get('checked',''),
                lastTicket=values.get('lastTicket','') if 'eco_receipts' in allowed else '',
                stockDay=values.get('stockDay','') if 'eco_stock' in allowed else '',
                companies=values.get('companies',[]) if 'eco_receipts' in allowed else [],today=_now().date().isoformat(),
                message=notice or ('허용한 도구만 이 PC에서 조회합니다.' if allowed else '업무 도구 연결이 꺼져 있습니다.'))

def _grant(store,allowed):
    with _LOCK:
        key=_index(store)
        care33._save(_file(store),dict(enabled=bool(allowed),allowed=allowed,lastSuccess=_clock() if allowed else ''))
        _RECENT.pop(key,None)
        _GENERATION[key]=_GENERATION.get(key,0)+1

def _scope(tool,args):
    if tool=='eco_stock':return '원료 재고 · 공장 전체 · '+args.get('day','')
    if tool=='eco_receipts':
        a,b=args.get('start',''),args.get('end','')
        return '원료 입고 · '+(args.get('company') or '전체 거래처')+' · '+(a if a==b else a+' ~ '+b)
    if tool=='eco_cash_plan':return (args.get('month') or '월 미지정')+' · '+(args.get('company') or '전체 거래처')
    if tool=='eco_awards':return ' · '.join(filter(None, [args.get('year','')+'년',args.get('buyer') or '남동·남부발전',args.get('round')]))
    if tool=='eco_permit_balance':return '전체 기간 · '+(args.get('company') or '전체 수집자')
    return '업무 도구'

def _answer(status,detail,tool='',args=None,metric='조건 확인',evidence=None,model=False):
    args=args or {}
    scope=_scope(tool,args)
    item=dict(page='mcp332',status=status,scope=scope,metric=metric,detail=detail,evidence=evidence or [],
              title=TITLES.get(tool,'계근 자료 조회' if tool else '업무 도구'),report=scope+'\n'+metric+'\n'+detail,tool=tool,args=args)
    if tool in TITLES:item['report']=TITLES[tool]+' · '+item['report']
    if model:item['respondedModel']='gemma4:12b'
    return item

def _summary(tool,args,raw,model=False):
    status=raw['status']
    if tool in TITLES:
        item=_answer(status,raw['message'],tool,args,raw['metric'],raw.get('evidence'),model)
        item.update(columns=raw['columns'],records=raw['records'])
        if item['records'] and len(item['records'])<=20:
            item['report']+='\n\n'+'\n'.join(' · '.join(map(str,row)) for row in [item['columns'],*item['records']])
        return item
    names={'empty':'자료 없음','open':'미마감','unavailable':'조회 불가','ambiguous':'조건 확인','invalid':'조건 확인','stale':'자료 시점 확인','partial':'일부 확인'}
    metric=names.get(status,'자료 확인')
    grams=raw.get('grams')
    lines=[]
    if type(grams) is int and status in ('ok','partial','stale','open'):
        tons=(Decimal(grams)/1000000).quantize(Decimal('.01'),ROUND_HALF_UP)
        metric=f'{tons:,.2f} t'
        if status!='ok':metric+=' · '+names[status]
        if tool=='eco_receipts' and type(raw.get('count')) is int:lines.append(f"인정 전표 {raw['count']:,}건")
    if raw.get('message'):lines.append(raw['message'])
    if tool=='eco_stock' and raw.get('closed') is not None and type(grams) is int:
        lines.append('마감 확인' if raw['closed'] else '미마감 · 변동 가능')
    for key,label in [('excluded','기간 내 제외'),('unassignedExcluded','기간·업체 미배정')]:
        counts=raw.get(key)
        if isinstance(counts,dict):
            desc=' · '.join(f'{k} {v:,}건' for k,v in counts.items() if type(v) is int and v>0)
            if desc:lines.append(label+'　'+desc)
    n=raw.get('unclassifiedSourceCount')
    if type(n) is int and n>0:lines.append(f'원본 전체 제외 사유 미기록 {n:,}건 · 기간 집계와 구분')
    lines.append('계근 파일 검사 '+(raw.get('checked') or '미확인'))
    if tool=='eco_receipts':lines.append('마지막 전표 '+(raw.get('lastTicket') or '미확인'))
    if tool=='eco_stock':lines.append('최근 재고일 '+(raw.get('stockDay') or '미확인'))
    result=_answer(status,'\n'.join(lines),tool,args,metric,raw.get('evidence'),model)
    days=raw.get('days') or []
    if days and tool=='eco_receipts':
        if len(days)>366 or sum(x['count'] for x in days)!=raw.get('count') or sum(x['grams'] for x in days)!=grams:
            return _answer('unavailable','일별 합계가 기간 합계와 일치하지 않습니다.',tool,args,'검산 보류')
        result['days']=[dict(date=x['date'],count=x['count'],
                      tons=format((Decimal(x['grams'])/1000000).quantize(Decimal('.01'),ROUND_HALF_UP),',.2f')) for x in days]
    return result

def _disabled(tool):
    label={**TITLES,'eco_receipts':'원재료 입고','eco_stock':'공장 원료 재고'}.get(tool) if type(tool) is str else None
    return _answer('disabled',f"설정 → AI 연결에서 ‘{label or '업무 도구'}’ 읽기를 허용하세요.",metric='사용 권한 확인')


def _run(store,intent,question='',model=False):
    if intent.get('error'):return _answer('ambiguous',intent['error'])
    tool,args=intent.get('tool'),intent.get('args')
    allowed,stamp,generation=_grants(store)
    if tool not in allowed:
        return _disabled(tool)
    try:
        transport._validated(tool,args)
        if tool in ('eco_stock','eco_receipts'):
            date=args['day' if tool=='eco_stock' else 'end']
            if date>_now().date().isoformat():raise ValueError()
        if tool=='eco_receipts' and args['company'] and args['company'] not in _info(store).get('companies',[]):
            return _answer('ambiguous','저장된 거래처 목록에서 정확한 이름을 선택하세요.')
    except (ValueError,KeyError,TypeError):
        if tool in TITLES:return _answer('invalid','거래처와 기간 또는 발전사·회차를 확인하세요.')
        return _answer('invalid','업체와 날짜를 다시 선택하세요. 기간은 오늘까지 최대 366일입니다.')
    if not _QUERIES.acquire(False):
        return _answer('unavailable','다른 조회가 진행 중입니다. 잠시 후 다시 조회하세요.',tool,args,'조회 대기')
    try:
        notice=''
        if model:
            from . import mcp_intent332
            if not _MODEL.acquire(False):
                return _answer('confirm','무루가 다른 질문을 처리 중입니다. 조건을 확인해 직접 조회할 수 있습니다.',tool,args)
            try:
                toolset=[t for t in transport.list_tools(store) if t['name'] in allowed]
                verdict=mcp_intent332.check_model(question,intent,toolset)
            except Exception:
                verdict={'ok':False,'message':'무루에 연결하지 못했습니다. 조건을 확인해 직접 조회하세요.'}
            finally:
                _MODEL.release()
            if verdict.get('offline') is True:
                model=False
                notice='로컬 AI에 연결하지 못해 입력한 조건으로 원장을 직접 조회했습니다.'
            elif verdict.get('ok') is not True:
                return _answer('confirm',verdict.get('message') or '조회 조건을 확인하세요.',tool,args)
        if (allowed,stamp,generation)!=_grants(store):
            return _answer('disabled','도구 설정이 변경됐습니다. 다시 조회하세요.')
        raw=transport.call(store,tool,args)
        with _LOCK:
            if (allowed,stamp,generation)!=_grants(store):
                return _answer('disabled','도구 설정이 변경됐습니다. 다시 조회하세요.')
            result=_summary(tool,args,raw,model)
            if notice:result['aiNotice']=notice
            if raw['status'] not in ('unavailable','invalid','ambiguous'):
                _RECENT[_index(store)]=_clock()
            return result
    except Exception:
        return _answer('unavailable','로컬 업무 도구가 응답하지 않았습니다. 해당 원장을 확인하세요.',tool,args,'조회 실패')
    finally:_QUERIES.release()

def assistant(store,body):
    if not isinstance(body,dict) or body.get('op') or not isinstance(body.get('text'),str):return None
    q=' '.join(body['text'].split())
    if not 0<len(q)<=200:return None
    if body.get('model') and body['model']!='gemma4:12b':raise ValueError('이 PC의 지정된 모델만 사용할 수 있습니다.')
    from . import mcp_intent332
    intent=mcp_intent332.parse(q,[],today=_now().date())
    if intent is None:return None
    allowed,_,_=_grants(store)
    # Preserve the built-in permit search when the dedicated tool is not enabled.
    if intent.get('tool')=='eco_permit_balance' and 'eco_permit_balance' not in allowed:return None
    if intent.get('tool') not in TITLES:
        # Scope must be checked before a missing company match can prompt for a name.
        text=mcp_intent332._norm(q)
        receipts=mcp_intent332._RECEIPT.search(text)
        stock=mcp_intent332._STOCK.search(text)
        if receipts and not stock:
            if 'eco_receipts' not in allowed:return _disabled('eco_receipts')
            intent=mcp_intent332.parse(q,_info(store).get('companies',[]),today=_now().date())
        elif stock and not receipts and 'eco_stock' not in allowed:
            return _disabled('eco_stock')
    if intent is None:return None
    if not allowed:return _answer('disabled','설정 → AI 연결에서 업무 도구를 연결한 뒤 다시 조회하세요.',metric='연결 필요')
    return _run(store,intent,q,bool(body.get('model')))

def action(store,j):
    if not isinstance(j,dict):raise ValueError('요청 형식을 확인하세요.')
    op=j.get('action')
    keys={'connect':{'allowed'},'disconnect':set(),'manual':{'tool','args'},'demo':set(),'modeltest':set()}
    if not isinstance(op,str) or op not in keys or set(j)-{'action'}!=keys[op]:raise ValueError('허용된 작업을 선택하세요.')
    if op=='disconnect':
        _grant(store,[])
        return settings(store,'업무 도구 연결을 해제했습니다.')
    if op=='connect':
        if not _valid(j['allowed']):raise ValueError('허용할 업무 도구를 선택하세요.')
        try:tools=transport.list_tools(store)
        except Exception:raise ValueError('연결 확인에 실패했습니다. 기존 설정을 유지했습니다.') from None
        if {v.get('name') for v in tools}!=set(_ALLOW):raise ValueError('허용된 도구 목록과 다릅니다.')
        _grant(store,j['allowed'])
        return settings(store,'로컬 MCP 연결 확인 · 허용한 도구만 조회 가능')
    if op in ('demo','modeltest'):
        from . import mcp_demo332
        if op=='demo':return mcp_demo332.selftest()
        if not _MODEL.acquire(False):return dict(ok=False,message='무루가 응답 중입니다. 잠시 뒤 시도하세요.')
        try:return mcp_demo332.modeltest()
        except Exception:return dict(ok=False,message='무루의 테스트 응답을 확인하지 못했습니다.')
        finally:_MODEL.release()
    return _run(store,j)
