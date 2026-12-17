"""4.0.2 스캔된 신고수리증을 줄(같은 높이의 글자 묶음) 단위로 다시 읽어 빈칸을 채운다.

자동 폴더 18곳(밍굴 2026-12-16)에서 남은 빈칸의 대부분이 스캔 신고수리증의 기간·생년월일·면적·종류 칸이었다.
글자 판독 결과는 칸 순서가 뒤섞여 나오므로, 글자 위치로 같은 줄을 묶은 뒤 그 줄에서만 값을 읽는다.
이미 값이 있는 항목은 건드리지 않는다. 채운 값은 모두 메모에 남긴다.
"""
import datetime as _dt
import re

from .ledger import Source


def tight(text):
    return re.sub(r'\s+', '', str(text or ''))


def _rows(rec):
    """판독 기록 한 쪽을 줄로 묶는다. 글자 높이의 0.6배 이상 내려가면 새 줄."""
    words = sorted((w for w in rec.get('words') or [] if len(w) >= 5 and w[4]), key=lambda w: w[1] + w[3] / 2)
    rows, cur, last = [], [], None
    for w in words:
        cy = w[1] + w[3] / 2
        if cur and cy - last > max(w[3], 1) * 0.6:
            rows.append(cur)
            cur = []
        cur.append(w)
        last = cy
    if cur:
        rows.append(cur)
    return [' '.join(str(w[4]) for w in sorted(r, key=lambda w: w[0])) for r in rows]


def _records(case):
    """쪽마다 (문서, 쪽 번호, 이어 붙인 글, 줄 목록). 스캔 판독 기록(해상도 높은 것부터)과 PDF 글자층을 모두 낸다."""
    for d in getattr(case, 'docs', []) or []:
        if not getattr(d, 'in_scope', True) or getattr(d, 'wrong_round', False):
            continue
        layouts = getattr(d, 'ocr_layout', {}) or {}
        for key in sorted(layouts, key=lambda k: int(k) if str(k).isdigit() else 0):
            for dpi, rec in sorted((layouts[key] or {}).items(), key=lambda kv: -int(kv[0]) if str(kv[0]).isdigit() else 0):
                if isinstance(rec, dict) and rec.get('words'):
                    yield d, int(key), _joined(rec), _rows(rec)
        for i, page in enumerate(getattr(d, 'pages', []) or []):
            text = str((page or {}).get('text') or '') if isinstance(page, dict) else ''
            if len(tight(text)) > 40 and str(i) not in layouts:
                yield d, i, re.sub(r'\s*[\r\n]+\s*', ' ', text), [x for x in re.split(r'\r?\n', text) if x.strip()]


def _pages(case):
    """신고수리증 쪽(제목이 위쪽에 있고 공문 본문이 아닌 쪽)의 줄 묶음들."""
    for d, i, joined, rows in _records(case):
        head = tight(''.join(rows[:6]))
        if not re.search(r'신고수리[증종좀]', head) or re.search(r'수신|제목|붙임|신고서', head):
            continue
        yield d, i, rows + [joined]          # 마지막 항목은 판독 순서대로 이어 붙인 글(칸 이름과 값이 붙어 나올 때가 있다)


def _src(doc, i, what):
    return Source(doc.name, f'{i + 1}쪽 {what}', sha256=getattr(doc, 'sha256', ''))


def _clean(row):
    s = re.sub(r'(?<=\d)[oO](?=\d|ha)', '0', row)
    s = re.sub(r'(?<![A-Za-z])(?:ll|II|Il|lI)(?![A-Za-z])', '11', s)
    return s


_DATE = re.compile(r'(20\d\d)\D{1,4}?(\d{1,4})(?!\d)(?:\D{1,3}?(\d{1,2})(?!\d))?')


def _dates(row):
    """한 줄의 날짜들. 일이 안 읽힌 날짜는 (년, 월, None). ‘2027.228.’처럼 점이 빠진 것도 받는다."""
    out = []
    for y, a, b in _DATE.findall(_clean(row)):
        y = int(y)
        if len(a) >= 3:                      # 228 → 2.28, 0723 → 07.23, 071(점이 1로 읽힘) + 02 → 07.02
            if b and len(a) == 3 and a[-1] == '1':
                mo, dd = int(a[:2]), int(b)
            elif not b or True:
                mo, dd = (int(a[0]), int(a[1:])) if len(a) == 3 else (int(a[:2]), int(a[2:]))
        else:
            mo, dd = int(a), (int(b) if b else None)
        if not 1 <= mo <= 12 or (dd is not None and not 1 <= dd <= 31):
            continue
        out.append((y, mo, dd))
    return out


