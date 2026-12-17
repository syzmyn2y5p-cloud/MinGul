"""제출용 사본의 뒷장 표를 정돈하고 계산값이 긴 칸은 Excel 자동 맞춤을 켠다."""
from copy import deepcopy
from pathlib import Path
import math
import os
import re
import tempfile
import unicodedata
import zipfile

from lxml import etree as ET

from .formula import split_ref
from .summary_color import MAIN, BY, OLD_MARKS, INCLUDED, INCLUDED_TOTAL
from .xlsxbook import Book, Q


# 진한 채움은 흰 글자와 조합한다. 서류별 제목과 산입 항목, 단위, 합계의 위계를 구분한다.
HEADER, UNIT, TOTAL = '334862', 'D3DCE7', 'F1D5A4'
INPUT, ACCENT, LABEL = 'E2EEE8', 'DCD4EF', 'C1E1DC'
NAVY_UNIT, BLUE_UNIT = 'B5CDE5', 'C9E2F7'
WEIGH_TOTAL = '225880'
GRAND_PINK = 'F9D9E5'
# 수집신고 원계와 소반별 수량표에는 네이비·블루 머리글에 맞춘 합계와 보조 행 색을 쓴다.
QUANTITY_LABEL, QUANTITY_TOTAL, BY_TOTAL = 'DCEAF5', 'BFD8EE', 'C9DFF7'
DELEGATOR, DELEGATE = HEADER, MAIN
MAIN_VALUE = 'E5ECF4'
AREA_VALUE, CONTRACT_PINK = 'D5E9DB', 'F9D9E5'
# 이미 만들어진 사본도 위임장·자격증에서만 기존 배경을 바꾼다.
ATTACHMENT_COLORS = {
    '65412F': HEADER, '786155': MAIN, 'E9E6E2': QUANTITY_LABEL,
    BY: MAIN, BLUE_UNIT: NAVY_UNIT, LABEL: QUANTITY_LABEL, INPUT: MAIN_VALUE,
    BY_TOTAL: QUANTITY_TOTAL, 'E2F1ED': MAIN_VALUE, 'C6EFCE': MAIN_VALUE,
}
DARK = {DELEGATOR, DELEGATE, HEADER, MAIN, BY, '5B4D80', '8D4B39', WEIGH_TOTAL, 'A62C55', '43454B', '655950'}
# 3.2: 증명서는 진한 남색 머리글 + 옅은 청회색 구분칸 + 모래색 합계 세 가지로 통일한다.
# 수집신청서의 주·부산물 머리글과 산입 표시는 별도로 처리한다.
CERT_TONE = {MAIN: HEADER, BY: HEADER, '5B4D80': HEADER, '8D4B39': HEADER,
             ACCENT: UNIT, LABEL: UNIT, NAVY_UNIT: UNIT, BLUE_UNIT: UNIT, INPUT: UNIT,
             'EDD2DD': UNIT, 'F0C7BB': TOTAL}
DARK_INK, LIGHT_INK = '17283C', 'FFFFFF'
PALETTE = {
    '99CCFF': HEADER, 'CCFFFF': UNIT, 'CC99FF': ACCENT, 'FFCC99': TOTAL,
    'FF8080': 'F0C7BB', 'FF99CC': 'EDD2DD', '00FF00': LABEL, 'CCFFCC': INPUT,
    'FFCCFF': INPUT, 'F6C3FF': INPUT, 'C0C0C0': UNIT, 'B2B2B2': UNIT,
    'FFFF00': TOTAL, 'FFFF99': INPUT, 'FFFFCC': INPUT,
    # 이미 2.3에서 작성한 수집신청서도 재작성 시 같은 팔레트로 복원한다.
    'CFDFF0': HEADER, 'E9EFF6': UNIT, 'D8E9F7': TOTAL, 'DCE8F4': ACCENT,
    'DDE5F0': 'F0C7BB', 'EDF1F8': 'EDD2DD', 'D2E5F4': LABEL, 'E7F2FA': INPUT,
    'EAF4FF': INPUT, 'E6EDF6': LABEL, 'B9DAFA': TOTAL,
}
# Excel BIFF → XLSX 변환본에서 같은 기본색을 인덱스로 기록한 경우도 처리한다.
INDEXED = {'5': 'FFFF00', '13': 'FFFF00', '11': '00FF00', '15': '00FFFF',
           '22': 'C0C0C0', '24': '9999FF', '34': 'FFFF00', '40': '00CCFF',
           '41': 'CCFFFF', '42': 'CCFFCC', '43': 'FFFF99', '44': '99CCFF',
           '45': 'FF99CC', '46': 'CC99FF', '47': 'FFCC99'}
# 확인 표시·경고의 색 뜻은 남기되 밝은 바탕에서 읽기 쉬운 농도로 한다.
INKS = {'FF0000': '7E2230', '969696': '32475B', '0066CC': '143F67',
        '800080': '513769', '0000FF': '143F67', '922B38': '7E2230', '46586B': '32475B',
        '194A77': '143F67', '5C4276': '513769'}
