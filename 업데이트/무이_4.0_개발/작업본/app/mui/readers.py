"""Read every page of PDFs, every sheet of workbooks, and images (Windows OCR)."""
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


# ---------------------------------------------------------------- PDF
def _pdfium():
    import pypdfium2 as pdfium
    return pdfium


def pdf_pages(path):
    """Return a list of pages with text, positioned runs and line groups.

    Each run is (x0, top, x1, bottom, text) in PDF points measured from the top.
    """
    pdfium = _pdfium()
    doc = pdfium.PdfDocument(str(path))
    pages = []
    try:
        for i in range(len(doc)):
            page = doc[i]
            w, h = page.get_size()
            tp = page.get_textpage()
            text = tp.get_text_range() or ''
            runs = []
            try:
                n = tp.count_rects()
                for k in range(n):
                    l, b, r, t = tp.get_rect(k)
                    s = tp.get_text_bounded(l - 0.5, b - 0.5, r + 0.5, t + 0.5) or ''
                    s = s.replace('\r', ' ').replace('\n', ' ').strip()
                    if s:
                        runs.append((l, h - t, r, h - b, s))
            except Exception:
                runs = []
            pages.append(dict(index=i, width=w, height=h, text=text, runs=runs, lines=group_lines(runs)))
            tp.close()
            page.close()
    finally:
        doc.close()
    return pages


def group_lines(runs, tol=3.0):
    """Group runs into visual lines (sorted top to bottom, left to right)."""
    lines = []
    for run in sorted(runs, key=lambda r: ((r[1] + r[3]) / 2, r[0])):
        mid = (run[1] + run[3]) / 2
        for line in lines:
            if abs(line['mid'] - mid) <= tol:
                line['runs'].append(run)
                line['mid'] = (line['mid'] * (len(line['runs']) - 1) + mid) / len(line['runs'])
                break
        else:
            lines.append(dict(mid=mid, runs=[run]))
    for line in lines:
        line['runs'].sort(key=lambda r: r[0])
        line['text'] = ' '.join(r[4] for r in line['runs'])
    lines.sort(key=lambda l: l['mid'])
    return lines


def render_page(path, index, dpi=150):
    """Render one PDF page to a PIL image."""
    pdfium = _pdfium()
    doc = pdfium.PdfDocument(str(path))
    try:
        page = doc[index]
        # 4.0.21: 휴대폰 사진 PDF는 쪽 크기가 4,000pt를 넘는다. 긴 변이 10,000점을 넘으면 Windows 판독이 실패하므로 줄인다.
        scale = dpi / 72.0 if dpi / 72.0 * max(page.get_size()) < 9800 else 6000.0 / max(page.get_size())
        img = page.render(scale=scale).to_pil()
        page.close()
        return img.convert('RGB')
    finally:
        doc.close()


def image_bytes(img, fmt='JPEG', quality=85, max_side=2200):
    from PIL import Image
    if max(img.size) > max_side:
        ratio = max_side / max(img.size)
        img = img.resize((int(img.size[0] * ratio), int(img.size[1] * ratio)), Image.LANCZOS)
    buf = io.BytesIO()
    if fmt == 'JPEG':
        img.convert('RGB').save(buf, 'JPEG', quality=quality, optimize=True)
    else:
        img.save(buf, fmt, optimize=True)
    return buf.getvalue(), img.size


def text_quality(text):
    """Share of Hangul/digit/ASCII characters; low values mean a broken text layer."""
    if not text:
        return 0.0
    good = len(re.findall(r'[가-힣0-9A-Za-z.,:()\-~/ ]', text))
    return good / max(len(text), 1)


_SCORE_KEYS = ('신고수리증', '허가증', '신고인', '성명', '주민', '주소', '산림소재지', '벌채', '면적', '수종', '본수', '재적', '기간', '시행', '수신',
               '제목', '모두베기', '골라베기', '솎아베기', '수확', '표준지', '경급', '수고', '단재적', '조사자', '소반', '임반', '영림', '소나무', '활엽수')


def text_score(text):
    """같은 쪽의 글자층과 판독(OCR) 결과 가운데 어느 쪽이 서류 내용을 더 잘 담았는지 보는 점수."""
    if not text:
        return 0.0
    c = re.sub(r'\s+', '', text)
    keys = sum(min(c.count(k), 3) for k in _SCORE_KEYS)
    nums = len(re.findall(r'\d+\.\d{2,4}', c)) + 2 * len(re.findall(r'20\d\d[.\-/년]\d{1,2}[.\-/월]\d{1,2}', c))
    return keys * 2 + min(nums, 30) + text_quality(text)


