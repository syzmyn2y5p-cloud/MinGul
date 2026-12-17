"""설치된 계근대만 사용자가 요청할 때 열고, 표시 중인 일반 로그인 버튼만 선택한다."""
from pathlib import Path
import hashlib
import os
import subprocess
import threading
import time

PROGRAM = Path('C:/Eco_TS2001/Eco_Scale100.exe')
KNOWN = '98ad31557bf9c254e09e1d698c3084b05d91a3b82cf0203fe725e6245b018a0e'
_gate = threading.Lock()
_last = None
_pending = 0

def available():
    try:
        if not PROGRAM.is_file() or PROGRAM.resolve()!=PROGRAM.absolute():
            return dict(available=False, message='계근대 프로그램 설치 위치를 확인하세요.')
        with PROGRAM.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=KNOWN:
                return dict(available=False, message='계근대 프로그램 버전이 달라 직접 실행해 주세요.')
    except OSError:
        return dict(available=False, message='계근대 프로그램을 읽을 수 없습니다.')
    return dict(available=True,message='계근대 프로그램 확인')

def _windows():
    import ctypes as c
    from ctypes import wintypes as w
    user=c.WinDLL('user32',use_last_error=True)
    kernel=c.WinDLL('kernel32',use_last_error=True)
    CB=c.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
    def fn(lib, name, ret, *args):
        f=getattr(lib,name)
        f.argtypes=list(args)
        f.restype=ret
        return f
    vis=fn(user,'IsWindowVisible',w.BOOL,w.HWND)
    enabled=fn(user,'IsWindowEnabled',w.BOOL,w.HWND)
    enum=fn(user,'EnumWindows',w.BOOL,CB,w.LPARAM)
    children=fn(user,'EnumChildWindows',w.BOOL,w.HWND,CB,w.LPARAM)
    pid_of=fn(user,'GetWindowThreadProcessId',w.DWORD,w.HWND,c.POINTER(w.DWORD))
    query=fn(kernel,'QueryFullProcessImageNameW',w.BOOL,w.HANDLE,w.DWORD,w.LPWSTR,c.POINTER(w.DWORD))
    op=fn(kernel,'OpenProcess',w.HANDLE,w.DWORD,w.BOOL,w.DWORD)
    close=fn(kernel,'CloseHandle',w.BOOL,w.HANDLE)
    cls=fn(user,'GetClassNameW',c.c_int,w.HWND,w.LPWSTR,c.c_int)
    focus=fn(user,'SetForegroundWindow',w.BOOL,w.HWND)
    mini=fn(user,'IsIconic',w.BOOL,w.HWND)
    restore=fn(user,'ShowWindowAsync',w.BOOL,w.HWND,c.c_int)
    msg=fn(user,'SendMessageTimeoutW',c.c_ssize_t,w.HWND,w.UINT,w.WPARAM,w.LPARAM,w.UINT,w.UINT,c.POINTER(c.c_size_t))
    def pid(h):
        p=w.DWORD()
        pid_of(h,c.byref(p))
        return p.value
    def matches(h):
        obj=op(0x1000,False,pid(h))
        if not obj:return False
        try:
            buf=c.create_unicode_buffer(1024)
            n=w.DWORD(len(buf))
            return bool(query(obj,0,buf,c.byref(n)) and Path(buf.value)==PROGRAM)
        finally:close(obj)
    def scan():
        found=[]
        @CB
        def check(h,_):
            if vis(h) and matches(h):found.append(h)
            return True
        enum(check,0)
        return found
    def activate(windows):
        buttons=[]
        for frame in windows:
            if not matches(frame) or not enabled(frame):continue
            @CB
            def exact(h,_):
                if not vis(h) or not enabled(h) or pid(h)!=pid(frame):return True
                name=c.create_unicode_buffer(80)
                cls(h,name,len(name))
                if name.value.lower() not in ('button','tbutton','tbitbtn','thtmlbutton','thunderrt6commandbutton'):return True
                caption=c.create_unicode_buffer(40)
                result=c.c_size_t()
                if msg(h,13,len(caption),c.addressof(caption),2,200,c.byref(result)):
                    if ''.join(caption.value.replace('&','').split())=='일반로그인':
                        buttons.append((frame,h))
                return True
            children(frame,exact,0)
        if not windows:return False
        frame=buttons[0][0] if len(buttons)==1 else windows[0]
        if not matches(frame):return False
        if mini(frame):restore(frame,9)
        focus(frame)
        if len(buttons)!=1:return False
        h=buttons[0][1]
        result=c.c_size_t()
        return bool(matches(h) and enabled(h) and vis(h) and msg(h,0x00F5,0,0,2,1200,c.byref(result)))
    return scan,activate

def open_login():
    global _last,_pending
    if not _gate.acquire(blocking=False):
        raise ValueError('계근대 프로그램을 여는 중입니다.')
    try:
        info=available()
        if not info['available']:raise ValueError(info['message'])
        scan,activate=_windows()
        visible=scan()
        if not visible and time.monotonic()>=_pending and (_last is None or _last.poll() is not None):
            _last=subprocess.Popen([str(PROGRAM)],cwd=str(PROGRAM.parent),shell=False)
            _pending=time.monotonic()+15
        end=time.monotonic()+6
        while True:
            if visible and activate(visible):
                return dict(ok=True,requested=True,message='일반 로그인을 선택했습니다. 계근대 화면에서 접속 결과를 확인하세요.')
            if time.monotonic()>=end:break
            time.sleep(.4)
            visible=scan()
        return dict(ok=True,requested=False,message='계근대 창이 열려 있습니다. 로그인 화면이면 일반 로그인을 눌러 주세요.' if visible else '실행을 요청했습니다. 계근대 창이 열리면 일반 로그인을 눌러 주세요.')
    finally:_gate.release()

