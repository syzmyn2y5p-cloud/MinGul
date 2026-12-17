"""4.0.24 거래처별 원재료 정산: 원재료팀 구매현황(장부)과 계근 전표를 거래처·월·품목별로 맞춘다.

- 장부: 단가 자료 폴더(prices409.folders)에서 가장 최근에 고친 '*구매현황*.xlsx'의 '구매현황' 시트. 읽기만 한다.
- 계근: cas_db405.view(store)의 입고 전표(실중량). 차량·기사 열은 읽지도 쓰지도 않는다.
- 계산서 금액은 장부 기준이다. 면세 계산서 = 원목(가지목·잡목) 공급가, 세금계산서 = 칩·운반 공급가 + 부가세.
- 맞추기: 같은 날·같은 업체·같은 실중량 → 하루 차이 → 업체 이름만 다름 → 중량만 조금 다름 → 두 전표를 한 줄로 합침.
"""
import collections
import datetime as dt
import os
import re
import threading
from pathlib import Path

VERSION = '4.0.24'
_CACHE = {}
_LOCK = threading.Lock()
TOL_KG = 0.03                  # 중량만 다름: 3% 이내이면서
TOL_MAX = 1500                 # 1.5t 이내
COLS = dict(month='월', date='날짜', site='소재지', supplier='납품업체', cat1='대분류', cat2='중분류', item='납품품목',
            kg='실중량', t='입고수량', unit='단가', free='면세', tax='세금계산서\n②', vat='VAT', pay='총지급금액')


def ledger_path():
    """단가 자료 폴더에서 가장 최근에 고친 구매현황 엑셀."""
    try:
        from . import prices409
        roots = [Path(p) for p in prices409.folders()]
    except Exception:  # noqa: BLE001
        roots = []
    found = []
    for root in roots:
        for p in list(root.glob('*.xlsx')) + list(root.glob('*/*.xlsx')):
            if '구매현황' in p.name and not p.name.startswith('~$'):
                try:
                    found.append((p.stat().st_mtime, p))
                except OSError:
                    pass
    return max(found)[1] if found else None


def _num(v):
    if v is None or v == '' or v == '-':
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).replace(',', '').strip()
    return float(s) if re.fullmatch(r'-?\d+(\.\d+)?', s) else 0.0


def _day(v):
    if isinstance(v, dt.datetime):
        return v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    m = re.match(r'(20\d\d)[-./](\d{1,2})[-./](\d{1,2})', str(v or ''))
    return '%s-%02d-%02d' % (m.group(1), int(m.group(2)), int(m.group(3))) if m else ''


def name(s):
    """업체 이름 비교용: (주)·주식회사·띄어쓰기를 뺀다."""
    return re.sub(r'\(주\)|㈜|주식회사|유한회사|\s|[()]', '', str(s or ''))


def _header(row):
    """머리줄에서 열 위치를 찾는다(차량번호 열은 찾지 않는다)."""
    flat = [re.sub(r'\s+', '', str(x or '')) for x in row]
    at = {}
    for key, word in COLS.items():
        w = re.sub(r'\s+', '', word)
        for i, h in enumerate(flat):
            if h and (h == w or h.startswith(w)) and i not in at.values():
                at[key] = i
                break
    if 'free' not in at:
        for i, h in enumerate(flat):
            if h.startswith('계산서') and '면세' in h:
                at['free'] = i
    if 'tax' not in at:
        for i, h in enumerate(flat):
            if '과세' in h and '세금계산서' in h:
                at['tax'] = i
    if 'vat' not in at:
        for i, h in enumerate(flat):
            if 'VAT' in h.upper() and '부가세' in h:
                at['vat'] = i
                break
    if 'pay' not in at:
        for i, h in enumerate(flat):
            if '총지급' in h:
                at['pay'] = i
    return at if {'date', 'supplier', 'kg', 'item'} <= set(at) else None


