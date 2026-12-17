"""4.0.20: 회사 수금계획 월별 예상 수금액을 거래처별·품목별로 나눠 보여 주기 위한 읽기 전용 집계.
cash332.snapshot과 같은 자료(수동 계획 + 가져온 계획)를 읽고, 아무것도 쓰지 않는다."""
from contextlib import closing

from . import cash332


def year(store, y):
    y = str(y or '')[:4]
    if not (len(y) == 4 and y.isdigit()):
        import datetime as dt
        y = str(dt.date.today().year)
    first = y + '-01'
    personal = []
    conn = cash332._readonly_db(store)
    if conn is not None:
        with closing(conn), conn:
            conn.execute('PRAGMA query_only=ON')
            conn.execute('BEGIN')
            personal = cash332._read(conn, first, True)
    rows = cash332.sources.merge(store, personal, first)[0]
    months = []
    comp_tot = {}
    item_tot = {}
    for n in range(1, 13):
        key = f'{y}-{n:02}'
        rs = [r for r in rows if r['month'] == key]
        byc, byi = {}, {}
        for r in rs:
            c = (r.get('company') or '기타').strip() or '기타'
            i = (r.get('item') or '기타').strip() or '기타'
            v = int(r.get('expected') or 0)
            byc[c] = byc.get(c, 0) + v
            byi[i] = byi.get(i, 0) + v
            comp_tot[c] = comp_tot.get(c, 0) + v
            item_tot[i] = item_tot.get(i, 0) + v
        months.append(dict(month=key, count=len(rs), expected=sum(byc.values()),
                           companies=byc, items=byi,
                           dated=sum(1 for r in rs if r.get('due')),
                           conditional=sum(1 for r in rs if r.get('conditional'))))
    order = sorted(comp_tot, key=lambda k: -comp_tot[k])
    return dict(year=y, months=months, companies=[dict(name=k, expected=comp_tot[k]) for k in order],
                items=[dict(name=k, expected=v) for k, v in sorted(item_tot.items(), key=lambda kv: -kv[1])],
                total=sum(comp_tot.values()))
