"""Bounded, in-memory text previews. Never run formulas, macros or file links."""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
import zlib
from decimal import Decimal, InvalidOperation

MAX_BYTES = 4 * 1024 * 1024
MAX_CHARS = 8000
_XML_LIMIT = 8 * 1024 * 1024
_TRUNCATED = "\n\n[일부만 표시] 분량 제한으로 뒷부분은 제외했습니다. 전체 합계나 누락 여부는 원본에서 확인하세요."
_BAD_FILE = "파일 구조를 확인할 수 없습니다. 암호나 손상이 없는 문서 사본을 선택해 주세요."
_UNSAFE = "안전하게 읽기 어려운 압축 파일입니다. 필요한 표나 문단만 복사해 주세요."


class _Issue(ValueError):
    """All messages reaching the UI are controlled, never include paths or data."""


def _preview(lines):
    # Consume only the visible prefix. A partially read row is explicitly marked.
    result = []
    remaining = MAX_CHARS
    for value in lines:
        if value is None or not value.strip():
            continue
        prefix = "\n" if result else ""
        if len(prefix) + len(value) > remaining:
            text = "".join(result) + prefix + value[:remaining]
            edge = MAX_CHARS - len(_TRUNCATED)
            last = text.rfind("\n", max(0, edge - 240), edge)
            return text[:last if last > 0 else edge].rstrip() + _TRUNCATED
        result.extend((prefix, value))
        remaining -= len(prefix) + len(value)
    if not result:
        raise _Issue("읽을 수 있는 본문이 없습니다. 화면에 보이는 셀이나 텍스트가 있는지 확인해 주세요.")
    return "".join(result)


def _decode(data, xml=False):
    codecs = ("utf-16",) if data.startswith((b"\xff\xfe", b"\xfe\xff")) else (
        ("utf-8-sig",) if xml else ("utf-8-sig", "cp949"))
    for codec in codecs:
        try:
            text = data.decode(codec)
        except UnicodeError:
            continue
        if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text):
            break
        return text
    if xml:
        raise _Issue(_BAD_FILE)
    raise _Issue("문자 인코딩을 읽을 수 없습니다. 메모장이나 엑셀에서 UTF-8로 저장한 뒤 다시 선택해 주세요.")


def _flat(text):
    return text.strip().replace("\r\n", "\n").replace("\r", "\n").replace("\n", " ↵ ").replace("\t", " ")


def _label(n):
    out = ""
    while n:
        n, k = divmod(n - 1, 26)
        out = chr(65 + k) + out
    return out


def _delimited(text, sep):
    # Bound the number of allocations even for a single pathological record.
    if text.count(sep) > 500_000:
        raise _Issue("열이 너무 많습니다. 필요한 범위만 따로 저장해 주세요.")
    for number, row in enumerate(csv.reader(io.StringIO(text, newline=""), delimiter=sep, strict=True), 1):
        if len(row) > 16384:
            raise _Issue("표의 열 수가 너무 많습니다. 필요한 열만 선택해 주세요.")
        parts = [f"{_label(i)}{number}={_flat(v)}" for i, v in enumerate(row, 1) if v.strip()]
        if parts:
            yield "  |  ".join(parts)


def _local(name):
    return name.rsplit("}", 1)[-1]


class _BoundedTree(ET.TreeBuilder):
    def __init__(self):
        super().__init__()
        self.count = self.depth = 0

    def start(self, tag, attrs):
        self.depth += 1
        self.count += 1
        if self.depth > 90 or self.count > 180_000 or len(attrs) > 100 or len(tag) > 1024:
            raise _Issue("문서 구조가 복잡해 미리보기를 중단했습니다. 작은 범위로 나눠 주세요.")
        return super().start(_local(tag), {_local(k): v for k, v in attrs.items()})

    def end(self, tag):
        self.depth -= 1
        return super().end(_local(tag))


def _part(z, name, expected):
    info = z.getinfo(name)
    if info.file_size > _XML_LIMIT:
        raise _Issue("문서 안의 표가 너무 큽니다. 필요한 범위만 따로 저장해 주세요.")
    text = _decode(z.read(info), xml=True)
    # Feed decoded Unicode to prevent an encoding declaration hiding markup.
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.I):
        raise _Issue("외부 정의나 엔터티가 선언된 문서는 읽지 않습니다.")
    parser = ET.XMLParser(target=_BoundedTree())
    parser.feed(text)
    node = parser.close()
    if node.tag != expected:
        raise _Issue(_BAD_FILE)
    return node


