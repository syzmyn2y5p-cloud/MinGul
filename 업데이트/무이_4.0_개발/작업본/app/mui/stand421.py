"""4.0.21: 손글씨·흐린 스캔이라 재적 표를 줄마다 못 읽는 현장도 수량을 비우지 않는다.

1. 조사서 ‘일반현황’ 줄(면적 임령/범위 평균흉고 평균수고 ha당본수 전체본수 ha당재적 전체재적)과
   산림조사야장(임령·수고·경급 평균/범위)을 읽어 빈 임령·흉고·수고·본수·재적을 채운다.
2. 본수·재적은 ha당 값 × 면적으로 검산한 것만 쓴다(표준지 본수를 전체 본수로 쓰던 오류를 막음).
3. 표를 못 읽었거나 표로 계산한 재적이 공문 재적과 크게 다르면, 공문·조사서 합계로 수종별 한 줄(전수)을 만든다.
"""
import re

from .ledger import Source

TRI = re.compile(r'^(\d{1,3})/(\d{1,3})[-~](\d{1,3})$')


def tight(t):
    return re.sub(r'\s+', '', str(t or ''))


def norm(line):
    t = re.sub(r'[∼〜～―—–]', '~', str(line or ''))
    t = re.sub(r'\s*([/~])\s*', r'\1', t)
    t = re.sub(r'(?<=\d)\s*-\s*(?=\d)', '-', t)
    t = re.sub(r'(?<=\d)\s*-\s*(?=\d)|/-(?=\d)', lambda m: '/' if m[0].startswith('/') else '-', t)
    t = re.sub(r'(\d)\s*\.\s*(\d)', r'\1.\2', t)
    return t


def lines_of(doc, i):
    from . import scan333
    out = [l['text'] for l in scan333._lines(doc, i)]
    try:
        out += doc.all_page_texts()[i].splitlines()
    except Exception:  # noqa: BLE001
        pass
    return out


def _f(t):
    return float(t.replace(',', ''))


def general_rows(doc, areas=()):
    """벌채예정수량조사서 일반현황 줄: [dict(area, age, dbh, height, count, vol, page)]"""
    out = []
    areas = [a for a in areas if a]
    for i in range(len(doc.pages)):
        seen = set()
        for raw in lines_of(doc, i):
            t = norm(raw)
            m = re.search(r'(?<![\d.])(\d{1,3}\.\d{1,2})\s+(\d{1,3}/\d{1,3}[-~]\d{1,3})\s+(.+)$', t)
            if not m:
                b = re.search(r'(?<![\d.])(\d{1,3}\.\d{1,2})\s+(\d{1,3}/\S*)\s+((?:\d{1,2}/\d{1,2}[-~]\d{1,2}\s+){2}.+)$', t)
                if not b:
                    continue
                m = b
            area = float(m[1])
            toks = [re.sub(r'^(\d{1,4}),(\d\d)$', r'\1.\2', x.strip('』」|,[]')) for x in m[3].split()]
            means, rest, spans = [], [], []
            for x in toks:
                tri = TRI.match(x)
                if tri and not rest and len(means) < 2:
                    means.append(int(tri[1]))
                    spans.append(x.replace('-', '~'))
                elif re.fullmatch(r'\d{1,2}', x) and not rest and len(means) < 2:
                    means.append(int(x))
                elif re.fullmatch(r'\d{1,3}(?:,\d{3})+|\d{1,6}|\d{1,5}\.\d{1,4}', x.replace('.', ',', 1) if re.fullmatch(r'\d{1,3}\.\d{3}', x) else x):
                    rest.append(x)
            ints = [_f(x.replace('.', ',') if re.fullmatch(r'\d{1,3}\.\d{3}', x) else x) for x in rest
                    if '.' not in x or re.fullmatch(r'\d{1,3}\.\d{3}', x)]
            decs = [_f(x) for x in rest if '.' in x and not re.fullmatch(r'\d{1,3}\.\d{3}', x)]
            d = dict(area=area, age=re.sub('-', '~', m[2]), dbh=means[0] if means else None,
                     height=means[1] if len(means) > 1 else None, count=None, vol=None, page=i + 1, spans=spans if len(spans) == 2 == len(means) else None)
            if d['dbh'] and d['height'] and d['height'] > d['dbh'] and d['height'] > 18:
                d['dbh'], d['height'] = d['height'], d['dbh']
            def total(ns):
                for a, b in zip(ns, ns[1:]):
                    for ha in areas + [area]:
                        if ha and abs(a * ha - b) <= max(1.5, 0.03 * b):
                            return b
                return None
            # 소수점이 빠진 전체 재적(11901 → 119.01)은 ha당 재적으로 되살린다
            if len(decs) == 1 and ints:
                decs += [ints[-1] / 100] if any(abs(decs[0] * ha - ints[-1] / 100) <= 0.5 for ha in areas + [area]) else []
            d['count'], d['vol'] = total(ints), total(decs)
            # 잔존을 뺀 벌채면적 기준으로 적힌 줄: ha당 값과 전체 값의 비가 본수·재적에서 같으면 그 비가 벌채면적이다
            if d['vol'] is None and len(ints) >= 2 and len(decs) >= 2 and ints[0] and decs[0]:
                hn, hv = ints[1] / ints[0], decs[1] / decs[0]
                if 0.3 * area <= hv <= area * 1.01 and abs(hn / hv - 1) <= 0.01:
                    d['count'], d['vol'], d['fell'] = ints[1], decs[1], round(hv, 2)
            if d['vol'] is None and d['count'] is None and len(ints) >= 2 and len(decs) >= 2:
                d['vol'], d['count'] = round(decs[0] * area, 2), ints[1]      # 전체 칸이 임야 전체 값이면 ha당 × 벌채면적
            # 한쪽만 검산되지 않을 때: 마지막 값이 본당 재적으로 그럴듯하면 쓴다
            if d['count'] is None and len(ints) >= 2 and d['vol'] and 0.01 <= d['vol'] / max(ints[-1], 1) <= 2.5:
                d['count'] = ints[-1]
            if d['vol'] is None and len(decs) >= 2 and d['count'] and 0.01 <= decs[-1] / d['count'] <= 2.5:
                d['vol'] = decs[-1]
            key = (area, d['count'], d['vol'])
            if (d['count'] or d['vol'] or d['dbh']) and key not in seen:
                seen.add(key)
                out.append(d)
    best = {}
    for d in out:
        k = (d['page'], d['area'])
        if k not in best or sum(v is not None for v in d.values()) > sum(v is not None for v in best[k].values()):
            best[k] = d
    return list(best.values())


