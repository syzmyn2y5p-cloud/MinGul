"""4.0: 글자 사이가 벌어지거나 줄이 갈린 스캔 공문·허가증·야장에서 앞 단계가 놓친 칸을 다시 찾아 채운다.

앞 단계가 이미 확인한 값은 건드리지 않는다. 여기서 채운 값은 근거 위치와 함께 ‘판독’ 메모를 남긴다.
"""
import datetime as _dt
import re

from .ledger import Source

_WORK = '모두베기|골라베기|솎아베기|모수작업|왜림작업|수익간벌|위생간벌|택벌|개벌'
_DATE = r'(20\d\d)[.\-/년](\d{1,2})[.\-/월](\d{1,2})'
_PROV = ('서울특별시|부산광역시|대구광역시|인천광역시|광주광역시|대전광역시|울산광역시|세종특별자치시|경기도|강원특별자치도|강원도|'
         '충청북도|충청남도|전북특별자치도|전라북도|전라남도|경상북도|경상남도|제주특별자치도|충북|충남|전북|전남|경북|경남')


def tight(text):
    return re.sub(r'\s+', '', str(text or ''))


def _docs(case, groups=('permit', 'design')):
    for d in getattr(case, 'docs', []) or []:
        if getattr(d, 'in_scope', True) and getattr(d, 'group', '') in groups and not getattr(d, 'wrong_round', False):
            yield d


def _pages(doc):
    try:
        return list(doc.all_page_texts())
    except Exception:  # noqa: BLE001
        return []


def _clean_line(line):
    """겹쳐 적힌 조각(‘길 길’, ‘북특 북특별 특별’)을 한 번만 남긴 줄 글자."""
    out, right = [], None
    for r in sorted(line.get('runs') or [], key=lambda r: r[0]):
        t = tight(r[4])
        if not t:
            continue
        if right is not None and r[0] < right - 0.5:
            joined = ''.join(out)
            keep = ''
            for k in range(len(t), 0, -1):                 # 앞 조각의 끝과 겹치는 부분은 버린다
                if joined.endswith(t[:k]):
                    keep = t[k:]
                    break
            else:
                keep = '' if t in joined[-len(t) - 2:] else t
            if keep:
                out.append(keep)
        else:
            out.append(t)
        right = max(right or 0, r[2])
    return ''.join(out)


def _period(case):
    for d in _docs(case, ('permit',)):
        for i, text in enumerate(_pages(d)):
            t = tight(text)
            for m in re.finditer(r'(?:허가기간|사업기간|벌채기간|신고기간|작업기간)간?[:：]?' + _DATE + r'[.일~∼〜˜\-–—부터까지]{0,5}' + _DATE, t):
                try:
                    a = _dt.date(int(m[1]), int(m[2]), int(m[3]))
                    b = _dt.date(int(m[4]), int(m[5]), int(m[6]))
                except ValueError:
                    continue
                if a <= b and (b - a).days <= 366 * 6:
                    return a, b, Source(d.name, f'{i + 1}쪽 허가(사업)기간', sha256=d.sha256)
    return None


def _work(case):
    """기초자료 야장의 벌채종. 허가증 아래 기재요령(‘모수작업의 경우…’)은 작업종이 아니다."""
    found = []
    for d in _docs(case, ('design', 'permit')):
        for i, text in enumerate(_pages(d)):
            t = re.sub(r'(?:모수작업|친환경벌채)의경우', '', tight(text))
            for m in re.finditer(r'(?:벌채종|작업종|벌채방법|벌채종류|작업종류)(?:\(벌채율\))?[:：]?(' + _WORK + ')', t):
                found.append((m[1], Source(d.name, f'{i + 1}쪽 벌채종 ‘{m[1]}’', sha256=d.sha256)))
            if d.group == 'design':
                for m in re.finditer(r'(' + _WORK + r')후[가-힣]{1,8}(?:을|를)?식재', t):
                    found.append((m[1], Source(d.name, f'{i + 1}쪽 조사자 의견 ‘{m[0][:20]}’', sha256=d.sha256)))
    kinds = list(dict.fromkeys(k for k, _ in found))
    if len(kinds) == 1:
        return kinds[0], found[0][1]
    return None


def _footnote_only(case, word):
    """word가 허가증 기재요령 문장에만 나오는지."""
    seen = False
    for d in _docs(case):
        for text in _pages(d):
            t = tight(text)
            if word in t:
                seen = True
                if word in re.sub(re.escape(word) + '의경우', '', t):
                    return False
    return seen


def _birth(case):
    hits = {}
    for d in _docs(case, ('permit',)):
        for i, text in enumerate(_pages(d)):
            for m in re.finditer(r'생년월일[:：]?(\d{6})[-–—~]?([1-4])(?!\d)', tight(text)):
                hits[(m[1], m[2])] = Source(d.name, f'{i + 1}쪽 허가증 생년월일', sha256=d.sha256)
    if len(hits) == 1:
        return next(iter(hits.items()))
    return None


