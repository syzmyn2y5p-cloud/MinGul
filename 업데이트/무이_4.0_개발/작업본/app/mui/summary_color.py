"""수집허가 집계표에 수종·산물별 산입 근거를 표시한다."""
import copy
import math
import re
import zipfile

from lxml import etree

from . import formula as fx, yield_rules
from .xlsxbook import Book, Q, ref_of


# 산입 대상은 기존의 행·열·수식으로 판정한다. 색상은 표시용으로만 사용한다.
MAIN, BY = '225880', '34699E'
# 구분·단위행의 두 색은 유지하고 실제 산입 셀과 해당 근거가 일치하는 합계만 강조한다.
INCLUDED = INCLUDED_TOTAL = 'FBE1EA'
CAPTION = ('집계표의 네이비 머리글은 전체주산물, 블루 머리글은 전체부산물입니다. '
           '연한 분홍은 신청량에 넣은 칸입니다. 전체부산물은 수종 전부와 합계를 분홍으로, '
           '재선충·산불피해목처럼 원목(전체주산물)도 넣으면 그 칸도 분홍으로 표시합니다.')
OLD_MARKS = {'B9DAFA', 'FFFF00', 'A62C55'}
TOTAL_LABELS = ('합계', '계', '소계', '전체합계')


def legend(sheet='', note=''):
    return dict(sheet=sheet, main=[], by=[], totals=[], mainColor='#'+MAIN, byColor='#'+BY, note=note)


def _positive(value):
    return fx.is_num(value) and math.isfinite(value) and value > 0


def _xml(root):
    return etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)


def _species_rows(sheet, total):
    """집계표에서 수종 이름이 있는 줄(12행~합계 앞)."""
    rows = []
    for row in range(12, total):
        name = sheet.read('C'+str(row))[0]
        # 숨긴 빈 수종 줄은 수식 결과가 0으로 남으므로 글자가 있는 줄만 수종으로 본다.
        if isinstance(name, str) and re.search(r'[가-힣A-Za-z]', name):
            rows.append(row)
    return rows


def _matching_totals(book, total, marks):
    """4.0.5: 수종 줄이 모두 산입된 열은 합계도 같은 분홍으로 칠한다(밍굴 12-16: 전체부산물은 합계까지 분홍).

    일부 수종만 산입된 주산물(재선충 소나무류만 원목 포함 등)은 합계가 신청량과 다르므로 칠하지 않는다."""
    sheet = book[marks['sheet']]
    rows = _species_rows(sheet, total)
    included = set(marks['main'] + marks['by'])
    totals = []
    for col in 'LMNO':
        if rows and all(col + str(r) in included for r in rows):
            totals.append(col + str(total))
    return totals


def _paint(book, cells, total, marks):
    """산입한 양수와 검산된 합계를 같은 연분홍으로 표시한다."""
    from .paper_style import _Styles
    styles = _Styles(book)
    marks['totals'] = _matching_totals(book, total, marks)
    marks.update(valueColor='#'+INCLUDED, totalColor='#'+INCLUDED_TOTAL)
    selected = set(marks['main'] + marks['by'])
    totals = set(marks['totals'])
    # 산입 대상이 바뀐 이전 사본에서도 흰 글자가 흰 바탕에 남지 않게 한다.
    previous_marks = OLD_MARKS | {'0B6B60', MAIN, BY, INCLUDED, INCLUDED_TOTAL}
    for row in range(12, total+1):
        for col in 'LMNO':
            ref = col+str(row)
            cell = cells.get(ref)
            if cell is None:
                continue
            if ref in totals:
                color = INCLUDED_TOTAL
            elif ref in selected:
                color = INCLUDED
            elif styles.rgb(cell) in previous_marks:
                color = 'FFFFFF'
            else:
                continue
            styles.apply(cell, color=color, fit=False)
    book.put('xl/styles.xml', _xml(styles.tree))


def fresh(book, chosen, total):
    """신규 계산은 조사서에 실제로 쓴 행과 주·부산물별 산입 여부를 그대로 사용한다.

    4.0.5: 값이 0이거나 비어도 산입 수종 줄은 같은 색으로 칠해 표가 한 가지 색으로 보이게 한다."""
    sheet = book['집계표']
    marks = legend(sheet.name)
    for number, (main, by) in chosen.items():
        for col in 'LMNO':
            ref = col+str(number)
            group = 'main' if col in 'LM' else 'by'
            if main if group == 'main' else by:
                marks[group].append(ref)
    _paint(book, sheet.cells(), total, marks)
    sheet.dirty = True
    return marks


