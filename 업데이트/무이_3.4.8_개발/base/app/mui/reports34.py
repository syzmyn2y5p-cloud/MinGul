"""자동화 센터의 조회 전용 보고서. 입력 경로·SQL·실행 명령을 UI에서 받지 않는다."""
from __future__ import annotations

from collections import defaultdict
from contextlib import closing, contextmanager
import datetime as dt
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time

from . import care33, mcp332, mcp_data332 as data

APP = Path(__file__).resolve().parents[1]
KST = dt.timezone(dt.timedelta(hours=9))
SCOPES = {
    'forms': {'': '수집신고·증명신청', 'collect': '수집신고', 'cert': '증명신청'},
    'morning': {'': '전일 입고·재고', 'receipts': '전일 입고', 'stock': '전일 재고'},
    'agenda': {'': '일정·수금', 'calendar': '일정·입찰·계약', 'cash': '수금계획·미수'},
    'dev': {'': '프로그램 전체', 'python': '서버(Python)', 'web': '웹 화면'},
    'tickets': {'': '첫 실행 당일 및 이후 신규·지연 전표', 'today': '당일 전표'},
    'settle': {'': '운영원장·수금계획', 'ledger': '운영원장', 'plan': '수금계획'},
    'journal': {'': '등록 업무·업무실 승인', 'actions': '등록 업무', 'team': '업무실 승인'},
    'verify': {'': '프로그램 전체', 'python': '서버(Python)', 'web': '웹 화면'},
    'backup': {'': '백업 이력·누락', 'history': '백업 이력만'},
}
_TITLES = dict(forms='자동작성 결과', morning='전일 공장 원료', agenda='오늘 일정과 지연 항목',
               dev='무이 작업 요청', tickets='계근 신규 전표', settle='납품·정산·수금 확인',
               journal='오전·오후 업무일지', verify='프로그램 변경과 시험 범위', backup='자동 백업 점검')
_MCP = {'eco_receipts': '입고', 'eco_stock': '재고', 'eco_cash_plan': '수금계획'}
_FAILURES = (OSError, ValueError, KeyError, AttributeError, IndexError, TypeError, ArithmeticError,
             sqlite3.Error, RuntimeError)


def _now():
    return dt.datetime.now(KST)


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _text(value):
    return ' '.join(str(value or '').split())[:300]


def _tons(g):
    if type(g) is not int:
        return '미확인'
    return format(Decimal(g) / 1_000_000, ',.6f').rstrip('0').rstrip('.') + ' t'


def _day(value):
    return dt.date.fromisoformat(value).isoformat()


def _result(title, stamp):
    return dict(title=title, lines=[], sources=[], issues=[], asof=stamp, cursor={}, skip=False)


def grants(store):
    """Compare immediately before accepting a result. Generation covers revoke + re-enable."""
    return _hash(mcp332._grants(store))


@contextmanager
def _db(path):
    if path.resolve() != path.absolute() or not path.is_file():
        raise FileNotFoundError()
    if any(Path(str(path) + ext).exists() for ext in ('-wal', '-shm', '-journal')):
        raise ValueError('저장 중인 원장')
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=1)) as con:
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA trusted_schema=OFF')
        con.execute('PRAGMA query_only=ON')
        con.execute('BEGIN')
        yield con


def _tables(con):
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _read(path, limit=16*1024*1024):
    if path.absolute() != path.resolve() or not path.is_file():
        raise FileNotFoundError()
    before = path.stat()
    if before.st_size > limit:
        raise ValueError('파일 크기 확인 필요')
    value = path.read_bytes()
    after = path.stat()
    if (before.st_mtime_ns, before.st_ino, before.st_size) != (after.st_mtime_ns, after.st_ino, len(value)):
        raise ValueError('저장 중인 파일')
    return value


def _run_section(report, name, fn, *args):
    try:
        fn(report, *args)
    except FileNotFoundError:
        report['issues'].append(name + ' · 자료 없음')
    except _FAILURES as exc:
        report['issues'].append(name + ' · 조회 실패 또는 저장 중 (' + type(exc).__name__ + ')')


def _query(r, store, tool, **args):
    label = _MCP[tool]
    allowed = mcp332._grants(store)
    if tool not in allowed[0]:
        r['issues'].append(label + ' · 읽기 권한 없음 · 설정 → AI 연결에서 허용 여부를 확인하세요.')
        return None
    if tool not in mcp332._ALLOW:
        r['issues'].append(label + ' · 준비 중')
        return None
    if not mcp332._QUERIES.acquire(timeout=1):
        r['issues'].append(label + ' · 다른 업무 조회 중')
        return None
    try:
        if allowed != mcp332._grants(store):
            raise PermissionError()
        try:
            raw = mcp332.transport.call(store, tool, args)
        except (ConnectionError,TimeoutError):
            time.sleep(.3)
            if allowed != mcp332._grants(store):raise PermissionError()
            raw = mcp332.transport.call(store, tool, args)
    finally:
        mcp332._QUERIES.release()
    if allowed != mcp332._grants(store):
        raise PermissionError()
    state = raw['status']
    if state in ('invalid', 'unavailable', 'ambiguous'):
        r['issues'].append(f'{label} · 조회 실패 · {raw["message"]}')
        return None
    if state in ('partial', 'stale', 'open'):
        r['issues'].append(label + ' · ' + raw['message'])
    return raw