def _space_address(t):
    """붙어 읽힌 주소를 행정구역 단위로 띄운다. 형식이 낯설면 그대로 둔다."""
    m = re.match(r'(' + _PROV + r')([가-힣]{1,4}?[시군])([가-힣]{1,4}?구)?(.+)$', t)
    if not m:
        return None
    rest = m[4]
    r = re.match(r'([가-힣]{1,5}?[읍면])?([가-힣0-9]{1,10}?(?:로|길)(?:\d+번?길)?)(\d[\d\-]*)(.*)$', rest)
    if r:
        tail = r[4]
        tail = re.sub(r'^[,.]?', ', ', tail) if tail else ''
        tail = re.sub(r'(동|층)(?=\d)', r'\1 ', tail)
        parts = [m[1], m[2], m[3], r[1], r[2], r[3]]
        return ' '.join(p for p in parts if p) + tail
    r = re.match(r'([가-힣]{1,5}?[읍면동])([가-힣]{1,5}?리)?(산?\d[\d\-]*)(.*)$', rest)
    if r:
        tail = (' ' + r[4].lstrip(',. ')) if r[4] else ''
        return ' '.join(p for p in (m[1], m[2], m[3], r[1], r[2], r[3]) if p) + tail
    return None


def _address(case, holder):
    """허가증의 성명 바로 아래 주소 줄, 없으면 공문 ‘신청인 : 이름(주소)’."""
    name = tight(holder)
    if len(name) < 2:
        return None
    for d in _docs(case, ('permit',)):
        for i, page in enumerate(getattr(d, 'pages', None) or []):
            lines = [_clean_line(l) for l in page.get('lines') or []]
            for k, lc in enumerate(lines):
                cands = []
                if '성명' in lc and name in lc and '생년월일' in lc:
                    cands = lines[k + 1:k + 3]
                m = re.search(r'(?:신청인|신고인|수허가자)[:：]?' + re.escape(name) + r'\((.+?)\)', lc)
                if m:
                    cands = [m[1]]
                for cand in cands:
                    a = re.search(r'(?:' + _PROV + r').+', cand)
                    if a and re.search(r'\d', a[0]) and '산림소재지' not in cand:
                        fixed = _space_address(a[0])
                        if fixed:
                            return fixed, Source(d.name, f'{i + 1}쪽 성명·주소', sha256=d.sha256)
    return None


def _replant(case):
    """모두베기 뒤 다른 수종을 심는 계획이면 수종갱신."""
    for d in _docs(case, ('design', 'permit')):
        for i, text in enumerate(_pages(d)):
            t = tight(text)
            m = (re.search(r'(?:모두베기|개벌)후([가-힣]{1,8}?)(?:을|를)?식재', t) if d.group == 'design'
                 else re.search(r'조림계획획?[:：]?(?:자력|대행|위탁)?조림\(([가-힣,·]{1,12})\)', t))
            if m and not re.search('소나무|해송|곰솔|리기다', m[1]):
                return m[1], Source(d.name, f'{i + 1}쪽 ‘{m[0][:24]}’', sha256=d.sha256)
    return None


def _pine_chip(case):
    """소나무류는 원목까지 파쇄해 처리하라는 조건(재선충 반출금지 구역의 벌채)."""
    for d in _docs(case, ('permit', 'design')):
        for i, text in enumerate(_pages(d)):
            t = tight(text)
            m = (re.search(r'소나무류(?:원목)?.{0,12}파쇄', t)
                 or re.search(r'재선충병?방제지침.{0,40}소나무.{0,12}파쇄', t))
            if m and not re.search('제외|아님|해당없음', t[max(0, m.start() - 6):m.end() + 8]):
                return Source(d.name, f'{i + 1}쪽 ‘{m[0][:36]}’', sha256=d.sha256)
    return None


