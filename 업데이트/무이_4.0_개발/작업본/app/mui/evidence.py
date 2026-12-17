"""Load one uploaded file: hash, read all pages/sheets, classify and find its parcels."""
import hashlib
import json
from functools import lru_cache
import re
import threading
import zipfile
from pathlib import Path

from . import classify, parcel, readers

PDF = {'.pdf'}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


@lru_cache(maxsize=1)
def _prior_layouts():
    # 이전 판독물은 같은 내용의 원본에만 사용하고 문서나 인적사항을 배포본에 담지 않는다.
    folder = Path.home() / 'OneDrive' / 'Desktop' / '22.Mui AI' / 'mui17_ocr' / 'out'
    found = {}
    for p in folder.glob('*.json'):
        try:
            digest = json.loads(p.read_text('utf-8-sig'))['sha256']
            found[digest.lower()] = p
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return found


def _page(i, text):
    return dict(index=i, width=0, height=0, text=text, runs=[], lines=[])


def _document_suffix(path, suffix):
    """파일명만 바뀐 PDF·엑셀·한글 사본도 원본 수정 없이 내부 서명으로 읽는다."""
    with path.open('rb') as stream:
        magic = stream.read(16)
    if magic.startswith(b'%PDF-'):
        return '.pdf'
    if magic.startswith(b'PK\x03\x04'):
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            if 'xl/workbook.xml' in names:
                return '.xlsm' if 'xl/vbaProject.bin' in names else '.xlsx'
            if 'Contents/section0.xml' in names:
                return '.hwpx'
    if magic.startswith(bytes.fromhex('D0CF11E0A1B11AE1')):
        if suffix in ('.xls', '.hwp'):
            return suffix
        import io
        from xlrd.compdoc import CompDoc
        file = CompDoc(path.read_bytes(), logfile=io.StringIO())
        if (file.get_named_stream('FileHeader') or b'').startswith(b'HWP Document File'):
            return '.hwp'
        return '.xls'
    if magic.startswith(b'\x89PNG\r\n\x1a\n'):
        return '.png'
    if magic.startswith(b'\xff\xd8\xff'):
        return '.jpg'
    return suffix


