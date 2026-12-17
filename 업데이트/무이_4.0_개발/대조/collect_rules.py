"""수집신청 제출본 역산: 제출본마다 핵심 칸·수식·보정값을 뽑아 한 줄 기록으로 만든다.
사용: collect_rules.py <wb_json_folder> <out.json>
"""
import datetime
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wbjson import Book, load_index, tail_adjust, split_ref, col_num, col_letters  # noqa: E402

KST = datetime.timezone(datetime.timedelta(hours=9))


def squash(v):
    return re.sub(r'\s+', '', v) if isinstance(v, str) else v


def label_value(sh, pattern, max_cols=8):
    hits = sh.find(pattern)
    if not hits:
        return None, None, None
    return sh.right_of(hits[0][0], max_cols)


def checked(text):
    """'[ √] 수확 [ ] 수종갱신' 에서 표시된 항목."""
    out = []
    if not isinstance(text, str):
        return out
    for m in re.finditer(r'\[([^\]]*)\]\s*([^\[\n]+)', text):
        if re.search(r'[√vVㅇ○●✓✔]', m.group(1)):
            out.append(re.sub(r'\s+', ' ', m.group(2)).strip())
    return out


def quantity_sheet(sh):
    """수량표 한 장을 읽는다."""
    rows = sh.rows()
    data = []
    head_row = None
    for r in sorted(rows):
        e = rows[r].get('E')
        if e and squash(e[0]) == '수종' and rows[r].get('F') and squash(rows[r]['F'][0]) == '흉고':
            head_row = r
            break
    if head_row is None:
        return None
    r = head_row + 2
    total_row = None
    while r < head_row + 400:
        row = rows.get(r, {})
        e, f, g, h = (row.get(k) for k in 'EFGH')
        if e and isinstance(e[0], str) and squash(e[0]) in ('합계', '계'):
            total_row = r
            break
        if h and len(h) > 1 and isinstance(h[1], str) and 'SUM' in h[1].upper():
            total_row = r
            break
        if f and g and h and isinstance(f[0], (int, float)) and isinstance(h[0], (int, float)):
            unit = row.get('I')
            data.append(dict(row=r, species=e[0] if e else None, dbh=f[0], height=g[0], count=h[0],
                             unitVol=unit[0] if unit else None, unitFormula=bool(unit and len(unit) > 1),
                             tFormula=(row.get('T') or [None, None])[1] if row.get('T') and len(row['T']) > 1 else None,
                             vFormula=(row.get('V') or [None, None])[1] if row.get('V') and len(row['V']) > 1 else None))
        elif not row and r > head_row + 3 and not rows.get(r + 1):
            break
        r += 1
    out = dict(sheet=sh.name, state=sh.state, headRow=head_row, rows=data, totalRow=total_row)
    # 요약표
    for key, pat in (('area', r'^전체면적$'), ('plot', r'^표준지면적$'), ('volPerHa', r'^ha당재적$'), ('cntPerHa', r'^ha당본수$'),
                     ('totalVol', r'^총재적$'), ('totalCnt', r'^전체본수$'), ('mainTotal', r'^전체주산물$'), ('byTotal', r'^전체부산물$')):
        ref, val, formula = label_value(sh, pat, 4)
        out[key] = val
        out[key + 'F'] = formula
        out[key + 'Ref'] = ref
        out[key + 'Adj'] = tail_adjust(formula)
    # 전체주산물/부산물 kg 은 바로 아래 줄
    for key in ('mainTotal', 'byTotal'):
        ref = out.get(key + 'Ref')
        if ref:
            col, rr = split_ref(ref)
            below = f'{col}{rr + 1}'
            out[key + 'Kg'] = sh.v(below)
            out[key + 'KgF'] = sh.f(below)
            out[key + 'KgAdj'] = tail_adjust(sh.f(below))
    # 수종별 요약(전체부산물 kg 열의 보정값)
    hits = sh.find(r'^전체부산물$')
    species = []
    hdr = [h for h in hits if split_ref(h[0])[0] != 'I']
    if hdr:
        col, rr = split_ref(hdr[0][0])
        n = col_num(col)
        for k in range(rr + 2, rr + 10):
            name = sh.v(f'H{k}')
            kgf = sh.f(f'{col}{k}')
            if isinstance(name, str) and squash(name) == '합계':
                break
            species.append(dict(row=k, name=name, mainKg=sh.v(f'{col_letters(n - 2)}{k}'), byKg=sh.v(f'{col}{k}'),
                                byM3=sh.v(f'{col_letters(n + 1)}{k}'), byKgAdj=tail_adjust(kgf),
                                mainKgAdj=tail_adjust(sh.f(f'{col_letters(n - 2)}{k}')),
                                byM3Adj=tail_adjust(sh.f(f'{col_letters(n + 1)}{k}'))))
    out['species'] = species
    return out