def _survey_pages(case):
    """산림조사야장 쪽마다 소반·소재지·임령·경급·수고."""
    out = {}
    for d in _docs(case, ('design',)):
        for i, page in enumerate(getattr(d, 'pages', None) or []):
            lines = [tight(l.get('text')) for l in page.get('lines') or []]
            if not any('산림조사야장' in x for x in lines[:4]):
                continue
            rec = dict(src=Source(d.name, f'{i + 1}쪽 산림조사야장', sha256=d.sha256))
            for lc in lines:
                m = re.search(r'임반[:：]?(\d+)[\-–—](\d+)소반[:：]?(\d+)[\-–—](\d+)', lc)
                if m and 'label' not in rec:
                    a, b, c, e = (int(x) for x in m.groups())
                    rec['label'] = f'{a}-{b}-{c}' + (f'-{e}' if e else '')
                m = re.search(r'산림소재지[:：]?(.+?)(?:조사자|$)', lc)
                if m and 'site' not in rec and re.search(r'\d', m[1]):
                    rec['site'] = m[1]
                for key, word in (('age', '임령'), ('height', '수고'), ('dbh', '경급')):
                    m = re.search(word + r'[:：]?(\d{1,3})/(\d{1,3})[~∼〜˜\-–—](\d{1,3})', lc)
                    if m and key not in rec:
                        rec[key] = f'{int(m[1])}/{int(m[2])}~{int(m[3])}'
            if rec.get('label'):
                out.setdefault(rec['label'], rec)
    return out


def _stand(case):
    """조사서 일반현황의 임령·평균 흉고·평균 수고와 소반별 소재지를 야장에서 채운다."""
    L = case.L
    comps = getattr(case, 'comps', None) or []
    pages = _survey_pages(case)
    if not comps or not pages:
        return
    labels = {'age': ('ageText', '임령'), 'dbh': ('avgDbh', '평균가슴높이지름(㎝)'), 'height': ('avgHeight', '평균수고(m)')}
    sites = {}
    for cp in comps:
        rec = pages.get(str(cp.get('label')))
        if not rec:
            continue
        filled = []
        for k, (fact, lab) in labels.items():
            if rec.get(k) and not cp.get(k):
                cp[k] = rec[k]
                filled.append(lab)
                if len(comps) == 1 and not L.get(fact):
                    L.put(fact, rec[k], lab, rec['src'], status='확인', note='4.0: 산림조사야장')
        if filled:
            L.note(f"소반 {cp['label']}의 {', '.join(filled)}을(를) 산림조사야장에서 채웠습니다({rec['src'].label()}).", '판독')
        if rec.get('site'):
            sites[cp['label']] = rec['site']
    if len(comps) > 1 and len({tight(v) for v in sites.values()}) > 1:
        from . import parcel
        main = str(L.get('site') or '')
        prov = re.match(r'(' + _PROV + r')\s', main)
        for cp in comps:
            raw = sites.get(cp['label'])
            if not raw:
                continue
            try:
                p = parcel.parse(raw)
                text = parcel.site_address(p) if p else None
            except Exception:  # noqa: BLE001
                text = None
            if text:
                if prov and not re.match(_PROV, text):
                    text = prov[1] + ' ' + text
                cp['site40'] = text
        if any(cp.get('site40') for cp in comps):
            L.note('소반마다 필지가 달라 조사서 일반현황의 소재지를 야장의 산림소재지대로 나눠 적었습니다: '
                   + ', '.join(f"{cp['label']} {cp['site40']}" for cp in comps if cp.get('site40')), '판독')


