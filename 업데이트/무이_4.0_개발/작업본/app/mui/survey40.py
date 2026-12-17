"""4.0.1: 스캔한 기초자료의 ‘벌채예정수량조사서’(수종별 흉고직경·수고·본수·단재적·재적 표)를 읽어 수량표 측정행으로 만든다.

스캔 판독은 단재적·재적 칸(소수 넷째 자리)은 잘 읽고 흉고직경·수고·본수 칸은 자주 놓친다. 그래서
- 본수는 읽힌 값, 없으면 재적 ÷ 단재적(정수로 떨어질 때만),
- 흉고직경은 읽힌 값과 2㎝ 간격 순서,
- 수고는 읽힌 값, 없으면 양식의 재적표 가운데 단재적이 모든 줄에서 가장 잘 맞는 표가 가리키는 값
으로 되살리고, 표의 ‘계’(본수·재적)와 맞는지 검산한다. 맞지 않으면 쓰지 않는다. 되살린 값은 메모로 남긴다.
"""
import re

from . import forest_tables, yield_rules
from .ledger import Source

_DEC4 = re.compile(r'^\d{1,3}\D{0,2}\d{4}$')


def tight(text):
    return re.sub(r'\s+', '', str(text or ''))


def _scans(doc, i):
    page = doc.pages[i] if i < len(doc.pages) else None
    if page and page.get('lines') and len(tight(page.get('text'))) > 80:
        yield page
    yield from forest_tables.ocr_pages(doc, i)


def _dec4(text):
    t = tight(text)
    if not _DEC4.match(t):
        return None
    m = re.match(r'^(\d{1,3})\D{0,2}(\d{4})$', t)
    return float(m[1] + '.' + m[2])


def _int(text):
    t = tight(text).replace(',', '')
    return int(t) if re.fullmatch(r'\d{1,5}', t) else None


def _mid(run):
    return (run[0] + run[2]) / 2


def _species(lines, top):
    for l in lines:
        if l['mid'] >= top:
            break
        for r in l['runs']:
            t = tight(r[4])
            if re.fullmatch(r'[가-힣]{2,7}', t) and not re.search(r'소재지|면적|조사|작업|모두|번지|성명', t):
                name = yield_rules.canonical(t, '')[0]
                if name:
                    return t
    return None


def _table(scan):
    """한 번의 판독에서 표 줄을 뽑는다. 줄마다 unit, vol과 읽힌 dbh·height·count."""
    lines = scan['lines']
    head = next((l for l in lines if '단재적' in tight(l['text']) and '본수' in tight(l['text'])), None)
    if not head:
        return None
    col = {}
    for r in head['runs']:
        t = tight(r[4])
        if '흉고' in t or t in ('경급', '직경'):
            col['dbh'] = _mid(r)
        elif t == '수고':
            col['height'] = _mid(r)
        elif t.startswith('본수'):
            col['count'] = _mid(r)
        elif '단재적' in t:
            col['unit'] = _mid(r)
        elif t == '재적':
            col['vol'] = _mid(r)
    if not all(k in col for k in ('count', 'unit')):
        return None
    col.setdefault('vol', col['unit'] + (col['unit'] - col['count']) * 1.15)
    col.setdefault('dbh', col['count'] - (col['unit'] - col['count']) * 2.4)
    col.setdefault('height', (col['dbh'] + col['count']) / 2)
    gap = max(12.0, (col['unit'] - col['count']) * 0.45)
    rows, total = [], {}
    for l in lines:
        if l['mid'] <= head['mid'] + 2:
            continue
        decs = [(r, _dec4(r[4])) for r in l['runs'] if _dec4(r[4]) is not None]
        row = {}
        for r, v in decs:
            key = min(('unit', 'vol'), key=lambda k: abs(col[k] - _mid(r)))
            if abs(col[key] - _mid(r)) < gap * 1.6 and key not in row:
                row[key] = v
        if 'unit' in row and 'vol' in row:
            for r in l['runs']:
                v = _int(r[4])
                if v is None:
                    continue
                key = min(('dbh', 'height', 'count'), key=lambda k: abs(col[k] - _mid(r)))
                if abs(col[key] - _mid(r)) < gap and key not in row:
                    row[key] = v
            row['y'] = l['mid']
            rows.append(row)
        elif rows and not total and not decs:
            # 계 줄: ‘1 568’ ‘451 .55’처럼 갈라져 읽히는 숫자를 칸별로 이어 붙인다
            cnt = ''.join(tight(r[4]).replace(',', '') for r in l['runs']
                          if abs(col['count'] - _mid(r)) < gap * 1.3 and re.fullmatch(r'[\d,]+', tight(r[4])))
            vol = ''.join(tight(r[4]) for r in l['runs']
                          if abs(col['vol'] - _mid(r)) < gap * 1.8 and re.fullmatch(r'[\d.,]+', tight(r[4])))
            if cnt.isdigit():
                total['count'] = int(cnt)
            if re.fullmatch(r'\d+\.\d{1,2}', vol.replace(',', '')):
                total['vol'] = float(vol.replace(',', ''))
    return dict(rows=rows, total=total) if rows else None


