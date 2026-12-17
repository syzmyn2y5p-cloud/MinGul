"""4.0.25: 소나무재선충병 방제사업 설계서(엑셀)의 ‘재적수량조서-훈증·그물망·파쇄·위험목·모두베기’ 시트를 측정행으로 읽는다.

양식(예: 순창군 2026년 하반기 방제사업 기초자료)
  A1  ‘1-0-3 재적수량조서-파쇄 (변경)’
  3~4행 머리: 수종 | 경급(㎝) | 전체제거 본수 | 수고(m) | 수간재적(㎥) | 총재적 …
  5행부터: A열 수종(첫 줄에만), B 경급, C 본수, D 수고, E 단재적, F 총재적 / ‘소계’ 줄에서 끝
‘설계서’ 시트의 작업수량(본)·면적(ha) 줄은 ‘당초 → 변경’ 순서로 적혀 있어 오른쪽 값을 쓴다.

수집 대상: 파쇄·위험목·모두베기(산물을 실어 내는 처리). 훈증·그물망은 현장에 두고 처리하므로
측정행에 넣지 않고 본수·재적만 메모로 남긴다. 피해목 전수조사 자료라 표준지 확대를 하지 않는다.
"""
import re

from . import species
from .ledger import Source

TITLE = re.compile(r'^\s*(\d+-\d+-\d+)\s*재적수량\s*조서\s*-\s*([가-힣]+)\s*(\((?:변경|당초)\))?')
TAKE = ('파쇄', '위험목', '모두베기')
LEAVE = ('훈증', '그물망')


def _grid(sheet):
    g = {}
    for ref, (v, _f) in sheet['cells'].items():
        if v is None or (isinstance(v, str) and not v.strip()):
            continue
        m = re.match(r'([A-Z]+)(\d+)$', ref)
        if not m:
            continue
        col = 0
        for ch in m.group(1):
            col = col * 26 + ord(ch) - 64
        g[(int(m.group(2)), col)] = v
    return g


def _num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(',', '').strip())
    except (TypeError, ValueError):
        return None


def _table(g, sname):
    """한 시트의 측정행과 소계를 읽는다. 돌려주는 값: (rows, 소계 본수, 소계 총재적, 오류)."""
    rows, sp, sub_n, sub_v = [], None, None, None
    last = max((r for r, _ in g), default=0)
    for r in range(5, last + 1):
        a, b = g.get((r, 1)), g.get((r, 2))
        if isinstance(b, str) and re.sub(r'\s+', '', b) in ('소계', '합계', '계'):
            sub_n, sub_v = _num(g.get((r, 3))), _num(g.get((r, 6)))
            break
        if isinstance(a, str) and species.canonical(a.strip())[0]:
            sp = a.strip()
        dbh, n, h, unit, vol = (_num(g.get((r, c))) for c in (2, 3, 4, 5, 6))
        if dbh is None or not n:
            continue
        if not sp:
            return [], None, None, f'[{sname}] {r}행 수종 없음'
        if not (0 < dbh <= 200 and h and 0 < h <= 80 and n == int(n) and n > 0):
            return [], None, None, f'[{sname}] {r}행 경급·수고·본수 확인 필요'
        rows.append(dict(speciesRaw=sp, dbh=dbh, height=h, count=int(n), unitVol=unit, vol=vol,
                         src=f'[{sname}] B{r}:F{r}'))
    if sub_n is None:
        return rows, None, None, (f'[{sname}] 소계 줄을 찾지 못함' if rows else '')
    if sum(x['count'] for x in rows) != int(sub_n):
        return rows, sub_n, sub_v, f'[{sname}] 본수 합 {sum(x["count"] for x in rows)} ≠ 소계 {sub_n:g}'
    if sub_v is not None and abs(sum(x['vol'] or 0 for x in rows) - sub_v) > 0.01 + 0.001 * len(rows):
        return rows, sub_n, sub_v, f'[{sname}] 총재적 합 ≠ 소계 {sub_v:g}'
    return rows, sub_n, sub_v, ''


def _summary(doc):
    """‘설계서’ 시트: 작업수량(본)과 면적(ha). ‘당초 → 변경’이면 오른쪽(변경) 값."""
    sh = doc.sheets.get('설계서')
    if not sh:
        return None, None, ''
    g = _grid(sh)
    out = {}
    for (r, c), v in sorted(g.items()):
        if not isinstance(v, str):
            continue
        unit = re.sub(r'\s+', '', v)
        if unit not in ('ha', '본') or (unit == '본' and not any(
                isinstance(x, str) and '작업수량' in re.sub(r'\s+', '', x) for (rr, _), x in g.items() if rr == r)):
            continue
        nums = [(cc, _num(x)) for (rr, cc), x in g.items() if rr == r and cc < c and _num(x)]
        if nums:
            out.setdefault(unit, (max(nums)[1], f'설계서!{chr(64 + max(nums)[0])}{r}'))
    area, count = out.get('ha'), out.get('본')
    return (area[0] if area else None), (count[0] if count else None), (area[1] if area else '')


