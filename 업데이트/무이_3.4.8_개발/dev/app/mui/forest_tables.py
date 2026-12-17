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


def _design_cell(sheets, name, ref):
    return sheets.get(name, {}).get('cells', {}).get(ref, (None,))[0]


def thinning_site(sheets):
    """숲가꾸기 표준지 원장의 군·면·리·필지 번호를 조합한다."""
    def basic(ref):
        return tight(str(_design_cell(sheets, '기초', ref) or ''))

    if basic('A8') != '산림소재지' or basic('A12') != '소반면적':
        return ''
    district, village, lot = basic('D8'), basic('E8'), basic('B16')
    if not all((district, village, lot)):
        return ''
    lot = re.sub(r'(?:번지|임)$', '', lot)
    if not re.fullmatch(r'산?\d+(?:-\d+)?', lot):
        return ''
    location = re.search(r'([가-힣]+[시군])\s*([가-힣]+[읍면])', str(_design_cell(sheets, '기초', 'B8') or ''))
    if location and location[2].removesuffix('면').removesuffix('읍') == district.removesuffix('면').removesuffix('읍'):
        sigun, district = location.groups()
    else:
        sigun = basic('C8')
        if not sigun:
            return ''
        if not sigun.endswith(('군', '시')):
            sigun += basic('C7')
        if not district.endswith(('면', '읍')):
            district += basic('D7')
    if not village.endswith(('리', '동')):
        village += basic('E7')
    return f'{sigun} {district} {village} {lot}'


def _other_group(sheets):
    """‘기타수종2’를 집계결과의 수종 구성비로 검증할 수 있을 때만 분류한다."""
    def summary(ref):
        return _design_cell(sheets, '집계결과', ref)
    if summary('A26') != '침엽수' or summary('A27') != '활엽수':
        return None
    known = [0, 0]
    other = 0
    for line in range(28, 34):
        for k, v in (('C','D'), ('I','L'), ('S','T')):
            ratio = summary(v + str(line))
            if not isinstance(ratio, (float,int)) or ratio <= 0:
                continue
            name = tight(str(summary(k + str(line)) or ''))
            if name == '기타수종2':
                other = ratio
            else:
                sp = species.canonical(name)[0]
                if not sp:
                    return None
                known[int(species.conifer(sp))] += ratio
    if other <= 0:
        return None
    con, broad = summary('B26'), summary('B27')
    if not all(isinstance(n, (int,float)) for n in (con,broad)) or abs(con+broad-100) > 0.1:
        return None
    if abs(con-known[1]) < 0.011 and abs(broad-known[0]-other) < 0.011 and other > 0.02:
        return '기타활엽수'
    if abs(broad-known[0]) < 0.011 and abs(con-known[1]-other) < 0.011 and other > 0.02:
        return '기타침엽수'
    return None


def _volume_matches(rows, area, plot, stand):
    """원표의 G열(ha당)과 I열(소반 전체)을 각각 소수 둘째 자리까지 검산한다."""
    def rounded(value):
        return value.quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)
    volumes = []
    for row in rows:
        per_ha = rounded(Decimal(str(row['unitVol'])) * row['count'] / Decimal(str(plot)))
        volumes.append(rounded(per_ha * Decimal(str(area))))
    return abs(float(sum(volumes))-stand) < 0.00001


