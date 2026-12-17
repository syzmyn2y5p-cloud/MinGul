"""사용자가 연 로컬 폴더만 탐색한다. 원문·검색어·검색 결과는 색인에 저장하지 않는다."""
from collections import OrderedDict, deque
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import threading
import time
from . import filecatalog

# Only the folder bookmarks are persistent. File handles are opaque short-lived
# IDs tied to a particular local file version, never a path supplied by GET.
_LOCK = threading.RLock()
_TICK = threading.Lock()
_IDS = OrderedDict()
_PAGES = OrderedDict()
_COUNTS = {}
_PAGE_SIZE = 60
_SCAN_BATCH = 3500
_MAX_DEPTH = 50
_MAX_QUEUE = 5000
_MAX_TRACKED = 24
_DENY = re.compile(
    r'^(?:windows(?:\.old)?|winnt|program files(?: \(x86\))?|programdata|system volume information|'
    r'perflogs|recovery|boot|efi|appdata|application data|system32|syswow64|windowsapps|'
    r'packages|credentials|temp|tmp|node_modules|venv|__pycache__|cache|browser|'
    r'기본 사용자|작업임시|업데이트백업|보관함|_색인|루미무이|runtime|local settings|'
    r'ntuser(?:\..*)?|documents and settings)$|'
    r'(?:암호|패스워드|비밀키|인증키|로그인|개인용|신용카드|주민등록|인증서암호|'
    r'api[ _-]?key|passwd|passphrase|private[ _-]?key|password|credentials?|secrets?|'
    r'auth[ _-]?token|access[ _-]?token|signpri|npki|gpki|id_rsa|id_ed25519|'
    r'recovery[ _-]?key|cookies?|bitlocker|비밀[ _-]?번호|OTP코드|보안키|공동인증|공인인증)',
    re.I)
_RESERVED = re.compile(r'(?:con|prn|aux|nul|conin\$|conout\$|com[0-9¹²³]|lpt[0-9¹²³])(?:[. ]|$)', re.I)
_CLOUD = 0x1000 | 0x40000 | 0x400000
_BLOCKED = '해당 경로는 접근할 수 없습니다. 이 PC의 일반 업무 폴더를 선택하세요.'
_GONE = '파일이나 폴더를 열 수 없습니다. 위치와 접근 권한을 확인하세요.'


def _drives():
    if os.name != 'nt':
        return {}
    import ctypes
    return {k:Path(k+'\\') for k in ('C:', 'D:') if ctypes.windll.kernel32.GetDriveTypeW(k+'\\') == 3}


def _parts(path):
    if not isinstance(path, str) or len(path)>3000:
        raise ValueError(_BLOCKED)
    raw = path.replace('/', '\\')
    if not re.fullmatch(r'[cCdD]:(?:\\[^\\]+)*\\?', raw):
        raise ValueError(_BLOCKED)
    return (raw[:2].upper(),) + tuple(p for p in raw[3:].rstrip('\\').split('\\') if p)


def _name_ok(name):
    return (not name.startswith(('.', '$', '~', '_MEI')) and not name.endswith((' ', '.'))
            and not re.search(r'[\x00-\x1f<>:"/\\|?*\ud800-\udfff]|~[0-9]',name)
            and not _RESERVED.match(name) and not _DENY.search(name) and not filecatalog.EXCLUDE.search(name))


def _safe(path, *, file=False):
    drive, *parts = _parts(path)
    p = _drives().get(drive)
    if not p:
        raise ValueError('연결된 로컬 드라이브를 선택하세요.')
    if parts and parts[0].casefold() == 'users' and len(parts)>1:
        if (p/parts[0]/parts[1]) != Path.home():
            raise ValueError(_BLOCKED)
    try:
        for part in parts:
            if not _name_ok(part):
                raise ValueError(_BLOCKED)
            p = p / part
            _check(p.lstat())
        if file:
            info = p.lstat()
            if not parts or not stat.S_ISREG(info.st_mode) or not _document(p):
                raise ValueError(_BLOCKED)
        elif not p.is_dir():
            raise ValueError(_GONE)
        if p.resolve(strict=True) != p.absolute():
            raise ValueError(_BLOCKED)
    except OSError:
        raise ValueError(_GONE) from None
    return p


