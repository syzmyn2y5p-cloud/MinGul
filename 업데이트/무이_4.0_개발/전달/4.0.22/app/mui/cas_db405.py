"""4.0.5 카스 계근 DB 직접 읽기(읽기 전용).

- 메인 컴퓨터 SQL Server(ECO_DB21)의 입고(R_list_ScaleOk)·출고(P_list_ScaleOk)를 읽기 전용 계정으로 읽는다.
- 계정은 메인 컴퓨터에서 ‘카스DB_연결\\1_메인컴퓨터_읽기계정_만들기.cmd’로 한 번 만들고(관리자 sa는 쓰지 않음),
  밍굴컴에서 ‘2_이컴퓨터_계근DB_연결.cmd’로 연결 정보를 윈도우 사용자 보호(DPAPI)로 저장한다.
  저장 위치는 설치 폴더 밖 %LOCALAPPDATA%\\EcoEnergy 이다. 이 모듈은 비밀번호를 읽지도 저장하지도 않는다.
- 필요한 열(날짜·시각·중량·업체·현장·품목·구분)만 조회한다. 차량번호·기사 이름·전화는 조회하지 않는다.
- 카스 DB·기존 엑셀·백업은 바꾸지 않는다. 읽은 전표는 보관함 cas331\\db405.sqlite 에만 둔다.
- 일보 대조 전이라 DB 전표는 ‘잠정’으로 표시한다. 화면에 ‘연동 완료’를 쓰지 않는다.
"""
import atexit
import base64
import datetime as dt
import hashlib
import json
import os
import queue
import re
import sqlite3
import subprocess
import threading
import time
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path

NAME = '카스 계근 DB(읽기 전용)'
GROUPS = {'미이용', '연료용', '연료용펠릿'}
EVERY = 60             # 4.0.8: 1분마다 새 전표 확인(밍굴 12-16 15:37)
VIEW = '4.0.9'         # 전표 판정 규칙이 바뀌면 집계를 다시 만들도록 지문에 넣는다
REREAD = 500           # 2차 계근·수정이 늦게 들어오는 최근 전표는 매번 다시 읽는다
TOP = 5000
_LOCK = threading.Lock()
_NEXT = {}             # 보관함별 다음에 읽을 시각
_FAILS = {}            # 보관함별 이어서 실패한 횟수
_LAST_COLUMNS = {}
PRICE = re.compile(r'(?i)danga|price|amt|amount|money|cost|kumak|gumak|단가|금액')       # 4.0.8: 표별로 보이는 열 이름(이름만, 값 없음) · 단가 열 확인용


