"""첨부의 본문·시트·계근 열과 파일명에서 문서 종류를 찾는다."""
import re
from pathlib import Path

GROUPS = {
    'baseline': '기존 작성자료',
    'permit': '허가·승인 공문',
    'design': '재적·소반·조사서',
    'weigh': '계근',
    'contract': '계약·위임',
    'tax': '세금계산서',
    'photo': '현장사진',
    'other': '기타자료',
}

NAME_RULES = [
    ('permit', r'허가위임장|신고\s*수리증|공문|벌채\s*허가증|인가서'),
    ('design', r'재적조서|기초자료|야장|벌채예정수량|표준지|산림조사|수목조사|수량산출'),
    ('weigh', r'계근|계량|계측'),
    ('tax', r'세금계산서|계산서|전자\s*(?:세금)?\s*계\s*[가-힣]{1,2}서'),
    ('photo', r'사진|반출\s*전|반출\s*후|드론|위성도'),
    ('contract', r'공급계약|계약서|위임장'),
    ('baseline', r'수집신고|수집허가\s*신청|수집신청|발급신청서|증명\s*발급|증명신청'),
    ('permit', r'신고수리|허가증|승인|벌채허가|벌채신고|매각'),
    ('design', r'설계|조사서|수량조사|실측|사업계획|소반|재적|매목|임목|수량표'),
    ('other', r'등록증|사업자등록|원목생산업|제재업'),
]
SUBTYPES = [
    ('register_log', r'원목생산업'),
    ('register_saw', r'제재업'),
    ('collect_permit', r'수집허가증|수집\s*승인'),
    ('felling_permit', r'신고수리|벌채허가|벌채신고|산림사업'),
]

IMAGE = {'.jpg', '.jpeg', '.png', '.bmp', '.tif', '.tiff', '.gif', '.webp'}
SHEETS = {'.xls', '.xlsx', '.xlsm'}

_FORM = re.compile(r'미이용산림바이오매스(?:수집.{0,12}(?:허가신청서|변경신고서|신고서)|증명서?(?:발급)?신청서)|증명서발급신청서|수집(?:허가신청서|신고서)')
_DESIGN = re.compile(r'수량표|수량산출|벌채예정수량|사업계획서|조사야장|재적조서|입목축적조사|표준지재적|수목조사|입목조사|소반별|숲가꾸기기본입력|산림사업신고조서|표준지입목본수|매목조사|기초자료|수량조사|전수조사표|재적표')
_PERMIT = re.compile(r'신고수리증|입목벌채허가증|벌채허가증|인가서|신고를수리|벌채.{0,12}신고.{0,8}수리|시행.{0,16}과-\d|수신.{0,120}제목.{0,80}(?:벌채|수집|산림|허가|수리|승인)|(?:벌채|산림사업).{0,8}허가번호')
_TAX = re.compile(r'전자세금계산서|전자세금[게계]산서.{0,1200}(?:공급가액|사업장|등록번호)|세금계산서.{0,60}(?:승인번호|공급자|등록번호)|공급받는자.{0,350}공급가액')
_MEASURE = re.compile(r'(?:계량|계근|계측)(?:일자|데이터|번호)|1차중량|순중량|실중량')


def _application(t):
    # 스캔 글자층에서 제목 일부가 깨져도 신청서 서식번호와 고유 항목을 함께 확인한다.
    return _FORM.search(t) or ('제42호의2서식' in t[:450] and '수허가자' in t
                              and '변경신고서' in t and '벌채면적' in t)


def _body(t, suffix):
    # 신청서 안의 첨부목록·세금계산서·계근 내역보다 신청서 표제를 우선한다.
    if not t:
        return None
    if _application(t) and (suffix in SHEETS or '신청인' in t or '접수번호' in t or '변경신고서' in t):
        return 'baseline', ''
    if (re.search(r'수집(?:변경)?(?:허가증|승인서|신고수리증)|미이용산림바이오매스수집(?:변경)?허가제\d', t)
            or re.search(r'수집(?:\[[^\]]{0,2}\])?\(?(?:변경)?\)?허가증(?:\[[^\]]{0,2}\])?신고증', t) and '허가수량' in t):
        return 'permit', 'collect_permit'
    if _PERMIT.search(t):
        return 'permit', 'felling_permit'
    if _DESIGN.search(t) or (re.search(r'경급|흉고|단재적|직경급|직경', t)
                             and (('수고' in t and re.search(r'본수|수종|재적', t)) or '본수' in t and '재적' in t)):
        return 'design', ''
    if _TAX.search(t):
        return 'tax', ''
    if re.search(r'공급계약서|매매계약서|위임자.{0,120}수임자', t):
        return 'contract', ''
    if _MEASURE.search(t):
        return 'weigh', ''
    if '목재생산업등록증' in t or re.search(r'(?:원목생산업|제재업).{0,18}등록증', t):
        return 'other', ('register_log' if '원목생산업' in t else 'register_saw' if '제재업' in t else '')
    if '사진대지' in t or re.search(r'(?:위성|드론|현장)사진', t):
        return 'photo', ''
    if '허가증' in t:
        return 'permit', 'felling_permit'
    if '세금계산서' in t:
        return 'tax', ''
    return None


def _named(base):
    for group, pat in NAME_RULES:
        if re.search(pat, base):
            if group == 'permit' and re.search(r'수집허가\s*신청|발급신청', base):
                continue
            return group
    return None


