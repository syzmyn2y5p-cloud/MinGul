"""Collection permit application: decide every value from the evidence, then write the original form."""
import math
import re
from pathlib import Path

from . import collect_extract as ce
from . import companies, library, linked, parcel, readers, species
import datetime as _dt
import json as _json
from .ledger import Ledger, Source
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
        for m in re.finditer(r'\[\s*√\s*\]\s*([^\[\]]+)', t or ''):
            out.append(re.sub(r'\s+', '', m.group(1)).replace('ㆍ', '·'))
    return out


def mark(template_text, label):
    """Put √ in the box before label, leaving the other boxes as in the original."""
    pat = re.compile(r'\[\s*\]\s*(' + r'\s*'.join(re.escape(ch) for ch in label.replace(' ', '')) + ')')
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
    if re.search(r'재선충|병해충|방제', t):
        return '산림병해충 방제'
    if re.search(r'산불', t):
        return '산불 피해목'
    if re.search(r'풍해|수해|설해|태풍', t):
        return '풍해·수해·설해 피해목'
    if re.search(r'도시숲|생활숲|가로수', t):
        return '도시숲·생활숲·가로수'
    if re.search(r'피해목', t):
        return '산림병해충 방제'
    if re.search(r'기타', t):
        return '기타'
    return None


def page_purpose(text, permit=False):
    """체크된 항목이나 단일 근거 문구만 읽고 조사서에 인쇄된 선택지 목록은 건너뛴다."""
    t = re.sub(r'\s+', '', text or '')
    choices = r'수종전환|수종갱신|수확(?:벌채)?|산지전용|산지일시사용|숲가꾸기|재선충병?방제|산불피해(?:목)?|피해목|기타벌채'
    marked = re.findall(r'(?:\[[√✓✔∨vV]\]|☑|☒|■)(' + choices + ')', t)
    if marked:
        return marked[0] if len(set(marked)) == 1 else None
    # 공문의 붙임 목록에 딸린 산지일시사용 신고내역은 벌채목적이 아니다.
    t = re.sub(r'산지(?:일시사용|전용)신고내역', '', t)
    terms = re.findall(choices, t)
    if len({purpose_from(term) for term in terms}) != 1:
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


def korean_date(iso):
    d = _dt.date.fromisoformat(iso)
    return f'{d.year} 년   {d.month} 월   {d.day} 일'