def _ranges(doc, g):
    """일반현황에 평균만 적힌 경우 야장에 따로 떨어진 ‘6-34’ ‘6-15’를 평균이 들어가는 가장 좁은 범위로 짝짓는다."""
    for i in range(len(doc.pages)):
        text = '|'.join(tight(norm(x)) for x in lines_of(doc, i))
        if '야장' not in text[:200]:
            continue
        age = re.sub('~', '-', g['age'].split('/')[-1])
        rs = {(int(a), int(b)) for a, b in re.findall(r'(?:^|\|)(\d{1,2})-(\d{1,2})(?=\||$)', text) if int(a) < int(b) and f'{a}-{b}' != age}
        d = sorted((b - a, a, b) for a, b in rs if a <= g['dbh'] <= b <= 80 and a % 2 == 0 and b % 2 == 0)
        h = sorted((b - a, a, b) for a, b in rs if a <= g['height'] <= b <= 30 and (b - a, a, b) != (d[0] if d else None))
        if d and h:
            return f"{g['dbh']}/{d[0][1]}~{d[0][2]}", f"{g['height']}/{h[0][1]}~{h[0][2]}"
    return None


def field_book(doc):
    """산림조사야장의 임령·수고·경급 평균/범위. 한 쪽에 하나씩."""
    out = []
    for i in range(len(doc.pages)):
        text = '|'.join(tight(norm(x)) for x in lines_of(doc, i))
        if not re.search(r'야장|임분상황|임황|혼효율|경급', text):
            continue
        rec = {'page': i + 1}
        for k, pat in (('age', r'(?:임령|령)(\d{1,3})/?[’\']?(\d{1,3})[-~](\d{1,3})'), ('height', r'수고(\d{1,2})/(\d{1,2})[-~](\d{1,2})'),
                       ('dbh', r'(?:경급|흉고직경)(\d{1,2})/(\d{1,2})[-~](\d{1,2})')):
            m = re.search(pat, text)
            if m:
                a, b, c = map(int, m.groups())
                if b <= a <= c:
                    rec[k] = (a, b, c)
        if len(rec) < 4:
            for k, v in _stacked(lines_of(doc, i), '야장' in text[:160]).items():
                rec.setdefault(k, v)
        if len(rec) >= 3:
            rec['book'] = bool(re.search('야장', text[:160]))
            rec['nums'] = {float(x) for x in re.findall(r'\d+\.\d+', text)}
            out.append(rec)
    real = [r for r in out if r['book']]
    return real or out


def _stacked(lines, book=False):
    """평균과 범위가 위아래로 나뉜 야장·임황조사 표.

    야장: ‘40 14’ / ‘30-50 9-24’ / ‘26’ / ‘14-44’, 임황조사: ‘40 11 16’ / ‘30-50 6-23 6-42’ 또는 ‘소나무 40~50 12/9~13 28/8~36’.
    평균이 범위 안에 있을 때만 쓴다.
    """
    t = [re.sub(r'\s*[-~∼–—]\s*', '-', norm(x)).replace("'", '') for x in lines]
    ok = lambda a, r: r[0] <= a <= r[1] and r[0] < r[1]
    two, three = [], []
    for i, s in enumerate(t):
        rs = [tuple(map(int, r)) for r in re.findall(r'(?<![\d./-])(\d{1,2})-(\d{1,2})(?![\d./-])', s)]
        before = [list(map(int, re.findall(r'(?<![\d./-])\d{1,2}(?![\d./-])', t[j]))) for j in range(max(0, i - 3), i)][::-1]
        four = re.fullmatch(r'\D*(\d{1,2}) (\d{1,2}) (\d{1,2}) (\d{1,2})', s.strip()) if not rs else None
        if four and book:                # 붙임표가 지워진 ‘41 60 8 12’
            g = list(map(int, four.groups()))
            if g[0] < g[1] and g[2] < g[3] and g[1] >= 15 and g[3] <= 35:
                rs = [(g[0], g[1]), (g[2], g[3])]
        if len(rs) >= 3 and rs[0][1] >= 15:
            for b in before:
                for k in range(len(b) - 2):
                    if all(ok(v, r) for v, r in zip(b[k:k + 3], rs[:3])) and rs[1][1] <= 35:
                        three.append({'age': (b[k], *rs[0]), 'height': (b[k + 1], *rs[1]), 'dbh': (b[k + 2], *rs[2])})
                        break
                else:
                    continue
                break
        elif len(rs) == 2 and rs[0][1] >= 15 and rs[1][1] <= 35:
            rec = {}
            for b in before:
                for k in range(len(b) - 1):
                    if ok(b[k], rs[0]) and ok(b[k + 1], rs[1]):
                        rec = {'age': (b[k], *rs[0]), 'height': (b[k + 1], *rs[1])}
                        break
                if rec:
                    break
            if not rec and book:
                for b in before:         # 수고 평균이 안 읽힌 야장은 임령만
                    if len(b) == 1 and ok(b[0], rs[0]) and b[0] >= 15:
                        rec = {'age': (b[0], *rs[0])}
                        break
            if rec:
                d, later = None, t[i + 1:i + 7]
                for j, x in enumerate(later):
                    m = re.fullmatch(r'\D{0,12}(\d{1,2})(?:\D.*)?', x)
                    if d is None and m and not re.search(r'\d-\d|\d\.\d', x):
                        d = int(m[1])
                        continue
                    r = re.search(r'(?<![\d./-])(\d{1,2})-(\d{1,2})(?![\d./-])', x)
                    if not r and book and d is not None:
                        r = re.search(r'(?<![\d./-])(\d{1,2}) (\d{1,2})(?![\d./-])', re.sub(r'\d+\.\d+', '', x))
                    if r and d is not None and ok(d, (int(r[1]), int(r[2]))):
                        rec['dbh'] = (d, int(r[1]), int(r[2]))
                        break
                two.append(rec)
        m = re.search(r'(?<![\d./-])(\d{1,2})(?:-(\d{1,2}))?\s+(\d{1,2})/(\d{1,2})-(\d{1,2})\s+(\d{1,2})/(\d{1,2})-(\d{1,2})(?!\d)', s)
        if m:
            g = [int(x) if x else None for x in m.groups()]
            if ok(g[2], g[3:5]) and ok(g[5], g[6:8]) and g[4] <= 35:
                three.append({'age': (g[0], g[1]) if g[1] else (g[0],), 'height': tuple(g[2:5]), 'dbh': tuple(g[5:8])})
    for r in three:                      # 경급·수고 순서가 바뀐 표: 경급은 짝수이고 더 크다
        h, d = r['height'], r['dbh']
        if len(h) == len(d) == 3 and h[2] > d[2] and not any(v % 2 for v in h):
            r['height'], r['dbh'] = d, h
    if two:
        return two[0]
    return three[0] if len({str(x) for x in three}) == 1 else {}


