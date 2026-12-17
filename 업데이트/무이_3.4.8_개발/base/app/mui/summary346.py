"""같은 PDF의 표준지 입목본수와 벌채예정 수량조사서를 임소반으로 대조한다."""
from collections import Counter
from decimal import Decimal
import re

from .ledger import Source


def _tight(text):
    return re.sub(r'\s+', '', text)


def _summary(lines, label_for):
    """일반현황·모두베기 벌채예정량·계가 모두 일치해야 소반별 값을 반환한다."""
    sections = [i for i, line in enumerate(lines) if '벌채예정수량' in _tight(line)
                and '조사서' not in _tight(line)]
    if len(sections) != 1:
        return
    general, harvest = lines[:sections[0]], lines[sections[0] + 1:]
    area_count_volume = {}
    general_total = []
    for line in general:
        line = line.replace(',', '')
        m = re.search(r'(?<!\S)(\d+(?:\s*-\s*\d+){3})\s+(\d+\.\d+)\s+'
                      r'(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)\s+\d+\s+(\d+)\s+'
                      r'\d+(?:\.\d+)?\s+(\d+\.\d+)\s*$', line)
        if m:
            key = label_for(m[1])
            if not key or key in area_count_volume:
                return
            values = Decimal(m[2]), int(m[5]), Decimal(m[6])
            if min(values) <= 0:
                return
            area_count_volume[key] = (values, float(m[3]), float(m[4]))
        total = re.fullmatch(r'\s*계\s+(\d+\.\d+)\s+(\d+)\s+(\d+\.\d+)\s*', line)
        if total:
            general_total.append((Decimal(total[1]), int(total[2]), Decimal(total[3])))
    if len(area_count_volume) < 2:
        return
    expected = [record[0] for record in area_count_volume.values()]
    area, count, volume = (sum(col) for col in zip(*expected))
    if general_total != [(area, count, volume)]:
        return
    actual, totals = [], []
    for line in harvest:
        if re.search('솎아베기|골라베기|간벌|택벌|모수작업', _tight(line)):
            return
        m = re.fullmatch(r'\s*모두(?:베기)?\s+[가-힣,·\s]+\s+(\d+\.\d+)\s+(\d[\d,]*)\s+'
                         r'([\d,]+\.\d+)\s+(\d+\.\d+)\s+([\d,]+\.\d+)\s*', line)
        if m:
            a, n, v, ca, cv = (Decimal(x.replace(',', '')) for x in m.groups())
            if (a, v) != (ca, cv):
                return
            actual.append((a, int(n), v))
        elif _tight(line).startswith('모두'):
            return
        total = re.fullmatch(r'\s*계\s+(\d+\.\d+)\s+(\d+\.\d+)\s+(\d+\.\d+)\s+(\d+\.\d+)\s*',
                             line.replace(',', ''))
        if total:
            totals.append(tuple(Decimal(x) for x in total.groups()))
    if Counter(actual) == Counter(expected) and totals == [(area, volume, area, volume)]:
        return area_count_volume, (float(area), count, float(volume))


def _warn(doc, ledger, text):
    msg = f'{doc.name} {text}'
    ledger.note(msg, '충돌')
    errors = getattr(doc, 'collect_table_errors', [])
    if msg not in errors:
        doc.collect_table_errors = [*errors, msg]


def _check_totals(doc, tables, parts, parsed):
    if not parsed:
        return
    by_label, totals = parsed
    labels = [cp['label'] for cp in parts]
    if (len(set(labels)) != len(parts) or set(labels) != set(by_label)
            or Counter(k for _, k in tables) != Counter(labels)):
        return
    secondary = {}
    for p, label in tables:
        cp = next(row for row in parts if row['label'] == label)
        totals_found = [[Decimal(x) for x in re.findall(r'\d+(?:\.\d+)?', line['text'].replace(',', ''))]
                        for line in doc.pages[p - 1].get('lines', []) if _tight(line['text']).startswith('합계')]
        if not totals_found or len(totals_found[0]) < 6:
            return
        # 첫 합계의 열은 표준지별 측정본수, 표본 합계, ha당 본수·재적, 소반 본수·재적이다.
        row = totals_found[0]
        if (sum(row[:-5]) != row[-5] or cp['sampleCount'] != row[-5]
                or tuple(row[-2:]) != by_label[label][0][1:]):
            return
        # 같은 쪽 하단의 별도 수종별 구성표는 반올림 등으로 수량이 다를 수 있다.
        secondary[label] = [v[-2:] for v in totals_found[1:] if len(v) >= 2 and v[-2:] != row[-2:]]
    return secondary


