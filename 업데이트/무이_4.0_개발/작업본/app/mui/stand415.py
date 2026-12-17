"""4.0.15: 스캔 기초자료의 재적 표를 낱말 위치로 읽어 수량표 측정행을 만든다.

읽는 표
- ‘표준지 재적 조사/조서’(산림조합 양식): 경급·수고·본수·단재적·재적, 표준지면적(ha)·면적(ha).
- 줄 판독이 안 된 ‘벌채예정수량조사서’(흉고직경·본수·단재적·재적, 수고 칸 없음): 조사면적 전수.

판독 규칙
- 칸은 머리글 낱말(경급/흉고·수고·본수) 위치와 소수 넷째 자리 숫자 무리(단재적·재적)로 정한다.
- 줄은 단재적 숫자를 기준으로 묶고, 위아래로 조금 어긋난 재적·본수·수고는 가장 가까운 줄에 붙인다.
- ‘0.’ ‘1463’처럼 갈라 읽힌 숫자는 이어 붙인다.
- 본수 = 읽힌 값(본수 × 단재적 = 재적일 때), 아니면 재적 ÷ 단재적.
- 흉고직경 = 같은 줄 경급, 없으면 양식 재적표에서 (수고, 단재적)이 맞는 경급, 그래도 없으면 앞뒤 경급 사이 2㎝ 간격.
- 수고 = 읽힌 값, 없으면 양식 재적표에서 (경급, 단재적)에 가장 가까운 수고, 그래도 없으면 이웃 줄 수고.
- 표의 계(본수·재적)와 맞는지 검산하고, 되살린 칸은 메모로 남긴다.

summary_rows(): 표를 못 읽은 현장은 벌채예정수량조사서·공문의 평균 흉고·수고와 본수·재적으로
수종별 한 줄(전수)을 만들어 수량표를 채운다(평균 역산). 이때 단재적 = 재적 ÷ 본수.
"""
import re
import statistics

from .ledger import Source

DEC = re.compile(r'^(\d{1,3})[.,](\d{4})$')
SPLIT_A = re.compile(r'^\d{1,3}\.?$')
SPLIT_B = re.compile(r'^\.?\d{2,4}$')


def tight(text):
    return re.sub(r'\s+', '', str(text or ''))


def _mid(r):
    return (r[0] + r[2]) / 2


def _ymid(r):
    return (r[1] + r[3]) / 2


def _joined(runs):
    """같은 줄에서 바로 붙어 있는 ‘0.’+‘1463’, ‘31’+‘.2543’을 한 낱말로 합친다."""
    def fix(r):
        # 스캔에서 ‘0.’이 ‘이’로 읽히는 경우(‘이0204’ = 0.0204, ‘이’ + ‘1097’ = 0.1097)
        t = tight(r[4])
        if t == '이' or re.fullmatch(r'이\d{3,4}', t):
            return (r[0], r[1], r[2], r[3], '0.' + t[1:])
        return r
    runs = sorted((fix(r) for r in runs), key=lambda r: (round(_ymid(r) / 4), r[0]))
    out, skip = [], set()
    for i, a in enumerate(runs):
        if i in skip:
            continue
        ta = tight(a[4])
        for j in range(i + 1, min(i + 6, len(runs))):
            b = runs[j]
            tb = tight(b[4])
            if abs(_ymid(a) - _ymid(b)) > 4 or b[0] - a[2] > 20 or b[0] < a[0]:
                continue
            if SPLIT_A.match(ta) and SPLIT_B.match(tb) and (ta.endswith('.') or tb.startswith('.')):
                a = (a[0], min(a[1], b[1]), b[2], max(a[3], b[3]), ta + tb.lstrip('.') if ta.endswith('.') else ta + tb)
                skip.add(j)
                break
        out.append(a)
    return out


def _dec(t):
    m = DEC.match(tight(t))
    return float(m[1] + '.' + m[2]) if m else None


def _int(t):
    t = tight(t).replace(',', '')
    return int(t) if re.fullmatch(r'\d{1,5}', t) else None


def _num(t):
    t = tight(t).replace(',', '')
    return float(t) if re.fullmatch(r'\d{1,5}\.\d{1,4}', t) else None


def _clusters(xs, gap=22):
    xs = sorted(xs)
    groups = []
    for x in xs:
        if groups and x - groups[-1][-1] <= gap:
            groups[-1].append(x)
        else:
            groups.append([x])
    return [statistics.median(g) for g in groups if len(g) >= 2] or [statistics.median(g) for g in groups]