class Doc:
    def __init__(self, path, name, relative='', requested='auto'):
        self.path = Path(path)
        self.name = name
        self.relative = relative or name
        self.suffix = Path(name).suffix.lower()
        self.size = self.path.stat().st_size
        self.sha256 = sha256_file(self.path)
        self.pages = []
        self.sheets = {}
        self.ocr = {}           # page index -> text from Windows OCR
        self._ocr_lock = threading.Lock()
        self.error = ''
        self.requested = requested
        self.ocr_layout = {}
        self.text = ''
        try:
            self.suffix = _document_suffix(self.path, self.suffix)
            if self.suffix in PDF:
                self.pages = readers.pdf_pages(self.path)
                self.text = '\n'.join(p['text'] for p in self.pages)
            elif self.suffix in ('.hwp','.hwpx'):
                from .hangul import sections
                notes = []
                self.pages = [_page(i, t) for i,t in enumerate(sections(self.path, notes))]
                self.text = '\n'.join(p['text'] for p in self.pages)
                self.error = ' '.join(notes) if self.text else '본문을 읽지 못했습니다.'
            elif self.suffix in classify.IMAGE:
                self.pages = [_page(0, '')]
            elif self.suffix in classify.SHEETS:
                self.sheets = (readers.xls_sheets(self.path) if self.suffix == '.xls'
                               else readers.xlsx_sheets(self.path))
                self.text = '\n'.join(str(v[0]) for s in self.sheets.values() for v in s['cells'].values() if isinstance(v[0], str))
                if not any(s['cells'] for s in self.sheets.values()):
                    self.error = '읽을 수 있는 셀 값이 없습니다. 그림으로 저장한 표인지 확인하세요.'
            elif self.suffix in ('.csv', '.txt', '.tsv'):
                from .intake import _decode
                self.text, encoding = _decode(self.path.read_bytes())
                self.pages = [_page(0, self.text)]
                if not self.text.strip() or '알 수 없음' in encoding:
                    self.error = '본문 또는 문자 인코딩 확인 필요'
                self.sheets = readers.workbook_sheets(self.path)
            elif self.suffix == '.zip':
                self.error = 'ZIP 내부의 일부 또는 전체 자료 판독 불가 · 빈 파일, 압축 상태와 암호를 확인하세요.'
            else:
                self.error = '자동 판독을 지원하지 않는 파일 형식입니다.'
        except Exception as e:  # unreadable file stays listed with the error
            self.error = str(e)
        if self.suffix in PDF | classify.IMAGE:
            prior = _prior_layouts().get(self.sha256)
            if prior:
                try:
                    data = json.loads(prior.read_text('utf-8-sig'))
                    if data['sha256'].lower() == self.sha256:
                        self.ocr_layout = data['results']
                        for i, levels in self.ocr_layout.items():
                            text = levels.get('220', {}).get('text') or levels.get('300', {}).get('text')
                            if text and 0 <= int(i) < len(self.pages):
                                self.ocr[int(i)] = text
                except (ValueError, OSError, KeyError, TypeError, AttributeError):
                    self.ocr_layout = {}
        self.group, self.subtype = classify.classify(name, self.search_text(), requested)
        self.parcels = parcel.filename_parcels(name) + parcel.filename_parcels(self.relative)

    # ------------------------------------------------------------ text helpers
    def search_text(self):
        return self.text + '\n' + '\n'.join(self.ocr.values()) if self.ocr else self.text

    def page_variants(self, i):
        """이 쪽의 글자: PDF 글자층과 판독(OCR) 결과 가운데 내용이 더 잘 담긴 쪽이 먼저 온다."""
        t = self.pages[i]['text'] if i < len(self.pages) else ''
        o = self.ocr.get(i, '')
        if not o:
            return [t]
        if len(re.sub(r'\s+', '', t)) < 30:
            return [o]
        return [o, t] if readers.text_score(o) > readers.text_score(t) else [t, o]

    def page_text(self, i):
        return self.page_variants(i)[0]

    def alt_page_texts(self):
        """둘째로 좋은 글자(없으면 빈 문자열): 첫째에서 못 읽은 항목만 채우는 데 쓴다."""
        out = []
        for i in range(len(self.pages)):
            v = self.page_variants(i)
            out.append(v[1] if len(v) > 1 else '')
        return out

    def all_page_texts(self):
        return [self.page_text(i) for i in range(len(self.pages))]

    def needs_ocr(self, i):
        t = self.pages[i]['text'] if i < len(self.pages) else ''
        return len(re.sub(r'\s+', '', t)) < 30 or readers.text_quality(t) < 0.75

    def run_ocr(self, pages=None, dpi=220):
        if self.suffix not in PDF | classify.IMAGE or not readers.ocr_available():
            return False
        with self._ocr_lock:        # 미리 읽기와 작성이 겹쳐도 한 번만 판독한다
            idx = [i for i in (pages if pages is not None else range(len(self.pages))) if self.needs_ocr(i) and i not in self.ocr]
            if not idx:
                return bool(self.ocr)
            from PIL import Image, ImageOps
            for start in range(0, len(idx), 5):
                batch = idx[start:start+5]
                imgs = []
                for i in batch:
                    if self.suffix in PDF:
                        img = readers.render_page(self.path, i, dpi)
                    else:
                        with Image.open(self.path) as source:
                            img = ImageOps.exif_transpose(source).convert('RGB')
                            img.thumbnail((4000, 4000))
                    imgs.append(img)
                try:
                    rows = readers.read_layout(imgs)
                    self._upright(batch, imgs, rows)
                    for i, row in zip(batch, rows):
                        if row.get('text'):
                            self.ocr[i] = row['text']
                            self.ocr_layout.setdefault(str(i), {})[str(dpi)] = row
                finally:
                    for img in imgs:
                        img.close()
                self._retry_weak(batch)
            self._text_parcels = None
            return bool(self.ocr)

    WEAK = 15          # 4.0.24: 판독 점수가 이보다 낮은 PDF 쪽만 300dpi·흑백 보정으로 한 번 더 읽는다

    def _retry_weak(self, batch):
        """약하게 읽힌 쪽만 다시 읽고, 점수가 확실히 높을 때만 바꾼다(220dpi 위치 정보는 그대로 둔다).
        4.0.25: 휴대폰으로 찍은 작은 사진(긴 변 2,400px 미만)도 2배 가까이 키워 흑백 보정 후 한 번 더 읽는다."""
        weak = [i for i in batch if i in self.ocr and readers.text_score(self.ocr[i]) < self.WEAK]
        if not weak:
            return
        from PIL import Image, ImageOps, ImageFilter
        imgs = []
        try:
            for i in list(weak):
                if self.suffix in PDF:
                    with readers.render_page(self.path, i, 300) as im:
                        g = ImageOps.autocontrast(im.convert('L'), cutoff=1)
                else:
                    with Image.open(self.path) as source:
                        im = ImageOps.exif_transpose(source).convert('RGB')
                    scale = min(2.0, 3600 / max(im.size))
                    if scale < 1.3:
                        im.close()
                        weak.remove(i)
                        continue
                    big = im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS)
                    im.close()
                    g = ImageOps.autocontrast(big.convert('L'), cutoff=1)
                    big.close()
                imgs.append(g.filter(ImageFilter.UnsharpMask(radius=2, percent=120, threshold=3)).convert('RGB'))
            if not imgs:
                return
            rows = readers.read_layout(imgs)
        except Exception:  # noqa: BLE001  다시 읽기가 안 되면 처음 결과를 쓴다
            return
        finally:
            for im in imgs:
                im.close()
        for i, row in zip(weak, rows):
            new = (row or {}).get('text') or ''
            if new and readers.text_score(new) >= readers.text_score(self.ocr[i]) + 3:
                self.ocr[i] = new
                self.ocr_layout.setdefault(str(i), {})['300p'] = row
                self.__dict__.setdefault('retried', []).append(i)

    _WORDS = re.compile(r'제목|수신|시행|산림|벌채|허가|신고|면적|수량|소재지|수종|사업|귀하|계약|합계|성명|주소')

    def _upright(self, batch, imgs, rows):
        """4.0.21: 옆으로 누운 사진·스캔은 세워서 다시 읽는다(글자 낱말이 확실히 많아질 때만)."""
        score = lambda row: len(self._WORDS.findall(re.sub(r'\s+', '', (row or {}).get('text') or '')))
        for k, i in enumerate(batch):
            if k >= len(rows) or score(rows[k]) >= 3:
                continue
            img = imgs[k]
            size = len(re.sub(r'\s+', '', (rows[k] or {}).get('text') or ''))
            if img.width < img.height * 1.1 and size < 40:
                continue
            turned = [img.rotate(a, expand=True) for a in (90, 270)]
            try:
                again = readers.read_layout(turned)
            finally:
                for t in turned:
                    t.close()
            if len(again) == 2:
                best = max((0, 1), key=lambda n: score(again[n]))
                if score(again[best]) >= score(rows[k]) + 4:
                    rows[k] = again[best]
                    self.__dict__.setdefault('turned', {})[i] = (90, 270)[best]

    def info(self):
        return dict(name=self.name, relativePath=self.relative, size=self.size, sha256=self.sha256, group=self.group,
                    categoryLabel=classify.GROUPS[self.group], subtype=self.subtype, pages=len(self.pages),
                    sheets=list(self.sheets), parcels=[p.display() for p in self.parcels], error=self.error)
