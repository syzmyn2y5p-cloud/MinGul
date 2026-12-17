"""Edit a copy of an original .xlsx at the XML level.

Only the cells, pictures and flags that are written change.  Every other part of the
package (styles, merges, borders, number formats, hidden sheets, print areas,
defined names, drawings, shapes, external links) is copied byte for byte.
"""
import io
import posixpath
import re
import zipfile
from lxml import etree

from . import formula as fx

NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
RNS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PKG = 'http://schemas.openxmlformats.org/package/2006/relationships'
CT = 'http://schemas.openxmlformats.org/package/2006/content-types'
XDR = 'http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing'
A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
IMG_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/image'
Q = lambda tag: '{%s}%s' % (NS, tag)

CELL_RE = re.compile(r'^([A-Z]{1,3})(\d+)$')


def parse_ref(ref):
    m = CELL_RE.match(ref.replace('$', ''))
    if not m:
        raise ValueError('셀 주소를 확인하세요: ' + ref)
    return int(m.group(2)), fx.col_to_num(m.group(1))


def ref_of(r, c):
    return '%s%d' % (fx.num_to_col(c), r)



_REF_RE = re.compile(
    r"(?P<sheet>(?:'(?:[^']|'')+'|[^\s'!+\-*/^&=<>,;:(){}%\"]+)!)?"
    r"(?<![A-Za-z0-9_.ㄱ-힣$])(?P<c1>\$?[A-Z]{1,3})(?P<r1>\$?)(?P<n1>\d+)"
    r"(?::(?P<c2>\$?[A-Z]{1,3})(?P<r2>\$?)(?P<n2>\d+))?(?![A-Za-z0-9_(.ㄱ-힣])")


def shift_rows_in_formula(text, sheet_name, at, n, same_sheet):
    """Move the row numbers of references to `sheet_name` that lie at or below row `at` by n (as Excel does on a row insert).

    A range that spans the insertion point grows.  References to other sheets, external workbooks and text in quotes stay.
    """
    if not text:
        return text

    def one(m):
        sh = m.group('sheet')
        if sh:
            nm = sh[:-1]
            if nm.startswith("'") and nm.endswith("'"):
                nm = nm[1:-1].replace("''", "'")
            if nm != sheet_name:
                return m.group(0)
        elif not same_sheet:
            return m.group(0)
        a = int(m.group('n1'))
        b = int(m.group('n2')) if m.group('n2') else None
        if b is None:
            if a < at:
                return m.group(0)
            return f"{sh or ''}{m.group('c1')}{m.group('r1')}{a + n}"
        if a >= at:
            a, b = a + n, b + n
        elif b >= at:
            b = b + n
        else:
            return m.group(0)
        return f"{sh or ''}{m.group('c1')}{m.group('r1')}{a}:{m.group('c2')}{m.group('r2')}{b}"

    parts = re.split(r'("(?:[^"]|"")*")', text)
    for i in range(0, len(parts), 2):
        if parts[i]:
            parts[i] = _REF_RE.sub(one, parts[i])
    return ''.join(parts)


