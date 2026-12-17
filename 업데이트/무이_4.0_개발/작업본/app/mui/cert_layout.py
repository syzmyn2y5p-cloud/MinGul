"""증명서의 첨부 구간만 편집한다. 다른 시트의 그림·공유 자산은 그대로 둔다."""
import math
import posixpath
import unicodedata
import re
from urllib.parse import unquote

from lxml import etree

from .xlsxbook import Q, RNS, XDR, A, parse_ref, ref_of, shift_rows_in_formula


def xml(element):
    return etree.tostring(element, xml_declaration=True, encoding='UTF-8', standalone=True)


def _owner(rels):
    return posixpath.join(posixpath.dirname(posixpath.dirname(rels)), posixpath.basename(rels)[:-5])


def _target(rels, target):
    return posixpath.normpath(posixpath.join(posixpath.dirname(_owner(rels)), unquote(target))).lstrip('/')


def relative_drawings(book):
    """업로드한 양식이 /xl/ 기준 절대 패키지 경로를 쓰는 경우도 읽는다."""
    for name in book.order:
        if not name.endswith('.rels') or not name.startswith(('xl/worksheets/', 'xl/drawings/')):
            continue
        tree = etree.fromstring(book.raw(name))
        changed = False
        for node in tree:
            target = node.get('Target', '')
            if target.startswith(('/xl/drawings/', '/xl/media/')) and node.get('TargetMode') != 'External':
                node.set('Target', posixpath.relpath(target[1:], posixpath.dirname(_owner(name))))
                changed = True
        if changed:
            book.put(name, xml(tree))


def drop_unused_images(book):
    """그림 교체 후 xlsx를 풀어도 이전 현장 이미지가 남지 않도록 고아 관계만 정리한다."""
    detached, live = set(), set()
    for part in book.order:
        if not part.endswith('.rels') or not book.has_part(part):
            continue
        relations = etree.fromstring(book.raw(part))
        owner = _owner(part)
        changed = False
        ids = None
        if re.fullmatch(r'xl/drawings/[^/]+\.xml', owner) and book.has_part(owner):
            drawing = etree.fromstring(book.raw(owner))
            ids = {val for node in drawing.iter() for key, val in node.attrib.items()
                   if key.startswith('{' + RNS + '}')}
        for rel in list(relations):
            if rel.get('TargetMode') == 'External':
                continue
            target = _target(part, rel.get('Target', ''))
            if not target.startswith('xl/media/'):
                continue
            if ids is not None and rel.get('Id') not in ids and rel.get('Type', '').endswith('/image'):
                detached.add(target)
                relations.remove(rel)
                changed = True
            else:
                live.add(target)
        if changed:
            book.put(part, xml(relations))
    orphan = detached - live
    if orphan:
        book.removed.update(orphan)
        types = etree.fromstring(book.raw('[Content_Types].xml'))
        for node in list(types):
            if node.get('PartName', '').lstrip('/') in orphan:
                types.remove(node)
        book.put('[Content_Types].xml', xml(types))


def clean_attachment(book, page, slots):
    """사진넣기 매크로 버튼과 이번 증빙이 들어갈 칸의 예시 사진을 없앤다."""
    part = book.drawing_of(page.name)
    if not part:
        return
    root = etree.fromstring(book.raw(part))
    for anchor in list(root):
        label = ''.join(anchor.itertext()) if anchor.find(f'.//{{{A}}}t') is not None else ''
        if '사진넣기' in re.sub(r'\s+', '', label):
            root.remove(anchor)
            continue
        if anchor.find(f'.//{{{A}}}blip') is None:
            continue
        first = anchor.findtext(f'{{{XDR}}}from/{{{XDR}}}row')
        last = anchor.findtext(f'{{{XDR}}}to/{{{XDR}}}row', first)
        # 직인임이 명시된 별도 양식 그림은 유지하고 과거 숨김행의 첨부도 걷어낸다.
        names = ' '.join(v for attrib in anchor.xpath('.//*[local-name()="cNvPr"]')
                         for v in (attrib.get('name',''), attrib.get('descr',''), attrib.get('title','')))
        if re.search(r'직인|도장|로고|seal|stamp|logo', names, re.I):
            continue
        if first is None or int(last)+1 >= min(slots):
            root.remove(anchor)
    book.put(part, xml(root))