def _merge(tables):
    rows, total = {}, {}
    for t in tables:
        for k, v in t['total'].items():
            total.setdefault(k, v)
        for r in t['rows']:
            key = round(r['unit'] * 10000)
            cur = rows.setdefault(key, dict(unit=r['unit'], vols=[], read=set()))
            cur['vols'].append(r['vol'])
            for k in ('dbh', 'height', 'count'):
                if k in r and k not in cur:
                    cur[k] = r[k]
                    cur['read'].add(k)
    out = []
    for key in sorted(rows):
        r = rows[key]
        r['vol'] = max(set(r['vols']), key=r['vols'].count)
        out.append(r)
    return out, total


def _counts(rows):
    for r in rows:
        calc = r['vol'] / r['unit'] if r['unit'] else 0
        whole = round(calc)
        exact = whole > 0 and abs(whole * r['unit'] - r['vol']) <= 0.00006 * whole + 0.0006
        if 'count' in r and abs(r['count'] * r['unit'] - r['vol']) <= 0.00006 * r['count'] + 0.0006:
            continue
        if exact:
            if 'count' in r:
                r['read'].discard('count')
            r['count'] = whole
        else:
            return False
    return True


def _dbhs(rows):
    known = [(i, r['dbh']) for i, r in enumerate(rows) if 'dbh' in r]
    if not known:
        return False
    best = None
    for i0, d0 in known:                      # 2㎝ 간격으로 가장 많은 판독값과 맞는 기준을 고른다
        fit = sum(1 for i, d in known if d == d0 + 2 * (i - i0))
        if best is None or fit > best[0]:
            best = (fit, i0, d0)
    fit, i0, d0 = best
    if fit < max(2, (len(known) + 1) // 2):
        return False
    for i, r in enumerate(rows):
        d = d0 + 2 * (i - i0)
        if d <= 0:
            return False
        if r.get('dbh') != d:
            r['dbh'] = d
            r['read'].discard('dbh')
    return True


def _unit_tables():
    from .templates333 import collect_template
    from . import readers
    path = collect_template()
    out = {}
    for sheet, item in readers.workbook_sheets(str(path)).items():
        cells = item['cells']
        if '흉고' not in tight(str(cells.get('A2', ('',))[0])):
            continue
        t = {}
        for ref, (value, _) in cells.items():
            m = re.fullmatch(r'([A-Z]+)(\d+)', ref)
            if not m or m[1] == 'A' or int(m[2]) <= 2 or not isinstance(value, (int, float)):
                continue
            d = cells.get(m[1] + '2', (None,))[0]
            h = cells.get('A' + m[2], (None,))[0]
            if isinstance(d, int) and isinstance(h, int) and 0 < value < 10:
                t[(d, h)] = float(value)
        if t:
            out[sheet] = t
    return out


def _heights(rows):
    """읽힌 수고는 그대로. 빠진 수고는 단재적이 전 줄에서 가장 잘 맞는 재적표로 되살린다. 반환: 쓴 표 이름 또는 '' / None(실패)."""
    if all('height' in r for r in rows):
        return ''
    try:
        tables = _unit_tables()
    except Exception:  # noqa: BLE001
        return None
    fits = []
    for sheet, t in tables.items():
        hs, worst, amb = [], 0.0, 0.0
        for r in rows:
            cand = sorted((abs(v - r['unit']) / r['unit'], h) for (d, h), v in t.items() if d == r['dbh'])
            if not cand:
                worst = 9
                break
            hs.append(cand[0][1])
            worst = max(worst, cand[0][0])
            if len(cand) > 1:
                amb = max(amb, cand[0][0] / max(cand[1][0], 1e-9))
        if worst < 9:
            fits.append((worst, amb, sheet, hs))
    if not fits:
        return None
    fits.sort()
    worst, amb, sheet, hs = fits[0]
    rival = next((f for f in fits[1:] if f[3] != hs), None)
    if worst > 0.02 or amb > 0.5 or (rival and rival[0] < worst * 1.3):
        return None
    for r, h in zip(rows, hs):
        if 'height' in r and r['height'] != h:
            return None                        # 읽힌 수고와 어긋나면 되살리지 않는다
    for r, h in zip(rows, hs):
        if 'height' not in r:
            r['height'] = h
    return sheet


def read(doc, ledger):
    """측정행 목록을 돌려준다. 조사면적(전수)과 수종·합계는 ledger에 적는다."""
    name = doc.name
    try:
        texts = doc.all_page_texts() if hasattr(doc, 'all_page_texts') else [p.get('text', '') for p in doc.pages]
    except Exception:  # noqa: BLE001
        return []
    out, pages, area = [], [], None
    for i, text in enumerate(texts):
        c = tight(text)
        if '단재적' not in c or '수량조사서' not in c or '야장' in c or '표준지' in c:
            continue
        scans = list(_scans(doc, i))
        tables = [t for t in map(_table, scans) if t]
        if not tables:
            continue
        sp = None
        for s in scans:
            head = next((l for l in s['lines'] if '단재적' in tight(l['text'])), None)
            sp = sp or (_species(s['lines'], head['mid']) if head else None)
        rows, total = _merge(tables)
        where = Source(name, f'{i + 1}쪽 벌채예정수량조사서', sha256=getattr(doc, 'sha256', ''))
        if not sp:
            ledger.note(f'{name} {i + 1}쪽 벌채예정수량조사서: 수종 이름을 읽지 못해 수량표에 넣지 못했습니다.', '판독')
            continue
        if not _counts(rows) or not _dbhs(rows):
            ledger.note(f'{name} {i + 1}쪽 {sp} 벌채예정수량조사서: 본수 또는 흉고직경을 되살리지 못해 수량표에 넣지 못했습니다.', '판독')
            continue
        used = _heights(rows)
        if used is None:
            ledger.note(f'{name} {i + 1}쪽 {sp} 벌채예정수량조사서: 수고를 읽지 못했고 단재적으로도 정할 수 없어 수량표에 넣지 못했습니다.', '판독')
            continue
        cnt = sum(r['count'] for r in rows)
        vol = round(sum(r['vol'] for r in rows), 2)
        if total.get('count') is not None and total['count'] != cnt:
            ledger.note(f'{name} {i + 1}쪽 {sp}: 줄 합계 {cnt:,}본이 표의 계 {total["count"]:,}본과 달라 수량표에 넣지 못했습니다.', '판독')
            continue
        if total.get('vol') is not None and abs(total['vol'] - vol) > 0.02:
            ledger.note(f'{name} {i + 1}쪽 {sp}: 줄 재적 합계 {vol}㎥가 표의 계 {total["vol"]}㎥와 달라 수량표에 넣지 못했습니다.', '판독')
            continue
        lost = sorted({k for r in rows for k in ('dbh', 'height', 'count') if k not in r['read']})
        if lost:
            label = {'dbh': '흉고직경', 'height': '수고', 'count': '본수'}
            how = []
            if 'count' in lost:
                how.append('본수 = 재적 ÷ 단재적')
            if 'dbh' in lost:
                how.append('흉고직경 = 2㎝ 간격 순서')
            if 'height' in lost:
                how.append(f'수고 = 단재적이 맞는 재적표({used})' if used else '수고')
            ledger.note(f'{name} {i + 1}쪽 {sp} {len(rows)}줄: 스캔에서 일부 {"·".join(label[k] for k in lost)} 칸이 읽히지 않아 '
                        f'{", ".join(how)}(으)로 되살렸습니다. 합계 {cnt:,}본 · {vol:,.2f}㎥'
                        + (' (표의 계와 일치)' if total else '') + '. 원본과 한 번 대조하세요.', '판독')
        for r in rows:
            out.append(dict(speciesRaw=sp, dbh=r['dbh'], height=r['height'], count=r['count'], unitVol=r['unit'], vol=r['vol'], page=i + 1))
        pages.append((sp, cnt, vol, where))
        for s in scans:
            for l in s['lines']:
                m = re.search(r'조사면적[:：.•]?(\d{1,3}\.\d{1,2})ha', tight(l['text']))
                if m and not area:
                    area = (float(m[1]), where)
    if not out:
        return []
    if area:
        ledger.put('plotAreaM2', round(area[0] * 10000, 4), '표준지면적(㎡)', area[1], note='벌채예정수량조사서의 조사면적(전체 본수 표)')
        ledger.put('surveyAreaHa', area[0], '전체 면적(ha)', area[1])
    ledger.put('surveySpecies40', [p[0] for p in pages], '기초자료 수종', pages[0][3])
    ledger.put('surveyCount40', sum(p[1] for p in pages), '기초자료 본수 합계', pages[0][3], status='계산')
    ledger.put('surveyVolume40', round(sum(p[2] for p in pages), 2), '기초자료 재적 합계(㎥)', pages[0][3], status='계산')
    return out
