"""4.0.21: 수집허가증·수집승인 공문·수집신청서에서 앞 단계가 못 읽은 칸만 채운다.

지자체마다 표 모양이 달라 칸 이름과 검산으로 읽는다.
- 중량: 합계 = 침엽수 + 활엽수가 맞을 때만, 또는 ‘침엽수 5,852.86톤’처럼 이름과 단위가 붙어 있을 때만 쓴다.
- 재적: 합계 중량과 함께 적힌 ㎥ 값(중량 ÷ 재적이 0.6~1.05)만 쓴다.
- 면적: ‘수집면적’ 이름 바로 뒤의 값만 쓴다.
공문(허가증·승인 공문)을 먼저 보고, 없으면 함께 낸 수집신청서를 본다.
"""
import re

from .ledger import Source

_N = r'\d{1,3}(?:,\d{3})+(?:\.\d{1,3})?|\d+(?:\.\d{1,3})?'
_PURPOSE = [('산림병해충 방제', r'산림병해충|재선충|병해충방제'), ('산불 피해목', r'산불피[해애]'), ('수종갱신', r'수종갱신'), ('숲가꾸기', r'숲가꾸기'),
            ('산지개발', r'산지개발|산지전용'), ('도시숲·생활숲·가로수', r'도시숲|가로수'), ('풍해·수해·설해 피해목', r'풍해.{0,3}수해'), ('수확', r'수확')]


def num(s):
    return float(s.replace(',', ''))


def tight(t):
    return re.sub(r'\s+', '', str(t or ''))


def clean(text):
    t = re.sub(r'[<>|]+', ' ', str(text or ''))
    t = re.sub(r'(?<=\d)\s*,\s*(?=\d{3}(?!\d))', ',', t)
    t = re.sub(r'(?<=\d)\s*\.\s*(?=\d)(?!\d{1,2}\s*\.)', '.', t)
    return t


def kind(text):
    """'permit'(허가증·승인 공문) / 'app'(수집신청서) / None"""
    t = tight(clean(text))
    if '수집' not in t or re.search(r'증명서?(?:발급)?신청서|발급신청내용|증명번호|증명서발급내역', t[:420]) and '수집허가증' not in t[:420]:
        return None
    if re.search(r'귀하', t) and re.search(r'제목.{0,60}수집.{0,12}(?:허가|승인|변경신고)', t) and '신청합니다' not in t:
        return 'permit'
    if re.search(r'수집예정수량', t) and re.search(r'수집(?:기간)?(?:승인|허가)일로부터|별도수집또는변경|본수\(본\)|첨부서류|신청\(신고\)내용', t):
        return 'app'
    if re.search(r'허가수량|수집허가증|수집(?:신청서?|신고)?(?:등)?승인|수집허가(?:알림|통보|증)|승인내역|수집량', t):
        return 'permit'
    return None


def _tol(*v):
    return 0.1001 if all(abs(x * 10 - round(x * 10)) < 1e-6 for x in v) else 0.0101


def _triple(values, near=None):
    """합계 = 침 + 활이 되는 세 수(적힌 순서: 합계가 앞이거나 뒤)."""
    out = []
    for i in range(len(values)):
        for j in range(len(values)):
            for k in range(len(values)):
                if len({i, j, k}) < 3 or not (j < k):
                    continue
                t, c, b = values[i], values[j], values[k]
                if t >= 5 and c > 0 and b > 0 and any(x != int(x) for x in (t, c, b)) and abs(t - c - b) <= _tol(t, c, b) and k - j <= 2 and min(abs(i - j), abs(i - k)) <= 3:
                    out.append((t, c, b))
    return list(dict.fromkeys(out))