def _from_review(case):
    """같은 폴더에 함께 넣은 작성자료(예: 지원 엑셀)는 계산에는 쓰지 않되, 공문·기초자료에서 끝내 못 찾은 칸을 채우는 데 쓴다."""
    docs = getattr(case, 'review40', None) or []
    if not docs:
        return
    from . import independent343, parcel
    L = case.L
    get = L.get
    for d in docs:
        try:
            prior = independent343._read(d, 'collect')
        except Exception:  # noqa: BLE001
            continue
        if not prior:
            continue
        try:
            theirs = parcel.parse(str((prior.get('site') or ('',))[0] or ''))
            if theirs and getattr(case, 'parcel', None) and theirs.key != case.parcel.key:
                L.note(f'{d.name}: 소재지가 이번 현장과 달라 빈칸 채움에 쓰지 않았습니다.', '선택')
                continue
        except Exception:  # noqa: BLE001
            pass

        def val(key):
            v = (prior.get(key) or (None,))[0]
            return None if v in (None, '', '-', 'ㅡ', '미확인') or str(v).startswith('#') else v

        used = []

        def put(fact, label, value, key, note='4.0: 함께 넣은 작성자료의 값(공문·기초자료에서 찾지 못한 칸)'):
            L.put(fact, value, label, Source(d.name, prior[key][1], sha256=d.sha256), status='기존작성본', note=note)
            used.append(label)
        if not get('permitPeriod') and val('permitPeriod') and re.search(_DATE, tight(val('permitPeriod'))):
            put('permitPeriod', '허가기간', str(val('permitPeriod')).strip(), 'permitPeriod')
        if not get('workType') and val('workType'):
            put('workType', '작업종', tight(val('workType')), 'workType')
        if not get('collectPeriod') and val('collectPeriod'):
            put('collectPeriod', '수집기간', str(val('collectPeriod')).strip(), 'collectPeriod', note='첨부 자료의 명시 항목')
        if 'purpose' not in getattr(case, '_fill40', {}):
            marks = ' '.join(str(val(k) or '') for k in ('purpose1', 'purpose2', 'purpose3', 'purpose4'))
            checked = [tight(x) for x in re.findall(r'\[\s*[√✓✔Vv∨]\s*\]\s*([^\[]+)', marks)]
            if checked:
                from .collect import PURPOSES
                picked = [p_ for p_ in PURPOSES if tight(p_) in checked]
                if picked:
                    case._fill40['purpose'] = (' · '.join(picked), Source(d.name, prior['purpose1'][1], sha256=d.sha256),
                                               '함께 넣은 작성자료의 벌채목적 표시')
        for fact, label in (('ageText', '임령'), ('avgDbh', '평균가슴높이지름(㎝)'), ('avgHeight', '평균수고(m)')):
            comps = getattr(case, 'comps', None) or []
            if len(comps) <= 1 and not get(fact) and val(fact):
                put(fact, label, val(fact), fact)
                if comps and not comps[0].get({'ageText': 'age', 'avgDbh': 'dbh', 'avgHeight': 'height'}[fact]):
                    comps[0][{'ageText': 'age', 'avgDbh': 'dbh', 'avgHeight': 'height'}[fact]] = val(fact)
        for key, fact, label in (('delegatorId', 'delegatorId', '위임인 생년월일'), ('delegatorAddress', 'delegatorAddress', '위임인 주소')):
            if key in prior and not get(fact) and not (fact == 'delegatorId' and (get('holderBirth') or get('delegatorBirth6'))) and val(key):
                same = tight((prior.get('holder') or prior.get('delegatorName') or ('',))[0]) == tight(get('holder'))
                if same:
                    put(fact, label, val(key), key)
        if used:
            L.note(f"{d.name}: 공문·기초자료에서 찾지 못한 {', '.join(dict.fromkeys(used))} 칸을 이 파일의 값으로 채웠습니다. 수량 계산에는 쓰지 않았습니다.", '선택')
            d.scope = '빈칸 채움에 사용 · 수량 계산에서는 제외'


def early(case):
    L = case.L
    get = L.get
    found = case._fill40 = {}
    from . import official40
    official40.apply(case)                      # 4.0.1 공문 기준 먼저
    from . import receipt40
    receipt40.apply(case)                       # 4.0.2 스캔 신고수리증 줄 단위 판독
    try:
        if not get('permitPeriod'):
            p = _period(case)
            if p:
                a, b, src = p
                L.put('permitPeriod', f'{a:%Y.%m.%d} ~ {b:%Y.%m.%d}', '허가기간', src, status='확인',
                      note='4.0: 허가증의 허가(사업)기간 줄에서 다시 읽음', override=True)
                L.note('허가기간을 허가증의 기간 줄에서 다시 읽어 채웠습니다. 원본과 한 번 대조하세요.', '판독')
        w = _work(case)
        current = tight(get('workType'))
        if w and (not current or (current != w[0] and _footnote_only(case, current))):
            L.put('workType', w[0], '작업종', w[1], status='확인', note='4.0: 기초자료 야장의 벌채종', override=True)
            if current:
                L.note(f'작업종 ‘{current}’은 허가증 아래 기재요령 문장에서 읽힌 것이라 쓰지 않고, 기초자료 야장의 벌채종 ‘{w[0]}’로 적었습니다.', '판독')
        if not get('holderBirth') and not get('delegatorBirth6') and not get('delegatorId'):
            b = _birth(case)
            if b:
                L.put('delegatorBirth6', b[0], '위임인 생년월일(앞자리)', b[1], status='확인', note='4.0: 허가증 생년월일 칸')
        if not get('delegatorAddress') and get('holder'):
            a = _address(case, get('holder'))
            if a:
                L.put('delegatorAddress', a[0], '위임인 주소', a[1], status='확인',
                      note='4.0: 허가증·공문의 신청인 주소. 글자 사이가 벌어진 스캔이라 띄어쓰기를 다시 맞춤')
                L.note('위임인 주소를 허가증·공문의 신청인 주소에서 채웠습니다. 띄어쓰기를 다시 맞췄으니 원본과 한 번 대조하세요.', '판독')
        _stand(case)
        r = _replant(case)
        if r:
            found['purpose'] = ('수종갱신', r[1], f'벌채 후 ‘{r[0]}’ 식재 계획')
        _from_review(case)
        chip = _pine_chip(case)
        if chip and not getattr(case, 'pine_wilt', False) and not getattr(case, 'fire_damage', False):
            case._pine_chip40 = chip
            case.main_rule = None
    except Exception as exc:  # noqa: BLE001
        L.note(f'보완 판독 중 오류가 있어 건너뛰었습니다({type(exc).__name__}).', '판독')
