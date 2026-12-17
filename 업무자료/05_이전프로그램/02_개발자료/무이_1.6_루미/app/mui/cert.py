"""Certificate (증명서 발급신청서): decide every value from this case's evidence, then fill a vendor sample.

Sources, strongest first:
  1. this case's primary documents (수집허가증, 공급계약서, 계근 자료, 등록증, 사진, 세금계산서, 벌채 공문)
  2. a previous certificate workbook for the same parcel that the user uploaded now (기존 작성자료);
     used only where no primary document shows the item, and compared everywhere else
  3. the company registry (applicant, supplier and collector cells confirmed in original files)
A stored workbook is never linked automatically for certificates.
"""
import io
import re
from pathlib import Path

from PIL import Image

from . import collect_extract as ce
from . import companies, parcel, readers, weigh
from .ledger import Ledger, Source
from .xlsxbook import Book

ROOT = Path(__file__).resolve().parent.parent.parent
SAMPLES = ROOT / '양식원본' / '증명'
PURPOSES = ['수확', '수종갱신', '숲가꾸기', '산지개발', '산림병해충 방제', '도시숲·생활숲·가로수', '산불 피해목', '풍해·수해·설해 피해목', '기타']
DATA_FIRST = 3      # 6.계측증명서, 끝 행은 양식마다 다름


def compact(t):
    return re.sub(r'\s+', '', t or '')


def spaced(name):
    return ' '.join(name) if name and len(name) == 3 else name


def sample_list():
    out = []
    for p in sorted(SAMPLES.glob('*.xlsx')):
        m = re.search(r'-\s*(.+?)\s*샘플', p.stem)
        out.append(dict(id=p.stem, label=(m.group(1) if m else p.stem), path=str(p)))
    return out


def find_sample(vendor_key):
    """The vendor's own certificate sample, if one exists."""
    c = companies.get(vendor_key) or {}
    names = [vendor_key] + c.get('aliases', [])
    for s in sample_list():
        if any(compact(n).replace('㈜', '') in compact(s['label']).replace('㈜', '').replace('(주)', '') for n in names if len(compact(n)) >= 2):
            return s
    return None


# ---------------------------------------------------------------- readers
def read_collect_permit(doc, L):
    """미이용 산림바이오매스 수집 허가증 (scan: text from Windows OCR when available)."""
    for i, t in enumerate(doc.all_page_texts()):
        c = compact(t)
        if '수집' not in c or ('허가증' not in c and '승인' not in c):
            continue
        src = lambda what: Source(doc.name, f'{i + 1}쪽 {what}', sha256=doc.sha256)
        m = re.search(r'수집면적([\d.]+)ha', c)
        if m:
            L.put('collectAreaM2', round(float(m.group(1)) * 10000), '수집면적(㎡)', src('수집면적 ha×10,000'))
        m = re.search(r'벌채면적([\d.]+)ha', c)
        if m:
            L.put('fellingAreaHa', float(m.group(1)), '벌채면적(ha)', src('벌채면적'))
        m = re.search(r'계([\d,]+\.\d+)톤', c)
        if m:
            L.put('approvedTotal', float(m.group(1).replace(',', '')), '수집 허가수량 계(톤)', src('허가수량 계'))
        m = re.search(r'수집기간(20\d\d)\.(\d{1,2})\.(\d{1,2})\.?[~∼-](20\d\d)\.(\d{1,2})\.(\d{1,2})', c)
        if m:
            g = [int(x) for x in m.groups()]
            L.put('approvedPeriod', '%04d.%02d.%02d~%04d.%02d.%02d' % tuple(g), '수집 허가기간', src('수집기간'))
        ds = re.findall(r'(20\d\d)년(\d{1,2})월(\d{1,2})일', c)
        if ds:
            y, mo, d = (int(x) for x in ds[-1])
            L.put('approvalDate', '%04d.%02d.%02d' % (y, mo, d), '미이용 수집 승인일자', src('허가일'))
        m = re.search(r'(산림[가-힣]{1,4}과)[-—–‐](\d{2,6})', c)
        if m:
            L.put('approvalNo', f'{m.group(1)}-{m.group(2)}', '미이용 수집 승인번호', src('시행번호'))
        m = re.search(r'(수확|수종갱신|숲가꾸기|산지개발|피해목|방제)벌채?', c)
        if m:
            L.put('purposeText', m.group(1), '벌채목적', src('벌채목적'))
        m = re.search(r'(모두베기|골라베기|모수작업|왜림작업|솎아베기|산물수집|수확벌채)', c)
        if m:
            L.put('workType', m.group(1), '작업종', src('작업종'))
        m = re.search(r'([가-힣]{2,3}(?:군|시))수?$', c) or re.search(r'([가-힣]{1,2})실군', c)
        for mm in re.finditer(r'([가-힣]{2,3}(?:군|시))(?:수|장)', c):
            from .regions import SIGUN
            if mm.group(1) in SIGUN:
                L.put('authority', mm.group(1), '자치단체/국유림관리소', src('허가기관'))
        m = re.search(r'임산물소재지(.+?)벌채면적', c)
        if m:
            p = parcel.parse(m.group(1))
            if p:
                L.put('permitParcel', p.display(), '허가증 소재지', src('임산물 소재지'))
        m = re.search(r'소나무외([\d,]+\.\d+)', c)
        if m:
            L.put('approvedSpeciesText', '소나무 외', '허가증 수종', src('허가수량 수종'))
        return True
    return False