# ---------------------------------------------------------------- OCR (Windows)
def ocr_available():
    return sys.platform == 'win32' or bool(_tesseract())


def _tesseract():
    """Windows가 아닌 곳(개발·시험용)에서는 설치된 tesseract(kor)를 쓴다. 회사 PC에서는 Windows 내장 판독만 쓴다."""
    import shutil
    return None if sys.platform == 'win32' else shutil.which('tesseract')


OCR_CACHE = {}          # 같은 그림은 한 번만 판독한다 (미리 확인 → 작성에서 다시 읽지 않게)


def _img_key(img):
    import hashlib
    return hashlib.sha1(img.tobytes()).hexdigest() + '%dx%d' % img.size


def read_layout(images):
    rows = _ocr_run(images, layout=True)
    return [r if isinstance(r,dict) else {'text': r} for r in (rows or [])]


def ocr_images(images):
    """OCR PIL images with the Windows Korean OCR engine. Returns list of texts or None."""
    if not ocr_available() or not images:
        return None
    keys = [_img_key(im) for im in images]
    todo = [i for i, k in enumerate(keys) if k not in OCR_CACHE]
    if todo:
        got = _ocr_run([images[i] for i in todo])
        if got is None:
            return None
        for i, t in zip(todo, got):
            OCR_CACHE[keys[i]] = t
    return [OCR_CACHE[k] for k in keys]


def _ocr_run(images, layout=False):
    tess = _tesseract()
    with tempfile.TemporaryDirectory(prefix='mui-ocr-') as tmp:
        for i, img in enumerate(images):
            img.save(os.path.join(tmp, '%03d.png' % i))
        if tess:
            out = []
            for i in range(len(images)):
                try:
                    r = subprocess.run([tess, os.path.join(tmp, '%03d.png' % i), '-', '-l', 'kor', '--psm', '4'], capture_output=True, timeout=240)
                    out.append(r.stdout.decode('utf-8', 'replace'))
                except Exception:
                    out.append('')
            return out
        script = HERE / 'ocr.ps1'
        try:
            out = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(script), tmp],
                                 capture_output=True, timeout=240, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            data = json.loads(out.stdout.decode('utf-8', 'replace') or '{}')
        except Exception:
            return None
    if data.get('error'):
        return None
    if layout:
        by_name = {r['name']: r for r in data.get('rows', [])}
        return [by_name.get('%03d.png' % i, {}) for i in range(len(images))]
    rows = {r['name']: r.get('text', '') for r in data.get('rows', [])}
    return [rows.get('%03d.png' % i, '') for i in range(len(images))]


# ---------------------------------------------------------------- workbooks
def xlsx_sheets(path, formulas=True):
    """Return {sheet: {'state':..., 'cells': {ref: (value, formula)}}} for an .xlsx.

    묶음 안의 XML을 한 번만 읽는다(값·수식 동시). 읽지 못하는 드문 형식이면 openpyxl로 다시 읽는다.
    """
    try:
        return _xlsx_fast(path)
    except Exception:
        return _xlsx_openpyxl(path, formulas)


_BUILTIN_DATE = set(range(14, 23)) | {45, 46, 47}          # 예전 읽기(openpyxl)와 같은 범위
_FMT_STRIP = re.compile(r'"[^"]*"|\[[^\]]*\]|\\.|_.')
_NSM = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
_NSR = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


def _is_date_fmt(code):
    if not code:
        return False
    code = _FMT_STRIP.sub('', code.split(';')[0])
    return re.search(r'[dmhysDMHYS]', code) is not None


def _from_serial(value, epoch1904=False):
    import datetime
    epoch = datetime.datetime(1904, 1, 1) if epoch1904 else datetime.datetime(1899, 12, 30)
    day, fraction = divmod(value, 1)
    diff = datetime.timedelta(milliseconds=round(fraction * 86400 * 1000))
    if 0 <= value < 1 and diff.days == 0:
        mins, seconds = divmod(diff.seconds, 60)
        hours, mins = divmod(mins, 60)
        return datetime.time(hours, mins, seconds, diff.microseconds)
    if 0 < value < 60 and not epoch1904:
        day += 1
    return epoch + datetime.timedelta(days=day) + diff


