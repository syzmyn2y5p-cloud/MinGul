"""미이용 증명 자동 집계: 계근 입고를 수집허가와 현장 지번으로 연결해 허가별 누적·남은 양을 낸다(4.0.23).

- 입고: 계근 정상 전표 가운데 구분이 ‘미이용’인 것(감량을 뺀 실중량, 잠정). 허가·발급: 증명 잔량 화면과 같은 장부.
- 리·동 이름과 ‘산’ 여부, 본번·부번이 모두 같아야 같은 현장이다. 산34-1과 산34는 다른 현장으로 둔다.
- 같은 지번의 허가가 여럿이면 업체 이름이 맞는 것 → 그 전표 입고일에 이미 나 있던 허가 가운데 가장 최근 것에 넣는다(4.0.25).
  입고일보다 늦은 허가에는 넣지 않고, 소반이 다른 허가만 있으면 넣지 않는다. 조회 기간을 바꿔도 전표의 허가는 같다.
  전표 하나는 한 허가에만 들어간다.
- 연결하지 못한 입고는 따로 보여 주며 어느 허가에도 더하지 않는다. 결과는 보기용이고 원래 장부는 바꾸지 않는다.
"""
import io
import re

from . import parcel

LOW = 0.10                     # 남은 양이 허가량의 10% 밑이면 알림
MAX = 1.3                      # 증명신청 화면의 ‘허가수량 × 1.3’ 기준과 같다
_CORP = re.compile(r'㈜|\(주\)|\(유\)|주식회사|유한회사|농업회사법인|\s')


def _name(v):
    return _CORP.sub('', str(v or ''))


def same_company(a, b):
    """‘지멧(장원목재)’처럼 두 이름이 같이 적힌 경우도 같은 업체로 본다. 어느 쪽이 비어 있으면 None."""
    a, b = _name(a), _name(b)
    if not a or not b:
        return None
    return a in b or b in a


def lots(text):
    """글에서 지번들 → [(시군, 리·동, 산, 본번, 부번)]. 뒤에 이어 적은 지번(산36,산37)도 같은 리로 본다."""
    out = []
    for p in parcel.find_all(str(text or '')):
        # 붙여 쓴 주소(전북장수군장계면금덕리)는 앞의 시·군·면 이름을 떼고 리 이름만 남긴다
        ri = re.sub(r'^.*(?:시|군|구|읍|면)(?=[가-힣0-9]{2,}(?:리|동|가)$)', '', p.ri)
        sigun = re.sub(r'^(?:' + '|'.join(sorted(parcel.PROVINCES, key=len, reverse=True)) + ')', '', p.sigun or '')
        out.append((sigun, ri, p.san, p.main, p.sub))
        for lot in p.extra_lots:
            m = re.fullmatch(r'(산)?(\d+)(?:-(\d+))?', lot)
            if m:
                out.append((sigun, ri, bool(m[1]), int(m[2]), int(m[3] or 0)))
    return list(dict.fromkeys(out))


def area(text):
    """지번 없는 현장(‘광주 북구 문흥동 외 8동’)은 시·도를 뗀 이름 전체로 비교한다."""
    from . import balance_source
    v = re.sub(r'광주(?=[가-힣]{1,3}구)', '', balance_source._site(text))
    return re.sub(r'일원|번지|[()\s,.]|등$', '', v)


def part(text):
    """같은 지번 안의 소반 표시: ‘(1-0-2)’, ‘_2소반’."""
    return set(re.findall(r'(?<!\d)\d{1,2}-\d{1,2}-\d{1,2}(?!\d|-)', str(text))) | {x + '소반' for x in re.findall(r'(\d+)\s*소반', str(text))}


def planned(site, apps):
    """우리 증명 발급신청서에 적힌 그 현장의 예정량. 값이 하나로 모일 때만 쓴다."""
    mine, got = lots(site), []
    for a in apps:
        theirs = lots(a.get('신청서 기재 소재지')) or lots(a.get('path', ''))
        if a.get('예정량 (t)') and mine and _hit(mine, theirs) == 2 and (not part(site) or not part(a['path']) or part(site) & part(a['path'])):
            try:
                got.append(float(str(a['예정량 (t)']).replace(',', '')))
            except ValueError:
                pass
    return round(got[0] * 1e6) if got and max(got) - min(got) <= 0.1 else None