def _species_name(runs, top):
    from . import yield_rules
    best = None
    for r in sorted(runs, key=lambda r: -_ymid(r)):
        if _ymid(r) >= top:
            continue
        t = tight(r[4])
        if re.fullmatch(r'[가-힣]{2,7}', t) and not re.search(r'소재|면적|조사|작업|모두|번지|성명|경영|계획|표준|산림|재적|수종', t):
            if yield_rules.canonical(t, '')[0]:
                best = t
                break
    return best


def table(scan):
    """한 쪽 판독에서 표를 읽는다. 돌려주는 값: dict(rows, total, species, head) 또는 None."""
    runs = _joined([r for r in scan.get('runs') or [] if tight(r[4])])
    if not runs:
        return None
    # 머리글: 한 줄의 낱말을 이어 붙여 ‘본 수’ ‘단 재 적’처럼 글자가 벌어진 양식도 찾는다
    lines = []
    for r in sorted(runs, key=_ymid):
        if lines and abs(_ymid(r) - lines[-1][0]) <= 8:
            lines[-1][1].append(r)
        else:
            lines.append([_ymid(r), [r]])
    pats = (('count', r'본수|보\^|본\(본'), ('dbh', r'경급|흉고|직경'), ('unit', r'단재|단적'), ('height', r'수고'))
    best = None
    for y, rs in lines:
        rs = sorted(rs, key=lambda r: r[0])
        joined, owner = '', []
        for r in rs:
            t = tight(r[4])
            joined += t
            owner += [r] * len(t)
        found = {}
        for k, pat in pats:
            m = re.search(pat, joined)
            if m:
                first, last = owner[m.start()], owner[m.end() - 1]
                found[k] = (first[0] + last[2]) / 2
        if 'unit' in found:
            # ‘수고’가 ‘단재적’ 오른쪽에 있으면 다른 칸(ha당 등)
            found = {k: v for k, v in found.items() if k == 'unit' or v < found['unit']}
        if len(found) >= 2 and (best is None or len(found) > len(best[1])):
            best = (y, found)
    if not best:
        return None
    head_y = best[0]
    col = {k: v for k, v in best[1].items() if k in ('count', 'dbh', 'height')}
    count_h = [r for y, rs in lines if y == head_y for r in rs]
    below = [r for r in runs if _ymid(r) > head_y + 6]
    decs = [(r, _dec(r[4])) for r in below if _dec(r[4]) is not None]
    if len(decs) < 3:
        return None
    xs = _clusters([_mid(r) for r, _ in decs])
    if 'count' not in col:
        ints_x = [_mid(r) for r in below if _int(r[4]) is not None and _mid(r) < xs[0] - 10]
        cl = _clusters(ints_x) if ints_x else []
        if not cl:
            return None
        col['count'] = max(cl)
    xs = [x for x in xs if x > col['count']]
    if not xs:
        return None
    ux, vx = xs[0], (xs[1] if len(xs) > 1 else xs[0] + 90)
    tol = max(14.0, (vx - ux) * 0.35)
    units = sorted(((r, v) for r, v in decs if abs(_mid(r) - ux) < tol), key=lambda p: _ymid(p[0]))
    vols = [(r, v) for r, v in decs if abs(_mid(r) - vx) < tol]
    if len(vols) < len(units) // 2:
        # 재적 칸이 소수 셋째 자리까지인 양식(고흥 표준지재적조서)
        nums = [(r, _num(r[4])) for r in below if _num(r[4]) is not None and _mid(r) > ux + 10]
        xs3 = _clusters([_mid(r) for r, v in nums if re.fullmatch(r'\d{1,3}\.\d{3}', tight(r[4]))])
        if xs3:
            vx = min(xs3)
            vols = [(r, v) for r, v in nums if abs(_mid(r) - vx) < tol and re.fullmatch(r'\d{1,3}\.\d{3,4}', tight(r[4]))]
    if not units:
        return None
    ys = [_ymid(r) for r, _ in units]
    steps = [b - a for a, b in zip(ys, ys[1:]) if b - a > 4]
    pitch = statistics.median(steps) if steps else 18.0
    near = pitch * 0.75
    rows = [dict(unit=v, y=_ymid(r)) for r, v in units]
    # 재적: 가장 가까운 줄부터 붙인다
    pairs = sorted(((abs(_ymid(r) - row['y']), i, k) for k, (r, v) in enumerate(vols) for i, row in enumerate(rows)), key=lambda p: p[0])
    used_v, left = set(), []
    for d, i, k in pairs:
        if d > near or k in used_v or 'vol' in rows[i]:
            continue
        rows[i]['vol'] = vols[k][1]
        used_v.add(k)
    left = [vols[k] for k in range(len(vols)) if k not in used_v]
    last_y = rows[-1]['y']
    # 계: 마지막 줄 아래, 재적 칸의 숫자(소수)와 본수 칸의 정수
    total = {}
    tail = [r for r in below if _ymid(r) > last_y + near]
    tv = [(r, _num(r[4])) for r in tail if _num(r[4]) is not None and abs(_mid(r) - vx) < tol * 1.6]
    if tv:
        r0, v0 = min(tv, key=lambda p: _ymid(p[0]))
        total['vol'] = v0
        tc = [(_int(r[4]), r) for r in tail if _int(r[4]) is not None and abs(_ymid(r) - _ymid(r0)) < near and abs(_mid(r) - col['count']) < 40]
        if tc:
            total['count'] = tc[0][0]
    # 정수 칸: 경급·수고·본수
    cols = {k: v for k, v in col.items() if k in ('dbh', 'height', 'count')}
    ints = []
    for r in below:
        v = _int(r[4])
        if v is None or _ymid(r) > last_y + near:
            continue
        key = min(cols, key=lambda k: abs(cols[k] - _mid(r)))
        others = sorted(abs(c - _mid(r)) for c in cols.values())
        lim = 40 if len(others) < 2 else max(25, others[1] * 0.6)
        if abs(cols[key] - _mid(r)) < lim:
            ints.append((key, r, v))
    pairs = sorted(((abs(_ymid(r) - row['y']), i, key, v) for key, r, v in ints for i, row in enumerate(rows)), key=lambda p: p[0])
    for d, i, key, v in pairs:
        if d > near or key in rows[i]:
            continue
        rows[i][key] = v
    top = min(_ymid(r) for r in count_h)
    return dict(rows=rows, total=total, species=_species_name(runs, top), head=col, leftVols=[v for _, v in left])


