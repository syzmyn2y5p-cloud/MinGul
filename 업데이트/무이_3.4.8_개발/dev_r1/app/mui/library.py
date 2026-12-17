"""밍굴컴 자료 폴더 색인.

과거에 작성한 수집신고 작성본(위임장·조사서·자격증·신청인 칸)과 업체별 원목생산업(목재생산업) 등록증을
밍굴컴의 자료 폴더에서 찾아 둔다. 색인은 보관함/_색인/index.json 에 파일 경로·크기·수정시각과 함께
저장해, 바뀐 파일만 다시 읽는다. 개인정보(위임인 주민번호 등)는 이 컴퓨터의 색인에만 남고 프로그램
묶음에는 들어가지 않는다.
"""
import json
import os
import re
import struct
import threading
import time
import zipfile
from pathlib import Path

from lxml import etree

from . import companies
from .numeric_history import numbered, find_sheet

APP = Path(__file__).resolve().parent.parent
PROGRAM = APP.parent
BUNDLED_DOCS = APP / 'data' / 'company_docs'
NS = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
      'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
      'pr': 'http://schemas.openxmlformats.org/package/2006/relationships'}
VERSION = 6
_lock = threading.Lock()

REG_RX = re.compile(r'(원목생산|목재생산)')
IMG_EXT = {'.pdf', '.jpg', '.jpeg', '.png'}
FIELDS = {
    '허가신청서': {'applicantName': 'D8', 'phone': 'J8', 'address': 'D9', 'authority': 'D11', 'permitNo': 'D13',
                 'permitDate': 'J13', 'permitPeriod': 'D16', 'holder': 'D17', 'site': 'D18', 'writtenDate': 'A37',
                 'fellingAreaM2': 'D24', 'collectVolume': 'E29', 'collectTotalT': 'H29', 'collectConiferT': 'J29',
                 'collectBroadleafT': 'L29', 'collectPeriod': 'D30'},
    '위임장 ': {'delegatorName': 'J7', 'delegatorId': 'J13', 'delegatorAddress': 'J16', 'delegateCompany': 'J19',
             'delegateRep': 'J22', 'delegateReg': 'J25', 'delegateAddress': 'J28'},
    '미이용예정수량조사서': {'authorTitle': 'J33', 'author': 'R33', 'authorLicense': 'J34'},
    '자격증': {'licenseNo': 'F5', 'licenseKind': 'F6', 'licenseName': 'F7', 'licenseBirth': 'F8', 'licenseAddress': 'F9'},
}


def compact(s):
    return re.sub(r'\s+', '', str(s or ''))


# ------------------------------------------------------------------ folders
def _lnk_target(path):
    """Local target path of a Windows .lnk shortcut (enough for folder shortcuts)."""
    try:
        b = Path(path).read_bytes()
    except OSError:
        return None
    try:
        flags = struct.unpack_from('<I', b, 20)[0]
        pos = 76
        if flags & 0x01:                       # HasLinkTargetIDList
            pos += 2 + struct.unpack_from('<H', b, pos)[0]
        if flags & 0x02:                       # HasLinkInfo
            li = pos
            li_flags = struct.unpack_from('<I', b, li + 8)[0]
            if li_flags & 0x01:
                hdr = struct.unpack_from('<I', b, li + 4)[0]
                if hdr >= 0x24:
                    off_u = struct.unpack_from('<I', b, li + 28)[0]
                    end = b.index(b'\x00\x00', li + off_u)
                    if (end - li - off_u) % 2:
                        end += 1
                    return b[li + off_u:end].decode('utf-16-le')
                off = struct.unpack_from('<I', b, li + 16)[0]
                end = b.index(b'\x00', li + off)
                return b[li + off:end].decode('cp949', 'replace')
    except Exception:
        pass
    m = re.search(r'[A-Za-z]:\\[^\x00]{3,}', b.decode('utf-16-le', 'ignore'))
    return m.group(0) if m else None


def settings_path():
    return PROGRAM / '설정.json'


def load_settings():
    p = settings_path()
    if p.is_file():
        try:
            return json.loads(p.read_text('utf-8'))
        except Exception:
            return {}
    return {}


def save_settings(data):
    settings_path().write_text(json.dumps(data, ensure_ascii=False, indent=1), 'utf-8')