def _txt(t):
    return None if not t else f'{t[0]}/{t[1]}~{t[2]}' if len(t) == 3 else f'{t[0]}~{t[1]}' if len(t) == 2 else f'{t[0]}'


def plausible(vol, count, area):
    if not vol or not count:
        return False
    return 0.008 <= vol / count <= 3 and (not area or 5 <= vol / area <= 520)


def _src(doc, page, what):
    return Source(doc.name, f'{page}쪽 {what}', sha256=getattr(doc, 'sha256', ''))


def early(case, docs):
    """조사서·야장의 합계와 평균을 장부에 채운다. 공문 값은 바꾸지 않는다."""
    L = case.L
    gen, books = [], []
    for doc in docs:
        if not getattr(doc, 'pages', None) or not getattr(doc, 'in_scope', True) or doc.group not in ('design', 'permit'):
            continue
        try:
            gen += [(doc, g) for g in general_rows(doc, [L.get('fellingAreaHa'), (L.get('fellingAreaM2') or 0) / 10000])]
            books += [(doc, b) for b in field_book(doc)]
        except Exception as exc:  # noqa: BLE001
            L.note(f'{doc.name}: 조사서 합계 줄을 읽는 중 건너뛰었습니다({type(exc).__name__}).', '판독')
    _receipt(case)
    _planned(case)
    if any(b.get('book') for _, b in books):
        books = [x for x in books if x[1].get('book')]
    uniq = {}
    for doc, g in gen:
        uniq.setdefault((g['area'], g['count'], g['vol']), (doc, g))
    gen = list(uniq.values())
    case._gen421 = gen
    case._books421 = books
    whole = [(d, g) for d, g in gen if g['count'] and g['vol']]
    if len(gen) == 1:
        doc, g = gen[0]
        src = _src(doc, g['page'], '벌채예정수량조사서 일반현황')
        sp = g.get('spans')
        if sp and int(sp[0].split('/')[0]) != g['dbh']:
            sp = sp[::-1]
        if not sp and g['dbh'] and g['height']:
            sp = _ranges(doc, g)
        _put_avg(L, g['age'], sp[0] if sp else g['dbh'], sp[1] if sp else g['height'], src)
        if whole:
            f = L.facts.get('fellingCount')
            cur = f.value if f is not None else None
            weak = cur in (None, '') or (not _official(f) and isinstance(cur, (int, float)) and cur < g['count'] * 0.6)
            if weak:
                L.put('fellingCount', float(g['count']), '벌채 본수', src, status='확인', override=True,
                      note='조사서 일반현황의 전체 본수(ha당 본수 × 면적과 맞음)')
                if cur not in (None, ''):
                    L.note(f'벌채 본수: {cur:g}본은 표준지 본수라 조사서의 전체 본수 {g["count"]:,.0f}본으로 적었습니다.', '자동')
            fv = L.facts.get('fellingVolume')
            cv = fv.value if fv is not None else None
            if cv in (None, '') or (isinstance(cv, (int, float)) and not plausible(cv, g['count'], g['area'])):
                L.put('fellingVolume', float(g['vol']), '벌채재적(㎥)', src, status='확인', override=True,
                      note='조사서 일반현황의 전체 재적(ha당 재적 × 면적과 맞음)')
        cur = L.get('fellingAreaHa') or (L.get('fellingAreaM2') or 0) / 10000
        if g.get('fell') and cur and cur < g['fell'] * 0.5 and L.facts.get('fellingAreaM2') is not None:
            _area(L, g['fell'], src, True)
            L.note(f'벌채면적 {cur:g}ha는 잔존면적 칸을 읽은 값이라 조사서의 벌채면적 {g["fell"]:g}ha로 적었습니다.', '자동')
        elif not cur and g['area']:
            _area(L, g.get('fell') or g['area'], src)
    elif len(whole) > 1:
        doc, _ = whole[0]
        src = _src(doc, whole[0][1]['page'], '벌채예정수량조사서 일반현황')
        n, v, a = (sum(g[k] for _, g in whole) for k in ('count', 'vol', 'area'))
        if L.get('fellingCount') in (None, ''):
            L.put('fellingCount', float(n), '벌채 본수', src, status='계산', note='임소반별 합계')
        if L.get('fellingVolume') in (None, ''):
            L.put('fellingVolume', round(v, 2), '벌채재적(㎥)', src, status='계산', note='임소반별 합계')
        if not L.get('fellingAreaHa') and not L.get('fellingAreaM2'):
            _area(L, round(a, 4), src)
    if len(books) > 1:                   # 벌채하는 소반의 야장만
        ha = L.get('fellingAreaHa') or (L.get('fellingAreaM2') or 0) / 10000
        own = [x for x in books if ha and ha in x[1].get('nums', ())]
        books = own if len(own) == 1 else books
    if len(books) == 1 or (books and len({b.get('dbh') for _, b in books}) == 1):
        doc, b = books[0]
        txt = _txt
        _put_avg(L, txt(b.get('age')), txt(b.get('dbh')), txt(b.get('height')),
                 _src(doc, b['page'], '산림조사야장'))