def _set_print_area(book, page, bottom):
    index = str(book.sheet_order.index(page.name))
    names = book.workbook.find(Q('definedNames'))
    if names is None and bottom:
        names = etree.Element(Q('definedNames'))
        before = next((n for n in book.workbook if etree.QName(n).localname in (
            'calcPr', 'oleSize', 'customWorkbookViews', 'pivotCaches', 'extLst')), None)
        if before is not None:
            before.addprevious(names)
        else:
            book.workbook.append(names)
    if names is None:
        return
    for entry in list(names):
        if entry.get('name') == '_xlnm.Print_Area' and entry.get('localSheetId') == index:
            names.remove(entry)
    if bottom:
        dn = etree.SubElement(names, Q('definedName'), name='_xlnm.Print_Area', localSheetId=index)
        dn.text = "'" + page.name.replace("'", "''") + "'!$A$1:$H$" + str(bottom)
    if not len(names):
        book.workbook.remove(names)
    book._wb_dirty = True


def _move_footer(book, page, first, delta):
    if not delta:
        return
    # 첨부칸의 아래쪽 합계·설명행을 참조하던 수식 및 이미지도 함께 당긴다.
    for sh in book.sheets.values():
        if sh is not page and page.name.encode() not in book.raw(sh.part):
            continue
        for formula in sh.tree.iter(Q('f')):
            old = formula.text
            new = shift_rows_in_formula(old, page.name, first, -delta, sh is page)
            if new != old:
                formula.text = new
                sh.dirty = True
    for entry in book.workbook.iter(Q('definedName')):
        if entry.get('name') != '_xlnm.Print_Area' and entry.text:
            entry.text = shift_rows_in_formula(entry.text, page.name, first, -delta, False)
    part = book.drawing_of(page.name)
    if part:
        tree = etree.fromstring(book.raw(part))
        for row in tree.iter(f'{{{XDR}}}row'):
            if int(row.text) >= first - 1:
                row.text = str(int(row.text) - delta)
        book.put(part, xml(tree))


def trim(book, page, slots, used, photo):
    """실제로 남긴 이미지 구간과 하단 설명행만 저장한다. 행 숨김으로 대체하지 않는다."""
    footer = slots[-1] + 1
    last = (slots[-1] + 2) if photo else (footer + 1)
    cut = slots[used] if used < len(slots) else last + 1
    delta = footer - cut if not photo and 0 < used < len(slots) else 0
    bottom = (slots[used - 1] + 2 if photo else last - delta) if used else 2

    def position(row):
        if row > last or not used and row > 2:
            return None
        if row < cut:
            return row
        if delta and row >= footer:
            return row - delta
        return None

    for row in list(page.sheet_data):
        r = int(row.get('r'))
        dest = position(r)
        if dest is None:
            page.sheet_data.remove(row)
        elif dest != r:
            row.set('r', str(dest))
            for cell in row.iter(Q('c')):
                cell.set('r', ref_of(dest, parse_ref(cell.get('r'))[1]))
    merges = page.tree.find(Q('mergeCells'))
    if merges is not None:
        for m in list(merges):
            refs = [parse_ref(v) for v in m.get('ref').split(':')]
            if any(position(r) is None for r, _ in refs):
                merges.remove(m)
            else:
                m.set('ref', ':'.join(ref_of(position(r), c) for r, c in refs))
        if len(merges):
            merges.set('count', str(len(merges)))
        else:
            page.tree.remove(merges)
    for tag in ('rowBreaks', 'colBreaks'):
        node = page.tree.find(Q(tag))
        if node is not None:
            page.tree.remove(node)
    dimension = page.tree.find(Q('dimension'))
    if dimension is not None:
        dimension.set('ref', 'A1:H' + str(bottom))
    for selection in page.tree.iter(Q('selection')):
        selection.set('activeCell', 'A2')
        selection.set('sqref', 'A2')
        selection.attrib.pop('activeCellId', None)
    for view in page.tree.iter(Q('sheetView')):
        view.attrib.pop('topLeftCell', None)
    page._cells = page._merged = None
    page.dirty = True
    book.touched.add(page.name)
    _move_footer(book, page, footer, delta)
    _set_print_area(book, page, bottom if used else None)
    book.set_state(page.name, 'visible' if used else 'hidden')
    if used:
        page.fit_one_page()