def _xlsx_fast(path, *, preview=False):
    import posixpath
    import zipfile
    from xml.etree import ElementTree as ET
    from . import formula as fx
    def xml_events(member):
        # iterparse 파서 참조가 남아도 원본 엑셀의 Windows 잠금을 즉시 반환한다.
        with z.open(member) as stream:
            yield from ET.iterparse(stream)

    z = zipfile.ZipFile(str(path))
    try:
        names = set(z.namelist())
        wb = ET.fromstring(z.read('xl/workbook.xml'))
        pr = wb.find(_NSM + 'workbookPr')
        e1904 = pr is not None and pr.get('date1904') in ('1', 'true')
        rels = {r.get('Id'): r.get('Target') for r in ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))}
        sst = []
        if 'xl/sharedStrings.xml' in names:
            for ev, el in xml_events('xl/sharedStrings.xml'):
                if el.tag == _NSM + 'si':
                    text = ''.join((t.text or '') for t in el.findall(_NSM + 't')) + \
                        ''.join((t.text or '') for r in el.findall(_NSM + 'r') for t in r.findall(_NSM + 't'))
                    sst.append(text)
                    el.clear()
        date_xf = []
        if 'xl/styles.xml' in names:
            if preview:
                # 이름이 지정된 셀 스타일 수만 개를 가져오지 않고 날짜 서식만 읽는다.
                st = ET.Element(_NSM + 'styleSheet')
                with z.open('xl/styles.xml') as style_stream:
                    for _, group in ET.iterparse(style_stream):
                        if group.tag in (_NSM + 'numFmts', _NSM + 'cellXfs'):
                            st.append(group)
                        if group.tag == _NSM + 'cellXfs':
                            break
            else:
                st = ET.fromstring(z.read('xl/styles.xml'))
            fmts = {}
            nf = st.find(_NSM + 'numFmts')
            if nf is not None:
                for f in nf:
                    fmts[int(f.get('numFmtId'))] = f.get('formatCode')
            xfs = st.find(_NSM + 'cellXfs')
            if xfs is not None:
                for xf in xfs:
                    fid = int(xf.get('numFmtId') or 0)
                    date_xf.append(_is_date_fmt(fmts[fid]) if fid in fmts else fid in _BUILTIN_DATE)
        out = {}
        for s in wb.find(_NSM + 'sheets'):
            target = rels[s.get(_NSR + 'id')]
            part = target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join('xl', target))
            cells = {}
            shared = {}
            if part not in names or not part.startswith('xl/worksheets/'):
                out[s.get('name')] = dict(state=s.get('state') or 'visible', cells={})
                continue
            for ev, el in xml_events(part):
                if el.tag != _NSM + 'c':
                    if el.tag == _NSM + 'row':
                        el.clear()
                    continue
                ref = el.get('r')
                if preview and ref:
                    pos = re.fullmatch(r'([A-Z]+)([0-9]+)', ref)
                    if pos and int(pos[2]) > 44:
                        break
                    if not pos or len(pos[1]) > 1 or pos[1] > 'X':
                        continue
                t = el.get('t') or 'n'
                v = el.find(_NSM + 'v')
                f = el.find(_NSM + 'f')
                val = None
                if t == 'inlineStr':
                    is_ = el.find(_NSM + 'is')
                    if is_ is not None:
                        val = ''.join((x.text or '') for x in is_.iter(_NSM + 't'))
                elif v is not None and v.text is not None:
                    raw = v.text
                    if t == 's':
                        val = sst[int(raw)]
                    elif t in ('str', 'e'):
                        val = raw
                    elif t == 'b':
                        val = raw not in ('0', 'false')
                    elif t == 'd':
                        import datetime
                        try:
                            val = datetime.datetime.fromisoformat(raw)
                        except ValueError:
                            val = raw
                    else:
                        try:
                            num = float(raw) if ('.' in raw or 'e' in raw or 'E' in raw) else int(raw)
                        except ValueError:
                            num = raw
                        si = el.get('s')
                        if si and isinstance(num, (int, float)) and int(si) < len(date_xf) and date_xf[int(si)]:
                            try:
                                num = _from_serial(num, e1904)
                            except Exception:
                                pass
                        val = num
                    if val == '' and t != 's':
                        val = None
                form = None
                if f is not None and ref and not preview:
                    ft = f.get('t')
                    if ft == 'shared':
                        si = f.get('si')
                        if f.text:
                            shared[si] = (f.text, ref)
                            form = '=' + f.text
                        elif si in shared:
                            base, bref = shared[si]
                            try:
                                r0, c0 = fx.split_ref(bref)
                                r1, c1 = fx.split_ref(ref)
                                form = '=' + fx.shift_formula(base, r1 - r0, c1 - c0)
                            except Exception:
                                form = '='
                    elif f.text:
                        form = '=' + f.text
                if ref and (val is not None or form is not None):
                    if val == '' and form is None:
                        pass
                    else:
                        cells[ref] = (val, form)
            out[s.get('name')] = dict(state=s.get('state') or 'visible', cells=cells)
        return out
    finally:
        z.close()


