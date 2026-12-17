"""4.0.12 제품 출고 — 카스 계근 DB 출고 표(P_list_ScaleOk) + 납품처별 출하·판매대장 엑셀.

밍굴 12-16 17:11 "제품실적은 현재 에코에너지원 다 들어간걸로 해야돼" · "이것도 일단 db받아서 진행할거야".
- 출고량은 공장 계근(카스 출고 표)의 실중량(FinalWeight)으로 센다. 명의(포레스트·알디엠·이맥스 등)와 상관없이 에코에너지원 실적.
- 판매 금액은 판매대장(공급가, 부가세 제외)에서. 판매대장에 아직 없는 달은 그 납품처의 마지막 기재단가 × 출고량으로 '반영 전' 추정.
- 카스 원본은 읽기만 한다(cas_db405 사본). 차량·기사 열은 처음부터 읽지 않는다.
"""
import datetime as dt
import json
import os
import re
import threading
from contextlib import closing
from pathlib import Path

from . import cas_db405 as db

KEY = '판매대장폴더'
CUSTOMER = {'남동발전': '한국남동발전', '한국남동발전': '한국남동발전', 'sgc에너지': 'SGC에너지', 'sgc': 'SGC에너지',
            '한화에너지': '한화에너지'}
_LOCK = threading.Lock()
_CACHE = {}


def canon(name):
    s = re.sub(r'\(주\)|㈜|주식회사|\(.*?\)|\s+', '', str(name or '')).lower()
    for k, v in CUSTOMER.items():
        if s.startswith(k.lower()):
            return v
    return re.sub(r'\(주\)|㈜|주식회사|\s+', '', str(name or '')).strip() or '(빈칸)'


# ---------------------------------------------------------------- 출고 전표
def _ticket(r):
    """출고 한 줄 → (전표 dict 또는 None, 사유). 사유: cancelled · weighing · test · not_product · bad_weight."""
    mark = str(r.get('DMark') or '').strip().upper()
    if mark not in ('', '0', 'N', 'I', 'U'):
        return None, 'cancelled'
    cust, item, area = (str(r.get(k) or '').strip() for k in ('CustomNm', 'GoodNm', 'AreaNm'))
    try:
        day = db._day(r.get('Scale_2_Date') or r.get('Scale_1_Date'))
        if day < '2000-01-01' and r.get('Scale_1_Date'):
            day = db._day(r.get('Scale_1_Date'))
        out_at = db._clock(r.get('Scale_2_Time'))
        in_at = db._clock(r.get('Scale_1_Time'))
    except (ValueError, TypeError):
        return None, 'weighing'
    if not cust or re.fullmatch(r'\d+', cust) or re.fullmatch(r'\d+', item):
        return None, 'test'
    if not re.search(r'펠릿|펠렛|칩', item):
        return None, 'not_product'
    try:
        g = db._grams(r.get('FinalWeight') if r.get('FinalWeight') not in (None, '') else r.get('RealWeight'))
    except Exception:  # noqa: BLE001
        return None, 'bad_weight'
    if g <= 0:
        return None, 'bad_weight'
    a, b = (db._num(r.get(f'Scale_{n}_Weight')) for n in (1, 2))
    unreg = '미등록' in cust
    return dict(id='p-' + str(r.get('SKey')), ticketNo=str(r.get('SKey')), date=day, inAt=in_at, outAt=out_at,
                customer=canon(cust), rawCustomer=cust, area=area or '(빈칸)', item=item, grams=g,
                emptyKg=db._kg(min(a, b)) if a is not None and b is not None else None,
                loadedKg=db._kg(max(a, b)) if a is not None and b is not None else None,
                netKg=db._kg(g), unregistered=unreg), ''


WHY = {'cancelled': '카스에서 삭제', 'weighing': '2차 계근 전(출고 중)', 'test': '시험 입력·납품처 없음', 'not_product': '제품 아님(고철 등)',
       'bad_weight': '실중량 없음'}


