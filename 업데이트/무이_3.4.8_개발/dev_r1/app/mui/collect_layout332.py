"""수집신고 표준 양식의 연락처·일반현황·자격증 사진·수량표 인쇄 배치."""
from copy import deepcopy
from io import BytesIO
import re

from lxml import etree as ET
from PIL import Image

from .xlsxbook import A, Q, XDR

CONTACT_EMAIL = 'adolph13@daehanen.com'
MM = 36000              # OOXML EMU
PHOTO_PAD = int(2.5 * MM)
_EMAIL = re.compile(r'[\(\[（]?\s*[\w.+-]+@[\w.-]+\.\w+\s*[\)\]）]?', re.I)


def phone_only(value):
    """이전 연락처 원장의 '전화번호 (이메일)'도 전화번호만 사용한다."""
    if isinstance(value, str):
        return _EMAIL.sub('', value).strip(' \r\n\t,;/·|')
    return value


def _xml(node):
    return ET.tostring(node, xml_declaration=True, encoding='UTF-8', standalone=True)


def clear_examples(book):
    """12번 폴더에 작성 예시가 있는 경우 새 신청서 사본의 입력칸만 비운다."""
    def reset(sheet, refs):
        for ref in refs:
            cell = sheet.cells().get(ref)
            if cell is not None and cell.find(Q('f')) is None and sheet.read(ref)[0] is not None:
                sheet.clear(ref, exact=True)

    form = book['허가신청서']
    reset(form, 'D8 J8 D9 D11 D13 J13 D16 D17 D18 D23 J23 D30 D31 D33 A37'.split())
    for ref in ('D19', 'D20', 'D21', 'D22'):
        text, expr = form.read(ref)
        if not expr and isinstance(text, str):
            plain = re.sub(r'\[\s*[√✓✔∨vV]\s*\]', '[  ]', text)
            if plain != text:
                form.set(ref, plain)
    survey = book['미이용예정수량조사서']
    reset(survey, 'B6 F6 L6 R6 U6 B12 F12 H12 J12 M12 Q12 A32 J33 R33 J34'.split())
    reset(survey, (f'{c}{r}' for r in (17, 18, 19) for c in 'CEHKNRTUV'))
    reset(book['위임장 '], 'J7 J10 J13 J16 J19 J22 J25 J28 J31 L38 P38 R38'.split())
    reset(book['자격증'], 'F5 F6 F7 F8 F9'.split())
    reset(book['집계표'], ['A37'])
    for name in book.sheet_order:
        if not re.fullmatch(r'수량표(?: \([2-7]\))?', name):
            continue
        sheet = book[name]
        reset(sheet, 'G58 G59 A65 I65'.split())
        reset(sheet, (f'H{r}' for r in range(70,76)))
        reset(sheet, (f'{c}{r}' for r in range(4,54) for c in 'EFGH'))


def guard_reserve(sheet):
    """비어 있는 예비 수량표에서만 0 나눗셈·빈 수종 조회를 보류하고 원래 산식은 유지한다."""
    for ref in list(sheet.formula_refs()):
        match = re.fullmatch(r'[A-W](\d+)', ref)
        if not match:
            continue
        row = int(match.group(1))
        if 4 <= row <= 53:
            condition = f'$E{row}<>""'
        elif 54 <= row <= 76:
            condition = 'AND($G$58>0,$G$59>0)'
        else:
            continue
        expr = sheet.read(ref)[1]
        if expr and not expr.startswith(f'IF({condition},'):
            sheet.set(ref, None, formula=f'IF({condition},{expr},"")', exact=True)


