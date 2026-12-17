"""4.0.15: 원재료 단가 수정 확인.

- 단가 수정: 확정 단가가 지난 읽기 때와 달라진 전표(원재료팀 구매현황이 고쳐진 경우). 처음 본 날, 이전·새 단가, 근거 파일.
- 단가 변동: 같은 업체·품목·현장에서 확정 단가가 바뀐 시점(이전 전표 단가 → 새 단가).
기록은 이 PC의 계근 DB 폴더(price415.json)에만 둔다. 차량·기사 정보는 쓰지 않는다.
"""
import datetime as dt
import json
import threading

_LOCK = threading.Lock()


def _path(store):
    from . import cas331
    return cas331.location(store) / 'price415.json'


def _load(store):
    try:
        return json.loads(_path(store).read_text(encoding='utf-8'))
    except Exception:  # noqa: BLE001
        return {'seen': {}, 'changes': []}


def track(store, items):
    """확정 단가를 전표별로 기억하고, 달라진 것을 수정 목록에 남긴다."""
    with _LOCK:
        data = _load(store)
        seen = data.setdefault('seen', {})
        changes = data.setdefault('changes', [])
        now = dt.datetime.now().isoformat(timespec='seconds')
        dirty = False
        for x in items:
            if not x.get('price') or not x.get('priceSure'):
                continue
            key = str(x.get('ticketNo') or '') + '|' + str(x.get('date') or '')
            old = seen.get(key)
            if old is None or old != x['price']:
                if old is not None:
                    changes.append(dict(at=now, ticketNo=x.get('ticketNo'), date=x.get('date'), supplier=x.get('supplier'),
                                        item=x.get('item'), origin=x.get('origin'), old=old, new=x['price'],
                                        t=round((x.get('acceptG') or 0) / 1e6, 2), src=x.get('priceSrc') or ''))
                seen[key] = x['price']
                dirty = True
        if dirty:
            data['changes'] = changes[-2000:]
            p = _path(store)
            tmp = p.with_suffix('.tmp')
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
            tmp.replace(p)


def shifts(items, year=None):
    """같은 업체·품목·현장에서 확정 단가가 바뀐 시점."""
    last, out = {}, []
    for x in sorted((x for x in items if x.get('price') and x.get('priceSure')), key=lambda x: (x['date'], x.get('grossAt') or '')):
        k = (x.get('supplier'), x.get('item'), x.get('origin'))
        prev = last.get(k)
        if prev and prev['price'] != x['price'] and (not year or x['date'][:4] == str(year)):
            out.append(dict(date=x['date'], supplier=x.get('supplier'), item=x.get('item'), origin=x.get('origin'),
                            old=prev['price'], new=x['price'], since=prev['date'], ticketNo=x.get('ticketNo'),
                            src=x.get('priceSrc') or ''))
        last[k] = x
    # 같은 날 A→B→A로 오가는 것(한 현장에 단가가 둘인 구매현황 줄)은 수정이 아니라 빼고, 따로 ‘같은 날 단가 둘’로 센다
    keep, i = [], 0
    while i < len(out):
        a = out[i]
        b = out[i + 1] if i + 1 < len(out) else None
        if b and (a['supplier'], a['item'], a['origin'], a['date']) == (b['supplier'], b['item'], b['origin'], b['date']) and a['old'] == b['new'] and a['new'] == b['old']:
            i += 2
            continue
        keep.append(a)
        i += 1
    keep.reverse()
    return keep


def report(store, items, year=None):
    data = _load(store)
    ch = [c for c in data.get('changes', []) if not year or str(c.get('date') or '')[:4] == str(year)]
    ch.reverse()
    items = [x for x in items if not year or x['date'][:4] == str(year)]
    sure = [x for x in items if x.get('price') and x.get('priceSure')]
    est = [x for x in items if x.get('price') and not x.get('priceSure')]
    return dict(changes=ch[:500], shifts=shifts(items, year)[:500],
                sure=len(sure), estimate=len(est),
                estimateList=[dict(date=x['date'], ticketNo=x.get('ticketNo'), supplier=x.get('supplier'), item=x.get('item'),
                                   origin=x.get('origin'), t=round((x.get('acceptG') or 0) / 1e6, 2), price=x['price'], basis=x.get('priceBasis'),
                                   pending=bool(x.get('pricePending')))
                              for x in sorted(est, key=lambda x: x['date'], reverse=True) if not year or x['date'][:4] == str(year)][:500])


