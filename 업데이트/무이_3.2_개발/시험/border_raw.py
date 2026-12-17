"""통합문서 XML을 그대로 읽어 테두리 지도를 찍는다(값은 읽지 않는다).
openpyxl은 병합 꼬리 칸에 시작 칸의 테두리를 채워 보여 주므로 쓰지 않는다.
사용: border_raw.py <xlsx> <sheet index 1..|all> [--rows N] [--cols N] [--frames]
칸마다 왼·오·위·아래: m=medium, K=thick, t=thin, h=hair, d=double, .=없음, 칸이 XML에 없으면 '----', 병합 꼬리는 소문자 뒤에 ' 표시 없음.
--frames: 인쇄 영역 안에서 '세로선이 있는 줄'이 이어진 덩어리(표)를 찾아 바깥 변이 끊긴 칸 수를 센다.
"""
import re
import sys
import zipfile

from lxml import etree as ET

NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
RNS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'


def Q(tag):
    return '{%s}%s' % (NS, tag)


def col_num(letters):
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


def col_name(n):
    s = ''
    while n:
        n, rem = divmod(n - 1, 26)
        s = chr(65 + rem) + s
    return s


def split(ref):
    m = re.match(r'\$?([A-Z]+)\$?(\d+)', ref)
    return int(m.group(2)), col_num(m.group(1))


CH = {'medium': 'm', 'thick': 'K', 'thin': 't', 'hair': 'h', 'double': 'd', 'dotted': 'o', 'dashed': 'a',
      'mediumDashed': 'M', 'dashDot': 'a', 'mediumDashDot': 'M', 'slantDashDot': 'M', 'dashDotDot': 'a'}


class Book:
    def __init__(self, path):
        self.z = zipfile.ZipFile(path)
        wb = ET.fromstring(self.z.read('xl/workbook.xml'))
        rels = ET.fromstring(self.z.read('xl/_rels/workbook.xml.rels'))
        target = {r.get('Id'): r.get('Target') for r in rels}
        self.sheets = []
        for s in wb.find(Q('sheets')):
            part = target[s.get('{%s}id' % RNS)]
            part = part.lstrip('/') if part.startswith('/') else 'xl/' + part
            self.sheets.append((s.get('name'), s.get('state', 'visible'), part))
        self.areas = {}
        names = wb.find(Q('definedNames'))
        if names is not None:
            for d in names:
                if d.get('name') == '_xlnm.Print_Area' and d.get('localSheetId') is not None:
                    self.areas[int(d.get('localSheetId'))] = d.text or ''
        st = ET.fromstring(self.z.read('xl/styles.xml'))
        borders = []
        for b in st.find(Q('borders')):
            sides = {}
            for name in ('left', 'right', 'top', 'bottom'):
                node = b.find(Q(name))
                if node is None:
                    # LibreOffice는 start/end를 쓰지 않는다. 없으면 없음.
                    sides[name] = '.'
                else:
                    sides[name] = CH.get(node.get('style') or '', '.' if not node.get('style') else '?')
            borders.append(sides['left'] + sides['right'] + sides['top'] + sides['bottom'])
        self.xf = [borders[int(x.get('borderId', 0))] for x in st.find(Q('cellXfs'))]

    def sheet(self, index):
        name, state, part = self.sheets[index]
        tree = ET.fromstring(self.z.read(part), ET.XMLParser(huge_tree=True))
        cells, rows_hidden, heights = {}, set(), {}
        for row in tree.iter(Q('row')):
            r = int(row.get('r'))
            if row.get('hidden') in ('1', 'true'):
                rows_hidden.add(r)
            for c in row.iter(Q('c')):
                rr, cc = split(c.get('r'))
                cells[(rr, cc)] = self.xf[int(c.get('s', 0))]
        cols_hidden, col_style = set(), {}
        for col in tree.iter(Q('col')):
            lo, hi = int(col.get('min')), int(col.get('max'))
            if hi - lo > 200:
                continue
            for j in range(lo, hi + 1):
                if col.get('hidden') in ('1', 'true'):
                    cols_hidden.add(j)
                if col.get('style'):
                    col_style[j] = self.xf[int(col.get('style'))]
        merges = []
        for m in tree.iter(Q('mergeCell')):
            a, _, b = m.get('ref').partition(':')
            r1, c1 = split(a)
            r2, c2 = split(b or a)
            merges.append((r1, c1, r2, c2))
        area = None
        text = self.areas.get(index, '')
        m = re.search(r'\$?([A-Z]+)\$?(\d+):\$?([A-Z]+)\$?(\d+)', text.split('!')[-1]) if text else None
        if m:
            area = (int(m.group(2)), col_num(m.group(1)), int(m.group(4)), col_num(m.group(3)))
        return dict(name=name, state=state, cells=cells, rows_hidden=rows_hidden, cols_hidden=cols_hidden,
                    merges=merges, area=area, col_style=col_style)