def comp_averages(case):
    """소반이 여럿이면 야장 쪽 순서대로 소반마다 임령·평균 지름·수고를 채운다(야장 수와 소반 수가 같을 때만)."""
    books = [(d, b) for d, b in getattr(case, '_books421', []) if len(b) >= 6]
    if len(case.comps) < 2 or len(books) != len(case.comps):
        return
    for cp, (doc, b) in zip(case.comps, books):
        done = []
        for k, lab in (('age', '임령'), ('dbh', '평균 지름'), ('height', '평균 수고')):
            if b.get(k) and not cp.get(k):
                cp[k] = _txt(b[k])
                done.append(lab)
        if done:
            case.L.note(f"소반 {cp.get('label')}의 {', '.join(done)}를 산림조사야장에서 채웠습니다({_src(doc, b['page'], '야장').label()}).", '판독')


def _official(f):
    return bool(f is not None and f.sources and re.search(r'신고수리증|공문|허가증|수리조서|신청수량', f.sources[0].label()))


def _area(L, ha, src, force=False):
    L.put('fellingAreaHa', ha, '벌채면적(ha)', src, status='확인', note='조사서·신고수리증 면적', override=force)
    L.put('fellingAreaM2', round(ha * 10000), '벌채면적(㎡)', src, status='계산', note=f'{ha:g}ha × 10,000', override=force)
    if force or not L.get('surveyAreaHaGeneral'):
        L.put('surveyAreaHaGeneral', ha, '면적(ha)', src, status='확인', override=force)
    for k in ('fellingAreaHa', 'fellingAreaM2', 'surveyAreaHaGeneral'):
        L.facts[k].need = ''


def _receipt(case):
    """신고수리증의 벌채면적과 ‘합계 97.73㎥ / 1,017본’. 앞 단계가 못 읽은 칸만 채운다."""
    L = case.L
    for doc in case.docs:
        if doc.group not in ('permit', 'design') or not getattr(doc, 'pages', None):
            continue
        for i in range(len(doc.pages)):
            text = '\n'.join(lines_of(doc, i))
            t = tight(text)
            if not re.search(r'신고수리증|벌채허가증', t[:260]) or re.search(r'수집허가증|신고서', t[:120]):
                continue
            src = _src(doc, i + 1, '신고수리증')
            if not L.get('fellingAreaHa') and not L.get('fellingAreaM2'):
                m = re.search(r'면적[^\d\n]{0,12}(\d{1,3}(?:,\d{3})+|\d{3,7})(?:㎡|m2|rn2|m²|ma|m)', t)
                if m and 300 <= _f(m[1]) <= 5e6:
                    _area(L, _f(m[1]) / 10000, src)
                    L.note(f'신고수리증의 벌채면적 {m[1]}㎡를 다시 읽어 채웠습니다. 원본과 한 번 대조하세요.', '판독')
            m = re.search(r'합계(\d{1,3}(?:,\d{3})*\.\d{1,2})[^\d]{0,5}/(\d{1,3}(?:,\d{3})*)본', t)
            if m:
                for k, v, lab in (('fellingVolume', _f(m[1]), '벌채재적(㎥)'), ('fellingCount', _f(m[2]), '벌채 본수')):
                    if L.get(k) != v:
                        L.put(k, v, lab, _src(doc, i + 1, '신고수리증 신청수량 합계'), status='확인', override=True)


def _planned(case):
    """벌채예정 줄 ‘2.25 1,251 342.05 2.25 342.05’: 면적·재적이 두 번 똑같이 적힌 줄은 확실한 벌채량이다."""
    L = case.L
    found = {}
    for doc in case.docs:
        if doc.group not in ('design', 'permit') or not getattr(doc, 'pages', None):
            continue
        for i in range(len(doc.pages)):
            lines = lines_of(doc, i)
            if not re.search(r'벌.{0,4}예정|일반현황|벌채량', tight(' '.join(lines))):
                continue
            for raw in lines:
                t = re.sub(r'(?<=\d),\s*(?=\d{3})', '', raw)
                m = re.search(r'(?<![\d.])(\d{1,3}\.\d{1,2})\s+(\d{1,6})\s+(\d{1,6}\.\d{1,2})\s+\1\s+\3(?!\d)', t)
                if m and plausible(float(m[3]), float(m[2]), float(m[1])):
                    found.setdefault((float(m[1]), float(m[2]), float(m[3])), (doc, i + 1))
    if len(found) != 1:
        return
    (ha, n, v), (doc, page) = next(iter(found.items()))
    off = L.get('acceptVolume')
    if isinstance(off, (int, float)) and abs(off - v) > max(0.5, v * 0.01):
        return
    src = _src(doc, page, '벌채예정수량조사서 벌채예정 합계')
    cur = L.get('fellingAreaHa') or (L.get('fellingAreaM2') or 0) / 10000
    if not cur or (abs(cur - ha) > 0.011 and not _official(L.facts.get('fellingAreaM2'))) or cur < ha * 0.5:
        if cur:
            L.note(f'벌채면적 {cur:g}ha는 조사서 벌채예정 줄(본수·재적이 함께 맞음)의 {ha:g}ha로 바꿨습니다.', '자동')
        _area(L, ha, src, True)
    for k, val, lab in (('fellingCount', n, '벌채 본수'), ('fellingVolume', v, '벌채재적(㎥)')):
        old = L.get(k)
        if old != val and not (_official(L.facts.get(k)) and isinstance(old, (int, float)) and abs(old - val) <= val * 0.01):
            L.put(k, val, lab, src, status='확인', override=True, note='벌채예정 합계 줄')


def num(v):
    """‘24/6~34’ → 24.0"""
    m = re.match(r'\s*(\d+(?:\.\d+)?)', str(v if v is not None else ''))
    return float(m[1]) if m else None


def _put_avg(L, age, dbh, height, src):
    cur = str(L.get('ageText') or '')
    m = re.fullmatch(r'(\d+)/(\d+)[~-](\d+)', cur)
    if age and (not cur or re.match(r'0+/0', cur) or (m and not (int(m[2]) <= int(m[1]) <= int(m[3]) <= 120))):
        L.put('ageText', age, '임령', src, status='확인', override=True)
    for key, v, lab in (('avgDbh', dbh, '평균가슴높이지름(㎝)'), ('avgHeight', height, '평균수고(m)')):
        old = L.get(key)
        if v and (not old or ('/' in str(v) and '/' not in str(old) and num(old) == num(v))):
            L.put(key, v if '/' in str(v) else float(v), lab, src, status='확인', override=bool(old))


