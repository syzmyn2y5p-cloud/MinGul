"""Single-user, bounded workflows. No model has write, browsing or sending tools."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from . import providers as api

HOST = os.environ.get("LUMI_TEAM_HOST","")
PROJECTS = {"eco":"에코에너지원"} if HOST else {"eco":"에코에너지원","gmet":"지멧","private":"개인"}
TAG = "eco-" + hashlib.sha256(os.path.normcase(HOST).encode()).hexdigest()[:16] if HOST else "standalone"
BASE = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "LumiTeam" / TAG
DB = BASE / "tasks.sqlite"
# 자동 호출은 PC의 Gemma 4 12B로 제한한다. 수동 인계는 사용자가 입력한 답변만 기록한다.
from mui.local_assist import LOCAL_MODEL, depth
MODES = ("local","handoff")
HANDOFF = (
    ("lumi","루미 팀장 · GPT","분석 계획"),
    ("mui","무이 책임 · Claude","실무 검토"),
    ("muru","무루 선임 · Muse","원문 검산"),
    ("lumi","루미 팀장 · GPT","종합 보고"),
)
NAMES = {LOCAL_MODEL:"Gemma 4 12B"}
CHOICES = tuple(NAMES)

def report_requested(text):
    return bool(re.search(r'(?:정식|장문|상세|종합|업무)\s*(?:업무\s*)?보고서|보고서(?:로|를|\s)*\s*(?:써|만들|작성|정리)',text))

def work_label(j):
    if j.get("mode")=="handoff":return "수동 협업 · 직접 인계"
    if j.get("formal"):return "정식 업무보고서"
    return "일반 업무" if j.get("depth")=='general' else "로컬 정밀 분석"

def preferred(value=None):
    if value is None: return CHOICES[0]
    if value not in CHOICES: raise ValueError("사용할 담당 AI를 다시 선택하세요.")
    return value

LOCK=threading.RLock()
running={}
def stamp():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime("%Y-%m-%d %H:%M:%S")
def clean(value,limit=2000):
    if not isinstance(value,str) or len(value)>limit or "\x00" in value:
        raise ValueError(f"입력 내용을 확인해 주세요. 최대 {limit:,}자까지 가능합니다.")
    return value.strip()
def secret(text):
    return re.search(r"(?i)\b(?:sk-(?:ant-|proj-)?[a-z0-9_-]{18,}|AIza[a-z0-9_-]{34,}|[a-z0-9_-]{0,8}api[_ -]?key\s*[=:]\s*['\"]?[\w-]{8,}|bearer +[\w.-]{14,}|-----begin [^\n]*private key)",text)
def validated(text):
    if secret(text):
        raise ValueError("인증 키로 보이는 문구가 있습니다. 지우고 다시 시도해 주세요.")
def project(p):
    if not isinstance(p,str) or p not in PROJECTS:raise ValueError("프로젝트를 다시 선택해 주세요.")
    return p
@contextmanager
def conn():
    with LOCK:
        DB.parent.mkdir(parents=True,exist_ok=True)
        db=sqlite3.connect(DB,timeout=8)
        try:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("CREATE TABLE IF NOT EXISTS job(id TEXT PRIMARY KEY, p TEXT, updated TEXT, body TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS prefs(k TEXT PRIMARY KEY, v TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS calls(m TEXT, who TEXT, n INTEGER, PRIMARY KEY(m,who))")
            with db:yield db
        finally:db.close()
def setting(db,k,default=""):
    r=db.execute("SELECT v FROM prefs WHERE k=?",(k,)).fetchone()
    return r[0] if r else default
def charge(who):
    # Reject stale callers before they reach any legacy provider.
    raise ValueError("이 버전은 PC에 설치한 모델만 사용합니다.")
def fetch(db,p,key):
    r=db.execute("SELECT body FROM job WHERE p=? AND id=?",(project(p),clean(key,40))).fetchone()
    if not r:raise ValueError("이 프로젝트에서 업무를 찾을 수 없습니다.")
    j=json.loads(r[0])
    if j['status']=='running' and j['id'] not in running:
        j.update(status="paused",error="앱이 종료되어 중단됐습니다. 마지막 미완료 단계부터 재개할 수 있습니다.")
        write(db,j)
    return j
def write(db,j):
    j['updated']=stamp()
    j['rev']=j.get('rev',0)+1
    db.execute("INSERT OR REPLACE INTO job VALUES(?,?,?,?)",(j["id"],j["project"],j["updated"],json.dumps(j,ensure_ascii=False)))
def get(p,key):
    with conn() as db:return fetch(db,p,key)
def view(j):
    # Always allow reading the existing job record, including previous versions.
    return dict(j)
def settings(p,fields):
    with conn() as db:
        project(p)
        if 'rules' in fields:
            t=clean(fields['rules'],1500);validated(t)
            db.execute("REPLACE INTO prefs VALUES(?,?)",('rules:'+p,t))
        if 'cap' in fields: raise ValueError("이 버전은 PC에 설치한 모델만 사용합니다.")
        return {"rules":setting(db,'rules:'+p)}
def overview(p):
    p=project(p)
    with conn() as db:
        # 3.1: 목록에는 다섯 항목만 필요하다. 업무마다 본문 전체(자료·단계 기록)를 풀던 것을 필요한 값만 읽게 했다.
        # 앱이 꺼지며 멈춘 '진행 중' 업무만 이전처럼 fetch로 열어 '중단'으로 바로잡는다.
        try:
            rows=db.execute("SELECT id,json_extract(body,'$.title'),json_extract(body,'$.status'),json_extract(body,'$.updated'),"
                            "json_extract(body,'$.mode') FROM job WHERE p=? ORDER BY updated DESC,rowid DESC",(p,)).fetchall()
        except sqlite3.OperationalError:
            rows=[(r[0],None,'running',None,None) for r in db.execute("SELECT id FROM job WHERE p=? ORDER BY updated DESC,rowid DESC",(p,))]
        items=[]
        for key,title,status,updated,mode in rows:
            if status=='running' or None in (title,status,updated,mode):
                rec=fetch(db,p,key)
                items.append({k:rec[k] for k in ('id','title','status','updated','mode')})
            else:
                items.append(dict(id=key,title=title,status=status,updated=updated,mode=mode))
        return dict(items=items,rules=setting(db,'rules:'+p),projects=PROJECTS,host=bool(HOST))
def create(data):
    p=project(data.get("project"))
    mode=data.get("mode","local")
    model=preferred(data.get("model"))
    if mode not in MODES:raise ValueError("방식을 선택해 주세요.")
    req=clean(data.get('request'),2000);src=clean(data.get('source',''),12000); rules=clean(data.get('rules',''),1500)
    if not req:raise ValueError("업무 요청을 적어 주세요.")
    content='\n'.join([req,src,rules]);validated(content)
    level=depth(data.get('depth','general'))
    formal=data.get('formal',report_requested(req))
    if type(formal) is not bool: raise ValueError('보고서 선택을 확인하세요.')
    if mode=='handoff':
        j=dict(id=uuid.uuid4().hex,project=p,title=req.splitlines()[0][:64],request=req,source=src,rules=rules,
               created=stamp(),mode='handoff',depth='general',formal=formal,steps=[],status='waiting',
               error='',approved=False,final='',manualOnly=True)
        with conn() as db:write(db,j)
        return view(j)
    if formal:
        level='analysis'
        if len([x for x in src.splitlines() if x.strip()])<2:
            raise ValueError('정식 업무보고서를 작성하려면 근거 자료를 두 줄 이상 붙여넣거나 파일로 추가하세요.')
    elif len(content)>5500:
        raise ValueError("업무 지시와 자료, 작성 기준을 합쳐 5,500자까지 입력할 수 있습니다. 긴 자료는 정식 업무보고서로 작성하세요.")
    j=dict(id=uuid.uuid4().hex,project=p,title=req.splitlines()[0][:64],request=req,source=src,rules=rules,
           created=stamp(),mode=mode,model=model,depth=level,formal=formal,steps=[],status='paused',error='',approved=False,final='')
    return launch(j,data)
def launch(j,d):
    assist=j.get('mode')=='handoff' and j.get('manualOnly') is True and d.get('action')=='assist'
    if (j.get('mode')!='local' and not assist) or j.get('steps'):
        raise ValueError("이전 업무는 지시·자료 다시 쓰기에서 새로 분석할 수 있습니다.")
    target=preferred(d.get('model'))
    with LOCK:
        if running:raise ValueError("현재 분석을 마친 뒤 실행하세요.")
    # 날짜·품목·필지 열이 명확한 표는 모델 응답과 관계없이 동일한 행을 계산한다.
    if not assist and j.get('source'):
        from . import ledger33
        ledger=ledger33.query(j['source'],j['request'],j.get('rules',''))
        if ledger is not None:
            message=ledger33.report(ledger,j.get('formal'),j.get('depth')=='analysis')
            with conn() as db:
                if j.get('rev') and fetch(db,j['project'],j['id'])['rev']!=j['rev']:
                    raise ValueError('작업이 변경됐습니다. 다시 열어 주세요.')
                j.update(ledger33=ledger,actualModel='',error='')
                record(j,'local',work_label(j)+' · 로컬 검산','local',message,'계산 · 모델 호출 없음')
                write(db,j)
            return view(j)
    from mui.ollama26 import ensure_ready
    state=ensure_ready(preferred=target)
    if not state.get("ok"):
        raise ValueError(state.get("message") or "로컬 모델 연결을 확인하지 못했습니다.")
    model=api.resolve_local(target)
    if model!=state.get("model"):raise ValueError("설치된 모델이 변경됐습니다. 다시 실행하세요.")
    if model not in NAMES: raise ValueError("로컬 모델을 확인할 수 없습니다.")
    if not assist:j.update(model=target,actualModel=model,depth=depth(j.get('depth','analysis')))
    with LOCK:
        if running:raise ValueError("현재 작업이 끝난 후 실행해 주세요. 동시에 두 작업을 요청할 수 없습니다.")
        key=j['id']
        with conn() as db:
            if j.get('rev') and fetch(db,j['project'],key)['rev']!=j['rev']:raise ValueError('작업이 변경됐습니다. 다시 열어 주세요.')
            j.update(status='running',error='')
            write(db,j)
        running[key]=threading.Event()
        threading.Thread(target=worker,args=(j['project'],key,running[key]),daemon=True).start()
        return view(j)
def record(j,role,title,kind,out,model):
    out=clean(out,16000)
    if not out:raise ValueError("빈 답변입니다. 응답을 확인해 주세요.")
    validated(out)
    j["steps"].append(dict(role=role,label=title,provider=kind,model=model,text=out,at=stamp()))
    j.update(status='review',final=out)
def worker(p,key,stop):
    try:
        j=get(p,key)
        if stop.is_set() or j["status"]!="running":return
        assist=j.get('mode')=='handoff' and j.get('manualOnly') is True
        model=LOCAL_MODEL if assist else j.get("actualModel")
        if not assist and (j.get('mode')!='local' or model not in NAMES):
            raise ValueError("담당 AI 설정을 확인하세요.")
        if assist:
            from .verified import grounded_local
            result=grounded_local(dict(j,depth='analysis',formal=False),model)
        elif j.get('formal') is True:
            from .formal29 import generate
            result=generate(j,model,stop)
        else:
            from .verified import grounded_local
            result=grounded_local(j,model)
        with conn() as db:
            j=fetch(db,p,key)
            if stop.is_set() or j['status']!='running':return
            if assist:
                result=clean(result,16000)
                validated(result)
                if not result:raise ValueError('근거 정리 결과가 비어 있습니다.')
                j.update(status='waiting',support=dict(model=model,text=result,at=stamp()))
            else:
                from .formal29 import Fixed
                # 3.1: 코드 계산만으로 만든 정형 집계는 모델이 쓴 것으로 적지 않는다.
                by='집계 계산 · 모델 호출 없음' if isinstance(result,Fixed) else NAMES[model]
                record(j,'local',work_label(j)+' · '+by,'local',str(result),model)
            write(db,j)
    except Exception as exc:
        msg=str(exc) if isinstance(exc,(api.ProviderError,ValueError)) else "요청을 처리할 수 없습니다. 연결 상태와 자료 길이를 확인하세요."
        with conn() as db:
            j=fetch(db,p,key)
            if not stop.is_set():j.update(status='failed',error=msg[:300]);write(db,j)
    finally:
        with LOCK:
            try:
                if stop.is_set():
                    with conn() as db:
                        j=fetch(db,p,key)
                        if j['status']=='running':j.update(status='paused',error='중단했습니다. 처리 중이던 응답은 저장하지 않았습니다.');write(db,j)
            finally:
                running.pop(key,None)
def change(d):
    p=project(d.get('project'));key=clean(d.get('id'),40);a=d.get('action')
    with conn() as db:
        j=fetch(db,p,key)
        if type(d.get('rev')) is not int or d['rev'] != j['rev']:
            raise ValueError('상태가 변경됐습니다. 다시 열어 주세요.')
        if a=='stop' and key in running and j['status']=='running':
            running[key].set()
            return dict(view(j),stopping=True)
        if key in running:raise ValueError('실행 중입니다.')
        if a=='remove':
            db.execute("DELETE FROM job WHERE p=? AND id=?",(p,key))
            return {"removed":True}
        if j['mode']=='handoff' and j.get('manualOnly') is True and j['status'] in ('waiting','paused','failed'):
            idx=len(j['steps'])
            if a=='assist':
                if idx or j.get('support') or not j['source'].strip():
                    raise ValueError('첫 단계에서 검토 자료가 있을 때만 근거를 정리할 수 있습니다.')
            elif a=='reply':
                if type(d.get('stage')) is not int or d['stage']!=idx or idx>=len(HANDOFF):
                    raise ValueError('현재 인계 단계를 다시 확인하세요.')
                text=clean(d.get('answer'),16000)
                if not text:raise ValueError('직접 받은 답변을 입력하세요.')
                validated(text)
                role,person,label=HANDOFF[idx]
                j['steps'].append(dict(role=role,label=person+' · '+label,provider='manual',
                                       model='직접 입력',text=text,at=stamp()))
                j.update(status='waiting',error='')
                if len(j['steps'])==len(HANDOFF):j.update(status='review',final=text)
                write(db,j)
                return view(j)
            else:
                raise ValueError('인계 자료를 확인한 후 받은 답변을 입력하세요.')
        elif a=='approve' and j['status']=='review':
            final=clean(d.get('final'),16000)
            if not final:raise ValueError("최종 보고가 비어 있습니다.")
            validated(final)
            j.update(final=final,status='approved',approved=True,approvedAt=stamp())
        elif a=='resume' and j['status'] in ('failed','paused') and j['mode']=='local':
            pass
        else:raise ValueError("현재 단계에서 사용할 수 없는 기능입니다.")
        if a not in ('resume','assist'):
            write(db,j)
            return view(j)
    return launch(j,d)
def probe(who,target=None):
    if who!='local': raise ValueError("이 PC의 담당 AI만 시험할 수 있습니다.")
    from mui.ollama26 import connect
    return connect(probe=True, preferred=preferred(target))