def roots():
    """Folders to index: 설정.json 자료폴더, MUI_LIBRARY, else the Desktop folders whose name has 미이용."""
    out = []
    env = os.environ.get('MUI_LIBRARY')
    cfg = load_settings().get('자료폴더') or []
    if env:
        out += [p for p in env.split(os.pathsep) if p]
    out += cfg
    if not env and not cfg:
        home = Path.home()
        bases = [home / 'OneDrive' / 'Desktop', home / 'Desktop', home / 'OneDrive' / '바탕 화면', PROGRAM.parent]
        for base in bases:
            if not base.is_dir():
                continue
            try:
                for child in base.iterdir():
                    name = child.name
                    if child.suffix.lower() == '.lnk' and base == PROGRAM.parent:
                        t = _lnk_target(child)         # 무이 폴더의 바로가기는 모두 자료 폴더로 본다
                        if t and Path(t).is_dir():
                            out.append(t)
                        continue
                    if not re.search(r'미이용|원재료 업체 도장|서류양식|에코에너지원 자료', name):
                        continue
                    if child.is_dir():
                        out.append(str(child))
                    elif child.suffix.lower() == '.lnk':
                        t = _lnk_target(child)
                        if t and Path(t).is_dir():
                            out.append(t)
            except OSError:
                continue
    seen, res = set(), []
    for p in out:
        k = os.path.normcase(os.path.abspath(p))
        if k not in seen and Path(p).is_dir():
            seen.add(k)
            res.append(str(Path(p)))
    return res


# ------------------------------------------------------------------ xlsx light reader
def _cells(path, wanted):
    """Values of a few cells from a few sheets, without loading the whole workbook."""
    out = {}
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        wb = etree.fromstring(z.read('xl/workbook.xml'))
        rels = etree.fromstring(z.read('xl/_rels/workbook.xml.rels'))
        rmap = {r.get('Id'): r.get('Target') for r in rels.findall('pr:Relationship', NS)}
        sheets = {}
        for s in wb.findall('m:sheets/m:sheet', NS):
            t = rmap.get(s.get('{%s}id' % NS['r']), '')
            t = t.lstrip('/')
            sheets[s.get('name')] = t if t.startswith('xl/') else 'xl/' + t
        shared = None
        for sheet, refs in wanted.items():
            name = sheet if sheet in sheets else next((n for n in sheets if n.strip() == sheet.strip()), None)
            if not name or sheets[name] not in names:
                continue
            if shared is None:
                shared = []
                if 'xl/sharedStrings.xml' in names:
                    for si in etree.fromstring(z.read('xl/sharedStrings.xml')).findall('m:si', NS):
                        shared.append(''.join(si.itertext()))
            want = set(refs.values())
            vals = {}
            with z.open(sheets[name]) as fh:
                last = max(int(re.search(r'\d+$', cell)[0]) for cell in want)
                for _, c in etree.iterparse(fh, tag='{%s}c' % NS['m'], resolve_entities=False):
                    r = c.get('r')
                    if r and (idx := re.search(r'\d+$', r)) and int(idx[0]) > last:
                        break
                    if r in want:
                        v = c.find('m:v', NS)
                        t = c.get('t')
                        if t == 's' and v is not None:
                            vals[r] = shared[int(v.text)]
                        elif t == 'inlineStr':
                            vals[r] = ''.join(c.itertext())
                        elif v is not None:
                            vals[r] = v.text
                    c.clear()
            for key, ref in refs.items():
                if vals.get(ref) not in (None, ''):
                    out[key] = vals[ref]
    return out


# ------------------------------------------------------------------ index
def _store_file(store_root):
    p = Path(store_root) / '_색인'
    p.mkdir(parents=True, exist_ok=True)
    return p / 'index.json'


def _vendor_text(path, root):
    try:
        rel = os.path.relpath(path, root)
    except ValueError:
        rel = os.path.basename(path)
    return rel