def from_certs(certs, apps=()):
    """허가 장부에 없을 때만 쓰는 증명 자료의 허가 칸(번호·허가량). 허가량도 없으면 신청서의 예정량."""
    out = {}
    for c in certs:
        if c.get('external') or not (c.get('permitNo') or c.get('permitG')):
            continue
        k = (c.get('permitNo') or '', area(c['site']), tuple(sorted(part(c['site']))))
        o = out.setdefault(k, dict(id='c-' + c['id'], permitNo=c.get('permitNo') or '', site=c['site'], collector=c.get('company') or '', permitDate='', permitG=c.get('permitG'), issuedG=0, fromCert=True))
        o['issuedG'] += c.get('qtyG') or 0
        o['permitG'] = o['permitG'] or c.get('permitG')
    for o in out.values():
        if not o['permitG']:
            o['permitG'] = planned(o['site'], apps)
    return list(out.values())


def _hit(a, b):
    """두 현장의 겹침. 2: 대표 지번이 같음, 1: 일부 지번이 같음, 0: 없음. 시·군이 둘 다 있고 다르면 0."""
    ok = [(i, j) for i, x in enumerate(a) for j, y in enumerate(b) if x[1:] == y[1:] and (not x[0] or not y[0] or x[0] == y[0])]
    return 2 if (0, 0) in ok else 1 if ok else 0


def link(sites, permits, extra=()):
    """{(업체, 현장): 허가 | None}과 사유. sites: {(업체, 현장): 마지막 입고일}"""
    plots, more = ([(p, lots(p['site'])) for p in group] for group in (permits, extra))
    names = {}
    for p, q in plots + more:
        if not q:
            names.setdefault(area(p['site']), []).append(p)
    out = {}
    for (company, place), last in sites.items():
        mine = lots(place)
        if mine:
            found = [(h, p) for group in (plots, more) for h, p in [(_hit(mine, q), p) for p, q in group] if h]
            own = [x for x in found if not x[1].get('fromCert')]
            found = own or found
        else:
            found = [(2, p) for p in names.get(area(place), [])]
        if not found:
            out[company, place] = (None, '같은 지번의 허가 자료 없음' if mine else '지번이 없는 현장(이름이 같은 허가 없음)', [])
            continue
        sub = part(place)
        if sub:
            # 4.0.25: 소반이 적힌 허가는 같은 소반만. 소반 표시가 없는 허가(지번 전체)는 후보로 남긴다.
            found = [(h, p) for h, p in found if not part(p['site']) or part(p['site']) & sub]
            if not found:
                out[company, place] = (None, '같은 지번에 다른 소반 허가만 있음', [])
                continue
        top = max(h for h, _ in found)
        pool = [p for h, p in found if h == top]
        named = [p for p in pool if same_company(company, p['collector'])]
        blank = [p for p in pool if not _name(p['collector'])]
        use = named or blank or pool
        why = []
        if not named and not blank:
            why.append('허가 업체 이름이 다름')
        if top == 1:
            why.append('대표 지번은 다르고 일부 지번만 같음')
        out[company, place] = (use, why, [p['id'] for p in use])
    return out


def pick(use, day):
    """4.0.25: 전표 입고일에 이미 나 있던 허가 중 가장 최근 것. (허가, 추가 사유) 또는 (None, 연결 안 된 사유)."""
    dated = [p for p in use if p['permitDate']]
    past = [p for p in dated if p['permitDate'] <= day]
    undated = [p for p in use if not p['permitDate']]
    why = []
    if past:
        best = max(past, key=lambda p: (p['permitDate'], p['permitG'] is not None))
        if len(use) > 1:
            why.append(f'같은 현장 허가 {len(use)}건 중 입고일에 유효한 최근 것')
    elif undated:
        best = max(undated, key=lambda p: p['permitG'] is not None)
        why.append('허가일 자료 없음' if len(undated) == 1 else f'허가일 없는 허가 {len(undated)}건 중 하나')
    else:
        return None, '허가일보다 먼저 들어온 입고(후보 ' + ', '.join(sorted({p['permitNo'] or '번호 없음' for p in dated})) + ')'
    if best.get('fromCert'):
        why.append('허가 장부에 없음 · 허가량은 증명 자료 기준' if best['permitG'] else '허가 장부에 없음')
    return best, why


