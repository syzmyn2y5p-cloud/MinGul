"""Weighing records (계근): read every row of every sheet, keep this case's rows, drop duplicates."""
import datetime as _dt
import math
from decimal import Decimal
import re

from openpyxl.utils import column_index_from_string, get_column_letter

from . import parcel, weigh344

FIELDS = {
    'date': r'^(?:(?:계량|계근|계측|입고|출고|전표|반입|반출|납품|운송|작업|측정)일(?:자|시)?|영업일|일자|날짜|일시)$',
    'ticket': r'^(?:(?:계량|계근|계측|전표|계근표|계량표|계측표)(?:번호|no)|전표)$',
    'code': r'^작업코드$',
    'vehicle': r'^(?:(?:운송|운반|입고|출고)?차량(?:번호|no|번)?|차번|차번호|차량등록번호)$',
    'plant': r'^(?:사업장|공장)명?$',
    'scale': r'^(?:계근대|계량대|계량기)(?:명|번호|id)?$',
    'unit': r'^(?:단위|중량단위|수량단위)$',
    't1': r'^(?:1차|입고|계근|계량|계측|총중량)(?:시간|시각)$',
    't2': r'^(?:2차|출고|공차)(?:시간|시각)$',
    'w1': r'^(?:1차중량|총중량|만차중량|실차중량)$',
    'w2': r'^(?:2차중량|공차중량|공차)$',
    'loss': r'^(?:감량|감량중량|공제중량)$',
    'net': r'^(?:(?:계량|계근|계측)?(?:실중량|순중량)|정량|실계량|실계근량|실계측량|실수량|정미중량|순수량|실중|실량)$',
    'quantity': r'^(?:(?:계량|계측|계근)(?:수량|중량|량|값)?|(?:입고|출고|반입|반출|납품|운송|측정)(?:수량|중량|량)|수량|중량|무게|계중량)$',
    'site': r'^(?:임산물|산림)?소재지$|^산지$|^현장(?:명|주소|소재지)?$|^주소$|^발생지$|^산림주소$',
    'vendor': r'^(?:납품업체|거래처|업체|공급업체|수집업체)명?$',
    'cat1': r'^대분류$',
    'cat2': r'^중분류$',
    'item': r'^납품품목$|^품목$|^품명$',
}
_TOTAL = re.compile(r'^(?:총합계|합계|소계|누계|합산|일계|월계|총계|총차량대수|계|TOTAL|SUBTOTAL|SUM)(?:[:(（].*|\d+(?:대|건|회))?$', re.I)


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
    if not m and re.fullmatch(r'\d{6}', t):
        m = re.fullmatch(r'(\d{4})(\d{2})(\d{2})', '20' + t)
    if m:
        try:
            return _dt.date(*map(int, m.groups())).isoformat()
        except ValueError:
            return None
    return None


_UNIT = re.compile(r'(?:[\[(（]?(kg|㎏|t|ton|톤|킬로그램)[\])）]?)$', re.I)
_HEADER = [(k, re.compile(p, re.I)) for k,p in FIELDS.items()]


def _unit(value):
    m = _UNIT.search(re.sub(r'\s+', '', str(value)))
    if m:
        return 't' if m[1].lower() in ('t','ton','톤') else 'kg'
    return ''


def _headers(cells):
    """머리행이 다시 나오면 해당 행의 열 순서와 단위로 전환한다."""
    found = {}
    for ref, (v, _) in cells.items():
        if not isinstance(v, str) or len(v) > 60 or not re.search('[가-힣]', v):
            continue
        key = _UNIT.sub('', re.sub(r'[\s._\-]+', '', v))
        for field, pattern in _HEADER:
            if pattern.fullmatch(key):
                r, c = _split(ref)
                row = found.setdefault(r, {})
                if field not in row or key == '실중량':
                    row[field] = c
                break
    for r, cols in sorted(found.items()):
        # 수량조사서의 본수·재적·예정량은 계측 전표가 아니다.
        if 'net' not in cols and 'quantity' in cols and ('vehicle' in cols or 'ticket' in cols):
            cols['net'] = cols['quantity']
        cols.pop('quantity', None)
        if 'net' in cols and ('date' in cols or 'vehicle' in cols or 'ticket' in cols):
            yield r, cols


