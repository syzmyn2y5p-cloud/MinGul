"""Private ERP MCP pair. One short-lived read-only STDIO session per request."""
from datetime import date
from pathlib import Path
import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata

_PROTOCOL = '2025-06-18'
_ROOT = 'ECO_MCP332_READ_ROOT'
_TIMEOUT = 5.0
_INPUT_LIMIT = 8192
_OUTPUT_LIMIT = 512 * 1024
_RPC = '2.0'
_CONNECT_ERROR = '업무 도구 연결을 확인할 수 없습니다. 기존 업무 화면에서 조회하세요.'
_DATA_ERROR = '업무 도구 조회에 실패했습니다. 해당 원장 화면에서 확인하세요.'
_DEADLINE = '업무 도구 응답 시간이 초과됐습니다. 기존 업무 화면에서 조회하세요.'


def tools():
    day = {'type': 'string', 'format': 'date', 'pattern': '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'}
    company = {'type':'string','maxLength':120,'description':'거래처명 또는 전체 조회용 빈 문자열'}
    return [
        {'name':'eco_receipts', 'description':'한국 시간 기준 시작일과 종료일을 포함한 최대 366일의 원재료 입고 집계. 정확한 업체명 또는 전체 조회용 빈 문자열을 지정합니다.',
         'inputSchema':{'type':'object', 'additionalProperties':False,
                        'required':['start','end','company'],
                        'properties':{'start':dict(day), 'end':dict(day), 'company':{'type':'string','maxLength':120}}}},
        {'name':'eco_stock', 'description':'지정한 한국 날짜의 공장 전체 원료 재고 잔량과 마감 상태를 조회합니다.',
         'inputSchema':{'type':'object','additionalProperties':False,
                        'required':['day'],'properties':{'day':dict(day)}}},
        {'name':'eco_cash_plan','description':'회사 월별 수금 예정액과 조건부 금액을 조회합니다. 실제 입금과 구분합니다.',
         'inputSchema':{'type':'object','additionalProperties':False,'required':['month','company'],
                        'properties':{'month':{'type':'string','pattern':'^20[0-9]{2}-(0[1-9]|1[0-2])$'},'company':dict(company)}}},
        {'name':'eco_awards','description':'등록 연도 기준 발전사·순위별 낙찰자와 단위별 수량, 낙찰 단가. 전체 회차는 빈 문자열.',
         'inputSchema':{'type':'object','additionalProperties':False,'required':['year','buyer','round'],
                        'properties':{'year':{'type':'string','pattern':'^20[0-9]{2}$'},
                                      'buyer':{'type':'string','enum':['','한국남동발전','한국남부발전']},
                                      'round':{'type':'string','pattern':'^(SP[0-9]{1,3}(-[0-9]{1,2})?)?$'}}}},
        {'name':'eco_permit_balance','description':'수집자별·전체 허가 잔량. 미연결 허가와 초과 수량을 분리합니다.',
         'inputSchema':{'type':'object','additionalProperties':False,'required':['company'],'properties':{'company':dict(company)}}}
    ]


def _day(value):
    if type(value) is not str or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}',value):
        raise ValueError('날짜는 YYYY-MM-DD 형식으로 지정하세요.')
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError('유효한 날짜를 지정하세요.') from None


def _validated(tool, args):
    if type(tool) is not str or type(args) is not dict:
        raise ValueError('도구 이름과 조회 조건을 확인하세요.')
    if tool=='eco_cash_plan' and args.keys()=={'month','company'}:
        month=args['month']
        if type(month) is not str or not re.fullmatch(r'20[0-9]{2}-(0[1-9]|1[0-2])',month):raise ValueError()
        return {'month':month,'company':_company(args['company'])}
    if tool=='eco_awards' and args.keys()=={'year','buyer','round'}:
        if (any(type(v) is not str for v in args.values()) or
                not re.fullmatch(r'20[0-9]{2}',args['year']) or args['buyer'] not in ('','한국남동발전','한국남부발전')
                or not re.fullmatch(r'(?:SP[0-9]{1,3}(?:-[0-9]{1,2})?)?',args['round'])):
            raise ValueError()
        return dict(args)
    if tool=='eco_permit_balance' and args.keys()=={'company'}:
        return {'company':_company(args['company'])}
    if tool=='eco_stock' and args.keys()=={'day'}:
        return {'day':_day(args['day']).isoformat()}
    if tool!='eco_receipts' or args.keys()!={'start','end','company'}:
        raise ValueError('허용된 조회 도구와 필수 조건만 지정하세요.')
    start,end=_day(args['start']),_day(args['end'])
    if not 0 <= (end-start).days < 366:
        raise ValueError('입고 조회 기간은 시작일과 종료일을 포함해 1~366일이어야 합니다.')
    return {'start':start.isoformat(),'end':end.isoformat(),'company':_company(args['company'])}