def thinning_case(doc, ledger):
    """재적 원표는 조사서의 전체 임분, 제거량 표는 실제 벌채예정 수량에 쓴다."""
    sheets = doc.sheets
    def get(sheet, ref):
        return _design_cell(sheets, sheet, ref)
    def positive(value):
        return isinstance(value, (int,float)) and value > 0
    if (tight(str(get('재적','A1'))) != '재적조서' or tight(str(get('제거량','A1'))) != '제거량산출서'
            or tight(str(get('재적','C5'))) != '본수'
            or tight(str(get('재적','E5'))) not in ('단재적(㎥)', '단재적(㎥/본)', '단재적(m³)', '단재적(m3)')):
        return None
    raw_label = '-'.join(tight(str(get('재적', k) or '')) for k in ('B3','B4'))
    if not re.fullmatch(r'\d+-\d+-\d+(?:-\d+)?', raw_label):
        return None
    label = raw_label.rsplit('-',1)[0] if raw_label.count('-') == 3 and raw_label.endswith('-0') else raw_label
    area, plot = get('재적','H3'), get('재적','H4')
    if not positive(area) or not positive(plot) or plot > area:
        return None
    if any(get('재적', ref) != get('제거량', ref) for ref in ('B3','B4','H3','H4')):
        ledger.note(f'{doc.name} 재적·제거량 시트의 소반 또는 면적이 다릅니다.', '충돌')
        return None
    totals = {}
    for sheet in ('재적','제거량'):
        total = next((i for i in range(7, 3001) if tight(str(get(sheet,'A'+str(i)) or '')) == '합계'), None)
        if not total:
            return None
        totals[sheet] = total
    rows = []
    name = ''
    for i in range(7, totals['재적']):
        raw, dbh, count, height, unit = (get('재적', col + str(i)) for col in 'ABCDE')
        if raw:
            name = tight(str(raw))
        if not positive(count) or not positive(dbh):
            continue
        if not name or not positive(height) or not positive(unit) or count != int(count):
            return None
        if name == '기타수종2':
            known = _other_group(sheets)
            if known:
                name = known
                ledger.note(f'{doc.name} 집계결과!B26:B27 및 C28:T33의 침·활엽수 구성비와 수종별 합계로 기타수종2를 {known}로 분류했습니다.', '수종')
        rows.append(dict(speciesRaw=name, dbh=dbh, height=height, count=int(count),
                         unitVol=unit, vol=unit*count, src=f'[재적] A{i}:E{i}'))
    n, cut = totals['재적'], totals['제거량']
    samples = sum(r['count'] for r in rows)
    if not samples or samples != get('재적', f'C{n}'):
        ledger.note(f'{doc.name} 재적표의 측정행 합계와 전체 본수가 다릅니다.', '충돌')
        return None
    count = get('제거량',f'H{cut}')
    volume = get('제거량',f'I{cut}')
    stand = get('재적',f'I{n}')
    estimate = round(samples*area/plot, 6)
    if not all(positive(v) for v in (count,volume,stand)) or count > estimate or volume > stand:
        return None
    summary = '집계결과'
    info = {}
    location = f'재적 A7:I{n} · 제거량 H{cut}:I{cut}'
    if get(summary,'A17') == area and get(summary,'B20') == count and get(summary,'U17') == stand:
        for key, refs in (('age','DFH'), ('dbh','IKM'), ('height','NPR')):
            avg, lo, hi = (get(summary, col+'17') for col in refs)
            if all(positive(v) for v in (avg,lo,hi)) and lo <= avg <= hi:
                info[key] = f'{avg:g}/{lo:g}~{hi:g}'
            else:
                info[key] = avg
        cut_volume = get(summary,'C20')
        if positive(cut_volume) and cut_volume <= stand and tight(str(get(summary,'B18'))) == '총제거량':
            location += ' · 집계결과 B20:C20'
            if abs(cut_volume-volume) > 0.005:
                ledger.note(f'{doc.name} 제거량!I{cut} 줄기 재적 {volume:.2f}㎥와 집계결과!C20 총제거량 {cut_volume:.2f}㎥. '
                            '벌채 예정 수량에는 집계결과의 총제거량을 적용했습니다.', '확인')
            volume = round(cut_volume, 2)
    ledger.note(f'{doc.name} 재적표 {samples}본 × {area:g}ha ÷ {plot:g}ha = {estimate:g}본. '
                f'제거 {count:g}본, 잔존 추계 {estimate-count:g}본.', '검산')
    return put_comp(doc, ledger, label, rows, location, area=area, plot=round(plot*10000,6),
                    thin=True, standHa=area, standCount=estimate, standVolume=stand,
                    fellCount=count, volume=volume, remainCount=estimate-count,
                    remainVolume=round(stand-volume,4), purpose='숲가꾸기',
                    workType='솎아베기', fellKind='솎아베기', surveySheet=summary,
                    volumeSheet='재적', fromRemoval=True,
                    volumeByRow=_volume_matches(rows, area, plot, stand), **info)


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