def _period(rows):
    for k, row in enumerate(rows):
        t = tight(row)
        if '개정' in t or '년' in t or '생년' in t or '신고기간' in t:
            continue
        ds = _dates(row)
        if len(ds) < 2:
            continue
        near = tight(' '.join(rows[max(0, k - 1):k + 2]))
        if '기간' not in near:
            continue
        a, b = ds[0], ds[1]
        if b[2] is None:
            continue
        try:
            end = _dt.date(*b)
            start = _dt.date(*a) if a[2] else None
        except ValueError:
            continue
        if (a[0], a[1]) > (b[0], b[1]) or (start and start >= end):
            continue
        return a, start, end
    return None


def _birth_text(text):
    """‘생년월일 60.01.02.’ ‘생년월일 1960년 01월 02일’ ‘주민번호 600102-1’ 꼴(예시 값)."""
    t = _clean(text)
    m = re.search(r'생\s*년\s*월\s*일[^\d]{0,40}?(19[3-9]\d|200\d|\d{2})\s*(?:[.년]|\s)\s*(\d{1,2})\s*[.월 ]\s*(\d{1,2})', t)
    if m:
        y = int(m[1])
        y = y if y > 1000 else (1900 + y if y >= 30 else 2000 + y)
        try:
            return _dt.date(y, int(m[2]), int(m[3]))
        except ValueError:
            pass
    m = re.search(r'(?:생\s*년\s*월\s*일|[주수]민\s*(?:등록)?\s*번\s*호)[^\d]{0,40}?(\d{2})(\d{2})(\d{2})(?:\s*-\s*([1-4]))?', t)
    if m:
        # 뒷자리 첫 숫자가 안 읽히면 두 자리 해가 30 이상일 때 1900년대로 본다
        y = ((1900 if m[4] in '12' else 2000) if m[4] else (1900 if int(m[1]) >= 30 else 2000)) + int(m[1])
        try:
            return _dt.date(y, int(m[2]), int(m[3]))
        except ValueError:
            pass
    return None


def _birth(rows):
    b = _birth_text(' '.join(rows))
    if b:
        return b
    for row in rows:
        if '개정' in row:
            continue
        m = re.search(r'(19[3-9]\d|200\d)\D{0,3}?(\d{1,2})\D{0,3}?(\d{2})(?!\d)', _clean(row))
        if not m:
            m2 = re.search(r'(19[3-9]\d|200\d)\D{0,2}(\d{2})(\d{2})(?!\d)', row)
            if not m2:
                continue
            m = m2
        try:
            return _dt.date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            continue
    return None


def _area(rows):
    """‘사업면적 … 벌채(굴취·채취) 면적 …’ 줄의 마지막 면적. ㎡로 돌려준다."""
    for k, row in enumerate(rows):
        t = tight(row)
        if not re.search(r'사업면적|벌채면적|채취면적', t) or '잔존' in t:
            continue
        vals = []
        for num, unit in re.findall(r'(\d[\d,]*(?:\.\d+)?)\s*(ha|m)(?![a-z])', _clean(row.replace('(지적', ' ('))):
            try:
                v = float(num.replace(',', ''))
            except ValueError:
                continue
            vals.append(v * 10000 if unit == 'ha' else v)
        if '지적' in row and vals:
            # ‘3.0ha(지적 3.56ha)’ 뒤의 벌채면적은 다음 줄에 있을 수 있다
            nxt = re.findall(r'(\d[\d,]*(?:\.\d+)?)\s*(ha|m)(?![a-z])', _clean(rows[k + 1])) if k + 1 < len(rows) else []
            if nxt:
                num, unit = nxt[-1]
                v = float(num.replace(',', ''))
                return v * 10000 if unit == 'ha' else v
            return None
        if len(vals) >= 2 and 100 <= vals[-1] <= vals[0] * 1.0001:
            return vals[-1]
    return None