def build(tickets, permits, certs=(), since='2026-01-01', until=None, apps=()):
    """tickets: 계근 정상 전표(supplier·origin·date·acceptG·cat1)."""
    rows = [t for t in tickets if t['cat1'] == '미이용' and t['date'] >= since and (not until or t['date'] <= until)]
    sites = {}
    for t in rows:
        k = (t['supplier'], t['origin'])
        sites[k] = max(sites.get(k, ''), t['date'])
    extra = from_certs(certs, apps)
    linked = link(sites, permits, extra)
    agg, loose, months, pre = {}, {}, {}, {}
    for t in rows:
        k = (t['supplier'], t['origin'])
        use, why, _ = linked[k]
        p = None
        if use:
            p, more = pick(use, t['date'])
            why = ' · '.join(why + more) if p else more
            if not p:
                # 4.0.25: 허가일 전 입고는 확정하지 않고, 가장 가까운 뒤 허가의 ‘후보’로만 따로 센다(남은 양 계산에 넣지 않음).
                later = [x for x in use if x['permitDate'] and x['permitDate'] > t['date']]
                if later:
                    c = min(later, key=lambda x: x['permitDate'])
                    b = pre.setdefault(c['id'], dict(permit=c, g=0, count=0))
                    b['g'] += t['acceptG']
                    b['count'] += 1
        box = agg.setdefault(p['id'], dict(permit=p, count=0, g=0, first=t['date'], last=t['date'], places={}, notes=set())) if p else \
            loose.setdefault(k, dict(supplier=k[0], site=k[1], why=why, count=0, g=0, first=t['date'], last=t['date']))
        box['count'] += 1
        box['g'] += t['acceptG']
        box['first'], box['last'] = min(box['first'], t['date']), max(box['last'], t['date'])
        m = months.setdefault((p['id'] if p else '', k[0], k[1], t['date'][:7]), [0, 0])
        m[0] += 1
        m[1] += t['acceptG']
        if p:
            box['places'][k] = box['places'].get(k, 0) + t['acceptG']
            if why:
                box['notes'].add(why)
    out = []
    for i, b in pre.items():
        agg.setdefault(i, dict(permit=b['permit'], count=0, g=0, first='', last='', places={}, notes=set()))
    for b in agg.values():
        p, cap = b['permit'], b['permit']['permitG']
        early = pre.get(p['id'], {})
        left = cap - b['g'] if cap else None
        state = 'none' if not cap else 'over' if b['g'] > cap * MAX else 'past' if left < 0 else 'low' if left < cap * LOW else 'ok'
        issued = p.get('issuedG')
        out.append(dict(id=p['id'], permitNo=p['permitNo'], site=p['site'], company=p['collector'] or ' · '.join(sorted({k[0] for k in b['places']})),
                        permitDate=p['permitDate'], permitG=cap, inG=b['g'], count=b['count'], first=b['first'], last=b['last'],
                        preG=early.get('g', 0), preCount=early.get('count', 0),
                        leftG=left, maxLeftG=round(cap * MAX) - b['g'] if cap else None, rate=round(b['g'] * 100 / cap, 1) if cap else None, issuedG=issued, state=state,
                        notes=' · '.join(sorted(b['notes'])), places=[dict(supplier=k[0], site=k[1], g=v) for k, v in sorted(b['places'].items(), key=lambda x: -x[1])]))
    order = {'over': 0, 'past': 1, 'low': 2, 'none': 3, 'ok': 4}
    out.sort(key=lambda r: (order[r['state']], -(r['rate'] or 0)))
    free = sorted(loose.values(), key=lambda r: -r['g'])
    by = {p['id']: p for p in [*permits, *extra]}
    month = [dict(permitNo=by[i]['permitNo'] if i else '', supplier=s, site=o, month=m, count=v[0], g=v[1]) for (i, s, o, m), v in sorted(months.items(), key=lambda x: (x[0][3], x[0][1], x[0][2]))]
    total = sum(t['acceptG'] for t in rows)
    inside = sum(r['inG'] for r in out)
    early_g = sum(r['preG'] for r in out)
    return dict(rows=out, loose=free, months=month, unused=len([p for p in permits if p['id'] not in agg]),
                since=since, until=until or max((t['date'] for t in rows), default=''),
                total=dict(count=len(rows), g=total, linkedG=inside, linkedCount=sum(r['count'] for r in out), looseG=sum(r['g'] for r in free), looseCount=sum(r['count'] for r in free),
                           preG=early_g, preCount=sum(r['preCount'] for r in out),
                           permits=sum(1 for r in out if r['count']), over=sum(r['state'] == 'over' for r in out), past=sum(r['state'] == 'past' for r in out), low=sum(r['state'] == 'low' for r in out), none=sum(r['state'] == 'none' for r in out), checks=sum(bool(r['notes']) for r in out)))


