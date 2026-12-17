"""Supplemental layouts for forestry records. Never cross-join by site name alone."""
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
from pathlib import Path
import re

from . import readers, species
from .ledger import Source


def tight(text):
    return re.sub(r'\s+', '', text or '')


def put_comp(doc, ledger, label, records, location, area=None, plot=None, **extra):
    count = sum(r['count'] for r in records)
    cp = dict(label=label, rows=records, sheets=[location], species=[],
              areaHa=area, plotM2=plot, sampleCount=count, volume=None,
              countEstimate=round(count * area * 10000 / plot, 4) if plot and area else None,
              workType=None, purpose=None, fellKind=None)
    cp.update(extra)
    summary = f'측정 {len(records):,}행 · {count:,}본'
    if plot:
        summary += f' · 적용면적 {plot:,}㎡'
    ledger.put(f'comp.{label}', summary, f'소반 {label} 조사 내용',
               Source(doc.name, location, sha256=doc.sha256))
    return cp


def in_rows(grid, sheet, key, ledger, doc):
    """A raw visible plot with no headings, followed by an explicit count total."""
    if not key or len(grid) < 9:
        return None
    records = []
    for i in range(1, max(r for r, _ in grid) + 1):
        sp, dbh, h, n = (grid.get((i, c)) for c in range(2, 6))
        if not sp and not dbh and not h and n:
            if not records or sum(r['count'] for r in records) != n:
                return None
            return put_comp(doc, ledger, key, records, f'[{sheet}] B1:E{i}')
        if not isinstance(sp, str) or not species.canonical(sp)[0]:
            return None
        if not all(isinstance(v, (int, float)) and v > 0 for v in (dbh, h, n)):
            return None
        if not (dbh <= 200 and h <= 80 and int(n) == n):
            return None
        records.append(dict(speciesRaw=sp.strip(), dbh=dbh, height=h, count=int(n),
                            unitVol=None, vol=None, src=f'[{sheet}] B{i}:E{i}'))
    return None


def read_totals(page, i, doc, ledger):
    """Keep land area, treatment area, stand volume and harvest volume separate."""
    rows = [l['text'] for l in page.get('lines', [])]
    text = tight(' '.join(rows))
    def put(key, value, label, loc):
        ledger.put(key, value, label, Source(doc.name, f'{i+1}쪽 {loc}', sha256=doc.sha256))

    if '입목축적조사서' in text:
        for field, key, label in [('조사지면적', 'surveyAreaHa', '전체 면적(ha)'),
                                  ('표준지면적', 'plotAreaM2', '표준지면적(㎡)')]:
            m = re.search(field + r'[:：]?(\d[\d,]*)(?:㎡|m²|m2)', text)
            if m:
                value = int(m[1].replace(',', ''))
                put(key, value / 10000 if field == '조사지면적' else value, label, field)
    if '산물수집' in text and '솎아베기' in text and '숲가꾸기면적' in text:
        m = re.search(r'산물수집[:：]?(\d+(?:\.\d+)?)ha', text)
        if m:
            put('surveyAreaHa', float(m[1]), '전체 면적(ha)', '산물수집 면적')
            put('workType', '솎아베기', '작업종', '숲가꾸기 면적')
    if '벌채예정수량조사서' in text:
        for line in rows:
            m = re.match(r'^\s*(모두(?:베기)?|솎아베기|골라베기)\s+[가-힣,·\s]+\s+'
                         r'(\d+\.\d+)\s+(\d[\d,]*)[)〕]?\s+(\d+\.\d+)\s+(.*)', line)
            if not m:
                continue
            put('workType', '모두베기' if m[1] == '모두' else m[1], '작업종', '벌채종')
            if sum(bool(re.match(r'^\s*(모두|솎아베기|골라베기).*\d+\.\d+', x)) for x in rows) == 1:
                put('fellingAreaHa', float(m[2]), '벌채면적(ha)', '벌채예정수량 면적')
                put('fellingCount', int(m[3].replace(',', '')), '벌채 본수', '벌채예정수량 본수')
                put('fellingVolume', float(m[4]), '벌채재적(㎥)', '벌채예정수량 재적')