def _kind(rows):
    """종류 칸: 수확(수확벌채), 개벌(=모두베기, 스캔에서는 ‘개별’로 읽힘)."""
    text = tight(' '.join(rows))
    if re.search(r'수확벌채|\(수확\)|수확모두베기|내수확', text) or any(re.fullmatch(r'수확(벌채)?', tight(r)) for r in rows):
        return '수확', '신고수리증 종류 칸 ‘수확’'
    if re.search(r'수종갱신', text):
        return '수종갱신', '신고수리증 종류 칸 ‘수종갱신’'
    if re.search(r'개[별벌]', text) and re.search(r'모두베기', text):
        return '수확', '신고수리증 종류 칸 ‘개벌’(모두베기), 용도 목재·펄프'
    if re.search(r'모두베기', text) and re.search(r'펄프|목재|칩', text):
        return '수확', '신고수리증 방법 ‘모두베기’, 용도 목재·펄프(종류 칸은 읽히지 않음)'
    return None


def _sheet_kind(text):
    """수리조서 작업종. 제출본(사산리·삼가리)은 모두베기 뒤 조림이 있어도 ‘수확’으로 적었다."""
    t = tight(text)
    if '수종갱신' in t:
        return '수종갱신', '신고 수리조서 작업종 ‘수종갱신’'
    if re.search(r'모두베기|개벌|베가|베기', t):
        return '수확', '신고 수리조서 작업종 ‘모두베기’(조림 계획이 있어도 제출본은 수확으로 적음)'
    return None


def _joined(rec):
    return re.sub(r'\s*[\r\n]+\s*', ' ', str(rec.get('text') or ''))


def _compact_date(y, rest):
    """‘2026.831.’ ‘202611.31.’처럼 점이 빠진 날짜. 달력에 없는 날(11.31)은 그 달 말일로 본다."""
    digits = re.sub(r'\D', '', rest)
    if len(digits) == 3:
        mo, dd = int(digits[0]), int(digits[1:])
    elif len(digits) == 4:
        mo, dd = int(digits[:2]), int(digits[2:])
    elif len(digits) == 2:
        mo, dd = int(digits[0]), int(digits[1])
    else:
        return None, False
    if not 1 <= mo <= 12 or not 1 <= dd <= 31:
        return None, False
    for back in range(0, 4):
        try:
            return _dt.date(int(y), mo, dd - back), back > 0
        except ValueError:
            continue
    return None, False


def _period_text(text):
    """‘2026.6.5.~ … 2026.831.’: 물결표 앞의 온전한 날짜와 그 뒤 첫 날짜."""
    for m in re.finditer(r'(20\d\d)\s*[.,]\s*(\d{1,2})\s*[.,]\s*(\d{1,2})\s*[.,]?\s*[~∼-]', text):
        try:
            start = _dt.date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            continue
        tail = text[m.end():m.end() + 60]
        n = re.search(r'(20\d\d)([\d.,\s]{2,9})', tail)
        if not n:
            continue
        end, fixed = _compact_date(n[1], n[2])
        if end and end > start:
            return start, end, fixed, (n[1] + n[2]).strip()
    return None


def _sheet_pages(case):
    """신고수리증 대신 ‘신고 수리조서’ 표가 붙는 양식(무주군 등)."""
    for d, i, joined, rows in _records(case):
        if re.search(r'수리\s*조서', joined[:80]):
            yield d, i, joined


def _letter_pages(case):
    for d, i, joined, rows in _records(case):
        if re.search(r'수\s*신|귀하', joined[:400]):
            yield d, i, joined


_ADDR = r'((?:[가-힣]{2,8}(?:특별자치도|특별시|광역시|도)\s*)?[가-힣]{1,5}[시군]\s*(?:[가-힣]{1,5}[구읍면동]\s*)*[가-힣0-9]{1,12}(?:로|길)\s*\d+(?:-\d+)?)'


def _recipient(case):
    """공문 수신 줄: ‘홍길동 귀하 (우12345 주소)’ 또는 ‘수신 주소 홍길동’. (이름, 주소)를 돌려준다."""
    for d, i, rec in _letter_pages(case):
        t = rec
        m = re.search(r'([가-힣]{2,4})\s*귀하\s*\(\s*우?\s*\d{5}\s*' + _ADDR, t)
        if m:
            return m[1], re.sub(r'\s+', ' ', m[2]).strip(), _src(d, i, '공문 수신')
        m = re.search(r'수\s*신\s+' + _ADDR + r'\s+([가-힣]{2,4})(?=\s|$)', t)
        if m and m[2] not in ('귀하', '참조'):
            return m[2], re.sub(r'\s+', ' ', m[1]).strip(), _src(d, i, '공문 수신')
    return None