def find_header(cells, strict=False):
    pending = None
    for r, cols in _headers(cells):
        if 'date' in cols and 'vehicle' in cols:
            return r, cols
        if not pending and not strict:
            pending = r, cols
    return pending or (None, {})


def _kg(value, unit):
    if value is None or isinstance(value, bool):
        return None
    text = _UNIT.sub('', str(value).strip()).strip()
    if not re.fullmatch(r'[+-]?(?:[\d]{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?', text):
        return None
    kg = Decimal(text.replace(',', '')) * (1000 if unit == 't' else 1)
    return float(kg) if math.isfinite(float(kg)) else None


def _row_formula(expr, row, cols, rec, units, sheet_unit):
    """저장값 없는 원본 실중량 수식 중 같은 행의 알려진 차감식만 재현한다."""
    if not expr or any(k not in cols or not isinstance(rec.get(k),(int,float)) for k in ('w1','w2')):
        return None
    formula = re.sub(r'[\s$]', '', expr.upper()).removeprefix('=')
    first, second = (col(cols[k]) + str(row) for k in ('w1','w2'))
    guard = f'IF(COUNT({first}:{second})=2,'
    if formula.startswith(guard) and formula.endswith(',"")'):
        formula = formula[len(guard):-4]
    used = ['net','w1','w2']
    deduction = Decimal(0)
    if 'loss' in cols and formula.endswith('-' + col(cols['loss']) + str(row)):
        if not isinstance(rec.get('loss'),(int,float)):
            return None
        used.append('loss')
        deduction = Decimal(str(rec['loss']))
        formula = formula.rsplit('-',1)[0]
    if len({units[k] or _unit(rec.get('unit')) or sheet_unit or 'kg' for k in used}) != 1:
        return None
    delta = Decimal(str(rec['w1'])) - Decimal(str(rec['w2']))
    if formula == f'ABS({first}-{second})':
        return float(abs(delta) - deduction)
    if formula in (f'{first}-{second}', f'({first}-{second})'):
        return float(delta - deduction)


def _sheet_hint(name, cells):
    """계측표 단서는 있으나 열 매칭이 안 된 시트도 사용자에게 알린다."""
    if re.search(r'계측증명서|계근표|계량표|계측표', re.sub(r'\s+', '', name)):
        return True
    signals = set()
    for v, _ in cells.values():
        if not isinstance(v, str) or len(v)>60:
            continue
        text = re.sub(r'\s+', '', v)
        if re.search(r'계량일|계측일|계근일|차량번호|차번', text):
            signals.add('ticket')
        if re.search(r'실중량|순중량|수량|계근량|계측량|총중량|1차중량', text):
            signals.add('weight')
        if len(signals) == 2:
            return True
    return False