def read_ledger(path):
    """구매현황 시트의 줄(장부 순서) · 갑지 합계. 파일이 바뀔 때만 다시 읽는다."""
    st = path.stat()
    key = (str(path), st.st_mtime, st.st_size)
    hit = _CACHE.get('ledger')
    if hit and hit[0] == key:
        return hit[1]
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = next((ws for ws in wb.worksheets if '구매현황' in ws.title), None) or wb.worksheets[0]
        rows, at = [], None
        for n, r in enumerate(sheet.iter_rows(values_only=True), 1):
            if at is None:
                at = _header(r)
                continue
            get = lambda k: r[at[k]] if k in at and at[k] < len(r) else None  # noqa: E731
            day = _day(get('date'))
            if not day or not get('supplier'):
                continue
            kg = _num(get('kg'))
            rows.append(dict(row=n, date=day, site=str(get('site') or '').strip(), supplier=str(get('supplier')).strip(),
                             cat2=str(get('cat2') or '').strip(), item=str(get('item') or '').strip(), kg=kg,
                             t=_num(get('t')) or kg / 1000, unit=_num(get('unit')), free=_num(get('free')), tax=_num(get('tax')),
                             vat=_num(get('vat')), pay=_num(get('pay'))))
        cover = None
        ws = next((w for w in wb.worksheets if w.title.strip() == '갑지'), None)
        if ws is not None:
            for r in ws.iter_rows(values_only=True):
                cells = [x for x in r]
                if any(str(x).strip() == '합계' for x in cells if x is not None):
                    i = next(i for i, x in enumerate(cells) if str(x or '').strip() == '합계')
                    nums = [x for x in cells[i + 1:] if isinstance(x, (int, float))]
                    if len(nums) >= 7:
                        cover = dict(t=nums[1], free=nums[2], tax=nums[3], vat=nums[4], pay=nums[6])
                    break
    finally:
        wb.close()
    data = dict(rows=rows, cover=cover, file=path.name, modified=dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec='minutes'))
    _CACHE['ledger'] = (key, data)
    return data


def row_checks(rows):
    """장부 한 줄 안의 계산: 공급가 = 톤 × 단가, 부가세 = 과세 × 10%, 총지급 = 공급가 + 부가세, 원목은 면세·칩은 과세."""
    out = []
    for x in rows:
        sup = x['free'] + x['tax']
        why = []
        if not x['unit']:
            why.append('단가 빈칸')
        elif abs(sup - round(x['t'] * x['unit'])) > 2:
            why.append('공급가 %s원 ≠ %s t × %s원' % (f'{sup:,.0f}', f"{x['t']:,.2f}", f"{x['unit']:,.0f}"))
        if abs(x['vat'] - round(x['tax'] * 0.1)) > 1:
            why.append('부가세 %s원 ≠ 과세 × 10%%' % f"{x['vat']:,.0f}")
        if x['pay'] and abs(x['pay'] - (sup + x['vat'])) > 1:
            why.append('총지급 %s원 ≠ 공급가 + 부가세' % f"{x['pay']:,.0f}")
        if abs(abs(x['t']) * 1000 - abs(x['kg'])) > 1:
            why.append('톤 %s ≠ 실중량 %s kg' % (x['t'], f"{x['kg']:,.0f}"))
        chip = '칩' in x['item']
        if chip and x['free']:
            why.append('칩인데 면세 금액')
        if not chip and x['tax']:
            why.append('원목인데 과세 금액')
        if why:
            out.append(dict(row=x['row'], date=x['date'], supplier=x['supplier'], item=x['item'], t=x['t'], why=' · '.join(why)))
    return out


def _item(v):
    return re.sub(r'\s', '', str(v or ''))


def _place(a, b):
    """4.0.25: 장부 현장과 계근 현장. 2 같음 · 1 알 수 없음(한쪽이 비었거나 지번이 없음) · 0 다름."""
    from .tally422 import lots, _hit
    if not str(a or '').strip() or not str(b or '').strip():
        return 1
    la, lb = lots(a), lots(b)
    if la and lb:
        return 2 if _hit(la, lb) else 0
    ca, cb = re.sub(r'\s', '', str(a)), re.sub(r'\s', '', str(b))
    return 2 if ca in cb or cb in ca else 1


