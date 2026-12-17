"""로컬 Ollama 실행과 짧은 응답 확인. 사용자 자료, API 키, 모델 다운로드를 사용하지 않는다."""
from pathlib import Path
from http.client import HTTPConnection, HTTPException
import contextlib,json,os,subprocess,threading,time
from . import local_assist

_LOCK=threading.Lock()
_CHILD=None
_PORT=11434

def local_port():
    return _PORT

def _free_port():
    import socket
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as sock:
        sock.bind(('127.0.0.1',0))
        return sock.getsockname()[1]

def _installed():
    # 설정값이나 폴더에서 발견한 실행 파일은 사용하지 않는다.
    home=Path(os.environ.get('USERPROFILE') or Path.home())
    folders=[home/'AppData/Local/Programs/Ollama',Path('C:/Program Files/Ollama')]
    for folder in folders:
        p=folder/'ollama.exe'
        if p.is_file() and p.resolve()==p.absolute() and p.stat().st_size>0:
            return p
    return None

def _ready():
    con=HTTPConnection('127.0.0.1',local_port(),timeout=2.4)
    try:
        con.request('GET','/api/version')
        r=con.getresponse()
        raw=r.read(1024)
        value=json.loads(raw) if r.status==200 else {}
        return 'ok' if isinstance(value,dict) and value.get('version') else 'other'
    except ConnectionRefusedError:
        return 'off'
    except (ValueError,HTTPException,OSError):
        return 'unknown'
    finally:
        con.close()

def _start(private=False):
    global _CHILD,_PORT
    exe=_installed()
    if not exe or os.name!='nt':
        return 'Ollama 설치 위치를 확인할 수 없습니다. 시작 메뉴에서 Ollama를 실행해 주세요.'
    if _CHILD is None or _CHILD.poll() is not None:
        if private:
            _PORT=_free_port()
        env=os.environ.copy()
        for k in list(env):
            if k.endswith(('_API_KEY','_TOKEN')) or k.startswith('OLLAMA_') and k not in ('OLLAMA_MODELS','OLLAMA_NUM_PARALLEL'):
                env.pop(k,None)
        env.update(OLLAMA_NUM_PARALLEL='1',OLLAMA_HOST='127.0.0.1:'+str(local_port()),OLLAMA_NO_CLOUD='1',OLLAMA_KEEP_ALIVE=local_assist.IDLE_KEEP_ALIVE,OLLAMA_MAX_LOADED_MODELS='1')
        try:
            _CHILD=subprocess.Popen([str(exe),'serve'],cwd=exe.parent,env=env,stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                creationflags=subprocess.CREATE_NO_WINDOW,close_fds=True)
        except OSError:
            return 'Ollama 실행이 차단됐습니다. 시작 메뉴에서 실행한 뒤 다시 확인해 주세요.'
    for _ in range(22):
        time.sleep(.35)
        if _CHILD.poll() is not None:break
        if _ready()=='ok' and _CHILD.poll() is None:return ''
    return 'Ollama가 준비되지 않았습니다. 시작 메뉴에서 Ollama를 열고 다시 확인해 주세요.'

def _connect(probe=False,preferred=local_assist.LOCAL_MODEL):
    with _LOCK:
        # If the default port is occupied by an unresponsive service, start the installed
        # runtime on an OS-assigned loopback port. Never terminate an existing service.
        private=local_port()!=11434
        stale=private and (_CHILD is None or _CHILD.poll() is not None)
        state='off' if stale else _ready()
        failure=''
        if state!='ok':
            failure=_start(private=private or state!='off')
            if failure and not private and local_port()==11434 and _CHILD and _CHILD.poll() is not None:
                failure=_start(private=True)
        if failure:return dict(ok=False,message=failure,models=[])
        models=local_assist.status()['models']
        actual=local_assist.choose_model(preferred,models)
        if not actual:
            return dict(ok=False,message='이 PC의 Ollama에서 Gemma 4 12B 설치를 확인해 주세요.',models=[])
        label=local_assist.model_label(actual)
        info=dict(models=models,model=actual,modelLabel=label,preferred=preferred,fallback=False,responded=False)
        if not probe:
            return dict(info,ok=True,message='Ollama 연결 · '+label+' · 요청 시 실행')
        try:
            t=time.monotonic()
            from lumiteam import providers
            providers.probe('local',model=actual)
            elapsed=round(time.monotonic()-t,1)
            return dict(info,ok=True,responded=True,seconds=elapsed,message=f'실제 응답 확인 · {label} · {elapsed:g}초')
        except (ValueError,providers.ProviderError,OSError) as exc:
            return dict(info,ok=False,message='모델 응답 확인 실패 · '+str(exc)[:125])