def _validate(z):
    files = z.infolist()
    if len(files) > 1000 or sum(i.file_size for i in files) > 32 * 1024 * 1024:
        raise _Issue(_UNSAFE)
    seen = set()
    for i in files:
        name = i.filename.casefold()
        if (i.flag_bits & 1 or i.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                or len(name) > 400 or name in seen or "\\" in name or ":" in name
                or name.startswith("/") or ".." in name.split("/") or i.orig_filename != i.filename
                or ((i.external_attr >> 16) & 0o170000) == 0o120000
                or i.file_size > 300 * max(1, i.compress_size)):
            raise _Issue(_UNSAFE)
        if name.endswith("vbaproject.bin") or "/macrosheets/" in name:
            raise _Issue("매크로가 있는 문서는 지원하지 않습니다. 매크로 없는 사본을 선택해 주세요.")
        seen.add(name)


def _on(value):
    return str(value or "").lower() in ("1", "true", "on", "yes")


def _word(z):
    root = _part(z, "word/document.xml", "document")
    body = root.find("body")
    if body is None:
        raise _Issue(_BAD_FILE)

    def content(node):
        if node.tag in ("del", "moveFrom", "drawing", "object", "pict", "instrText", "txbxContent", "AlternateContent"):
            return
        if node.tag == "r":
            for name in ("vanish", "webHidden", "specVanish"):
                prop = node.find("rPr/" + name)
                if prop is not None and _on(prop.get("val", "1")):
                    return
        if node.tag == "t":
            yield node.text or ""
        elif node.tag in ("br", "tab", "cr"):
            yield " "
        else:
            for e in node:
                yield from content(e)

    def paragraphs(node):
        if node.tag == "p":
            yield "".join(content(node)).strip()
        elif node.tag in ("body", "sdt", "sdtContent", "customXml", "ins", "moveTo", "tbl", "tr", "tc"):
            for elem in node:
                yield from paragraphs(elem)

    for i, value in enumerate(paragraphs(body), 1):
        if value:
            yield f"본문 {i}문단  {value}"


def _rich(node):
    if node is None:
        return ""
    return "".join(t.text or "" for t in node.iterfind("t")) + "".join(
        t.text or "" for t in node.iterfind("r/t"))


def _cell(ref):
    m = re.fullmatch(r"([A-Z]{1,3})([1-9]\d{0,6})", ref)
    if not m:
        raise _Issue(_BAD_FILE)
    col = 0
    for ch in m[1]:
        col = 26 * col + ord(ch) - 64
    row = int(m[2])
    if col > 16384 or row > 1048576:
        raise _Issue(_BAD_FILE)
    return row, col


def _date_formats(z):
    if "xl/styles.xml" not in z.namelist():
        return set()
    styles = _part(z, "xl/styles.xml", "styleSheet")
    dates = {14, 15, 16, 17, 22, 27, 28, 29, 30, 31, 34, 35, 36, 50, 51, 52, 53, 54, 55, 56, 57, 58}
    for fmt in styles.iterfind("numFmts/numFmt"):
        code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", fmt.get("formatCode", ""))
        if "y" in code.lower() and ("m" in code.lower() or "d" in code.lower()):
            dates.add(int(fmt.get("numFmtId")))
    return {i for i, xf in enumerate(styles.iterfind("cellXfs/xf")) if int(xf.get("numFmtId", "0")) in dates}


def _date_text(value, epoch1904):
    # Keep the unformatted value alongside the date, including any time fraction.
    if not re.fullmatch(r"\d{1,7}(?:\.\d+)?", value):
        return value
    days = int(value.split(".")[0])
    if not epoch1904 and days in (0, 60):
        return value
    epoch = dt.date(1904, 1, 1) if epoch1904 else dt.date(1899, 12, 31)
    try:
        d = epoch + dt.timedelta(days=days - int(not epoch1904 and days >= 61))
    except OverflowError:
        return value
    return f"{d.isoformat()} (원값 {value})"


