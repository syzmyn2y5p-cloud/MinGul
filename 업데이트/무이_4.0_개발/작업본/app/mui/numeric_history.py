"""Identify historical forms by their cell layout while retaining source sheet names."""
import re
from pathlib import Path


def compact(s):
    return re.sub(r'\s+', '', str(s or ''))


def numbered(path):
    return bool(re.fullmatch(r'(?:\d+[\s.()_\-]*)+', Path(path).stem.strip(' ()')))


def _value(grid, ref):
    pair = grid.get(ref)
    return compact(pair[0]) if pair else ''


def _layout(grid):
    get = lambda ref: _value(grid, ref)
    if ('발급신청서' in get('A2') and ('임산물소재지' in get('B11') or '소재지' in get('T7'))
            or ('수집승인번호' in get('R4') and '소재지' in get('T7') and '침엽수' in get('O4'))):
        return '1.발급신청서'
    row = next((i for i in (18, 16, 14) if '임산물소재지' in get('B'+str(i))), None)
    if row and ('벌채목적' in get('B'+str(row+1)) or '허가신청서' in get('F2')
                or '미이용산림바이오매스' in get('A2')):
        if row == 14 or (row == 18 and ('침엽수' in get('G28') or '수허가자' in get('B16')
                                        or '수종' in get('F22'))):
            return '신청서'
        return '허가신청서'
    if ('전체주산물' in get('L10') and '전체부산물' in get('N10')
            or (get('C10') == '수종' and '주산물' in get('D10') and '부산물' in get('F10')
                and get('L11').lower() in ('kg', '㎏') and get('N11').lower() in ('kg', '㎏'))):
        return '집계표'
    return None


def find_sheet(sheets, role):
    """Use the named form when present. Never arbitrarily choose between two unnamed forms."""
    sheets = sheets or {}
    matches = []
    for name, sheet in sheets.items():
        layout = _layout(sheet.get('cells', {}))
        if compact(name) == role and layout in (None, role):
            return name
        if layout == role:
            matches.append(name)
    if len(matches) == 1:
        return matches[0]
    return None


def find_measurements(sheets):
    """Recognise a dated weighing table even with a numbered tab and missing title."""
    from .weigh import find_header
    return [name for name, sheet in (sheets or {}).items()
            if '계측증명서' in compact(name)
            or '계측증명서' in _value(sheet.get('cells', {}), 'A1')
            or find_header(sheet.get('cells', {}), strict=False)[0]]