def chart(items, year=None, month=None):
    """월별(미이용·연료용 t, 금액)과 한 달 일별 입고량."""
    year = str(year or (max((x['date'][:4] for x in items), default='') or dt.date.today().year))
    ys = [x for x in items if x['date'][:4] == year]
    months = []
    for m in range(1, 13):
        k = f'{year}-{m:02d}'
        xs = [x for x in ys if x['date'][:7] == k]
        fuel = sum(x['acceptG'] for x in xs if str(x.get('cat1') or '').startswith('연료용'))
        allg = sum(x['acceptG'] for x in xs)
        months.append(dict(month=k, unusedT=round((allg - fuel) / 1e6, 2), fuelT=round(fuel / 1e6, 2), count=len(xs),
                           amount=round(sum(x.get('amount') or 0 for x in xs)),
                           sureAmount=round(sum(x.get('amount') or 0 for x in xs if x.get('priceSure')))))
    if not month:
        last = max((x['date'] for x in ys), default='')
        month = last[:7] or f'{year}-01'
    days = {}
    for x in ys:
        if x['date'][:7] == month:
            d = days.setdefault(x['date'], [0, 0, 0])
            if str(x.get('cat1') or '').startswith('연료용'):
                d[1] += x['acceptG']
            else:
                d[0] += x['acceptG']
            d[2] += 1
    daily = [dict(date=k, unusedT=round(v[0] / 1e6, 2), fuelT=round(v[1] / 1e6, 2), count=v[2]) for k, v in sorted(days.items())]
    # 날짜가 잘못 찍힌 전표(1209년·2003년 등)는 연도 목록에서 뺀다(4.0.21)
    years = sorted({x['date'][:4] for x in items if '2015' <= x['date'][:4] <= str(dt.date.today().year)}, reverse=True)
    mix = item_mix(ys)
    top = [r['item'] for r in mix if not r['item'].startswith('기타 ')][:5]
    month_mix = []
    for m in range(1, 13):
        k = f'{year}-{m:02d}'
        parts = {}
        for x in ys:
            if x['date'][:7] == k:
                it = str(x.get('item') or '').strip()
                it = it if it in top else '기타'
                parts[it] = parts.get(it, 0) + x['acceptG']
        month_mix.append(dict(month=k, parts={a: round(b / 1e6, 2) for a, b in parts.items()}))
    return dict(year=year, month=month, months=months, daily=daily, years=years,
                items=mix, monthItems=item_mix([x for x in ys if x['date'][:7] == month]), mixNames=top + ['기타'], monthMix=month_mix)


def item_mix(xs, top=8):
    """품목별 입고량·비율·단가(확정 단가 중량 가중 평균, 최근 확정 단가). 4.0.16"""
    total = sum(x['acceptG'] for x in xs) or 1
    g = {}
    for x in xs:
        k = str(x.get('item') or '품목 없음').strip() or '품목 없음'
        d = g.setdefault(k, dict(item=k, g=0, n=0, pg=0, amt=0, last=None, lastDate='', fuel=0))
        d['g'] += x['acceptG']
        d['n'] += 1
        if str(x.get('cat1') or '').startswith('연료용'):
            d['fuel'] += x['acceptG']
        if x.get('price') and x.get('priceSure'):
            d['pg'] += x['acceptG']
            d['amt'] += x['acceptG'] / 1e6 * x['price']
            if x['date'] >= d['lastDate']:
                d['last'], d['lastDate'] = x['price'], x['date']
    rows = sorted(g.values(), key=lambda d: -d['g'])
    if len(rows) > top:
        rest = rows[top:]
        rows = rows[:top] + [dict(item=f'기타 {len(rest)}개 품목', g=sum(d['g'] for d in rest), n=sum(d['n'] for d in rest),
                                  pg=sum(d['pg'] for d in rest), amt=sum(d['amt'] for d in rest), last=None, lastDate='',
                                  fuel=sum(d['fuel'] for d in rest))]
    return [dict(item=d['item'], t=round(d['g'] / 1e6, 2), share=round(d['g'] / total * 100, 1), count=d['n'],
                 fuel=d['fuel'] > d['g'] / 2,
                 avgPrice=round(d['amt'] / (d['pg'] / 1e6)) if d['pg'] else None,
                 lastPrice=d['last'], lastDate=d['lastDate'], pricedShare=round(d['pg'] / d['g'] * 100, 1) if d['g'] else 0)
            for d in rows]
