"""원본 허가증·등록증 바로 보기 (4.0.4, 밍굴 2026-12-16 07:38 "서식등록증에서 원본허가증 다 넣어줘 바로바로 볼수 있게").

바탕화면 '1.에코에너지원 자료\\허가증' 폴더(하위 폴더 포함)의 파일 전부와, 자료 폴더 색인에서 찾은
업체별 원목생산업(목재생산업) 등록증을 한 목록으로 돌려준다. 원본은 옮기거나 고치지 않는다.
파일은 이 목록에서 만든 번호(id)로만 열 수 있다. 화면에서 보낸 경로를 그대로 열지 않는다.
"""
import hashlib
import os
import re
import threading
import time
from pathlib import Path

from . import companies, library

EXT = {'.pdf', '.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp', '.tif', '.tiff',
       '.hwp', '.hwpx', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx'}
VIEW = {'.pdf': 'application/pdf', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png',
        '.gif': 'image/gif', '.bmp': 'image/bmp', '.webp': 'image/webp'}
KEY = '허가증폴더'
MAX_DEPTH = 3
MAX_FILES = 600
_lock = threading.Lock()
_cache = {}

# 이름으로 나눈 종류와 화면에서 보여 줄 순서
# (앞에서부터 먼저 맞는 것: '원목생산업 기본교육 이수증'은 등록증이 아니라 확인·증명, '제재업 변경신고'는 변경신고)
KINDS = (
    ('변경신고', r'변경\s*신고|신고서'),
    ('등기', r'등기'),
    ('확인·증명', r'확인서|필증|증명|이수증|수료증|가입자명부|주주명부|규격'),
    ('등록증', r'원목생산업|제재업|목재수입유통업|목재생산업|등록증'),
)


def _kind(name, ext):
    n = re.sub(r'\s+', '', name)
    if ext in ('.hwp', '.hwpx', '.doc', '.docx') and re.search(r'서식|신청서', n):
        return '서식'
    if re.search(r'사업자등록', n):
        return '사업자등록증'
    for label, rx in KINDS:
        if re.search(rx, n):
            return label
    if ext in ('.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp', '.tif', '.tiff'):
        return '사진·이미지'
    return '기타'


_ORDER = {k: i for i, k in enumerate(['등록증', '사업자등록증', '등기', '변경신고', '확인·증명', '서식', '기타', '사진·이미지'])}


def _id(path):
    return hashlib.sha1(os.path.normcase(os.path.abspath(str(path))).encode('utf-8')).hexdigest()[:16]


def _natural(s):
    return [int(t) if t.isdigit() else t for t in re.split(r'(\d+)', s.lower())]


def default_folders():
    """바탕화면의 '…에코에너지원 자료\\허가증'과 자료 폴더 가운데 이름이 '허가증'으로 끝나는 폴더."""
    out = []
    home = Path.home()
    for base in (home / 'OneDrive' / 'Desktop', home / 'Desktop', home / 'OneDrive' / '바탕 화면'):
        try:
            children = list(base.iterdir()) if base.is_dir() else []
        except OSError:
            children = []
        for child in children:
            if child.is_dir() and '에코에너지원 자료' in child.name and (child / '허가증').is_dir():
                out.append(child / '허가증')
    try:
        roots = library.roots()
    except Exception:
        roots = []
    for r in roots:
        p = Path(r)
        if p.name.endswith('허가증'):
            out.append(p)
        elif '에코에너지원 자료' in p.name and (p / '허가증').is_dir():
            out.append(p / '허가증')
    return _unique(out)


def _unique(paths):
    seen, res = set(), []
    for p in paths:
        k = os.path.normcase(os.path.abspath(str(p)))
        if k not in seen:
            seen.add(k)
            res.append(Path(p))
    return res


def configured():
    v = library.load_settings().get(KEY) or []
    return [str(x).strip() for x in v if str(x).strip()]


def folders():
    cfg = configured()
    return _unique([Path(x) for x in cfg]) if cfg else default_folders()


def save_folders(items):
    if not isinstance(items, list) or len(items) > 20:
        raise ValueError('허가증 폴더는 한 줄에 하나씩, 20개까지 넣어 주세요.')
    clean = []
    for x in items:
        x = str(x or '').strip().strip('"')
        if not x:
            continue
        if len(x) > 260 or '\x00' in x:
            raise ValueError('폴더 경로를 확인하세요.')
        if not Path(x).is_dir():
            raise ValueError('없는 폴더입니다: ' + x)
        clean.append(x)
    cfg = library.load_settings()
    if clean:
        cfg[KEY] = clean
    else:
        cfg.pop(KEY, None)
    library.save_settings(cfg)
    _cache.clear()


def _walk(root):
    items = []
    root = Path(root)
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root)
        depth = 0 if rel_dir == '.' else rel_dir.count(os.sep) + 1
        if depth >= MAX_DEPTH:
            dirnames[:] = []
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(('.', '~$')))
        for fn in filenames:
            if fn.startswith(('~$', '.')):
                continue
            ext = os.path.splitext(fn)[1].lower()
            if ext not in EXT:
                continue
            p = Path(dirpath) / fn
            try:
                st = p.stat()
            except OSError:
                continue
            group = root.name if rel_dir == '.' else rel_dir.split(os.sep)[0]
            sub = '' if depth <= 1 else os.sep.join(rel_dir.split(os.sep)[1:])
            items.append(dict(id=_id(p), path=str(p), name=fn, group=group, sub=sub, ext=ext.lstrip('.'),
                              kind=_kind(fn, ext), size=st.st_size, mtime=st.st_mtime,
                              date=time.strftime('%Y-%m-%d', time.localtime(st.st_mtime)), view=ext in VIEW))
            if len(items) >= MAX_FILES:
                return items
    return items