def _check(info):
    attrs = getattr(info, 'st_file_attributes', 0)
    tag = getattr(info, 'st_reparse_tag', 0) or 0
    if stat.S_ISLNK(info.st_mode) or attrs & 6:
        raise ValueError(_BLOCKED)
    if attrs & 0x400 and (tag & 0xFFFF0FFF) != 0x9000001A:
        raise ValueError(_BLOCKED)


def _document(p):
    return filecatalog.allowed(p) or (p.suffix.lower() in {'.md','.tsv'} and not filecatalog.EXCLUDE.search(str(p)))


def _logical(p):
    for drive, root in _drives().items():
        if p.is_relative_to(root):
            return drive+'\\'+'\\'.join(p.relative_to(root).parts)
    raise ValueError(_BLOCKED)


def _can_watch(p):
    path = _logical(p)
    parts = _parts(path)
    if len(parts) < 2:
        return False
    if parts[1].casefold() == 'users' and len(parts)<=3:
        return False
    if p.parent == Path.home() and p.name.casefold().startswith('onedrive'):
        return False
    return p.name.casefold() not in {'desktop','downloads','documents','문서','바탕 화면','다운로드'}


def _fingerprint(s):
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)


def _issue(box, value, limit, ttl):
    key = secrets.token_urlsafe(24)
    with _LOCK:
        now = time.monotonic()
        while box and (len(box)>=limit or next(iter(box.values()))[0] < now):
            box.popitem(last=False)
        box[key] = (now+ttl,value)
    return key


def _lookup(box, key, consume=False):
    if not isinstance(key,str):
        raise ValueError('목록을 새로 읽어 주세요.')
    with _LOCK:
        entry = box.pop(key,None) if consume else box.get(key)
    if not entry or entry[0] < time.monotonic():
        raise ValueError('목록을 새로 읽은 뒤 다시 선택하세요.')
    return entry[1]


def original(key):
    path, version = _lookup(_IDS, key)
    p = _safe(path,file=True)
    try:
        info = p.lstat()
        if getattr(info,'st_file_attributes',0) & _CLOUD:
            raise ValueError('이 PC에 내려받은 파일만 사용할 수 있습니다.')
        if _fingerprint(info) != version:
            raise ValueError('파일이 변경되었습니다. 새로 읽은 뒤 다시 선택하세요.')
    except OSError:
        raise ValueError(_GONE) from None
    return p


def _walk(root, recursive, meta):
    """Bounded breadth-first walker; at most one open directory per cursor."""
    queue = deque([(root,0)])
    while queue:
        folder, depth = queue.popleft()
        try:
            _safe(_logical(folder))
            with os.scandir(folder) as entries:
                for ent in entries:
                    if not _name_ok(ent.name):
                        yield None
                        continue
                    p = Path(ent.path)
                    if folder.name.casefold()=='users' and folder.parent in _drives().values() and p!=Path.home():
                        yield None
                        continue
                    try:
                        data = ent.stat(follow_symlinks=False)
                        _check(data)
                    except (OSError, ValueError):
                        yield None
                        continue
                    is_dir = stat.S_ISDIR(data.st_mode)
                    if is_dir:
                        if recursive:
                            if depth < _MAX_DEPTH and len(queue)<_MAX_QUEUE:
                                queue.append((p,depth+1))
                            else:
                                meta['limited']=True
                    elif not stat.S_ISREG(data.st_mode) or not _document(p):
                        yield None
                        continue
                    yield (p,is_dir,data)
        except (OSError,ValueError):
            if folder==root:
                raise ValueError(_GONE) from None
            meta['skipped'] += 1
        yield None