class _References:
    """기존 양식의 앞장→조사서→집계표 계산 경로만 평가하고 집계표 아래쪽 수식은 다시 실행하지 않는다."""

    def __init__(self, book, summary, front, total):
        self.book = book
        self.summary = summary
        self.total = total
        self.names = (front, '미이용예정수량조사서', summary)
        self.cells = set()

    def has_sheet(self, name):
        return name in self.names and self.book.has_sheet(name)

    def get_cell(self, sheet, row, col):
        if not self.has_sheet(sheet) or row > 2048 or col > 128:
            raise fx.Unsupported('집계 범위 밖의 수식')
        ref = ref_of(row, col)
        value, formula = self.book[sheet].read(ref)
        if sheet == self.summary and row != self.total:
            if 12 <= row < self.total and 12 <= col <= 15 and _positive(value):
                self.cells.add(ref)
            return value, None
        return value, formula

    def read(self, sheet, ref, expected):
        if not fx.is_num(expected) or not re.fullmatch(r'[A-Z]{1,3}\d+', ref):
            return set()
        self.cells = set()
        try:
            actual = fx.Context(self).value(sheet, *fx.split_ref(ref))
        except (fx.Unsupported, fx.ErrorSignal, ArithmeticError, RecursionError, ValueError):
            return set()
        if not fx.is_num(actual) or not math.isclose(actual, expected, abs_tol=0.005001):
            return set()
        return self.cells


def _linked(book, item, name, total):
    front = item['sheet']
    tracer = _References(book, name, front, total)
    used = set()
    for key in ('tons', 'volume'):
        source = item['refs'].get(key, '')
        tab, _, ref = source.rpartition('!')
        expected = item['fields'].get(key)
        if key in item.get('recovered', ()) and tab == name:
            used.update(ref.split(','))
        elif tab == front:
            used.update(tracer.read(tab, ref, expected))
        # 직접 입력한 합계가 조사서 총계와 표시 단위까지 맞을 때만 해당 근거를 추가한다.
        survey = '미이용예정수량조사서'
        if not book.has_sheet(survey):
            continue
        for address in book[survey].cells():
            if not re.fullmatch(r'B\d+', address):
                continue
            if str(book[survey].read(address)[0]).replace(' ', '') not in TOTAL_LABELS:
                continue
            col = 'O' if key == 'tons' else 'J'
            used.update(tracer.read(survey, col+address[1:], expected))
    return _verified_pairs(book[name], used, item)


def _verified_pairs(sheet, used, item):
    """조사서가 ㎥만 참조하면 수종별 kg 환산과 신청 총중량까지 맞을 때만 짝을 보완한다."""
    from . import biomass_conversion as biomass, species

    pairs = set(used)
    for ref in used:
        if not re.fullmatch(r'[LMNO]\d+', ref):
            continue
        kg, volume = ('L', 'M') if ref[0] in 'LM' else ('N', 'O')
        row = ref[1:]
        raw = sheet.read('C'+row)[0]
        if not isinstance(raw, str) or not raw.strip():
            continue
        key = raw if species.info(raw) else yield_rules.canonical(raw)[0]
        if not key:
            continue
        weight = sheet.read(kg+row)[0]
        amount = sheet.read(volume+row)[0]
        if not _positive(weight) or not _positive(amount):
            continue
        if math.isclose(weight, amount * biomass.factor(species.conifer(key)) * 1000, abs_tol=1e-6):
            pairs.update((kg+row, volume+row))
    if pairs == used:
        return used
    for key, columns, scale in (('tons', 'LN', 1000), ('volume', 'MO', 1)):
        target = item['fields'].get(key)
        values = [sheet.read(ref)[0] for ref in pairs if ref and ref[0] in columns]
        if not _positive(target) or not all(_positive(v) for v in values):
            return used
        if not math.isclose(math.fsum(values)/scale, target, abs_tol=.005001):
            return used
    return pairs


def _mark_existing(book, item, sheet, total):
    used = _linked(book, item, sheet.name, total)
    marks = legend(sheet.name)
    mismatch = []
    rule = item.get('rule')
    for row in range(12, total):
        name = sheet.read('C'+str(row))[0]
        if not isinstance(name, str) or not name.strip():
            continue
        allowed = yield_rules.inclusion(rule, name) if rule in yield_rules.LABELS else (False, False)
        for col in 'LMNO':
            ref = col + str(row)
            if ref not in used or not _positive(sheet.read(ref)[0]):
                continue
            index = int(col in 'NO')
            if allowed[index]:
                marks['by' if index else 'main'].append(ref)
            else:
                mismatch.append(ref)
    if not used:
        marks['note'] = '수량을 직접 기재했거나 신청량과 일치하는 집계표 참조가 없어 색 표시를 보류했습니다.'
    elif mismatch:
        marks['note'] = '기존 산식 중 현재 산입 기준과 다른 칸은 색을 뺐습니다. 기존 신청량은 보존했습니다. ' + ', '.join(mismatch)
    else:
        kg = sum(sheet.read(ref)[0] for ref in marks['by']+marks['main'] if ref[0] in 'LN')
        if kg and abs(kg / 1000 - item['fields']['tons']) > .005001:
            marks['note'] = '신청량에 직접 입력·조정한 값이 있어 집계표에서 추적되는 물량만 표시했습니다.'
    return marks