def read(text):
    """한 쪽에서 {칸: 값}."""
    k = kind(text)
    if not k:
        return {}
    raw = clean(text)
    t = tight(raw)
    out = {'kind': k}
    if k == 'permit':
        zone = t
    else:
        zone = t[t.find('수집예정수량'):] if '수집예정수량' in t else t
        zone = re.split(r'별도수집|첨부서류|작성방법', zone)[0]
    # 면적
    for pat in (r'수집면적[:：]?(?:총)?(' + _N + r')(㎡|m2|m²|ma|mt|rn2|m|ha|㏊)', r'수집면적\((㎡|m2|m²|m|ha|㏊)\)[:：]?(' + _N + r')'):
        m = re.search(pat, t, re.I)
        if m:
            v, u = (m[1], m[2]) if re.match(r'\d', m[1]) else (m[2], m[1])
            a = num(v) * (10000 if u.lower() in ('ha', '㏊') else 1)
            if 100 <= a <= 5e7:
                out['collectAreaM2'] = round(a, 2)
            break
    m = re.search(r'수집면적[:：]?(\d+(?:\.\d+)?)만(?:㎡|m2|m²)', t)
    if m:
        out['collectAreaM2'] = round(num(m[1]) * 10000, 2)
    if not 100 <= out.get('collectAreaM2', 100) or out.get('collectAreaM2', 0) > 3e6 or 'collectAreaM2' not in out:
        out.pop('collectAreaM2', None)
        # ㎡가 ‘m•’ ‘m』’로 깨진 스캔: 허가증의 벌채·수집면적처럼 같은 값이 두 번 나오거나, 신청서에 콤마 정수가 하나뿐일 때
        big = re.findall(r'(?<![\d.,])(\d{1,3}(?:,\d{3})+)(?![\d.,])' + (r'(?=m|㎡|rn|ma)' if k == 'permit' else ''), zone)
        big = [num(x) for x in big if 300 <= num(x) <= 3e6]
        ha = re.findall(r'(?<![\d.])(\d{1,3}(?:\.\d{1,4})?)(?:ha|㏊)', zone)
        if len(set(big)) == 1 and (k == 'app' or len(big) >= 2):
            out['collectAreaM2'] = big[0]
        elif not big and k == 'permit' and len(set(ha)) == 1:
            out['collectAreaM2'] = round(num(ha[0]) * 10000, 2)
    # 이름과 단위가 붙은 침·활엽수
    named = {}
    for key, word in (('plannedConifer', '침엽수'), ('plannedBroadleaf', '활엽수')):
        got = {num(x) for x in re.findall(word + r'(?:\([^)]{0,20}\))?[:：]?(' + _N + r')(?:톤|ton)', zone, re.I)}
        if len(got) == 1:
            named[key] = got.pop()
    nums = [num(x) for x in re.findall(r'(?<![\d.,/-])(?:' + _N + r')(?![\d,/-])', re.sub(r'20\d\d\s*[.년]\s*\d{1,2}\s*[.월]\s*\d{1,2}\s*[.일]?|\d{2,3}-\d{3,4}-\d{4}|산\s*\d+(?:-\d+)?', ' ', _zone(raw, k)))]
    big = [v for v in nums if v >= 0.5]
    trio = _triple(big)
    if len(trio) > 1:                      # 면적·본수가 우연히 맞는 짝을 거른다: 소수점 있는 짝 우선
        dec = [x for x in trio if any(v != int(v) for v in x)]
        trio = dec or trio
        trio = sorted(trio, key=lambda x: -x[0])[:1] if len({x[0] for x in trio}) == 1 or k == 'app' else trio
    survey = k == 'app' and ('잔존재적' in t or '표준지' in t)      # 예정수량조사서 쪽의 재적 합은 중량이 아니다
    row = re.search(r'합\s*계\s*활\s*엽\s*수\s+(?:(' + _N + r')\s+)?(?:(' + _N + r')\s+)?(' + _N + r')\s+(' + _N + r'|-)(?![\d.,])', raw) if k == 'app' and not survey else None
    if row:
        T, b = num(row[3]), 0.0 if row[4] == '-' else num(row[4])
        rest = [v for v in nums if abs(v - (T - b)) <= _tol(T, b, v)]
        if T >= 5 and 0 <= b <= T and rest:
            out.update(approvedTotal=T, plannedConifer=rest[0], plannedBroadleaf=b)
            if row[1] and row[2] and 0.5 <= T / max(num(row[2]), .01) <= 1.0001:
                out['logVolume'] = num(row[2])
    if survey:
        trio, named = [], {}
    if k == 'permit' and re.search(r'중량\(톤\)', t) and len(named) < 2:
        c, b = (re.findall(w + r'(' + _N + r')', t) for w in ('침엽수', '활엽수'))
        if len(set(c)) == len(set(b)) == 1 and '.' in c[0] and '.' in b[0]:
            named = {'plannedConifer': num(c[0]), 'plannedBroadleaf': num(b[0])}
    if 'approvedTotal' in out:
        pass
    elif len(trio) == 1:
        T, c, b = trio[0]
        # 머리글 순서가 활엽수·침엽수인 양식은 드물어 ‘침엽수’가 앞일 때만
        if zone.find('활엽수') == -1 or zone.find('침엽수') == -1 or zone.find('침엽수') < zone.find('활엽수'):
            out.update(approvedTotal=T, plannedConifer=c, plannedBroadleaf=b)
        else:
            out.update(approvedTotal=T, plannedConifer=b, plannedBroadleaf=c)
    elif len(named) == 2:
        out.update(named, approvedTotal=round(sum(named.values()), 2))
    elif named and len(re.findall('침엽수|활엽수', zone)) == 1:
        key, v = next(iter(named.items()))
        other = 'plannedBroadleaf' if key == 'plannedConifer' else 'plannedConifer'
        out.update({key: v, other: 0.0, 'approvedTotal': v})
    if 'approvedTotal' not in out and k == 'app' and not survey:
        out.update(_spread(raw, t))
    if 'approvedTotal' not in out and not survey:
        out.update(_one_kind(raw, k, zone))
    if k == 'permit' and 'approvedTotal' not in out:
        ton = {num(x) for x in re.findall(r'\((' + _N + r')(?:톤|t(?![a-z]*\d)|ton)', t, re.I) if '.' in x}
        if len(ton) == 1:
            out['approvedTotal'] = ton.pop()
    if k == 'permit' and 'approvedTotal' not in out:
        out.update(_cells(raw))
    if k == 'permit':
        from .permit_units421 import pairs
        pv = set(pairs(raw))
        m = re.search(r'재적\((?:㎥|m3|m³)\)중량\(톤\)', t)
        if m and not pv:
            r = re.search(r'(?:' + _N + r')\s*(?:ha|㏊|㎡)\s+(' + _N + r')\s+(' + _N + r')(?![\d.])', raw)
            if r and 0.5 <= num(r[2]) / max(num(r[1]), .01) <= 1.0001:
                pv = {(num(r[1]), num(r[2]))}
        pv = {p for p in pv if 'approvedTotal' not in out or abs(p[1] - out['approvedTotal']) <= .0151} or pv
        if len(pv) == 1:
            v, w = pv.pop()
            if 'approvedTotal' not in out or abs(out['approvedTotal'] - w) <= .0151 or abs(out['approvedTotal'] - v) <= .0151:
                if abs(out.get('approvedTotal', w) - w) > .0151:
                    out.pop('plannedConifer', None)
                    out.pop('plannedBroadleaf', None)
                out['approvedTotal'], out['logVolume'] = w, v
    # 재적
    T = out.get('approvedTotal')
    cubic = [num(x) for x in re.findall(r'(' + _N + r')(?:㎥|m³|m3|㎡³)', t, re.I)]
    cubic += [num(x) for x in re.findall(r'재적\((?:㎥|m³|m3|m.?|rd|d)\)[:：]?(' + _N + r')', t, re.I)]
    if T and 'logVolume' not in out:
        fit = [v for v in cubic if 0.6 <= T / v <= 1.05] or [v for v in big if v != int(v) and v not in (T, out.get('plannedConifer'), out.get('plannedBroadleaf')) and 0.6 <= T / v <= 1.0 and v != out.get('collectAreaM2')]
        fit = list(dict.fromkeys(fit))
        if len(fit) == 1:
            out['logVolume'] = fit[0]
    # 목적·작업종
    if k == 'permit':
        m = re.search(r'벌채목적', t)
        area = t[m.end():m.end() + 260] if m else ''
        marks = [p for p, pat in _PURPOSE if re.search(pat, area)]
        if marks and len(marks) <= 3:
            out['purposeText'] = ' · '.join(marks)
        elif re.search(r'산불피해지(?:의)?산물|산불피해목', t):
            out['purposeText'] = '산불 피해목'
    else:
        ticks = re.findall(r'[\[(]\s*[√✓✔VvⅤⅥ∨■]\s*[\])]?\s*([^\[\n]{2,16})', raw)
        marks = [p for p, pat in _PURPOSE if any(re.search(pat, tight(x)) for x in ticks)]
        if marks:
            out['purposeText'] = ' · '.join(marks)
    return out