def application(book):
    a = book.sheet('허가신청서')
    if a is None:
        a = next((s for s in book.visible() if s.find(r'미이용산림바이오매스수집') and s.find(r'허가신청서')), None)
    if a is None:
        return None
    rec = {}
    def lab(pat, cols=8):
        ref, val, f = label_value(a, pat, cols)
        return val
    rec['applicant'] = lab(r'^성명\(업체명\)$')
    rec['office'] = lab(r'^자치단체')
    rec['permitNo'] = lab(r'^허가\(신고\)또는매각\(산림사업\)번호$')
    rec['permitDate'] = lab(r'^허가\(신고\)또는매각\(산림사업\)일자$')
    rec['permitPeriod'] = lab(r'^허가기간$')
    rec['site'] = lab(r'^임산물소재지$')
    rec['holder'] = lab(r'^수허가자또는매수자$')
    hits = a.find(r'^벌채목적$')
    marks = []
    if hits:
        col, r = split_ref(hits[0][0])
        for k in range(r, r + 4):
            marks += checked(a.v(f'D{k}'))
    rec['purpose'] = marks
    rec['workType'] = lab(r'^작업종$')
    rec['species'] = lab(r'^수종$')
    ref, val, f = label_value(a, r'^벌채면적\(㎡\)$')
    rec['fellArea'], rec['fellAreaF'] = val, f
    ref, val, f = label_value(a, r'^본수\(본\)$')
    rec['fellCount'], rec['fellCountF'] = val, f
    # 수집 면적·재적·중량: '(㎡)' 줄 아래
    hits = a.find(r'^\(㎡\)$')
    if hits:
        col, r = split_ref(hits[0][0])
        row = a.rows().get(r + 1, {})
        vals = [(k, c) for k, c in sorted(row.items(), key=lambda kv: col_num(kv[0])) if isinstance(c[0], (int, float)) and col_num(k) <= 13]
        keys = ['collectArea', 'collectVol', 'collectT', 'coniferT', 'broadT']
        for key, (k, c) in zip(keys, vals):
            rec[key] = c[0]
            rec[key + 'F'] = c[1] if len(c) > 1 else None
    rec['collectPeriod'] = lab(r'^수집기간$')
    hits = a.find(r'^별도수집$')
    if hits:
        _r, val, _f = a.right_of(hits[0][0])
        rec['separate'] = val
    hits = a.find(r'^변경내용$')
    if hits:
        _r, val, _f = a.right_of(hits[0][0])
        rec['change'] = val
    d = a.find(r'^\d{4}년\d*월\d*일$')
    rec['signDate'] = re.sub(r'\s+', ' ', d[0][1]).strip() if d else None
    kind = a.find(r'^\[.*\]허가신청서$|^\[.*\]변경허가신청서$|^\[.*\]변경신고서$')
    rec['kind'] = [squash(v) for _r, v in kind if re.search(r'[√vV✓]', v)]
    return rec