def align_tree_counts(doc, ledger, detailed, label_for):
    """여러 원표에 같은 첫 줄의 수치나 전체 수치를 반복하지 않는다."""
    parts = [cp for cp in detailed if any(re.fullmatch(r'\d+쪽 표준지 입목본수', s)
                                         for s in cp.get('sheets', []))]
    if not parts:
        return detailed
    summaries, tables = [], []
    for page, data in enumerate(doc.pages, 1):
        lines = [v['text'] for v in data.get('lines', [])]
        head = _tight(' '.join(lines[:3]))
        if '벌채예정수량조사서' in head:
            summaries.append((page, lines))
        if '표준지입목본수' in head:
            tables.append((page, label_for(lines[0])))
    many = any(sum(_tight(line).startswith('모두') for line in lines) >= 2 for _, lines in summaries)
    if len(tables) < 2 and len(parts) < 2 and not many:
        return detailed
    parsed = _summary(summaries[0][1], label_for) if len(summaries) == 1 else None
    secondary = _check_totals(doc, tables, parts, parsed)
    # 한 장이 누락되거나 소반이 중복되면 전체를 추정하거나 쪽 순서로 배분하지 않는다.
    if secondary is None or len(parts) != len(detailed):
        _warn(doc, ledger, '표준지 입목본수의 소반과 조사서 일반현황·벌채량·계를 일대일로 대조하지 못했습니다. '
              '소반별 면적·본수·재적을 확인하세요.')
        for cp in parts:
            cp.update(areaHa=None, countEstimate=None, volume=None, fellCount=None)
        for key in ('fellingCount', 'fellingVolume', 'fellingAreaHa'):
            fact = ledger.facts.get(key)
            if fact and fact.sources and fact.sources[0].sha256 == doc.sha256 and '일반현황' in fact.sources[0].loc:
                ledger.conflict(key, '여러 소반 중 첫 행의 값을 합계로 사용하지 않았습니다.')
        return detailed

    summary_page = summaries[0][0]
    by_label, totals = parsed
    for cp in parts:
        key = cp['label']
        (area, count, volume), dbh, height = by_label[key]
        a, v = float(area), float(volume)
        plot = cp.get('plotM2')
        estimate = round(cp['sampleCount'] * a * 10000 / plot, 4) if plot else None
        cp.update(areaHa=a, standHa=a, fellCount=count, countEstimate=estimate, dbh=dbh, height=height,
                  volume=v, standVolume=v, workType='모두베기', fellKind='모두베기', planMeasured=True)
        number = next(p for p, label in tables if label == key)
        basis = f'{summary_page}쪽 일반현황·벌채예정수량 소반 {key} 및 {number}쪽 표준지 입목본수'
        source = Source(doc.name, basis, sha256=doc.sha256)
        ledger.put(f'comp.{key}', f'{a:g}ha · 측정 {len(cp["rows"])}행 · 표본 {cp["sampleCount"]:g}본',
                   f'소반 {key} 조사 내용', source, override=True)
        ledger.note(f'{doc.name} {basis} 대조 · 벌채 {count:,}본·{v:,.2f}㎥. '
                    '표본 측정행은 조사서의 전체 본수·재적과 구분했습니다.', '검산')
        for other_count, other_volume in secondary[key]:
            _warn(doc, ledger, f'{number}쪽 소반 {key} 하단 수종별 합계 {other_count}본·{other_volume}㎥가 '
                  f'입목본수 표 및 {summary_page}쪽 조사서 {count:,}본·{v:,.2f}㎥와 다릅니다. '
                  '입목본수 표와 조사서의 일치값을 적용했습니다. 제출 전 차이를 확인하세요.')
    for key, title, val in zip(('fellingAreaHa', 'fellingCount', 'fellingVolume'),
                               ('벌채면적(ha)', '벌채 본수', '벌채재적(㎥)'), totals):
        fact = ledger.facts.get(key)
        local = bool(fact and fact.sources and fact.sources[0].sha256 == doc.sha256
                     and '일반현황' in fact.sources[0].loc)
        ledger.put(key, val, title, Source(doc.name, f'{summary_page}쪽 일반현황 계 · 소반별 모두베기 대조',
                                           sha256=doc.sha256), override=local)
    return detailed

