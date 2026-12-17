"""계근 자료 연결 상태와 끊김 알림.

- 접속이 실패하면 10초 → 30초 → 1분 → 5분으로 간격을 늘려 다시 시도한다(바로 반복 접속하지 않음).
- 두 번 이어서 실패하면 알림 한 번, 다시 읽히면 ‘복구됨’ 알림 한 번.
- 접속은 되는데 근무 시간에 새 전표가 오래 없으면 계근대별로 알림 한 번(휴일·근무 시간 밖에는 알리지 않음).
- 알림에는 업체·차량·주소를 넣지 않는다.
"""
import datetime as dt
import json
import os
import re
import threading

BACKOFF = (10, 30, 60, 300)
SCALES = {'R': '원재료 입고', 'P': '제품 출고'}
QUIET = {'R': 180, 'P': 480}          # 분. 2026-06~12 실제 전표로 세면 입고 2시간은 25번, 3시간은 5번 울린다. 출고는 하루에도 몇 시간씩 빈다
WORK = (8, 18)                        # 월~금 08~18시
_KST = dt.timezone(dt.timedelta(hours=9))
_FIXED = {'01-01', '03-01', '05-05', '06-06', '08-15', '10-03', '10-09', '12-25'}
_MOVING = {'2026-02-16', '2026-02-17', '2026-02-18', '2026-03-02', '2026-05-25', '2026-08-17', '2026-09-24', '2026-09-25', '2026-10-05',
           '2027-02-08', '2027-02-09', '2027-05-13', '2027-08-16', '2027-09-14', '2027-09-15', '2027-09-16', '2027-10-04', '2027-10-11', '2027-12-27'}
_LOCK = threading.Lock()


def now():
    return dt.datetime.now(_KST).replace(tzinfo=None, microsecond=0)


def delay(fails):
    """이어서 실패한 횟수 → 다음 시도까지 초."""
    return BACKOFF[min(max(fails, 1), len(BACKOFF)) - 1]


def workday(day):
    return day.weekday() < 5 and day.strftime('%m-%d') not in _FIXED and day.isoformat() not in _MOVING


def quiet_minutes(last, at):
    """오늘 근무 시간 안에서 새 전표가 없던 분. 근무 시간이 아니면 0."""
    if not workday(at.date()) or not WORK[0] <= at.hour < WORK[1]:
        return 0
    start = at.replace(hour=WORK[0], minute=0, second=0)
    return max(0, int((at - max(start, last or start)).total_seconds() // 60))


def last_ticket(con, kind):
    """마지막 전표의 계근 시각(1차·2차 중 늦은 쪽)."""
    best = None
    for (payload,) in con.execute('SELECT payload FROM rows WHERE kind=? ORDER BY skey DESC LIMIT 60', (kind,)):
        r = json.loads(payload)
        for n in (1, 2):
            d, t = re.match(r'20\d\d-\d\d-\d\d', str(r.get(f'Scale_{n}_Date') or '')), re.search(r'\d\d:\d\d(?::\d\d)?', str(r.get(f'Scale_{n}_Time') or '')[-8:])
            if d and t:
                try:
                    v = dt.datetime.fromisoformat(d[0] + ' ' + t[0])
                except ValueError:
                    continue
                best = max(best, v) if best else v
    return best


def step(state, fails, note, lasts, at):
    """앞 상태 + 이번 읽기 결과 → (새 상태, 보낼 알림들). 저장·전송과 분리해 시험할 수 있게 한다."""
    s = dict(down=state.get('down'), quiet=dict(state.get('quiet') or {}), events=list(state.get('events') or []))
    send, stamp = [], at.isoformat(sep=' ')

    def event(kind, text):
        s['events'] = (s['events'] + [dict(at=stamp, kind=kind, text=text)])[-200:]
        send.append(text)
    if fails:
        d = dict(s['down'] or dict(since=stamp, told=False))
        d['note'] = note
        if fails >= 2 and not d['told']:
            d['told'] = True
            event('down', f"계근 자료 연결이 끊겼습니다({d['since'][5:16]}부터). 메인 컴퓨터가 켜져 있는지 확인하세요.")
        s['down'] = d
        return s, send
    if s['down']:
        if s['down'].get('told'):
            event('up', f"계근 자료 연결이 복구됐습니다({s['down']['since'][5:16]} ~ {stamp[11:16]}).")
        s['down'] = None
    for kind, name in SCALES.items():
        last = lasts.get(kind)
        seen, mark = last.isoformat(sep=' ') if last else '', s['quiet'].get(kind)
        if mark is not None and mark != seen:
            s['quiet'].pop(kind)
            event('resume', f'{name} 계근 기록이 다시 들어옵니다.')
            mark = None
        mins = quiet_minutes(last, at)
        if mark is None and mins >= QUIET[kind]:
            s['quiet'][kind] = seen
            event('quiet', f'{name} 계근 기록이 근무 시간에 {mins // 60}시간 넘게 들어오지 않았습니다.')
    return s, send


def _file(store):
    from . import cas331
    return cas331.location(store) / 'link421.json'


def load(store):
    try:
        v = json.loads(_file(store).read_text('utf-8'))
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def after_read(store, con, fails, note=''):
    """계근 자료를 한 번 읽은 뒤(성공·실패 모두) 부른다."""
    with _LOCK:
        old = load(store)
        new, send = step(old, fails, note, {} if fails else {k: last_ticket(con, k) for k in SCALES}, now())
        if new != dict(down=old.get('down'), quiet=old.get('quiet') or {}, events=old.get('events') or []):
            p = _file(store)
            tmp = p.with_suffix('.tmp')
            tmp.write_text(json.dumps(new, ensure_ascii=False, indent=1), 'utf-8')
            os.replace(tmp, p)
    if send:
        _tell(store, send)
    return send


def _tell(store, texts):
    from . import care33
    if os.name != 'nt' or os.environ.get('MUI_NO_BROWSER') or not care33._prefs(store)['notifications']:
        return
    threading.Thread(target=lambda: [care33._tray(1, text=t) for t in texts], daemon=True, name='link-alert').start()


def status(store, con):
    """화면용: 계근대별 마지막 기록과 지금 문제."""
    s, at, rows = load(store), now(), []
    for kind, name in SCALES.items():
        last = last_ticket(con, kind)
        mins = quiet_minutes(last, at)
        state = 'down' if s.get('down') else 'quiet' if mins >= QUIET[kind] else 'ok'
        rows.append(dict(kind=kind, name=name, lastAt=last.isoformat(sep=' ')[:16] if last else '', state=state, quietMinutes=mins, limitMinutes=QUIET[kind]))
    down = s.get('down') or None
    return dict(state='down' if down else 'quiet' if any(r['state'] == 'quiet' for r in rows) else 'ok', down=down and dict(since=down['since'][:16]),
                scales=rows, events=list(reversed(s.get('events') or []))[:30])