def parse_tree_counts(page, i, doc, ledger, label):
    """표준지 입목본수: 직경 | 1..n | 계 | 수고 | 단재적 | ha당 본수·재적 | 총 본수·재적."""
    lines = [l['text'] for l in page['lines']]
    if '표준지입목본수' not in tight(' '.join(lines)) or not label:
        return None
    records, current, letters, plots = [], [], [], set()
    for line in lines:
        if tight(line).startswith('소계'):
            name = ''.join(letters)
            subtotal = re.findall(r'\d[\d,]*(?:\.\d+)?', line)
            if not current or not species.canonical(name)[0] or len(subtotal) < 5:
                return None
            if sum(r['count'] for r in current) != float(subtotal[-5].replace(',', '')):
                return None
            for row in current:
                row['speciesRaw'] = name
            records += current
            current, letters = [], []
            continue
        if tight(line).startswith('합계'):
            break
        first = line.split()
        if first and re.fullmatch(r'[가-힣]', first[0]):
            letters.append(first[0])
            first = first[1:]
        if len(first) < 8 or not all(re.fullmatch(r'\d[\d,]*(?:\.\d+)?', x) for x in first):
            continue
        ns = [float(x.replace(',', '')) for x in first]
        dbh = ns[0]
        n, h, unit, per_ha, ha_vol, _, _ = ns[-7:]
        if not (n > 0 and n.is_integer() and per_ha > 0):
            return None
        if sum(ns[1:-7]) != n or abs(per_ha * unit - ha_vol) > 0.006:
            return None
        plots.add(round(10000 * n / per_ha, 4))
        current.append(dict(dbh=dbh, height=h, count=int(n), unitVol=unit,
                            vol=round(n * unit, 6), src=f'{i+1}쪽 경급 {dbh:g}'))
    if current or not records or len(plots) != 1:
        return None
    area = ledger.get('fellingAreaHa')
    ledger.note(f'{i+1}쪽 표준지 입목본수 계 ÷ ha당 본수 × 10,000으로 표준지 면적을 역산했습니다.', '산식')
    return put_comp(doc, ledger, label, records, f'{i+1}쪽 표준지 입목본수', area, plots.pop(),
                    volume=ledger.get('fellingVolume'), fellCount=ledger.get('fellingCount'))


