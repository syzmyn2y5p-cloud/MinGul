"""직접 첨부한 계측 원본과 정정본의 전표 단위 대조. 파일명만으로 소급 삭제하지 않는다."""
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
import re


def mark_totals(rows, cells, totals):
    """행 구간과 저장된 SUM 값이 실제 kg 합계와 일치한 소계만 구간 대조의 근거로 쓴다."""
    if not totals or not rows:
        return
    idx = {r['row']: r for r in rows}
    for ref, (value, expr) in cells.items():
        if not expr or not isinstance(value, (int, float)):
            continue
        col, row = re.fullmatch(r'([A-Z]+)(\d+)', ref).groups()
        if int(row) not in totals:
            continue
        m = re.fullmatch(r'=?SUM\(' + col + r'(\d+):' + col + r'(\d+)\)', re.sub(r'[\s$]', '', expr.upper()))
        if not m:
            continue
        a, b = int(m[1]), int(m[2])
        if not 0 < a <= b < int(row) or b-a+1 > len(rows):
            continue
        block = [idx.get(n) for n in range(a, b + 1)]
        if any(not r or r.get('_review') or r.get('_unitCheck') or r['_cell'] != col+str(r['row']) for r in block):
            continue
        if sum(Decimal(str(r['net'])) for r in block) != Decimal(str(value)):
            continue
        for r in block:
            r['_kgSubtotal'] = (ref, len(block), value)


def _compact(v):
    return re.sub(r'\s+', '', str(v or '')).casefold()


def _version(row):
    name = _compact(Path(row.get('file') or row.get('_path') or '').stem)
    # ‘수정전’은 정정본이 아니다. 날짜·파일 수정시각·폴더 순서는 개정 근거가 아니다.
    m = re.search(r'[_\-.(\[]*(?:감액|증액)?(?:수정|정정|변경)(전|후|본|분|완료)?[)\]]*$', name)
    return (name[:m.start()], m[1] != '전') if m else (name, False)


def _identity(row, vendor, vehicle, clock):
    site = _compact(row.get('site'))
    ticket = _compact(row.get('ticket'))
    times = clock(row.get('t1')), clock(row.get('t2'))
    if not site or not vendor or not vehicle or not row.get('date'):
        return None
    if not ticket and not all(re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d', t) for t in times):
        return None
    station = tuple(_compact(row.get(k)) for k in ('plant','scale'))
    return (site, vendor, row['date'], vehicle, ticket, times, station)


def _split_blocks(groups):
    """같은 현장의 계근표·정정본에 전체·일부가 섞였고 양쪽의 소계행도 같을 때만 별도 구간을 보류."""
    disputed = {}
    for files in groups.values():
        if len(files) < 2:
            continue
        for path, short in files.items():
            if not _version(next(iter(short.values())))[1]:
                continue
            refs = {r.get('_kgSubtotal') for r in short.values()}
            if len(refs) != 1 or None in refs or len(short) != next(iter(refs))[1]:
                continue
            for other, full in files.items():
                if not short.keys() < full.keys():
                    continue
                if any(full[k].get('_kgSubtotal') != short[k]['_kgSubtotal'] or
                       full[k]['net'] != short[k]['net'] for k in short):
                    continue
                rest = full.keys() - short.keys()
                blocks = defaultdict(list)
                for k in rest:
                    if full[k].get('_kgSubtotal'):
                        blocks[full[k]['_kgSubtotal']].append(k)
                for (cell, size, kg), ids in blocks.items():
                    if len(ids) == size:
                        note = (f'수정본별 계근 범위가 다릅니다. {path}의 공통 소계 외에 '
                                f'{other} · {full[ids[0]]["sheet"]}!{cell}의 별도 소계 '
                                f'{size}건 {kg:,}kg가 있어 이 구간의 반영 여부 확인 필요')
                        for key in ids:
                            disputed[key] = note
    return disputed


def _check_corrected(r):
    if not all(isinstance(r.get(k), (int,float)) for k in ('w1','w2','loss')):
        return
    a,b,loss,net = (Decimal(str(r[k])) for k in ('w1','w2','loss','net'))
    calculated = abs(a-b)-loss
    if calculated != net:
        r['_revisionCheck'] = (f'수정본 실중량 {net:,}kg과 1·2차 중량차에서 감량을 뺀 '
                               f'{calculated:,}kg이 다릅니다. 차이 {net-calculated:+,}kg의 근거를 확인하세요.')


def resolve(eligible, clock):
    """같은 전표의 정정만 우선한다. 원천값을 바꾸지 않고 사용·보류·대체 이력을 반환한다."""
    out, pending, duplicate = [], [], []
    events = defaultdict(list)
    revisions = defaultdict(lambda: defaultdict(dict))
    for rec in eligible:
        row, vendor, vehicle = rec
        key = _identity(row, vendor, vehicle, clock)
        if not key:
            out.append(rec)
            continue
        family, edited = _version(row)
        path = row.get('_path') or row.get('file')
        events[key].append((family, edited, path, rec))
        if family and path:
            revisions[(family, key[0], vendor)][path][key] = row
    split = _split_blocks(revisions)
    for key, variants in events.items():
        if len(variants) == 1 and key not in split:
            out.append(variants[0][3])
            continue
        nets = {rec[0]['net'] for _,_,_,rec in variants}
        if len(nets) == 1:
            if key in split:
                first = variants[0][3][0]
                pending.append(dict(first, _review=split[key]))
                duplicate.extend((variant[3][0], first) for variant in variants[1:])
            else:
                out.extend(v[3] for v in variants)
            continue
        revised = [rec for _, changed, _, rec in variants if changed]
        # 본문 식별자와 원‧수정 파일군이 일치하고 수정본 자체에 이견이 없는 경우에만 단일 행을 대체한다.
        families = {v[0] for v in variants}
        if (len(families) == 1 and all(families) and 0 < len(revised) < len(variants) and
                len({r['net'] for r,_,_ in revised}) == 1 and key not in split and
                not any(r.get('_unitCheck') for _,_,_,(r,_,_) in variants)):
            chosen, vendor, vehicle = revised[0]
            used = dict(chosen)
            _check_corrected(used)
            out.append((used, vendor, vehicle))
            for _, _, _, (r,_,_) in variants:
                if r is chosen:
                    continue
                if r['net'] != used['net']:
                    r = dict(r, _superseded='동일 현장·업체·일자·차량과 전표번호 또는 1·2차 시간이 일치한 수정 계근행 반영')
                duplicate.append((r,used))
        else:
            for _,_,_,(r,_,_) in variants:
                pending.append(dict(r,_review='동일 전표의 실중량이 서로 다릅니다. 적용할 수정본과 정정 근거 확인 필요'))
    return out, pending, duplicate