def _entry(p, is_dir, info):
    s = _logical(p)
    local = not (getattr(info,'st_file_attributes',0) & _CLOUD)
    if not is_dir and local:
        # Windows scandir often reports st_ino=0. Use lstat for the version token.
        info = p.lstat()
        _check(info)
    file_id = _issue(_IDS,(s,_fingerprint(info)),4096,1800) if not is_dir and local else ''
    return dict(path=s, name=p.name, folder=is_dir, size=None if is_dir else info.st_size,
                modified=datetime.fromtimestamp(info.st_mtime).strftime('%Y-%m-%d %H:%M'), id=file_id)


def _by_name(root,rows,meta):
    """일반 탐색만 폴더 우선으로 정렬. 검색과 변경 감시의 순회·판정은 유지한다."""
    # 다른 페이지에도 앞 번호가 있을 수 있어 전체 이름을 먼저 읽는다.
    # 원본 열기 권한은 페이지 출력 시점에만 발급한다.
    names=[]
    for i,row in enumerate(rows,1):
        if row is not None:
            p,folder,_=row
            names.append((not folder,p.name))
        if i%_SCAN_BATCH==0:
            yield None
    names.sort(key=lambda x:(x[0],filecatalog.natural_name(x[1]),x[1]))
    for is_file,name in names:
        p=root/name
        try:
            info=p.lstat()
            _check(info)
            valid_type=stat.S_ISREG if is_file else stat.S_ISDIR
            if valid_type(info.st_mode):
                yield p,not is_file,info
                continue
        except (OSError, ValueError):
            pass
        meta['skipped']+=1
        yield None


def _listing(data):
    op = data['op']
    path = data.get('path','')
    root = _safe(path)
    path = _logical(root)
    q = data.get('q','')
    if not isinstance(q,str) or len(q)>150:
        raise ValueError('검색어는 150자까지 입력하세요.')
    words = tuple(q.casefold().split()) if op=='search' else ()
    recursive = op=='search' and data.get('recursive') is True
    if op=='search' and not words:
        raise ValueError('검색할 파일명이나 폴더명을 입력하세요.')
    if recursive and (len(_parts(path))==1 or (len(_parts(path))==2 and root.name.casefold()=='users')):
        raise ValueError('하위 폴더까지 검색하려면 업무 폴더를 먼저 여세요.')
    signature=(path,op,words,recursive)
    if data.get('cursor'):
        prev, walk, meta = _lookup(_PAGES,data['cursor'],True)
        if prev!=signature:
            raise ValueError('검색 조건이 달라졌습니다. 다시 검색하세요.')
    else:
        meta=dict(limited=False, skipped=0, found=0)
        walk=_walk(root,recursive,meta)
        if op=="browse":
            walk=_by_name(root,walk,meta)
    out=[]
    deadline=time.monotonic()+.6
    cursor=''
    for i, row in enumerate(walk,1):
        if row is not None:
            p,is_dir,info=row
            if all(term in p.name.casefold() for term in words):
                try:
                    out.append(_entry(p,is_dir,info))
                except (OSError, ValueError, OverflowError):
                    meta['skipped']+=1
        if len(out)>=_PAGE_SIZE or i>=_SCAN_BATCH or time.monotonic()>=deadline:
            cursor=_issue(_PAGES,(signature,walk,meta),16,180)
            break
    if op!='browse':
        out.sort(key=lambda r:(not r['folder'],r['name'].casefold()))
    meta['found']+=len(out)
    return dict(path=path, parent=_logical(root.parent) if root.parent != root and len(_parts(path))>1 else '',
                rows=out, cursor=cursor, canRegister=_can_watch(root), **meta)


def _config(store):
    return Path(store)/'_색인'/'pc-folders.json'