# PowerShell 본문. 설치 묶음에는 .ps1 파일을 넣지 않고 이 글을 -EncodedCommand로 넘긴다(실행 정책과 무관).
# 종류·시작 번호·개수는 표준 입력으로 한 줄씩 넘긴다(4.0.22: 접속 재사용). 연결 정보·비밀번호는 PowerShell이 %LOCALAPPDATA%\\EcoEnergy 에서 직접 읽는다.
READER_PS = r"""$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
function Done($obj) { [Console]::Out.WriteLine(($obj | ConvertTo-Json -Compress -Depth 4)); [Console]::Out.Flush() }
$stage = 'open'; $cn = $null
try {
  $dir = Join-Path $env:LOCALAPPDATA 'EcoEnergy'
  $cfg = Get-Content -Raw -Encoding UTF8 (Join-Path $dir 'cas_db405.json') | ConvertFrom-Json
  $cred = Import-Clixml (Join-Path $dir 'cas_db405.cred.xml')
  $pw = $cred.Password; $pw.MakeReadOnly()
  $sc = New-Object System.Data.SqlClient.SqlCredential($cred.UserName, $pw)
  # PowerShell은 연결 문자열 도우미의 속성·색인을 사전처럼 바꿔 버려 오류가 나므로 글로 직접 만든다.
  $srv = ([string]($cfg.server)).Trim(); if ($srv -match '[;="'']') { throw '컴퓨터 이름에 쓸 수 없는 글자가 있습니다.' }
  $connText = 'Data Source=' + $srv + ';Initial Catalog=ECO_DB21;Encrypt=True;TrustServerCertificate=True;Connect Timeout=15;Application Name=EcoEnergy-ReadOnly'
  $cn = New-Object System.Data.SqlClient.SqlConnection($connText, $sc)
  $cn.Open()
  # 4.0.22: 접속 하나를 계속 쓴다. 앱이 ‘R 100 5000’처럼 한 줄씩 묻고, 앱이 꺼지면(입력이 끝나면) 접속을 닫는다.
  while ($null -ne ($ask = [Console]::In.ReadLine())) {
  $part = $ask.Trim().Split(' '); if ($part.Count -ne 3) { break }
  $stage = 'query'; $Kind = $part[0]; $Since = [int64]$part[1]; $Top = [int]$part[2]
  $table = if ($Kind -eq 'R') { 'R_list_ScaleOk' } else { 'P_list_ScaleOk' }
  $want = if ($Kind -eq 'R') {
    @('SKey','Scale_1_Date','Scale_1_Time','Scale_1_Weight','Scale_2_Date','Scale_2_Time','Scale_2_Weight','ReduWeight','RealWeight','StageNm','WCompNm','GubunNm','GroupNm','GoodNm','DMark')
  } else {
    @('SKey','Scale_1_Date','Scale_1_Time','Scale_1_Weight','Scale_2_Date','Scale_2_Time','Scale_2_Weight','ReduWeight','RealWeight','ReduRate','FinalWeight','CustomNm','AreaNm','GoodNm','DMark')
  }
  # 읽기 권한을 받은 열만 보인다. 받은 열과 필요한 열이 겹치는 것만 조회한다.
  $m = $cn.CreateCommand()
  $m.CommandText = 'SELECT name FROM sys.columns WHERE object_id = OBJECT_ID(@t)'
  [void]$m.Parameters.AddWithValue('@t', 'dbo.' + $table)
  $have = @{}
  $rd = $m.ExecuteReader(); while ($rd.Read()) { $have[$rd.GetString(0)] = 1 }; $rd.Close()
  # 4.0.8: 단가·금액 열(권한을 받은 것만)도 같이 읽는다. 통계용.
  $price = @($have.Keys | Where-Object { $_ -match '(?i)danga|price|amt|amount|money|cost|kumak|gumak|단가|금액' -and $_ -notmatch '(?i)car|driver|tel|phone|hp' })
  $cols = @(@($want) + $price | Where-Object { $have.ContainsKey($_) } | Select-Object -Unique)
  if (-not ($cols -contains 'SKey')) { throw ($table + ' 읽기 권한이 없습니다. 메인 컴퓨터 설정을 다시 실행하세요.') }
  $q = $cn.CreateCommand()
  $q.CommandTimeout = 60
  $q.CommandText = 'SELECT TOP (@top) ' + (($cols | ForEach-Object { '[' + $_ + ']' }) -join ',') + ' FROM dbo.[' + $table + '] WHERE SKey > @since ORDER BY SKey'
  [void]$q.Parameters.AddWithValue('@top', $Top)
  [void]$q.Parameters.AddWithValue('@since', $Since)
  $rows = New-Object System.Collections.ArrayList
  $rd = $q.ExecuteReader()
  while ($rd.Read()) {
    $o = [ordered]@{}
    for ($i = 0; $i -lt $rd.FieldCount; $i++) {
      $v = $rd.GetValue($i)
      if ($v -is [DBNull]) { $v = $null }
      elseif ($v -is [DateTime]) { $v = $v.ToString('yyyy-MM-dd HH:mm:ss') }
      elseif ($v -is [TimeSpan]) { $v = $v.ToString() }
      elseif ($v -is [decimal] -or $v -is [double] -or $v -is [single]) { $v = $v.ToString([Globalization.CultureInfo]::InvariantCulture) }
      elseif ($v -is [string]) { $v = $v.Trim() }
      $o[$rd.GetName($i)] = $v
    }
    [void]$rows.Add($o)
  }
  $rd.Close()
  Done @{ ok = $true; kind = $Kind; columns = $cols; visible = @($have.Keys | Sort-Object); price = $price; rows = $rows.ToArray() }
  }
} catch {
  $msg = $_.Exception.Message
  if ($_.Exception.InnerException) { $msg = $_.Exception.InnerException.Message }
  Done @{ ok = $false; stage = $stage; error = [string]$msg }
} finally { if ($cn) { $cn.Dispose() } }
"""


def config_dir():
    return Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local')) / 'EcoEnergy'


def configured():
    d = config_dir()
    return (d / 'cas_db405.json').is_file() and (d / 'cas_db405.cred.xml').is_file()


def _path(store):
    from . import cas331
    base = cas331.location(store)
    base.mkdir(parents=True, exist_ok=True)
    return base / 'db405.sqlite'


def _open(store):
    con = sqlite3.connect(str(_path(store)), timeout=6)
    con.executescript('''
      CREATE TABLE IF NOT EXISTS rows(kind TEXT, skey INTEGER, payload TEXT, seen TEXT, PRIMARY KEY(kind, skey));
      CREATE TABLE IF NOT EXISTS runs(at TEXT, kind TEXT, ok INTEGER, got INTEGER, note TEXT);
    ''')
    return con


def _now():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))


class ReadError(RuntimeError):
    """stage: 'open'(접속 안 됨) · 'query'(접속 뒤 조회 오류)"""
    def __init__(self, message, stage='open'):
        super().__init__(message)
        self.stage = stage