def view(store):
    """출고 표 전체 → 정상·제외. 바뀔 때만 다시 만든다."""
    path = db._path(store)
    if not path.is_file():
        return None
    with closing(db._open(store)) as con:
        key = tuple(con.execute("SELECT COUNT(*), MAX(skey), MAX(seen) FROM rows WHERE kind='P'").fetchone())
        hit = _CACHE.get(str(path))
        if hit and hit[0] == key:
            return hit[1]
        ok, other = [], []
        for (payload,) in con.execute("SELECT payload FROM rows WHERE kind='P' ORDER BY skey"):
            r = json.loads(payload)
            t, why = _ticket(r)
            if t:
                ok.append(t)
            else:
                d = ''
                try:
                    d = db._day(r.get('Scale_2_Date') or r.get('Scale_1_Date'))
                except (ValueError, TypeError):
                    pass
                other.append(dict(id='p-' + str(r.get('SKey')), ticketNo=str(r.get('SKey')), date=d, why=why, reason=WHY[why],
                                  customer=str(r.get('CustomNm') or ''), item=str(r.get('GoodNm') or ''), area=str(r.get('AreaNm') or '')))
    # 미등록차량: 같은 하차지의 가장 많은 납품처로 본다(무이 판단, 표시는 '미등록 → 추정')
    by_area = {}
    for t in ok:
        if not t['unregistered']:
            by_area.setdefault(t['area'], {}).setdefault(t['customer'], 0)
            by_area[t['area']][t['customer']] += 1
    for t in ok:
        if t['unregistered']:
            c = by_area.get(t['area'])
            if c:
                t['customer'] = max(c, key=c.get)
                t['customerNote'] = '미등록 차량 · 하차지로 납품처 추정'
    data = dict(ok=ok, other=other)
    _CACHE[str(path)] = (key, data)
    return data


# ---------------------------------------------------------------- 판매대장
def default_folders():
    home = Path.home()
    out = []
    for desk in (home / 'OneDrive' / 'Desktop', home / 'Desktop', home / 'OneDrive' / '바탕 화면'):
        for rel in ('1.에코에너지원 자료/제품 출하판매대장', '3.에코에너지원 보고'):
            p = desk / rel
            if p.is_dir():
                out.append(p)
    return out


def folders():
    extra = []
    try:
        from . import library
        extra = [Path(str(x).strip()) for x in (library.load_settings().get(KEY) or []) if str(x).strip()]
    except Exception:  # noqa: BLE001
        extra = []
    seen, res = set(), []
    for p in default_folders() + extra:
        k = os.path.normcase(os.path.abspath(str(p)))
        if k not in seen and Path(p).is_dir():
            seen.add(k)
            res.append(Path(p))
    return res


def _ledger_files():
    out = []
    for f in folders():
        deep = f.name == '제품 출하판매대장' or f not in default_folders()
        for p in (f.rglob('*.xlsx') if deep else f.glob('*.xlsx')):
            if p.name.startswith('~$'):
                continue
            if deep or re.search(r'판매대장|출하.*판매', p.name):
                out.append(p)
    return out


def _n(v):
    try:
        s = str(v).replace(',', '').strip()
        return float(s) if s not in ('', 'None', '-') else None
    except ValueError:
        return None


def read_ledger(path):
    """'판매내역' 시트(머리줄: 납품처·출하수량(톤)·공급가액) → 줄 목록. 개인 정보 열은 없다."""
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    rows = []
    try:
        year = None
        m = re.search(r'(20\d{2})', Path(path).name)
        if m:
            year = m[1]
        for ws in wb.worksheets:
            grid = list(ws.iter_rows(values_only=True))
            hi = None
            for i, r in enumerate(grid[:12]):
                cells = [re.sub(r'\s+', '', str(c or '')) for c in r]
                if any(c == '납품처' for c in cells) and any(c.startswith('출하수량') for c in cells) and any(c.startswith('공급가액') for c in cells):
                    hi = i
                    break
            if hi is None:
                continue
            head = [re.sub(r'\s+', '', str(c or '')) for c in grid[hi]]
            col = lambda *names: next((j for j, c in enumerate(head) if any(c.startswith(n) for n in names)), None)
            C = dict(no=col('관리번호'), cust=col('납품처'), supplier=col('공급자'), period=col('납품기간'), issued=col('발행일'),
                     doc=col('계약·증빙번호', '계약'), d1=col('1차유통'), d2=col('2차유통'), t=col('출하수량'), u=col('기재단가', '단가'),
                     amt=col('공급가액'), vat=col('부가세'), tot=col('합계'), note=col('비고'))
            for r in grid[hi + 1:]:
                g = lambda k: r[C[k]] if C[k] is not None and C[k] < len(r) else None
                cust = str(g('cust') or '').strip()
                amt = _n(g('amt'))
                if not cust or amt is None or '합계' in cust:
                    continue
                period = str(g('period') or '')
                pm = re.findall(r'(\d{1,2})\.(\d{1,2})', period)
                issued = g('issued')
                iss = issued.date().isoformat() if hasattr(issued, 'date') else str(issued or '')[:10]
                y = year or iss[:4]
                month = f'{y}-{int(pm[-1][0]):02d}' if pm and y else iss[:7]
                doc = str(g('doc') or '').strip()
                code = re.match(r'\s*([A-Z]{1,3}\d{1,3})', doc)
                rows.append(dict(customer=canon(cust), rawCustomer=cust, supplier=str(g('supplier') or '').strip(), period=period, month=month,
                                 issued=iss, doc=doc, contract=code[1] if code else '', d1=str(g('d1') or '').strip(), d2=str(g('d2') or '').strip(),
                                 tons=_n(g('t')), price=_n(g('u')), amount=amt, vat=_n(g('vat')), total=_n(g('tot')),
                                 note=str(g('note') or '').strip(), quality=_n(g('t')) is None, file=Path(path).name, sheet=ws.title))
    finally:
        wb.close()
    return rows


