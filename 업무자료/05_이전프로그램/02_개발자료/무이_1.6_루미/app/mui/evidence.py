"""Load one uploaded file: hash, read all pages/sheets, classify and find its parcels."""
import hashlib
import json
from functools import lru_cache
import re
import threading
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
                self.sheets = readers.workbook_sheets(self.path)
                self.text = '\n'.join(str(v[0]) for s in self.sheets.values() for v in s['cells'].values() if isinstance(v[0], str))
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
                    for i, row in zip(batch, rows):
                        if row.get('text'):
                            self.ocr[i] = row['text']
                            self.ocr_layout.setdefault(str(i), {})[str(dpi)] = row
                finally:
                    for img in imgs:
                        img.close()
            self._text_parcels = None
            return bool(self.ocr)

    def info(self):
        return dict(name=self.name, relativePath=self.relative, size=self.size, sha256=self.sha256, group=self.group,
                    categoryLabel=classify.GROUPS[self.group], subtype=self.subtype, pages=len(self.pages),
                    sheets=list(self.sheets), parcels=[p.display() for p in self.parcels], error=self.error)