def _company(company):
    if type(company) is not str or len(company)>120 or company.strip()!=company:
        raise ValueError('거래처 이름을 확인하세요.')
    if company:
        clean=unicodedata.normalize('NFKC',company)
        if (not re.fullmatch(r'[가-힣A-Za-z0-9㈜㈔()（） ·.,_+&-]+',company)
            or re.search(r'(?<![가-힣A-Z0-9])&|&(?![가-힣A-Z0-9])',company)
            or not re.search('[가-힣A-Za-z0-9]',clean)
            or re.search(r'--|\.\.|\.[a-zA-Z0-9]{2,}(?:$|[ .,_-])|(?:^|[^A-Za-z0-9])(?:select|update|insert|delete|drop|alter|create|truncate|union|exec|execute|pragma|attach|detach|sql|http|https|ftp|file|shell|cmd|powershell|pwsh|bash|sh|python|curl|wget|echo|whoami|dir|del|rm|ls|cat|calc|ipconfig|shutdown|start|system|password|passwd|token)(?![A-Za-z0-9])|비밀번호|암호|비번|삭제|발송|저장',clean,re.I)):
            raise ValueError('공식 거래처 이름만 입력하세요.')
    return company


def _store_path(store):
    if not isinstance(store,(str,os.PathLike)):
        raise ValueError('업무 보관함 경로를 확인하세요.')
    p=Path(store)
    if not p.is_absolute() or str(p).startswith(('\\\\','//')) or '..' in p.parts or len(p.parts)<2:
        raise ValueError('로컬 업무 보관함이 필요합니다.')
    if p.resolve()!=p.absolute() or not p.is_dir():
        raise ValueError('업무 보관함을 찾을 수 없습니다.')
    return p


def _json(obj):
    return json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(',',':'),sort_keys=True)


def _unique(pairs):
    obj={}
    for k,v in pairs:
        if k in obj:
            raise ValueError('중복된 JSON 키')
        obj[k]=v
    return obj


def _decode(line):
    if not line.endswith(b'\n') or b'\r' in line.rstrip(b'\r\n'):
        raise ValueError('잘못된 STDIO 프레임')
    obj=json.loads(line.decode('utf-8'),object_pairs_hook=_unique)
    if type(obj) is not dict:
        raise ValueError('JSON-RPC 객체 필요')
    _json(obj).encode('utf-8')  # reject nonfinite numbers and invalid surrogates
    return obj


def _send(pipe,obj,limit):
    data=_json(obj).encode('utf-8')+b'\n'
    if len(data)>limit:
        raise ValueError('업무 도구 응답 크기 초과')
    pipe.write(data)
    pipe.flush()


def _reader():
    # Never fall back to another installation in the embedded runtime's ._pth.
    here=Path(__file__).resolve().parent
    path=here/'mcp_data332.py'
    if not path.is_file() or path.resolve()!=path:
        raise RuntimeError(_DATA_ERROR)
    sys.path.insert(0,str(here.parent))
    spec=importlib.util.spec_from_file_location('mui.mcp_data332',path)
    mod=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=mod
    spec.loader.exec_module(mod)
    if not callable(mod.query):
        raise RuntimeError(_DATA_ERROR)
    return mod.query


def _serve(store,query,src,dst):
    # The protocol accepts no file names, commands, model names or storage paths.
    stage=0
    seen=set()
    def error(i,code,message):
        _send(dst,dict(jsonrpc=_RPC,id=i,error={'code':code,'message':message}),_OUTPUT_LIMIT)
    while True:
        raw=src.readline(_INPUT_LIMIT+1)
        if not raw:
            return
        if len(raw)>_INPUT_LIMIT:
            error(None,-32600,'Invalid request')
            return
        try:
            req=_decode(raw)
        except (ValueError,RecursionError):
            error(None,-32700,'Parse error')
            continue
        i=req.get('id')
        method=req.get('method')
        params=req.get('params',{})
        if (set(req)-{'id','jsonrpc','method','params'} or req.get('jsonrpc')!=_RPC
            or type(method) is not str or type(params) is not dict):
            error(None,-32600,'Invalid request')
            continue
        if 'id' not in req:
            if method=='notifications/initialized' and stage==1 and not params:
                stage=2
            continue
        if type(i) not in (int,str) or i in seen or len(seen)>=16:
            error(None,-32600,'Invalid request')
            return
        seen.add(i)
        if method=='initialize' and stage==0:
            if (set(params)!={'protocolVersion','clientInfo','capabilities'}
                or params['protocolVersion']!=_PROTOCOL or type(params['clientInfo']) is not dict
                or type(params['capabilities']) is not dict
                or not all(type(params['clientInfo'].get(k)) is str for k in ('name','version'))):
                error(i,-32602,'Invalid initialize params')
                continue
            result={'protocolVersion':_PROTOCOL,'capabilities':{'tools':{'listChanged':False}},
                    'serverInfo':{'name':'eco-readonly','version':'3.4.6'}}
            stage=1
        elif method=='ping' and stage and not params:
            result={}
        elif method=='tools/list' and stage in (2,3) and not params:
            result={'tools':tools()}
            stage=3
        elif method=='tools/call' and stage==3:
            try:
                if set(params)!={'name','arguments'}:
                    raise ValueError()
                args=_validated(params['name'],params['arguments'])
            except ValueError:
                error(i,-32602,'Invalid tool or arguments')
                continue
            try:
                value=query(store,params['name'],args)
                if type(value) is not dict:
                    raise ValueError()
                text=_json(value)
                result={'isError':False,'structuredContent':value,'content':[{'type':'text','text':text}]}
                if len(_json(result).encode('utf-8'))>_OUTPUT_LIMIT-256:
                    raise ValueError()
            except Exception:
                result={'isError':True,'content':[{'type':'text','text':_DATA_ERROR}]}
            stage=4
        else:
            error(i,-32601,'Method not available')
            continue
        _send(dst,dict(jsonrpc=_RPC,id=i,result=result),_OUTPUT_LIMIT)


