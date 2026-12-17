"""기존 허가신청서와 같은 현장의 근거파일을 연결한다. 증명서에는 호출하지 않는다."""
import hashlib
import json
import os
import re
from functools import lru_cache
from pathlib import Path

from . import parcel


def relative_key(name):
    return hashlib.sha256(str(name).replace('\\', '/').casefold().encode('utf-8')).hexdigest()


@lru_cache(maxsize=1)
def _catalog():
    path = Path(__file__).resolve().parents[1] / 'data' / 'source_index.json'
    return json.loads(path.read_text('utf-8')) if path.is_file() else []


def roots():
    configured = os.environ.get('MUI_SOURCE_FOLDER')
    if configured:
        return [Path(configured)]
    from . import library
    folders = [Path.home() / 'OneDrive' / 'Desktop' / '13.미이용 수집신청서' / '수집신청자료']
    for root in library.roots():
        p = Path(root)
        if p.name == '수집신청자료':
            folders.append(p)
        elif (p / '수집신청자료').is_dir():
            folders.append(p / '수집신청자료')
    return list(dict.fromkeys(folders))


@lru_cache(maxsize=6)
def _paths(root):
    return {relative_key(f.relative_to(root)): f for f in root.rglob('*.xlsx') if not f.name.startswith('~$')}


def _matches(docs, vendor, target, batch):
    if (batch or '').strip() not in ('', '1차'):
        return []
    keys = {d.sha256 for d in docs}
    if not keys:
        return []
    out = {}
    for r in _catalog():
        if not keys.issubset(r['sources']):
            continue
        kinds = {r['sources'][k] for k in keys}
        if 'both' not in kinds and not (len(keys) >= 2 and ('design' in kinds)):
            continue
        if vendor and vendor != 'auto' and vendor != r['vendor']:
            continue
        if target and not parcel.same(target, parcel.parse(r['site'])):
            continue
        out[r['sha']] = r
    return list(out.values())


@lru_cache(maxsize=64)
def _contents(path, digest):
    """표지 날짜·외부 참조 문자열이 달라도 본문 값·인장·수량 전부가 같은 판본만 묶는다."""
    from . import readers
    import zipfile
    h = hashlib.sha256()
    for name, sheet in sorted(readers.workbook_sheets(path).items()):
        if name.strip() == '표지':
            continue
        h.update(name.encode())
        for ref, (val, expr) in sorted(sheet['cells'].items()):
            if val is not None or expr:
                h.update(repr((ref, val, expr if val is None else None)).encode())
    with zipfile.ZipFile(path) as z:
        for name in sorted(n for n in z.namelist() if n.startswith('xl/media/')):
            h.update(z.read(name))
    return h.digest()


def _original(record):
    for root in roots():
        if not root.is_dir():
            continue
        path = _paths(root).get(record['path'])
        if path is None or not path.is_file():
            continue
        try:
            with path.open('rb') as fh:
                if hashlib.file_digest(fh, 'sha256').hexdigest() == record['sha']:
                    return path
        except OSError:
            continue
    return None


def resolve(docs, vendor=None, target=None, batch=''):
    from . import site_archive
    matched=site_archive.match(docs,vendor,target,batch)
    if matched:
        return matched
    candidates = _matches(docs, vendor, target, batch)
    unsafe={x['sha'] for x in site_archive.catalog() if not x.get('usable',True)}
    candidates=[r for r in candidates if r['sha'] not in unsafe]
    if len({(r['site'],r['vendor']) for r in candidates}) != 1:
        return None
    record = candidates[0]
    site = parcel.parse(record['site'])
    for d in docs:
        names = parcel.filename_parcels(d.name)
        if names and not any(parcel.same(p, site) for p in names):
            return None
    paths = [_original(r) for r in candidates]
    if not all(paths):
        return None
    if len(paths) > 1:
        contents = {_contents(p, r['sha']) for p, r in zip(paths, candidates)}
        if len(contents) != 1:
            return None
    path = paths[0]
    return dict(workbookPath=str(path), workbookName=path.name, workbookSha256=record['sha'],
                parcelKey=list(site.key), site=site.display(), vendor=record['vendor'], origin='수집신청자료',
                evidenceHashes=sorted({d.sha256 for d in docs}), batch='', roles=record['sources'])