def _reference(t):
    return ' · '.join(x for x in (
        _text(t.get('source')), _text(t.get('sheet')),
        str(t['row']) + '행' if t.get('row') else '',
        '전표 ' + _text(t.get('key')) if t.get('key') else '') if x) or '원본 위치 미확인'


def _details(store, tool, raw, day):
    # Match the exact MCP evidence to the snapshot before adding any human-readable row labels.
    if tool not in mcp332._grants(store)[0]:
        raise PermissionError()
    state, cur, checked = data._read(store)
    issues = state.get('issues', []) + state.get('scanIssues', [])
    if tool == 'eco_receipts':
        cross = data._receipts(cur, data._base(), day, day, '', issues)
    else:
        cross = data._stock(cur, data._base(), day, issues)
    if (checked.strftime('%Y-%m-%d %H:%M:%S') != raw['checked'] or
            any(cross[k] != raw[k] for k in ('evidence', 'count', 'grams', 'closed', 'excluded'))):
        raise ValueError('조회 중 자료 변경')
    return cur


def _morning(r, store, day, tool):
    inbound = tool == 'eco_receipts'
    args = dict(start=day, end=day, company='') if inbound else dict(day=day)
    raw = _query(r, store, tool, **args)
    if raw is None:
        return
    label = _MCP[tool]
    r['sources'].extend(raw['evidence'])
    r['asof'] = day + ' · 저장 자료'
    r['lines'].append(label + ' 파일 최종 확인 ' + (raw['checked'] or '미확인'))
    if inbound:
        r['lines'].append('최신 전표 시각 ' + (raw['lastTicket'] or '미확인'))
    else:
        r['lines'].append('재고 기준일 ' + day + ' · 최근 재고표 ' + (raw['stockDay'] or '자료 없음'))
    if raw['grams'] is None:
        if raw.get('closed') is False:
            r['lines'].append('재고 미마감 · 마감량 미확인')
        else:
            r['lines'].append(label + ' 자료 없음 · ' + raw['message'])
            r['issues'].append(label + ' 자료 없음')
    elif inbound:
        r['lines'].append(f'{day} 입고 {raw["count"]:,}건 {_tons(raw["grams"])}'
                          + (' · 확인 범위 잠정값' if raw['partial'] else ''))
    else:
        r['lines'].append(day + ' 재고 마감 확인 · ' + _tons(raw['grams']))
    if inbound and raw['excluded']:
        r['lines'].append('제외 · ' + ', '.join(f'{k} {v}건' for k, v in raw['excluded'].items()))
    cur = _details(store, tool, raw, day)
    if inbound:
        for t in cur['tickets']:
            if t.get('date') == day:
                r['sources'].append('입고 검토 대상 · ' + _reference(t))
    elif day in cur['stocks']:
        r['sources'].append('재고 · ' + _reference(cur['stocks'][day]))


