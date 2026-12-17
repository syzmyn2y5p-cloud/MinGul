"""Facts for a collection permit application, read from the current files only."""
import re

from . import forest_tables, parcel, species
from .regions import SIGUN
from .quantity_parts import merge_quantity_parts, parse as parse_quantity_part
from .ledger import Source

NUM = r'\d[\d,]*(?:\.\d+)?'


def num(s):
    if s is None:
        return None
    try:
        return float(str(s).replace(',', '').replace(' ', ''))
    except ValueError:
        return None


def compact(s):
    return re.sub(r'\s+', '', s or '')


def date_iso(y, m, d):
    return '%04d-%02d-%02d' % (int(y), int(m), int(d))


# ---------------------------------------------------------------- permit (공문·신고수리증)
DEPTS = ['산림녹지과', '산림과', '산림공원과', '산림정원과', '산림소득과', '산림휴양과', '산림경영과', '산림자원과', '산림휴양녹지과',
         '산림산업과', '산림보호과', '산림조성과', '녹지과', '공원녹지과', '기후산림과', '환경산림과', '산림환경과', '산림해양과']


def fuzzy_permit_no(text, all_texts):
    """‘시행 산림녹ㅈI괴 ·4198'.2026 3 19’ 같은 흐린 판독에서 부서명-번호를 복원."""
    import difflib
    flat = text.replace('\n', ' ')
    m = re.search(r'시\s*행\s*([^\d\n]{2,14}?)[\s·\-—–‐\'"`.,]*(\d{3,6})(?!\d)', flat)
    if not m:
        return None
    raw = m.group(1)
    hangul = re.sub(r'[^가-힣]', '', raw)
    if not hangul or not ('산' in hangul or '녹' in hangul or '림' in hangul):
        return None
    pool = set(DEPTS)
    for t in all_texts:
        for d in re.findall(r'(산림[가-힣]{0,4}과|[가-힣]{2,4}녹지과)', re.sub(r'\s+', '', t)):
            pool.add(d)
    best = max(pool, key=lambda d: (difflib.SequenceMatcher(None, hangul, d).ratio(), -len(d)))
    if difflib.SequenceMatcher(None, hangul, best).ratio() < 0.5:
        return None
    return f'{best}-{m.group(2)}', f'{raw.strip()} {m.group(2)}'


def _norm_dept(dept, pool):
    """판독 잡음이 낀 부서명(‘시험산뢰녹지과’)을 이번 서류에 나온 부서명 가운데 거의 같은 것으로 바꾼다."""
    import difflib
    d = re.sub(r'^(시행|시험|시헹|시앵|시햄|시형)', '', dept)
    d = re.sub(r'^[산신선][림맄릴뢰름립님]', '산림', d)      # 4.0.5: ‘산맄녹지과’ → 산림녹지과
    if d in pool:
        return d
    best, score = None, 0.0
    for x in pool:                               # 4.0.5: 전체 이름이 거의 같은 부서를 먼저 고른다(‘녹지과’로 줄이지 않음)
        r = difflib.SequenceMatcher(None, d, x).ratio()
        if r > score:
            best, score = x, r
    if score >= 0.75:
        return best
    best, score = None, 0.0
    for x in pool:
        tail = d[-len(x):] if len(d) >= len(x) else d
        r = difflib.SequenceMatcher(None, tail, x).ratio()
        if r > score:
            best, score = x, r
    return best if score >= 0.75 else None


PROV_RE = r'(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주|[가-힣]{2,5}(?:특별자치도|특별자치시|특별시|광역시|도))'
# 사람 주소(도로명·지번): ‘전북 전주시 완산구 ○○로 12, 304호’ ‘거창군 신원면 ○○길 9-27’
ADDR_RE = (r'((?:' + PROV_RE + r'\s+)?[가-힣]{1,6}(?:시|군|구)\s+(?:[가-힣]{1,6}구\s+)?(?:[가-힣]{1,6}(?:읍|면)\s+)?'
           r'[가-힣0-9]{1,10}(?:동|리|로|길|가)\s*(?:\d{1,3}번?길\s*)?\d+(?:-\d+)?'
           r'(?:\s*,\s*(?:[가-힣\d]{1,8}동\s*)?\d{1,5}\s*호)?(?:\s*\([^)\n]{1,30}\))?)')
SCAN_NEED = '스캔 판독값입니다. 신고수리증 원본과 한 번 대조하세요.'


def person_address(line):
    """한 줄이 사람 주소 모양이면 그 주소를, 아니면 None. 임야 지번(‘… 옥석리 산221’)은 사람 주소로 보지 않는다."""
    ad = re.sub(r'\s+', ' ', str(line or '')).strip(' .,|')
    ad = re.sub(r'^주\s*소\s*[:：|ㅣlI]?\s*', '', ad)
    ad = re.sub(r'\s*(생년월일|성명|전화|연락처).*$', '', ad)
    if re.search(r'(?:^|\s)산\s*\d', ad):
        return None
    m = re.match(ADDR_RE + r'\s*$', ad)
    return m.group(1).strip() if m else None


def loose_birth(line, year_now=None, any_label=False):
    """‘생년월일’ 글자가 흐리게 판독된 줄(‘생넌윌일 610916’)에서 생년월일을 찾는다. 반환 (YYYY.MM.DD, 글자 그대로) 또는 None.

    any_label: 앞 글자가 ‘생년월일’과 닮지 않아도(전혀 다르게 판독돼도) 받되, 번호·전화처럼 다른 항목으로 보이는 글자는 뺀다.
    """
    import datetime
    import difflib
    ln = str(line or '').strip()
    m = re.match(r'^[^\d가-힣]{0,2}([가-힣][가-힣\s]{1,7})\s*[:：|ㅣ]?\s*([\d.\-/\s년월일]{6,16})\.?$', ln)
    if not m:
        return None
    lab = re.sub(r'\s', '', m.group(1))
    if difflib.SequenceMatcher(None, lab, '생년월일').ratio() < 0.5:
        if not any_label or not (3 <= len(lab) <= 5) or re.search(r'번호|전화|우편|접수|문서|면적|본수|재적|수량|기간|일자|과$|호$|제', lab):
            return None
    body = m.group(2).strip()
    year_now = year_now or datetime.date.today().year
    m8 = re.fullmatch(r'((?:19|20)\d\d)\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})\s*[.일]?', body)
    if m8:
        y, mo, d = int(m8.group(1)), int(m8.group(2)), int(m8.group(3))
    else:
        m6 = re.fullmatch(r'(\d{2})[.\-/\s]?(\d{2})[.\-/\s]?(\d{2})\.?', body)
        if not m6:
            return None
        yy, mo, d = int(m6.group(1)), int(m6.group(2)), int(m6.group(3))
        ys = [c + yy for c in (1900, 2000) if year_now - 105 <= c + yy <= year_now - 18]     # 성인(만 18~105세)으로 볼 수 있는 해가 하나일 때만
        if len(ys) != 1:
            return None
        y = ys[0]
    try:
        datetime.date(y, mo, d)
    except ValueError:
        return None
    if not (year_now - 105 <= y <= year_now - 18):
        return None
    return '%04d.%02d.%02d' % (y, mo, d), ln


_DATE_LOOSE = r'(20\d\d)\s*[.,]\s*(\d{1,2})\s*[.,*\'’`]\s*(\d{1,2})'


def ext_periods(text):
    """기간연기 수리 공문·수리증의 ‘최초 사업기간’과 ‘연기 기간’을 줄 단위로 읽는다.

    스캔 판독에서 구분점이 ‘*’로 읽히거나(‘2026. 06* 10.’) 시작일의 연도가 깨진 줄(‘계丕. 07. 03. - 2026.08.31.’)도 읽는다.
    돌려주는 값: (당초 (시작, 끝) 또는 None, 변경 (시작 또는 None, 끝) 또는 None) — 날짜는 ‘2026.08.31’ 꼴.
    """
    def dates(line):
        out = []
        for y, m, d in re.findall(_DATE_LOOSE, line):
            if 1 <= int(m) <= 12 and 1 <= int(d) <= 31:
                out.append('%s.%02d.%02d' % (y, int(m), int(d)))
        return out

    first = changed = None
    lines = text.split('\n')
    for i, ln in enumerate(lines):
        c = compact(ln)
        ds = dates(ln)
        if not ds:
            continue
        if re.search(r'최초(?:사업)?기간|당초(?:사업)?기간', c):
            if len(ds) >= 2:
                first = (min(ds[:2]), max(ds[:2]))
            else:
                # ‘2026. 07. 02.(최초 사업기간)’처럼 끝나는 날만 있는 줄: 바로 앞 줄들의 날짜가 시작일
                prev = [d for k in (i - 1, i - 2) if k >= 0 for d in dates(lines[k]) if not re.search(r'기간', compact(lines[k]))]
                first = (prev[0] if prev and prev[0] <= ds[0] else None, ds[0])
        elif re.search(r'(?:연기|연장|변경)(?:된)?(?:사업)?기간', c):
            if len(ds) >= 2:
                changed = (min(ds[:2]), max(ds[:2]))
            else:
                start = None
                m = re.search(r'(?<!\d)(\d{1,2})\s*[.,]\s*(\d{1,2})\s*[.,]?\s*[~∼～\-—–]\s*' + _DATE_LOOSE, ln)
                if m and 1 <= int(m.group(1)) <= 12 and 1 <= int(m.group(2)) <= 31:
                    y = int(m.group(3))
                    if (int(m.group(1)), int(m.group(2))) > (int(m.group(4)), int(m.group(5))):
                        y -= 1
                    start = '%d.%02d.%02d' % (y, int(m.group(1)), int(m.group(2)))
                changed = (start, ds[-1])
    return first, changed


def _footer_recheck(doc, index, text, ledger):
    """시행번호에서 OCR 기호가 숫자를 가린 경우 그 쪽만 다른 배율로 읽는다."""
    pattern = re.compile(r'(시\s*행\s*)((?:산\s*림|녹\s*지)(?:\s*[가-힣]){0,5}?\s*과)\s*[-—–‐]\s*'
                         r'([\d ●○■□▪•＊*�×·]{3,16})(?=\s*(?:[(（]|접\s*수|$))', re.M)
    hit = pattern.search(text)
    if not hit:
        return text
    raw = compact(hit[3])
    if raw.isdigit() or not re.search(r'\d',raw):
        return text
    dept = compact(hit[2])
    pattern_no = ''.join(r'\d' if not c.isdigit() else c for c in raw)
    cache = getattr(doc, '_footer_rechecks', {})
    key = (index,dept,raw)
    if key not in cache:
        candidates = []
        if getattr(doc, 'suffix', '') == '.pdf':
            try:
                from . import readers
                if readers.ocr_available():
                    images = []
                    try:
                        for dpi in (180,240):
                            images.append(readers.render_page(doc.path, index, dpi))
                        for scan in readers.read_layout(images):
                            choices = set()
                            for line in scan.get('text','').splitlines():
                                match = re.search(r'시행([가-힣]{2,8}과)[-_—–‐](\d{2,8})(?!\d)',compact(line))
                                if (match and (match[1]==dept or _norm_dept(match[1],[dept])==dept)
                                        and re.fullmatch(pattern_no,match[2])):
                                    choices.add(match[2])
                            if len(choices)==1:
                                candidates.append(next(iter(choices)))
                    finally:
                        for image in images: image.close()
            except (OSError, RuntimeError, ImportError, ValueError, KeyError, AttributeError, IndexError):
                candidates = []
        cache[key] = candidates[0] if len(candidates)==2 and len(set(candidates))==1 else None
        doc._footer_rechecks = cache
    correct = cache[key]
    if correct:
        ledger.note(f'{doc.name} {index+1}쪽 시행번호 {dept}-{raw} → {dept}-{correct}. '
                    '같은 쪽을 180dpi와 240dpi로 다시 읽어 두 번호 및 기존 숫자 위치가 일치했습니다.', '판독')
        return text[:hit.start(3)] + correct + text[hit.end(3):]
    if not ledger.get('permitNo'):
        fact=ledger.fact('permitNo','벌채 허가(신고)번호')
        fact.need=f'{doc.name} {index+1}쪽 시행번호 ‘{dept}-{raw}’의 가려진 자리를 원본에서 확인하세요.'
        ledger.note(fact.need,'판독')
    # 읽힌 뒷자리만 번호인 것처럼 저장하는 것을 차단한다.
    return text[:hit.start()] + '시행 [번호 확인 필요] ' + text[hit.end():]


def read_permit(doc, ledger, target):
    """Felling permit/report acceptance letter.

    쪽마다 글자층과 판독(OCR) 결과 가운데 나은 쪽으로 먼저 읽고, 못 읽은 항목만 다른 쪽에서 채운다.
    """
    if getattr(doc, 'subtype', '') == 'holder_fragment':
        # 신고인 일부만 잘린 캡처는 공문번호·허가량 등 발급 근거가 될 수 없다.
        for i, t in enumerate(doc.all_page_texts()):
            holder = forest_tables.holder_text(t)
            if holder and compact(ledger.get('holder') or '') == holder:
                hits = [birth for ln in t.splitlines() if (birth := loose_birth(ln))]
                if len(hits) == 1 and not ledger.get('holderBirth'):
                    fact = ledger.put('holderBirth', hits[0][0], '신고인 생년월일',
                                      Source(doc.name, f'{i+1}쪽 성명 일치 · 생년월일', sha256=doc.sha256))
                    fact.need = SCAN_NEED
            elif holder:
                ledger.note(f'{doc.name}의 성명과 일치하는 신고인을 공문에서 확인해야 합니다.', '확인')
        return []
    primary = [_footer_recheck(doc,i,t,ledger) for i,t in enumerate(doc.all_page_texts())]
    pages = _read_permit_pass(doc, ledger, target, primary)
    alt = doc.alt_page_texts() if hasattr(doc, 'alt_page_texts') else []
    if any(alt):
        ledger.fill_only = True
        try:
            _read_permit_pass(doc, ledger, target, [_footer_recheck(doc,i,t,ledger) for i,t in enumerate(alt)])
        except Exception:
            pass
        finally:
            ledger.fill_only = False
    if getattr(doc, 'ocr_layout', None):
        forest_tables.permit_layout(doc, ledger, pages, DEPTS)
    return pages


