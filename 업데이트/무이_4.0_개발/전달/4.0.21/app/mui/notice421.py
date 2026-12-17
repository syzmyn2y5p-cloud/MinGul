"""4.0.21: 증명신청의 벌채 허가번호·일자, 수집 승인번호·일자, 작업종, 본수를 공문과 수집신청서에서 다시 확인한다.

- 벌채 허가(신고)번호: 현장의 ‘수집신청서’에 적어 낸 번호(나라장터 R26TA…, 고시 번호 포함) → 벌채 공문 시행 줄(가장 먼저 나간 것).
- 수집 승인번호·일자: 수집허가·승인 공문 시행 줄(가장 나중 것, 기준 1217).
- 이미 발급된 증명서는 근거로 쓰지 않는다(이번에 만들 서류이므로).
쪽 글자와 크게 다시 읽은 아랫단(footer421)을 같은 방식으로 본다.
"""
import re

from .ledger import Source

_NO = (r'(R\d{2}TA\d{8}[-–—]\d{2}|\d{4}-민원[가-힣]+-[가-힣]+-[\d-]+|국토교통부고시제\d{4}-\d+호|제\d{4}-\d+호|'
       r'[가-힣]{3,8}(?:과|소)[-–—_·~=*]{1,2}\d{2,6}(?!\d))')
_LABEL = r'허[가7][^가-힣\d]{0,3}신[고괴][^가-힣\d]{0,3}또는매[각객].{0,9}?번[호흐]'
_DATE = r'(20\d\d)[.,년/-]{1,2}(\d{1,2})[.,월/-](\d{1,2})'


def tight(t):
    return re.sub(r'(20[23]\d)\.(\d\d)(\d\d)(?!\d)', r'\1.\2.\3', re.sub(r'\s+', '', str(t or '')))


def _dept(name):
    from .stand421 import _DEPT, _dept as near
    name = re.sub(r'[괴피파꽈최괘]$', '과', name)
    depts = _DEPT + ['정원녹지과', '녹지산림과', '녹지공원과', '산림환경과', '세무회계과', '산림관리과', '산림소득자원과']
    for cut in range(0, max(1, len(name) - 2)):
        if name[cut:] in depts:
            return name[cut:]
    if name.endswith('녹지과') and len(name) <= 4:
        return '산림녹지과'
    got = near(name) if len(name) <= 6 else None
    if got:
        return got
    for n in (6, 5, 4):
        tail = name[-n:]
        hit = [d for d in depts if len(d) == n and n >= 5 and sum(a != b for a, b in zip(d, tail)) <= 2 and d[-1] == tail[-1]]
        if len(hit) == 1:
            return hit[0]
    if name.endswith('과') and len(name) >= 3 and sum(a != b for a, b in zip('산림과', name[-3:])) <= 1:
        return '산림과'
    m = re.search(r'([가-힣]{2,3}국유림관리소)$', name)
    return m[1] if m else None


def clean(no):
    """‘산립공원과-4620’ → ‘산림공원과-4620’. 번호 꼴이 아니면 None."""
    t = tight(no)
    if re.fullmatch(r'R\d{2}TA\d{8}[-–—]\d{2}', t):
        return re.sub('[–—]', '-', t)
    m = re.fullmatch(r'([가-힣]{3,12})[-–—_·~=*]{1,2}(\d{2,6})', t)
    if m:
        d = _dept(m[1])
        # 과 문서번호는 다섯 자리까지다. 여섯 자리는 뒤의 항목 번호 ‘2.’가 붙은 것(산림편백과-18264|2.수허가자)
        return f'{d}-{m[2][:5]}' if d else None
    if re.search(r'또는|매각|일자|수종|신청', t):
        return None
    return t if re.search(r'\d', t) else None


def usable(name, group):
    """근거로 볼 문서인가: 세금계산서·사진·계근·이미 발급된 증명서는 뺀다."""
    if group in ('tax', 'photo', 'weigh', 'register', 'seal'):
        return False
    n = tight(name)
    return not (re.search(r'증명서', n) and not re.search(r'수집(?:허가|신청|승인|신고)', n))