def read_sheets(doc, *, issues=None):
    """사용자가 선택한 표의 시트·행·단위를 보존한다. 미확정 전표는 보류 사유와 함께 돌려준다."""
    rows, notes = [], []
    for sname, sh in (doc.sheets or {}).items():
        headers = dict(_headers(sh['cells']))
        if not headers:
            if issues is not None and _sheet_hint(sname, sh['cells']):
                issues.append(f'{doc.name} · {sname} 계측 전표의 열을 인식하지 못했습니다. 날짜·차량번호·실중량 또는 수량(kg/t)을 확인하세요.')
            continue
        grid = {}
        for ref, pair in sh['cells'].items():
            r, c = _split(ref)
            grid.setdefault(r, {})[c] = pair
        cols, units, sheet_unit = {}, {}, ''
        totals, inferred, start = [], [], len(rows)
        for r, cells in sorted(grid.items()):
            for v, _ in cells.values():
                if isinstance(v,str) and '단위' in v and re.fullmatch(r'[\[(（]?(?:중량)?단위[:：]?(?:kg|㎏|t|ton|톤|킬로그램)[\])）]?',
                                                      re.sub(r'\s+', '', v), re.I):
                    sheet_unit = _unit(v)
            if r in headers:
                cols = headers[r]
                units = {k: _unit(cells[c][0]) for k,c in cols.items() if k in ('net','w1','w2','loss')}
                label = str(cells[cols['net']][0])
                continue
            if not cols:
                continue
            rec = {k: cells.get(c, (None,))[0] for k, c in cols.items()}
            raw = rec['net']
            expr = cells.get(cols['net'], (None,None))[1] or ''
            if (any(isinstance(v,str) and _TOTAL.fullmatch(re.sub(r'\s+', '',v)) for v,_ in cells.values())
                    or (re.match(r'^=?\s*(?:SUM|SUBTOTAL|AGGREGATE)\s*\(', expr, re.I)
                        and not (rec.get('vehicle') or rec.get('ticket')))):
                totals.append(r)
                continue
            # 서식 하단의 수집기간·날인란은 차량번호 열에 날짜나 설명이 들어가기도 한다.
            if (raw in (None, '') and not rec.get('ticket') and not (rec.get('vehicle') and _date(rec.get('date')))
                    and not any(_num(rec.get(k)) is not None for k in ('w1','w2'))):
                continue
            if not (rec.get('vehicle') or rec.get('ticket') or _date(rec.get('date'))):
                if isinstance(raw,str) and _UNIT.fullmatch(raw.strip()):
                    for key in units:
                        units[key] = _unit(rec.get(key)) or units[key]
                    continue
                if _kg(raw,'kg') is None:
                    continue
            row_unit = str(rec.get('unit') or '').strip()
            if row_unit and not _UNIT.fullmatch(row_unit):
                rec['_review'] = '중량 단위 확인 필요'
            for key, default in units.items():
                value = rec[key]
                if value in (None, ''):
                    continue
                declared = {_unit(value), _unit(row_unit), default} - {''}
                if len(declared) > 1:
                    rec['_review'] = '열·행의 중량 단위가 서로 다릅니다.'
                if key == 'net' and not declared and not sheet_unit and '수량' in re.sub(r'\s+', '', label):
                    inferred.append(r)
                    rec['_unitCheck'] = True
                rec[key] = _kg(value, _unit(value) or _unit(row_unit) or default or sheet_unit)
            if raw in (None,'') and expr:
                rec['net'] = _row_formula(expr, r, cols, rec, units, sheet_unit)
                raw = expr
            if isinstance(rec['net'],(int,float)) and rec['net'] < 0:
                kind = '반품' if '반품' in str(rec.get('item') or '') else '음수 계근'
                rec['_review'] = f'{kind} {rec["net"]:,}kg · 대응 원전표와 차감 근거 확인 전까지 반영 보류'
            elif not rec['net']:
                rec['_review'] = '실중량 누락·판독 불가 또는 0 이하'
            rec['date'] = _date(rec.get('date'))
            rec.update(sheet=sname, row=r, file=doc.name, _rawNet=raw,
                       _cell=col(cols['net'])+str(r), _sha=getattr(doc,'sha256',''),
                       _path=getattr(doc,'relative',None) or doc.name)
            rows.append(rec)
        notes.append(f'{doc.name} · {sname}: 머리행 {", ".join(map(str,headers))}행, 계근행 {len(rows)-start}건')
        if issues is not None and len(rows) == start:
            issues.append(f'{doc.name} · {sname} 계측 머리행 아래에 판독 가능한 전표가 없습니다.')
        if totals:
            weigh344.mark_totals(rows[start:], sh['cells'], totals)
            notes.append(f'{doc.name} · {sname}: 집계행 {len(totals)}건 제외 ({", ".join(map(str,totals))}행)')
        if inferred:
            notes.append(f'{doc.name} · {sname}: 수량 단위 미기재 {len(inferred)}건, 계측 양식 kg 기준으로 합산. 원본 단위를 확인하세요.')
    return rows, notes


def _vendor(v):
    compact = re.sub(r'\s+', '', str(v or ''))
    return re.sub(r'유한회사|주식회사|㈜|[(（][주유][)）]', '', compact).casefold()


def vendor_matches(value, names):
    vendor = _vendor(value)
    keys = {_vendor(n) for n in names if n}
    return vendor in keys or (vendor == '지멧(장원목재)' and '지멧' in keys)