def _read_permit_pass(doc, ledger, target, texts):
    name = doc.name
    pages_for_parcel = []
    multi = None
    pool = set(DEPTS)
    for t in texts:
        for d in re.findall(r'(산림[가-힣]{0,4}과|[가-힣]{2,4}녹지과)', re.sub(r'\s+', '', t)):
            if d in DEPTS or d.startswith('산림'):
                pool.add(d)
    for i, t in enumerate(texts):
        c = compact(t)
        src = lambda what: Source(name, '%d쪽 %s' % (i + 1, what), sha256=doc.sha256)
        # 합철된 군 단위 대행계약 안내의 이전 발신번호는 개별 공사의 허가번호가 아니다.
        if '산림사업관리업무대행' in c and '계약' in c and not re.search(r'벌채허가증|신고수리증', c):
            ledger.note(f'{name} {i+1}쪽 관리업무 대행계약은 현장별 허가번호 추출에서 제외했습니다.', '범위')
            continue
        if '공사계약서' in c and '계약번호' in c:
            match = re.search(r'R\d{2}TA\d{8}-\d{2}', c)
            if match:
                ledger.put('projectContract', match[0], '산림사업 공사계약번호', src('공사계약서 계약번호'))
            continue
        # 기간연기(연장)·변경 수리 공문: 번호·일자·기간을 따로 적어 두고, 작성할 때 최근 공문 기준으로 쓴다
        # 수리증 서식 쪽(신고인·산림소재지 칸이 있는 쪽)은 기간연기 수리증이라도 수리증으로 읽는다.
        # 알림 공문은 붙임 목록에 ‘신고수리증(기간연기) 1부’가 적혀 있어도 기간연기 공문으로 본다.
        form_page = bool(re.search(r'신고수리[증종]|허가증', c) and re.search(r'신고인|산림소재지|허가를받은자|성명', c))
        is_ext = bool(re.search(r'기간연기|기간연장|기간변경|연기신고|연장신고|변경신고수리', c)) and not form_page
        k_no, k_date = ('extPermitNo', 'extPermitDate') if is_ext else ('permitNo', 'permitDate')
        if is_ext:
            rngs = []
            tt_ = re.sub(r'(?<=\d)\s+(?=[.\d])', '', t)
            for m in re.finditer(r'(20\d\d)[.\-/년]\s*(\d{1,2})[.\-/월]\s*(\d{1,2})[.일]?\s*[~∼～\-—–]\s*(20\d\d)[.\-/년]\s*(\d{1,2})[.\-/월]\s*(\d{1,2})', tt_):
                a = '%s.%02d.%02d' % (m.group(1), int(m.group(2)), int(m.group(3)))
                b = '%s.%02d.%02d' % (m.group(4), int(m.group(5)), int(m.group(6)))
                if a <= b:
                    rngs.append((b, a))
            if not rngs and not ext_periods(t)[1]:
                # 스캔 판독이 흐린 표(‘2026.0421.’ ‘2026.06“30.’ ‘2026+04.21 .~2026.10.31’): 느슨한 날짜로 다시 읽는다
                loose = r'(20\d\d)\s*[.,+]\s*(\d{1,2})\s*(?:[.,*\'’`“”"+]\s*)?(\d{1,2})'
                toks = [(m.start(), m.end(), '%s.%02d.%02d' % (m.group(1), int(m.group(2)), int(m.group(3))))
                        for m in re.finditer(loose, t) if 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(3)) <= 31]
                pairs = []
                for (s1, e1, d1), (s2, _e2, d2) in zip(toks, toks[1:]):
                    if re.fullmatch(r'[\s.]*[~∼～\-—–][\s.]*', t[e1:s2]) and d1 <= d2:
                        pairs.append((d2, d1, s1))
                if pairs:
                    pairs.sort()
                    b, a, at = pairs[-1]
                    rngs.append((b, a))
                    alone = [d for _s, e_, d in toks if e_ <= at]
                    if len(alone) >= 2 and alone[-2] <= alone[-1] < b:
                        rngs.insert(0, (alone[-1], alone[-2]))        # 변경 기간 앞에 따로 적힌 날짜 두 개 = 당초 기간
                    ledger.note(f'{name} {i + 1}쪽 기간연기 수리내용의 날짜 판독이 흐려 느슨하게 읽었습니다(변경 {a} ~ {b}). 원본과 한 번 대조하세요.', '판독')
                    pm = re.search(r'\(\s*(20\d\d)\s*[.,]\s*(\d{1,2})\s*[.,*]\s*(\d{1,2})', t)
                    if pm and 1 <= int(pm.group(2)) <= 12 and 1 <= int(pm.group(3)) <= 31 and not ledger.get('extPermitDate'):
                        when = '%s.%02d.%02d' % (pm.group(1), int(pm.group(2)), int(pm.group(3)))
                        if a <= when <= b:
                            ledger.put('extPermitDate', when.replace('.', '-'), '기간연기 수리 일자', src('시행일(괄호 안 날짜, 흐린 판독)'))
            if rngs:
                rngs.sort()
                b, a = rngs[-1]                                   # 끝나는 날이 가장 늦은 기간이 ‘변경’ 기간
                ledger.put('extPeriod', f'{a} ~ {b}', '변경된 허가기간', src('기간연기 수리내용(변경)'))
                if len(rngs) > 1 and rngs[0] != rngs[-1]:
                    ledger.put('extPeriodBefore', f'{rngs[0][1]} ~ {rngs[0][0]}', '당초 허가기간', src('기간연기 수리내용(당초)'))
            m = re.search(r'연기사유\s*([^\n]{4,60})', t)
            if m:
                ledger.put('extReason', m.group(1).strip(), '기간연기 사유', src('연기사유'))
        # ‘최초 사업기간 / 연기 기간’을 줄로 적은 공문·수리증(판독이 흐린 날짜 포함)
        first_, changed_ = ext_periods(t)
        if changed_ and not ledger.get('extPeriod'):
            start_ = changed_[0] or (first_[0] if first_ and first_[0] else None)
            if start_ and start_ <= changed_[1]:
                ledger.put('extPeriod', f'{start_} ~ {changed_[1]}', '변경된 허가기간', src('연기 기간'))
                if not changed_[0]:
                    ledger.note(f'{name} {i + 1}쪽 연기 기간의 시작일 판독이 흐려 끝나는 날({changed_[1]})만 확정했습니다. 원본과 한 번 대조하세요.', '판독')
        if first_ and first_[0] and not ledger.get('extPeriodBefore') and (changed_ or is_ext):
            ledger.put('extPeriodBefore', f'{first_[0]} ~ {first_[1]}', '당초 허가기간', src('최초 사업기간'))
        # authority (자치단체/국유림관리소)
        hit_auth = None
        for m in re.finditer(r'([가-힣]{2,4}(?:군|시))(?:청|수귀하|장귀하|수$)', c):
            g = m.group(1)
            for k in range(len(g), 1, -1):            # 판독 잡음이 앞에 붙어도(‘쯔임실군청’) 뒤쪽 시·군 이름을 찾는다
                if g[-k:] in SIGUN:
                    hit_auth = g[-k:]
                    break
            if hit_auth:
                ledger.put('authority', hit_auth, '자치단체/국유림관리소', src('발신기관'))
                break
        m = re.search(r'([가-힣]{1,3}국유림관리소)', c)
        if m:
            ledger.put('authority', m.group(1), '자치단체/국유림관리소', src('발신기관'))
        # 4.0.5: 전자문서 ‘문서관리카드 산림녹지과-15249 1/2’ = 이 공문 자체의 문서번호(쪽 표시 1/2는 뺀다)
        mc = re.search(r'문서관리카드(산림[가-힣]{1,4}과|[가-힣]{2,4}녹지과)[-_—–‐](\d{3,7})/\d', c)
        if mc and not is_ext and not ledger.get('cardNo405'):
            full = mc.group(2)
            ledger.put('cardNo405', f'{mc.group(1)}-{full[:-1] if len(full) >= 4 else full}', '공문 문서관리카드 번호',
                       src('문서관리카드 번호'))
        # document number: 시행 산림녹지과-3561 (판독이 흐려도 부서명+앞 숫자까지)
        got = False
        for m in re.finditer(r'(?:시행)?(산림[가-힣]{1,4}과|[가-힣]{2,6}과)[-—–‐](\w{2,6})', c):
            dept, no = m.group(1), m.group(2)
            if not dept.startswith('산림') and '녹지' not in dept:
                continue
            if not dept.startswith('산림') and '산림' in dept:
                # ‘카드산림녹지과-152491’처럼 앞에 다른 글자가 붙은 판독은 시행번호가 아닐 수 있어 쓰지 않는다
                ledger.note(f'{name} {i + 1}쪽 ‘{dept}-{no}’는 부서명 앞에 다른 글자가 붙어 시행번호로 쓰지 않았습니다.', '판독')
                continue
            if dept not in pool:
                # ‘시험산뢰녹지과-9417’처럼 부서명 글자가 흐리게 판독된 경우: 이 서류들에 나온 부서명과 거의 같으면 그 이름으로 적는다
                fixed = _norm_dept(dept, pool)
                if fixed:
                    ledger.note(f'{name} {i + 1}쪽 시행번호가 ‘{dept}-{no}’로 판독돼 부서명을 ‘{fixed}’로 바로잡았습니다. 원본과 한 번 대조하세요.', '판독')
                    dept = fixed
            lead = re.match(r'\d+', no)
            if re.fullmatch(r'\d{2,6}', no):
                ledger.put(k_no, f'{dept}-{no}', '벌채 허가(신고)번호' if not is_ext else '기간연기 수리 공문 번호', src('시행번호'))
                got = True
            elif lead and len(lead.group(0)) >= 3:
                ledger.put(k_no, f'{dept}-{lead.group(0)}', '벌채 허가(신고)번호' if not is_ext else '기간연기 수리 공문 번호', src(f'시행번호(판독 ‘{dept}-{no}’의 앞 숫자)'))
                ledger.note(f'공문 시행번호 판독 ‘{dept}-{no}’에서 부서명과 앞 숫자 ‘{dept}-{lead.group(0)}’만 적었습니다.', '판독')
                got = True
            elif is_ext:
                ledger.note(f'기간연기 공문 시행번호 판독 불확실: {name} {i + 1}쪽 ‘{dept}-{no}’', '판독')
            else:
                f = ledger.fact('permitNo', '벌채 허가(신고)번호')
                f.need = f'{name} {i + 1}쪽 시행번호가 ‘{dept}-{no}’로 판독돼 숫자를 확정하지 못했습니다. 원본 공문의 시행번호를 확인하세요.'
                ledger.note(f'공문 시행번호 판독 불확실: {name} {i + 1}쪽 ‘{dept}-{no}’', '판독')
        if not got and not ledger.get(k_no):
            # ‘시행 산림과73 (2026. 7. 3.)’처럼 줄표가 판독되지 않은 시행번호
            m = re.search(r'시행(산림[가-힣]{0,4}과|[가-힣]{2,4}녹지과)(\d{2,6})(?=\(?20\d\d|[^\d]|$)', c)
            if m and (m.group(1) in pool or m.group(1).startswith('산림')):
                ledger.put(k_no, f'{m.group(1)}-{m.group(2)}', '벌채 허가(신고)번호' if not is_ext else '기간연기 수리 공문 번호', src('시행번호(줄표 없이 판독)'))
                ledger.note(f'{name} {i + 1}쪽 시행번호가 줄표 없이 ‘{m.group(1)}{m.group(2)}’로 판독돼 ‘{m.group(1)}-{m.group(2)}’로 적었습니다. 원본과 한 번 대조하세요.', '판독')
                got = True
        if not got and not ledger.get(k_no):
            fz = fuzzy_permit_no(t, texts)
            if fz:
                ledger.put(k_no, fz[0], '벌채 허가(신고)번호' if not is_ext else '기간연기 수리 공문 번호', src(f'시행번호(흐린 판독 ‘{fz[1]}’ 보정)'))
                ledger.note(f'공문 시행번호가 ‘{fz[1]}’처럼 흐리게 판독돼 ‘{fz[0]}’로 적었습니다. 원본과 한 번 대조하세요.', '판독')
        # 신고인 생년월일(주민번호 앞자리): 610916 — 1******
        m = re.search(r'(?<!\d)(\d{6})\s*[^\d\s]{1,2}\s*([1-8])\s*[*＊xX]', t) or \
            re.search(r'(?<!\d)(\d{2}[01]\d[0-3]\d)\s*[-—–~ㅡ一_.]{0,2}\s*([1-4])\s*[*＊xX×·•ㆍ‥…]{3,}', t)
        if m and re.search(r'신고인|허가를받은자|성명|주민', c):
            ledger.put('delegatorBirth6', (m.group(1), m.group(2)), '위임인 생년월일(앞자리)', src('신고인 주민번호 앞자리'))
        # 시행 date on the letter: '시행 ... 2026 3 10'
        m = re.search(r'시[행험헹](?!\s*(?:규칙|령|일|세칙))[^\n]{0,40}?(20\d\d)[\s.,]+(\d{1,2})[\s.,]+(\d{1,2})', t.replace('\n', ' '))
        if m:
            ledger.put(k_date, date_iso(*m.groups()), '허가(신고) 일자' if not is_ext else '기간연기 수리 일자', src('시행일'))
        # 공문 본문의 산림사업 신고내역은 별지 수리증과 달리 수량·기간·재적 순이다.
        if '산림사업신고내역' in c and '수량(본)사업기간재적' in c and not is_ext:
            table = c.split('산림사업신고내역', 1)[1].split('붙임', 1)[0]
            rows = re.findall(
                r'(모두베기|솎아베기|골라베기)(\d+(?:\.\d+)?)([가-힣]{2,10}?)(?:\3)?'
                r'([\d,]+?)(20\d\d\.\d{1,2}\.\d{1,2})\.?[~∼～](20\d\d\.\d{1,2}\.\d{1,2})\.?'
                r'[가-힣]*(\d+\.\d+)', table)
            if len(rows) == 1 and len(re.findall('모두베기|솎아베기|골라베기', table)) == 1:
                work, ha, species_name, count, start, end, volume = rows[0]      # 모듈 species와 이름이 겹치지 않게 한다
                count = count.replace(',', '')
                start, end = (date_iso(*d.split('.')).replace('-', '.') for d in (start, end))
                if count.isdigit() and int(count) > 0 and start <= end:
                    source = src('산림사업 신고내역')
                    ledger.put('workType', work, '작업종', source)
                    ledger.put('permitPeriod', f'{start}~{end}', '허가기간', source)
                    ledger.put('acceptCount', int(count), '수리 본수', source)
                    ledger.put('acceptAreaHa', float(ha), '수리 면적(ha)', source)
                    ledger.put('acceptVolume', float(volume), '수리 재적(㎥)', source)
                    ledger.put('acceptSpeciesNames', [species_name], '수리 수종명', source)
        # 신고수리증 body
        if form_page:
            pages_for_parcel.append(i)
            # 서식 머리의 ‘<개정 2018. 12. 27.>’은 사업기간이 아니다. 그 줄은 빼고, ‘시작 ~ 끝’으로 이어진 날짜를 먼저 찾는다.
            body = '\n'.join(ln for ln in t.split('\n') if not re.search(r'개\s*정|별\s*지|서\s*식', ln))
            span = re.search(r'(20\d\d)\.\s*(\d{1,2})\.\s*(\d{1,2})\.?\s*[~∼～]\s*(20\d\d)\.\s*(\d{1,2})\.\s*(\d{1,2})', body)
            dates = [span.groups()[:3], span.groups()[3:]] if span else re.findall(r'(20\d\d)\.\s*(\d{1,2})\.\s*(\d{1,2})\.?', body)
            if len(dates) >= 2:
                a, b = sorted(dates[:2], key=lambda d: (int(d[0]), int(d[1]), int(d[2])))
                ledger.put('permitPeriod', '%s.%02d.%02d~%s.%02d.%02d' % (a[0], int(a[1]), int(a[2]), b[0], int(b[1]), int(b[2])),
                           '허가기간', src('신고내용 기간'))
            m = re.search(r'(20\d\d)년\s*(\d{1,2})월\s*(\d{1,2})일', t)
            if m:
                ledger.put('permitDate', date_iso(*m.groups()), '허가(신고) 일자', src('수리일'))
            m = re.search(r'성명([가-힣]{2,4})(?:주민|생년)', c) or re.search(r'신고인성명([가-힣]{2,4})(?![가-힣])', c) \
                or re.search(r'성명[:：|ㅣ]?([가-힣]{2,4}?)(?=주민|생년|신고인|주소|산림소재지|\d|$)', c)
            if m and m.group(1) not in ('주소', '신고인', '생년월일', '법인명', '명칭'):
                ledger.put('holder', m.group(1), '수허가자 또는 매수자', src('신고인 성명'))
            elif not ledger.get('holder'):
                person = forest_tables.holder_text(t)
                if person:
                    ledger.put('holder', person, '수허가자 또는 매수자', src('신고인 성명'))
                else:
                    # ‘성명’이 ‘성업’처럼 흐리게 판독된 줄: ‘신고인’ 바로 아래 줄일 때만 이름으로 읽고 대조 표시를 남긴다
                    ls_ = [x.strip() for x in t.split('\n')]
                    for k_, ln in enumerate(ls_[:-1]):
                        if compact(ln) != '신고인':
                            continue
                        mm = re.fullmatch(r'성\s*[명업영멍]\s*[:：|ㅣ]?\s*([가-힣](?:\s?[가-힣]){1,3})', ls_[k_ + 1])
                        if mm:
                            fh = ledger.put('holder', compact(mm.group(1)), '수허가자 또는 매수자', src('신고인 성명(글자가 흐리게 판독된 줄)'))
                            if fh.value == compact(mm.group(1)):
                                fh.need = SCAN_NEED
                        break
            # 신고인(=수허가자)의 생년월일·주소: 위임장의 위임인 칸에 그대로 쓴다
            m = re.search(r'생\s*년\s*월\s*일\s*[:：|ㅣ]?\s*((?:19|20)\d\d)\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})', t)
            if m and 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(3)) <= 31:
                ledger.put('holderBirth', '%s.%02d.%02d' % (m.group(1), int(m.group(2)), int(m.group(3))), '신고인 생년월일', src('신고인 생년월일'))
            lines_ = [x.strip() for x in t.split('\n')]
            if not ledger.get('holderBirth') and not ledger.get('delegatorBirth6'):
                # ‘생년월일’ 글자가 흐리게 판독됐거나 주민번호 앞자리(여섯 자리)만 적힌 줄
                hits = [lb for lb in (loose_birth(ln) for ln in lines_) if lb]
                if not hits:
                    # 앞 글자가 전혀 다르게 판독된 줄: 쪽 전체에서 그런 줄이 하나뿐일 때만 쓴다
                    hits = [lb for lb in (loose_birth(ln, any_label=True) for ln in lines_) if lb]
                    hits = hits if len({h[0] for h in hits}) == 1 else []
                if hits:
                    fb = ledger.put('holderBirth', hits[0][0], '신고인 생년월일', src('신고인 생년월일(글자가 흐리게 판독된 줄)'))
                    if fb.value == hits[0][0]:
                        fb.need = SCAN_NEED
            cands = []
            for k_, ln in enumerate(lines_):
                mm = re.search(r'주\s*소\s*[:：|ㅣlI]?\s*(.*)$', ln)
                if not mm:
                    continue
                rest = mm.group(1).strip()
                if rest:
                    cands.append(rest)
                if len(rest) < 12:          # 표 칸이 줄로 나뉘어 판독되면(Windows 글자 읽기) 주소가 다음 줄에 온다
                    for n_ in (1, 2):
                        if k_ + n_ < len(lines_):
                            cands.append(' '.join([rest] + lines_[k_ + 1:k_ + 1 + n_]).strip())
            for ad in cands:
                ad = re.sub(r'\s+', ' ', ad).strip(' .,|')
                ad = re.sub(r'\s*(생년월일|성명|전화|연락처).*$', '', ad)
                m2 = re.match(r'((?:[가-힣]{2,8}(?:도|시)\s+)?[가-힣]{1,6}(?:시|군|구)\s+[가-힣0-9]{1,8}(?:읍|면|동|로|길|가)\b[^\n]{0,40}?\d+(?:-\d+)?(?:\s*,\s*(?:[가-힣\d]{1,8}동\s*)?\d{1,5}\s*호)?)', ad)
                if m2:
                    ledger.put('holderAddress', m2.group(1).strip(), '신고인 주소', src('신고인 주소'))
                    break
                pa = person_address(ad)
                if pa:
                    ledger.put('holderAddress', pa, '신고인 주소', src('신고인 주소'))
                    break
            m = re.search(r'(모두베기|골라베기|솎아베기|모수작업|왜림작업|수익간벌|위생간벌|택벌|개벌|대상지벌채)', c)
            if m and not ledger.get('workType'):
                ledger.put('workType', m.group(1), '작업종', src('벌채종(작업종)'))
            # 수종명: 수량 숫자와 떨어져 판독돼도 수리증에 적힌 수종을 순서대로 모은다
            seen_sp = []
            for w in re.findall(r'(기타활엽수|기타침엽수|리기다소나무|소나무|곰솔|해송|잣나무|낙엽송|편백|삼나무|굴참(?:나무)?|상수리(?:나무)?|신갈(?:나무)?|졸참(?:나무)?|갈참(?:나무)?|떡갈(?:나무)?|참나무(?:류)?|아까시(?:나무)?|밤나무|백합나무|자작나무|오리나무|물푸레(?:나무)?)', re.sub(r'(?<=[가-힣])[ \t\u3000]+(?=[가-힣])', '', t)):
                nm = species.ALIASES.get(w, w) if w not in ('소나무',) else w
                if nm not in seen_sp:
                    seen_sp.append(nm)
            if seen_sp:
                ledger.put('acceptSpeciesNames', seen_sp, '수리증 수종명', src('수종'))
            for p in parcel.find_all(t):
                ledger.put('siteParcelPermit', p.display(), '산림소재지(허가서)', src('산림소재지'))
                break
            tt = re.sub(r'(\d)\.\s+(\d)', r'\1.\2', t)
            for sp_name, vol, cnt in re.findall(r'([가-힣]{2,6})\s+(' + NUM + r')\s+(\d[\d ,]*\d|\d)\s*\n', tt + '\n'):
                if sp_name in ('계', '합계'):
                    continue
                ledger.put('permitSpecies.' + sp_name, (num(vol), num(cnt.replace(' ', ''))), f'허가 수종 {sp_name}', src('수종별 수량'))
            # 수리(허가)된 면적·재적·본수: 기초자료(신청)보다 우선
            tn = re.sub(r'(\d)\s*,\s*(\d{3})(?!\d)', r'\1,\2', t)
            tn = re.sub(r'(?<=\d\.)[Oo](?=\s*ha)', '0', tn)
            has = [num(x) for x in re.findall(r'(\d+\.\d+)\s*ha', tn)]
            tn = re.sub(r'(\d+)\.\s+(\d{2})(?!\d)', r'\1.\2', tn)
            mt = re.search(r'(?<![가-힣])(?:합계|총계|계)\s*(\d[\d,]*\.\d+)\s+(\d{1,3}(?:,\d{3})+|\d{1,6})(?![\d.])', tn)
            mv = mt or re.search(r'(?<![가-힣])(?:합계|총계|계)\s*(\d[\d,]*\.\d+)(?!\d|\s*ha)', tn)
            vol = num(mv.group(1)) if mv else None
            subs = set(re.findall(r'\(\s*\d+\s*-\s*\d+\s*[-—–]\s*\d+\s*\)', tn))
            if len(subs) > 1:
                ledger.put('acceptMultiCompartment', len(subs), '수리증 소반 수', src('소반 표시'))
            ints = [num(x) for x in re.findall(r'(?<![\d.])(\d{1,3}(?:,\d{3})+|\d{2,5})(?![\d.])', tn)]
            sp_rows = []
            for line in tn.split('\n'):
                mm = re.match(r'\s*([가-힣]{2,6})\s+(\d+\.\d+)(?:\s+(\d[\d,]*))?\s*$', line)
                if mm and mm.group(1) not in ('계', '합계', '벌채', '조림', '숲가꾸기', '수량', '면적'):
                    sp_rows.append([mm.group(1), num(mm.group(2)), num(mm.group(3)) if mm.group(3) else None])
            loose = [num(x) for x in re.findall(r'^\s*(\d+\.\d+)\s+(\d[\d,]*)\s*$', tn, re.M)]
            if vol and sp_rows:
                tot = sum(r[1] for r in sp_rows)
                if abs(tot - vol) > 0.05:      # 수종명이 떨어진 행(예: ‘12.44 314’ … ‘기타활엽수’)
                    for line in tn.split('\n'):
                        mm = re.match(r'\s*(\d+\.\d+)\s+(\d[\d,]*)\s*$', line)
                        if mm and abs(tot + num(mm.group(1)) - vol) < 0.05:
                            nm = '기타활엽수' if '기타활엽수' in tn else ('기타침엽수' if '기타침엽수' in tn else '기타')
                            sp_rows.append([nm, num(mm.group(1)), num(mm.group(2))])
                            break
            # 수리증의 첫 ha 값이 신고(벌채) 면적: 산77 1.10·산79 2.80·산79-1 1.65·산121 4.80 모두 실제 제출본과 일치
            # (뒤에 ‘벌채면적’ 글자 옆에 판독되는 값은 경영계획구 면적)
            area = has[0] if has else None
            # 산림경영계획 산림사업 신고수리증: ‘사업면적 5.90ha  벌채면적 4.81ha’ → 벌채면적이 수리 면적
            mb = re.search(r'벌\s*채\s*면\s*적[^\d\n]{0,30}(\d{1,3})\s?\.\s?(\d{1,2})', t)
            if mb and re.search(r'사\s*업\s*면\s*적', t):
                area = num(f'{mb.group(1)}.{mb.group(2)}')
            count = num(mt.group(2)) if mt else None
            # 본수와 재적이 한 묶음으로 명시된 수리증. 품목별 수량을 전체로 오인하지 않는다.
            units = r'(?:㎥|m[³3』,])'
            pairs = re.findall(r'(\d[\d,]*\.\d+)\s*' + units + r'\s*[(（]?\s*([\d,]+)\s*본', tn)
            pairs.extend((v, n) for n, v in re.findall(r'(\d[\d,]*)\s*본\s*[,·]?\s*(\d[\d,]*\.\d+)\s*' + units, tn))
            if len(pairs) == 1 and not mt:
                vol, count = map(num, pairs[0])
            design_area = ledger.get('fellingAreaHa')
            if design_area and design_area in has and len(set(has)) > 1 and not mb:
                area = design_area
            known = [r[2] for r in sp_rows if r[2]]
            # 수리증에 잡힌 주소·연도·잔존본수를 표본 추정치에 근접한다는 이유로
            # 벌채 본수로 채택하지 않는다. 총재적과 대조되는 수종별 상세표만 합산한다.
            if (not count and vol and sp_rows and len(known) == len(sp_rows)
                    and abs(sum(r[1] for r in sp_rows) - vol) < .005
                    and all(re.search(r'나무|소나무|엽수|낙엽송|잣송|상수리|신갈|리기다|편백|해송|곰솔', r[0]) for r in sp_rows)):
                count = sum(known)
            if has:
                ledger.put('acceptAreaCandidates', sorted(set(has)), '수리증에 적힌 ha 값들', src('면적 표기'))
            # 소반이 여러 개인 수리증: 소반별 재적·본수를 기초자료와 맞춰 보도록 숫자를 모아 둔다
            decs = [num(x) for x in re.findall(r'(?<![\d,])(?<!\d\.)(\d{1,4}\.\d{1,2})(?![\d.])', tn)]
            decs = [x for x in decs if x not in has]
            comp_ints = [num(x) for x in re.findall(r'(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d{2,6})(?![\d.,])', tn)]
            if decs or comp_ints:
                ledger.put('acceptNumbers', dict(decimals=decs, ints=comp_ints, labels=sorted({re.sub(r'[\s()]', '', x).replace('—', '-').replace('–', '-') for x in subs})),
                           '수리증에 적힌 수량 숫자', src('신고내용 표'))
            if area:
                ledger.put('acceptAreaHa', area, '수리 면적(ha)', src('신고(허가) 면적'))
            if vol:
                ledger.put('acceptVolume', vol, '수리 재적(㎥)', src('신청수량 계'))
            if count:
                ledger.put('acceptCount', count, '수리 본수', src('본수 계'))
            if sp_rows:
                ledger.put('acceptSpeciesRows', sp_rows, '수리 수종별', src('수종별 수량'))
        m = re.search(r'수신\s*([가-힣]{2,4})\s*귀', t.replace('\n', ' '))
        if m:
            ledger.put('holder', m.group(1).strip(), '수허가자 또는 매수자', src('수신'))
        m = re.search(r'제목[^\n]*\(([^)]*산\s*\d[^)]*)\)', t)
        if m:
            lots = re.findall(r'산\s*\d+(?:\s*-\s*\d+)?', m.group(1))
            if len(lots) > 1:
                multi = (i, [compact(x) for x in lots])
                ledger.put('permitMultiParcel', multi[1], '공문 합철 필지', src('제목'))
    if multi:
        ledger.note(f'{name} {multi[0] + 1}쪽 제목에 여러 필지({", ".join(multi[1])})가 함께 있습니다. '
                    f'이번 필지는 {", ".join(str(k + 1) for k in pages_for_parcel) or "해당"}쪽 신고수리증으로 확인했습니다.', '다필지')
    return pages_for_parcel