def edges(sh):
    """칸 경계마다 실제로 그려지는 선(이웃 칸의 선 포함)을 구한다. 병합 안쪽 선은 그리지 않는다."""
    cells, merges = sh['cells'], sh['merges']
    inside_v, inside_h = set(), set()   # (r, c) 의 오른쪽 변 / 아래 변이 병합 안쪽
    for r1, c1, r2, c2 in merges:
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                if c < c2:
                    inside_v.add((r, c))
                if r < r2:
                    inside_h.add((r, c))

    def side(r, c, k):
        s = cells.get((r, c))
        return s[k] if s else '.'

    weight = {'.': 0, 'h': 1, 'o': 1, 'a': 1, 't': 2, '?': 2, 'd': 3, 'm': 3, 'M': 3, 'K': 4}

    def right(r, c):
        if (r, c) in inside_v:
            return '.'
        a, b = side(r, c, 1), side(r, c + 1, 0)
        return a if weight[a] >= weight[b] else b

    def bottom(r, c):
        if (r, c) in inside_h:
            return '.'
        a, b = side(r, c, 3), side(r + 1, c, 2)
        return a if weight[a] >= weight[b] else b

    return right, bottom


def frames(sh):
    """보이는 칸에서 선으로 둘러싸인 덩어리(표)를 찾고 바깥 변의 굵기를 센다."""
    cells = sh['cells']
    if not cells:
        return []
    right, bottom = edges(sh)
    rows = sorted({r for r, _ in cells} - sh['rows_hidden'])
    cols = sorted({c for _, c in cells} - sh['cols_hidden'])
    if sh['area']:
        r1, c1, r2, c2 = sh['area']
        rows = [r for r in rows if r1 <= r <= r2]
        cols = [c for c in cols if c1 <= c <= c2]
    if not rows or not cols:
        return []
    prev_r = {r: rows[i - 1] if i else None for i, r in enumerate(rows)}
    prev_c = {c: cols[i - 1] if i else None for i, c in enumerate(cols)}
    next_r = {r: rows[i + 1] if i + 1 < len(rows) else None for i, r in enumerate(rows)}
    next_c = {c: cols[i + 1] if i + 1 < len(cols) else None for i, c in enumerate(cols)}

    def left_of(r, c):
        p = prev_c[c]
        own = cells.get((r, c), '....')[0]
        if p is None:
            return own
        return right(r, p) if p == c - 1 else own

    def top_of(r, c):
        p = prev_r[r]
        own = cells.get((r, c), '....')[2]
        if p is None:
            return own
        return bottom(p, c) if p == r - 1 else own

    def right_of(r, c):
        return right(r, c)

    def bottom_of(r, c):
        return bottom(r, c)

    # 한 칸이라도 선이 닿아 있으면 '표 안'이다.
    def boxed(r, c):
        return sum(x != '.' for x in (left_of(r, c), right_of(r, c), top_of(r, c), bottom_of(r, c)))

    merged_in = {}
    for r1, c1, r2, c2 in sh['merges']:
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                merged_in[(r, c)] = (r1, c1, r2, c2)
    inside = set()
    for r in rows:
        for c in cols:
            if boxed(r, c) >= 2:
                inside.add((r, c))
    # 병합 덩어리는 한 칸이라도 안쪽이면 전부 안쪽
    for (r, c), (r1, c1, r2, c2) in merged_in.items():
        if (r, c) in inside:
            for rr in range(r1, r2 + 1):
                for cc in range(c1, c2 + 1):
                    if rr in prev_r and cc in prev_c:
                        inside.add((rr, cc))
    seen, out = set(), []
    for start in sorted(inside):
        if start in seen:
            continue
        stack, comp = [start], set()
        seen.add(start)
        while stack:
            r, c = stack.pop()
            comp.add((r, c))
            for nr, nc in ((prev_r[r], c), (next_r[r], c), (r, prev_c[c]), (r, next_c[c])):
                if nr is None or nc is None or (nr, nc) not in inside or (nr, nc) in seen:
                    continue
                seen.add((nr, nc))
                stack.append((nr, nc))
        if len(comp) < 4:
            continue
        total = thick = thin = none = 0
        gaps = []
        for r, c in comp:
            for name, nb, fn in (('L', (r, prev_c[c]), left_of), ('R', (r, next_c[c]), right_of),
                                 ('T', (prev_r[r], c), top_of), ('B', (next_r[r], c), bottom_of)):
                if nb[0] is not None and nb[1] is not None and nb in comp:
                    continue
                total += 1
                v = fn(r, c)
                if v in ('m', 'K', 'd'):
                    thick += 1
                else:
                    if v == '.':
                        none += 1
                    else:
                        thin += 1
                    gaps.append(f'{col_name(c)}{r}{name}{v}')
        rs = [r for r, _ in comp]
        cs = [c for _, c in comp]
        out.append(dict(box=f'{col_name(min(cs))}{min(rs)}:{col_name(max(cs))}{max(rs)}', cells=len(comp),
                        edges=total, thick=thick, thin=thin, none=none, gaps=sorted(gaps)))
    return out