def ledger(store):
    """판매대장 줄(바뀐 파일만 다시 읽음). 같은 내용 파일이 여럿이면 가장 최근 파일 하나만 쓴다."""
    with _LOCK:
        files = []
        for p in _ledger_files():
            try:
                st = p.stat()
            except OSError:
                continue
            files.append((st.st_mtime, st.st_size, p))
        files.sort(reverse=True)
        key = tuple((str(p), m, s) for m, s, p in files)
        hit = _CACHE.get('ledger')
        if hit and hit[0] == key:
            return hit[1]
        rows, used, errors = [], [], []
        for m, s, p in files:
            try:
                got = read_ledger(p)
            except Exception as e:  # noqa: BLE001
                errors.append(dict(file=p.name, err=type(e).__name__))
                continue
            if got:
                rows = got                                 # 가장 최근에 고친 판매대장 하나
                used.append(dict(file=p.name, folder=p.parent.name, rows=len(got), at=dt.datetime.fromtimestamp(m).strftime('%Y-%m-%d %H:%M')))
                break
        out = dict(rows=rows, used=used, errors=errors, folders=[str(f) for f in folders()])
        _CACHE['ledger'] = (key, out)
        return out


# ---------------------------------------------------------------- 묶음 계산
def _now():
    return db._now()


def _sum(items):
    return dict(count=len(items), grams=sum(t['grams'] for t in items))