def set_phone_email(sheet, ref, value):
    """신청인 전화번호 병합칸 안의 두 줄만 부분 서식을 쓴다. 주소 칸은 분리하지 않는다."""
    number = ' '.join(str(phone_only(value) or '').split())
    ref = sheet.anchor(ref)
    runs = ([(number + '\n', 'FF000000')] if number else []) + [(CONTACT_EMAIL, 'FFFF0000')]
    ref = sheet.set_rich(ref, runs, wrap=True)
    sheet.set_align(ref, horizontal='center', vertical='center', indent='0', wrapText='1',
                    shrinkToFit=None, justifyLastLine=None)
    # 소형 양식에서 두 번째 줄이 다시 꺾이지 않도록 원본 글꼴을 유지한 채 이메일만 맞춘다.
    from .xlsxbook import parse_ref
    row, col = parse_ref(ref)
    bottom, right = next(((b, r) for t, l, b, r in sheet.merged if (t, l) == (row, col)), (row, col))
    width = sum(sheet.col_emu(i) for i in range(col, right+1)) / 12700
    height = sum(sheet.row_emu(i) for i in range(row, bottom+1)) / 12700
    for i, node in enumerate(sheet.cells()[ref].iter(Q('sz'))):
        size = float(node.get('val', '10'))
        maximum = min((width-6) / (12.3 if i == len(runs)-1 else 8.5), (height-2) / (1.38*len(runs)))
        if 0 < maximum < size:
            node.set('val', f'{max(8, int(maximum*2)/2):g}')
    return ref


def _contact(book, front):
    if (8, 10, 8, 12) not in front.merged:
        return False
    value, formula = front.read('J8')
    if formula:
        return False
    # 3.3.2에서 나뉜 사본도 복원한다. 별도 기재 사항이 있는 비표준 칸은 건드리지 않는다.
    if (9, 4, 9, 9) in front.merged and (9, 10, 9, 12) in front.merged:
        old, expr = front.read('J9')
        if not expr and not phone_only(old):
            front.clear('J9', exact=True)
            front.remove_merge('J9:L9')
            front.resize_merge('D9:I9', 'D9:L9')
            front.copy_style('H9', 'J9')
    if (9, 4, 9, 12) in front.merged:
        front.set_align('D9', horizontal='center', vertical='center', indent='0',
                        wrapText='1', shrinkToFit=None)
    set_phone_email(front, 'J8', value)
    return True


def _photo_axis(first, last, size, offset, span):
    """사진의 실제 시작·끝 좌표를 0부터 시작하는 OOXML 셀 번호와 오프셋으로 변환한다."""
    lengths = [size(i) for i in range(first, last+1)]
    def marker(offset):
        for i, length in enumerate(lengths, first-1):
            if offset < length:
                return i, offset
            offset -= length
    return marker(offset), marker(offset+span)


def _card_page(book):
    # 표준 위임장의 A1:AD48 본문 높이를 따른다. 다른 판형은 A4 본문 범위를 넘기지 않는다.
    page = next((s for s in book.sheets.values() if s.name.strip() == '위임장'), None)
    if page is not None and (1, 1, 5, 30) in page.merged:
        height = sum(page.row_emu(i) for i in range(1, 49))
        if 275 * MM <= height <= 288 * MM:
            return height
    return 286 * MM