def _xlsx_openpyxl(path, formulas=True):
    from openpyxl import load_workbook
    vals = load_workbook(path, data_only=True, read_only=True, keep_links=False)
    forms = load_workbook(path, data_only=False, read_only=True, keep_links=False) if formulas else None
    out = {}
    try:
        for ws in vals.worksheets:
            cells = {}
            for row in ws.iter_rows():
                for c in row:
                    if getattr(c, 'value', None) is not None:
                        cells[c.coordinate] = [c.value, None]
            if forms is not None:
                for row in forms[ws.title].iter_rows():
                    for c in row:
                        v = getattr(c, 'value', None)
                        if isinstance(v, str) and v.startswith('='):
                            cells.setdefault(c.coordinate, [None, None])[1] = v
            out[ws.title] = dict(state=ws.sheet_state, cells={k: tuple(v) for k, v in cells.items()})
    finally:
        vals.close()
        if forms is not None:
            forms.close()
    return out


def xls_sheets(path):
    """Return the same structure for a legacy .xls (values only, formulas unavailable)."""
    import xlrd
    from openpyxl.utils import get_column_letter
    book = xlrd.open_workbook(str(path), formatting_info=False)
    out = {}
    for sh in book.sheets():
        cells = {}
        for r in range(sh.nrows):
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                    continue
                v = cell.value
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        v = xlrd.xldate.xldate_as_datetime(v, book.datemode)
                    except Exception:
                        pass
                elif cell.ctype == xlrd.XL_CELL_ERROR:
                    v = xlrd.error_text_from_code.get(v, '#ERR')
                elif cell.ctype == xlrd.XL_CELL_NUMBER and float(v).is_integer():
                    v = int(v)
                cells['%s%d' % (get_column_letter(c + 1), r + 1)] = (v, None)
        out[sh.name] = dict(state='visible' if sh.visibility == 0 else 'hidden', cells=cells)
    return out


def workbook_sheets(path):
    suffix = Path(path).suffix.lower()
    if suffix in ('.xlsx', '.xlsm', '.xls'):
        # 내용이 XLSX인데 .xls를 붙인 과거 사본과 그 반대도 원본 수정 없이 처리한다.
        with Path(path).open('rb') as stream:
            magic = stream.read(8)
        if magic.startswith(b'PK'):
            return xlsx_sheets(path)
        if magic == bytes.fromhex('D0CF11E0A1B11AE1') or suffix == '.xls':
            return xls_sheets(path)
        return xlsx_sheets(path)
    if suffix in ('.csv', '.txt', '.tsv'):
        from .intake import read_table
        from openpyxl.utils import get_column_letter
        rows = read_table(path)['sheets'][0]['rows']
        cells = {get_column_letter(c)+str(r): (text.strip(), None)
                 for r,row in enumerate(rows,1) for c,text in enumerate(row,1) if text.strip()}
        return {'자료': dict(state='visible', cells=cells)}
    raise ValueError('엑셀 형식이 아닙니다')


def workbook_images(path):
    """Images stored inside an .xlsx: list of (sheet, anchor_ref, media_name, bytes)."""
    import zipfile
    from .xlsxbook import Book
    out = []
    if Path(path).suffix.lower() not in ('.xlsx', '.xlsm'):
        return out
    book = Book(str(path))
    for name in book.sheet_order:
        for pic in book.pictures(name):
            if pic['media'] and book.has_part(pic['media']):
                out.append((name, pic['at'], pic['media'], book.raw(pic['media']), pic['ext']))
    return out
