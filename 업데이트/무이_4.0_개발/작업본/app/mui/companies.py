"""Company registry: confirmed original cells, verified seals and registration copies."""
import hashlib
import json
import re
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / 'data'
_REG = json.loads((DATA / 'companies.json').read_text('utf-8'))
COMPANIES = _REG['companies']
FOREST = '포레스트'


def compact(s):
    return re.sub(r'[\s()（）㈜주식회사유한]', '', s or '')


def field_vendors():
    """Companies whose real field documents were confirmed (shown in the vendor list)."""
    return [dict(id=k, label=v['label'], short=v['short'], seal=bool(v.get('seals')))
            for k, v in COMPANIES.items() if v.get('fieldVerified') and k != FOREST]


def find(text):
    """Company ids mentioned in a text (filename or document body)."""
    t = compact(text)
    hits = []
    for key, c in COMPANIES.items():
        for alias in c.get('aliases', []) + [key]:
            a = compact(alias)
            if len(a) >= 2 and a in t:
                hits.append(key)
                break
    return hits


def get(key):
    return COMPANIES.get(key)


def value(key, section, field):
    c = COMPANIES.get(key) or {}
    item = (c.get(section) or {}).get(field)
    return item['value'] if item else None


def source(key, section, field):
    c = COMPANIES.get(key) or {}
    item = (c.get(section) or {}).get(field)
    if not item:
        return None
    return f"{item['file']} · {item['sheet']}!{item['cell']}"


def seal(key, role):
    """Verified seal image bytes for 'applicant' or 'delegate' (None when not verified)."""
    c = COMPANIES.get(key) or {}
    s = (c.get('seals') or {}).get(role)
    if not s:
        return None, None
    path = DATA / 'seals' / s['asset']
    try:
        data = path.read_bytes()
    except OSError:
        return None, None
    if hashlib.sha256(data).hexdigest() != s['sha256']:
        return None, None
    return data, s


def document(key, kind):
    """Verified registration copy shipped with the program (서식근거)."""
    c = COMPANIES.get(key) or {}
    d = (c.get('documents') or {}).get(kind)
    if not d:
        return None
    path = DATA / 'company_docs' / d['file']
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != d['sha256']:
        return None
    return dict(path=path, **d)


def label(key):
    return (COMPANIES.get(key) or {}).get('label', key)


def all_vendors(extra=()):
    """수집·증명 업체 목록: 원장 업체 전부 + 자료 폴더에서 찾은 업체(원장에 없으면 이름만)."""
    out = [dict(id=k, label=v['label'], short=v['short'], seal=bool(v.get('seals')), registered=True)
           for k, v in COMPANIES.items() if k != FOREST]
    known = {compact(x) for k, v in COMPANIES.items() for x in [k, v.get('short', ''), v['label']] + v.get('aliases', [])}
    for n in extra:
        if compact(n) not in known:
            out.append(dict(id=n, label=n, short=n, seal=False, registered=False))
            known.add(compact(n))
    return out
