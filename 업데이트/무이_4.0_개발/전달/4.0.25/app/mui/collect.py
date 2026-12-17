"""Collection permit application: decide every value from the evidence, then write the original form."""
import math
import re
from pathlib import Path

from . import biomass_conversion as biomass, collection_reference, forest_tables, collect_basis341
from . import collect_extract as ce
from . import official332, collect_sources34 as sources34
from . import companies, library, linked, parcel, readers, species, yield_rules
import datetime as _dt
import json as _json
from .ledger import Ledger, Source
from .numeric_history import find_sheet
from .summary_color import CAPTION as SUMMARY_CAPTION
from . import collect_layout332 as layout
from .xlsxbook import Book, Q, parse_ref, shift_rows_in_formula

TEMPLATE = Path(__file__).resolve().parent.parent.parent / '양식원본' / '수집' / '미이용산림바이오매스 수집신고 - AI 샘플2.xlsx'
PURPOSES = ['수확', '수종갱신', '숲가꾸기', '산지개발', '산림병해충 방제', '도시숲·생활숲·가로수', '산불 피해목', '풍해·수해·설해 피해목', '기타']
SURVEY_PURPOSE_CELL = {'수확': 'B6', '숲가꾸기': 'F6', '수종갱신': 'L6', '피해목': 'R6', '기타': 'U6'}
MEAS_FIRST, MEAS_LAST = 4, 53
SPECIES_ROWS = range(70, 76)       # 수량표 수종별 하단표
SURVEY_ROWS = range(25, 31)        # 조사서 수종별 수집예정량 (집계표 12~17)
INT_FMT = '_-* #,##0_-;\\-* #,##0_-;_-* "-"??_-;_-@_-'      # 본수: 소수 없이, 0은 ‘-’


def spaced(name):
    """'임실군' -> '임 실 군' as the form's LEFT/MID formulas expect."""
    return ' '.join(name) if len(name) == 3 else name


def checked_labels(texts):
    out = []
    for t in texts:
        for m in re.finditer(r'(?:\[\s*[√✓✔∨vV]\s*\]|☑|☒|■)\s*([^\[\]]+)', t or ''):
            out.append(re.sub(r'\s+', '', m.group(1)).replace('ㆍ', '·'))
    return out


def mark(template_text, label):
    """Put √ in the box before label, leaving the other boxes as in the original."""
    pat = re.compile(r'\[\s*\]\s*(' + r'\s*'.join(('[·ㆍ∙]' if ch == '·' else re.escape(ch)) for ch in label.replace(' ', '')) + ')')
    return pat.sub(lambda m: '[√] ' + m.group(1), template_text, count=1)


def ymd_dot(iso):
    y, m, d = iso.split('-')
    return f'{y}.{m}.{d}'


AUTHORS = _json.loads((Path(__file__).resolve().parent.parent / 'data' / 'authors.json').read_text('utf-8'))


def purpose_from(text):
    """벌채목적 표시·공문 문구 → 신청서 체크 항목."""
    t = re.sub(r'\s+', '', text or '')
    if not t:
        return None
    if re.search(r'수종전환|수종갱신|갱신벌채', t):
        return '수종갱신'
    if re.search(r'수확', t):
        return '수확'
    if re.search(r'숲가꾸기|솎아베기|간벌|천연림보육|어린나무', t):
        return '숲가꾸기'
    if re.search(r'산지개발|산지전용|산지일시사용|개발행위|토석채취', t):
        return '산지개발'
    if re.search(r'재선충|병해충|방제|방충', t):
        return '산림병해충 방제'
    if re.search(r'산불(?:로인한)?피해', t):
        return '산불 피해목'
    if re.search(r'풍해|수해|설해|태풍', t):
        return '풍해·수해·설해 피해목'
    if re.search(r'도시숲|생활숲|가로수', t):
        return '도시숲·생활숲·가로수'
    if re.search(r'기타', t):
        return '기타'
    return None


def page_purpose(text, permit=False):
    """체크된 항목이나 단일 근거 문구만 읽고 조사서에 인쇄된 선택지 목록은 건너뛴다."""
    t = re.sub(r'\s+', '', official332.purpose_text(text or ''))
    t = re.sub(r'(?:산불피해목?|(?:소나무)?재선충병?방제(?:사업)?)(?:제외|해당없음|아님)', '', t)
    choices = (r'수종전환|수종갱신|갱신벌채|수확(?:벌채)?|산지전용|산지일시사용|산지개발|숲가꾸기|솎아베기|간벌|'
               r'산림병해충방제|재선충병?방제|산불(?:로인한)?피해(?:목)?|도시숲(?:[·ㆍ∙]생활숲[·ㆍ∙]가로수)?|'
               r'생활숲|가로수|풍해(?:[·ㆍ∙]수해[·ㆍ∙]설해피해목)?|설해|수해피해목|기타벌채')
    # '기타' 단독은 선택된 경우에만 판정한다. '기타활엽수' 등 원문을 오인하지 않는다.
    # 4.0.21: 공문 제목이 ‘…을 위한 산지전용 협의 회신·허가 알림’이면 그 공문의 목적이 산지개발이다(마포리 산59-4).
    if permit and re.search(r'제목[^.]{0,60}(?:위한산지전용|산지전용(?:협의|허가)[^.]{0,8}(?:회신|알림|통보|결과))', t):
        return '산지전용'
    marked = re.findall(r'(?:\[[√✓✔∨vV]\]|☑|☒|■)(' + choices + '|기타(?![가-힣]))', t)
    if marked:
        return ' · '.join(dict.fromkeys(marked))
    if ('경영목표' in t and re.search('재선충병.{0,28}방지', t)
            and re.search('소나무림.{0,120}벌채후.{0,30}(?:편백|백합나무|상수리나무)(?:을|를)?조림', t)):
        return '수종갱신 · 산림병해충방제'
    # 공문의 붙임 목록에 딸린 산지일시사용 신고내역은 벌채목적이 아니다.
    t = re.sub(r'산지(?:일시사용|전용)신고내역', '', t)
    # 4.0.21: ‘허가·신고 절차 없이 산지전용 등 불법’은 주의 문구다(원덕리 산85).
    t = re.sub(r'산지전용(?=등(?:의)?불법|등의?행위|허가|협의)', '', t)
    # 4.0.5: 작업로·운반로용 ‘산지일시사용신고’(붙임 목록·준수사항·수리증의 신고 기간 칸)도 벌채목적이 아니다.
    # 근거: 송강리·풍류리·삼고리 산50·산113-1·산93-1 제출본은 모두 수확(신고수리증 용도 ‘수확벌채’).
    t = re.sub(r'산지일시사용신고|산지일시사용(?=\d|기간|신고|만료)', '', t)
    # 신고서 뒷면의 작성 요령(‘수확벌채, 숲가꾸기 벌채, …, 산지전용, 그 밖의 사항 중에서 선택’)은 인쇄된 보기다.
    t = re.sub(r'벌채의경우에는.{0,90}?중에서선택하여적습니다', '', t)
    t = re.sub(r'(?:\[\]|□)(?:' + choices + ')', '', t)
    t = re.sub(r'수확(?:자|량|과|재적)', '', t)
    # 산림조사야장의 ‘주벌/간벌’은 양쪽에 미리 인쇄된 머리글이다. 특히 OCR이
    # 세로 열을 읽으면 간벌 칸이 공란이어도 ‘주벌간벌’이 한 단어로 이어진다.
    if '주벌' in t or '모두베기' in t or '산림조사야장' in t:
        t = re.sub(r'간벌(?!사업|작업|실시|예정)', '', t)
    terms = re.findall(choices, t)
    if len({purpose_from(term) for term in terms}) != 1:
        return None
    # 조림 후 후속 작업이나 다년 경영계획의 숲가꾸기는 당해 벌채목적이 아니다.
    if (purpose_from(terms[0]) == '숲가꾸기' and
            (('모두베기' in t and '조림' in t) or re.search('조림후.{0,50}숲가꾸기', t)) and
            not re.search(r'벌채목적[:：]?(?:숲가꾸기|솎아베기|간벌)', t)):
        return None
    if terms[0] == '수확' and not (permit or re.search(r'신고수리증|허가증|벌채목적', t)):
        return None
    return terms[0]


def add_months(iso, n):
    d = _dt.date.fromisoformat(iso)
    y, m = divmod(d.month - 1 + n, 12)
    y += d.year
    m += 1
    import calendar
    last = calendar.monthrange(y, m)[1]
    day = last if d.day == calendar.monthrange(d.year, d.month)[1] else min(d.day, last)
    return _dt.date(y, m, day).isoformat()


def add_term(iso, term):
    """벌채 종료일에 수집기간 기준을 더한다: ‘60d’(60일), ‘3m’(3개월), 숫자만 오면 개월."""
    t = str(term or '').strip().lower()
    m = re.fullmatch(r'(\d{1,3})\s*(d|m)?', t)
    if not m:
        return add_months(iso, 3), '3개월'
    n = int(m.group(1))
    if m.group(2) == 'd':
        return (_dt.date.fromisoformat(iso) + _dt.timedelta(days=n)).isoformat(), f'{n}일'
    return add_months(iso, n), f'{n}개월'


OVERRIDE_LABELS = {
    'permitNo': '벌채 허가(신고)번호', 'permitDate': '허가(신고) 일자', 'permitPeriod': '허가기간', 'holder': '수허가자 또는 매수자',
    'authority': '자치단체/국유림관리소', 'workType': '작업종', 'speciesText': '수종', 'purpose': '벌채목적', 'collectPeriod': '수집기간',
    'collectReason': '별도 수집 또는 변경사유', 'delegatorId': '위임인 생년월일', 'delegatorAddress': '위임인 주소', 'site': '임산물 소재지',
}
OVERRIDE_EARLY = ('permitNo', 'permitDate', 'permitPeriod', 'holder', 'authority', 'workType')


def korean_date(iso, blank_day=False):
    """‘2026 년   12 월   13 일’. blank_day면 실제 제출본처럼 일(日)을 비운다(접수하는 날 손으로 적는 칸)."""
    d = _dt.date.fromisoformat(iso)
    if blank_day:
        return f'{d.year} 년   {d.month} 월      일'
    return f'{d.year} 년   {d.month} 월   {d.day} 일'



def _has_person_seal(name):
    """4.0.4: 업체 도장 폴더(16.원재료 업체 도장)에 이 이름의 개인 도장 파일이 이미 있는지. 새로 만들지 않는다."""
    try:
        from . import seals341
        hit, _ = seals341._find(name, person=True)
        return bool(hit)
    except Exception:
        return False