def _address_lines(value, width):
    """각 단어를 단위로 줄을 계산하고 긴 지번 목록은 글자 단위로 이어 쓴다."""
    lines = 0
    for paragraph in value.splitlines() or ['']:
        lines += 1
        current = 0
        for word in paragraph.split():
            widths = [1 if unicodedata.east_asian_width(ch) in ('W', 'F', 'A') else
                      .65 if ch.isdigit() else .85 for ch in word]
            if current and current + .5 + sum(widths) > width:
                lines += 1
                current = 0
            if current:
                current += .5
            for size in widths:
                if current and current + size > width:
                    lines += 1
                    current = 0
                current += size
    return lines


def photo_address(page, row, address):
    """병합된 위치 칸은 Excel 자동 높이가 작동하지 않아 인쇄 전 직접 맞춘다."""
    ref = page.anchor(f'B{row}')
    value = str(address or '').strip()
    # B4 → 공급계약서 P5, B7 → B4 등 원본 연결은 보존한다.
    # 축약식이 들어간 과거 양식은 전체 주소를 표시한다.
    formula = page.read(ref)[1]
    if not formula or re.search(r'\b(?:LEFT|MID|RIGHT|REPLACE)\s*\(', formula, re.I):
        page.set(ref, value or None)
    if not value:
        return
    # 4.0: 소재지는 줄바꿈하지 않고 ‘셀에 맞춤’으로 한 칸에 다 넣는다.
    cell = page.cells()[ref]
    cache = page.book.__dict__.setdefault('_photo_address_styles', {})
    key = cell.get('s'), 'fit40'
    if key not in cache:
        cache[key] = str(page.book.xf_variant(cell.get('s'), horizontal='center', vertical='center', indent='0',
                                              relativeIndent=None, textRotation='0', justifyLastLine=None,
                                              wrapText=None, shrinkToFit='1'))
    cell.set('s', cache[key])
    page.dirty = True
    page.book.touched.add(page.name)
    return
    _, left = parse_ref(ref)
    right = next((last for start, col, _, last in page.merged
                  if start == row and col == left), left)
    points = sum(page.col_emu(c) for c in range(left, right+1)) / 12700
    cell = page.cells()[ref]
    size = float(page.book.font_of(cell.get('s')).get('sz') or 11)
    # 상대 열 너비, 셀 테두리 및 한글 글꼴의 폭 차이를 감안한다.
    def required(pt):
        available = max(1, (points * .88 - 7) / pt)
        lines = _address_lines(value, available)
        return lines, math.ceil(pt * 1.55 * lines + 3)
    lines, height = required(size)
    if height > 409:
        # 한 행의 Excel 최대 높이를 넘을 때만 위치 칸의 글꼴을 조정한다.
        while height > 409 and size > 9:
            size = max(1, size - .5)
            lines, height = required(size)
        page.set_format(ref, font_size=size)
    if height > 409:
        raise ValueError(f'{page.name} {ref}의 소재지를 한 행에 모두 표시할 수 없습니다. 양식의 위치 칸을 넓혀 주세요.')
    attrs = dict(horizontal='center', vertical='center', indent='0',
                 relativeIndent=None, textRotation='0', justifyLastLine=None,
                 wrapText='1' if lines > 1 else '0', shrinkToFit=None if lines > 1 else '1')
    cache = page.book.__dict__.setdefault('_photo_address_styles', {})
    key = cell.get('s'), lines > 1
    if key not in cache:
        cache[key] = str(page.book.xf_variant(cell.get('s'), **attrs))
    cell.set('s', cache[key])
    if page.row_emu(row) < height * 12700:
        caption = page._row(row)
        caption.set('customHeight', '1')
        caption.set('ht', str(height))
    page.dirty = True
    page.book.touched.add(page.name)