def apply(case):
    L = case.L
    get = L.get
    try:
        pages = list(_pages(case))
    except Exception as exc:  # noqa: BLE001
        L.note(f'스캔 신고수리증 다시 읽기를 건너뛰었습니다({type(exc).__name__}).', '판독')
        return
    filled = []
    try:
        sheets = list(_sheet_pages(case))
        if not get('permitPeriod'):
            for d, i, rec in sheets:
                p = _period_text(rec)
                if not p:
                    continue
                start, end, fixed, raw = p
                if fixed:                   # 공문에 적힌 그대로(예: 11.31) 쓰고, 수집기간 계산은 그 달 말일로 한다
                    digits = re.sub(r'\D', '', raw)[4:]
                    mo, dd = (digits[:-2], digits[-2:])
                    end_text = f'{end.year}.{int(mo):02d}.{int(dd):02d}'
                    L.note(f'수리조서의 종료일이 ‘{end_text}’(달력에 없는 날)로 적혀 있어 공문대로 적고, 수집기간은 그 달 말일 {end:%Y.%m.%d} 기준으로 계산했습니다.', '판독')
                else:
                    end_text = f'{end:%Y.%m.%d}'
                L.put('permitPeriod', f'{start:%Y.%m.%d} ~ {end_text}', '허가기간', _src(d, i, '신고 수리조서 사업(벌채) 기간'),
                      status='확인', note='신고 수리조서의 사업(벌채) 기간 칸', override=True)
                filled.append(f'허가기간 {start:%Y.%m.%d} ~ {end_text}')
                break
        if sheets and not get('purpose') and not getattr(case, '_fill40', {}).get('purpose'):
            for d, i, rec in sheets:
                k = _sheet_kind(rec)
                if k:
                    case._fill40['purpose'] = (k[0], _src(d, i, '신고 수리조서'), k[1])
                    filled.append('벌채목적 ' + k[0])
                    break
        if not get('holder') or not get('delegatorAddress'):
            r = _recipient(case)
            if r:
                name, address, src = r
                if not get('holder'):
                    L.put('holder', name, '수허가자 또는 매수자', src, status='확인', note='공문 수신인(신고인)', override=True)
                    filled.append('수허가자')
                if not get('delegatorAddress') and tight(get('holder')) == name:
                    L.put('delegatorAddress', address, '위임인 주소', src, status='확인', note='공문 수신 줄의 신고인 주소', override=True)
                    filled.append('위임인 주소')
    except Exception as exc:  # noqa: BLE001
        L.note(f'스캔 수리조서·공문 수신 줄 다시 읽기를 건너뛰었습니다({type(exc).__name__}).', '판독')
    if not pages:
        if filled:
            L.note('스캔된 공문·수리조서를 다시 읽어 채웠습니다: ' + ', '.join(filled) + '. 원본과 한 번 대조하세요.', '판독')
        return
    try:
        if not get('permitPeriod'):
            for d, i, rows in pages:
                p = _period(rows)
                if not p:
                    continue
                a, start, end = p
                src = _src(d, i, '신고수리증 산림사업 기간')
                if start:
                    text = f'{start:%Y.%m.%d} ~ {end:%Y.%m.%d}'
                else:
                    # 수리증에 시작 일이 비어 있으면(고흥군 양식) 같은 달의 공문 시행일을 시작일로 쓴다
                    pd = str(get('permitDate') or '')
                    same = pd[:7] == f'{a[0]:04d}-{a[1]:02d}'
                    text = (f'{pd[:4]}.{pd[5:7]}.{pd[8:10]} ~ {end:%Y.%m.%d}' if same else f'{a[0]:04d}.{a[1]:02d}. ~ {end:%Y.%m.%d}')
                    L.note('신고수리증의 사업기간 시작 일이 비어 있어 ' + ('같은 달의 공문 시행일을 시작일로 적었습니다.' if same else '시작일의 일은 비웠습니다.')
                           + ' 원본과 대조하세요.', '판독')
                L.put('permitPeriod', text, '허가기간', src, status='확인', note='스캔 신고수리증의 산림사업 기간 줄', override=True)
                filled.append('허가기간 ' + text)
                break
        if not get('holderBirth') and not get('delegatorId') and not get('delegatorBirth6'):
            holder = tight(get('holder'))
            extra = [(d, i, [joined]) for d, i, joined, rows in _records(case)
                     if holder and holder in tight(joined) and re.search(r'신고서', tight(joined)[:200])]
            for d, i, rows in pages + extra:
                b = _birth(rows)
                if b:
                    L.put('holderBirth', f'{b:%Y.%m.%d}', '신고인 생년월일', _src(d, i, '신고수리증 생년월일'), status='확인',
                          note='스캔 신고수리증의 생년월일 칸', override=True)
                    filled.append('신고인 생년월일')
                    break
        if not get('fellingAreaM2') and not get('fellingAreaHa'):
            for d, i, rows in pages:
                v = _area(rows)
                if v:
                    L.put('fellingAreaM2', round(v), '벌채면적(㎡)', _src(d, i, '신고수리증 벌채 면적'), status='확인',
                          note='스캔 신고수리증의 벌채 또는 굴취·채취 면적 칸', override=True)
                    filled.append(f'벌채면적 {v:,.0f}㎡')
                    break
        if not get('purpose') and not getattr(case, '_fill40', {}).get('purpose'):
            for d, i, rows in pages:
                k = _kind(rows)
                if k:
                    case._fill40['purpose'] = (k[0], _src(d, i, '신고수리증 종류'), k[1])
                    filled.append('벌채목적 ' + k[0])
                    break
    except Exception as exc:  # noqa: BLE001
        L.note(f'스캔 신고수리증 다시 읽기 중 일부를 건너뛰었습니다({type(exc).__name__}).', '판독')
    if filled:
        L.note('스캔된 신고수리증을 줄 단위로 다시 읽어 채웠습니다: ' + ', '.join(filled) + '. 원본과 한 번 대조하세요.', '판독')
    try:
        _settle(case)
    except Exception as exc:  # noqa: BLE001
        L.note(f'공문 기준 메모 정리를 건너뛰었습니다({type(exc).__name__}).', '판독')