# ---------------------------------------------------------------- design (기초자료·사업계획·조사서)
def _cols(header_runs, names):
    out = {}
    for key, pat in names:
        for r in header_runs:
            if re.search(pat, compact(r[4])):
                out[key] = (r[0] + r[2]) / 2
                break
    return out


def _numbers(line):
    return [(r, num(r[4])) for r in line['runs'] if re.fullmatch(NUM, r[4].replace(' ', ''))]


def read_design(doc, ledger):
    """Felling survey documents.  Returns measurement rows found in the per-species tables."""
    name = doc.name
    measurement = []          # dicts species, dbh, height, count, unitVol, vol, page
    per_species_total = {}
    if hasattr(doc, 'run_ocr'):
        doc.run_ocr()
    texts = doc.all_page_texts() if hasattr(doc, 'all_page_texts') else [p['text'] for p in doc.pages]
    if getattr(doc, 'group', '') == 'design':
        permits = [t if re.search(r'신고수리증|입목벌채허가증', compact(t)) else '' for t in texts]
        if any(permits):
            _read_permit_pass(doc, ledger, None, permits)
    for i, page in enumerate(doc.pages):
        c = compact(texts[i])
        src = lambda what: Source(name, '%d쪽 %s' % (i + 1, what), sha256=doc.sha256)
        if re.search(r'산림사업신고서|벌채예정수량조사서|벌채허가신청서', c):
            holder = forest_tables.holder_text(texts[i])
            if holder:
                ledger.put('holder', holder, '수허가자 또는 매수자', src('신고인·신청인 성명'))
        forest_tables.read_totals(page, i, doc, ledger)
        if not page['lines'] or len(compact(page['text'])) < 30:
            for scan in forest_tables.ocr_pages(doc, i):
                forest_tables.read_totals(scan, i, doc, ledger)
        if '산림사업신고서' in c or '산림경영계획산림사업신고서' in c:
            m = re.search(r'신고인성명([가-힣]{2,4})주민', c) or re.search(r'신청인:([가-힣]{2,4})', c)
            if m:
                ledger.put('holder', m.group(1), '수허가자 또는 매수자', src('신고인'))
            m = re.search(r'벌채면적(' + NUM + r')ha', c)
            if m:
                ledger.put('fellingAreaHa', num(m.group(1)), '벌채면적(ha)', src('벌채면적'))
            m = re.search(r'사업면적(' + NUM + r')ha', c)
            if m:
                ledger.put('projectAreaHa', num(m.group(1)), '사업면적(ha)', src('사업면적'))
            m = re.search(r'(' + NUM + r')㎥(' + NUM + r')본', c)
            if m and (',' in m.group(2) or len(m.group(2).split('.')[0]) < 8):    # 쉼표 없이 8자리 이상은 여러 칸이 붙은 값
                ledger.put('fellingVolume', num(m.group(1)), '벌채재적(㎥)', src('신청수량 계'))
                ledger.put('fellingCount', num(m.group(2)), '벌채 본수', src('신청수량 계'))
            for m in re.finditer(r'([가-힣]{2,3}(?:군|시))(?:수|장)귀하', c):
                if m.group(1) in SIGUN:
                    ledger.put('authority', m.group(1), '자치단체/국유림관리소', src('수신'))
                    break
        if '벌채예정수량조사서' in c and '수종별' not in c:
            _read_felling_survey(page, i, doc, ledger)
        if '수종별벌채예정수량조사결과서' in c:
            rows, total, meta = _read_species_table(page)
            sp = meta.get('species')
            if sp and rows:
                for r in rows:
                    r['page'] = i + 1
                    r['speciesRaw'] = sp
                measurement.extend(rows)
                per_species_total[sp] = total
                if meta.get('plotHa'):
                    ledger.put('plotAreaM2', round(meta['plotHa'] * 10000, 6), '표준지면적(㎡)', src('조사면적'))
                if meta.get('projectHa'):
                    ledger.put('surveyAreaHa', meta['projectHa'], '전체 면적(ha)', src('사업면적'))
                if meta.get('workType'):
                    ledger.put('workType', meta['workType'], '작업종', src('작업종'))
                if total:
                    cnt = sum(r['count'] for r in rows)
                    vol = round(sum(r['vol'] for r in rows), 4)
                    if total.get('count') is not None and abs(cnt - total['count']) > 1e-6:
                        ledger.note(f'{name} {i + 1}쪽 {sp} 본수 합계 {cnt:g}가 계 {total["count"]:g}와 다릅니다.', '검산')
                    if total.get('vol') is not None and abs(vol - total['vol']) > 0.0005:
                        ledger.note(f'{name} {i + 1}쪽 {sp} 재적 합계 {vol}가 계 {total["vol"]}와 다릅니다.', '검산')
        if '매목조사야장' in c:
            m = re.search(r'계((?:\s*\d+){2,8})', page['text'].replace('\n', ' '))
            if m:
                counts = [int(x) for x in m.group(1).split()]
                ledger.put('tally.%d' % (i + 1), sum(counts), '매목조사야장 본수', src('계'))
    if not measurement:
        # 4.0.1: 스캔한 ‘벌채예정수량조사서’ 수종별 표(전체 본수)를 수량표 측정행으로 읽는다
        try:
            from . import survey40
            measurement.extend(survey40.read(doc, ledger))
        except Exception as exc:  # noqa: BLE001
            ledger.note(f'{name}: 벌채예정수량조사서 표를 읽는 중 오류가 있어 건너뛰었습니다({type(exc).__name__}).', '판독')
    if not measurement:
        # 4.0.15: 표준지 재적 조사(산림조합)·줄 판독이 안 된 벌채예정수량조사서를 낱말 위치로 읽는다
        try:
            from . import stand415
            measurement.extend(stand415.read(doc, ledger))
        except Exception as exc:  # noqa: BLE001
            ledger.note(f'{name}: 재적 표를 낱말 위치로 읽는 중 오류가 있어 건너뛰었습니다({type(exc).__name__}).', '판독')
    for p in parcel.find_all('\n'.join(texts)):
        ledger.put('siteParcelDesign', p.display(), '산림소재지(기초자료)', Source(name, '본문', sha256=doc.sha256))
        break
    return measurement, per_species_total