def summary(store, year=None):
    v = view(store)
    if not v:
        return None
    now = _now().date()
    today, yday = now.isoformat(), (now - dt.timedelta(days=1)).isoformat()
    year = str(year or now.year)
    month0 = today[:8] + '01'
    ok = v['ok']
    years = sorted({t['date'][:4] for t in ok if '2015' <= t['date'][:4] <= str(now.year)}, reverse=True)
    yt = [t for t in ok if t['date'][:4] == year]
    led = ledger(store)
    lrows = [r for r in led['rows'] if r['month'][:4] == year]
    # 납품처·월 단위: 계근 출고 vs 판매대장
    cust = {}
    for t in yt:
        c = cust.setdefault(t['customer'], dict(customer=t['customer'], count=0, grams=0, months=[0] * 12, counts=[0] * 12, areas=set(),
                                                 first=t['date'], last=t['date'], unregistered=0))
        m = int(t['date'][5:7]) - 1
        c['count'] += 1
        c['grams'] += t['grams']
        c['months'][m] += t['grams']
        c['counts'][m] += 1
        c['areas'].add(t['area'])
        c['first'], c['last'] = min(c['first'], t['date']), max(c['last'], t['date'])
        c['unregistered'] += 1 if t.get('customerNote') else 0
    sale = {}
    for r in lrows:
        s = sale.setdefault(r['customer'], dict(tons=0.0, amount=0.0, months=[None] * 12, prices=[], suppliers=set(), contracts={}))
        m = int(r['month'][5:7]) - 1
        mm = s['months'][m] or dict(tons=0.0, amount=0.0, docs=[])
        mm['tons'] += r['tons'] or 0
        mm['amount'] += r['amount'] or 0
        mm['docs'].append(r['doc'] or r['issued'])
        s['months'][m] = mm
        s['tons'] += r['tons'] or 0
        s['amount'] += r['amount'] or 0
        if r['price'] and r['tons']:
            s['prices'].append((r['month'], r['price']))
        if r['supplier']:
            s['suppliers'].add(r['supplier'])
        if r['contract']:
            k = s['contracts'].setdefault(r['contract'], dict(contract=r['contract'], supplier=r['supplier'], tons=0.0, amount=0.0, months=set()))
            k['tons'] += r['tons'] or 0
            k['amount'] += r['amount'] or 0
            k['months'].add(r['month'])
    rows = []
    est_total = 0
    for name in sorted(set(cust) | set(sale), key=lambda n: -(cust.get(n, {}).get('grams', 0))):
        c = cust.get(name) or dict(customer=name, count=0, grams=0, months=[0] * 12, counts=[0] * 12, areas=set(), first='', last='', unregistered=0)
        s = sale.get(name) or dict(tons=0.0, amount=0.0, months=[None] * 12, prices=[], suppliers=set(), contracts={})
        last_price = sorted(s['prices'])[-1][1] if s['prices'] else None
        months = []
        est = 0
        for i in range(12):
            g, sm = c['months'][i], s['months'][i]
            e = None
            if g and not sm and last_price:
                e = round(g / 1e6 * last_price)
                est += e
            months.append(dict(month=f'{year}-{i + 1:02d}', grams=g, count=c['counts'][i], saleT=sm['tons'] if sm else None,
                               amount=round(sm['amount']) if sm else None, docs=sm['docs'] if sm else [], estimate=e))
        est_total += est
        rows.append(dict(customer=name, count=c['count'], grams=c['grams'], areas=sorted(c['areas']), first=c['first'], last=c['last'],
                         unregistered=c['unregistered'], saleT=round(s['tons'], 2), amount=round(s['amount']), estimate=est,
                         avgPrice=round(s['amount'] / s['tons']) if s['tons'] else None, lastPrice=last_price,
                         suppliers=sorted(s['suppliers']), months=months,
                         contracts=[dict(k, tons=round(k['tons'], 2), amount=round(k['amount']), months=sorted(k['months'])) for k in s['contracts'].values()]))
    mt = [t for t in ok if month0 <= t['date'] <= today]
    tiles = dict(year=year, yearT=_sum(yt), month=_sum(mt), today=_sum([t for t in ok if t['date'] == today]),
                 yesterday=_sum([t for t in ok if t['date'] == yday]), todayDate=today, yesterdayDate=yday, month0=month0,
                 saleAmount=round(sum(r['amount'] or 0 for r in lrows)), saleT=round(sum(r['tons'] or 0 for r in lrows), 2),
                 estimate=est_total, lastTicket=max((t['date'] + ' ' + t['outAt'] for t in ok), default=''),
                 weighing=sum(1 for o in v['other'] if o['why'] == 'weighing' and o['date'] >= yday),
                 checks=sum(1 for o in v['other'] if o['why'] in ('test', 'not_product', 'bad_weight') and o['date'][:4] == year)
                 + sum(1 for t in yt if t.get('customerNote')))
    return dict(tiles=tiles, years=years, customers=rows, ledger=dict(used=led['used'], errors=led['errors'], folders=led['folders'],
                                                                     rows=lrows))


def daily(store, month):
    """한 달 일별 · 납품처별 출고량과 대수(발전소 입고 대수와 대조용)."""
    v = view(store) or dict(ok=[])
    days = {}
    names = set()
    for t in v['ok']:
        if t['date'][:7] != month:
            continue
        d = days.setdefault(t['date'], {})
        x = d.setdefault(t['customer'], [0, 0])
        x[0] += t['grams']
        x[1] += 1
        names.add(t['customer'])
    names = sorted(names)
    return dict(month=month, customers=names, days=[dict(date=k, cells={n: dict(grams=days[k][n][0], count=days[k][n][1]) for n in days[k]})
                                                   for k in sorted(days)])


