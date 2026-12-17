"""4.0.21: ‘수종 경급 수고 본수 단재적 재적’이 한 줄에 이어진 재적표를 양식과 상관없이 읽는다.

- 줄마다 본수 × 단재적 = 재적이 맞아야 쓴다(맞지 않는 줄은 버린다).
- 글자 사이가 벌어진 표(‘0 .0963’, ‘1 6’)는 붙여서 읽는다.
- 표준지면적·쪽 묶음은 공문(조사서) 본수·재적과 함께 맞는 것만 고른다. 맞는 것이 없으면 쓰지 않는다.
"""
import itertools
import re

from .ledger import Source

PLOTS = (100, 200, 300, 400, 500, 600, 800, 1000, 1200, 1600, 2000, 2400, 2800, 3200, 4000)


def tight(t):
    return re.sub(r'\s+', '', str(t or ''))


def _cells(line):
    """가까이 붙은 숫자 조각을 한 칸으로 합친다."""
    out = []
    for r in sorted(line.get('runs') or [], key=lambda r: r[0]):
        t = tight(r[4]).replace('，', ',')
        if not t:
            continue
        if out and re.fullmatch(r'[\d.,]+', t) and re.fullmatch(r'[\d.,]*[\d.,]', out[-1][2]) and r[0] - out[-1][1] < 7 \
                and re.fullmatch(r'\d*[.,]?\d*', out[-1][2] + t) and ('.' in t + out[-1][2]):
            out[-1] = (out[-1][0], r[2], out[-1][2] + t)
        else:
            out.append((r[0], r[2], t))
    return [c[2] for c in out]


def page_rows(doc, i, addr=''):
    from . import scan333, yield_rules
    lines = scan333._lines(doc, i)
    whole = tight(' '.join(l['text'] for l in lines))
    if not re.search(r'재적|단재적', whole):
        return None
    sp = None
    m = re.search(r'수종[:：]?([가-힣]{2,7}?)(?:조사|표준|경급|흉고|임|면적|\d|[:：(/])', whole)
    if m and yield_rules.canonical(m[1], addr)[0]:
        sp = m[1]
    rows, last = [], None
    for l in lines:
        cells = _cells(l) if l.get('runs') else l['text'].split()
        words = [c for c in cells if re.fullmatch(r'[가-힣]{2,7}', c)]
        joined = tight(l['text'])
        j = re.fullmatch(r'[^가-힣]*(?:.{0,4}[:：])?([가-힣]{2,7})(?:조사.*)?', joined)
        for w in words + ([j[1]] if j else []):
            if yield_rules.canonical(w, addr)[0]:
                sp = w
        nums = []
        for c in cells:
            c = c.replace(',', '')
            if re.fullmatch(r'\d{1,4}(?:\.\d{1,4})?', c):
                nums.append(c)
        hit = None
        for k in range(len(nums) - 3):
            if '.' in nums[k] or not re.fullmatch(r'0\.\d{4}|[1-9]\.\d{4}', next((x for x in nums[k + 2:k + 4] if '.' in x), '')):
                continue
            d, h = int(nums[k]), float(nums[k + 1])
            if not (4 <= d <= 120 and d % 2 == 0 and 2 <= h <= 45 and h == int(h)):
                continue
            rest = nums[k + 2:]
            if '.' in rest[0]:                       # 본수 칸이 빈 줄: 재적 ÷ 단재적
                u, v = float(rest[0]), float(rest[1]) if len(rest) > 1 else 0
                n = round(v / u) if u else 0
            else:
                n, u, v = int(rest[0]), float(rest[1]), float(rest[2]) if len(rest) > 2 else 0
            if n > 0 and u > 0 and abs(n * u - v) <= 0.0006 * n + 0.0012:
                hit = dict(speciesRaw=sp, dbh=d, height=int(h), count=n, unitVol=u, vol=round(n * u, 4), page=i + 1)
                break
        if hit:
            rows.append(hit)
    if len(rows) < 3 or any(not r['speciesRaw'] for r in rows):
        return None
    keys = [(r['speciesRaw'], r['dbh'], r['height'], r['unitVol']) for r in rows]
    if len(set(keys)) != len(keys):
        rows = [r for k, r in {k: r for k, r in zip(keys, rows)}.items()]
    plot = re.search(r'표준지면적적?[:：.]?(?:\([^)]{0,6}\))?[:：]?(0\.\d{1,3})(?:ha|㏊)?', whole)
    m2 = re.search(r'표준지면적[:：.]?(\d{3,4})(?:㎡|m)', whole)
    plot = round(float(plot[1]) * 10000, 2) if plot else float(m2[1]) if m2 else None
    return dict(page=i + 1, rows=rows, plot=plot, count=sum(r['count'] for r in rows), vol=sum(r['vol'] for r in rows), doc=doc)