def _read_felling_survey(page, i, doc, ledger):
    name = doc.name
    src = lambda what: Source(name, '%d쪽 벌채예정수량조사서 %s' % (i + 1, what), sha256=doc.sha256)
    lines = page['lines']
    # 작성자 line of the felling survey (a different document from the collection survey)
    for l in lines:
        t = compact(l['text'])
        if t.startswith('1.작성자'):
            ledger.put('fellingSurveyAuthor', l['text'].split(':', 1)[-1].strip(), '벌채예정수량조사서 작성자', src('작성자'))
    # 벌채목적 mark: a '○' run under one of the purpose headings
    heads = None
    for l in lines:
        if '수확벌채' in compact(l['text']):
            heads = [(compact(r[4]), (r[0] + r[2]) / 2) for r in l['runs']]
            mark_line = next((m for m in lines if m['mid'] > l['mid'] and m['mid'] - l['mid'] < 40 and '○' in m['text']), None)
            if mark_line:
                run = next(r for r in mark_line['runs'] if '○' in r[4])
                x = (run[0] + run[2]) / 2
                label, _ = min(heads, key=lambda h: abs(h[1] - x))
                extra = re.sub(r'[○()]', '', run[4]).strip()
                ledger.put('surveyPurposeMark', label + (f'({extra})' if extra else ''), '기초자료 벌채목적 표시', src('벌채목적 ○ 위치'))
            break
    # general table: the data row holding 소재지 ... 재적
    for idx, l in enumerate(lines):
        nums = _numbers(l)
        if len(nums) >= 7 and re.search(r'(?:산|리|동)\d', compact(l['text'])):
            vals = [v for _, v in nums]
            # area, dbh, height, ha count, total count, ha volume, total volume
            tail = vals[-7:]
            keys = ('surveyAreaHaGeneral', 'avgDbh', 'avgHeight', 'countPerHa', 'fellingCount', 'volumePerHa', 'fellingVolume')
            labels = ('면적(ha)', '평균가슴높이지름(㎝)', '평균수고(m)', 'ha당 본수', '벌채 본수', 'ha당 재적(㎥)', '벌채재적(㎥)')
            for k, lab, v in zip(keys, labels, tail):
                ledger.put(k, v, lab, src('일반현황'))
            jm = re.search(r'산\d+(?:-\d+)?(임|전|답|대)', compact(l['text']))
            if jm:
                ledger.put('jimok', jm.group(1), '지목', src('지번'))
            # age written above/below the row (avg) and range
            near = [m for m in lines if abs(m['mid'] - l['mid']) < 16 and m is not l]
            age = next((compact(m['text']) for m in near if re.fullmatch(r'\d{1,3}', compact(m['text']))), None)
            rng = next((compact(m['text']) for m in near if re.fullmatch(r'\d{1,3}[-~]\d{1,3}', compact(m['text']))), None)
            if age or rng:
                ledger.put('ageText', f'{age or ""}/{(rng or "").replace("-", "~")}'.strip('/'), '임령', src('수령'))
            break
    # felling rows per species (나. 벌채예정수량)
    rows = []
    for l in lines:
        first = l['runs'][0][4] if l['runs'] else ''
        nums = _numbers(l)
        if re.fullmatch(r'[가-힣]{2,6}', compact(first)) and species.canonical(compact(first))[0] and not re.search(r'산\d', compact(l['text'])) and len(nums) >= 4:
            vals = [v for _, v in nums]
            rows.append(dict(species=compact(first), count=vals[0], volume=vals[1]))
    if rows:
        ledger.put('fellingSpeciesRows', rows, '벌채예정 수종별', src('나. 벌채예정수량'))
    for l in lines:
        if compact(l['text']).startswith('계') and len(_numbers(l)) >= 5:
            vals = [v for _, v in _numbers(l)]
            ledger.put('fellingAreaHa', vals[0], '벌채면적(ha)', src('계'))
            ledger.put('fellingCount', vals[1], '벌채 본수', src('계'))
            ledger.put('fellingVolume', vals[2], '벌채재적(㎥)', src('계'))
            ledger.put('collectAreaHaFelling', vals[3], '벌채예정 수집면적(ha)', src('계'))
            break
    for l in lines:
        t = compact(l['text'])
        if t in ('모두베기', '골라베기', '솎아베기', '모수작업', '왜림작업', '대상벌채', '수익간벌'):
            ledger.put('workType', t, '작업종', src('작업종'))


def _read_species_table(page):
    meta = {}
    lines = page['lines']
    header = None
    for l in lines:
        t = compact(l['text'])
        m = re.search(r'수종:([가-힣]{2,8})', t)
        if m and 'species' not in meta:
            meta['species'] = m.group(1)
        m = re.search(r'조사면적:(' + NUM + r')ha', t)
        if m:
            meta['plotHa'] = num(m.group(1))
        m = re.search(r'사업면적:(' + NUM + r')ha', t)
        if m:
            meta['projectHa'] = num(m.group(1))
        m = re.search(r'작업종:([가-힣]{2,6})', t)
        if m:
            meta['workType'] = m.group(1)
        if '경급' in t and '수고' in t and '본수' in t:
            header = l
    if not header:
        return [], None, meta
    cols = _cols(header['runs'], [('dbh', r'경급'), ('height', r'수고'), ('count', r'^본수'), ('unit', r'단재적'), ('vol', r'^재적')])
    if len(cols) < 5:
        return [], None, meta
    rows = []
    total = None
    for l in lines:
        if l['mid'] <= header['mid']:
            continue
        nums = _numbers(l)
        first = compact(l['text'])
        if first.startswith('계'):
            vals = {}
            for r, v in nums:
                x = (r[0] + r[2]) / 2
                key = min(cols, key=lambda k: abs(cols[k] - x))
                if abs(cols[key] - x) < 25 and key not in vals:
                    vals[key] = v
            total = dict(count=vals.get('count'), vol=vals.get('vol'))
            break
        if len(nums) < 5:
            continue
        vals = {}
        for r, v in nums:
            x = (r[0] + r[2]) / 2
            key = min(cols, key=lambda k: abs(cols[k] - x))
            if abs(cols[key] - x) < 25 and key not in vals:
                vals[key] = v
        if all(k in vals for k in ('dbh', 'height', 'count', 'unit', 'vol')) and vals['count'] > 0:
            rows.append(dict(dbh=vals['dbh'], height=vals['height'], count=vals['count'], unitVol=vals['unit'], vol=vals['vol']))
    return rows, total, meta


# ---------------------------------------------------------------- design workbook (산림경영계획서 엑셀: 산림조사야장·재적조서)
def comp_label(text):
    """‘재적조서(1-0-2-0)’ → ‘1-0-2’ (임반-보조임반-소반, 끝의 보조소반 0은 뗀다)."""
    m = re.search(r'(\d+)\s*-\s*(\d+)\s*-\s*(\d+)(?:\s*-\s*(\d+))?', str(text or ''))
    if not m:
        return None
    a, b, c, d = m.groups()
    return f'{int(a)}-{int(b)}-{int(c)}' + (f'-{int(d)}' if d and int(d) else '')


def _grid(sheet):
    g = {}
    for ref, (v, _f) in sheet['cells'].items():
        if v is None or (isinstance(v, str) and not v.strip()):
            continue
        m = re.match(r'([A-Z]+)(\d+)$', ref)
        if not m:
            continue
        col = 0
        for ch in m.group(1):
            col = col * 26 + ord(ch) - 64
        g[(int(m.group(2)), col)] = v
    return g


def _right(g, r, c, n=6, want=None):
    """Label 오른쪽에서 처음 나오는 값(‘:’ 칸은 건너뜀)."""
    for k in range(c + 1, c + 1 + n):
        v = g.get((r, k))
        if v is None:
            continue
        if isinstance(v, str) and compact(v) in (':', '：', ''):
            continue
        if want == 'num':
            if isinstance(v, bool):
                continue
            if isinstance(v, (int, float)):
                return v
            nv = num(re.sub(r'[^\d.,\-]', '', v)) if isinstance(v, str) else None
            if nv is None:
                continue
            return nv
        return v
    return None