def day(m):
    y, mo, d = (int(x) for x in m)
    return f'{y}.{mo:02d}.{d:02d}' if 2015 <= y <= 2035 and 1 <= mo <= 12 and 1 <= d <= 31 else None


def is_certificate(text):
    t = tight(text)[:700]
    return bool(re.search(r'바이오매스증명서(?!1?부|등)|증명서발급(?:신청서|대장)|발급번호|증명서\(제?20\d\d', t)) and not re.search(r'수집허가증|수집신청서|수집허가신청|수신', t)


def application(pages, place=''):
    """수집신청서 쪽에서 (번호, 일자, 쪽). pages = [(글자, 글자층이 있는가)]"""
    for i, (text, layer) in enumerate(pages):
        t = tight(text)
        if is_certificate(text) or not re.search(r'또는매[각객]', t) or not re.search(r'수집(?:예정|면적|량)|수집\[|수집신청|수집허가', t):
            continue
        if place and place not in t:
            continue                               # 같은 폴더에 섞인 다른 현장 신청서(목동리 폴더의 망화리)
        m = re.search(_LABEL + r'[^가-힣\dR제]{0,3}' + _NO, t) or re.search(r'(R\d{2}TA\d{8}[-–—]\d{2})', t)
        no = clean(m[1]) if m else None
        if not no:
            # 표가 흩어져 읽힌 쪽: 쪽 안의 문서번호가 하나뿐이면 그 번호(‘…호로’ 같은 인용은 뺀다)
            near = {clean(x[1]) for x in re.finditer(_NO + r'(?!호?(?:로|와|에|\())', t) if not x[1].startswith('제')} - {None}
            no = near.pop() if len(near) == 1 else None
        # 다음 칸 이름까지 한 낱말로 붙은 경우와 안내 글자는 clean()이 걸러 낸다
        d = (re.search(r'또는매[각객].{0,9}?일자[^\d]{0,3}' + _DATE, t) or
             re.search(r'신[고괴][^가-힣\d]{0,3}또는(?:매[각객][^\d]{0,9})?' + _DATE + r'[.,]?(?!.{0,2}[~˜∼-])', t))
        if not no and not d:
            continue
        return no, (day(d.groups()) if d else None), i, layer
    return None


_SP = (r'(?:중부지방소나무|강원지방소나무|소나무류|소나무|리기다소나무|리기다|해송|곰솔|잣나무|낙엽송|편백나무|편백|삼나무|참나무류|참나무|상수리나무|상수리|신갈나무|신갈|'
       r'굴참나무|굴참|졸참나무|졸참|갈참나무|갈참|떡갈나무|밤나무|아까시나무|아까시|기타활엽수류|기타활엽수|기활|활엽수|기타침엽수|침엽수)')


def details(pages, place='', area=None):
    """수집신청서의 작업종·수종·본수. 칸 이름 바로 뒤에 붙은 값만 쓴다."""
    out = {}
    for text, _layer in pages:
        t = tight(text)
        if is_certificate(text) or not re.search(r'또는매[각객]', t) or not re.search(r'수집(?:예정|면적|량)|수집신청|수집허가', t) or place and place not in t:
            continue
        m = re.search(r'작업종[:：]?(모두베기|솎아베기|골라베기|모수작업|왜림작업)', t) or re.search(r'(모두베기|솎아베기|골라베기)(?=벌[채재]면적)', t)
        if m:
            out['workType'] = m[1]
        else:                                      # 칸이 흩어져 읽힌 쪽: 쪽 안에 작업종이 한 가지뿐일 때
            kinds = set(re.findall(r'모두베기|솎아베기|골라베기', t))
            if len(kinds) == 1:
                out['workType'] = kinds.pop()
        m = re.search(r'수종[:：]?(' + _SP + r'(?:[,·/]' + _SP + r')*(?:외\d{0,2}종?)?)(?=본수|작업종|벌[채재]|허[가7]|$)', t)
        if not m:
            lists = {x[0] for x in re.finditer('(?:' + _SP + r'[,·/])+' + _SP, t)}
            m = re.match('(.+)', lists.pop()) if len(lists) == 1 else None
        if m:
            out['speciesText'] = re.sub(r'[·/]', ',', m[1])
        m = re.search(r'본수\(본\)[^\d가-힣]{0,2}(\d{1,3}(?:,\d{3})+|\d{2,6})(?![\d.,])', t)
        if m:
            out['fellingCount'] = int(m[1].replace(',', ''))
        elif area:
            m = re.search(r'(?<![\d,.])' + re.escape(f'{area:,.0f}') + r'(\d{1,3}(?:,\d{3})+|\d{2,6})(?![\d.,])', t)
            if m:
                out['fellingCount'] = int(m[1].replace(',', ''))
        if out:
            return out
    return out