class _Reader:
    """PowerShell(.NET SqlClient) 하나와 DB 접속 하나를 앱이 켜진 동안 계속 쓴다. 오류가 나면 닫고 다음 시도 때 새로 연다."""
    def __init__(self):
        flags = 0x08000000 if os.name == 'nt' else 0          # CREATE_NO_WINDOW
        encoded = base64.b64encode(READER_PS.encode('utf-16-le')).decode('ascii')
        self.p = subprocess.Popen(['powershell', '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=flags)
        self.lines = queue.Queue()
        threading.Thread(target=self._pump, daemon=True, name='weigh-reader').start()

    def _pump(self):
        for line in self.p.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def ask(self, text, timeout=120):
        try:
            self.p.stdin.write((text + '\n').encode('ascii'))
            self.p.stdin.flush()
        except OSError:
            pass                                               # 접속 단계에서 끝났으면 아래에서 그 오류 줄을 읽는다
        line = self.lines.get(timeout=timeout)
        return line

    def close(self):
        try:
            self.p.stdin.close()                               # 입력이 끝나면 PowerShell이 접속을 닫고 끝난다
        except OSError:
            pass
        try:
            self.p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.p.kill()


_READER = None


def close():
    """열어 둔 접속을 닫는다(오류가 났을 때, 앱이 끝날 때)."""
    global _READER
    reader, _READER = _READER, None
    if reader:
        reader.close()


atexit.register(close)


def _query(kind, since):
    """한 묶음을 읽는다. 연결 정보·비밀번호는 PowerShell이 DPAPI 파일에서 직접 읽는다."""
    global _READER
    if kind not in ('R', 'P'):
        raise ValueError('kind')
    try:
        if _READER is None or _READER.p.poll() is not None:
            close()
            _READER = _Reader()
        line = _READER.ask(f'{kind} {int(since)} {int(TOP)}')
    except (OSError, queue.Empty) as exc:
        close()
        raise ReadError('계근 DB 조회 시간 초과 또는 실행 실패 (' + type(exc).__name__ + ')') from exc
    try:
        data = json.loads(line.decode('utf-8-sig', 'replace')) if line else {}
    except ValueError:
        data = {}
    if not data.get('ok'):
        close()
        message = str(data.get('error') or '알 수 없는 오류')
        message = re.sub(r'(?i)(server|data source|서버)\s*[=:]\s*[^;,\s]+', r'\1=…', message)   # 주소는 남기지 않는다
        raise ReadError(message[:200], str(data.get('stage') or 'open'))
    _LAST_COLUMNS[kind] = dict(read=data.get('columns') or [], visible=data.get('visible') or [], price=data.get('price') or [])
    return data.get('rows') or []


def tick(store, force=False):
    """1분마다(또는 force) 새 전표를 읽는다. 연결 전이거나 윈도우가 아니면 아무것도 하지 않는다."""
    if os.name != 'nt' or not configured():
        return False
    if not force and time.time() < _NEXT.get(str(store), 0):
        return False
    if not _LOCK.acquire(blocking=False):
        return False
    try:
        _NEXT[str(store)] = time.time() + EVERY
        failed, note = False, ''
        at = _now().strftime('%Y-%m-%d %H:%M:%S')
        with closing(_open(store)) as con, con:
            for kind in ('R', 'P'):
                got = 0
                if failed:                                    # 접속이 안 되면 바로 또 접속하지 않는다
                    con.execute('INSERT INTO runs VALUES(?,?,?,?,?)', (at, kind, 0, 0, note))
                    continue
                try:
                    top = con.execute('SELECT MAX(skey) FROM rows WHERE kind=?', (kind,)).fetchone()[0] or 0
                    since = max(0, top - REREAD)
                    for _ in range(20):                       # 처음에는 수만 건이라 여러 묶음으로 나눠 읽는다
                        rows = _query(kind, since)
                        for r in rows:
                            key = int(r.get('SKey'))
                            text = json.dumps(r, ensure_ascii=False, sort_keys=True)
                            old = con.execute('SELECT payload FROM rows WHERE kind=? AND skey=?', (kind, key)).fetchone()
                            if not old or old[0] != text:          # 4.0.8: 바뀐 전표만 쓰고 센다(집계는 바뀔 때만 다시)
                                con.execute('INSERT OR REPLACE INTO rows VALUES(?,?,?,?)', (kind, key, text, at))
                                got += 1
                            since = max(since, key)
                        if len(rows) < TOP:
                            break
                    con.execute('INSERT INTO runs VALUES(?,?,?,?,?)', (at, kind, 1, got, ''))
                except Exception as exc:  # noqa: BLE001
                    note = note or str(exc)[:200]
                    failed = getattr(exc, 'stage', 'query') == 'open'
                    con.execute('INSERT INTO runs VALUES(?,?,?,?,?)', (at, kind, 0, got, str(exc)[:200]))
            con.execute('DELETE FROM runs WHERE ok=1 AND rowid NOT IN (SELECT rowid FROM runs ORDER BY rowid DESC LIMIT 200)')
            con.execute('DELETE FROM runs WHERE rowid NOT IN (SELECT rowid FROM runs ORDER BY rowid DESC LIMIT 2000)')   # 실패 기록은 오래 둔다
        from . import link421
        fails = _FAILS[str(store)] = _FAILS.get(str(store), 0) + 1 if note else 0
        if fails:
            _NEXT[str(store)] = time.time() + link421.delay(fails)
        try:
            with closing(_open(store)) as con:
                link421.after_read(store, con, fails, note)
        except Exception as exc:  # noqa: BLE001  알림이 안 돼도 자료 읽기는 계속한다
            print('계근 연결 알림 보류', type(exc).__name__)
        if _LAST_COLUMNS:
            try:
                (_path(store).parent / 'db405_columns.json').write_text(json.dumps(dict(_LAST_COLUMNS, at=at), ensure_ascii=False, indent=1), 'utf-8')
            except OSError:
                pass
        return True
    finally:
        _LOCK.release()


def wait(store):
    """다음에 읽을 때까지 남은 초(1~EVERY)."""
    return min(EVERY, max(1, _NEXT.get(str(store), 0) - time.time()))


def status(store):
    """화면 표시용 상태. ‘연동 완료’라는 말은 쓰지 않는다."""
    info = dict(configured=configured(), windows=os.name == 'nt', state='설정 전', message='', lastAt='', counts={}, lastTicket='')
    if not info['configured']:
        info['message'] = ('메인 컴퓨터에서 카스DB_연결\\1_메인컴퓨터_읽기계정_만들기.cmd를 한 번 실행한 뒤, '
                           '이 컴퓨터에서 2_이컴퓨터_계근DB_연결.cmd를 실행하면 계근 DB를 직접 읽습니다.')
        return info
    try:
        with closing(_open(store)) as con:
            runs = con.execute('SELECT at, kind, ok, got, note FROM runs ORDER BY rowid DESC LIMIT 2').fetchall()
            for kind in ('R', 'P'):
                info['counts'][kind] = con.execute('SELECT COUNT(*) FROM rows WHERE kind=?', (kind,)).fetchone()[0]
    except sqlite3.Error:
        runs = []
    try:
        from . import link421
        with closing(_open(store)) as con:
            info['link'] = link421.status(store, con)
    except Exception:  # noqa: BLE001
        info['link'] = None
    if not runs:
        info.update(state='연결 정보 저장됨 · 첫 읽기 대기', message='1분 안에 처음 읽습니다.')
        return info
    info['lastAt'] = runs[0][0]
    bad = [r for r in runs if not r[2]]
    if bad:
        info.update(state='읽기 실패', message=bad[0][4] or '연결을 확인하세요.')
    else:
        info.update(state='읽는 중(잠정)', message='DB 전표는 계근 일보와 대조 전이라 잠정입니다.')
    return info


def _grams(v):
    if v is None or str(v).strip() == '':
        raise ValueError()
    q = Decimal(str(v).replace(',', '').strip()) * 1000
    if not q.is_finite() or q < 0:
        raise ValueError()
    return int(q.to_integral_value())


def _day(v):
    s = str(v or '').strip()
    m = re.match(r'(\d{4})[-./]?(\d{1,2})[-./]?(\d{1,2})', s)
    if not m:
        raise ValueError()
    return dt.date(int(m[1]), int(m[2]), int(m[3])).isoformat()


def _clock(v):
    s = str(v or '').strip()
    m = re.search(r'(\d{1,2}):(\d{2})(?::(\d{2}))?', s) or re.fullmatch(r'(\d{2})(\d{2})(\d{2})?', s)
    if not m:
        raise ValueError()
    return dt.time(int(m[1]), int(m[2]), int(m[3] or 0)).isoformat()


def ticket(r):
    """입고 한 줄 → 원재료 입고 전표(cas_tickets331과 같은 모양). 제외하면 (None, 사유)."""
    mark = str(r.get('DMark') or '').strip().upper()
    if mark in ('1', 'Y', 'D', '삭제', '취소'):
        return None, 'cancelled'
    # 4.0.6: 카스 ECO_DB21의 정상 전표 표시는 'I'(등록). 12-16 실제 DB 46,577건 = I 46,202 · D 375.
    if mark not in ('', '0', 'N', 'I', 'U'):
        return None, 'unknown'
    group, item, company = (str(r.get(k) or '').strip() for k in ('GubunNm', 'GoodNm', 'WCompNm'))
    if group and group not in GROUPS:
        return None, 'other_group'
    if not company:
        return None, 'unlinked'
    try:
        first = _clock(r.get('Scale_1_Time'))
        second_day = r.get('Scale_2_Date') or r.get('Scale_1_Date')
        day = _day(second_day)
        if day < '2000-01-01' and r.get('Scale_1_Date'):     # 4.0.8: 카스 빈 날짜(1899-12-30)는 1차 계근일로
            day = _day(r.get('Scale_1_Date'))
        last = _clock(r.get('Scale_2_Time'))
    except (ValueError, TypeError):
        return None, 'planned'                      # 2차 계근 전
    try:
        a, b, net = _grams(r.get('Scale_1_Weight')), _grams(r.get('Scale_2_Weight')), _grams(r.get('RealWeight'))
        cut = _grams(r.get('ReduWeight') or 0)
    except (ValueError, InvalidOperation):
        return None, 'invalid_weight'
    if a < b:
        # 4.0.8: 2022년 전표 2,078건은 1·2차 중량 순서만 바뀌고(2차 − 1차 − 감량 = 실중량) 구분은 미이용 → 정상 입고로 본다.
        if a <= 0 or net <= 0 or b - a - cut != net:
            return None, 'outbound'
        a, b = b, a
    if b <= 0 or net <= 0 or a - b - cut != net:
        return None, 'invalid_weight'
    return dict(date=day, time=last, first=first, company=company, item=item or '미기재', group=group or '미기재',
                grams=net, key='db:R:' + str(r.get('SKey')), row=int(r.get('SKey')), sheet='계근 자료',
                verified=False, verification='db_provisional'), ''


_RECORD = {}


def record(store):
    """cas331 집계에 넣을 입고 전표 묶음. 읽은 적이 없으면 None. 4.0.8: 바뀌지 않았으면 앞 결과를 그대로 쓴다(1분 주기)."""
    if not _path(store).is_file():
        return None
    with closing(_open(store)) as con:
        key = (VIEW,) + tuple(con.execute("SELECT COUNT(*), MAX(skey), MAX(seen) FROM rows WHERE kind='R'").fetchone())
    cached = _RECORD.get(str(_path(store)))
    if cached and cached[0] == key:
        return cached[1]
    out = _record(store)
    _RECORD[str(_path(store))] = (key, out)
    return out


def _record(store):
    with closing(_open(store)) as con:
        rows = con.execute("SELECT payload FROM rows WHERE kind='R' ORDER BY skey").fetchall()
        last = con.execute("SELECT MAX(seen) FROM rows WHERE kind='R'").fetchone()
    if not rows:
        return None
    tickets, rejected = [], []
    for (payload,) in rows:
        r = json.loads(payload)
        t, why = ticket(r)
        if t:
            tickets.append(t)
        else:
            day = ''
            try:
                day = _day(r.get('Scale_2_Date') or r.get('Scale_1_Date'))
            except (ValueError, TypeError):
                pass
            rejected.append(dict(date=day, company=str(r.get('WCompNm') or ''), reason=why, key='db:R:' + str(r.get('SKey'))))
    stamp = hashlib.sha256(json.dumps([VIEW, len(rows), rows[-1][0], last and last[0]], ensure_ascii=False).encode()).hexdigest()[:24]
    warnings = ['계근 전표는 계근 일보와 대조 전이라 잠정입니다.']
    payload = dict(kind='ticket', rows=len(rows), stocks=[], warnings=warnings, tickets=tickets, rejected=rejected,
                   excluded=len(rejected), auditComplete=True, ticketRows=len(rows))
    return dict(stamp='db:' + stamp, payload=payload)


# ---------------------------------------------------------------- 4.0.8 원재료 입고 화면(입고 원장·목록·보류·가져오기 기록)
_VIEW = {}
HOLD = {'planned': '2차 계근 전(계근 중)', 'invalid_weight': '중량 검산 불일치(1차 − 2차 − 감량 ≠ 실중량)', 'outbound': '2차가 더 무겁고 검산도 맞지 않음',
        'unlinked': '납품업체 없음', 'unknown': '삭제 표시를 알 수 없음'}
SKIP = {'cancelled': '계근에서 삭제한 전표', 'other_group': '원재료 구분이 아님(부산물·유류·내부용 등)'}


def _kg(g):
    from .intake import kg_text
    return kg_text(g)


def _when(r, n):
    return ' '.join(x for x in (str(r.get(f'Scale_{n}_Date') or '')[:10], str(r.get(f'Scale_{n}_Time') or '')[-8:]) if x).strip()


def _num(v):
    try:
        return _grams(v)
    except (ValueError, InvalidOperation):
        return None


def _public(r, t=None, why=''):
    a, b, net, cut = _num(r.get('Scale_1_Weight')), _num(r.get('Scale_2_Weight')), _num(r.get('RealWeight')), _num(r.get('ReduWeight') or 0)
    if a is not None and b is not None and a < b:
        a, b = b, a                                   # 총중량 = 무거운 쪽
    gross_net = a - b if a is not None and b is not None and b > 0 else None
    day = t['date'] if t else ''
    if not day:
        try:
            day = _day(r.get('Scale_2_Date') or r.get('Scale_1_Date'))
        except (ValueError, TypeError):
            day = ''
    skey = str(r.get('SKey'))
    return dict(id='db-' + skey, db=True, site='에코에너지원', scale='카스', date=day, ticketNo=skey, keyKind='DB', plate='', trip='',
                grossKg=_kg(a), tareKg=_kg(b) if b else None, deductKg=_kg(cut) if cut else None, netKg=_kg(gross_net), acceptKg=_kg(net),
                netG=gross_net or 0, acceptG=(t['grams'] if t else 0), unit='kg', grossAt=_when(r, 1), tareAt=_when(r, 2),
                supplier=str(r.get('WCompNm') or ''), origin=str(r.get('StageNm') or ''), item=str(r.get('GoodNm') or ''),
                cat1=str(r.get('GubunNm') or ''), cat2=str(r.get('GroupNm') or ''), workCode='', note='',
                status='잠정' if t else '보류', method='계근 자료', why=why,
                reason=('2차 계근 기록 없음(완료되지 않은 전표)' if why == 'planned' and day and day < (_now().date() - dt.timedelta(days=1)).isoformat() else HOLD.get(why) or SKIP.get(why) or ''),
                batchNo='', file='계근 자료', row=skey, prices={k: r[k] for k in r if PRICE.search(k) and r[k] not in (None, '')},
                price=None, amount=None, priceBasis='', priceSure=False, priceSrc='')


def view(store):
    """계근 DB 입고 전표를 화면용으로 나눈다(정상 · 보류 · 제외). 읽은 적이 없으면 None. 바뀔 때만 다시 만든다."""
    path = _path(store)
    if not path.is_file():
        return None
    with closing(_open(store)) as con:
        key = con.execute("SELECT COUNT(*), MAX(skey), MAX(seen) FROM rows WHERE kind='R'").fetchone()
        runs = con.execute('SELECT at, kind, ok, got, note FROM runs ORDER BY rowid DESC LIMIT 200').fetchall()
        if not key[0]:
            return None
        cached = _VIEW.get(str(path))
        if cached and cached[0] == (VIEW,) + tuple(key):
            data = cached[1]
        else:
            ok, hold, skip = [], [], []
            for (payload,) in con.execute("SELECT payload FROM rows WHERE kind='R' ORDER BY skey"):
                r = json.loads(payload)
                t, why = ticket(r)
                item = _public(r, t, why)
                (ok if t else hold if why in HOLD else skip).append(item)
            data = dict(ok=ok, hold=hold, skip=skip, out=con.execute("SELECT COUNT(*) FROM rows WHERE kind='P'").fetchone()[0])
            _VIEW[str(path)] = ((VIEW,) + tuple(key), data)
    try:                                               # 4.0.9: 단가 자료가 바뀌었을 때만 단가·금액을 다시 붙인다
        from . import prices409
        pst = prices409.stamp(store)
        if data.get('priceStamp') != pst:
            prices409.attach(store, data['ok'])
            data['priceStamp'] = pst
    except Exception:  # noqa: BLE001  단가를 못 붙여도 입고 전표는 보여 준다
        data['priceStamp'] = None
    return dict(data, runs=[dict(at=a, kind='입고' if k == 'R' else '출고', ok=bool(o), got=g, note=n) for a, k, o, g, n in runs])


def summary(v):
    """원재료 입고 화면 네 칸(전표·실중량·보류·읽기)."""
    ok = v['ok']
    net = sum(x['netG'] for x in ok)
    acc = sum(x['acceptG'] for x in ok)
    good = [r for r in v['runs'] if r['ok']]
    priced = [x for x in ok if x.get('price')]
    pg = sum(x['acceptG'] for x in priced)
    money = sum(x['amount'] or 0 for x in priced)
    return dict(pricedG=pg, sureG=sum(x['acceptG'] for x in priced if x.get('priceSure')), amount=money,
                avgPrice=round(money / (pg / 1e6)) if pg else None, unpriced=len(ok) - len(priced),
                tickets=len(ok), netKg=_kg(net), netG=net, acceptKg=_kg(acc), acceptG=acc, skipped=len(v['skip']),
                **hold_counts(v),
                skipCancelled=sum(1 for x in v['skip'] if x['why'] == 'cancelled'), outRows=v['out'],
                reads=len(good), lastAt=good[0]['at'] if good else '', first=ok[0]['date'] if ok else '', last=max((x['date'] for x in ok), default=''))


def search(v, q=None, date_from=None, date_to=None, limit=2000, exact=None):
    """조건에 맞는 정상 전표(최근 것부터 limit건, 화면에는 날짜순). exact: {cat1·cat2·item·supplier·itemGroup·priceBasis: 값} 정확히 같은 것만(4.0.12)."""
    q = (q or '').strip()
    exact = {k: v_ for k, v_ in (exact or {}).items() if v_}
    items = [x for x in v['ok'] if (not date_from or x['date'] >= date_from) and (not date_to or x['date'] <= date_to)
             and all((item_group(x) if k == 'itemGroup' else x.get(k) or '(빈칸)') == val for k, val in exact.items())
             and (not q or any(q in str(x.get(k) or '') for k in ('ticketNo', 'supplier', 'origin', 'item', 'cat1', 'cat2', 'priceBasis')))]
    items.sort(key=lambda x: (x['date'], x['grossAt'], int(x['ticketNo'])))
    total = dict(count=len(items), netG=sum(x['netG'] for x in items), acceptG=sum(x['acceptG'] for x in items),
                 amount=sum(x.get('amount') or 0 for x in items), pricedG=sum(x['acceptG'] for x in items if x.get('price')))
    return items[-int(limit):], total


def detail(store, tid):
    skey = int(str(tid).replace('db-', '', 1))
    with closing(_open(store)) as con:
        row = con.execute("SELECT payload, seen FROM rows WHERE kind='R' AND skey=?", (skey,)).fetchone()
    if not row:
        raise ValueError('계근 DB에서 그 전표를 찾지 못했습니다.')
    r = json.loads(row[0])
    t, why = ticket(r)
    shown = {k: r.get(k) for k in sorted(r)}            # 차량·기사 열은 처음부터 읽지 않는다
    pub = _public(r, t, why)
    if t:
        try:                                            # 4.0.9: 목록과 같은 규칙으로 단가·금액
            from . import prices409
            prices409.attach(store, [pub])
        except Exception:  # noqa: BLE001
            pass
    return dict(ticket=pub, raw=shown, seen=row[1])


def price_columns(store):
    """마지막으로 읽을 때 본 단가·금액 열(이름만). 아직 모르면 None."""
    try:
        return json.loads((_path(store).parent / 'db405_columns.json').read_text('utf-8'))
    except (OSError, ValueError):
        return None


BY = {'supplier': '납품업체', 'item': '품목', 'cat1': '구분', 'cat2': '분류', 'origin': '소재지', 'month': '월', 'day': '일',
      'supplierItem': '업체·품목', 'priceBasis': '단가 근거'}


def stats(v, by='supplier', date_from=None, date_to=None, q=None):
    """정상 전표 통계(건수·실중량·순중량, 단가·금액 열이 있으면 합계·가중평균)."""
    if by not in BY:
        by = 'supplier'
    q = (q or '').strip()
    groups = {}
    for x in v['ok']:
        if (date_from and x['date'] < date_from) or (date_to and x['date'] > date_to):
            continue
        if q and not any(q in str(x.get(k) or '') for k in ('ticketNo', 'supplier', 'origin', 'item', 'cat1', 'cat2', 'priceBasis')):
            continue
        key = (x['date'][:7] if by == 'month' else x['date'] if by == 'day' else f"{x['supplier']} · {x['item']}" if by == 'supplierItem'
               else (x.get(by) or '(빈칸)'))
        g = groups.setdefault(key, dict(key=key, count=0, acceptG=0, netG=0, first=x['date'], last=x['date'], suppliers=set(), money={},
                                        amount=0, pricedG=0, sureG=0, prices=set()))
        if x.get('price'):
            g['amount'] += x['amount'] or 0
            g['pricedG'] += x['acceptG']
            g['sureG'] += x['acceptG'] if x.get('priceSure') else 0
            g['prices'].add(x['price'])
        g['count'] += 1
        g['acceptG'] += x['acceptG']
        g['netG'] += x['netG']
        g['first'], g['last'] = min(g['first'], x['date']), max(g['last'], x['date'])
        g['suppliers'].add(x['supplier'])
        for col, val in (x.get('prices') or {}).items():
            try:
                n = float(str(val).replace(',', ''))
            except ValueError:
                continue
            m = g['money'].setdefault(col, [0.0, 0.0, 0])          # 합계, 중량가중 합, 건수
            m[0] += n
            m[1] += n * x['acceptG']
            m[2] += 1
    rows = []
    for g in groups.values():
        money = {col: dict(sum=round(s, 2), weighted=round(w / g['acceptG'], 4) if g['acceptG'] else None, count=c) for col, (s, w, c) in g['money'].items()}
        rows.append(dict(key=g['key'], count=g['count'], acceptG=g['acceptG'], netG=g['netG'], acceptT=round(g['acceptG'] / 1e6, 2),
                         first=g['first'], last=g['last'], suppliers=len(g['suppliers']), money=money,
                         amount=g['amount'], pricedG=g['pricedG'], sureG=g['sureG'], pricedPct=round(g['pricedG'] * 100 / g['acceptG'], 1) if g['acceptG'] else 0,
                         avgPrice=round(g['amount'] / (g['pricedG'] / 1e6)) if g['pricedG'] else None,
                         minPrice=min(g['prices']) if g['prices'] else None, maxPrice=max(g['prices']) if g['prices'] else None))
    rows.sort(key=lambda r: r['key'] if by in ('month', 'day') else -r['acceptG'])
    tp = sum(r['pricedG'] for r in rows)
    ta = sum(r['amount'] for r in rows)
    return dict(by=by, label=BY[by], rows=rows, total=dict(count=sum(r['count'] for r in rows), acceptG=sum(r['acceptG'] for r in rows),
                                                          amount=ta, pricedG=tp, sureG=sum(r['sureG'] for r in rows),
                                                          avgPrice=round(ta / (tp / 1e6)) if tp else None))


def missing(v, date_from=None, limit=60):
    """단가가 없는 업체·품목(중량 큰 것부터). 화면 '단가표'에서 바로 넣을 수 있게."""
    g = {}
    for x in v['ok']:
        if x.get('price') or (date_from and x['date'] < date_from):
            continue
        k = (x['supplier'], x['item'])
        r = g.setdefault(k, dict(supplier=x['supplier'], item=x['item'], count=0, acceptG=0, first=x['date'], last=x['date'], origins=set()))
        r['count'] += 1
        r['acceptG'] += x['acceptG']
        r['first'], r['last'] = min(r['first'], x['date']), max(r['last'], x['date'])
        r['origins'].add(x['origin'])
    rows = sorted(g.values(), key=lambda r: -r['acceptG'])[:limit]
    for r in rows:
        r['origins'] = len(r['origins'])
        r['acceptT'] = round(r['acceptG'] / 1e6, 2)
    return rows


# ---------------------------------------------------------------- 4.0.11 보류 최신화 · 연도·월별 입고
def hold_kind(h, today=None):
    """계근 DB 보류 → 'weighing'(오늘·어제 2차 계근 전) · 'check'(1년 안, 확인할 것) · 'old'(1년 지난 미정리)."""
    today = today or _now().date()
    day = h.get('date') or ''
    if h.get('why') == 'planned' and day >= (today - dt.timedelta(days=1)).isoformat():
        return 'weighing'
    if day and day < (today - dt.timedelta(days=365)).isoformat():
        return 'old'
    return 'check'


HOLD_KIND = {'weighing': '계근 중', 'check': '확인 필요', 'old': '지난 미정리(1년 넘음)'}


def hold_counts(v):
    c = {'weighing': 0, 'check': 0, 'old': 0}
    for h in v['hold']:
        c[hold_kind(h)] += 1
    return dict(holds=c['check'], holdsWeighing=c['weighing'], holdsOld=c['old'], holdsAll=len(v['hold']))


def hold_list(v):
    """보류 목록(최근 것부터). 각 줄에 kind·kindLabel을 붙인 사본."""
    out = []
    for h in sorted(v['hold'], key=lambda x: (x.get('date') or '', x.get('grossAt') or ''), reverse=True):
        k = hold_kind(h)
        out.append(dict(h, kind=k, kindLabel=HOLD_KIND[k]))
    return out


_OUT = {}


def out_months(store):
    """제품 출고(P_list) 실중량을 연·월로 더한다(카스 삭제 표시 제외, 잠정). {YYYY: [12개월 g]}, 건수."""
    path = _path(store)
    if not path.is_file():
        return {}, {}
    with closing(_open(store)) as con:
        key = con.execute("SELECT COUNT(*), MAX(skey), MAX(seen) FROM rows WHERE kind='P'").fetchone()
        hit = _OUT.get(str(path))
        if hit and hit[0] == tuple(key):
            return hit[1]
        grams, count = {}, {}
        for (payload,) in con.execute("SELECT payload FROM rows WHERE kind='P'"):
            r = json.loads(payload)
            mark = str(r.get('DMark') or '').strip().upper()
            if mark not in ('', '0', 'N', 'I', 'U'):
                continue
            try:
                day = _day(r.get('Scale_2_Date') or r.get('Scale_1_Date'))
                if day < '2000-01-01' and r.get('Scale_1_Date'):
                    day = _day(r.get('Scale_1_Date'))
                _clock(r.get('Scale_2_Time'))
                net = _grams(r.get('RealWeight') or r.get('FinalWeight'))   # 출고 표는 실중량 칸이 비고 FinalWeight에 있음
            except (ValueError, TypeError, InvalidOperation):
                continue
            if net <= 0:
                continue
            y, m = day[:4], int(day[5:7])
            grams.setdefault(y, [0] * 12)[m - 1] += net
            count.setdefault(y, [0] * 12)[m - 1] += 1
        _OUT[str(path)] = (tuple(key), (grams, count))
        return grams, count


def _year_row(y):
    z = lambda: dict(count=0, acceptG=0, woodG=0, fuelG=0, amount=0, pricedG=0)
    return dict(z(), year=y, sureG=0, months=[z() for _ in range(12)], suppliers=set())


def years(v, store=None):
    """원재료 입고(정상 전표 실중량)를 연도·월로. 금액·단가 있는 중량, 제품 출고(계근)도 함께."""
    ys = {}
    odd = 0
    for x in v['ok']:
        y = x['date'][:4]
        if not '2015' <= y <= str(_now().year):         # 카스에 잘못 찍힌 날짜(1209년·2003년 등)는 따로 센다
            odd += 1
            continue
        m = int(x['date'][5:7]) - 1
        r = ys.setdefault(y, _year_row(y))
        fuel = str(x.get('cat1') or '').startswith('연료용')
        for t in (r, r['months'][m]):
            t['count'] += 1
            t['acceptG'] += x['acceptG']
            t['fuelG' if fuel else 'woodG'] += x['acceptG']
            if x.get('price'):
                t['amount'] += x.get('amount') or 0
                t['pricedG'] += x['acceptG']
        if x.get('price') and x.get('priceSure'):
            r['sureG'] += x['acceptG']
        r['suppliers'].add(x['supplier'])
    out_g, out_c = out_months(store) if store else ({}, {})
    rows = []
    for y in sorted(set(ys) | {k for k in out_g if '2015' <= k <= str(_now().year)}, reverse=True):
        r = ys.get(y) or _year_row(y)
        r['suppliers'] = len(r['suppliers'])
        r['avgPrice'] = round(r['amount'] / (r['pricedG'] / 1e6)) if r['pricedG'] else None
        for mo in r['months']:
            mo['avgPrice'] = round(mo['amount'] / (mo['pricedG'] / 1e6)) if mo['pricedG'] else None
        r['outG'] = sum(out_g.get(y, []))
        r['outCount'] = sum(out_c.get(y, []))
        r['outMonths'] = out_g.get(y, [0] * 12)
        rows.append(r)
    return dict(rows=rows, odd=odd)


# ---------------------------------------------------------------- 4.0.12 원재료 분류(구분 → 분류 → 품목, 업체)
ITEM_GROUPS = ('가지목', '잡목칩', '가지칩', '파쇄칩', '잡목', '펠릿', '톱밥', '원목')


def item_group(x):
    """품목을 원재료팀 갑지 품목으로 묶는다(가지목·잡목·가지칩·잡목칩·파쇄칩 …). 산불·화재는 앞에 붙인다."""
    s = str(x.get('item') or '').replace(' ', '')
    fire = '산불 ' if re.search(r'산불|화재', s + str(x.get('cat2') or '')) else ''
    for k in ITEM_GROUPS:
        if k in s:
            return fire + ('우드펠릿' if k == '펠릿' else k)
    return fire + (s or '(빈칸)')


def _acc():
    return dict(count=0, acceptG=0, amount=0, pricedG=0, suppliers=set())


def _add(g, x):
    g['count'] += 1
    g['acceptG'] += x['acceptG']
    if x.get('price'):
        g['amount'] += x.get('amount') or 0
        g['pricedG'] += x['acceptG']
    g['suppliers'].add(x['supplier'])


def _done(g, **extra):
    out = dict(extra, count=g['count'], acceptG=g['acceptG'], amount=g['amount'], pricedG=g['pricedG'], suppliers=len(g['suppliers']),
               avgPrice=round(g['amount'] / (g['pricedG'] / 1e6)) if g['pricedG'] else None)
    return out


def categories(v, date_from=None, date_to=None):
    """구분(미이용·연료용 …) → 분류(수확·산불피해목·산림병해충 …) · 품목 묶음 · 업체. 금액은 공급가(원)."""
    top, cat2, items, sups = {}, {}, {}, {}
    total = _acc()
    for x in v['ok']:
        if (date_from and x['date'] < date_from) or (date_to and x['date'] > date_to):
            continue
        c1 = x.get('cat1') or '(빈칸)'
        c2 = x.get('cat2') or '(빈칸)'
        ig = item_group(x)
        _add(total, x)
        _add(top.setdefault(c1, _acc()), x)
        _add(cat2.setdefault((c1, c2), _acc()), x)
        _add(items.setdefault((c1, ig), _acc()), x)
        _add(sups.setdefault((c1, x['supplier']), _acc()), x)
    out = []
    for c1, g in sorted(top.items(), key=lambda kv: -kv[1]['acceptG']):
        pick = lambda d, key: sorted((_done(gg, **{key: k2}) for (k1, k2), gg in d.items() if k1 == c1), key=lambda r: -r['acceptG'])
        out.append(_done(g, cat1=c1, cat2=pick(cat2, 'cat2'), items=pick(items, 'itemGroup'), suppliers_=pick(sups, 'supplier')))
    return dict(groups=out, total=_done(total))