def _unit_tables():
    try:
        from . import survey40
        return survey40._unit_tables()
    except Exception:  # noqa: BLE001
        return {}


def _sheets_for(sp, tables, addr=''):
    from . import yield_rules
    canon = yield_rules.canonical(sp or '', addr)[0] if sp else None
    if canon in tables:
        return {k: v for k, v in tables.items() if k in (canon, canon + '2')}
    if canon == '참나무':
        return {k: v for k, v in tables.items() if re.match(r'(상수리|굴참|신갈|졸참)', k)}
    if canon == '소나무':
        return {k: v for k, v in tables.items() if '소나무' in k and k != '리기다소나무'}
    return tables


def _fill_gap(rows, total, lost):
    """표의 계와 줄 합계의 차이로 재적·본수가 빈 줄(또는 빠진 한 줄)을 되살린다."""
    if total.get('count') is None or total.get('vol') is None:
        return
    def known(r):
        return 'vol' in r or 'count' in r
    guess = [r for r in rows if 'vol' not in r and 'count' in r]
    for r in guess:
        r['vol'] = round(r['count'] * r['unit'], 4)
    blank = [r for r in rows if 'vol' not in r and 'count' not in r]
    if len(blank) > 1:
        return
    have_c = sum(r.get('count') or round(r['vol'] / r['unit']) for r in rows if known(r))
    have_v = sum(r['vol'] for r in rows if 'vol' in r)
    dc, dv = total['count'] - have_c, total['vol'] - have_v
    if dc <= 0 or dv <= 0:
        return
    if blank:
        r = blank[0]
        if abs(dc * r['unit'] - dv) <= 0.006 + 0.0006 * dc:
            r['count'], r['vol'] = dc, round(dc * r['unit'], 4)
            lost.add('계 차이로 한 줄')
        return
    fits = [r for r in guess if abs((r['count'] + dc) * r['unit'] - (r['vol'] + dv)) <= 0.006 + 0.0006 * (r['count'] + dc)]
    if len(fits) == 1:
        r = fits[0]
        c = r['count'] + dc
        r['count'], r['vol'] = c, round(c * r['unit'], 4)
        r['read'] = set()
        lost.add('계 차이로 본수 한 칸')
        return
    unit = dv / dc
    if unit < 0.005 or unit > 5:
        return
    # 단재적 순서로 들어갈 자리
    k = next((j for j, r in enumerate(rows) if r['unit'] > unit), len(rows))
    rows.insert(k, dict(unit=round(unit, 4), vol=round(dv, 4), count=dc, read=set(), gap=True))
    lost.add('계 차이로 빠진 한 줄')