def archive(path, item):
    """새 접수일로 복원한 표준 사본의 배치와 산입 표시를 고친다. 원본 수식은 유지한다."""
    if path.suffix.lower() not in ('.xlsx', '.xlsm'):
        return legend(note='구형 XLS 파일은 수량 역산표에서 확인하세요.')
    book = Book(path)
    name = next((n for n in book.sheets if n.strip() == '집계표'), None)
    if not name:
        return legacy(item)
    sheet = book[name]
    total = next((r for r in range(12, 512)
                  if str(sheet.read('C'+str(r))[0]).replace(' ', '') in TOTAL_LABELS), None)
    if not total or str(sheet.read('C10')[0]).strip() != '수종':
        return legend(note='집계표의 수종별 합계 행을 식별하기 어렵습니다.')
    marks = _mark_existing(book, item, sheet, total)
    # Book의 조회용 트리는 공유 수식을 확장한다. 저장 시에는 원본 XML의 s 속성만 건드린다.
    root = etree.fromstring(book.raw(sheet.part))
    cells = {c.get('r'): c for c in root.iter(Q('c'))}
    _paint(book, cells, total, marks)
    book.put(sheet.part, _xml(root))
    from .collect_layout332 import apply_layout
    apply_layout(book, archive=True)
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED, compresslevel=2) as out:
        for part in book.order:
            out.writestr(part, book.raw(part))
    return marks


def legacy(item):
    """집계표가 없는 구양식은 수량표 V:Y의 수종별 역산 결과를 검토용 표에만 표시한다."""
    if not item.get('species'):
        return legend(note='그림 또는 수종별 주·부산물 원표가 없는 양식입니다. 신청 총량만 표시했습니다.')
    marks = legend('역산표 · 산입 집계표')
    for number, row in enumerate(item['species'], 2):
        for index, value in enumerate(row['raw']):
            group = 'main' if index < 2 else 'by'
            if row[group] and _positive(value):
                marks[group].append('BCDE'[index]+str(number))
    remarks = '구양식 수량표를 현재 산입 기준으로 역산해 수량 역산표의 산입 집계표에 표시했습니다.'
    gap = item.get('computed', {}).get('difference')
    if fx.is_num(gap) and abs(gap) > .005001:
        remarks += f' 기존 신청량과 {gap:+,.6f} t 차이가 있습니다.'
    marks['note'] = remarks
    return marks


def append_legacy(wb, item, marks):
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.worksheet.properties import PageSetupProperties

    ws = wb.create_sheet('산입 집계표', 1)
    ws.append(['수종', '주산물 kg', '주산물 ㎥', '부산물 kg', '부산물 ㎥', '수량표 위치', '역산 근거'])
    for c in ws[1]:
        c.fill = PatternFill('solid', fgColor='FF283B44')
        c.font = Font(name='맑은 고딕', bold=True, color='FFFFFFFF')
        c.alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 26
    for row in item['species']:
        ws.append([row['name'], *row['raw'], row['sheet']+'!'+row['anchor'], row['basis']])
    for row in ws.iter_rows(min_row=2, min_col=2, max_col=5):
        for c in row:
            c.number_format = '#,##0.0000'
    for group, color in (('main', INCLUDED), ('by', INCLUDED)):
        for ref in marks[group]:
            ws[ref].fill = PatternFill('solid', fgColor='FF'+color)
            font = copy.copy(ws[ref].font)
            font.color = 'FF000000'
            ws[ref].font = font
    outer = Side(style='medium', color='FF263C53')
    inner = Side(style='thin', color='FF8393A4')
    last = ws.max_row
    for row in ws.iter_rows(min_row=1, max_row=last, min_col=1, max_col=7):
        for c in row:
            c.border = Border(left=outer if c.column == 1 else inner,
                              right=outer if c.column == 7 else inner,
                              top=outer if c.row == 1 else inner,
                              bottom=outer if c.row == last else inner)
    ws.append(['현 기준 역산(t)', item.get('computed', {}).get('tons'), '기존 신청(t)', item['fields'].get('tons')])
    ws.append([marks['note']])
    ws.merge_cells(start_row=ws.max_row, end_row=ws.max_row, start_column=1, end_column=7)
    ws.cell(ws.max_row, 1).alignment = Alignment(wrap_text=True, vertical='center')
    ws.row_dimensions[ws.max_row].height = 35
    for col, width in zip('ABCDEFG', (21, 19, 18, 19, 18, 31, 55)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = 'B2'
    ws.print_title_rows = '1:1'
    ws.print_area = f'A1:G{ws.max_row}'
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.paperSize = ws.PAPERSIZE_A3
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
