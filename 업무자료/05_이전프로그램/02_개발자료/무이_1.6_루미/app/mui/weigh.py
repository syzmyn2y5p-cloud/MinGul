"""Weighing records (계근): read every row of every sheet, keep this case's rows, drop duplicates."""
import datetime as _dt
import math
import re

from openpyxl.utils import column_index_from_string, get_column_letter

from . import parcel

FIELDS = {
    'date': r'^(?:(?:계량|계근|입고)일자?|일자|날짜)$',
    'ticket': r'^(?:계량|계근|전표)번호$',
    'code': r'^작업코드$',
    'vehicle': r'^(?:차량번호|차량|차번)$',
    't1': r'^1차시간$|^입고시간$',
    't2': r'^2차시간$|^출고시간$',
    'w1': r'^1차중량$|^총중량$',
    'w2': r'^2차중량$|^공차중량$',
    'loss': r'^감량$',
    'net': r'^실중량$|^순중량$|^정량$',
    'site': r'^(?:임산물)?소재지$|^산지$|^현장(?:명|주소)?$',
    'vendor': r'^(?:납품업체|거래처|업체|공급업체|수집업체)명?$',
    'cat1': r'^대분류$',
    'cat2': r'^중분류$',
    'item': r'^납품품목$|^품목$|^품명$',
}
_TOTAL = re.compile(r'^(?:총합계|합계|소계|누계|합산|일계|월계|총계|계|TOTAL|SUBTOTAL)(?:[:(（].*)?$', re.I)


def _split(ref):
    m = re.match(r'([A-Z]+)(\d+)', ref)
    return int(m.group(2)), column_index_from_string(m.group(1))


def _num(v):
    try:
        n = float(re.sub(r'(?:kg|㎏)$', '', str(v).strip().replace(',', ''), flags=re.I))
    except ValueError:
        return None
    return n if math.isfinite(n) else None


def _date(v):
    if isinstance(v, _dt.datetime):
        return v.date().isoformat()
    if isinstance(v, _dt.date):
        return v.isoformat()
    t = str(v or '').strip()
    m = re.fullmatch(r'(\d{4})[-./년\s]+(\d{1,2})[-./월\s]+(\d{1,2})(?:일|\.)?(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?', t)
    if not m:
        m = re.fullmatch(r'(\d{4})(\d{2})(\d{2})', t)
    if m:
        try:
            return _dt.date(*map(int, m.groups())).isoformat()
        except ValueError:
            return None
    return None


def read_sheets(doc):
    """Rows from every sheet that has a weighing header.  Returns (rows, notes)."""
    rows, notes = [], []
    for sname, sh in (doc.sheets or {}).items():
        grid, totals = {}, set()
        for ref, (v, _f) in sh['cells'].items():
            r, c = _split(ref)
            grid[r, c] = v
            if isinstance(v, str) and _TOTAL.fullmatch(re.sub(r'\s+', '', v)):
                totals.add(r)
        if not grid:
            continue
        maxr = max(r for r, _ in grid)
        header_row, cols = None, {}
        for r in range(1, min(maxr, 30) + 1):
            found = {}
            for (rr, c), v in grid.items():
                if rr != r or not isinstance(v, str):
                    continue
                key = re.sub(r'(?:\((?:kg|㎏)\)|kg|㎏)$', '', re.sub(r'\s+', '', v), flags=re.I)
                for f, pat in FIELDS.items():
                    if (f not in found or key == '실중량') and re.search(pat, key):
                        found[f] = c
            if 'net' in found and ('date' in found or 'vehicle' in found):
                header_row, cols = r, found
                break
        if not header_row:
            continue
        if totals:
            notes.append(f'{doc.name} · {sname}: 집계 표시가 있는 {len(totals)}행 제외')
        for r in range(header_row + 1, maxr + 1):
            if r in totals:
                continue
            rec = {f: grid.get((r, c)) for f, c in cols.items()}
            net = _num(rec.get('net'))
            if net is None or net <= 0:
                if not _date(rec.get('date')) or not rec.get('vehicle'):
                    continue
                rec['_review'] = '실중량 누락 또는 0 이하'
            rec['net'] = net
            for k in ('w1', 'w2', 'loss'):
                if rec.get(k) is not None:
                    rec[k] = _num(rec[k])
            rec['date'] = _date(rec.get('date'))
            rec['sheet'], rec['row'], rec['file'] = sname, r, doc.name
            rows.append(rec)
        notes.append(f'{doc.name} · {sname}: 머리행 {header_row}행, 계근행 {sum(1 for x in rows if x["sheet"] == sname)}건')
    return rows, notes


def _vendor(v):
    compact = re.sub(r'\s+', '', str(v or ''))
    return re.sub(r'유한회사|주식회사|㈜|[(（][주유][)）]', '', compact).casefold()


def select(rows, target, vendor_names=()):
    """Keep rows of the target parcel (exact lot; 산79 ≠ 산79-1) and drop exact duplicates."""
    keep, other, dup = [], [], []
    names = {_vendor(v) for v in vendor_names if v}
    eligible = []
    for r in rows:
        site = parcel.parse(str(r.get('site') or ''))
        vendor = _vendor(r.get('vendor'))
        vehicle = re.sub(r'\s+', '', str(r.get('vehicle') or ''))
        if target and site and not parcel.same(site, target):
            other.append(dict(r, _excluded='다른 소재지'))
            continue
        if names and vendor and vendor not in names:
            other.append(dict(r, _excluded='다른 납품업체'))
            continue
        issue = r.get('_review')
        if target and not site:
            issue = '소재지 누락 또는 지번 판독 불가'
        elif not _date(r.get('date')) or not vehicle:
            issue = '계량일자·차량번호 확인 필요'
        if issue:
            other.append(dict(r, _review=issue))
            continue
        eligible.append((r, vendor, vehicle))
    vendors = {v for _, v, _ in eligible if v}
    mixed = len(vendors) > 1 or any(x.get('_excluded') == '다른 납품업체' for x in other)
    seen, tickets, conflicts = {}, {}, set()
    for r, vendor, vehicle in eligible:
        if mixed and (not names or not vendor):
            other.append(dict(r, _review='복수 납품업체의 전표입니다. 업체 선택과 납품업체 칸을 확인하세요.'))
            continue
        ticket = str(r.get('ticket') or '').strip()
        key = (r['date'], vehicle, str(r.get('t1') or ''), str(r.get('t2') or ''), r['net'], ticket)
        if ticket:
            identifier = (r['date'], ticket)
            if tickets.setdefault(identifier, key) != key:
                conflicts.add(identifier)
        if key in seen:
            dup.append((r, seen[key]))
            continue
        seen[key] = r
    for key, r in seen.items():
        if (key[0], key[-1]) in conflicts:
            other.append(dict(r, _review='같은 날짜·전표번호의 차량·시간·중량이 서로 다릅니다.'))
        else:
            keep.append(r)
    keep.sort(key=lambda r: (r.get('date') or '', str(r.get('t1') or ''), str(r.get('t2') or '')))
    return keep, other, dup


def total_kg(rows):
    return sum(r['net'] for r in rows)


def period(rows):
    ds = sorted(r['date'] for r in rows if r.get('date'))
    return (ds[0], ds[-1]) if ds else (None, None)


def col(c):
    return get_column_letter(c)