def _value(cell, shared, dates, epoch1904):
    kind = cell.get("t", "n")
    raw = cell.findtext("v") or ""
    if kind == "inlineStr":
        value = _rich(cell.find("is"))
    elif kind == "s" and raw:
        index = int(raw)
        if index < 0 or index >= len(shared):
            raise _Issue(_BAD_FILE)
        value = shared[index]
    elif kind == "b" and raw:
        value = "TRUE" if _on(raw) else "FALSE"
    elif kind == "e":
        value = "[셀 오류] " + raw
    elif kind == "n" and int(cell.get("s", "0")) in dates:
        value = _date_text(raw, epoch1904)
    else:
        value = raw
    value = _flat(value)
    if cell.find("f") is not None:
        return f"{value} [수식 저장값]" if value else "[수식 저장값 없음]"
    return value


def _sheet_rows(sheet, shared, dates, epoch1904):
    hidden = bytearray(16385)
    for col in sheet.iterfind("cols/col"):
        if _on(col.get("hidden")) or Decimal(col.get("width", "1")) == 0:
            lo, hi = int(col.get("min")), int(col.get("max"))
            if not 1 <= lo <= hi <= 16384:
                raise _Issue(_BAD_FILE)
            hidden[lo:hi+1] = b"\x01" * (hi - lo + 1)
    merged = {}
    for part in sheet.iterfind("mergeCells/mergeCell"):
        value = part.get("ref", "")
        start, _, end = value.partition(":")
        _cell(start)
        if end:
            _cell(end)
        merged[start] = value
    fmt = sheet.find("sheetFormatPr")
    default_hidden = fmt is not None and _on(fmt.get("zeroHeight"))
    r = 0
    for row in sheet.iterfind("sheetData/row"):
        r = int(row.get("r", r + 1))
        if not 1 <= r <= 1048576:
            raise _Issue(_BAD_FILE)
        if _on(row.get("hidden", "1" if default_hidden else "0")) or Decimal(row.get("ht", "1")) == 0:
            continue
        values = []
        width = 0
        col = 0
        for cell in row.iterfind("c"):
            ref = cell.get("r") or f"{_label(col + 1)}{r}"
            row_id, col = _cell(ref)
            if row_id != r:
                raise _Issue(_BAD_FILE)
            if hidden[col]:
                continue
            value = _value(cell, shared, dates, epoch1904)
            if value:
                item = f"{merged.get(ref, ref)}={value}"
                values.append(item[:MAX_CHARS+1])
                # A single large shared string can be referenced by many cells.
                width += len(item)
                if width > MAX_CHARS:
                    break
        if values:
            yield "  |  ".join(values)


def _excel(z):
    workbook = _part(z, "xl/workbook.xml", "workbook")
    props = workbook.find("workbookPr")
    epoch1904 = props is not None and _on(props.get("date1904"))
    rels = _part(z, "xl/_rels/workbook.xml.rels", "Relationships")
    targets = {r.get("Id"): r.get("Target", "") for r in rels if r.get("TargetMode", "").lower() != "external"}
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        shared = [_rich(item) for item in _part(z, "xl/sharedStrings.xml", "sst").iterfind("si")]
    dates = _date_formats(z)
    header = True
    visited = set()
    for sh in workbook.iterfind("sheets/sheet"):
        if sh.get("state", "visible") != "visible":
            continue
        target = targets.get(sh.get("id"), "")
        name = target[1:] if target.startswith("/") else "xl/" + target
        if name.startswith("xl/chartsheets/"):
            continue
        if not re.fullmatch(r"xl/worksheets/[^/:\\]+\.xml", name) or name in visited:
            raise _Issue(_BAD_FILE)
        visited.add(name)
        sheet = _part(z, name, "worksheet")
        first = True
        for line in _sheet_rows(sheet, shared, dates, epoch1904):
            if header:
                yield "표시 시트의 셀 원값입니다. 수식은 재계산하지 않았습니다. 저장값·단위·백분율은 원본에서 확인하세요."
                header = False
            if first:
                yield f"[시트] {_flat(sh.get('name', ''))}"
                first = False
            yield line