def find(case, want, addr=''):
    """공문 본수·재적(want=재적, 본수, 면적)과 함께 맞는 쪽 묶음을 찾는다: (rows, plotM2, 쪽 설명)."""
    vol, count, area = want
    if not area:
        return None
    for doc in case.docs:
        if doc.group not in ('design', 'permit') or not getattr(doc, 'pages', None):
            continue
        pages = [p for p in (page_rows(doc, i, addr) for i in range(len(doc.pages))) if p]
        if not pages or len(pages) > 24:
            continue
        best = None
        for a in range(len(pages)):
            for b in range(a, min(len(pages), a + 8)):
                part = pages[a:b + 1]
                plots = {p['plot'] for p in part if p['plot']}
                for plot in ([*plots] if len(plots) == 1 else [*plots, *PLOTS, area * 10000]):
                    k = area * 10000 / plot
                    ev = abs(sum(p['vol'] for p in part) * k / vol - 1)
                    ec = abs(sum(p['count'] for p in part) * k / count - 1)
                    if ev <= 0.02 and ec <= 0.02 and (best is None or ev + ec < best[0]):
                        best = (ev + ec, part, plot)
        if best:
            _, part, plot = best
            rows = [dict(r, sourceFile=doc.name) for p in part for r in p['rows']]
            return rows, plot, doc, f"{part[0]['page']}~{part[-1]['page']}쪽" if len(part) > 1 else f"{part[0]['page']}쪽"
    return None


def printed(case, addr=''):
    """공문에서 본수·재적을 못 읽은 경우: 표에 인쇄된 표준지면적과 면적으로 계산한 전체 재적이
    같은 자료의 다른 쪽(야장·계획서)에 적힌 재적과 같은 묶음만 쓴다: (rows, plot, doc, 쪽, 면적, 재적)."""
    L = case.L
    known = [L.get('fellingAreaHa'), (L.get('fellingAreaM2') or 0) / 10000]
    for doc in case.docs:
        if doc.group not in ('design', 'permit') or not getattr(doc, 'pages', None):
            continue
        pages = [p for p in (page_rows(doc, i, addr) for i in range(len(doc.pages))) if p]
        if not pages or len(pages) > 24:
            continue
        text = re.sub(r'(?<=\d)\s*\.\s*(?=\d)', '.', '\n'.join(doc.all_page_texts()))
        nums = {float(x.replace(',', '')) for x in re.findall(r'(?<![\d.])\d{1,3}(?:,\d{3})*\.\d{2}(?!\d)', text)}
        areas = [a for a in known if a] or sorted({float(x) for x in re.findall(r'(?<![\d.])(\d{1,2}\.\d{1,2})\s*(?:ha|㏊)', text)})
        best = None
        for a in range(len(pages)):
            for b in range(a, min(len(pages), a + 8)):
                part = pages[a:b + 1]
                plots = {p['plot'] for p in part}
                if len(plots) != 1 or None in plots:
                    continue
                plot = plots.pop()
                for area in areas:
                    v = sum(p['vol'] for p in part) * area * 10000 / plot
                    hit = min(nums, key=lambda x: abs(x - v), default=0)
                    if v > 10 and area * 10000 >= plot and abs(hit - v) <= max(0.06, v * 0.0012):
                        score = (len(part), sum(p['count'] for p in part))
                        if best is None or score > best[0]:
                            best = (score, part, plot, area, hit)
        if best:
            _, part, plot, area, v = best
            rows = [dict(r, sourceFile=doc.name) for p in part for r in p['rows']]
            return rows, plot, doc, f"{part[0]['page']}~{part[-1]['page']}쪽" if len(part) > 1 else f"{part[0]['page']}쪽", area, v
    return None