def _collection_values(path):
    """Select the permit by content for numbered forms and old sheet layouts."""
    from .filecatalog import _preview
    from .collect_extract import read_collect_workbook
    from types import SimpleNamespace
    path = Path(path)
    if path.suffix.lower() != '.xls' and not numbered(path):
        values = _cells(path, {**FIELDS,'허가신청서':{**FIELDS['허가신청서'],'siteHeader':'B18'}})
        if '임산물소재지' in compact(values.pop('siteHeader',None)) and values.get('site'):
            return values
    sheets = _preview(path)
    name = find_sheet(sheets, '허가신청서')
    if not name:
        return {}
    form = read_collect_workbook(SimpleNamespace(sheets=sheets))
    recorded = {k:(value[0].isoformat() if hasattr(value[0], 'isoformat') else value[0])
                for k,value in form.items() if k in FIELDS['허가신청서']}
    if not recorded.get('site'):
        return {}
    if path.suffix.lower() != '.xls':
        recorded.update(_cells(path, {k:v for k,v in FIELDS.items() if k!='허가신청서'}))
    return recorded


def build(store_root, force=False, max_seconds=240):
    """Scan the folders; reuse entries whose size and mtime did not change."""
    with _lock:
        f = _store_file(store_root)
        old = {}
        if f.is_file() and not force:
            try:
                data = json.loads(f.read_text('utf-8'))
                if data.get('version') == VERSION:
                    old = {e['path']: e for e in data.get('files', [])}
            except Exception:
                old = {}
        started = time.time()
        files = []
        rs = roots()
        scan = [(r, 'folder') for r in rs] + [(str(BUNDLED_DOCS), 'bundled')]
        for root, origin in scan:
            for dirpath, dirnames, filenames in os.walk(root):
                depth = os.path.relpath(dirpath, root).count(os.sep)
                if depth >= 6:
                    dirnames[:] = []
                for fn in filenames:
                    if fn.startswith('~$'):
                        continue
                    p = os.path.join(dirpath, fn)
                    ext = os.path.splitext(fn)[1].lower()
                    kind = None
                    if ext in IMG_EXT and REG_RX.search(fn) and '사업자등록증' not in fn.replace(' ', '')[:6]:
                        kind = 'register'
                    elif ext in ('.xlsx', '.xlsm', '.xls') and (re.search(r'수집|미이용신청', fn) or numbered(fn)):
                        kind = 'collect'
                    elif ext == '.png' and re.search(r'도장', os.path.basename(dirpath)):
                        kind = 'seal'
                    if not kind:
                        continue
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    if kind == 'collect' and getattr(st, 'st_file_attributes', 0) & (0x1000 | 0x40000 | 0x400000):
                        continue
                    e = old.get(p)
                    if e and e.get('size') == st.st_size and abs(e.get('mtime', 0) - st.st_mtime) < 1:
                        files.append(e)
                        continue
                    e = dict(path=p, name=fn, kind=kind, size=st.st_size, mtime=st.st_mtime, origin=origin,
                             rel=_vendor_text(p, root))
                    if kind == 'collect':
                        if time.time() - started > max_seconds:
                            continue
                        try:
                            e['values'] = _collection_values(p)
                            if not e['values']:
                                continue
                        except zipfile.BadZipFile:
                            e['error'] = '엑셀 파일 구조를 읽을 수 없습니다. 원본 또는 이전 버전을 확인하세요.'
                        except Exception as ex:
                            e['error'] = str(ex)[:120]
                    files.append(e)
        data = dict(version=VERSION, built=time.strftime('%Y-%m-%d %H:%M:%S'), roots=rs, files=files)
        tmp = f.with_suffix(f'.{os.getpid()}.tmp')
        tmp.write_text(json.dumps(data, ensure_ascii=False), 'utf-8')
        os.replace(tmp, f)
        return data


_cache = {}


def load(store_root, refresh=False):
    key = str(store_root)
    f = _store_file(store_root)
    if refresh or key not in _cache:
        if not f.is_file() or refresh:
            _cache[key] = build(store_root)
        else:
            try:
                _cache[key] = json.loads(f.read_text('utf-8'))
                if _cache[key].get('version') != VERSION:
                    _cache[key] = build(store_root)
            except Exception:
                _cache[key] = build(store_root)
    return _cache[key]


def peek(store_root):
    """기다리지 않고 지금 가진 색인만 돌려준다. 처음 색인을 만드는 중이면 None(화면이 멈추지 않게)."""
    key = str(store_root)
    if key in _cache:
        return _cache[key]
    f = _store_file(store_root)
    if f.is_file() and not _lock.locked():
        try:
            return load(store_root)
        except Exception:
            return None
    return None