SIDES = ('left', 'right', 'top', 'bottom')


def _xml(root):
    return ET.tostring(root, encoding='UTF-8', xml_declaration=True, standalone=True)


def _key(element):
    return (element.tag, tuple(sorted(element.attrib.items())), (element.text or '').strip(),
            tuple(_key(child) for child in element))


def _color(node, rgb):
    node.attrib.clear()
    node.set('rgb', 'FF' + rgb)


def _background(fill):
    ink = fill.find(f"{Q('patternFill')}[@patternType='solid']/{Q('fgColor')}")
    if ink is None:
        return None
    rgb = ink.get('rgb', '')[-6:].upper() or INDEXED.get(ink.get('indexed'))
    if rgb:
        return PALETTE.get(rgb)
    # 원본 주황·청록 계열 테마의 머리글, 단위행, 합계, 소재지 표시칸.
    theme, tint = ink.get('theme'), round(float(ink.get('tint', 0)), 2)
    return {('8', .60): HEADER, ('8', .80): TOTAL, ('0', -.15): UNIT,
            ('5', .80): LABEL}.get((theme, tint))


class _Styles:
    """공유 서식은 고치지 않는다. 변경한 색과 테두리, 자동 맞춤만 새 서식으로 등록한다."""

    def __init__(self, book, tone=None):
        self.book = book
        self.tone = tone or {}
        self.strings = None
        self.string_variants = {}
        self.strings_changed = False
        self.blank_variants = {}
        self.tree = book._styles()
        self.groups = {name: self.tree.find(Q(name)) for name in ('fonts', 'fills', 'borders', 'cellXfs')}
        self.indices = {name: {_key(v): str(i) for i, v in enumerate(group)}
                        for name, group in self.groups.items()}
        self.fill_variants, self.font_variants, self.border_variants, self.variants = {}, {}, {}, {}
        self.backgrounds = [_background(f) for f in self.groups['fills']]
        vertical = [any(side.get('style') for side in border if side.tag in (Q('left'), Q('right')))
                    for border in self.groups['borders']]
        self.upright = {str(i) for i, xf in enumerate(self.groups['cellXfs'])
                        if vertical[int(xf.get('borderId', 0))]}
        self.colors = []
        for fill in self.groups['fills']:
            node = fill.find(f"{Q('patternFill')}[@patternType='solid']/{Q('fgColor')}")
            self.colors.append(None if node is None else
                               node.get('rgb', '')[-6:].upper() or INDEXED.get(node.get('indexed')))

    def intern(self, group, node):
        key = _key(node)
        if key not in self.indices[group]:
            target = self.groups[group]
            self.indices[group][key] = str(len(target))
            target.append(node)
            target.set('count', str(len(target)))
        return self.indices[group][key]

    def rgb(self, cell):
        xf = self.groups['cellXfs'][int(cell.get('s', 0))]
        return self.colors[int(xf.get('fillId', 0))]

    def fill(self, color):
        if color not in self.fill_variants:
            if color in self.colors:
                index = str(self.colors.index(color))
            else:
                node = ET.Element(Q('fill'))
                pattern = ET.SubElement(node, Q('patternFill'), patternType='solid')
                ET.SubElement(pattern, Q('fgColor'), rgb='FF'+color)
                ET.SubElement(pattern, Q('bgColor'), indexed='64')
                index = self.intern('fills', node)
                self.colors.append(color)
                self.backgrounds.append(None)
            self.fill_variants[color] = index
        return self.fill_variants[color]

    def font(self, old, background, grand=False):
        key = old, background, grand
        if key not in self.font_variants:
            source = self.groups['fonts'][int(old)]
            node = source.find(Q('color'))
            ink = node.get('rgb', '')[-6:].upper() if node is not None else ''
            rgb = INKS.get(ink)
            if grand:
                rgb = '49243B'
            elif background in (INCLUDED, INCLUDED_TOTAL):
                rgb = '000000'
            elif background in DARK:
                rgb = 'FFFFFF'
            elif background and ink == 'FFFFFF':
                rgb = '17283C'
            result = old
            if rgb and rgb != ink:
                clone = deepcopy(source)
                color = clone.find(Q('color'))
                if color is None:
                    color = ET.SubElement(clone, Q('color'))
                _color(color, rgb)
                result = self.intern('fonts', clone)
            self.font_variants[key] = result
        return self.font_variants[key]

    def border(self, old, sides, grid, outer_style):
        key = old, sides, grid, outer_style
        if key not in self.border_variants:
            clone = deepcopy(self.groups['borders'][int(old)])
            for pos, (name, outer) in enumerate(zip(SIDES, sides)):
                side = clone.find(Q(name))
                # 단독 이미지·서명란의 여백에는 원본에 없던 내부선을 넣지 않는다.
                if not outer and not grid and (side is None or not side.get('style')):
                    continue
                if side is None:
                    side = ET.Element(Q(name))
                    before = {Q(s) for s in SIDES[:pos]} | {Q('start'), Q('end')}
                    clone.insert(sum(e.tag in before for e in clone), side)
                side.set('style', outer_style if outer else 'thin')
                color = side.find(Q('color'))
                if color is None:
                    color = ET.SubElement(side, Q('color'))
                _color(color, '263C53' if outer else '8393A4')
            self.border_variants[key] = self.intern('borders', clone)
        return self.border_variants[key]

    def apply(self, cell, sides=None, color=None, grid=False, fit=True, outer_style='medium', align=None, weigh=False, quantity=False, contract=False):
        orig = cell.get('s', '0')
        numeric = (fit and cell.get('t', 'n') in ('n', 'd')
                   and (bool(cell.findtext(Q('v'))) or cell.find(Q('f')) is not None))
        cache_key = (orig, numeric, sides, color, grid, outer_style, align, weigh, quantity, contract)
        if cache_key not in self.variants:
            xf = deepcopy(self.groups['cellXfs'][int(orig)])
            fill = int(xf.get('fillId', 0))
            current = self.colors[fill]
            background = color or self.backgrounds[fill]
            if background in self.tone:
                background = self.tone[background]
            elif not background and current in self.tone:
                background = self.tone[current]
            if contract and (background or current) == TOTAL:
                background = CONTRACT_PINK
            elif weigh and (background or current) == TOTAL:
                background = WEIGH_TOTAL
            elif quantity and (background or current) == TOTAL:
                # 보조표·면적·단위칸 및 과거 작성본에 남은 모래색도 함께 교체한다.
                background = QUANTITY_LABEL
            if not background and current in DARK:
                background = current
            changes = {'font': self.font(xf.get('fontId', '0'), background, weigh and color == GRAND_PINK)}
            if background and (background != current or color or self.backgrounds[fill]):
                changes['fill'] = self.fill(background)
            if sides is not None:
                changes['border'] = self.border(xf.get('borderId', '0'), sides, grid, outer_style)
            for attr, value in changes.items():
                if xf.get(attr+'Id', '0') != value:
                    xf.set(attr+'Id', value)
                    xf.set('apply'+attr.title(), '1')
            if numeric or align:
                a = xf.find(Q('alignment'))
                if a is None:
                    a = ET.Element(Q('alignment'))
                    xf.insert(0, a)
                if align:
                    a.set('horizontal', align)
                    a.set('vertical', 'center')
                    # 수량·면적만 오른쪽 한 칸 들여쓰기. 역할과 상호, 주소 등은 가운데.
                    a.set('indent', '1' if align == 'right' else '0')
                    a.attrib.pop('justifyLastLine', None)
                # Excel에서 줄바꿈과 축소 맞춤은 상호 배타적이다. 숫자·날짜와 계약서 표의 단일 항목에 적용.
                if a.get('wrapText') in ('1', 'true'):
                    a.set('wrapText', '0')
                if a.get('shrinkToFit') not in ('1', 'true'):
                    a.set('shrinkToFit', '1')
                xf.set('applyAlignment', '1')
            self.variants[cache_key] = self.intern('cellXfs', xf)
        new = self.variants[cache_key]
        if new != orig:
            cell.set('s', new)
        self.runs(cell)

    # ---- 3.2: 한 칸 안에서 글자 일부만 서식을 준 문자열(부분 서식)은 칸 글꼴보다 우선한다.
    # 머리글을 진한 색으로 바꿔도 그런 칸만 검정 글씨로 남았다. 바탕에 맞는 글자색으로 맞춘다.
    def background_of(self, cell):
        xf = self.groups['cellXfs'][int(cell.get('s', 0))]
        return self.colors[int(xf.get('fillId', 0))]

    def _shared(self):
        if self.strings is None:
            part = 'xl/sharedStrings.xml'
            self.strings = (ET.fromstring(self.book.raw(part), ET.XMLParser(huge_tree=True, resolve_entities=False))
                            if self.book.has_part(part) else False)
        return self.strings

    @staticmethod
    def _run_ink(run):
        props = run.find(Q('rPr'))
        node = props.find(Q('color')) if props is not None else None
        if node is None:
            return props, None, None
        rgb = node.get('rgb', '')[-6:].upper()
        if not rgb and node.get('theme') in ('0', '1'):
            rgb = 'FFFFFF' if node.get('theme') == '0' else '000000'
        return props, node, rgb

    def _recolor(self, holder, dark, write):
        """holder(<si> 또는 <is>)의 부분 서식 글자색이 바탕과 맞지 않으면 True. write면 고친다."""
        changed = False
        for run in holder.findall(Q('r')):
            props, node, rgb = self._run_ink(run)
            if props is None:
                continue
            if dark:
                wrong = rgb != LIGHT_INK
            else:
                wrong = rgb == LIGHT_INK
            if not wrong:
                continue
            changed = True
            if write:
                if node is None:
                    node = ET.SubElement(props, Q('color'))
                _color(node, LIGHT_INK if dark else DARK_INK)
        return changed

    def runs(self, cell):
        kind = cell.get('t')
        if kind not in ('s', 'inlineStr'):
            return
        dark = self.background_of(cell) in DARK
        if kind == 'inlineStr':
            holder = cell.find(Q('is'))
            if holder is not None:
                self._recolor(holder, dark, True)
            return
        strings = self._shared()
        text = cell.findtext(Q('v'))
        if strings is False or not text or not text.isdigit() or int(text) >= len(strings):
            return
        key = text, dark
        if key not in self.string_variants:
            source = strings[int(text)]
            if source.find(Q('r')) is None or not self._recolor(source, dark, False):
                self.string_variants[key] = text
            else:
                clone = deepcopy(source)
                self._recolor(clone, dark, True)
                strings.append(clone)
                self.string_variants[key] = str(len(strings) - 1)
                self.strings_changed = True
        if self.string_variants[key] != text:
            cell.find(Q('v')).text = self.string_variants[key]

    def save_strings(self):
        if not self.strings_changed:
            return
        total = len(self.strings)
        self.strings.set('uniqueCount', str(total))
        if self.strings.get('count', '').isdigit():
            self.strings.set('count', str(max(int(self.strings.get('count')), total)))
        self.book.put('xl/sharedStrings.xml', _xml(self.strings))

    def contract_label(self, cell, role=False):
        """역할명만 글자마다 한 칸 띄운다. 상호·대표명·주소·수식은 보존한다."""
        kind = cell.get('t')
        if cell.find(Q('f')) is not None or kind not in ('s', 'inlineStr'):
            return
        if kind == 's':
            strings = self._shared()
            idx = cell.findtext(Q('v'), '')
            if strings is False or not idx.isdigit() or int(idx) >= len(strings):
                return
            holder = strings[int(idx)]
        else:
            holder = cell.find(Q('is'))
        text = holder.findtext(Q('t'), '') if holder is not None else ''
        compact = re.sub(r'\s+', '', text)
        if compact not in {
            '구분', '수집자', '수집처', '공급자', '공급처', '유통자', '계약자', '계약처',
            '상호', '사업자번호', '사업자등록번호', '주소', '대표자', '대표이사', '성명', '직인'
        }:
            return
        label = ' '.join(compact) if role and compact in {'수집자', '수집처', '공급자', '공급처', '유통자', '계약자', '계약처'} else compact
        if label == text:
            return
        # 기존 sharedStrings는 첫 신청서와 공유할 수 있어 절대 직접 고치지 않는다.
        if kind == 's':
            cell.remove(cell.find(Q('v')))
            cell.set('t', 'inlineStr')
            holder = ET.SubElement(cell, Q('is'))
            ET.SubElement(holder, Q('t')).text = label
        else:
            holder.find(Q('t')).text = label

    def blank(self, cell):
        """테두리와 채움이 없는 같은 글꼴의 서식(표 사이를 띄우는 빈 줄에 쓴다)."""
        orig = cell.get('s', '0')
        if orig not in self.blank_variants:
            xf = deepcopy(self.groups['cellXfs'][int(orig)])
            border = ET.Element(Q('border'))
            for name in ('left', 'right', 'top', 'bottom', 'diagonal'):
                ET.SubElement(border, Q(name))
            xf.set('borderId', self.intern('borders', border))
            xf.set('applyBorder', '1')
            xf.set('fillId', '0')
            xf.set('applyFill', '1')
            self.blank_variants[orig] = self.intern('cellXfs', xf)
        cell.set('s', self.blank_variants[orig])