def read_contract_text(doc, L):
    text = '\n'.join(doc.all_page_texts())
    t = re.sub(r'[ \t\u3000]+', ' ', text)
    if not compact(t):
        return False
    src = lambda what: Source(doc.name, what, sha256=doc.sha256)
    m = re.search(r'허\s*가\s*번\s*호\s*:?\s*(산림[가-힣]{1,4}과)\s*[-—–‐]\s*(\d{2,6})(?!\d)', t)
    if m:
        L.put('approvalNo', f'{m.group(1)}-{m.group(2)}', '미이용 수집 승인번호', src('계약서 2. 허가번호'))
    m = re.search(r'면\s*적\s*\(ha\)\s*예정수량\s*\(ton\)\s*\n?\s*([\d.]+)\s+([\d,]+\.\d+)', t)
    if m:
        L.put('contractAreaHa', float(m.group(1)), '계약서 면적(ha)', src('계약서 면적'))
        L.put('approvedTotal', float(m.group(2).replace(',', '')), '수집 허가수량 계(톤)', src('계약서 예정수량(ton)'))
    m = re.search(r'계\s*약\s*일\s*자\s*:?[ ]*(20\d\d[.\-]\s*\d{1,2}[.\-]\s*\d{1,2}|\d{6})', t)
    if m:
        L.put('contractDate', m.group(1), '계약일자', src('계약서 3. 계약일자'))
    else:
        L.note(f'{doc.name}: 계약일자 칸이 비어 있습니다(원본 그대로).', '계약서')
    return True


LABELS = {  # previous certificate workbook: label in B/G/R/T -> value cell to the right
    'authority': (r'자치단체', 'D'), 'permitNo': (r'허가\(신고\)또는매각·?산림사업번호', 'D'),
    'permitDate': (r'허가\(신고\)또는매각·?산림사업일자', 'I'), 'holder': (r'수허가자또는매수자', 'D'),
    'workType': (r'작업종', 'D'), 'speciesText': (r'^수종$', 'I'), 'fellingCount': (r'본수\(본\)', 'I'),
    'approvalNo': (r'미이용수집승인번호', 'S'), 'approvalDate': (r'미이용수집승인일자', 'S'),
    'collectAreaM2': (r'수집면적\(m2\)', 'U'), 'writtenDate': None,
}


def read_baseline(doc):
    """Values of a previously written certificate workbook (sheet 1.발급신청서), with their cells."""
    sh = (doc.sheets or {}).get('1.발급신청서')
    if not sh:
        return {}
    cells = sh['cells']
    out = {}
    by_row = {}
    for ref, (v, f) in cells.items():
        m = re.match(r'([A-Z]+)(\d+)', ref)
        by_row.setdefault(int(m.group(2)), {})[m.group(1)] = v
    for key, spec in LABELS.items():
        if not spec:
            continue
        pat, vcol = spec
        for r, row in sorted(by_row.items()):
            hit = any(isinstance(row.get(lc), str) and re.search(pat, compact(row.get(lc))) for lc in ('B', 'G', 'R', 'T'))
            if hit and row.get(vcol) not in (None, ''):
                out[key] = (row[vcol], f'1.발급신청서!{vcol}{r}')
                break
    for r, row in sorted(by_row.items()):
        if row.get('M') and compact(str(row.get('M'))) == '무게톤':
            out['plannedConifer'] = (row.get('O'), f'1.발급신청서!O{r}')
            out['plannedBroadleaf'] = (row.get('P'), f'1.발급신청서!P{r}')
        a = row.get('A')
        if isinstance(a, str) and re.fullmatch(r'\s*20\d\d\s*년\s*\d{0,2}\s*월\s*\d{0,2}\s*일\s*', a):
            out['writtenDate'] = (a, f'1.발급신청서!A{r}')
        d = row.get('D')
        if isinstance(d, str) and '[' in d and '√' in d and r < 20:
            out.setdefault('purposeMarks', (d, f'1.발급신청서!D{r}'))
    return out


def page_image(path, index=0, dpi=170):
    img = readers.render_page(path, index, dpi)
    return readers.image_bytes(img)