def search(store, date_from=None, date_to=None, customer=None, q=None, limit=2000):
    v = view(store) or dict(ok=[])
    q = (q or '').strip()
    items = [t for t in v['ok'] if (not date_from or t['date'] >= date_from) and (not date_to or t['date'] <= date_to)
             and (not customer or t['customer'] == customer)
             and (not q or any(q in str(t.get(k) or '') for k in ('ticketNo', 'customer', 'rawCustomer', 'area', 'item')))]
    items.sort(key=lambda t: (t['date'], t['outAt']), reverse=True)
    return dict(items=items[:limit], total=dict(count=len(items), grams=sum(t['grams'] for t in items)))


def checks(store, year=None):
    v = view(store) or dict(ok=[], other=[])
    now = _now().date()
    yday = (now - dt.timedelta(days=1)).isoformat()
    year = str(year or now.year)
    rows = [dict(o, kind='출고 중' if o['why'] == 'weighing' and o['date'] >= yday else '미완료' if o['why'] == 'weighing' else '제외')
            for o in v['other'] if o['why'] != 'cancelled' and (o['date'] or '')[:4] == year]
    rows += [dict(id=t['id'], ticketNo=t['ticketNo'], date=t['date'], why='unregistered', reason=t['customerNote'], customer=t['rawCustomer'] + ' → ' + t['customer'],
                  item=t['item'], area=t['area'], kind='확인') for t in v['ok'] if t.get('customerNote') and t['date'][:4] == year]
    rows.sort(key=lambda r: r['date'] or '', reverse=True)
    return dict(items=rows, cancelled=sum(1 for o in v['other'] if o['why'] == 'cancelled'))


def workbook(store, year=None):
    """엑셀: 납품처별 · 월별 대조 · 출고 전표 · 판매대장."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    s = summary(store, year) or dict(customers=[], ledger=dict(rows=[]), tiles=dict(year=str(year or '')))
    wb = Workbook()
    ws = wb.active
    ws.title = '납품처별'
    ws.append([f"에코에너지원 제품 출고 {s['tiles'].get('year')}년 · 공장 출고 계근(잠정) + 판매대장(공급가, 부가세 제외)"])
    ws['A1'].font = Font(bold=True)
    ws.append(['납품처', '출고 대수', '계근 출고(t)', '판매대장 수량(t)', '판매 공급가(원)', '평균 판매단가(원/t)', '반영 전 추정(원)', '명의(공급자)', '하차지'])
    for r in s['customers']:
        ws.append([r['customer'], r['count'], round(r['grams'] / 1e6, 2), r['saleT'], r['amount'], r['avgPrice'], r['estimate'], ', '.join(r['suppliers']), ', '.join(r['areas'])])
    ws = wb.create_sheet('월별 대조')
    ws.append(['납품처', '월', '출고 대수', '계근 출고(t)', '판매대장 수량(t)', '차이(t)', '판매 공급가(원)', '반영 전 추정(원)', '증빙'])
    for r in s['customers']:
        for m in r['months']:
            if m['grams'] or m['saleT'] or m['amount']:
                ws.append([r['customer'], m['month'], m['count'], round(m['grams'] / 1e6, 2), m['saleT'],
                           round(m['grams'] / 1e6 - m['saleT'], 2) if m['saleT'] is not None else None, m['amount'], m['estimate'], ', '.join(m['docs'])])
    ws = wb.create_sheet('출고 전표')
    ws.append(['출고일', '전표', '1차 시각', '2차 시각', '납품처', '계근표 납품처', '하차지', '품목', '실중량(kg)'])
    y = s['tiles'].get('year')
    for t in search(store, f'{y}-01-01' if y else None, f'{y}-12-31' if y else None, limit=10 ** 6)['items']:
        ws.append([t['date'], int(t['ticketNo']), t['inAt'], t['outAt'], t['customer'], t['rawCustomer'], t['area'], t['item'], t['grams'] / 1000])
    ws = wb.create_sheet('판매대장')
    ws.append(['납품처', '명의(공급자)', '납품기간', '월', '발행일', '계약·증빙번호', '1차 유통', '2차 유통', '수량(t)', '기재단가', '공급가액', '부가세', '합계', '비고'])
    for r in s['ledger']['rows']:
        ws.append([r['rawCustomer'], r['supplier'], r['period'], r['month'], r['issued'], r['doc'], r['d1'], r['d2'], r['tons'], r['price'], r['amount'], r['vat'], r['total'], r['note']])
    import io
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()
