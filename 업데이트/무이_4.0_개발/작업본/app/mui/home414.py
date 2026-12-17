"""4.0.14 홈 화면: 계근 자료로 오늘·이번 달·올해 입고/출고, 최근 계근, 자동화 현황 한눈에.

밍굴 12-16 21:06: 홈 맨 위 검은 줄을 라이트 색에 맞추고, 원재료 입고·제품 출고를 계근 자료로 자동화,
자동화를 여러 갈래로 한눈에 보게. 원장(파일 입고)이 비어 있어 '확정 입고 0건 · 제품 재고 0t'만 보이던 것을 고친다.
"""
import datetime as dt

from . import cas_db405 as db


def _sum(rows, key='acceptG'):
    return dict(count=len(rows), grams=sum(x[key] for x in rows),
                amount=sum(x.get('amount') or 0 for x in rows if x.get('price')))


def weigh(store, today=None):
    """원재료 입고·제품 출고 요약(계근 자료). 계근 자료를 읽은 적이 없으면 None."""
    v = db.view(store)
    if not v:
        return None
    today = today or dt.date.today().isoformat()
    m0, y0 = today[:7] + '-01', today[:4] + '-01-01'
    ok = [x for x in v['ok'] if x['date'] <= today]
    last = max((x['date'] for x in ok), default='')
    out = dict(today=today, lastDay=last,
               inToday=_sum([x for x in ok if x['date'] == today]),
               inLast=_sum([x for x in ok if x['date'] == last]),
               inMonth=_sum([x for x in ok if x['date'] >= m0]),
               inYear=_sum([x for x in ok if x['date'] >= y0]))
    out['inYear']['woodG'] = sum(x['acceptG'] for x in ok if x['date'] >= y0 and (x.get('cat1') or '') == '미이용')
    recent = [dict(kind='입고', at=x.get('tareAt') or x['date'], who=x['supplier'], site=x.get('origin') or '', item=x.get('item') or '',
                   grams=x['acceptG'], price=x.get('price')) for x in ok[-400:]]
    try:
        from . import product412
        pv = product412.view(store)
    except Exception:  # noqa: BLE001  출고를 못 읽어도 입고는 보여 준다
        pv = None
    if pv:
        po = [t for t in pv['ok'] if t['date'] <= today]
        out['outToday'] = _sum([t for t in po if t['date'] == today], 'grams')
        out['outMonth'] = _sum([t for t in po if t['date'] >= m0], 'grams')
        out['outYear'] = _sum([t for t in po if t['date'] >= y0], 'grams')
        recent += [dict(kind='출고', at=f"{t['date']} {t['outAt']}", who=t['customer'], site=t['area'], item=t['item'], grams=t['grams'])
                   for t in po[-400:]]
    recent.sort(key=lambda r: r['at'], reverse=True)
    out['recent'] = recent[:8]
    hc = db.hold_counts(v)
    out['holds'] = dict(check=hc.get('holds', 0), weighing=hc.get('holdsWeighing', 0))
    ys = [x for x in ok if x['date'] >= y0]
    priced = [x for x in ys if x.get('price')]
    out['price'] = dict(pricedPct=round(sum(x['acceptG'] for x in priced) * 100 / max(1, sum(x['acceptG'] for x in ys)), 1),
                        sure=sum(1 for x in priced if x.get('priceSure')), pending=sum(1 for x in priced if x.get('pricePending')),
                        estimate=sum(1 for x in priced if not x.get('priceSure') and not x.get('pricePending')),
                        none=sum(1 for x in ys if not x.get('price') and not str(x.get('cat1') or '').startswith('연료용')),
                        fuel=sum(1 for x in ys if not x.get('price') and str(x.get('cat1') or '').startswith('연료용')))
    return out


def _ago(at, now):
    try:
        t = dt.datetime.fromisoformat(str(at)[:19])
    except ValueError:
        return ''
    s = int((now - t).total_seconds())
    if s < 0:
        return ''
    if s < 120:
        return '방금'
    if s < 3600:
        return f'{s // 60}분 전'
    if s < 86400:
        return f'{s // 3600}시간 전'
    return f'{s // 86400}일 전'


