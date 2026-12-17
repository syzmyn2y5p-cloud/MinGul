"""수집신고 사본의 빈 수종행과 산입 표시. 원본 셀, 캐시, 수식과 표 번호는 이동하지 않는다."""
import re

from .summary_color import INCLUDED, TOTAL_LABELS
from .xlsxbook import Q


def _key(value):
    return re.sub(r'\s+', '', str(value if value is not None else ''))


def _value(sheet, col, r):
    return _key(sheet.read(f'{col}{r}')[0])


def _has_data(sheet, col, r):
    return _value(sheet, col, r) not in ('', '-', '–', '—', '0', '0.0', '0.00')


def _table(sheet, col, top, skip=2):
    """윗부분 수량표, 집계표 등 수종 표제와 실제 합계 사이만 대상으로 한다."""
    if _value(sheet, col, top) != '수종':
        return range(0)
    last = next((i for i in range(top+skip, top+2049)
                 if _value(sheet, col, i) in TOTAL_LABELS), None)
    return range(top+skip, last) if last else range(0)


def _header(sheet, col, text):
    for ref in sheet.cells():
        if ref.startswith(col) and ref[1:].isdigit() and _key(sheet.read(ref)[0]) == text:
            return int(ref[1:])
    return 0


def _rows(sheet):
    q = _value(sheet, 'E', 2) == '수종' and _value(sheet, 'H', 2) == '본수'
    if sheet.name.strip() == '집계표':
        yield 'C', _table(sheet, 'C', 10), 'DEFGHIJKLMNO'
    elif q:
        yield 'E', _table(sheet, 'E', 2), 'FGH'
        top = _header(sheet, 'Q', '전체주산물')
        if top and _value(sheet, 'S', top) == '전체부산물':
            yield 'H', _table(sheet, 'H', top), 'IJKLMNOPQRST'
    elif '예정수량조사서' in sheet.name:
        for col in ('B', 'C'):
            top = _header(sheet, col, '수종')
            if top:
                yield col, _table(sheet, col, top, skip=3), ('JORU' if col == 'B' else 'EHKNPRTUV')


def compact(sheet, tree, styles):
    """양식에서 숨겼던 행에 새 값이 생기면 다시 노출한다. 판독 보류 시 첫 입력칸은 남긴다."""
    nodes = {int(n.get('r')): n for n in tree.iter(Q('row'))}
    changed = False
    for col, rows, numeric in _rows(sheet):
        if not rows:
            continue
        active = {r for r in rows if _has_data(sheet, col, r) or
                  any(_has_data(sheet, field, r) for field in numeric)}
        for r in (*rows, rows.stop):
            row = nodes.get(r)
            if row is None:
                continue
            if r == rows.stop:
                row.attrib.pop('hidden', None)
                label = row.find(f"{Q('c')}[@r='{col}{r}']")
                if label is not None:
                    was_edge = label.get('s', '0') in styles.upright
                    styles.apply(label, align='center', fit=False)
                    if was_edge:
                        styles.upright.add(label.get('s'))
            elif r in active or (not active and r == rows.start):
                row.attrib.pop('hidden', None)
            else:
                row.set('hidden', '1')
            changed = True
    return changed


def included_species(book, styles):
    """집계표에서 산식별로 검산한 분홍색 산입 행을 수종명별로 읽는다."""
    selected = [set(), set()]
    sheet = next((sh for sh in book.sheets.values() if sh.name.strip() == '집계표'), None)
    if sheet is None:
        return selected
    for r in _table(sheet, 'C', 10):
        for part, cols in enumerate(('LM','NO')):
            cells = [sheet.cells().get(f'{col}{r}') for col in cols]
            if all(c is not None and styles.rgb(c) == INCLUDED for c in cells):
                selected[part].add(_value(sheet, 'C', r))
    return selected


def finish(sheet, tree, styles, selected, principal, agent):
    name = sheet.name.strip()
    cells = {c.get('r'): c for c in tree.iter(Q('c'))}
    if '위임장' in name:
        # 하단 서명란의 명칭도 같은 색으로 처리한다. 서명/도장 및 성명 셀은 유지한다.
        for ref in cells:
            if not ref.startswith('Q') or not ref[1:].isdigit():
                continue
            label = _key(sheet.read(ref)[0])
            if label in ('위임자','수임자'):
                for col in 'QRST':
                    c = cells.get(col+ref[1:])
                    if c is not None:
                        styles.apply(c, color=principal if label == '위임자' else agent, align='center')
        return
    if _value(sheet, 'E', 2) != '수종' or _value(sheet, 'H', 2) != '본수':
        return
    top = _header(sheet, 'Q', '전체주산물')
    if not top or _value(sheet, 'S', top) != '전체부산물':
        return
    rows = _table(sheet, 'H', top)
    if not rows:
        return
    for part, (cols, label) in enumerate((('QR','전체주산물'), ('ST','전체부산물'))):
        eligible = selected[part]
        present = {r for r in rows if any(_has_data(sheet, c, r) for c in cols)}
        marked = {r for r in present if _value(sheet, 'H', r) in eligible}
        # 혼합 현장에서 일부 수종만 산입되면 전체 주산물 원계는 강조하지 않는다.
        total = bool(marked) and marked == present
        for r in rows:
            if r in marked:
                for col in cols:
                    c = cells.get(f'{col}{r}')
                    if c is not None:
                        styles.apply(c, color=INCLUDED, fit=True)
        if total:
            for col in cols:
                c = cells.get(f'{col}{rows.stop}')
                if c is not None and _has_data(sheet, col, rows.stop):
                    styles.apply(c, color=INCLUDED, fit=True)
        start = _header(sheet, 'I', label)
        if not start or start >= top:
            continue
        # 구분 칸은 원래의 남색과 청록색을 유지하고 ㎥·kg 값과 병합 끝 칸만 채운다.
        for r in (start, start+1):
            for col in 'KL':
                c = cells.get(f'{col}{r}')
                if c is None:
                    continue
                if total and _has_data(sheet, 'K', r):
                    styles.apply(c, color=INCLUDED, fit=True)
                elif styles.rgb(c) == INCLUDED:
                    styles.apply(c, color='FFFFFF', fit=True)