# 시작 및 재연결은 버전·설치 목록만 확인한다. 명시적 응답 시험만 모델로 OK를 생성한다.
_state_lock=threading.Lock()
_check_lock=threading.Lock()
_state={'ok':False,'state':'pending','responded':False,'models':[],'message':'Ollama 자동 연결 중'}
_thread=None
_wake=threading.Event()
_stop=threading.Event()

def _set(value):
    global _state
    with _state_lock:
        _state=dict(value)
        _state['models']=list(_state.get('models') or [])
        _state['checkedAt']=time.time()
    return dict(_state)

def connection():
    with _state_lock:
        return dict(_state)

def connect(probe=False,preferred=local_assist.LOCAL_MODEL):
    if preferred not in local_assist.LOCAL_MODELS:
        raise ValueError('이 PC에서 사용할 담당 AI를 선택하세요.')
    before=time.monotonic()
    with _check_lock:
        old=connection()
        if old.get('preferred')==preferred and old.get('responded') and old.get('checkedAt',0)>=time.time()-(time.monotonic()-before):
            return old
        try:
            result=_connect(probe=probe,preferred=preferred)
        except Exception:
            result=dict(ok=False,models=[],message='Ollama 준비를 기다리는 중입니다.')
        result.setdefault('responded',False)
        result['preferred']=preferred
        result['state']='ready' if result.get('responded') else ('standby' if result.get('ok') else 'retry')
        return _set(result)

def _step():
    old=connection()
    preferred=old.get('preferred',local_assist.LOCAL_MODEL)
    if old.get('state') in ('ready','standby') and (local_port()==11434 or (_CHILD and _CHILD.poll() is None)) and _ready()=='ok':
        names=local_assist.status()['models']
        if names and old.get('model')==local_assist.choose_model(preferred,names):
            if old.get('responded') and time.time()-old.get('checkedAt',0)>30:
                with _state_lock:
                    if _state.get('checkedAt')==old.get('checkedAt'):
                        _state.update(state='standby',responded=False,message='Ollama 연결 · 요청 시 실행')
                        _state.pop('seconds',None)
            if names!=old['models']:
                with _state_lock:
                    if _state.get('checkedAt')==old['checkedAt']:_state['models']=names
            return True
    _set(dict(state='pending',ok=False,responded=False,models=[],preferred=preferred,message='Ollama 자동 연결 중'))
    return bool(connect(False,preferred).get('ok'))

def _monitor():
    delay=2
    while not _stop.is_set():
        try:ok=_step()
        except Exception:
            ok=False
            _set(dict(ok=False,state='retry',responded=False,models=[],message='Ollama 연결 재시도 중'))
        if _stop.is_set():return
        _wake.wait(15 if ok else delay)
        _wake.clear()
        delay=2 if ok else min(60,delay*2)

def auto_start():
    global _thread
    with _state_lock:
        if _thread and _thread.is_alive():return
        _stop.clear()
        _thread=threading.Thread(target=_monitor,daemon=True,name='eco-ollama-watch')
        _thread.start()

def status():
    if _thread and _thread.is_alive():return connection()
    known=local_assist.status()
    old=connection()
    if old.get('responded') and old.get('model') in known['models']:return old
    return dict(known,state='standby',responded=False,ok=bool(known['models']))

def ensure_ready(preferred=local_assist.LOCAL_MODEL):
    if preferred not in local_assist.LOCAL_MODELS:raise ValueError('담당 AI를 확인하세요.')
    old=connection()
    if old.get('state') in ('standby','ready') and old.get('ok') and old.get('preferred')==preferred and _ready()=='ok' and old.get('model')==local_assist.resolve_model(preferred):
        return old
    return connect(False,preferred)

def stop_watching():
    _stop.set()
    _wake.set()
    if local_port()!=11434 and _CHILD and _CHILD.poll() is None:
        with contextlib.suppress(OSError):
            _CHILD.terminate()