def _vendor_items(store_root):
    """업체별 원목생산업 등록증(자료 폴더 색인). 색인을 처음 만드는 중이면 기다리지 않는다."""
    if library.peek(str(store_root)) is None:
        return [], [], True
    try:
        extra = library.vendors(str(store_root), wait=False)
    except Exception:
        extra = []
    found, missing = [], []
    for v in companies.all_vendors(extra):
        key = v['id']
        if key == companies.FOREST:
            continue
        try:
            e = library.registration(str(store_root), key)
        except Exception:
            e = None
        if not e or not os.path.isfile(e['path']):
            missing.append(v['label'])
            continue
        ext = os.path.splitext(e['name'])[1].lower()
        found.append(dict(id=_id(e['path']), path=e['path'], name=e['name'], group='업체 원목생산업 등록증',
                          sub=v['label'], ext=ext.lstrip('.'), kind='등록증', size=e.get('size'), mtime=e.get('mtime'),
                          date=time.strftime('%Y-%m-%d', time.localtime(e.get('mtime') or 0)), view=ext in VIEW,
                          vendor=v['label'], registered=v.get('registered', True)))
    found.sort(key=lambda x: (not x['registered'], _natural(x['vendor'])))
    return found, missing, False


def listing(store_root, refresh=False):
    """화면용 목록: 폴더별 묶음 + 업체 등록증 묶음. 30초 동안은 같은 결과를 다시 쓴다."""
    key = str(store_root)
    with _lock:
        hit = _cache.get(key)
        if hit and not refresh and time.time() - hit[0] < 30:
            return hit[1]
        dirs = folders()
        groups, missing_dirs, all_items = {}, [], []
        for d in dirs:
            if not d.is_dir():
                missing_dirs.append(str(d))
                continue
            for it in _walk(d):
                it['folder'] = str(d)
                groups.setdefault((str(d), it['group']), []).append(it)
                all_items.append(it)
        out = []
        for (d, g), items in groups.items():
            items.sort(key=lambda x: (_ORDER.get(x['kind'], 9), x['sub'], _natural(x['name'])))
            label = '공통 자료' if g == Path(d).name else g
            out.append(dict(name=label, folder=str(Path(d) / g) if label != '공통 자료' else d, items=items))
        rank = lambda gr: (0 if '에코에너지원' in gr['name'] else 1 if '포레스트' in gr['name'] else 3 if gr['name'] == '공통 자료' else 2,
                           _natural(gr['name']))
        out.sort(key=rank)
        vendors, no_reg, busy = _vendor_items(store_root)
        if vendors:
            out.append(dict(name='업체 원목생산업 등록증', folder='', items=vendors))
        all_items += vendors
        data = dict(folders=[str(d) for d in dirs], auto=not configured(), missingFolders=missing_dirs,
                    groups=out, count=len(all_items), vendorMissing=no_reg, libraryBusy=busy,
                    built=time.strftime('%Y-%m-%d %H:%M:%S'))
        _cache[key] = (time.time(), data, {it['id']: it for it in all_items})
        return data


def _public(data):
    """화면에는 전체 경로 대신 이름·묶음만 보낸다(경로는 이 PC 안에서만 쓴다)."""
    groups = []
    for g in data['groups']:
        groups.append(dict(name=g['name'], folder=g['folder'],
                           items=[{k: v for k, v in it.items() if k not in ('path', 'folder', 'mtime')} for it in g['items']]))
    return dict(data, groups=groups)


def public(store_root, refresh=False):
    return _public(listing(store_root, refresh))


def resolve(store_root, item_id):
    item_id = str(item_id or '')
    if not re.fullmatch(r'[0-9a-f]{16}', item_id):
        raise ValueError('파일을 다시 골라 주세요.')
    listing(store_root)
    with _lock:
        hit = _cache.get(str(store_root))
        it = hit[2].get(item_id) if hit else None
    if not it:
        listing(store_root, refresh=True)
        with _lock:
            it = _cache[str(store_root)][2].get(item_id)
    if not it or not os.path.isfile(it['path']):
        raise ValueError('파일을 찾지 못했습니다. 목록을 새로 읽어 주세요.')
    return it


def view_mime(item):
    return VIEW.get('.' + item['ext'].lower())