_ZERO = r'(?:-|0(?:\.0+)?|ㅡ|–)'


def _spread(raw, t):
    """칸이 줄 밖으로 흩어진 신청서: ‘(㎡) 합계 활엽수 / 60,000 505.3 367.4 … 침엽수 / 555.29 137.9’."""
    body = raw
    body = re.sub(r'20\d\d\s*[.년]\s*\d{0,2}\s*[.월]?\s*\d{0,2}\s*[.일]?|\d{2,3}-\d{3,4}-\d{4}', ' ', body)
    v = [num(x) for x in re.findall(r'(?<![\d.,/-])(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{1,3}(?![\d,/-])', body)]
    hits = {(a, *sorted((b, c))) for i, a in enumerate(v) for j, b in enumerate(v) for c in v[j + 1:] if i != j and b > 0 and c > 0 and abs(a - b - c) <= _tol(a, b, c)}
    if len(hits) != 1:
        return {}
    T, x, y = hits.pop()
    i = v.index(T)
    nxt = v[i + 1] if i + 1 < len(v) else None
    if re.search(r'합계활엽수', t) and nxt in (x, y):
        b, c = nxt, (y if nxt == x else x)
    elif re.search(r'합계침엽수', t) and nxt in (x, y):
        c, b = nxt, (y if nxt == x else x)
    else:
        return {'approvedTotal': T}
    return dict(approvedTotal=T, plannedConifer=c, plannedBroadleaf=b)