def _saved(store):
    p=_config(store)
    if not p.exists():
        return []
    try:
        items=json.loads(p.read_text('utf-8'))
        if not isinstance(items,list) or not all(isinstance(x,str) for x in items) or len(items)>_MAX_TRACKED:
            raise ValueError()
        for item in items:
            _parts(item)
        return items
    except (ValueError,OSError):
        raise ValueError('등록 폴더 목록을 읽을 수 없습니다. 기존 설정은 유지합니다.') from None


def _change(store, data):
    with _LOCK:
        folders=_saved(store)
        path=data.get('path')
        _parts(path)
        if data['op']=='register':
            p=_safe(path)
            path=_logical(p)
            if not _can_watch(p):
                raise ValueError('자료가 들어 있는 하위 업무 폴더를 선택하세요.')
            if path.casefold() not in {x.casefold() for x in folders}:
                if len(folders)>=_MAX_TRACKED:
                    raise ValueError('등록 폴더는 최대 24개입니다.')
                folders.append(path)
        else:
            folders=[x for x in folders if x.casefold()!=path.casefold()]
            _COUNTS.pop((str(store),path),None)
        f=_config(store)
        f.parent.mkdir(parents=True,exist_ok=True)
        temp=f.with_name(f.name+'.'+secrets.token_hex(6)+'.tmp')
        try:
            temp.write_text(json.dumps(folders,ensure_ascii=False),encoding='utf-8')
            os.replace(temp,f)
        except OSError:
            temp.unlink(missing_ok=True)
            raise ValueError('등록 목록을 저장할 수 없습니다.') from None


def refresh(store):
    """Read metadata for explicitly selected folders only. Never read a document."""
    if not _TICK.acquire(False):
        return
    try:
        with _LOCK:
            folders=_saved(store)
        for path in folders:
            key=(str(store),path)
            try:
                root=_safe(path)
                if not _can_watch(root):
                    continue
                meta=dict(limited=False,skipped=0)
                digest=hashlib.sha256()
                count=0
                deadline=time.monotonic()+.65
                for i, row in enumerate(_walk(root,True,meta)):
                    if i>=20000 or time.monotonic()>deadline:
                        meta['limited']=True
                        break
                    if row and not row[1]:
                        p,_,st=row
                        digest.update(repr((str(p),st.st_size,st.st_mtime_ns)).encode('utf-8'))
                        count+=1
                with _LOCK:
                    before=_COUNTS.get(key,{}).get('hash')
                    mark=digest.hexdigest()
                    _COUNTS[key]=dict(count=count,hash=mark,partial=meta['limited'] or bool(meta['skipped']),
                                      changed=bool(before and before!=mark),checked=time.strftime('%H:%M'))
            except (ValueError,OSError):
                with _LOCK:
                    _COUNTS[key]=dict(unavailable=True)
    finally:
        _TICK.release()


def _roots(store):
    drives=_drives()
    links=[]
    seen=set()
    for label, names in [('바탕 화면',('OneDrive/Desktop','Desktop','OneDrive/바탕 화면')),
                         ('문서',('OneDrive/문서','OneDrive/Documents','Documents')),('다운로드',('Downloads',))]:
        for directory in names:
            try:
                path=_logical(Path.home()/directory)
                p=_safe(path)
            except (ValueError,OSError):
                continue
            if p not in seen:
                links.append(dict(name=label,path=path))
                seen.add(p)
                break
    with _LOCK:
        saved=[dict(path=path,**{k:v for k,v in _COUNTS.get((str(store),path),{}).items() if k!='hash'})
               for path in _saved(store)]
    return dict(drives=[dict(name=d,path=d+'\\',available=d in drives) for d in ('C:','D:')],
                quick=links,saved=saved)


def handle(data,store):
    if not isinstance(data,dict):
        raise ValueError('요청 형식을 확인하세요.')
    op=data.get('op')
    if op in ('browse','search'):
        return _listing(data)
    if op in ('register','remove'):
        _change(store,data)
        if op=='register':
            threading.Thread(target=refresh,args=(store,),daemon=True).start()
    elif op!='roots':
        raise ValueError('폴더 요청을 확인하세요.')
    return _roots(store)