def quantity_grid(grid, sheet, key, ledger, doc):
    """수종이 행별로 명시된 수량표. 재적 단위표와 표준지 재적조서는 제외한다."""
    import math

    def value(v):
        try:
            x = float(str(v).replace(',', '').strip())
            return x if math.isfinite(x) else None
        except (ValueError, TypeError):
            return None

    by_row = defaultdict(dict)
    for (r, c), item in grid.items():
        by_row[r][c] = item
    labels = {'sp': r'^수종(?:명)?$', 'd': r'^(흉고|경급|직경)', 'h': r'^수고', 'n': r'^본수',
              'unit': r'^(?:단재적|수간재적|단목재적)'}
    header = None
    for r in sorted(by_row):
        fields = {}
        for c, item in sorted(by_row[r].items()):
            if not isinstance(item, str):
                continue
            for ident, pattern in labels.items():
                if re.match(pattern, tight(item)):
                    fields.setdefault(ident, c)
        if {'sp', 'd', 'h', 'n'} <= fields.keys():
            header = r
            break
    if header is None:
        return None
    official = (fields['d'],fields['n']) in ((6,8), (7,9)) and header == 2
    if official and 'unit' not in fields and '재적' in str(by_row[header].get(fields['n']+1, '')):
        fields['unit'] = fields['n'] + 1
    records, missing, total = [], [], None
    for r in sorted(row for row in by_row if row > header):
        row = by_row[r]
        sp = tight(str(row.get(fields['sp']) or ''))
        if sp in ('계', '합계', '총계', '전체면적', '구분'):
            if sp in ('계','합계','총계'):
                total = value(row.get(fields['n']))
            break
        d, h, n = (value(row.get(fields[k])) for k in ('d','h','n'))
        if not any((d, h, n)):
            continue
        if (not sp or sp.startswith('#') or not d or not h or not n or
                not (0 < d <= 200 and 0 < h <= 80 and n > 0 and n.is_integer())):
            missing.append(r)
            continue
        u = value(row.get(fields.get('unit')))
        records.append(dict(speciesRaw=sp, dbh=d, height=h, count=int(n), unitVol=u if u and u > 0 else None,
                            vol=None, src=f'{doc.name} [{sheet}] {r}행'))
    if missing or (total is not None and total != sum(rec['count'] for rec in records)):
        why = f'수종·경급·수고·본수 확인 {missing[:5]}행' if missing else '본수 합계 불일치'
        ledger.note(f'{doc.name} [{sheet}] {why}. 일부 행만 합산하지 않았습니다.', '검산')
        return None
    if not records:
        return None
    area = plot = None
    if official:
        for (r,c), text in grid.items():
            if isinstance(text, str):
                if tight(text).rstrip('：:') == '전체면적':
                    area = value(grid.get((r,7)))
                if tight(text).rstrip('：:') == '표준지면적':
                    plot = value(grid.get((r,7)))
    return put_comp(doc, ledger, key, records, f'[{sheet}] {header}행 수량표', area=area, plot=plot)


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
    checks = []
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
        checks.append((int(n), per_ha))
        current.append(dict(dbh=dbh, height=h, count=int(n), unitVol=unit,
                            vol=round(n * unit, 6), src=f'{i+1}쪽 경급 {dbh:g}'))
    if current or not records:
        return None
    # ha당 본수는 원표에서 정수로 반올림된 경우가 있다. 한 행의 비율을 다른 행에 임의 적용하지 않는다.
    area = ledger.get('fellingAreaHa')
    entered = ledger.get('plotAreaM2')
    valid = lambda a: all(abs(n*10000/a-ha) < 1e-6 or
                          (ha.is_integer() and int(n*10000/a+.5) == ha) for n,ha in checks)
    estimated = False
    if entered and valid(entered):
        plot = entered
    elif len(plots) == 1:
        plot = next(iter(plots))
    else:
        # 동일 면적이 서로 다른 표본본수의 직접 비율에서 재현되고 모든 행의 환산이 맞아야 한다.
        choices = [p for p in plots if valid(p) and len({n for n,ha in checks if abs(n*10000/p-ha)<1e-6})>=2]
        if len(choices) != 1:
            ledger.note(f'{doc.name} {i+1}쪽 표준지면적을 단일 값으로 검증하지 못했습니다. 측정행은 보존합니다.', '확인')
            plot = None
        else:
            plot = choices[0]
            estimated = True
    if plot:
        detail = f'표준지 본수 ÷ ha당 본수 × 10,000 = {plot:,.4f}㎡ · {len(records)}행 전체 환산 대조'
        if estimated:
            detail += ' · ha당 본수 반올림 역산 추정, 실제 표준지 면적 확인 필요'
        ledger.note(f'{doc.name} {i+1}쪽 {detail}', '산식')
        if estimated:
            item = ledger.put('plotAreaM2',plot,'표준지면적(㎡)',Source(doc.name, f'{i+1}쪽 표준지 입목본수', sha256=doc.sha256),
                              status='계산',note=detail)
            item.need='ha당 본수를 정수로 반올림한 표입니다. 역산한 표준지면적과 원본 조사면적을 대조하세요.'
    return put_comp(doc, ledger, label, records, f'{i+1}쪽 표준지 입목본수', area, plot,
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
    from .templates333 import collect_template
    path = collect_template()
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
        if '산림사업관리업무대행' in compact and '계약' in compact and not re.search(r'벌채허가증|신고수리증', compact):
            continue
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


def _plot_scan(scan, page, label_for, plan_rows, height_index):
    """표준지 재적조서에서 임소반, 면적, 표본 측정행과 소계가 모두 맞는 표만 읽는다."""
    lines = scan['lines']
    header = next((line for line in lines if '단재적' in tight(line['text']) and '본수' in tight(line['text'])), None)
    if not header:
        return
    title = ' '.join(tight(line['text']) for line in lines if line['mid'] < header['mid'])
    key = label_for(title)
    plot = re.search(r'표준지면적[:：](0\.\d+)ha', title)
    match = re.search(r'종[:：]([가-힣]{2,12}?)(?:성명|\s|$)', title)
    if not (key and plot and match) or key not in plan_rows or len(plan_rows[key]) != 1:
        return
    area, volume = next(iter(plan_rows[key]))
    plot_m2 = round(float(plot[1]) * 10000, 4)
    if area <= 0 or volume <= 0 or plot_m2 <= 0:
        return
    species_name = match[1]
    columns = [next((x for x, _, _, _, name in header['runs'] if tag in name or (tag == '수고' and name == '수')), None)
               for tag in ('수고','본수','단재적','ha당','총재적')]
    if None in columns:
        return
    height_x, count_x, unit_x, ha_x, total_x = columns
    gap = count_x - height_x
    if not (gap > 0 and count_x < unit_x < ha_x < total_x):
        return
    rows = []
    totals = set()
    per_ha = set()
    total_volume = set()
    for line in lines:
        if line['mid'] <= header['mid']:
            continue
        cells = [''] * 7
        limits = [height_x - gap * 0.25, count_x - gap * 0.25, unit_x - gap * 0.25,
                  (unit_x + ha_x) / 2, ha_x - gap * 0.25, total_x - gap * 0.25]
        for x, _, _, _, text in line['runs']:
            cells[sum(x >= cut for cut in limits)] += tight(text)
        dbh, height, count, unit, measured, hectare, total = cells
        for target, value in [(per_ha, hectare), (total_volume, total)]:
            if re.fullmatch(r'\d+\.\d+', value):
                target.add(float(value))
        if '합계' in tight(line['text']) and count.isdigit() and re.fullmatch(r'\d+\.\d+', measured):
            totals.add((int(count), float(measured)))
            continue
        if not (dbh.isdigit() and count.isdigit()):
            continue
        unit = re.sub(r'^이(?=\d{4}$)', '0.', unit)
        if not re.fullmatch(r'\d+\.\d+', unit) or not re.fullmatch(r'\d+\.\d+', measured):
            continue
        if abs(float(unit) * int(count) - float(measured)) > 0.00005:
            return
        identity = (species_name, int(dbh), float(unit))
        if height.isdigit():
            height_index[identity].add(int(height))
        if int(count):
            rows.append(dict(speciesRaw=species_name, dbh=int(dbh), height=int(height) if height.isdigit() else None,
                             count=int(count), unitVol=float(unit), vol=float(measured), src=f'{page}쪽 경급 {dbh}'))
    observed = round(sum(row['vol'] for row in rows), 4)
    if not rows or totals != {(sum(row['count'] for row in rows), observed)}:
        return
    if total_volume != {volume} or len(per_ha) != 1:
        return
    if abs(observed * 10000 / plot_m2 * area - volume) > 0.011:
        return
    return dict(label=key, rows=rows, areaHa=area, plotM2=plot_m2, volume=volume, page=page)


def _paired_ones(image, y, center=207):
    """평균수고의 '11'을 표 선으로 보고 누락하는 경우 두 숫자의 세로획·윗획을 확인한다."""
    scale = image.width / 595
    cell = image.crop(tuple(round(x * scale) for x in (center-14, y-7, center+14, y+7)))
    bw = cell.point(lambda v: 255 if v < 128 else 0)
    spans = []
    for x, present in enumerate(bw.getprojection()[0]):
        if not present:
            continue
        if not spans or x > spans[-1][1]+1:
            spans.append([x,x])
        else:
            spans[-1][1] = x
    spans = [(a,b) for a,b in spans if b > a]
    if len(spans) != 2 or not 5.5 <= (spans[1][0]-spans[0][0])/scale <= 7.5:
        return False
    for a,b in spans:
        one = bw.crop((a,0,b+1,bw.height))
        one = one.crop(one.getbbox())
        if not (1.5 <= one.width/scale <= 3.2 and 6.5 <= one.height/scale <= 8.6):
            return False
        # 1의 왼쪽 짧은 획은 위쪽에만 있고, 오른쪽 세로획은 아래까지 이어진다.
        base = one.crop((0, one.height//2, one.width, one.height))
        if (base.getbbox()[0] < one.width*.4 or not all(base.getprojection()[1])
                or not one.crop((0, 0, one.width//2, one.height//2)).getbbox()):
            return False
    return True


def _inventory_header(doc, i):
    """야장과 바로 뒤 재적조서의 소반·면적이 같은 경우에만 연결한다."""
    if not i:
        return
    prev = next(ocr_pages(doc, i-1), None)
    scan = next(ocr_pages(doc, i), None)
    if not scan or not prev:
        return
    survey = tight(' '.join(row['text'] for row in prev['lines']))
    if '산림조사야장' not in survey or '모두베기' not in survey:
        return
    match = re.search(r'임[반만]/소반[,：:]?(\d+-\d+)', survey)
    area = re.search(r'면적(\d+\.\d+)재적(\d+\.\d+)', survey)
    if not match or not area:
        return
    head = tight(' '.join(row['text'] for row in scan['lines'] if row['mid'] < 280))
    sub = re.search(r'(\d+)임[반만](\d+)소[반빈]',head)
    plot = re.search(r'표준지면적[:：]?(\d+\.\d+)ha',head)
    whole = re.search(r'표준지개수.{0,18}?(\d+\.\d+)ha',head)
    if (not (sub and plot and whole) or '-'.join(sub.groups()) != match[1]
            or not 0 < float(plot[1]) <= float(whole[1]) or float(whole[1]) != float(area[1])):
        return
    # 이 형식의 고정 열 위치와 다른 표에는 아래 판독기를 적용하지 않는다.
    header = next((r for r in scan['lines'] if '직경급' in tight(r['text']) and '평균수고' in tight(r['text'])), None)
    if not header or not all(any(abs(x-origin) <= 8 for x,*_ in header['runs'])
                             for origin in (102,164,242,283,353,415,500)):
        return
    return match[1], float(area[1]), float(area[2]), round(float(plot[1])*10000,4), header['mid']


def _inventory_rows(doc, i, meta):
    """분할된 8열 재적조서의 각 수종 소계와 전체 본수·재적·ha당 재적을 검산한다."""
    label, area, volume, plot, start = meta
    records, group, current = [], [], None
    missed = 0
    for k in range(i, min(i+4, len(doc.pages))):
        scans = list(ocr_pages(doc, k))
        if not scans:
            return
        image = None
        try:
            for line in scans[0]['lines']:
                mid = line['mid']
                if k == i and mid <= start + 8:
                    continue
                same = [line] + [l for scan in scans[1:] for l in scan['lines'] if abs(l['mid']-mid)<3]
                def column(a, b):
                    return [''.join(tight(t) for x,_,_,_,t in l['runs'] if a <= x < b) for l in same]
                def integer(a,b):
                    values = {int(t) for t in column(a,b) if re.fullmatch(r'\d{1,5}', t)}
                    return next(iter(values)) if len(values) == 1 else None
                def fixed(a,b):
                    # OCR 가운데점 누락 시 4자리 소수 열을 정수 1/10000 단위로 읽어 곱과 합계를 검산한다.
                    vals = {int(t.replace('.','')) for t in column(a,b) if re.fullmatch(r'\d{1,5}\.?\d{4}',t)}
                    return next(iter(vals)) if len(vals) == 1 else None
                measured = fixed(339,410)
                if not measured:
                    continue
                unit = fixed(280,339)
                n = integer(225,280)
                if not unit:
                    if group:
                        if ((n is not None and n != sum(r['count'] for r in group))
                                or measured != sum(round(r['vol']*10000) for r in group)):
                            return
                        records.extend(group)
                        group, current = [], None
                        continue
                    # 두 번째 합계가 수종별 소계를 합친 총계여야 한다.
                    if not records or n != sum(r['count'] for r in records):
                        return
                    if sum(round(r['vol']*10000) for r in records) != measured:
                        return
                    per_ha, expanded = fixed(410,488), fixed(488,565)
                    if (not per_ha or not expanded or abs(measured*10000/plot - per_ha) > .51
                            or abs(measured*10000/plot*area - expanded) > 1.001
                            or abs(expanded/10000 - volume) > .0101):
                        return
                    return records, k, missed
                if not n or n*unit != measured:
                    return
                if not group:
                    names = {t for t in column(30,96) if len(t) >= 2 and species.canonical(t)[0]}
                    if len(names) != 1:
                        return
                    current = next(iter(names))
                dbh, height = integer(97,157), integer(162,225)
                if not height and not any(column(162,225)):
                    if image is None:
                        image = readers.render_page(doc.path,k,220).convert('L')
                    if _paired_ones(image, mid):
                        height = 11
                        missed += 1
                if not (dbh and height and dbh <= 200 and height <= 80):
                    return
                group.append(dict(speciesRaw=current, dbh=dbh, height=height, count=n,
                                  unitVol=unit/10000, vol=measured/10000, src=f'{k+1}쪽 {current} 경급 {dbh}'))
        finally:
            if image is not None:
                image.close()


def _inventory_scans(doc, ledger):
    """원표가 여러 쪽에 걸친 경우만 보완 판독한다. 하나라도 검산에 실패하면 일부만 합산하지 않는다."""
    if not getattr(doc, 'ocr_layout', None):
        return []
    candidates = [i for i in range(1,len(doc.pages)) if '재적조서' in tight(doc.page_text(i))
                  and '산림조사야장' in tight(doc.page_text(i-1))]
    if not candidates:
        return []
    entries = [(i, _inventory_header(doc, i)) for i in candidates]
    if not all(meta for _, meta in entries):
        return []
    # 한글 OCR이 일부 얇은 획을 빠뜨리는 경우 같은 표의 다른 해상도 결과만 교차 사용한다.
    for dpi in (180,300):
        indices = [i for i,_ in entries if str(dpi) not in doc.ocr_layout.get(str(i),{})]
        for j in range(0,len(indices),4):
            batch = indices[j:j+4]
            images = [readers.render_page(doc.path,i,dpi) for i in batch]
            try:
                for i, scan in zip(batch,readers.read_layout(images)):
                    if scan.get('words'):
                        doc.ocr_layout.setdefault(str(i),{})[str(dpi)] = scan
            finally:
                for im in images:
                    im.close()
    got = []
    for i, meta in entries:
        result = _inventory_rows(doc, i, meta)
        if not result:
            ledger.note(f'{doc.name} {i+1}쪽부터 이어지는 재적조서의 수종·본수·재적을 검산하지 못했습니다.', '확인')
            return []
        got.append((i, meta, result))
    out = []
    for i, (label,area,vol,plot,_), (records,last,missed) in got:
        loc = f'{i}쪽 산림조사야장과 {i+1}~{last+1}쪽 재적조서'
        if missed:
            ledger.note(f'{loc}에서 누락된 수고 11m {missed}행은 숫자 두 개의 원본 획으로 확인했습니다.', '판독')
        ledger.note(f'{loc} 소반 {label}의 수종별 소계, 표본 본수·재적, ha당 재적과 벌채면적을 대조했습니다.', '검산')
        out.append(put_comp(doc, ledger, label, records, loc, area=area, plot=plot,
                            volume=vol, standVolume=vol, workType='모두베기', fellKind='모두베기'))
    return out


def management_plots(doc, ledger, label_for):
    """스캔된 경영계획서의 주벌계획과 별첨 재적조서를 같은 임소반끼리 묶는다."""
    plans = defaultdict(set)
    scans = {}
    for i in range(len(doc.pages)):
        for scan in ocr_pages(doc, i):
            if '표준지재적조서' in tight(scan['text']):
                scans.setdefault(i + 1, scan)
            for line in scan['lines']:
                text = line['text']
                if '주벌' not in text:
                    continue
                m = re.search(r'(\d+-\d+)\s+(\d+-\d+)\s+20\d{2}\s+주벌[^\d]*(\d+\.\d+)\s+(\d+\.\d+)', text)
                if m:
                    plans[label_for(m[1] + '-' + m[2])].add((float(m[3]), float(m[4])))
    if not scans or not plans:
        return _inventory_scans(doc,ledger)
    heights = defaultdict(set)
    parts = [_plot_scan(scan, page, label_for, plans, heights) for page, scan in scans.items()]
    if not all(parts) or len(parts) != len(plans) or {p['label'] for p in parts} != set(plans):
        return []
    for block in parts:
        for row in block['rows']:
            if row['height'] is None:
                values = heights[row['speciesRaw'], row['dbh'], row['unitVol']]
                if len(values) != 1:
                    return []
                row['height'] = next(iter(values))
                ledger.note(f'{row["src"]} 수고 {row["height"]}m는 같은 계획서의 수종·경급·단재적 일치 행에서 보완했습니다.', '판독')
    return [put_comp(doc, ledger, p['label'], p['rows'], f"{p['page']}쪽 표준지재적조서 · 주벌계획 일치",
                     p['areaHa'], p['plotM2'], volume=p['volume'], standVolume=p['volume'], planMeasured=True)
            for p in parts]