def _clock(value):
    if isinstance(value, _dt.datetime):
        value = value.time()
    if isinstance(value, (float,int)) and 0 <= value < 1:
        value = (_dt.datetime.min + _dt.timedelta(seconds=round(value*86400))).time()
    text = str(value or '').strip()
    match = re.fullmatch(r'(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\.0+)?',text)
    return '%02d:%02d:%02d' % tuple(map(int,match.groups('0'))) if match else text


def select(rows, target, vendor_names=(), *, direct=False):
    """자동 검색은 원래 필지·업체 조건 유지. 직접 첨부는 표기 차이와 무관하게 읽는다."""
    keep, other, dup = [], [], []
    names = {_vendor(v) for v in vendor_names if v}
    eligible = []
    for r in rows:
        site = None if direct else parcel.parse(str(r.get('site') or ''))
        vendor = _vendor(r.get('vendor'))
        vehicle = re.sub(r'\s+', '', str(r.get('vehicle') or ''))
        if not direct and target and site and not parcel.same(site, target):
            other.append(dict(r, _excluded='다른 소재지'))
            continue
        if not direct and names and vendor and not vendor_matches(vendor, names):
            other.append(dict(r, _excluded='다른 납품업체'))
            continue
        issue = r.get('_review')
        if not issue and (not isinstance(r.get('net'), (float,int)) or not math.isfinite(r['net']) or r['net'] <= 0):
            issue = '음수·반품 등 실중량 원전표 확인 필요'
        if not direct and target and not site:
            issue = '소재지 누락 또는 지번 판독 불가'
        elif not _date(r.get('date')) or not vehicle:
            issue = '계량일자·차량번호 확인 필요'
        if issue:
            other.append(dict(r, _review=issue))
            continue
        eligible.append((r, vendor, vehicle))
    if direct:
        eligible, revised_pending, replaced = weigh344.resolve(eligible, _clock)
        other.extend(revised_pending)
        dup.extend(replaced)
    vendors = {v for _, v, _ in eligible if v}
    mixed = len(vendors) > 1 or any(x.get('_excluded') == '다른 납품업체' for x in other)
    seen, tickets, conflicts = {}, {}, set()
    # 기존 증명 신청서의 계측표에는 전표번호 열이 없다. 번호가 남은 원전표를 먼저 보존한다.
    eligible.sort(key=lambda item: not str(item[0].get('ticket') or '').strip())
    numbered = {}
    for r, vendor, vehicle in eligible:
        if not direct and mixed and (not names or not vendor):
            other.append(dict(r, _review='복수 납품업체의 전표입니다. 업체 선택과 납품업체 칸을 확인하세요.'))
            continue
        ticket = str(r.get('ticket') or '').strip()
        signature = (r['date'], vehicle, _clock(r.get('t1')), _clock(r.get('t2')), r['net'])
        station = tuple(str(r.get(k) or '').strip() for k in ('plant','scale'))
        identifier = (station, r['date'], ticket)
        if ticket:
            if tickets.setdefault(identifier, signature) != signature:
                conflicts.add(identifier)
            numbered.setdefault(signature, []).append(r)
        elif signature in numbered:
            dup.append((r, numbered[signature][0]))
            continue
        # 시간·전표번호가 모두 없으면 다른 소재지의 운송을 중복이라고 단정할 수 없다.
        origin = '' if ticket or any(signature[2:4]) else re.sub(r'\s+', '', parcel.short_province(r.get('site')))
        key = (signature, identifier, origin)
        if key in seen:
            dup.append((r, seen[key]))
            continue
        seen[key] = r
    for (_, identifier, _), r in seen.items():
        if identifier in conflicts:
            other.append(dict(r, _review='같은 날짜·전표번호의 차량·시간·중량이 서로 다릅니다.'))
        else:
            keep.append(r)
    keep.sort(key=lambda r: (r.get('date') or '', _clock(r.get('t1')), _clock(r.get('t2'))))
    return keep, other, dup


def total_kg(rows):
    return float(sum(Decimal(str(r['net'])) for r in rows))


def period(rows):
    ds = sorted(r['date'] for r in rows if r.get('date'))
    return (ds[0], ds[-1]) if ds else (None, None)


def col(c):
    return get_column_letter(c)