def _one_kind(raw, k, zone):
    """침엽수나 활엽수 한쪽뿐인 신청: ‘753.88 640.80 640.80 -’, ‘합계 180.48 180.48 활엽수 0.00’."""
    s = re.sub(r'\s+', ' ', _zone(raw, k))
    s = re.sub(r'(?<![가-힣])(?:합 ?계|침 ?엽 ?수|활 ?엽 ?수|중 ?량|수집기간)', lambda m: {'합': 'T', '침': 'C', '활': 'B', '중': 'W', '수': 'P'}[m[0][0]], s)
    n = r'(\d{1,3}(?:,\d{3})*\.\d{1,2}|\d+\.\d{1,2}|\d{1,3}(?:,\d{3})+)'
    m = re.search(n + r' \1 ' + _ZERO + r'(?![\d.,])', s)
    if m:
        v = num(m[1])
        return dict(approvedTotal=v, plannedConifer=v, plannedBroadleaf=0.0)
    m = re.search(n + r' ' + _ZERO + r' \1(?![\d.,])', s)
    if m:
        v = num(m[1])
        return dict(approvedTotal=v, plannedConifer=0.0, plannedBroadleaf=v)
    for pat, con in ((r'T\W{0,4}' + n + r'\W{0,4}(?:C\W{0,4})?\1\W{0,4}B\W{0,4}' + _ZERO, True), (r'T\W{0,4}' + n + r'\W{0,4}C\W{0,4}\1', True),
                     (n + r'\W{0,4}T\W{0,4}\1\W{0,12}C\W{0,4}\1', True), (r'T\W{0,4}' + n + r'\W{0,4}B\W{0,4}\1', False)):
        m = re.search(pat, s)
        if m:
            v = num(m[1])
            return dict(approvedTotal=v, plannedConifer=v if con else 0.0, plannedBroadleaf=0.0 if con else v)
    if k == 'app':
        m = re.search(n + r' \1(?: P| |$)', s)
        if m and num(m[1]) >= 5:
            return dict(approvedTotal=num(m[1]), oneKind=True)      # 침·활 어느 쪽인지는 수종으로 정한다
    return {}


