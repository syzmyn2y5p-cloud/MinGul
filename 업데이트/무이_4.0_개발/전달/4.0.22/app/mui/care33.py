"""사용자별 백업 · 일정 알림 · 단축키. 외부 서비스와 통신하지 않는다."""
import ctypes
from ctypes import wintypes as wt
from contextlib import closing
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid

_KST = dt.timezone(dt.timedelta(hours=9))
_DEFAULTS = dict(backup=True, notifications=True, hotkey=True)
_LOCK = threading.RLock()
_BACKUP = threading.Lock()
_WAKE = threading.Event()
_KEYS = threading.Event()
_EXIT = threading.Event()
_threads = []
_active = False
_message = '꺼짐'
_backup_state = ''
_last_attempt = 0
_last_tick = 0
_ARCHIVES = Path(__file__).resolve().parents[1]/'data'/'archives'
_BASIC = ('_설정/설정.json', '_설정/경영현황.json',
          '_공장원료입고/설정.json', '_색인/index.json',
          '_업무관리/진행기록.sqlite', '_업무관리/보고메모.sqlite',
          '_공장원료입고/입고원장.db', '계약증빙.sqlite', '작업환경33.sqlite',
          '_업무관리/회사수금계획.sqlite', '_업무관리/발전사입찰.sqlite')
_NAMES = _BASIC + ('업무실/tasks.sqlite',)
_DB = ('.sqlite', '.db')
_RETAIN = 14
_SAFE_AREAS = {'server', 'backup', 'alerts', 'database', 'hotkey', 'settings', 'folder', 'worker'}
_CATEGORIES = {FileNotFoundError:'파일 없음', PermissionError:'접근 권한', sqlite3.Error:'DB 점검',
               TimeoutError:'시간 초과', ValueError:'형식 오류', OSError:'시스템 오류', MemoryError:'메모리 부족'}


def _now():
    return dt.datetime.now(_KST)


def _key(store):
    return hashlib.sha256(os.path.normcase(str(Path(store).resolve())).encode()).hexdigest()[:16]


def _base(store):
    base = Path(os.environ.get('LOCALAPPDATA') or Path.home()/'AppData'/'Local').resolve()
    dest = base/'LumiCare33'/_key(store)
    if dest.resolve()!=dest:
        raise ValueError('로컬 백업 연결 경로를 확인해 주세요.')
    return dest


def _json(path, default):
    try:
        return json.loads(path.read_text('utf-8-sig'))
    except (OSError, ValueError):
        return default


def _save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(json.dumps(value, ensure_ascii=False, indent=1).encode())
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def report(store, area, exc):
    """예외 문자열·호출 인수·고객명·경로는 남기지 않는다."""
    try:
        with _LOCK:
            path = _base(store)/'diagnostics.json'
            rows = _errors(store)
            code = next((label for k,label in _CATEGORIES.items() if isinstance(exc,k)), '처리 오류')
            rows.insert(0, dict(time=_now().strftime('%Y-%m-%d %H:%M:%S'),
                                area=area if area in _SAFE_AREAS else 'server', code=code))
            _save(path, rows[:50])
    except Exception:
        pass


def _errors(store):
    rows = _json(_base(store)/'diagnostics.json', [])
    if not isinstance(rows,list):
        return []
    return [dict(time=r['time'],area=r['area'],code=r['code']) for r in rows
            if isinstance(r,dict) and isinstance(r.get('area'),str) and r['area'] in _SAFE_AREAS
            and r.get('code') in (*_CATEGORIES.values(),'처리 오류')
            and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}', str(r.get('time','')))]


def _prefs(store):
    raw = _json(_base(store)/'prefs.json', {})
    if not isinstance(raw, dict):
        raw={}
    return {k:raw.get(k,default) is True for k,default in _DEFAULTS.items()}


def _files(store):
    root = Path(store).resolve()
    for name in _BASIC:
        path = root/name
        if path.is_file():
            if path.resolve()!=path:
                raise ValueError('백업 대상 연결 경로')
            yield name, path
    from lumiteam import engine
    path = Path(engine.DB)
    if path.is_file():
        if path.resolve()!=path.absolute():
            raise ValueError('업무실 연결 경로')
        yield '업무실/tasks.sqlite', path