class CollectCase:
    def __init__(self, docs, options, store_root, target_parcel, vendor, applicant_key, ledger=None):
        # 신규 대행 건은 원문만 입력으로 사용한다. 완성 신청서는 독립 검산에만 쓴다.
        from .collecting344 import raw_inputs
        self.docs = raw_inputs(docs)
        self.options = options
        self.store_root = store_root
        self.parcel = target_parcel
        self.vendor = vendor
        self.applicant = applicant_key
        self.L = ledger or Ledger()
        self.linked = None        # dict(name, sha256, values, reason, cells)
        self.measure = []
        self.pine_wilt = False
        self.fire_damage = False
        self.survey_sources = []
        self.prior_summary = {}
        self._work_basis = None
        self._source_book = None
        self.ambiguous_scope = False
        self.species_class = {}
        self.species_names = []
        self.incomplete_species = set()
        self.pending_quantity = {}
        self.used_docs = []
        self.author_key = None
        self.receipt = None
        self.purpose_mark = None
        self.checks = []
        self.comps = []           # 엑셀 기초자료에서 읽은 소반(각각 수량표 한 장)
        self.multi = False        # 소반이 둘 이상이면 수량표를 소반별로 쓴다
        self.qsheets = ['수량표']
        self.manual = False       # 화면에서 수량표를 직접 넣었으면 자동으로 읽은 소반 대신 쓴다
        self.off_g = 0            # 조사서 일반현황에 끼워 넣은 줄 수(소반이 여럿일 때)
        self.off_f = 0            # 조사서 벌채예정 수량에 끼워 넣은 줄 수(소반이 넷 이상일 때)
        self.blocking = []        # 이대로는 제출할 수 없는 문제(수량 미계산 등)
        self.name_doubt = None    # 신고인 성명 판독이 둘 이상으로 갈린 경우: dict(chosen, others, text)
        self.adjusts = []         # 수량표 원산식과 근거자료 값을 검토표에서 대조
        self.fits = {}            # 수량표 이름 → 공식 벌채 수량에 맞춘 내용(원산출·보정값)
        self.measure_linked = False
        self._combined_books = set()
        self.species_extra = 0
        self.measure_extra = {}    # 각 수량표에서 원본 53행 앞에 삽입한 줄 수

    # ------------------------------------------------------------ reading
    def _manual_comps(self):
        """화면에서 직접 넣은 수량표(손글씨 기초자료, 잘못 읽힌 표): 소반별 면적·표준지·측정행."""
        def num(v):
            try:
                x = float(str(v).replace(',', '').strip())
            except (TypeError, ValueError):
                return None
            return x if x == x else None
        out = []
        for i, m in enumerate((self.options.get('manual') or {}).get('comps') or []):
            rows = []
            for k, r in enumerate(m.get('rows') or []):
                sp = str(r.get('species') or '').strip()
                dbh, h, n = num(r.get('dbh')), num(r.get('height')), num(r.get('count'))
                if not dbh or not h or not n or n <= 0:
                    continue
                # 흉고·수고·본수는 있는데 수종이 빈 줄은 버리지 않는다: 아래에서 ‘수종 확인’으로 알리고 제출용으로 보지 않는다
                rows.append(dict(speciesRaw=sp, dbh=int(dbh) if dbh == int(dbh) else dbh, height=int(h) if h == int(h) else h,
                                 count=int(n) if n == int(n) else n, unitVol=num(r.get('unitVol')), vol=None, src=f'직접 입력 {k + 1}행'))
            if not rows:
                continue
            label = str(m.get('label') or '').strip() or str(i + 1)
            txt = lambda k: (str(m.get(k)).strip() or None) if m.get(k) is not None else None
            cp = dict(label=label, rows=rows, species=[], sheets=['직접 입력'], manual=True, areaHa=num(m.get('areaHa')), plotM2=num(m.get('plotM2')),
                      volume=num(m.get('volume')), manualVolume=num(m.get('volume')), manualCount=num(m.get('count')),
                      age=txt('age'), dbh=txt('dbh'), height=txt('height'), workType=txt('workType'), jimok=txt('jimok'),
                      sampleCount=sum(r['count'] for r in rows))
            if cp['areaHa'] and cp['plotM2']:
                cp['countEstimate'] = cp['sampleCount'] * cp['areaHa'] * 10000 / cp['plotM2']
                cp['standCount'] = cp['countEstimate']
            sv, rc = num(m.get('standVolume')), num(m.get('remainCount'))
            if sv:
                cp['standVolume'] = sv
            if (rc is not None and rc > 0) or (sv and cp['volume'] and cp['volume'] < sv) or re.search('솎아|간벌|골라|택벌', cp.get('workType') or ''):
                cp['thin'] = True               # 솎아베기: 소반 전체에서 일부만 벤다
                cp['remainCount'] = rc
                cp['manualRemain'] = rc
                if sv and cp['volume']:
                    cp['remainVolume'] = round(sv - cp['volume'], 4)
            self.L.put(f'comp.{label}', f'측정 {len(rows)}행 · {cp["sampleCount"]:g}본', f'소반 {label} 수량표(직접 입력)',
                       Source('직접 입력', '화면에서 넣은 수량표'), status='직접입력')
            out.append(cp)
        return out

    def _manual_final(self):
        """직접 넣은 면적·재적·본수는 자동으로 읽은 값보다 우선한다."""
        if not self.manual:
            return
        L = self.L
        src = Source('직접 입력', '화면에서 넣은 수량표')
        for cp in self.comps:
            if cp.get('manualVolume'):
                cp['officialVolume'], cp['volumeFrom'] = cp['manualVolume'], '직접입력'
                L.put(f'comp.{cp["label"]}.volume', cp['manualVolume'], f'소반 {cp["label"]} 벌채 재적(㎥)', src, status='직접입력', override=True)
            if cp.get('manualRemain') is not None and cp.get('standCountOfficial'):
                cp['officialRemain'], cp['remainFrom'] = float(cp['manualRemain']), '직접입력'
                cp['officialCount'], cp['countFrom'] = float(cp['standCountOfficial'] - cp['manualRemain']), '소반 전체 − 잔존본수(직접입력)'
            if cp.get('manualCount'):
                cp['officialCount'], cp['countFrom'] = float(cp['manualCount']), '직접입력'
                if not cp.get('thin'):
                    cp['standCountOfficial'] = cp['officialCount']
                L.put(f'comp.{cp["label"]}.count', float(cp['manualCount']), f'소반 {cp["label"]} 벌채 본수', src, status='직접입력', override=True)
        areas = [cp['areaHa'] for cp in self.comps if cp.get('areaHa')]
        if len(areas) == len(self.comps):
            keys = ['fellingAreaHa'] if self.multi else ['fellingAreaHa', 'surveyAreaHa', 'surveyAreaHaGeneral']
            for k, lab in zip(keys, ['벌채면적(ha)', '전체 면적(ha)', '면적(ha)']):
                L.put(k, round(sum(areas), 4), lab, src, status='직접입력', override=True)
        vols = [cp.get('officialVolume') for cp in self.comps]
        if all(vols):
            L.put('fellingVolume', round(sum(vols), 2), '벌채재적(㎥)', src, status='직접입력', override=True)
        cnts = [cp.get('officialCount') for cp in self.comps]
        if all(cnts):
            L.put('fellingCount', float(sum(cnts)), '벌채 본수', src, status='직접입력' if any(cp.get('manualCount') for cp in self.comps) else '계산', override=True)
        if not self.multi and self.comps[0].get('plotM2'):
            L.put('plotAreaM2', self.comps[0]['plotM2'], '표준지면적(㎡)', src, status='직접입력', override=True)
        L.note('수량표는 화면에서 직접 넣은 값으로 작성했습니다(자동으로 읽은 측정행은 쓰지 않음).', '직접입력')

    def review_data(self):
        """화면의 ‘값 고쳐서 다시 만들기’에 보여 줄 현재 값: 고칠 수 있는 항목과 소반별 수량표."""
        L, g = self.L, self.L.get
        fields = []
        for k, lab in OVERRIDE_LABELS.items():
            f = L.facts.get(k)
            v = f.value if f is not None else None
            if k == 'permitDate' and v:
                try:
                    v = ymd_dot(str(v))
                except ValueError:
                    pass
            fields.append(dict(key=k, label=lab, value='' if v is None else str(v), status=(f.status if f is not None else '미확인'),
                               need=((f.need or '') if f is not None else ''), options=PURPOSES + ['수종갱신 · 산림병해충 방제'] if k == 'purpose' else None,
                               choices=([self.name_doubt['chosen']] + list(self.name_doubt['others'])) if k == 'holder' and self.name_doubt else None))
        row = lambda r: dict(species=r['species'], dbh=r['dbh'], height=r['height'], count=r['count'])
        comps = []
        if self.comps:
            for cp in self.comps:
                one = not self.multi
                comps.append(dict(label=cp['label'], areaHa=(g('surveyAreaHa') if one else None) or cp.get('areaHa'), plotM2=cp.get('plotM2'),
                                  volume=(g('fellingVolume') if one else None) or cp.get('officialVolume'),
                                  count=(g('fellingCount') if one else None) or cp.get('officialCount'),
                                  age=cp.get('age'), dbh=cp.get('dbh'), height=cp.get('height'), workType=cp.get('workType'), jimok=cp.get('jimok'),
                                  standVolume=cp.get('standVolume') if cp.get('thin') else None,
                                  remainCount=cp.get('officialRemain') if cp.get('thin') else None, thin=bool(cp.get('thin')),
                                  rows=[row(r) for r in (cp.get('crows') or []) + (cp.get('unknownRows') or [])]))
        else:
            comps.append(dict(label='', areaHa=g('surveyAreaHa') or g('fellingAreaHa'), plotM2=g('plotAreaM2'), volume=g('fellingVolume'),
                              count=g('fellingCount'), age=g('ageText'), dbh=g('avgDbh'), height=g('avgHeight'), rows=[row(r) for r in self.measure]))
        return dict(fields=fields, comps=comps, linked=bool(self.linked), manual=self.manual, species=sorted(species.ROWS),
                    maxRows=MEAS_LAST - MEAS_FIRST + 1, mainRule=self.options.get('mainRule') or 'auto', mainRuleUsed=getattr(self, 'main_rule', None),
                    blocking=list(self.blocking))

    def read(self):
        L = self.L
        from .independent343 import for_review
        self.docs=[doc for doc in self.docs if doc.in_scope and not for_review(doc,'collect')]
        manual = self._manual_comps()
        # 폴더에 뒤섞인 별지·위임장·표는 파일명이 아니라 본문과 열 제목으로 판별한다.
        scoped = list({d.sha256: d for d in self.docs if d.in_scope and not getattr(d, 'wrong_round', False)}.values())
        from . import collect_contract341
        self._contracts = collect_contract341.read(self, scoped)
        permits = [d for d in scoped if d.group == 'permit']
        designs = [d for d in scoped if d.group == 'design']
        # 수집신청에서는 첨부 자료의 각 쪽을 검사한다. 파일명이 계약서·허가증이어도 측정표를 놓치지 않는다.
        for d in scoped:
            if d in designs or d.sheets or not d.pages:continue
            if re.search(r'표준지재적조서|매목조사야장|산림조사야장|수종별벌채예정수량|표준지입목본수|(?:경급|흉고직경).{0,45}(?:수고|본수).{0,45}단재적',
                         re.sub(r'\s+','',d.search_text())):
                designs.append(d)
        self._field_docs = scoped
        self.permit_pages = {}
        # 수리증 뒤에 조사서가 합철된 PDF도 두 서식으로 읽는다. 연결 근거는 첨부 한 건으로 유지한다.
        combined = [d for d in permits if d.suffix == '.pdf' and
                    re.search(r'기초자료|재적조서|재적표|수량조사|산림조사|매목조사|수종별|표준지',
                              re.sub(r'[\s_.-]+', '', d.name + ' ' + (d.text or '')))]
        pdf_rows = []
        seen = set()
        detailed346=set()
        from .excel346 import read_surveys
        surveys346=read_surveys(scoped,L,self.parcel) if not manual else {}
        for d in designs + combined + [x for x in scoped if x not in designs and x.sheets]:
            if d.sha256 in seen:
                continue
            seen.add(d.sha256)
            if d.sheets:
                plot_use = self.options.get('plotUse') or ('all' if getattr(d,'user_selected',False) else 'one')
                self.comps.extend(surveys346[d.sha256] if d.sha256 in surveys346 else ce.read_design_workbook(d, L, self.parcel, plot_use=plot_use))
            else:
                rows, _ = ce.read_design(d, L)
                for row in rows:
                    row['sourceFile'] = d.name
                pdf_rows.extend(rows)
                if not rows:
                    from . import supplement346
                    from . import native346
                    parts=supplement346.survey_plots(d,L) or native346.survey_plots(d,L)
                    if parts:
                        detailed346.add(d.sha256)
                        for part in parts:
                            part['direct346']=True
                        self.comps.extend(parts)
                    else:
                        self.comps.extend(ce.read_design_plots(d,L))
        for d in scoped:
            if d.sheets and getattr(d, 'user_selected', False):
                sources34.hidden_field_sheets(d, L)
            if not d.sheets and d.pages and d.sha256 not in detailed346 and not any(r.get('sourceFile') == d.name for r in pdf_rows):
                self.comps.extend(sources34.page_tables(d,L))
            if not manual:
                self.blocking.extend(getattr(d,'collect_table_errors',[]))
        if any(cp.get('pestRevised') for cp in self.comps):
            # 4.0.25: 방제 설계서 당초본과 변경본이 함께 오면 변경본만 쓴다
            self.comps = [cp for cp in self.comps if cp.get('pestRevised') is not False]
        self._combined_books = set()
        if manual:
            self.comps, pdf_rows, self.manual = manual, [], True
        else:
            # 총재적산출서의 수종별 소계가 모두 검증된 때, 같은 면적에 비고 열만 잘못 읽은 표를 중복 합산하지 않는다.
            grids=[cp for cp in self.comps if cp.get('totalGrid346')]
            if len(grids)==1:
                grid=grids[0]
                keep=[]
                for cp in self.comps:
                    if (cp is not grid and cp.get('rows')
                            and {str(row.get('speciesRaw','')).strip() for row in cp['rows']}=={'비고'}
                            and cp.get('areaHa')==grid['areaHa'] and cp.get('plotM2')==grid['plotM2']):
                        msg=f"소반 {cp['label']} · {cp['rows'][0].get('src','')}의 ‘비고’는 열 제목입니다. 같은 면적의 총재적산출서 수종별 소계로 계산했으니 대상 범위를 대조하세요."
                        L.note(msg,'검산')
                        self.blocking.append(msg)
                    else:
                        keep.append(cp)
                self.comps=keep
            self.comps = sources34.remove_copies(self, ce.merge_quantity_parts(self.comps, L, self.blocking))
            self._reconcile_designs(pdf_rows)
            # 한 파일에 소반이 여러 개여도 직접 지정한 자료는 면적 부분합으로 잘라내지 않는다.
            # 공문상 수치는 아래 official332에서 우선하고 차이는 검산 내역에 남긴다.
            manual_sources = {d.sha256 for d in scoped if getattr(d,'user_selected',False) and
                              (d in designs or d in combined or d.sheets)}
            if len(self.comps) > 1 and not manual_sources and not self._combined_books:
                if self._scope_by_permit(self._permit_areas(permits)) is None:
                    self._scope_by_plan(designs + combined)      # 공문에서 면적을 못 읽었으면 기초자료의 임목생산 계획으로 본다
        self._design_comps(pdf_rows)
        permits.sort(key=lambda d: getattr(d, 'subtype', '') == 'holder_fragment')
        for d in permits:
            d.run_ocr()
            self.permit_pages[d.name] = ce.read_permit(d, L, None)
        official332.read_letters(self, permits, designs)
        from . import permit_fields342
        permit_fields342.resolve(self, scoped)
        from . import field343
        field343.official_table(self,permits)
        from .recover346 import reported_rows
        reported_rows(self,permits)
        if 'holder' not in getattr(self, 'official344', {}):
            self._settle_holder(permits)
            self._holder_from_report()
        self._restore_official()
        from .collecting344 import confirm_pair_totals
        confirm_pair_totals(self, permits)
        from . import native346
        native346.confirm_species_totals(self,permits)
        self._official()
        self._official_comps()
        self._manual_final()
        official332.enforce(self)
        if 'permitPeriod' not in getattr(self, 'official344', {}):
            self._apply_extension()
        official332.project(self, permits, designs)
        self._field_origins = {}
        self._stamp_sample = None
        self.linked = None
        L.note('이번 공문·기초자료로 새로 산출합니다. 기존 작성본의 수치·수식·인적사항은 입력에 사용하지 않습니다.', '검산')
        if not self.comps and not pdf_rows and not self.lv('measurement'):
            from . import recover346, paired346
            for doc in dict.fromkeys(designs + permits):
                if doc.suffix == '.pdf' and doc.ocr_layout:
                    parts=forest_tables.management_plots(doc,L,ce.comp_label) or field343.species_plots(doc,L,ce.comp_label) or recover346.survey_plots(doc,L)
                    if not parts:
                        parts=paired346.species_plots(doc,L,ce.comp_label)
                        for cp in parts:cp['paired346']=True
                    self.comps.extend(parts)
            if self.comps:
                self.comps=sources34.remove_copies(self,self.comps)
                self._reconcile_designs(pdf_rows)
                self._design_comps(pdf_rows)
                self._official()
                self._official_comps()
                official332.enforce(self)
        if not self.comps and not pdf_rows and not self.lv('measurement'):
            # 4.0.15: 공문과 기초자료가 한 PDF로 합철된 스캔 — 재적 표를 낱말 위치로 읽는다
            from . import stand415
            for doc in dict.fromkeys(designs + permits):
                if doc.suffix == '.pdf' and doc.ocr_layout:
                    try:
                        rows = stand415.read(doc, L, self.parcel.display() if self.parcel else '')
                    except Exception as exc:  # noqa: BLE001
                        L.note(f'{doc.name}: 재적 표를 낱말 위치로 읽는 중 오류가 있어 건너뛰었습니다({type(exc).__name__}).', '판독')
                        rows = []
                    for row in rows:
                        row['sourceFile'] = doc.name
                    pdf_rows.extend(rows)
                    if rows:
                        break
        if not self.comps and not pdf_rows and not self.lv('measurement'):
            # 4.0.15: 재적 표가 손글씨·흐린 스캔이면 벌채예정수량조사서·공문의 평균 흉고·수고와 본수·재적으로 채운다(평균 역산)
            from . import stand415
            if not L.get('avgDbh') or not L.get('avgHeight'):
                for doc in dict.fromkeys(designs + permits):
                    if doc.suffix == '.pdf' and doc.ocr_layout and stand415.general(doc, L):
                        break
            got = stand415.summary_rows(L, self.parcel.display() if self.parcel else '')
            if got:
                rows, area, text = got
                src = Source('벌채예정수량조사서·공문', '평균 흉고·수고, 본수·재적 (평균 역산)')
                L.put('surveyAreaHa', area, '전체 면적(ha)', src, status='계산', note='평균 역산: 전수 한 줄', override=True)
                L.put('plotAreaM2', round(area * 10000, 4), '표준지면적(㎡)', src, status='계산', note='평균 역산: 전수(표준지면적 = 전체 면적)', override=True)
                pdf_rows.extend(rows)
                L.note(text, '자동')
        self._rows421 = pdf_rows
        if getattr(self, 'official344', {}).get('acceptAreaHa') is not None and L.get('acceptAreaHa') is not None:
            self.reported_area343=(L.get('acceptAreaHa'),L.facts['acceptAreaHa'].sources[0])
        if getattr(self,'reported_multi346',None):
            if set(self.reported_multi346)!={c['label'] for c in self.comps}:
                msg='공문과 조사서의 임소반 목록이 일치하지 않습니다. 각 소반의 원행을 확인하세요.'
                self.blocking.append(msg)
                for cp in self.comps:cp['holdQuantity346']=msg
            else:
                for cp in self.comps:
                    area=float(self.reported_multi346[cp['label']][0])
                    if cp.get('areaHa')!=area:
                        self.blocking.append(f"소반 {cp['label']}의 공문면적 {area:g}ha와 조사 면적을 대조하세요.")
        field343.verify_area(self)
        self._measurement(pdf_rows)
        # 단목벌채 전수조사표에는 표본비를 다시 적용하지 않는다. 다른 소반 면적은 배분하지 않는다.
        for cp in self.comps:
            if not cp.get('fullCount'):
                continue
            area = cp.get('areaHa') if self.multi else (L.get('surveyAreaHa') or L.get('fellingAreaHa'))
            if not area:
                continue
            cp['areaHa'], cp['plotM2'] = area, area * 10000
            if not self.multi:
                src = Source('단목벌채 전수조사', '전체 조사면적과 동일')
                L.put('surveyAreaHa', area, '전체 면적(ha)', src)
                L.put('plotAreaM2', cp['plotM2'], '전수 조사면적(㎡)', src, status='계산', override=True)
            L.note(f'소반 {cp["label"]}은 전수조사이므로 표준지 확대 없이 전체 조사면적 {area:g}ha를 적용합니다.', '산식')

    def _linked_holder(self):
        """스캔 후보 사이의 오독만 동일 원본 해시로 검증한 기존 D17 성명으로 해소한다."""
        if self.linked.get('uploaded') or not self.lv('holder'):
            return
        fact = self.L.facts.get('holder')
        if not fact or not fact.value or fact.status == '직접입력' or not fact.alternatives:
            return
        previous = parcel.compact(str(self.lv('holder')))
        chosen = parcel.compact(str(fact.value))
        if self._typed_has(chosen) or not all(self._scan_source(s) for s in fact.sources):
            return
        candidates = [(v, src) for v, src in fact.alternatives if parcel.compact(str(v)) == previous and self._scan_source(src)]
        if self.L.get('reportHolder') and parcel.compact(str(self.L.get('reportHolder'))) != previous:
            return
        if previous != chosen:
            if not candidates or len(previous) != len(chosen) or sum(x != y for x, y in zip(previous, chosen)) != 1:
                return
            fact.alternatives = [(v, src) for v, src in fact.alternatives if (v, src) not in candidates]
            fact.alternatives.extend((fact.value, src) for src in fact.sources)
            fact.value = previous
            fact.sources = [src for _, src in candidates]
        _, sheet, ref, _ = self.linked['values']['holder']
        self.L.note(f'공문 스캔에서 성명 후보가 갈려 동일 근거로 작성한 {sheet}!{ref}와 일치하는 후보를 적용했습니다.', '검산')
        fact.need = ''
        self.name_doubt = None

    def _read_prior_summary(self, doc):
        """이전 집계표는 독립 검산에만 사용하고 직전 신청서의 수동 가감은 이월하지 않는다."""
        self.prior_summary_name = find_sheet(doc.sheets, '집계표') or '집계표'
        cells = doc.sheets.get(self.prior_summary_name, {}).get('cells', {})
        rows = {}
        for r in range(12, 512):
            raw = cells.get(f'C{r}', (None,))[0]
            if raw in ('합계', '계', '수종'):
                break
            if not isinstance(raw, str) or not raw.strip():
                continue
            values = [cells.get(f'{col}{r}', (None,))[0] for col in 'LMNO']
            if not all(isinstance(v, (int, float)) for v in values):
                continue
            key = yield_rules.canonical(raw, self.parcel.display() if self.parcel else '')[0] or raw
            rows.setdefault(key, []).append((r, values))
        self.prior_summary = rows
        # 새 계산은 기존 참조값을 그대로 쓰지 않는다. 변경 원인을 원본 셀까지 남긴다.
        self.previous_species_links = []
        official332.warn_summary(doc.sheets, self.L, self.checks, self.previous_species_links)
        evidence = []
        for title in ce.quantity_sheets(doc.sheets):
            grid = doc.sheets[title]['cells']
            end = max((int(ref[1:]) for ref, (name, _) in grid.items()
                       if re.fullmatch(r'E\d+', ref) and isinstance(name, str)
                       and isinstance(grid.get('H' + ref[1:], (None,))[0], (int, float))
                       and isinstance(grid.get('F' + ref[1:], (None,))[0], (int, float))
                       and isinstance(grid.get('G' + ref[1:], (None,))[0], (int, float))), default=0)
            seen = set()
            for ref, (_, formula) in grid.items():
                if not formula or not re.fullmatch(r'[I-LQ-T]\d+', ref) or int(ref[1:]) <= end:
                    continue
                text = formula.replace('$', '').replace(' ', '').upper()
                span = re.search(r'SUMIF\(E4:E(\d+),', text)
                if span and int(span[1]) < end and span[1] not in seen:
                    evidence.append(f'{title}!{ref}의 합산 범위는 {span[1]}행까지이며 측정값은 {end}행까지 있습니다.')
                    seen.add(span[1])
                if ref[0] in 'QRST' and '*' in text and re.search(r'[+-]\d+(?:\.\d+)?$', text):
                    evidence.append(f'{title}!{ref} 산식에 상수 가감이 있습니다. {formula}')
        if evidence:
            self.L.note(doc.name + ' · 이전 수량표 검토 · ' + ' / '.join(evidence[:12]), '충돌')
            for item in evidence:
                self.checks.append(('기존 수량표 산식', doc.name, item))

    def _check_prior_summary(self, declared_volume, declared_tons):
        """현장 작성본에 같은 수종 구성이 있으면 새 기준을 거기에도 적용해 차이를 추적한다."""
        if not self.prior_summary or self.incomplete_species or self.ambiguous_scope or not self.survey_sources:
            return
        selected = [(name, self._included(name)) for _, name in self.survey_sources]
        if {sp for sp, _ in selected} != {sp for sp in self.prior_summary if any(self._included(sp))}:
            self.L.note('기존 집계표와 이번 측정자료의 산입 수종 구성이 다릅니다. 수종별 근거를 확인하세요.', '충돌')
            return
        volume = kg = tons = 0.0
        spans = []
        for name, (main, by) in selected:
            rate = biomass.factor(self.species_class.get(name, species.conifer(name)))
            for row, (main_kg, main_m3, by_kg, by_m3) in self.prior_summary[name]:
                selected_v = (main_m3 if main else 0) + (by_m3 if by else 0)
                volume += selected_v
                tons += selected_v * rate
                kg += (main_kg if main else 0) + (by_kg if by else 0)
                spans.append(f'{"L" if main else "N"}{row}:O{row}')
        source = f'{self.linked["name"]} · {self.prior_summary_name} ' + ', '.join(spans)
        if abs(kg / 1000 - tons) > 1e-7:
            msg = (f'{source} · 원본 중량 {kg / 1000:,.6f}t · 동일 재적에 이번 환산 기준 적용 '
                   f'{tons:,.6f}t ({tons - kg / 1000:+,.6f}t). 이전 가감과 비중 차이는 이월하지 않았습니다.')
            self.checks.append(('기존 중량과 재환산 차이', f'{tons - kg / 1000:+,.6f}t', msg))
            self.L.note(msg, '검산')
        delta = declared_tons - tons
        self.checks.append(('기존 집계표에 같은 기준 적용', f'{volume:,.4f}㎥ · {tons:,.6f}t',
                            f'{source} · 새 원행 합산과 차이 {declared_volume-volume:+,.4f}㎥ · {delta:+,.6f}t'))
        if abs(declared_volume - volume) > 0.005 or abs(delta) > 0.0005:
            msg = (f'같은 산입 대상의 이전 집계표는 {volume:,.4f}㎥ · {tons:,.6f}t, '
                   f'이번 수량표 원행 계산은 {declared_volume:,.4f}㎥ · {declared_tons:,.6f}t입니다. '
                   '기존 산식의 가감, 표준지 및 측정행 범위를 확인하세요.')
            self.L.note(msg, '충돌')
            if self.measure_linked:
                refs = getattr(self, 'previous_species_links', [])
                self.blocking.append(msg + (' ' + refs[0] if refs else ''))

    def _linked_quantities(self, doc, pdf_rows):
        """같은 현장 작성본의 소반별 수량표를 찾되 이번 기초자료의 측정행을 우선한다."""
        from types import SimpleNamespace

        self._source_book = doc
        values = self.linked['values']
        self._read_prior_summary(doc)
        # 소반·수종이 늘어 조사서 뒷부분이 밀린 작성본에서 다른 칸을 작성자 정보로 읽지 않는다.
        survey = values.get('surveySpecies', (None, '미이용예정수량조사서'))[1]
        cells = doc.sheets.get(survey, {}).get('cells', {})
        for ref, (v, _) in cells.items():
            if v != '계' or not re.fullmatch(r'B\d+', ref) or int(ref[1:]) <= 31:
                continue
            end = int(ref[1:])
            for key, col, shift in (('collectAreaM2Survey', 'E', 0), ('surveyDate', 'A', 1), ('authorTitle', 'J', 2),
                                    ('author', 'R', 2), ('authorLicense', 'J', 3)):
                values.pop(key, None)
                cell = f'{col}{end + shift}'
                value, formula = cells.get(cell, (None, None))
                if value not in (None, ''):
                    values[key] = (value, survey, cell, formula)
            break

        area = self.lv('collectAreaM2Survey')
        volume = self.lv('fellingVolumeGeneral')
        if (isinstance(area, (int, float)) and isinstance(volume, (int, float))
                and area > 0 and abs(area - volume) < 1e-7 and area != self.lv('fellingAreaM2')):
            text = (f'연결 작성본의 수집면적({area:,.4f}㎡)이 일반현황 재적({volume:,.4f}㎥)과 같습니다. '
                    '기초자료의 실제 수집면적을 확인하세요.')
            self.L.note(text, '충돌')
            self.blocking.append(text)
            values.pop('collectAreaM2Survey', None)
            values.pop('collectAreaM2', None)
        if self.comps or pdf_rows:
            for cp in self.comps:
                metadata = collection_reference.prior_survey(cells, cp['label'], cp.get('areaHa'))
                for key, value in metadata.items():
                    if not cp.get(key):
                        cp[key] = value
            return
        if values.get('measurement'):
            self._legacy_measurements(doc, values['measurement'])
            return
        found = {}
        labels = set()
        for index, name in enumerate(ce.quantity_sheets(doc.sheets), 1):
            sheet = doc.sheets[name]
            part = ce.read_collect_workbook(SimpleNamespace(sheets={'수량표': sheet}))
            if not part.get('measurement'):
                continue
            match = re.fullmatch(r'(?:수량표\()?(\d+(?:-\d+){0,4})\)?', re.sub(r'\s', '', name).rstrip('.'))
            caption = re.sub(r'\s+', '', str(sheet['cells'].get('E1', ('',))[0]))
            code = re.search(r'수량표\((\d+(?:-\d+){1,4})\)', caption)
            label = code.group(1) if code else (match.group(1) if match else str(index))
            if label in labels:
                self.blocking.append(f'{name} 수량표의 소반 번호 {label}이 중복됩니다. 일반현황과 원본 소반을 확인하세요.')
                label = f'{label}-{index}'
            labels.add(label)
            found[name] = (label, part)
        if len(found) == 1:
            name, (_, part) = next(iter(found.items()))
            for key in ('measurement', 'areaHa', 'plotAreaM2', 'totalCountQty'):
                if key in part:
                    value, _, cell, formula = part[key]
                    values[key] = (value, name, cell, formula)
            return
        if not found:
            return
        # 수식 대신 값만 담긴 작성본은 소반별 면적이 모두 고유하고 순서·본수 계가 일치해야 대응시킨다.
        areas = [part.get('areaHa', (None,))[0] for _, part in found.values()]
        general = [cells.get(f'T{12 + k}', (None,))[0] for k in range(len(found))]
        aligned = (len(set(areas)) == len(areas) and None not in areas
                   and areas == [cells.get(f'H{12 + k}', (None,))[0] for k in range(len(found))]
                   and all(isinstance(v, (int, float)) for v in general) and sum(general) == self.lv('fellingCount'))
        for idx, (name, (label, part)) in enumerate(found.items()):
            raw, _, cell, _ = part['measurement']
            rows = [dict(speciesRaw=r['species'], dbh=r['dbh'], height=r['height'], count=r['count'],
                         unitVol=r.get('unitVol') if isinstance(r.get('unitVol'), (int, float)) else None,
                         measured=collection_reference.row_values(doc.sheets[name]['cells'], r['row']),
                         vol=None, src=f'{name} {r["row"]}행') for r in raw]
            area = part.get('areaHa', (None,))[0]
            plot = part.get('plotAreaM2', (None,))[0]
            count = part.get('totalCountQty', (None,))[0]
            # 일반현황과 소반의 대응은 면적·참조 시트를 대조한 후에만 인정한다.
            row = 12 + idx
            general_area = cells.get(f'H{row}', (None,))[0]
            general_count, count_ref = cells.get(f'T{row}', (None, None))
            general_volume, volume_ref = cells.get(f'V{row}', (None, None))
            matched = (area and general_area == area and
                       (aligned or self._sref(name) in (count_ref or '') or self._sref(name) in (volume_ref or '')))
            if matched and isinstance(general_count, (float, int)) and general_count > 0:
                count = general_count
            cp = dict(label=label, rows=rows, sheets=[name], sampleCount=sum(r['count'] for r in rows),
                      areaHa=area, plotM2=plot, countEstimate=count)
            metadata = collection_reference.prior_survey(cells, label, area, row if matched else None)
            cp.update(metadata)
            if metadata:
                self.L.note(f'소반 {label} 일반현황은 동일 면적의 조사서 {row}행에서 임령·직경·수고 및 지목을 읽었습니다.', '연결')
            if self.L.get('workType') == '모두베기' and isinstance(cp.get('standVolume'), (float, int)):
                cp['volume'] = cp['standVolume']
            for ref, (_, expression) in doc.sheets[name]['cells'].items():
                if ref.startswith('S') and collection_reference.direct_terms(expression):
                    self.L.note(f'{name}!{ref} 기존 가감식 {expression} · 새 계산에는 직접 가감값을 적용하지 않았습니다.', '산식')
            self.comps.append(cp)
            self.L.put(f'comp.{label}', f'측정 {len(rows)}행 · {cp["sampleCount"]:g}본', f'소반 {label} 수량표',
                       Source(doc.name, f'{name}!{cell}', sha256=doc.sha256), status='연결작성본')
            self.linked['cells'].append(dict(sheet=name, cell=cell, value=f'측정 {len(rows)}행', target=f'소반 {label} 수량표'))
        self.measure_linked = True
        self._design_comps(pdf_rows)
        self._official_comps()

    def _legacy_measurements(self, doc, measurement):
        """구양식의 수종별 조회값과 주산물·부산물 산식을 해당 작성본의 동일 원행에 한해 보존한다."""
        rows, sheet, cell, _ = measurement
        cells = doc.sheets[sheet]['cells']
        if '흉고' not in str(cells.get('G2', ('',))[0]) or '본수' not in str(cells.get('I2', ('',))[0]):
            return
        for row in rows:
            r = row['row']
            data = {c: cells.get(f'{c}{r}', (None, None))[0] for c in 'CDEFJLNOS'}
            pair = tuple(cells.get(f'{c}{r}', (None, None))[1] for c in 'XY')
            if pair == (f'=Q{r}+T{r}', f'=R{r}+U{r}'):
                data['whole'] = False
            elif pair == (f'=Q{r}+M{r}', f'=R{r}+K{r}'):
                data['whole'] = True
            else:
                continue
            if not all(isinstance(data[c], (int, float)) and data[c] >= 0 for c in 'JLNOS'):
                continue
            if not all(data[c] for c in 'CDEJL') or data['F'] not in ('침', '활', '포') or data['S'] > 100:
                continue
            row['legacy'] = data
            sp = row['species']
            canonical = yield_rules.canonical(sp)[0]
            previous = self.species_class.get(sp, species.conifer(canonical) if canonical else None)
            source_type = data['F'] == '침'
            if previous is not None and previous != source_type:
                msg = f'{doc.name} {sheet}!F{r} 구분과 {sp}의 침·활엽 분류가 달라 수량을 보류합니다.'
                self.incomplete_species.add(sp)
                self.blocking.append(msg)
                self.L.note(msg, '충돌')
            else:
                self.species_class[sp] = source_type
        n = sum('legacy' in r for r in rows)
        if n:
            self.L.note(f'{doc.name} {sheet}!{cell} 중 {n}행은 구양식의 적용수종 C:F, 단재적 J, 단목중량 L, '
                        '전환계수 N:O, 조재율 S, 부산물 산식 X:Y를 같은 측정행에 적용했습니다.', '산식')

    @staticmethod
    def _write_legacy_row(q, r, data):
        for col, src in zip('ABCDIKMNQ', 'CECFJLNOS'):
            q.set(f'{col}{r}', data[src], exact=True)
        if data['whole']:
            q.set(f'T{r}', 0, exact=True)
            q.set(f'U{r}', 0, exact=True)
            q.set(f'V{r}', None, formula=f'=O{r}+L{r}', exact=True)
            q.set(f'W{r}', None, formula=f'=P{r}+J{r}', exact=True)
        else:
            q.set(f'T{r}', None, formula=f'=L{r}*Q{r}%', exact=True)
            q.set(f'U{r}', None, formula=f'=J{r}*Q{r}%', exact=True)
            q.set(f'V{r}', None, formula=f'=O{r}+R{r}', exact=True)
            q.set(f'W{r}', None, formula=f'=P{r}+S{r}', exact=True)

    def _holder_from_report(self):
        """신고인(=수허가자) 성명: 신고수리증에서 못 읽었거나 한 글자만 다르게 판독됐으면 기초자료 신고조서의 피신고자 성명을 쓴다."""
        L = self.L
        rh = L.get('reportHolder')
        if not rh:
            return
        rh = re.sub(r'\s+', '', str(rh))
        src = L.facts['reportHolder'].sources[0]
        h = L.get('holder')
        if not h:
            L.put('holder', rh, '수허가자 또는 매수자', src, note='기초자료 신고조서의 피신고자(신고인) 성명', override=True)
            return
        hk = re.sub(r'\s+', '', str(h))
        if hk == rh:
            L.facts['holder'].sources.append(src)
            L.facts['holder'].need, self.name_doubt = '', None          # 직접 입력된 신고조서 성명과 같다
        elif (len(hk) == len(rh) and sum(a != b for a, b in zip(hk, rh)) == 1
              and not self._typed_has(hk) and L.facts['holder'].status != '직접입력'):
            L.facts['holder'].need, self.name_doubt = '', None
            L.note(f'수허가자 성명: 신고수리증 판독 ‘{hk}’과 기초자료 신고조서 ‘{rh}’이 한 글자 달라, 직접 입력된 글자인 신고조서의 ‘{rh}’로 적었습니다. 원본과 한 번 대조하세요.', '판독')
            L.put('holder', rh, '수허가자 또는 매수자', src, note=f'신고수리증 판독 ‘{hk}’ → 기초자료 신고조서 ‘{rh}’', override=True)
        else:
            # 4.0.4: 묻지 않고 정한다. 도장 폴더에 한쪽 이름의 도장만 있으면 그 이름, 아니면 신고수리증의 신고인(공문 기준).
            sealed = [k for k in (hk, rh) if _has_person_seal(k)]
            if sealed == [rh]:
                L.put('holder', rh, '수허가자 또는 매수자', src, note=f'신고수리증 ‘{hk}’ → 업체 도장 폴더의 도장 이름 ‘{rh}’', override=True)
                L.note(f'수허가자 성명: 신고수리증 ‘{hk}’과 신고조서 ‘{rh}’이 달라, 업체 도장 폴더에 도장 파일이 있는 ‘{rh}’로 정했습니다(자동 판단).', '자동')
            else:
                L.note(f'수허가자 성명: 신고수리증 ‘{hk}’과 신고조서 ‘{rh}’이 달라, 공문 기준(수허가자 = 신고수리증의 신고인)으로 ‘{hk}’로 정했습니다(자동 판단).', '자동')
            L.facts['holder'].need, self.name_doubt = '', None

    def _settle_holder(self, permits):
        """신고인(=수허가자) 성명 정하기.

        스캔 판독은 같은 이름도 쪽마다 한 글자씩 다르게 읽힐 수 있다. 조용히 하나를 고르지 않는다.
        ① 직접 입력된 글자(엑셀 기초자료·글자층)에 있는 이름
        ③ 신고수리증 신고인 칸의 이름 ④ 더 여러 번 나온 이름 순으로 고르고, ③·④로 고른 때는 화면에서 사람이 고르게 한다.
        """
        L = self.L
        f = L.facts.get('holder')
        if f is None or f.value is None or f.status == '직접입력':
            return
        norm = lambda v: re.sub(r'\s+', '', str(v))
        reads = {}
        for s_ in f.sources:
            reads.setdefault(norm(f.value), []).append(s_)
        for v, s_ in f.alternatives:
            reads.setdefault(norm(v), []).append(s_)
        near = lambda a, b: len(a) == len(b) >= 3 and sum(x != y for x, y in zip(a, b)) <= 1
        labels = ('신고인', '산림소재지', '생년월일', '모두베기', '솎아베기', '골라베기', '기타활엽수', '기타침엽수', '소나무', '잣나무', '낙엽송', '리기다')
        accept_page = lambda t: bool(re.search(r'신고수리증|허가증', re.sub(r'\s', '', t)))
        in_accept = lambda s_: bool(s_) and '신고인 성명' in (s_.loc or '')
        # 표 칸이 줄로 흩어져 판독된 신고수리증: ‘성명’ 글자 없이 이름만 있는 줄 (이미 읽은 이름과 같거나 한 글자만 다른 줄)
        for d in permits:
            for i, t in enumerate(d.all_page_texts()):
                if not accept_page(t):
                    continue
                for ln in t.split('\n'):
                    w = re.sub(r'\s', '', ln)
                    if not re.fullmatch(r'[가-힣]{3,4}', w) or w in labels:
                        continue
                    if any(in_accept(s_) and s_.file == d.name for s_ in reads.get(w, [])):
                        break
                    if any(near(w, k) for k in list(reads)):
                        reads.setdefault(w, []).append(Source(d.name, f'{i + 1}쪽 신고인 성명(성명 칸 글자와 떨어져 판독)', sha256=d.sha256))
                        break
        scan = lambda s_: self._scan_source(s_)
        if len(reads) == 1:
            only = next(iter(reads))
            f.sources = reads[only]
            if all(scan(s_) for s_ in f.sources) and not self._typed_has(only) and not f.need:
                f.need = '스캔 판독값입니다. 원본의 신고인 성명과 한 번 대조하세요.'
            return
        typed = [k for k in reads if self._typed_has(k)]
        acc = [k for k in reads if any(in_accept(s_) for s_ in reads[k])]
        order = sorted(reads, key=lambda k: -len(reads[k]))
        if len(acc) == 1:
            chosen, why, sure = acc[0], '신고수리증 신고인 칸의', typed == acc
        elif len(typed) == 1:
            chosen, why, sure = typed[0], '기초자료에 직접 입력된 글자와 같은', True
        else:
            chosen, why, sure = order[0], '더 여러 번 나온', False
        if not sure:
            # 4.0.4 (밍굴 12-16 07:39 "다시 물어보지 않게"): 사람에게 이름을 고르게 하지 않고 정한다.
            # ① 업체 도장 폴더에 판독 후보 가운데 한 이름의 도장 파일만 있으면 그 이름(밍굴이 만들어 둔 도장의 글자)
            # ② 아니면 신고수리증 신고인 칸의 이름(공문 기준: 수허가자 = 신고수리증의 신고인, 12-16 02:00)
            close = [k for k in reads if k == chosen or near(k, chosen)]
            sealed = [k for k in close if _has_person_seal(k)]
            if len(sealed) == 1:
                chosen, why, sure = sealed[0], '업체 도장 폴더에 같은 이름의 도장 파일이 있는', True
            elif len(acc) == 1:
                sure = True
        others = [k for k in reads if k != chosen]
        where = lambda k: ('신고수리증' if any(in_accept(s_) for s_ in reads[k]) else '공문 수신') + (f' {len(reads[k])}곳' if len(reads[k]) > 1 else '')
        f.value, f.sources, f.status = chosen, list(reads[chosen]), '확인'
        f.alternatives = [(k, s_) for k in others for s_ in reads[k]]
        ocr_like = [k for k in others if near(k, chosen)]
        far = [k for k in others if not near(k, chosen)]
        if ocr_like:
            L.note(f'수허가자 성명: 판독이 ‘{chosen}’({where(chosen)})과 ' + ', '.join(f'‘{k}’({where(k)})' for k in ocr_like)
                   + f'로 갈려 {why} ‘{chosen}’로 적었습니다. 원본과 한 번 대조하세요.', '판독')
            if sure:
                L.note(f'수허가자 성명: 스캔 판독이 갈려 {why} ‘{chosen}’로 정했습니다(자동 판단).', '자동')
            if not sure:
                text = (f'신고인(수허가자) 성명이 스캔에서 ‘{chosen}’({where(chosen)})과 ' + ', '.join(f'‘{k}’({where(k)})' for k in ocr_like)
                        + f'로 다르게 읽혔습니다. 지금은 ‘{chosen}’로 적었습니다. 원본을 보고 아래 ‘수허가자 또는 매수자’ 칸에서 맞는 이름을 누른 뒤 다시 만드세요.')
                self.name_doubt = dict(chosen=chosen, others=ocr_like, text=text)
                f.need = f'스캔 판독이 ‘{chosen}’, ' + ', '.join(f'‘{k}’' for k in ocr_like) + '로 갈립니다. 원본과 대조해 맞는 이름을 고르세요.'
        if far:
            L.note(f'수허가자 성명: ‘{chosen}’({where(chosen)}) 말고 ' + ', '.join(f'‘{k}’({where(k)})' for k in far)
                   + f'도 읽혔습니다. {why} ‘{chosen}’를 수허가자로 적었으니 확인하세요.', '충돌')

    def _scan_source(self, src):
        """근거가 스캔 쪽을 글자 읽기(OCR)로 읽은 것인지."""
        if src is None:
            return False
        d = next((x for x in self.docs if x.name == src.file), None)
        m = re.match(r'(\d+)쪽', src.loc or '')
        return bool(d is not None and m and (int(m.group(1)) - 1) in getattr(d, 'ocr', {}))

    def _typed_has(self, name):
        """이름이 직접 입력된 글자(엑셀 칸, PDF 글자층)에 그대로 있는지."""
        n = re.sub(r'\s', '', str(name))
        return any(n in re.sub(r'\s', '', d.text or '') for d in self.docs if d.in_scope and d.group in ('permit', 'design'))

    def _majority(self, key):
        """같은 항목이 여러 쪽에서 다르게 판독됐으면(스캔 글자 오독) 가장 여러 번 나온 값을 쓴다."""
        f = self.L.facts.get(key)
        if f is None or f.value is None or not f.alternatives:
            return
        import collections
        norm = lambda v: re.sub(r'\s+', '', str(v))
        cnt = collections.Counter({norm(f.value): len(f.sources)})
        first = {norm(f.value): (f.value, f.sources[0] if f.sources else None)}
        for v, src in f.alternatives:
            cnt[norm(v)] += 1
            first.setdefault(norm(v), (v, src))
        best, n = cnt.most_common(1)[0]
        if best != norm(f.value) and n > cnt[norm(f.value)]:
            old = f.value
            v, src = first[best]
            self.L.note(f'{f.label}: 판독이 ‘{old}’ {cnt[norm(old)]}곳, ‘{v}’ {n}곳으로 갈려 더 여러 번 나온 ‘{v}’로 적었습니다. 원본과 한 번 대조하세요.', '판독')
            f.alternatives = [(a, s_) for a, s_ in f.alternatives if norm(a) != best] + [(old, f.sources[0] if f.sources else None)]
            f.value = v
            f.sources = [s_ for a, s_ in [first[best]] if s_] + f.sources[:0]

    def _permit_areas(self, permits):
        """신고수리증·공문에 적힌 수리 면적(ha) 후보. 소반 범위를 정하는 데만 쓰고 원장에는 올리지 않는다."""
        scratch = Ledger()
        for d in permits:
            try:
                d.run_ocr()
                ce.read_permit(d, scratch, None)
            except Exception:
                return []
        out = []
        for v in [scratch.get('acceptAreaHa')] + list(scratch.get('acceptAreaCandidates') or []):
            try:
                if v and float(v) > 0 and float(v) not in out:
                    out.append(float(v))
            except (TypeError, ValueError):
                continue
        return out

    def _scope_by_permit(self, accepted):
        """기초자료에 소반이 여럿인데 수리 면적이 그중 일부의 합과 같으면 그 소반들만 이번 신고 대상으로 본다.

        (예: 기초자료 1.2ha + 3.7ha, 신고수리증 3.7ha → 3.7ha 소반만.) 전체 합과 같거나, 맞는 조합이 없거나 둘 이상이면 그대로 둔다.
        돌려주는 값: True(좁혔음) / False(수리 면적이 전체 합과 같아 그대로 둠) / None(판단할 근거가 없음).
        """
        areas = [cp.get('areaHa') for cp in self.comps]
        if not accepted or not all(areas) or len(self.comps) > 10:
            return None
        near = lambda x: any(abs(float(a) - x) < 0.0051 for a in accepted)
        if near(sum(areas)):
            return False
        import itertools
        hits = [combo for n in range(1, len(self.comps)) for combo in itertools.combinations(range(len(self.comps)), n)
                if near(sum(areas[i] for i in combo))]
        if len(hits) != 1:
            return None
        keep = [self.comps[i] for i in hits[0]]
        drop = [cp for cp in self.comps if not any(cp is k for k in keep)]
        self.L.note('신고수리증의 수리 면적 %gha가 기초자료 소반 %s(%s)의 면적 합과 같아 이 소반만 이번 신고 대상으로 보았습니다. 넣지 않은 소반: %s. '
                    '수리증의 벌채 구역과 한 번 대조하세요.' % (
                        sum(cp['areaHa'] for cp in keep), ', '.join(cp['label'] for cp in keep),
                        ' + '.join(f'{cp["areaHa"]:g}ha' for cp in keep),
                        ', '.join(f'{cp["label"]}({cp["areaHa"]:g}ha)' for cp in drop)), '범위')
        self.comps = keep
        return True

    def _scope_by_plan(self, docs):
        """기초자료에 소반이 여럿인데 경영계획의 임목생산 계획(주벌·간벌)이 그중 일부에만 잡혀 있으면 그 소반만 이번 신고 대상으로 본다.

        (예: 1-0-1 1.2ha는 숲가꾸기 계획만, 1-0-2 3.7ha는 주벌 모두베기 계획 → 1-0-2만.) 공문에서 수리 면적을 읽지 못했을 때만 쓴다.
        계획 줄마다 소반 표시와 면적이 한 소반에 맞아야 하고, 맞는 소반이 전부이거나 없으면 그대로 둔다.
        """
        plans = []
        for d in docs:
            for p in getattr(d, 'production_plan', None) or []:
                if p.get('areaHa') and p not in plans:
                    plans.append(p)
        if not plans or len(self.comps) > 10:
            return None
        picked = []
        for p in plans:
            same_area = [cp for cp in self.comps if cp.get('areaHa') and abs(float(cp['areaHa']) - p['areaHa']) < 0.0051]
            hits = [cp for cp in same_area if p.get('label') and cp.get('label') == p['label']] or same_area
            if len(hits) != 1:
                return None
            if not any(hits[0] is k for k in picked):
                picked.append(hits[0])
        if not picked or len(picked) == len(self.comps):
            return None
        keep = [cp for cp in self.comps if any(cp is k for k in picked)]
        drop = [cp for cp in self.comps if not any(cp is k for k in picked)]
        kinds = '·'.join(dict.fromkeys(x for p in plans for x in (p.get('kind'), {'모두': '모두베기', '솎아': '솎아베기'}.get(p.get('work'), p.get('work'))) if x))
        self.L.note('기초자료의 경영계획(임목생산 계획%s)에 벌채가 잡힌 소반은 %s뿐이라 이 소반만 이번 신고 대상으로 보았습니다. 넣지 않은 소반: %s. '
                    '공문의 벌채 구역과 한 번 대조하세요.' % (
                        ' · ' + kinds if kinds else '',
                        ', '.join(f'{cp["label"]}({cp["areaHa"]:g}ha)' for cp in keep),
                        ', '.join(f'{cp["label"]}({cp["areaHa"]:g}ha)' for cp in drop)), '범위')
        self.comps = keep
        return True

    def _merge_species_books(self, prev, cp, addr):
        """한 소반의 재적조서를 수종마다 다른 엑셀 파일로 받은 경우(1-1(리).xlsx, 1-2(소).xlsx …) 한 소반으로 합친다.

        조건: 임소반이 같고, 전체 면적·표준지면적이 서로 어긋나지 않으며, 수종이 겹치지 않는다(겹치면 같은 표의 사본이거나 다른 판이다).
        합친 뒤 표본 본수·본수 추계·재적 합계를 다시 계산한다.
        """
        def names(c):
            return {yield_rules.canonical(r['speciesRaw'], addr)[0] or r['speciesRaw'] or '' for r in c.get('rows') or []}

        if cp.get('part') or prev.get('part') or cp.get('fullCount') or prev.get('fullCount'):
            return False
        a, b = names(prev), names(cp)
        if not a or not b or a & b:
            return False
        for k in ('areaHa', 'plotM2'):
            if prev.get(k) and cp.get(k) and abs(float(prev[k]) - float(cp[k])) > 1e-6:
                return False
        plan = prev if prev.get('fell') else (cp if cp.get('fell') else None)       # 벌채 계획(야장)이 있는 쪽
        stand = [c.get('standVolume') for c in (prev, cp)]
        vols = [c.get('volume') for c in (prev, cp)]
        prev['rows'] = list(prev['rows']) + list(cp['rows'])
        prev['species'] = list(prev.get('species') or []) + list(cp.get('species') or [])
        prev['sheets'] = list(prev.get('sheets') or []) + [x for x in cp.get('sheets') or [] if x not in (prev.get('sheets') or [])]
        for k in ('areaHa', 'plotM2', 'age', 'dbh', 'height', 'forestType', 'standHa', 'surveySheet', 'workType', 'purpose',
                  'fellKind', 'fellCount', 'stockTotal', 'fell', 'jimok'):
            if not prev.get(k) and cp.get(k):
                prev[k] = cp[k]
        prev['sampleCount'] = sum(r['count'] for r in prev['rows'])
        if prev.get('areaHa') and prev.get('plotM2'):
            prev['countEstimate'] = round(prev['sampleCount'] * prev['areaHa'] * 10000 / prev['plotM2'], 2)
            prev['standCount'] = prev['countEstimate']
        prev['standVolume'] = round(sum(stand), 4) if all(v is not None for v in stand) else (prev.get('stockTotal') or None)
        if plan and (plan['fell'] or {}).get('volume'):
            prev['volume'] = plan['fell']['volume']
        elif all(v is not None for v in vols):
            prev['volume'] = round(sum(vols), 4)
        prev['mergedBooks'] = prev.get('mergedBooks', 1) + 1
        key = prev['label']
        fact = self.L.facts.get(f'comp.{key}')
        if fact is not None and fact.sources:
            text = (f'면적 {prev.get("areaHa") or 0:g}ha · 표준지 {prev.get("plotM2") or 0:,.0f}㎡ · 측정 {len(prev["rows"])}행 {prev["sampleCount"]:g}본'
                    + (f' · 재적 {prev["volume"]:,.2f}㎥' if prev.get('volume') else '') + f' · 수종별 파일 {prev["mergedBooks"]}개 합침')
            self.L.put(f'comp.{key}', text, fact.label or f'소반 {key} 조사 내용', fact.sources[0], override=True)
        self.L.note(f'소반 {key}: 수종별로 나뉜 재적조서 파일 {prev["mergedBooks"]}개(수종 {", ".join(sorted(names(prev)))})를 한 소반으로 합쳤습니다.', '범위')
        return True

    def _reconcile_designs(self, pdf_rows):
        """첨부한 원표와 같은 표의 PDF 사본을 중복 합산하지 않는다."""
        addr = self.parcel.display() if self.parcel else ''

        def signature(rows):
            return sorted((yield_rules.canonical(r['speciesRaw'], addr)[0] or r['speciesRaw'] or '',
                           r['dbh'], r['height'], r['count'], r.get('unitVol') or 0) for r in rows)

        labels = {}
        for cp in self.comps:
            key = cp['label']
            if key not in labels:
                labels[key] = cp
                continue
            prev = labels[key]
            if self._merge_species_books(prev, cp, addr):
                continue
            if signature(prev['rows']) != signature(cp['rows']) or any(
                    prev.get(k) and cp.get(k) and prev[k] != cp[k] for k in ('areaHa', 'plotM2', 'volume')):
                msg = f'소반 {key}의 서로 다른 재적조서가 함께 들어왔습니다. 같은 소반의 원표를 한 건만 선택하세요.'
                self.L.note(msg, '충돌')
                self.blocking.append(msg)
            else:
                self.L.note(f'소반 {key}의 중복된 측정표는 한 번만 집계했습니다.', '검산')
        self.comps = list(labels.values())
        if len(self.comps) == 1:
            # 별지 조사서가 표준지 매목조서 뒤에 첨부돼도 한 소반이면 동일한 기초자료로 결합한다.
            cp = self.comps[0]
            cp['areaHa'] = cp.get('areaHa') or self.L.get('surveyAreaHa')
            cp['plotM2'] = cp.get('plotM2') or self.L.get('plotAreaM2')
            if cp.get('areaHa') and not cp.get('volume') and cp.get('perHaVolume') is not None:
                cp['volume'] = round(cp['areaHa'] * cp['perHaVolume'], 2)
            if cp.get('areaHa') and cp.get('plotM2') and cp.get('sampleCount') and not cp.get('countEstimate'):
                cp['countEstimate'] = round(cp['sampleCount'] * cp['areaHa'] * 10000 / cp['plotM2'], 2)
        if not pdf_rows or not self.comps:
            return
        measured = [r for cp in self.comps for r in cp['rows']]
        if not measured:
            return
        if signature(measured) == signature(pdf_rows):
            self.L.note('소반별 재적조서와 PDF의 측정행이 같아 소반별 원표만 집계했습니다.', '검산')
        else:
            msg = (f'소반별 재적조서 {len(measured)}행과 PDF {len(pdf_rows)}행이 달라 소반별 원표를 적용했습니다. '
                   '별개 소반이 포함됐는지 원본을 확인하세요.')
            self.L.note(msg, '충돌')
            self.blocking.append(msg)
        pdf_rows.clear()

    def _design_comps(self, pdf_rows):
        """엑셀 기초자료의 소반 정보를 원장에 올린다. 소반이 하나면 예전(한 장) 방식 값으로도 적는다."""
        L = self.L
        if not self.comps:
            return
        addr = self.parcel.display() if self.parcel else ''
        for cp in self.comps:
            if cp.get('plotReview344'):
                warning = cp['plotReview344']
                if warning not in self.blocking:
                    self.blocking.append(warning)
                    L.note(warning, '확인')
            elif cp.get('plotAuto404') and not any(tx == cp['plotAuto404'] for _, tx in L.notes):
                L.note(cp['plotAuto404'], '자동')
            crows = []
            said = set()
            shown = 0
            whole = self.options.get('heightStyle', 'display') != 'raw'
            for r in cp['rows']:
                nm, note = yield_rules.canonical(r['speciesRaw'], addr)
                if note and note not in said:
                    said.add(note)
                    L.note(f'수종 적용: {note} (기초자료 소반 {cp["label"]})', '수종')
                height, unit = r['height'], r['unitVol']
                if (whole and isinstance(height, float) and abs(height - round(height)) > 1e-9 and not r.get('measured')
                        and not cp.get('volumeByRow') and not cp.get('planMeasured') and not cp.get('sourceGrid')):
                    # 재적조서의 수고는 평균값(예: 9.6)이고 인쇄본에는 정수(10)로 보인다. 제출본도 보이는 정수로 적는다.
                    height, unit = float(math.floor(height + 0.5)), None
                    r['height'], r['unitVol'] = height, None
                    shown += 1
                crows.append(dict(species=nm or r['speciesRaw'], dbh=r['dbh'], height=height, count=r['count'], unitVol=unit, measured=r.get('measured'), src=f'기초자료 {r["src"]}'))
            if shown:
                L.note(f'소반 {cp["label"]}: 재적조서의 평균 수고가 소수인 {shown}줄은 인쇄본에 보이는 정수 수고로 적었습니다(제출본 방식, 단재적은 양식의 수간재적표 기준).', '산식')
            cp['crows'] = crows
            names = []
            for r in crows:
                if r['species'] not in names and species.info(r['species']):
                    names.append(r['species'])
            cp['names'] = names
        # 소반이 둘 이상이거나 솎아베기(소반 전체 ≠ 벌채 수량)가 있으면 소반별 수량표·조사서 줄로 쓴다
        self.multi = len(self.comps) > 1 or any(cp.get('thin') for cp in self.comps)
        src0 = L.facts[f'comp.{self.comps[0]["label"]}'].sources[0]
        areas = [cp['areaHa'] for cp in self.comps if cp.get('areaHa')]
        if len(areas) == len(self.comps):
            L.put('fellingAreaHa', round(sum(areas), 4), '벌채면적(ha)', Source(src0.file, '산림조사야장 벌채 면적' + (' 합계' if self.multi else ''), sha256=src0.sha256))
        vols = [cp['volume'] for cp in self.comps if cp.get('volume')]
        if len(vols) == len(self.comps):
            L.put('fellingVolume', round(sum(vols), 2), '벌채재적(㎥)', Source(src0.file, '산림조사야장 벌채 재적' + (' 합계' if self.multi else ''), sha256=src0.sha256))
        from .collecting344 import removal_count
        ests = [removal_count(cp) for cp in self.comps]
        if all(e is not None for e in ests):
            L.put('fellingCount', float(sum(math.floor(e + 0.5) for e in ests)), '벌채 본수',
                  Source(src0.file, '신고조서 벌채 본수' if any(cp.get('fellCount') for cp in self.comps) else '재적조서 표본 본수 × 면적 ÷ 표준지면적', sha256=src0.sha256), status='계산')
        wts = []
        for cp in self.comps:
            if cp.get('workType') and cp['workType'] not in wts:
                wts.append(cp['workType'])
        if wts:
            L.put('workType', ','.join(wts), '작업종', Source(src0.file, '신고조서·산림조사야장 벌채종' + (' (소반별)' if len(wts) > 1 else ''), sha256=src0.sha256))
        kinds = {(cp.get('fellKind'), cp.get('purpose')) for cp in self.comps if cp.get('purpose')}
        if len(kinds) == 1:
            kind, purpose = kinds.pop()
            L.put('designPurpose', purpose, '기초자료 벌채 계획', Source(src0.file, f'산림조사야장 벌채 ‘{kind}’', sha256=src0.sha256), note=f'벌채 계획 ‘{kind}’')
        if not self.multi:
            cp = self.comps[0]
            if cp.get('plotM2'):
                L.put('plotAreaM2', cp['plotM2'], '표준지면적(㎡)', src0)
            if cp.get('areaHa'):
                L.put('surveyAreaHa', cp['areaHa'], '전체 면적(ha)', src0)
            if cp.get('standHa') and cp.get('areaHa') and cp['standHa'] > cp['areaHa'] + 0.005:
                # 벌채가 소반의 일부: 조사서 일반현황은 소반 전체(면적·총축적), 벌채예정 수량과 수량표는 벌채 면적 기준
                where = Source(src0.file, f'시트 [{cp.get("surveySheet", "")}] 소반 면적·총축적', sha256=src0.sha256)
                L.put('standAreaHa', cp['standHa'], '소반 면적(ha)', where, note='일반현황은 소반 전체, 벌채예정 수량은 벌채 면적 기준')
                if cp.get('stockTotal'):
                    L.put('standVolume', round(cp['stockTotal'], 2), '소반 전체 재적(㎥)', where)
            for k, key, lab in [('age', 'ageText', '임령'), ('dbh', 'avgDbh', '평균가슴높이지름(㎝)'), ('height', 'avgHeight', '평균수고(m)')]:
                if cp.get(k):
                    L.put(key, cp[k], lab, Source(src0.file, f'시트 [{cp.get("surveySheet", "")}]', sha256=src0.sha256))
            for r in cp['rows']:
                pdf_rows.append(dict(speciesRaw=r['speciesRaw'], dbh=r['dbh'], height=r['height'], count=r['count'], unitVol=r['unitVol'], vol=r['vol'], page=r['src']))

    def _official_comps(self):
        """공문·기초자료에 단위와 항목이 명시된 값만 채택한다."""
        L = self.L
        if not self.comps:
            return
        from .collecting344 import removal_count, reconcile_remain
        fl = lambda x: float(math.floor(float(x) + 0.5))
        for cp in self.comps:
            vol = cp.get('volume')
            est = removal_count(cp)
            cp['fellEstimate'] = est
            cp['officialVolume'], cp['officialCount'] = vol, (fl(est) if est is not None else None)
            cp['volumeFrom'] = cp['countFrom'] = '기초자료'
            if cp.get('thin'):
                stand = cp.get('standCount') or cp.get('countEstimate')
                cp['standCountOfficial'] = stand if cp.get('fromRemoval') else (fl(stand) if stand else None)
                rem = cp.get('remainCount')
                cp['officialRemain'], cp['remainFrom'] = (fl(rem) if rem is not None else None), '기초자료'
                if cp.get('fromRemoval'):
                    cp['officialRemain'] = rem
                    cp['remainFrom'] = '표본 환산 전체 − 제거량 시트의 소반 벌채 본수'
                if cp['standCountOfficial'] and cp['officialRemain'] is not None and cp.get('fellCount') is None and cp['officialRemain'] <= cp['standCountOfficial']:
                    cp['officialCount'] = float(cp['standCountOfficial'] - cp['officialRemain'])
                    cp['countFrom'] = f"소반 전체 − 잔존본수({cp['remainFrom']})"
            # 표준지 환산치 근처의 숫자나 합계 차액으로 소반 값을 추정하지 않는다.
            official332.apply_detail(self, cp)
            # 한 소반의 솎아베기도 조사서의 잔존 열 때문에 multi=True이다.
            if len(self.comps) == 1 and cp.get('thin'):
                for field, key, label in [('officialCount','acceptCount','countFrom'), ('officialVolume','acceptVolume','volumeFrom')]:
                    if L.get(key) is not None:
                        cp[field], cp[label] = L.get(key), '공문'
            reconcile_remain(self, cp)
        for cp in self.comps:
            vol, est = cp.get('volume'), cp.get('fellEstimate')
            if not cp.get('thin'):
                cp['standCountOfficial'] = cp.get('officialCount')
            base = L.facts[f'comp.{cp["label"]}'].sources[0]
            def basis(key):
                local = getattr(self,'official_details',{}).get((cp['label'],key))
                if local:
                    return local[1]
                return L.facts[key].sources[0] if len(self.comps)==1 and L.get(key) is not None and cp.get('thin') else base
            if cp.get('officialVolume') is not None:
                L.put(f'comp.{cp["label"]}.volume', cp['officialVolume'], f'소반 {cp["label"]} 벌채 재적(㎥)',
                      basis('acceptVolume'),
                      note=f'{cp["volumeFrom"]} 값' + (f' (기초자료 {vol:g}㎥)' if cp['volumeFrom'] == '신고수리증' and abs(cp['officialVolume'] - vol) > 1e-9 else '')
                      + (f' · 소반 전체 재적 {cp["standVolume"]:g}㎥' if cp.get('thin') and cp.get('standVolume') else ''))
            if cp.get('officialCount') is not None:
                how = ''
                if cp.get('thin') and cp.get('standCountOfficial') and cp.get('officialRemain') is not None:
                    how = f' (소반 전체 {cp["standCountOfficial"]:,.0f}본 − 잔존 {cp["officialRemain"]:,.0f}본)'
                elif est and cp.get('areaHa') and cp.get('plotM2') and not cp.get('fellCount'):
                    how = f' (표본 {cp["sampleCount"]:g}본×{cp["areaHa"] * 10000:,.0f}㎡÷{cp["plotM2"]:,.0f}㎡ = {est:,.1f}본)'
                L.put(f'comp.{cp["label"]}.count', cp['officialCount'], f'소반 {cp["label"]} 벌채 본수',
                      basis('acceptCount'),
                      status='확인' if '공문' in cp['countFrom'] or cp.get('fellCount') is not None else '계산', note=f'{cp["countFrom"]} 값' + how)
            if cp.get('thin') and cp.get('officialRemain') is not None:
                L.put(f'comp.{cp["label"]}.remain', cp['officialRemain'], f'소반 {cp["label"]} 잔존본수',
                      src if cp.get('remainFrom') == '신고수리증' and src else base, status='확인', note=f'{cp.get("remainFrom")} 값')
        if self.multi:
            for key, field, accepted, label, unit in (
                    ('fellingVolume', 'officialVolume', 'acceptVolume', '벌채재적', '㎥'),
                    ('fellingCount', 'officialCount', 'acceptCount', '벌채 본수', '본')):
                vals = [cp.get(field) for cp in self.comps]
                confirmed = L.get(accepted)
                if None in vals:
                    if confirmed is not None:
                        L.put(key, confirmed, label, L.facts[accepted].sources[0], note='신고수리증 계', override=True)
                    continue
                total = round(sum(vals), 2)
                if confirmed is not None and abs(confirmed - total) >= 0.005:
                    msg = f'공문·수리증의 {label} 합계({confirmed:,.2f}{unit})와 소반별 합계({total:,.2f}{unit})가 다릅니다.'
                    L.note(msg, '충돌')
                    self.blocking.append(msg)
                    L.put(key, confirmed, label, L.facts[accepted].sources[0], override=True,
                          note='공문 합계 적용 · 소반별 근거는 확인 필요')
                    continue
                L.put(key, total, label, Source('소반별 재적조서·신고수리증', ' + '.join(cp['label'] for cp in self.comps)),
                      status='계산', note='소반별 합계', override=True)

    def _restore_official(self):
        if getattr(self, 'official344', None):
            from . import official344
            official344.reapply(self)

    def _apply_extension(self):
        """변경 기간은 연장 공문을 따르되 D13·J13은 최초 허가(매각)의 번호와 일자를 유지한다."""
        L = self.L
        ext = L.get('extPeriod')
        if not ext:
            return
        before = L.get('extPeriodBefore') or L.get('permitPeriod')
        rx = r'(20\d\d)[.\-/년]\s*(\d{1,2})[.\-/월]\s*(\d{1,2})'
        iso = lambda t: ['%s.%02d.%02d' % (y, int(m), int(d)) for y, m, d in re.findall(rx, str(t or ''))]
        ext_d, before_d = iso(ext), iso(before)
        period = ext
        if ext_d and before_d and before_d[0] < ext_d[0] <= ext_d[-1]:
            # 실제 제출본 방식: 허가기간 = 당초 시작일 ~ 연기된 종료일 (연기 기간만 적지 않는다)
            period = f'{before_d[0]} ~ {ext_d[-1]}'
        L.put('permitPeriod', period, '허가기간', L.facts['extPeriod'].sources[0],
              note=f'당초 시작일 ~ 기간연기 수리 공문의 연기 종료일 (당초 {before or "미확인"}, 연기 {ext})', override=True)
        L.note(f'허가기간: 기간연기 수리 공문에 따라 {before or "당초 기간"} → {period}로 적었습니다(연기 기간 {ext}).', '확인')

    def _official(self):
        """신고수리증·허가증의 수리 면적·본수·재적이 기초자료(신청) 값과 다르면 수리 값을 쓴다."""
        L = self.L
        area_keys = ['fellingAreaHa'] if (L.get('acceptMultiCompartment') or self.multi) else ['fellingAreaHa', 'surveyAreaHa', 'surveyAreaHaGeneral']
        pairs = [('acceptAreaHa', area_keys, 'ha'),
                 ('acceptCount', ['fellingCount'], '본'), ('acceptVolume', ['fellingVolume'], '㎥')]
        # 판독 순서가 바뀌어 경영계획구 면적이 먼저 읽힌 경우: 수리증에 적힌 ha 값 중 기초자료의 벌채면적과 같은 값이 있으면 그 값이 수리 면적이다
        cands = L.get('acceptAreaCandidates') or []
        design = L.get('fellingAreaHa')
        if 'acceptAreaHa' in getattr(self, 'official344', {}) or (L.get('acceptAreaHa') is not None and L.facts['acceptAreaHa'].note == '공문 명시값'):
            pass  # 공문에 벌채면적이 명시되면 사업면적이나 표준지 면적으로 교체하지 않는다.
        elif design is not None and L.get('acceptAreaHa') is not None and abs(float(L.get('acceptAreaHa')) - float(design)) > 1e-6 \
                and any(abs(float(c) - float(design)) < 1e-6 for c in cands):
            L.note(f'신고수리증에 {", ".join(f"{c:g}ha" for c in cands)}가 함께 적혀 있어, 기초자료 벌채면적과 같은 {float(design):g}ha를 수리 면적으로 적었습니다(다른 값은 경영계획구 면적).', '확인')
            L.put('acceptAreaHa', float(design), '수리 면적(ha)', L.facts['acceptAreaHa'].sources[0], override=True)
        elif self.comps and design is not None and L.get('acceptAreaHa') is not None and abs(float(L.get('acceptAreaHa')) - float(design)) > 1e-6:
            # 엑셀 기초자료의 소반 면적 합과 맞는 값이 수리증에서 판독되지 않았다: 사업면적(경영계획구)일 수 있어 기초자료 값을 둔다
            L.note(f'신고수리증에서 읽은 {float(L.get("acceptAreaHa")):g}ha가 기초자료 벌채면적 {float(design):g}ha와 달라(사업면적일 수 있음) 기초자료 값을 적었습니다. 수리증의 벌채면적을 확인하세요.', '확인')
            pairs = pairs[1:]
        if self.multi:
            pairs = [p_ for p_ in pairs if p_[0] == 'acceptAreaHa']      # 소반별 재적·본수는 따로 맞춘다
        for pk, keys, unit in pairs:
            pv = L.get(pk)
            if pv is None:
                continue
            src = L.facts[pk].sources[0]
            for k in keys:
                f = L.facts.get(k)
                if f is not None and f.value is not None and abs(float(f.value) - float(pv)) > 1e-6:
                    L.note(f'{f.label}: 기초자료(신청) {f.value:g}{unit} → 신고수리증(수리) {pv:g}{unit}로 적었습니다.', '확인')
                L.put(k, pv, (f.label if f is not None and f.label else k), src, status='확인', note='신고수리증(수리) 값', override=True)

    def _measurement(self, pdf_rows):
        addr = self.parcel.display() if self.parcel else ''
        if self.multi:
            self.measure = [r for cp in self.comps for r in cp['crows']]
            if self.linked and self.linked['values'].get('measurement'):
                self.L.note('소반이 여러 개라 수량표 측정행은 이번 기초자료(소반별 재적조서)에서 읽었습니다. 기존 작성본의 수량표 한 장은 쓰지 않았습니다.', '연결')
            return
        rows = []
        for r in pdf_rows:
            name, note = yield_rules.canonical(r['speciesRaw'], addr)
            where = f'{r["page"]}쪽' if isinstance(r['page'], int) else str(r['page'])
            if note and not self.comps:
                self.L.note(f'수종 적용: {note} (기초자료 {where})', '수종')
            rows.append(dict(species=name or r['speciesRaw'], dbh=r['dbh'], height=r['height'], count=r['count'],
                             unitVol=r['unitVol'], src=f'{r.get("sourceFile", "기초자료")} {where}'))
        lk = self.linked['values'].get('measurement', (None,))[0] if self.linked else None
        if lk:
            lrows = [dict(species=x['species'] if x.get('legacy') else yield_rules.canonical(x['species'], addr)[0] or x['species'],
                          legacy=x.get('legacy'),
                          dbh=x['dbh'], height=x['height'], count=x['count'], row=x.get('row'),
                          unitVol=x.get('unitVol') if isinstance(x.get('unitVol'), (float, int)) else None) for x in lk]
            same = len(lrows) == len(rows) and all(
                a['species'] == b['species'] and a['dbh'] == b['dbh'] and a['height'] == b['height'] and a['count'] == b['count']
                for a, b in zip(lrows, rows))
            if rows and not same:
                self.L.note(f'수량표 측정행: 기초자료 {len(rows)}행과 작성본 {len(lrows)}행이 달라 이번 기초자료를 적용했습니다.', '충돌')
            elif rows:
                self.L.note(f'수량표 측정행 {len(rows)}행: 기초자료 수종별 조사결과서와 작성본 수량표가 행·수종·흉고·수고·본수까지 같습니다.', '검산')
            if rows:
                self.measure = rows
                return
            self.measure_linked = True
            self.measure = [dict(r, src=f'작성본 수량표 {r.get("row", "")}행') for r in lrows]
            self.linked['cells'].append(dict(sheet=self.linked['values']['measurement'][1], cell=self.linked['values']['measurement'][2], value=f'측정 {len(lrows)}행',
                                             target=f'수량표 E{MEAS_FIRST}:H{MEAS_FIRST + len(lrows) - 1}'))
        else:
            self.measure = rows

    # ------------------------------------------------------------ deciding
    def lv(self, key):
        if not self.linked:
            return None
        v = self.linked['values'].get(key)
        return v[0] if v else None

    def use_linked(self, key, fact_key, label, target, transform=None, compare=True):
        """Take a value from the linked workbook, unless the current evidence disagrees."""
        v = self.lv(key)
        if v is None or v == '':
            return None
        vv = transform(v) if transform else v
        sheet, cell = self.linked['values'][key][1], self.linked['values'][key][2]
        origin, digest = self._field_origins.get(key, (self.linked['name'], self.linked['sha256']))
        src = Source(origin, f'{sheet}!{cell}', sha256=digest)
        f = self.L.facts.get(fact_key)
        if compare and f is not None and f.value is not None and f.status not in ('미확인',):
            norm = lambda x: parcel.short_province(re.sub(r'\s+', '', str(x)))
            if isinstance(f.value, (int, float)) and isinstance(vv, (int, float)):
                same = abs(float(f.value) - float(vv)) < 1e-6
            else:
                same = norm(f.value) == norm(vv)
            if not same:
                f.alternatives.append((vv, src))
                self.L.note(f'{f.label}: 현장 원본 ‘{f.value}’과 이전 작성본({sheet}!{cell}) ‘{vv}’이 달라 현장 원본 값을 적었습니다.', '충돌')
                return f.value
            f.sources.append(src)
            return f.value
        status = '연결작성본' if not self.linked.get('uploaded') else '확인'
        self.L.put(fact_key, vv, label, src, status=status)
        self.linked['cells'].append(dict(sheet=sheet, cell=cell, value=v, target=target))
        return vv

    def _overrides(self, keys=None):
        """화면에서 사람이 고친 값: 판독(OCR)이나 자동 판단보다 우선한다."""
        ov = self.options.get('overrides') or {}
        for k, v in ov.items():
            if k not in OVERRIDE_LABELS or v is None or str(v).strip() == '' or (keys is not None and k not in keys):
                continue
            v = str(v).strip()
            if k == 'permitDate':
                m = re.search(r'(20\d\d)\D+(\d{1,2})\D+(\d{1,2})', v)
                if not m:
                    continue
                v = '%s-%02d-%02d' % (m.group(1), int(m.group(2)), int(m.group(3)))
            f = self.L.facts.get(k)
            old = f.value if f is not None else None
            self.L.put(k, v, OVERRIDE_LABELS[k], Source('직접 입력', '화면에서 고친 값'), status='직접입력',
                       note=(f'자동으로 읽은 값 ‘{old}’ 대신 직접 입력한 값' if old not in (None, '') and str(old) != v else '직접 입력한 값'), override=True)
            if k in self.L.facts:
                self.L.facts[k].need = ''

    def site_text(self):
        declared = getattr(self, 'official344', {}).get('site') or self.L.get('siteParcelPermit')
        if declared and (not self.parcel or parcel.same(parcel.parse(str(declared)), self.parcel)):
            return parcel.site_address(declared, 'province', self.parcel, self.L.get('siteParcelDesign'))
        if not self.parcel:
            return self.lv('site') if self.linked and self.linked.get('uploaded') else None
        contract = self.L.get('projectContract')
        prior = self.lv('site') if (self.linked and self.linked.get('uploaded')) or (
            contract and contract == self.lv('permitNo')) else None
        return parcel.site_address(self.parcel, 'province', self.L.get('siteParcelPermit'),
                                   self.L.get('siteParcelDesign'), prior)

    def site_cell(self):
        site = self.L.get('site')
        if not site:
            return site
        return parcel.site_address(site, self.options.get('siteStyle', 'province'), self.parcel)

    def decide(self):
        L = self.L
        get = L.get
        sources34.supplement(self, getattr(self, '_field_docs', []))
        from . import collect_contract341
        collect_contract341.apply(self, getattr(self, '_contracts', ()))
        self._restore_official()
        self._overrides(OVERRIDE_EARLY)
        from . import field346
        field346.resolve(self)
        from . import fill40
        fill40.early(self)
        # 4.0.21: 조사서 합계 줄로 빈칸을 채우고, 표를 쓸 수 없으면 공문·조사서 본수·재적으로 수량표를 만든다
        from . import stand421
        stand421.apply(self)
        if self.name_doubt:
            fh = L.facts.get('holder')
            if fh is not None and fh.status == '직접입력':
                self.name_doubt = None                       # 사람이 원본과 대조해 고른 이름
            elif self.name_doubt['text'] not in self.blocking:
                self.blocking.append(self.name_doubt['text'])
        # site
        site = self.site_text()
        if site:
            L.put('site', site, '임산물 소재지', Source('이번 첨부 파일', '필지 판정'))
        if not get('authority') and getattr(self.parcel, 'sigun', ''):
            # 공문의 발신기관이 판독되지 않아도 관할 자치단체는 임산물 소재지의 시·군이다
            L.put('authority', self.parcel.sigun, '자치단체/국유림관리소', Source('임산물 소재지', '소재지의 시·군(공문 발신기관 판독 안 됨)'), status='계산')
        if not get('workType') and len({cp.get('fellKind') for cp in self.comps if cp.get('fellKind')}) == 1:
            # 야장의 벌채 계획이 ‘주벌·수종갱신’이면 모두베기, ‘간벌’이면 솎아베기(공문·기초자료에 작업종 글자가 없을 때만)
            kind_ = next(cp['fellKind'] for cp in self.comps if cp.get('fellKind'))
            guess = {'주벌': '모두베기', '수종갱신': '모두베기', '간벌': '솎아베기'}.get(kind_)
            if guess:
                L.put('workType', guess, '작업종', Source('기초자료', f'산림조사야장 벌채 계획 ‘{kind_}’'), status='판단',
                      note=f'작업종 글자가 원본에서 읽히지 않아 벌채 계획 ‘{kind_}’ 기준으로 적었습니다. 공문과 대조하세요.')
        # authority / permit
        if self.linked:
            for key, fk, lab, tgt, tf in [
                ('authority', 'authority', '자치단체/국유림관리소', '허가신청서!D11', lambda v: re.sub(r'\s+', '', v)),
                ('permitNo', 'permitNo', '벌채 허가(신고)번호', '허가신청서!D13', None),
                ('permitDate', 'permitDate', '허가(신고) 일자', '허가신청서!J13', lambda v: str(v).replace('.', '-')[:10]),
                ('permitPeriod', 'permitPeriod', '허가기간', '허가신청서!D16', None),
                ('holder', 'holder', '수허가자 또는 매수자', '허가신청서!D17', lambda v: re.sub(r'\s+', '', v)),
                ('workType', 'workType', '작업종', '허가신청서!D23', None),
            ]:
                if fk == 'permitNo' and L.facts.get('permitNo') and L.facts['permitNo'].value is None:
                    v = self.lv('permitNo')
                    f = L.facts['permitNo']
                    if v:
                        raw = re.search(r'‘([^’]+)’', f.need or '')
                        ok = raw and len(raw.group(1)) == len(str(v)) and sum(a == b for a, b in zip(raw.group(1), str(v))) >= len(str(v)) - 1
                        if ok:
                            self.use_linked(key, fk, lab, tgt, tf, compare=False)
                            L.facts['permitNo'].note = f'공문 판독값 ‘{raw.group(1)}’과 한 글자만 다르고 작성본 값과 일치해 작성본 값을 썼습니다.'
                            L.facts['permitNo'].need = ''
                            continue
                self.use_linked(key, fk, lab, tgt, tf)
        # 신청서의 벌채면적·본수가 소반별 추계보다 명확한 작성본에 한해 빈칸을 보완한다.
        if self.linked and not self.multi:
            if not get('fellingAreaHa') and isinstance(self.lv('fellingAreaM2'), (int, float)):
                self.use_linked('fellingAreaM2', 'fellingAreaHa', '벌채면적(ha)', '미이용예정수량조사서!E17',
                                transform=lambda x: x / 10000)
            if not get('fellingCount') and isinstance(self.lv('fellingCount'), (int, float)):
                self.use_linked('fellingCount', 'fellingCount', '벌채 본수', '미이용예정수량조사서!H17')
        # felling area/count/volume (official)
        if get('fellingAreaHa') is not None:
            L.put('fellingAreaM2', round(get('fellingAreaHa') * 10000), '벌채면적(㎡)', L.facts['fellingAreaHa'].sources[0], status='계산',
                  note='벌채면적(ha)×10,000')
        # purpose: 공문·기초자료(원본)의 표시를 먼저 쓰고, 원본에 없을 때만 작성본 체크를 쓴다
        linked_purpose = None
        if self.linked:
            labs = checked_labels([self.lv('purpose1'), self.lv('purpose2'), self.lv('purpose3'), self.lv('purpose4')])
            linked_purpose = ' · '.join(p for p in PURPOSES if p.replace(' ', '') in labs) or None
        purpose, psrc, how = None, None, ''
        official_purpose = getattr(self, 'official344', {}).get('purpose')
        if official_purpose:
            purpose, psrc, how = official_purpose, L.facts['purpose'].sources[0], '최근 벌채 공문·붙임의 벌채목적'
        mark_ = get('surveyPurposeMark')
        self.purpose_mark = mark_
        if not purpose:
            for d in sorted(self.docs, key=lambda doc: doc.group != 'permit'):
                if d.group not in ('permit', 'design') or not d.in_scope:
                    continue
                # 4.0.21: 신고수리증의 벌채 종류가 기초자료 문구보다 먼저다(공문 우선)
                h421 = getattr(self, '_fill40', {}).get('purpose')
                if d.group=='design' and h421 and re.search('수리증|수리조서|허가증', h421[1].label()):
                    purpose, psrc, how = h421
                    break
                if d.group=='design' and mark_ and purpose_from(mark_):
                    purpose = purpose_from(mark_)
                    psrc, how = L.facts['surveyPurposeMark'].sources[0], f'기초자료 벌채목적 표시 ‘{mark_}’'
                    break
                if getattr(d, 'wrong_round', False):
                    continue
                for i, t in enumerate(d.all_page_texts()):
                    term = page_purpose(t, d.group == 'permit')
                    if term:
                        purpose = ' · '.join(filter(None, (purpose_from(x) for x in term.split(' · '))))
                        psrc, how = Source(d.name, f'{i + 1}쪽 ‘{term}’', sha256=d.sha256), f'원본 문구 ‘{term}’'
                        break
                if purpose:
                    break
        if not purpose and mark_ and purpose_from(mark_):
            purpose = purpose_from(mark_)
            psrc, how = L.facts['surveyPurposeMark'].sources[0], f'기초자료 벌채목적 표시 ‘{mark_}’'
        if not purpose and get('contractPurpose'):
            purpose = get('contractPurpose')
            psrc, how = L.facts['contractPurpose'].sources[0], '공사계약서 사업명'
        hint40 = getattr(self, '_fill40', {}).get('purpose')
        if not purpose and hint40:
            purpose, psrc, how = hint40                    # 4.0: 모두베기 뒤 다른 수종 식재 계획 → 수종갱신
        if not purpose and self.fire_damage != self.pine_wilt:
            purpose = '산불 피해목' if self.fire_damage else '산림병해충 방제'
            psrc = L.facts['fireDamage' if self.fire_damage else 'pineWilt'].sources[0]
            how = '현장 사업 표시'
        if not purpose and get('designPurpose'):
            purpose = purpose_from(get('designPurpose'))
            if purpose:
                psrc, how = L.facts['designPurpose'].sources[0], f'기초자료 산림조사야장의 {L.facts["designPurpose"].note}'
        if linked_purpose and purpose in linked_purpose.split(' · '):
            purpose = linked_purpose
            how += ' 및 동일 작성본 복수 선택'
        if purpose:
            L.put('purpose', purpose, '벌채목적', psrc, status='확인', note=f'{how} → 신청서 ‘{purpose}’ 체크')
            if linked_purpose and linked_purpose != purpose:
                L.note(f'벌채목적: 작성본은 ‘{linked_purpose}’였지만 {how}에 따라 ‘{purpose}’로 체크했습니다.', '확인')
        elif linked_purpose:
            self.use_linked('purpose1', 'purpose', '벌채목적', '허가신청서!D19:D22', transform=lambda v: linked_purpose, compare=False)
        else:
            L.missing('purpose', '벌채목적', '벌채목적이 적힌 허가 공문 또는 기초자료(벌채예정수량조사서)를 확인하세요.')
        if not official_purpose:
            official332.update_purpose(self)
        self._worktype405()
        from . import stand421
        stand421.numbers(self, self.docs)
        stand421.tidy(self)
        # species text
        abbr = {'기타활엽수': '기활', '기타침엽수': '기침'}
        names = [r[0] for r in (get('acceptSpeciesRows') or [])]
        if get('fellingSpeciesRows'):
            fn = [r['species'] for r in get('fellingSpeciesRows')]
            if len(fn) >= len(names):
                names = fn
        names = list(dict.fromkeys(names))
        extra = get('acceptSpeciesNames') or []
        if extra and len(extra) > len(names):          # 수량 행에서 수종명이 떨어져 나간 경우: 수리증에 적힌 이름을 쓴다
            names = list(dict.fromkeys(extra))
        if self.comps:
            cn = []
            for cp in self.comps:
                for n in cp['names']:
                    if n not in cn:
                        cn.append(n)
            if cn:
                L.put('speciesText', ','.join(cn), '수종', Source('기초자료', '소반별 재적조서 수종'), override=True)
        elif names:
            L.put('speciesText', ','.join(abbr.get(n, n) for n in names), '수종', Source('신고수리증·기초자료', '수종별 수량'))
        elif self.linked and self.lv('speciesText'):
            self.use_linked('speciesText', 'speciesText', '수종', '허가신청서!J23', compare=False)
        # collection plan values: only from the linked/uploaded workbook
        for key, fk, lab, tgt in [('collectAreaM2', 'collectAreaM2', '수집면적(㎡)', '허가신청서!D29'),
                                  ('collectAreaM2Survey', 'collectAreaM2', '수집면적(㎡)', '미이용예정수량조사서!E25'),
                                  ('collectPeriod', 'collectPeriod', '수집기간', '허가신청서!D30'),
                                  ('collectReason', 'collectReason', '별도 수집 또는 변경사유', '허가신청서!D31'),
                                  ('writtenDate', 'writtenDate', '신청서 작성일', '허가신청서!A37'),
                                  ('surveyDate', 'surveyDate', '조사서 작성일', '미이용예정수량조사서!A32'),
                                  ('authorTitle', 'authorTitle', '조사서 작성자 자격', '미이용예정수량조사서!J33'),
                                  ('author', 'author', '조사서 작성자', '미이용예정수량조사서!R33'),
                                  ('authorLicense', 'authorLicense', '조사서 작성자 자격번호', '미이용예정수량조사서!J34')]:
            if self.linked:
                convert = sources34.area_m2 if fk == 'collectAreaM2' else None
                if convert and not convert(self.lv(key)):
                    continue
                self.use_linked(key, fk, lab, tgt, transform=convert, compare=True)
        # 밍굴 기준(2026-12-07): 수집면적=벌채면적, 수집기간=벌채 종료일+3개월, 작성일·위임일=접수일, 작성자=김은기
        if get('fellingAreaM2'):
            f = L.facts.get('collectAreaM2')
            if not f or f.value is None or f.status == '미확인':
                L.put('collectAreaM2', get('fellingAreaM2'), '수집면적(㎡)', L.facts['fellingAreaM2'].sources[0], status='계산',
                      note='수집면적 = 벌채면적 (밍굴 작성 기준)', override=True)
            elif f.note == '공문 명시값' and abs(float(f.value) - float(get('fellingAreaM2'))) > 0.5:
                L.note('수집면적과 벌채면적이 달라 공문에 적힌 각 면적을 유지했습니다.', '확인')
            elif abs(float(f.value) - float(get('fellingAreaM2'))) > 0.5:
                L.note(f'수집면적: 작성본 {f.value:,.0f}㎡, 벌채면적 {get("fellingAreaM2"):,.0f}㎡ → 벌채면적으로 적었습니다.', '확인')
                L.put('collectAreaM2', get('fellingAreaM2'), '수집면적(㎡)', L.facts['fellingAreaM2'].sources[0], status='계산',
                      note='수집면적 = 벌채면적 (밍굴 작성 기준)', override=True)
        if not get('collectAreaM2'):
            L.missing('collectAreaM2', '수집면적(㎡)', '벌채면적을 원본에서 찾지 못했습니다. 공문·기초자료의 벌채면적을 확인하세요.')
        end = self._permit_end()
        term = self.options.get('collectTerm') or (f"{int(self.options['collectMonths'])}m" if self.options.get('collectMonths') else 'recent')
        matched_contract = get('projectContract') and get('projectContract') == self.lv('permitNo') == get('permitNo')
        if get('collectPeriod') and not get('extPeriod') and term=='recent' and (
                (self.linked and self.linked.get('uploaded')) or L.facts['collectPeriod'].note=='첨부 자료의 명시 항목'):
            L.note('이번 첨부에 명시된 수집기간을 적용했습니다.', '연결')
        elif matched_contract and get('collectPeriod') and not get('extPeriod'):
            L.note('공사계약번호가 기존 신청서와 일치하여 작성본의 수집기간을 적용했습니다. '
                   '공사기간과 수집기간은 별도입니다.', '연결')
        elif end:
            # 4.0.1: 기본은 공문·신고수리증의 벌채(사업)기간 종료일까지(삼락리 산95-1 정답, 밍굴 2026-12-16). 설정에서 개월·일수를 고르면 더한다.
            # 종료일이 작성일로부터 30일 안쪽이거나 이미 지났으면(제출본들도 종료일보다 뒤로 잡음) 예전처럼 종료일 + 60일.
            written = self.options.get('receiptDate') or _dt.date.today().isoformat()
            ahead = (_dt.date.fromisoformat(end) - _dt.date.fromisoformat(written)).days >= 30
            until, term_label = ((end, '종료일까지') if ahead else add_term(end, '60d')) if term == 'recent' else add_term(end, term)
            L.put('collectPeriod', f'수집승인일로부터 {ymd_dot(until)}', '수집기간', L.facts['permitPeriod'].sources[0], status='계산',
                  note=(f'공문 기준: 벌채(사업)기간 종료일 {ymd_dot(end)}' if term == 'recent' and ahead else
                        f'벌채 종료일 {ymd_dot(end)} + {term_label} (설정에서 바꿀 수 있음)'), override=True)
        if not get('collectPeriod'):
            L.missing('collectPeriod', '수집기간', '벌채(허가)기간 종료일을 원본에서 찾지 못했습니다. 공문·신고수리증의 기간을 확인하세요.')
        if not get('collectReason'):
            reason = self.options.get('collectReason') or 'ㅡ'
            L.put('collectReason', reason, '별도 수집 또는 변경사유', Source('해당 없음 표시' if reason == 'ㅡ' else '설정값', '허가신청서!D31'), status='서식근거')
        receipt = self.options.get('receiptDate') or _dt.date.today().isoformat()
        self.receipt = receipt
        rsrc = Source('접수일 입력' if self.options.get('receiptDate') else '접수일(오늘 날짜)', ymd_dot(receipt))
        blank_day = str(self.options.get('writtenDay') or 'blank') != 'full'
        day_note = '접수일 기준 · 일(日)은 실제 제출본처럼 비움' if blank_day else '접수일 기준'
        L.put('writtenDate', korean_date(receipt, blank_day), '신청서 작성일', rsrc, status='확인', note=day_note, override=True)
        L.put('surveyDate', korean_date(receipt, blank_day), '조사서 작성일', rsrc, status='확인', note=day_note, override=True)
        if not get('author'):
            ak = self.options.get('author') or AUTHORS['default']
            au = AUTHORS['authors'].get(ak)
            if au:
                asrc = Source('작성자 원장(app/data/authors.json)', au['source'])
                L.put('authorTitle', au['title'], '조사서 작성자 자격', asrc, status='회사원장')
                L.put('author', au['nameSpaced'], '조사서 작성자', asrc, status='회사원장')
                L.put('authorLicense', au['licenseText'], '조사서 작성자 자격번호', asrc, status='회사원장')
                self.author_key = ak
        else:
            nm = re.sub(r'\s+', '', str(get('author')))
            self.author_key = nm if nm in AUTHORS['authors'] else None
        if not get('author'):
            L.missing('author', '조사서 작성자', '조사서 작성자(산림경영기술자) 정보가 없습니다. 작성자 원장을 확인하세요.')
        # survey general values
        for key, fk, lab in [('jimok', 'jimok', '지목'), ('surveyAreaHaGeneral', 'surveyAreaHaGeneral', '면적(ha)'), ('ageText', 'ageText', '임령'),
                             ('avgDbh', 'avgDbh', '평균가슴높이지름(㎝)'), ('avgHeight', 'avgHeight', '평균수고(m)')]:
            if self.linked:
                self.use_linked(key, fk, lab, '미이용예정수량조사서', compare=True)
        if self.linked:
            self.use_linked('areaHa', 'surveyAreaHa', '전체 면적(ha)', '수량표!G58')
            self.use_linked('plotAreaM2', 'plotAreaM2', '표준지면적(㎡)', '수량표!G59')
        if self.measure and not self.multi and not get('surveyAreaHa') and get('fellingAreaHa'):
            L.put('surveyAreaHa',get('fellingAreaHa'),'전체 면적(ha)',L.facts['fellingAreaHa'].sources[0],
                  status='계산',note='단일 수량표에 적용한 벌채면적')
        # sample extrapolation vs official count
        cnt = sum(r['count'] for r in self.measure)
        area, plot = get('surveyAreaHa'), get('plotAreaM2')
        official = get('fellingCount')
        if cnt and area and plot and not self.multi:
            est = cnt * area * 10000 / plot
            L.put('sampleCount', cnt, '표준지 표본 본수', Source('수량표 측정행', f'{len(self.measure)}행'), status='계산')
            L.put('sampleEstimate', round(est, 2), '표본비 단순 추계 본수', Source('계산', f'{cnt:g}본×{area * 10000:g}㎡/{plot:g}㎡'), status='계산')
            if official:
                diff = official - est
                L.note(f'전체 본수: 공문·원본 기재 {official:,.0f}본, 표본비 단순 추계 {est:,.0f}본(표본 {cnt:g}본×{area * 10000:,.0f}㎡/{plot:,.0f}㎡), '
                       f'차이 {diff:+,.0f}본. 수량표 전체본수에는 공식 기재값을 두었습니다.', '검산')
        tallies = [f.value for k, f in L.facts.items() if k.startswith('tally.')]
        if tallies and cnt and abs(sum(tallies) - cnt) > 1e-6:
            L.note(f'매목조사야장 본수 합 {sum(tallies)}과 수종별 조사결과서 본수 합 {cnt:g}이 다릅니다.', '검산')
        elif tallies and cnt:
            L.note(f'매목조사야장 본수 합 {sum(tallies)}본 = 수종별 조사결과서 본수 합 {cnt:g}본.', '검산')
        # delegation
        self.delegator()
        field346.confirm_delegator(self)
        self._overrides()
        official332.enforce(self)
        self._permit405()
        from . import letters405
        letters405.fill(self)                    # 4.0.5: 같은 공문을 다른 현장에서 선명하게 읽은 번호
        letters405.record(self)
        for field, title, ref in (
                ('permitNo','벌채·매각 시행번호','허가신청서 D13'),
                ('permitDate','벌채·매각 시행일','허가신청서 J13'),
                ('permitPeriod','최종 벌채기간','허가신청서 D16'),
                ('holder','수허가자 또는 매수자','허가신청서 D17'),
                ('site','임산물 소재지','허가신청서 D18'),
                ('fellingAreaM2','벌채면적(㎡)','허가신청서 D24'),
                ('fellingCount','벌채 본수','허가신청서 J24'),
                ('fellingVolume','벌채 재적(㎥)','미이용예정수량조사서'),
                ('delegatorAddress','위임인 주소','위임장 J16')):
            if get(field) is None and not L.fact(field,title).need:
                L.missing(field,title,f'{ref} · {title}을 공문·신고수리증·허가증 원문에서 확인하세요.')
        owner_address = L.facts.get('delegatorAddress')
        if (get('delegatorAddress') and get('holder') and
                sources34.tight(get('holder')) == sources34.tight(get('delegatorName'))):
            # 공문에 적힌 한 사람의 주소를 두 항목이 공유한다. 임산물 소재지를 넣지 않는다.
            prev = get('holderAddress')
            shared = self._with_province(get('delegatorAddress'))
            if not prev or sources34.tight(self._with_province(prev))==sources34.tight(shared) or owner_address.status=='직접입력':
                L.put('holderAddress',shared,'수허가자 주소',owner_address.sources[0],status=owner_address.status,
                      note='수허가자와 위임인 명의 일치',override=True)
                if owner_address.status!='직접입력':
                    owner_address.value=shared
            else:
                L.note('수허가자와 위임인의 이름은 같으나 주소가 다릅니다. 공문 주소를 확인하세요.', '충돌')
        if owner_address and owner_address.status == '충돌' and owner_address.need:
            L.note(owner_address.need, '충돌')
            self.blocking.append(owner_address.need)

    def _permit_end(self):
        """판독한 날짜가 달력에 없으면 해당 칸만 보류하고 다른 자료는 계속 작성한다."""
        L = self.L
        end = None
        for key in ('permitDate', 'permitPeriod'):
            raw = L.get(key)
            if not raw:
                continue
            dates = re.findall(r'(20\d\d)[.\-/년]\s*(\d{1,2})[.\-/월]\s*(\d{1,2})', str(raw))
            try:
                if key == 'permitPeriod':
                    # 4.0.2: 공문에 ‘2026.11.31’처럼 달력에 없는 날이 적혀 있으면 공문대로 두고 계산은 그 달 말일로 한다(삼가리 산173)
                    parsed = []
                    for y, m, d in dates:
                        for back in range(0, 4):
                            try:
                                parsed.append(_dt.date(int(y), int(m), int(d) - back))
                                break
                            except ValueError:
                                if back == 3 or not 29 <= int(d) <= 31:
                                    raise
                else:
                    parsed = [_dt.date(int(y), int(m), int(d)) for y, m, d in dates]
                if key == 'permitPeriod' and parsed:
                    if parsed[0] > parsed[-1]:
                        raise ValueError('종료일이 시작일보다 빠릅니다')
                    end = parsed[-1].isoformat()
                elif key == 'permitDate':
                    if len(parsed) != 1:
                        raise ValueError('일자를 확인할 수 없습니다')
                    L.facts[key].value = parsed[0].isoformat()
            except ValueError:
                msg = f'{L.facts[key].label} 원문 ‘{raw}’의 날짜를 확인하세요. 공문과 대조 후 수정할 수 있습니다.'
                L.conflict(key, msg)
                L.note(msg, '충돌')
                self.blocking.append(msg)
                if key == 'permitPeriod' and L.get('collectPeriod'):
                    L.conflict('collectPeriod', '허가기간 종료일 확인 후 다시 계산하세요.')
        return end

    def delegator(self):
        L = self.L
        get = L.get
        holder = L.get('holder')
        if holder:
            L.put('delegatorName', holder, '위임인 성명', L.facts['holder'].sources[0], note='신고인(=수허가자)이 위임인')
        addr = None
        # 밍굴 기준(2026-12-08): 신고수리증의 신고인이 수허가자이자 위임인. 위임인 주소·생년월일은 신고인 것을 그대로 쓴다.
        ha = get('holderAddress')
        ra = get('reportAddress')
        if ha:
            addr = self._with_province(ha)
            L.put('delegatorAddress', addr, '위임인 주소', L.facts['holderAddress'].sources[0],
                  note='신고수리증의 신고인(=수허가자) 주소' + (' · 최근 제출본처럼 시·도 약칭을 앞에 붙임' if addr != ha else ''))
            if ra and re.sub(r'\s', '', parcel.full_address(ra)) == re.sub(r'\s', '', addr):
                L.facts['delegatorAddress'].sources.append(L.facts['reportAddress'].sources[0])
            elif ra and re.sub(r'\s', '', ha) not in re.sub(r'\s', '', ra):
                L.note(f'위임인 주소: 신고수리증 ‘{ha}’와 기초자료 신고조서 ‘{ra}’가 다릅니다. 신고수리증 값을 적었으니 확인하세요.', '충돌')
        elif ra:
            addr = self._with_province(ra)
            L.put('delegatorAddress', addr, '위임인 주소', L.facts['reportAddress'].sources[0], note='기초자료 신고조서의 피신고자(신고인) 주소')
        for d in self.docs:
            if addr:
                break
            if d.group not in ('permit', 'design') or not d.in_scope:
                continue
            for i, t in enumerate(d.all_page_texts()):
                m = re.search(r'주\s*소\s*:?\s*((?:전북|전라북도|전북특별자치도|전남|전라남도|경북|경남|충북|충남|강원|경기|제주)[^\n]{4,60}?\d+(?:-\d+)?(?:\s*,\s*(?:[가-힣\d]{1,8}동\s*)?\d{1,5}\s*호)?)(?:\s|$)', t)
                if m and holder and re.sub(r'\s', '', holder) in re.sub(r'\s', '', t):
                    addr = re.sub(r'\s+', ' ', m.group(1)).strip()
                    L.put('delegatorAddress', addr, '위임인 주소', Source(d.name, f'{i + 1}쪽 신고인 주소', sha256=d.sha256))
                    break
            if addr:
                break
        if not addr and holder:
            # 스캔 판독으로 ‘주소’ 글자가 빠진 신고수리증: 신고인 이름 뒤 처음 나오는 도로명·지번 주소 줄
            # (표 칸이 줄로 흩어져 판독되면 이름·주소가 글자 없이 한 줄씩 따로 온다. 임야 지번 줄은 건너뛴다)
            names = [re.sub(r'\s', '', holder)] + [re.sub(r'\s', '', str(v)) for v, _ in L.facts['holder'].alternatives]
            for d in self.docs:
                if addr or d.group != 'permit' or not d.in_scope:
                    continue
                for i, t in enumerate(d.all_page_texts()):
                    if not re.search(r'신고수리증|허가증', re.sub(r'\s', '', t)):
                        continue
                    lines = t.split('\n')
                    at = next((k for k, ln in enumerate(lines) if any(n and n in re.sub(r'\s', '', ln) for n in names)), None)
                    if at is None:
                        continue
                    for ln in lines[at + 1:at + 6]:
                        m = re.search(r'((?:전북|전라북도|전북특별자치도|전남|전라남도|경북|경남|충북|충남|강원|경기|제주)\s+[가-힣]+[시군]\s+[가-힣]+[읍면동]\s+[^\n]{2,40}?\d+(?:-\d+)?)\s*$', ln.strip())
                        got = re.sub(r'\s+', ' ', m.group(1)).strip() if m else ce.person_address(ln)
                        if got and not m and self.parcel and any(parcel.same(p_, self.parcel) for p_ in parcel.find_all(ln)):
                            got = None                     # 이번 필지(산림소재지) 줄은 사람 주소가 아니다
                        if got:
                            addr = self._with_province(got)
                            L.put('delegatorAddress', addr, '위임인 주소', Source(d.name, f'{i + 1}쪽 신고인 주소(성명 아래 줄)', sha256=d.sha256))
                            if not m:
                                L.facts['delegatorAddress'].need = ce.SCAN_NEED
                            break
                    if addr:
                        break
        if not addr:
            # 신고수리증의 신고인 ‘주소’ 줄 (성명이 흐리게 판독돼 이름으로는 못 찾은 경우)
            for d in self.docs:
                if addr or d.group != 'permit' or not d.in_scope:
                    continue
                for i, t in enumerate(d.all_page_texts()):
                    if not re.search(r'신고수리증|허가증', re.sub(r'\s', '', t)):
                        continue
                    m = re.search(r'주\s*소\s*[:|ㅣlI]?\s*((?:전북|전라북도|전북특별자치도|전남|전라남도|경북|경남|충북|충남|강원|경기|제주)[^\n]{4,60}?\d+(?:-\d+)?(?:\s*,\s*(?:[가-힣\d]{1,8}동\s*)?\d{1,5}\s*호)?)\s*$', t, re.M)
                    if m:
                        addr = re.sub(r'\s+', ' ', m.group(1)).strip()
                        L.put('delegatorAddress', addr, '위임인 주소', Source(d.name, f'{i + 1}쪽 신고인 주소', sha256=d.sha256))
                        L.facts['delegatorAddress'].need = '스캔 판독값입니다. 신고수리증의 주소와 한 번 대조하세요.'
                        break
        previous = self.lv('delegatorName') or self.lv('holder')
        same_holder = holder and previous and parcel.compact(str(holder)) == parcel.compact(str(previous))
        # 위임인 주소의 스캔 잡음은 산림소재지나 다른 사람의 주소로 자동 대체하지 않는다.
        raw_addr = get('delegatorAddress')
        if raw_addr and re.search(r'[\u3400-\u9fff\ufffd]', str(raw_addr)):
            warning = '위임장 J16 주소에 판독이 의심되는 문자가 있습니다. 공문 원본의 위임인 주소를 확인해 직접 입력하세요.'
            if same_holder and self.lv('delegatorAddress'):
                prior, sheet, ref = self.linked['values']['delegatorAddress'][:3]
                if parcel.compact(parcel.short_province(str(prior))) != parcel.compact(parcel.short_province(str(raw_addr))):
                    warning = f'이전 동일 위임인 작성본({sheet}!{ref})과 판독 결과가 다릅니다. ' + warning
                    L.facts['delegatorAddress'].alternatives.append((prior, Source(
                        self.linked['name'], f'{sheet}!{ref}', sha256=self.linked['sha256'])))
            L.conflict('delegatorAddress', warning)
        elif same_holder:
            self.use_linked('delegatorAddress', 'delegatorAddress', '위임인 주소', '위임장 !J16', compare=True)
        b6 = get('delegatorBirth6')
        if not get('delegatorId') and get('holderBirth'):
            L.put('delegatorId', get('holderBirth'), '위임인 생년월일', L.facts['holderBirth'].sources[0], status='확인',
                  note='신고수리증의 신고인(=수허가자) 생년월일')
            if L.facts['holderBirth'].need:
                L.facts['delegatorId'].need = L.facts['holderBirth'].need
        if not get('delegatorId') and same_holder and self.lv('delegatorId'):
            previous_id = re.sub(r'\D+', '', str(self.lv('delegatorId')))
            if not b6 or previous_id.startswith(b6[0]):
                self.use_linked('delegatorId', 'delegatorId', '위임인 생년월일(주민번호)', '위임장 !J13', compare=False)
        if not get('delegatorId'):
            if b6:
                yy, mm, dd = b6[0][:2], b6[0][2:4], b6[0][4:6]
                century = '19' if b6[1] in ('1', '2', '5', '6') else '20'
                L.put('delegatorId', f'{century}{yy}.{mm}.{dd}', '위임인 생년월일', L.facts['delegatorBirth6'].sources[0], status='확인',
                      note=f'신고수리증의 주민번호 앞자리 {b6[0]}-{b6[1]}****** → 생년월일')
                L.note('위임인 칸에는 신고수리증에 공개된 주민번호 앞자리로 생년월일을 적었습니다(최근 제출본과 같은 방식).', '확인')
            else:
                L.missing('delegatorId', '위임인 생년월일', '위임인 생년월일을 이번 공문·신고수리증에서 찾지 못했습니다. 위임인 신분증으로 채우세요.')
        if not get('delegatorAddress'):
            f = L.fact('delegatorAddress', '위임인 주소')
            if f.status != '충돌':
                L.missing('delegatorAddress', '위임인 주소', '신고인 또는 위임인의 주소가 적힌 신고수리증·위임장을 확인하세요.')
            L.target('delegatorAddress', '위임장!J16')
        L.put('delegationDate', self.receipt, '위임 일자', Source('접수일 입력' if self.options.get('receiptDate') else '접수일(오늘 날짜)', ymd_dot(self.receipt)),
              status='확인', note='위임일자 = 접수일 (밍굴 작성 기준)')

    def _with_province(self, addr):
        """‘거창군 신원면 예동길 9-27’ → ‘경상남도 거창군 신원면 예동길 9-27’ (시·군 이름으로 시·도를 알 수 있을 때만)."""
        a = re.sub(r'\s+', ' ', str(addr or '')).strip()
        if not a:
            return a
        return parcel.full_address(a)

    # ------------------------------------------------------------ writing
    def _permit405(self):
        """4.0.21: 벌채 허가(신고) 번호·일자 = 최초 공문의 시행번호·시행일(밍굴 12-17 02:29, 수집증명_기준_1217 1절).
        변경된 내용(기간·수량)은 최근 공문 값을 쓰고, 최근 번호는 permitAlt421에 남겨 제출본과 다른 현장을 확인받는다.
        최초 번호를 못 읽었을 때만 최근 공문 번호로 채운다.
        4.0.5의 '최근 번호' 근거였던 13번 제출본 옥석리 산221(연기 공문 9417·06.23), 율천리 산132-1(연기 공문 73·07.03),
        풍류리 산58-1(뒤 공문 10648·06.10), 수홍리 산113(문서관리카드 15249)."""
        L = self.L
        get = L.get
        try:
            def iso(v):
                m = re.match(r'(20\d\d)[-.](\d{1,2})[-.](\d{1,2})', str(v or '').strip())
                return '%s-%02d-%02d' % (m[1], int(m[2]), int(m[3])) if m else ''
            cur_no, cur_dt = get('permitNo'), iso(get('permitDate'))
            cands = []
            for key in ('permit', 'latestPermit', 'extPermit'):
                no, dt = get(key + 'No'), iso(get(key + 'Date'))
                if no and dt:
                    cands.append((dt, str(no), key))
            if cands:
                dt, no, key = max(cands)
                if key != 'permit' and cur_no and str(no) != str(cur_no) and (not cur_dt or dt > cur_dt):
                    self.permitAlt421 = dict(first=str(cur_no), firstDate=cur_dt, latest=no, latestDate=dt)
                    L.note(f'허가(신고) 번호·일자는 최초 벌채 공문 {cur_no}' + (f'({cur_dt.replace("-", ".")})' if cur_dt else '')
                           + f'로 적었습니다. 최근 변경 공문은 {no}({dt.replace("-", ".")})입니다.', '자동')
                    return
                if key != 'permit' and not cur_no:
                    src = L.facts[key + 'No'].sources[0] if L.facts[key + 'No'].sources else Source('공문', '시행번호')
                    L.put('permitNo', no, '벌채 허가(신고)번호', src, status='확인',
                          note='최초 공문 번호가 읽히지 않아 최근 벌채 공문의 시행번호', override=True)
                    L.put('permitDate', dt, '허가(신고) 일자', src, status='확인',
                          note='최초 공문 번호가 읽히지 않아 최근 벌채 공문의 시행일', override=True)
                    L.note(f'최초 벌채 공문의 번호가 읽히지 않아 최근 공문 {no}({dt.replace("-", ".")})로 적었습니다. 최초 공문을 확인하세요.', '자동')
                    return
            card = get('cardNo405')
            if card and card != cur_no:
                dept, _, num = str(card).rpartition('-')
                cdept, _, cnum = str(cur_no or '').rpartition('-')
                start = re.match(r'(20\d\d)\.(\d{1,2})', str(get('permitPeriod') or ''))
                stale = False
                if cur_dt and start:
                    import datetime as _d
                    begin = _d.date(int(start[1]), int(start[2]), 1)
                    stale = (begin - _d.date.fromisoformat(cur_dt)).days > 90
                if not cur_no or (stale and dept == cdept and num.isdigit() and cnum.isdigit() and int(num) > int(cnum)):
                    src = L.facts['cardNo405'].sources[0]
                    L.put('permitNo', card, '벌채 허가(신고)번호', src, status='확인',
                          note='공문의 문서관리카드 번호(이 공문 자체의 번호)', override=True)
                    if cur_no:
                        fd = L.fact('permitDate', '허가(신고) 일자')
                        fd.value, fd.status = None, '미확인'
                        fd.need = ('공문의 시행일이 직인·도장에 가려 읽히지 않았습니다. '
                                                      f'함께 철된 {cur_no}({cur_dt.replace("-", ".")})는 사업기간보다 넉 달가량 앞선 다른 공문이라 쓰지 않았습니다.')
                    L.note(f'허가(신고) 번호는 신고수리 공문의 문서관리카드 번호 {card}로 적었습니다'
                           + (f'(함께 철된 {cur_no}는 사업기간보다 90일 넘게 앞선 다른 공문, 13번 제출본 수홍리 방식).' if cur_no else '.')
                           + ' (자동 판단)', '자동')
        except Exception as exc:  # noqa: BLE001
            L.note(f'허가(신고) 번호 최종 공문 대조를 건너뛰었습니다({type(exc).__name__}).', '판독')

    def _worktype405(self):
        """4.0.5: 공문·기초자료에서 작업종 글자를 못 읽으면 벌채목적·조림 계획으로 정한다(빈칸 금지, 묻지 않음).

        근거: 사산리 산35·삼가리 산173(수리조서 작업종 칸이 ‘베기’만 읽힘, 수확 후 백합나무 조림)·마포리 제출본은 모두 ‘모두베기’.
        숲가꾸기·병해충 방제·기타는 솎아베기·골라베기일 수 있어 정하지 않는다."""
        L = self.L
        if L.get('workType'):
            return
        purpose = str(L.get('purpose') or '')
        if any(k in purpose for k in ('수확', '수종갱신', '산지개발', '산불')) and '숲가꾸기' not in purpose:
            guess = '모두베기'
        else:
            return                       # 숲가꾸기(솎아베기)는 잔존본수가 필요해 추정하지 않는다
        L.put('workType', guess, '작업종', Source('벌채목적', f'벌채목적 ‘{purpose}’'), status='판단',
              note=f'작업종 글자가 원본에서 읽히지 않아 벌채목적 ‘{purpose}’ 기준으로 ‘{guess}’로 적었습니다.')
        L.note(f'작업종: 원본에서 글자를 못 읽어 벌채목적 ‘{purpose}’ 기준으로 ‘{guess}’로 정했습니다(자동 판단).', '자동')

    def _drop_retained405(self):
        """공문이 소나무류 존치(벌채하지 않음)를 지시하면 그 수종 측정행은 수량표·집계표에 넣지 않는다.

        근거: 석정리 산102 제출본은 존치 소나무 1본을 수량표에서 빼고 활엽수 2종만 집계했다(84본, 전체부산물 610.77㎥)."""
        if not getattr(self, 'retain_pine344', False) or getattr(self, '_dropped405', None) is not None:
            return
        pine = lambda r: yield_rules.pine_target(r.get('species'))
        groups = [self.measure] + [cp.get('crows') or [] for cp in self.comps]
        gone = sorted({r['species'] for g in groups for r in g if pine(r)})
        keep = any(not pine(r) for g in groups for r in g)
        self._dropped405 = gone if keep else []
        if not gone or not keep:
            return
        self.measure = [r for r in self.measure if not pine(r)]
        for cp in self.comps:
            if cp.get('crows'):
                cp['crows'] = [r for r in cp['crows'] if not pine(r)]
        self.L.note('공문의 소나무류 존치(벌채 안 함) 지시에 따라 ' + ', '.join(gone)
                    + ' 측정행은 수량표·집계표에 넣지 않았습니다(자동 판단).', '자동')

    PRIOR416 = ('permitNo', 'permitDate', 'permitPeriod', 'holder', 'authority', 'workType', 'speciesText',
                'collectPeriod', 'delegatorId', 'delegatorAddress')

    def _apply_prior416(self):
        """4.0.16: 같은 현장 기존 작성본(원본 비교용)을 함께 넣으면 다른 칸을 그 값으로 고친다. 고친 칸은 따로 남긴다."""
        self.prior416 = []
        docs = getattr(self, 'review40', None) or []
        if not docs:
            return
        from . import independent343
        L = self.L
        for d in docs:
            try:
                if independent343.output_kind(d) != 'collect':
                    continue
                prior = independent343._read(d, 'collect')
            except Exception:  # noqa: BLE001
                continue
            if not prior:
                continue
            try:
                theirs = parcel.parse(str((prior.get('site') or ('',))[0] or ''))
                if not (theirs and self.parcel and parcel.same(theirs, self.parcel)):
                    continue
            except Exception:  # noqa: BLE001
                continue
            for k in self.PRIOR416:
                pv, ref = prior.get(k) or (None, '')
                if pv in (None, '', '-', 'ㅡ', '미확인') or str(pv).startswith('#'):
                    continue
                if k == 'permitDate':
                    m = re.search(r'(20\d\d)\D+(\d{1,2})\D+(\d{1,2})', str(pv))
                    if not m:
                        continue
                    pv = '%s-%02d-%02d' % (m.group(1), int(m.group(2)), int(m.group(3)))
                else:
                    pv = ' '.join(str(pv).split())
                cur = L.get(k)
                if k in ('delegatorId', 'delegatorAddress') and cur not in (None, ''):
                    continue                     # 개인정보 칸은 표기만 다를 수 있어 빈칸일 때만 채움
                a = independent343._value(k, cur) if k in ('permitNo', 'permitDate') else parcel.compact(str(cur or ''))
                b = independent343._value(k, pv) if k in ('permitNo', 'permitDate') else parcel.compact(pv)
                if a == b:
                    continue
                L.put(k, pv, OVERRIDE_LABELS.get(k, k), Source(d.name, ref, sha256=d.sha256), status='기존작성본',
                      note=f'원본 비교: 자동 값 ‘{cur if cur not in (None, "") else "빈칸"}’ 대신 기존 작성본 값', override=True)
                if k in L.facts:
                    L.facts[k].need = ''
                self.prior416.append(dict(key=k, label=OVERRIDE_LABELS.get(k, k), old='' if cur is None else str(cur), new=str(pv), file=d.name))
            if self.prior416:
                L.note(f"{d.name}과 다른 {len(self.prior416)}칸({', '.join(x['label'] for x in self.prior416)})을 기존 작성본 값으로 고쳤습니다.", '선택')
            break

    def write(self, out_path, template=None):
        L = self.L
        self._apply_prior416()
        self._drop_retained405()
        book = Book(str(template or TEMPLATE))
        if not book.has_sheet('위임장 ') and book.has_sheet('위임장'):
            book.rename_sheet('위임장', '위임장 ')
        layout.clear_examples(book)
        a = book['허가신청서']
        s = book['미이용예정수량조사서']
        self._quantity_sheets(book)
        self._survey_layout(s)
        self._expand_tables(book, s)
        self._lk = None
        q = book[self.qsheets[0]]
        self._species_range = collection_reference.local_lookup(book, q) if self.measure or self.multi else None
        w = book['위임장 ']

        def put(sheet, ref, value, key=None, formula=None):
            if value is None and formula is None:
                return
            r = sheet.set(ref, value, formula=formula)
            if key:
                f = L.facts.get(key)
                if f is None or f.value is None and f.status == '미확인' and not f.need:
                    L.put(key, value if value is not None else formula, key, Source('양식 작성 규칙', f'{sheet.name}!{r}'), status='계산')
                L.target(key, f'{sheet.name}!{r}')

        # check boxes: new application by default, change only with evidence
        kind = self.options.get('collectKind', 'new')
        boxes = {'new': ('F2', '허가신청서'), 'change': ('F3', '변경허가신청서'), 'report': ('F4', '변경신고서')}
        for k, (ref, label) in boxes.items():
            text = a.read(ref)[0] or ''
            text = re.sub(r'\[\s*√?\s*\]', '[  ]', text)
            if k == kind:
                text = mark(text, label)
            put(a, ref, text)
        L.put('collectKind', {'new': '허가신청서', 'change': '변경허가신청서', 'report': '변경신고서'}[kind], '신청 구분',
              Source('작성 설정' if kind == 'new' else '선택'), status='확인')
        # applicant
        ak = self.applicant
        name = companies.value(ak, 'collect', 'applicant')
        phone = companies.value(ak, 'collect', 'phone')
        if not phone and ak == companies.FOREST:
            phone = companies.value(ak, 'cert', 'certPhone')
        address = L.get('applicantAddress') or companies.value(ak, 'collect', 'address')
        self.profile = None
        phone = layout.phone_only(phone)
        for key, lab, val, src in [('applicantName', '신청인 성명(업체명)', name, companies.source(ak, 'collect', 'applicant')),
                                   ('applicantPhone', '신청인 전화번호', phone, companies.source(ak, 'collect', 'phone') or companies.source(ak, 'cert', 'certPhone')),
                                   ('applicantAddress', '신청인 주소', address, companies.source(ak, 'collect', 'address'))]:
            if key=='applicantAddress' and L.get(key):
                continue
            elif val:
                L.put(key, val, lab, Source(src or '회사 원장'), status='회사원장')
            else:
                L.missing(key, lab, f'{companies.get(ak)["label"] if companies.get(ak) else ak}의 확인된 원본 칸이 없습니다. 그 회사 명의 서류 원본을 등록하세요.')
        put(a, 'D8', name, 'applicantName')
        if phone:
            put(a, 'J8', phone, 'applicantPhone')
        else:
            a.clear('J8')
        put(a, 'D9', parcel.full_address(address), 'applicantAddress')
        auth = L.get('authority')
        if auth:
            if len(auth) == 3:
                put(a, 'D11', spaced(auth), 'authority')
            else:
                put(a, 'D11', auth, 'authority')
                a.set('A40', None, formula='=SUBSTITUTE(D11," ","")')
                a.set('B40', None, formula='=IF(RIGHT(SUBSTITUTE(D11," ",""),1)="군","수","장")')
        put(a, 'D13', L.get('permitNo'), 'permitNo')
        if L.get('permitDate'):
            put(a, 'J13', ymd_dot(L.get('permitDate')), 'permitDate')
        else:
            # 4.0.15: 공문 시행일이 안 읽히면 신고수리증 사업기간 시작(일이 비어 있으면 원본대로 연·월만)
            m = re.search(r'(20\d\d)\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]?\s*(\d{1,2})?', str(L.get('permitPeriod') or ''))
            if m:
                text = f'{m[1]}.{int(m[2]):02d}.' + (f'{int(m[3]):02d}' if m[3] else '')
                L.put('permitDate', text, '허가(신고) 일자', L.facts['permitPeriod'].sources[0], status='계산', override=True,
                      note='공문 시행일이 안 읽혀 신고수리증 사업기간 시작으로 적음')
                put(a, 'J13', text, 'permitDate')
                L.note(f'허가(신고) 일자: 공문 시행일이 스캔에서 읽히지 않아 신고수리증의 사업기간 시작 ‘{text}’로 적었습니다'
                       + ('' if m[3] else '(원본에 일이 비어 있어 연·월만)') + '. 원본과 한 번 대조하세요. (자동 판단)', '자동')
        put(a, 'D16', L.get('permitPeriod'), 'permitPeriod')
        put(a, 'D17', spaced(L.get('holder')) if L.get('holder') else None, 'holder')
        put(a, 'D18', self.site_cell(), 'site')
        # the form's two closing phrases stay as printed on the official form
        put(a, 'F35', '허가(변경허가)를 신청합니다.')
        put(a, 'F36', '변경신고 합니다.')
        purpose = L.get('purpose')
        if purpose:
            for ref in ('D19', 'D20', 'D21', 'D22'):
                t = a.read(ref)[0] or ''
                t2 = re.sub(r'\[\s*[√✓✔∨vV]\s*\]', '[  ]', t)
                for selected in purpose.split(' · '):
                    t2 = mark(t2, selected)
                if t2 != t:
                    put(a, ref, t2, 'purpose')
        put(a, 'D23', L.get('workType'), 'workType')
        text = L.get('speciesText')
        if text and len(str(text)) > 40 and self.species_names and L.facts['speciesText'].status != '직접입력':
            text = f'{self.species_names[0]} 외 {len(self.species_names) - 1}종'
            L.note('신청서 수종란은 대표 수종과 나머지 수종 수로 줄이고 집계표에는 전 수종, 조사서 수집량에는 산입 수종을 기재했습니다.', '서식')
        put(a, 'J23', text, 'speciesText')
        put(a, 'D30', L.get('collectPeriod'), 'collectPeriod')
        put(a, 'D31', L.get('collectReason'), 'collectReason')
        if kind == 'new' and not a.read('D33')[0]:
            put(a, 'D33', self.options.get('changeContent') or 'ㅡ')      # 변경 내용: 새 신청은 해당 없음 표시(최근 제출본과 같음)
        elif self.options.get('changeContent'):
            put(a, 'D33', self.options.get('changeContent'))
        put(a, 'A37', L.get('writtenDate'), 'writtenDate')

        # survey sheet
        if purpose:
            for selected in purpose.split(' · '):
                if selected == '산림병해충 방제' and '수종갱신' in purpose:
                    put(s, 'U6', selected, 'purpose')
                elif '피해목' in selected or selected == '산림병해충 방제':
                    put(s, 'R6', '√', 'purpose')
                elif selected in SURVEY_PURPOSE_CELL:
                    put(s, SURVEY_PURPOSE_CELL[selected], '√', 'purpose')
                else:
                    put(s, 'U6', selected, 'purpose')
        if not self.multi:
            put(s, 'F12', L.get('jimok') or ('임' if self.parcel and self.parcel.san else None), 'jimok')
            put(s, 'H12', L.get('standAreaHa') or L.get('surveyAreaHaGeneral') or L.get('fellingAreaHa'), 'surveyAreaHaGeneral')
            put(s, 'J12', L.get('ageText'), 'ageText')
            put(s, 'M12', L.get('avgDbh'), 'avgDbh')
            put(s, 'Q12', L.get('avgHeight'), 'avgHeight')
            self._general_fill415(s, put)
            if a.read('J23')[0]:
                s.set('C17', None, formula='=허가신청서!J23')          # 실제 제출본처럼 신청서 수종란을 그대로 따른다
                L.put('speciesShort', a.read('J23')[0], '조사서 벌채 수종', Source('양식 작성 규칙', '미이용예정수량조사서!C17 = 허가신청서!J23'), status='계산')
                L.target('speciesShort', '미이용예정수량조사서!C17')
            else:
                put(s, 'C17', self._species_short(), 'speciesShort')
            put(s, 'E17', L.get('fellingAreaM2'), 'fellingAreaM2')
            kind = re.sub(r'\s+', '', str(L.get('workType') or ''))
            if getattr(self, 'retained344', None):
                held = self.retained344
                for ref,key in (('T17','count'),('V17','volume')):
                    if held.get(key) is not None:
                        put(s,ref,held[key],'remain')
                for ref,source in (('R17','T17'),('U17','V17')):
                    s.set(ref,None,formula=f'IF(AND(N17>0,ISNUMBER({source})),{source}/N17,"")',exact=True)
            elif kind in ('모두','모두베기','개벌'):
                for ref in ('R17', 'T17', 'U17', 'V17'):
                    put(s, ref, 0)
                L.put('remain', 0, '잔존본수·잔존재적', Source('기초자료', '모두베기 잔존 0 / 0.00'))
            else:
                for ref in ('R17', 'T17', 'U17', 'V17'):
                    s.set(ref, None, exact=True)
                if re.search('간벌|솎아|골라|택벌|모수작업', kind):
                    msg = '일부 벌채 현장의 잔존본수·잔존재적을 원문에서 확인하세요. 잔존을 0으로 간주하지 않았습니다.'
                    L.missing('remain', '잔존본수·잔존재적', msg)
                    self.blocking.append(msg)
        area = L.get('collectAreaM2')
        if area:
            put(s, self.sref('E25'), area, 'collectAreaM2')
        else:
            s.set(self.sref('E25'), None)        # the template's =E20 would copy the felling area
        put(s, self.sref('A32'), L.get('surveyDate'), 'surveyDate')
        put(s, self.sref('J33'), L.get('authorTitle'), 'authorTitle')
        put(s, self.sref('R33'), L.get('author'), 'author')
        put(s, self.sref('J34'), L.get('authorLicense'), 'authorLicense')

        # quantity table
        if self.multi:
            self._write_quantity_multi(book, s)
        else:
            self._write_quantity(book, q, s)
        if self.multi or self.species_extra:
            self._write_summary(book)
        self._summary_selection(book)
        if not self.multi:
            self._survey_general(s, q)

        # delegation
        put(w, 'J7', spaced(L.get('delegatorName')) if L.get('delegatorName') else None, 'delegatorName')
        if L.get('delegatorName'):
            w.set('J10', None, formula='=J7')
        if L.get('delegatorAddress'):
            put(w, 'J16', parcel.full_address(L.get('delegatorAddress')), 'delegatorAddress')
        site_address = self.site_cell()
        if site_address:
            targets = [(w, 'J31')]
            if not self.multi:
                targets.extend([(s, 'B12'), (q, self._qref(q, 'I65'))])
            for sheet, cell in targets:
                sheet.set(cell, None, formula='=허가신청서!D18')       # 소재지는 신청서 한 칸만 고치면 모두 따라온다(제출본 방식)
        same_delegate = (self.linked and companies.find(str(self.lv('delegateCompany') or '')) == [ak]
                         and companies.find(str(self.lv('applicantName') or '')) == [ak])
        for key, lab, field, ref in [('delegateCompany', '수임인 업체명', 'delegateCompany', 'J19'), ('delegateRep', '수임인 대표자', 'delegateRep', 'J22'),
                                     ('delegateReg', '수임인 사업자등록번호', 'delegateReg', 'J25'), ('delegateAddress', '수임인 주소', 'delegateAddress', 'J28')]:
            val = companies.value(ak, 'collect', field)
            pvv = (getattr(self, 'profile', None) or {}).get('values', {}).get(field)
            if val:
                L.put(key, val, lab, Source(companies.source(ak, 'collect', field) or '회사 원장'), status='회사원장')
                put(w, ref, val, key)
            elif same_delegate and self.lv(field):
                value = self.use_linked(field, key, lab, f'위임장 !{ref}')
                put(w, ref, value, key)
            elif pvv:
                L.put(key, pvv, lab, Source(f"{self.profile['file']} (밍굴컴 자료 폴더) · 위임장 !{ref}"), status='기존작성본')
                put(w, ref, pvv, key)
            else:
                L.missing(key, lab, '수임인 회사의 확인된 위임장 원본 칸이 없습니다.')
        address = w.read('J28')[0]
        if address:
            w.set('J28', parcel.full_address(address))
        put(w, 'J13', L.get('delegatorId'), 'delegatorId')
        if L.get('delegationDate'):
            y, m, d = L.get('delegationDate').split('-')
            put(w, 'L38', int(y), 'delegationDate')
            put(w, 'P38', int(m), 'delegationDate')
            put(w, 'R38', int(d), 'delegationDate')

        # seals: only the verified seal of the applicant company, at the original place and size
        self._seals(book)
        self._person_seals(book)
        # attachments: permit pages and the applicant's registration
        self._attachments(book)
        self._license(book)
        # extra 수량표 copies print as empty pages unless used
        for n in range(2, 8):
            nm = f'수량표 ({n})'
            if book.has_sheet(nm) and nm not in self.qsheets:
                book.set_state(nm, 'hidden')
                layout.guard_reserve(book[nm])
        for sn in ['집계표', '위임장 ', '자격증'] + list(self.qsheets) + (['원목생산업'] if getattr(self, 'show_register', False) else []):
            if book.has_sheet(sn):
                book[sn].fit_one_page()
        if self.incomplete_species:
            self._withhold_totals(book)
        elif self.ambiguous_scope:
            for col in 'EHJL':
                book['허가신청서'].set(f'{col}29', None, exact=True)
            book['허가신청서'].set('H29', '산출 보류', exact=True)
            for col in 'JORU':
                book['미이용예정수량조사서'].set(f'{col}{self.srow(31)}', None, exact=True)
        if self.pending_quantity:
            self._guard_pending_quantity(book)
        official332.write(self, book)
        from .collecting344 import protect_area_cells
        protect_area_cells(self, book)
        from .supplement346 import survey_totals
        survey_totals(self,book)
        self._quantity_print(book)
        if layout.apply_layout(book):
            L.put('applicantEmail', layout.CONTACT_EMAIL, '신청서 이메일', Source('사용자 지정'), status='직접입력')
            L.target('applicantEmail', '허가신청서!J8')
        from . import registration343
        registration343.finish(self, book, cert=False)
        book.set_active('허가신청서')
        book.recalc()
        self._highlight_summary(book)
        self._verify(book)
        # 보류된 수집량과 별개로 공문에서 확인한 벌채본수·재적 및 두 시행이력을 보인다.
        for key in ('permitNo','permitDate','latestPermitNo','latestPermitDate','permitPeriod','purpose',
                    'fellingCount','fellingVolume','fellingAreaM2'):
            if L.get(key) is not None or key not in self.stats:
                self.stats[key] = L.get(key)
        if 'latestPermitNo' not in getattr(self,'official344',{}) and L.get('extPermitNo') and L.get('extPermitDate'):
            self.stats.update(latestPermitNo=L.get('extPermitNo'), latestPermitDate=L.get('extPermitDate'))
        # 세 샘플에 공통인 숨은 예제 칸이다. 참조 대상이 하나도 남지 않은 수식만
        # 작성 사본에서 비운다. 값이 있거나 복구된 수식, 표시 시트는 수정하지 않는다.
        for name, ref, broken in (('조사개요 및 방법','C5','#REF!'),
                                  ('조사개요 및 방법','C6','#REF!'),
                                  ('3-0-1','AI2','#REF!+#REF!')):
            if not book.has_sheet(name) or book[name].state != 'hidden':
                continue
            tab=book[name]
            value, formula=tab.read(ref)
            if formula == broken and (value is None or str(value) in ('', '#REF!')):
                tab.set(ref,None,exact=True)
                L.note(f'숨김 시트 {name}!{ref}의 끊어진 예제 수식 ={broken}을 작성 사본에서만 비웠습니다.', '서식')
        book.force_full_calc()
        book.drop_calc_chain()
        book.save(str(out_path))
        from .paper_style import polish
        polish(Path(out_path), 'collect')
        try:
            from . import style40
            sites = [L.get('site'), self.site_text(), self.site_cell()] + [cp.get('site40') for cp in (self.comps or [])]
            style40.finish(out_path, 'collect', [s for s in sites if s])
        except Exception as exc:  # noqa: BLE001
            L.note(f'마지막 서식 손질(셀에 맞춤)을 건너뛰었습니다({type(exc).__name__}).', '서식')
        return out_path

    def srow(self, r):
        """양식(조사서)의 줄 번호 → 소반 줄을 끼워 넣은 뒤의 실제 줄 번호."""
        return (r + (self.off_g if r >= 13 else 0) + (self.off_f if r >= 20 else 0)
                + (self.species_extra if r >= 30 else 0))

    def sref(self, ref):
        m = re.fullmatch(r'([A-Z]+)(\d+)', ref)
        return f'{m.group(1)}{self.srow(int(m.group(2)))}'

    def _survey_layout(self, s):
        """소반이 여럿이면 조사서에 줄을 끼워 넣는다: 일반현황은 소반마다 한 줄, 벌채예정 수량도 소반마다 한 줄.

        실제 제출본과 같은 자리(12행 아래)에 줄을 넣으므로 아래 표와 합계 수식·인쇄 영역·도장 자리가 함께 내려간다.
        """
        self.off_g = self.off_f = 0
        if not self.multi:
            return
        n = len([cp for cp in self.comps if cp.get('sheet')])
        g = max(0, n - 1)
        if g:
            s.insert_rows(13, g)
            for k in range(g):
                s.clone_row_format(12, 13 + k)
            s.resize_merge('A9:A12', f'A9:A{12 + g}')
        self.off_g = g
        f = max(0, n - 3)
        if f:
            at = 19 + g
            s.insert_rows(at, f)
            for k in range(f):
                s.clone_row_format(18 + g, at + k)
        self.off_f = f

    def _species_short(self):
        names = []
        for r in self.measure:
            if r['species'] not in names:
                names.append(r['species'])
        if not names:
            return None
        first = self.L.get('speciesText', '').split(',')[0].strip() or names[0]
        return first + ('외' if len(names) > 1 else '')

    def _quantity_sheets(self, book):
        """소반이 여럿이면 수량표를 소반마다 한 장씩 쓴다: 양식의 수량표 사본을 ‘수량표(소반)’ 이름으로 바꾼다."""
        self.qsheets = ['수량표']
        if not self.multi:
            return
        avail = ['수량표'] + [f'수량표 ({n})' for n in range(2, 8) if book.has_sheet(f'수량표 ({n})')]
        collection_reference.expand_sheets(book, avail, len(self.comps))
        self.qsheets = []
        for nm, cp in zip(avail, self.comps):
            new = f'수량표({cp["label"]})'
            try:
                book.rename_sheet(nm, new)
            except Exception as e:
                self.L.note(f'수량표 시트 이름을 ‘{new}’로 바꾸지 못해 ‘{nm}’ 그대로 두었습니다({e}).', '서식')
                new = nm
            book.set_state(new, 'visible')
            book[new].set('E1', f'미이용 산림바이오매스 수량표 ({cp["label"]})')
            cp['sheet'] = new
            self.qsheets.append(new)

    @staticmethod
    def _sref(name):
        return (name + '!') if re.fullmatch(r'[A-Za-z_ㄱ-힣][A-Za-z0-9_ㄱ-힣.]*', name) else "'%s'!" % name.replace("'", "''")

    @staticmethod
    def _extend_rows(sheet, last, extra, columns=''):
        """마지막 행 바로 앞에 끼워 넣어 양식의 합계 범위·테두리·인쇄영역을 함께 확장한다."""
        if extra <= 0:
            return
        src = last - 1
        sheet.insert_rows(last, extra)
        formulas = {c: sheet.read(f'{c}{src}')[1] for c in columns}
        for r in range(last, last + extra):
            sheet.clone_row_format(src, r)
        # 먼저 모든 행을 복제해 셀 인덱스를 행마다 다시 만들지 않는다.
        for r in range(last, last + extra):
            for col, formula in formulas.items():
                if formula:
                    # 같은 행을 참조한 원식만 옮긴다. 표준지면적 등 상단 고정 참조는 유지한다.
                    moved = shift_rows_in_formula(formula, sheet.name, src, r - src, True)
                    sheet.set(f'{col}{r}', None, formula=moved, exact=True)

    def _expand_tables(self, book, survey):
        """수량표·집계표·조사서에서 수종 순서를 통일하고 수량표마다 실제 측정행 수를 반영한다."""
        rows = [cp['crows'] for cp in self.comps] if self.multi else [self.measure]
        names = list(dict.fromkeys(r['species'] for group in rows for r in group if r['species']))
        self.species_names = names
        extra = max(0, len(names) - len(SPECIES_ROWS))
        if extra:
            self._extend_rows(survey, self.srow(SURVEY_ROWS[-1]), extra)
            self._extend_rows(book['집계표'], 17, extra)
            self.L.note(f'수종 {len(names)}종을 모두 담도록 조사서·집계표·수량표 수종란에 {extra}행을 추가했습니다.', '행수')
        self.species_extra = extra
        for name, group in zip(self.qsheets, rows):
            q = book[name]
            self._extend_rows(q, SPECIES_ROWS[-1], extra, 'IJKLMNOPQRST')
            n = len(group)
            add = max(0, n - (MEAS_LAST - MEAS_FIRST + 1))
            self.measure_extra[name] = add
            if add:
                self._extend_rows(q, MEAS_LAST, add, 'IJLOPRSTUVW')
                self.L.note(f'{name}의 측정 {n}행을 모두 담도록 원본 수량표에 {add}행을 추가했습니다.', '행수')

    def _qref(self, q, ref):
        """측정행 아래의 요약표·수종표는 수량표마다 이동한 행 수가 다르다."""
        return shift_rows_in_formula(ref, q.name, MEAS_LAST + 1, self.measure_extra.get(q.name, 0), True)

    def _write_summary(self, book):
        summary = book['집계표']
        for k in range(len(SPECIES_ROWS) + self.species_extra):
            row = 12 + k
            first = self.qsheets[0]
            first_row = SPECIES_ROWS.start + k + self.measure_extra[first]
            summary.set(f'C{row}', None, formula=f'={self._sref(first)}H{first_row}', exact=True)
            for col, source in zip('DEFGHIJKLMNO', 'IJKLMNOPQRST'):
                parts = [f'{self._sref(name)}{source}{SPECIES_ROWS.start + k + self.measure_extra[name]}'
                         for name in self.qsheets]
                summary.set(f'{col}{row}', None, formula='=' + '+'.join(parts), exact=True)
        self.L.note('집계표는 수종별로 ' + ' + '.join(self.qsheets) + '의 수량을 합산했습니다.', '산식')

    def _withhold_totals(self, book):
        """적용 수종이 정해지지 않은 행이 있으면 부분합이 전체 수집량으로 표시되지 않게 한다."""
        for sheet, refs in (
                ('허가신청서', ['E29', 'H29', 'J29', 'L29']),
                ('미이용예정수량조사서', [f'{col}{self.srow(31)}' for col in 'JORU']),
                ('집계표', [f'{col}{18 + self.species_extra}' for col in 'DEFGHIJKLMNO'])):
            for ref in refs:
                book[sheet].set(ref, None, exact=True)
        for name in self.qsheets:
            q = book[name]
            for col in 'LOPRSTUVW':
                q.set(self._qref(q, f'{col}54'), None, exact=True)
            for ref in ('K60', 'K61', 'K62', 'K63', 'G62', 'G63', 'G64', 'G65'):
                q.set(self._qref(q, ref), None, exact=True)
            for col in 'IJKLMNOPQRST':
                q.set(f'{col}{SPECIES_ROWS.stop + self.species_extra + self.measure_extra[name]}', None, exact=True)
        for idx, sp in enumerate(self.species_names):
            if sp in self.incomplete_species:
                for col in 'DEFGHIJKLMNO':
                    book['집계표'].set(f'{col}{12 + idx}', None, exact=True)
                for col in 'JORU':
                    book['미이용예정수량조사서'].set(f'{col}{self.srow(25) + idx}', None, exact=True)
        book['허가신청서'].set('H29', '산출 보류')

    def _guard_pending_quantity(self, book):
        """자료가 없을 때만 계산식을 조건부로 보류한다. 공문에 있는 확정값과 원래 산식은 유지한다."""
        def guard(sh, ref, condition, pending=''):
            expr = sh.read(ref)[1]
            if expr:
                sh.set(ref, None, formula=f'IF({condition},{expr},"{pending}")', exact=True)

        survey, summary, app = (book[key] for key in ('미이용예정수량조사서', '집계표', '허가신청서'))
        ready = []
        for name, (has_rows, _) in self.pending_quantity.items():
            q = book[name]
            offset = self.measure_extra[name]
            total = 54 + offset
            rows = f'COUNT(H4:H{total-1})>0'
            valid = f'AND(G{58+offset}>0,G{59+offset}>0,{rows})'
            if any(c.get('holdQuantity346') and (c.get('sheet') or '수량표')==name for c in self.comps):
                valid='1=0'
            if not has_rows:
                for c in 'HJLOPRSTUVW':
                    guard(q, f'{c}{total}', rows)
            for ref in ('K58','K59','G60','G61','K60','K61','K62','K63','G62','G63','G64','G65'):
                guard(q, self._qref(q, ref), valid)
            for row in range(70 + offset, 77 + offset + self.species_extra):
                for c in ('MNOPQRST' if has_rows else 'IJKLMNOPQRST'):
                    guard(q, f'{c}{row}', valid)
            ready.append(f'ISNUMBER({self._sref(name)}K{60+offset})')
            idx = self.qsheets.index(name)
            general = 12 + idx
            for dst, source in [('S','T'), ('U','V')]:
                guard(survey, f'{dst}{general}', f'AND(H{general}>0,ISNUMBER({source}{general}))')
            fell = 17 + self.off_g + idx
            for dst, source in [('R','T'), ('U','V')]:
                guard(survey, f'{dst}{fell}', f'AND(N{fell}>0,ISNUMBER({source}{fell}))')
        # 부분합을 전체량으로 보여 주지 않는다.
        complete = 'AND(' + ','.join(ready) + ')'
        for row in range(12, 19 + self.species_extra):
            for col in 'DEFGHIJKLMNO':
                guard(summary, f'{col}{row}', complete)
        for row in range(self.srow(25), self.srow(31) + 1):
            for col in 'JORU':
                guard(survey, f'{col}{row}', complete)
        for col in 'EHJL':
            guard(app, col + '29', complete, '산출 보류' if col == 'H' else '')
        # 별도 공문으로 입력한 벌채 본수와 재적은 그대로 둔다.
        first = 17 + self.off_g
        last = first + len(self.qsheets) - 1
        for col in 'HKP':
            guard(survey, col + str(self.srow(20)), f'COUNT({col}{first}:{col}{last})={len(self.qsheets)}')

    def _quantity_print(self, book):
        """수량 요약표까지만 인쇄하고, 큰 매목조서만 세로 장수를 자동 조절한다."""
        from lxml import etree

        defs = book.workbook.find(Q('definedNames'))
        if defs is None:
            return
        for name, delta in (('집계표', self.species_extra),
                            ('미이용예정수량조사서', self.species_extra + self.off_g + self.off_f)):
            dimension = book[name].tree.find(Q('dimension'))
            if dimension is not None and delta:
                dimension.set('ref', shift_rows_in_formula(dimension.get('ref'), name, 12, delta, True))
        for name in self.qsheets:
            offset = self.measure_extra[name]
            last = layout.print_end(book[name], 65 + offset)
            idx = str(book.sheet_order.index(name))
            local = {dn.get('name'): dn for dn in defs if dn.get('localSheetId') == idx}
            area = local.get('_xlnm.Print_Area')
            if area is None:
                area = etree.SubElement(defs, Q('definedName'), name='_xlnm.Print_Area', localSheetId=idx)
            area.text = self._sref(name) + '$A$1:$W$' + str(last)
            dimension = book[name].tree.find(Q('dimension'))
            if dimension is not None and offset + self.species_extra > 0:
                dimension.set('ref', shift_rows_in_formula(dimension.get('ref'), name, MEAS_LAST, offset + self.species_extra, True))
            if MEAS_LAST - MEAS_FIRST + 1 + offset > 100:
                book[name].tree.find(Q('pageSetup')).set('fitToHeight', '0')
                title = local.get('_xlnm.Print_Titles')
                if title is None:
                    title = etree.SubElement(defs, Q('definedName'), name='_xlnm.Print_Titles', localSheetId=idx)
                title.text = self._sref(name) + '$1:$3'
                self.L.note(f'{name} 측정행이 100행을 넘어 가로 1쪽·세로 자동으로 인쇄합니다. 1~3행은 매 페이지에 반복합니다.', '인쇄')
        book._wb_dirty = True

    def _lookups(self, book):
        if getattr(self, '_lk', None) is None:
            jj, cv = book['조재율표'], book['전환계수']
            jhead = {}
            for col in 'BCDEFGHI':
                v = jj.read(f'{col}2')[0]
                if v:
                    jhead[str(v)] = col
            conv = {}
            for rr in range(2, 30):
                k = cv.read(f'A{rr}')[0]
                if k and k not in conv:
                    conv[k] = (cv.read(f'B{rr}')[0], cv.read(f'C{rr}')[0])
            rate = {}
            for rr in range(3, 60):
                d = jj.read(f'A{rr}')[0]
                if d is not None and d not in rate:
                    rate[d] = rr
            self._lk = dict(jj=jj, jhead=jhead, conv=conv, rate=rate)
        return self._lk

    def _fill_measure(self, book, q, rows, prefer_raw=False):
        """측정 원행을 전부 채우고 적용 수종·계수 근거가 없는 행의 목록을 돌려준다."""
        L = self.L
        lk = self._lookups(book)
        unknown = []
        for i in range(max(len(rows), MEAS_LAST - MEAS_FIRST + 1)):
            r = MEAS_FIRST + i
            if i >= len(rows):
                for col in 'ABCDEFGHIJKLMNOPQRSTUVW':
                    if q.read(f'{col}{r}') != (None, None):
                        q.clear(f'{col}{r}')
                continue
            row = rows[i]
            for col, key in zip('EFGH', ('species', 'dbh', 'height', 'count')):
                q.set(f'{col}{r}', row[key], exact=True)
            if row.get('legacy'):
                self._write_legacy_row(q, r, row['legacy'])
                continue
            info = species.info(row['species'])
            if not info:
                unknown.append(row)
                self.incomplete_species.add(row['species'])
                for col in 'ABCDIJKLMNOPQRSTUVW':
                    q.clear(f'{col}{r}')
                if isinstance(row.get('unitVol'), (int, float)) and row['unitVol'] > 0:
                    q.set(f'I{r}', row['unitVol'], exact=True)
                    q.set(f'J{r}', None, formula=f'=H{r}*I{r}', exact=True)
                continue
            q.set(f'A{r}', info['단재적 수종'], exact=True)
            q.set(f'B{r}', info['조재율 수종'], exact=True)
            q.set(f'C{r}', info['전환계수 수종'], exact=True)
            q.set(f'D{r}', info['비중 구분'], exact=True)
            q.set(f'K{r}', None, formula=f"{info['비중']}*I{r}*1000", exact=True)
            m, n = lk['conv'].get(info['전환계수 수종'], (None, None))
            q.set(f'M{r}', m, exact=True)
            q.set(f'N{r}', n, exact=True)
            col = lk['jhead'].get(info['조재율 수종'])
            qv = None
            if col and row['dbh'] in lk['rate']:
                qv = lk['jj'].read(f'{col}{lk["rate"][row["dbh"]]}')[0]
            q.set(f'Q{r}', qv, exact=True)
            collection_reference.linked_measure(book, q, r, getattr(self, '_species_range', None), info, (m, n), qv)
            if row.get('measured'):
                for key, value in row['measured'].items():
                    q.set(f'{key}{r}', value, exact=True)
                continue
            if m is None or n is None or (qv is None and row['dbh'] > 10):
                self.incomplete_species.add(row['species'])
                unknown.append(row)
                for col in 'OPRSTUVW':
                    q.clear(f'{col}{r}')
        if 0 < len(rows) < MEAS_LAST - MEAS_FIRST + 1:
            q.hide_rows(MEAS_FIRST + len(rows), MEAS_LAST)   # unused rows hidden (not deleted) so the sheet prints on one page
        # 양식의 조회값이 없거나 기초자료 우선 설정일 때만 근거 단재적으로 대체한다.
        from . import formula as fx
        ctx = fx.Context(book)
        diff = []
        use_source = self.measure_linked or self.options.get('unitVolume') == 'source' or prefer_raw
        for i, row in enumerate(rows):
            u = row.get('unitVol')
            if row.get('legacy') or not isinstance(u, (int, float)) or u <= 0 or not species.info(row['species']):
                continue
            r = MEAS_FIRST + i
            try:
                tv = ctx.value(q.name, r, 9)
            except Exception:
                tv = None
            if not isinstance(tv, (int, float)) or abs(float(tv) - float(u)) > 0.00006:
                if use_source or not isinstance(tv, (int, float)):
                    q.set(f'I{r}', float(u), exact=True)
                diff.append((row['species'], row['dbh'], row['height'], tv, u))
        if diff:
            ex = diff[0]
            eg = f'(예: {ex[0]} 경급 {ex[1]:g}·수고 {ex[2]:g} 양식 {ex[3] if isinstance(ex[3], (int, float)) else "없음"} / 기초자료 {ex[4]:g})'
            if use_source:
                origin = '동일 현장 기존 수량표' if self.measure_linked else '기초자료 재적조서'
                L.note(f'{q.name} 단재적이 양식의 수간재적표와 다른 {len(diff)}줄은 {origin}의 단재적을 I열에 적용했습니다 {eg}.', '산식')
            else:
                L.note(f'{q.name} 단재적: {len(diff)}줄은 기초자료 재적조서의 단재적이 양식 안 수간재적표와 다릅니다 {eg}. 양식 수식(수간재적표) 값을 두었고, '
                       '기초자료 단재적을 그대로 쓰려면 설정의 ‘단재적 기준’을 바꾸세요.', '산식')
        for i, row in enumerate(rows, MEAS_FIRST):
            sp = row['species']
            if sp not in self.incomplete_species:
                if self._work_basis:
                    collect_basis341.set_products(q,i)
                else:
                    biomass.set_products(q, i, self.species_class.get(sp, species.conifer(sp)))
        return unknown

    # ------------------------------------------------------------ 공식 수량 맞춤
    @staticmethod
    def _formula_tail(formula, text='', wrap=None):
        """수식의 계산식 끝에 text를 붙이고(wrap이 있으면 ROUND(…,wrap)으로 감싼다) 돌려준다.

        양식 수식이 =IF(조건, 계산식, "") 꼴이면 조건과 빈칸 처리는 그대로 두고 계산식만 바꾼다.
        """
        f = str(formula or '').lstrip('=').strip()
        if not f:
            return None

        def change(expr):
            expr = expr.strip() + text
            return f'ROUND({expr},{wrap})' if wrap is not None else expr

        if f.upper().startswith('IF(') and f.endswith(')'):
            depth, quote, parts, start = 0, False, [], 3
            for i in range(3, len(f) - 1):
                ch = f[i]
                if ch == '"':
                    quote = not quote
                elif not quote and ch == '(':
                    depth += 1
                elif not quote and ch == ')':
                    depth -= 1
                    if depth < 0:
                        parts = None
                        break
                elif not quote and ch == ',' and depth == 0:
                    parts.append(f[start:i])
                    start = i + 1
            if parts is not None and len(parts) == 2 and depth == 0:
                return f'=IF({parts[0]},{change(parts[1])},{f[start:-1]})'
        return '=' + change(f)

    @staticmethod
    def _signed(value, digits):
        text = f'{value:+.{digits}f}'
        if '.' in text:
            text = text.rstrip('0').rstrip('.')
        return text

    @staticmethod
    def _source_units_match(rows, area, plot, official):
        """기초자료에 적힌 단재적만으로 낸 총 재적이 공식 재적과 같은가(공식 수치가 적힌 소수 자리에서 비교).

        예: 단재적 합 × 10000 ÷ 표준지면적 × 면적 = 315.5312, 공식 315.5 → 같음. 353.3994와 353.32 → 다름.
        """
        try:
            if not rows or not area or not plot or not official:
                return False
            if any(isinstance(r.get('unitVol'), bool) or not isinstance(r.get('unitVol'), (int, float)) or r['unitVol'] <= 0 for r in rows):
                return False
            total = sum(float(r['count']) * float(r['unitVol']) for r in rows) * 10000 / float(plot) * float(area)
            target = round(float(official), 2)
            digits = next((d for d in (0, 1) if abs(round(target, d) - target) < 1e-9), 2)
            return abs(round(total, digits) - target) < 1e-9
        except (TypeError, ValueError, ZeroDivisionError, KeyError):
            return False

    def _fit_official(self, book, q, official_vol, official_cnt, label, rate=None):
        """수량표의 총 재적·전체본수를 공식 벌채 재적·본수에 맞춘다(밍굴의 실제 제출 방식).

        제출본은 ha당 재적·ha당 본수 수식 끝에 보정값을 붙인다
        (예: =$J$23/($G$28/10000)+8, =ROUND($H$23/$G$28*10000,0)-177, 총 재적 =$G$29*$G$27+0.06).
        표준지 원산출과 공식 수치, 붙인 보정값은 작성 기록과 검토표에 함께 남긴다. 주·부산물은 표준지 원산식 그대로다.
        돌려주는 값: dict(volume=bool, count=bool, …)
        """
        L = self.L
        done = dict(volume=False, count=False)
        if any(cp.get("survey346") and (not self.multi or cp.get("sheet")==q.name) for cp in self.comps):
            return done
        if any((cp.get("direct346") or cp.get("recovery346") or cp.get("paired346")) and (not self.multi or cp.get("sheet")==q.name) for cp in self.comps):
            return official332.fit(self,book,q,official_vol,official_cnt,label)
        if L.get('acceptCount') is not None or L.get('acceptVolume') is not None:
            return official332.fit(self, book, q, official_vol, official_cnt, label)
        if self.options.get('officialFit', 'fit') == 'raw':
            return done
        from . import formula as fx
        ctx = fx.Context(book)
        g58, g60, g61 = (self._qref(q, x) for x in ('G58', 'G60', 'G61'))
        k58, k59 = self._qref(q, 'K58'), self._qref(q, 'K59')

        def val(ref):
            r, c = parse_ref(ref)
            try:
                v = ctx.value(q.name, r, c)
            except Exception:
                return None
            return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None

        area, raw_vha, raw_nha = val(g58), val(g60), val(g61)
        if not area or area <= 0:
            return done
        if official_vol and raw_vha and raw_vha > 0 and q.read(g60)[1] and q.read(k58)[1]:
            target = round(float(official_vol), 2)
            raw_total = raw_vha * area
            adj, res, digits = 0.0, 0.0, 2
            # 공식 수치가 소수 첫째 자리까지만 적혀 있고(예: 315.5) 원산출이 그 자리에서 같은 값이면(315.53) 보정하지 않는다(삼가리 산173 제출본 방식)
            one_place = abs(round(target, 1) - target) < 1e-9 and abs(round(target) - target) > 1e-9
            within = one_place and abs(round(raw_total, 1) - target) < 1e-9 and abs(raw_total - target) >= 0.004
            if within:
                done.update(volume=True, rawVolume=raw_total, officialVolume=target, volumeAdj=0.0, volumeRes=0.0,
                            volumePct=abs(target - raw_total) / raw_total * 100, withinRounding=True)
                L.note(f'{label} 총 재적 {raw_total:,.2f}㎥는 공식 벌채 재적 {target:,.1f}㎥와 소수 첫째 자리에서 같은 값이라 보정값을 붙이지 않았습니다 '
                       '(실제 제출본과 같은 방식).', '산식')
                self.checks.append((f'{label} 재적 맞춤', f'{target:,.1f}㎥', f'표준지 원산출 {raw_total:,.2f}㎥ · 소수 첫째 자리에서 같음, 보정 없음'))
            else:
                if abs(raw_total - target) >= 0.004:
                    for digits in (2, 3, 4):
                        adj = round(target / area - raw_vha, digits)
                        if abs((raw_vha + adj) * area - target) < 0.004:
                            break
                    else:
                        digits = 2
                        adj = round(target / area - raw_vha, 2)
                        res = round(target - (raw_vha + adj) * area, 2)
                if adj:
                    q.set(g60, None, formula=self._formula_tail(q.read(g60)[1], self._signed(adj, digits)), exact=True)
                if adj or res:
                    q.set(k58, None, formula=self._formula_tail(q.read(k58)[1], self._signed(res, 2) if res else '', wrap=2), exact=True)
                pct = abs(target - raw_total) / raw_total * 100
                done.update(volume=True, rawVolume=raw_total, officialVolume=target, volumeAdj=adj, volumeRes=res, volumePct=pct)
                how = (f'ha당 재적 수식 끝에 {self._signed(adj, digits)}' + (f', 총 재적 수식 끝에 {self._signed(res, 2)}' if res else '')) if adj or res else '보정 없이 같음'
                same_rate = rate and abs(raw_total * rate - target) <= max(0.5, target * 0.002)
                msg = (f'{label} 총 재적을 공식 벌채 재적 {target:,.2f}㎥에 맞췄습니다. 표준지 원산출 {raw_total:,.2f}㎥'
                       f'(차이 {target - raw_total:+,.2f}㎥, {pct:.1f}%) · {how}'
                       + (f' · 원산출 × 벌채율 {rate * 100:g}%와 같은 값' if same_rate else '') + ' (실제 제출본과 같은 방식).')
                L.note(msg, '산식')
                self.checks.append((f'{label} 재적 맞춤', f'{target:,.2f}㎥', f'표준지 원산출 {raw_total:,.2f}㎥ · {how}'))
                self.adjusts.append(dict(item=f'{label} 총재적', raw=raw_total, official=target, cell=f'{q.name}!{k58}', note=how, unit='㎥'))
                if pct > 20 and not same_rate:
                    warn = (f'{label}: 표준지 원산출 {raw_total:,.2f}㎥와 공식 벌채 재적 {target:,.2f}㎥가 {pct:.0f}% 다릅니다. '
                            '표준지면적(표준지 수)과 측정행을 원본과 대조하세요.')
                    L.note(warn, '확인')
                    if pct > 50:
                        self.blocking.append(warn)
        if official_cnt and raw_nha and raw_nha > 0 and q.read(g61)[1]:
            target = float(math.floor(float(official_cnt) + 0.5))
            raw_total = raw_nha * area
            adj = float(round(target / area - raw_nha))
            res = round(target - (raw_nha + adj) * area, 2)
            if adj:
                q.set(g61, None, formula=self._formula_tail(q.read(g61)[1], self._signed(adj, 0)), exact=True)
            base = q.read(k59)[1] or f'{g61}*{g58}'
            q.set(k59, None, formula=self._formula_tail(base, self._signed(res, 2) if res else '', wrap=0), exact=True)
            pct = abs(target - raw_total) / raw_total * 100
            done.update(count=True, rawCount=raw_total, officialCount=target, countAdj=adj, countRes=res, countPct=pct)
            how = (f'ha당 본수 수식 끝에 {self._signed(adj, 0)}' if adj else 'ha당 본수 그대로') + (f', 전체본수 수식 끝에 {self._signed(res, 2)}' if res else '')
            L.note(f'{label} 전체본수를 공식 벌채 본수 {target:,.0f}본에 맞췄습니다. 표준지 원산출 {raw_total:,.0f}본'
                   f'(차이 {target - raw_total:+,.0f}본, {pct:.1f}%) · {how}.', '산식')
            self.checks.append((f'{label} 본수 맞춤', f'{target:,.0f}본', f'표준지 원산출 {raw_total:,.0f}본 · {how}'))
            self.adjusts.append(dict(item=f'{label} 전체본수', raw=raw_total, official=target, cell=f'{q.name}!{k59}', note=how, unit='본'))
        self.fits[q.name] = done
        return done

    def _survey_general(self, s, q):
        """소반 한 개일 때 조사서 일반현황(본수·재적)과 벌채예정 수량을 수량표와 수식으로 잇는다.

        수량표의 총 재적·전체본수가 공식 벌채 수량에 맞춰졌으면 조사서는 그 칸을 따른다(제출본 방식).
        벌채가 소반의 일부면 일반현황 재적에는 소반 전체(총축적)를 적고 벌채예정 수량은 수량표를 바로 따른다.
        """
        L = self.L
        fit = self.fits.get(q.name) or {}
        sr = self._sref(q.name)
        k58, k59 = self._qref(q, 'K58'), self._qref(q, 'K59')
        stand_vol = L.get('standVolume') if L.get('standAreaHa') else None
        if fit.get('volume'):
            if stand_vol:
                s.set('V12', stand_vol)
                L.target('standVolume', '미이용예정수량조사서!V12')
                s.set('K17', None, formula=f'={sr}{k58}')
            else:
                s.set('V12', None, formula=f'={sr}{k58}')
                s.set('K17', None, formula='=V12')
            L.target('fellingVolume', '미이용예정수량조사서!K17')
        elif L.get('fellingVolume') is not None:
            # 맞춤 수식을 쓰지 않았으면 벌채예정 재적은 수리증·기초자료의 원값을 적는다(일반현황·수량표는 표준지 산식).
            s.set('K17', L.get('fellingVolume'))
            L.target('fellingVolume', '미이용예정수량조사서!K17')
        if fit.get('count'):
            s.set('T12', None, formula=f'={sr}{k59}')
            s.set('H17', None, formula=f'={sr}{k59}' if stand_vol else '=T12')

    def _general_fill415(self, s, put):
        """4.0.15: 조사서 일반현황(면적·평균 흉고·평균 수고)이 비면 수량표 측정행·면적으로 채운다(빈칸 없이)."""
        L = self.L
        try:
            rows = [r for r in (self.measure or []) if isinstance(r.get('count'), (int, float)) and r['count'] > 0]
            if s.read('H12')[0] in (None, ''):
                area = L.get('surveyAreaHa') or (L.get('fellingAreaM2') / 10000 if L.get('fellingAreaM2') else None) or L.get('acceptAreaHa')
                if area:
                    L.put('surveyAreaHaGeneral', round(float(area), 4), '면적(ha)', Source('수량표', '전체 면적(ha)'), status='계산',
                          note='일반현황 면적이 따로 없어 수량표 전체 면적을 씀')
                    put(s, 'H12', L.get('surveyAreaHaGeneral'), 'surveyAreaHaGeneral')
            n = sum(r['count'] for r in rows)
            for ref, key, field, label in (('M12', 'avgDbh', 'dbh', '평균가슴높이지름(㎝)'), ('Q12', 'avgHeight', 'height', '평균수고(m)')):
                if s.read(ref)[0] not in (None, '') or not n:
                    continue
                vals = [(r[field], r['count']) for r in rows if isinstance(r.get(field), (int, float))]
                if not vals:
                    continue
                avg = round(sum(v * c for v, c in vals) / sum(c for _, c in vals))
                seen = sorted({v for v, _ in vals})
                if len({r.get('dbh') for r in rows}) >= 4 and seen[0] <= avg <= seen[-1]:
                    avg = f'{avg}/{seen[0]:g}~{seen[-1]:g}'      # 제출본과 같은 ‘평균/최소~최대’
                L.put(key, avg, label, Source('수량표', '측정행 본수 가중 평균'), status='계산',
                      note='일반현황에 평균값이 없어 측정행(경급·수고)을 본수로 가중 평균')
                put(s, ref, avg, key)
                L.note(f'조사서 {label}: 기초자료 일반현황에 값이 없어 수량표 측정행의 본수 가중 평균 {avg}로 채웠습니다(자동 판단).', '자동')
        except Exception as exc:  # noqa: BLE001
            L.note(f'조사서 일반현황 자동 채우기를 건너뛰었습니다({type(exc).__name__}).', '판독')

    def _write_quantity(self, book, q, s):
        L = self.L
        rows = self.measure
        self._work_basis = None  # 과거 신청서의 산입 범위·수식·가감량을 사용하지 않는다.
        full = bool(self.comps and self.comps[0].get('fullCount'))
        # 수종별로 나뉜 재적조서 파일을 합친 소반: 기초자료에 적힌 단재적만으로 공식 재적이 그대로 나오면 제출본처럼 그 단재적을 쓴다
        # (삼가리 산173 제출본. 그대로 나오지 않는 물곡리 산40 제출본은 양식 재적표 수식 + 보정값이다)
        books = bool(len(self.comps) == 1 and self.comps[0].get('mergedBooks')
                     and self._source_units_match(rows, L.get('surveyAreaHa'), L.get('plotAreaM2'), L.get('fellingVolume')))
        unknown = self._fill_measure(book, q, rows, prefer_raw=(full or books or bool(self._combined_books) or any(c.get("survey346") or c.get("direct346") for c in self.comps)) and self.options.get('unitVolume') != 'template')
        self._flag_unknown('수량표', unknown)
        if not any(r.get('legacy') for r in rows):
            L.note('수량표는 양식의 수종별 비중·전환계수·조재율을 적용했습니다. 외부 엑셀 연결은 갱신하지 않았습니다.', '산식')
        if rows:
            L.target('measurement', f'수량표!E{MEAS_FIRST}:H{MEAS_FIRST + len(rows) - 1}')
        if rows:
            from_linked = self.measure_linked
            L.put('measurement', f'{len(rows)}행 · {sum(r["count"] for r in rows):g}본', '수량표 측정행',
                  Source(self.linked['name'] if from_linked else (L.facts['comp.'+self.comps[0]['label']].sources[0].file if self.comps else '기초자료 수종별 조사결과서'),
                         self.linked['values']['measurement'][1] if from_linked else ('시트 [' + ', '.join(self.comps[0].get('sheets') or []) + ']' if self.comps else '쪽별 표')),
                  status='연결작성본' if from_linked and not self.linked.get('uploaded') else '확인')
        area, plot = L.get('surveyAreaHa'), L.get('plotAreaM2')
        if area:
            q.set(self._qref(q, 'G58'), area, exact=True)
            L.target('surveyAreaHa', f"수량표!{self._qref(q, 'G58')}")
        if plot:
            if full and area:
                q.set(self._qref(q, 'G59'), None, formula=self._qref(q, 'G58') + '*10000', exact=True)
            else:
                q.set(self._qref(q, 'G59'), plot, exact=True)
            L.target('plotAreaM2', f"수량표!{self._qref(q, 'G59')}")
        self._flag_no_area(q, '수량표', area, plot, bool(rows))
        official = self.L.get('fellingCount')
        if self.linked and not official and self.lv('totalCountQty'):
            official = self.use_linked('totalCountQty', 'fellingCount', '벌채 본수', f"수량표!{self._qref(q, 'K59')}") or official
        fit = {}
        if rows and area and plot and not unknown and not self.pending_quantity.get(q.name) and not any(r.get('legacy') for r in rows):
            fit = self._fit_official(book, q, L.get('fellingVolume'), official, '수량표',
                                     rate=((self.comps[0].get('fell') or {}).get('rate') if self.comps else None))
        if official and not fit.get('count'):
            q.set(self._qref(q, 'K59'), official, exact=True)
        if official:
            L.target('fellingCount', f"수량표!{self._qref(q, 'K59')}")
        self._write_species_names(q)
        self._write_species_rows(s, self.species_names)

    def _write_species_names(self, q):
        for k in range(len(SPECIES_ROWS) + self.species_extra):
            r = SPECIES_ROWS.start + k + self.measure_extra[q.name]
            q.set(f'H{r}', self.species_names[k] if k < len(self.species_names) else None, exact=True)

    def _flag_unknown(self, where, unknown):
        if not unknown:
            return
        names = sorted({str(r.get('species') or '이름 공란') for r in unknown})
        msg = (f'{where} 원행 {len(unknown)}줄({sum(r["count"] for r in unknown):g}본)의 수종·흉고·수고·본수를 보존했습니다. '
               f'수종 ‘{", ".join(names)}’의 적용계수 근거가 없어 수집량 합계를 보류했습니다.')
        self.L.missing('unknownSpecies.' + where, '수종 확인', msg)
        self.blocking.append(msg)

    def _flag_no_area(self, q, where, area, plot, has_rows):
        """전체 면적·표준지면적이 없으면 수량 요약표가 계산되지 않는다(#DIV/0!). 빈 채로 넘어가지 않고 분명히 알린다."""
        reason=next((c.get('holdQuantity346') for c in self.comps if (c.get('sheet') or '수량표')==q.name),None)
        if reason:
            self.pending_quantity[q.name]=(has_rows,reason)
            if reason not in self.blocking:self.blocking.append(reason)
            return
        lack = [n for n, v in (('전체 면적(ha)', area), ('표준지면적(㎡)', plot)) if not v]
        if not lack and has_rows:
            return
        if not has_rows:
            lack.append('측정행(경급·수고·본수)')
        msg = f'{where}의 {"·".join(lack)}을 확인하지 못해 산출을 보류했습니다. 수량표 원본 또는 직접 입력값을 확인하세요.'
        self.pending_quantity[q.name] = (has_rows, msg)
        field = 'noArea.' + where if has_rows or self.multi else 'measurement'
        self.L.missing(field, where + (' 면적' if has_rows else ' 측정행'), msg)
        if not has_rows:
            self.L.target(field, f'{q.name}!E4:H53')
        for value, ref in ((area, 'G58'), (plot, 'G59')):
            if not value:
                self.L.target(field, f'{q.name}!{self._qref(q, ref)}')
        self.blocking.append(msg)

    def _write_quantity_multi(self, book, s):
        """소반별 수량표 → 집계표(소반 합) → 조사서(일반현황·벌채예정 수량을 소반마다 한 줄씩).

        솎아베기 소반은 수량표가 소반 전체(벌채 전)를 담으므로, 벌채예정 수량 줄에 벌채 수량과 잔존 수량을 나눠 적는다.
        """
        L = self.L
        comps = [cp for cp in self.comps if cp.get('sheet')]
        site = self.site_cell()
        for cp in comps:
            q = book[cp['sheet']]
            # 숲가꾸기 설계 원장은 재적표의 단재적과 행별 환산 순서를 함께 보존한다.
            use_raw = cp.get('volumeByRow') and self.options.get('unitVolume') != 'template'
            books = cp.get('mergedBooks') and self._source_units_match(cp['crows'], cp.get('areaHa'), cp.get('plotM2'), cp.get('officialVolume'))
            plan_raw = (cp.get('planMeasured') or cp.get('fullCount') or cp.get('direct346') or books) and self.options.get('unitVolume') != 'template'
            unknown = self._fill_measure(book, q, cp['crows'], prefer_raw=use_raw or plan_raw)
            self._flag_unknown(f'소반 {cp["label"]}', unknown)
            known = cp['crows']
            if cp.get('areaHa'):
                q.set(self._qref(q, 'G58'), cp['areaHa'], exact=True)
            if cp.get('fullCount') and cp.get('areaHa'):
                q.set(self._qref(q, 'G59'), None, formula=self._qref(q, 'G58') + '*10000', exact=True)
            elif cp.get('plotM2'):
                q.set(self._qref(q, 'G59'), cp['plotM2'], exact=True)
            if use_raw:
                area_ref, plot_ref = self._qref(q, 'G58'), self._qref(q, 'G59')
                terms = [f'ROUND(ROUND(ROUND(J{i}*10000/{plot_ref},9),2)*{area_ref},2)'
                         for i in range(MEAS_FIRST, MEAS_FIRST + len(known))]
                expression = '=SUM(' + ','.join(terms) + ')'
                if len(expression) <= 8192 and len(terms) <= 255:
                    q.set(self._qref(q, 'K58'), None, formula=expression, exact=True)
                    L.note(f'{q.name} 총재적은 재적조서 원표 G열(ha당 재적)과 I열(소반 재적)의 '
                           '반올림 순서에 따라 행별로 소수 둘째 자리까지 계산해 합산했습니다.', '산식')
            self._flag_no_area(q, f'소반 {cp["label"]}', cp.get('areaHa'), cp.get('plotM2'), bool(known))
            if any(row.get('measured') for row in known):
                L.note(f'{q.name} 같은 실측행의 단목중량·가지/잎 전환계수·조재율은 연결된 원본 K·M·N·Q열 기준입니다.', '산식')
            if (self.measure_linked or cp.get('planMeasured') or cp.get('thin')) and cp.get('standVolume') and cp.get('areaHa'):
                q.set(self._qref(q, 'K58'), cp['standVolume'], exact=True)
                q.set(self._qref(q, 'G60'), None, formula='=' + self._qref(q, 'K58') + '/' + self._qref(q, 'G58'), exact=True)
            fit = {}
            if (known and not unknown and not cp.get('thin') and not use_raw and not cp.get('countUnresolved')
                    and not ((self.measure_linked or cp.get('planMeasured')) and cp.get('standVolume'))
                    and cp.get('areaHa') and (cp.get('plotM2') or cp.get('fullCount')) and not self.pending_quantity.get(q.name)):
                # 모두베기 소반: 수량표 총 재적·전체본수를 그 소반의 공식 벌채 수량에 수식으로 맞춘다(제출본 방식)
                fit = self._fit_official(book, q, cp.get('officialVolume'), cp.get('officialCount'), q.name,
                                         rate=(cp.get('fell') or {}).get('rate'))
            cp['fit'] = fit
            if cp.get('countUnresolved'):
                q.set(self._qref(q, 'K59'), None, exact=True)
            elif fit.get('count'):
                L.target(f'comp.{cp["label"]}.count', f"{q.name}!{self._qref(q, 'K59')}")
            elif cp.get('standCountOfficial'):
                q.set(self._qref(q, 'K59'), cp['standCountOfficial'], exact=True)       # 전체본수 = 소반 전체 본수
                L.target(f'comp.{cp["label"]}.count', f"{q.name}!{self._qref(q, 'K59')}")
            if cp.get('survey346') and cp.get('thin') and cp.get('standRows'):
                if cp.get('officialVolume') is not None:q.set(self._qref(q,'K58'),cp['officialVolume'],exact=True)
                if cp.get('officialCount') is not None:q.set(self._qref(q,'K59'),cp['officialCount'],exact=True)
            self._write_species_names(q)
            if site:
                place = self._qref(q, 'I65')
                # 원본의 한 줄 자동 맞춤과 정렬을 사용한다. 행 높이와 글꼴은 변경하지 않는다.
                q.set(place, f'{site} ({cp["label"]})')
            L.target(f'comp.{cp["label"]}', f'{cp["sheet"]}!E{MEAS_FIRST}:H{MEAS_FIRST + max(len(known), 1) - 1}')
        L.note('수량표 A~D·K(비중)·M·N·Q열은 원본 수식이 외부 엑셀([69]적용수종·전환계수·조재율표)을 참조합니다. 연결을 갱신하지 않고 '
               '검증된 원본 저장값(수종 77종 조회표)과 양식 내부 표의 값을 넣었습니다. I열 단재적은 설정에 따라 양식 수식 또는 기초자료를 적용합니다.', '외부연결')
        total_rows = sum(len(cp['crows']) for cp in comps)
        src0 = L.facts[f'comp.{comps[0]["label"]}'].sources[0]
        L.put('measurement', ' + '.join(f'{cp["label"]} {len(cp["crows"])}행·{sum(r["count"] for r in cp["crows"]):g}본' for cp in comps), '수량표 측정행',
              Source(src0.file, '소반별 재적조서(표준지 매목조사)', sha256=src0.sha256), status='확인' if total_rows else '미확인')
        for cp in comps:
            L.target('measurement', f'{cp["sheet"]}!E{MEAS_FIRST}:H{MEAS_FIRST + max(len(cp["crows"]), 1) - 1}')
        # 조사서 일반현황: 소반마다 원본 한 줄 단위로 표시한다.
        # 4.0.5: 미이용 산림바이오매스는 임야에서 나오므로 지목을 읽지 못하면 ‘임’(13번 제출본 이인리 372-3·노촌리 등)
        jimok = L.get('jimok') or '임'
        for k, cp in enumerate(comps):
            r = 12 + k
            sr = self._sref(cp['sheet'])
            q = book[cp['sheet']]
            site_k = cp.get('site40') or site                # 4.0: 소반마다 필지가 다르면 야장의 소재지
            s.set(f'B{r}', f'{site_k} ({cp["label"]})' if site_k else f'({cp["label"]})')
            s.set(f'F{r}', cp.get('jimok') or jimok)
            s.set(f'H{r}', cp.get('standHa') or cp.get('areaHa'))
            s.set(f'J{r}', cp.get('age'))
            s.set(f'M{r}', cp.get('dbh'))
            s.set(f'Q{r}', cp.get('height'))
            if cp.get('countUnresolved'):
                s.set(f'S{r}', None, exact=True)
                s.set(f'T{r}', None, exact=True)
            else:
                s.set(f'S{r}', None, formula=f'=T{r}/H{r}', exact=True)
                s.set(f'T{r}', None, formula=f"={sr}{self._qref(q, 'K59')}", exact=True)
            s.set(f'U{r}', None, formula=f'=V{r}/H{r}', exact=True)
            part = (not cp.get('thin') and (cp.get('fit') or {}).get('volume') and cp.get('stockTotal')
                    and cp.get('standHa') and cp.get('areaHa') and cp['standHa'] > cp['areaHa'] + 0.005)
            cp['partFelling'] = bool(part)
            if part:
                s.set(f'V{r}', round(cp['stockTotal'], 2), exact=True)      # 벌채가 소반의 일부: 일반현황 재적은 소반 전체(총축적)
            else:
                s.set(f'V{r}', None, formula=f"={sr}{self._qref(q, 'K58')}", exact=True)
            L.target(f'comp.{cp["label"]}', f'미이용예정수량조사서!B{r}:V{r}')
        # 벌채예정 수량: 소반마다 한 줄
        f0 = 17 + self.off_g
        kinds = [cp.get('workType') for cp in comps]
        per_row = len({k for k in kinds if k}) > 1
        last_f = f0 + 2 + self.off_f                                     # 벌채예정 수량의 마지막 줄(그 아래가 계)
        if per_row:
            s.remove_merge(f'B{f0}:B{last_f + 1}')                       # 벌채종이 소반마다 다르면 줄마다 적는다
            for r in range(f0, last_f + 2):
                s.copy_style(f'C{r}', f'B{r}')
        else:
            s.set(f'B{f0}', L.get('workType') or next((k for k in kinds if k), None))     # 수식(=허가신청서!D23)이 빈 칸을 0으로 보이지 않게 글자로 적는다
        thin_any = False
        for k, cp in enumerate(comps):
            r, gr = f0 + k, 12 + k
            if per_row:
                s.set(f'B{r}', cp.get('workType'), exact=True)
            s.set(f'C{r}', ','.join(cp['names']))
            s.set(f'E{r}', round((cp.get('areaHa') or 0) * 10000) or None)
            oc, sc, rem = cp.get('officialCount'), cp.get('standCountOfficial'), cp.get('officialRemain')
            ov, tv = cp.get('officialVolume'), cp.get('standVolume')
            thin = bool(cp.get('thin'))
            thin_any = thin_any or thin
            if cp.get('countUnresolved'):
                s.set(f'H{r}', None)
            elif thin and oc is None:
                s.set(f'H{r}', None)
            elif thin and (rem is None or sc is None or abs(sc - rem - oc) > .001):
                s.set(f'H{r}', oc)
            elif thin and rem is not None:
                s.set(f'H{r}', None, formula=f'=T{gr}-T{r}')              # 벌채 본수 = 소반 전체 − 잔존
            elif oc and sc and abs(oc - sc) > 0.5:
                s.set(f'H{r}', oc)
            else:
                s.set(f'H{r}', None, formula=f'=T{gr}')
            if cp.get('partFelling'):
                s.set(f'K{r}', None, formula=f"={self._sref(cp['sheet'])}{self._qref(book[cp['sheet']], 'K58')}")   # 수량표 총 재적(공식 벌채 재적에 맞춤)
            elif thin and ov is None:
                s.set(f'K{r}', None, exact=True)
            elif (cp.get('fit') or {}).get('volume'):
                s.set(f'K{r}', None, formula=f'=V{gr}')                # 일반현황 재적 = 수량표 총 재적 = 공식 벌채 재적
            elif ov is not None:
                s.set(f'K{r}', ov)                                    # 벌채 재적 = 수리(신고) 재적
            else:
                s.set(f'K{r}', None, formula=f'=V{gr}')
            s.set(f'N{r}', None, formula=f'=E{r}/10000')
            s.set(f'P{r}', None, formula=f'=K{r}')
            if thin:
                if rem is not None:
                    s.set(f'T{r}', rem)
                    s.set_format(f'T{r}', num_fmt=INT_FMT)
                    s.set(f'R{r}', None, formula=f'=T{r}/N{r}')
                else:
                    s.set(f'R{r}', None)
                    s.set(f'T{r}', None)
                if tv is not None and ov is not None and tv >= ov:
                    s.set(f'V{r}', None, formula=f'=V{gr}-K{r}')
                    s.set(f'U{r}', None, formula=f'=V{r}/N{r}')
                else:
                    s.set(f'V{r}', cp.get('remainVolume'))
                    s.set(f'U{r}', None, formula=f'=V{r}/N{r}' if cp.get('remainVolume') is not None else None)
                L.target(f'comp.{cp["label"]}.remain', f'미이용예정수량조사서!T{r}')
                L.note(f'소반 {cp["label"]}({cp.get("workType") or "솎아베기"}): 수량표는 소반 전체(벌채 전) {sc or 0:,.0f}본·{tv or 0:,.2f}㎥를 담고, 조사서 벌채예정 수량에는 '
                       f'벌채 {oc or 0:,.0f}본·{ov or 0:,.2f}㎥와 잔존 {rem or 0:,.0f}본을 나눠 적었습니다. 수집 예정량은 소반별 수량표와 적용 수종 기준에 따라 산정합니다.', '확인')
            else:
                for col in 'RTUV':
                    s.set(f'{col}{r}', 0)
            L.target(f'comp.{cp["label"]}.volume', f'미이용예정수량조사서!K{r}')
        if all(cp.get('countUnresolved') for cp in comps):
            s.set(f'H{last_f + 1}', L.get('acceptCount'), exact=True)
            L.target('fellingCount', f'미이용예정수량조사서!H{last_f + 1}')
        if len(comps) <= last_f - f0:
            s.hide_rows(f0 + len(comps), last_f)                         # 쓰지 않는 벌채예정 줄은 숨긴다(실제 제출본과 같음)
        if thin_any:
            s.set_format(f'T{last_f + 1}', num_fmt=INT_FMT)
            L.put('remain', '솎아베기 소반 잔존 수량 기재', '잔존본수·잔존재적', Source('신고수리증·기초자료', '잔존본수 / 소반 전체 − 벌채'))
        else:
            L.put('remain', 0, '잔존본수·잔존재적', Source('기초자료', '모두베기: 벌채예정수량 잔존 0 / 0.00'))
        L.target('fellingAreaM2', '미이용예정수량조사서!E%d:E%d' % (f0, f0 + len(comps) - 1))
        self._write_species_rows(s, self.species_names)

    def _read_project_scope(self, docs):
        official332.project(self, [d for d in docs if getattr(d, 'group', '') == 'permit'],
                            [d for d in docs if getattr(d, 'group', '') != 'permit'])

    def _main_rule(self):
        if getattr(self, 'main_rule', None):
            return self.main_rule
        opt = str(self.options.get('mainRule') or 'auto')
        purpose = str(self.L.get('purpose') or '')
        is_fire, is_pine = self.fire_damage, self.pine_wilt
        if getattr(self, 'official344', {}).get('purpose'):
            is_fire = '산불 피해목' in purpose
            is_pine = (is_pine or getattr(self,'_pine344',False)) and '산림병해충 방제' in purpose
        if opt == 'conifer':
            opt = 'pine'
            self.L.note('이전 침엽수 일괄 설정에 재선충 대상 수종 제한을 반영했습니다.', '수종')
        if opt in yield_rules.LABELS:
            rule, why = opt, '화면에서 고른 기준'
            if (is_fire and rule != 'all') or (is_pine and rule != 'pine'):
                self.L.note('선택한 수집 기준과 현장 사업 표시가 다릅니다. 수집 대상을 확인하세요.', '충돌')
        elif is_pine and is_fire:
            rule, why = 'none', '재선충·산불피해목 근거 중복'
            msg = '재선충과 산불피해목 근거가 함께 있습니다. 해당 사업을 선택하거나 소반별로 나눠 작성하세요.'
            self.blocking.append(msg)
            self.ambiguous_scope = True
            self.L.note(msg, '충돌')
        elif is_fire:
            rule, why = 'all', '산불피해목 벌채 근거'
        elif is_pine:
            rule, why = 'pine', '공문·야장의 재선충 방제 또는 감염목 처리 근거'
        elif getattr(self, '_pine_chip40', None):
            rule, why = 'pine', '공문·기초자료의 소나무류 파쇄 처리 조건(소나무류는 원목까지 수집 대상)'
            self.L.note('소나무류를 파쇄해 처리하라는 조건이 있어 소나무류는 주산물까지 수집량에 넣었습니다(' + self._pine_chip40.label()
                        + '). 다르게 하려면 수집 기준을 직접 고르세요.', '산식')
        else:
            rule, why = 'none', '일반 벌채'
        self._pdf_basis = None
        if getattr(self,'area_conflict343',None):
            why=self.area_conflict343
        self.main_rule, self.main_rule_why = rule, why
        return rule

    def _linked_pine_rule(self):
        """기존 조사서에 비대상 수종까지 주산물이 들어간 특례는 방제 근거로 쓰지 않는다."""
        found = False
        for row in self.lv('surveySpecies') or []:
            formula = re.sub(r"['$\s=]", '', row.get('formulas', {}).get('J') or '')
            if not re.fullmatch(r'(?:SUM\()?집계표!M(\d+)[+,](?:집계표!)?O\1\)?', formula):
                continue
            raw = str(row.get('species') or '')
            if not yield_rules.pine_target(raw):
                return False
            table_name = yield_rules.canonical(raw)[0]
            if raw in self.species_names or table_name in self.species_names:
                found = True
        return found

    def _included(self, sp):
        rule = self._main_rule()
        if self.ambiguous_scope:
            return False, False
        if getattr(self, 'retain_pine344', False) and yield_rules.pine_target(sp):
            return False,False
        if rule == 'source':
            return self._pdf_basis['selected'][sp]
        if rule == 'pine' and self.species_class.get(sp) is False:
            return False, bool(sp)
        return yield_rules.inclusion(rule, sp)

    def _write_species_rows(self, s, names):
        """집계표의 실제 산입 행만 조사서 수집량으로 보낸다. 벌채량과 실측 원행은 모두 남긴다."""
        L = self.L
        rule = self._main_rule()
        self.survey_sources = [(i, sp) for i, sp in enumerate(names, 12) if any(self._included(sp))]
        excluded = [sp for sp in names if not any(self._included(sp))]
        for k, r in enumerate(range(self.srow(SURVEY_ROWS[0]), self.srow(SURVEY_ROWS[-1]) + 1)):
            for col in 'BJORU':
                s.set(f'{col}{r}', None, exact=True)
            if k >= len(self.survey_sources):
                continue
            src, sp = self.survey_sources[k]
            s.set(f'B{r}', None, formula=f'=집계표!C{src}', exact=True)
            main = self._included(sp)[0]
            expr = f'집계표!M{src}+집계표!O{src}' if main else f'집계표!O{src}'
            s.set(f'J{r}', None, formula=expr, exact=True)
            if sp not in self.incomplete_species:
                if self._work_basis:
                    collect_basis341.set_tons(s,r,src,main,self.species_class.get(sp,species.conifer(sp)))
                else:
                    biomass.set_tons(s, r, self.species_class.get(sp, species.conifer(sp)))
        used = max(1, len(self.survey_sources))
        s.hide_rows(self.srow(SURVEY_ROWS[0]), self.srow(SURVEY_ROWS[0]) + used - 1, hidden=False)
        if used < len(SURVEY_ROWS) + self.species_extra:
            s.hide_rows(self.srow(SURVEY_ROWS[0]) + used, self.srow(SURVEY_ROWS[-1]))
        if self.ambiguous_scope:
            L.conflict('mainRule', self.main_rule_why)
            return
        label = '첨부 원본 기준' if rule == 'source' else yield_rules.LABELS[rule]
        src = self._pdf_basis['src'] if rule=='source' else Source('작성 기준', self.main_rule_why)
        L.put('mainRule', label, '수집 예정량 산입 기준', src,
              status='직접입력' if str(self.options.get('mainRule') or 'auto') != 'auto' else '판단')
        included = ', '.join(f'{sp}({i}행)' for i, sp in self.survey_sources)
        L.note(f'{label} · {self.main_rule_why}. 집계표 반영 수종 {included or "없음"}.', '산식')
        if excluded:
            L.note(('공문에 명시된 존치 수종 · ' if getattr(self,'retain_pine344',False) else '산입 범위 미확정 · ') + ', '.join(excluded), '수종')
        for k, (row, sp) in enumerate(self.survey_sources):
            start = 'L' if self._included(sp)[0] else 'N'
            L.target('mainRule', f'집계표!{start}{row}:O{row} → 미이용예정수량조사서!J{self.srow(25) + k}')
        L.note(SUMMARY_CAPTION, '산식')
        if self._work_basis:
            L.note('동일 측정행을 확인한 기존 신청서의 수량표 kg 산식을 적용했습니다. 가지·잎 중량은 원행별 소수 넷째 자리에서 표시하고, 주산물·부산물 kg을 수종별로 합산한 뒤 1,000으로 나눕니다.','산식')
            return
        L.note(biomass.RULE + '. 수량표의 단목중량과 비중표는 원자료대로 유지합니다. '
               '주·부산물 중량은 각 재적에 환산계수를 곱한 뒤 kg으로 표시하며, 합산 전 별도 반올림하지 않습니다.', '산식')

    def _summary_selection(self, book):
        """전체주산물·전체부산물은 조사 원계다. 신청량은 조사서에서 산입 행만 따로 합산한다."""
        sh = book['집계표']
        last = 18 + self.species_extra
        for col in 'LMNO':
            sh.set(f'{col}{last}', None, formula=f'=SUM({col}12:{col}{last-1})', exact=True)

    def _highlight_summary(self, book):
        from . import summary_color
        chosen = {}
        if not self.ambiguous_scope:
            # 4.0.5: 수량이 아직 비어 있어도 산입 칸 색은 같은 기준으로 칠한다(현장마다 색이 달라 보이지 않게).
            chosen = {row: self._included(sp) for row, sp in self.survey_sources}
        self.summary_highlights = summary_color.fresh(book, chosen, 18 + self.species_extra)
        if self.incomplete_species or self.ambiguous_scope or self.pending_quantity:
            self.summary_highlights['note'] = '수량 근거 또는 산입 범위 미확정으로 색 표시를 보류했습니다.'

    def _uploaded_seal(self, role):
        """직접 올린 같은 필지 작성본에서 같은 역할·명의의 인영만 읽는다."""
        import hashlib
        from lxml import etree
        from .xlsxbook import A, XDR
        src = getattr(self, '_stamp_sample', None)
        if not src or not src.get('uploaded') or Path(src['path']).suffix.lower() not in ('.xlsx', '.xlsm'):
            return None
        if not parcel.same(parcel.parse(str(self.L.get('site') or '')), self.parcel):
            return None
        fields = src['values']
        def value(key):
            return str((fields.get(key) or ('',))[0] or '')
        def ident(v):
            return re.sub(r'[\s\-]+', '', str(v or ''))
        if role in ('applicant', 'delegate'):
            key = 'applicantName' if role == 'applicant' else 'delegateCompany'
            if (companies.find(value(key)) != [self.applicant] or
                    companies.find(str(self.L.get(key) or '')) != [self.applicant]):
                return None
        elif role in ('author', 'delegator'):
            keys = ('author', 'authorLicense') if role == 'author' else ('delegatorName', 'delegatorId')
            if any(not value(k) or ident(value(k)) != ident(self.L.get(k)) for k in keys):
                return None
        else:
            return None
        title, first, last, min_col = {
            'applicant': ('허가신청서', 34, 40, 10),
            'delegate': ('위임장', 41, 44, 24),
            'author': ('미이용예정수량조사서', 26, 120, 20),
            'delegator': ('위임장', 37, 40, 24),
        }[role]
        if not hasattr(self, '_stamp_book'):
            data = Path(src['path']).read_bytes()
            if hashlib.sha256(data).hexdigest() != src['sha256']:
                raise ValueError('첨부한 수집 신청서가 변경되었습니다. 같은 판본을 다시 올려 주세요.')
            self._stamp_book = collection_reference.SealSource(data)
        sample = self._stamp_book
        name = next((s for s in sample.sheet_order if s.strip() == title), None)
        if not name:
            return None
        pics = [p for p in sample.pictures(name) if p['media'] and p['at']
                and first <= p['row'] <= last and p['col'] >= min_col
                and p['ext'] and all(100000 <= v <= 1800000 for v in p['ext'])]
        if len(pics) != 1:
            return None
        pic = pics[0]
        media = pic['media'].lstrip('/')
        if not media.startswith('xl/media/') or not sample.has_part(media):
            return None
        tree = etree.fromstring(sample.raw(sample.drawing_of(name)))
        anchors = [a for a in tree if a.tag in {f'{{{XDR}}}{t}' for t in ('twoCellAnchor','oneCellAnchor','absoluteAnchor')}]
        anchor = anchors[pic['index']]
        if any(a.get('amt') == '0' for a in anchor.iter(f'{{{A}}}alphaModFix')):
            return None  # 양식의 투명한 자리 표시용 그림
        data = sample.raw(media)
        ext = 'png' if data.startswith(b'\x89PNG\r\n\x1a\n') else 'jpeg' if data.startswith(b'\xff\xd8\xff') else None
        if not ext:
            return None
        return data, dict(source=src['name'], sheet=name, anchor=pic['at'],
                          sha256=hashlib.sha256(data).hexdigest(), ext=ext)

    def _seals(self, book):
        from . import seals341
        seals341.collect_company(self, book)

    def _verify_measurements(self, book, bad):
        """표준지 산식과 공문·기초자료 수치를 별개로 보존한 채 대조한다."""
        for idx, name in enumerate(self.qsheets):
            q = book[name]
            cp = self.comps[idx] if self.multi else {}
            rows = cp['crows'] if self.multi else self.measure
            expected = sum(r['count'] for r in rows)
            actual = q.read(self._qref(q, 'H54'))[0]
            if expected and (not isinstance(actual, (float, int)) or abs(actual - expected) > 1e-6):
                bad.append(f'{name} 표본 본수 합계가 원본 {expected:g}본과 다릅니다')
            if self.multi:
                official = cp.get('standVolume')
                basis = '연결 작성본 소반 전체 재적' if self.measure_linked else '기초자료 소반 전체 재적'
                if official is None and not cp.get('thin'):
                    official = cp.get('officialVolume')
                    basis = cp.get('volumeFrom') or '벌채예정 재적'
            else:
                official = self.L.get('fellingVolume')
                basis = self.L.facts['fellingVolume'].sources[0].label() if official is not None else ''
            cell = self._qref(q, 'K58')
            raw = q.read(cell)[0]
            if (self.fits.get(name) or {}).get('volume'):
                continue            # 공식 수량에 맞춘 수량표는 _fit_official이 원산출과 함께 이미 기록했다
            if official is None or not isinstance(raw, (int, float)) or raw <= 0:
                continue
            delta = raw - official
            pct = abs(delta) / raw * 100
            msg = f'{name}!{cell} 표준지 산출 {raw:,.2f}㎥ · {basis} {official:,.2f}㎥ · 차이 {delta:+,.2f}㎥'
            self.checks.append((f'{name} 재적 대조', f'{raw:,.2f}㎥', msg))
            if abs(delta) > 0.005:
                self.adjusts.append(dict(item=f'{name} 총재적', raw=raw, official=official, cell=f'{name}!{cell}',
                                         note=f'{basis} 대조 · 원본 산식 유지', unit='㎥'))
                self.L.note(msg, '검산')
                if pct > 20:
                    self.blocking.append(msg + ' · 표준지 면적과 측정행을 대조하세요.')

    def _verify(self, book):
        """앞뒤 대조: 조사서 ↔ 허가신청서 ↔ 집계표 ↔ 수량표. 수종별 재적 환산과 kg 합산을 독립적으로 검토한다.

        수량이 0이거나 계산 오류가 남은 서류는 ‘검산 통과’로 적지 않고, 제출 전에 고칠 것으로 알린다.
        """
        L = self.L
        a, s, j = book['허가신청서'], book['미이용예정수량조사서'], book['집계표']
        val = lambda sh, ref: sh.read(ref)[0]
        num = lambda x: float(x) if isinstance(x, (int, float)) else 0.0
        ck = self.checks
        bad = []
        R = self.srow
        tot = R(31)
        if self.pending_quantity:
            reason = ' / '.join(message for _, message in self.pending_quantity.values())
            ck.append(('수집량 합계', '산출 보류', reason))
            self.stats = dict(fellingAreaM2=L.get('fellingAreaM2'), collectVolume=None, collectTotalT=None,
                              collectConiferT=None, collectBroadleafT=None, permitNo=L.get('permitNo'),
                              holder=L.get('holder'), collectPeriod=L.get('collectPeriod'), applicantName=L.get('applicantName'))
            for sh in [a, s, j] + [book[name] for name in self.qsheets]:
                errors = [ref for ref, cell in sh.cells().items() if cell.get('t') == 'e']
                if errors:
                    self.blocking.append(f'{sh.name}!{errors[0]} 등 {len(errors)}칸의 수식을 확인하세요.')
            return
        con_v = bro_v = 0.0
        if not self._work_basis and not self.incomplete_species and not self.ambiguous_scope and not self.blocking:
            for row, sp in enumerate(self.species_names, 12):
                try:
                    biomass.check_summary_row(j, row, self.species_class.get(sp, species.conifer(sp)))
                except ValueError as exc:
                    bad.append(str(exc))
                    self.blocking.append(str(exc))
        for r in range(R(25), R(30) + 1):
            sp = val(s, f'B{r}')
            if sp in (None, 0, '0', ''):
                if r - R(25) < len(self.survey_sources) and not self.incomplete_species:
                    bad.append(f'조사서 {r}행에서 산입 수종이 빠졌습니다.')
                    self.blocking.append(bad[-1])
                continue
            v, rt, ut = num(val(s, f'J{r}')), num(val(s, f'R{r}')), num(val(s, f'U{r}'))
            if r - R(25) >= len(self.survey_sources):
                bad.append(f'조사서 {r}행에 집계표 산입 대상이 아닌 수종이 있습니다.')
                self.blocking.append(bad[-1])
                continue
            src, expected_name = self.survey_sources[r - R(25)]
            if sp != expected_name:
                bad.append(f'조사서 {r}행 수종이 집계표 {src}행과 다릅니다')
                self.blocking.append(bad[-1])
            main = self._included(sp)[0]
            expected_v = num(val(j, f'O{src}')) + (num(val(j, f'M{src}')) if main else 0)
            from_kg = (num(val(j, f'N{src}')) + (num(val(j, f'L{src}')) if main else 0)) / 1000
            conifer = self.species_class.get(sp, species.conifer(sp))
            expected_t = from_kg if self._work_basis else expected_v * biomass.factor(conifer)
            if conifer:
                con_v += v
            else:
                bro_v += v
            weight, wrong = (rt, ut) if conifer else (ut, rt)
            kind = '침엽수' if conifer else '활엽수'
            ck.append((f'{sp} 중량({kind})', f'{weight:,.6f}t',
                       (f'집계표 {src}행 {from_kg * 1000:,.4f}kg ÷ 1,000' if self._work_basis else
                        f'집계표 {src}행 재적 {expected_v:,.6f}㎥ × {biomass.RATES[conifer]} · {from_kg * 1000:,.4f}kg')))
            if max(abs(v - expected_v), abs(weight - expected_t), abs(from_kg - expected_t), abs(wrong)) > 1e-7:
                bad.append(f'{sp} 조사서의 재적 또는 침·활엽수 중량이 집계표 {src}행과 다릅니다')
                self.blocking.append(bad[-1])
        J31, O31, R31, U31 = (num(val(s, f'{c}{tot}')) for c in 'JORU')
        E29, H29, J29, L29 = (num(val(a, x)) for x in ('E29', 'H29', 'J29', 'L29'))
        ck.append(('수집 재적 합계', f'{J31:,.2f}㎥', f'침엽수 {con_v:,.2f} + 활엽수 {bro_v:,.2f} · 허가신청서 E29 {E29:,.2f}'))
        ck.append(('수집 중량 합계', f'{O31:,.2f}t', f'침엽수 {R31:,.2f} + 활엽수 {U31:,.2f} · 허가신청서 H29 {H29:,.2f} (J29 {J29:,.2f}, L29 {L29:,.2f})'))
        for x, y, what in [(J31, E29, '재적'), (O31, H29, '중량 합계'), (R31, J29, '침엽수 중량'), (U31, L29, '활엽수 중량')]:
            if abs(x - y) > 0.005:
                bad.append(f'조사서와 허가신청서 {what}가 다릅니다({x:,.3f} / {y:,.3f})')
        if abs(R31 + U31 - O31) > 0.005:
            bad.append('조사서 중량 합계가 침엽수+활엽수와 다릅니다')
        # 집계표 → 조사서: 수종별 재적 = 집계표 값
        total_row = 18 + self.species_extra
        # 원계 검산과 산입 검산을 나눈다. 일반 현장도 전체주산물 원계는 항상 존재한다.
        def selected(col):
            group = int(col in 'NO')
            return math.fsum(num(val(j, f'{col}{row}')) for row, sp in self.survey_sources
                             if self._included(sp)[group])
        if not self.incomplete_species:
            for col in 'LMNO':
                full = math.fsum(num(val(j, f'{col}{r}')) for r in range(12, total_row))
                actual = val(j, f'{col}{total_row}')
                if not isinstance(actual, (int, float)) or not math.isclose(full, actual, abs_tol=1e-7):
                    bad.append(f'집계표 {col}{total_row} 전체 합계가 수종별 원계와 다릅니다.')
                    self.blocking.append(bad[-1])
        jt = selected('M') + selected('O')
        if len(self.species_names) != sum(bool(val(j, f'C{r}')) for r in range(12, total_row)):
            bad.append('집계표 수종 수와 수량표의 수종 수가 다릅니다')
        self._verify_measurements(book, bad)
        if self._work_basis:
            if collect_basis341.check(self,j,J31,O31,R31,U31):
                bad.append('기존 신청서의 수종별 산입량을 확인하세요.')
        else:
            self._check_prior_summary(J31, O31)
            sources34.compare_pdf(self, j, J31, O31)
        rule_label = '산입 기준 보류' if self.ambiguous_scope else ('첨부 원본 기준' if self._main_rule()=='source' else yield_rules.LABELS[self._main_rule()])
        jt_kg = selected('L') + selected('N')
        ck.append(('집계표 신청 재적', f'{jt:,.4f}㎥', f'{rule_label} · {self.main_rule_why}'))
        ck.append(('집계표 신청 중량', f'{jt_kg:,.3f}kg', f'{jt_kg / 1000:,.6f}t · 조사서 {O31:,.6f}t'))
        if not self.incomplete_species and not self.ambiguous_scope:
            if max(abs(jt - J31), abs(jt_kg/1000 - O31), abs(R31 - (self._work_basis['con'] if self._work_basis else con_v * biomass.factor(True))),
                   abs(U31 - (self._work_basis['broad'] if self._work_basis else bro_v * biomass.factor(False))), abs(H29 - O31),
                   abs(J29 - R31), abs(L29 - U31), abs(E29 - J31)) > 1e-7:
                bad.append('집계표의 대상 수종 합과 조사서 수집량이 일치하지 않습니다.')
                self.blocking.append(bad[-1])
        e31, d29, d24 = num(val(s, f'E{tot}')), num(val(a, 'D29')), num(val(a, 'D24'))
        valid_area = all(isinstance(x,(int,float)) and x>0 for x in (val(s,f'E{tot}'),val(a,'D29'),val(a,'D24')))
        if not valid_area:
            bad.append('허가신청서 또는 조사서의 벌채·수집면적 미확인')
        elif not (abs(e31 - d29) < 0.5 and abs(d29 - d24) < 0.5):
            bad.append(f'수집면적(조사서 {e31:,.0f}, 신청서 {d29:,.0f})과 벌채면적({d24:,.0f})이 다릅니다')
        # 소반이 여럿이면: 소반 수량표 재적 합 = 조사서 일반현황 재적 합, 벌채예정 수량 합 = 수리 재적 합
        if self.multi:
            comps = [cp for cp in self.comps if cp.get('sheet')]
            f0 = 17 + self.off_g
            ftot = R(20)
            for k, cp in enumerate(comps):
                q = book[cp['sheet']]
                sv, sc = num(val(q, self._qref(q, 'K58'))), num(val(q, self._qref(q, 'K59')))
                gv, gc = num(val(s, f'V{12 + k}')), num(val(s, f'T{12 + k}'))
                fk, fh = num(val(s, f'K{f0 + k}')), num(val(s, f'H{f0 + k}'))
                rt, rv = num(val(s, f'T{f0 + k}')), num(val(s, f'V{f0 + k}'))
                ck.append((f'소반 {cp["label"]} ({cp.get("workType") or "-"})', f'{sv:,.2f}㎥ · {sc:,.0f}본',
                           f'전체 면적 {num(val(q, self._qref(q, "G58"))):g}ha · 표준지 {num(val(q, self._qref(q, "G59"))):,.0f}㎡ · 벌채 {fk:,.2f}㎥·{fh:,.0f}본'
                           + (f' · 잔존 {rv:,.2f}㎥·{rt:,.0f}본' if cp.get('thin') else '')))
                if (abs(sv - gv) > 0.005 and not cp.get('partFelling')) or abs(sc - gc) > 0.5:
                    bad.append(f'소반 {cp["label"]}: 수량표({sv:,.2f}㎥·{sc:,.0f}본)와 조사서 일반현황({gv:,.2f}㎥·{gc:,.0f}본)이 다릅니다')
                if cp.get('thin') and (abs(fk + rv - sv) > 0.011 or abs(fh + rt - sc) > 0.5):
                    bad.append(f'소반 {cp["label"]}: 벌채 + 잔존이 소반 전체와 다릅니다')
            K20, H20 = num(val(s, f'K{ftot}')), num(val(s, f'H{ftot}'))
            ck.append(('벌채예정 수량 합계', f'{K20:,.2f}㎥ · {H20:,.0f}본', f'허가신청서 J24 {num(val(a, "J24")):,.0f}본'))
            for key, total, unit in [('fellingVolume', K20, '㎥'), ('fellingCount', H20, '본')]:
                reference = L.get(key)
                if reference is not None and abs(total - reference) > 0.005:
                    bad.append(f'벌채예정 합계 {total:,.2f}{unit}가 소반별 근거량 합 {reference:,.2f}{unit}와 다릅니다')
        # 수량이 비었거나 계산 오류가 남았으면 통과로 보지 않는다
        empty = J31 <= 0 or O31 <= 0
        errs = []
        for sn in ['허가신청서', '미이용예정수량조사서', '집계표'] + list(self.qsheets):
            if not book.has_sheet(sn):
                continue
            sh = book[sn]
            n = 0
            first = None
            for ref, c in sh.cells().items():
                if c.get('t') == 'e':
                    n += 1
                    first = first or ref
            if n:
                errs.append(f'{sn} {n}칸(첫 칸 {first})')
        if errs:
            msg = '계산 오류(#DIV/0! 등)가 남은 칸: ' + ', '.join(errs) + '. 수량표의 면적·표준지면적·측정행을 확인하고 다시 만드세요.'
            bad.append(msg)
            self.blocking.append(msg)
        if empty and not errs and not self.incomplete_species and not self.ambiguous_scope:
            if self._main_rule() == 'pine' and not self.survey_sources and self.species_names:
                msg = '재선충 대상 소나무류가 없습니다. 원표 수종과 사업 범위를 확인하세요.'
            else:
                msg = '수집 재적·중량이 0입니다. 수량표 측정행과 표준지면적을 확인하세요.'
            bad.append(msg)
            if not self.blocking:
                self.blocking.append(msg)
        self.stats = dict(fellingAreaM2=d24 if d24 else None, collectVolume=J31, collectTotalT=O31, collectConiferT=R31,
                          collectBroadleafT=U31, permitNo=L.get('permitNo'), holder=L.get('holder'), collectPeriod=L.get('collectPeriod'),
                          applicantName=L.get('applicantName'))
        if self.incomplete_species or self.ambiguous_scope:
            ck[:] = [row for row in ck if row[0] not in ('수집 재적 합계', '수집 중량 합계', '집계표 신청 재적', '집계표 신청 중량')]
            reason = self.main_rule_why if self.ambiguous_scope else '적용 수종 또는 계수의 근거를 확인하세요.'
            ck.append(('수집량 합계', '산출 보류', reason))
            bad.append('수집량 합계 보류 · ' + reason)
            for key in ('collectVolume', 'collectTotalT', 'collectConiferT', 'collectBroadleafT'):
                self.stats[key] = None
        official332.verify(self, book, bad)
        if valid_area:
            ck.append(('면적', f'{d24:,.0f}㎡', f'수집면적 대조(신청서 D29 {d29:,.0f}, 조사서 E{tot} {e31:,.0f})'))
        else:
            ck.append(('면적', '미확인', '벌채·수집면적을 기재한 공문·수리증 확인 필요'))
        if bad:
            for b in bad:
                L.note('검산: ' + b, '충돌')
            L.missing('verify', '앞뒤 수량 대조', ' / '.join(bad))
        else:
            L.note(f'조사서·허가신청서·집계표 재적 {J31:,.2f}㎥, 중량 {O31:,.2f}t(침엽수 {R31:,.2f}, 활엽수 {U31:,.2f}), 면적 {d24:,.0f}㎡ 일치.', '검산')

    def _person_seals(self, book):
        from . import seals341
        seals341.collect_people(self, book)

    def _attachments(self, book):
        L = self.L
        pics = book.pictures('기타첨부')
        slots = sorted([p for p in pics if p['ext'] and p['ext'][1] > 7000000], key=lambda p: p['row'])
        pages = []
        for d in self.docs:
            if not d.in_scope or d.suffix != '.pdf' or (
                    d.group != 'permit' and d.sha256 not in getattr(self,'project_documents',set())):
                continue
            idx = list(range(len(d.pages)))
            if len(idx) > len(slots) and not getattr(d, 'user_selected', False) and d.sha256 not in getattr(self,'project_documents',set()):
                keep = set(self.permit_pages.get(d.name, []))
                keep |= {i for i in idx if self.parcel and self.parcel.lot in re.sub(r'\s+', '', d.page_text(i))}
                idx = sorted(keep)[:len(slots)]
            pages.extend((d, i) for i in idx)
        used = []
        filled = set()
        for page_no, (d, i) in enumerate(pages):
            img = readers.render_page(d.path, i, 170)
            data, size = readers.image_bytes(img)
            if page_no < len(slots):
                slot = slots[page_no]
                filled.add(slot['index'])
                book.set_picture('기타첨부', slot['index'], data, 'jpeg', size=slot['ext'], fit=size)
            else:
                layout.add_permit_page(book, data, size, page_no)
            used.append(f'{d.name} {i + 1}쪽')
        # the template's own placeholder pictures that were not filled are removed (never carried over)
        for p in sorted((p for p in pics if p['index'] not in filled), key=lambda p: -p['index']):
            book.remove_picture('기타첨부', p['index'])
        if used:
            layout.fit_permit_pages(book, len(used))
            L.put('attachPermit', ', '.join(used), '기타첨부(허가 공문·신고수리증·공사계약서)', Source('이번 첨부', '원본 쪽 렌더링'))
            L.target('attachPermit', '기타첨부')
        else:
            L.missing('attachPermit', '기타첨부', '허가 공문·신고수리증 또는 공사계약서 PDF를 첨부하세요.')
        # registration of the applicant company
        from . import registration343 as regpage
        reg = None
        owner = self.applicant
        for d in self.docs:
            if regpage.matches(d,'register_log',owner):
                reg = (d.path, d.name, '이번 첨부')
                break
        owners = [self.applicant or self.vendor] if (self.applicant or self.vendor) else []
        for candidate in owners:
            if reg:
                break
            owner = candidate
            try:
                hit = library.registration(self.store_root, owner)
                if hit and not regpage.compatible(hit['path'], owner):
                    L.note('자료 폴더의 등록증에서 같은 업체와 업종을 확인하지 못해 회사 원장을 다시 확인합니다.', '확인')
                    hit = None
            except Exception as e:
                hit = None
                L.note(f'자료 폴더 색인을 읽지 못했습니다: {e}', '색인')
            if hit:
                reg = (hit['path'], hit['name'], '밍굴컴 자료 폴더' if hit.get('origin') == 'folder' else '서식근거')
            if not reg:
                doc = companies.document(owner, 'register_log')
                if doc and regpage.compatible(doc['path'], owner):
                    reg = (doc['path'], doc['title'], '서식근거')
        rpics = book.pictures('원목생산업')
        if reg:
            if str(reg[0]).lower().endswith('.pdf'):
                img = readers.render_page(reg[0], 0, 170)
            else:
                from PIL import Image, ImageOps
                img = ImageOps.exif_transpose(Image.open(reg[0])).convert('RGB')
            data, size = readers.image_bytes(img)
            if rpics and rpics[0]['ext']:
                book.set_picture('원목생산업', rpics[0]['index'], data, 'jpeg', size=rpics[0]['ext'], fit=size)
            else:
                book.add_picture('원목생산업', data, 'jpeg',0,2,5000000,7000000,name='원목생산업 등록증')
                for pic in reversed(rpics):
                    book.remove_picture('원목생산업',pic['index'])
            self.register_owner = owner
            L.put('attachRegister', reg[1], '원목생산업 등록증', Source(reg[1], f'1쪽 · {reg[2]}'), status='확인' if reg[2] in ('이번 첨부', '밍굴컴 자료 폴더') else '서식근거')
            L.target('attachRegister', '원목생산업')
            self.register_basis = reg
            if not self.linked:
                book.set_state('원목생산업', 'visible')      # 최근 제출본처럼 등록증 시트를 보이게 둔다
                self.show_register = True
        else:
            self.register_basis = None
            for p in sorted(rpics, key=lambda p: -p['index']):
                book.remove_picture('원목생산업', p['index'])
            L.missing('attachRegister', '원목생산업 등록증', f'{(companies.get(self.applicant) or {}).get("label", self.applicant)}의 원목생산업(목재생산업) 등록증을 자료 폴더에서 찾지 못했습니다. 업체 폴더에 넣거나 첨부하세요.')

    def _license(self, book):
        """Qualification card image from the linked workbook, only for its own author."""
        try:
            imgs = readers.workbook_images(self.linked['path']) if self.linked else []
        except Exception:
            imgs = []
        if not [x for x in imgs if x[0] == '자격증']:
            au = AUTHORS['authors'].get(self.author_key or '')
            pics = book.pictures('자격증')
            path = Path(__file__).resolve().parent.parent / 'data' / 'authors' / au['image'] if au else None
            if au and pics and path.is_file():
                import hashlib
                from PIL import Image
                data = path.read_bytes()
                if hashlib.sha256(data).hexdigest() == au['sha256']:
                    book.set_picture('자격증', pics[0]['index'], data, 'jpeg', size=pics[0]['ext'], fit=Image.open(path).size)
                    src = Source('작성자 원장(app/data/authors.json)', au['source'])
                    self.L.put('licenseImage', f'{self.author_key} 자격증 사본', '자격증 사본', src, status='회사원장')
                    self.L.target('licenseImage', '자격증')
                    for ref, v in au['card'].items():
                        book['자격증'].set(ref, v)
                    self.L.put('licenseName', au['card']['F7'], '자격증 성명', src, status='회사원장')
                    self.L.target('licenseName', '자격증!F5:F9')
                    return
            for p in sorted(pics, key=lambda p: -p['index']):
                book.remove_picture('자격증', p['index'])
            self.L.missing('licenseImage', '자격증 사본', '조사서 작성자의 산림경영기술자 자격증 사본(이미지 또는 PDF)을 첨부하세요.')
            return
        card = [x for x in imgs if x[0] == '자격증']
        pics = book.pictures('자격증')
        if card and pics:
            sheet, at, media, data, ext = card[0]
            from PIL import Image
            import io as _io
            ext_name = 'png' if media.lower().endswith('png') else 'jpeg'
            book.set_picture('자격증', pics[0]['index'], data, ext_name, size=pics[0]['ext'], fit=Image.open(_io.BytesIO(data)).size)
            self.L.put('licenseImage', f'{self.L.get("author", "")} 자격증 사본', '자격증 사본',
                       Source(self.linked['name'], f'자격증!{at} ({media})', sha256=self.linked['sha256']),
                       status='연결작성본' if not self.linked.get('uploaded') else '확인')
            self.linked['cells'].append(dict(sheet='자격증', cell=at, value='자격증 이미지', target='자격증'))
            # the card's text cells come from the same workbook page as the image
            try:
                src_book = Book(str(self.linked['path']))
                lic = src_book['자격증']
                for ref, key, lab in [('F5', 'licenseNo', '자격번호'), ('F6', 'licenseKind', '종류·등급'), ('F7', 'licenseName', '성명'),
                                      ('F8', 'licenseBirth', '생년월일'), ('F9', 'licenseAddress', '주소')]:
                    v = lic.read(ref)[0]
                    if v not in (None, ''):
                        book['자격증'].set(ref, v)
                        self.L.put(key, v, f'자격증 {lab}', Source(self.linked['name'], f'자격증!{ref}', sha256=self.linked['sha256']),
                                   status='연결작성본' if not self.linked.get('uploaded') else '확인')
                        self.L.target(key, f'자격증!{ref}')
            except Exception as e:
                self.L.note(f'자격증 칸을 작성본에서 읽지 못했습니다: {e}', '자격증')
