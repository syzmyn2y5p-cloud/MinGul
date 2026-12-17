"""Link a stored collection workbook only when the current evidence identifies that exact case.

A record is: the permit/design file hashes, the exact parcel, the vendor and one
calculation workbook.  A link is made only when the set of permit/design hashes
uploaded now equals the record's set, the parcel and vendor match, and exactly one
workbook qualifies.  Certificate applications never use this.
"""
import hashlib
import json
import threading
from pathlib import Path

LOCK = threading.Lock()
APP = Path(__file__).resolve().parent.parent
SEED = APP / 'data' / 'linked_seed.json'


def _sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def registry_path(store_root):
    return Path(store_root) / '_연결근거.json'


def load(store_root):
    records = []
    if SEED.is_file():
        for r in json.loads(SEED.read_text('utf-8')):
            wb = (APP.parent / r['workbook']).resolve()
            if wb.is_file():
                records.append(dict(r, workbookPath=str(wb), origin='포함된 현장예시'))
    p = registry_path(store_root)
    if p.is_file():
        try:
            for r in json.loads(p.read_text('utf-8')):
                if Path(r.get('workbookPath', '')).is_file():
                    records.append(dict(r, origin='보관함'))
        except (ValueError, OSError):
            pass
    return records


def register(store_root, record):
    with LOCK:
        p = registry_path(store_root)
        items = []
        if p.is_file():
            try:
                items = json.loads(p.read_text('utf-8'))
            except ValueError:
                items = []
        key = (tuple(sorted(record['evidenceHashes'])), record['workbookSha256'])
        items = [r for r in items if (tuple(sorted(r['evidenceHashes'])), r['workbookSha256']) != key]
        items.append(record)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(items, ensure_ascii=False, indent=1), 'utf-8')


def find(store_root, evidence, parcel_key, vendor, allow_seed=True, batch=''):
    """Return (record or None, reason)."""
    if not evidence:
        return None, '허가 공문·기초자료가 없어 연결하지 않았습니다.'
    hashes = sorted({d.sha256 for d in evidence})
    from . import history, parcel
    target = getattr(evidence[0], 'scope_target', None)
    matched = history.resolve(evidence, vendor=vendor, target=target, batch=batch)
    if matched and tuple(matched['parcelKey']) == tuple(parcel_key or ()):
        return matched, '수집신청자료의 근거 파일 조합과 현장·업체·작성본 원본 해시 일치'
    records = [r for r in load(store_root) if allow_seed or r.get('origin') != '포함된 현장예시']
    same_hash = [r for r in records if sorted(r['evidenceHashes']) == hashes]
    if not same_hash:
        return None, '올린 허가 공문·기초자료와 내용 해시가 같은 보관 작성본이 없습니다.'
    cand = [r for r in same_hash if tuple(r['parcelKey']) == tuple(parcel_key or ())
            and (not target or not r.get('site') or parcel.same(parcel.parse(r['site']), target))]
    if not cand:
        return None, '해시는 같지만 필지가 다릅니다(지번만 같거나 다른 지번).'
    if vendor and vendor != 'auto':
        cand = [r for r in cand if r.get('vendor') == vendor]
        if not cand:
            return None, '해시·필지는 같지만 선택한 업체의 작성본이 아닙니다.'
    norm = lambda b: '' if (b or '').strip() in ('', '1차') else (b or '').strip()
    cand = [r for r in cand if norm(r.get('batch')) == norm(batch)]
    if not cand:
        return None, '해시·필지·업체는 같지만 차수가 다른 작성본이라 쓰지 않았습니다.'
    books = {r['workbookSha256'] for r in cand}
    if len(books) != 1:
        return None, f'같은 근거에 작성본 판본이 {len(books)}개라 하나로 특정할 수 없습니다.'
    r = cand[0]
    if _sha(r['workbookPath']) != r['workbookSha256']:
        return None, '보관 작성본 파일 내용이 기록과 달라 연결하지 않았습니다.'
    return r, '허가 공문·기초자료의 내용 해시, 필지, 업체가 일치하고 작성본이 한 건입니다.'