def _cells(raw):
    """허가증 ‘수종 | 수량(톤)’ 칸: 수종별 값을 침·활로 나누고 ‘계’와 맞는지 본다."""
    from . import species
    m = re.search(r'수\s*량\s*\(\s*(톤|㎥|m³|m3)\s*\)(.*?)(?:수\s*집\s*기\s*간|$)', raw, re.S)
    inline = False
    loose = False
    if not m:
        m = re.search(r'수\s*량\s*\(()[^)]{1,12}\)(.*?)(?:수\s*집\s*기\s*간|$)', raw, re.S)
        if not m:
            return {}
        inline, loose = True, not re.search(r'\d\s*톤', m[2])      # 단위를 고르지 않은 ‘수량(㎥,본,톤)’
    body = re.sub(r'\s+', ' ', m[2])
    if inline:
        body = re.sub(r'(\d)\s*톤', r'\1 ', body)
    got, total = [], None
    for name, v in re.findall(r'([가-힣][가-힣 ,·․/]{0,40}?(?:외 ?\d{0,2}종?)?)\s*(' + _N + r')(?!\s*[-.]\d|\d)', body):
        w, v = tight(name), num(v)
        if re.search(r'(?:합계|총계|계)$', w):
            total = v
        elif re.search(r'(?:나무류?|엽수류?|백합|편백|송|기활|신갈|상수리|굴참|밤)(?:외\d*종?)?$', w) and v:
            got.append((name.strip(), v))
    if not got or (total is not None and abs(sum(v for _, v in got) - total) > 0.0151):
        return {}
    T = round(sum(v for _, v in got), 2)
    if T < 5:
        return {}
    if loose:
        if '㎥' in m[2]:
            return {}
    if not inline and m[1] != '톤':
        return {'logVolume': T}
    out = {'anyUnit' if loose else 'approvedTotal': T}
    kinds = []
    for w, v in got:
        last = re.split(r'바이오매스', w)[-1]
        one = [x for x in re.split(r'[,·․/\s]+', last.strip()) if x]
        con = {('엽' not in x and '활' not in x and bool(re.search(r'소나무|침엽|편백|낙엽송|잣|해송|곰솔|리기다|삼나무', x))) or '침엽' in x for x in one}
        if len(con) != 1 or re.search(r'외(?:\s|$|\d)', last):
            return out
        kinds.append((con.pop(), v))
    out['plannedConifer'] = round(sum(v for c, v in kinds if c), 2)
    out['plannedBroadleaf'] = round(T - out['plannedConifer'], 2)
    return out


def _zone(raw, k):
    if k == 'app':
        m = re.search(r'수\s*집\s*예\s*정\s*수\s*량', raw)
        raw = raw[m.end():] if m else raw
        return re.split(r'첨\s*부\s*서\s*류|작\s*성\s*방\s*법', raw)[0]
    return raw


# ------------------------------------------------------------------ 장부 채우기
_LABEL = {'approvedTotal': '수집 허가수량 계(톤)', 'plannedConifer': '수집예정량 침엽수(톤)', 'plannedBroadleaf': '수집예정량 활엽수(톤)',
          'logVolume': '수집예정 원목 재적(㎥)', 'collectAreaM2': '수집면적(㎡)', 'purposeText': '벌채목적'}


def _candidates(case):
    from . import cert_permit341, parcel
    out = []
    for d in case.docs:
        if not getattr(d, 'in_scope', True) or getattr(d, 'wrong_round', False) or not getattr(d, 'pages', None):
            continue
        if d.group in ('weigh', 'tax', 'photo', 'register', 'seal') or cert_permit341.is_issued(d):
            continue
        texts = d.all_page_texts()
        for i, text in enumerate(texts):
            rec = read(text)
            if len(rec) < 2:
                continue
            try:
                site = cert_permit341.site(text, case.parcel)
            except Exception:  # noqa: BLE001
                site = None
            if site and case.parcel and not parcel.same(site, case.parcel):
                continue
            if rec.get('approvedTotal', 5) < 5:
                for key in ('approvedTotal', 'plannedConifer', 'plannedBroadleaf'):
                    rec.pop(key, None)
            rec['src'] = (d, i)
            rec['sure'] = bool(site)
            rec['named'] = any(parcel.same(p, case.parcel) for p in parcel.find_all(d.name)) if case.parcel else False
            rec['changed'] = bool(re.search('변경', d.name + tight(text)[:200]))
            out.append(rec)
    return out