_SAME_RANK = re.compile(r'^(?P<label>[^·]+?) · .+ (?:같은 우선순위의|동일 순위 자료의) 값이 달라 원문 확인이 필요합니다\.$')
_OFFICIAL = re.compile(r'신고수리증|공문|신고인|신고\(허가\)|신청수량|수리')


def _settle(case):
    """앞 단계가 ‘같은 순위 자료의 값이 다르다’고 남긴 메모 가운데, 그 뒤 신고수리증·공문 기준으로 값을 정한 항목은
    공문 메모로 바꾼다(밍굴 12-16: 뭐든지 공문 기준). 값을 못 정한 항목의 메모는 그대로 둔다.
    수허가자 이름 뒤에 글자 하나가 더 붙어 읽힌 경우(이름 + ‘완’ 같은 꼴)도 판독 메모로 낮춘다. 메모 내용은 모두 남긴다."""
    from . import official344
    L = case.L
    keys = {v: k for k, v in official344._LABELS.items()}
    out = []
    for lv, text in L.notes:
        if lv == '충돌':
            m = _SAME_RANK.match(text)
            if m:
                label = m['label'].strip()
                f = L.facts.get(keys.get(label, ''))
                locs = [getattr(x, 'loc', '') or '' for x in (f.sources[:2] if f else [])]
                survey = label == '벌채 본수' and sum('벌채예정수량조사서' in x for x in locs) >= 2   # 신고수리증에 본수가 없는 서식(장수군 등)
                if f and f.value not in (None, '') and f.status == '확인' and (survey or any(_OFFICIAL.search(x) for x in locs)):
                    v = f.value
                    v = f'{v:,.0f}' if isinstance(v, float) and v.is_integer() else f'{v:,}' if isinstance(v, (int, float)) else v
                    basis = '벌채예정수량조사서(일반현황과 계가 같음)' if survey else '신고수리증·공문'
                    item = ('공문', f'{label}: 자료마다 다르게 읽혀 {basis} 기준 ‘{v}’로 적었습니다. 원본과 한 번 대조하세요.')
                    if item not in out:
                        out.append(item)
                    continue
            m = re.match(r'^수허가자 성명: ‘([가-힣]+)’\([^)]*\) 말고 (.+?)도 읽혔습니다\.', text)
            if m:
                others = re.findall(r'‘([가-힣]+)’', m[2])
                if others and all(o.startswith(m[1]) and len(o) == len(m[1]) + 1 for o in others):
                    out.append(('판독', text.replace('확인하세요.', '이름 뒤에 글자 하나가 더 붙어 읽힌 것으로 보입니다. 원본과 한 번 대조하세요.')))
                    continue
        out.append((lv, text))
    L.notes[:] = out