def _table_color(name, styles, cell, row, col, first, last, left, right):
    """행 수가 변하는 소반과 계측표도 현재 표시되는 표의 시작·끝을 따른다."""
    key = left, right
    offset = row-first
    if ('집계표' in name and key == (3, 15)) or key == (8, 20):
        # 집계표 C:O, 소반별 수량표의 하단 집계 H:T.
        group = right-col
        if offset == 0 or (offset == 1 and col == left):
            return BY if group < 2 else MAIN if group < 4 else HEADER
        if offset == 1:
            return BLUE_UNIT if group < 2 else NAVY_UNIT if group < 4 else UNIT
        if key == (3, 15) and group < 4 and styles.rgb(cell) in (INCLUDED, INCLUDED_TOTAL):
            # summary_color가 산입 및 수식 검산을 마친 표시만 보존한다.
            return styles.rgb(cell)
        if row == last:
            return BY_TOTAL if key == (8, 20) and group < 2 else QUANTITY_TOTAL
        if group < 4 and styles.rgb(cell) in OLD_MARKS | {MAIN, BY}:
            return BY if group < 2 else MAIN
        if group < 4:
            return 'E2F1ED' if group < 2 else MAIN_VALUE
    if key == (5, 23):
        if offset < 2:
            if col >= 22:
                return BY if offset == 0 else BLUE_UNIT
            if col >= 20:
                return MAIN if offset == 0 else NAVY_UNIT
            return HEADER if offset == 0 or col < 9 else UNIT
        if row == last:
            return BY_TOTAL if col >= 22 else QUANTITY_TOTAL
    if key == (5, 12):
        if offset == 0:
            return HEADER
        if offset == 1:
            return UNIT
        if col in (9, 10) and 4 <= offset <= 7:
            return MAIN if offset < 6 else BY
        if styles.tone is not CERT_TONE and col in (11, 12) and offset in (4, 5):
            # 수량요약표 전체주산물 ㎥·kg 두 행. 검증된 산입 표시는 finish에서 우선한다.
            return MAIN_VALUE
    if '공급계약' in name:
        if first <= 7:
            return MAIN if row == first else TOTAL if row == last else None
        if col <= 4:
            return (MAIN, BY, '5B4D80')[(offset // 4) % 3]
        if col == 5:
            return UNIT
    if '세금계산' in name or '사진' in name:
        if row > first and col in (1, 5):
            return BY if '사진' in name else '8D4B39'
    if '계근' in name or '계측' in name:
        if row == first:
            return HEADER if left == 1 else '5B4D80'
        if left == 2 and col <= 3:
            return ACCENT
    if '거래처' in name and row == first:
        return HEADER
    if '위임장' in name and row < first+24:
        if col <= 3:
            return DELEGATOR if row < first+12 else DELEGATE
        if col <= 9:
            return QUANTITY_LABEL
    if '자격증' in name:
        if offset < 4:
            return DELEGATOR
        if offset < 9 and col <= 5:
            return QUANTITY_LABEL
        if offset >= 9:
            return 'FFFFFF'
    if '원목생산' in name:
        if offset < 4:
            return HEADER
        if offset < 9 and col <= 5:
            return LABEL


def _tables(tree, name, styles):
    """숨김 행을 건너뛰고 원래 세로선이 있는 표를 찾는다. 서로 다른 표를 잇지 않는다."""
    hidden = {j for col in tree.iter(Q('col')) if col.get('hidden') in ('1', 'true')
              for j in range(int(col.get('min')), int(col.get('max'))+1)}
    merged = {}
    for node in tree.iter(Q('mergeCell')):
        a, sep, b = node.get('ref', '').partition(':')
        if sep:
            merged[split_ref(a)] = split_ref(b)
    groups = []
    contacts = '거래처' in name
    photos = '사진' in name or '세금계산' in name
    scale = '계근' in name or '계측' in name
    previous = {}
    for row in tree.iter(Q('row')):
        if row.get('hidden') in ('1', 'true'):
            continue
        r = int(row.get('r'))
        edges = []
        for cell in row.iter(Q('c')):
            if not contacts and cell.get('s', '0') not in styles.upright:
                continue
            c = split_ref(cell.get('r'))[1]
            # 계약서 우측의 양식 선택 메모와 계측표 서명·날짜 영역은 표 밖이다.
            if c in hidden or ('공급계약' in name and c > 13):
                continue
            if contacts and not 2 <= c <= 5:
                continue
            edges.append(c)
        if scale and edges and min(edges) == 2 and ((r, 10) in merged or max(edges) == 15):
            edges = [c for c in edges if c <= 9]
        active = {}
        if len(edges) > 1:
            spans = [(min(edges), max(edges))]
            # 소반 하단의 표준재적·조재율 보조표는 한 칸씩 띄워져 있다.
            if spans == [(8, 18)] and 13 not in edges and 12 in edges and 14 in edges:
                spans = [(8, 12), (14, 18)]
            for left, right in spans:
                key = left, right
                new_picture = photos and merged.get((r, left)) == (r, right)
                if key not in previous or new_picture:
                    group = []
                    groups.append((left, right, group))
                else:
                    group = previous[key]
                group.append(r)
                active[key] = group
        previous = active
    areas = {}
    for left, right, rows in groups:
        for row in rows:
            areas.setdefault(row, []).append((left, right, rows[0], rows[-1]))
    return areas, merged


def _ref(row, col):
    letters = ''
    while col:
        col, rem = divmod(col - 1, 26)
        letters = chr(65 + rem) + letters
    return f'{letters}{row}'


def _weigh_gap(tree, styles):
    """3.2: 계측표 바로 아래에 합계표가 붙어 바깥선이 계단처럼 보였다.
    숨겨 둔 빈 전표 줄 하나를 좁은 빈 줄로 보이게 해서 두 표를 띄운다. 값이 있는 줄은 쓰지 않는다."""
    rows = list(tree.iter(Q('row')))
    above = None
    for i, row in enumerate(rows):
        if row.get('hidden') in ('1', 'true'):
            continue
        cols = [split_ref(c.get('r'))[1] for c in row.iter(Q('c')) if c.get('s', '0') in styles.upright]
        if not cols:
            above = None
            continue
        if above == 1 and min(cols) == 2 and i:
            gap = rows[i-1]
            empty = all(c.find(Q('v')) is None and c.find(Q('f')) is None and c.find(Q('is')) is None
                        for c in gap.iter(Q('c')))
            if (gap.get('hidden') in ('1', 'true') and int(gap.get('r')) == int(row.get('r')) - 1 and empty):
                gap.attrib.pop('hidden', None)
                gap.set('ht', '9')
                gap.set('customHeight', '1')
                for cell in gap.iter(Q('c')):
                    styles.blank(cell)
                return int(gap.get('r'))
            return None
        above = min(cols)
    return None


def _complete(tree, areas):
    """표의 바깥 변에 놓이는 칸이 XML에 없으면 만든다(병합 꼬리 칸이 빠진 양식에서 바깥선이 끊기지 않게)."""
    tables = {}
    for row, spans in areas.items():
        for left, right, first, last in spans:
            tables.setdefault((left, right, first, last), []).append(row)
    nodes = {int(node.get('r')): node for node in tree.iter(Q('row'))}
    made = 0
    for (left, right, first, last), rows in tables.items():
        for row in rows:
            node = nodes.get(row)
            if node is None:
                continue
            wanted = range(left, right + 1) if row in (first, last) else (left, right)
            have = {split_ref(c.get('r'))[1]: c for c in node.iter(Q('c'))}
            for col in wanted:
                if col in have:
                    continue
                cell = ET.Element(Q('c'), r=_ref(row, col))
                if node.get('s') and node.get('customFormat') in ('1', 'true'):
                    cell.set('s', node.get('s'))
                after = [c for k, c in have.items() if k < col]
                if after:
                    max(after, key=lambda c: split_ref(c.get('r'))[1]).addnext(cell)
                else:
                    node.insert(0, cell)
                have[col] = cell
                made += 1
    return made


def _style_rows(tree, name, styles):
    scale = '계근' in name or '계측' in name
    weigh = scale and styles.tone is CERT_TONE
    if scale:
        _weigh_gap(tree, styles)
    areas, merged = _tables(tree, name, styles)
    # 오른쪽의 총 실중량 한 칸만 강조한다. 전표 개수와 양식에 따라 행 번호가 바뀐다.
    totals = set()
    if weigh:
        for cell in tree.iter(Q('c')):
            ref = cell.get('r','')
            if not re.fullmatch(r'I\d+', ref):
                continue
            row = int(ref[1:])
            formula = re.sub(r'[\s$=]', '', cell.findtext(Q('f')) or '').upper()
            if formula != f'SUM(J3:J{row-1})/1000':
                continue
            totals.add(ref)
            last, right = merged.get((row,9),(row,9))
            if right == 9:
                totals.update('I'+str(r) for r in range(row+1,last+1))
    # 기존 파일의 시트가 소반 번호만으로 명명된 경우도 표의 열 범위로 찾는다.
    quantity = styles.tone is not CERT_TONE and (
        '수량표' in name or '집계표' in name or
        any((left, right) in ((5, 23), (8, 20)) for spans in areas.values() for left, right, _, _ in spans))
    attachment = '사진대지' in name or '세금계산' in name
    blue_form = styles.tone is not CERT_TONE and name in ('위임장', '자격증')
    contract = '공급계약' in name
    image_rows = set()
    if attachment:
        # 3.3 · 그림칸은 실제 남아 있는 병합으로 복원. 양식에서 세로선이나 병합
        # 꼬리 셀 자체가 빠져 있어도 그림과 아래 두 설명행에 사각 테두리를 그린다.
        row_nodes = {int(n.get('r')): n for n in tree.iter(Q('row'))
                     if n.get('hidden') not in ('1', 'true')}
        boxes = sorted((r, col, right) for (r, col), (last, right) in merged.items()
                       if r >= 3 and last == r and col == 1 and r in row_nodes
                       and float(row_nodes[r].get('ht', 0)) > 150)
        image_rows = {r for r, _, _ in boxes}
        for first, left, right in boxes:
            last = first
            for candidate in (first+1, first+2):
                if candidate not in row_nodes or candidate in image_rows:
                    break
                last = candidate
            for r in range(first, last+1):
                areas[r] = [(left, right, first, last)]
    _complete(tree, areas)
    if contract:
        # 실제 수집자·유통자·공급자 병합칸의 시작/끝을 따라 표 전폭을 나눈다.
        groups = [(r, end) for (r, col), (end, _) in merged.items()
                  if col == 2 and r > 7 and end > r]
        starts = {r for r, _ in groups}
        ends = {end for _, end in groups}
    for node in tree.iter(Q('row')):
        row = int(node.get('r'))
        spans = areas.get(row, ())
        for cell in node.iter(Q('c')):
            col = split_ref(cell.get('r'))[1] if spans else None
            grand = cell.get('r') in totals
            fallback = GRAND_PINK if grand else None
            if blue_form:
                xf = styles.groups['cellXfs'][int(cell.get('s', 0))]
                fill = int(xf.get('fillId', 0))
                fallback = ATTACHMENT_COLORS.get(styles.backgrounds[fill] or styles.colors[fill])
            for left, right, first, last in spans:
                if not left <= col <= right:
                    continue
                # 병합셀의 시작 셀 및 실제 병합 범위 맨 끝 셀을 함께 마감한다.
                end_row, end_col = merged.get((row, col), (row, col))
                sides = (col == left, end_col == right, row == first or row-1 in image_rows,
                         end_row == last or row in image_rows)
                if contract and first > 7:
                    sides = (sides[0], sides[1], sides[2] or row in starts, sides[3] or end_row in ends)
                color = _table_color(name, styles, cell, row, col, first, last, left, right)
                align = None
                if contract and any(cell.find(Q(tag)) is not None for tag in ('f','v','is')):
                    # 값 열의 실제 상호나 이름은 레이블과 같은 단어여도 그대로 둔다.
                    if (first <= 7 and row == first) or (first > 7 and col in (2, 5)):
                        styles.contract_label(cell, role=(first <= 7 and row == first) or col == 2)
                    align = 'right' if first <= 7 and row > first and col in (6, 7) else 'center'
                styles.apply(cell, sides, GRAND_PINK if grand else color or fallback, grid='거래처' in name,
                             outer_style='thick' if attachment or contract else 'medium', align=align,
                             weigh=weigh, quantity=quantity, contract=contract)
                break
            else:
                styles.apply(cell, color=fallback, weigh=weigh, quantity=quantity, contract=contract)


def _quantity_fields(sheet, tree, styles):
    """소반별 수량표의 측정행이 늘어도 표제와 실제 병합 범위로 면적·소재지 칸을 찾는다."""
    if not ('수량표' in sheet.name or (
            sheet.read('E2')[0] == '수종' and sheet.read('H2')[0] == '본수')):
        return
    cells = {c.get('r'): c for c in tree.iter(Q('c'))}
    merged = {(r, c): (end, right) for r, c, end, right in sheet.merged}

    def fill(row, col, color):
        last, right = merged.get((row, col), (row, col))
        for r in range(row, last+1):
            for c in range(col, right+1):
                cell = cells.get(_ref(r, c))
                if cell is not None:
                    styles.apply(cell, color=color, fit=False)

    for r, c in merged:
        if c not in (5, 9):
            continue
        label = re.sub(r'\s+', '', str(sheet.read(_ref(r, c))[0] or ''))
        if c == 5 and label in ('전체면적', '표준지면적'):
            right = merged[r, c][1]
            if right == 6 and (r, 7) in merged:
                fill(r, c, QUANTITY_LABEL)
                fill(r, 7, AREA_VALUE)
        elif c == 9 and label == '임산물소재지':
            last, right = merged[r, c]
            if right == 12 and merged.get((last+1, c)) == (last+1, right):
                fill(r, c, QUANTITY_LABEL)
                fill(last+1, c, 'FFFFFF')
        elif c == 9 and merged[r, c] == (r+1, 12):
            # 초기 양식은 소재지 머리글 없이 신청서의 주소를 두 행에 걸쳐 표시한다.
            formula = re.sub(r"[=\s'$]", '', sheet.read(_ref(r, c))[1] or '')
            if formula == '허가신청서!D18':
                fill(r, c, 'FFFFFF')


def _guide_font(styles, cell, size):
    """셀과 부분 글꼴을 함께 키운다. 다른 칸이 공유하는 서식·문자열은 그대로 둔다."""
    xf = deepcopy(styles.groups['cellXfs'][int(cell.get('s', 0))])
    font = deepcopy(styles.groups['fonts'][int(xf.get('fontId', 0))])
    node = font.find(Q('sz'))
    if node is None:
        node = ET.SubElement(font, Q('sz'))
    node.set('val', f'{size:g}')
    xf.set('fontId', styles.intern('fonts', font))
    xf.set('applyFont', '1')
    align = xf.find(Q('alignment'))
    if align is None:
        align = ET.Element(Q('alignment'))
        xf.insert(0, align)
    align.set('wrapText', '1')
    align.attrib.pop('shrinkToFit', None)
    xf.set('applyAlignment', '1')
    cell.set('s', styles.intern('cellXfs', xf))
    holder = cell.find(Q('is'))
    if cell.get('t') == 's':
        strings = styles._shared()
        holder = deepcopy(strings[int(cell.findtext(Q('v')))])
    if holder is None:
        return
    runs = [n for n in holder.iter(Q('sz')) if float(n.get('val', 0)) < size]
    for n in runs:
        n.set('val', f'{size:g}')
    if runs and cell.get('t') == 's':
        cell.find(Q('v')).text = str(len(strings))
        strings.append(holder)
        styles.strings_changed = True


def _survey_guide(sheet, tree, styles):
    """표준 조사서의 작성방법은 소반·수종 추가 후 실제 표제와 병합 범위로 찾는다."""
    wide = {r for r, c, bottom, right in sheet.merged if c == 1 and bottom == r and right == 22}
    title = next((r for r in wide if r+1 in wide and
                  re.sub(r'\s+', '', str(sheet.read(f'A{r}')[0])) == '작성방법'), None)
    if not title:
        return False
    text, formula = sheet.read(f'A{title+1}')
    if formula or not isinstance(text, str) or not text.strip():
        return False
    cells = [tree.find(f".//{Q('c')}[@r='A{r}']") for r in (title, title+1)]
    if any(c is None or c.find(Q('f')) is not None for c in cells):
        return False
    # 원래 줄바꿈과 문구는 유지한다. 한글 전각, 숫자·공백 폭을 구분해 최대 9pt로 확대하고
    # 자동 줄바꿈에 대비해 한 줄을 더 확보한다. 기존에 더 큰 글씨는 축소하지 않는다.
    width = sum(sheet.col_emu(c) for c in range(1, 23)) / 12700 - 6
    lines = [sum(1 if unicodedata.east_asian_width(ch) in 'WF' else
                 .35 if ch.isspace() else .6 for ch in line) for line in text.splitlines()]
    if width <= 0 or not lines:
        return False
    old = [float(sheet.book.font_of(c.get('s')).get('sz', 0)) for c in cells]
    size = max(old[1], min(9, int(width*2/max(lines))/2))
    if size <= 0:
        return False
    count = sum(max(1, math.ceil(units*size/width)) for units in lines)
    height = math.ceil((count+1)*size*1.5+4)
    if height > 409:
        return False
    for cell, pt, ht in zip(cells, (max(12, old[0]), size), (22, height)):
        _guide_font(styles, cell, pt)
        row = cell.getparent()
        if float(row.get('ht', 0)) < ht:
            row.set('ht', str(ht))
            row.set('customHeight', '1')
    return True


def _tab(tree, name):
    colors = [('공급계약', MAIN), ('세금계산', 'A5583F'), ('사진', BY),
              ('계측', WEIGH_TOTAL), ('계근', WEIGH_TOTAL), ('집계표', HEADER),
              ('수량표', BY), ('위임장', DELEGATOR), ('자격증', DELEGATOR)]
    rgb = next((color for word, color in colors if word in name), '556679')
    props = tree.find(Q('sheetPr'))
    if props is None:
        props = ET.Element(Q('sheetPr'))
        tree.insert(0, props)
    tab = props.find(Q('tabColor'))
    if tab is None:
        tab = ET.Element(Q('tabColor'))
        props.insert(0, tab)
    _color(tab, rgb)


def polish(path, kind):
    """앞장·숨김 시트·공유수식·그림·인쇄 설정은 원래 부품을 그대로 저장한다."""
    if kind not in ('cert', 'collect'):
        raise ValueError('증명서 또는 수집신청서 유형을 선택하세요.')
    dest = Path(path)
    book = Book(dest)
    with book.zip:
        visible = [s for s in book.sheets.values() if s.state == 'visible']
        styles = _Styles(book, CERT_TONE if kind == 'cert' else {
            '0B6B60': BY, 'A4D9CD': BLUE_UNIT, 'ACDED7': BY_TOTAL, 'E2F1ED': 'F0F6FD',
            LABEL: QUANTITY_LABEL, INPUT: MAIN_VALUE, 'C6EFCE': MAIN_VALUE,
            '0D6E75': MAIN, '00FF00': QUANTITY_LABEL, 'CCFFCC': MAIN_VALUE,
        })
        if kind == 'collect':
            from . import collect_rows333
            groups = collect_rows333.included_species(book, styles)
        for sheet in visible[1:]:
            name = re.sub(r'\s+', '', sheet.name)
            if re.search(r'신청서|수집신고서|원목생산업$|제재업$', name):
                continue
            if '예정수량조사서' in name:
                if kind == 'collect':
                    tree = ET.fromstring(book.raw(sheet.part), ET.XMLParser(huge_tree=True, resolve_entities=False))
                    changed = collect_rows333.compact(sheet, tree, styles)
                    if _survey_guide(sheet, tree, styles) or changed:
                        book.put(sheet.part, _xml(tree))
                continue
            if kind == 'collect' and sheet == visible[1]:
                continue
            # Book의 조회용 트리에서는 공유 수식을 풀기 때문에 원본 XML을 직접 읽는다.
            tree = ET.fromstring(book.raw(sheet.part), ET.XMLParser(huge_tree=True, resolve_entities=False))
            if kind == 'collect':
                collect_rows333.compact(sheet, tree, styles)
            _style_rows(tree, name, styles)
            if kind == 'collect':
                collect_rows333.finish(sheet, tree, styles, groups, DELEGATOR, DELEGATE)
                _quantity_fields(sheet, tree, styles)
            _tab(tree, name)
            book.put(sheet.part, _xml(tree))
        if not book.replaced:
            return path
        styles.save_strings()
        book.put('xl/styles.xml', _xml(styles.tree))
        with tempfile.NamedTemporaryFile(dir=dest.parent, suffix='.xlsx', delete=False) as file:
            tmp = Path(file.name)
        try:
            with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED, compresslevel=2) as out:
                for part in book.order:
                    out.writestr(part, book.raw(part))
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)
    return path