def match(rows, tickets, later=()):
    """장부 줄마다 계근 전표를 하나(또는 둘) 붙인다. rows의 각 줄에 how·ticket을 적는다."""
    pool = collections.defaultdict(list)
    for k in tickets:
        pool[k['date'], name(k['supplier'])].append(k)
    used = set()

    def free(day, who):
        return [k for k in pool.get((day, who), ()) if k['id'] not in used]

    def shift(day, n):
        return (dt.date.fromisoformat(day) + dt.timedelta(n)).isoformat()

    def take(x, ks, how):
        for k in ks:
            used.add(k['id'])
        x['how'], x['tickets'] = how, [k['id'] for k in ks]
        x['ticketKg'] = sum(k['netG'] for k in ks) / 1000

    rows = sorted(rows, key=lambda x: (x['date'], x['row']))
    for x in rows:
        x['how'], x['tickets'], x['ticketKg'] = None, [], 0
    def best(x, cands, same_item=True):
        """4.0.25: 품목이 같은 후보만(same_item), 현장이 맞는 것 → 전표번호 순. 입력 순서와 상관없이 같은 결과.
        현장이 서로 다른 후보가 똑같이 맞으면 하나를 고르지 않는다(None)."""
        cands = [k for k in cands if (_item(k.get('item')) == _item(x.get('item'))) == same_item]
        if not cands:
            return []
        scored = sorted(cands, key=lambda k: (-_place(x.get('site'), k.get('origin')), str(k['id'])))
        top = _place(x.get('site'), scored[0].get('origin'))
        ties = [k for k in scored if _place(x.get('site'), k.get('origin')) == top]
        if top == 0 and not same_item:
            return []                                  # 품목도 현장도 다른 전표는 붙이지 않는다(장부·계근 현장 표기가 달라 품목이 같으면 순위로만 씀)
        if top < 2 and len({re.sub(r'\s', '', str(k.get('origin') or '')) for k in ties}) > 1:
            return None
        return [scored[0]]

    same_kg = lambda x, k: round(k['netG'] / 1000) == round(abs(x['kg']))  # noqa: E731
    steps = (
        ('같음', lambda x, who: best(x, [k for k in free(x['date'], who) if same_kg(x, k)])),
        ('하루 차이', lambda x, who: best(x, [k for n in (-1, 1) for k in free(shift(x['date'], n), who) if same_kg(x, k)])),
        ('업체 이름 다름', lambda x, who: best(x, [k for (d, w), ks in pool.items() if d == x['date'] and w != who for k in ks
                                               if k['id'] not in used and same_kg(x, k)])),
        ('중량 다름', lambda x, who: best(x, sorted((k for k in free(x['date'], who)
                                                if abs(k['netG'] / 1000 - abs(x['kg'])) <= min(TOL_MAX, abs(x['kg']) * TOL_KG)),
                                               key=lambda k: abs(k['netG'] / 1000 - abs(x['kg'])))[:1])),
        ('품목 다름', lambda x, who: best(x, [k for k in free(x['date'], who) if same_kg(x, k)], same_item=False)),
    )
    for how, find in steps:
        for x in rows:
            if x['how'] is None and x['kg']:
                got = find(x, name(x['supplier']))
                if got is None:
                    x['ambiguous'] = True               # 후보가 여럿이라 정하지 않음(다음 단계에서도 같으면 그대로 둠)
                elif got:
                    take(x, got, how)
                    x.pop('ambiguous', None)
    late = collections.defaultdict(list)               # 날짜만 다름: 같은 업체·품목·실중량, 120일 안에서 가장 가까운 날(마감 뒤 전표 포함)
    for k in list(tickets) + list(later):
        if k['id'] not in used:
            late[name(k['supplier']), k.get('item') or '', round(k['netG'] / 1000)].append(k)
    for x in rows:
        if x['how'] is None and x['kg']:
            day = dt.date.fromisoformat(x['date'])
            near = sorted((abs((dt.date.fromisoformat(k['date']) - day).days), k['date'], k['id'], k)
                          for k in late.get((name(x['supplier']), x['item'], round(abs(x['kg']))), ()) if k['id'] not in used)
            if near and near[0][0] <= 120:
                take(x, [near[0][3]], '날짜 다름')
                x['ticketDate'] = near[0][1]
                x['ticketSite'] = near[0][3].get('origin') or ''
    for x in rows:                                     # 두 전표를 한 줄로 합친 장부 줄(앞뒤 이틀 안, 같은 업체)
        if x['how'] is None and x['kg']:
            near = [k for n in (-2, -1, 0, 1, 2) for k in free(shift(x['date'], n), name(x['supplier']))]
            near = sorted((k for k in near if _item(k.get('item')) == _item(x.get('item'))), key=lambda k: str(k['id']))
            pair = next(([a, b] for i, a in enumerate(near) for b in near[i + 1:] if round((a['netG'] + b['netG']) / 1000) == round(abs(x['kg']))), None)
            if pair:
                take(x, pair, '두 전표 합침')
    return used