class Sheet:
    def __init__(self, book, name, part, state):
        self.book, self.name, self.part, self.state = book, name, part, state
        self._tree = None
        self._cells = None
        self.dirty = False
        self._merged = None

    # ------------------------------------------------------------ loading
    @property
    def tree(self):
        if self._tree is None:
            self._tree = etree.fromstring(self.book.raw(self.part), etree.XMLParser(huge_tree=True, remove_blank_text=False))
            self._expand_shared()
        return self._tree

    @property
    def sheet_data(self):
        return self.tree.find(Q('sheetData'))

    def _expand_shared(self):
        masters = {}
        for c in self._tree.iter(Q('c')):
            f = c.find(Q('f'))
            if f is not None and f.get('t') == 'shared' and f.get('ref') and f.text:
                masters[f.get('si')] = (parse_ref(c.get('r')), f.text)
        if not masters:
            return
        for c in self._tree.iter(Q('c')):
            f = c.find(Q('f'))
            if f is None or f.get('t') != 'shared':
                continue
            si = f.get('si')
            if si not in masters:
                continue
            (mr, mc), text = masters[si]
            r, col = parse_ref(c.get('r'))
            f.text = fx.shift_formula(text, r - mr, col - mc)
            for k in ('t', 'si', 'ref'):
                if k in f.attrib:
                    del f.attrib[k]
        self.dirty = True

    def cells(self):
        if self._cells is None:
            self._cells = {}
            for row in self.sheet_data.iter(Q('row')):
                for c in row.iter(Q('c')):
                    self._cells[c.get('r')] = c
        return self._cells

    @property
    def merged(self):
        if self._merged is None:
            self._merged = []
            mc = self.tree.find(Q('mergeCells'))
            if mc is not None:
                for m in mc.iter(Q('mergeCell')):
                    a, b = m.get('ref').split(':') if ':' in m.get('ref') else (m.get('ref'), m.get('ref'))
                    r1, c1 = parse_ref(a)
                    r2, c2 = parse_ref(b)
                    self._merged.append((r1, c1, r2, c2))
        return self._merged

    def anchor(self, ref):
        """Top-left cell of the merge area that contains ref."""
        r, c = parse_ref(ref)
        for r1, c1, r2, c2 in self.merged:
            if r1 <= r <= r2 and c1 <= c <= c2:
                return ref_of(r1, c1)
        return ref_of(r, c)

    # ------------------------------------------------------------ reading
    def read(self, ref):
        """Return (value, formula) of a cell as stored."""
        c = self.cells().get(ref)
        if c is None:
            return None, None
        f = c.find(Q('f'))
        formula = f.text if f is not None and f.text else None
        if f is not None and f.get('t') == 'array' and formula:
            formula = None if True else formula
        return self.book.cell_value(c), formula

    def formula_type(self, ref):
        c = self.cells().get(ref)
        f = c.find(Q('f')) if c is not None else None
        return f.get('t') if f is not None else None

    # ------------------------------------------------------------ writing
    def _row(self, r):
        sd = self.sheet_data
        prev = None
        for row in sd.iter(Q('row')):
            n = int(row.get('r'))
            if n == r:
                return row
            if n > r:
                new = etree.Element(Q('row'))
                new.set('r', str(r))
                row.addprevious(new)
                return new
            prev = row
        new = etree.SubElement(sd, Q('row'))
        new.set('r', str(r))
        return new

    def _fmt(self):
        return self.tree.find(Q('sheetFormatPr'))

    def col_emu(self, c):
        """Approximate column width in EMU (1-based column)."""
        cols = self.tree.find(Q('cols'))
        w = None
        if cols is not None:
            for cd in cols.findall(Q('col')):
                if int(cd.get('min')) <= c <= int(cd.get('max')):
                    if cd.get('hidden') in ('1', 'true'):
                        return 0
                    w = float(cd.get('width', 0) or 0)
                    break
        if w is None:
            f = self._fmt()
            if f is not None and f.get('defaultColWidth'):
                w = float(f.get('defaultColWidth'))
            else:
                w = float(f.get('baseColWidth', 8)) + 0.71 if f is not None else 8.43
        return int(w * self.book.max_digit_width()) * 9525 if w > 0 else 0

    def row_emu(self, r):
        for row in self.sheet_data.iter(Q('row')):
            n = int(row.get('r'))
            if n == r:
                if row.get('hidden') in ('1', 'true'):
                    return 0
                if row.get('ht'):
                    return int(float(row.get('ht')) * 12700)
                break
            if n > r:
                break
        f = self._fmt()
        ht = float(f.get('defaultRowHeight', 15)) if f is not None else 15.0
        return int(ht * 12700)

    def fit_one_page(self):
        """Print the sheet's print area on one page (keeps paper size and orientation)."""
        tree = self.tree
        sp = tree.find(Q('sheetPr'))
        if sp is None:
            sp = etree.Element(Q('sheetPr'))
            tree.insert(0, sp)
        pp = sp.find(Q('pageSetUpPr'))
        if pp is None:
            pp = etree.Element(Q('pageSetUpPr'))
            outline = sp.find(Q('outlinePr'))
            (outline.addnext(pp) if outline is not None else sp.append(pp))
        changed = pp.get('fitToPage') not in ('1', 'true')
        pp.set('fitToPage', '1')
        ps = tree.find(Q('pageSetup'))
        if ps is None:
            ps = etree.Element(Q('pageSetup'))
            pm = tree.find(Q('pageMargins'))
            if pm is not None:
                pm.addnext(ps)
            else:
                tree.append(ps)
        if ps.get('fitToWidth', '1') != '1' or ps.get('fitToHeight', '1') != '1':
            changed = True
        ps.set('fitToWidth', '1')
        ps.set('fitToHeight', '1')
        self.dirty = True
        self.book.touched_layout = getattr(self.book, 'touched_layout', set()) | {self.name}
        return changed

    def hide_rows(self, first, last, hidden=True):
        for r in range(first, last + 1):
            row = self._row(r)
            if hidden:
                row.set('hidden', '1')
            elif 'hidden' in row.attrib:
                del row.attrib['hidden']
        self.dirty = True

    def insert_rows(self, at, n):
        """Insert n empty rows before row `at`.  Rows, merges, formulas (here and on other sheets), defined names
        (print area) and picture anchors follow; a range that spans the insertion point grows, as in Excel."""
        if n <= 0:
            return
        book = self.book
        for row in self.sheet_data.iter(Q('row')):
            r = int(row.get('r'))
            if r >= at:
                row.set('r', str(r + n))
                for c in row.iter(Q('c')):
                    rr, cc = parse_ref(c.get('r'))
                    c.set('r', ref_of(rr + n, cc))

        def move(ref):
            a, b = ref.split(':') if ':' in ref else (ref, ref)
            (r1, c1), (r2, c2) = parse_ref(a), parse_ref(b)
            if r1 >= at:
                r1, r2 = r1 + n, r2 + n
            elif r2 >= at:
                r2 += n
            return ref_of(r1, c1) + (':' + ref_of(r2, c2) if ':' in ref else '')

        mc = self.tree.find(Q('mergeCells'))
        if mc is not None:
            for m in mc:
                m.set('ref', move(m.get('ref')))
        for tag in ('conditionalFormatting', 'dataValidation'):
            for el in self.tree.iter(Q(tag)):
                if el.get('sqref'):
                    try:
                        el.set('sqref', ' '.join(move(x) for x in el.get('sqref').split()))
                    except ValueError:
                        pass
        for tag in ('rowBreaks',):
            rb = self.tree.find(Q(tag))
            if rb is not None:
                for brk in rb:
                    if brk.get('id') and int(brk.get('id')) >= at:
                        brk.set('id', str(int(brk.get('id')) + n))
        own = self.name
        for sh in book.sheets.values():
            same = sh is self
            if not same and sh._tree is None:
                raw = book.raw(sh.part)
                if own.encode('utf-8') not in raw or b'<f' not in raw:
                    continue
            changed = False
            for f in sh.tree.iter(Q('f')):
                if f.text:
                    new = shift_rows_in_formula(f.text, own, at, n, same)
                    if new != f.text:
                        f.text = new
                        changed = True
            if changed:
                sh.dirty = True
                if not same:
                    book.put(sh.part, sh.serialize())
        for dn in book.workbook.iter(Q('definedName')):
            if dn.text and '!' in dn.text:
                dn.text = shift_rows_in_formula(dn.text, own, at, n, False)
        book._wb_dirty = True
        dpart = book.drawing_of(self.name)
        if dpart:
            dtree = etree.fromstring(book.raw(dpart))
            hit = False
            for el in dtree.iter('{%s}row' % XDR):
                if el.text and int(el.text) >= at - 1:
                    el.text = str(int(el.text) + n)
                    hit = True
            if hit:
                book.put(dpart, etree.tostring(dtree, xml_declaration=True, encoding='UTF-8', standalone=True))
        book.formula_cells = {(a, (ref_of(parse_ref(b)[0] + n, parse_ref(b)[1]) if a == own and parse_ref(b)[0] >= at else b)) for a, b in book.formula_cells}
        self._cells = None
        self._merged = None
        self.dirty = True
        book.touched.add(self.name)

    def set_row_height(self, r, points):
        row = self._row(r)
        row.set('ht', ('%.2f' % points).rstrip('0').rstrip('.'))
        row.set('customHeight', '1')
        self.dirty = True

    def clone_row_format(self, src, dst):
        """Give row dst the height, cell styles and one-row merges of row src (values are not copied).

        Merges that lie inside row dst are removed first (e.g. a merged spacer row).
        """
        mc = self.tree.find(Q('mergeCells'))
        same = []
        if mc is not None:
            for m in list(mc):
                ref = m.get('ref')
                a, b = ref.split(':') if ':' in ref else (ref, ref)
                (r1, c1), (r2, c2) = parse_ref(a), parse_ref(b)
                if r1 == r2 == dst:
                    mc.remove(m)
                elif r1 == r2 == src:
                    same.append((c1, c2))
        srow, drow = self._row(src), self._row(dst)
        for k in ('ht', 'customHeight', 's', 'customFormat'):
            if srow.get(k) is not None:
                drow.set(k, srow.get(k))
            elif k in drow.attrib:
                del drow.attrib[k]
        if 'hidden' in drow.attrib:
            del drow.attrib['hidden']
        for c in list(drow):
            drow.remove(c)
        for c in srow.findall(Q('c')):
            n = etree.SubElement(drow, Q('c'))
            n.set('r', ref_of(dst, parse_ref(c.get('r'))[1]))
            if c.get('s'):
                n.set('s', c.get('s'))
        if mc is not None:
            for c1, c2 in same:
                etree.SubElement(mc, Q('mergeCell')).set('ref', ref_of(dst, c1) + ':' + ref_of(dst, c2))
            mc.set('count', str(len(mc)))
        self._cells = None
        self._merged = None
        self.dirty = True
        self.book.touched.add(self.name)

    def remove_merge(self, ref):
        mc = self.tree.find(Q('mergeCells'))
        if mc is None:
            return False
        for m in list(mc):
            if m.get('ref') == ref:
                mc.remove(m)
                mc.set('count', str(len(mc)))
                self._merged = None
                self.dirty = True
                return True
        return False

    def resize_merge(self, old, new):
        """Change the area of an existing merge (e.g. 'A9:A12' → 'A9:A13')."""
        mc = self.tree.find(Q('mergeCells'))
        if mc is None:
            return False
        for m in mc:
            if m.get('ref') == old:
                m.set('ref', new)
                self._merged = None
                self.dirty = True
                return True
        return False

    def _cell(self, ref, create=True):
        cells = self.cells()
        if ref in cells:
            return cells[ref]
        if not create:
            return None
        r, c = parse_ref(ref)
        row = self._row(r)
        new = etree.Element(Q('c'))
        new.set('r', ref)
        placed = False
        for other in row.findall(Q('c')):
            if parse_ref(other.get('r'))[1] > c:
                other.addprevious(new)
                placed = True
                break
        if not placed:
            row.append(new)
        style = row.get('s') if row.get('customFormat') == '1' else self.book.column_style(self, c)
        if style:
            new.set('s', style)
        cells[ref] = new
        return new

    def set(self, ref, value, formula=None, exact=False):
        """Write a value (and optionally a formula) keeping the cell style.

        A ref inside a merge is written to the merge's top-left cell unless exact.
        """
        if not exact:
            ref = self.anchor(ref)
        c = self._cell(ref)
        for child in list(c):
            c.remove(child)
        for k in ('t', 'cm', 'vm'):
            if k in c.attrib:
                del c.attrib[k]
        if formula is not None:
            f = etree.SubElement(c, Q('f'))
            f.text = formula[1:] if formula.startswith('=') else formula
            self.book.formula_cells.add((self.name, ref))
            if value is not None:
                self.book._store_value(c, value, formula_result=True)
        elif value is not None and value != '':
            self.book._store_value(c, value)
        self.dirty = True
        self.book.touched.add(self.name)
        return ref

    def clear(self, ref, exact=True):
        self.set(ref, None, exact=exact)

    def set_rich(self, ref, runs, wrap=True):
        """Rich text: runs = [(text, rgb or None), ...] in the cell's own font; wraps lines."""
        ref = self.anchor(ref)
        c = self._cell(ref)
        for child in list(c):
            c.remove(child)
        for k in ('t', 'cm', 'vm'):
            if k in c.attrib:
                del c.attrib[k]
        c.set('t', 'inlineStr')
        font = self.book.font_of(c.get('s'))
        is_ = etree.SubElement(c, Q('is'))
        for text, rgb in runs:
            r = etree.SubElement(is_, Q('r'))
            rp = etree.SubElement(r, Q('rPr'))
            if font.get('b'):
                etree.SubElement(rp, Q('b'))
            etree.SubElement(rp, Q('sz')).set('val', font.get('sz', '11'))
            col = etree.SubElement(rp, Q('color'))
            if rgb:
                col.set('rgb', rgb)
            elif font.get('color_rgb'):
                col.set('rgb', font['color_rgb'])
            else:
                col.set('theme', font.get('color_theme', '1'))
            etree.SubElement(rp, Q('rFont')).set('val', font.get('name', '맑은 고딕'))
            if font.get('charset'):
                etree.SubElement(rp, Q('charset')).set('val', font['charset'])
            t = etree.SubElement(r, Q('t'))
            t.text = text
            t.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
        if wrap:
            c.set('s', str(self.book.xf_variant(c.get('s'), wrapText='1', shrinkToFit=None)))
        self.dirty = True
        self.book.touched.add(self.name)
        return ref

    def set_format(self, ref, num_fmt=None, font_size=None):
        """Change the number format and/or font size of one cell keeping the rest of its style."""
        ref = self.anchor(ref)
        c = self._cell(ref)
        key = (c.get('s'), num_fmt, font_size)
        cache = self.book.__dict__.setdefault('_xf_cache', {})
        if key not in cache:
            cache[key] = self.book.xf_custom(c.get('s'), num_fmt=num_fmt, font_size=font_size)
        c.set('s', str(cache[key]))
        self.dirty = True

    def copy_style(self, src, dst):
        """Give cell dst the style of cell src (borders, font, alignment)."""
        a, b = self._cell(src), self._cell(dst)
        if a.get('s') is not None:
            b.set('s', a.get('s'))
        elif 's' in b.attrib:
            del b.attrib['s']
        self.dirty = True

    def set_align(self, ref, **attrs):
        """Change alignment of one cell (e.g. shrinkToFit='1') keeping the rest of its style."""
        ref = self.anchor(ref)
        c = self._cell(ref)
        c.set('s', str(self.book.xf_variant(c.get('s'), **attrs)))
        self.dirty = True

    def clear_formula_cache(self, ref):
        c = self.cells().get(ref)
        if c is None:
            return
        v = c.find(Q('v'))
        if v is not None:
            c.remove(v)
        if c.get('t') in ('str', 'b', 'e', 'n'):
            del c.attrib['t']
        self.dirty = True

    def clear_formulas(self):
        """Blank every formula cell of an unused spare sheet, so Excel shows no #N/A or #DIV/0! cells after a recalculation."""
        n = 0
        for c in self.tree.iter(Q('c')):
            if c.find(Q('f')) is not None:
                for ch in list(c):
                    c.remove(ch)
                c.attrib.pop('t', None)
                n += 1
        if n:
            self.dirty = True
        return n

    def formula_refs(self):
        out = []
        for ref, c in self.cells().items():
            f = c.find(Q('f'))
            if f is not None and f.text and f.get('t') != 'array':
                out.append(ref)
        return out

    def serialize(self):
        return etree.tostring(self.tree, xml_declaration=True, encoding='UTF-8', standalone=True)