def _volume(case):
    """공문 재적·본수에서 그럴듯한 짝을 고른다(‘500’ 같은 안내문 숫자를 거른다)."""
    L = case.L
    area = L.get('fellingAreaHa') or (L.get('fellingAreaM2') or 0) / 10000 or None
    def opts(k):
        f = L.facts.get(k)
        out = []
        for v in ([f.value] + [x for x, _ in f.alternatives] if f is not None else []):
            try:
                out.append(float(str(v).replace(',', '')))
            except (TypeError, ValueError):
                pass
        return out
    for v in opts('fellingVolume') + opts('acceptVolume'):
        for n in opts('fellingCount') + opts('acceptCount'):
            if plausible(v, n, area):
                return v, n, area
    return None


def estimate(rows, area, plot):
    try:
        if not rows or not area or not plot:
            return None
        return sum(float(r['count']) * float(r['unitVol']) for r in rows) * 10000 / float(plot) * float(area)
    except (TypeError, ValueError, KeyError):
        return None


def broken(case, pdf_rows):
    """(표를 쓸 수 없는 이유) 또는 None."""
    from . import yield_rules
    L = case.L
    addr = case.parcel.display() if case.parcel else ''
    one = L.get('fellingAreaHa') or (L.get('fellingAreaM2') or 0) / 10000 or None
    want = _volume(case)
    if case.comps:
        if len(case.comps) == 1 and not case.comps[0].get('areaHa') and one:
            case.comps[0]['areaHa'] = one
            L.note(f'소반 {case.comps[0]["label"]} 전체 면적은 공문·조사서 벌채면적 {one:g}ha로 적었습니다.', '자동')
        total = 0
        for cp in case.comps:
            if not cp.get('rows') or not cp.get('areaHa') or not cp.get('plotM2'):
                return '표준지면적이나 측정행을 읽지 못함'
            if any(not yield_rules.canonical(r.get('speciesRaw') or '', addr)[0] for r in cp['rows']):
                return '표의 수종 이름을 읽지 못함'
            e = estimate(cp['rows'], cp['areaHa'], cp['plotM2'])
            total = None if e is None or total is None else total + e
    else:
        if not pdf_rows:
            return '측정행을 읽지 못함'
        if not L.get('surveyAreaHa') and one:
            L.put('surveyAreaHa', one, '전체 면적(ha)', Source('공문·조사서', '벌채면적'), status='계산')
        if not L.get('surveyAreaHa') or not L.get('plotAreaM2'):
            return '표준지면적을 읽지 못함'
        total = estimate(pdf_rows, L.get('surveyAreaHa'), L.get('plotAreaM2'))
    if len(case.comps) > 1:
        return None                      # 소반마다 표가 있으면 공문 값이 한 소반 값일 수 있어 표를 지킨다
    if want and case.comps and case.comps[0].get('rows'):
        cp = case.comps[0]
        n = sum(float(r.get('count') or 0) for r in cp['rows']) * float(cp['areaHa']) * 10000 / float(cp['plotM2'])
        if abs(n / want[1] - 1) <= 0.1:
            return None                  # 본수가 공문과 맞으면 측정행은 맞는 표다
    if total and want and not 0.6 <= total / want[0] <= 1.67 and _trusted(case):
        return f'표로 계산한 재적 {total:,.2f}㎥가 공문·조사서 재적 {want[0]:,.2f}㎥와 크게 다름'
    return None


def _trusted(case):
    """본수와 재적이 모두 공문 또는 검산된 조사서 합계에서 온 경우만 표보다 앞세운다."""
    if any(g['count'] and g['vol'] for _, g in getattr(case, '_gen421', [])):
        return True
    f, g = case.L.facts.get('fellingCount'), case.L.facts.get('fellingVolume')
    return _official(f) and _official(g)


def _height_for(unit, dbh, height, species, addr):
    """흉고·수고 가운데 빠진 값을 단재적이 가장 가까운 재적표 칸에서 찾는다."""
    from . import stand415
    tables = stand415._unit_tables()
    best = None
    for t in stand415._sheets_for(species, tables, addr).values():
        for (d, h), v in t.items():
            if not v or (dbh and d != dbh) or (height and h != height):
                continue
            if not dbh and not height and not 0.42 <= h / d <= 0.75:
                continue
            e = abs(v - unit) / unit + (0 if dbh or height else abs(h / d - 0.55) * 0.3)
            if best is None or e < best[0]:
                best = (e, d, h)
    return best[1:] if best and best[0] < 0.5 else None


def names(case):
    """조사서·공문의 수종(주된 수종부터)."""
    from . import yield_rules
    L = case.L
    addr = case.parcel.display() if case.parcel else ''
    raw = []
    for k in ('surveySpecies40', 'acceptSpeciesNames', 'fellingSpecies', 'mainSpecies'):
        v = L.get(k)
        raw += re.split(r'[,/·ㆍ\s]+', v) if isinstance(v, str) else [x for x in (v or []) if isinstance(x, str)]
    for cp in case.comps or []:
        raw += [r.get('speciesRaw') or '' for r in cp.get('rows') or []]
    out = [n for n in dict.fromkeys(raw) if n and yield_rules.canonical(n, addr)[0]]
    if out:
        return out[:1] if not L.get('mixRatio415') else out[:2]
    for d in case.docs:
        if d.group != 'design' or not getattr(d, 'pages', None):
            continue
        for t in d.all_page_texts():
            m = re.search(r'수종[:：]?((?:소나무|리기다소나무|리기다|편백|낙엽송|잣나무|상수리나무|상수리|굴참나무|굴참|신갈나무|신갈|참나무류?|기타활엽수|기활|곰솔|해송)(?:[/,·ㆍ:].{1,8})?)', tight(t))
            if m:
                found = [x for x in re.split(r'[/,·ㆍ:]', m[1]) if yield_rules.canonical(x, addr)[0]]
                if found:
                    return found[:2]
    return []