def removal_pages(doc, ledger, label_for):
    """Only the removal column is in scope. These rows are already per hectare."""
    groups = defaultdict(list)
    refs = defaultdict(list)
    expected = {}
    for i, page in enumerate(doc.pages):
        lines = [l['text'] for l in page['lines']]
        text = tight(' '.join(lines))
        if '산물수집수량조서' not in text or '제거본' not in text:
            continue
        m = re.search(r'수종([가-힣]+?)본수제거율', text)
        key = label_for(text.replace('/', '-'))
        if not key or not m or not species.canonical(m[1])[0]:
            continue
        sp = m[1]
        refs[key].append(i + 1)
        for line in lines:
            total = re.match(r'총\s*계\s+(\d[\d,]*)\s*본\s+(\d[\d,]*)\s*본\s+(\d[\d,]*(?:\.\d+)?)', line)
            if total:
                expected[key] = [float(x.replace(',', '')) for x in total.groups()]
            row = re.match(r'^\s*(\d+)\s+(\d+(?:\.\d+)?)\s+(\d+)\s+(\d+)\s+(\d+\.\d+)\s+(\d+\.\d+)\s', line)
            if not row:
                continue
            dbh, h, total_n, n, unit, vol = map(float, row.groups())
            if n > total_n or abs(n * unit - vol) > 0.0006 * n:
                continue
            groups[key].append(dict(speciesRaw=sp, dbh=dbh, height=h, count=int(n), unitVol=unit,
                                    vol=vol, src=f'{i+1}쪽 경급 {dbh:g} 제거본수'))
    out = []
    if not groups:
        return []
    summary = tight(' '.join(l['text'] for p in doc.pages for l in p['lines']))
    for key, records in groups.items():
        if key not in expected:
            continue
        stand, count, vol = expected[key]
        if (stand < count or sum(r['count'] for r in records) != count or abs(sum(r['vol'] for r in records) - vol) > 0.01
                or f'ha당제거본수:{count:g}본' not in summary or f'ha당제거량:{vol:g}㎥' not in summary):
            ledger.note('산물수집 수량조서의 제거본수·재적 및 ha당 집계표를 대조하세요.', '검산')
            continue
        area = ledger.get('surveyAreaHa') if len(groups) == 1 else None
        location = ', '.join(str(i) for i in refs[key]) + '쪽 산물수집 수량조서'
        cp = put_comp(doc, ledger, key, records, location, area, 10000, perHaVolume=vol,
                      volume=round(vol * area, 2) if area else None, workType='솎아베기')
        ledger.note(f'{location}의 제거본수 {count:g}본과 재적 {vol:g}㎥는 ha당 값입니다. '
                    '수량표 환산에 1ha를 적용했습니다.', '산식')
        out.append(cp)
    return out


def ocr_pages(doc, idx):
    layouts = getattr(doc, 'ocr_layout', {}) or {}
    for rec in layouts.get(str(idx), layouts.get(idx, {})).values():
        if not isinstance(rec, dict) or not rec.get('words') or not rec.get('w'):
            continue
        scale = 595 / rec['w']
        runs = [(x*scale, y*scale, (x+w)*scale, (y+h)*scale, t)
                for x, y, w, h, t, *_ in rec['words'] if t]
        yield dict(text=rec.get('text', ''), width=595, height=rec['h']*scale,
                   lines=readers.group_lines(runs, tol=3), runs=runs)


def holder_text(text):
    """Require a labelled person, never take the drafter or municipal official."""
    t = re.sub(r'[ \t]+', ' ', text)
    patterns = [
        r'(?:^|\n)\s*(?:\d+[.)]\s*)?(?:신\s*고\s*인|수\s*허\s*가\s*자|매\s*수\s*자|신\s*청\s*인)\s*[:：]\s*',
        r'(?:^|\n)\s*(?:(?:신\s*고\s*인|수\s*허\s*가\s*자|허가를\s*받은\s*자)\s*)?성\s*명\s*[:：|]?\s*',
    ]
    for prefix in patterns:
        m = re.search(prefix + r'([가-힣](?: *[가-힣]){1,3}?)(?=[ \t]*(?:\r?\n|$|주민|생년|주\s*소|전화|\(서명))', t)
        if not m:
            continue
        name = tight(m[1])
        if name not in ('신고인', '신청인', '수허가자', '주소', '생년월일', '업체명', '법인명', '명칭', '성명', '산림', '산림소재', '주민번호', '수신', '산림사업', '작성자'):
            return name
    return None


@lru_cache(maxsize=1)
def unit_tables(path, modified_ns):
    """Reverse index from the local application template, keyed by exact four-decimal unit volume."""
    tables = readers.workbook_sheets(path)
    rev = defaultdict(set)
    for sheet, item in tables.items():
        if sheet not in species.ROWS:
            continue
        cells = item['cells']
        if '흉고' not in tight(str(cells.get('A2', ('',))[0])):
            continue
        for ref, (value, _) in cells.items():
            cell = re.fullmatch(r'([A-Z]+)(\d+)', ref)
            if not cell or cell[1] == 'A' or int(cell[2]) <= 2 or not isinstance(value, (float, int)):
                continue
            dbh = cells.get(cell[1] + '2', (None,))[0]
            height = cells.get('A' + cell[2], (None,))[0]
            if isinstance(dbh, int) and isinstance(height, int) and 0 < value < 10:
                rev[round(value * 10000)].add((sheet, dbh, height))
    return rev