def _exchange(proc,tool,args):
    def rpc(i,method,params):
        req=dict(jsonrpc=_RPC,method=method,params=params)
        if i is not None:
            req['id']=i
        _send(proc.stdin,req,_INPUT_LIMIT)
        if i is None:
            return
        line=proc.stdout.readline(_OUTPUT_LIMIT+1)
        if not line or len(line)>_OUTPUT_LIMIT:
            raise RuntimeError(_CONNECT_ERROR)
        r=_decode(line)
        if (set(r)!={'jsonrpc','id','result'} or r['jsonrpc']!=_RPC or type(r['id']) is not int
            or r['id']!=i or type(r['result']) is not dict):
            raise RuntimeError(_CONNECT_ERROR)
        return r['result']

    hello=rpc(1,'initialize',{'protocolVersion':_PROTOCOL,'capabilities':{},
                              'clientInfo':{'name':'eco-erp','version':'3.4.6'}})
    if (hello.get('protocolVersion')!=_PROTOCOL or hello.get('serverInfo',{}).get('name')!='eco-readonly'
        or _json(hello.get('capabilities'))!=_json({'tools':{'listChanged':False}})):
        raise RuntimeError(_CONNECT_ERROR)
    rpc(None,'notifications/initialized',{})
    reply=rpc(2,'tools/list',{})
    items=reply.get('tools')
    if (set(reply)!={'tools'} or type(items) is not list
        or sorted(map(_json,items))!=sorted(map(_json,tools()))):
        raise RuntimeError('허용 목록과 업무 도구 정의가 일치하지 않습니다.')
    if tool is None:
        return items
    result=rpc(3,'tools/call',{'name':tool,'arguments':args})
    value=result.get('structuredContent')
    if (result.get('isError') is not False or type(value) is not dict
        or set(result)!={'isError','content','structuredContent'}
        or result['content']!=[{'type':'text','text':_json(value)}]):
        raise RuntimeError(_DATA_ERROR)
    return value


def _session(store,tool=None,args=None):
    root=_store_path(store)
    start=time.monotonic()
    env={k:v for k,v in os.environ.items() if k.upper() in
         {'SYSTEMROOT','WINDIR','USERPROFILE','HOME','LOCALAPPDATA','APPDATA','TEMP','TMP','TZ'}}
    env[_ROOT]=str(root)
    script=Path(__file__).resolve()
    cmd=[sys.executable,'-I','-B','-X','utf8','-u',str(script),'--serve']
    try:
        proc=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                              cwd=script.parent,env=env,close_fds=True,shell=False,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except OSError:
        raise RuntimeError(_CONNECT_ERROR) from None
    results=[]
    def work():
        try:
            answer=_exchange(proc,tool,args)
            proc.stdin.close()
            if proc.stdout.read(1) or proc.wait()!=0:
                raise RuntimeError(_CONNECT_ERROR)
            results.append(answer)
        except RuntimeError as error:
            results.append(error)
        except Exception:
            results.append(RuntimeError(_CONNECT_ERROR))
    worker=threading.Thread(target=work,name='eco-mcp-stdio',daemon=True)
    try:
        worker.start()
        # Reading changed permit documents may require PDF extraction on a cold start.
        limit=20.0 if tool=='eco_permit_balance' else 12.0 if tool=='eco_cash_plan' else _TIMEOUT
        worker.join(max(0,limit-(time.monotonic()-start)))
        if worker.is_alive():
            raise TimeoutError(_DEADLINE)
        if not results:
            raise RuntimeError(_CONNECT_ERROR)
        if isinstance(results[0],Exception):
            raise results[0]
        return results[0]
    finally:
        if proc.poll() is None:
            try:proc.kill()
            except ProcessLookupError:pass
        proc.wait(timeout=1)
        if worker.is_alive():worker.join(1)
        proc.stdin.close()
        proc.stdout.close()


def list_tools(store):
    return _session(store)


def call(store,tool,args):
    return _session(store,tool,_validated(tool,args))


if __name__=='__main__':
    if sys.argv[1:]!=['--serve']:
        raise SystemExit(2)
    stdout=sys.stdout.buffer
    sys.stdout=sys.stderr
    try:
        _serve(_store_path(os.environ.pop(_ROOT,'')),_reader(),sys.stdin.buffer,stdout)
    except Exception:
        raise SystemExit(1) from None