def fill(case):
    """빈칸과 소수점·단위를 놓친 값만 고친다. 맞는 값은 그대로 둔다."""
    L = case.L
    try:
        recs = _candidates(case)
    except Exception as exc:  # noqa: BLE001
        L.note(f'허가증 칸 다시 읽기를 건너뛰었습니다({type(exc).__name__}).', '판독')
        return
    if not recs:
        return
    done = []

    def locked(key):
        f = L.facts.get(key)
        return f is not None and f.status == '직접입력'

    def put(key, value, rec, note=''):
        if value is None or locked(key):
            return
        d, i = rec['src']
        what = '수집허가증·승인 공문' if rec['kind'] == 'permit' else '수집신청서'
        L.put(key, value, _LABEL[key], Source(d.name, f'{i + 1}쪽 {what}', sha256=d.sha256),
              status='확인' if rec['kind'] == 'permit' else '참고', override=True, note=note or '4.0.21: 칸 이름과 합계로 다시 읽음')
        L.facts[key].need = ''
        own = getattr(case, 'official344', None)
        if isinstance(own, dict) and (own.get(key, 0) is None or key in ('approvedTotal', 'logVolume')):
            own.pop(key, None)
        done.append(_LABEL[key])
    near = lambda a, b, e=0.0151: a is not None and b is not None and abs(a - b) <= e
    permits = [r for r in recs if r['kind'] == 'permit']
    apps = [r for r in recs if r['kind'] == 'app']

    def choose(key, test=lambda r: True):
        """공문 먼저, 그다음 신청서. 값이 하나로 모일 때만. 여럿이면 변경 공문의 값."""
        for group in (permits, apps):
            rows = [r for r in group if r.get(key) is not None and test(r)]
            for part in (rows, [r for r in rows if r['sure']], [r for r in rows if r['named']], [r for r in rows if r['changed']]):
                if part and all(near(part[0][key], r[key]) if isinstance(r[key], (int, float)) else part[0][key] == r[key] for r in part):
                    return part[0]
        return None

    # 1) 허가수량(톤). 이번 계근량의 1/1.3보다 작거나(최대 인증 130%) 원목 재적과 맞지 않는 값은 후보에서 뺀다
    weighed = sum((x.get('accept') or x.get('net') or 0) for x in getattr(case, 'rows', []) or [] if isinstance(x.get('accept') or x.get('net') or 0, (int, float)))
    weighed = weighed / 1000 if weighed > 20000 else weighed
    known = L.get('logVolume')

    def fits(v, vol=None):
        vol = vol or known
        return v is not None and v >= 5 and (not weighed or v * 1.31 >= weighed) and (not vol or 0.5 <= v / vol <= 1.06)
    for x in recs:
        if x.get('approvedTotal') is not None and not fits(x['approvedTotal'], x.get('logVolume')):
            for key in ('approvedTotal', 'plannedConifer', 'plannedBroadleaf', 'logVolume', 'oneKind'):
                x.pop(key, None)
    # 다른 쪽이 ‘재적 379.42㎥ = 325.77톤’으로 나눠 적었는데 379.42를 합계로 읽은 쪽은 재적표다(부용리 434-2)
    cubic = [(x['logVolume'], x['approvedTotal']) for x in recs if x.get('logVolume') and x.get('approvedTotal') and not near(x['logVolume'], x['approvedTotal'])]
    for x in recs:
        if x.get('approvedTotal') is not None and any(near(x['approvedTotal'], v) for v, _ in cubic):
            for key in ('approvedTotal', 'plannedConifer', 'plannedBroadleaf', 'logVolume', 'oneKind'):
                x.pop(key, None)
    # 앞 단계의 침·활 합계, 또는 서로 다른 두 문서가 같은 합계를 적었으면 그 합계만 남긴다(표 한 줄만 읽힌 허가증 제외: 신정리 산230)
    pc0, pb0 = L.get('plannedConifer'), L.get('plannedBroadleaf')
    have = [r for r in recs if r.get('approvedTotal') is not None]
    anchor = next((r['approvedTotal'] for r in have if pc0 is not None and pb0 is not None and near(r['approvedTotal'], pc0 + pb0, 0.11)), None)
    if anchor is None and not any(r['changed'] for r in have):
        anchor = next((a['approvedTotal'] for a in have for b in have if a['src'][0] is not b['src'][0] and a['kind'] != b['kind']
                       and near(a['approvedTotal'], b['approvedTotal'], 0.11)), None)
    if anchor is not None:
        for r in have:
            if not near(r['approvedTotal'], anchor, 0.11) and r['approvedTotal'] < anchor:
                for key in ('approvedTotal', 'plannedConifer', 'plannedBroadleaf', 'logVolume', 'oneKind'):
                    r.pop(key, None)
    cur = L.get('approvedTotal')
    best = choose('approvedTotal')
    if best is not None:
        v = best['approvedTotal']
        if cur is None:
            put('approvedTotal', v, best)
        elif not near(cur, v):
            ratio = cur / v if v else 0
            if any(abs(ratio / k - 1) < 0.002 for k in (10, 100, 1000, .1, .01, .001)):
                L.note(f'허가수량 {cur:,.2f}은 소수점이 빠진 판독이라 {v:,.2f}톤으로 바로잡았습니다.', '수량')
                put('approvedTotal', v, best, '소수점 판독 바로잡음')
            elif any(x is not None and (near(cur, x) or (cur == int(cur) and cur == int(x) and x != int(x)))      # ‘261.64㎥’의 소수점 뒤가 깨져 261로 읽힌 재적(삼덕리 산178)
                     for x in (best.get('logVolume'), L.get('logVolume'))):
                L.note(f'허가수량 {cur:,.2f}은 재적(㎥)이라 {v:,.2f}톤으로 바로잡았습니다.', '수량')
                put('approvedTotal', v, best, '재적과 톤 구분')
            elif best['kind'] == 'permit' and not fits(cur) and fits(v):
                L.note(f'허가수량 {cur:,.2f}은 공문·신청서의 합계와 달라 {v:,.2f}톤으로 바로잡았습니다.', '수량')
                put('approvedTotal', v, best, '공문과 신청서 합계')
    if L.get('approvedTotal') is None:
        # 단위를 고르지 않은 허가증 값: 신청서 재적보다 작으면 톤
        vol = L.get('logVolume') or next((r['logVolume'] for r in apps if r.get('logVolume')), None)
        for r in permits:
            v = r.get('anyUnit')
            if v and vol and 0.5 <= v / vol <= 0.97:
                put('approvedTotal', v, r, '허가증 수량이 신청 재적(㎥)보다 작아 톤으로 봄')
                r['approvedTotal'] = v
                break
    total = L.get('approvedTotal')
    if total is None:
        _rest(case, choose, put, L)
        _tell(L, done)
        return
    same = lambda r: near(r.get('approvedTotal'), total, 0.1101)
    # 2) 침·활엽수 — 합이 허가수량과 맞을 때만
    pc, pb = L.get('plannedConifer'), L.get('plannedBroadleaf')
    if pc is None or pb is None or abs(pc + pb - total) > max(0.05, total * 0.002):
        r = choose('plannedConifer', lambda r: same(r) and r.get('plannedBroadleaf') is not None)
        if r is not None:
            put('plannedConifer', r['plannedConifer'], r)
            put('plannedBroadleaf', r['plannedBroadleaf'], r)
        elif any(r.get('oneKind') and same(r) for r in apps):
            from . import species
            names = [x for x in re.split(r'[,·․/ ]+', str(L.get('speciesText') or L.get('approvedSpeciesText') or '')) if x]
            con = [bool(species.conifer(x)) or '소나무' in x for x in names]
            if names and len(set(con)) == 1 and not any('외' in x for x in names):
                r = next(r for r in apps if r.get('oneKind') and same(r))
                put('plannedConifer', total if con[0] else 0.0, r, f'수종이 {", ".join(names)}뿐')
                put('plannedBroadleaf', 0.0 if con[0] else total, r, f'수종이 {", ".join(names)}뿐')
        if L.get('plannedConifer') is None or L.get('plannedBroadleaf') is None:
            pair = _split(case, total)
            if pair:
                r = dict(kind='app', src=pair[2])
                put('plannedConifer', pair[0], r)
                put('plannedBroadleaf', pair[1], r)
    # 3) 원목 재적
    vol = L.get('logVolume')
    if vol is None or not 0.5 <= total / vol <= 1.06:
        r = choose('logVolume', same)
        if r is not None:
            put('logVolume', r['logVolume'], r)
    _rest(case, choose, put, L)
    _tell(L, done)