def _decimal_words(line):
    """OCR sometimes splits 0.1234 into two adjacent words, 0 and 1234."""
    runs = line['runs']
    for index, run in enumerate(runs):
        text = run[4]
        if re.fullmatch(r'\d', text) and index + 1 < len(runs):
            after = runs[index + 1]
            if 0 <= after[0] - run[2] < 5 and re.fullmatch(r'\d{4}', after[4]):
                text += '.' + after[4]
        if re.fullmatch(r'\d\.\d{4}', text):
            yield run[0], round(float(text) * 10000)


def _resolve_group(group, lookup, body):
    """Accept a table species only when all unit volumes and observed dimensions match uniquely."""
    candidates = []
    for line in group:
        possible = {(name, dbh, h) for name, dbh, h in lookup.get(line['unit'], ())
                    if (not line['numbers'] or dbh in line['numbers'])
                    and (not line['height'] or h in line['height'])}
        if not possible:
            return []
        candidates.append(possible)
    names = set.intersection(*[{v[0] for v in vs} for vs in candidates])
    if len(names) > 1:
        # 신갈나무와 기타활엽수처럼 단재적표가 같은 경우 공문의 수종명이 필요하다.
        names = {name for name in names if name in body or
                 (name == '기타활엽수' and '기타활잡' in body)}
    if len(names) != 1:
        return []
    rows = []
    for sample, choices in zip(group, candidates):
        matches = [v for v in choices if v[0] in names]
        if len(matches) != 1:
            return []
        name, dbh, height = matches[0]
        unit = sample['unit'] / 10000
        rows.append(dict(speciesRaw=name, dbh=dbh, height=height, count=sample['n'], unitVol=unit,
                         vol=round(unit * sample['n'], 4), src=f'{sample["page"]}쪽 경급 {dbh:g} · 단재적표 대조'))
    return rows