def _plain_pdf(data):
    import pypdfium2 as pdfium
    if not data[:1024].lstrip().startswith(b'%PDF-'):raise _Issue('PDF 원본 형식을 확인하세요.')
    seen=missing=0
    try:
        with _PDF_LOCK:
            pdf=pdfium.PdfDocument(data)
            try:
                for i in range(min(len(pdf),100)):
                    page=pdf[i]
                    try:
                        text=page.get_textpage()
                        try:content=text.get_text_range().replace('\r','').strip()
                        finally:text.close()
                    finally:page.close()
                    if not content:
                        missing+=1
                        continue
                    seen+=1
                    yield '[페이지] '+str(i+1)
                    yield content
                if not seen:raise _Issue('스캔 PDF에서 텍스트를 읽지 못했습니다. 원본 엑셀이나 문자 인식한 PDF를 넣어 주세요.')
                if missing or len(pdf)>100:
                    yield '[일부만 표시] 문자 없는 페이지 또는 100쪽 초과분이 있습니다.'
            finally:pdf.close()
    except _Issue:raise
    except Exception:raise _Issue('PDF에서 본문을 읽지 못했습니다. 암호와 파일 손상 여부를 확인하세요.') from None

def _xls(data):
    import xlrd
    bk=None
    try:
        if not data.startswith(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'):raise _Issue('XLS 원본 형식을 확인하세요.')
        bk=xlrd.open_workbook(file_contents=data,on_demand=True,ragged_rows=True)
        started=False
        for i in range(bk.nsheets):
            sh=bk.sheet_by_index(i)
            if sh.visibility!=0:continue
            marked=False
            for k in range(sh.nrows):
                cells=[]
                for j,cell in enumerate(sh.row(k)):
                    if cell.ctype in (xlrd.XL_CELL_EMPTY,xlrd.XL_CELL_BLANK):continue
                    if cell.ctype==xlrd.XL_CELL_DATE:
                        val=xlrd.xldate_as_datetime(cell.value,bk.datemode).isoformat(sep=' ')
                    elif cell.ctype==xlrd.XL_CELL_ERROR:val='[셀 오류]'
                    elif cell.ctype==xlrd.XL_CELL_NUMBER:val=format(cell.value,'.15g')
                    else:val=str(cell.value)
                    cells.append(xlrd.cellname(k,j)+'='+_flat(val))
                if cells:
                    if not started:
                        started=True
                        yield '저장된 셀값 기준 · 수식과 외부 연결은 재계산하지 않음'
                    if not marked:yield '[시트] '+sh.name;marked=True
                    yield ' | '.join(cells)
            bk.unload_sheet(i)
    except _Issue:raise
    except Exception:raise _Issue('열 수 있는 XLS 원본을 넣어 주세요.') from None
    finally:
        if bk is not None:bk.release_resources()

from threading import Lock
_PDF_LOCK=Lock()
def extract(name: str, data: bytes) -> str:
    """Return plain text only; consumer must escape it and keep it untrusted."""
    if not isinstance(name, str) or not isinstance(data, bytes) or not data:
        raise ValueError("읽을 수 있는 파일을 선택해 주세요. 빈 파일은 지원하지 않습니다.")
    if len(data) > MAX_BYTES:
        raise ValueError("파일은 4 MB(4,194,304바이트)까지 읽을 수 있습니다. 필요한 부분만 선택해 주세요.")
    _, dot, ext = unicodedata.normalize("NFC", name).rpartition(".")
    suffix = ext.lower() if dot else ""
    try:
        if suffix in ("txt", "md", "csv", "tsv"):
            text = _decode(data)
            if suffix in ("csv", "tsv"):
                return _preview(_delimited(text, "," if suffix == "csv" else "\t"))
            return _preview([text.replace("\r\n", "\n").replace("\r", "\n").strip()])
        if suffix=='pdf':return _preview(_plain_pdf(data))
        if suffix=='xls':return _preview(_xls(data))
        if suffix not in ("xlsx", "docx"):
            raise _Issue("지원 형식은 XLSX, XLS, 텍스트 PDF, CSV, TSV, TXT, MD, DOCX입니다. 매크로 파일은 제외해 주세요.")
        with zipfile.ZipFile(io.BytesIO(data), "r") as z:
            _validate(z)
            return _preview(_excel(z) if suffix == "xlsx" else _word(z))
    except _Issue:
        raise
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ET.ParseError, csv.Error, UnicodeError,
            InvalidOperation, ValueError, KeyError, TypeError, OverflowError, OSError,
            RuntimeError, NotImplementedError, zlib.error, LookupError):
        raise ValueError(_BAD_FILE) from None