def _split(case, total):
    """허가 합계는 아는데 침·활이 흩어진 서류: ‘활엽수 64.24’와 나머지 28.34가 함께 적힌 경우."""
    found = {}
    for d in case.docs:
        if not getattr(d, 'in_scope', True) or not getattr(d, 'pages', None) or d.group in ('weigh', 'tax', 'photo', 'register', 'seal'):
            continue
        pages = [tight(clean(x)) for x in d.all_page_texts()]
        seen = [num(x) for x in re.findall(r'(?<![\d.,])(?:' + _N + r')(?![\d,])', '\n'.join(clean(x) for x in d.all_page_texts())) if '.' in x]
        if not any(abs(x - total) <= .0151 for x in seen):
            continue
        for i, t in enumerate(pages):
            for word, con in (('침엽수', True), ('활엽수', False)):
                for x in re.findall(word + r'[:：]?(' + _N + r')', t):
                    v = num(x)
                    other = round(total - v, 2)
                    if '.' in x and 0 < v < total and any(abs(y - other) <= .0151 for y in seen):
                        found[(v, other) if con else (other, v)] = (d, i)
    keys = list(found)
    if keys and all(abs(k[0] - keys[0][0]) <= .0301 for k in keys):
        return (*keys[0], found[keys[0]])
    return None