def view(store, since=None, until=None):
    from . import balance_source, cas_db405
    v = cas_db405.view(store)
    if not v:
        return None
    for d in (since, until):
        if d and not re.fullmatch(r'20\d\d-\d\d-\d\d', d):
            raise ValueError('날짜를 확인해 주세요.')
    s = balance_source.snapshot()
    apps = [dict(x, path=k) for k, x in balance_source._apps(balance_source._ARCHIVES).items()]
    data = build(v['ok'], s['permits'], s['rows'], since or '2026-01-01', until, apps)
    data['asOf'], data['baseline'] = s.get('asOf'), s.get('baselineDate')
    return data


STATE = {'over': '허가량 × 1.3 넘음', 'past': '허가량 넘음(1.3배 안)', 'low': '남은 양 10% 밑', 'none': '허가량 자료 없음', 'ok': '여유'}


def workbook(d):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    t, wb = (lambda g: None if g is None else round(g / 1e6, 2)), Workbook()

    def sheet(name, title, head, rows, widths):
        ws = wb.create_sheet(name)
        ws.append([title])
        ws['A1'].font = Font(bold=True, size=14)
        ws.append([])
        ws.append(head)
        for c in ws[3]:
            c.font, c.fill, c.alignment = Font(bold=True), PatternFill('solid', fgColor='DDEBE4'), Alignment(horizontal='center', vertical='center', wrap_text=True)
        for r in rows:
            ws.append(r)
        for row in ws.iter_rows(min_row=4):
            for c in row:
                if isinstance(c.value, float):
                    c.number_format = '#,##0.00'
        for i, w in enumerate(widths):
            ws.column_dimensions['ABCDEFGHIJKLMNOP'[i]].width = w
        ws.freeze_panes = 'A4'
        ws.auto_filter.ref = f"A3:{'ABCDEFGHIJKLMNOP'[len(head) - 1]}{max(3, ws.max_row)}"
    wb.remove(wb.active)
    span = f"{d['since']} ~ {d['until']} · 계근 실중량(잠정) 기준"
    sheet('허가건별', '허가건별 입고와 남은 양 · ' + span, ['상태', '허가번호', '허가 현장', '업체', '허가일', '허가량(t)', '누적 입고(t)', '허가량까지 남은 양(t)', '1.3배까지 남은 양(t)', '입고율(%)', '증명 발급(t)', '전표 수', '첫 입고', '마지막 입고', '확인할 점'],
          [[STATE[r['state']], r['permitNo'], r['site'], r['company'], r['permitDate'], t(r['permitG']), t(r['inG']), t(r['leftG']), t(r['maxLeftG']), r['rate'], t(r['issuedG']), r['count'], r['first'], r['last'], r['notes']] for r in d['rows']],
          [22, 20, 44, 18, 12, 13, 13, 14, 14, 11, 13, 9, 12, 12, 40])
    sheet('현장·월별', '현장·월별 입고 · ' + span, ['월', '업체', '계근 현장', '연결된 허가번호', '전표 수', '입고(t)'],
          [[m['month'], m['supplier'], m['site'], m['permitNo'], m['count'], t(m['g'])] for m in d['months']], [10, 20, 48, 22, 9, 13])
    sheet('연결 안 됨', '허가와 연결하지 못한 입고 · ' + span, ['업체', '계근 현장', '이유', '전표 수', '입고(t)', '첫 입고', '마지막 입고'],
          [[r['supplier'], r['site'], r['why'], r['count'], t(r['g']), r['first'], r['last']] for r in d['loose']], [20, 48, 28, 9, 13, 12, 12])
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()