def _n(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        m = re.search(r'-?\d+(?:\.\d+)?', v.replace(',', ''))
        return float(m.group(0)) if m else None
    return None


def _avg_range(g, r, c):
    """‘임령 38 / 10 ~ 45’처럼 평균이 오른쪽, 범위가 그 아래 줄에 있는 칸 → ‘38/10~45’.

    평균이 이름 바로 옆 칸이 아니라 한 칸 띄어 적힌 야장(이름 I열·값 K열)과,
    범위가 아래 칸에 ‘6-56’ 한 글자로 적힌 야장도 읽는다.
    """
    for k in (c + 1, c + 2, c + 3):
        cell = g.get((r, k))
        if cell is None:
            continue
        if isinstance(cell, str):
            m = re.fullmatch(r'(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)[-~∼～](\d+(?:\.\d+)?)', compact(cell))
            if m:                                          # ‘41/6~56’을 한 칸에 적은 야장
                return f'{float(m.group(1)):g}/{float(m.group(2)):g}~{float(m.group(3)):g}'
            if _n(cell) is None:
                return None                                # 다음 항목 이름이 먼저 나왔다
        avg = _n(cell)
        if avg is None:
            continue
        below = g.get((r + 1, k))
        if isinstance(below, str):
            m = re.fullmatch(r'(\d+(?:\.\d+)?)[-~∼～](\d+(?:\.\d+)?)', compact(below))
            if m:
                return f'{avg:g}/{float(m.group(1)):g}~{float(m.group(2)):g}'
        lo, hi = _n(below), _n(g.get((r + 1, k + 1)))
        if lo is not None and hi is not None:
            return f'{avg:g}/{lo:g}~{hi:g}'
        return f'{avg:g}'
    return None


def _fell_block(g, r, c):
    """야장의 벌채 계획 칸(주벌·간벌 …): 년도·벌채종(벌채율)·면적·재적.

    항목 이름에 단위가 붙은 야장(‘면적(ha)’, ‘벌채종(벌채율)’)과 값이 한 칸 띄어 적힌 야장,
    재적 칸에 본수를 함께 적은 야장(‘1348.93㎥/(9,776본)’)도 읽는다.
    """
    out = {}

    def value(rr, k):
        for j in (k + 1, k + 2):
            x = g.get((rr, j))
            if x is None or (isinstance(x, str) and not x.strip()):
                continue
            return x
        return None

    for rr in (r, r + 1):
        for k in range(c + 1, c + 7):
            v = g.get((rr, k))
            if not isinstance(v, str):
                continue
            t = compact(v)
            nxt = value(rr, k)
            if isinstance(nxt, str) and re.fullmatch(r'(년도|벌채종.*|벌채율|면적.*|재적.*)', compact(nxt)):
                nxt = None                                 # 값이 비어 다음 항목 이름이 잡혔다
            if t == '년도' and _n(nxt) and 'year' not in out:
                out['year'] = int(_n(nxt))
            elif t.startswith('벌채종'):
                if isinstance(nxt, str) and nxt.strip() and _n(nxt) is None:
                    out.setdefault('workType', compact(nxt))
                elif _n(nxt) and 0 < _n(nxt) <= 1 and '벌채율' in t:
                    out.setdefault('rate', _n(nxt))
            elif t.startswith('면적') and _n(nxt) and 'areaHa' not in out:
                out['areaHa'] = _n(nxt)
            elif t.startswith('재적') and _n(nxt) and 'volume' not in out:
                out['volume'] = _n(nxt)
                if isinstance(nxt, str):
                    m = re.search(r'([\d,]+)\s*본', nxt)
                    if m and num(m.group(1)):
                        out['count'] = float(num(m.group(1)))
            elif t == '벌채율' and _n(nxt) and 'rate' not in out:
                out['rate'] = _n(nxt)
    return out if (out.get('areaHa') or out.get('volume')) else None


FELL_KINDS = [('주벌', '수확'), ('수종갱신', '수종갱신'), ('간벌', '숲가꾸기'), ('피해목벌채', '피해목'), ('굴취', '기타')]


def _survey_sheet(g):
    """산림조사야장 한 장: 소반 면적·임령·경급·수고와 벌채 계획(주벌·간벌 등)."""
    out = {}
    for (r, c) in sorted(g):
        v = g[(r, c)]
        if not isinstance(v, str):
            continue
        t = compact(v).rstrip(':：')
        if t == '임령' and 'age' not in out:
            out['age'] = _avg_range(g, r, c)
        elif t == '경급' and 'dbh' not in out:
            out['dbh'] = _avg_range(g, r, c)
        elif t == '수고' and 'height' not in out:
            out['height'] = _avg_range(g, r, c)
        elif t == '입목지' and 'standHa' not in out:
            out['standHa'] = _right(g, r, c, want='num')
        elif t == '임반' and 'imban' not in out:
            out['imban'] = _right(g, r, c, 3)
        elif t == '소반' and 'soban' not in out:
            out['soban'] = _right(g, r, c, 3)
        elif t == '임상' and 'forestType' not in out:
            x = _right(g, r, c, 2)
            if isinstance(x, str) and len(compact(x)) <= 6:
                out['forestType'] = compact(x)
        elif t == '총축적' and 'stockTotal' not in out:
            x = _right(g, r, c, 3, want='num')
            if x and x > 0:
                out['stockTotal'] = float(x)               # 소반 전체(벌채 전) 재적
        else:
            for label, purpose in FELL_KINDS:
                if t == label and 'fell' not in out:
                    b = _fell_block(g, r, c)
                    if b:
                        out['fell'] = dict(b, kind=label, purpose=purpose)
    return out


def _imsoban(row, c):
    """‘임 소 반 :’ 오른쪽의 임반·소반 → ‘1-0-2’. (1, '-', '1' / 1, 2 / '1-0-2' 어느 쪽으로 적혀 있어도)"""
    toks = []
    for k in sorted(x for x in row if x > c):
        v = row[k]
        if isinstance(v, bool):
            continue
        if isinstance(v, (int, float)):
            if abs(float(v) - round(float(v))) > 1e-9:
                break                                  # 면적 같은 소수
            toks.append(int(round(float(v))))
            continue
        t = compact(v)
        if t in (':', '：', '-', '—', '–', '~', ''):
            continue
        m = re.fullmatch(r'(\d+)(?:[-—–](\d+))?(?:[-—–](\d+))?(?:[-—–](\d+))?', t)
        if not m:
            break                                      # 다음 항목 이름(‘면적:’ 등)
        toks.extend(int(x) for x in m.groups() if x is not None)
        if len(toks) >= 4:
            break
    if len(toks) >= 3:
        return comp_label('-'.join(str(x) for x in toks[:4]))
    if len(toks) == 2:
        return f'{toks[0]}-0-{toks[1]}'
    return None


def _volume_blocks(g):
    """재적조서 한 장: 수종별 ‘경급·수고·본수·단재적·재적’ 표를 모두 읽는다.

    한 장에 소반 여러 개가 위아래로 이어진 양식도 읽는다. 표마다 임소반·면적·표준지면적·수종을 따로 적고,
    표준지 표(kind='plot')와 전체 재적조서(kind='stand', 표준지 본수를 전체로 늘려 적은 표)를 구분한다.
    """
    by_row = {}
    for (r, c), v in g.items():
        by_row.setdefault(r, {})[c] = v
    blocks = []
    prev_end = 0
    for r in sorted(by_row):
        cols = {}
        for c, v in by_row[r].items():
            if not isinstance(v, str):
                continue
            t = compact(v)
            if t.startswith('경급') and 'dbh' not in cols:
                cols['dbh'] = c
            elif t.startswith('수고') and 'height' not in cols:
                cols['height'] = c
            elif t.startswith('본수') and 'count' not in cols:
                cols['count'] = c
            elif t.startswith('단재적') and 'unit' not in cols:
                cols['unit'] = c
            elif (t.startswith('재적(') or t == '재적') and 'vol' not in cols:
                cols['vol'] = c
            elif (t.startswith('ha당재적') or t.startswith('㏊당재적')) and 'hv' not in cols:
                cols['hv'] = c
            elif t.startswith('총재적') and 'tv' not in cols:
                cols['tv'] = c
        if not all(k in cols for k in ('dbh', 'height', 'count')):
            continue
        meta = {}
        top = max(r - 14, prev_end + 1, 1)
        zone = []
        for rr in range(r - 1, top - 1, -1):
            for c in sorted(by_row.get(rr, {})):
                v = by_row[rr][c]
                if not isinstance(v, str):
                    continue
                zone.append(compact(v))
                t = compact(v).rstrip(':：')
                inline = re.match(r'([^:：]{2,12})[:：](.+)$', compact(v))
                if inline:
                    # ‘수 종 : 리기다’, ‘면 적 : 2.70’, ‘표준지 면적 : 0.15 ha’처럼 이름과 값을 한 칸에 적는 양식
                    name, value = inline.group(1), inline.group(2)
                    number = re.match(r'(\d+(?:\.\d+)?)', value)
                    if name == '수종' and 'species' not in meta and not number:
                        # 같은 칸 뒤쪽의 ‘조사자 직·성명 : …’ 같은 다른 항목은 떼고, 수종 글자만 남긴다(기〮활 → 기활)
                        first = re.split(r'\n|\s{3,}|조사자|작성자|조사일', str(v).split(':', 1)[-1].split('：', 1)[-1].strip())[0]
                        first = re.sub(r'[^가-힣]', '', first)
                        if first:
                            meta['species'] = first
                    elif name.startswith('표준지면적') and 'plotHa' not in meta and 'plotM2' not in meta and number:
                        if '㎡' in value or 'm2' in value.lower() or float(number.group(1)) >= 50:
                            meta['plotM2'] = float(number.group(1))
                        else:
                            meta['plotHa'] = float(number.group(1))
                    elif name == '면적' and 'areaHa' not in meta and number:
                        meta['areaHa'] = float(number.group(1))
                    elif name == '임소반' and 'label' not in meta:
                        lab = comp_label(value)
                        if lab:
                            meta['label'] = lab
                            a_, _b, c_ = (lab.split('-') + ['', ''])[:3]
                            meta['imban'], meta['soban'] = int(a_), int(c_) if c_ else None
                    elif name in ('소재지', '산림소재지') and 'site' not in meta:
                        meta['site'] = inline.group(2)
                    continue
                if t == '수종' and 'species' not in meta:
                    x = _right(g, rr, c, 4)
                    if isinstance(x, str) and x.strip():
                        meta['species'] = compact(x)
                elif t.startswith('표준지면적') and 'plotHa' not in meta:
                    meta['plotHa'] = _right(g, rr, c, 4, want='num')
                elif (t.startswith('표준지개수') or t.startswith('표준지개소')) and 'plots' not in meta:
                    meta['plots'] = _right(g, rr, c, 4, want='num')
                elif t.startswith('표준지번호') and 'plotNo' not in meta:
                    x = _right(g, rr, c, 3)
                    m = re.search(r'\d+', str(x)) if x is not None else None
                    if m:
                        meta['plotNo'] = int(m.group(0))   # ‘: NO.3’ → 3
                elif t == '조사면적' and 'surveyedHa' not in meta:
                    x = _right(g, rr, c, 4, want='num')
                    if x and 0 < x < 5:
                        meta['surveyedHa'] = float(x)      # 표준지 한 곳의 조사 면적(ha)
                elif t in ('표준지(', '표준지') and 'plotM2' not in meta:
                    x = _right(g, rr, c, 6, want='num')
                    unit = ''.join(compact(u) for u in by_row[rr].values() if isinstance(u, str))
                    if x and ('㎡' in unit or 'm2' in unit.lower() or x >= 50):
                        meta['plotM2'] = float(x)
                elif t == '면적' and 'areaHa' not in meta:
                    meta['areaHa'] = _right(g, rr, c, 4, want='num')
                elif t == '임소반' and 'label' not in meta:
                    lab = _imsoban(by_row[rr], c)
                    if lab:
                        meta['label'] = lab
                        a_, _b, c_ = (lab.split('-') + ['', ''])[:3]
                        meta['imban'], meta['soban'] = int(a_), int(c_) if c_ else None
                elif t == '소재지' and 'site' not in meta:
                    x = _right(g, rr, c, 4)
                    if isinstance(x, str) and x.strip():
                        meta['site'] = x.strip()
        ztext = ''.join(zone)
        meta['stale'] = '#REF!' in ztext or '#N/A' in ztext or '#VALUE!' in ztext
        meta['kind'] = 'plot' if (meta.get('plotHa') or meta.get('plotM2') or '표준지' in ztext or '표준지' in ''.join(
            compact(v) for v in by_row[r].values() if isinstance(v, str))) else 'stand'
        if meta.get('plotHa') and not meta.get('plotM2'):
            meta['plotM2'] = round(float(meta['plotHa']) * 10000, 6)
        if meta.get('surveyedHa') and not meta.get('plotM2'):
            # ‘표준지면적’ 칸 없이 표준지마다 ‘조사면적 0.04’만 적는 양식: 한 곳 면적이므로 표준지 수만큼 더한다
            meta['plotM2'] = round(float(meta['surveyedHa']) * 10000, 6)
            meta['perPlot'] = True
        rows, total, blanks, end = [], None, 0, r
        for rr in range(r + 1, r + 80):
            row = by_row.get(rr, {})
            d = row.get(cols['dbh'])
            if isinstance(d, str) and compact(d) in ('계', '합계', '소계'):
                total = dict(count=_n(row.get(cols['count'])), vol=_n(row.get(cols.get('vol'))) if cols.get('vol') else None)
                # 합계 줄 오른쪽에 ha당 재적·총재적·ha당 본수를 적는 양식
                if cols.get('hv') and _n(row.get(cols['hv'])) is not None:
                    meta.setdefault('volPerHa', _n(row.get(cols['hv'])))
                if cols.get('tv') and _n(row.get(cols['tv'])) is not None:
                    meta.setdefault('totalVol', _n(row.get(cols['tv'])))
                    if _n(row.get(cols['tv'] + 1)) is not None:
                        meta.setdefault('countPerHa', _n(row.get(cols['tv'] + 1)))
                end = rr
                break
            if isinstance(d, str) or d is None:
                blanks += 1
                if isinstance(d, str) or blanks > (25 if cols.get('hv') else 3):
                    break
                continue
            blanks = 0
            end = rr
            cnt = _n(row.get(cols['count']))
            h = _n(row.get(cols['height']))
            if cnt and cnt > 0 and h:
                rows.append(dict(dbh=_n(d), height=h, count=cnt, unitVol=_n(row.get(cols.get('unit'))) if cols.get('unit') else None,
                                 vol=_n(row.get(cols.get('vol'))) if cols.get('vol') else None, row=rr))
        prev_end = max(prev_end, end)
        # 표 오른쪽의 ha당·총 재적과 본수 (이름 바로 아래 칸에 값이 있는 양식)
        for rr in range(r, r + 6):
            for c, v in by_row.get(rr, {}).items():
                if not isinstance(v, str):
                    continue
                t = compact(v)
                below = _n(by_row.get(rr + 1, {}).get(c))
                if below is None:
                    continue
                if t.startswith('ha당재적') or t.startswith('㏊당재적'):
                    meta['volPerHa'] = below
                elif t.startswith('총재적'):
                    meta['totalVol'] = below
                elif t.startswith('ha당본수') or t.startswith('㏊당본수'):
                    meta['countPerHa'] = below
                elif t.startswith('총본수'):
                    meta['totalCount'] = below
        if meta.get('species') and (rows or total):
            blocks.append(dict(meta, rows=rows, total=total, headerRow=r))
    return blocks


def _range_text(v):
    """‘40/40-40’ → ‘40/40~40’ (임령·경급·수고의 평균/범위 표기를 서식의 00/00~00 꼴로)."""
    if v is None:
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return f'{v:g}'
    t = compact(v)
    m = re.fullmatch(r'(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)[-~∼～](\d+(?:\.\d+)?)', t)
    if m:
        return f'{m.group(1)}/{m.group(2)}~{m.group(3)}'
    return t or None


def _err(v):
    return isinstance(v, str) and v.strip().startswith('#')


def _report_sheet(g):
    """‘산림경영계획 산림사업 신고조서’ 한 장: 소반별 임황과 신고(허가) 면적·종별·수종·본수·재적·잔존, 피신고자 주소·성명.

    돌려주는 값: dict(rows={소반: {...}}, holder, address, period)
    """
    by_row = {}
    for (r, c), v in g.items():
        by_row.setdefault(r, {})[c] = v
    hdr = next((r for r in sorted(by_row) if any(isinstance(v, str) and compact(v) == '임소반' for v in by_row[r].values())), None)
    if hdr is None:
        return None
    names = {}
    for rr in (hdr - 2, hdr - 1, hdr, hdr + 1):
        for c, v in by_row.get(rr, {}).items():
            if isinstance(v, str):
                names.setdefault(c, []).append(compact(v))
    col = {}
    seq = {'수종': ['standSpecies', 'fellSpecies'], '수령': ['age', 'fellAge'], '수고': ['height', 'fellHeight'], '흉고': ['dbh', 'fellDbh'],
           '본수': ['countPerHa', 'fellCount', 'remainCountPerHa'], '재적': ['volPerHa', 'fellVolume', 'remainVolPerHa'], '면적': ['fellAreaHa']}
    seen = {}
    for c in sorted(names):
        for t in names[c]:
            key = None
            if t == '임소반':
                key = 'label'
            elif t.startswith('지적'):
                key = 'landHa'
            elif t == '종별':
                key = 'fellKind'
            elif t.startswith('주소'):
                key = 'address'
            elif t.startswith('성명'):
                key = 'holder'
            else:
                base = next((k for k in seq if t.startswith(k)), None)
                if base:
                    i = seen.get(base, 0)
                    if i < len(seq[base]):
                        key = seq[base][i]
                        seen[base] = i + 1
            if key and key not in col:
                col[key] = c
    if 'label' not in col:
        return None
    out = dict(rows={}, holder=None, address=None, period=None)
    for r in sorted(x for x in by_row if x > hdr):
        row = by_row[r]
        for k in ('holder', 'address'):
            v = row.get(col.get(k))
            if isinstance(v, str) and v.strip() and not _err(v) and not out[k]:
                out[k] = re.sub(r'\s+', ' ', v).strip()
        for v in row.values():
            if isinstance(v, str) and not out['period']:
                m = re.search(r'(20\d\d)\.\s*(\d{1,2})\.\s*(\d{0,2})\s*~\s*(20\d\d)\.\s*(\d{1,2})\.\s*(\d{1,2})', v)
                if m:
                    out['period'] = re.sub(r'\s+', ' ', v).strip()
        lab = row.get(col['label'])
        lab = comp_label(lab) if isinstance(lab, str) else None
        if not lab:
            continue
        rec = dict(label=lab)
        for k, c in col.items():
            if k in ('label', 'holder', 'address'):
                continue
            v = row.get(c)
            if v is None or _err(v):
                continue
            if k in ('standSpecies', 'fellSpecies', 'fellKind'):
                if isinstance(v, str) and v.strip():
                    rec[k] = compact(v)
            elif k in ('age', 'height', 'dbh', 'fellAge', 'fellHeight', 'fellDbh'):
                rec[k] = _range_text(v)
            else:
                n_ = _n(v)
                if n_ is not None:
                    rec[k] = n_
        if any(_err(v) for v in row.values()) and not rec.get('fellAreaHa') and not rec.get('standSpecies'):
            continue                                   # 지난 현장의 깨진 줄(#REF!)
        out['rows'][lab] = rec
    return out


def _fell_survey_sheet(g):
    """기초자료 엑셀의 ‘벌채예정수량조사서’: 벌채목적 √ 표시와 소반별 지목·전체 본수·재적, 벌채종별 잔존."""
    by_row = {}
    for (r, c), v in g.items():
        by_row.setdefault(r, {})[c] = v
    out = dict(purposeMark=None, rows={}, fell=[])
    pr = next((r for r in sorted(by_row) if any(isinstance(v, str) and compact(v) == '벌채목적' for v in by_row[r].values())), None)
    if pr is not None:
        labels = {c: compact(v) for c, v in by_row[pr].items() if isinstance(v, str) and compact(v) != '벌채목적'}
        marks = []
        for rr in (pr, pr + 1, pr + 2):
            for c, v in by_row.get(rr, {}).items():
                if isinstance(v, str) and compact(v) in ('√', '✓', '✔', 'V', 'v', '○', 'O', '●'):
                    cands = [x for x in labels if x <= c]
                    if cands:
                        marks.append(labels[max(cands)])
        if len(set(marks)) == 1:
            out['purposeMark'] = marks[0]
    hdr = next((r for r in sorted(by_row) if any(isinstance(v, str) and compact(v) == '임소반' for v in by_row[r].values())), None)
    if hdr is not None:
        head = {}
        for rr in (hdr, hdr + 1, hdr + 2):
            for c, v in by_row.get(rr, {}).items():
                if isinstance(v, str):
                    head.setdefault(compact(v), []).append(c)
        c_lab = head.get('임소반', [None])[0]
        c_jm = head.get('지목', [None])[0]
        c_cnt = next((cs[0] for k, cs in head.items() if k.startswith('본수')), None)
        c_vol = next((cs[0] for k, cs in head.items() if k.startswith('재적')), None)
        tot = sorted(head.get('전체', []))
        for r in sorted(x for x in by_row if x > hdr):
            row = by_row[r]
            lab = row.get(c_lab)
            if isinstance(lab, str) and compact(lab) in ('벌채예정수량', '벌채종'):
                break
            lab = comp_label(lab) if isinstance(lab, str) else None
            if not lab or any(_err(v) for v in row.values()):
                continue
            rec = {}
            if c_jm and isinstance(row.get(c_jm), str):
                rec['jimok'] = compact(row[c_jm])
            if c_cnt is not None:
                t = next((c for c in tot if c > c_cnt), None)
                if t is not None and _n(row.get(t)) is not None:
                    rec['standCount'] = _n(row.get(t))
            if c_vol is not None:
                t = next((c for c in tot if c > c_vol), None)
                if t is not None and _n(row.get(t)) is not None:
                    rec['standVolume'] = _n(row.get(t))
            out['rows'][lab] = rec
    return out


def read_design_workbook(doc, ledger, target=None, plot_use='one'):
    """엑셀 기초자료(산림경영계획서)에서 소반별 측정행과 일반현황을 읽는다.

    두 가지 양식을 읽는다.
    ① 소반마다 시트가 따로 있는 양식(시트 이름에 1-0-2 같은 소반 표시): 산림조사야장 + 재적조서
    ② 재적조서 한 장에 소반 표가 위아래로 이어지고 ‘신고조서’·‘벌채예정수량조사서’가 함께 있는 양식
    target: 자동 탐색 결과에만 필지 제한을 적용한다. 사용자가 직접 첨부한 기초자료는 전부 읽는다.
    plot_use: 표준지를 여러 곳 조사한 자료에서 수량표에 쓸 표준지. one(제출본 방식, 한 곳만) / all(모두 합침).

    돌려주는 값: [dict(label, areaHa, plotM2, rows[...], age, dbh, height, volume, workType, purpose, ...)]
    """
    name = doc.name
    comps = {}
    order = []
    report = None
    survey = None
    skipped = []
    raw_plots = []

    def comp(key):
        if key not in comps:
            comps[key] = dict(label=key, rows=[], species=[], sheets=[], standRows=[], standSpecies=[])
            order.append(key)
        return comps[key]

    from . import pest_design
    pest = pest_design.read(doc, ledger)          # 4.0.25: 재선충병 방제 설계서(재적수량조서-훈증·그물망·파쇄)
    if pest is not None:
        return pest
    site = forest_tables.thinning_site(doc.sheets)
    if site:
        point = parcel.parse(site)
        if (not getattr(doc, 'user_selected', False) and target is not None
                and point and not parcel.same(point, target)):
            ledger.note(f'{doc.name} 기초!B8:E8·B16의 {site}가 선택된 필지와 다릅니다.', '범위')
            return []
        removal = forest_tables.thinning_case(doc, ledger)
        if removal:
            ledger.put('siteParcelDesign', site, '산림소재지(기초자료)', Source(name, '기초!B8:E8·B16', sha256=doc.sha256))
            return [removal]
    sheets = [(n, s) for n, s in doc.sheets.items() if s.get('state', 'visible') == 'visible'] or list(doc.sheets.items())
    for sname, sh in sheets:
        if not sh['cells']:
            continue
        g = _grid(sh)
        texts = ''.join(compact(v) for v in g.values() if isinstance(v, str))[:4000]
        if '산림사업신고조서' in texts[:200] or compact(sname) == '신고조서':
            rep = _report_sheet(g)
            if rep and rep['rows']:
                report = rep
                report['sheet'] = sname
            continue
        if '벌채예정수량조사서' in texts[:200] or compact(sname) == '벌채예정수량조사서':
            survey = _fell_survey_sheet(g)
            survey['sheet'] = sname
            continue
        if '경영계획및실행실적' in texts[:400] or '경영계획및실행실적' in compact(sname):
            plan = _production_plan(g)
            if plan:
                doc.production_plan = plan          # 임목생산 계획(소반·면적·재적): 여러 파일에 걸친 소반 범위를 정할 때 쓴다
        is_survey = '산림조사야장' in texts or '산림조사야장' in compact(sname)
        is_volume = ('표준지재적조사' in texts or '재적조서' in compact(sname) or '재적조서' in texts
                     or ('경급' in texts and '단재적' in texts and '수고' in texts and '본수' in texts))
        if not is_survey:
            # 각 시트가 독립적인 수량표일 수 있다. 표준지 재적조서와 별개인 표는 중복 합산하지 않는다.
            raw_key = comp_label(sname) or sname
            from .collect_sources34 import tables
            raw = tables(g, sname, raw_key, ledger, doc)
            if raw:
                raw_plots.extend(raw)
                continue
        if not (is_survey or is_volume):
            if sh.get('state', 'visible') == 'visible':
                raw = forest_tables.in_rows(g, sname, comp_label(sname) or sname, ledger, doc)
                if raw:
                    raw_plots.append(raw)
            continue
        key = comp_label(sname)
        if is_survey:
            info = _survey_sheet(g)
            if not key and isinstance(info.get('soban'), str):
                key = comp_label(info['soban'])            # 시트 이름이 ‘(1-04)’처럼 어긋나도 야장의 소반 칸 ‘1-0-4’를 쓴다
            if not key and info.get('imban') is not None and info.get('soban') is not None \
                    and _n(info['imban']) is not None and _n(info['soban']) is not None:
                key = comp_label(f"{_n(info['imban']):g}-0-{_n(info['soban']):g}")
            if not key:
                # ‘임 상 : 활  소 반 : 2-0  조사자 …’처럼 머리 한 칸에 소반이 적힌 야장: 임반이 없으면 1임반으로 본다(재적조서 머리와 같은 표시)
                for (r_, _c), v_ in sorted(g.items()):
                    if r_ > 12:
                        break
                    m_ = re.search(r'소\s*반\s*[:：]\s*(\d+)\s*-\s*(\d+)', v_) if isinstance(v_, str) else None
                    if m_:
                        key = f'1-0-{int(m_.group(1))}' + (f'-{int(m_.group(2))}' if int(m_.group(2)) else '')
                        break
            if not key:
                key = '1-0-1'
            cp = comp(key)
            cp['sheets'].append(sname)
            cp['surveySheet'] = sname
            for k in ('age', 'dbh', 'height', 'forestType'):
                if info.get(k):
                    cp[k] = info[k]
            if info.get('standHa'):
                cp['standHa'] = info['standHa']
            if info.get('fell'):
                cp['fell'] = info['fell']
            if info.get('stockTotal'):
                cp['stockTotal'] = info['stockTotal']
        if is_volume:
            blocks = _volume_blocks(g)
            if not blocks:
                continue
            sheet_key = key
            for b in blocks:
                bkey = sheet_key or b.get('label') or '1-0-1'
                if not sheet_key:
                    # 한 장에 여러 소반이 이어진 양식: 앞선 현장에서 남은 표는 쓰지 않는다
                    if b.get('stale'):
                        skipped.append((sname, bkey, b.get('species'), '표 머리에 #REF! 오류(앞선 현장에서 남은 표)'))
                        continue
                    if not getattr(doc, 'user_selected', False) and target is not None and b.get('site'):
                        bp = parcel.parse(b['site'])
                        if bp is not None and not parcel.same(bp, target):
                            skipped.append((sname, bkey, b.get('species'), f"다른 필지({b['site']})의 표"))
                            continue
                if not b['rows']:
                    continue
                cp = comp(bkey)
                if sname not in cp['sheets']:
                    cp['sheets'].append(sname)
                cnt = sum(r['count'] for r in b['rows'])
                if b['total'] and b['total'].get('count') is not None and abs(cnt - b['total']['count']) > 1e-6:
                    ledger.note(f"{name} [{sname}] {b['species']} 본수 합계 {cnt:g}가 계 {b['total']['count']:g}와 다릅니다.", '검산')
                if b.get('kind') == 'stand' and not sheet_key:
                    # 전체 재적조서(표준지 본수를 전체 면적으로 늘린 표): 측정행으로 쓰지 않고 전체 값 대조에만 쓴다
                    cp['standSheet'] = sname
                    cp['standSpecies'].append(dict(species=b['species'], count=cnt, vol=(b['total'] or {}).get('vol')))
                    for r in b['rows']:
                        cp['standRows'].append(dict(speciesRaw=b['species'], dbh=r['dbh'], height=r['height'], count=r['count'], unitVol=r['unitVol'],
                                                    vol=r['vol'], src=f'{sname} {r["row"]}행'))
                    if b.get('areaHa') and not cp.get('blockAreaHa'):
                        cp['blockAreaHa'] = b['areaHa']
                    continue
                cp['volumeSheet'] = sname
                plot_no = None
                if b.get('perPlot') and b.get('plotM2'):
                    # 표준지마다 조사면적을 따로 적은 양식: 번호가 다른 표준지의 면적을 더한다(같은 번호는 수종만 다른 표)
                    plot_no = b.get('plotNo') or 1
                    cp.setdefault('plotAreas', {}).setdefault(plot_no, b['plotM2'])
                if b.get('plotM2') and not cp.get('plotM2raw'):
                    cp['plotM2raw'] = b['plotM2']
                if b.get('plotHa') and not cp.get('plotHa'):
                    cp['plotHa'] = b['plotHa']
                if b.get('areaHa') and not cp.get('blockAreaHa'):
                    cp['blockAreaHa'] = b['areaHa']
                cp['species'].append(dict(species=b['species'], count=cnt, vol=(b['total'] or {}).get('vol'), volPerHa=b.get('volPerHa'),
                                          totalVol=b.get('totalVol'), totalCount=b.get('totalCount'), countPerHa=b.get('countPerHa'), plot=plot_no))
                for r in b['rows']:
                    cp['rows'].append(dict(speciesRaw=b['species'], dbh=r['dbh'], height=r['height'], count=r['count'], unitVol=r['unitVol'],
                                           vol=r['vol'], src=f'{sname} {r["row"]}행', plot=plot_no))
    for cp in comps.values():
        if cp.get('plotAreas'):
            cp['plotCount'] = len(cp['plotAreas'])
            cp['plotM2raw'] = round(sum(cp['plotAreas'].values()), 6)
    # 표준지 표가 여러 소반의 공통 표본으로 한 소반 이름 아래에만 적힌 자료:
    # 야장에 벌채 계획이 있는데 그 소반 이름의 표가 없으면, 면적 합이 맞는 공통 표본을 그 소반의 표본으로 쓴다.
    lone = [k for k in order if comps[k].get('fell') and not comps[k]['rows'] and not comps[k]['standRows']]
    holders = [k for k in order if comps[k]['rows']]
    if lone and len(holders) == 1:
        src_cp = comps[holders[0]]
        stands = [comps[k].get('standHa') for k in [holders[0]] + lone]
        block = src_cp.get('blockAreaHa')
        pooled = bool(block) and all(stands) and abs(sum(stands) - block) <= max(0.011, block * 0.005)
        if pooled or not src_cp.get('surveySheet'):
            for k in lone:
                cp = comps[k]
                cp['rows'] = [dict(r) for r in src_cp['rows']]
                cp['species'] = [dict(x, totalVol=None, totalCount=None) for x in src_cp['species']]
                for f in ('volumeSheet', 'plotM2raw', 'plotHa', 'plotAreas', 'plotCount'):
                    if src_cp.get(f) is not None:
                        cp[f] = src_cp[f]
                cp['sheets'] += [x for x in src_cp['sheets'] if x not in cp['sheets'] and x != src_cp.get('surveySheet')]
                cp['pooledFrom'] = holders[0]
            ledger.note(f"{name}: 표준지 재적조서(임소반 {holders[0]}, 면적 {block or 0:g}ha)는 소반 {'·'.join([holders[0]] + lone)}의 공통 표본입니다. "
                        f"벌채 계획이 있는 소반 {'·'.join(lone)}의 수량표에 이 표본을 썼습니다.", '범위')
    # 야장에 벌채 계획(주벌·간벌 등)이 적힌 소반이 있으면, 벌채 계획이 없는 소반은 이번 벌채 대상이 아니다
    planned = [k for k in order if comps[k].get('fell') and comps[k]['rows']]
    if planned:
        for k in list(order):
            cp = comps[k]
            if k not in planned and cp.get('surveySheet') and not cp.get('fell') and (cp['rows'] or cp['standRows']):
                ledger.note(f"{name}: 소반 {k}({cp.get('standHa') or 0:g}ha)는 산림조사야장 [{cp['surveySheet']}]에 벌채 계획(주벌·간벌)이 없어 수량에 넣지 않았습니다.", '범위')
                order.remove(k)
    by_why = {}
    for sname, bkey, sp, why in skipped:
        by_why.setdefault(why, []).append(f'{bkey}({sp or "수종 없음"})')
    for why, items in by_why.items():
        ledger.note(f'{name}: 재적조서의 소반 표 {len(items)}개는 쓰지 않았습니다({why}): ' + ', '.join(items[:12]) + (' 등' if len(items) > 12 else '') + '.', '범위')
    # 신고조서가 있으면 벌채를 신고한 소반만 쓴다(신고하지 않은 소반의 표는 수량에 넣지 않는다)
    declared = None
    if report:
        declared = [k for k, r in report['rows'].items() if r.get('fellAreaHa') or r.get('fellKind') and r.get('fellVolume')]
        if declared:
            for k in list(order):
                if k not in declared and (comps[k]['rows'] or comps[k]['standRows']):
                    r = report['rows'].get(k)
                    ledger.note(f"{name}: 소반 {k}" + (f"({r.get('standSpecies', '')} {r.get('landHa', 0):g}ha)" if r else '') +
                                f" 표는 신고조서 [{report['sheet']}]에 벌채 신고(면적·종별)가 없어 수량에 넣지 않았습니다.", '범위')
                    order.remove(k)
            for k in declared:
                if k not in comps or not (comps[k]['rows'] or comps[k]['standRows']):
                    ledger.missing(f'comp.{k}', f'소반 {k} 조사 내용', f'신고조서에는 소반 {k}의 벌채 신고가 있는데 재적조서에서 그 소반의 표준지 표를 찾지 못했습니다. 화면에서 수량표를 직접 넣으세요.')
            order.sort(key=lambda k: declared.index(k) if k in declared else 99)
        src = Source(name, f"시트 [{report['sheet']}]", sha256=doc.sha256)
        if report.get('holder'):
            ledger.put('reportHolder', report['holder'], '피신고자 성명(신고조서)', src)
        if report.get('address'):
            ledger.put('reportAddress', report['address'], '피신고자 주소(신고조서)', src)
        if report.get('period'):
            ledger.put('reportPeriod', report['period'], '신고 기간(신고조서)', src)
    if survey and survey.get('purposeMark'):
        ledger.put('surveyPurposeMark', survey['purposeMark'], '기초자료 벌채목적 표시', Source(name, f"시트 [{survey['sheet']}] 벌채목적 √", sha256=doc.sha256))
    out = []
    for key in order:
        cp = comps[key]
        rep = (report or {}).get('rows', {}).get(key) or {}
        sv = (survey or {}).get('rows', {}).get(key) or {}
        only_stand = not cp['rows'] and bool(cp['standRows'])
        if only_stand:
            cp['rows'], cp['species'] = cp['standRows'], cp['standSpecies']
            cp['volumeSheet'] = cp.get('standSheet')
        if not cp['rows']:
            continue
        fell = cp.get('fell') or {}
        cp['areaHa'] = rep.get('fellAreaHa') or fell.get('areaHa') or cp.get('standHa') or cp.get('blockAreaHa')
        if plot_use != 'all' and len(cp.get('plotAreas') or {}) > 1:
            # 공식 ha당 재적: 소반 전체 재적 ÷ 소반 면적, 없으면 벌채 재적 ÷ 벌채 면적(벌채율이 있으면 되돌린다)
            stock, stand_ha = sv.get('standVolume') or cp.get('stockTotal'), cp.get('standHa') or rep.get('landHa')
            fell_vol = rep.get('fellVolume') or fell.get('volume')
            per_ha = None
            if stock and stand_ha:
                per_ha = stock / stand_ha
            elif fell_vol and cp.get('areaHa'):
                per_ha = fell_vol / cp['areaHa'] / (fell.get('rate') or 1)
            _pick_plot(cp, key, name, ledger, per_ha)
        if rep.get('landHa') and not cp.get('standHa'):
            cp['standHa'] = rep['landHa']
        cp['plotM2'] = cp.get('plotM2raw') or (round(cp['plotHa'] * 10000, 6) if cp.get('plotHa') else None)
        cnt = sum(r['count'] for r in cp['rows'])
        cp['sampleCount'] = cnt
        if only_stand and cp.get('areaHa'):
            # 표준지 표가 없고 전체 재적조서만 있는 자료: 전체 본수 그대로이므로 표준지면적 칸에 전체 면적을 넣는다
            cp['plotM2'] = round(cp['areaHa'] * 10000, 4)
            cp['plotFrom'] = '전체 재적조서(표준지 표 없음) → 표준지면적 = 전체 면적'
        if not cp.get('plotM2'):
            # 표준지면적이 적혀 있지 않으면 ha당 본수로 되짚는다: 표본 본수 ÷ ha당 본수 × 10,000
            cph = next((x['countPerHa'] for x in cp['species'] if x.get('countPerHa')), None) or rep.get('countPerHa')
            if cph and len(cp['species']) == 1:
                cp['plotM2'] = round(cnt / cph * 10000, 2)
                cp['plotFrom'] = f'표본 {cnt:g}본 ÷ ha당 {cph:g}본 × 10,000 (기초자료에 표준지면적 표기 없음)'
        for k in ('age', 'dbh', 'height'):
            if rep.get(k) and not cp.get(k):
                cp[k] = rep[k]
        if sv.get('jimok'):
            cp['jimok'] = sv['jimok']
        # 소반 전체(벌채 전 임분) 재적·본수
        tv = [x['totalVol'] for x in cp['species'] if x.get('totalVol')]
        cp['standVolume'] = sv.get('standVolume') or cp.get('stockTotal') or (round(sum(tv), 4) if tv and len(tv) == len(cp['species']) else None)
        cp['countEstimate'] = round(cnt * cp['areaHa'] * 10000 / cp['plotM2'], 2) if cp.get('areaHa') and cp.get('plotM2') else None
        cp['standCount'] = sv.get('standCount') or cp['countEstimate']
        # 벌채(신고) 수량
        kind = rep.get('fellKind')
        cp['workType'] = kind or fell.get('workType')
        cp['purpose'] = fell.get('purpose')
        cp['fellKind'] = fell.get('kind')
        from .collecting344 import assign_removal
        assign_removal(cp, rep, fell)
        src = Source(name, f"시트 [{cp.get('volumeSheet', '')}]", sha256=doc.sha256)
        ledger.put(f'comp.{key}', f"면적 {cp['areaHa'] or 0:g}ha · 표준지 {cp['plotM2'] or 0:,.0f}㎡ · 측정 {len(cp['rows'])}행 {cnt:g}본"
                   + (f" · {cp['workType']}" if cp.get('workType') else '')
                   + (f" · 벌채 재적 {cp['volume']:g}㎥" if cp.get('volume') else '')
                   + (f" (소반 전체 {cp['standVolume']:g}㎥)" if cp.get('thin') and cp.get('standVolume') else ''), f'소반 {key} 조사 내용', src)
        if cp.get('plotFrom'):
            ledger.note(f"소반 {key} 표준지면적 {cp['plotM2']:,.0f}㎡: {cp['plotFrom']}. 기초자료와 한 번 대조하세요.", '확인')
        out.append(cp)
    if not out:
        out = raw_plots
    else:
        # 다른 소반의 독립 수량표만 추가한다. 동일 원표의 집계·사본은 더하지 않는다.
        for raw in raw_plots:
            if raw.get('explicitLabel') and raw['label'] not in comps:
                out.append(raw)
            else:
                ledger.note(f"{name} {raw['sheets'][0]}은 재적조서와 중복될 수 있어 대조 자료로만 읽었습니다.",'검산')
    for p in parcel.find_all(doc.text[:200000] if doc.text else ''):
        ledger.put('siteParcelDesign', p.display(), '산림소재지(기초자료)', Source(name, '본문', sha256=doc.sha256))
        break
    return out


def _production_plan(g):
    """‘경영계획 및 실행실적’ 시트의 임목생산 계획 줄을 읽는다.

    (지번·임반·소반 | 연도별·사업종별·작업종별·수종·면적(ha)·재적(㎥)) → [dict(label, areaHa, volume, year, kind, work)]
    label은 야장과 같은 ‘임반-0-소반’ 모양(임반 1-0, 소반 2-0 → 1-0-2). 계획 쪽(왼쪽) 칸만 읽고 실행 쪽은 읽지 않는다.
    """
    start = None
    for (r, c), v in sorted(g.items()):
        if isinstance(v, str) and compact(v) == '임목생산':
            start = (r, c)
            break
    if not start:
        return []
    r0, c0 = start
    cols = {}
    for (r, c), v in sorted(g.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        if not (r0 <= r <= r0 + 2 and c > c0 and isinstance(v, str)):
            continue
        t = compact(v)
        for key, head in (('imban', '임반'), ('soban', '소반'), ('year', '연도별'), ('kind', '사업종별'), ('work', '작업종별'),
                          ('area', '면적'), ('volume', '재적')):
            if t.startswith(head) and key not in cols:
                cols[key] = c
    if 'area' not in cols or 'soban' not in cols:
        return []
    out, imban, soban = [], None, None
    for r in range(r0 + 1, r0 + 16):
        if r > r0 and isinstance(g.get((r, c0)), str):
            break                                  # 다음 사업 구분(시설·소득사업 …)이 시작됨
        imban = g.get((r, cols['imban'])) if cols.get('imban') and g.get((r, cols['imban'])) is not None else imban
        soban = g.get((r, cols['soban'])) if g.get((r, cols['soban'])) is not None else soban
        area = g.get((r, cols['area']))
        if isinstance(area, bool) or not isinstance(area, (int, float)) or area <= 0:
            continue
        a, b = re.match(r'\s*(\d+)', str(imban if imban is not None else '')), re.match(r'\s*(\d+)', str(soban if soban is not None else ''))
        vol = g.get((r, cols['volume'])) if cols.get('volume') else None
        year = _n(g.get((r, cols['year']))) if cols.get('year') else None
        out.append(dict(label=f'{int(a.group(1))}-0-{int(b.group(1))}' if a and b else None, areaHa=float(area),
                        volume=float(vol) if isinstance(vol, (int, float)) and not isinstance(vol, bool) and vol > 0 else None,
                        year=int(year) if year else None,
                        kind=compact(str(g.get((r, cols['kind'])) or '')) if cols.get('kind') else '',
                        work=compact(str(g.get((r, cols['work'])) or '')) if cols.get('work') else ''))
    return out


def _pick_plot(cp, key, name, ledger, target):
    """표준지를 여러 곳 조사한 소반에서 수량표에 쓸 표준지 한 곳을 고른다(제출본 방식).

    제출본의 수량표는 표준지면적 칸이 하나이고 표준지 한 곳의 측정행만 적는다. 총 재적·본수는 뒤에서 공식 값에
    맞추므로, ha당 재적이 공식 값(target, 보통 표준지 평균)에 가장 가까운 표준지를 쓴다(보정이 가장 작다).
    차이가 비슷하면(공식 ha당 재적의 1% 안쪽) 측정 본수가 많은 표준지, 그래도 같으면 번호가 뒤인 표준지를 쓴다.
    공식 재적을 모르면 본수가 많은 곳.
    """
    areas = cp['plotAreas']
    stat = {}
    for n, m2 in areas.items():
        rows = [r for r in cp['rows'] if r.get('plot') == n]
        if not rows or not m2:
            continue
        vol = sum((r['vol'] if r.get('vol') is not None else (r.get('unitVol') or 0) * r['count']) for r in rows)
        stat[n] = dict(count=sum(r['count'] for r in rows), perHa=vol / m2 * 10000, m2=m2)
    if len(stat) < 2:
        return
    def order_key(n):
        try:
            return float(n)
        except (TypeError, ValueError):
            return 0.0

    if target:
        best = min(abs(v['perHa'] - target) for v in stat.values())
        near = [n for n, v in stat.items() if abs(v['perHa'] - target) - best <= target * 0.01]
        why = f'ha당 재적이 공식 값({target:,.2f}㎥)에 가장 가까운 표준지'
    else:
        near = list(stat)
        why = '측정 본수가 가장 많은 표준지(공식 재적을 읽지 못함)'
    pick = max(near, key=lambda n: (stat[n]['count'], order_key(n)))
    cp['plotPool'] = dict(count=len(stat), rows=len(cp['rows']), sample=sum(r['count'] for r in cp['rows']), areaM2=round(sum(areas.values()), 6))
    cp['rows'] = [r for r in cp['rows'] if r.get('plot') == pick]
    cp['species'] = [x for x in cp['species'] if x.get('plot') == pick]
    cp['plotPicked'] = pick
    cp['plotCount'] = 1
    cp['plotM2raw'] = stat[pick]['m2']
    listing = ', '.join(f"{n}번 {v['count']:g}본·ha당 {v['perHa']:,.1f}㎥" for n, v in sorted(stat.items(), key=lambda kv: order_key(kv[0])))
    ledger.note(f"{name}: 소반 {key}는 표준지 {len(stat)}곳({listing})을 조사했습니다. 제출본 방식대로 {why}인 {pick}번 한 곳"
                f"({stat[pick]['m2']:,.0f}㎡, {stat[pick]['count']:g}본)을 수량표에 썼습니다. 모두 합치려면 설정의 ‘표준지 여러 곳’을 바꾸세요.", '범위')


# ---------------------------------------------------------------- 표준지재적조서 (PDF, 글자 위치로 표 읽기)
def _cellnum(text):
    """표 칸 글자를 숫자로: ‘0 .093 1’ → 0.0931, ‘1 6’ → 16, ‘0 ● 1250’ → 0.1250."""
    t = re.sub(r'\s+', '', str(text or '')).replace('O', '0').replace('o', '0').replace('l', '1').replace('I', '1')
    t = t.strip('|[]')
    # 4.0: 글자층이 소수점을 다른 기호로 적거나 빠뜨린 칸(0●1250, 05588)
    t = re.sub(r'(?<=\d)[●•·˙ㆍ∙—–－_,:;\'’‘]+(?=\d)', '.', t)
    t = re.sub(r'\.{2,}', '.', t)
    if re.fullmatch(r'0\d{4}', t):
        t = '0.' + t[1:]
    if re.fullmatch(r'\d+', t):
        return int(t)
    if re.fullmatch(r'\d*\.\d+', t):
        return float(t)
    return None


def _merge_cells(runs, gap=9.0):
    """4.0: 글자층이 한 칸을 여러 조각으로 나눠 적은 것을 칸 단위로 다시 붙인다. (x0, x1, 글자)"""
    cells = []
    for r in sorted(runs, key=lambda r: r[0]):
        if cells and r[0] - cells[-1][1] <= gap:
            if r[2] <= cells[-1][1] + 0.5 and compact(r[4]) and compact(r[4]) in compact(cells[-1][2]):
                continue                                   # 같은 자리에 겹쳐 적힌 조각
            cells[-1][1] = max(cells[-1][1], r[2])
            cells[-1][2] += ' ' + r[4]
        else:
            cells.append([r[0], r[2], r[4]])
    return cells


def _plot_label(lc):
    """‘임소반 : 1-0 1-0’이 ‘1-01-0’처럼 붙어 읽혀도 임반-보조임반-소반(-보조소반)으로 읽는다."""
    head = lc.split('조사')[0].split('면적')[0]
    nums = re.findall(r'(\d+)[—–\-~_]+(\d+)', head)
    if len(nums) >= 2:
        a, b, c, d = int(nums[0][0]), int(nums[0][1]), int(nums[1][0]), int(nums[1][1])
    else:
        m = re.search(r'(\d+)[—–\-~_]+(\d)(\d+)[—–\-~_]+(\d+)', head)
        if not m:
            return None
        a, b, c, d = (int(x) for x in m.groups())
    return f'{a}-{b}-{c}' + (f'-{d}' if d else '')


def _plot_page(page):
    """표준지재적조서 한 쪽: 수종, 표준지면적, 면적, 측정행(경급·수고·본수·단재적·재적), 계."""
    lines = page.get('lines') or []
    c = compact(page.get('text') or '')
    if '단재적' not in c or not ('경급' in c or '표준' in c) or '제거량산출서' in c:
        return None
    info = dict(rows=[], species=None, plotM2=None, areaHa=None, label=None, total=None, haVol=None, totalVol=None, lost=[])
    width = page.get('width') or 595.0
    for l in lines:
        lc = compact(l['text'])
        m = re.search(r'수종+:?([가-힣]{2,8})$', lc)
        if m and not info['species'] and m[1] not in ('본수재적', '재적', '본수'):
            info['species'] = m.group(1)
        rest = lc
        m = re.search(r'표준.{0,8}면적+적*(?:\(\d+%\))?[:：.]*(\d{2,5}(?:\.\d+)?|0\.\d+)(?:ha|㎡|m2)?', lc)
        if m:
            if not info['plotM2']:
                v = float(m.group(1))
                info['plotM2'] = v * 10000 if v < 1 else v
            rest = lc[m.end():]                             # 같은 줄 오른쪽의 ‘면적 : 0.90ha’
        m = re.search(r'면적+적*[:：.]*(\d{1,3}\.\d{1,4})(?:ha)?', rest)
        if m and '표준' not in rest and not info['areaHa']:
            info['areaHa'] = float(m.group(1))
        if '반' in lc and not info['label'] and '경영계획' not in lc.split('조사')[0][-12:]:
            info['label'] = _plot_label(lc)
    # 표 줄: 맨 왼쪽 숫자가 경급(짝수 4~80)
    cand = []
    total = None
    for l in lines:
        cells = [(x0, x1, _cellnum(t), t) for x0, x1, t in _merge_cells(l['runs'])]
        nums = [(x0, x1, v) for x0, x1, v, _ in cells if v is not None]
        left = compact(''.join(t for x0, x1, v, t in cells if x0 < width * 0.2))
        if left.startswith('계') or left.endswith('계'):
            ints = [v for x0, x1, v in nums if isinstance(v, int)]
            decs = [v for x0, x1, v in nums if isinstance(v, float)]
            if ints or decs:
                total = dict(count=ints[0] if ints else None, vol=decs[-1] if decs else None)
            continue
        if not nums:
            continue
        first = min(nums)
        if isinstance(first[2], int) and 4 <= first[2] <= 80 and first[2] % 2 == 0 and first[0] < width * 0.35:
            cand.append((l['mid'], sorted(nums)))
    if len(cand) < 2 and not (cand and total):
        return None
    # 열 자리: 단재적(0.xxxx) 칸의 x가 기준
    unit_x = sorted(x0 for _, nums in cand for x0, x1, v in nums[1:] if isinstance(v, float) and v < 5 and x0 < width * 0.62)
    if not unit_x:
        return None
    ux = unit_x[0]
    dx = min(nums[0][0] for _, nums in cand)
    pending = []
    for mid, nums in cand:
        dbh = nums[0][2]
        rest = nums[1:]
        ints = [(x0, v) for x0, x1, v in rest if isinstance(v, int) and x0 < ux - 8]
        decs = [(x0, v) for x0, x1, v in rest if isinstance(v, float)]
        hdec = [(x0, v) for x0, v in decs if x0 < ux - 8]                 # 수고가 소수(9.5)로 적힌 양식
        unit = next((v for x0, v in decs if abs(x0 - ux) <= 14), None)
        vol = next((v for x0, v in decs if ux + 30 <= x0 <= ux + 110), None)
        right = [v for x0, v in decs if x0 > ux + 110]
        if right and info['haVol'] is None:
            info['haVol'] = right[0]
            info['totalVol'] = right[1] if len(right) > 1 else None
        mid_x = (dx + ux) / 2
        height = next((v for x0, v in ints + hdec if x0 < mid_x), None)
        count = next((v for x0, v in ints if x0 >= mid_x), None)
        if unit and vol and not count:
            n = vol / unit
            if abs(n - round(n)) < 0.02 and round(n) >= 1:
                count = int(round(n))
        if not unit and not vol and not count and not height:
            continue
        ok = None
        if unit and vol and count:
            ok = abs(count * unit - vol) <= 0.0006 * max(1, count)
        row = dict(dbh=dbh, height=height, count=count, unitVol=unit, vol=vol, ok=ok)
        info['rows'].append(row)
        if not count:
            pending.append(row)
    # 4.0: 본수 칸이 안 읽힌 줄은 ‘계’ 본수에서 읽힌 줄을 뺀 나머지가 줄 수와 같을 때만 1본씩으로 본다.
    if pending:
        known = sum(r['count'] for r in info['rows'] if r['count'])
        if total and total.get('count') and total['count'] - known == len(pending):
            for r in pending:
                r['count'] = 1
                r['fromTotal'] = True
        else:
            info['lost'] += [r for r in pending]
            info['rows'] = [r for r in info['rows'] if r['count']]
    for r in info['rows']:
        if r.get('vol') is None and r.get('unitVol'):
            r['vol'] = r['count'] * r['unitVol']
    info['total'] = total
    return info if info['rows'] else None


def _plot_heights(infos, ledger, name):
    """4.0: 수고 칸이 안 읽힌 줄은 양식의 단재적표에서 (경급, 단재적)이 가리키는 수고가 하나일 때만 채운다."""
    need = [(x, r) for x in infos for r in x['rows'] if not r.get('height')]
    if not need:
        return
    lookup = {}
    try:
        from .templates333 import collect_template
        path = collect_template()
        lookup = forest_tables.unit_tables(path, path.stat().st_mtime_ns)
    except Exception:
        lookup = {}
    for x, r in need:
        hs = set()
        if r.get('unitVol'):
            hs = {h for _, dbh, h in lookup.get(round(r['unitVol'] * 10000), ()) if dbh == r['dbh']}
        if len(hs) == 1:
            r['height'] = hs.pop()
            ledger.note(f"{name} {x['page']}쪽 {x['species']} 경급 {r['dbh']}: 수고 칸이 읽히지 않아 단재적 {r['unitVol']:.4f}에 해당하는 "
                        f"수고 {r['height']}m로 적었습니다.", '판독')
        else:
            x['lost'].append(r)
    for x in infos:
        x['rows'] = [r for r in x['rows'] if r.get('height')]
        if x['lost']:
            ledger.note(f"{name} {x['page']}쪽 {x['species']}: 읽지 못해 수량표에 넣지 못한 줄이 {len(x['lost'])}개 있습니다(경급 "
                        + ', '.join(str(r['dbh']) for r in x['lost']) + '). 원본과 대조하세요.', '판독')


def read_design_plots(doc, ledger):
    """스캔본(글자층 있는 PDF)의 수종별 표준지재적조서를 읽어 소반 단위로 묶는다.

    수종마다 표준지면적이 다르면(예: 소나무 400㎡, 활엽수 800㎡) 가장 넓은 표준지 기준으로 본수를 맞춘다
    (400㎡에서 1본 = 800㎡ 기준 2본). 그래야 수량표 한 장의 ‘표준지면적’ 하나로 조서의 총재적이 그대로 나온다.
    """
    import math as _m
    name = doc.name
    removed = forest_tables.removal_pages(doc, ledger, comp_label)
    if removed:
        return removed
    detailed = []
    for i, page in enumerate(doc.pages):
        if getattr(doc, 'ocr_layout', None) and '재적조서' in compact(doc.page_text(i)):
            scanned = forest_tables.scanned_fieldbook(doc, i, comp_label, ledger)
            if scanned:
                detailed.append(scanned)
                continue
        if not page['lines']:
            continue
        first = compact(page['lines'][0]['text'])
        cp = (parse_quantity_part(page, doc, i, comp_label, ledger)
              or forest_tables.parse_tree_counts(page, i, doc, ledger, comp_label(first)))
        if cp:
            detailed.append(cp)
    if detailed:
        from .summary346 import align_tree_counts
        return align_tree_counts(doc,ledger,detailed,comp_label)
    found = []
    for i, page in enumerate(doc.pages):
        try:
            info = _plot_page(page)
        except Exception:
            info = None
        if info and info['species']:
            info['page'] = i + 1
            found.append(info)
    if not found:
        return []
    _plot_heights(found, ledger, name)
    found = [x for x in found if x['rows']]
    if not found:
        return []
    groups, order = {}, []
    last = None
    for info in found:
        # 4.0: 소반 표시가 안 읽힌 쪽은 바로 앞 쪽의 소반을 잇는다.
        key = info['label'] or last or '1-0-1'
        last = key
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(info)
    out = []
    for key in order:
        infos = groups[key]
        plots = sorted({int(round(x['plotM2'])) for x in infos if x.get('plotM2')})
        if not plots:
            ledger.note(f'{name}: 표준지재적조서에서 표준지면적을 읽지 못했습니다. 수량표의 표준지면적을 확인하세요.', '판독')
            common = None
        else:
            common = plots[0]
            for p_ in plots[1:]:
                common = common * p_ // _m.gcd(common, p_)
            if common > 20000:
                common = max(plots)
        cp = dict(label=key, rows=[], species=[], sheets=[f'{x["page"]}쪽' for x in infos])
        area = next((x['areaHa'] for x in infos if x.get('areaHa')), None)
        if len(plots)>1 or any(not x.get('plotM2') for x in infos):
            # 서식에 표준지 칸이 하나라서 수종별 실측을 같은 분모로 환산한다.
            # 실측 표본과 환산 본수를 구분하고, 제출 전 원본 확인을 필수로 둔다.
            details = []
            for x in infos:
                plot = f"{x['plotM2']:g}㎡" if x.get('plotM2') else '면적 미확인'
                measured = sum(row['count'] for row in x['rows'])
                details.append(f"{x['species']} {plot} {measured:g}본({x['page']}쪽)")
            if all(x.get('plotM2') for x in infos):
                # 4.0.4 (밍굴 12-16 07:39 "다시 물어보지 않게"): 수종별 표준지 면적을 모두 읽었으면 같은 분모로 환산한 값이
                # ha당 본수·재적이 같은 계산이므로 제출 보류로 묻지 않고 자동으로 정한다. 면적을 못 읽은 경우만 보류.
                cp['plotAuto404'] = (f"소반 {key} 수종별 표준지 면적이 달라 수량표 표준지면적을 {common:g}㎡로 두고 본수를 환산했습니다 · "
                                     + ', '.join(details) + f" (ha당 본수·재적은 같음, 자동 판단). 원본 {name}")
            else:
                cp['plotReview344'] = (f"소반 {key} 수종별 표준지 확인 전 제출 보류 · " +
                                       ', '.join(details) + f". 표준지 면적을 확인해야 합니다. 원본 {name}")
        tv = 0.0
        tv_ok = True
        for x in infos:
            f = (common / x['plotM2']) if common and x.get('plotM2') else 1.0
            scaled = abs(f - 1) > 1e-9
            cnt = sum(r['count'] for r in x['rows'])
            if x['total'] and x['total'].get('count') is not None and abs(cnt - x['total']['count']) > 1e-6:
                ledger.note(f'{name} {x["page"]}쪽 {x["species"]} 본수 합계 {cnt:g}가 계 {x["total"]["count"]:g}와 다릅니다. 수량표 측정행을 원본과 대조하세요.', '검산')
            bad = [r for r in x['rows'] if r.get('ok') is False]
            if bad:
                ledger.note(f'{name} {x["page"]}쪽 {x["species"]}: 본수×단재적이 재적과 맞지 않는 줄이 {len(bad)}개 있습니다(경급 '
                            + ', '.join(str(r['dbh']) for r in bad) + '). 원본과 대조하세요.', '검산')
            if scaled:
                ledger.note(f'{x["species"]} 표준지 {x["plotM2"]:,.0f}㎡ → 수량표 표준지 {common:,.0f}㎡ 기준으로 본수를 {f:g}배로 적었습니다({name} {x["page"]}쪽).', '산식')
            for r in x['rows']:
                n = r['count'] * f
                n = int(round(n)) if abs(n - round(n)) < 1e-9 else round(n, 4)
                cp['rows'].append(dict(speciesRaw=x['species'], dbh=r['dbh'], height=r['height'], count=n, unitVol=r['unitVol'],
                                       vol=(r['vol'] * f if r.get('vol') is not None else None), src=f'{x["page"]}쪽 경급 {r["dbh"]}'))
            cp['species'].append(dict(species=x['species'], count=cnt, vol=(x['total'] or {}).get('vol'), volPerHa=x.get('haVol'), totalVol=x.get('totalVol')))
            if x.get('totalVol'):
                tv += x['totalVol']
            else:
                tv_ok = False
        cp['areaHa'] = area
        cp['plotM2'] = float(common) if common else None
        cp['volume'] = round(tv, 2) if tv and tv_ok else None
        cp['sampleCount'] = sum(r['count'] for r in cp['rows'])
        cp['countEstimate'] = round(cp['sampleCount'] * area * 10000 / common, 2) if area and common else None
        cp['workType'] = cp['purpose'] = cp['fellKind'] = None
        src = Source(name, '표준지재적조서 ' + ', '.join(cp['sheets']), sha256=doc.sha256)
        ledger.put(f'comp.{key}', f"면적 {area or 0:g}ha · 표준지 {common or 0:,.0f}㎡ · 측정 {len(cp['rows'])}행 {cp['sampleCount']:g}본"
                   + (f" · 재적 {cp['volume']:g}㎥" if cp.get('volume') else ''), f'소반 {key} 조사 내용', src)
        out.append(cp)
    return out


# ---------------------------------------------------------------- existing collection workbook
def _find(cells, pattern):
    rx = re.compile(pattern)
    for ref, (v, f) in cells.items():
        if isinstance(v, str) and rx.search(compact(v)):
            yield ref


def _rc(ref):
    m = re.match(r'([A-Z]+)(\d+)$', ref)
    col = 0
    for ch in m.group(1):
        col = col * 26 + ord(ch) - 64
    return int(m.group(2)), col


def _ref(r, c):
    s = ''
    while c:
        c, k = divmod(c - 1, 26)
        s = chr(65 + k) + s
    return f'{s}{r}'


def quantity_sheets(sheets):
    """시트명이 숫자·임의명이라도 수량표 머리행으로 찾고, 숨김 조회표는 제외한다."""
    names = []
    for name, item in sheets.items():
        if item.get('state', 'visible') != 'visible':
            continue
        cells = item.get('cells', {})
        read = lambda ref: compact(str(cells.get(ref, ('',))[0]))
        if (compact(name) == '수량표'
                or any(('흉고' in read(a) or '경급' in read(a)) and '본수' in read(c)
                       and ('수고' in read(b) or '수량표' in read('E1') or '수량표' in read('A1'))
                       for a, b, c in [('F2','G2','H2'), ('G2','H2','I2')])):
            names.append(name)
    return names


def read_collect_workbook(doc):
    """Values of an existing collection application workbook, keyed semantically.

    Returns dict key -> (value, sheet, cell, formula).
    """
    out = {}
    sh = doc.sheets

    def take(key, sheet, cell):
        if sheet in sh and cell in sh[sheet]['cells']:
            v, f = sh[sheet]['cells'][cell]
            if v is not None and v != '':
                out[key] = (v, sheet, cell, f)

    from .numeric_history import find_sheet
    current = find_sheet(sh, '허가신청서')
    legacy = find_sheet(sh, '신청서') if not current else None
    a = current or '허가신청서'
    if legacy:
        from .site_reader import _Values, _read_fields, _QUANTITIES
        cells = sh[legacy]['cells']
        row = next((r for r in (18,14) if '임산물소재지' in compact(str(cells.get('B'+str(r), ('',))[0]))), None)
        if row:
            data, refs = _read_fields(_Values(sh), legacy, row, layout='신청서')
            for key, value in data.items():
                if key not in _QUANTITIES:
                    ref = refs[key].rsplit('!',1)[1]
                    out[key] = value, legacy, ref, cells.get(ref,(None,None))[1]
    old = '수허가자' in compact(str(sh.get(a, {}).get('cells', {}).get('B15', ('',))[0]))
    old_cells = {
        'D8': 'D7', 'J8': 'K7', 'D9': 'D8', 'D11': 'D9', 'D13': 'D11', 'J13': 'K11',
        'D16': 'D14', 'D17': 'D15', 'D18': 'D16', 'D19': 'D17', 'D20': 'D18', 'D21': 'D19',
        'D22': 'D20', 'D23': 'D21', 'J23': 'K21', 'D24': 'D22', 'J24': 'K22',
        'D29': 'D26', 'E29': 'E26', 'H29': 'I26', 'J29': 'J26', 'L29': 'L26',
        'D30': 'D27', 'D31': 'D28', 'D33': 'D30', 'A37': 'A34'
    }
    for key, cell in [('applicantName', 'D8'), ('phone', 'J8'), ('address', 'D9'), ('authority', 'D11'), ('permitNo', 'D13'),
                      ('permitDate', 'J13'), ('permitPeriod', 'D16'), ('holder', 'D17'), ('site', 'D18'), ('purpose1', 'D19'),
                      ('purpose2', 'D20'), ('purpose3', 'D21'), ('purpose4', 'D22'), ('workType', 'D23'), ('speciesText', 'J23'),
                      ('fellingAreaM2', 'D24'), ('fellingCount', 'J24'), ('collectAreaM2', 'D29'), ('collectVolume', 'E29'),
                      ('collectTotalT', 'H29'), ('collectConiferT', 'J29'), ('collectBroadleafT', 'L29'), ('collectPeriod', 'D30'),
                      ('collectReason', 'D31'), ('changeContent', 'D33'), ('writtenDate', 'A37'), ('checkNew', 'F2'),
                      ('checkChange', 'F3'), ('checkReport', 'F4')]:
        take(key, a, old_cells.get(cell, cell) if old else cell)
    def title_sheet(default, refs, pattern):
        if default in sh:
            return default
        found = [name for name, item in sh.items() if item.get('state', 'visible') == 'visible'
                 and any(re.search(pattern, compact(str(item['cells'].get(ref, ('',))[0]))) for ref in refs)]
        return found[0] if len(found) == 1 else None
    s = title_sheet('미이용예정수량조사서', ('A1','A2','B2'), r'미이용.*수집예정수량조사서')
    prior = {'A32': 'A27', 'J33': 'G28', 'R33': 'R28', 'J34': 'G29'}
    for key, cell in [('jimok', 'F12'), ('surveyAreaHaGeneral', 'H12'), ('ageText', 'J12'), ('avgDbh', 'M12'), ('avgHeight', 'Q12'),
                      ('fellingCountGeneral', 'T12'), ('fellingVolumeGeneral', 'V12'), ('surveyDate', 'A32'), ('authorTitle', 'J33'),
                      ('author', 'R33'), ('authorLicense', 'J34'), ('purposeMarkB6', 'B6'), ('purposeMarkF6', 'F6'),
                      ('purposeMarkL6', 'L6'), ('purposeMarkR6', 'R6'), ('purposeMarkU6', 'U6')]:
        if old and key.startswith('purposeMark'):
            continue
        take(key, s, prior.get(cell, cell) if old else cell)
    if s in sh:
        cells = sh[s]['cells']
        rows = []
        for r in (range(26, 27) if old else range(25, 31)):
            spn = cells.get(f'B{r}', (None, None))[0]
            if spn and spn not in (0, '0'):
                rows.append(dict(row=r, species=spn, areaM2=cells.get(f'E{r}', (None,))[0], volume=cells.get(f'J{r}', (None,))[0],
                                 totalT=cells.get(f'O{r}', (None,))[0], coniferT=cells.get(f'R{r}', (None,))[0],
                                 broadleafT=cells.get(f'U{r}', (None,))[0],
                                 formulas={k: cells.get(f'{k}{r}', (None, None))[1] for k in 'EJORU'}))
        out['surveySpecies'] = (rows, s, 'B26:U26' if old else 'B25:U30', None)
        take('collectAreaM2Survey', s, 'E26' if old else 'E31')
    names = quantity_sheets(sh)
    # 여러 장을 첫 시트 하나로 축소하지 않는다. 소반별 연결에서 각각 읽는다.
    q = names[0] if len(names) == 1 else None
    if q in sh:
        cells = sh[q]['cells']
        rows = []
        cols = 'BGHIJ' if re.search('흉고|경급', compact(str(cells.get('G2', ('',))[0]))) else 'EFGHI'
        row_ids = sorted(int(ref[1:]) for ref in cells if re.fullmatch(cols[0] + r'\d+', ref) and int(ref[1:]) >= 4)
        for r in row_ids:
            e, dbh, h, count, unit = (cells.get(f'{col}{r}', (None,))[0] for col in cols)
            if isinstance(e, str) and compact(e) in ('계', '합계', '소계', '총계', '전체면적'):
                break
            if not isinstance(e, str) or not e.strip() or e.startswith('#'):
                continue
            if not all(num(x) and num(x) > 0 for x in (dbh, h, count)):
                continue
            rows.append(dict(row=r, species=e, dbh=num(dbh), height=num(h), count=num(count), unitVol=unit))
        if rows:
            out['measurement'] = (rows, q, f'{cols[0]}4:{cols[3]}{rows[-1]["row"]}', None)
        for ref in _find(cells, r'^전체면적[:：]?$'):
            rr, cc = _rc(ref)
            take('areaHa', q, _ref(rr, 7))
        for ref in _find(cells, r'^표준지면적[:：]?$'):
            rr, cc = _rc(ref)
            take('plotAreaM2', q, _ref(rr, 7))
        for ref in _find(cells, r'^전체본수[:：]?$'):
            rr, cc = _rc(ref)
            take('totalCountQty', q, _ref(rr, 17 if cols == 'BGHIJ' else 11))
    w = '위임장 ' if '위임장 ' in sh else title_sheet('위임장', ('A1', 'B1'), r'^허가위임장$')
    if w:
        for key, cell in [('delegatorName', 'J7'), ('delegatorRep', 'J10'), ('delegatorId', 'J13'), ('delegatorAddress', 'J16'),
                          ('delegateCompany', 'J19'), ('delegateRep', 'J22'), ('delegateReg', 'J25'), ('delegateAddress', 'J28'),
                          ('delegationYear', 'L38'), ('delegationMonth', 'P38')]:
            take(key, w, cell)
    return out