def _rest(case, choose, put, L):
    area = L.get('collectAreaM2')
    fell0 = L.get('fellingAreaHa')
    if area and area < 100 and fell0 and abs(area - fell0) < 1e-6:
        r = L.facts['collectAreaM2']
        if r.status != '직접입력':
            L.put('collectAreaM2', round(area * 10000, 2), _LABEL['collectAreaM2'], r.sources[0] if r.sources else None, status=r.status, override=True, note='ha로 적힌 값을 ㎡로 바꿈')
            area = L.get('collectAreaM2')
    if not area or area < 100 or area in (L.get('logVolume'), L.get('approvedTotal')):
        r = choose('collectAreaM2')
        if r is not None and r['collectAreaM2'] not in (L.get('logVolume'), L.get('approvedTotal')):
            put('collectAreaM2', r['collectAreaM2'], r)
        elif area and area == L.get('logVolume') and not (L.facts['collectAreaM2'].status == '직접입력'):
            L.facts.pop('collectAreaM2')           # 재적을 면적으로 읽은 값은 쓰지 않는다
    fell = L.get('fellingAreaHa')
    now = L.get('collectAreaM2')
    if fell is not None and now and (fell < 0.01 or fell in (L.get('logVolume'), L.get('approvedTotal'))):
        L.put('fellingAreaHa', round(now / 10000, 6), '벌채면적(ha)', L.facts['collectAreaM2'].sources[0], status='참고', override=True, note='수집면적과 같은 값')
    if not L.get('purposeText') and not L.get('purpose'):
        r = choose('purposeText')
        if r is not None:
            put('purposeText', r['purposeText'], r)


def _tell(L, done):
    if done:
        L.note('허가증·수집신청서를 칸 이름과 합계로 다시 읽어 채웠습니다: ' + ', '.join(dict.fromkeys(done)) + '.', '판독')