def read(doc, ledger):
    """방제 설계서가 아니면 None. 맞으면 소반 한 건 목록(수집 대상이 없으면 빈 목록)."""
    if not getattr(doc, 'sheets', None):
        return None
    tables = []
    for sname, sh in doc.sheets.items():
        if not sh.get('cells'):
            continue
        a1 = sh['cells'].get('A1', (None,))[0]
        m = TITLE.match(str(a1 or ''))
        if m:
            tables.append((sname, sh, m.group(1), m.group(2), bool(m.group(3) and '변경' in m.group(3))))
    if not tables:
        return None
    revised = any(t[4] for t in tables) or any('(변경)' in n for n in doc.sheets)
    seen = getattr(ledger, 'pest_design', None)
    if seen and seen['revised'] and not revised:
        ledger.note(f'{doc.name}: 같은 방제사업의 변경 설계서({seen["file"]})가 있어 당초 설계서는 쓰지 않았습니다.', '범위')
        return []
    ledger.pest_design = dict(revised=revised, file=doc.name)
    take, leave, errors, total_n, total_v = [], [], [], 0, 0.0
    for sname, sh, label, kind, _rev in tables:
        rows, n, v, err = _table(_grid(sh), sname)
        if err:
            errors.append(err)
        if not rows:
            continue
        cnt = sum(x['count'] for x in rows)
        vol = sum(x['vol'] or 0 for x in rows)
        total_n += cnt
        total_v += vol
        (take if kind in TAKE else leave).append((sname, label, kind, rows, cnt, vol))
    over = dict(override=True) if revised else {}
    src = lambda loc: Source(doc.name, loc, sha256=doc.sha256)
    area, design_n, area_loc = _summary(doc)
    which = '변경 설계서' if revised else '설계서'
    ledger.put('workType', '단목벌채', '작업종', src(f'{which} 재적수량조서(피해목 단목 제거)'), **over)
    take_n = sum(t[4] for t in take)
    take_v = round(sum(t[5] for t in take), 2)
    if take_n:
        # 벌채 본수·재적은 수집 대상(파쇄·위험목·모두베기) 기준: 수량표·조사서와 같은 범위로 맞춘다
        kinds = '·'.join(t[2] for t in take)
        ledger.put('fellingCount', take_n, '벌채 본수', src(f'재적수량조서 {kinds} 소계'), **over)
        ledger.put('fellingVolume', take_v, '벌채재적(㎥)', src(f'재적수량조서 {kinds} 총재적 소계'), **over)
    if leave:
        ledger.note(f'방제사업 전체는 {total_n:,}본·{total_v:,.2f}㎥(훈증·그물망 포함)입니다. 허가신청서 벌채 본수·재적에는 수집 대상인 '
                    f'{take_n:,}본·{take_v:,.2f}㎥를 적었습니다. 전체로 적어야 하면 입력값 수정에서 바꾸세요.', '범위')
    if area:
        ledger.put('fellingAreaHa', area, '벌채면적(ha)', src(area_loc), **over)
        ledger.put('surveyAreaHa', area, '전체 면적(ha)', src(area_loc), status='계산', **over)
    if design_n and total_n and int(design_n) != total_n:
        errors.append(f'설계서 작업수량 {design_n:g}본과 재적수량조서 합 {total_n}본이 다름')
    for e in errors:
        ledger.note(f'{doc.name} {e}.', '검산')
    if leave:
        ledger.note('방제 설계서의 ' + ', '.join(f'{k} {n:,}본·{v:,.2f}㎥' for _s, _l, k, _r, n, v in leave)
                    + '은 현장에서 처리(산물 반출 없음)하므로 수집 측정행에 넣지 않았습니다. 반출한다면 알려 주세요.', '범위')
    if not take:
        ledger.note(f'{doc.name}: 파쇄·위험목·모두베기 재적수량조서에 본수가 없어 수집 대상 측정행이 없습니다.', '확인')
        return []
    merged = {}
    for _s, _l, kind, rows, _n, _v in take:
        for x in rows:
            k = (x['speciesRaw'], x['dbh'], x['height'])
            if k in merged:
                y = merged[k]
                y['count'] += x['count']
                y['vol'] = (y['vol'] or 0) + (x['vol'] or 0)
                y['src'] += ' + ' + x['src']
            else:
                merged[k] = dict(x)
    rows = sorted(merged.values(), key=lambda x: (x['speciesRaw'], x['dbh'], x['height']))
    cnt = sum(x['count'] for x in rows)
    vol = round(sum(x['vol'] or 0 for x in rows), 4)
    label = take[0][1]
    where = ', '.join(f'[{s}] {k} {n:,}본' for s, _l, k, _r, n, _v in take)
    ledger.put(f'comp.{label}', f'방제 단목벌채 {len(rows)}행 · {cnt:,}본 · 총재적 {vol:,.2f}㎥', f'소반 {label} 조사 내용', src(where))
    ledger.note(f'{doc.name}: 소나무재선충병 방제 {which}의 {where}을 피해목 전수조사 측정행으로 읽었습니다'
                + (f'(면적 {area:g}ha, {area_loc}).' if area else '.'), '연결')
    return [dict(label=label, rows=rows, species=[], sheets=[s for s, *_ in take], standRows=[], standSpecies=[],
                 areaHa=area, plotM2=area * 10000 if area else None, sampleCount=cnt, countEstimate=cnt,
                 fellCount=cnt, volume=vol, workType='단목벌채', purpose=None, fellKind=None, fullCount=True,
                 pestRevised=revised)]