def build(store, tickets=None, ledger=None, year=None, cancelled=()):
    """화면·엑셀용 자료. tickets·ledger를 주면 그것으로(시험용) 계산한다."""
    if ledger is None:
        path = ledger_path()
        if not path:
            return dict(error='원재료팀 구매현황 엑셀을 찾지 못했습니다. 설정 › 단가 자료 폴더를 확인해 주세요.')
        ledger = read_ledger(path)
    if tickets is None:
        from . import cas_db405
        v = cas_db405.view(store)
        if not v:
            return dict(error='계근 자료를 아직 읽지 못했습니다. 1분 뒤 다시 눌러 주세요.')
        tickets = v['ok']
        cancelled = [x for x in v.get('skip') or () if x.get('why') == 'cancelled']
    rows = [dict(x) for x in ledger['rows']]
    year = str(year or (max((x['date'][:4] for x in rows), default='') or dt.date.today().year))
    rows = [x for x in rows if x['date'][:4] == year]
    if not rows:
        return dict(error=year + '년 구매현황 줄이 없습니다.')
    first, last = min(x['date'] for x in rows), max(x['date'] for x in rows)
    ks = [k for k in tickets if (k.get('date') or '')[:4] == year and k.get('netG')]
    unused_k = [k for k in ks if k.get('cat1') == '미이용' and k['date'] <= last]
    later = [k for k in ks if k.get('cat1') == '미이용' and k['date'] > last]
    used = match(rows, unused_k, later)
    only_t = [k for k in unused_k if k['id'] not in used]
    later = [k for k in later if k['id'] not in used]
    fuel = [k for k in ks if k.get('cat1') != '미이용']

    def acc():
        return collections.Counter()
    sup, sup_m, sup_i, mon_i = (collections.defaultdict(acc) for _ in range(4))
    for x in rows:
        m = x['date'][:7]
        for b in (sup[x['supplier']], sup_m[x['supplier'], m], sup_i[x['supplier'], x['item']], mon_i[m, x['item']]):
            b['t'] += x['t']
            b['free'] += x['free']
            b['tax'] += x['tax']
            b['vat'] += x['vat']
            b['pay'] += x['pay'] or (x['free'] + x['tax'] + x['vat'])
            b['n'] += 1
    weigh = collections.defaultdict(acc)                # 계근(미이용, 장부 기간 안) · 연료용 · 마감 전
    canon = {name(s): s for s in sup}
    for k in ks:
        s = canon.get(name(k['supplier']), k['supplier'])
        m = k['date'][:7]
        part = 'fuel' if k.get('cat1') != '미이용' else 'later' if k['date'] > last and k['id'] not in used else 'w'
        weigh[s][part] += k['netG'] / 1e6
        weigh[s, m][part] += k['netG'] / 1e6
    r2 = lambda v: round(v, 2)  # noqa: E731
    won = lambda v: int(round(v))  # noqa: E731
    suppliers = []
    for s, b in sup.items():
        w = weigh.get(s, {})
        diff = w.get('w', 0) - b['t']
        suppliers.append(dict(supplier=s, t=r2(b['t']), weighT=r2(w.get('w', 0)), diffT=r2(diff), laterT=r2(w.get('later', 0)), fuelT=r2(w.get('fuel', 0)),
                              free=won(b['free']), tax=won(b['tax']), vat=won(b['vat']), invoice=won(b['tax'] + b['vat']), pay=won(b['pay']),
                              unit=won((b['free'] + b['tax']) / b['t']) if b['t'] else None, rows=b['n']))
    for s in {s for s in weigh if isinstance(s, str)} - set(sup):
        w = weigh[s]
        suppliers.append(dict(supplier=s, t=0, weighT=r2(w.get('w', 0)), diffT=r2(w.get('w', 0)), laterT=r2(w.get('later', 0)), fuelT=r2(w.get('fuel', 0)),
                              free=0, tax=0, vat=0, invoice=0, pay=0, unit=None, rows=0))
    suppliers.sort(key=lambda x: -(x['t'] + x['fuelT']))
    months = sorted({x['date'][:7] for x in rows} | {k['date'][:7] for k in ks})
    monthly = [dict(supplier=s, month=m, t=r2(b['t']), weighT=r2(weigh.get((s, m), {}).get('w', 0)), free=won(b['free']), tax=won(b['tax']),
                    vat=won(b['vat']), invoice=won(b['tax'] + b['vat']), pay=won(b['pay']), rows=b['n']) for (s, m), b in sorted(sup_m.items())]
    items = [dict(supplier=s, item=i, t=r2(b['t']), supply=won(b['free'] + b['tax']), pay=won(b['pay']), unit=won((b['free'] + b['tax']) / b['t']) if b['t'] else None)
             for (s, i), b in sorted(sup_i.items(), key=lambda kv: (kv[0][0], -kv[1]['t']))]
    by_item = collections.defaultdict(acc)
    for (m, i), b in mon_i.items():
        by_item[i]['t'] += b['t']
        by_item[i]['supply'] += b['free'] + b['tax']
        by_item[i]['pay'] += b['pay']
    item_list = sorted(by_item, key=lambda i: -by_item[i]['t'])
    how = collections.Counter(x['how'] or '장부에만 있음' for x in rows)
    weight_diff = [dict(row=x['row'], date=x['date'], supplier=x['supplier'], item=x['item'], kg=x['kg'], ticketKg=x['ticketKg'], how=x['how'],
                        ticketDate=x.get('ticketDate', ''), site=x['site'], ticketSite=x.get('ticketSite', ''))
                   for x in rows if x['how'] in ('중량 다름', '업체 이름 다름', '두 전표 합침', '하루 차이', '날짜 다름', '품목 다름')]
    gaps = collections.defaultdict(lambda: collections.Counter())
    for x in weight_diff:
        if x['how'] == '날짜 다름':
            g = gaps[x['supplier'], x['date'][:7], x['ticketDate'][:7]]
            g['n'] += 1
            g['kg'] += abs(x['kg'])
            g['site'] += x['site'] != x['ticketSite'] and bool(x['ticketSite'])
    date_moves = [dict(supplier=s, ledgerMonth=a, weighMonth=b, count=g['n'], t=round(g['kg'] / 1000, 2), siteDiff=g['site'])
                  for (s, a, b), g in sorted(gaps.items(), key=lambda kv: -kv[1]['kg'])]
    place = lambda v: re.sub(r'\s|번지', '', str(v or ''))  # noqa: E731
    gone = {(k['date'], name(k['supplier']), place(k.get('origin'))) for k in cancelled}
    only_l = [dict(row=x['row'], date=x['date'], supplier=x['supplier'], item=x['item'], kg=x['kg'], site=x['site'],
                   note='같은 날·같은 현장 계근 전표가 삭제됨(두 번 잡혔는지 확인)' if (x['date'], name(x['supplier']), place(x['site'])) in gone else '')
              for x in rows if not x['how'] and x['kg']]
    only_w = [dict(date=k['date'], supplier=k['supplier'], item=k.get('item') or '', kg=k['netG'] / 1000, site=k.get('origin') or '', ticketNo=k.get('ticketNo') or '') for k in only_t]
    total = dict(t=r2(sum(x['t'] for x in rows)), weighT=r2(sum(k['netG'] for k in ks if k.get('cat1') == '미이용' and (k['date'] <= last or k['id'] in used)) / 1e6), laterT=r2(sum(k['netG'] for k in later) / 1e6),
                 fuelT=r2(sum(k['netG'] for k in fuel) / 1e6), free=won(sum(x['free'] for x in rows)), tax=won(sum(x['tax'] for x in rows)),
                 vat=won(sum(x['vat'] for x in rows)), pay=won(sum(x['pay'] or (x['free'] + x['tax'] + x['vat']) for x in rows)), rows=len(rows))
    total['invoice'] = total['tax'] + total['vat']
    total['unit'] = won((total['free'] + total['tax']) / total['t']) if total['t'] else None
    cover = ledger.get('cover')
    cover_diff = None
    if cover and year == max(x['date'][:4] for x in ledger['rows']):
        cover_diff = dict(t=r2(cover['t'] - total['t']), pay=won(cover['pay'] - total['pay']), cover=cover)
    return dict(version=VERSION, year=year, file=ledger['file'], modified=ledger['modified'], first=first, last=last, total=total,
                match=dict(how), weightDiff=weight_diff, dateMoves=date_moves, ledgerOnly=only_l, weighOnly=only_w, laterCount=len(later),
                checks=row_checks(rows), cover=cover_diff, suppliers=suppliers, monthly=monthly, items=items, months=months,
                itemTotals=[dict(item=i, t=r2(by_item[i]['t']), supply=won(by_item[i]['supply']), pay=won(by_item[i]['pay'])) for i in item_list],
                monthItems=[dict(month=m, item=i, t=r2(b['t']), pay=won(b['pay'])) for (m, i), b in sorted(mon_i.items())])


