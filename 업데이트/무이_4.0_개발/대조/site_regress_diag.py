# -*- coding: utf-8 -*-
import re

def diag_docs(a):
    out = []
    for d in a.get('inputs') or []:
        try:
            pages = len(getattr(d, 'pages', None) or [])
            try:
                chars = sum(len(t or '') for t in d.all_page_texts()) if pages else 0
            except Exception:  # noqa: BLE001
                chars = -1
            out.append(dict(ext=getattr(d, 'suffix', ''), group=getattr(d, 'group', ''), sub=getattr(d, 'subtype', ''), pages=pages, chars=chars,
                            sheets=len(getattr(d, 'sheets', None) or {}), scope=bool(getattr(d, 'in_scope', True)), err=str(getattr(d, 'error', '') or '')[:60],
                            kind=re.sub(r'[가-힣]{2,4}(?=\.\w+$)', '', re.sub(r'\d', '#', str(d.name)))[:40]))
        except Exception as exc:  # noqa: BLE001
            out.append(dict(err=type(exc).__name__))
    return out


def diag_ledger(L):
    def mask(t):
        t = re.sub(r'‘[가-힣]{2,4}’', '‘□’', str(t))
        t = re.sub(r'01\d[- ]?\d{3,4}[- ]?\d{4}', '□', t)
        return t[:200]
    PERSONAL = re.compile(r'holder|Name|name|address|Address|birth|Birth|phone|rep|Rep|delegat|owner|applicant')
    facts = {}
    for k, f in (getattr(L, 'facts', {}) or {}).items():
        v = getattr(f, 'value', None)
        if PERSONAL.search(k):
            v = None if v in (None, '') else '(있음)'
        facts[k] = [None if v is None else str(v)[:40], str(getattr(f, 'status', ''))]
    notes = []
    for item in getattr(L, 'notes', []) or []:
        try:
            notes.append('[%s] %s' % (item[0], mask(item[1])))
        except Exception:  # noqa: BLE001
            notes.append(mask(item))
    return facts, notes[:60]