def sample():
    """The same read-only receipt rules, with an entirely synthetic in-memory input."""
    day = '2026-12-01'
    slips = [(10, '정상'), (2, '정상'), (5, '예정'), (7, '취소')]
    rows = [dict(key=f'T{i:02}', date=day, time=f'1{i}:00:00', status=status, company='가상목재',
                 item='가상 원료', grams=t * 1_000_000) for i, (t, status) in enumerate(slips, 1)]
    stats = data._receipts({'tickets': rows}, data._base(), day, day, '', [])
    r = _result('가상 전표 검산', day + ' · 가상 자료')
    r.update(tons=stats['grams']//1_000_000, included=stats['count'], excluded=sum(stats['excluded'].values()))
    r['sources'] = [f'{row["key"]} {row["status"]} {_tons(row["grams"])}' for row in rows]
    r['lines'] = [f'정상 {r["included"]}건 {r["tons"]} t · 제외 {r["excluded"]}건',
                  '예정·취소 전표는 제외했습니다. 실제 실적으로 등록하지 않습니다.']
    return r


def _tickets(r, store, day, scope, prev):
    raw = _query(r, store, 'eco_receipts', start=day, end=day, company='')
    if raw is None:
        return
    cur = _details(store, 'eco_receipts', raw, day)
    ticket_time = raw['lastTicket']
    r['asof'] = raw['checked'] or '미확인'
    r['lines'].append(f'계근 파일 · 최신 전표 {ticket_time or "자료 없음"} · 파일 최종 확인 {r["asof"]}')
    if raw.get('grams') is not None:
        state=' · 잠정' if raw.get('partial') else ''
        r['lines'].append(f'{day} 누적 입고 {raw["count"]:,}건 {_tons(raw["grams"])}{state}')
    if not ticket_time or ticket_time[:10] < day:
        r['issues'].append(f'{day} 전표 자료 없음 · 내보내기 지연 여부를 확인하세요.')
    source_alerts = list(r['issues'])
    old = prev.get('seen', {})
    seen = dict(old)
    groups, totals = defaultdict(list), defaultdict(lambda: [0, 0])
    approved = data._approved(cur['tickets'])
    for t in cur['tickets']:
        if t.get('date', '') > day:
            continue
        if scope == 'today' and t.get('date') != day:
            continue
        key = _hash(t.get('key') or _reference(t))[:32]
        groups[key].append(t)
    # Re-exports can move a row or change its filename. Neither is a new slip.
    identity = ('date', 'time', 'company', 'companyId', 'supplierId', 'item', 'group',
                'site', 'parcel', 'batch', 'grams', 'status', 'verified', 'verification')
    changed = 0
    for key, group in groups.items():
        t = group[0]
        state = data._reason(t, approved)
        records = {_hash([a.get(k) for k in identity] + [data._reason(a, approved)]) for a in group}
        sig = _hash(sorted(records))[:32]
        seen[key] = sig
        if 'seen' not in prev and t.get('date', '') < day:
            continue
        ref = _reference(t)
        if len(group) > 1:
            r['issues'].append(f'중복 의심 {len(group)}건 · {ref}')
        if key in old and old[key] == sig:
            continue
        changed += 1
        r['sources'].append(ref)
        if key in old:
            r['issues'].append('기존 전표 값·상태 변경 · 신규량에서 제외 · ' + ref)
            continue
        if len(records) > 1:
            r['issues'].append('수치 충돌 · 집계 보류 · ' + ref)
            continue
        if state and state != '기존 산식 검산':
            r['issues'].append(f'{state} · 제외 · {ref}')
            continue
        if not t.get('item'):
            r['issues'].append('품목 누락 · 집계 보류 · ' + ref)
            continue
        # No fuzzy company match. Distinguish material/site/batch as well as the date.
        parts = (t['date'], t['company'], t.get('companyId') or t.get('supplierId'),
                 t.get('site'), t.get('parcel'), t.get('batch'), t.get('group'), t['item'],
                 '상태 미확인 · 잠정' if state else '정상')
        totals[parts][0] += 1
        totals[parts][1] += t['grams']
    for parts, (count, grams) in sorted(totals.items(), key=lambda pair: str(pair[0])):
        label = ' · '.join(_text(x) for x in parts if x is not None and x != '')
        r['lines'].append(f'{label} · 신규 {count:,}건 {_tons(grams)}')
    if totals:
        for key,caption in [('정상','정상'),('상태 미확인 · 잠정','잠정')]:
            current=[value for parts,value in totals.items() if parts[-1]==key]
            if current:
                n=sum(x[0] for x in current)
                g=sum(x[1] for x in current)
                r['lines'].append(f'이번 신규 합계 · {caption} {n:,}건 {_tons(g)}')
        r['lines'].append('당일 누적에 포함된 신규 전표는 다시 더하지 않습니다. 지연 전표는 해당 입고일에 포함됩니다.')
    else:
        r['lines'].append('새로 합산할 전표 없음')
    if any('잠정' in key[-1] for key in totals):
        r['issues'].append('잠정 전표는 원본 상태와 계량 순서를 확인하세요.')
    if not scope and set(prev.get('active', [])) - groups.keys():
        r['issues'].append('기존 전표 일부가 최신 사본에서 빠졌습니다. 취소·교체·저장 범위를 확인하세요.')
    audit = cur.get('ticketAudit') or {}
    missing = raw.get('unassignedExcluded') or {}
    if missing or raw.get('unclassifiedSourceCount'):
        r['issues'].append('일자·업체 또는 제외 사유가 누락된 전표가 있습니다.')
    # The upstream audit only carries counts, so do not report them as new individual slips.
    notes = []
    for row in audit.get('excluded', []):
        if row.get('date') == day:
            reason = data._AUDIT_REASONS.get(row.get('reason'), '판정 미확인')
            notes.append(f'{row.get("company") or "업체 미확인"} · {reason} {row["count"]:,}건')
    if notes:
        r['lines'].append('당일 누적 제외 내역 · ' + ' / '.join(notes))
        r['sources'].extend(v['name'] for v in cur.get('sources', []) if v.get('kind') == 'ticket')
    alert = _hash([day, source_alerts, notes, missing, raw.get('unclassifiedSourceCount'),
                   bool(raw['checkedStale']), sorted((k, len(v)) for k, v in groups.items() if len(v) > 1),
                   sorted(groups)])
    r.update(cursor={'seen': seen, 'active': sorted(groups), 'alert': alert},
             skip=not changed and prev.get('alert') == alert)


def _forms(r, store, scope, prev, drafts):
    path = store/'_자동작성333'/'현장.json'
    if not path.exists():
        r.update(skip=True)
        r['lines'].append('기존 자동작성 결과 대기')
        return
    states = json.loads(_read(path).decode('utf-8-sig'))
    old = prev.get('forms', {})
    known = dict(old)
    stamps = []
    r['lines'].append('작성 결과만 확인했습니다. 접수·발급 여부는 별도 확인하세요.')
    for key, row in sorted(states.items()):
        mode = row.get('mode')
        if mode not in ('collect', 'cert') or scope and mode != scope:
            continue
        if drafts is not None and drafts.inbox_keys is not None and key not in drafts.inbox_keys:
            continue
        uid = row.get('id')
        issue = ''
        def signature(problem):
            return _hash([row.get('sig'), row.get('state'), row.get('hash'), row.get('pdf'),
                          row.get('message'), row.get('audit'), problem])
        if uid and drafts is not None:
            try:
                p = drafts.download(uid, 'xlsx')
                if row.get('pdf'):
                    drafts.download(uid, 'pdf')
                if hashlib.sha256(_read(p, 128*1024*1024)).hexdigest() != row.get('hash'):
                    issue = '작성 후 파일 변경 · 수치 재확인'
            except _FAILURES:
                issue = '작성본 확인 필요'
        stamp = signature(issue)
        if old.get(key) == stamp:
            continue
        known[key] = stamp
        stamps.append(row.get('at', ''))
        label = SCOPES['forms'][mode] + ' · ' + _text(row['name'])
        status = '작성 실패' if row.get('state') == 'error' or not uid else '작성본 생성'
        r['lines'].append(f'{label} · {status} · {_text(row.get("message"))}')
        r['sources'].append('현장.json · ' + key + ' · ' + str(row.get('at', '')))
        if row.get('state') != 'ready' or issue:
            r['issues'].append(label + ' · ' + (issue or _text(row.get('message')) or status))
        if not uid or issue:
            continue
        r['sources'].append('자동작성/' + str(row.get('output', '')) + '/' + str(row.get('file', '')))
        audit = row.get('audit')
        if not audit:
            r['issues'].append(label + ' · 이전 작성 기록의 필지·업체·차수·첨부·수량은 원본 대조 필요')
            continue
        parts = []
        for k, field in [('site', '필지'), ('vendor', '업체'), ('batch', '차수')]:
            value = _text(audit.get(k))
            if k == 'batch' and not value:
                if mode=='cert':parts.append('차수 없음')
                continue
            if not value or value == '업체 미지정':
                r['issues'].append(label + ' · ' + field + ' 미확인')
            parts.append(field + ' ' + (value or '미확인'))
        parts.append(f'첨부 {audit["attached"]}건 · 범위 외 {audit["excluded"]}건')
        if not audit['attached']:
            r['issues'].append(label + ' · 첨부 자료 미확인')
        if audit.get('needs'):
            r['issues'].append(label + ' · 누락·확인 항목 ' + ', '.join(map(_text, audit['needs'])))
        r['lines'].append(' · '.join(parts))
        st = audit.get('stats') or {}
        if mode=='cert':
            number=_text(st.get('approvalNo'))
            if not number:r['issues'].append(label+' · 공문 수집 승인번호 확인 필요')
            r['lines'].append('수집 승인번호 '+(number or '미확인')+' · 계근 전표 '+
                              (str(st['weighCount'])+'건' if st.get('weighCount') is not None else '미확인'))
        field, name = ('weighTotalT', '계근') if mode == 'cert' else ('collectTotalT', '수집 산출')
        permit, amount = st.get('approvedTotalT'), st.get(field)
        amounts = [f'{n} {v} t' if v is not None else n + ' 미확인'
                   for n, v in (('허가', permit), (name, amount))]
        if permit is not None and amount is not None:
            diff = Decimal(str(amount)) - Decimal(str(permit))
            amounts.append(f'{name} − 허가 {diff:+,f} t')
            if diff > 0:
                r['issues'].append(label + ' · 허가량 초과 ' + format(diff, ',f') + ' t')
        elif mode == 'cert' or amount is None:
            r['issues'].append(label + ' · 수량 비교 불가')
        if st.get('plannedSplitTotalT') is not None:
            amounts.append(f'수종 합계 {st["plannedSplitTotalT"]} t')
        if st.get('permitSplitDeltaT'):
            r['issues'].append(label + f' · 허가·수종 차이 {st["permitSplitDeltaT"]} t')
        r['lines'].append(' · '.join(amounts) + ' · 발급량 미확인')
    r.update(skip=not stamps, cursor={'forms': known}, asof=max(stamps, default=r['asof']))


def _due(r, day, due, title, source, *, plan=False):
    if not due:
        r['issues'].append(title + ' · 기한 미지정')
    elif _day(due) > day:
        return
    else:
        overdue = due < day
        status = ('계획일 경과' if plan else '기한 경과') if overdue else '오늘'
        desc = f'{status} · {due} · {title}'
        r['lines'].append(desc)
        if overdue:
            r['issues'].append(desc + ' · 처리 여부 확인')
    r['sources'].append(source)


def _tasks(r, store, day):
    with _db(store/'_업무관리'/'진행기록.sqlite') as con:
        tables = _tables(con)
        if 'actions' in tables:
            rows = con.execute("""SELECT a.* FROM actions a JOIN
                (SELECT id,MAX(version) AS v FROM actions GROUP BY id) b
                ON a.id=b.id AND a.version=b.v WHERE a.status!='처리 완료'
                AND a.due!='' AND a.due<=? ORDER BY a.due,a.id""", (day,))
            for row in rows:
                _due(r, day, row['due'], f'{row["area"]} · {_text(row["title"])} · {row["status"]}',
                     f'진행기록.sqlite · actions/{row["id"]} v{row["version"]}')
        if 'notes' in tables:
            for row in con.execute("""SELECT * FROM notes WHERE due!='' AND due<=?
                                      AND status!='처리 완료' ORDER BY due,id""", (day,)):
                _due(r, day, row['due'], f'원본 연결 업무 · {row["id"]} · {row["status"]}',
                     f'진행기록.sqlite · notes/{row["id"]} v{row["version"]}')
        if not {'notes', 'actions'} & tables:
            r['issues'].append('등록 일정 · 자료 없음')


def _contracts(r, store, day):
    path = APP/'data'/'archives'/'contracts.json'
    if not path.is_file():
        r['lines'].append('계약 자료 색인 · 자료 없음')
        return
    for i, row in enumerate(json.loads(_read(path).decode('utf-8-sig')), 1):
        if row.get('counted') is not True or row.get('status') in ('납품완료', '계약 종료', '취소'):
            continue
        detail = row.get('details') or {}
        due = care33._range_end(detail.get('계약·공급기간'))
        if due:
            _due(r, day, due, f'계약 색인 종료 · {_text(row.get("company"))} · {_text(detail.get("번호"))}',
                 f'contracts.json · {i}번째 · {_text(row.get("path"))}')


def _cash(r, store, day):
    from . import cash332
    raw = _query(r, store, 'eco_cash_plan', month=day[:7], company='')
    if raw is None:
        return
    # The MCP presentation de-duplicates references and limits rows. Reconcile with the
    # same provider's read-only snapshot before identifying the precise original rows.
    if 'eco_cash_plan' not in mcp332._grants(store)[0]:
        raise PermissionError()
    plan = cash332.snapshot(store, {'month': day[:7]}, readonly=True)
    rows = plan['rows']
    if not rows and raw['status'] != 'empty' or rows and raw['metric'] != f'{plan["totals"]["expected"]:,}원':
        raise ValueError('계획 합계 변경')
    if len(raw['records']) != min(200, len(rows)):
        raise ValueError('계획 건수 변경')
    for row, detail in zip(raw['records'], rows):
        if (row[0] != (detail.get('due') or '미지정') or row[1] != detail['company']
                or row[3] != f'{detail["expected"]:,}'):
            raise ValueError('계획 행 변경')
    r['lines'].append(day[:7] + ' 월간 계획 · ' + raw['metric'] + ' · ' + raw['message'])
    r['lines'].append('계획표의 완료 표시는 입금 증빙과 구분합니다. 조건부 금액은 예정액에 한 번만 포함됩니다.')
    for a in rows:
        ref = (_text(a.get('source')) if a.get('imported') else
               f'회사수금계획.sqlite · forecast/{a["id"]} v{a["revision"]}')
        fields = [_text(a.get(k)) for k in ('company','contract','item','kind')]
        if a.get('conditional'):
            fields.append('조건부')
        label = ' · '.join(dict.fromkeys(x for x in fields if x))
        r['sources'].append(f'{ref} · {label} · {a["expected"]:,}원')
        _due(r, day, a['due'], f'수금계획 · {label} · {a["expected"]:,}원', ref, plan=True)
    for a in plan.get('completed', []):
        r['sources'].append('계획표 완료 표시 · 예정액 제외 · ' + _text(a.get('source')))
    for a in plan.get('conflicts', []):
        r['issues'].append(f'수금계획 원본과 직접 입력 중복 의심 · 예정액 제외 · forecast/{a["id"]}')


def _ledger(r, store, day, agenda, scope):
    from . import ops
    with _db(store/'_공장원료입고'/'입고원장.db') as con:
        tables = _tables(con)
        if 'customer_contract' not in tables:
            raise FileNotFoundError()
        clients = {}
        for a in con.execute('SELECT * FROM customer_contract ORDER BY id'):
            cid = a['id']
            title = f'{a["customer"]} · 계약 {a["code"]} (#{cid})'
            clients[cid] = title
            if agenda and scope != 'cash' and a['status'] == '진행':
                _due(r, day, a['end_date'], '계약 종료 · ' + title, f'입고원장.db · customer_contract/{cid}')
        if agenda and scope == 'calendar':
            return
        if not {'billing', 'receipt', 'billing_detail'}.issubset(tables):
            r['issues'].append('청구·입금 원장 · 자료 없음')
            return
        bills = [a for a in ops._billing_rows(con) if not a['voidedAt']]
        if agenda:
            for b in bills:
                if b['outstanding'] > 0:
                    _due(r, day, b['dueDate'], f'청구 #{b["id"]} · {clients[b["contractId"]]} · '
                         f'미수 {b["outstanding"]:,}원', f'입고원장.db · billing/{b["id"]} · billing_detail')
            return
        ships = list(con.execute("""SELECT * FROM shipment WHERE voided_at IS NULL AND ship_date<=?
                                    ORDER BY ship_date,id""", (day,))) if 'shipment' in tables else []
        payments = list(con.execute('SELECT * FROM receipt WHERE voided_at IS NULL ORDER BY recv_date,id'))
    r['lines'].append('기준일까지 출고·청구한 건의 조회 시점 원장입니다. 입금은 원장 등록 기준이며 은행 대조는 별도입니다.')
    # No customer-name join. Only a unique contract + explicit period with an unambiguous
    # material and arrival dates can be compared to a bill's quantity.
    by_bill = defaultdict(list)
    by_contract = defaultdict(list)
    paid = defaultdict(list)
    for b in bills:
        by_contract[b['contractId']].append(b)
    for s in ships:
        sid, cid = s['id'], s['contract_id']
        ref = f'{s["ship_date"]} · 출고 #{sid} {s["ship_no"]} · {clients.get(cid, "계약 미연결")} · {s["product"] or "품목 미확인"}'
        r['sources'].append(f'입고원장.db · shipment/{sid}')
        arrived = s['arrive_g']
        if arrived is None or not s['arrive_date']:
            r['issues'].append(ref + ' · 도착량 또는 도착일 미확정')
            r['lines'].append(ref + ' · 출고 ' + _tons(s['net_g']))
            continue
        delta = arrived - s['net_g']
        r['lines'].append(f'{ref} · 출고 {_tons(s["net_g"])} · 도착 {s["arrive_date"]} '
                          f'{_tons(arrived)} · 차이(도착−출고) {_tons(delta)}')
        if delta:
            r['issues'].append(ref + ' · 도착량 차이 ' + _tons(delta))
        matches = [b for b in by_contract[cid] if b['periodStart'] and b['periodEnd']
                   and b['periodStart'] <= s['arrive_date'] <= b['periodEnd']]
        if len(matches) == 1:
            by_bill[matches[0]['id']].append(s)
        else:
            r['issues'].append(ref + (' · 청구 대상기간 겹침' if matches else ' · 청구 연결 미확인'))
    indexed = {b['id']: b for b in bills}
    for p in payments:
        bid = p['billing_id']
        cid = p['contract_id']
        ref = f'{p["recv_date"]} · {p["kind"]} #{p["id"]} · {clients.get(cid, "계약 미연결")} · {p["amount"]:,}원'
        r['sources'].append(f'입고원장.db · receipt/{p["id"]}')
        if p['kind'] == '선금':
            r['lines'].append(ref + ' · 선금 별도')
        elif bid not in indexed or indexed[bid]['contractId'] != cid:
            r['issues'].append(ref + ' · 청구 연결 확인 필요')
        else:
            paid[bid].append(p)
            r['lines'].append(f'{ref} · 청구 #{bid}')
    for b in bills:
        bid = b['id']
        if b['date'] and b['date'] > day:
            continue
        stage = f' · {b["stageNo"]}차' if b.get('stageNo') else ''
        ref = f'{clients.get(b["contractId"], "계약 미연결")} · 청구 #{bid}{stage} · {b["date"] or "청구일 미정"}'
        r['sources'].append(f'입고원장.db · billing/{bid} · billing_detail/{bid}')
        money = sum(p['amount'] for p in paid[bid])
        if money != b['received'] or b['supply'] + b['vat'] - b['offset'] - money != b['outstanding']:
            r['issues'].append(ref + ' · 청구와 입금 검산 불일치 · 금액 보류')
            continue
        r['lines'].append(f'{ref} · 공급 {b["supply"]:,}원 + 부가세 {b["vat"]:,}원 − 상계 {b["offset"]:,}원'
                          f' = {b["due"]:,}원 · 입금 {money:,}원 · 차액 {b["outstanding"]:,}원')
        if b['outstanding']:
            r['issues'].append(ref + f' · {b["status"]} · 차액 {b["outstanding"]:,}원 · 기한 {b["dueDate"] or "미정"}')
        matches = by_bill[bid]
        if (b['qtyG'] is None or not matches or len({s['product'] for s in matches}) != 1
                or not matches[0]['product']):
            r['issues'].append(ref + ' · 납품·청구 수량 대응 미확정')
        else:
            qty = sum(s['arrive_g'] for s in matches)
            delta = b['qtyG'] - qty
            r['lines'].append(f'{ref} · {b["periodStart"]}~{b["periodEnd"]} 도착 합계 {_tons(qty)}'
                              f' · 청구 {_tons(b["qtyG"])} · 차이(청구−도착) {_tons(delta)}')
            if delta:
                r['issues'].append(ref + ' · 수량 차이 ' + _tons(delta))
        if b['qtyG'] is not None and b['unitPrice'] is not None:
            diff = b['supply'] - b['qtyG'] * b['unitPrice'] // 1_000_000
            if diff:
                r['issues'].append(ref + f' · 공급가액과 수량×단가(원 미만 버림) 차이 {diff:+,}원 · 조정 근거 확인')
        if not b['date'] or not b['invoiceNo']:
            r['issues'].append(ref + ' · 청구일 또는 청구번호 확인 필요')
    if not bills and not ships and not payments:
        r['lines'].append('납품·청구·수금 원장 · 자료 없음')


def _team():
    from lumiteam import engine
    if not engine.HOST:
        return
    if not engine.DB.exists():
        return
    with _db(engine.DB) as con:
        for row in con.execute("SELECT body FROM job WHERE p='eco' ORDER BY updated,id"):
            job = json.loads(row[0])
            if job.get('project') == 'eco':
                yield job


def _finish_tasks(r, store, day, completed):
    with _db(store/'_업무관리'/'진행기록.sqlite') as con:
        tables = _tables(con)
        # Same transition rule as hub33.journal, without agenda._db's CREATE TABLE.
        for table in ('actions', 'edits'):
            if table not in tables:
                continue
            rows = con.execute(f"""SELECT a.* FROM {table} a WHERE a.updated>=? AND a.updated<?
                AND a.status='처리 완료' AND NOT EXISTS(SELECT 1 FROM {table} b WHERE a.id=b.id
                 AND ((b.version=a.version-1 AND b.status='처리 완료') OR
                     (b.version>a.version AND b.updated<? AND b.status!='처리 완료')))
                ORDER BY a.updated,a.id""", (day, day+'Z', day+'Z'))
            for a in rows:
                title = (a['area'] + ' · ' + _text(a['title']) if table == 'actions'
                         else '원본 연결 업무 ' + _text(a['id']))
                ref = f'진행기록.sqlite · {table}/{a["id"]} v{a["version"]}'
                completed.append((a['updated'], '처리 완료 · ' + title, ref))


def _finish_team(r, day, completed):
    for j in _team():
        stamp = j.get('approvedAt', '')
        if (j.get('status') == 'approved' and j.get('approved') is True
                and stamp[:10] == day and bool(j.get('final'))):
            completed.append((stamp, '업무실 문안 승인 · ' + _text(j['title']),
                              f'tasks.sqlite · eco/job/{j["id"]} v{j.get("rev", "?")}'))


def _journal(r, store, day, scope):
    completed = []
    if scope != 'team':
        _run_section(r, '업무 완료 기록', _finish_tasks, store, day, completed)
    if scope != 'actions':
        _run_section(r, '업무실 승인 기록', _finish_team, day, completed)
    parts = {'오전': [], '오후': []}
    for stamp, title, ref in sorted(completed):
        try:
            when = dt.datetime.fromisoformat(stamp)
            if when.tzinfo:
                when = when.astimezone(KST)
            if when.date().isoformat() != day:
                raise ValueError()
        except ValueError:
            r['issues'].append('완료 시각 확인 · ' + ref)
            continue
        parts['오전' if when.hour < 12 else '오후'].append(f'{when:%H:%M} · {title}')
        r['sources'].append(f'{ref} · {stamp}')
    for label, entries in parts.items():
        r['lines'].append(label + (' · 완료 근거 없음' if not entries else f' · {len(entries)}건'))
        r['lines'].extend(entries)
    n = sum(map(len, parts.values()))
    if n:
        message = f'{day} 업무기록에서 오전 {len(parts["오전"])}건, 오후 {len(parts["오후"])}건의 완료·승인을 확인했습니다.'
        for section, entries in parts.items():
            if entries:
                message += f' {section} 주요 기록은 ‘{entries[0].split(" · ", 1)[-1]}’입니다.'
    else:
        message = f'{day} 조회 범위에서 완료나 승인을 확인할 수 있는 기록이 없습니다.'
    r['lines'].append('사장님 보고용 문안 · ' + message)
    r['lines'].append('업무실 문안 승인은 외부 발송·접수·발급과 구분합니다.')


def _code(scope):
    keep = {'.py'} if scope == 'python' else {'.js', '.css', '.html'} if scope == 'web' else {
        '.py', '.js', '.css', '.html'}
    out = {}
    for folder in (APP, APP/'mui', APP/'lumiteam', APP/'web'):
        if not folder.is_dir() or folder.resolve() != folder:
            continue
        for p in sorted(folder.iterdir()):
            if (p.suffix.lower() in keep and p.is_file() and not p.name.startswith(('~', '.', '$'))
                    and not re.search(r'(?i)\.(?:tmp|bak|partial|old)\.', p.name)):
                out[p.relative_to(APP).as_posix()] = hashlib.sha256(_read(p)).hexdigest()
    if not out:
        raise FileNotFoundError()
    return out


def _program(r, kind, scope, prev):
    files = _code(scope)
    before = prev.get('files')
    changes = sorted(k for k in (set(before) | set(files)) if before.get(k) != files.get(k)) if before else []
    r.update(changes=changes, cursor={'files': files})
    if kind == 'dev':
        requested = {}
        for j in _team():
            if not (j.get('mode') == 'handoff' and j.get('status') == 'waiting' and
                    j.get('manualOnly') is True and len(j.get('steps', [])) == 1):
                continue
            # Current HANDOFF stage 1 belongs to mui. Never forward private requests or replies.
            requested[j['id']] = j.get('rev')
            r['lines'].append(f'업무실 무이 검토 대기 · 작업 {j["id"]} · 입력판 {j.get("rev")}')
            r['sources'].append('tasks.sqlite · eco/job/' + j['id'])
        r['cursor']['requests'] = requested
        if not requested or not changes and requested == prev.get('requests'):
            r.update(skip=True)
            r['lines'].append('새 무이 요청 없음 · 자동 갱신은 실행하지 않습니다.')
            return
        r['lines'].append('요청 내용은 업무실에서 확인하세요. 수동 인계 상태를 변경하지 않았습니다.')
    if not before:
        r['lines'].append('비교용 프로그램 지문을 처음 기록했습니다. 다음 변경부터 확인합니다.')
    elif not changes:
        r['lines'].append('직전 점검 이후 프로그램 변경 없음')
    if kind == 'verify' and not changes:
        r.update(skip=True)
        return
    for name in changes:
        status = '추가' if name not in before else '삭제' if name not in files else '수정'
        r['lines'].append(status + ' · app/' + name)
        r['sources'].append(f'app/{name} · SHA-256 {before.get(name, "없음")} → {files.get(name, "없음")}')
    names = ' '.join(changes)
    checks = []
    if '.py' in names or scope != 'web' and not changes:
        checks.append('서버 구문·앱 시작·기존 기능 회귀')
    if re.search(r'\.(js|css|html)', names) or scope != 'python' and not changes:
        checks.append('화면 로딩·버튼·기존 메뉴 전환')
    for regex, label in [('mcp|cas|cash|ops', '읽기 권한·중복 전표·빈 재고·정산 차액'),
                         ('form|draft|collect|cert|pipeline', '가상 폴더 작성·첨부·양식·수량 검산'),
                         ('34|server|engine', '자동화 중지·재시작·권한 해제·과거 답변 차단')]:
        if re.search(regex, names, re.I):
            checks.append(label)
    r['lines'].append('분리 시험본 점검 범위 · ' + ' / '.join(checks))
    r['lines'].append('실행 결과 대기 · 프로그램 수정·시험·운영 반영은 수행하지 않았습니다.')


def _backup(r, store, day, scope):
    enabled = care33._prefs(store)['backup']
    r['lines'].append('기존 자동 백업 설정 · ' + ('켜짐' if enabled else '꺼짐'))
    history = care33._history(store)
    failures = [e for e in care33._errors(store) if e['area'] == 'backup']
    latest = history[0][1].get('at', '') if history else ''
    r['lines'].append('마지막 성공 기록 · ' + (latest or '자료 없음'))
    if latest:
        r['sources'].append(history[0][0].name + '/manifest.json')
        if scope != 'history':
            folder, item = history[0]
            try:
                care33._verify_manifest(folder, item)
                for i in range(len(item['files'])):
                    encrypted = folder/f'{i:02}.ec33'
                    if encrypted.resolve() != encrypted or not encrypted.is_file() or not encrypted.stat().st_size:
                        raise ValueError()
            except _FAILURES:
                r['issues'].append('최근 백업 목록 또는 암호화 파일 확인 필요')
            else:
                r['lines'].append('최근 백업 목록 무결성·파일 존재 확인 · 복원 시험 별도')
    if failures:
        err = failures[0]
        r['lines'].append(f'최근 실패 기록 · {err["time"]} · {err["code"]}')
        r['sources'].append('diagnostics.json · backup · ' + err['time'])
        if err['time'] >= latest:
            r['issues'].append('마지막 실패 후 성공을 확인하지 못했습니다.')
    else:
        r['lines'].append('보존된 진단 이력에 백업 실패 기록 없음')
    if scope != 'history' and enabled and not any(x.get('at', '')[:10] == day for _, x in history):
        r['issues'].append(day + ' 자동 백업 성공 기록 없음')
    if not enabled:
        r['issues'].append('기존 자동 백업 설정이 꺼져 있습니다.')
    r['lines'].append('기존 백업 이력만 조회했습니다. 새 백업은 만들지 않았습니다.')


def build(kind, day, previous=None, *, store=None, drafts=None, scope=None):
    """Run exactly one allowed read-only recipe. The caller owns the transactional cursor."""
    scope = scope or ''
    if kind not in SCOPES or scope not in SCOPES[kind] or _day(day) != day:
        raise ValueError('업무 종류·기준일·조회 범위를 확인하세요.')
    store = Path(store or os.environ.get('MUI_STORE') or APP.parent/'보관함').absolute()
    if store.resolve() != store or str(store).startswith(('\\\\', '//')):
        raise ValueError('업무 보관함 위치를 확인하세요.')
    r = _result(f'{day} · {_TITLES[kind]}', _now().strftime('%Y-%m-%d %H:%M:%S'))
    prev = previous or {}
    if prev.get('scope', '') != scope:
        prev = {}
    r['cursor'] = dict(prev)
    guarded = kind in ('morning', 'tickets') or kind == 'agenda' and scope != 'calendar' or kind == 'settle' and scope != 'ledger'
    guard = grants(store) if guarded else None
    if kind == 'morning':
        yesterday = (dt.date.fromisoformat(day) - dt.timedelta(days=1)).isoformat()
        for tool in ('eco_receipts', 'eco_stock'):
            if not scope or tool == 'eco_' + scope:
                _run_section(r, _MCP[tool], _morning, store, yesterday, tool)
    elif kind == 'forms':
        _run_section(r, '자동작성 기록', _forms, store, scope, prev, drafts)
    elif kind == 'tickets':
        _run_section(r, '계근 전표', _tickets, store, day, scope, prev)
    elif kind in ('agenda', 'settle'):
        if kind == 'agenda' and scope != 'cash':
            r['lines'].append('직접 등록한 입찰 일정만 표시합니다. 신규 공고 자동 조회는 준비 중입니다.')
            _run_section(r, '업무 일정', _tasks, store, day)
            _run_section(r, '계약 색인', _contracts, store, day)
        if scope != 'plan':
            _run_section(r, '운영 원장', _ledger, store, day, kind == 'agenda', scope)
        if scope not in ('calendar', 'ledger'):
            _run_section(r, '수금계획', _cash, store, day)
        if kind == 'agenda' and not r['sources'] and not r['issues']:
            r['lines'].append('조회한 범위에서 오늘 또는 기한 경과 항목 없음')
    elif kind == 'journal':
        _journal(r, store, day, scope)
    elif kind in ('dev', 'verify'):
        _run_section(r, '프로그램·업무실', _program, kind, scope, prev)
    elif kind == 'backup':
        _run_section(r, '백업 이력', _backup, store, day, scope)
    if guarded and guard != grants(store):
        raise PermissionError('조회 중 읽기 권한이 변경되어 결과를 보류했습니다.')
    if not r['lines']:
        r['lines'].append('조회 가능한 기록이 없습니다.' if r['issues'] else '새 자료 없음')
    r['sources'] = list(dict.fromkeys(r['sources']))
    r['issues'] = list(dict.fromkeys(r['issues']))
    r['cursor'].update(scope=scope)
    return r