def survey(book):
    s = next((x for x in book.sheets if '수량조사서' in x.name), None)
    if s is None:
        return None
    rec = {}
    hits = s.find(r'^소재지$')
    rows = []
    if hits:
        col, r = split_ref(hits[0][0])
        k = r + 3
        while k < r + 12:
            b = s.v(f'B{k}')
            if b in (None, '') and not s.v(f'H{k}'):
                break
            if isinstance(b, str) and '벌채' in squash(b)[:4]:
                break
            row = s.rows().get(k, {})
            rows.append({c: (v[0], v[1] if len(v) > 1 else None) for c, v in row.items()})
            k += 1
    rec['general'] = rows
    hits = s.find(r'^벌채종$')
    fell = []
    if hits:
        col, r = split_ref(hits[0][0])
        for k in range(r + 3, r + 9):
            row = s.rows().get(k, {})
            b = row.get('B') or row.get('C')
            if b and isinstance(b[0], str) and squash(b[0]) == '계':
                break
            if row and (row.get('E') or row.get('H')):
                fell.append({c: (v[0], v[1] if len(v) > 1 else None) for c, v in row.items()})
    rec['fell'] = fell
    hits = s.find(r'^수종$')
    spec = []
    if hits:
        col, r = split_ref(hits[-1][0])
        for k in range(r + 3, r + 12):
            row = s.rows().get(k, {})
            b = row.get('B')
            if b and isinstance(b[0], str) and squash(b[0]) == '계':
                rec['total'] = {c: (v[0], v[1] if len(v) > 1 else None) for c, v in row.items()}
                break
            if b and b[0] not in (None, '', 0):
                spec.append({c: (v[0], v[1] if len(v) > 1 else None) for c, v in row.items()})
    rec['species'] = spec
    d = s.find(r'^\d{4}년\d*월\d*일$')
    rec['signDate'] = re.sub(r'\s+', ' ', d[0][1]).strip() if d else None
    # 벌채목적 표시 위치
    marks = [ref for ref, v in s.cells.items() if isinstance(v[0], str) and squash(v[0]) in ('√', 'v', 'V', '✓') and split_ref(ref)[1] < 9]
    head = {split_ref(ref)[0]: squash(v) for ref, v in ((r, s.v(r)) for r in s.cells) if split_ref(ref)[1] == 4 and isinstance(v, str)}
    rec['purposeMark'] = [head.get(split_ref(m)[0], m) for m in marks]
    return rec


def tally(book):
    s = book.sheet('집계표')
    if s is None:
        return None
    rec = {'rows': []}
    hits = s.find(r'^수종$')
    if not hits:
        return rec
    col, r = split_ref(hits[0][0])
    for k in range(r + 2, r + 14):
        name = s.v(f'C{k}')
        if isinstance(name, str) and squash(name) == '합계':
            rec['total'] = {c: (s.v(f'{c}{k}'), s.f(f'{c}{k}')) for c in 'LMNO'}
            break
        if name not in (None, '', 0):
            rec['rows'].append(dict(name=name, mainKg=s.v(f'L{k}'), mainM3=s.v(f'M{k}'), byKg=s.v(f'N{k}'), byM3=s.v(f'O{k}'),
                                    ref=s.f(f'C{k}')))
    memo = s.find(r'재선충|산불')
    rec['memo'] = bool(memo)
    return rec


def record(path, rel, size, mtime):
    book = Book(path)
    if not (book.sheet('집계표') and (book.sheet('허가신청서') or any('수량조사서' in s.name for s in book.sheets))):
        return None
    rec = dict(rel=rel, size=size, date=datetime.datetime.fromtimestamp(mtime, KST).strftime('%Y-%m-%d'))
    rec['sheets'] = [(s.name, s.state) for s in book.sheets if s.state == 'visible' or re.search(r'수량표|\d-\d', s.name)]
    rec['app'] = application(book)
    rec['survey'] = survey(book)
    rec['tally'] = tally(book)
    q = []
    for s in book.sheets:
        if s.state != 'visible' and not re.search(r'수량표', s.name):
            continue
        if s.name.strip() in ('허가신청서', '집계표', '자격증', '원목생산') or '조사서' in s.name or '위임장' in s.name:
            continue
        qs = quantity_sheet(s)
        if qs and qs['rows']:
            q.append(qs)
    rec['quantity'] = q
    return rec


def main():
    folder, out = sys.argv[1], sys.argv[2]
    recs = []
    skipped = 0
    for path, rel, size, mtime in load_index(folder):
        if not path.exists():
            continue
        try:
            r = record(path, rel, size, mtime)
        except Exception as exc:
            print('ERR', rel[-60:], repr(exc)[:200])
            continue
        if r:
            recs.append(r)
        else:
            skipped += 1
    recs.sort(key=lambda r: r['date'])
    Path(out).write_text(json.dumps(recs, ensure_ascii=False, indent=0), encoding='utf-8')
    print('submissions', len(recs), 'other workbooks', skipped)


if __name__ == '__main__':
    main()