def _fit_card(book, archive):
    # 확인된 3종 양식에서 위임장 옆 자격증 시트의 사진 영역은 A10:L33이다.
    # 직인이나 다른 도형을 옮기지 않도록 병합 범위와 대형 사진 하나가 모두 확인될 때만 변경한다.
    if not book.has_sheet('자격증'):
        return
    sheet = book['자격증']
    if ((10, 1, 33, 12) not in sheet.merged or any(sheet.read('A10')) or
            any(not sheet.row_emu(i) for i in range(10, 34))):
        return
    part = book.drawing_of(sheet.name)
    if not part:
        return
    root = ET.fromstring(book.raw(part))
    xdr = '{'+XDR+'}'
    photos = []
    for anchor in root.findall(xdr+'twoCellAnchor'):
        if anchor.find(xdr+'pic') is None:
            continue
        start, end = anchor.find(xdr+'from'), anchor.find(xdr+'to')
        if (start is not None and end is not None and
                9 <= int(start.findtext(xdr+'row')) < 33 and
                int(end.findtext(xdr+'row')) - int(start.findtext(xdr+'row')) >= 6 and
                int(end.findtext(xdr+'col')) - int(start.findtext(xdr+'col')) >= 3):
            photos.append((anchor, start, end))
    if len(photos) != 1:
        return
    anchor, start, end = photos[0]
    pictures = [p for p in book.pictures(sheet.name) if p.get('media') and
                p.get('row') and 10 <= p['row'] <= 33 and p['col'] <= 12]
    if len(pictures) != 1 or not book.has_part(pictures[0]['media']):
        return
    try:
        with Image.open(BytesIO(book.raw(pictures[0]['media']))) as image:
            w, h = image.size
    except (OSError, ValueError):
        return
    if min(w, h) <= 1 or anchor.find(".//{%s}alphaModFix[@amt='0']" % A) is not None:
        return  # 투명 자리표시자
    # A10:L33만 늘리고 제목·인적사항과 서명은 그대로 둔다. 가로형은 아래쪽으로 내려,
    # 세로형은 높이에 맞춰 좌우 중앙에 놓는다. 어떤 방향이든 이미지 비율은 유지한다.
    head = sum(sheet.row_emu(i) for i in range(1, 10))
    width = sum(sheet.col_emu(i) for i in range(1, 13))
    height = round((_card_page(book) - head) / (24 * 12700), 2)
    if not 8 <= height <= 32 or width <= 2 * PHOTO_PAD:
        return
    for i in range(10, 34):
        sheet.set_row_height(i, height)
    if archive:
        raw = ET.fromstring(book.raw(sheet.part))
        for row in raw.iter(Q('row')):
            if 10 <= int(row.get('r', 0)) <= 33:
                row.set('ht', f'{height:.2f}')
                row.set('customHeight', '1')
        book.put(sheet.part, _xml(raw))
    tall = sum(sheet.row_emu(i) for i in range(10, 34))
    scale = min((width-2*PHOTO_PAD) / w, (tall-8*MM-PHOTO_PAD) / h)
    cx, cy = round(w*scale), round(h*scale)
    x = (width-cx)//2
    y = max(8*MM, (tall-cy)//2)
    xs = _photo_axis(1, 12, sheet.col_emu, x, cx)
    ys = _photo_axis(10, 33, sheet.row_emu, y, cy)
    for i, node in enumerate((start, end)):
        for key, value in zip(('col', 'colOff', 'row', 'rowOff'), xs[i]+ys[i]):
            node.find(xdr+key).text = str(value)
    tr = anchor.find('.//{%s}xfrm' % A)
    if tr is not None:
        off, ext = tr.find('{%s}off' % A), tr.find('{%s}ext' % A)
        if off is not None:
            off.set('x', str(x))
            off.set('y', str(head+y))
        if ext is not None:
            ext.set('cx', str(cx))
            ext.set('cy', str(cy))
    book.put(part, _xml(root))


def print_end(sheet, fallback=None):
    # 측정행/소반 수가 바뀌어도 요약표까지만 인쇄한다. 아래 산출 수식은 그대로 둔다.
    for ref in sheet.cells():
        if re.fullmatch(r'E[0-9]+', ref):
            row = int(ref[1:])
            if '수량요약표' in re.sub(r'\s+', '', str(sheet.read(ref)[0])):
                return row + 9
    return fallback


def apply_layout(book, archive=False):
    """신규 작성 및 접수일을 새로 지정한 표준양식 사본만 대상으로 한다."""
    if not all(book.has_sheet(n) for n in ('허가신청서', '미이용예정수량조사서')):
        return False
    front, survey = book['허가신청서'], book['미이용예정수량조사서']
    contact = _contact(book, front)
    end = next((bottom for top, left, bottom, right in survey.merged
                if top == 9 and left == 1 and right == 1 and 12 <= bottom < 500), 11)
    area = re.sub(r'\s+', '', str(survey.read('H9')[0])).lower()
    area_cells = [f'H{row}' for row in range(12, end+1)] if '면적(ha)' in area else []
    for ref in area_cells:
        survey.set_format(ref, num_fmt='#,##0.00')
    _fit_card(book, archive)
    if archive:
        # 과거 파일의 공유 수식과 외부 연결은 재생성하지 않고 바뀐 칸·인쇄 범위만 반영한다.
        if contact:
            raw = ET.fromstring(book.raw(front.part))
            raw.replace(raw.find(Q('mergeCells')), deepcopy(front.tree.find(Q('mergeCells'))))
            for ref in ('J8', 'D9', 'J9'):
                old = raw.find(".//"+Q('c')+"[@r='"+ref+"']")
                new = front.cells().get(ref)
                if new is None:
                    continue
                if old is not None:
                    if ref == 'J8' or (ref == 'J9' and (9, 4, 9, 12) in front.merged):
                        old.getparent().replace(old, deepcopy(new))
                    elif new.get('s'):
                        old.set('s', new.get('s'))
                elif ref == 'J8':
                    row = raw.find(".//"+Q('row')+"[@r='8']")
                    after = next((c for c in row if c.get('r') in ('K8','L8')), None)
                    if after is not None:
                        after.addprevious(deepcopy(new))
                    else:
                        row.append(deepcopy(new))
            book.put(front.part, _xml(raw))
        if area_cells:
            raw = ET.fromstring(book.raw(survey.part))
            for c in raw.iter(Q('c')):
                if c.get('r') in area_cells:
                    c.set('s', survey.cells()[c.get('r')].get('s'))
            book.put(survey.part, _xml(raw))
        for node in book.workbook.iter(Q('definedName')):
            if node.get('name') != '_xlnm.Print_Area' or not node.get('localSheetId', '').isdigit():
                continue
            idx = int(node.get('localSheetId'))
            if idx >= len(book.sheet_order):
                continue
            name = book.sheet_order[idx]
            if book[name].state != 'visible':
                continue
            last = print_end(book[name])
            if last and re.fullmatch(r"[^!]+!\$A\$1:\$W\$\d+", node.text or ''):
                node.text = (node.text or '').rsplit('$',1)[0]+'$'+str(last)
                book.put('xl/workbook.xml', _xml(book.workbook))
    return contact


def _page_height(sheet):
    # 표준 기타첨부의 원본 페이지 경계가 있는 경우 그대로 따른다.
    brk = sheet.tree.find(Q('rowBreaks') + '/' + Q('brk'))
    if brk is not None and 20 <= int(brk.get('id', 0)) <= 100:
        return int(brk.get('id'))
    return 52


def add_permit_page(book, data, size, index):
    """원본 그림칸보다 쪽수가 많으면 같은 시트에 PDF 한 쪽씩 더 넣는다."""
    page = book['기타첨부']
    height = _page_height(page)
    top = index * height
    width = sum(page.col_emu(c) for c in range(1, 10))
    tall = sum(page.row_emu(r) for r in range(top+2, top+height+1))
    scale = min(width / size[0], tall / size[1])
    book.add_picture(page.name, data, 'jpeg', 0, top+1, int(size[0]*scale), int(size[1]*scale),
                     name=f'허가 공문 {index+1}쪽')


def fit_permit_pages(book, count):
    """사진이 실제로 들어간 쪽까지만 인쇄한다. 기타첨부의 원래 표시 여부는 그대로 둔다."""
    sh = book['기타첨부']
    height = _page_height(sh)
    breaks = sh.tree.find(Q('rowBreaks'))
    if breaks is not None:
        if count == 1:
            sh.tree.remove(breaks)
        else:
            for node in list(breaks):
                breaks.remove(node)
            breaks.set('count', str(count-1))
            breaks.set('manualBreakCount', str(count-1))
            for i in range(1, count):
                ET.SubElement(breaks, Q('brk'), id=str(i*height), max='16383', man='1')
        sh.dirty = True
    for node in book.workbook.iter(Q('definedName')):
        if node.get('name') == '_xlnm.Print_Area' and node.get('localSheetId') == str(book.sheet_order.index(sh.name)):
            if re.fullmatch(r"[^!]+!\$A\$1:\$I\$\d+", node.text or ''):
                node.text = node.text.rsplit('$', 1)[0] + '$' + str(count * height)
                book._wb_dirty = True