def classify(name, text='', requested='auto'):
    """Return (group, subtype). 본문 글자층/판독문은 뒷쪽까지 읽는다."""
    base = Path(name).name
    sub = next((s for s, pat in SUBTYPES if re.search(pat, base)), '')
    suffix = Path(base).suffix.lower()
    named = _named(base)
    auto = requested not in GROUPS
    t = re.sub(r'\s+', '', text or '')
    body = _body(t, suffix)
    # 4.0.21: 사업자등록증은 세금계산서가 아니다(본문의 ‘등록번호·사업장’ 때문에 계산서 쪽에 붙던 것).
    if auto and '사업자등록증' in re.sub(r'\s+', '', base) and '계산서' not in base:
        return 'other', 'business_reg'
    if not auto:
        return requested, (body[1] if body and body[0] == requested else sub if requested == named else '')
    # 본문의 서식과 표제가 파일명보다 우선한다. 파일명은 본문 근거가 없을 때만 사용한다.
    if body:
        return body
    if named:
        return named, sub
    return ('photo' if suffix in IMAGE else 'other'), sub


def _sheets(doc, group, sub, mode):
    from .numeric_history import find_sheet, find_measurements
    sheets = doc.sheets
    legacy = find_sheet(sheets, '신청서')
    if (find_sheet(sheets, '허가신청서') or find_sheet(sheets, '1.발급신청서')
            or (legacy and (find_sheet(sheets, '집계표') or '임산물소재지' in re.sub(r'\s+','',doc.text)))):
        return 'baseline', ''
    if find_measurements(sheets):
        return 'weigh', ''
    if any(re.search(r'재적|매목|수량표|야장|표준지|산림조사|수목조사|소반|신고조서|수량산출|기초자료|전수조사',
                     re.sub(r'\s+', '', name)) for name in sheets):
        return 'design', ''
    return group, sub


def prepare(doc, mode):
    """두 작성 화면에서 같은 방법으로 업로드를 확인한다. 명시적 지정은 보존한다."""
    requested = doc.requested
    if doc.suffix in ('.csv', '.tsv', '.txt') and not doc.sheets:
        from .readers import workbook_sheets
        try:
            doc.sheets = workbook_sheets(doc.path)
            doc.text = '\n'.join(v[0] for sheet in doc.sheets.values() for v in sheet['cells'].values())
        except Exception as e:
            doc.error = doc.error or f'자료 오류: {e}'
    if requested in GROUPS:
        return classify(doc.name, doc.search_text(), requested)
    if getattr(doc, 'error', '') and not doc.pages and not doc.sheets and not doc.text:
        return 'other', ''
    if (doc.suffix in IMAGE | {'.pdf'} and doc.pages
            and any(doc.needs_ocr(i) and i not in doc.ocr for i in range(len(doc.pages)))):
        # 숫자 파일이거나 본문이 없는 스캔은 첫 장이 표지일 수 있다.
        try:
            doc.run_ocr()
        except Exception as e:
            doc.error = doc.error or f'판독 오류: {e}'
        if doc.suffix == '.pdf':
            unresolved = [str(i + 1) for i in range(len(doc.pages)) if not doc.page_text(i).strip()]
            if unresolved and len(unresolved) < len(doc.pages):
                # 4.0.5: 지도·사진·빈 쪽 몇 장만 글자가 없으면 파일은 읽은 것으로 보고 쪽 번호만 남긴다.
                doc.partial405 = ', '.join(unresolved) + '쪽 글자 없음(지도·사진·빈 쪽)'
            elif unresolved:
                doc.error = doc.error or '본문 판독 확인 필요 · ' + ', '.join(unresolved) + '쪽'
    group, sub = classify(doc.name, doc.search_text())
    if mode=='cert' and doc.pages and doc.suffix=='.pdf':
        from .cert_permit341 import is_permit
        if is_permit(doc):return 'permit','collect_permit'
        from .cert_permit341 import is_issued
        if is_issued(doc):return 'baseline','issued_cert'
    if mode=='collect' and group=='permit' and doc.suffix=='.pdf':
        source=re.sub(r'\s+','',doc.search_text())
        first=re.sub(r'\s+','',doc.page_text(0)) if doc.pages else ''
        if (re.search(r'기초자료|조사야장|매목조사|재적조서',doc.name)
                and re.search(r'경급|수종별|표준지|재적조서|조사결과',source)
                and not re.search(r'수신.{0,130}제목|입목벌채허가증|신고수리증', first[:500])):
            return 'design',''
    if mode=='collect' and group not in ('baseline','design') and not sub.startswith('register'):
        head=re.sub(r'\s+','',doc.search_text()[:1200])
        if re.search(r'공사(?:표준|도급|전자|변경)?계약서|도급(?:표준)?계약서|산림사업(?:표준)?계약서',head):
            return 'contract','construction'
    if group == 'other' and not sub and doc.suffix in IMAGE:
        return 'photo', ''
    if doc.sheets:
        return _sheets(doc, group, sub, mode)
    if group == 'baseline' and _application(re.sub(r'\s+', '', doc.search_text())):
        return group, sub
    if mode == 'collect' and not sub.startswith('register'):
        if group in ('other', 'photo', 'baseline'):
            body = re.sub(r'\s+', '', doc.search_text())
            if _PERMIT.search(body) or '수허가자' in body:
                return 'permit', 'felling_permit'
            if _DESIGN.search(body) or re.search(r'표준지|경급|단재적|흉고직경', body):
                return 'design', ''
            # 성명·전화번호 등만 잘라 올린 접수서류를 현장 사진으로 인식하지 않는다.
            if '접수번호' in body and '성명' in body and ('생년월일' in body or '주민등록' in body):
                return 'permit', 'holder_fragment'
    return group, sub


def for_collection(doc):
    return prepare(doc, 'collect')[0]