def _settle(rows, tables, note, total=None):
    """본수·흉고·수고를 되살린다. 실패하면 이유 문자열."""
    lost = set()
    _fill_gap(rows, total or {}, lost)
    for r in rows:
        r.setdefault('read', {k for k in ('dbh', 'height', 'count') if k in r})
        if 'vol' not in r and 'count' in r:
            r['vol'] = round(r['count'] * r['unit'], 4)
            lost.add('재적')
        if 'vol' not in r:
            return '재적 칸이 비어 있는 줄이 있습니다'
        ok = 'count' in r and abs(r['count'] * r['unit'] - r['vol']) <= 0.0001 * r['count'] + 0.0012
        if not ok:
            whole = round(r['vol'] / r['unit']) if r['unit'] else 0
            if whole <= 0 or abs(whole * r['unit'] - r['vol']) > 0.0001 * whole + 0.0012:
                return f'단재적 {r["unit"]:.4f} · 재적 {r["vol"]:.4f} 줄의 본수를 정할 수 없습니다'
            r['count'] = whole
            r['read'].discard('count')
            lost.add('본수')
    # 경급: 오름차순이 아닌 읽힌 값은 버린다
    prev = 0
    for r in rows:
        if 'dbh' in r and (r['dbh'] <= prev or r['dbh'] > 120 or r['dbh'] % 2):
            del r['dbh']
            r['read'].discard('dbh')
        if 'dbh' in r:
            prev = r['dbh']
    sheet = _best_sheet(rows, tables)
    t = tables.get(sheet, {}) if sheet else {}
    for r in rows:
        if 'dbh' not in r and 'height' in r and t:
            cand = [d for (d, h), v in t.items() if h == r['height'] and abs(v - r['unit']) <= 0.00006]
            if len(cand) == 1:
                r['dbh'] = cand[0]
    # 남은 경급은 앞뒤 경급 사이 2㎝ 간격
    for i, r in enumerate(rows):
        if 'dbh' in r:
            continue
        before = next(((i - j, rows[j]['dbh']) for j in range(i - 1, -1, -1) if 'dbh' in rows[j]), None)
        after = next(((j - i, rows[j]['dbh']) for j in range(i + 1, len(rows)) if 'dbh' in rows[j]), None)
        if before:
            r['dbh'] = before[1] + 2 * before[0]
        elif after:
            r['dbh'] = max(2, after[1] - 2 * after[0])
        else:
            r['dbh'] = 6 + 2 * i
        lost.add('흉고직경')
    if any(rows[i]['dbh'] >= rows[i + 1]['dbh'] for i in range(len(rows) - 1)):
        return '경급 순서가 맞지 않습니다'
    for r in rows:
        if 'height' in r:
            continue
        cand = sorted((abs(v - r['unit']) / r['unit'], h) for (d, h), v in t.items() if d == r['dbh']) if t else []
        if cand and cand[0][0] < 0.08:
            r['height'] = cand[0][1]
            lost.add('수고(재적표)')
    for i, r in enumerate(rows):
        if 'height' in r:
            continue
        near = [rows[j]['height'] for j in sorted(range(len(rows)), key=lambda j: abs(j - i)) if 'height' in rows[j]]
        if not near:
            return '수고를 정할 수 없습니다'
        r['height'] = near[0]
        lost.add('수고(이웃 줄)')
    note(lost, sheet)
    return None