def notices(pages, foot):
    """[(종류 'collect'|'fell', 번호, 날짜, 쪽, 확실)]"""
    out, kind, subject = [], None, ''
    for i, (text, _layer) in enumerate(pages):
        t = tight(text)
        if is_certificate(text):
            kind = None
            continue
        m = re.search(r'제목(.{4,70})', t)
        if m:
            subject = m[1]
            kind = ('collect' if re.search(r'미이용|바이오매스|수집(?:을)?(?:허가|승인|변경|신고|신청)', subject) else
                    'fell' if re.search(r'벌채|산림사업|신고수리|경영계획|매각|숲가꾸기|방제|산지전용', subject) else None)
        elif kind is None and re.search(r'바이오매스|미이용', t) and re.search(r'수집', t):
            kind, subject = 'collect', ''
        elif kind is None and re.search(r'신고수리|입목벌채|산림사업신고|벌채허가', t) and not re.search(r'신청서|신고서', t[:400]):
            kind, subject = 'fell', ''
        if kind and re.search(r'수집을?허가|수집허가증|수집승인|미이용산림바이오매스수집', t):
            kind = 'collect'
        if not kind:
            continue
        votes, loose = {}, []
        for w, raw in [('본문', t)] + [(f'{w}', tight(x)) for w, x in foot(i)]:
            if w != '본문':
                x = re.match(r'^[(（]' + _DATE + r'[.,일]*[)）].{0,3}$', raw)
                if x and day(x.groups()):
                    loose.append(day(x.groups()))
            for x in re.finditer(r'(?:(?:시행|시험|시통|행|^|관리카드)[:：]?)([가-힣]{3,9}(?:과|괴|최|피|괘|소)|[가-힣]{3,5}과)[-–—_·~=*]{1,2}(\d{2,6})(?!\d)(.{0,24})', raw):
                if re.match(r'호?(?:\([^)]*\))?호?(?:로|와|에)', x[3]) or re.search(r'호(?:로|와)', x[3][:16]):
                    continue                       # ‘…-1234호로 접수한’은 앞 문서 번호다
                num = x[2]
                if raw.find('관리카드') >= 0 and re.match(r'/\d', x[3]):
                    num = num[:-1]                 # 문서관리카드의 ‘1/2’ 쪽 표시
                num = num[:5]
                d = _dept(x[1])
                if not d or len(num) < 2:
                    continue
                dm = re.match(r'[^\d]{0,3}' + _DATE, x[3])
                votes.setdefault(f'{d}-{num}', [set(), []])
                votes[f'{d}-{num}'][0].add(w)
                if dm and day(dm.groups()):
                    votes[f'{d}-{num}'][1].append(day(dm.groups()))
        if not votes:
            continue
        rank = sorted(votes.items(), key=lambda x: (-len(x[1][0]), '본문' not in x[1][0]))
        no, (ways, days) = rank[0]
        if len(rank) > 1 and len(rank[1][1][0]) == len(ways) and '본문' not in ways:
            continue
        if '본문' not in ways and len(ways) < 2:
            continue
        near = days[0] if days else None
        if not near and loose:
            top = max(set(loose), key=loose.count)
            near = top if loose.count(top) >= 2 and len(set(loose)) == 1 else None
        if not near:
            at = re.search(re.escape(no.split('-')[-1]) + r'(?!\d)', t)
            x = list(re.finditer(r'(?:전결|대결)' + _DATE, t[max(0, at.start() - 130):at.end() + 130])) if at else []
            got = {day(y.groups()) for y in x} - {None}
            near = got.pop() if len(got) == 1 else None
        if not near:
            x = re.search(re.escape(no.split('-')[-1]) + r'.{0,60}?[(（]' + _DATE + r'[.,]?[)）]', t)
            near = day(x.groups()) if x else None
        out.append((kind, no, near, i, len(ways), subject))
        kind = None
    return out