def collate(book):
    """여러 장인 경우 세금계산서끼리, 사진대지끼리 원래 시트 바로 뒤에 둔다."""
    old = list(book.sheet_order)
    names = list(old)
    for title in ('4.세금계산서', '5.사진대지'):
        if title not in names:
            continue
        extra = [n for n in names if re.fullmatch(re.escape(title) + r' \(\d+\)', n)]
        for n in extra:
            names.remove(n)
        names[names.index(title)+1:names.index(title)+1] = sorted(extra, key=lambda n: int(n.split('(')[-1][:-1]))
    if old == names:
        return
    nodes = book.workbook.find(Q('sheets'))
    by_name = {node.get('name'): node for node in nodes}
    for n in names:
        nodes.append(by_name[n])
    for dn in book.workbook.iter(Q('definedName')):
        index = dn.get('localSheetId')
        if index is not None:
            dn.set('localSheetId', str(names.index(old[int(index)])))
    book.sheet_order = names
    book._wb_dirty = True


def weighing_print(book, count):
    """전표 추가 시 읽기 전용 뷰어도 전체 행을 읽게 하고, 긴 표는 세로로 이어 인쇄한다."""
    page = book['6.계측증명서']
    # 견본마다 맨 끝 전표행부터 열별로 일반·오른쪽 정렬이 섞여 있다.
    # 글꼴·테두리·수치 서식은 원래 셀을 그대로 사용하고, 정렬만 통일한다.
    variants = {}
    for ref, cell in page.cells().items():
        row, col = parse_ref(ref)
        if not (2 <= row <= count + 2 and col <= 15):
            continue
        source = cell.get('s', '0')
        key = (source, row == 2)
        if key not in variants:
            # 두 줄 이상인 제목은 보존하고 데이터 행만 한 줄에 맞춘다.
            fit = {} if row == 2 else dict(wrapText='0', shrinkToFit='1')
            variants[key] = str(book.xf_variant(
                source, horizontal='center', vertical='center', indent=None,
                relativeIndent=None, textRotation=None, justifyLastLine=None, **fit))
        cell.set('s', variants[key])
        page.dirty = True
    dim = page.tree.find(Q('dimension'))
    if dim is not None:
        refs = (dim.get('ref') or 'A1').split(':')
        start, end = refs[0], refs[-1]
        last, col = parse_ref(end)
        used = max((int(row.get('r')) for row in page.sheet_data.iter(Q('row'))), default=last)
        if used > last:
            dim.set('ref', start + ':' + ref_of(used, col))
            page.dirty = True
    if count <= 100:
        return
    setup = page.tree.find(Q('pageSetup'))
    if setup is not None:
        setup.set('fitToHeight', '0')
        page.dirty = True
    index = str(book.sheet_order.index(page.name))
    names = book.workbook.find(Q('definedNames'))
    if names is not None and not any(d.get('name') == '_xlnm.Print_Titles' and d.get('localSheetId') == index
                                     for d in names):
        dn = etree.SubElement(names, Q('definedName'), name='_xlnm.Print_Titles', localSheetId=index)
        dn.text = "'6.계측증명서'!$1:$2"
        book._wb_dirty = True