def rescue(case, pdf_rows):
    """표를 쓸 수 없으면 (rows) 새 측정행. 쓸 수 있으면 None."""
    why = broken(case, pdf_rows)
    if not why:
        return None
    L = case.L
    want = _volume(case)
    if not want:
        from . import rows421
        got = rows421.printed(case, case.parcel.display() if case.parcel else '')
        if not got:
            return None
        rows, plot, doc, where, area, v = got
        n = L.get('fellingCount') or round(sum(r['count'] for r in rows) * area * 10000 / plot)
        src = Source(doc.name, f'{where} 재적표', sha256=getattr(doc, 'sha256', ''))
        if not L.get('fellingAreaHa') and not L.get('fellingAreaM2'):
            _area(L, area, src)
        L.put('surveyAreaHa', area, '전체 면적(ha)', src, status='계산', override=True)
        L.put('plotAreaM2', plot, '표준지면적(㎡)', src, status='확인', override=True)
        L.put('fellingCount', float(n), '벌채 본수', src, status='계산', override=True, note='표준지 본수 × 면적 ÷ 표준지면적')
        L.put('fellingVolume', v, '벌채재적(㎥)', src, status='확인', override=True, note='표로 계산한 재적과 같은 자료의 기재값이 같음')
        L.note(f'{src.label()} {len(rows)}줄을 수량표에 넣었습니다. 계산한 전체 재적이 자료의 {v:,.2f}㎥와 맞습니다.', '자동')
        return rows
    vol, count, area = want
    area = area or L.get('surveyAreaHaGeneral')
    if not area:
        return None
    addr = case.parcel.display() if case.parcel else ''
    # 먼저 줄 판독: 공문 본수·재적과 함께 맞는 재적표가 있으면 그 줄을 그대로 쓴다
    from . import rows421
    got = rows421.find(case, (vol, count, area), addr)
    if not got and pdf_rows and not case.comps:
        plot = rows421.plot_for(pdf_rows, (vol, count, area))
        got = (list(pdf_rows), plot, None, '읽은 줄') if plot else None
    if got:
        rows, plot, doc, where = got
        src = Source(doc.name, f'{where} 재적표', sha256=getattr(doc, 'sha256', '')) if doc else Source('기초자료', '표준지 재적표')
        L.put('surveyAreaHa', area, '전체 면적(ha)', src, status='계산', override=True)
        L.put('plotAreaM2', plot, '표준지면적(㎡)', src, status='계산', override=True, note='공문 본수·재적과 함께 맞는 표준지면적')
        L.note(f'{src.label()} {len(rows)}줄 · {sum(r["count"] for r in rows):,}본을 수량표에 넣었습니다(표준지 {plot:,.0f}㎡ 기준으로 공문 {count:,.0f}본·{vol:,.2f}㎥와 맞음).', '자동')
        return rows
    rows = []
    gens = [g for _, g in getattr(case, '_gen421', []) if g['count'] and g['vol']]
    parts = [p for p in (L.get('fellingSpeciesRows') or []) if isinstance(p, dict) and p.get('species') and p.get('count') and p.get('volume')]
    dbh, height = num(L.get('avgDbh')), num(L.get('avgHeight'))
    even = lambda d: int(round(float(d) / 2.0)) * 2 or 6
    guessed = False

    def add(sp, n, v, d, h):
        nonlocal guessed
        d = even(d) if d else None
        h = int(round(float(h))) if h else None
        if not d or not h:
            got = _height_for(v / n, d, h, sp, addr)
            if not got:
                return False
            d, h = got
            guessed = True
        rows.append(dict(speciesRaw=sp, dbh=d, height=h, count=int(round(n)), unitVol=round(v / n, 4), vol=round(v, 4), page='합계 역산'))
        return True
    sps = names(case) or ['소나무']
    from . import rows421
    split = rows421.shares(case, vol, addr)
    ratio = None if split else rows421.mix(case, addr)
    if parts and abs(sum(float(p['count']) for p in parts) - count) <= max(1, count * 0.02):
        ok = all([add(p['species'], float(p['count']), float(p['volume']), dbh, height) for p in parts])
        how = '수종별 본수·재적'
    elif len(gens) > 1 and abs(sum(g['vol'] for g in gens) - vol) <= vol * 0.02:
        ok = all([add(sps[0], g['count'], g['vol'], g['dbh'], g['height']) for g in gens])
        how = '임소반별 본수·재적'
    elif split:
        ok = all([add(sp, count * v / vol, v, dbh, height) for sp, v in split[0].items()])
        how = '수종별 재적(' + ', '.join(f'{k} {v:,.2f}㎥' for k, v in split[0].items()) + ')'
    elif ratio:
        ok = all([add(sp, count * p / 100, vol * p / 100, dbh, height) for sp, p in ratio.items() if p])
        how = '혼효율 ' + ':'.join(str(p) for p in ratio.values()) + '로 나눈 본수·재적'
    elif L.get('mixRatio415') and len(sps) == 2:
        a, b = L.get('mixRatio415')
        ok = all([add(sp, count * p / 100, vol * p / 100, dbh, height) for sp, p in zip(sps, (a, b)) if p])
        how = f'혼효율 {a}:{b}로 나눈 본수·재적'
    else:
        ok = add(sps[0], count, vol, dbh, height)
        how = '본수·재적 합계'
    if not ok or not rows:
        return None
    src = Source('공문·벌채예정수량조사서', '본수·재적 합계')
    L.put('surveyAreaHa', area, '전체 면적(ha)', src, status='계산', note='합계 역산: 전수', override=True)
    L.put('plotAreaM2', round(area * 10000, 4), '표준지면적(㎡)', src, status='계산', note='합계 역산: 전수(표준지면적 = 전체 면적)', override=True)
    # 표를 못 읽어 남긴 ‘확인 전 보류’ 문구는 합계로 계산했으므로 거둔다
    case.blocking[:] = [b for b in case.blocking if not re.search(r'수종별 표준지 확인 전|표준지 면적을 확인해야|산입 범위 확인', str(b))]
    L.note(f'{why} → 공문·조사서의 {how}({count:,.0f}본 · {vol:,.2f}㎥ · {area:g}ha)로 수량표를 수종별 한 줄씩 채웠습니다.', '자동')
    exact = bool(split or ratio or how == '수종별 본수·재적')
    case.need421 = ('원본 필요: 표준지 재적표(수종·경급별 본수와 재적). 지금 수집량은 공문 합계'
                    + ('를 수종별로 나눠' if exact else f'를 모두 {sps[0]}(으)로 보고') + ' 계산한 초안입니다.')
    if guessed:
        L.note('평균 흉고·수고가 자료에서 읽히지 않아 본당 재적에 맞는 재적표 칸으로 정했습니다. 원본 필요: 산림조사야장(평균 경급·수고).', '확인')
    return rows