def fix(case):
    """cert.read() 마지막: 빈칸·꼴이 깨진 번호를 채우고 바로잡는다."""
    from . import footer421
    L = case.L
    val = lambda k: L.get(k)
    locked = lambda k: L.facts.get(k) is not None and L.facts[k].status == '직접입력'
    apps, found = [], []
    m = re.findall(r'[가-힣\d]+(?:리|동|가)(?=\s|산|\d|$)', str(case.parcel.display() if getattr(case, 'parcel', None) else ''))
    place = m[-1] if m else ''
    for d in case.docs:
        if not getattr(d, 'pages', None) or not getattr(d, 'in_scope', True) or not usable(d.name, d.group):
            continue
        pages = [(t, len((d.pages[i].get('text') or '').strip()) > 100) for i, t in enumerate(d.all_page_texts())]
        got = application(pages, place) or (application(pages) if place and place in tight(d.name) else None)
        if got:
            apps.append((d, *got))
        if d.group == 'permit' or re.search(r'공문|허가|승인|수리', d.name):
            found += [(d, *x) for x in notices(pages, lambda i, d=d: footer421.lines(d, i) if i < 4 else [])]
    extra = None
    for d in case.docs:
        if getattr(d, 'pages', None) and getattr(d, 'in_scope', True) and usable(d.name, d.group):
            pages = [(t, False) for t in d.all_page_texts()]
            got = details(pages, place, L.get('collectAreaM2')) or (details(pages, '', L.get('collectAreaM2')) if place and place in tight(d.name) else None)
            if got and (extra is None or len(got) > len(extra[1])):
                extra = (d, got)
    d0, got0 = extra or (None, {})
    fields(L, got0, locked, Source(d0.name if d0 else '수집신청서', '수집신청서', sha256=d0.sha256 if d0 else ''))
    decide(L, apps, found, locked, lambda d, i, what: Source(d.name, f'{i + 1}쪽 {what}', sha256=d.sha256), getattr(case, 'official344', None))


