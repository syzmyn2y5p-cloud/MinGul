"""무이 에코에너지원 업무 프로그램(미이용 서류 작성 + 공장원료 입고 + 운영 원장): local web server (127.0.0.1 only)."""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

APP = Path(__file__).resolve().parent
sys.path.insert(0, str(APP))

from mui import cert as certmod  # noqa: E402
from mui import companies, pipeline  # noqa: E402
from mui import mgmt as mgmtmod  # noqa: E402
from mui import ops as opsmod  # noqa: E402
from mui import settings as cfgmod  # noqa: E402
from mui import uploads
from mui.store import KIND_LABEL, Store  # noqa: E402

ROOT = APP.parent
WORK = ROOT / '작업임시'
STORE = Store(os.environ.get('MUI_STORE') or (ROOT / '보관함'))
REGISTERED = ROOT / '양식원본' / '증명' / '등록'
SESSIONS = {}
LOCK = threading.Lock()
VERSION = '무이 1.6 루미'
APP_MODE = bool(os.environ.get('MUI_APP'))   # 실행 파일(.exe)로 켠 경우: 창이 닫히면 스스로 끝낸다
LAST_PING = [time.time()]
STATE_FILE = WORK / 'server.json'
INTAKE_UPLOADS = {}          # 공장원료 입고: 올린 계근 파일 사본 (upload id → 경로·읽은 표)
OPEN_PATHS = ('/api/ping', '/api/boot', '/api/auth/unlock')      # 잠겨 있어도 되는 요청
MIME = {'.css': 'text/css; charset=utf-8', '.js': 'application/javascript; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png',
        '.jpg': 'image/jpeg', '.ico': 'image/x-icon', '.woff2': 'font/woff2'}
XLSX_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def safe_name(name):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', '_', name).strip().strip('.')
    return name or 'file'


def samples():
    out = certmod.sample_list()
    if REGISTERED.is_dir():
        for p in sorted(REGISTERED.glob('*.xlsx')):
            out.append(dict(id='등록:' + p.stem, label='등록 원본 · ' + p.stem, path=str(p)))
    return out