def _best_sheet(rows, tables):
    best = None
    for sheet, t in tables.items():
        hit = 0
        for r in rows:
            if 'dbh' in r and 'height' in r:
                v = t.get((r['dbh'], r['height']))
                hit += 2 if v is not None and abs(v - r['unit']) <= 0.00006 else 0
            elif 'dbh' in r:
                hit += 1 if any(abs(v - r['unit']) <= 0.00006 for (d, h), v in t.items() if d == r['dbh']) else 0
        if hit and (best is None or hit > best[0] or (hit == best[0] and not sheet.endswith('2') and best[1].endswith('2'))):
            best = (hit, sheet)
    if best:
        return best[1]
    # 정확히 맞는 칸이 없으면 단재적 차이가 가장 작은 표
    fits = []
    for sheet, t in tables.items():
        errs = []
        for r in rows:
            if 'dbh' not in r:
                continue
            c = [abs(v - r['unit']) / r['unit'] for (d, h), v in t.items() if d == r['dbh'] and r['unit']]
            if c:
                errs.append(min(c))
        if errs and len(errs) >= max(1, len([r for r in rows if 'dbh' in r]) // 2):
            fits.append((sum(errs) / len(errs), sheet.endswith('2'), sheet))
    return min(fits)[2] if fits else None


def _areas(scan, text):
    c = tight(text)
    for l in scan.get('lines') or []:
        c += '|' + tight(l.get('text'))
    plot = re.search(r'표준지면적[:：]?(?:\([^)]{0,8}\))?(\d{1,2}\.\d{1,3})ha', c)
    area = re.search(r'(?<!준지)(?<!야)(?<!사)면적[:：.]?(\d{1,3}\.\d{1,3})(?!ha당)', c)
    survey = re.search(r'조사면적[:：.]?(\d{1,3}\.\d{1,2})ha', c)
    land = re.search(r'임야면적[:：.]?(\d{1,3}\.\d{1,2})ha', c)
    if not area:
        area = re.search(r'표준지면적[:：]?(?:\([^)]{0,8}\))?\d{1,2}\.\d{1,3}ha[가-힣:：.]{1,6}(\d{1,3}\.\d{1,3})ha', c)
    return dict(plotHa=float(plot[1]) if plot else None, areaHa=float(area[1]) if area else None,
                surveyHa=float(survey[1]) if survey else None, landHa=float(land[1]) if land else None)


def read(doc, ledger, addr=''):
    from . import forest_tables
    name = doc.name
    try:
        texts = doc.all_page_texts() if hasattr(doc, 'all_page_texts') else [p.get('text', '') for p in doc.pages]
    except Exception:  # noqa: BLE001
        return []
    tables = None
    full, plot = [], []
    for i, text in enumerate(texts):
        scans = list(forest_tables.ocr_pages(doc, i))
        c = tight(text) + '|' + '|'.join(tight(x.get('text')) for x in scans)
        is_plot = ('표준지' in c and bool(re.search(r'재적조|단재적|단\s*재', c)) and '야장' not in c
                   and not re.search(r'벌채[예에]정수량조사서', c))
        is_full = bool(re.search(r'벌채[예에]정수량조사서', c)) and '야장' not in c and '표준지' not in c
        if not (is_plot or is_full):
            continue
        got, areas = None, {}
        for scan in scans:
            for k, v in _areas(scan, text).items():
                if v and not areas.get(k):
                    areas[k] = v
            t = table(scan)
            if t:
                got = (got or []) + [t]
        if not got:
            continue
        got.sort(key=lambda x: -len(x['rows']))
        t = got[0]
        t.update(page=i + 1, areas=areas, alts=got)
        for x in got:
            t['species'] = t['species'] or x['species']
        if not t['species']:
            # 수종이 안 읽힌 쪽: 바로 뒤 야장·표준지 쪽의 ‘수종 ○○’
            from . import yield_rules
            for j in range(i + 1, min(i + 4, len(texts))):
                cj = tight(texts[j])
                if '벌채예정수량조사서' in cj:
                    break
                m = re.search(r'수종([가-힣]{2,6}?)(?:흉|흌|흨|훜|특|수고|\d|$)', cj) or re.search(r'수종([가-힣]{2,5})', cj)
                if m and yield_rules.canonical(m[1], '')[0]:
                    t['species'] = m[1]
                    t['speciesFrom'] = j + 1
                    break
        (plot if is_plot else full).append(t)
    use = full or plot
    if not use:
        return []
    if tables is None:
        tables = _unit_tables()
    out, done = [], []
    for t in use:
        sp = t['species']
        where = f'{name} {t["page"]}쪽'
        if not sp:
            ledger.note(f'{where}: 수종 이름을 읽지 못해 이 쪽은 수량표에 넣지 못했습니다.', '판독')
            continue
        msgs = []

        def note(lost, sheet, t=t, msgs=msgs):
            if lost:
                msgs.append('·'.join(sorted(lost)) + (f' 되살림(재적표 {sheet})' if sheet and any('재적표' in x for x in lost) else ' 되살림'))
        import copy
        why, pick = None, None
        for alt in t['alts']:
            rows = copy.deepcopy(alt['rows'])
            m2 = []
            w = _settle(rows, _sheets_for(sp, tables, addr), lambda lost, sheet, m2=m2: m2.append((lost, sheet)), alt['total'] or t['total'])
            if w:
                why = why or w
                continue
            tot = alt['total'] or t['total']
            c = sum(r['count'] for r in rows)
            v = sum(r['vol'] for r in rows)
            score = (tot.get('count') == c) + (tot.get('vol') is not None and abs(tot['vol'] - v) <= max(0.02, 0.0006 * len(rows))) * 1
            if pick is None or score > pick[0]:
                pick = (score, rows, tot, m2)
        if pick:
            why = None
            t['rows'], t['total'] = pick[1], pick[2]
            for lost, sheet in pick[3]:
                note(lost, sheet)
        if why:
            ledger.note(f'{where} {sp} 재적 표: {why}. 이 쪽은 수량표에 넣지 못했습니다.', '판독')
            continue
        cnt = sum(r['count'] for r in t['rows'])
        vol = round(sum(r['vol'] for r in t['rows']), 4)
        tot = t['total']
        if tot.get('count') is not None and tot['count'] != cnt:
            # 읽힌 계가 다르면, 남은 재적 숫자로 빠진 줄이 있는지 알린다
            ledger.note(f'{where} {sp}: 줄 합계 {cnt:,}본이 표의 계 {tot["count"]:,}본과 다릅니다. 줄 값을 썼습니다. 원본과 대조하세요.', '판독')
        if tot.get('vol') is not None and abs(tot['vol'] - vol) > max(0.02, 0.0006 * len(t['rows'])):
            ledger.note(f'{where} {sp}: 줄 재적 합계 {vol:,.4f}㎥가 표의 계 {tot["vol"]:,}㎥와 다릅니다. 줄 값을 썼습니다. 원본과 대조하세요.', '판독')
        for r in t['rows']:
            out.append(dict(speciesRaw=sp, dbh=r['dbh'], height=r['height'], count=r['count'], unitVol=r['unit'], vol=r['vol'], page=t['page']))
        done.append((t, sp, tot.get('count') if full and tot.get('count') else cnt, tot.get('vol') if full and tot.get('vol') else vol, msgs))
        ok = (tot.get('count') == cnt if tot.get('count') is not None else True) and (abs(tot['vol'] - vol) <= max(0.02, 0.0006 * len(t['rows'])) if tot.get('vol') is not None else True)
        if t.get('speciesFrom'):
            msgs.append(f'수종은 {t["speciesFrom"]}쪽 표준지 표의 수종')
        ledger.note(f'{where} {sp} {"표준지" if not full else "전수"} 재적 표 {len(t["rows"])}줄 · {cnt:,}본 · {vol:,.4f}㎥'
                    + (' (표의 계와 일치)' if tot and ok else '') + (f' · {", ".join(msgs)}' if msgs else '') + '을 수량표 측정행으로 넣었습니다.', '자동')
    if not out:
        return []
    src = Source(name, f'{done[0][0]["page"]}쪽 ' + ('표준지 재적 조사' if not full else '벌채예정수량조사서'), sha256=getattr(doc, 'sha256', ''))
    if full:
        seen, area, lack = set(), 0.0, False
        for t, *_ in done:
            a = t['areas'].get('surveyHa') or t['areas'].get('areaHa')
            key = (a, t['areas'].get('landHa'))
            lack = lack or not a
            if a and key not in seen:
                seen.add(key)
                area += a
        if lack or not area:
            area = ledger.get('fellingAreaHa') or ledger.get('acceptAreaHa') or area
        if area:
            ledger.put('surveyAreaHa', round(area, 4), '전체 면적(ha)', src, note='벌채예정수량조사서 조사면적(전수)')
            ledger.put('plotAreaM2', round(area * 10000, 4), '표준지면적(㎡)', src, note='전수 조사: 조사면적 = 표준지면적')
    else:
        plots = {t['areas'].get('plotHa') for t, *_ in done if t['areas'].get('plotHa')}
        areas = {t['areas'].get('areaHa') for t, *_ in done if t['areas'].get('areaHa')}
        ph = plots.pop() if len(plots) == 1 else None
        ah = areas.pop() if len(areas) == 1 else None
        if ph:
            ledger.put('plotAreaM2', round(ph * 10000, 4), '표준지면적(㎡)', src, note='표준지 재적 조사의 표준지면적(전체 표준지 합)')
        if ah:
            ledger.put('surveyAreaHa', ah, '전체 면적(ha)', src, note='표준지 재적 조사의 면적')
        if not (ph and ah):
            return out
        k = ah / ph                                    # 표준지 → 전체 면적 환산
        ledger.put('surveySpecies40', [d[1] for d in done], '기초자료 수종', src)
        ledger.put('surveyCount40', float(round(sum(d[2] for d in done) * k)), '기초자료 본수 합계', src, status='계산',
                   note=f'표준지 본수 × {ah:g}ha ÷ {ph:g}ha')
        ledger.put('surveyVolume40', round(sum(d[3] for d in done) * k, 2), '기초자료 재적 합계(㎥)', src, status='계산',
                   note=f'표준지 재적 × {ah:g}ha ÷ {ph:g}ha')
        return out
    ledger.put('surveySpecies40', [d[1] for d in done], '기초자료 수종', src)
    ledger.put('surveyCount40', sum(d[2] for d in done), '기초자료 본수 합계', src, status='계산')
    ledger.put('surveyVolume40', round(sum(d[3] for d in done), 2), '기초자료 재적 합계(㎥)', src, status='계산')
    return out


def summary_rows(L, addr=''):
    """표를 못 읽었을 때: 평균 흉고·수고와 본수·재적으로 수종별 한 줄(전수). 돌려주는 값: (rows, 면적 ha, 설명) 또는 None."""
    from . import yield_rules

    def g(k):
        f = L.facts.get(k)
        return f.value if f is not None else None
    dbh, height = g('avgDbh'), g('avgHeight')
    count, vol = g('fellingCount'), g('fellingVolume')
    area = g('surveyAreaHa') or g('surveyAreaHaGeneral') or g('fellingAreaHa')
    try:
        dbh, height, count, vol, area = (float(str(x).split('/')[0]) if x is not None else None for x in (dbh, height, count, vol, area))
    except (TypeError, ValueError):
        return None
    if not (count and vol and area):
        return None
    if not dbh or not height:
        return None
    dbh = float(int(round(dbh / 2.0)) * 2) or 6.0
    height = float(round(height))
    rows = []
    parts = g('fellingSpeciesRows') or []
    parts = [p for p in parts if isinstance(p, dict) and p.get('species') and p.get('count') and p.get('volume')]
    if parts and abs(sum(float(p['count']) for p in parts) - count) <= max(1, count * 0.01):
        for p in parts:
            c, v = float(p['count']), float(p['volume'])
            rows.append(dict(speciesRaw=p['species'], dbh=dbh, height=height, count=int(round(c)), unitVol=round(v / c, 4), vol=v, page='평균 역산'))
        how = '벌채예정 수종별 본수·재적'
    elif g('mixRatio415') and g('speciesPair415'):
        full = {'소': '소나무', '낙': '낙엽송', '참': '참나무류', '잣': '잣나무', '리': '리기다소나무', '활': '기타활엽수'}
        a, b = g('mixRatio415')
        n1, n2 = (full.get(x, x) for x in g('speciesPair415'))
        c1 = int(round(count * a / 100))
        v1 = round(vol * a / 100, 2)
        for sp, c, v in ((n1, c1, v1), (n2, int(round(count)) - c1, round(vol - v1, 2))):
            if c > 0 and v > 0:
                rows.append(dict(speciesRaw=sp, dbh=dbh, height=height, count=c, unitVol=round(v / c, 4), vol=v, page='평균 역산'))
        how = f'혼효율 {a}:{b}로 나눈 본수·재적'
    else:
        names = [n for n in (g('surveySpecies40') or g('fellingSpecies') or []) if isinstance(n, str)] if not isinstance(g('fellingSpecies'), str) else [g('fellingSpecies')]
        sp = None
        for n in names + [g('mainSpecies') or '', '소나무']:
            if n and yield_rules.canonical(n, addr)[0]:
                sp = n
                break
        rows.append(dict(speciesRaw=sp, dbh=dbh, height=height, count=int(round(count)), unitVol=round(vol / count, 4), vol=vol, page='평균 역산'))
        how = '공문 벌채 본수·재적'
    text = (f'재적 표가 손글씨·흐린 스캔이라 줄별로 읽지 못해, 벌채예정수량조사서·공문의 평균 흉고 {dbh:g}㎝·수고 {height:g}m와 '
            f'{how}({count:,.0f}본 · {vol:,.2f}㎥)로 수량표를 전수 한 줄씩 채웠습니다(평균 역산, 단재적 = 재적 ÷ 본수). 전체 면적 {area:g}ha.')
    return rows, area, text


def general(doc, ledger):
    """벌채예정수량조사서 일반현황 줄(‘임 3.56 55/25-90 26/6-36 13/8-15 1,425 469.08’)을 낱말 줄에서 읽는다."""
    from . import forest_tables
    try:
        texts = doc.all_page_texts() if hasattr(doc, 'all_page_texts') else [p.get('text', '') for p in doc.pages]
    except Exception:  # noqa: BLE001
        return False
    tri = re.compile(r'^(\d{1,3})/(\d{1,3})[-~](\d{1,3})$')
    for i, text0 in enumerate(texts):
        text = text0 + '\n' + '\n'.join(x.get('text', '') for x in forest_tables.ocr_pages(doc, i))
        mr = re.search(r'침엽수(\d{1,2}):(\d{1,2})', tight(text))
        if mr and int(mr[1]) + int(mr[2]) == 100 and ledger.get('mixRatio415') is None:
            ledger.put('mixRatio415', [int(mr[1]), int(mr[2])], '혼효율(침엽:활엽)',
                       Source(doc.name, f'{i + 1}쪽 혼효율', sha256=getattr(doc, 'sha256', '')))
        ms = re.search(r'(?:모두베기|솎아베기|골라베기)(?:수종)?(소|소나무|낙|참|잣|리)[·,]?(활|참|낙)(?!엽|나무|엽송)', tight(text))
        if ms and ledger.get('speciesPair415') is None:
            ledger.put('speciesPair415', [ms[1], ms[2]], '벌채 수종 약칭', Source(doc.name, f'{i + 1}쪽 수종', sha256=getattr(doc, 'sha256', '')))
    for i, text in enumerate(texts):
        if '벌채예정수량조사서' not in tight(text) and '수량조사서' not in tight(text):
            continue
        for scan in forest_tables.ocr_pages(doc, i):
            for l in scan.get('lines') or []:
                runs = sorted(l.get('runs') or [], key=lambda r: r[0])
                toks = [tight(r[4]).strip(',|』)') for r in runs]
                idx = [k for k, t in enumerate(toks) if tri.match(t)]
                if len(idx) < 3:
                    continue
                age_t, dbh_t, h_t = (tri.match(toks[k]) for k in idx[:3])
                if not (int(dbh_t[2]) <= int(dbh_t[1]) <= int(dbh_t[3]) and int(h_t[2]) <= int(h_t[1]) <= int(h_t[3])):
                    continue
                before = [t for t in toks[:idx[0]] if re.fullmatch(r'\d{1,3}\.\d{1,2}', t)]
                after = toks[idx[2] + 1:]
                cnt = next((t for t in after if re.fullmatch(r'\d{1,3}(?:,\d{3})+|\d{1,6}', t)), None)
                vol = next((t for t in after if re.fullmatch(r'\d{1,5}\.\d{1,2}', t)), None)
                m = {1: before[-1] if before else None, 2: age_t[1], 3: age_t[2], 4: age_t[3], 5: dbh_t[1], 8: h_t[1],
                     11: cnt or '', 12: vol or ''}
                src = Source(doc.name, f'{i + 1}쪽 벌채예정수량조사서 일반현황', sha256=getattr(doc, 'sha256', ''))
                age = f'{m[2]}/{m[3]}~{m[4]}'
                vals = [('surveyAreaHaGeneral', float(m[1]) if m[1] else None, '면적(ha)'), ('ageText', age, '임령'),
                        ('avgDbh', float(m[5]), '평균가슴높이지름(㎝)'), ('avgHeight', float(m[8]), '평균수고(m)')]
                for key, v, label in vals:
                    if v is not None and ledger.get(key) in (None, ''):
                        ledger.put(key, v, label, src, status='확인', note='4.0.15 낱말 줄 판독')
                if cnt and vol and ledger.get('fellingCount') in (None, ''):
                    ledger.put('fellingCount', float(cnt.replace(',', '')), '벌채 본수', src, status='확인')
                if cnt and vol and ledger.get('fellingVolume') in (None, ''):
                    ledger.put('fellingVolume', float(vol), '벌채재적(㎥)', src, status='확인')
                ledger.note(f'{doc.name} {i + 1}쪽 벌채예정수량조사서 일반현황을 낱말 줄로 읽었습니다: 면적 {m[1]}ha · 임령 {age} · '
                            f'평균 흉고 {m[5]}㎝ · 평균 수고 {m[8]}m · {m[11]}본 · {m[12]}㎥.', '판독')
                return True
    return False