def _open(path):
    c = sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=1)
    c.execute('PRAGMA query_only=ON')
    return c


def _check(db):
    if db.execute('PRAGMA quick_check(1)').fetchone() != ('ok',):
        raise sqlite3.DatabaseError('DB 검사 실패')


def _data(path):
    if path.stat().st_size>64*1024*1024:
        raise ValueError('백업 용량 확인')
    if path.suffix not in _DB:
        value=path.read_bytes()
        json.loads(value.decode('utf-8-sig'))
        return value
    # 원장 WAL을 생략하지 않도록 SQLite의 온라인 백업으로 스냅샷을 만든다.
    until=time.monotonic()+15
    def limit(status,left,total):
        if time.monotonic()>until:
            raise TimeoutError()
    with closing(_open(path)) as src, closing(sqlite3.connect(':memory:')) as mem:
        src.backup(mem,pages=128,progress=limit,sleep=0.08)
        _check(mem)
        return mem.serialize()


class _Blob(ctypes.Structure):
    _fields_=[('n',wt.DWORD),('p',ctypes.c_void_p)]


def _protect(data, decrypt=False):
    """현재 로그인한 Windows 계정의 DPAPI. 보호 실패 시 평문 저장 금지."""
    if os.name!='nt':
        raise OSError('Windows 계정 필요')
    srcbuf=ctypes.create_string_buffer(data,len(data))
    src=_Blob(len(data),ctypes.addressof(srcbuf))
    dst=_Blob()
    api=ctypes.WinDLL('crypt32',use_last_error=True)
    fn=api.CryptUnprotectData if decrypt else api.CryptProtectData
    fn.argtypes=[ctypes.POINTER(_Blob),ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,
                 ctypes.c_void_p,wt.DWORD,ctypes.POINTER(_Blob)]
    fn.restype=wt.BOOL
    if not fn(ctypes.byref(src),None,None,None,None,1,ctypes.byref(dst)):
        raise ctypes.WinError(ctypes.get_last_error())
    free=ctypes.WinDLL('kernel32').LocalFree
    free.argtypes=[ctypes.c_void_p]
    free.restype=ctypes.c_void_p
    try:
        return ctypes.string_at(dst.p,dst.n)
    finally:
        free(dst.p)


def _history(store):
    folder=_base(store)
    if not folder.is_dir():
        return []
    rows=[]
    for path in folder.iterdir():
        if not re.fullmatch(r'20\d{6}-\d{6}-[a-f0-9]{8}',path.name) or path.resolve()!=path or not path.is_dir():
            continue
        doc=_json(path/'manifest.json',{})
        if isinstance(doc,dict) and doc.get('store')==_key(store) and doc.get('schema')==1 and isinstance(doc.get('files'),list):
            rows.append((path,doc))
    return sorted(rows,key=lambda p:(p[0].name[:15],p[0].stat().st_mtime_ns),reverse=True)


def _prune(store):
    # 기존 날짜별 첫 백업은 보존하며 자체 생성한 오래된 파일만 제한한다.
    keep_days = set()
    for folder, item in _history(store):
        if len(keep_days)<_RETAIN or folder.name[:8] in keep_days:
            keep_days.add(folder.name[:8])
            continue
        parts = list(folder.iterdir())
        if any(f.resolve()!=f or not f.is_file() or not re.fullmatch(r'(manifest\.(json|ec33)|\d{2}\.ec33)',f.name) for f in parts):
            continue
        try:
            _verify_manifest(folder,item)
        except (ValueError,OSError):
            continue
        for f in parts:
            f.unlink()
        folder.rmdir()


def _metadata(item):
    return json.dumps(item,sort_keys=True,separators=(',',':')).encode()


def _verify_manifest(folder, item):
    meta=folder/'manifest.ec33'
    if (meta.resolve()!=meta or meta.stat().st_size>65536 or not item.get('files') or
            _protect(meta.read_bytes(),True)!=_metadata(item)):
        raise ValueError('백업 목록 무결성 확인 필요')