def workbook(d):
    """엑셀: 거래처별 · 거래처·월별(계산서) · 거래처·품목별 · 월·품목별 · 확인할 점."""
    from openpyxl import Workbook
    import io
    wb = Workbook()
    head = '%s년 원재료 거래처 정산 · 장부 %s(%s) · %s ~ %s' % (d['year'], d['file'], d['modified'], d['first'], d['last'])
    sheets = [
        ('거래처별', ['거래처', '장부 입고(t)', '계근 입고(t)', '차이(t)', '마감 전 계근(t)', '연료용 계근(t)', '계산서(면세)', '세금계산서 공급가', '부가세', '세금계산서 합계', '총지급', '평균단가(원/t)', '장부 줄'],
         [[x['supplier'], x['t'], x['weighT'], x['diffT'], x['laterT'], x['fuelT'], x['free'], x['tax'], x['vat'], x['invoice'], x['pay'], x['unit'], x['rows']] for x in d['suppliers']]),
        ('거래처·월별 계산서', ['거래처', '월', '장부 입고(t)', '계근 입고(t)', '계산서(면세)', '세금계산서 공급가', '부가세', '세금계산서 합계', '총지급', '장부 줄'],
         [[x['supplier'], x['month'], x['t'], x['weighT'], x['free'], x['tax'], x['vat'], x['invoice'], x['pay'], x['rows']] for x in d['monthly']]),
        ('거래처·품목별', ['거래처', '품목', '입고(t)', '공급가', '총지급', '평균단가(원/t)'],
         [[x['supplier'], x['item'], x['t'], x['supply'], x['pay'], x['unit']] for x in d['items']]),
        ('월·품목별', ['월', '품목', '입고(t)', '총지급'], [[x['month'], x['item'], x['t'], x['pay']] for x in d['monthItems']]),
        ('확인할 점', ['구분', '장부 줄', '날짜', '거래처', '품목', '장부(kg)', '계근(kg)', '내용'],
         [['계산', x['row'], x['date'], x['supplier'], x['item'], x['t'] * 1000, None, x['why']] for x in d['checks']]
         + [['계근과 다름', x['row'], x['date'], x['supplier'], x['item'], x['kg'], x['ticketKg'],
             x['how'] + (' · 계근 날짜 ' + x['ticketDate'] if x.get('ticketDate') else '') + (' · 계근 현장 ' + x['ticketSite'] if x.get('ticketSite') and x['ticketSite'] != x['site'] else '')]
            for x in d['weightDiff']]
         + [['장부에만 있음', x['row'], x['date'], x['supplier'], x['item'], x['kg'], None, ' · '.join(filter(None, (x['site'], x['note'])))] for x in d['ledgerOnly']]
         + [['계근에만 있음', None, x['date'], x['supplier'], x['item'], None, x['kg'], x['site']] for x in d['weighOnly']]),
    ]
    first = True
    for title, cols, data in sheets:
        ws = wb.active if first else wb.create_sheet()
        first = False
        ws.title = title
        ws.append([head])
        ws.append([])
        ws.append(cols)
        for r in data:
            ws.append(r)
        for i, c in enumerate(cols, 1):
            ws.column_dimensions[ws.cell(3, i).column_letter].width = max(10, min(36, len(c) * 2 + 4))
            for row in ws.iter_rows(min_row=4, min_col=i, max_col=i):
                for cell in row:
                    if isinstance(cell.value, float):
                        cell.number_format = '#,##0.00'
                    elif isinstance(cell.value, int):
                        cell.number_format = '#,##0'
        ws.freeze_panes = 'A4'
        from openpyxl.styles import Font, PatternFill
        for cell in ws[3]:
            cell.font = Font(bold=True)
            cell.fill = PatternFill('solid', fgColor='E8F1EC')
        ws['A1'].font = Font(bold=True, size=13)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
