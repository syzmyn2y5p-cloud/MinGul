"""수량산출 단목벌채 표의 분할 PDF를 본문 임소반·수종·구분으로 연결한다."""
from collections import defaultdict
from decimal import Decimal
import re

from . import species
from .ledger import Source


def parse(page, doc, i, label_for, ledger):
    lines = [item['text'] for item in page.get('lines', [])]
    if not lines:
        return None
    title = re.sub(r'\s+', '', lines[0]).replace('（','(').replace('）',')')
    m = re.fullmatch(r'(\d+-\d+-\d+(?:-\d+)?)수량산출-단목벌채-\(?([가-힣]+)\)?(\(위험목\))?(\((?:변경|당초)\))?', title)
    if not m or '경급수고본수수간재적총재적' not in re.sub(r'\s+', '', ''.join(lines)):
        return None
    label, sp, kind, rev = m.groups()
    label = label_for(label)
    if not label or not species.canonical(sp)[0]:
        return None
    rows = []
    row_totals = Decimal(0)
    total = None
    error = ''
    for line in lines[1:]:
        compact = line.replace(',', '').strip()
        mt = re.match(r'^합\s*계\s*(\d+)\s*본\s*(\d+(?:\.\d+)?)\b', compact)
        if mt:
            total = (int(mt[1]), Decimal(mt[2]))
            break
        match = re.match(r'^(\d+)\s+(\d+(?:\.\d+)?)\s+(\d+)\s+(\d+\.\d+)\s+(\d+\.\d+)\b', compact)
        if not match:
            continue
        dbh, height, count = int(match[1]), float(match[2]), int(match[3])
        unit, volume = Decimal(match[4]), Decimal(match[5])
        # 단재적이 표시 자릿수로 반올림되어도 본수 곱이 가능한 구간 안에 있어야 한다.
        tol = (Decimal(1).scaleb(unit.as_tuple().exponent) * count +
               Decimal(1).scaleb(volume.as_tuple().exponent)) / 2
        if not (0 < dbh <= 200 and 0 < height <= 80 and count > 0 and unit > 0
                and abs(unit * count - volume) <= tol):
            error = f'경급 {dbh}의 단재적·본수·재적 확인 필요'
        row_totals += volume
        rows.append(dict(speciesRaw=sp, dbh=dbh, height=height, count=count, unitVol=float(unit),
                         vol=float(volume), src=f'{doc.name} {i+1}쪽 {sp}{kind or ""} 경급 {dbh}'))
    if not rows or not total or sum(x['count'] for x in rows) != total[0]:
        error = '본수 합계 불일치 또는 합계 누락'
    elif abs(row_totals-total[1]) > Decimal('.005') + Decimal('.00005') * len(rows):
        error = '총재적과 측정행 합계 불일치'
    if error:
        ledger.note(f'{doc.name} {i+1}쪽 {error}.', '검산')
    return dict(label=label, rows=rows, species=[], sheets=[f'{doc.name} {i+1}쪽'],
                areaHa=None, plotM2=None, sampleCount=sum(r['count'] for r in rows),
                countEstimate=None, volume=float(total[1]) if total else None, workType=None, purpose=None,
                fellKind=None, part=(sp, kind, rev), partError=error,
                partSource=Source(doc.name, f'{i+1}쪽 {title}', sha256=doc.sha256))


def merge_quantity_parts(comps, ledger, blocking):
    """소반이 같은 분할 원표만 결합하고, 중복·서로 다른 변경본은 합산하지 않는다."""
    parts = defaultdict(dict)
    output = []
    for cp in comps:
        if not cp.get('part'):
            output.append(cp)
            continue
        by_key = parts[cp['label']]
        sp, kind, rev = cp['part']
        key = (sp, kind)
        previous = by_key.get(key)
        if cp.get('partError'):
            blocking.append(f'{cp["sheets"][0]} {cp["partError"]}')
            continue
        if previous:
            signature = lambda part: sorted((r['dbh'],r['height'],r['count'],r['unitVol'],r['vol']) for r in part['rows'])
            if signature(previous) != signature(cp) or previous['volume'] != cp['volume'] or previous['part'] != cp['part']:
                message = f'소반 {cp["label"]} {sp}{kind or ""}의 다른 단목벌채 수량산출표가 있어 한 건만 선택해야 합니다.'
                ledger.note(message, '충돌')
                blocking.append(message)
            else:
                ledger.note(f'{cp["sheets"][0]} 중복 단목벌채 표는 한 번만 집계했습니다.', '검산')
            continue
        by_key[key] = cp
    for label, bundle in parts.items():
        if not bundle:
            continue
        if len({p['part'][2] for p in bundle.values()}) != 1:
            message = f'소반 {label}에 당초·변경 구분이 다른 수량산출표가 있습니다.'
            ledger.note(message, '충돌')
            blocking.append(message)
            continue
        records = [r for p in bundle.values() for r in p['rows']]
        count = sum(r['count'] for r in records)
        volume = sum(Decimal(str(p['volume'])) for p in bundle.values())
        # 단목벌채는 전수 자료. 표준지 확대나 면적 역산을 하지 않는다.
        cp = dict(label=label, rows=records, sheets=[s for p in bundle.values() for s in p['sheets']],
                  areaHa=None, plotM2=None, sampleCount=count, countEstimate=count, fellCount=count,
                  species=[], volume=float(volume), workType=None, purpose=None, fellKind=None, fullCount=True)
        for p in bundle.values():
            ledger.put(f'comp.{label}', f'단목벌채 {len(records)}행 · {count:,}본 · 총재적 {volume:,.2f}㎥',
                       f'소반 {label} 조사 내용', p['partSource'])
        output.append(cp)
    return output