# ------------------------------------------------------------------ 공문·표기 정리
_DEPT = ['산림녹지과', '산림공원과', '산림편백과', '산림휴양과', '산림자원과', '산림경영과', '산림정원과', '산림소득과', '산림보호과',
         '산림과', '공원녹지과', '환경산림과', '산림산업과', '산림정책과', '산림조경과']


def _dept(raw):
    """판독이 한 글자 틀린 부서 이름을 바로잡는다: ‘산림긍원과’ → ‘산림공원과’."""
    if raw in _DEPT:
        return raw
    near = [d for d in _DEPT if len(d) == len(raw) >= 5 and sum(a != b for a, b in zip(d, raw)) == 1]
    if len(near) == 1:
        return near[0]
    near = [d for d in _DEPT if len(d) >= 5 and len(raw) in (4, 5) and raw[0:1] == d[0:1] and sum(a != b for a, b in zip(d, raw)) <= 1]
    return near[0] if len(near) == 1 else None


def fix_number(no):
    m = re.fullmatch(r'([가-힣]{3,6})-(\d{2,6})', tight(no))
    if m and m[1] not in _DEPT:
        d = _dept(m[1])
        if d and len(d) == len(m[1]):
            return f'{d}-{m[2]}'
    return no


def dispatch(doc):
    """시행 줄에서 (번호, 날짜, 쪽). ‘과- 과-6346’처럼 겹쳐 읽힌 글자와 깨진 붙임표를 정리한다."""
    for i in range(min(len(doc.pages), 6)):
        foot = [d for d in _DEPT if len(d) >= 5 and re.search(r'우\d{5}.{0,60}' + d, '|'.join(tight(x) for x in lines_of(doc, i)))]
        for raw in lines_of(doc, i):
            t = tight(raw)
            b = re.search(r'[-–](\d{4,6})\(20[\d~]{2,3}\.?(\d{1,2})\.(\d{1,2})\.?\)', t)
            if b and len(foot) == 1 and len(t) < 45 and not re.search(r'산림[가-힣]{0,3}과-', t):
                year = re.search(r'20\d\d', tight(' '.join(doc.all_page_texts())[:400]))
                y = re.search(r'\((20\d\d)\.', t)
                y = y[1] if y and y[1] != '2020' else year[0] if year else None
                return f'{foot[0]}-{b[1]}', f'{y}-{int(b[2]):02d}-{int(b[3]):02d}' if y else None, i + 1
            if len(t) > 90 or not re.search(r'^.{0,5}(?:시행|시통|행|시)|(?:접수|점수)', t):
                continue
            t = re.sub(r'(과|소)[-—–]+\1', r'\1', t)
            m = re.search(r'(산[가-힣]{1,4}(?:과|백)?|[가-힣]{2,3}녹지과)\s*[-—–*十+의]{1,2}(\d{3,6})(?!\d)', t)
            if not m:
                continue
            d = _dept(m[1]) or _dept(m[1] + '과')
            if not d:
                continue
            dm = re.search(r'\(?(20\d\d)[.년](\d{1,2})[.월](\d{1,2})', t[m.end():])
            return f'{d}-{m[2]}', ('%s-%02d-%02d' % (dm[1], int(dm[2]), int(dm[3])) if dm else None), i + 1
    return None


def numbers(case, permits):
    L = case.L
    no = L.get('permitNo')
    if no and not re.search(r'\d', str(no)):
        L.facts['permitNo'].value = no = None          # 서식 안내 글자를 번호로 읽은 경우
        own = getattr(case, 'official344', None)
        if isinstance(own, dict) and not re.search(r'\d', str(own.get('permitNo') or '')):
            own.pop('permitNo', None)
    if no and fix_number(no) != no:
        new = fix_number(no)
        L.note(f'허가(신고) 번호의 부서 이름 판독 ‘{no}’를 ‘{new}’로 바로잡았습니다.', '판독')
        f = L.facts['permitNo']
        f.value = new
        own = getattr(case, 'official344', None)
        if isinstance(own, dict) and own.get('permitNo'):
            own['permitNo'] = new
    # 경영계획 ‘인가 알림’이 아니라 벌채(산림사업) ‘신고 알림’ 공문의 번호를 쓴다(김제 진흥리)
    def subject(d):
        t = tight(' '.join(d.all_page_texts()[:1]))
        m = re.search(r'제목(.{4,60})', t)
        return m[1] if m else ''
    letters = [d for d in permits if d.group == 'permit' and getattr(d, 'pages', None)]
    f = L.facts.get('permitNo')
    if f is not None and f.value and f.sources and len(letters) > 1 and f.status != '직접입력':
        mine = next((d for d in letters if d.name == f.sources[0].file), None)
        other = [d for d in letters if d is not mine and re.search(r'산림사업신고|벌채신고|신고수리', subject(d))]
        if mine is not None and re.search(r'인가', subject(mine)) and not re.search(r'사업신고', subject(mine)) and len(other) == 1:
            got = dispatch(other[0])
            if got and got[1]:
                src = _src(other[0], got[2], '시행번호')
                L.note(f'{f.value}는 산림경영계획 인가 공문이라 벌채 신고 공문 {got[0]}({got[1].replace("-", ".")})로 적었습니다.', '자동')
                L.put('permitNo', got[0], '벌채 허가(신고)번호', src, status='확인', override=True)
                L.put('permitDate', got[1], '허가(신고) 일자', src, status='확인', override=True)
                own = getattr(case, 'official344', None)
                if isinstance(own, dict):
                    own['permitNo'], own['permitDate'] = got[0], got[1]
                    case._sources344['permitNo'] = case._sources344['permitDate'] = src
    if not L.get('permitNo') and not any(dispatch(d) for d in letters):
        from . import footer421
        for d in letters:
            if re.search(r'신고서|신청서|기초자료|조사', d.name) or re.search(r'인가', subject(d)) and not re.search(r'사업신고', subject(d)):
                continue
            got = footer421.dispatch(d, _dept)
            if got:
                src = _src(d, got[2], '시행번호')
                L.put('permitNo', got[0], '벌채 허가(신고)번호', src, status='확인', note=f'공문 아랫단을 크게 {got[3]}번 읽어 같은 번호', override=True)
                L.facts['permitNo'].need = ''
                if got[1] and not L.get('permitDate'):
                    L.put('permitDate', got[1], '허가(신고) 일자', src, status='확인', note='공문 시행 줄의 날짜', override=True)
                own = getattr(case, 'official344', None)
                if isinstance(own, dict):
                    for k in ('permitNo', 'permitDate'):
                        if k in own and own[k] is None:
                            own.pop(k)
                L.note(f'흐린 공문의 아랫단을 크게 다시 읽어 허가(신고) 번호 {got[0]}를 채웠습니다. 원본과 한 번 대조하세요.', '판독')
                break
    if not L.get('permitNo'):
        for d in permits:
            if d.group != 'permit' or not getattr(d, 'pages', None):
                continue
            got = dispatch(d)
            if got:
                src = _src(d, got[2], '시행번호')
                L.put('permitNo', got[0], '벌채 허가(신고)번호', src, status='확인', note='공문 아랫단 시행 줄을 다시 읽음', override=True)
                L.facts['permitNo'].need = ''
                if got[1] and not L.get('permitDate'):
                    L.put('permitDate', got[1], '허가(신고) 일자', src, status='확인', note='공문 시행 줄의 날짜', override=True)
                own = getattr(case, 'official344', None)
                if isinstance(own, dict):
                    for k in ('permitNo', 'permitDate'):
                        if k in own and own[k] is None:
                            own.pop(k)
                L.note(f'공문 아랫단 시행 줄을 다시 읽어 허가(신고) 번호 {got[0]}를 채웠습니다. 원본과 한 번 대조하세요.', '판독')
                break