def main():
    path, which = sys.argv[1], sys.argv[2]
    nrows = int(sys.argv[sys.argv.index('--rows') + 1]) if '--rows' in sys.argv else 60
    ncols = int(sys.argv[sys.argv.index('--cols') + 1]) if '--cols' in sys.argv else 24
    book = Book(path)
    todo = range(len(book.sheets)) if which == 'all' else [int(which) - 1]
    grand = [0, 0]
    for i in todo:
        sh = book.sheet(i)
        if sh['state'] != 'visible':
            continue
        if '--frames' in sys.argv:
            fr = frames(sh)
            for f in fr:
                broken = f['thin'] + f['none']
                grand[0] += broken
                grand[1] += f['edges']
                print(f"{i+1} {sh['name'].strip():12} 표 {f['box']:12} 칸 {f['cells']:4} 바깥변 {f['edges']:4} 굵음 {f['thick']:4} 가는선 {f['thin']:3} 없음 {f['none']:3}"
                      + (' | ' + ' '.join(f['gaps'][:14]) if broken else ''))
            if not fr:
                print(f"{i+1} {sh['name'].strip():12} 표 없음")
            continue
        tails = set()
        for r1, c1, r2, c2 in sh['merges']:
            for r in range(r1, r2 + 1):
                for c in range(c1, c2 + 1):
                    if (r, c) != (r1, c1):
                        tails.add((r, c))
        print('sheet', i + 1, 'area', sh['area'], 'merges', len(sh['merges']), 'hidden rows', len(sh['rows_hidden']), 'cols', sorted(sh['cols_hidden'])[:20])
        cols = [c for c in range(1, ncols + 1) if c not in sh['cols_hidden']]
        print('     ' + ' '.join(f'{col_name(c):>5}' for c in cols))
        maxr = max((r for r, _ in sh['cells']), default=0)
        for r in range(1, min(maxr, nrows) + 1):
            if r in sh['rows_hidden']:
                continue
            out = []
            for c in cols:
                s = sh['cells'].get((r, c))
                mark = "'" if (r, c) in tails else ' '
                out.append((s if s else '----') + mark)
            print(f'{r:>4} ' + ' '.join(out))
    if '--frames' in sys.argv:
        print(f'합계: 바깥 변 {grand[1]} 가운데 굵지 않은 변 {grand[0]}')


if __name__ == "__main__":
    main()