def _scanned_groups(pages, plot_m2, i):
    # Align overlaid 220/300 dpi readings by page coordinates, then use the
    # repeated pair of columns (unit, volume) to find the inventory table.
    lines = readers.group_lines([run for p in pages for run in p['runs']], tol=3)
    anchors = Counter()
    for page in pages:
        for line in page['lines']:
            pair = list(_decimal_words(line))
            if len(pair) >= 2:
                anchors[round(pair[0][0])] += 1
    if not anchors:
        return None
    unit_x = anchors.most_common(1)[0][0]
    groups, group, last_y = [], [], None
    for line in lines:
        if '합계' in line['text'] and group:
            groups.append(group)
            group = []
            continue
        pairs = set()
        for page in pages:
            for raw in page['lines']:
                if abs(raw['mid'] - line['mid']) > 3:
                    continue
                values = list(_decimal_words(raw))
                units = [n for x, n in values if abs(x - unit_x) < 5]
                amounts = [n for x, n in values if 15 < x - unit_x < 60]
                pairs.update((u, v // u) for u in units for v in amounts if u and v and not v % u)
        if not pairs:
            continue
        if len(pairs) != 1:
            return None
        unit, n = pairs.pop()
        nums = {(round(r[0]), int(r[4])) for r in line['runs'] if re.fullmatch(r'\d{1,4}', r[4])}
        if not any((unit_x - 24 < x < unit_x - 6 and v == n) or
                   (x > unit_x + 60 and abs(v * plot_m2 / 10000 - n) < 0.001) for x, v in nums):
            return None
        if group and last_y is not None and line['mid'] - last_y > 100:
            groups.append(group)
            group = []
        last_y = line['mid']
        group.append(dict(page=i+1, unit=unit, n=n,
                          numbers={v for x, v in nums if x < unit_x - 55},
                          height={v for x, v in nums if unit_x - 55 <= x <= unit_x - 28}))
    if group:
        groups.append(group)
    return groups


def scanned_fieldbook(doc, i, label_for, ledger):
    pages = list(ocr_pages(doc, i))
    if not pages:
        return None
    text = tight(' '.join(p['text'] for p in pages))
    if '재적조서' not in text or '표준지면적' not in text:
        return None
    plot = re.search(r'표준지면적[.:：•]*(0\.\d+)ha', text)
    key = label_for(text)
    if not plot or not key:
        return None
    plot_m2 = round(float(plot[1]) * 10000, 4)
    if not plot_m2:
        return None
    groups = _scanned_groups(pages, plot_m2, i)
    if not groups:
        return None
    template = Path(__file__).resolve().parents[2] / '양식원본' / '수집'
    path = next(template.glob('*AI 샘플2.xlsx'), None)
    if not path:
        return None
    lookup = unit_tables(path, path.stat().st_mtime_ns)
    rows = []
    body = tight(' '.join(doc.all_page_texts()))
    group_total = Decimal('0')
    checks = []
    for group in groups:
        resolved = _resolve_group(group, lookup, body)
        if not resolved:
            return None
        rows.extend(resolved)
        # The fieldbook can print the sum of rounded per-species subtotals.
        measured = sum(Decimal(str(r['vol'])) for r in resolved)
        per_ha = measured * 10000 / Decimal(str(plot_m2))
        subtotal = per_ha.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        group_total += subtotal
        stems = sum(r['count'] for r in resolved) * 10000 / plot_m2
        checks.append((f'{stems:g}', f'{subtotal:.2f}'))
    # The permission can quote a merchantable volume after applying 조재율.
    # Check the measured stand and approved harvest against separate totals.
    approval = tight(' '.join(t for t in doc.all_page_texts() if '신고수리증' in tight(t)))
    ha = re.search(r'(\d+\.\d+)ha', approval)
    qty = re.search(r'(\d+\.\d+)(?:㎥|m[³3』,])[(（]?(\d[\d,]*)본', approval)
    if not ha or not qty:
        # Separate permit PDF: accept only groups whose own per-ha subtotals
        # corroborate both measured counts and rounded volume.
        for scan in pages:
            totals = [line['text'].split() for line in scan['lines'] if '합계' in tight(line['text'])]
            if len(totals) == len(checks) and all(n in t and v in t for (n, v), t in zip(checks, totals)):
                ledger.note(f'{i+1}쪽 단재적표 역산 결과 {len(rows)}행을 수종별 ha당 본수·재적 소계로 검산했습니다.', '검산')
                return put_comp(doc, ledger, key, rows, f'{i+1}쪽 재적조서 · 수종별 소계',
                                ledger.get('fellingAreaHa'), plot_m2)
        return None
    area = float(ha[1])
    scale = area * 10000 / plot_m2
    count, vol = int(qty[2].replace(',', '')), float(qty[1])
    if abs(sum(r['count'] for r in rows) * scale - count) > 0.5:
        return None
    stand_per_ha = sum(r['vol'] for r in rows) * 10000 / plot_m2
    if abs(stand_per_ha * area - vol) > 0.005001:
        surveys = [l['text'] for j in range(len(doc.pages)) if j != i
                   for scan in ocr_pages(doc, j) for l in scan['lines']]
        per_ha_count = sum(r['count'] for r in rows) * 10000 / plot_m2
        matched = next((value for value in (stand_per_ha, group_total)
                        if any(f'{value:.2f}' in s and ('ha' in s or f'{per_ha_count:g}' in s) for s in surveys)), None)
        if matched is None:
            return None
        if not any(f'{vol:.2f}' in s and str(count) in s for s in surveys):
            return None
        ledger.note(f'입목재적은 원행 합산 {stand_per_ha:.2f}㎥/ha, 수종별 소계 반올림 후 합산 {group_total:.2f}㎥/ha, '
                    f'조사서 {matched:.2f}㎥/ha입니다. 수리증의 벌채 재적은 {vol:.2f}㎥입니다.', '검산')
    ledger.note(f'{doc.name} {i+1}쪽 재적조서의 {len(rows)}행을 {path.name} 수종별 단재적표와 대조해 '
                '누락된 수고와 수종을 역산하고 수리증 총본수·재적과 검산했습니다.', '검산')
    return put_comp(doc, ledger, key, rows, f'{i+1}쪽 재적조서 · 단재적표 대조', area, plot_m2,
                    volume=vol, fellCount=count)


def permit_layout(doc, ledger, permit_pages, departments):
    """Collect distinct OCR observations once per physical page, disregarding DPI duplicates."""
    official, footer = {}, {}
    recipients = defaultdict(set)
    candidates = defaultdict(set)
    for i, text in enumerate(doc.all_page_texts()):
        compact = tight(text)
        if i not in permit_pages and not re.search(r'시행|관리카드|수신|귀하', compact):
            continue
        for page in ocr_pages(doc, i):
            for line in page['lines']:
                words = [r[4] for r in line['runs']]
                txt = tight(line['text'])
                if i in permit_pages and line['mid'] < page['height'] * .45:
                    person = holder_text(line['text'])
                    if not person and '생년월일' in txt and len(words) >= 3:
                        if re.fullmatch(r'[가-힣]{2}', words[0]) and re.fullmatch(r'[가-힣]{3}', words[1]) and '생년월일' in words[2]:
                            person = words[1]
                    if person:
                        candidates[i].add(person)
                m = re.fullmatch(r'수신([가-힣]{3})(?:귀하)?', txt)
                if m and m[1] not in ('수신자', '자참조', '자별도'):
                    recipients[m[1]].add(i)
                m = re.search(r'(?:^|[, ]+)([가-힣]{3})\s+귀하\s*[(（]', line['text'])
                if m:
                    recipients[m[1]].add(i)
                for run in words:
                    match = re.fullmatch(r'([가-힣]+과)[-_](\d{3,6})', run)
                    if not match or match[1] not in departments:
                        continue
                    no = f'{match[1]}-{match[2]}'
                    if '시행' in txt:
                        official[no] = i
                    if '관리카드' in txt:
                        footer[no] = i

    for i, names in candidates.items():
        if len(names) != 1:
            continue
        name = next(iter(names))
        if name != ledger.get('holder'):
            ledger.put('holder', name, '수허가자 또는 매수자',
                       Source(doc.name, f'{i+1}쪽 신고인 성명(스캔)', sha256=doc.sha256))
    for name, positions in recipients.items():
        current = ledger.get('holder')
        if len(positions) < 2 or not current or len(current) != len(name):
            continue
        if sum(a != b for a, b in zip(current, name)) == 1:
            for i in sorted(positions):
                ledger.put('holder', name, '수허가자 또는 매수자',
                           Source(doc.name, f'{i+1}쪽 수신인', sha256=doc.sha256))

    if len(official) != 1:
        return
    no, i = next(iter(official.items()))
    before = ledger.get('permitNo')
    if not before or (before != no and no.endswith(before)):
        ledger.put('permitNo', no, '벌채 허가(신고)번호',
                   Source(doc.name, f'{i+1}쪽 시행란', sha256=doc.sha256),
                   override=bool(before), note=f'앞선 판독 {before} → 시행란 {no}' if before else '')
    for other, j in footer.items():
        if other != no:
            msg = f'{doc.name} {j+1}쪽 문서관리카드 {other}와 {i+1}쪽 시행란 {no}가 다릅니다. 접수 전 발급기관에 번호를 확인하세요.'
            ledger.note(msg, '충돌')
            ledger.fact('permitNo').need = msg