def convert_to_xlsx(src, dst_dir):
    """Legacy .xls -> .xlsx with Excel (Windows) or LibreOffice when present."""
    src = Path(src)
    dst = Path(dst_dir) / (src.stem + '.xlsx')
    if sys.platform == 'win32':
        ps = ("$ErrorActionPreference='Stop';$x=New-Object -ComObject Excel.Application;$x.DisplayAlerts=$false;"
              f"$w=$x.Workbooks.Open('{src}');$w.SaveAs('{dst}',51);$w.Close($false);$x.Quit()")
        try:
            subprocess.run(['powershell', '-NoProfile', '-Command', ps], timeout=180, capture_output=True,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except Exception:
            pass
    if not dst.is_file():
        office = shutil.which('soffice') or shutil.which('libreoffice')
        if office:
            subprocess.run([office, '--headless', '--convert-to', 'xlsx', '--outdir', str(dst_dir), str(src)], timeout=300, capture_output=True)
    if not dst.is_file():
        raise RuntimeError('XLS를 XLSX로 바꾸지 못했습니다. Excel에서 “다른 이름으로 저장 → Excel 통합 문서(.xlsx)”로 저장해 등록하세요.')
    return dst


# ---------------------------------------------------------------- 결과 바로 열기 (이 PC에서만)
def open_local(path, select=False):
    """작성한 엑셀·ZIP을 이 PC의 기본 프로그램으로 열거나, 저장 폴더를 탐색기로 연다."""
    path = Path(path)
    if not path.exists():
        raise ValueError('파일이 없습니다: ' + str(path))
    if sys.platform == 'win32':
        if select:
            subprocess.Popen(['explorer', '/select,', str(path)])
        else:
            os.startfile(str(path))                                 # noqa: 엑셀은 Excel, ZIP은 탐색기
    else:
        opener = shutil.which('xdg-open') or shutil.which('open')
        if not opener:
            raise ValueError('이 컴퓨터에서는 바로 열 수 없습니다. “받기” 단추를 쓰세요.')
        subprocess.Popen([opener, str(path.parent if select else path)])
    return str(path)


def find_edge():
    for base in (os.environ.get('ProgramFiles(x86)'), os.environ.get('ProgramFiles'), os.environ.get('LOCALAPPDATA')):
        if base:
            p = Path(base) / 'Microsoft' / 'Edge' / 'Application' / 'msedge.exe'
            if p.is_file():
                return p
    return None


def open_window(url):
    """앱 창으로 연다: Edge 앱 모드(주소창 없는 창) → 없으면 기본 브라우저."""
    if os.environ.get('MUI_NO_BROWSER'):
        return
    edge = find_edge() if sys.platform == 'win32' else None
    if edge:
        profile = ROOT / '작업임시' / '창설정'
        try:
            subprocess.Popen([str(edge), '--app=' + url, '--user-data-dir=' + str(profile), '--no-first-run',
                              '--window-size=1400,950', '--disable-features=Translate'])
            return
        except OSError:
            pass
    webbrowser.open(url)


def running_instance():
    """이미 켜진 프로그램이 있으면 그 주소를 돌려준다 (실행 파일을 두 번 눌러도 하나만 뜨게)."""
    try:
        info = json.loads(STATE_FILE.read_text('utf-8'))
        with socket.create_connection(('127.0.0.1', int(info['port'])), timeout=1.5) as c:
            c.sendall(b'GET /api/ping HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n')
            buf = b''
            while len(buf) < 16384:           # headers and body can arrive separately (they do on Windows), so read to the end
                part = c.recv(4096)
                if not part:
                    break
                buf += part
                if b'mui-alive' in buf:
                    return info['url']
    except Exception:
        return None
    return None


def watchdog(httpd):
    """실행 파일로 켠 경우, 화면이 3분 동안 신호를 안 보내면(창을 닫으면) 끝낸다."""
    while True:
        time.sleep(15)
        if time.time() - LAST_PING[0] > 180 and not LOCK.locked():
            try:
                STATE_FILE.unlink()
            except OSError:
                pass
            httpd.shutdown()
            return


# ---------------------------------------------------------------- 공장원료 입고
def intake_ledger(name=None):
    from mui import intake
    return intake.Ledger(STORE.root, name or intake.current_ledger_name(STORE.root))


def intake_state():
    from mui import intake
    led = intake_ledger()
    conn = led.connect()
    try:
        return dict(ledger=dict(name=led.name, label=led.label, demo=led.demo, path=str(led.db_path)), summary=intake.summary(conn), actor=intake.actor(),
                    fields=[dict(key=k, label=label) for k, label, _n, _o in intake.FIELDS], fixable=list(intake.FIXABLE))
    finally:
        conn.close()


def intake_upload(name, data):
    from mui import intake
    name = safe_name(Path(name or 'file').name)
    if not data:
        raise ValueError('빈 파일입니다.')
    uid = uuid.uuid4().hex[:12]
    folder = WORK / 'intake' / uid
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(data)                                   # 원본은 건드리지 않고 올라온 사본만 읽는다
    table = intake.read_table(path)
    sha = intake.sha256_of(path)
    with LOCK:
        INTAKE_UPLOADS[uid] = dict(path=path, name=name, table=table, sha=sha, size=len(data))
        for old in list(INTAKE_UPLOADS)[:-8]:                 # 최근에 올린 8개만 기억한다
            INTAKE_UPLOADS.pop(old, None)
    led = intake_ledger()
    conn = led.connect()
    try:
        seen = intake.seen_before(conn, sha)
    finally:
        conn.close()
    return dict(upload=uid, file=dict(name=name, sha256=sha, size=len(data), kind=table['kind'], encoding=table['encoding'], delimiter=table['delimiter']),
                inspect=intake.inspect(table, intake.load_settings(STORE.root)), seenBefore=seen)


def _intake_request(j):
    with LOCK:
        up = INTAKE_UPLOADS.get(j.get('upload'))
    if not up:
        raise ValueError('올린 파일을 찾을 수 없습니다. 파일을 다시 선택해 주세요.')
    sheet = next((s for s in up['table']['sheets'] if s['name'] == j.get('sheet')), None)
    if sheet is None:
        raise ValueError('고른 시트가 파일에 없습니다.')
    mapping = {}
    for k, v in (j.get('mapping') or {}).items():
        if isinstance(v, dict) and ('col' in v or 'fixed' in v or v.get('surrogate')):
            mapping[k] = dict(col=int(v['col'])) if 'col' in v else (dict(surrogate=True) if v.get('surrogate') else dict(fixed=str(v['fixed'])))
    return up, sheet, dict(headerRow=int(j.get('headerRow') or 1), mapping=mapping)


def intake_preview(j):
    from mui import intake
    up, sheet, spec = _intake_request(j)
    led = intake_ledger()
    conn = led.connect()
    try:
        a = intake.analyze(conn, sheet, spec)
        seen = intake.seen_before(conn, up['sha'])
    finally:
        conn.close()
    prof = (intake.load_settings(STORE.root).get('profiles') or {}).get(intake.header_signature(a['header'])) or {}
    return dict(ledger=dict(name=led.name, label=led.label, demo=led.demo), file=dict(name=up['name'], sha256=up['sha']), sheet=sheet['name'], headerRow=spec['headerRow'],
                header=a['header'], rows=[intake.public_row(r) for r in a['rows']], counts=a['counts'],
                totals=dict(newNetKg=intake.kg_text(a['totals']['newNetG']), newNetT=intake.t_text(a['totals']['newNetG'])),
                confirmations=intake.confirmations(a['header'], spec['mapping']), ackBefore=prof.get('ack') or [], seenBefore=seen, commitToken=uuid.uuid4().hex)


def intake_commit(j):
    from mui import intake
    up, sheet, spec = _intake_request(j)
    led = intake_ledger()
    if j.get('ledger') != led.name:
        raise ValueError('미리보기 뒤에 원장이 바뀌었습니다. 다시 미리보기 해 주세요.')
    sel = j.get('selected')
    r = intake.commit(led, up['path'], up['name'], up['table'], sheet['name'], spec, selected=None if sel is None else [int(x) for x in sel],
                      ack=j.get('ack') or [], token=j.get('commitToken') or None)
    try:
        intake.remember_profile(STORE.root, r['header'], spec['mapping'], j.get('ack') or [])
    except OSError:
        pass
    return r


# ---------------------------------------------------------------- 설정·운영 원장·홈
def actor():
    from mui import intake
    name = (cfgmod.load(STORE.root).get('profile') or {}).get('name')
    return name or intake.actor()


def ops_ctx():
    o = cfgmod.load(STORE.root)['ops']
    return dict(who=actor(), basis=o['allocBasis'], limits=o['quality'])


def ops_conn():
    led = intake_ledger()
    return led, opsmod.ensure(led.connect())


def settings_view():
    from mui.collect import AUTHORS
    cfg = cfgmod.load(STORE.root)
    return dict(settings=cfg, lock=cfgmod.lock_info(STORE.root), terms=[dict(id=k, label=v) for k, v in cfgmod.TERMS.items()],
                authors=sorted(AUTHORS['authors']), authorDefault=AUTHORS['default'], store=str(STORE.root),
                qualityItems=[dict(key=k, name=n, unit=u, limitKey=lk, dir=d) for k, n, u, lk, d in opsmod.QUALITY_ITEMS],
                lockFile=str(Path(STORE.root) / cfgmod.FOLDER / '잠금.json'), minLength=cfgmod.MIN_LENGTH)


def docs_for(s):
    """올린 파일을 한 번만 읽는다(자료 확인 → 서류 작성 → 값 고쳐 다시 만들기까지 같은 판독 결과를 다시 쓴다)."""
    from mui.evidence import Doc
    cache = s.setdefault('docs', {})
    out = []
    for path, name, rel in list(s['files']):
        d = cache.get(str(path))
        if d is None:
            d = cache[str(path)] = Doc(path, name, rel, 'auto')
        out.append(d)
    return out


def prewarm(a):
    """자료 확인이 끝나면 스캔 공문 글자 판독을 뒤에서 미리 해 둔다(서류 작성 단추를 누를 때 덜 기다리게)."""
    if a.get('mode') != 'collect':
        return

    def run():
        for d in a['docs']:
            if getattr(d, 'in_scope', False) and d.group == 'permit':
                try:
                    d.run_ocr()
                except Exception:
                    pass
    threading.Thread(target=run, daemon=True).start()


def home_data():
    import collections
    from mui import library
    items = STORE.list()
    kinds = collections.Counter(i.get('kind') for i in items)
    out = dict(version=VERSION, archive=dict(total=len(items), collect=kinds.get('collect', 0), cert=kinds.get('cert', 0),
                                             recent=[dict(id=i['id'], site=i.get('site'), kindLabel=i.get('kindLabel'), vendor=i.get('vendor'), savedAt=i.get('savedAt'),
                                                          needs=sum((i.get('counts') or {}).get(k, 0) for k in ('미확인', '충돌'))) for i in items[:6]]),
               library=library.summary(str(STORE.root), wait=False), profile=cfgmod.load(STORE.root)['profile'])
    try:
        led, conn = ops_conn()
        try:
            from mui import intake
            out['ledger'] = dict(name=led.name, label=led.label, demo=led.demo)
            out['intake'] = intake.summary(conn)
            out['ops'] = opsmod.overview(conn, ops_ctx()['basis'])
            out['recent'] = opsmod.recent_events(conn, 8)
        finally:
            conn.close()
    except Exception as e:           # 원장을 못 열어도 홈 화면은 보여 준다
        out['ledgerError'] = str(e)
    m = mgmtmod.load(STORE.root)
    out['mgmt'] = dict(asOf=m.get('asOf'), title=m.get('title'), kpis=m.get('kpis') or [], custom=m.get('custom'))
    return out


def cert_cases():
    """보관함의 증명 발급신청 작성본: 증명서 등록 화면에서 값을 가져올 때 쓴다."""
    out = []
    for i in STORE.list(kind='cert'):
        st = i.get('stats') or {}
        out.append(dict(id=i['id'], site=i.get('site'), vendor=i.get('vendor'), applicant=st.get('applicantName') or i.get('applicant'), batch=i.get('batch'),
                        savedAt=i.get('savedAt'), approvalNo=st.get('approvalNo'), approvedTotalT=st.get('approvedTotalT'), weighTotalT=st.get('weighTotalT'),
                        periodStart=st.get('periodStart'), periodEnd=st.get('periodEnd'), collector=st.get('collector'), supplier=st.get('supplier')))
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = 'mui'

    def log_message(self, fmt, *args):
        pass

    def handle_one_request(self):
        LAST_PING[0] = time.time()          # 작성 중에는 끝내지 않는다
        try:
            super().handle_one_request()
        finally:
            LAST_PING[0] = time.time()

    # ------------------------------------------------------------ helpers
    def send_json(self, obj, code=200, headers=None):
        data = json.dumps(obj, ensure_ascii=False, default=str).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def send_static(self, path, mime):
        data = Path(path).read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(data)

    # ------------------------------------------------------------ 잠금
    def _token(self):
        for part in (self.headers.get('Cookie') or '').split(';'):
            k, _, v = part.strip().partition('=')
            if k == 'mui_auth':
                return v
        return None

    def _gate(self, path):
        """화면 잠금을 쓰는 동안에는 잠금을 푼 창의 요청만 받는다."""
        if not path.startswith('/api/') or path in OPEN_PATHS:
            return True
        if cfgmod.token_ok(STORE.root, self._token()):
            return True
        self.send_json(dict(error='잠겨 있습니다. 비밀번호를 넣어 주세요.', locked=True), 401)
        return False

    def _cookie(self, token):
        return {'Set-Cookie': f'mui_auth={token}; Path=/; HttpOnly; SameSite=Strict' if token else 'mui_auth=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict'}

    def auth_post(self, path, j):
        root = STORE.root
        if path == '/api/auth/unlock':
            if not cfgmod.check_password(root, j.get('password')):
                raise PermissionError('비밀번호가 맞지 않습니다.')
            return self.send_json(dict(ok=True, lock=cfgmod.lock_info(root)), headers=self._cookie(cfgmod.issue_token()))
        if path == '/api/auth/lock':
            cfgmod.revoke(self._token())
            return self.send_json(dict(ok=True), headers=self._cookie(None))
        if path == '/api/auth/touch':
            return self.send_json(dict(ok=True))
        if path == '/api/auth/password':
            info = cfgmod.set_password(root, j.get('current'), j.get('new'), j.get('hint') or '', j.get('autoLockMin') or 10)
            return self.send_json(dict(ok=True, lock=info), headers=self._cookie(cfgmod.issue_token()))      # 바꾼 창은 열린 채로 둔다
        if path == '/api/auth/options':
            return self.send_json(dict(ok=True, lock=cfgmod.update_lock(root, j.get('hint'), j.get('autoLockMin'))))
        if path == '/api/auth/disable':
            return self.send_json(dict(ok=True, lock=cfgmod.clear_password(root, j.get('current'))), headers=self._cookie(None))
        self.send_json(dict(error='없는 주소입니다'), 404)

    # ------------------------------------------------------------ 운영 원장
    def ops_get(self, path):
        name = path[len('/api/ops/'):]
        try:
            led, conn = ops_conn()
            try:
                ctx = ops_ctx()
                if name == 'export.xlsx':
                    tmp = Path(tempfile.mkdtemp(prefix='mui-ops-')) / 'ops.xlsx'
                    opsmod.export_xlsx(conn, tmp, demo=led.demo, basis=ctx['basis'], limits=ctx['limits'])
                    return self.send_file(tmp, name='%s계약·기성·수금 %s.xlsx' % ('연습용 자료 - ' if led.demo else '실제 자료 - ', time.strftime('%Y%m%d')), mime=XLSX_MIME)
                out = opsmod.api_get(conn, name, self.q(), ctx)
            finally:
                conn.close()
            self.send_json(dict(out, ledger=dict(name=led.name, label=led.label, demo=led.demo)))
        except KeyError:
            self.send_json(dict(error='없는 주소입니다'), 404)
        except Exception as e:
            self._intake_fail(e)

    def ops_post(self, path, j):
        name = path[len('/api/ops/'):]
        try:
            if name == 'demo/seed':
                return self.send_json(dict(result=opsmod.seed_demo(intake_ledger(), actor())))
            led, conn = ops_conn()
            try:
                out = opsmod.api_post(conn, name, j, ops_ctx())
            finally:
                conn.close()
            self.send_json(dict(result=out))
        except KeyError:
            self.send_json(dict(error='없는 주소입니다'), 404)
        except Exception as e:
            self._intake_fail(e)

    def send_file(self, path, name=None, mime='application/octet-stream'):
        path = Path(path)
        size = path.stat().st_size
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(size))
        fn = name or path.name
        self.send_header('Content-Disposition', "attachment; filename=\"%s\"; filename*=UTF-8''%s" % (quote(fn.encode('ascii', 'replace')), quote(fn)))
        self.end_headers()
        with open(path, 'rb') as f:
            shutil.copyfileobj(f, self.wfile)

    def body(self):
        n = int(self.headers.get('Content-Length') or 0)
        return self.rfile.read(n) if n else b''

    def jbody(self):
        b = self.body()
        return json.loads(b.decode('utf-8')) if b else {}

    def q(self):
        return {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}

    # ------------------------------------------------------------ 공장원료 입고
    def _local_only(self):
        """다른 웹사이트가 이 PC의 프로그램에 몰래 요청하지 못하게 한다 (입고 원장을 바꾸는 요청에만 적용)."""
        origin = self.headers.get('Origin')
        host = (self.headers.get('Host') or '').split(':')[0]
        if host not in ('127.0.0.1', 'localhost') or (origin and urlparse(origin).hostname not in ('127.0.0.1', 'localhost')):
            raise PermissionError('이 PC의 무이 화면에서만 쓸 수 있습니다.')
        if self.headers.get('X-Mui') != '1':
            raise PermissionError('무이 화면에서 보낸 요청이 아닙니다.')

    def _intake_fail(self, e):
        if isinstance(e, PermissionError):
            return self.send_json(dict(error=str(e)), 403)
        if not isinstance(e, ValueError):
            traceback.print_exc()
        self.send_json(dict(error=str(e)), 400 if isinstance(e, ValueError) else 500)

    def intake_get(self, path):
        from mui import intake
        try:
            q = self.q()
            if path == '/api/intake/state':
                return self.send_json(intake_state())
            led = intake_ledger()
            conn = led.connect()
            try:
                if path == '/api/intake/tickets':
                    out = dict(items=intake.tickets(conn, q.get('q') or None, q.get('from') or None, q.get('to') or None), summary=intake.summary(conn))
                elif path == '/api/intake/ticket':
                    out = intake.ticket_detail(conn, q['id'])
                elif path == '/api/intake/holds':
                    out = dict(items=intake.holds(conn, q.get('status') or None))
                elif path == '/api/intake/hold':
                    out = intake.hold_detail(conn, q['id'])
                elif path == '/api/intake/batches':
                    out = dict(items=intake.batches(conn))
                elif path == '/api/intake/batch':
                    out = intake.batch_detail(conn, q['id'])
                elif path == '/api/intake/export.xlsx':
                    tmp = Path(tempfile.mkdtemp(prefix='mui-intake-')) / 'intake.xlsx'
                    intake.export_xlsx(conn, led, tmp)
                    return self.send_file(tmp, name='%s원재료 입고 %s.xlsx' % ('연습용 자료 - ' if led.demo else '실제 자료 - ', time.strftime('%Y%m%d')),
                                          mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
                else:
                    return self.send_json(dict(error='없는 주소입니다'), 404)
            finally:
                conn.close()
            self.send_json(out)
        except Exception as e:
            self._intake_fail(e)

    def intake_write(self, path):
        from mui import intake
        try:
            self._local_only()
            if path == '/api/intake/upload' and self.command == 'PUT':
                return self.send_json(intake_upload(self.q().get('name'), self.body()))
            j = self.jbody()
            if path == '/api/intake/preview':
                self.send_json(intake_preview(j))
            elif path == '/api/intake/inspect':
                with LOCK:
                    up = INTAKE_UPLOADS.get(j.get('upload'))
                sh = next((x for x in (up or {}).get('table', {}).get('sheets', []) if x['name'] == j.get('sheet')), None)
                if sh is None:
                    raise ValueError('올린 파일을 찾을 수 없습니다. 파일을 다시 선택해 주세요.')
                self.send_json(intake.inspect_sheet(sh, intake.load_settings(STORE.root).get('profiles') or {}, int(j.get('headerRow') or 1)))
            elif path == '/api/intake/commit':
                self.send_json(intake_commit(j))
            elif path == '/api/intake/ledger':
                if j.get('name') not in intake.LEDGERS:
                    raise ValueError('없는 원장입니다')
                cfg = intake.load_settings(STORE.root)
                cfg['ledger'] = j['name']
                intake.save_settings(STORE.root, cfg)
                self.send_json(intake_state())
            elif path == '/api/intake/demo/reset':
                with intake.COMMIT_LOCK:
                    r = intake_ledger('demo').reset()
                self.send_json(dict(r, state=intake_state()))
            else:
                self.send_json(dict(error='없는 주소입니다'), 404)
        except Exception as e:
            self._intake_fail(e)

    # ------------------------------------------------------------ routes
    def do_GET(self):
        try:
            path = urlparse(self.path).path
            if not self._gate(path):
                return
            if path in ('/', '/index.html'):
                self.send_static(APP / 'web' / 'index.html', 'text/html; charset=utf-8')
            elif path.startswith('/web/'):
                name = path[5:]
                f = APP / 'web' / name
                if not re.fullmatch(r'[A-Za-z0-9_.-]+', name) or f.suffix not in MIME or not f.is_file():
                    return self.send_json(dict(error='없는 파일입니다'), 404)
                self.send_static(f, MIME[f.suffix])
            elif path == '/api/ping':
                LAST_PING[0] = time.time()
                self.send_json(dict(ok='mui-alive', version=VERSION))
            elif path == '/api/boot':
                info = cfgmod.lock_info(STORE.root)
                ui = cfgmod.load(STORE.root)['ui']
                self.send_json(dict(version=VERSION, ui=ui, lock=dict(enabled=info['enabled'], hint=info['hint'], autoLockMin=info['autoLockMin'],
                                                                      unlocked=cfgmod.token_ok(STORE.root, self._token(), touch=False))))
            elif path == '/favicon.ico':
                self.send_response(204)
                self.send_header('Content-Length', '0')
                self.end_headers()
            elif path == '/api/meta':
                from mui import library as _lib
                try:
                    extra = _lib.vendors(str(STORE.root), wait=False)      # 자료 폴더를 처음 읽는 중이어도 화면은 바로 뜬다
                except Exception:
                    extra = []
                cfg = cfgmod.load(STORE.root)
                self.send_json(dict(version=VERSION, vendors=companies.all_vendors(extra),
                                    forest=dict(id=companies.FOREST, label=companies.get(companies.FOREST)['label']),
                                    samples=[dict(id=s['id'], label=s['label']) for s in samples()], kinds=KIND_LABEL,
                                    ocr=sys.platform == 'win32', canOpen=sys.platform == 'win32' or bool(shutil.which('xdg-open')),
                                    store=str(STORE.root), settings=cfg, lock=cfgmod.lock_info(STORE.root),
                                    terms=[dict(id=k, label=v) for k, v in cfgmod.TERMS.items()], libraryBusy=_lib.peek(str(STORE.root)) is None))
            elif path == '/api/home':
                self.send_json(home_data())
            elif path == '/api/settings':
                self.send_json(settings_view())
            elif path == '/api/mgmt':
                self.send_json(mgmtmod.load(STORE.root))
            elif path == '/api/cert-cases':
                self.send_json(dict(items=cert_cases()))
            elif path == '/api/progress':
                with LOCK:
                    s = SESSIONS.get(self.q().get('session')) or {}
                self.send_json(dict(stage=s.get('stage') or ''))
            elif path.startswith('/api/ops/'):
                self.ops_get(path)
            elif path == '/api/archive':
                q = self.q()
                self.send_json(dict(items=STORE.list(q.get('vendor') or None, q.get('site') or None, q.get('kind') or None)))
            elif path == '/api/library':
                from mui import library
                self.send_json(dict(library.summary(str(STORE.root), wait=False), folders=library.load_settings().get('자료폴더') or [],
                                    auto=not (library.load_settings().get('자료폴더'))))
            elif path == '/api/stats':
                from mui import stats
                rs = stats.rows(STORE, str(STORE.root))
                self.send_json(dict(rows=rs, totals=stats.totals(rs), columns=stats.COLUMNS))
            elif path == '/api/stats.xlsx':
                from mui import stats
                rs = stats.rows(STORE, str(STORE.root))
                out = Path(tempfile.mkdtemp(prefix='mui-stats-')) / '현장 통계.xlsx'
                stats.to_xlsx(rs, out)
                self.send_file(out, name='무이 현장 통계 %s.xlsx' % time.strftime('%Y%m%d'),
                               mime=XLSX_MIME)
            elif path.startswith('/api/intake/'):
                self.intake_get(path)
            elif path == '/api/case':
                self.send_json(STORE.get(self.q()['id']))
            elif path == '/api/download':
                q = self.q()
                p = STORE.file(q['id'], q.get('kind', 'xlsx'))
                mime = 'application/zip' if p.suffix == '.zip' else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
                self.send_file(p, mime=mime)
            else:
                self.send_json(dict(error='없는 주소입니다'), 404)
        except Exception as e:
            traceback.print_exc()
            self.send_json(dict(error=str(e)), 500)

    def do_PUT(self):
        try:
            path = urlparse(self.path).path
            if not self._gate(path):
                return
            self._local_only()
            q = self.q()
            if path.startswith('/api/intake/'):
                self.intake_write(path)
            elif path == '/api/mgmt':
                self.send_json(mgmtmod.save_override(STORE.root, self.body()))
            elif path == '/api/upload':
                sid = q['session']
                with LOCK:
                    s = SESSIONS.get(sid)
                if not s:
                    return self.send_json(dict(error='세션이 없습니다. 새 신청을 눌러 주세요.'), 400)
                name = q.get('name') or 'file'
                rel = q.get('rel') or name
                folder = s['dir'] / uuid.uuid4().hex
                folder.mkdir(parents=True, exist_ok=False)
                dst = folder / safe_name(Path(name).name)
                dst.write_bytes(self.body())
                members = uploads.entries(dst, Path(name).name, rel)
                with LOCK:
                    added = uploads.register(s, members)
                self.send_json(dict(ok=True, added=added, count=len(s['files'])))
            elif path == '/api/sample':
                name = safe_name(Path(q.get('name') or 'sample.xlsx').name)
                REGISTERED.mkdir(parents=True, exist_ok=True)
                tmp = Path(tempfile.mkdtemp(prefix='mui-sample-'))
                src = tmp / name
                src.write_bytes(self.body())
                if src.suffix.lower() == '.xls':
                    src = convert_to_xlsx(src, tmp)
                elif src.suffix.lower() != '.xlsx':
                    return self.send_json(dict(error='증명 발급신청서 원본(.xls 또는 .xlsx)만 등록할 수 있습니다.'), 400)
                from mui.xlsxbook import Book
                b = Book(str(src))
                if not b.has_sheet('1.발급신청서') or not b.has_sheet('6.계측증명서'):
                    return self.send_json(dict(error='1.발급신청서·6.계측증명서 시트가 있는 증명 발급신청서 원본이 아닙니다.'), 400)
                dst = REGISTERED / src.name
                shutil.copy2(src, dst)
                self.send_json(dict(ok=True, id='등록:' + dst.stem, label='등록 원본 · ' + dst.stem))
            else:
                self.send_json(dict(error='없는 주소입니다'), 404)
        except Exception as e:
            if not isinstance(e, (ValueError, PermissionError)):
                traceback.print_exc()
            self.send_json(dict(error=str(e)), 403 if isinstance(e, PermissionError) else 400 if isinstance(e, ValueError) else 500)

    def _analysis(self, j):
        sid = j['session']
        with LOCK:
            s = SESSIONS.get(sid)
        if not s or not s['files']:
            raise ValueError('먼저 현장 파일을 선택하세요.')
        smp = j.get('sample') or None
        sample_path = None
        if smp:
            sample_path = next((x['path'] for x in samples() if x['id'] == smp), None)
        mode = j.get('mode', 'collect')
        applicant = j.get('applicant') or None
        if not applicant or applicant == 'auto':          # 개인설정의 기본 신청인
            pref = cfgmod.load(STORE.root)['forms'].get('collectApplicant' if mode == 'collect' else 'certApplicant')
            applicant = pref if pref and pref != 'auto' and companies.get(pref) else applicant
        a = pipeline.analyze(s['files'], mode, vendor=j.get('vendor') or None, applicant=applicant,
                             target=j.get('target') or None, batch=(j.get('batch') or '').strip(), sample=sample_path,
                             store_root=str(STORE.root), docs=docs_for(s))
        s['analysis'] = a
        return a

    def _options(self, j):
        """작성 옵션: 화면에서 고른 값 → 개인설정 기본값 순."""
        f = cfgmod.load(STORE.root)['forms']
        opts = {}
        if j.get('receiptDate'):
            opts['receiptDate'] = j['receiptDate']
        term = j.get('collectTerm') or f['collectTerm']
        opts['collectTerm'] = term if term in cfgmod.TERMS else '60d'
        if f.get('collectReason') and f['collectReason'] != 'ㅡ':
            opts['collectReason'] = f['collectReason']
        if (j.get('unitVolume') or f['unitVolume']) == 'source':
            opts['unitVolume'] = 'source'
        if f.get('author'):
            opts['author'] = f['author']
        if isinstance(j.get('overrides'), dict):
            opts['overrides'] = {str(k): str(v) for k, v in j['overrides'].items() if v is not None and str(v).strip()}
        if isinstance(j.get('manual'), dict) and j['manual'].get('comps'):
            opts['manual'] = dict(comps=j['manual']['comps'])
        if j.get('mainRule') in ('none', 'pine', 'conifer', 'all'):
            opts['mainRule'] = j['mainRule']        # 주산물 합산 기준(자동 판단 대신 화면에서 고른 값)
        return opts

    def do_POST(self):
        try:
            path = urlparse(self.path).path
            if not self._gate(path):
                return
            self._local_only()
            if path.startswith('/api/intake/'):
                self.intake_write(path)
            elif path.startswith('/api/auth/'):
                self.auth_post(path, self.jbody())
            elif path.startswith('/api/ops/'):
                self.ops_post(path, self.jbody())
            elif path == '/api/settings':
                cfgmod.save(STORE.root, self.jbody())
                self.send_json(settings_view())
            elif path == '/api/mgmt/reset':
                self.send_json(mgmtmod.reset(STORE.root))
            elif path == '/api/session':
                sid = uuid.uuid4().hex[:12]
                d = WORK / sid
                d.mkdir(parents=True, exist_ok=True)
                with LOCK:
                    SESSIONS[sid] = dict(dir=d, files=[], created=time.time())
                self.send_json(dict(session=sid))
            elif path == '/api/analyze':
                a = self._analysis(self.jbody())
                prewarm(a)
                self.send_json(pipeline.preview(a))
            elif path == '/api/generate':
                j = self.jbody()
                with LOCK:
                    s = SESSIONS.get(j.get('session')) or {}
                t0 = time.time()

                def say(text):
                    s['stage'] = text
                try:
                    say('자료 확인하는 중')
                    a = self._analysis(j)
                    out = WORK / j['session'] / ('out-%d' % (len(s.setdefault('runs', [])) + 1))
                    r = pipeline.generate(a, store=STORE, out_dir=out, options=self._options(j), progress=say)
                finally:
                    s['stage'] = ''
                s['runs'].append(r['id'])
                L = r['ledger']
                notes = [dict(level=lv, text=tx) for lv, tx in L.notes]
                r = {k: v for k, v in r.items() if k not in ('ledger', 'case')}
                self.send_json(dict(r, preview=pipeline.preview(a), notes=notes, seconds=round(time.time() - t0, 1)))
            elif path == '/api/add-folder':
                # 탐색기 주소창에서 복사한 폴더 경로(또는 파일 경로)를 붙여 넣어 현장 파일을 넣는다 (원본은 읽기만 하고 사본으로 작업)
                j = self.jbody()
                with LOCK:
                    s = SESSIONS.get(j.get('session'))
                if not s:
                    raise ValueError('세션이 없습니다. 새 신청을 눌러 주세요.')
                src = Path(str(j.get('path') or '').strip().strip('"'))
                if not src.exists():
                    raise ValueError('그 경로를 찾지 못했습니다: ' + str(src))
                items = [src] if src.is_file() else sorted(x for x in src.rglob('*') if x.is_file() and not x.name.startswith('~$'))
                if len(items) > 200:
                    raise ValueError('파일이 200개를 넘습니다. 이번 현장 폴더만 골라 주세요.')
                members = []
                for x in items:
                    folder = s['dir'] / uuid.uuid4().hex
                    folder.mkdir(parents=True, exist_ok=False)
                    dst = folder / safe_name(x.name)
                    shutil.copy2(x, dst)
                    rel = x.name if src.is_file() else x.relative_to(src.parent).as_posix()
                    members.extend(uploads.entries(dst, x.name, rel))
                with LOCK:
                    added = uploads.register(s, members)
                self.send_json(dict(added=added, count=len(s['files'])))
            elif path == '/api/open':
                j = self.jbody()
                kind = j.get('kind', 'xlsx')
                if kind == 'store':            # 설정 화면: 보관함 폴더 열기
                    return self.send_json(dict(opened=open_local(Path(STORE.root))))
                p = STORE.file(j['id'], 'zip' if kind == 'folder' else kind)
                self.send_json(dict(opened=open_local(p, select=(kind == 'folder'))))
            elif path == '/api/archive/delete':
                ids = self.jbody().get('ids') or []
                self.send_json(STORE.delete(ids))
            elif path == '/api/library/refresh':
                from mui import library
                j = self.jbody()
                if 'folders' in j:
                    cfg = library.load_settings()
                    cfg['자료폴더'] = [f.strip() for f in j['folders'] if f.strip()]
                    library.save_settings(cfg)
                library.load(str(STORE.root), refresh=True)
                self.send_json(dict(library.summary(str(STORE.root)), folders=library.load_settings().get('자료폴더') or []))
            else:
                self.send_json(dict(error='없는 주소입니다'), 404)
        except Exception as e:
            if not isinstance(e, (ValueError, PermissionError)):
                traceback.print_exc()
            self.send_json(dict(error=str(e)), 403 if isinstance(e, PermissionError) else 400 if isinstance(e, ValueError) else 500)


def free_port(start=8765):
    for p in range(start, start + 40):
        with socket.socket() as s:
            try:
                s.bind(('127.0.0.1', p))
                return p
            except OSError:
                continue
    raise RuntimeError('빈 포트가 없습니다')


def cleanup_work():
    if WORK.is_dir():
        for d in WORK.iterdir():
            try:
                if d.is_dir() and time.time() - d.stat().st_mtime > 2 * 86400:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                pass


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    if APP_MODE:                      # 콘솔 창이 없으니 기록은 파일로 남긴다
        log = open(WORK / '실행기록.txt', 'a', encoding='utf-8', buffering=1)
        sys.stdout = sys.stderr = log
        print('\n==== %s 시작 %s' % (VERSION, time.strftime('%Y-%m-%d %H:%M:%S')))
    url = running_instance()
    if url:
        open_window(url)
        return
    cleanup_work()
    from mui import library
    threading.Thread(target=lambda: library.load(str(STORE.root), refresh=True), daemon=True).start()
    port = int(os.environ.get('MUI_PORT') or free_port())
    httpd = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    url = f'http://127.0.0.1:{port}/'
    STATE_FILE.write_text(json.dumps(dict(port=port, url=url, pid=os.getpid())), 'utf-8')
    print(f'{VERSION} 실행 중: {url}  (이 창을 닫으면 종료됩니다)')
    threading.Timer(0.5, lambda: open_window(url)).start()
    if APP_MODE:
        threading.Thread(target=watchdog, args=(httpd,), daemon=True).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            STATE_FILE.unlink()
        except OSError:
            pass


if __name__ == '__main__':
    main()