def decide(L, apps, found, locked, src, own=None):
    def put(key, value, label, source, note):
        if not value or locked(key) or L.get(key) == value:
            return
        if key.endswith('Date') and L.get(key):
            a, b = (re.sub(r'\D', '', str(x)) for x in (L.get(key), value))
            if len(a) == len(b) and sum(x != y for x, y in zip(a, b)) <= 1:
                return                             # 한 숫자만 다르면 판독 차이로 보고 앞 값을 둔다
        old = L.get(key)
        L.put(key, value, label, source, status='확인', override=True, note=note)
        L.facts[key].need = ''
        if isinstance(own, dict) and key in own:
            own.pop(key, None)
        L.note(f'{label}: {source.label()}에서 ‘{value}’(으)로 ' + (f'바로잡았습니다(앞서 읽은 값 ‘{old}’).' if old else '채웠습니다.'), '판독')
    digits = lambda s: re.sub(r'\D', '', str(s or '').split('-')[-1])
    # 1) 벌채 허가번호
    cur = L.get('permitNo')
    good = clean(cur) if cur else None
    apps = [a for a in apps if a[1] or a[2]]
    pick = next((a for a in apps if a[1] and a[4]), None) or next((a for a in apps if a[1]), None)
    if pick and (pick[4] or not good or digits(cur)[:-1] == digits(pick[1])):
        d, no, dt, i, layer = pick
        same = good == no
        put('permitNo', no, '벌채 허가(신고)번호', src(d, i, '수집신청서 허가번호'), '수집신청서에 적어 낸 번호')
        if dt and (not same or not L.get('permitDate')):
            put('permitDate', dt, '벌채 허가(신고)일자', src(d, i, '수집신청서 허가일자'), '수집신청서에 적어 낸 일자')
    else:
        fell = sorted([x for x in found if x[1] == 'fell'], key=lambda x: x[3] or '9999')
        if fell and not good:
            d, _k, no, dt, i, *_ = fell[0]
            put('permitNo', no, '벌채 허가(신고)번호', src(d, i, '시행번호'), '벌채 공문 시행 줄')
            if dt and not L.get('permitDate'):
                put('permitDate', dt, '벌채 허가(신고)일자', src(d, i, '시행일'), '벌채 공문 시행 줄')
        elif good and good != cur:
            put('permitNo', good, '벌채 허가(신고)번호', L.facts['permitNo'].sources[0], '부서 이름 판독 바로잡음')
    x = next((x for x in found if x[1] == 'fell' and x[2] == L.get('permitNo') and x[3]), None)
    if x:
        put('permitDate', x[3], '벌채 허가(신고)일자', src(x[0], x[4], '시행일'), '벌채 공문 시행 줄(같은 번호)')
    if not L.get('permitDate'):
        a = next((a for a in apps if a[2]), None)
        if a:
            put('permitDate', a[2], '벌채 허가(신고)일자', src(a[0], a[3], '수집신청서 허가일자'), '수집신청서에 적어 낸 일자')
    # 2) 수집 승인번호
    cur = L.get('approvalNo')
    good = clean(cur) if cur else None
    coll = sorted([x for x in found if x[1] == 'collect'], key=lambda x: x[3] or '')
    if coll:
        nos = {x[2] for x in coll}
        last = coll[-1]
        if not good or (len(nos) == 1 and good != last[2] and last[5] >= 2) or (len(nos) > 1 and last[3] and all(x[3] for x in coll) and good != last[2]):
            d, _k, no, dt, i, *_ = last
            put('approvalNo', no, '미이용 수집 승인번호', src(d, i, '시행번호'), '수집 승인 공문 시행 줄')
            if dt:
                put('approvalDate', dt, '미이용 수집 승인일자', src(d, i, '시행일'), '수집 승인 공문 시행 줄')
        else:
            # 허가증 본문 날짜와 공문 시행일이 다르면 시행일을 쓴다(춘산리 4.9 / 4.10)
            x = next((x for x in coll if x[2] == good and x[3]), None)
            if x:
                put('approvalDate', x[3], '미이용 수집 승인일자', src(x[0], x[4], '시행일'), '수집 승인 공문 시행 줄')
    if good and L.get('approvalNo') == cur and good != cur:
        put('approvalNo', good, '미이용 수집 승인번호', L.facts['approvalNo'].sources[0], '부서 이름 판독 바로잡음')


def fields(L, got, locked, source):
    """작업종·수종·본수는 빈칸이거나 크게 틀린 값일 때만 수집신청서 값으로 채운다."""
    for key, label in (('workType', '작업종'), ('speciesText', '수종'), ('fellingCount', '본수')):
        v, cur = got.get(key), L.get(key)
        if not v or locked(key) or cur == v:
            continue
        vague = key == 'speciesText' and re.fullmatch(r'(?:수집)?(?:침엽수|활엽수)류?(?:,(?:침엽수|활엽수)류?)*', tight(cur))
        if cur not in (None, '') and key != 'fellingCount' and not (vague and v != tight(cur)):
            continue
        if cur not in (None, '') and isinstance(cur, (int, float)) and 0.9 <= cur / v <= 1.1:
            continue
        L.put(key, v, label, source, status='확인', override=True, note='수집신청서에 적어 낸 값')
        L.facts[key].need = ''
        L.note(f'{label}: 수집신청서의 ‘{v}’(으)로 ' + ('채웠습니다.' if cur in (None, '') else f'바로잡았습니다(앞서 읽은 값 ‘{cur}’).'), '판독')
    f = L.facts.get('speciesText')
    if f is not None and f.value and '수집' in str(f.value) and not locked('speciesText'):
        f.value = re.sub(r'수집(?=[가-힣])', '', str(f.value))
    if f is not None and f.value and not locked('speciesText'):
        names = [x.strip() for x in re.split(r'[,，]', str(f.value)) if x.strip()]
        if len(set(names)) < len(names) and '(' not in str(f.value):
            f.value = ', '.join(dict.fromkeys(names))
    f = L.facts.get('authority')
    if f is not None and f.value and not locked('authority'):
        f.value = re.sub(r'(?<=[가-힣]{2}[시군구])[수장]$', '', tight(f.value))