class CollectCase:
    def __init__(self, docs, options, store_root, target_parcel, vendor, applicant_key, ledger=None):
        self.docs = docs
        self.options = options
        self.store_root = store_root
        self.parcel = target_parcel
        self.vendor = vendor
        self.applicant = applicant_key
        self.L = ledger or Ledger()
        self.linked = None        # dict(name, sha256, values, reason, cells)
        self.measure = []
        self.pine_wilt = False
        self.species_class = {}
        self.species_names = []
        self.incomplete_species = set()
        self.round_group_kg = False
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
        self.measure_linked = False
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
            if rc is not None and rc > 0 or (sv and cp['volume'] and cp['volume'] < sv * 0.98):
                cp['thin'] = True               # 솎아베기: 소반 전체에서 일부만 벤다
                cp['remainCount'] = rc if rc else None
                cp['manualRemain'] = rc if rc else None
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
            if cp.get('manualRemain') and cp.get('standCountOfficial'):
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
                               need=((f.need or '') if f is not None else ''), options=PURPOSES if k == 'purpose' else None,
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
        manual = self._manual_comps()
        permits = [d for d in self.docs if d.group == 'permit' and d.in_scope]
        designs = [d for d in self.docs if d.group == 'design' and d.in_scope]
        books = [d for d in self.docs if d.group == 'baseline' and d.in_scope and d.suffix in ('.xlsx', '.xlsm', '.xls')]
        self.permit_pages = {}
        # 수리증 뒤에 조사서가 합철된 PDF도 두 서식으로 읽는다. 연결 근거는 첨부 한 건으로 유지한다.
        combined = [d for d in permits if d.suffix == '.pdf' and
                    re.search(r'기초자료|재적조서|재적표|수량조사|산림조사|매목조사|수종별|표준지',
                              re.sub(r'[\s_.-]+', '', d.name + ' ' + (d.text or '')))]
        pdf_rows = []
        seen = set()
        for d in designs + combined:
            if d.sha256 in seen:
                continue
            seen.add(d.sha256)
            if d.suffix in ('.xlsx', '.xlsm', '.xls'):
                self.comps.extend(ce.read_design_workbook(d, L, self.parcel))      # 엑셀 기초자료: 산림조사야장·재적조서·신고조서
            else:
                rows, _ = ce.read_design(d, L)
                for row in rows:
                    row['sourceFile'] = d.name
                pdf_rows.extend(rows)
                if not rows:
                    self.comps.extend(ce.read_design_plots(d, L))         # 스캔본의 수종별 표준지재적조서
        if manual:
            self.comps, pdf_rows, self.manual = manual, [], True
        else:
            self._reconcile_designs(pdf_rows)
        self._design_comps(pdf_rows)
        for d in permits:
            d.run_ocr()
            self.permit_pages[d.name] = ce.read_permit(d, L, None)
        self._settle_holder(permits)
        self._holder_from_report()
        self._official()
        self._official_comps()
        self._manual_final()
        self._apply_extension()
        # 생산확인표·이동 제한 같은 일반 준수사항은 재선충 방제사업의 증거로 보지 않는다.
        for d in permits + designs:
            for i, page in enumerate(d.all_page_texts()):
                body = re.sub(r'\s+', '', page)
                pine = re.search(r'재선충(?:병)?(?:피해목|감염목|방제사업|방제벌채)|재선충(?:병)?.{0,18}소나무류(?:는|를)?전량파쇄', body)
                if pine:
                    self.pine_wilt = True
                    L.put('pineWilt', '대상', '소나무재선충 방제 근거',
                          Source(d.name, f'{i + 1}쪽 {pine.group()}', sha256=d.sha256), status='확인')
                    break
        # existing workbook: uploaded now, otherwise a verified stored one
        wb = None
        linked_doc = None
        for d in books:
            vals = ce.read_collect_workbook(d)
            site = vals.get('site', (None,))[0]
            p = parcel.parse(str(site or ''))
            if not parcel.same(p, self.parcel):
                L.note(f'{d.name}: 작성본의 임산물 소재지({site})가 이번 필지와 달라 값을 쓰지 않았습니다.', '범위')
                continue
            if wb:
                L.note(f'{d.name}: 같은 필지의 작성본이 둘 이상이라 두 번째 파일은 쓰지 않았습니다.', '범위')
                continue
            linked_doc = d
            wb = dict(name=d.name, sha256=d.sha256, values=vals, reason='이번에 첨부한 기존 작성자료', path=str(d.path), uploaded=True, cells=[])
        if self.manual:
            if wb:
                L.note(f'{wb["name"]}: 수량표를 직접 넣었으므로 기존 작성본 값은 쓰지 않았습니다.', '연결')
            wb = None
        elif not wb and not books:
            evidence = permits + designs
            rec, reason = linked.find(self.store_root, evidence if (permits and designs) or combined or len(designs) >= 2 else [],
                                      self.parcel.key if self.parcel else None, self.vendor,
                                      allow_seed=self.options.get('allowSeed', True), batch=self.options.get('batch', ''))
            if rec and all(d.in_scope for d in self.docs if d.group in ('permit', 'design')):
                from .evidence import Doc
                doc = Doc(rec['workbookPath'], rec['workbookName'])
                linked_doc = doc
                wb = dict(name=rec['workbookName'], sha256=rec['workbookSha256'], values=ce.read_collect_workbook(doc), reason=reason,
                          path=rec['workbookPath'], uploaded=False, cells=[], origin=rec.get('origin', ''))
                L.note(f'연결 작성본: {rec["workbookName"]} ({reason}) 첨부원본에는 넣지 않고 검토표에만 표시합니다.', '연결')
            else:
                L.note('연결 작성본 없음: ' + reason, '연결')
        self.linked = wb
        if wb and linked_doc:
            self._linked_holder()
            self._linked_quantities(linked_doc, pdf_rows)
        self._measurement(pdf_rows)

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

    def _linked_quantities(self, doc, pdf_rows):
        """같은 현장 작성본의 소반별 수량표를 찾되 이번 기초자료의 측정행을 우선한다."""
        from types import SimpleNamespace

        values = self.linked['values']
        # 소반·수종이 늘어 조사서 뒷부분이 밀린 작성본에서 다른 칸을 작성자 정보로 읽지 않는다.
        survey = '미이용예정수량조사서'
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
            return
        if values.get('measurement'):
            self._legacy_measurements(doc, values['measurement'])
            return
        found = {}
        for name, sheet in doc.sheets.items():
            match = re.fullmatch(r'(?:수량표\()?(\d+(?:-\d+){1,4})\)?', re.sub(r'\s', '', name).rstrip('.'))
            if not match or sheet.get('state', 'visible') != 'visible':
                continue
            head = ''.join(str(sheet['cells'].get(f'{c}2', ('',))[0]) for c in 'EFGH')
            if '수종흉고수고본수' not in re.sub(r'\s', '', head):
                continue
            part = ce.read_collect_workbook(SimpleNamespace(sheets={'수량표': sheet}))
            if part.get('measurement'):
                found[name] = (match.group(1), part)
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
            if matched and isinstance(general_volume, (float, int)) and general_volume > 0:
                cp['standVolume'] = general_volume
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
            self.species_class[row['species']] = data['F'] == '침'
        n = sum('legacy' in r for r in rows)
        if n:
            self.round_group_kg = all(
                re.fullmatch(r'=ROUND\(.+,1\)', (cells.get(ref, (None, None))[1] or '').replace(' ', ''), re.I)
                for ref in ('AG2', 'AH2'))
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
            text = f'수허가자 성명: 신고수리증 ‘{hk}’과 신고조서 ‘{rh}’이 다릅니다. 원본을 대조해 이름을 선택하세요.'
            L.note(text, '충돌')
            self.name_doubt = dict(chosen=hk, others=[rh], text=text)

    def _settle_holder(self, permits):
        """신고인(=수허가자) 성명 정하기.

        스캔 판독은 같은 이름도 쪽마다 한 글자씩 다르게 읽힐 수 있다. 조용히 하나를 고르지 않는다.
        ① 직접 입력된 글자(엑셀 기초자료·글자층)에 있는 이름 ② 자료 폴더의 이전 작성본에 있는 이름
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
        lib = []
        if not typed:
            for k in reads:
                try:
                    if library.person(self.store_root, k):
                        lib.append(k)
                except Exception:
                    pass
        acc = [k for k in reads if any(in_accept(s_) for s_ in reads[k])]
        order = sorted(reads, key=lambda k: -len(reads[k]))
        if len(typed) == 1:
            chosen, why, sure = typed[0], '기초자료에 직접 입력된 글자와 같은', True
        elif len(lib) == 1:
            chosen, why, sure = lib[0], '자료 폴더의 이전 작성본에 있는', True
        elif len(acc) == 1:
            chosen, why, sure = acc[0], '신고수리증 신고인 칸의', False
        else:
            chosen, why, sure = order[0], '더 여러 번 나온', False
        others = [k for k in reads if k != chosen]
        where = lambda k: ('신고수리증' if any(in_accept(s_) for s_ in reads[k]) else '공문 수신') + (f' {len(reads[k])}곳' if len(reads[k]) > 1 else '')
        f.value, f.sources, f.status = chosen, list(reads[chosen]), '확인'
        f.alternatives = [(k, s_) for k in others for s_ in reads[k]]
        ocr_like = [k for k in others if near(k, chosen)]
        far = [k for k in others if not near(k, chosen)]
        if ocr_like:
            L.note(f'수허가자 성명: 판독이 ‘{chosen}’({where(chosen)})과 ' + ', '.join(f'‘{k}’({where(k)})' for k in ocr_like)
                   + f'로 갈려 {why} ‘{chosen}’로 적었습니다. 원본과 한 번 대조하세요.', '판독')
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

    def _reconcile_designs(self, pdf_rows):
        """첨부한 원표와 같은 표의 PDF 사본을 중복 합산하지 않는다."""
        addr = self.parcel.display() if self.parcel else ''

        def signature(rows):
            return sorted((species.canonical(r['speciesRaw'], addr)[0] or r['speciesRaw'] or '',
                           r['dbh'], r['height'], r['count'], r.get('unitVol') or 0) for r in rows)

        labels = {}
        for cp in self.comps:
            key = cp['label']
            if key not in labels:
                labels[key] = cp
                continue
            prev = labels[key]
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
            crows = []
            said = set()
            for r in cp['rows']:
                nm, note = species.canonical(r['speciesRaw'], addr)
                if note and note not in said:
                    said.add(note)
                    L.note(f'수종 적용: {note} (기초자료 소반 {cp["label"]})', '수종')
                crows.append(dict(species=nm or r['speciesRaw'], dbh=r['dbh'], height=r['height'], count=r['count'], unitVol=r['unitVol'], src=f'기초자료 {r["src"]}'))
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
        ests = [cp.get('fellCount') or cp.get('countEstimate') for cp in self.comps]
        if all(ests):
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
            for k, key, lab in [('age', 'ageText', '임령'), ('dbh', 'avgDbh', '평균가슴높이지름(㎝)'), ('height', 'avgHeight', '평균수고(m)')]:
                if cp.get(k):
                    L.put(key, cp[k], lab, Source(src0.file, f'시트 [{cp.get("surveySheet", "")}]', sha256=src0.sha256))
            for r in cp['rows']:
                pdf_rows.append(dict(speciesRaw=r['speciesRaw'], dbh=r['dbh'], height=r['height'], count=r['count'], unitVol=r['unitVol'], vol=r['vol'], page=r['src']))

    def _official_comps(self):
        """소반별 수리(허가) 재적·본수: 신고수리증에 적힌 숫자 가운데 기초자료 값과 맞는 것을 그 소반의 수리 값으로 쓴다.

        솎아베기 소반은 소반 전체(벌채 전) 수량과 벌채 수량이 다르다: 벌채 재적은 수리증 값, 잔존본수도 수리증 값,
        벌채 본수 = 소반 전체 본수 − 잔존본수.
        """
        L = self.L
        if not self.comps:
            return
        nums = L.get('acceptNumbers') or {}
        decs, ints = list(nums.get('decimals') or []), list(nums.get('ints') or [])
        src = L.facts['acceptNumbers'].sources[0] if 'acceptNumbers' in L.facts and L.facts['acceptNumbers'].sources else None
        fl = lambda x: float(math.floor(float(x) + 0.5))
        for cp in self.comps:
            vol = cp.get('volume')
            est = cp.get('fellCount') or (None if cp.get('thin') else cp.get('countEstimate'))
            cp['fellEstimate'] = est
            cp['officialVolume'], cp['officialCount'] = vol, (fl(est) if est else None)
            cp['volumeFrom'] = cp['countFrom'] = '기초자료'
            if vol:
                hit = [d for d in decs if abs(d - vol) <= 0.0601]
                if hit:
                    cp['officialVolume'] = min(hit, key=lambda d: abs(d - vol))
                    cp['volumeFrom'] = '신고수리증'
                    decs.remove(cp['officialVolume'])
            if cp.get('thin'):
                stand = cp.get('standCount') or cp.get('countEstimate')
                cp['standCountOfficial'] = fl(stand) if stand else None
                rem = cp.get('remainCount')
                cp['officialRemain'], cp['remainFrom'] = (fl(rem) if rem else None), '기초자료'
                if rem:
                    hit = [n for n in ints if abs(n - rem) <= max(1.0, rem * 0.005)]
                    if hit:
                        cp['officialRemain'] = float(min(hit, key=lambda n: abs(n - rem)))
                        cp['remainFrom'] = '신고수리증'
                        ints.remove(cp['officialRemain'])
                if cp['standCountOfficial'] and cp['officialRemain'] is not None:
                    cp['officialCount'] = float(cp['standCountOfficial'] - cp['officialRemain'])
                    cp['countFrom'] = f"소반 전체 − 잔존본수({cp['remainFrom']})"
            elif est:
                hit = [n for n in ints if abs(n - est) <= max(1.0, est * 0.005)]
                if hit:
                    cp['officialCount'] = min(hit, key=lambda n: abs(n - est))
                    cp['countFrom'] = '신고수리증'
                    ints.remove(cp['officialCount'])
        # 한 소반만 수리증에서 못 읽었으면: 수리증 계 − 나머지 소반
        av, ac = L.get('acceptVolume'), L.get('acceptCount')
        left = [cp for cp in self.comps if cp.get('volume') and cp.get('volumeFrom') != '신고수리증']
        if av and len(left) == 1 and len(self.comps) > 1:
            rest = round(av - sum(cp['officialVolume'] for cp in self.comps if cp is not left[0] and cp.get('officialVolume')), 2)
            if abs(rest - left[0]['volume']) <= 0.0601:
                left[0]['officialVolume'], left[0]['volumeFrom'] = rest, '신고수리증'
        left = [cp for cp in self.comps if cp.get('fellEstimate') and not cp.get('thin') and cp.get('countFrom') != '신고수리증']
        if ac and len(left) == 1 and len(self.comps) > 1:
            rest = ac - sum(cp['officialCount'] for cp in self.comps if cp is not left[0] and cp.get('officialCount'))
            if abs(rest - left[0]['fellEstimate']) <= max(1.0, left[0]['fellEstimate'] * 0.005):
                left[0]['officialCount'], left[0]['countFrom'] = float(rest), '신고수리증'
        for cp in self.comps:
            vol, est = cp.get('volume'), cp.get('fellEstimate')
            if not cp.get('thin'):
                cp['standCountOfficial'] = cp.get('officialCount')
            base = L.facts[f'comp.{cp["label"]}'].sources[0]
            if cp.get('officialVolume') is not None:
                L.put(f'comp.{cp["label"]}.volume', cp['officialVolume'], f'소반 {cp["label"]} 벌채 재적(㎥)',
                      src if cp['volumeFrom'] == '신고수리증' and src else base,
                      note=f'{cp["volumeFrom"]} 값' + (f' (기초자료 {vol:g}㎥)' if cp['volumeFrom'] == '신고수리증' and abs(cp['officialVolume'] - vol) > 1e-9 else '')
                      + (f' · 소반 전체 재적 {cp["standVolume"]:g}㎥' if cp.get('thin') and cp.get('standVolume') else ''))
            if cp.get('officialCount') is not None:
                how = ''
                if cp.get('thin') and cp.get('standCountOfficial') and cp.get('officialRemain') is not None:
                    how = f' (소반 전체 {cp["standCountOfficial"]:,.0f}본 − 잔존 {cp["officialRemain"]:,.0f}본)'
                elif est and cp.get('areaHa') and cp.get('plotM2') and not cp.get('fellCount'):
                    how = f' (표본 {cp["sampleCount"]:g}본×{cp["areaHa"] * 10000:,.0f}㎡÷{cp["plotM2"]:,.0f}㎡ = {est:,.1f}본)'
                L.put(f'comp.{cp["label"]}.count', cp['officialCount'], f'소반 {cp["label"]} 벌채 본수',
                      src if '신고수리증' in cp['countFrom'] and src else base,
                      status='확인' if '신고수리증' in cp['countFrom'] else '계산', note=f'{cp["countFrom"]} 값' + how)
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
                    msg = f'신고수리증 {label} 계 {confirmed:g}{unit}와 소반별 합 {total:g}{unit}이 다릅니다.'
                    L.note(msg, '충돌')
                    self.blocking.append(msg)
                L.put(key, total, label, Source('소반별 재적조서·신고수리증', ' + '.join(cp['label'] for cp in self.comps)),
                      status='계산', note='소반별 합계', override=True)

    def _apply_extension(self):
        """기간연기(연장) 수리 공문이 있으면 허가기간은 변경된 기간, 허가번호·일자는 최근 공문 기준으로 적는다."""
        L = self.L
        ext = L.get('extPeriod')
        if not ext:
            return
        before = L.get('permitPeriod') or L.get('extPeriodBefore')
        L.put('permitPeriod', ext, '허가기간', L.facts['extPeriod'].sources[0], note=f'기간연기 수리 공문의 변경 기간 (당초 {before or "미확인"})', override=True)
        L.note(f'허가기간: 기간연기 수리 공문에 따라 {before or "당초 기간"} → {ext}로 적었습니다.', '확인')
        no, dt = L.get('extPermitNo'), L.get('extPermitDate')
        if no:
            old_no, old_dt = L.get('permitNo'), L.get('permitDate')
            L.put('permitNo', no, '벌채 허가(신고)번호', L.facts['extPermitNo'].sources[0],
                  note='최근 공문(기간연기 수리) 번호' + (f'. 당초 신고수리일 {ymd_dot(old_dt)}' if old_dt else ''), override=True)
            if 'permitNo' in L.facts:
                L.facts['permitNo'].need = ''
            if dt:
                L.put('permitDate', dt, '허가(신고) 일자', L.facts['extPermitDate'].sources[0], note='최근 공문(기간연기 수리) 시행일', override=True)
            clean = bool(old_no) and re.fullmatch(r'[가-힣]{2,10}과-\d{1,6}', str(old_no)) is not None and str(old_no).split('-')[0] == str(no).split('-')[0]
            L.note(f'허가번호·일자: 기간연기 수리 공문 {no}' + (f'({ymd_dot(dt)})' if dt else '') + ' 기준으로 적었습니다. 당초 신고수리는 '
                   + (str(old_no) if clean else '번호 판독이 흐려 원본 확인 필요') + (f'({ymd_dot(old_dt)})' if old_dt else '') + '입니다.', '확인')

    def _official(self):
        """신고수리증·허가증의 수리 면적·본수·재적이 기초자료(신청) 값과 다르면 수리 값을 쓴다."""
        L = self.L
        area_keys = ['fellingAreaHa'] if (L.get('acceptMultiCompartment') or self.multi) else ['fellingAreaHa', 'surveyAreaHa', 'surveyAreaHaGeneral']
        pairs = [('acceptAreaHa', area_keys, 'ha'),
                 ('acceptCount', ['fellingCount'], '본'), ('acceptVolume', ['fellingVolume'], '㎥')]
        # 판독 순서가 바뀌어 경영계획구 면적이 먼저 읽힌 경우: 수리증에 적힌 ha 값 중 기초자료의 벌채면적과 같은 값이 있으면 그 값이 수리 면적이다
        cands = L.get('acceptAreaCandidates') or []
        design = L.get('fellingAreaHa')
        if design is not None and L.get('acceptAreaHa') is not None and abs(float(L.get('acceptAreaHa')) - float(design)) > 1e-6 \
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
            name, note = species.canonical(r['speciesRaw'], addr)
            where = f'{r["page"]}쪽' if isinstance(r['page'], int) else str(r['page'])
            if note and not self.comps:
                self.L.note(f'수종 적용: {note} (기초자료 {where})', '수종')
            rows.append(dict(species=name or r['speciesRaw'], dbh=r['dbh'], height=r['height'], count=r['count'],
                             unitVol=r['unitVol'], src=f'{r.get("sourceFile", "기초자료")} {where}'))
        lk = self.linked['values'].get('measurement', (None,))[0] if self.linked else None
        if lk:
            lrows = [dict(species=x['species'] if x.get('legacy') else species.canonical(x['species'], addr)[0] or x['species'],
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
        src = Source(self.linked['name'], f'{sheet}!{cell}', sha256=self.linked['sha256'])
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
        """신청서와 현장명은 시·군부터 지번까지 같은 표기를 쓴다."""
        return self.parcel.display() if self.parcel else None

    def decide(self):
        L = self.L
        get = L.get
        self._overrides(OVERRIDE_EARLY)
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
        f = L.facts.get('permitNo')
        if f is not None and f.value is None and f.need:
            raw = re.search(r'‘([^’]+)’', f.need)
            try:
                hit = library.permit_number(self.store_root, raw.group(1), get('holder'), get('permitDate')) if raw else None
            except Exception:
                hit = None
            if hit:
                L.put('permitNo', hit[0], '벌채 허가(신고)번호', Source(hit[1], '허가신청서!D13 (밍굴컴 자료 폴더)'), status='기존작성본',
                      note=f'공문 판독 ‘{raw.group(1)}’과 한 글자만 다르고, 같은 공문(수허가자·허가일 일치)으로 쓴 이전 작성본 번호')
                f.need = ''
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
            if len(labs) == 1:
                linked_purpose = next((p for p in PURPOSES if p.replace(' ', '') == labs[0]), None)
        purpose, psrc, how = None, None, ''
        mark_ = get('surveyPurposeMark')
        self.purpose_mark = mark_
        if mark_:
            purpose = purpose_from(mark_)
            if purpose:
                psrc, how = L.facts['surveyPurposeMark'].sources[0], f'기초자료 벌채목적 표시 ‘{mark_}’'
        if not purpose:
            for d in sorted(self.docs, key=lambda doc: doc.group != 'permit'):
                if d.group not in ('permit', 'design') or not d.in_scope:
                    continue
                for i, t in enumerate(d.all_page_texts()):
                    term = page_purpose(t, d.group == 'permit')
                    if term:
                        purpose = purpose_from(term)
                        psrc, how = Source(d.name, f'{i + 1}쪽 ‘{term}’', sha256=d.sha256), f'원본 문구 ‘{term}’'
                        break
                if purpose:
                    break
        if not purpose and get('designPurpose'):
            purpose = purpose_from(get('designPurpose')) or ('산림병해충 방제' if get('designPurpose') == '피해목' else None)
            if purpose:
                psrc, how = L.facts['designPurpose'].sources[0], f'기초자료 산림조사야장의 {L.facts["designPurpose"].note}'
        if purpose:
            L.put('purpose', purpose, '벌채목적', psrc, status='확인', note=f'{how} → 신청서 ‘{purpose}’ 체크')
            if linked_purpose and linked_purpose != purpose:
                L.note(f'벌채목적: 작성본은 ‘{linked_purpose}’였지만 {how}에 따라 ‘{purpose}’로 체크했습니다.', '확인')
        elif linked_purpose:
            self.use_linked('purpose1', 'purpose', '벌채목적', '허가신청서!D19:D22', transform=lambda v: linked_purpose, compare=False)
        elif get('workType') == '모두베기':
            # 산림경영계획 신고의 모두베기(목재 수확)로, 다른 목적 문구가 없을 때만 ‘수확’으로 판단한다
            L.put('purpose', '수확', '벌채목적', L.facts['workType'].sources[0], status='판단',
                  note='원본에 벌채목적 문구가 없어 작업종 ‘모두베기’(산림경영계획 신고)로 ‘수확’ 체크. 제출 전 한 번 확인하세요.')
        else:
            L.missing('purpose', '벌채목적', '벌채목적이 적힌 허가 공문 또는 기초자료(벌채예정수량조사서)를 확인하세요.')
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
        for key, fk, lab, tgt in [('collectAreaM2Survey', 'collectAreaM2', '수집면적(㎡)', '미이용예정수량조사서!E25'),
                                  ('collectPeriod', 'collectPeriod', '수집기간', '허가신청서!D30'),
                                  ('collectReason', 'collectReason', '별도 수집 또는 변경사유', '허가신청서!D31'),
                                  ('writtenDate', 'writtenDate', '신청서 작성일', '허가신청서!A37'),
                                  ('surveyDate', 'surveyDate', '조사서 작성일', '미이용예정수량조사서!A32'),
                                  ('authorTitle', 'authorTitle', '조사서 작성자 자격', '미이용예정수량조사서!J33'),
                                  ('author', 'author', '조사서 작성자', '미이용예정수량조사서!R33'),
                                  ('authorLicense', 'authorLicense', '조사서 작성자 자격번호', '미이용예정수량조사서!J34')]:
            if self.linked:
                self.use_linked(key, fk, lab, tgt, compare=False)
        # 밍굴 기준(2026-12-07): 수집면적=벌채면적, 수집기간=벌채 종료일+3개월, 작성일·위임일=접수일, 작성자=김은기
        if get('fellingAreaM2'):
            f = L.facts.get('collectAreaM2')
            if not f or f.value is None or f.status == '미확인':
                L.put('collectAreaM2', get('fellingAreaM2'), '수집면적(㎡)', L.facts['fellingAreaM2'].sources[0], status='계산',
                      note='수집면적 = 벌채면적 (밍굴 작성 기준)', override=True)
            elif abs(float(f.value) - float(get('fellingAreaM2'))) > 0.5:
                L.note(f'수집면적: 작성본 {f.value:,.0f}㎡, 벌채면적 {get("fellingAreaM2"):,.0f}㎡ → 벌채면적으로 적었습니다.', '확인')
                L.put('collectAreaM2', get('fellingAreaM2'), '수집면적(㎡)', L.facts['fellingAreaM2'].sources[0], status='계산',
                      note='수집면적 = 벌채면적 (밍굴 작성 기준)', override=True)
        if not get('collectAreaM2'):
            L.missing('collectAreaM2', '수집면적(㎡)', '벌채면적을 원본에서 찾지 못했습니다. 공문·기초자료의 벌채면적을 확인하세요.')
        end = self._permit_end()
        term = self.options.get('collectTerm') or (f"{int(self.options['collectMonths'])}m" if self.options.get('collectMonths') else '60d')
        if end:
            until, term_label = add_term(end, term)
            L.put('collectPeriod', f'수집승인일로부터 {ymd_dot(until)}', '수집기간', L.facts['permitPeriod'].sources[0], status='계산',
                  note=f'벌채 종료일 {ymd_dot(end)} + {term_label} (설정에서 바꿀 수 있음)', override=True)
        if not get('collectPeriod'):
            L.missing('collectPeriod', '수집기간', '벌채(허가)기간 종료일을 원본에서 찾지 못했습니다. 공문·신고수리증의 기간을 확인하세요.')
        if not get('collectReason'):
            reason = self.options.get('collectReason') or 'ㅡ'
            L.put('collectReason', reason, '별도 수집 또는 변경사유', Source('최근 제출본 관행(해당 없음 표시)' if reason == 'ㅡ' else '설정값', '허가신청서!D31'), status='서식근거')
        receipt = self.options.get('receiptDate') or _dt.date.today().isoformat()
        self.receipt = receipt
        rsrc = Source('접수일 입력' if self.options.get('receiptDate') else '접수일(오늘 날짜)', ymd_dot(receipt))
        L.put('writtenDate', korean_date(receipt), '신청서 작성일', rsrc, status='확인', note='접수일 기준', override=True)
        L.put('surveyDate', korean_date(receipt), '조사서 작성일', rsrc, status='확인', note='접수일 기준', override=True)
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
        self._overrides()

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
            if ra and re.sub(r'\s', '', parcel.short_province(ra)) == re.sub(r'\s', '', addr):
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
        if same_holder:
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
        if not get('delegatorId') and holder:
            try:
                hit = library.person(self.store_root, holder, b6[0] if b6 else None)
            except Exception as e:
                hit = None
                L.note(f'자료 폴더 색인을 읽지 못했습니다: {e}', '색인')
            if hit and hit.get('id'):
                L.put('delegatorId', hit['id'], '위임인 생년월일(주민번호)', Source(hit['file'], '위임장 !J13 (밍굴컴 자료 폴더)'), status='기존작성본',
                      note='같은 위임인의 이전 작성본' + (' · 신고수리증 앞자리 일치' if b6 else ''))
                if not get('delegatorAddress') and hit.get('address'):
                    L.put('delegatorAddress', hit['address'], '위임인 주소', Source(hit['file'], '위임장 !J16 (밍굴컴 자료 폴더)'), status='기존작성본')
        if not get('delegatorId'):
            if b6:
                yy, mm, dd = b6[0][:2], b6[0][2:4], b6[0][4:6]
                century = '19' if b6[1] in ('1', '2', '5', '6') else '20'
                L.put('delegatorId', f'{century}{yy}.{mm}.{dd}', '위임인 생년월일', L.facts['delegatorBirth6'].sources[0], status='확인',
                      note=f'신고수리증의 주민번호 앞자리 {b6[0]}-{b6[1]}****** → 생년월일')
                L.note('위임인 칸에는 신고수리증에 공개된 주민번호 앞자리로 생년월일을 적었습니다(최근 제출본과 같은 방식).', '확인')
            else:
                L.missing('delegatorId', '위임인 생년월일', '위임인 생년월일이 공문·신고수리증·이전 작성본에 없습니다. 위임인 신분증으로 채우세요.')
        L.put('delegationDate', self.receipt, '위임 일자', Source('접수일 입력' if self.options.get('receiptDate') else '접수일(오늘 날짜)', ymd_dot(self.receipt)),
              status='확인', note='위임일자 = 접수일 (밍굴 작성 기준)')

    def _with_province(self, addr):
        """‘거창군 신원면 예동길 9-27’ → ‘경남 거창군 신원면 예동길 9-27’ (시·군 이름으로 시·도를 알 수 있을 때만)."""
        a = re.sub(r'\s+', ' ', str(addr or '')).strip()
        if not a:
            return a
        if any(a.startswith(p_) for p_ in parcel.PROVINCES):
            return parcel.short_province(a)
        from . import regions
        first = a.split(' ')[0]
        prov = regions.province_of(first) if re.fullmatch(r'[가-힣]{1,6}(?:시|군)', first) else ''
        return f'{prov} {a}' if prov else a

    # ------------------------------------------------------------ writing
    def write(self, out_path, template=None):
        L = self.L
        book = Book(str(template or TEMPLATE))
        a = book['허가신청서']
        s = book['미이용예정수량조사서']
        self._quantity_sheets(book)
        self._survey_layout(s)
        self._expand_tables(book, s)
        q = book[self.qsheets[0]]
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
              Source('기본값' if kind == 'new' else '선택'), status='확인')
        # applicant
        ak = self.applicant
        name = companies.value(ak, 'collect', 'applicant')
        phone = companies.value(ak, 'collect', 'phone')
        if not phone and ak == companies.FOREST:
            phone = companies.value(ak, 'cert', 'certPhone')
        address = companies.value(ak, 'collect', 'address')
        try:
            prof = library.vendor_profile(self.store_root, ak) if not (name and phone and address and companies.value(ak, 'collect', 'delegateReg')) else None
        except Exception:
            prof = None
        self.profile = prof
        pv = (prof or {}).get('values', {})
        psrc = f"{prof['file']} (밍굴컴 자료 폴더)" if prof else None
        fb = {}
        if not name and pv.get('applicantName'):
            name, fb['applicantName'] = pv['applicantName'], psrc + ' · 허가신청서!D8'
        if not phone and pv.get('phone'):
            phone, fb['applicantPhone'] = pv['phone'], psrc + ' · 허가신청서!J8'
        if not address and pv.get('address'):
            address, fb['applicantAddress'] = pv['address'], psrc + ' · 허가신청서!D9'
        for key, lab, val, src in [('applicantName', '신청인 성명(업체명)', name, companies.source(ak, 'collect', 'applicant')),
                                   ('applicantPhone', '신청인 전화번호', phone, companies.source(ak, 'collect', 'phone') or companies.source(ak, 'cert', 'certPhone')),
                                   ('applicantAddress', '신청인 주소', address, companies.source(ak, 'collect', 'address'))]:
            if val and key in fb:
                L.put(key, val, lab, Source(fb[key]), status='기존작성본')
            elif val:
                L.put(key, val, lab, Source(src or '회사 원장'), status='회사원장')
            else:
                L.missing(key, lab, f'{companies.get(ak)["label"] if companies.get(ak) else ak}의 확인된 원본 칸이 없습니다. 그 회사 명의 서류 원본을 등록하세요.')
        put(a, 'D8', name, 'applicantName')
        if phone:
            m = re.match(r'\s*([\d\-\s]+?)\s*[\(\n]\s*([^\s()]+@[^\s()]+)\s*\)?\s*$', str(phone))
            if m:
                a.set_rich('J8', [(m.group(1).strip() + '\n', None), (m.group(2), 'FFFF0000')])
                L.target('applicantPhone', '허가신청서!J8 (연락처 아래 줄에 빨간 이메일)')
            else:
                put(a, 'J8', phone, 'applicantPhone')
        put(a, 'D9', address, 'applicantAddress')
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
        put(a, 'D16', L.get('permitPeriod'), 'permitPeriod')
        put(a, 'D17', spaced(L.get('holder')) if L.get('holder') else None, 'holder')
        put(a, 'D18', L.get('site'), 'site')
        # the form's two closing phrases stay as printed on the official form
        put(a, 'F35', '허가(변경허가)를 신청합니다.')
        put(a, 'F36', '변경신고 합니다.')
        purpose = L.get('purpose')
        if purpose:
            for ref in ('D19', 'D20', 'D21', 'D22'):
                t = a.read(ref)[0] or ''
                t2 = mark(t, purpose)
                if t2 != t:
                    put(a, ref, t2, 'purpose')
        put(a, 'D23', L.get('workType'), 'workType')
        text = L.get('speciesText')
        if text and len(str(text)) > 40 and self.species_names and L.facts['speciesText'].status != '직접입력':
            text = f'{self.species_names[0]} 외 {len(self.species_names) - 1}종'
            L.note('신청서 수종란은 대표 수종과 나머지 수종 수로 줄이고 집계표와 조사서에는 전 수종을 기재했습니다.', '서식')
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
            if '피해목' in purpose or purpose == '산림병해충 방제':
                put(s, 'R6', '√', 'purpose')
            elif purpose in SURVEY_PURPOSE_CELL:
                put(s, SURVEY_PURPOSE_CELL[purpose], '√', 'purpose')
            else:
                put(s, 'U6', purpose if purpose != '기타' else '√', 'purpose')
        if not self.multi:
            put(s, 'F12', L.get('jimok'), 'jimok')
            put(s, 'H12', L.get('surveyAreaHaGeneral') or L.get('fellingAreaHa'), 'surveyAreaHaGeneral')
            put(s, 'J12', L.get('ageText'), 'ageText')
            put(s, 'M12', L.get('avgDbh'), 'avgDbh')
            put(s, 'Q12', L.get('avgHeight'), 'avgHeight')
            put(s, 'C17', self._species_short(), 'speciesShort')
            put(s, 'E17', L.get('fellingAreaM2'), 'fellingAreaM2')
            rem = L.get('fellingSpeciesRows')
            if rem is not None or L.get('fellingCount'):
                for ref in ('R17', 'T17', 'U17', 'V17'):
                    put(s, ref, 0)
                L.put('remain', 0, '잔존본수·잔존재적', Source('기초자료', '벌채예정수량 잔존 0 / 0.00'))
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
        if not self.multi and L.get('fellingVolume') is not None:
            # 벌채예정 재적은 수리증·기초자료의 원값, 일반현황과 수량표는 표준지 실측 산식이다.
            put(s, 'K17', L.get('fellingVolume'), 'fellingVolume')

        # delegation
        put(w, 'J7', spaced(L.get('delegatorName')) if L.get('delegatorName') else None, 'delegatorName')
        if L.get('delegatorName'):
            w.set('J10', None, formula='=J7')
        put(w, 'J16', parcel.short_province(L.get('delegatorAddress')) if L.get('delegatorAddress') else None, 'delegatorAddress')
        for key, lab, field, ref in [('delegateCompany', '수임인 업체명', 'delegateCompany', 'J19'), ('delegateRep', '수임인 대표자', 'delegateRep', 'J22'),
                                     ('delegateReg', '수임인 사업자등록번호', 'delegateReg', 'J25'), ('delegateAddress', '수임인 주소', 'delegateAddress', 'J28')]:
            val = companies.value(ak, 'collect', field)
            pvv = (getattr(self, 'profile', None) or {}).get('values', {}).get(field)
            if val:
                L.put(key, val, lab, Source(companies.source(ak, 'collect', field) or '회사 원장'), status='회사원장')
                put(w, ref, val, key)
            elif pvv:
                L.put(key, pvv, lab, Source(f"{self.profile['file']} (밍굴컴 자료 폴더) · 위임장 !{ref}"), status='기존작성본')
                put(w, ref, pvv, key)
            else:
                L.missing(key, lab, '수임인 회사의 확인된 위임장 원본 칸이 없습니다.')
        put(w, 'J13', L.get('delegatorId'), 'delegatorId')
        if L.get('delegationDate'):
            y, m, d = L.get('delegationDate').split('-')
            put(w, 'L38', int(y), 'delegationDate')
            put(w, 'P38', int(m), 'delegationDate')
            put(w, 'R38', int(d), 'delegationDate')
            for ref in ('L38', 'P38', 'R38'):
                w.set_align(ref, shrinkToFit='1', horizontal='center')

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
                book[nm].clear_formulas()       # unused spare sheet: leave no error cells after an Excel recalculation
        for sn in ['허가신청서', '미이용예정수량조사서', '집계표', '위임장 ', '자격증'] + list(self.qsheets) + (['원목생산업'] if getattr(self, 'show_register', False) else []):
            if book.has_sheet(sn):
                book[sn].fit_one_page()
        if self.incomplete_species:
            self._withhold_totals(book)
        self._quantity_print(book)
        book.set_active('허가신청서')
        book.recalc()
        self._verify(book)
        book.force_full_calc()
        book.drop_calc_chain()
        book.save(str(out_path))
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
        if len(self.comps) > len(avail):
            raise ValueError(f'소반 {len(self.comps)}개가 원본 수량표 {len(avail)}장을 넘습니다. '
                             '소반별 신청 범위를 나눠 주세요. 일부만 포함된 합계는 저장하지 않았습니다.')
        self.qsheets = []
        for nm, cp in zip(avail, self.comps):
            new = f'수량표({cp["label"]})'
            try:
                book.rename_sheet(nm, new)
            except Exception as e:
                self.L.note(f'수량표 시트 이름을 ‘{new}’로 바꾸지 못해 ‘{nm}’ 그대로 두었습니다({e}).', '서식')
                new = nm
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

    def _quantity_print(self, book):
        """하단 수종별 합계까지 인쇄하고, 큰 매목조서만 세로 장수를 자동 조절한다."""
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
            last = SPECIES_ROWS.stop + self.species_extra + offset
            idx = str(book.sheet_order.index(name))
            local = {dn.get('name'): dn for dn in defs if dn.get('localSheetId') == idx}
            area = local.get('_xlnm.Print_Area')
            if area is not None:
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

    def _fill_measure(self, book, q, rows):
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
        use_source = self.options.get('unitVolume') == 'source'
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
                L.note(f'{q.name} 단재적: 기초자료 재적조서의 값이 양식 안 수간재적표와 다른 {len(diff)}줄은 기초자료 값을 I열에 직접 적었습니다 {eg}.', '산식')
            else:
                L.note(f'{q.name} 단재적: {len(diff)}줄은 기초자료 재적조서의 단재적이 양식 안 수간재적표와 다릅니다 {eg}. 양식 수식(수간재적표) 값을 두었고, '
                       '기초자료 단재적을 그대로 쓰려면 설정의 ‘단재적 기준’을 바꾸세요.', '산식')
        return unknown

    def _write_quantity(self, book, q, s):
        L = self.L
        rows = self.measure
        unknown = self._fill_measure(book, q, rows)
        self._flag_unknown('수량표', unknown)
        if not any(r.get('legacy') for r in rows):
            L.note('수량표는 양식의 수종별 비중·전환계수·조재율을 적용했습니다. 외부 엑셀 연결은 갱신하지 않았습니다.', '산식')
        if rows:
            L.target('measurement', f'수량표!E{MEAS_FIRST}:H{MEAS_FIRST + len(rows) - 1}')
        if rows:
            from_linked = self.measure_linked
            L.put('measurement', f'{len(rows)}행 · {sum(r["count"] for r in rows):g}본', '수량표 측정행',
                  Source(self.linked['name'] if from_linked else ('기초자료 재적조서(엑셀)' if self.comps else '기초자료 수종별 조사결과서'),
                         self.linked['values']['measurement'][1] if from_linked else ('시트 [' + ', '.join(self.comps[0].get('sheets') or []) + ']' if self.comps else '쪽별 표')),
                  status='연결작성본' if from_linked and not self.linked.get('uploaded') else '확인')
        else:
            L.missing('measurement', '수량표 측정행', '기초자료의 수종별 벌채예정수량 조사결과서(경급·수고·본수) 쪽이 필요합니다.')
        area, plot = L.get('surveyAreaHa'), L.get('plotAreaM2')
        if area:
            q.set(self._qref(q, 'G58'), area, exact=True)
            L.target('surveyAreaHa', f"수량표!{self._qref(q, 'G58')}")
        if plot:
            q.set(self._qref(q, 'G59'), plot, exact=True)
            L.target('plotAreaM2', f"수량표!{self._qref(q, 'G59')}")
        self._flag_no_area('수량표', area, plot, bool(rows))
        official = self.L.get('fellingCount')
        if self.linked and not official and self.lv('totalCountQty'):
            official = self.use_linked('totalCountQty', 'fellingCount', '벌채 본수', f"수량표!{self._qref(q, 'K59')}") or official
        if official:
            q.set(self._qref(q, 'K59'), official, exact=True)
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

    def _flag_no_area(self, where, area, plot, has_rows):
        """전체 면적·표준지면적이 없으면 수량 요약표가 계산되지 않는다(#DIV/0!). 빈 채로 넘어가지 않고 분명히 알린다."""
        lack = [n for n, v in (('전체 면적(ha)', area), ('표준지면적(㎡)', plot)) if not v]
        if not lack and has_rows:
            return
        if lack:
            msg = f'{where}: {"·".join(lack)}을 기초자료에서 찾지 못해 수량이 계산되지 않았습니다. 화면의 수량표에서 값을 넣고 다시 만드세요.'
        else:
            msg = f'{where}: 측정행(경급·수고·본수)이 없어 수량이 계산되지 않았습니다. 화면의 수량표에 직접 넣고 다시 만드세요.'
        self.L.missing('noArea.' + where, '수량표 면적·표준지면적', msg)
        self.blocking.append(msg)

    def _write_quantity_multi(self, book, s):
        """소반별 수량표 → 집계표(소반 합) → 조사서(일반현황·벌채예정 수량을 소반마다 한 줄씩).

        솎아베기 소반은 수량표가 소반 전체(벌채 전)를 담으므로, 벌채예정 수량 줄에 벌채 수량과 잔존 수량을 나눠 적는다.
        """
        L = self.L
        comps = [cp for cp in self.comps if cp.get('sheet')]
        site = L.get('site') or ''
        for cp in comps:
            q = book[cp['sheet']]
            unknown = self._fill_measure(book, q, cp['crows'])
            self._flag_unknown(f'소반 {cp["label"]}', unknown)
            known = cp['crows']
            if cp.get('areaHa'):
                q.set(self._qref(q, 'G58'), cp['areaHa'], exact=True)
            if cp.get('plotM2'):
                q.set(self._qref(q, 'G59'), cp['plotM2'], exact=True)
            self._flag_no_area(f'소반 {cp["label"]}', cp.get('areaHa'), cp.get('plotM2'), bool(known))
            if cp.get('standCountOfficial'):
                q.set(self._qref(q, 'K59'), cp['standCountOfficial'], exact=True)       # 전체본수 = 소반 전체 본수
                L.target(f'comp.{cp["label"]}.count', f"{q.name}!{self._qref(q, 'K59')}")
            self._write_species_names(q)
            if site:
                place = self._qref(q, 'I65')
                q.set(place, f'{site}\n({cp["label"]})')
                q.set_align(place, wrapText='1')
                q.set_format(place, font_size=9)
                row = parse_ref(place)[0]
                if q.row_emu(row) < 30 * 12700:
                    q.set_row_height(row, 30)
            L.target(f'comp.{cp["label"]}', f'{cp["sheet"]}!E{MEAS_FIRST}:H{MEAS_FIRST + max(len(known), 1) - 1}')
        L.note('수량표 A~D·K(비중)·M·N·Q열은 원본 수식이 외부 엑셀([69]적용수종·전환계수·조재율표)을 참조합니다. 연결을 갱신하지 않고 '
               '검증된 원본 저장값(수종 77종 조회표)과 양식 내부 표의 값을 넣었습니다. I열 단재적은 설정에 따라 양식 수식 또는 기초자료를 적용합니다.', '외부연결')
        total_rows = sum(len(cp['crows']) for cp in comps)
        src0 = L.facts[f'comp.{comps[0]["label"]}'].sources[0]
        L.put('measurement', ' + '.join(f'{cp["label"]} {len(cp["crows"])}행·{sum(r["count"] for r in cp["crows"]):g}본' for cp in comps), '수량표 측정행',
              Source(src0.file, '소반별 재적조서(표준지 매목조사)', sha256=src0.sha256), status='확인' if total_rows else '미확인')
        for cp in comps:
            L.target('measurement', f'{cp["sheet"]}!E{MEAS_FIRST}:H{MEAS_FIRST + max(len(cp["crows"]), 1) - 1}')
        # 조사서 일반현황: 소반마다 한 줄 (소재지 아래에 소반 표시, 지목은 지목대로)
        jimok = L.get('jimok') or ('임' if self.parcel and self.parcel.san else None)
        for k, cp in enumerate(comps):
            r = 12 + k
            sr = self._sref(cp['sheet'])
            q = book[cp['sheet']]
            s.set(f'B{r}', f'{site}\n({cp["label"]})' if site else f'({cp["label"]})')
            s.set_align(f'B{r}', wrapText='1')
            s.set(f'F{r}', cp.get('jimok') or jimok)
            s.set(f'H{r}', cp.get('standHa') or cp.get('areaHa'))
            s.set(f'J{r}', cp.get('age'))
            s.set(f'M{r}', cp.get('dbh'))
            s.set(f'Q{r}', cp.get('height'))
            s.set(f'S{r}', None, formula=f'=T{r}/H{r}', exact=True)
            s.set(f'T{r}', None, formula=f"={sr}{self._qref(q, 'K59')}", exact=True)
            s.set(f'U{r}', None, formula=f'=V{r}/H{r}', exact=True)
            s.set(f'V{r}', None, formula=f"={sr}{self._qref(q, 'K58')}", exact=True)
            s.set_format(f'B{r}', font_size=8)                             # 소재지 + (소반) 두 줄이 한 칸에 들어가게(실제 제출본과 같은 크기)
            s.set_format(f'H{r}', num_fmt='#,##0.00_ ')                    # 2.36ha가 2.4로 보이지 않게(실제 제출본과 같은 표시)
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
                s.set_format(f'B{r}', font_size=8)
            s.set(f'C{r}', ','.join(cp['names']))
            s.set_format(f'C{r}', font_size=8)
            if len(cp['names']) > 1:
                s.set_align(f'C{r}', wrapText='1')
            else:
                s.set_align(f'C{r}', wrapText=None, shrinkToFit='1')
            s.set(f'E{r}', round((cp.get('areaHa') or 0) * 10000) or None)
            oc, sc, rem = cp.get('officialCount'), cp.get('standCountOfficial'), cp.get('officialRemain')
            ov, tv = cp.get('officialVolume'), cp.get('standVolume')
            thin = bool(cp.get('thin'))
            thin_any = thin_any or thin
            if thin and rem is not None:
                s.set(f'H{r}', None, formula=f'=T{gr}-T{r}')              # 벌채 본수 = 소반 전체 − 잔존
            elif oc and sc and abs(oc - sc) > 0.5:
                s.set(f'H{r}', oc)
            else:
                s.set(f'H{r}', None, formula=f'=T{gr}')
            if ov is not None:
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
                s.set(f'V{r}', None, formula=f'=V{gr}-K{r}')              # 잔존 재적 = 소반 전체 − 벌채
                s.set(f'U{r}', None, formula=f'=V{r}/N{r}')
                L.target(f'comp.{cp["label"]}.remain', f'미이용예정수량조사서!T{r}')
                L.note(f'소반 {cp["label"]}({cp.get("workType") or "솎아베기"}): 수량표는 소반 전체(벌채 전) {sc or 0:,.0f}본·{tv or 0:,.2f}㎥를 담고, 조사서 벌채예정 수량에는 '
                       f'벌채 {oc or 0:,.0f}본·{ov or 0:,.2f}㎥와 잔존 {rem or 0:,.0f}본을 나눠 적었습니다. 수집 예정량(부산물)은 실제 제출본과 같이 소반 전체 수량표 기준입니다.', '확인')
            else:
                for col in 'RTUV':
                    s.set(f'{col}{r}', 0)
            L.target(f'comp.{cp["label"]}.volume', f'미이용예정수량조사서!K{r}')
        if len(comps) <= last_f - f0:
            s.hide_rows(f0 + len(comps), last_f)                         # 쓰지 않는 벌채예정 줄은 숨긴다(실제 제출본과 같음)
        if thin_any:
            s.set_format(f'T{last_f + 1}', num_fmt=INT_FMT)
            L.put('remain', '솎아베기 소반 잔존 수량 기재', '잔존본수·잔존재적', Source('신고수리증·기초자료', '잔존본수 / 소반 전체 − 벌채'))
        else:
            L.put('remain', 0, '잔존본수·잔존재적', Source('기초자료', '모두베기: 벌채예정수량 잔존 0 / 0.00'))
        L.target('fellingAreaM2', '미이용예정수량조사서!E%d:E%d' % (f0, f0 + len(comps) - 1))
        self._write_species_rows(s, self.species_names)

    def _main_rule(self):
        """주산물까지 수집 예정량에 넣을 수종 범위.

        밍굴 기준(2026-12-08): 재선충·산불 피해목만 주산물을 더한다. 재선충은 침엽수만, 산불 피해목은 침엽수·활엽수 모두.
        그 밖(수확·수종갱신·숲가꾸기 등)은 부산물만 적는다.
          none    부산물만
          pine    소나무류(소나무·잣나무·곰솔(해송))만 주산물+부산물  ← 재선충 방제, 또는 수확 벌채에 재선충 조건(소나무류 파쇄)이 붙은 경우
                  (실제 제출본 집계표의 메모 ‘재선충 / 소나무, 잣나무2, 곰솔(해송)’, 산79 제출본과 같은 방식)
          conifer 침엽수 전부 주산물+부산물                    ← 자동으로는 쓰지 않고 화면에서 고를 때만
          all     모든 수종 주산물+부산물                      ← 산불 피해목(메모 ‘산불피해목 / 주산물 전체추가’)
        """
        if getattr(self, 'main_rule', None):
            return self.main_rule
        opt = str(self.options.get('mainRule') or 'auto')
        purpose = str(self.L.get('purpose') or '')
        if opt in ('none', 'pine', 'conifer', 'all'):
            rule, why = opt, '화면에서 고른 기준'
        elif '산불' in purpose:
            rule, why = 'all', '벌채목적 ‘산불 피해목’'
        elif self.pine_wilt:
            rule, why = 'pine', '공문·조사서의 재선충 방제사업 또는 감염목 처리 근거'
        elif self.linked and self._linked_pine_rule():
            rule, why = 'pine', '동일 현장 기존 조사서의 소나무류 주산물·부산물 합산 수식'
        else:
            rule, why = 'none', '재선충 방제·산불 피해목 주산물 합산 근거 없음'
        self.main_rule, self.main_rule_why = rule, why
        return rule

    def _linked_pine_rule(self):
        """동일 근거의 기존 조사서에서 소나무류 J열이 실제로 주산물+부산물인 경우만 허용한다."""
        for row in self.lv('surveySpecies') or []:
            sp = species.canonical(str(row.get('species') or ''))[0]
            if sp not in species.PINE_WILT or sp not in self.species_names:
                continue
            formula = (row.get('formulas', {}).get('J') or '').replace('$', '').replace(' ', '')
            if re.fullmatch(r"=?'?집계표'?!M(\d+)\+(?:'?집계표'?!)?O\1", formula):
                return True
        return False

    def _with_main(self, sp):
        rule = self._main_rule()
        if not sp:
            return False
        if rule == 'all':
            return True
        if rule == 'conifer':
            return self.species_class.get(sp, species.conifer(sp))
        if rule == 'pine':
            return sp in species.PINE_WILT
        return False

    def _write_species_rows(self, s, names):
        L = self.L
        rule = self._main_rule()
        added, only_by = [], []
        for k, r in enumerate(range(self.srow(SURVEY_ROWS[0]), self.srow(SURVEY_ROWS[-1]) + 1)):
            src = 12 + k
            sp = names[k] if k < len(names) else None
            for col in 'JORU':
                s.set(f'{col}{r}', None, exact=True)
            s.set(f'B{r}', None, formula=f'=집계표!C{src}', exact=True)
            s.set(f'O{r}', None, formula=f'=R{r}+U{r}', exact=True)
            if not sp:
                s.set(f'J{r}', None, formula=f'=집계표!$O${src}', exact=True)
                s.set(f'U{r}', None, formula=f'=집계표!$N${src}/1000', exact=True)
                continue
            con = self.species_class.get(sp, species.conifer(sp))
            col = 'R' if con else 'U'
            if self._with_main(sp):
                s.set(f'J{r}', None, formula=f'=집계표!M{src}+집계표!$O${src}', exact=True)
                s.set(f'{col}{r}', None, formula=f'=(집계표!L{src}+집계표!N{src})/1000', exact=True)
                added.append(sp)
            else:
                s.set(f'J{r}', None, formula=f'=집계표!$O${src}', exact=True)
                s.set(f'{col}{r}', None, formula=f'=집계표!$N${src}/1000', exact=True)
                only_by.append(sp)
        if self.round_group_kg:
            first, last, total = self.srow(25), self.srow(30), self.srow(31)
            for col in 'RU':
                s.set(f'{col}{total}', None, formula=f'=ROUND(SUM({col}{first}:{col}{last})*1000,1)/1000', exact=True)
            s.set(f'O{total}', None, formula=f'=R{total}+U{total}', exact=True)
            L.note('구양식 AG2·AH2의 산식에 따라 침엽수와 활엽수의 kg 합계를 각각 소수 첫째 자리에서 표시하도록 반올림한 뒤 톤으로 환산했습니다.', '산식')
        used = max(1, min(len(names), len(SURVEY_ROWS)))
        if used < len(SURVEY_ROWS) and (self.multi or self.options.get('hideUnusedRows', True)):
            s.hide_rows(self.srow(SURVEY_ROWS[0]) + used, self.srow(SURVEY_ROWS[-1]))      # 수종이 없는 줄은 숨긴다(실제 제출본과 같음)
        label = {'none': '부산물만', 'pine': '소나무류(소나무·잣나무·곰솔)만 주산물+부산물', 'conifer': '침엽수는 주산물+부산물', 'all': '모든 수종 주산물+부산물'}[rule]
        txt = f'수집 예정량 기준: {label} ({self.main_rule_why}).'
        if added:
            txt += ' 주산물+부산물: ' + ', '.join(added) + '.'
        if only_by:
            txt += ' 부산물만: ' + ', '.join(only_by) + '.'
        txt += ' 다르게 적어야 하면 ‘값 고쳐서 다시 만들기’의 ‘주산물 합산’에서 바꾸세요.'
        L.note(txt, '산식')
        L.put('mainRule', label, '수집 예정량 기준(주산물 합산)', Source('작성 기준', self.main_rule_why),
              status='직접입력' if str(self.options.get('mainRule') or 'auto') != 'auto' else '판단')
        for k in range(len(names)):
            L.target('mainRule', f'미이용예정수량조사서!J{self.srow(SURVEY_ROWS[0]) + k}')
        L.note('조사서 중량(톤)은 집계표의 해당 수종 중량(kg) ÷ 1,000으로 계산했습니다.', '산식')

    def _seals(self, book):
        L = self.L
        ak = self.applicant
        for sheet, role, label in [('허가신청서', 'applicant', '신청인 직인'), ('위임장 ', 'delegate', '수임인 직인')]:
            pics = book.pictures(sheet)
            if sheet == '허가신청서':
                slot = next((p for p in pics if p['row'] and 35 <= p['row'] <= 40), None)
            else:
                slot = next((p for p in pics if p['row'] and p['row'] >= 41), None)
            data, info = companies.seal(ak, role)
            if data is None:
                try:
                    hit = library.seal(self.store_root, ak)
                except Exception:
                    hit = None
                if hit:
                    import hashlib
                    data = Path(hit['path']).read_bytes()
                    info = dict(source=hit['name'] + ' (밍굴컴 업체 도장 폴더)', sheet='파일', anchor='-', sha256=hashlib.sha256(data).hexdigest())
            if not slot:
                L.note(f'{sheet} 직인 자리를 원본에서 찾지 못했습니다.', '직인')
                continue
            if data is None:
                book.remove_picture(sheet, slot['index'])
                L.missing('seal.' + role, label, f'{companies.get(ak)["label"] if companies.get(ak) else ak}의 원본과 대조된 직인이 없어 비워 두었습니다. 그 회사 서류 원본의 직인을 등록하세요.')
                continue
            from PIL import Image
            import io as _io
            img = Image.open(_io.BytesIO(data))
            book.set_picture(sheet, slot['index'], data, 'png', size=slot['ext'], fit=img.size)
            L.put('seal.' + role, f'{(companies.get(ak) or {}).get("label", ak)} 직인', label,
                  Source(info['source'], f"{info['sheet']}!{info['anchor']} · 인영 SHA-256 {info['sha256'][:12]}"), status='회사원장')
            L.target('seal.' + role, f'{sheet}!{slot["at"]}')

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
        """앞뒤 대조: 조사서 ↔ 허가신청서 ↔ 집계표 ↔ 수량표. 중량은 수종별 원본 비중과 kg 합산을 검토한다.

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
        con_v = bro_v = 0.0
        for r in range(R(25), R(30) + 1):
            sp = val(s, f'B{r}')
            if sp in (None, 0, '0', ''):
                continue
            v, rt, ut = num(val(s, f'J{r}')), num(val(s, f'R{r}')), num(val(s, f'U{r}'))
            src = 12 + r - R(25)
            main = self._with_main(sp)
            expected_v = num(val(j, f'O{src}')) + (num(val(j, f'M{src}')) if main else 0)
            expected_t = (num(val(j, f'N{src}')) + (num(val(j, f'L{src}')) if main else 0)) / 1000
            conifer = self.species_class.get(sp, species.conifer(sp))
            if conifer:
                con_v += v
            else:
                bro_v += v
            weight, wrong = (rt, ut) if conifer else (ut, rt)
            kind = '침엽수' if conifer else '활엽수'
            ck.append((f'{sp} 중량({kind})', f'{weight:,.4f}t',
                       f'집계표 {src}행 {expected_t * 1000:,.2f}kg ÷ 1,000 · 재적 {expected_v:,.4f}㎥'))
            if abs(v - expected_v) > 0.005 or abs(weight - expected_t) > 0.0005 or abs(wrong) > 0.0005:
                bad.append(f'{sp} 조사서의 재적 또는 침·활엽수 중량이 집계표 {src}행과 다릅니다')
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
        jt = num(val(j, f'M{total_row}')) + num(val(j, f'O{total_row}'))
        if len(self.species_names) != sum(bool(val(j, f'C{r}')) for r in range(12, total_row)):
            bad.append('집계표 수종 수와 수량표의 수종 수가 다릅니다')
        self._verify_measurements(book, bad)
        rule_label = {'none': '부산물만 씁니다', 'pine': '소나무류는 주산물+부산물, 나머지는 부산물만 씁니다',
                      'conifer': '침엽수는 주산물+부산물, 활엽수는 부산물만 씁니다', 'all': '모든 수종 주산물+부산물을 씁니다'}[self._main_rule()]
        ck.append(('집계표 전체 재적(주산물+부산물)', f'{jt:,.2f}㎥', f'조사서 수집 재적은 {rule_label}({self.main_rule_why})'))
        e31, d29, d24 = num(val(s, f'E{tot}')), num(val(a, 'D29')), num(val(a, 'D24'))
        if not (abs(e31 - d29) < 0.5 and abs(d29 - d24) < 0.5):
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
                if abs(sv - gv) > 0.005 or abs(sc - gc) > 0.5:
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
        if empty and not errs and not self.incomplete_species:
            msg = '수집 재적·중량이 0입니다. 수량표 측정행과 표준지면적이 들어가야 수량이 계산됩니다.'
            bad.append(msg)
            if not self.blocking:
                self.blocking.append(msg)
        self.stats = dict(fellingAreaM2=d24, collectVolume=round(J31, 4), collectTotalT=round(O31, 4), collectConiferT=round(R31, 4),
                          collectBroadleafT=round(U31, 4), permitNo=L.get('permitNo'), holder=L.get('holder'), collectPeriod=L.get('collectPeriod'),
                          applicantName=L.get('applicantName'))
        if self.incomplete_species:
            ck[:] = [row for row in ck if row[0] not in ('수집 재적 합계', '수집 중량 합계', '집계표 전체 재적(주산물+부산물)')]
            ck.append(('수집량 합계', '산출 보류', '적용 수종 또는 계수의 근거를 확인하세요.'))
            bad.append('수종별 환산 근거가 없어 수집량 합계를 보류했습니다')
            for key in ('collectVolume', 'collectTotalT', 'collectConiferT', 'collectBroadleafT'):
                self.stats[key] = None
        ck.append(('면적', f'{d24:,.0f}㎡', f'벌채면적 = 수집면적(신청서 D29 {d29:,.0f}, 조사서 E{tot} {e31:,.0f})'))
        if bad:
            for b in bad:
                L.note('검산: ' + b, '충돌')
            L.missing('verify', '앞뒤 수량 대조', ' / '.join(bad))
        else:
            L.note(f'검산 통과: 조사서·허가신청서·집계표 재적 {J31:,.2f}㎥, 중량 {O31:,.2f}t(침엽수 {R31:,.2f}, 활엽수 {U31:,.2f}), 면적 {d24:,.0f}㎡ 일치.', '검산')

    def _person_seals(self, book):
        """조사서 작성자 도장(작성자 원장)과 위임인 도장(밍굴컴 업체 도장 폴더에 이미 있는 것만). 새로 만들지 않는다."""
        import hashlib
        L = self.L
        au = AUTHORS['authors'].get(self.author_key or '')
        if au and au.get('seal'):
            sl = au['seal']
            path = Path(__file__).resolve().parent.parent / 'data' / 'authors' / sl['image']
            if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == sl['sha256']:
                book.add_picture(sl['sheet'], path.read_bytes(), 'png', sl['col'], sl['row'] + self.off_g + self.off_f, sl['cx'], sl['cy'],
                                 col_off=sl['colOff'], row_off=sl['rowOff'], name='작성자 도장')
                L.put('seal.author', f'{self.author_key} 도장', '조사서 작성자 도장', Source('작성자 원장', sl['source']), status='회사원장')
                L.target('seal.author', '미이용예정수량조사서!' + self.sref('U32'))
        name = L.get('delegatorName')
        if not name:
            return
        hit = None
        try:
            hit = library.person_seal(self.store_root, name) or library.seal(self.store_root, name)
        except Exception:
            hit = None
        if hit:
            data = Path(hit['path']).read_bytes()
            from PIL import Image
            import io as _io
            im = Image.open(_io.BytesIO(data))
            side = 819150
            w_, h_ = im.size
            cx, cy = (side, int(side * h_ / w_)) if w_ >= h_ else (int(side * w_ / h_), side)
            book.add_picture('위임장 ', data, 'png', 26, 38, cx, cy, col_off=179294, row_off=156882, name='위임자 도장')
            L.put('seal.delegator', f'{name} 도장', '위임자 도장', Source(hit['name'] + ' (밍굴컴 업체 도장 폴더)', 'SHA-256 ' + hashlib.sha256(data).hexdigest()[:12]),
                  status='기존작성본', note='밍굴컴 도장 폴더에 있던 이미지를 그대로 넣음(새로 만들지 않음)')
            L.target('seal.delegator', '위임장 !AA39')
        else:
            L.missing('seal.delegator', '위임자 도장', f'{name} 도장 이미지가 업체 도장 폴더에 없습니다. 위임자 본인 도장을 직접 찍거나, 받은 도장 이미지를 ‘16.원재료 업체 도장’ 폴더에 이름으로 넣어 주세요(프로그램은 남의 도장을 새로 만들지 않습니다).')

    def _attachments(self, book):
        L = self.L
        pics = book.pictures('기타첨부')
        slots = sorted([p for p in pics if p['ext'] and p['ext'][1] > 7000000], key=lambda p: p['row'])
        pages = []
        for d in self.docs:
            if d.group != 'permit' or not d.in_scope or d.suffix != '.pdf':
                continue
            idx = list(range(len(d.pages)))
            if len(idx) > len(slots):
                keep = set(self.permit_pages.get(d.name, []))
                keep |= {i for i in idx if self.parcel and self.parcel.lot in re.sub(r'\s+', '', d.page_text(i))}
                idx = sorted(keep)[:len(slots)]
            pages.extend((d, i) for i in idx)
        used = []
        filled = set()
        for slot, (d, i) in zip(slots, pages):
            filled.add(slot['index'])
            img = readers.render_page(d.path, i, 170)
            data, size = readers.image_bytes(img)
            book.set_picture('기타첨부', slot['index'], data, 'jpeg', size=slot['ext'], fit=size)
            used.append(f'{d.name} {i + 1}쪽')
        # the template's own placeholder pictures that were not filled are removed (never carried over)
        for p in sorted((p for p in pics if p['index'] not in filled), key=lambda p: -p['index']):
            book.remove_picture('기타첨부', p['index'])
        if used:
            L.put('attachPermit', ', '.join(used), '기타첨부(허가 공문·신고수리증)', Source('이번 첨부', '원본 쪽 렌더링'))
            L.target('attachPermit', '기타첨부')
        else:
            L.missing('attachPermit', '기타첨부', '해당 필지가 확인되는 허가 공문·신고수리증 PDF를 첨부하세요.')
        # registration of the applicant company
        reg = None
        for d in self.docs:
            if d.subtype == 'register_log' and d.suffix == '.pdf' and self.applicant in (companies.find(d.name + ' ' + (d.relative or '')) or [self.applicant]):
                reg = (d.path, d.name, '이번 첨부')
                break
        owners = [self.applicant] + ([self.vendor] if self.vendor and self.vendor != self.applicant else [])
        for owner in owners:
            if reg:
                break
            try:
                hit = library.registration(self.store_root, owner)
            except Exception as e:
                hit = None
                L.note(f'자료 폴더 색인을 읽지 못했습니다: {e}', '색인')
            if hit:
                reg = (hit['path'], hit['name'], '밍굴컴 자료 폴더' if hit.get('origin') == 'folder' else '서식근거')
            if not reg:
                doc = companies.document(owner, 'register_log')
                if doc:
                    reg = (doc['path'], doc['title'], '서식근거')
        rpics = book.pictures('원목생산업')
        if reg and rpics:
            if str(reg[0]).lower().endswith('.pdf'):
                img = readers.render_page(reg[0], 0, 170)
            else:
                from PIL import Image, ImageOps
                img = ImageOps.exif_transpose(Image.open(reg[0])).convert('RGB')
            data, size = readers.image_bytes(img)
            book.set_picture('원목생산업', rpics[0]['index'], data, 'jpeg', size=rpics[0]['ext'], fit=size)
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