def summary(store_root, wait=True):
    d = load(store_root) if wait else peek(store_root)
    if d is None:
        return dict(built=None, roots=[], collect=0, register=0, busy=True)
    fs = d.get('files', [])
    return dict(built=d.get('built'), roots=d.get('roots', []),
                collect=sum(1 for e in fs if e['kind'] == 'collect'),
                register=sum(1 for e in fs if e['kind'] == 'register' and e.get('origin') == 'folder'))


# ------------------------------------------------------------------ lookups
def _names_for(vendor):
    c = companies.get(vendor) or {}
    names = [vendor] + c.get('aliases', []) + ([c['short']] if c.get('short') else [])
    return [n for n in {companies.compact(n) for n in names} if len(n) >= 2]


def registration(store_root, vendor):
    """Best 원목생산업(목재생산업) 등록증 file for the vendor: folder files first, newest first."""
    if not vendor:
        return None
    names = _names_for(vendor)
    best = None
    for e in load(store_root).get('files', []):
        if e['kind'] != 'register':
            continue
        t = companies.compact(e['rel'])
        if not any(n in t for n in names):
            continue
        if not os.path.isfile(e['path']):
            continue
        nm = e['name']
        if re.search('제재|확인서',nm) and '원목생산' not in nm:
            continue
        if companies.find(nm) and vendor not in companies.find(nm):
            continue
        score = (
            1 if e.get('origin') == 'folder' else 0,
            1 if '원목생산' in nm else 0,
            0 if re.search(r'제재|확인서', nm) else 1,
            e.get('mtime', 0),
        )
        if best is None or score > best[0]:
            best = (score, e)
    return best[1] if best else None


def _digits(s):
    return re.sub(r'\D', '', str(s or ''))


def person(store_root, name, birth6=None):
    """위임인 정보 from earlier forms (위임장 J7/J13/J16) of the same person, newest first."""
    if not name:
        return None
    n = companies.compact(name)
    hits = []
    for e in load(store_root).get('files', []):
        v = e.get('values') or {}
        if companies.compact(v.get('delegatorName')) != n:
            continue
        did = v.get('delegatorId')
        if birth6 and did and not _digits(did).startswith(birth6):
            continue
        hits.append(e)
    hits.sort(key=lambda e: -e.get('mtime', 0))
    for e in hits:
        v = e['values']
        if v.get('delegatorId') or v.get('delegatorAddress'):
            return dict(id=v.get('delegatorId'), address=v.get('delegatorAddress'), file=e['name'], path=e['path'])
    return None


def vendor_forms(store_root, vendor):
    """Earlier forms written for the vendor (newest first): applicant and 수임인 cells."""
    names = _names_for(vendor)
    out = []
    for e in load(store_root).get('files', []):
        v = e.get('values') or {}
        t = companies.compact((v.get('applicantName') or '') + (v.get('delegateCompany') or ''))
        if t and any(nm in t for nm in names):
            out.append(e)
    out.sort(key=lambda e: -e.get('mtime', 0))
    return out


def permit_number(store_root, raw, holder=None, permit_date=None):
    """흐린 시행번호(예: 산림녹지과-3b61)를 같은 공문으로 쓴 이전 작성본의 번호로 확정."""
    m = re.match(r'(.+?)-(\w+)$', raw or '')
    if not m:
        return None
    dept, no = m.group(1), m.group(2)
    best = None
    for e in load(store_root).get('files', []):
        v = e.get('values') or {}
        pn = compact(v.get('permitNo'))
        mm = re.match(r'(.+?)-(\d+)$', pn)
        if not mm or mm.group(1) != dept or len(mm.group(2)) != len(no):
            continue
        diff = sum(a != b for a, b in zip(mm.group(2), no))
        if diff > 1 or any(a != b and a.isdigit() and b.isdigit() for a, b in zip(mm.group(2), no)):
            continue
        same_holder = holder and companies.compact(v.get('holder')) == companies.compact(holder)
        same_date = permit_date and _digits(v.get('permitDate')) == _digits(permit_date)
        if not (same_holder or same_date):
            continue
        score = (bool(same_holder) + bool(same_date), e.get('mtime', 0))
        if best is None or score > best[0]:
            best = (score, pn, e)
    return (best[1], best[2]['name']) if best else None