def _unpack(store, folder, item):
    _verify_manifest(folder,item)
    if item['store']!=_key(store):
        raise ValueError('보관함 불일치')
    seen=set()
    for idx,rec in enumerate(item['files']):
        label=rec['name']
        if label not in _NAMES or label in seen:
            raise ValueError('항목 불일치')
        seen.add(label)
        path=folder/f'{idx:02}.ec33'
        if path.resolve()!=path or path.stat().st_size>70*1024*1024:
            raise ValueError('백업 경로 확인')
        data=_protect(path.read_bytes(),True)
        if hashlib.sha256(data).hexdigest()!=rec['hash']:
            raise ValueError('지문 불일치')
        yield label,data


def restore_to(store, snapshot, dest):
    """관리자용. 새 폴더에만 복원하고 원본은 바꾸지 않는다."""
    found=next((pair for pair in _history(store) if pair[0].name==snapshot), None)
    if not found:
        raise ValueError('보관 기록 확인')
    dest=Path(dest).absolute()
    if dest.exists() or dest.resolve()!=dest or dest.is_relative_to(Path(store).resolve()):
        raise ValueError('보관함 외부의 새 폴더 필요')
    with tempfile.TemporaryDirectory(dir=dest.parent) as td:
        stage=Path(td)/'restored'
        for name,data in _unpack(store,*found):
            path=stage/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data)
            if path.suffix in _DB:
                with closing(_open(path)) as db:
                    _check(db)
        stage.rename(dest)
    return len(found[1]['files'])


def _backup(store):
    global _backup_state
    if not _BACKUP.acquire(False):
        return
    try:
        _backup_state='백업 중'
        base=_base(store)
        base.mkdir(parents=True,exist_ok=True)
        if not Path(store).is_dir():
            raise FileNotFoundError()
        inputs=list(_files(store))
        if not inputs:
            _backup_state='저장할 자료 없음'
            return
        if shutil.disk_usage(base).free < sum(path.stat().st_size for _,path in inputs)+128*1024*1024:
            raise OSError('공간 부족')
        with tempfile.TemporaryDirectory(dir=base) as tmp:
            stage=Path(tmp)/'pending'
            stage.mkdir()
            timestamp=_now()
            target=base/(timestamp.strftime('%Y%m%d-%H%M%S-')+uuid.uuid4().hex[:8])
            item=dict(schema=1,store=_key(store),at=timestamp.strftime('%Y-%m-%d %H:%M:%S'),files=[])
            for idx,(name,path) in enumerate(inputs):
                data=_data(path)
                item['files'].append(dict(name=name,hash=hashlib.sha256(data).hexdigest()))
                (stage/f'{idx:02}.ec33').write_bytes(_protect(data))
            (stage/'manifest.ec33').write_bytes(_protect(_metadata(item)))
            for _ in _unpack(store,stage,item):
                pass
            _save(stage/'manifest.json',item)
            stage.rename(target)
        _backup_state='백업 완료'
        _prune(store)
    except Exception as exc:
        _backup_state='백업 확인 필요'
        report(store,'backup',exc)
    finally:
        _BACKUP.release()


def _range_end(text):
    """계약·공급기간의 명시된 연도만 사용. 계약일이나 파일 수정일로 기간을 추정하지 않는다."""
    m=re.fullmatch(r'(\d{4})[.-](\d{1,2})[.-](\d{1,2})[~∼～](?:(\d{4})[.-])?(\d{1,2})[.-](\d{1,2})',
                   re.sub(r'\s+','',str(text or '')))
    if not m:
        return None
    try:
        start=dt.date(*map(int,m.group(1,2,3)))
        end=dt.date(int(m[4] or m[1]),int(m[5]),int(m[6]))
        if start<=end:
            return end.isoformat()
    except ValueError:
        pass
    return None