def auto(store, w=None, drafts=None, now=None):
    """자동화 현황 줄(무엇이 자동으로 돌고, 사람이 할 일은 무엇인지). level: ok · warn · todo · off."""
    now = now or dt.datetime.now()
    rows = []
    st = db.status(store)
    if not st.get('configured'):
        rows.append(dict(key='weigh', go='intake', title='계근 입고·출고 읽기', level='off', state='연결 전', note='카스 연결 도구를 먼저 실행하세요.'))
    else:
        bad = st.get('state') == '읽기 실패'
        rows.append(dict(key='weigh', go='intake', title='계근 입고·출고 읽기', level='warn' if bad else 'ok',
                         state='읽기 실패' if bad else '1분마다 자동',
                         note=(st.get('message') or '') if bad else f"마지막 읽기 {_ago(st.get('lastAt'), now) or st.get('lastAt') or '-'}"))
    if w:
        p = w['price']
        rows.append(dict(key='price', go='intake', tab='prices', title='단가·금액 붙이기', level='todo' if p['fuel'] or p['none'] else 'ok',
                         state=f"올해 {p['pricedPct']}% 반영",
                         note=f"확정 {p['sure']:,} · 추정 {p['estimate']:,} · 구매현황 반영 전 {p['pending']:,}"
                              + (f" · 연료용 단가 없음 {p['fuel']:,}" if p['fuel'] else '') + (f" · 단가 없음 {p['none']:,}" if p['none'] else '')))
        h = w['holds']
        rows.append(dict(key='holds', go='intake', tab='holds', title='계근 보류 확인', level='todo' if h['check'] else 'ok',
                         state=f"확인 필요 {h['check']:,}건" if h['check'] else '확인할 것 없음',
                         note=f"계근 중 {h['weighing']:,}건은 2차 계근 뒤 자동 반영"))
        if 'outYear' in w:
            rows.append(dict(key='out', go='prod', title='제품 출고 집계', level='ok', state='1분마다 자동',
                             note=f"오늘 {w['outToday']['count']}대 · 이번 달 {w['outMonth']['grams'] / 1e6:,.2f} t"))
    try:
        from . import product412
        L = product412.ledger(store)
        used = (L or {}).get('used') or []
        name = used[0]['file'] + ' · ' + used[0].get('at', '') if used else ''
        rows.append(dict(key='ledger', go='prod', title='판매대장 반영', level='ok' if L and L.get('rows') else 'todo',
                         state=f"{len(L['rows'])}줄 반영" if L and L.get('rows') else '파일 없음', note=(f'새 파일 자동 읽기 · {name}' if name else "바탕화면 '1.에코에너지원 자료\\제품 출하판매대장'에 넣으면 자동 반영")))
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import report413
        pr = report413.production()
        mon = max((m for m, v in ((pr or {}).get('rows', {}).get('월생산량') or {}).items() if v), default=None)
        rows.append(dict(key='production', go='intake', title='생산량(생산현황 엑셀)', level='ok' if pr else 'todo',
                         state=f'{mon}월까지 반영' if mon else '파일 없음',
                         note=(f"{pr['name']} · 보고서 엑셀 월별 현황에 들어감" if pr else "'1.에코에너지원 자료\\생산현황'에 생산현황 엑셀을 넣으면 자동 반영")))
    except Exception:  # noqa: BLE001
        pass
    if drafts:
        rows += draft_rows(drafts)
    return rows


READY = ('seal', 'file', 'pdf', 'done')
STAGES = {'check': '수량 대조', 'qty': '수량표 미완성', 'read': '읽지 못한 파일', 'blank': '빈칸 남음', 'error': '작성 실패', 'working': '작성 중', 'old': '다시 작성 대기'}


def draft_rows(d):
    """자동작성(수집신고·증명) 보드 → 줄. 단계는 progress404(제출 준비 완료 · 빈칸 · 수량 대조 …)."""
    out = []
    rows = (d.get('board') or {}).get('rows') or []
    for mode, title in (('collect', '수집신고 자동작성'), ('cert', '증명신청 자동작성')):
        mine = [r for r in rows if r.get('mode') == mode]
        done = sum(1 for r in mine if r.get('stage') in READY)
        need = [r for r in mine if r.get('stage') not in READY]
        kinds = {}
        for r in need:
            k = STAGES.get(r.get('stage')) or r.get('label') or '확인 필요'
            kinds[k] = kinds.get(k, 0) + 1
        out.append(dict(key=mode, go='automation', title=title, level='todo' if need else 'ok',
                        state=f'현장 {len(mine)}곳 · 제출 준비 완료 {done}곳' if mine else '자동 폴더 대기',
                        note=(' · '.join(f'{k} {v}곳' for k, v in sorted(kinds.items(), key=lambda kv: -kv[1])[:4]) if need
                              else '자동 폴더에 현장 폴더를 넣으면 1분 안에 작성')))
    return out