class Book:
    """An .xlsx package opened for in-place editing."""

    def __init__(self, path_or_bytes):
        data = path_or_bytes if isinstance(path_or_bytes, bytes) else open(path_or_bytes, 'rb').read()
        self.zip = zipfile.ZipFile(io.BytesIO(data))
        self.order = [i.filename for i in self.zip.infolist()]
        self.replaced = {}
        self.removed = set()
        self.touched = set()
        self.formula_cells = set()
        self._sst = None
        self._sst_index = None
        self._sst_dirty = False
        self._cols = {}
        self.workbook = etree.fromstring(self.raw('xl/workbook.xml'), etree.XMLParser(huge_tree=True))
        rels = etree.fromstring(self.raw('xl/_rels/workbook.xml.rels'))
        self.wb_rels = {r.get('Id'): r for r in rels}
        self.sheets = {}
        self.sheet_order = []
        for s in self.workbook.find(Q('sheets')):
            rid = s.get('{%s}id' % RNS)
            target = self.wb_rels[rid].get('Target')
            part = target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join('xl', target))
            sh = Sheet(self, s.get('name'), part, s.get('state', 'visible'))
            self.sheets[s.get('name')] = sh
            self.sheet_order.append(s.get('name'))

    # ------------------------------------------------------------ package
    def max_digit_width(self):
        """Pixel width of a digit in the workbook's default font (column width unit)."""
        if getattr(self, '_mdw', None) is None:
            st = self.raw('xl/styles.xml').decode('utf-8', 'ignore') if self.has_part('xl/styles.xml') else ''
            m = re.search(r'<font>.*?</font>|<font\b.*?</font>', st, re.S)
            font = m.group(0) if m else ''
            size = re.search(r'<sz val="([\d.]+)"', font)
            size = float(size.group(1)) if size else 11.0
            base = 8 if ('맑은' in font or 'Malgun' in font or '굴림' in font or '돋움' in font) else 7
            self._mdw = max(5, round(base * size / 11))
        return self._mdw

    def raw(self, part):
        if part in self.replaced:
            return self.replaced[part]
        return self.zip.read(part)

    def has_part(self, part):
        return (part in self.replaced or part in self.order) and part not in self.removed

    def put(self, part, data):
        self.replaced[part] = data
        if part not in self.order:
            self.order.append(part)
        self.removed.discard(part)

    def has_sheet(self, name):
        return name in self.sheets

    def __getitem__(self, name):
        return self.sheets[name]

    # ------------------------------------------------------------ strings
    def sst(self):
        if self._sst is None:
            if self.has_part('xl/sharedStrings.xml'):
                self._sst_tree = etree.fromstring(self.raw('xl/sharedStrings.xml'), etree.XMLParser(huge_tree=True))
            else:
                self._sst_tree = etree.Element(Q('sst'), nsmap={None: NS})
                self._add_sst_part()
            self._sst = []
            for si in self._sst_tree.findall(Q('si')):
                self._sst.append(''.join(t.text or '' for t in si.iter(Q('t')) if t.getparent().tag != Q('rPh')))
            self._sst_index = {}
            for i, s in enumerate(self._sst):
                si = self._sst_tree[i]
                if si.find(Q('r')) is None:
                    self._sst_index.setdefault(s, i)
        return self._sst

    def _add_sst_part(self):
        self.put('xl/sharedStrings.xml', b'')
        ct = etree.fromstring(self.raw('[Content_Types].xml'))
        etree.SubElement(ct, '{%s}Override' % CT, PartName='/xl/sharedStrings.xml',
                         ContentType='application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml')
        self.put('[Content_Types].xml', etree.tostring(ct, xml_declaration=True, encoding='UTF-8', standalone=True))
        rels = etree.fromstring(self.raw('xl/_rels/workbook.xml.rels'))
        ids = {r.get('Id') for r in rels}
        n = 1
        while 'rId%d' % n in ids:
            n += 1
        etree.SubElement(rels, '{%s}Relationship' % PKG, Id='rId%d' % n,
                         Type='http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings',
                         Target='sharedStrings.xml')
        self.put('xl/_rels/workbook.xml.rels', etree.tostring(rels, xml_declaration=True, encoding='UTF-8', standalone=True))

    def string_index(self, text):
        self.sst()
        if text in self._sst_index:
            return self._sst_index[text]
        si = etree.SubElement(self._sst_tree, Q('si'))
        t = etree.SubElement(si, Q('t'))
        t.text = text
        if text != text.strip() or '\n' in text or '  ' in text:
            t.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
        self._sst.append(text)
        idx = len(self._sst) - 1
        self._sst_index[text] = idx
        self._sst_dirty = True
        return idx

    def cell_value(self, c):
        t = c.get('t')
        v = c.find(Q('v'))
        if t == 'inlineStr':
            return ''.join(x.text or '' for x in c.iter(Q('t')))
        if v is None or v.text is None:
            return None
        if t == 's':
            return self.sst()[int(v.text)]
        if t in ('str', 'e'):
            return v.text if t == 'str' else fx.XLError(v.text)
        if t == 'b':
            return v.text == '1'
        try:
            f = float(v.text)
            return int(f) if f.is_integer() and 'E' not in v.text.upper() and '.' not in v.text else f
        except ValueError:
            return v.text

    def _store_value(self, c, value, formula_result=False):
        v = etree.SubElement(c, Q('v'))
        if isinstance(value, fx.XLError):
            c.set('t', 'e')
            v.text = value.code
        elif isinstance(value, bool):
            c.set('t', 'b')
            v.text = '1' if value else '0'
        elif isinstance(value, (int, float)):
            if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
                v.text = str(int(value))
            else:
                v.text = repr(float(value)) if isinstance(value, float) else str(value)
        else:
            text = str(value)
            if formula_result:
                c.set('t', 'str')
                v.text = text
            else:
                c.set('t', 's')
                v.text = str(self.string_index(text))

    # ------------------------------------------------------------ styles
    def _styles(self):
        if getattr(self, '_st', None) is None:
            self._st = etree.fromstring(self.raw('xl/styles.xml'), etree.XMLParser(huge_tree=True))
        return self._st

    def font_of(self, s):
        st = self._styles()
        xfs = st.find(Q('cellXfs')).findall(Q('xf'))
        xf = xfs[int(s or 0)]
        f = st.find(Q('fonts')).findall(Q('font'))[int(xf.get('fontId', '0'))]
        out = {}
        for ch in f:
            tag = etree.QName(ch).localname
            if tag == 'sz':
                out['sz'] = ch.get('val')
            elif tag == 'name':
                out['name'] = ch.get('val')
            elif tag == 'charset':
                out['charset'] = ch.get('val')
            elif tag == 'b':
                out['b'] = True
            elif tag == 'color':
                if ch.get('rgb'):
                    out['color_rgb'] = ch.get('rgb')
                elif ch.get('theme'):
                    out['color_theme'] = ch.get('theme')
        return out

    def xf_variant(self, s, **align):
        """Index of a copy of cell style s with alignment attributes changed (None removes)."""
        import copy
        st = self._styles()
        cx = st.find(Q('cellXfs'))
        xfs = cx.findall(Q('xf'))
        new = copy.deepcopy(xfs[int(s or 0)])
        al = new.find(Q('alignment'))
        if al is None:
            al = etree.Element(Q('alignment'))
            new.insert(0, al)
        for k, v in align.items():
            if v is None:
                al.attrib.pop(k, None)
            else:
                al.set(k, v)
        new.set('applyAlignment', '1')
        cx.append(new)
        cx.set('count', str(len(xfs) + 1))
        self.put('xl/styles.xml', etree.tostring(st, xml_declaration=True, encoding='UTF-8', standalone=True))
        return len(xfs)

    def xf_custom(self, s, num_fmt=None, font_size=None):
        """Index of a copy of cell style s with another number format and/or font size (the rest is kept)."""
        import copy
        st = self._styles()
        cx = st.find(Q('cellXfs'))
        xfs = cx.findall(Q('xf'))
        new = copy.deepcopy(xfs[int(s or 0)])
        if num_fmt is not None:
            nf = st.find(Q('numFmts'))
            if nf is None:
                nf = etree.Element(Q('numFmts'))
                nf.set('count', '0')
                st.insert(0, nf)
            fid = None
            for f in nf.findall(Q('numFmt')):
                if f.get('formatCode') == num_fmt:
                    fid = f.get('numFmtId')
            if fid is None:
                fid = str(max([200] + [int(f.get('numFmtId')) for f in nf.findall(Q('numFmt'))]) + 1)
                f = etree.SubElement(nf, Q('numFmt'))
                f.set('numFmtId', fid)
                f.set('formatCode', num_fmt)
                nf.set('count', str(len(nf)))
            new.set('numFmtId', fid)
            new.set('applyNumberFormat', '1')
        if font_size is not None:
            fonts = st.find(Q('fonts'))
            fl = fonts.findall(Q('font'))
            f2 = copy.deepcopy(fl[int(new.get('fontId', '0'))])
            sz = f2.find(Q('sz'))
            if sz is None:
                sz = etree.SubElement(f2, Q('sz'))
            sz.set('val', ('%g' % font_size))
            fonts.append(f2)
            fonts.set('count', str(len(fl) + 1))
            new.set('fontId', str(len(fl)))
            new.set('applyFont', '1')
        cx.append(new)
        cx.set('count', str(len(xfs) + 1))
        self.put('xl/styles.xml', etree.tostring(st, xml_declaration=True, encoding='UTF-8', standalone=True))
        return len(xfs)

    def column_style(self, sheet, col):
        if sheet.name not in self._cols:
            spans = []
            cols = sheet.tree.find(Q('cols'))
            if cols is not None:
                for cdef in cols.findall(Q('col')):
                    if cdef.get('style'):
                        spans.append((int(cdef.get('min')), int(cdef.get('max')), cdef.get('style')))
            self._cols[sheet.name] = spans
        for a, b, s in self._cols[sheet.name]:
            if a <= col <= b:
                return s
        return None

    # ------------------------------------------------------------ evaluation adapter
    def get_cell(self, sheet, r, c):
        return self.sheets[sheet].read(ref_of(r, c))

    def recalc(self, sheets=None):
        """Store freshly evaluated display values for formula cells.

        Only sheets that were written (plus the given ones) are recalculated.  When a
        formula cannot be evaluated its cached value is removed so that no stale
        number from the template is shown; Excel computes it on open.
        """
        names = set(sheets or ()) | set(self.touched)
        while True:
            more = self._dependents(names) - names
            if not more:
                break
            names |= more
        ctx = fx.Context(self)
        failures = []
        for name in names:
            sh = self.sheets[name]
            for ref in sh.formula_refs():
                r, c = parse_ref(ref)
                try:
                    val = ctx.value(name, r, c)
                except fx.Unsupported as e:
                    sh.clear_formula_cache(ref)
                    failures.append((name, ref, str(e)))
                    continue
                cell = sh.cells()[ref]
                old = cell.find(Q('v'))
                if old is not None:
                    cell.remove(old)
                for k in ('t',):
                    if k in cell.attrib:
                        del cell.attrib[k]
                if val is None:
                    val = 0.0
                self._store_value(cell, val, formula_result=True)
                sh.dirty = True
        return failures, ctx

    def _dependents(self, names):
        """Sheets whose formulas mention any of the given sheets (one level)."""
        out = set()
        if not names:
            return out
        pats = [re.compile(r"(?:'%s'|(?<![A-Za-z0-9_ㄱ-힣])%s)!" % (re.escape(n.replace("'", "''")), re.escape(n))) for n in names]
        for sname, sh in self.sheets.items():
            if sname in names or sh.state != 'visible':
                continue
            raw = self.raw(sh.part).decode('utf-8', 'ignore').replace('&apos;', "'").replace('&quot;', '"').replace('&amp;', '&')
            if '<f' not in raw:
                continue
            if any(p.search(raw) for p in pats):
                out.add(sname)
        return out

    # ------------------------------------------------------------ workbook flags
    def set_active(self, name):
        idx = self.sheet_order.index(name)
        bv = self.workbook.find(Q('bookViews'))
        if bv is not None:
            for v in bv.findall(Q('workbookView')):
                v.set('activeTab', str(idx))
                if v.get('firstSheet') and int(v.get('firstSheet')) > idx:
                    v.set('firstSheet', str(idx))
        for sname, sh in self.sheets.items():
            sv = sh.tree.find(Q('sheetViews'))
            if sv is None:
                continue
            for view in sv.findall(Q('sheetView')):
                if sname == name:
                    view.set('tabSelected', '1')
                elif 'tabSelected' in view.attrib:
                    del view.attrib['tabSelected']
            sh.dirty = True
        self._wb_dirty = True

    def set_state(self, name, state):
        for s in self.workbook.find(Q('sheets')):
            if s.get('name') == name:
                if state == 'visible':
                    s.attrib.pop('state', None)
                else:
                    s.set('state', state)
        self.sheets[name].state = state
        self._wb_dirty = True

    def rename_sheet(self, old, new):
        """Rename a sheet; every formula and defined name that mentions it follows."""
        if old == new:
            return new
        if old not in self.sheets:
            raise KeyError(old)
        if new in self.sheets or len(new) > 31 or re.search(r"[\[\]:*?/\\]", new) or new.startswith("'") or new.endswith("'"):
            raise ValueError('시트 이름으로 쓸 수 없습니다: ' + new)
        bare = re.fullmatch(r'[A-Za-z_ㄱ-힣][A-Za-z0-9_ㄱ-힣.]*', new) is not None
        new_ref = (new + '!') if bare else "'%s'!" % new.replace("'", "''")
        old_q = old.replace("'", "''")
        pat = re.compile(r"'%s'!|(?<![A-Za-z0-9_ㄱ-힣.'])%s!" % (re.escape(old_q), re.escape(old)))
        for sh in self.sheets.values():
            if sh._tree is None:
                raw = self.raw(sh.part)
                if old.encode('utf-8') not in raw or b'<f' not in raw:
                    continue
            changed = False
            for f in sh.tree.iter(Q('f')):
                if f.text and old in f.text and pat.search(f.text):
                    f.text = pat.sub(lambda m: new_ref, f.text)
                    changed = True
            if changed:
                sh.dirty = True
                self.put(sh.part, sh.serialize())      # dependents are found from the stored XML
        for dn in self.workbook.iter(Q('definedName')):
            if dn.text and old in dn.text and pat.search(dn.text):
                dn.text = pat.sub(lambda m: new_ref, dn.text)
        for s_ in self.workbook.find(Q('sheets')):
            if s_.get('name') == old:
                s_.set('name', new)
        sh = self.sheets.pop(old)
        sh.name = new
        self.sheets = {(new if k == old else k): v for k, v in list(self.sheets.items()) + [(old, sh)]}
        self.sheet_order = [new if n == old else n for n in self.sheet_order]
        self.sheets = {n: self.sheets[n] for n in self.sheet_order}
        if old in self.touched:
            self.touched.discard(old)
            self.touched.add(new)
        self.formula_cells = {((new if a == old else a), b) for a, b in self.formula_cells}
        self._wb_dirty = True
        return new

    def force_full_calc(self):
        calc = self.workbook.find(Q('calcPr'))
        if calc is None:
            calc = etree.SubElement(self.workbook, Q('calcPr'))
        calc.set('fullCalcOnLoad', '1')
        self._wb_dirty = True

    def drop_calc_chain(self):
        part = 'xl/calcChain.xml'
        if not self.has_part(part):
            return
        self.removed.add(part)
        ct = etree.fromstring(self.raw('[Content_Types].xml'))
        for o in list(ct):
            if o.get('PartName') == '/' + part:
                ct.remove(o)
        self.put('[Content_Types].xml', etree.tostring(ct, xml_declaration=True, encoding='UTF-8', standalone=True))
        rels = etree.fromstring(self.raw('xl/_rels/workbook.xml.rels'))
        for r in list(rels):
            if r.get('Target', '').endswith('calcChain.xml'):
                rels.remove(r)
        self.put('xl/_rels/workbook.xml.rels', etree.tostring(rels, xml_declaration=True, encoding='UTF-8', standalone=True))

    # ------------------------------------------------------------ pictures
    def _rels_part(self, part):
        d, b = posixpath.split(part)
        return posixpath.join(d, '_rels', b + '.rels')

    def drawing_of(self, sheet_name):
        sh = self.sheets[sheet_name]
        rp = self._rels_part(sh.part)
        if not self.has_part(rp):
            return None
        rels = etree.fromstring(self.raw(rp))
        rid = None
        dr = sh.tree.find(Q('drawing'))
        if dr is not None:
            rid = dr.get('{%s}id' % RNS)
        for r in rels:
            if r.get('Id') == rid:
                return posixpath.normpath(posixpath.join(posixpath.dirname(sh.part), r.get('Target')))
        return None

    def pictures(self, sheet_name):
        """List picture anchors: dicts with index, from (row,col), ext, media part."""
        dpart = self.drawing_of(sheet_name)
        if not dpart:
            return []
        tree = etree.fromstring(self.raw(dpart))
        rels = etree.fromstring(self.raw(self._rels_part(dpart))) if self.has_part(self._rels_part(dpart)) else []
        targets = {r.get('Id'): posixpath.normpath(posixpath.join(posixpath.dirname(dpart), r.get('Target'))) for r in rels}
        out = []
        for i, anchor in enumerate(a for a in tree if a.tag in ('{%s}twoCellAnchor' % XDR, '{%s}oneCellAnchor' % XDR, '{%s}absoluteAnchor' % XDR)):
            fr = anchor.find('{%s}from' % XDR)
            pos = None
            if fr is not None:
                pos = (int(fr.find('{%s}row' % XDR).text) + 1, int(fr.find('{%s}col' % XDR).text) + 1)
            blip = anchor.find('.//{%s}blip' % A)
            ext = anchor.find('.//{%s}xfrm/{%s}ext' % (A, A))
            out.append(dict(index=i, at=ref_of(*pos) if pos else None, row=pos[0] if pos else None, col=pos[1] if pos else None,
                            ext=(int(ext.get('cx')), int(ext.get('cy'))) if ext is not None else None,
                            media=targets.get(blip.get('{%s}embed' % RNS)) if blip is not None else None,
                            name=(anchor.find('.//{%s}cNvPr' % XDR).get('name') if anchor.find('.//{%s}cNvPr' % XDR) is not None else '')))
        return out

    def set_picture(self, sheet_name, index, data, ext_name, size=None, fit=None):
        """Put new image bytes into an existing picture anchor (position kept).

        size=(cx,cy) sets the picture size in EMU; fit=(w,h) of the image in pixels
        scales it to fit the original box while keeping its aspect ratio.
        """
        dpart = self.drawing_of(sheet_name)
        tree = etree.fromstring(self.raw(dpart))
        rpart = self._rels_part(dpart)
        if self.has_part(rpart):
            rels = etree.fromstring(self.raw(rpart))
        else:
            rels = etree.fromstring(('<Relationships xmlns="%s"></Relationships>' % PKG).encode())
        anchors = [a for a in tree if a.tag in ('{%s}twoCellAnchor' % XDR, '{%s}oneCellAnchor' % XDR, '{%s}absoluteAnchor' % XDR)]
        anchor = anchors[index]
        n = 1
        while self.has_part('xl/media/mui%d.%s' % (n, ext_name)):
            n += 1
        media = 'xl/media/mui%d.%s' % (n, ext_name)
        self.put(media, data)
        ids = {r.get('Id') for r in rels}
        k = 1
        while 'rIdM%d' % k in ids:
            k += 1
        rid = 'rIdM%d' % k
        etree.SubElement(rels, '{%s}Relationship' % PKG, Id=rid, Type=IMG_REL, Target='../media/' + posixpath.basename(media))
        blip = anchor.find('.//{%s}blip' % A)
        blip.set('{%s}embed' % RNS, rid)
        for amf in blip.findall('{%s}alphaModFix' % A):   # template placeholders are fully transparent
            blip.remove(amf)
        xfrm_ext = anchor.find('.//{%s}xfrm/{%s}ext' % (A, A))
        if size or fit:
            cx, cy = (int(xfrm_ext.get('cx')), int(xfrm_ext.get('cy'))) if xfrm_ext is not None else size
            if fit:
                w, h = fit
                box_w, box_h = (size or (cx, cy))
                scale = min(box_w / w, box_h / h)
                cx, cy = int(w * scale), int(h * scale)
            else:
                cx, cy = size
            if xfrm_ext is not None:
                xfrm_ext.set('cx', str(cx))
                xfrm_ext.set('cy', str(cy))
            # A two-cell anchor stretches the picture to its 'to' cell: move the 'to'
            # cell so the box has the new size (kept as a two-cell anchor, which
            # every viewer draws the same way).
            if anchor.tag == '{%s}twoCellAnchor' % XDR and self.has_sheet(sheet_name):
                sh = self[sheet_name]
                fr, to = anchor.find('{%s}from' % XDR), anchor.find('{%s}to' % XDR)
                g = lambda el, t: int(el.find('{%s}%s' % (XDR, t)).text)
                col, coff, row, roff = g(fr, 'col'), g(fr, 'colOff'), g(fr, 'row'), g(fr, 'rowOff')
                rest, c = cx + coff, col
                while c < col + 400:
                    w = sh.col_emu(c + 1)
                    if rest < w:
                        break
                    rest -= w
                    c += 1
                to_col, to_coff = c, rest
                rest, r = cy + roff, row
                while r < row + 4000:
                    h = sh.row_emu(r + 1)
                    if rest < h:
                        break
                    rest -= h
                    r += 1
                for t, v in (('col', to_col), ('colOff', to_coff), ('row', r), ('rowOff', rest)):
                    to.find('{%s}%s' % (XDR, t)).text = str(int(v))
        self.put(dpart, etree.tostring(tree, xml_declaration=True, encoding='UTF-8', standalone=True))
        self.put(rpart, etree.tostring(rels, xml_declaration=True, encoding='UTF-8', standalone=True))
        self._ensure_default(ext_name)
        return media

    def _new_drawing(self, sheet_name):
        """Create an empty drawing part for a sheet that has none."""
        sh = self.sheets[sheet_name]
        n = 1
        while self.has_part('xl/drawings/drawing%d.xml' % n):
            n += 1
        dpart = 'xl/drawings/drawing%d.xml' % n
        self.put(dpart, ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                         '<xdr:wsDr xmlns:xdr="%s" xmlns:a="%s"></xdr:wsDr>' % (XDR, A)).encode())
        self.put(self._rels_part(dpart), ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                                          '<Relationships xmlns="%s"></Relationships>' % PKG).encode())
        ct = etree.fromstring(self.raw('[Content_Types].xml'))
        etree.SubElement(ct, '{%s}Override' % CT, PartName='/' + dpart, ContentType='application/vnd.openxmlformats-officedocument.drawing+xml')
        self.put('[Content_Types].xml', etree.tostring(ct, xml_declaration=True, encoding='UTF-8', standalone=True))
        rp = self._rels_part(sh.part)
        if self.has_part(rp):
            rels = etree.fromstring(self.raw(rp))
        else:
            rels = etree.fromstring(('<Relationships xmlns="%s"></Relationships>' % PKG).encode())
        ids = {r.get('Id') for r in rels}
        k = 1
        while 'rIdD%d' % k in ids:
            k += 1
        rid = 'rIdD%d' % k
        etree.SubElement(rels, '{%s}Relationship' % PKG, Id=rid,
                         Type='http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing',
                         Target='../drawings/' + posixpath.basename(dpart))
        self.put(rp, etree.tostring(rels, xml_declaration=True, encoding='UTF-8', standalone=True))
        el = etree.Element(Q('drawing'))
        el.set('{%s}id' % RNS, rid)
        after = ('legacyDrawing', 'legacyDrawingHF', 'drawingHF', 'picture', 'oleObjects', 'controls', 'webPublishItems', 'tableParts', 'extLst')
        tree = sh.tree
        nxt = next((c for c in tree if etree.QName(c).localname in after), None)
        if nxt is not None:
            nxt.addprevious(el)
        else:
            tree.append(el)
        sh.dirty = True
        return dpart

    def add_picture(self, sheet_name, data, ext_name, col, row, cx, cy, col_off=0, row_off=0, name='무이 첨부 그림'):
        """Add a new picture (two-cell anchor sized cx×cy EMU) with its top-left at a 0-based cell."""
        dpart = self.drawing_of(sheet_name) or self._new_drawing(sheet_name)
        tree = etree.fromstring(self.raw(dpart))
        ids = [int(x) for x in tree.xpath('//*[local-name()="cNvPr"]/@id') if str(x).isdigit()]
        pid = max(ids + [1]) + 1
        anchor = etree.SubElement(tree, '{%s}twoCellAnchor' % XDR, editAs='oneCell')
        def cellpos(tag, c, co, r, ro):
            el = etree.SubElement(anchor, '{%s}%s' % (XDR, tag))
            for t, v in (('col', c), ('colOff', co), ('row', r), ('rowOff', ro)):
                etree.SubElement(el, '{%s}%s' % (XDR, t)).text = str(int(v))
            return el
        cellpos('from', col, col_off, row, row_off)
        cellpos('to', col, col_off, row, row_off)
        pic = etree.SubElement(anchor, '{%s}pic' % XDR)
        nv = etree.SubElement(pic, '{%s}nvPicPr' % XDR)
        etree.SubElement(nv, '{%s}cNvPr' % XDR, id=str(pid), name=name)
        cpp = etree.SubElement(nv, '{%s}cNvPicPr' % XDR)
        etree.SubElement(cpp, '{%s}picLocks' % A, noChangeAspect='1')
        bf = etree.SubElement(pic, '{%s}blipFill' % XDR)
        blip = etree.SubElement(bf, '{%s}blip' % A)
        blip.set('{%s}embed' % RNS, 'rIdPLACEHOLDER')
        st = etree.SubElement(bf, '{%s}stretch' % A)
        etree.SubElement(st, '{%s}fillRect' % A)
        sp = etree.SubElement(pic, '{%s}spPr' % XDR)
        xf = etree.SubElement(sp, '{%s}xfrm' % A)
        etree.SubElement(xf, '{%s}off' % A, x='0', y='0')
        etree.SubElement(xf, '{%s}ext' % A, cx=str(int(cx)), cy=str(int(cy)))
        geom = etree.SubElement(sp, '{%s}prstGeom' % A, prst='rect')
        etree.SubElement(geom, '{%s}avLst' % A)
        etree.SubElement(anchor, '{%s}clientData' % XDR)
        self.put(dpart, etree.tostring(tree, xml_declaration=True, encoding='UTF-8', standalone=True))
        anchors = [a for a in tree if a.tag in ('{%s}twoCellAnchor' % XDR, '{%s}oneCellAnchor' % XDR, '{%s}absoluteAnchor' % XDR)]
        # set_picture fills the image and moves the 'to' cell to fit cx×cy
        return self.set_picture(sheet_name, len(anchors) - 1, data, ext_name, size=(int(cx), int(cy)))

    def remove_picture(self, sheet_name, index):
        dpart = self.drawing_of(sheet_name)
        tree = etree.fromstring(self.raw(dpart))
        anchors = [a for a in tree if a.tag in ('{%s}twoCellAnchor' % XDR, '{%s}oneCellAnchor' % XDR, '{%s}absoluteAnchor' % XDR)]
        tree.remove(anchors[index])
        self.put(dpart, etree.tostring(tree, xml_declaration=True, encoding='UTF-8', standalone=True))

    def _ensure_default(self, ext_name):
        ct = etree.fromstring(self.raw('[Content_Types].xml'))
        if any(d.get('Extension', '').lower() == ext_name for d in ct.findall('{%s}Default' % CT)):
            return
        mime = {'png': 'image/png', 'jpeg': 'image/jpeg', 'jpg': 'image/jpeg'}[ext_name]
        el = etree.Element('{%s}Default' % CT, Extension=ext_name, ContentType=mime)
        ct.insert(0, el)
        self.put('[Content_Types].xml', etree.tostring(ct, xml_declaration=True, encoding='UTF-8', standalone=True))

    # ------------------------------------------------------------ save
    def save(self, path):
        for sh in self.sheets.values():
            if sh._tree is not None and sh.dirty:
                self.put(sh.part, sh.serialize())
        if self._sst_dirty:
            self._sst_tree.set('uniqueCount', str(len(self._sst)))
            count = int(self._sst_tree.get('count', '0') or 0)
            self._sst_tree.set('count', str(max(count, len(self._sst))))
            self.put('xl/sharedStrings.xml', etree.tostring(self._sst_tree, xml_declaration=True, encoding='UTF-8', standalone=True))
        # 내용이 빈 이름 정의(<definedName name="…"/>)가 있으면 Excel이 파일을 아예 열지 못한다 (LibreOffice로 저장된 양식에서 옴)
        for dn in list(self.workbook.iter('{%s}definedName' % self.workbook.nsmap.get(None, 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'))):
            if not (dn.text or '').strip():
                parent = dn.getparent()
                parent.remove(dn)
                if len(parent) == 0:
                    parent.getparent().remove(parent)
                self._wb_dirty = True
        if getattr(self, '_wb_dirty', False):
            self.put('xl/workbook.xml', etree.tostring(self.workbook, xml_declaration=True, encoding='UTF-8', standalone=True))
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as out:
            for name in self.order:
                if name in self.removed:
                    continue
                data = self.raw(name)
                out.writestr(name, data)
        return path