def _schedule(store):
    now=_now().date()
    rows=[]
    codes=set()
    invalid=[]
    def add(kind,title,due,source,ref,amount=None,closed=False,manual=False,**extra):
        if not due:
            return
        try:
            day=dt.date.fromisoformat(str(due))
        except ValueError:
            invalid.append(kind)
            return
        rows.append(dict(kind=kind, title=str(title or kind)[:180],due=day.isoformat(),
                         days=(day-now).days, source=source, ref=str(ref),
                         amount=amount if type(amount) is int else None,
                         closed=bool(closed), manual=manual, **extra))

    def tables(c):
        return {row[0] for row in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    root=Path(store)
    track = root/'_업무관리/진행기록.sqlite'
    ledger = root/'_공장원료입고/입고원장.db'
    if track.is_file():
        try:
            with closing(_open(track)) as c:
                names=tables(c)
                if 'actions' in names:
                    acts=c.execute("""SELECT a.id,a.title,a.due,a.status FROM actions a
                        JOIN (SELECT id,max(version) v FROM actions GROUP BY id) b
                        ON a.id=b.id AND a.version=b.v WHERE a.due<>'' """)
                    for key,title,due,state in acts:
                        add('입찰' if '입찰' in title else '업무 기한',title,due,'직접 등록',key,
                            closed=state=='처리 완료',manual=True)
                if 'notes' in names:
                    for key,due,state in c.execute("SELECT id,due,status FROM notes WHERE due<>''"):
                        add('업무 기한','원본 연결 업무 · '+str(key)[-6:],due,'업무 기록',key,
                            closed=state=='처리 완료')
        except (OSError,sqlite3.Error):
            invalid.append('진행기록')

    if ledger.is_file():
        try:
            with closing(_open(ledger)) as c:
                names=tables(c)
                if 'customer_contract' in names:
                    clients={}
                    payers={}
                    for key,code,company,end,state in c.execute('SELECT id,code,customer,end_date,status FROM customer_contract'):
                        clients[key]=f'{company} · {code}'
                        payers[key]=str(company or '')
                        if end:
                            codes.add((str(code).strip(),end))
                            add('계약 종료',clients[key],end,'운영 원장',key,closed=state!='진행')
                    if {'billing','billing_detail','receipt'}.issubset(names):
                        from . import ops
                        c.row_factory=sqlite3.Row
                        for b in ops._billing_rows(c):
                            if b['outstanding']>0 and not b['voidedAt']:
                                company=clients.get(b['contractId'],'')
                                add('수금 예정',f'{company} · 청구 {b["id"]}',b['dueDate'],'운영 원장',
                                    b['id'],b['outstanding'],payer=payers.get(b['contractId'],''))
        except (OSError,sqlite3.Error,KeyError,IndexError,ValueError):
            invalid.append('운영 원장')
    for kind in ('contracts','cash'):
        records=None
        if kind=='cash':
            from . import cash_import333,cash332
            try:
                forecasts=cash332.calendar_forecasts(store)
            except (OSError,sqlite3.Error,ValueError,TypeError,ArithmeticError,KeyError):
                forecasts=[]
                invalid.append('직접 입력한 수금 계획')
            records=cash_import333.calendar_rows(store,invalid,forecasts=forecasts)
        if records is None:
            records=_json(_ARCHIVES/(kind+'.json'),None)
        if not isinstance(records,list):
            invalid.append('계약 원장' if kind=='contracts' else '수금 계획')
            continue
        for i,r in enumerate(records):
            if not isinstance(r,dict):
                continue
            title=' · '.join(str(t) for t in (r.get('company'),r.get('title')) if t)
            details=r.get('details') or {}
            if not isinstance(details, dict):
                continue
            if kind=='contracts' and r.get('counted') is True:
                due=_range_end(details.get('계약·공급기간'))
                code=str(details.get('번호') or '').strip()
                if not due:
                    invalid.append('계약 기간')
                if code and (code,due) in codes:
                    continue
                state=r.get('status','')
                add('계약 종료',title+(' · '+state if state else ''),due,'계약 원장',
                    code or i+1,closed=state in ('납품완료','계약 종료','취소'))
            elif kind=='cash' and r.get('status')=='수금 예정':
                amount=details.get('부가세 포함(원)')
                if isinstance(amount,str) and re.fullmatch(r'\d{1,3}(?:,\d{3})+|\d+',amount) and len(amount)<22:
                    amount=int(amount.replace(',',''))
                if isinstance(amount,float) and amount.is_integer():
                    amount=int(amount)
                add('수금 예정',title,r.get('date'),'수금 계획',i+1,amount,
                    payer=str(r.get('company') or ''), conditional=bool(r.get('conditional')),
                    manualPlan=bool(r.get('forecastId')), planSource=bool(r.get('cashOriginal') or r.get('forecastId')))

    rows.sort(key=lambda row:(row['days'],row['kind'],row['title']))
    return rows,sorted(set(invalid))


def _tray(n, center=False, text=''):
    """잠금 화면에는 업무명·상대방·금액을 표시하지 않는다."""
    if os.name!='nt':
        return False
    user=ctypes.WinDLL('user32',use_last_error=True)
    shell=ctypes.WinDLL('shell32',use_last_error=True)
    class Notify(ctypes.Structure):
        _fields_=[('cbSize',wt.DWORD),('hWnd',wt.HWND),('uID',wt.UINT),
                  ('uFlags',wt.UINT),('uCallbackMessage',wt.UINT),('hIcon',wt.HICON),
                  ('szTip',ctypes.c_wchar*128),('dwState',wt.DWORD),('dwStateMask',wt.DWORD),
                  ('szInfo',ctypes.c_wchar*256),('uTimeout',wt.UINT),('szInfoTitle',ctypes.c_wchar*64),
                  ('dwInfoFlags',wt.DWORD),('guidItem',ctypes.c_byte*16),('hBalloonIcon',wt.HICON)]
    user.CreateWindowExW.argtypes=[wt.DWORD,wt.LPCWSTR,wt.LPCWSTR,wt.DWORD,
        ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,wt.HWND,wt.HMENU,wt.HINSTANCE,wt.LPVOID]
    user.CreateWindowExW.restype=wt.HWND
    user.DestroyWindow.argtypes=[wt.HWND]
    user.LoadIconW.argtypes=[wt.HINSTANCE,wt.LPVOID]
    user.LoadIconW.restype=wt.HICON
    shell.Shell_NotifyIconW.argtypes=[wt.DWORD,ctypes.POINTER(Notify)]
    shell.Shell_NotifyIconW.restype=wt.BOOL
    window=user.CreateWindowExW(0,'STATIC','에코에너지원 일정',0,0,0,0,0,None,None,None,None)
    if not window:
        return False
    note=Notify(cbSize=ctypes.sizeof(Notify), hWnd=window, uID=1,
                uFlags=2|4, hIcon=user.LoadIconW(None,32516),szTip='에코에너지원 통합관리')
    try:
        if not shell.Shell_NotifyIconW(0,ctypes.byref(note)):
            return False
        note.uFlags=16
        note.szInfoTitle='에코에너지원 · 마감 일정'
        note.szInfo=f'당일 또는 1·3·7일 뒤 마감 일정 {n}건이 있습니다. 통합관리에서 확인하세요.'
        if center:
            note.szInfoTitle='에코에너지원 · 자동화 센터'
            note.szInfo='확인할 작업이 있습니다. 통합관리에서 결과를 확인하세요.'
        if text:                                   # 4.0.22: 계근 자료 연결 알림
            note.szInfoTitle='에코에너지원 · 계근 자료'
            note.szInfo=text[:250]
        note.dwInfoFlags=1
        if not shell.Shell_NotifyIconW(1,ctypes.byref(note)):
            return False
        # 만든 창에서만 메시지를 처리하며 알림 아이콘은 메모리에 유지하지 않는다.
        msg=wt.MSG()
        user.PeekMessageW.argtypes=[ctypes.POINTER(wt.MSG),wt.HWND,wt.UINT,wt.UINT,wt.UINT]
        end=time.monotonic()+9
        while time.monotonic()<end:
            while user.PeekMessageW(ctypes.byref(msg),window,0,0,1):
                user.TranslateMessage(ctypes.byref(msg))
                user.DispatchMessageW(ctypes.byref(msg))
            time.sleep(.1)
        return True
    finally:
        shell.Shell_NotifyIconW(2,ctypes.byref(note))
        user.DestroyWindow(window)


def _notify(store):
    now=_now()
    if now.hour<9 or now.hour>=20:
        return
    path=_base(store)/'notified.json'
    sent=_json(path,{})
    candidates=_schedule(store)[0]
    pending=[]
    for r in candidates:
        if r['closed'] or r['days'] not in (0,1,3,7):
            continue
        pending.append(hashlib.sha256(json.dumps(r,sort_keys=True,ensure_ascii=False).encode()).hexdigest())
    today=now.date().isoformat()
    old=set(sent.get('ids',[])) if isinstance(sent,dict) and sent.get('date')==today else set()
    fresh=set(pending)-old
    if not fresh:
        return
    if _tray(len(fresh)):
        _save(path,dict(date=today,ids=sorted(old|fresh)))
    else:
        report(store,'alerts',OSError())


def _keys(store, launch):
    global _active,_message
    if os.name!='nt':
        return
    user=ctypes.WinDLL('user32',use_last_error=True)
    user.RegisterHotKey.argtypes=[wt.HWND,ctypes.c_int,wt.UINT,wt.UINT]
    user.RegisterHotKey.restype=wt.BOOL
    user.UnregisterHotKey.argtypes=[wt.HWND,ctypes.c_int]
    user.PeekMessageW.argtypes=[ctypes.POINTER(wt.MSG),wt.HWND,wt.UINT,wt.UINT,wt.UINT]
    msg=wt.MSG()
    attempt=0
    try:
        while not _EXIT.is_set():
            requested=_prefs(store)['hotkey']
            if requested and not _active and time.monotonic()>=attempt:
                _active=bool(user.RegisterHotKey(None,20833,0x4000|1|2,0x77)) # Ctrl Alt F8, MOD_NOREPEAT
                code=0 if _active else ctypes.get_last_error()
                _message='Ctrl + Alt + F8' if _active else ('Windows 등록 권한 확인 · 앱 안에서 Ctrl + K' if code==5 else '다른 프로그램의 단축키 사용 여부 확인 · 앱 안에서 Ctrl + K')
                attempt=time.monotonic()+60
            elif not requested:
                if _active:
                    user.UnregisterHotKey(None,20833)
                    _active=False
                attempt=0
                _message='꺼짐'
            deadline=time.monotonic()+45
            while _active and not _EXIT.is_set() and not _KEYS.is_set() and time.monotonic()<deadline:
                if user.PeekMessageW(ctypes.byref(msg),None,0x0312,0x0312,1) and msg.wParam==20833:
                    if _prefs(store)['hotkey']:
                        launch()
                _KEYS.wait(.15)
            if not _active:
                _KEYS.wait(60)
            _KEYS.clear()
    except Exception as exc:
        _message='단축키 확인 필요'
        report(store,'hotkey',exc)
    finally:
        if _active:
            user.UnregisterHotKey(None,20833)
        _active=False


def background(store):
    """화면이 닫혀 있을 때는 기존 dailySync 사용자가 선택한 대기 루프에서만 호출한다."""
    global _last_attempt,_last_tick
    now=time.monotonic()
    try:
        prefs=_prefs(store)
        if prefs['backup'] and (not _last_attempt or now-_last_attempt>=900):
            _last_attempt=now
            history=_history(store)
            if not history or history[0][0].name[:8]!=_now().strftime('%Y%m%d'):
                _backup(store)
        if prefs['notifications'] and (not _last_tick or now-_last_tick>=300):
            _last_tick=now
            _notify(store)
    except Exception as exc:
        report(store,'worker',exc)


def _worker(store):
    while not _EXIT.is_set():
        _WAKE.clear()
        from . import cas331
        cas331.background(store)
        background(store)
        _WAKE.wait(60)


def start(store, launch):
    with _LOCK:
        if any(t.is_alive() for t in _threads):
            return
        _EXIT.clear()
        _WAKE.clear()
        _KEYS.clear()
        _threads[:] = [threading.Thread(target=fn,args=args,daemon=True,name='eco33-'+fn.__name__)
                       for fn,args in ((_worker,(store,)),(_keys,(store,launch)))]
        for t in _threads:
            t.start()


def stop():
    _EXIT.set()
    _KEYS.set()
    _WAKE.set()
    for t in _threads:
        if t is not threading.current_thread():
            t.join(timeout=.7)


def _dbstate(store):
    found=0
    try:
        for name,p in _files(store):
            if p.suffix in _DB:
                if p.stat().st_size==0:
                    raise sqlite3.DatabaseError('빈 데이터베이스')
                with closing(_open(p)) as db:
                    _check(db)
                found+=1
        return f'정상 {found}개' if found else '등록 DB 없음'
    except Exception as exc:
        report(store,'database',exc)
        return '확인 필요'


def status(store):
    from . import ollama26,settings
    prefs=_prefs(store)
    root=Path(store)
    try:
        free=round(shutil.disk_usage(_base(store).parents[1]).free/2**30,2)
    except OSError:
        free=None
    dbstate=_dbstate(store)
    try:
        daily=settings.load(root)['ui']['dailySync']
    except Exception:
        daily=False
    try:
        schedule,invalid=_schedule(root)
    except Exception as exc:
        schedule,invalid=[],['일정 조회']
        report(store,'alerts',exc)
    history=_history(root)
    latest=history[0][1] if history else {}
    model=ollama26.connection()
    connected=model.get('ok') and model.get('model')=='gemma4:12b'
    state='12B 응답 확인' if connected and model.get('responded') else (
        '12B 연결 · 요청 시 실행' if connected else ('12B 연결 중' if model.get('state')=='pending' else '12B 연결 확인 필요'))
    folder='정상' if root.is_dir() and os.access(root,os.R_OK) else '확인 필요'
    backup='백업 중' if _BACKUP.locked() else (_backup_state or ('백업 완료' if history else '저장 전'))
    if history and not _BACKUP.locked():
        try:
            _verify_manifest(*history[0])
        except (ValueError,OSError):
            backup='목록 무결성 확인 필요'
    last=str(latest.get('at',''))
    if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}',last):
        last=''
    checked=_now().strftime('%Y-%m-%d %H:%M:%S')
    errors=_errors(store)[:20]
    lines=['에코에너지원 통합관리 3.3 · 시스템 점검',checked,
           '보관함 '+folder+' / DB '+dbstate+' / '+state,
           '남은 공간 '+(str(free)+' GiB' if free is not None else '확인 필요'),
           f'자동 백업 {"사용" if prefs["backup"] else "중지"} · {backup} · {last or "기록 없음"}',
           '일정 자료 확인 필요 · '+', '.join(invalid) if invalid else '일정 자료 읽음']
    lines += [f'{x["time"]} · {x["area"]} · {x["code"]}' for x in errors]
    return dict(**prefs,hotkeyActive=_active,hotkeyMessage=(_message if _message!='꺼짐' else '등록 중') if prefs['hotkey'] else '꺼짐',
                checked=checked,lastBackup=last,backupFiles=len(latest.get('files',[])),
                backupState=backup,freeGB=free,dbState=dbstate,modelState=state,storeState=folder,
                schedule=[r for r in schedule if not r['manual']],scheduleWarnings=invalid,
                alerts=[r for r in schedule if not r['closed'] and r['days']<=7],errors=errors,
                background=bool(daily),reportText='\n'.join(lines),backupPath=str(_base(root)))


def configure(store, changes):
    global _last_attempt,_last_tick
    if (not isinstance(changes,dict) or not changes or set(changes)-set(_DEFAULTS)-{'runBackup'}
            or not all(type(v) is bool for v in changes.values())):
        raise ValueError('백업·알림 설정 항목을 확인해 주세요.')
    with _LOCK:
        current=_prefs(store)
        update={k:v for k,v in changes.items() if k in _DEFAULTS}
        if update:
            _save(_base(store)/'prefs.json',dict(current,**update))
            if update.get('backup'):
                _last_attempt=0
            if update.get('notifications'):
                _last_tick=0
            _KEYS.set()
            _WAKE.set()
        if changes.get('runBackup') and not _BACKUP.locked():
            threading.Thread(target=_backup,args=(store,),name='eco33-backup',daemon=True).start()
    return status(store)

def calendar(store):
    rows, warnings = _schedule(store)
    return dict(schedule=[r for r in rows if not r['manual']],scheduleWarnings=warnings)