def tidy(case):
    """작업종·기간 표기를 신청서 양식 낱말로 맞춘다."""
    L = case.L
    if not L.get('purpose') and not re.search(r'솎아|골라|간벌|가지치기', str(L.get('workType') or '')) and (L.get('fellingVolume') or L.get('workType')):
        L.put('purpose', '수확', '벌채목적', Source('작업종', str(L.get('workType') or '입목벌채')), status='판단', override=True,
              note='공문의 목적 칸 표시가 읽히지 않아 일반 벌채(수확)로 적음')
        L.facts['purpose'].need = ''
        L.note('벌채목적: 공문의 목적 칸 표시(√)가 읽히지 않아 ‘수확’으로 적었습니다. 원본과 한 번 대조하세요.', '확인')
    if not L.get('workType'):
        p = str(L.get('purpose') or '')
        guess = '솎아베기' if p.startswith('숲가꾸기') else '모두베기' if '병해충' in p or '수확' in p else None
        if guess:
            L.put('workType', guess, '작업종', Source('벌채목적', f'벌채목적 ‘{p}’'), status='판단', override=True, note='작업종 글자가 원본에서 읽히지 않음')
            L.facts['workType'].need = ''
            L.note(f'작업종: 원본에서 글자를 못 읽어 벌채목적 ‘{p}’ 기준으로 ‘{guess}’로 적었습니다. 원본과 한 번 대조하세요.', '확인')
    f = L.facts.get('workType')
    if f is not None and f.value and f.status != '직접입력':
        v = tight(f.value)
        new = ('모두베기' if v in ('개벌', '모두베기(개벌)') or re.search(r'개벌.*모두베기|모두베기.*개벌|소구역모두베기', v)
               else '솎아베기' if re.search(r'솎아베기\)|솎아베기\(', v) else None)
        if new and new != f.value:
            L.note(f'작업종 ‘{f.value}’을(를) 양식 낱말 ‘{new}’로 적었습니다.', '자동')
            f.value = new
    f = L.facts.get('permitPeriod')
    if f is not None and f.value and f.status != '직접입력':
        v = re.sub(r'\([^)]*(?:기간|예정)[^)]*\)', '', str(f.value))
        v = re.sub(r'(20\d\d)\s*[.]\s*(\d{1,2})\s*[.]\s*(\d{1,2})\.?', lambda m: f'{m[1]}.{int(m[2]):02d}.{int(m[3]):02d}', v)
        m = re.match(r'^\s*(20\d\d)\.(\d{1,2})\.?\s*~\s*(20\d\d\.\d\d\.\d\d)\s*$', v)
        if m:
            v = f'{m[1]}.{int(m[2]):02d}.01 ~ {m[3]}'
            L.note('벌채기간 시작 날짜의 일(日)이 공문에 없어 1일로 적었습니다. 원본과 한 번 대조하세요.', '확인')
        f.value = v.strip()


def apply(case):
    """공문·신고수리증을 모두 읽은 뒤 한 번: 빈칸 보충 → 표 점검 → 필요하면 합계로 수량표 작성."""
    L = case.L
    try:
        early(case, [d for d in case.docs if d.group in ('design', 'permit')])
        from . import project421
        project421.fill(case, [d for d in case.docs if d.group in ('design', 'permit')], lines_of, _src, _area)
        comp_averages(case)
        pdf_rows = list(getattr(case, '_rows421', None) or [])
        if case.lv('measurement') or getattr(case, '_combined_books', None) or L.get('measurement') or any(d.sheets for d in case.docs if d.group == 'design'):
            return
        rows = rescue(case, pdf_rows)
        if not rows:
            return
        case.comps, case.multi = [], False
        case.reported_multi346 = None
        case.blocking[:] = [b for b in case.blocking if not re.search(r'소반|표준지|산입 범위|수량표', str(b))]
        case._measurement(rows)
        if getattr(case, 'need421', None):
            case.blocking.append(case.need421)
    except Exception as exc:  # noqa: BLE001
        L.note(f'조사서 합계로 채우는 중 건너뛰었습니다({type(exc).__name__}: {exc}).', '판독')
