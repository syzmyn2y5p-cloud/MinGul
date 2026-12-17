"""Local HTTP surface. Host login checked by caller before routing."""
from pathlib import Path
import base64, binascii, hmac, json, re, time
from . import engine as e, providers, evidence
WEB=Path(__file__).parent/"web"
ASSETS={'index.html':'text/html; charset=utf-8','bridge.js':'text/javascript; charset=utf-8','desk.js':'text/javascript; charset=utf-8','team.css':'text/css; charset=utf-8','cards.json':'application/json; charset=utf-8'}
def reply(h,status,raw,ctype):
    h.send_response(status)
    h.send_header('Content-Type',ctype)
    h.send_header('Content-Length',str(len(raw)))
    h.send_header('Cache-Control','no-store')
    h.send_header('X-Content-Type-Options','nosniff')
    h.send_header('Referrer-Policy','no-referrer')
    h.send_header('Content-Security-Policy',"default-src 'self'; frame-ancestors 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:")
    h.end_headers(); h.wfile.write(raw)
def emit(h,obj,status=200):
    reply(h,status,json.dumps(obj,ensure_ascii=False).encode(),'application/json; charset=utf-8')
def dispatch(path,d):
    p=d.get("project","eco")
    if path=="overview":return e.overview(p)
    if path=="ollama-start":
        from mui.ollama26 import connect
        return connect(probe=False,preferred=e.preferred(d.get("model")))
    if path=="link-state":
        from mui.ollama26 import status
        return status()
    if path=="info":
        from mui.ollama26 import status
        return {"local":status()}
    if path=="settings":return e.settings(p,d)
    if path=="start":return e.create(d)
    if path=="read":return e.view(e.get(p,d.get("id")))
    if path=="action":return e.change(d)
    if path=="extract":
        data=d.get('data')
        if not isinstance(data,str) or len(data)>5592410:raise ValueError("파일당 4MB까지 첨부할 수 있습니다.")
        try:b=base64.b64decode(data,validate=True)
        except (binascii.Error,ValueError):raise ValueError("파일을 읽을 수 없습니다.") from None
        return {"text":evidence.extract(e.clean(d.get("name"),240),b)}
    if path=="probe":return e.probe(d.get('provider'),d.get('model'))
    if path=="alive":return {"ok":True}
    raise ValueError("잘못된 경로입니다.")
def handle(h,path):
    try:
        host=h.headers.get('Host','')
        if host not in ('127.0.0.1:'+str(h.server.server_port),'localhost:'+str(h.server.server_port)):
            return emit(h,{'error':'로컬 주소에서 다시 열어 주세요.'},403)
        if h.command=='GET' and path.startswith('/team-assets/'):
            name=path[len('/team-assets/'):]
            if name in ASSETS:
                return reply(h,200,(WEB/name).read_bytes(),ASSETS[name])
            return emit(h,{'error':'페이지를 찾을 수 없습니다.'},404)
        if h.command!='POST' or not path.startswith('/api/lumi-team/'):
            return emit(h,{'error':'요청 방식을 확인하세요.'},405)
        if (h.headers.get('Origin')!='http://'+host or h.headers.get('X-Mui')!='1'
            or h.headers.get_content_type()!='application/json' or h.headers.get('Transfer-Encoding')
            or len(h.headers.get_all('Content-Length',[]))!=1):
            h.close_connection=True;return emit(h,{'error':'업무실 창에서 다시 시도하세요.'},403)
        if not e.HOST:
            token=getattr(h.server,'team_token','')
            if not token or not hmac.compare_digest(h.headers.get('X-Team-Session',''),token):
                return emit(h,{"error":"바로가기로 다시 열어 주세요."},403)
        size=int(h.headers.get('Content-Length','0'))
        if not 1<=size<=(5700000 if path.endswith('/extract') else 170000):
            h.close_connection=True;return emit(h,{"error":"요청 크기를 확인하세요."},413)
        try:d=json.loads(h.rfile.read(size).decode('utf-8'))
        except (ValueError,RecursionError):return emit(h,{"error":"요청 내용을 다시 확인하세요."},400)
        if not isinstance(d,dict):raise ValueError('요청 형식을 확인하세요.')
        h.server.last_team_request=time.monotonic()
        result=dispatch(path[len('/api/lumi-team/'):],d)
        return emit(h,result)
    except (BrokenPipeError,ConnectionResetError):return
    except (providers.ProviderError,ValueError) as exc:
        return emit(h,{"error":str(exc)[:300]},400)
    except Exception:
        return emit(h,{"error":"업무 처리 중 오류가 발생했습니다. 자료 형식과 PC의 저장 공간을 확인하세요."},500)