def recent_collect_until(store_root, sample=7):
    """최근에 작성한 수집신청 작성본들의 수집기간 기준일.

    밍굴은 수집기간을 ‘수집승인일로부터 2027.03.20’처럼 시기마다 정한 기준일로 적는다(작성 시기에 따라 바뀜).
    자료 폴더 색인에서 가장 최근 작성본 sample건을 보고 가장 많이 쓴 기준일을 돌려준다. 같은 수면 더 최근 것.
    돌려주는 값: dict(until='2027-03-20', support=쓴 건수, sample=본 건수, file=근거 파일 이름) 또는 None
    """
    d = load(store_root)
    rows = []
    for e in (d or {}).get('files', []):
        if e.get('kind') != 'collect':
            continue
        v = e.get('values') or {}
        m = re.search(r'수집\s*승인일\s*로?\s*부터\s*(20\d\d)\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})', str(v.get('collectPeriod') or ''))
        if not m or not (1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(3)) <= 31):
            continue
        w = re.search(r'(20\d\d)\s*년\s*(\d{1,2})\s*월', str(v.get('writtenDate') or ''))
        written = (int(w.group(1)), int(w.group(2))) if w else (0, 0)
        rows.append((written, e.get('mtime') or 0, '%s-%02d-%02d' % (m.group(1), int(m.group(2)), int(m.group(3))), e.get('name') or ''))
    if not rows:
        return None
    rows.sort(reverse=True)                      # 작성 연월이 늦은 것, 그다음 수정 시각이 늦은 것부터
    top = rows[:sample]
    count = {}
    for k, (_w, _t, until, name) in enumerate(top):
        c = count.setdefault(until, [0, k, name])
        c[0] += 1
    until, (n, _first, name) = sorted(count.items(), key=lambda kv: (-kv[1][0], kv[1][1]))[0]
    return dict(until=until, support=n, sample=len(top), file=name)


def vendor_profile(store_root, vendor):
    """신청인·수임인 칸: 같은 업체로 쓴 가장 최근 작성본에서."""
    for e in vendor_forms(store_root, vendor):
        v = e.get('values') or {}
        if v.get('applicantName') and v.get('delegateCompany'):
            return dict(values=v, file=e['name'], path=e['path'])
    return None


def seal(store_root, vendor):
    """업체 도장 폴더의 회사 도장 이미지(파일명에 업체명이 있는 것)."""
    names = _names_for(vendor)
    best = None
    for e in load(store_root).get('files', []):
        if e['kind'] != 'seal' or not os.path.isfile(e['path']):
            continue
        stem = companies.compact(os.path.splitext(e['name'])[0])
        if not any(n in stem for n in names):
            continue
        score = (1 if '도장' in stem else 0, -len(stem), e.get('mtime', 0))
        if best is None or score > best[0]:
            best = (score, e)
    return best[1] if best else None


def person_seal(store_root, name):
    """업체 도장 폴더에 이미 있는 개인 도장 이미지(파일명 = 이름, 또는 ‘이름(…)’). 새로 만들지 않는다."""
    n = companies.compact(name)
    if len(n) < 2:
        return None
    best = None
    for e in load(store_root).get('files', []):
        if e['kind'] != 'seal' or not os.path.isfile(e['path']):
            continue
        stem = re.sub(r'\s+', '', os.path.splitext(e['name'])[0])
        if not (stem == n or stem.startswith(n + '(') or stem.startswith(n + '도장')):
            continue
        score = (stem == n, e.get('mtime', 0))
        if best is None or score > best[0]:
            best = (score, e)
    return best[1] if best else None


def vendors(store_root, wait=True):
    """자료 폴더의 업체 폴더 이름(예: 15.미이용 인증서\\형제원목\\...)."""
    names = set()
    d = load(store_root) if wait else (peek(store_root) or {})
    for e in d.get('files', []):
        if e.get('origin') != 'folder' or e['kind'] not in ('register', 'collect'):
            continue
        parts = re.split(r'[\\/]', e.get('rel', ''))
        if len(parts) < 2:
            continue
        n = parts[0].strip()
        if re.search(r'^\d|자료|양식|샘플|수집|미이용|참고|분류|현황|\.', n) or not (2 <= len(n) <= 12):
            continue
        names.add(n)
    return sorted(names)