def pdf_photos(path, min_pt=60, dpi=200):
    """Photos of a photo-sheet PDF: image objects merged into regions (strips join), cropped from the rendered page."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw
    out = []
    pdf = pdfium.PdfDocument(str(path))
    for pi in range(len(pdf)):
        page = pdf[pi]
        w, h = page.get_size()
        boxes = []
        for obj in page.get_objects():
            if obj.type == raw.FPDF_PAGEOBJ_IMAGE:
                l, b, r, t = obj.get_bounds()
                boxes.append([l, b, r, t])
        merged = True
        while merged:
            merged = False
            for i in range(len(boxes)):
                for j in range(i + 1, len(boxes)):
                    A, B = boxes[i], boxes[j]
                    if A[0] <= B[2] + 2 and B[0] <= A[2] + 2 and A[1] <= B[3] + 2 and B[1] <= A[3] + 2:
                        boxes[i] = [min(A[0], B[0]), min(A[1], B[1]), max(A[2], B[2]), max(A[3], B[3])]
                        boxes.pop(j)
                        merged = True
                        break
                if merged:
                    break
        boxes = [x for x in boxes if x[2] - x[0] >= min_pt and x[3] - x[1] >= min_pt and (x[2] - x[0]) < w * 0.98]
        if not boxes:
            continue
        img = page.render(scale=dpi / 72).to_pil().convert('RGB')
        k = dpi / 72
        boxes.sort(key=lambda x: (-x[3], x[0]))
        for l, b, r, t in boxes:
            out.append((img.crop((int(l * k), int((h - t) * k), int(r * k), int((h - b) * k))), pi))
    return out


# ---------------------------------------------------------------- the case
class CertCase:
    def __init__(self, docs, options, target_parcel, vendor, applicant_key, sample_path, ledger=None):
        self.docs = docs
        self.options = options or {}
        self.parcel = target_parcel
        self.vendor = vendor
        self.applicant = applicant_key or companies.FOREST
        self.sample = Path(sample_path)
        self.L = ledger or Ledger()
        self.rows = []
        self.baseline = {}
        self.baseline_doc = None
        self.checks = []
        self.blocking = []        # 이대로는 제출할 수 없는 문제(계측증명서 줄 초과 등)

    def scoped(self, *groups):
        return [d for d in self.docs if d.in_scope and d.group in groups]

    # ------------------------------------------------------------ read
    def read(self):
        L = self.L
        for d in self.scoped('permit'):
            d.run_ocr()
            if d.subtype == 'collect_permit' or '수집' in d.name and '허가' in d.name:
                if not read_collect_permit(d, L):
                    L.note(f'{d.name}: 스캔본이라 글자를 읽지 못했습니다(Windows OCR에서 다시 판독). 승인일자·허가수량 등은 이 파일 원본을 보고 확인하세요.', '판독')
            else:
                ce.read_permit(d, L, None)
        for d in self.scoped('contract'):
            if d.suffix == '.pdf':
                d.run_ocr()
                read_contract_text(d, L)
        for d in self.scoped('design'):
            try:
                ce.read_design(d, L)
            except Exception as e:
                L.note(f'{d.name} 판독 실패: {e}', '판독')
        rows = []
        for d in self.scoped('weigh'):
            r, notes = weigh.read_sheets(d)
            rows.extend(r)
            for n in notes:
                L.note(n, '계근')
            if not notes:
                self.blocking.append(f'{d.name}에서 계근 머리행을 찾지 못했습니다. 계량일자·차량번호·실중량(kg)·소재지를 확인하세요.')
        vendor_info = companies.get(self.vendor) or {}
        names = [self.vendor, vendor_info.get('short'), vendor_info.get('label'),
                 companies.value(self.vendor, 'contract', 'collectorCompany'), *vendor_info.get('aliases', [])]
        keep, other, dup = weigh.select(rows, self.parcel, names)
        self.rows = keep
        for reason in ('다른 소재지', '다른 납품업체'):
            excluded = [r for r in other if r.get('_excluded') == reason]
            if excluded:
                r = excluded[0]
                L.note(f'{reason} 전표 {len(excluded)}건 제외. 예시 {r["file"]} · {r["sheet"]} {r["row"]}행', '계근')
        pending = [r for r in other if not r.get('_excluded')]
        if pending:
            for r in pending:
                L.note(f'{r["file"]} · {r["sheet"]} {r["row"]}행은 합산 보류. {r["_review"]}', '계근')
            self.blocking.append(f'계근 {len(pending)}건 합산 보류. 입력근거 검토표에서 해당 파일과 행을 확인하세요.')
        if dup:
            L.note(f'날짜·차량·시간·실중량·전표번호가 겹친 계근행 {len(dup)}건은 한 번만 합산했습니다.', '계근')
        if keep:
            kg = weigh.total_kg(keep)
            L.put('weighTotalKg', kg, '계근 실중량 합계(kg)', Source(', '.join(sorted({r['file'] for r in keep})), f'{len(keep)}건 합산'), status='계산')
            L.put('weighCount', len(keep), '계근 차량대수', Source('계근 자료', '중복 제외'), status='계산')
            a, b = weigh.period(keep)
            L.put('periodStart', a, '수집기간 시작(계근 첫날)', Source('계근 자료', '최소 계량일자'), status='계산')
            L.put('periodEnd', b, '수집기간 끝(계근 마지막날)', Source('계근 자료', '최대 계량일자'), status='계산')
        else:
            L.missing('weighTotalKg', '계근 실중량', '이 필지의 계근 자료(엑셀: 계량일자·차량번호·실중량·소재지)를 올리세요.')
            self.blocking.append('선택한 현장과 업체에 해당하는 유효한 계근 전표가 없습니다.')
        for d in self.scoped('baseline'):
            if d.sheets and '1.발급신청서' in d.sheets:
                b = read_baseline(d)
                site = None
                for ref, (v, f) in d.sheets['1.발급신청서']['cells'].items():
                    if isinstance(v, str) and parcel.parse(v) and parcel.same(parcel.parse(v), self.parcel):
                        site = v
                        break
                if site or any(parcel.same(p, self.parcel) for p in d.parcels):
                    self.baseline, self.baseline_doc = b, d
                    break

    # ------------------------------------------------------------ decide
    def from_baseline(self, key, label, transform=None, primary_ok=True):
        """Use the uploaded previous certificate only where primary evidence is silent; otherwise compare."""
        if key not in self.baseline:
            return
        v, cell = self.baseline[key]
        if v in (None, ''):
            return
        vv = transform(v) if transform else v
        src = Source(self.baseline_doc.name, cell, sha256=self.baseline_doc.sha256)
        f = self.L.facts.get(key)
        if f is not None and f.value is not None and f.status not in ('미확인',):
            same = (abs(float(f.value) - float(vv)) < 1e-6) if isinstance(f.value, (int, float)) and isinstance(vv, (int, float)) \
                else parcel.short_province(compact(str(f.value))) == parcel.short_province(compact(str(vv)))
            if same:
                f.sources.append(src)
            else:
                f.alternatives.append((vv, src))
                self.L.note(f'{label}: 현장 원본 ‘{f.value}’ / 기존 작성본 {cell} ‘{vv}’ — 원본 값을 썼습니다.', '대조')
            return
        self.L.put(key, vv, label, src, status='기존작성본',
                   note='이번에 올린 기존 증명 작성본 값입니다. 이 항목을 보여주는 원본 서류는 이번 첨부에 없습니다.')

    def decide(self):
        L = self.L
        L.put('site', self.parcel.display(), '임산물 소재지', Source('이번 첨부 파일', '필지 판정'))
        b = self.from_baseline
        dot = lambda v: str(v).replace('-', '.')[:10] if not hasattr(v, 'strftime') else v.strftime('%Y.%m.%d')
        b('authority', '자치단체/국유림관리소', lambda v: compact(v))
        b('permitNo', '벌채 허가(신고)번호')
        if L.get('permitDate') and '-' in str(L.get('permitDate')):
            L.facts['permitDate'].value = dot(L.get('permitDate'))
        b('permitDate', '벌채 허가(신고)일자', dot)
        b('holder', '수허가자 또는 매수자', lambda v: compact(v))
        b('workType', '작업종')
        b('speciesText', '수종')
        if not L.get('speciesText') and L.get('approvedSpeciesText'):
            L.put('speciesText', L.get('approvedSpeciesText'), '수종', L.facts['approvedSpeciesText'].sources[0])
        b('fellingCount', '본수', lambda v: int(float(v)) if str(v).replace('.', '').isdigit() else v)
        b('approvalNo', '미이용 수집 승인번호')
        b('approvalDate', '미이용 수집 승인일자', dot)
        b('collectAreaM2', '수집면적(㎡)', lambda v: int(float(v)))
        # purpose
        if L.get('purposeText'):
            p = L.get('purposeText')
            L.put('purpose', next((x for x in PURPOSES if x.startswith(p[:2])), p), '벌채목적', L.facts['purposeText'].sources[0])
        if 'purposeMarks' in self.baseline:
            v, cell = self.baseline['purposeMarks']
            labs = re.findall(r'\[\s*√\s*\]\s*([^\[\]]+)', v)
            if len(labs) == 1:
                b2 = compact(labs[0])
                if L.get('purpose') and compact(L.get('purpose')) != b2:
                    L.note(f'벌채목적: 허가증 ‘{L.get("purpose")}’ / 기존 작성본 ‘{b2}’', '대조')
                elif not L.get('purpose'):
                    L.put('purpose', b2, '벌채목적', Source(self.baseline_doc.name, cell), status='기존작성본')
        # planned (approved) quantity: total from 허가증/계약서, conifer/broadleaf split needs a source
        total = L.get('approvedTotal')
        bc, bb = self.baseline.get('plannedConifer', (None, ''))[0], self.baseline.get('plannedBroadleaf', (None, ''))[0]
        if isinstance(bc, (int, float)) and isinstance(bb, (int, float)):
            src = Source(self.baseline_doc.name, f"{self.baseline['plannedConifer'][1]}, {self.baseline['plannedBroadleaf'][1]}")
            if total is None or abs(bc + bb - total) < 0.005:
                L.put('plannedConifer', bc, '수집예정량 침엽수(톤)', src, status='기존작성본',
                      note='침엽수·활엽수 구분은 허가증에 없고(‘소나무외’ 합계만 기재) 기존 작성본 값입니다. 합계는 허가증·계약서와 같습니다.' if total else '')
                L.put('plannedBroadleaf', bb, '수집예정량 활엽수(톤)', src, status='기존작성본')
            else:
                L.note(f'기존 작성본 수집예정량 {bc}+{bb}={bc + bb:.2f}톤이 허가수량 {total:.2f}톤과 달라 쓰지 않았습니다.', '대조')
        if L.get('plannedConifer') is None:
            need = (f'허가수량 합계 {total:.2f}톤은 확인했지만 침엽수·활엽수 나눔 근거가 없습니다. 수종별 허가수량이 적힌 허가증 쪽을 올리세요.'
                    if total else '미이용 산림바이오매스 수집 허가증(허가수량 칸)을 올리세요.')
            L.missing('plannedConifer', '수집예정량 침엽수(톤)', need)
            L.missing('plannedBroadleaf', '수집예정량 활엽수(톤)', need)
        if total is None and L.get('plannedConifer') is not None:
            L.put('approvedTotal', round(L.get('plannedConifer') + L.get('plannedBroadleaf'), 2), '수집 허가수량 계(톤)',
                  Source('계산', '침엽수+활엽수'), status='계산')
        if not L.get('approvalDate'):
            L.missing('approvalDate', '미이용 수집 승인일자', '수집 허가증 하단의 허가 일자(또는 승인 공문 시행일)를 확인하세요. 스캔본이라 이 PC에서 글자를 읽지 못했습니다.')
        if not L.get('approvalNo'):
            L.missing('approvalNo', '미이용 수집 승인번호', '수집 승인 공문의 시행번호(예: 산림녹지과-0000)가 보이는 쪽을 올리세요.')
        for key, lab in [('authority', '자치단체'), ('permitNo', '벌채 허가(신고)번호'), ('permitDate', '벌채 허가(신고)일자'),
                         ('holder', '수허가자 또는 매수자'), ('fellingCount', '본수'), ('collectAreaM2', '수집면적(㎡)')]:
            if not L.get(key):
                L.missing(key, lab, '벌채 허가(신고) 공문·신고수리증 또는 수집 허가증에서 확인하세요.')
        if self.baseline.get('writtenDate'):
            b('writtenDate', '신청서 작성일')
        # quantity checks
        kg = L.get('weighTotalKg')
        if kg and total:
            t = kg / 1000
            self.checks += [('계근 합계', f'{t:,.2f}톤', f'{L.get("weighCount")}건 · 중복 제외'),
                            ('허가수량(수집예정량)', f'{total:,.2f}톤', '수집 허가증·계약서'),
                            ('차이', f'{t - total:+,.2f}톤 ({(t / total - 1) * 100:+.2f}%)', '계근 합계 − 허가수량'),
                            ('최대 인증가능톤수(허가×1.3)', f'{total * 1.3:,.2f}톤', '양식 O9 산식')]
            L.note(f'계근 합계 {t:,.2f}톤은 허가수량 {total:,.2f}톤보다 {t - total:+,.2f}톤입니다. 최대 인증가능 {total * 1.3:,.2f}톤 '
                   f'{"이내" if t <= total * 1.3 + 1e-9 else "초과"}이며, 발급 여부와 인정량은 기관이 정합니다(이 프로그램은 발급을 확정하지 않습니다).', '검산')
        self.checks.append(('계근 건수', str(L.get('weighCount') or 0), '같은 날짜·차량·시간·실중량·전표번호는 한 번만'))

    # ------------------------------------------------------------ write
    def write(self, out_path):
        L = self.L
        book = Book(str(self.sample))
        a = book['1.발급신청서']
        m = book['6.계측증명서']

        def put(sheet, ref, value, key=None, formula=None):
            if value is None and formula is None:
                return
            r = sheet.set(ref, value, formula=formula)
            if key:
                if key not in L.facts:
                    L.put(key, value, key, Source('양식 작성 규칙', f'{sheet.name}!{r}'), status='계산')
                L.target(key, f'{sheet.name}!{r}')

        rows = self.label_rows(a)
        # applicant
        ak = self.applicant
        name = companies.value(ak, 'cert', 'certApplicant') or companies.value(ak, 'collect', 'applicant')
        phone = companies.value(ak, 'cert', 'certPhone') or companies.value(ak, 'collect', 'phone')
        addr = companies.value(ak, 'cert', 'certAddress') or companies.value(ak, 'collect', 'address')
        for key, lab, val in [('applicantName', '신청자 성명(업체명)', name), ('applicantPhone', '신청자 전화번호', phone), ('applicantAddress', '신청자 주소', addr)]:
            if val:
                L.put(key, val, lab, Source(companies.source(ak, 'cert', key.replace('applicant', 'cert').replace('Name', 'Applicant')) or '회사 원장'), status='회사원장')
            else:
                L.missing(key, lab, f'{ak} 명의 증명 신청서 원본 칸이 없습니다.')
        r = rows.get('applicant')
        if r:
            for col, key in (('D', 'applicantName'), ('I', 'applicantPhone')):
                if L.get(key):
                    put(a, f'{col}{r}', L.get(key), key)
                else:
                    a.set(f'{col}{r}', None)
            if L.get('applicantAddress'):
                put(a, f'D{r + 1}', L.get('applicantAddress'), 'applicantAddress')
            else:
                a.set(f'D{r + 1}', None)
        # felling permit info
        for rk, col, key, tf in [('authority', 'D', 'authority', spaced), ('permitNo', 'D', 'permitNo', None), ('permitNo', 'I', 'permitDate', None),
                                 ('holder', 'D', 'holder', spaced), ('workType', 'D', 'workType', None), ('workType', 'I', 'speciesText', None),
                                 ('area', 'I', 'fellingCount', None)]:
            r = rows.get(rk)
            if not r:
                continue
            v = L.get(key)
            if v is None:
                a.set(f'{col}{r}', None)
            else:
                put(a, f'{col}{r}', tf(v) if tf else v, key)
        r = rows.get('purpose')
        if r:
            p = L.get('purpose')
            for k in range(3):
                t = a.read(f'D{r + k}')[0] or ''
                t = re.sub(r'\[\s*√?\s*\]', '[   ]', t)
                if p:
                    pat = re.compile(r'\[\s*\]\s*(' + r'\s*'.join(re.escape(ch) for ch in compact(p).replace('·', 'ㆍ')) + ')')
                    t2 = pat.sub(lambda mm: '[ √] ' + mm.group(1), t, count=1)
                    if t2 == t:
                        pat = re.compile(r'\[\s*\]\s*(' + r'\s*'.join(re.escape(ch) for ch in compact(p)) + ')')
                        t2 = pat.sub(lambda mm: '[ √] ' + mm.group(1), t, count=1)
                    t = t2
                put(a, f'D{r + k}', t)
            if p:
                L.target('purpose', f'1.발급신청서!D{r}:D{r + 2}')
        # helper area (M~V): planned quantity, approval no/date, site, area
        hr = self.helper_rows(a)
        if hr.get('weight'):
            for col, key in (('O', 'plannedConifer'), ('P', 'plannedBroadleaf')):
                v = L.get(key)
                if v is None:
                    a.set(f'{col}{hr["weight"]}', None)
                else:
                    put(a, f'{col}{hr["weight"]}', v, key)
        for hk, key in (('approvalNo', 'approvalNo'), ('approvalDate', 'approvalDate')):
            if hr.get(hk):
                v = L.get(key)
                if v is None:
                    a.set(f'S{hr[hk]}', None)
                else:
                    put(a, f'S{hr[hk]}', v, key)
        if hr.get('site'):
            put(a, f'U{hr["site"]}', L.get('site'), 'site')
        if hr.get('area'):
            v = L.get('collectAreaM2')
            if v is None:
                a.set(f'U{hr["area"]}', None)
            else:
                put(a, f'U{hr["area"]}', v, 'collectAreaM2')
        if hr.get('purpose') and L.get('purpose'):
            put(a, f'U{hr["purpose"]}', L.get('purpose'))
        # supplier (공급처): 포레스트 by default
        r = rows.get('supplier')
        sk = companies.FOREST
        if r:
            for col, field in (('D', 'supplyCompany'), ('H', 'supplyRepresentative'), ('J', 'supplyPhone')):
                v = companies.value(sk, 'cert', field)
                if v:
                    put(a, f'{col}{r}', v, 'supply.' + field)
                    L.facts['supply.' + field].status = '회사원장'
                    L.facts['supply.' + field].label = '공급처 ' + {'supplyCompany': '업체명', 'supplyRepresentative': '대표자', 'supplyPhone': '전화번호'}[field]
        # written date
        r = rows.get('date')
        if r:
            v = L.get('writtenDate')
            put(a, f'A{r}', v if v else '        년        월        일')
            if not v:
                L.missing('writtenDate', '신청서 작성일', '제출하는 날짜를 적으세요(새 날짜를 만들어 넣지 않았습니다).')
        # weighing certificate rows
        period_row = self._weigh_sheet(m)
        # approval period in the form: dates of the first and last weighing
        for key, cell in (('periodStart', f'D{period_row}'), ('periodEnd', f'G{period_row}')):
            v = L.get(key)
            m.set(cell, v)   # also clear sample dates when no tickets qualify
            if v:
                L.target(key, f'6.계측증명서!{cell}')
        if self.rows:
            L.note(f'계측증명서 D{period_row}·G{period_row}에 유효 전표의 첫날과 마지막 날을 입력했습니다.', '양식')
        # contract, registrations, tax invoice, photos, seals
        self._contract(book)
        self._registrations(book)
        self._tax(book)
        self._photos(book)
        self._seals(book)
        for sn in ('1.발급신청서', '2.공급계약서', '3.원목생산업', '3-1.제재업', '4.세금계산서', '5.사진대지', '6.계측증명서'):
            if book.has_sheet(sn):
                book[sn].fit_one_page()
        book.set_active('1.발급신청서')
        book.recalc()
        book.force_full_calc()
        book.drop_calc_chain()
        book.save(str(out_path))
        return out_path

    # ------------------------------------------------------------ layout helpers
    @staticmethod
    def label_rows(a):
        out = {}
        for r in range(1, 45):
            b = compact(str(a.read(f'B{r}')[0] or ''))
            aa = compact(str(a.read(f'A{r}')[0] or ''))
            if b.startswith('성명(업체명)'):
                out['applicant'] = r
            elif b.startswith('자치단체'):
                out['authority'] = r
            elif b.startswith('허가(신고)또는'):
                out['permitNo'] = r
            elif b.startswith('수허가자'):
                out['holder'] = r
            elif b.startswith('벌채목적'):
                out['purpose'] = r
            elif b.startswith('작업종'):
                out['workType'] = r
            elif b.startswith('수집면적'):
                out['area'] = r
            elif b.startswith('공급처'):
                out['supplier'] = r + 1
            if re.fullmatch(r'20\d\d년\d*월\d*일', aa) or (re.fullmatch(r'년월일', aa)):
                out['date'] = r
        return out

    @staticmethod
    def helper_rows(a):
        out = {}
        for r in range(1, 20):
            mm = compact(str(a.read(f'M{r}')[0] or ''))
            rr = compact(str(a.read(f'R{r}')[0] or ''))
            tt = compact(str(a.read(f'T{r}')[0] or ''))
            if mm == '무게톤':
                out['weight'] = r
            if rr.startswith('미이용수집승인번호'):
                out['approvalNo'] = r
            if rr.startswith('미이용수집승인일자'):
                out['approvalDate'] = r
            if tt == '소재지':
                out['site'] = r
            if tt.startswith('수집면적'):
                out['area'] = r
            if tt == '벌채목적':
                out['purpose'] = r
        return out

    def _weigh_sheet(self, m):
        L = self.L
        cols = ['seq', 'date', 'code', 'vehicle', 't1', 't2', 'w1', 'w2', 'loss', 'net', 'site', 'vendor', 'cat1', 'cat2', 'item']
        rows = self.rows
        # The 13 supplied templates have 95, 132, 138 or 145 detail rows.
        # Identify the detail block from the actual kg total before moving any cells.
        for ref in m.cells():
            if not re.fullmatch(r'D\d+', ref):
                continue
            formula = compact(m.read(ref)[1]).upper().replace('$', '')
            match = re.fullmatch(r'SUM\(J3:J(\d+)\)', formula)
            if match:
                last = int(match.group(1))
                if last >= DATA_FIRST and int(ref[1:]) == last + 2:
                    break
        else:
            raise ValueError('6.계측증명서 실중량 합계식을 확인하세요. J3부터 시작하는 원본 양식이 필요합니다.')
        cap = last - DATA_FIRST + 1
        if len(rows) > cap:
            extra = len(rows) - cap
            m.insert_rows(last, extra)
            for index in range(last, last + extra):
                m.clone_row_format(last - 1, index)
            last += extra
            L.note(f'전표 {len(rows)}건을 모두 넣기 위해 양식 {cap}줄에 {extra}줄을 추가했습니다. 인쇄 배율을 확인하세요.', '계근')
            cap = len(rows)
        for i in range(cap):
            r = DATA_FIRST + i
            if i >= len(rows):
                for k in range(15):
                    ref = f'{weigh.col(k + 1)}{r}'
                    if m.read(ref) != (None, None):
                        m.set(ref, None)
                continue
            rec = dict(rows[i], seq=i + 1)
            for k, f in enumerate(cols):
                v = rec.get(f)
                if isinstance(v, float) and v.is_integer():
                    v = int(v)
                m.set(f'{weigh.col(k + 1)}{r}', v if v not in ('',) else None)
        if rows:
            end = DATA_FIRST + len(rows) - 1
            m.hide_rows(DATA_FIRST, end, hidden=False)
            L.target('weighTotalKg', f'6.계측증명서!A{DATA_FIRST}:O{end}')
        if len(rows) < cap:
            m.hide_rows(DATA_FIRST + len(rows), last)
        return last + 4

    def _contract(self, book):
        L = self.L
        if not book.has_sheet('2.공급계약서'):
            return
        c = book['2.공급계약서']
        vk = self.vendor
        collector = companies.value(vk, 'contract', 'collectorCompany') if vk else None
        if collector:
            c.set('P1', collector)
            L.put('collector', collector, '공급계약서 수집자', Source(companies.source(vk, 'contract', 'collectorCompany') or '회사 원장'), status='회사원장')
            L.target('collector', '2.공급계약서!P1')
            self._ensure_trader(book, vk)
        else:
            c.set('P1', None)
            L.missing('collector', '공급계약서 수집자', '수집자(현장 업체)의 상호·사업자번호·주소·대표가 확인된 원본이 없습니다.')
        c.set('P2', None)
        # helper cells kept as array formulas over two cells ($U$7:$V$7): same value as a plain formula on the first cell
        for r in range(1, 12):
            for col in 'PQRS':
                ref = f'{col}{r}'
                if c.formula_type(ref) == 'array':
                    f = c.tree.find('.//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}c[@r="%s"]/{http://schemas.openxmlformats.org/spreadsheetml/2006/main}f' % ref)
                    text = f.text or ''
                    span = f.get('ref', ref)
                    plain = re.sub(r"(\$?[A-Z]{1,3}\$?\d+):\$?[A-Z]{1,3}\$?\d+", r"\1", text)
                    c.set(ref, None, formula='=' + plain, exact=True)
                    if ':' in span:
                        a0, a1 = span.split(':')
                        for cc in range(ord(a0[0]) + 1, ord(a1[0]) + 1):
                            c.set(f'{chr(cc)}{r}', None, exact=True)
        # the 7.거래처 lookups point at an external copy ('[1]7.거래처'); use the sheet inside this workbook
        for r in range(30, 50):
            for col in 'F':
                v, f = c.read(f'{col}{r}')
                if f and '[1]7.거래처' in f:
                    c.set(f'{col}{r}', None, formula=f.replace("'[1]7.거래처'", "'7.거래처'"))
                elif f and 'VLOOKUP($P$1,,1' in f:
                    c.set(f'{col}{r}', None)
        sk = companies.FOREST
        for ref, field in (('F39', 'supplyContractCompany'), ('F40', 'supplyReg'), ('F41', 'supplyAddress'), ('F42', 'supplyContractRepresentative')):
            v = companies.value(sk, 'cert', field)
            if v and c.read(ref)[0] is not None:
                c.set(ref, v)
        L.note('공급계약서: 조항은 원본 그대로 두고 수집자·공급처만 넣었습니다. 계약일자 칸은 양식 수식(=수집 승인일자) 그대로이며, '
               '서명·날인은 새 양식에 넣지 않았습니다. 서명된 계약서는 첨부원본으로 함께 제출합니다.', '계약서')
        # signed evidence vs new form: remove the sample's contract seals
        pics = book.pictures('2.공급계약서')
        for p in sorted(pics, key=lambda p: -p['index']):
            book.remove_picture('2.공급계약서', p['index'])
        signed = [d.name for d in self.scoped('contract')]
        if signed:
            L.put('contractSigned', ', '.join(signed), '서명된 공급계약서(첨부원본)', Source(signed[0], '이번 첨부'))
        else:
            L.missing('contractSigned', '서명된 공급계약서', '수집자·공급처가 서명·날인한 공급계약서 사본을 올리세요.')

    def _ensure_trader(self, book, vk):
        if not book.has_sheet('7.거래처'):
            return
        t = book['7.거래처']
        name = companies.value(vk, 'contract', 'collectorCompany')
        last = 1
        for r in range(2, 200):
            v = t.read(f'B{r}')[0]
            if v is not None or t.read(f'C{r}')[0] is not None:
                last = r
            if v and compact(str(v)) == compact(name):
                return
        r = last + 1
        for col, field in (('B', 'collectorCompany'), ('C', 'collectorReg'), ('D', 'collectorAddress'), ('E', 'collectorRep')):
            t.set(f'{col}{r}', companies.value(vk, 'contract', field))
        self.L.note(f'7.거래처에 {name}이(가) 없어 {r}행에 회사 원장 값으로 추가했습니다.', '계약서')

    def _registrations(self, book):
        L = self.L
        jobs = [('3.원목생산업', 'register_log', self.vendor, '수집자 원목생산업 등록증'),
                ('3-1.제재업', 'register_saw', companies.FOREST, '공급처 제재업 등록증')]
        for sheet, kind, ck, label in jobs:
            if not book.has_sheet(sheet):
                continue
            pics = book.pictures(sheet)
            src = None
            for d in self.docs:
                if d.in_scope and d.subtype == kind and d.suffix in ('.pdf', '.jpg', '.jpeg', '.png'):
                    hits = companies.find(d.name + ' ' + (d.relative or '') + ' ' + (d.text or ''))
                    if not hits or ck in hits:
                        src = (d.path, d.name, '이번 첨부', d.suffix)
                        break
            if not src and ck:
                doc = companies.document(ck, kind)
                if doc:
                    src = (doc['path'], doc['title'], '서식근거', '.pdf')
            if src and pics:
                if src[3] == '.pdf':
                    data, size = page_image(src[0])
                else:
                    data, size = readers.image_bytes(Image.open(src[0]))
                book.set_picture(sheet, pics[0]['index'], data, 'jpeg', size=pics[0]['ext'], fit=size)
                L.put('reg.' + kind, src[1], label, Source(src[1], '1쪽'), status='확인' if src[2] == '이번 첨부' else '서식근거')
                L.target('reg.' + kind, sheet)
                setattr(self, 'basis_' + kind, src)
            else:
                for p in sorted(pics, key=lambda p: -p['index']):
                    book.remove_picture(sheet, p['index'])
                L.missing('reg.' + kind, label, f'{label} 사본(PDF·이미지)을 올리세요.')

    def _tax(self, book):
        L = self.L
        if not book.has_sheet('4.세금계산서'):
            return
        t = book['4.세금계산서']
        imgs = []
        for d in self.scoped('tax'):
            if d.suffix in ('.jpg', '.jpeg', '.png'):
                im = Image.open(d.path)
                imgs.append((im, d.name))
            elif d.suffix == '.pdf':
                for i in range(len(d.pages) or 1):
                    imgs.append((readers.render_page(d.path, i, 170), f'{d.name} {i + 1}쪽'))
        name = L.get('applicantName')
        if name:
            t.set('B6', self._short_applicant())
        if not imgs:
            L.missing('taxInvoice', '전자세금계산서', '이 필지 물량의 전자세금계산서(이미지·PDF)를 올리세요.')
            return
        im, nm = imgs[0]
        data, size = readers.image_bytes(im)
        box_w = sum(t.col_emu(c) for c in range(1, 9))
        box_h = sum(t.row_emu(r) for r in (3, 4, 5))
        sc = min(box_w / size[0], box_h / size[1])
        cx, cy = int(size[0] * sc), int(size[1] * sc)
        book.add_picture('4.세금계산서', data, 'jpeg', 0, 2, cx, cy, col_off=max(0, (box_w - cx) // 2), name='전자세금계산서')
        L.put('taxInvoice', ', '.join(n for _, n in imgs), '전자세금계산서', Source(nm, '이미지'))
        L.target('taxInvoice', '4.세금계산서!A3')
        if len(imgs) > 1:
            L.note(f'세금계산서 {len(imgs)}장 중 첫 장만 시트에 넣었습니다. 나머지는 첨부원본에 있습니다.', '세금계산서')

    def _short_applicant(self):
        ak = self.applicant
        comp = companies.value(ak, 'cert', 'supplyCompany') if ak == companies.FOREST else (companies.get(ak) or {}).get('short')
        rep = companies.value(ak, 'cert', 'certRepresentative') if ak == companies.FOREST else companies.value(ak, 'contract', 'collectorRep')
        return ' '.join(x for x in (comp, rep) if x)

    def _photos(self, book):
        L = self.L
        if not book.has_sheet('5.사진대지'):
            return
        s = book['5.사진대지']
        photos = []
        for d in self.scoped('photo'):
            if d.suffix == '.pdf':
                try:
                    photos.extend((im, f'{d.name} {pi + 1}쪽') for im, pi in pdf_photos(d.path))
                except Exception as e:
                    L.note(f'{d.name} 사진 추출 실패: {e}', '사진')
            elif d.suffix in ('.jpg', '.jpeg', '.png'):
                photos.append((Image.open(d.path).convert('RGB'), d.name))
        slots = [r for r in range(3, 40) if (s.row_emu(r) > 150 * 12700)]
        if not photos:
            L.missing('photos', '현장사진(반출 전·후)', '반출 전·후 현장사진(사진대지 PDF 또는 사진 파일)을 올리세요.')
            return
        box_w = sum(s.col_emu(c) for c in range(1, 9))
        used = []
        for r, (im, nm) in zip(slots, photos):
            data, size = readers.image_bytes(im)
            box_h = s.row_emu(r) - 2 * 38100
            sc = min((box_w - 2 * 38100) / size[0], box_h / size[1])
            cx, cy = int(size[0] * sc), int(size[1] * sc)
            book.add_picture('5.사진대지', data, 'jpeg', 0, r - 1, cx, cy, col_off=max(0, (box_w - cx) // 2), row_off=38100, name='현장사진')
            used.append(nm)
        for r in slots[len(used):]:
            s.hide_rows(r, r + 2)       # an unused photo slot and its two caption rows
        L.put('photos', f'{len(used)}장', '현장사진', Source(', '.join(sorted(set(used))), '사진 추출'))
        L.target('photos', '5.사진대지')
        if len(photos) > len(slots):
            L.note(f'사진 {len(photos)}장 중 양식 칸 {len(slots)}개만큼 넣었습니다. 나머지는 첨부원본 PDF에 있습니다.', '사진')
        if s.read('B4')[1] is None and L.get('site'):
            s.set('B4', L.get('site'))

    def _seals(self, book):
        L = self.L
        ak = self.applicant
        data, info = companies.seal(ak, 'cert')
        if data is None:
            data, info = companies.seal(ak, 'applicant')
        jobs = [('1.발급신청서', data, info, '신청인 직인', 'seal.applicant')]
        fd, fi = companies.seal(companies.FOREST, 'cert')
        jobs.append(('6.계측증명서', fd, fi, '계측증명서 확인 직인(공급처 포레스트)', 'seal.weigh'))
        for sheet, d, inf, label, key in jobs:
            pics = book.pictures(sheet)
            if not pics:
                continue
            slot = pics[0]
            if d is None:
                book.remove_picture(sheet, slot['index'])
                L.missing(key, label, '원본과 대조된 직인이 없어 비워 두었습니다.')
                continue
            img = Image.open(io.BytesIO(d))
            book.set_picture(sheet, slot['index'], d, 'png', size=slot['ext'], fit=img.size)
            L.put(key, f'{(companies.get(ak if key == "seal.applicant" else companies.FOREST) or {}).get("label", "")} 직인', label, Source(inf['source'], f"{inf['sheet']}!{inf['anchor']} · SHA-256 {inf['sha256'][:12]}"), status='회사원장')
            L.target(key, f'{sheet}!{slot["at"]}')
