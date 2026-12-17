"""4.0.19: 계약·기성·수금 화면에 판매대장(납품처별 출하판매대장 '판매내역')을 계약별로 묶어 보여 준다.

계약 번호는 '계약·증빙번호' 열의 SP01-02 같은 번호, 없으면 납품처·공급자 명의로 묶는다.
수금(입금)은 판매대장에 없으므로 청구(기성) 기준만 낸다. 읽기만 한다.
"""
import re


def contracts(store, year=None):
    from . import product412
    led = product412.ledger(store)
    rows = [r for r in led.get('rows') or [] if not year or str(r.get('month') or r.get('issued') or '')[:4] == str(year)]
    groups = {}
    for r in rows:
        m = re.search(r'([A-Z]{1,3}\d{1,3}-\d{1,3})', r.get('doc') or '')
        code = m[1] if m else ''
        key = code or f"{r['customer']}·{r.get('supplier') or ''}"
        g = groups.setdefault(key, dict(key=key, code=code or '번호 없는 판매 계약', customer=r['customer'], supplier=r.get('supplier') or '',
                                        d1=r.get('d1') or '', d2=r.get('d2') or '', bills=[]))
        g['bills'].append(dict(month=r.get('month'), period=r.get('period'), issued=r.get('issued'), doc=r.get('doc'),
                               tons=r.get('tons'), price=r.get('price'), amount=r.get('amount'), vat=r.get('vat'),
                               total=r.get('total'), note=r.get('note') or ('품질 정산' if r.get('quality') else '')))
    out = []
    for g in groups.values():
        b = sorted(g['bills'], key=lambda x: (x['issued'] or '', x['month'] or ''))
        t = sum(x['tons'] or 0 for x in b)
        amt = sum(x['amount'] or 0 for x in b)
        out.append(dict(g, bills=b, count=len(b), tons=round(t, 2), amount=round(amt), vat=round(sum(x['vat'] or 0 for x in b)),
                        total=round(sum(x['total'] or 0 for x in b)), first=b[0]['month'] if b else '', last=b[-1]['month'] if b else '',
                        avgPrice=round(amt / t) if t else None))
    out.sort(key=lambda g: (g['customer'], g['code']))
    tot = dict(tons=round(sum(g['tons'] for g in out), 2), amount=sum(g['amount'] for g in out), total=sum(g['total'] for g in out),
               bills=sum(g['count'] for g in out), contracts=len(out))
    return dict(contracts=out, total=tot, used=led.get('used') or [], folders=led.get('folders') or [])