def plot_for(rows, want):
    """측정행은 읽었는데 표준지면적이 안 읽힌 경우: 본수·재적이 함께 맞는 표준지면적."""
    vol, count, area = want
    if not area or not rows:
        return None
    v = sum(float(r['count']) * float(r['unitVol']) for r in rows if r.get('unitVol'))
    n = sum(float(r['count']) for r in rows)
    fits = [p for p in (*PLOTS, area * 10000) if v and abs(v * area * 10000 / p / vol - 1) <= 0.03 and abs(n * area * 10000 / p / count - 1) <= 0.03]
    return fits[0] if len(fits) == 1 else None


def shares(case, vol, addr=''):
    """수종별 재적의 합이 공문 재적과 맞는 조합: {수종: 재적}. 없으면 혼효율."""
    from . import scan333, yield_rules
    for doc in case.docs:
        if doc.group not in ('design', 'permit') or not getattr(doc, 'pages', None):
            continue
        for i in range(len(doc.pages)):
            vals = {}
            for l in scan333._lines(doc, i):
                t = re.sub(r'(?<=[가-힣])\s+(?=[가-힣])', '', l['text'])
                t = re.sub(r'(\d)\s*\.\s*(\d)', r'\1.\2', t)
                sp = [w for w in re.findall(r'[가-힣]{2,7}', t) if yield_rules.canonical(w, addr)[0]]
                if len(set(sp)) != 1:
                    continue
                for n in re.findall(r'(?<![\d/~-])\d{1,3}(?:,\d{3})*\.\d{1,3}(?![\d/~-])', t):
                    vals.setdefault(sp[0], set()).add(float(n.replace(',', '')))
            if not 2 <= len(vals) <= 6:
                continue
            keys = list(vals)
            for size in range(len(keys), 1, -1):
                for pick in itertools.combinations(keys, size):
                    if sum(len(vals[k]) for k in pick) > 60:
                        continue
                    for combo in itertools.islice(itertools.product(*(vals[k] for k in pick)), 20000):
                        if min(combo) > 0 and abs(sum(combo) - vol) <= max(0.03, vol * 0.0005):
                            return dict(zip(pick, combo)), Source(doc.name, f'{i + 1}쪽 수종별 재적', sha256=getattr(doc, 'sha256', ''))
    return None


def mix(case, addr=''):
    """야장의 ‘수종 소나무/기활 … 혼효율 90:10’: {수종: 비율}."""
    from . import scan333, yield_rules
    for doc in case.docs:
        if doc.group != 'design' or not getattr(doc, 'pages', None):
            continue
        for i in range(len(doc.pages)):
            t = tight(' '.join(l['text'] for l in scan333._lines(doc, i)))
            m = re.search(r'혼효율\D{0,4}(\d{1,2})%?[:：](\d{1,2})', t)
            if not m or int(m[1]) + int(m[2]) != 100:
                continue
            for s in re.finditer(r'(소나무|리기다소나무|리기다|편백나무|편백|낙엽송|잣나무|곰솔|해송)[/,:：·]+(기타활엽수|기활|참나무류?|상수리나무|상수리|굴참나무|굴참|신갈나무|신갈|활엽수)', t):
                names = [s[1], s[2]]
                if all(yield_rules.canonical(n, addr)[0] for n in names):
                    return {names[0]: int(m[1]), names[1]: int(m[2])}
    return None
