"""무이 에코에너지원 업무 프로그램(미이용 서류 작성 + 공장원료 입고 + 운영 원장): local web server (127.0.0.1 only)."""
import datetime as dt
from functools import lru_cache
import json
import os
import re
import shutil
import socket
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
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
from mui import companies, pipeline, field_data  # noqa: E402
from mui import mgmt as mgmtmod  # noqa: E402
from mui import ops as opsmod  # noqa: E402
from mui import settings as cfgmod  # noqa: E402
from mui import uploads, records, site_archive, agenda, filecatalog, reporting, local_assist, contract_chain
from mui.store import KIND_LABEL, Store  # noqa: E402
from mui.workspace import resolve_store

ROOT = APP.parent
# 통합 업무실은 같은 프로그램의 잠금 상태와 에코에너지원 전용 기록 경로를 사용한다.
os.environ['LUMI_TEAM_HOST'] = str(ROOT)
from lumiteam import http_api as team_api

WORK = ROOT / '작업임시'
# 업무자료와 실행 파일을 구분해 앱 업데이트 때 원장을 복사하지 않는다.
SYNC_ONLY = __name__ == '__main__' and sys.argv[1:] == ['--sync-only']
STORE = Store(resolve_store(ROOT, migrate=not SYNC_ONLY))
contract_chain.configure(STORE.root)
from mui import templates333, autodraft333
templates333.STORE_ROOT = STORE.root   # 4.0.3 화면에서 고른 수집 양식
from mui import koen_index, ollama26, hub33, care33, cas331, cash332, bids332, mcp332
koen_index.configure(STORE.root)
REGISTERED = ROOT / '양식원본' / '증명' / '등록'
SESSIONS = {}
LOCK = threading.Lock()
VERSION = '루미 × 무이 통합 OS 4.0.25'
APP_MODE = bool(os.environ.get('MUI_APP'))   # 실행 파일(.exe)로 켠 경우
LAST_PING = [time.time()]
STATE_FILE = WORK / 'server.json'
INTAKE_UPLOADS = {}          # 공장원료 입고: 올린 계근 파일 사본 (upload id → 경로·읽은 표)
OPEN_PATHS = ('/api/ping', '/api/boot', '/api/auth/unlock')      # 잠겨 있어도 되는 요청
MIME = {'.css': 'text/css; charset=utf-8', '.js': 'application/javascript; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png',
        '.jpg': 'image/jpeg', '.ico': 'image/x-icon', '.woff2': 'font/woff2'}
XLSX_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


@lru_cache(maxsize=1)
def application_page():
    """모든 화면에서 동일한 CSS와 스크립트를 사용하도록 시작 문서에 묶어 제공."""
    page = (APP / 'web' / 'index.html').read_text('utf-8-sig')
    def style(match):
        data = (APP / 'web' / match[1]).read_text('utf-8-sig')
        if '</style' in data.lower():
            raise ValueError('스타일 파일을 확인하세요.')
        return f'<style data-file="{match[1]}">\n{data}\n</style>'
    def script(match):
        folder = APP / 'web' if match[1] == 'web' else APP / 'lumiteam' / 'web'
        data = (folder / match[2]).read_text('utf-8-sig')
        if '</script' in data.lower():
            raise ValueError('스크립트 파일을 확인하세요.')
        return f'<script data-file="{match[2]}">\n{data}\n</script>'
    page = re.sub(r'<link rel="stylesheet" href="/web/([A-Za-z0-9_-]+\.css)">', style, page)
    page = re.sub(r'<script src="/(web|team-assets)/([A-Za-z0-9_-]+\.js)"></script>', script, page)
    return page.encode('utf-8')


def safe_name(name):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', '_', name).strip().strip('.')
    return name or 'file'


def certificate_batch(j):
    text = str(j.get('batch') or '').strip()
    if text and not re.fullmatch(r'[1-9][0-9]{0,3}차',text):
        raise ValueError('증명 차수를 1차부터 9999차까지 선택하세요.')
    return text


def samples():
    out = certmod.sample_list()
    if REGISTERED.is_dir():
        for p in sorted(REGISTERED.glob('*.xlsx')):
            out.append(dict(id='등록:' + p.stem, label='등록 원본 · ' + p.stem, path=str(p)))
    return out


def convert_to_xlsx(src, dst_dir):
    return certmod.convert_to_xlsx(src, dst_dir)


def register_sample(name, payload):
    """이전 등록본의 직인과 내용을 보존한다. 같은 이름의 수정본은 별도로 보관한다."""
    from mui.cert_templates import validate
    name = safe_name(Path(name or 'sample.xlsx').name)
    if Path(name).suffix.lower() not in ('.xls', '.xlsx'):
        raise ValueError('증명 발급신청서 원본(.xls 또는 .xlsx)만 등록할 수 있습니다.')
    REGISTERED.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='mui-sample-', ignore_cleanup_errors=True) as td:
        src = Path(td) / name
        src.write_bytes(payload)
        if src.suffix.lower() == '.xls':
            src = convert_to_xlsx(src, Path(td))
        validate(src)
        raw = src.read_bytes()
        with LOCK:
            n = 1
            while True:
                stem = src.stem if n == 1 else f'{src.stem} ({n})'
                dst = REGISTERED / (stem + '.xlsx')
                try:
                    with dst.open('xb') as handle:
                        try:
                            handle.write(raw)
                            handle.flush()
                        except OSError:
                            handle.close()
                            dst.unlink(missing_ok=True)
                            raise
                    reused = False
                    break
                except FileExistsError:
                    if dst.is_file() and dst.read_bytes() == raw:
                        reused = True
                        break
                    n += 1
    return dict(ok=True, id='등록:' + dst.stem, label='등록 원본 · ' + dst.stem, reused=reused)


def open_local(path, select=False):
    """작성한 엑셀·PDF을 이 PC의 기본 프로그램으로 열거나, 저장 폴더를 탐색기로 연다."""
    path = Path(path)
    if not path.exists():
        raise ValueError('파일이 없습니다: ' + str(path))
    if sys.platform == 'win32':
        if select:
            subprocess.Popen(['explorer', '/select,', str(path)])
        else:
            os.startfile(str(path))                                 # noqa: 기본 응용 프로그램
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


@contextmanager
def startup_guard():
    """같은 바로가기를 연달아 눌러도 서버는 하나만 시작한다."""
    if os.name != 'nt':
        yield
        return
    import msvcrt
    with (WORK / 'launch.lock').open('a+b') as guard:
        guard.seek(0)
        msvcrt.locking(guard.fileno(), msvcrt.LK_LOCK, 1)
        try:
            yield
        finally:
            guard.seek(0)
            msvcrt.locking(guard.fileno(), msvcrt.LK_UNLCK, 1)


def running_instance():
    """해당 설치본의 실제 응답과 기록된 버전이 모두 일치할 때만 재사용한다."""
    try:
        info = json.loads(STATE_FILE.read_text('utf-8'))
        if not isinstance(info, dict) or info.get('version') != VERSION:
            return None
        port = int(info['port'])
        if not 1 <= port <= 65535:
            return None
        conn = HTTPConnection('127.0.0.1', port, timeout=2)
        try:
            conn.request('GET', '/api/ping')
            response = conn.getresponse()
            if response.status != 200:
                return None
            status = json.loads(response.read(2048))
            if isinstance(status, dict) and status.get('ok')=='mui-alive' and status.get('version')==VERSION:
                return f'http://127.0.0.1:{port}/'
        finally:
            conn.close()
    except (OSError, HTTPException, ValueError, TypeError, KeyError, OverflowError):
        return None
    return None


def release_state():
    try:
        info = json.loads(STATE_FILE.read_text('utf-8'))
        if isinstance(info, dict) and info.get('pid') == os.getpid():
            STATE_FILE.unlink()
    except (OSError, ValueError):
        pass


def watchdog(httpd):
    """실행 파일로 켠 경우, 화면이 3분 동안 신호를 안 보내면(창을 닫으면) 끝낸다."""
    while True:
        time.sleep(15)
        if time.time() - LAST_PING[0] > 180 and not LOCK.locked():
            httpd.shutdown()
            return


# ---------------------------------------------------------------- 공장원료 입고
def result_file(cid, kind):
    if kind not in ('xlsx','pdf'):
        raise ValueError('엑셀 또는 PDF를 선택하세요.')
    p = Path(pipeline.ensure_pdf(STORE, cid) if kind == 'pdf' else STORE.file(cid, 'xlsx'))
    if p.resolve().parent != STORE.path_of(cid) or not p.is_file() or p.suffix.lower() not in (('.pdf',) if kind=='pdf' else ('.xlsx','.xls','.xlsm')):
        raise FileNotFoundError('보관함에서 해당 결과물을 찾지 못했습니다.')
    return p


def intake_ledger():
    from mui import intake
    return intake.Ledger(STORE.root, 'live')


def intake_state():
    from mui import intake
    led = intake_ledger()
    conn = led.connect()
    try:
        return dict(ledger=dict(name=led.name, label=led.label, demo=led.demo, path=str(led.db_path)), summary=intake.summary(conn), actor=intake.actor(),
                    fields=[dict(key=k, label=label) for k, label, _n, _o in intake.FIELDS], fixable=list(intake.FIXABLE), db=intake_db_summary())
    finally:
        conn.close()


def intake_db_view():
    """4.0.8: 카스 계근 DB 입고 전표(읽기 전용 사본). 연결 전이면 None."""
    from mui import cas_db405
    try:
        return cas_db405.view(STORE.root)
    except Exception as e:  # noqa: BLE001
        care33.report(STORE.root, 'worker', e)
        return None


def intake_db_summary():
    from mui import cas_db405
    v = intake_db_view()
    if not v:
        return None
    return dict(cas_db405.summary(v), status=cas_db405.status(STORE.root), columns=cas_db405.price_columns(STORE.root),
                years=sorted({x['date'][:4] for x in v['ok'] if '2015' <= x['date'][:4] <= time.strftime('%Y')}, reverse=True))


def intake_db_export(path):
    """엑셀 받기에 계근 DB 전표(정상·보류)와 읽기 기록 시트를 더한다."""
    v = intake_db_view()
    if not v:
        return
    from openpyxl import load_workbook
    from openpyxl.styles import Font
    wb = load_workbook(path)
    heads = ['영업일', '전표번호(SKey)', '1차 계근', '2차 계근', '총중량(kg)', '공차(kg)', '순중량(kg)', '감량(kg)', '실중량(kg)', '납품업체', '소재지', '품목', '구분', '분류', '상태', '사유',
             '단가(원/톤)', '금액(원, 부가세 제외)', '단가 근거', '확정/추정', '단가 출처']
    num = lambda s: float(str(s).replace(',', '')) if s not in (None, '', '-') and str(s).replace(',', '').replace('.', '', 1).isdigit() else None
    from mui import cas_db405
    holds = cas_db405.hold_list(v)
    for h in holds:
        h['reason'] = h['kindLabel'] + ' · ' + (h['reason'] or '')
    for title, rows in (('원재료 입고 전표(계근)', v['ok']), ('계근 보류', holds)):
        ws = wb.create_sheet(title)
        ws.append([f'에코에너지원 · {title} · 계근 자료(일보 마감 대조 전, 잠정) · {time.strftime("%Y-%m-%d %H:%M")} 기준'])
        ws['A1'].font = Font(bold=True)
        ws.append(heads)
        for x in rows:
            ws.append([x['date'], int(x['ticketNo']), x['grossAt'], x['tareAt'], num(x['grossKg']), num(x['tareKg']), num(x['netKg']), num(x['deductKg']), num(x['acceptKg']),
                       x['supplier'], x['origin'], x['item'], x['cat1'], x['cat2'], x['status'], x['reason'],
                       x.get('price'), x.get('amount'), x.get('priceBasis') or '', ('확정' if x.get('priceSure') else '추정') if x.get('price') else '', x.get('priceSrc') or ''])
        ws.freeze_panes = 'A3'
        ws.auto_filter.ref = f'A2:U{ws.max_row}'
    from mui import cas_db405, prices409
    for title, by in (('업체·품목 통계', 'supplierItem'), ('월별 통계', 'month')):
        st = cas_db405.stats(v, by)
        ws = wb.create_sheet(title)
        ws.append([st['label'], '전표', '실중량(t)', '단가 있는 중량(t)', '단가 있는 비율(%)', '금액(원, 부가세 제외)', '평균 단가(원/톤)', '최저 단가', '최고 단가', '처음', '마지막'])
        for r in st['rows']:
            ws.append([r['key'], r['count'], round(r['acceptG'] / 1e6, 2), round(r['pricedG'] / 1e6, 2), r['pricedPct'], r['amount'], r['avgPrice'], r['minPrice'], r['maxPrice'], r['first'], r['last']])
        ws.freeze_panes = 'A2'
    yr = cas_db405.years(v, STORE.root)                 # 4.0.11: 연도·월별 입고(미이용·연료용)와 제품 출고(계근)
    ws = wb.create_sheet('연도·월별 입고')
    ws.append(['연도', '월', '전표', '입고 실중량(t)', '미이용(t)', '연료용(t)', '금액(원, 부가세 제외)', '평균 단가(원/톤)', '제품 출고(계근, t)'])
    for r in yr['rows']:
        for i, mo in enumerate(r['months']):
            if mo['count'] or r['outMonths'][i]:
                ws.append([int(r['year']), i + 1, mo['count'], round(mo['acceptG'] / 1e6, 2), round(mo['woodG'] / 1e6, 2), round(mo['fuelG'] / 1e6, 2), mo['amount'], mo['avgPrice'], round(r['outMonths'][i] / 1e6, 2)])
        ws.append([int(r['year']), '합계', r['count'], round(r['acceptG'] / 1e6, 2), round(r['woodG'] / 1e6, 2), round(r['fuelG'] / 1e6, 2), r['amount'], r['avgPrice'], round(r['outG'] / 1e6, 2)])
    ws.freeze_panes = 'A2'
    ws = wb.create_sheet('단가 근거 파일')
    src = prices409.sources(STORE.root)
    ws.append(['파일', '폴더', '단가 줄', '처음 월', '마지막 월', '읽기 오류'])
    for r in src['list']:
        ws.append([r['file'], r['folder'], r['rows'], r['first'], r['last'], r['err']])
    man = prices409.manual(STORE.root)
    if man:
        ws = wb.create_sheet('화면 단가표')
        ws.append(['업체', '품목', '소재지', '적용 시작', '적용 끝', '단가(원/톤)', '메모', '넣은 시각'])
        for r in man:
            ws.append([r['supplier'], r['item'], r['origin'], r['start'], r['end'], r['price'], r['note'], r['at']])
    ws = wb.create_sheet('계근 자료 갱신 기록')
    ws.append(['시각', '표', '결과', '바뀐 전표', '메모'])
    for r in v['runs']:
        ws.append([r['at'], r['kind'], '성공' if r['ok'] else '실패', r['got'], r['note']])
    wb.save(path)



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


SESSION_KEEP = 3              # 최근에 쓴 신청 3개는 판독 결과를 그대로 둔다
SESSION_IDLE = 2 * 3600       # 그 밖의 신청은 2시간 넘게 쓰지 않았을 때만 내려놓는다


def release_sessions(now=None):
    """3.1: 오래 쓰지 않은 신청의 판독 결과를 메모리에서 내려놓는다.

    신청 자체와 올린 파일 사본, 작성 이력은 그대로 둔다. 다시 쓰면 파일을 다시 읽어 같은 결과를 만든다.
    (이전에는 프로그램을 끌 때까지 모든 신청의 판독 결과가 메모리에 남았다.)"""
    now = time.time() if now is None else now
    freed = 0
    with LOCK:
        last = lambda item: item.get('used') or item.get('created') or 0
        for item in sorted(SESSIONS.values(), key=last, reverse=True)[SESSION_KEEP:]:
            if item.get('stage') or now - last(item) < SESSION_IDLE:
                continue
            if item.pop('docs', None) is not None or item.get('analysis') is not None:
                freed += 1
            item.pop('analysis', None)
    return freed


def docs_for(s):
    """올린 파일을 한 번만 읽는다(자료 확인 → 서류 작성 → 값 고쳐 다시 만들기까지 같은 판독 결과를 다시 쓴다)."""
    from mui.evidence import Doc
    s['used'] = time.time()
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
    try:
        out['balance'] = field_data.summary(field_data.snapshot())
    except Exception as ex:
        out['balance'] = {'error':str(ex)}
    try:                             # 4.0.14: 홈에 계근 입고·출고와 자동화 현황
        from mui import home414
        out['weigh'] = home414.weigh(STORE.root)
        try:
            dstat = DRAFTS.status()
        except Exception:
            dstat = None
        out['auto'] = home414.auto(STORE.root, out['weigh'], dstat)
    except Exception as ex:
        out['weighError'] = str(ex)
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
        data = application_page() if Path(path) == APP / 'web' / 'index.html' else Path(path).read_bytes()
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
                    # 작은 원장은 임시 사본 정리 후 전송하고 대용량은 메모리를 아끼기 위해 스트리밍한다.
                    with tempfile.TemporaryDirectory(prefix='mui-ops-', ignore_cleanup_errors=True) as td:
                        tmp = Path(td) / 'ops.xlsx'
                        opsmod.export_xlsx(conn, tmp, demo=led.demo, basis=ctx['basis'], limits=ctx['limits'])
                        label='실제 자료 - 계약·기성·수금 '+time.strftime('%Y%m%d')+'.xlsx'
                        if tmp.stat().st_size>8*1024*1024:
                            return self.send_file(tmp,name=label,mime=XLSX_MIME)
                        data=tmp.read_bytes()
                    return self.xlsx26(data,label)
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

    def xlsx26(self, data, name):
        self.send_response(200)
        self.send_header('Content-Type', XLSX_MIME)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Disposition',"attachment; filename=report.xlsx; filename*=UTF-8''"+quote(name,safe=''))
        self.end_headers()
        self.wfile.write(data)

    def send_file(self, path, name=None, mime='application/octet-stream'):
        path = Path(path)
        size = path.stat().st_size
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(size))
        fn = name or path.name
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Disposition', "attachment; filename=\"%s\"; filename*=UTF-8''%s" % (quote(fn.encode('ascii', 'replace')), quote(fn)))
        self.end_headers()
        with open(path, 'rb') as f:
            shutil.copyfileobj(f, self.wfile)

    def send_inline(self, path, name, mime):
        """4.0.4 원본 허가증을 새 탭에서 바로 보게 한다(PDF·사진만, 받지 않고 보기)."""
        path = Path(path)
        size = path.stat().st_size
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(size))
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cache-Control','no-store')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Content-Disposition', "inline; filename=\"%s\"; filename*=UTF-8''%s" % (quote(name.encode('ascii', 'replace')), quote(name)))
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
            care33.report(STORE.root,'server',e)
            traceback.print_exc()
        if isinstance(e, KeyError) and e.args and isinstance(e.args[0], str) and e.args[0] not in self.q():
            # 주소에 꼭 있어야 하는 값(id, kind 등)이 빠진 요청은 서버 오류가 아니라 잘못된 요청으로 알린다.
            return self.send_json(dict(error=f'필요한 값이 빠졌습니다: {e.args[0]}'), 400)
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
                    v = intake_db_view()
                    if v:                                                    # 4.0.8: 계근 DB 전표도 같은 목록에
                        from mui import cas_db405
                        ex = {k: q.get(k) for k in ('cat1', 'cat2', 'itemGroup', 'supplier', 'priceBasis') if q.get(k)}
                        items, total = cas_db405.search(v, q.get('q'), q.get('from') or None, q.get('to') or None, exact=ex)
                        if ex:                                               # 분류·업체를 눌러 연 목록에는 파일 전표를 섞지 않는다
                            out['items'] = []
                        out['items'] = sorted(out['items'] + items, key=lambda x: (x['date'] or '', str(x.get('grossAt') or '')), reverse=True)   # 최근 것 먼저
                        out['db'] = dict(total, shown=len(items), netKg=intake.kg_text(total['netG']), acceptKg=intake.kg_text(total['acceptG']))
                elif path == '/api/intake/ticket':
                    if str(q['id']).startswith('db-'):
                        from mui import cas_db405
                        out = dict(cas_db405.detail(STORE.root, q['id']), db=True)
                    else:
                        out = intake.ticket_detail(conn, q['id'])
                elif path == '/api/intake/holds':
                    out = dict(items=intake.holds(conn, q.get('status') or None))
                    v = intake_db_view()
                    if v:
                        from mui import cas_db405
                        out['db'] = cas_db405.hold_list(v)            # 4.0.11: 계근 중 · 확인 필요 · 지난 미정리로 나눔
                elif path == '/api/intake/categories':                   # 4.0.12: 분류별 입고
                    from mui import cas_db405
                    v = intake_db_view()
                    out = cas_db405.categories(v, q.get('from') or None, q.get('to') or None) if v else dict(groups=[], total=None)
                elif path == '/api/intake/years':                        # 4.0.11: 연도·월별 입고
                    from mui import cas_db405
                    v = intake_db_view()
                    out = cas_db405.years(v, STORE.root) if v else dict(rows=[], odd=0)
                elif path == '/api/intake/hold':
                    out = intake.hold_detail(conn, q['id'])
                elif path == '/api/intake/stats':
                    from mui import cas_db405
                    v = intake_db_view()
                    out = cas_db405.stats(v, q.get('by') or 'supplier', q.get('from') or None, q.get('to') or None, q.get('q')) if v else dict(rows=[], by='supplier', label='납품업체', total=dict(count=0, acceptG=0))
                    out['columns'] = cas_db405.price_columns(STORE.root)
                    out['db'] = bool(v)
                elif path == '/api/intake/prices':                       # 4.0.9: 단가표·단가 근거 파일·단가 없는 업체
                    from mui import cas_db405, prices409
                    v = intake_db_view()
                    out = dict(manual=prices409.manual(STORE.root), sources=prices409.sources(STORE.root),
                               missing=cas_db405.missing(v, q.get('from') or None) if v else [], summary=cas_db405.summary(v) if v else None)
                elif path == '/api/intake/chart415':                      # 4.0.15: 원재료 입고 그래프(월별·일별, 미이용·연료용)
                    from mui import price415
                    v = intake_db_view()
                    out = price415.chart(v['ok'] if v else [], q.get('year') or None, q.get('month') or None)
                elif path == '/api/intake/price-check':                   # 4.0.15: 단가 확정 안 된 전표 · 단가 수정 · 단가 변동
                    from mui import price415
                    v = intake_db_view()
                    out = price415.report(STORE.root, v['ok'] if v else [], q.get('year') or None)
                elif path == '/api/intake/batches':
                    out = dict(items=intake.batches(conn))
                    v = intake_db_view()
                    if v:
                        out['dbRuns'] = v['runs']
                elif path == '/api/intake/batch':
                    out = intake.batch_detail(conn, q['id'])
                elif path == '/api/intake/export.xlsx':
                    with tempfile.TemporaryDirectory(prefix='mui-intake-', ignore_cleanup_errors=True) as td:
                        tmp = Path(td) / 'intake.xlsx'
                        intake.export_xlsx(conn, led, tmp)
                        intake_db_export(tmp)
                        label='실제 자료 - 원재료 입고 '+time.strftime('%Y%m%d')+'.xlsx'
                        if tmp.stat().st_size>8*1024*1024:
                            return self.send_file(tmp,name=label,mime=XLSX_MIME)
                        data=tmp.read_bytes()
                    return self.xlsx26(data,label)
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
            elif path == '/api/intake/prices/add':                            # 4.0.9: 화면 단가표(보관함에만 저장)
                from mui import prices409
                self.send_json(dict(id=prices409.manual_add(STORE.root, j)))
            elif path == '/api/intake/prices/delete':
                from mui import prices409
                self.send_json(dict(ok=prices409.manual_delete(STORE.root, str(j.get('id') or ''))))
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
            if path=='/api/weigh/login':
                self._local_only()
                from mui.weigh_login341 import available
                return self.send_json(available())
            if path=='/api/automation':
                self._local_only()
                return self.send_json(CENTER.status())
            if path=='/api/forms333/board':
                self._local_only()
                return self.send_json(DRAFTS.status())
            if path=='/api/forms333':
                self._local_only()
                info = templates333.status(samples())
                info['drafts'] = DRAFTS.status()
                return self.send_json(info)
            if path=='/api/mcp332':
                self._local_only()
                return self.send_json(mcp332.settings(STORE.root))
            if path in ('/api/bids332','/api/cash332'):
                self._local_only()
                mod = bids332 if path=='/api/bids332' else cash332
                return self.send_json(mod.snapshot(STORE.root,self.q()))
            if path in ('/api/bids332.xlsx','/api/cash332.xlsx','/api/bids332-source','/api/forms333/file','/api/forms333/sheet'):
                origin=self.headers.get('Origin')
                if ((self.headers.get('Host') or '').split(':')[0] not in ('127.0.0.1','localhost')
                    or origin and urlparse(origin).hostname not in ('localhost','127.0.0.1')
                    or self.headers.get('Sec-Fetch-Site')=='cross-site'):
                    raise PermissionError('이 PC의 통합관리에서 열어 주세요.')
                query=self.q()
                if path=='/api/forms333/sheet':
                    return self.xlsx26(*DRAFTS.sheet())
                if path=='/api/forms333/file':
                    doc=DRAFTS.download(query.get('id'),query.get('kind'))
                    return self.send_file(doc,name=doc.name)
                if path=='/api/bids332-source':
                    doc=bids332.source_file(query.get('id',''))
                    return self.send_file(doc,name=doc.name)
                if path=='/api/bids332.xlsx':
                    return self.xlsx26(bids332.workbook(STORE.root,query),bids332.export_name(query))
                month=query.get('month','')
                tag='_'+month if re.fullmatch(r'20[0-9]{2}-(0[1-9]|1[0-2])',month) else ''
                if query.get('scope')=='year' and tag:tag=tag[:5]+'년'
                return self.xlsx26(cash332.workbook(STORE.root,query),'회사수금계획'+tag+'.xlsx')
            if path=='/api/contacts415':                         # 4.0.15: 회사 연락망(이 PC의 연락망 엑셀을 읽기만 함)
                self._local_only()
                from mui import contacts415
                return self.send_json(contacts415.load())
            if path=='/api/contacts415/open':
                self._local_only()
                from mui import contacts415
                d=contacts415.load()
                folder=d.get('folder') or ''
                if folder:
                    Path(folder).mkdir(parents=True,exist_ok=True)
                    if hasattr(os,'startfile'):
                        os.startfile(folder)
                return self.send_json(dict(ok=bool(folder),folder=folder))
            if path=='/api/cash419':                             # 4.0.20: 수금계획 월별 거래처·품목
                self._local_only()
                from mui import cash419
                return self.send_json(cash419.year(STORE.root,self.q().get('year')))
            if path=='/api/sales419':                            # 4.0.19: 계약·기성(판매대장 계약별)
                self._local_only()
                from mui import sales419
                return self.send_json(sales419.contracts(STORE.root,self.q().get('year')))
            if path.startswith('/api/product412'):              # 4.0.12: 제품 출고(카스 출고 계근 + 판매대장)
                self._local_only()
                from mui import product412
                query=self.q()
                if path=='/api/product412':
                    return self.send_json(product412.summary(STORE.root,query.get('year')) or dict(missing=True))
                if path=='/api/product412/daily':
                    return self.send_json(product412.daily(STORE.root,query.get('month') or time.strftime('%Y-%m')))
                if path=='/api/product412/tickets':
                    return self.send_json(product412.search(STORE.root,query.get('from') or None,query.get('to') or None,query.get('customer') or None,query.get('q')))
                if path=='/api/product412/checks':
                    return self.send_json(product412.checks(STORE.root,query.get('year')))
                if path=='/api/product412.xlsx':
                    y=query.get('year') or time.strftime('%Y')
                    return self.xlsx26(product412.workbook(STORE.root,y),'제품출고_'+y+'.xlsx')
            if path in ('/api/purchase424','/api/purchase424.xlsx'):   # 4.0.24: 거래처별 원재료 정산(구매현황 × 계근)
                self._local_only()
                from mui import purchase424
                got=purchase424.build(STORE.root,year=self.q().get('year') or None)
                if got.get('error'):
                    return self.send_json(got,409)
                if path.endswith('.xlsx'):
                    return self.xlsx26(purchase424.workbook(got),'원재료_거래처정산_'+got['year']+'.xlsx')
                return self.send_json(got)
            if path in ('/api/tally422','/api/tally422.xlsx'):       # 4.0.23: 허가별 입고 집계
                self._local_only()
                from mui import tally422
                qq=self.q()
                got=tally422.view(STORE.root,qq.get('from') or None,qq.get('to') or None)
                if not got:
                    return self.send_json(dict(error='계근 자료를 아직 읽지 못했습니다. 1분 뒤 다시 눌러 주세요.'),409)
                if path.endswith('.xlsx'):
                    return self.xlsx26(tally422.workbook(got),'미이용_허가별입고_'+got['since']+'_'+got['until']+'.xlsx')
                return self.send_json(got)
            if path=='/api/link421':                              # 4.0.22: 계근 자료 연결 상태
                self._local_only()
                from mui import cas_db405
                return self.send_json(cas_db405.status(STORE.root).get('link') or {})
            if path=='/api/cas331':
                self._local_only()
                return self.send_json(cas331.snapshot(STORE.root,self.q()))
            if path=='/api/intake/report.xlsx':                   # 4.0.13: 원재료 입고 보고서(일일 보고·거래처·현장·월별·계근 전표)
                self._local_only()
                from mui import report413
                qq=self.q()
                data,name=report413.build(STORE.root,qq.get('from') or None,qq.get('to') or None)
                if not data:
                    return self.send_json(dict(error='계근 자료를 아직 읽지 못했습니다. 1분 뒤 다시 눌러 주세요.'),409)
                return self.xlsx26(data,name)
            if path=='/api/cas331.xlsx':
                origin=self.headers.get('Origin')
                if ((self.headers.get('Host') or '').split(':')[0] not in ('127.0.0.1','localhost')
                    or origin and urlparse(origin).hostname not in ('localhost','127.0.0.1')
                    or self.headers.get('Sec-Fetch-Site')=='cross-site'):
                    raise PermissionError('이 PC의 통합관리에서 열어 주세요.')
                cas_data=cas331.snapshot(STORE.root,self.q(),full=True)
                return self.xlsx26(cas331.workbook(cas_data),'원료계근집계_'+cas_data['from']+'_'+cas_data['to']+'.xlsx')
            if path in ('/api/hub33','/api/care33','/api/forms33','/api/form-source33','/api/journal33','/api/calendar33','/api/forms33.xlsx'):
                self._local_only()
                if path=='/api/care33':
                    return self.send_json(care33.status(STORE.root))
                if path=='/api/calendar33':
                    return self.send_json(care33.calendar(STORE.root))
                if path=='/api/hub33':
                    from mui import checks33
                    return self.send_json(checks33.snapshot(STORE.root))
                if path=='/api/journal33':
                    return self.send_json(hub33.journal(STORE.root,self.q().get('day','')))
                from mui import formcheck33
                if path=='/api/forms33':
                    return self.send_json(formcheck33.scan(False))
                if path=='/api/forms33.xlsx':
                    return self.xlsx26(formcheck33.xlsx(),'미이용_서식점검_'+time.strftime('%Y%m%d')+'.xlsx')
                src=formcheck33.original(self.q().get('id',''))
                return self.send_file(src,name=src.name)
            if path in ('/api/koen-index','/api/koen-index.xlsx','/api/koen-index/source',
                        '/api/pellet29','/api/pellet29/source','/api/pellet29.xlsx','/api/pellet29.pdf','/api/lumi-team/export.pdf',
                        '/api/pc-original','/api/lumi-team/export.xlsx','/api/data-audit','/api/data-audit.xlsx','/api/data-audit.pdf','/api/data-audit/status'):
                self._local_only()
                query=self.q()
                if path=='/api/pc-original':
                    from mui import pc_folders
                    original=pc_folders.original(query.get('id',''))
                    return self.send_file(original,name=original.name)
                if path in ('/api/lumi-team/export.pdf','/api/lumi-team/export.xlsx'):
                    from lumiteam import engine
                    fields = parse_qs(urlparse(self.path).query, keep_blank_values=True)
                    if any(len(fields.get(k, ())) != 1 or not fields[k][0].strip()
                           for k in ('project', 'id', 'rev')):
                        return self.send_json(dict(error='업무 기록을 다시 열어 주세요.'), 400)
                    # 한 번 읽은 동일한 판본을 검사하고 출력한다.
                    job = engine.get(query['project'], query['id'])
                    if query['rev'] != str(job['rev']):
                        return self.send_json(dict(error='다른 창에서 변경했습니다. 다시 열어 주세요.'), 409)
                    if path.endswith('.xlsx'):
                        from lumiteam import verified
                        return self.xlsx26(verified.export(job),'업무보고_'+safe_name(job['title'])[:64]+'.xlsx')
                    from lumiteam import formal29
                    with tempfile.TemporaryDirectory(prefix='mui-report-') as td:
                        f=Path(td)/'업무보고서.pdf'
                        f.write_bytes(formal29.pdf(job))
                        return self.send_file(f,mime='application/pdf')
                if path.startswith('/api/pellet29'):
                    from mui import pellet29
                    if path.endswith('/source'):
                        content=pellet29.source(query.get('id',''))
                        if not content:return self.send_json(dict(error='원본 경로 또는 파일 내용이 바뀌었습니다. 새로 읽기를 눌러 주세요.'),404)
                        with tempfile.TemporaryDirectory(prefix='mui-pellet-') as td:
                            f=Path(td)/'report.pdf'
                            f.write_bytes(content[1])
                            return self.send_file(f,name=content[0],mime='application/pdf')
                    data=pellet29.snapshot(refresh=query.get('refresh')=='1',wait=path.endswith(('.xlsx','.pdf')))
                    if path.endswith(('.xlsx','.pdf')):
                        from mui import pellet_export29 as ex
                        data=pellet29.filtered(data,query)
                        if path.endswith('.xlsx'):
                            return self.xlsx26(ex.xlsx(data),'펠릿_성적서_비교.xlsx')
                        with tempfile.TemporaryDirectory(prefix='mui-pellet-') as td:
                            f=Path(td)/'펠릿_성적서_비교.pdf'
                            f.write_bytes(ex.pdf(data))
                            return self.send_file(f,mime='application/pdf')
                    return self.send_json(data)
                if path.startswith('/api/data-audit'):
                    from mui import audit26
                    if path.endswith('/status'):
                        return self.send_json(audit26.status())
                    if path.endswith('.xlsx'):
                        return self.xlsx26(audit26.xlsx(),'수량_원본_검증.xlsx')
                    if path.endswith('.pdf'):
                        from mui import audit_pdf28
                        with tempfile.TemporaryDirectory(prefix='mui-quantities-') as temp:
                            p=Path(temp)/'수집허가와_원재료입고.pdf'
                            audit_pdf28.summary(p,audit26.snapshot())
                            return self.send_file(p,mime='application/pdf')
                    return self.send_json(audit26.snapshot())
                from mui import koen_index
                if path.endswith('/source'):
                    original=koen_index.source(query.get('id',''))
                    if not original:return self.send_json(dict(error='자료가 변경됐습니다. 목록을 새로 열어 주세요.'),404)
                    return self.send_file(original,name=original.name,mime=field_data.mime(original))
                if path.endswith('.xlsx'):
                    return self.xlsx26(koen_index.xlsx(contract=query.get('contract',''),month=query.get('month','')),'남동발전_월별_인덱스_단가.xlsx')
                return self.send_json(koen_index.snapshot(refresh=query.get('refresh')=='1'))
            if path.startswith('/team-assets/'):
                return team_api.handle(self, path)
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
            elif path == '/api/version-status':
                self._local_only()
                from mui import versions344
                self.send_json(versions344.status(ROOT, VERSION))
            elif path == '/api/meta':
                from mui import library as _lib
                try:
                    extra = _lib.vendors(str(STORE.root), wait=False)      # 자료 폴더를 처음 읽는 중이어도 화면은 바로 뜬다
                except Exception:
                    extra = []
                cfg = cfgmod.load(STORE.root)
                options = samples()
                extra = sorted(set(extra) | {v for s in options if not s['id'].startswith('등록:') and (v := certmod.sample_vendor(s['label']))})
                self.send_json(dict(version=VERSION, vendors=companies.all_vendors(extra),
                                    forest=dict(id=companies.FOREST, label=companies.get(companies.FOREST)['label']),
                                    samples=[dict(id=s['id'], label=s['label'], source=s.get('source','등록 원본'), vendor=certmod.sample_vendor(s['label'])) for s in options], kinds=KIND_LABEL,
                                    ocr=sys.platform == 'win32', canOpen=sys.platform == 'win32' or bool(shutil.which('xdg-open')),
                                    store=str(STORE.root), settings=cfg, lock=cfgmod.lock_info(STORE.root),
                                    terms=[dict(id=k, label=v) for k, v in cfgmod.TERMS.items()], libraryBusy=_lib.peek(str(STORE.root)) is None))
            elif path == '/api/records/sync':
                self.send_json(records.status())
            elif path == '/api/sites':
                self.send_json(dict(items=site_archive.choices(),sync=records.status()))
            elif path == '/api/sites/approval':
                row=site_archive.chosen(self.q().get('id'))
                doc=row.get('approval')
                if not doc:
                    raise ValueError('연결된 승인 공문이 없습니다.')
                path=site_archive.verified(doc)
                self.send_file(path,name=Path(doc.get('member') or doc['path']).name)
            elif path == '/api/agenda':
                self.send_json(dict(items=agenda.entries(STORE.root), areas=agenda.AREAS, states=agenda.STATES))
            elif path == '/api/agenda/history':
                self.send_json(dict(items=agenda.timeline(STORE.root, self.q().get('id',''))))
            elif path in ('/api/records/sections','/api/records/explore'):
                query = self.q()
                folder = int(query.get('folder') or 4)
                branch = query.get('branch','')
                if path.endswith('/sections'):
                    self.send_json(filecatalog.sections(folder, branch))
                else:
                    self.send_json(filecatalog.explore(folder, branch=branch, q=query.get('q',''),
                        year=query.get('year',''), page=max(0,int(query.get('page') or 0)),
                        topic=query.get('topic',''), extension=query.get('extension',''),
                        unique=query.get('unique')=='1', direct=query.get('direct')=='1'))
            elif path == '/api/records/summary':
                self.send_json(records.overview(STORE.root))
            elif path == '/api/records/list':
                kind = self.q().get('kind', 'collect')
                self.send_json(dict(rows=records.rows(kind, records.current(STORE.root))))
            elif path == '/api/records/files':
                self.send_json(records.search(self.q()))
            elif path == '/api/contract-inbox':
                self.send_json(contract_chain.inbox(self.q()))
            elif path == '/api/contract-chain':
                self.send_json(contract_chain.view(self.q()))
            elif path == '/api/contract-document':
                file, name, mime = contract_chain.original(self.q())
                self.send_file(file, name=name, mime=mime)
            elif path == '/api/contract-export':
                self.contract_export(self.q())
            elif path == '/api/cert-review':
                from mui import cert_review
                with tempfile.TemporaryDirectory(dir=WORK) as temp:
                    file = Path(temp) / '증명신청_계근검산.xlsx'
                    cert_review.export(file, records.records('cert'))
                    self.send_file(file, name=file.name, mime=XLSX_MIME)
            elif path == '/api/records/report':
                if self.q().get('kind') == 'contracts':
                    return self.contract_export({'format':'xlsx', 'scope':'active'})
                report = records.report(self.q()['kind'])
                self.send_file(report, name=report.name, mime=XLSX_MIME)
            elif path == '/api/home':
                self.send_json(home_data())
            elif path == '/api/settings':
                self.send_json(settings_view())
            elif path == '/api/mgmt':
                self.send_json(mgmtmod.load(STORE.root))
            elif path == '/api/cert-cases':
                self.send_json(dict(items=cert_cases()))
            elif path == '/api/photo-preview':
                from mui.photo_preview import thumbnail
                query = self.q()
                with LOCK:
                    current = SESSIONS.get(query.get('session')) or {}
                    a = current.get('analysis')
                    if a is not None:
                        current['used'] = time.time()
                data = thumbnail(a, query)
                if not data:
                    return self.send_json(dict(error='선택한 사진이 없습니다.'), 404)
                self.send_response(200)
                self.send_header('Cache-Control', 'private, no-store')
                self.send_header('Content-Type', 'image/jpeg')
                self.send_header('Content-Length', str(len(data)))
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
                self.end_headers()
                self.wfile.write(data)
            elif path == '/api/progress':
                with LOCK:
                    s = SESSIONS.get(self.q().get('session')) or {}
                self.send_json(dict(stage=s.get('stage') or ''))
            elif path.startswith('/api/ops/'):
                self.ops_get(path)
            elif path == '/api/archive':
                q = self.q()
                self.send_json(dict(items=STORE.list(q.get('vendor') or None, q.get('site') or None, q.get('kind') or None)))
            elif path == '/api/permits404':
                self._local_only()
                from mui import permits404
                self.send_json(permits404.public(STORE.root, refresh=self.q().get('refresh') == '1'))
            elif path == '/api/permits404/view':
                origin = self.headers.get('Origin')
                if ((self.headers.get('Host') or '').split(':')[0] not in ('127.0.0.1', 'localhost')
                        or origin and urlparse(origin).hostname not in ('localhost', '127.0.0.1')
                        or self.headers.get('Sec-Fetch-Site') == 'cross-site'):
                    raise PermissionError('이 PC의 통합관리에서 열어 주세요.')
                from mui import permits404
                item = permits404.resolve(STORE.root, self.q().get('id', ''))
                mime = permits404.view_mime(item)
                if not mime:
                    raise ValueError('이 파일은 “열기”로 PC 프로그램에서 열어 주세요.')
                self.send_inline(item['path'], item['name'], mime)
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
                rs = stats.filtered(stats.rows(STORE, str(STORE.root)), self.q())
                with tempfile.TemporaryDirectory(prefix='mui-stats-') as temp:
                    out = Path(temp) / '현장 통계.xlsx'
                    stats.to_xlsx(rs, out)
                    self.send_file(out, name='현장 통계 %s.xlsx' % time.strftime('%Y%m%d'),
                                   mime=XLSX_MIME)
            elif path.startswith('/api/intake/'):
                self.intake_get(path)
            elif path == '/api/case':
                self.send_json(STORE.get(self.q()['id']))
            elif path == '/api/download':
                q = self.q()
                p = result_file(q['id'], q.get('kind', 'xlsx'))
                self.send_file(p, mime=field_data.mime(p))
            elif path == '/api/balance':
                self.send_json(field_data.snapshot(self.q().get('refresh')=='1'))
            elif path == '/api/balance/source':
                from mui import balance_source
                original=balance_source.source_download(self.q().get('id',''))
                if not original:
                    return self.send_json(dict(error='원본을 찾지 못했습니다. 자료를 새로 읽어 주세요.'),404)
                name,data=original
                name=Path(name).name
                with tempfile.TemporaryDirectory(prefix='mui-source-') as temp:
                    p=Path(temp)/'source.bin'
                    p.write_bytes(data)
                    self.send_file(p,name=name,mime=field_data.mime(Path(name)))
            elif path in ('/api/balance.xlsx','/api/balance.pdf'):
                with tempfile.TemporaryDirectory(prefix='mui-field-') as temp:
                    q=self.q()
                    name='수집 허가량' if q.get('scope')=='approval' else '미이용 허가잔량과 증명 발급내역'
                    pdf=path.endswith('.pdf')
                    p = Path(temp) / (name+('.pdf' if pdf else '.xlsx'))
                    (field_data.pdf if pdf else field_data.export)(p,q)
                    self.send_file(p,mime='application/pdf' if pdf else XLSX_MIME)
            elif path == '/api/permits':
                from mui import permit_source
                self.send_json(permit_source.list_permits(store=STORE.root,refresh=self.q().get('refresh')=='1'))
            elif path == '/api/permits/download':
                from mui import permit_source
                with tempfile.TemporaryDirectory(prefix='mui-original-') as temp:
                    p,name,mime=permit_source.original(self.q().get('id',''),store=STORE.root,temp=temp)
                    self.send_file(p,name=name,mime=mime)
            else:
                self.send_json(dict(error='없는 주소입니다'), 404)
        except Exception as e:
            self._intake_fail(e)

    def do_PUT(self):
        try:
            path = urlparse(self.path).path
            if not self._gate(path):
                return
            self._local_only()
            q = self.q()
            if path == '/api/report':
                self.report_action(self.jbody())
            elif path == '/api/local-models':
                self.send_json(ollama26.status())
            elif path.startswith('/api/intake/'):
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
                from mui.photo_preview import IMAGES
                from mui.evidence import sha256_file
                image_id = sha256_file(dst) if dst.suffix.lower() in IMAGES else ''
                members = uploads.entries(dst, Path(name).name, rel)
                with LOCK:
                    added = uploads.register(s, members)
                self.send_json(dict(ok=True, added=added, count=len(s['files']), sha256=image_id))
            elif path == '/api/sample':
                self.send_json(register_sample(q.get('name'), self.body()))
            else:
                self.send_json(dict(error='없는 주소입니다'), 404)
        except Exception as e:
            if not isinstance(e, (ValueError, PermissionError)):
                care33.report(STORE.root,'server',e)
                traceback.print_exc()
            self.send_json(dict(error=str(e)), 403 if isinstance(e, PermissionError) else 400 if isinstance(e, ValueError) else 500)

    def _analysis(self, j):
        sid = j['session']
        with LOCK:
            s = SESSIONS.get(sid)
        if not s or not s['files']:
            raise ValueError('먼저 현장 파일을 선택하세요.')
        smp = j.get('sample') if j.get('mode')=='cert' else None
        sample_path = None
        if smp:
            sample_path = next((x['path'] for x in samples() if x['id'] == smp), None)
            if not sample_path:
                raise ValueError('선택한 증명 양식을 찾지 못했습니다. 양식을 다시 선택해 주세요.')
        mode = j.get('mode', 'collect')
        applicant = j.get('applicant') or None
        if not applicant or applicant == 'auto':          # 개인설정의 기본 신청인
            pref = cfgmod.load(STORE.root)['forms'].get('collectApplicant' if mode == 'collect' else 'certApplicant')
            applicant = pref if pref and pref != 'auto' and companies.get(pref) else applicant
        docs=docs_for(s)
        if mode=='cert':
            from copy import copy
            from mui.photo_preview import selections, IMAGES
            chosen=selections(j)
            images=set(chosen.get('photoTypes',{})) | set(chosen.get('photoStages',{}))
            docs=[copy(d) for d in docs]
            for d in docs:
                if d.sha256 in images and d.suffix in IMAGES and d.requested!='baseline':
                    d.requested='photo'
        a = pipeline.analyze(s['files'], mode, vendor=None, applicant=applicant,
                             target=j.get('target') or None, batch=certificate_batch(j) if mode=='cert' else '', sample=sample_path,
                             store_root=str(STORE.root), docs=docs)
        s['analysis'] = a
        return a

    @staticmethod
    def _options(j):
        """작성 옵션: 화면에서 고른 값 → 개인설정 기본값 순."""
        f = cfgmod.load(STORE.root)['forms']
        opts = dict(useOriginal=False, preserveOriginalDates=False)
        if j.get('mode') == 'cert':
            from mui.photo_preview import selections
            opts.update(selections(j))
            from mui import contract344
            parties = []
            for name in ('certCollector','certDistributor'):
                v = opts[name] = contract344._input(j.get(name))
                if not v:
                    continue
                who = contract344._identity(v)
                if not who or who in parties or who == contract344._identity(contract344.companies.FOREST):
                    raise ValueError('수집자·유통자·매수자는 서로 다른 이름으로 입력하세요.')
                parties.append(who)
        if j.get('receiptDate'):
            opts['receiptDate'] = j['receiptDate']
        term = j.get('collectTerm') or f['collectTerm']
        opts['collectTerm'] = term if term in cfgmod.TERMS else 'recent'
        opts['writtenDay'] = f.get('writtenDay') or 'blank'
        opts['photoSize'] = f.get('photoSize') or 'print'
        opts['siteStyle'] = f.get('siteStyle') or 'province'
        opts['plotUse'] = f.get('plotUse') or 'all'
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
        if j.get('mainRule') in ('none', 'pine', 'all'):
            opts['mainRule'] = j['mainRule']        # 주산물 합산 기준(자동 판단 대신 화면에서 고른 값)
        return opts

    def contract_export(self, query):
        with tempfile.TemporaryDirectory(dir=WORK) as temp:
            file, name, mime = contract_chain.export(query, Path(temp))
            self.send_file(file, name=name, mime=mime)

    def report_action(self, job):
        action = job.get('action','preview')
        if action=='original':
            source = reporting.source(STORE.root, job)
            return self.send_file(source, name=source.name)
        result = reporting.select(STORE.root, job)
        if action=='preview':
            return self.send_json(reporting.preview(result, job.get('page',0)))
        if action=='summarize':
            preferred=job.get('model') or local_assist.LOCAL_MODEL
            ollama26.ensure_ready(preferred)
            return self.send_json(local_assist.summarize(result['report'],local_assist.resolve_model(preferred),job.get('depth','analysis')))
        with tempfile.TemporaryDirectory() as temp:
            file, name, mime = reporting.generate(result, Path(temp), action)
            return self.send_file(file, name=name, mime=mime)

    def do_POST(self):
        try:
            path = urlparse(self.path).path
            if not self._gate(path):
                return
            self._local_only()
            if path in ('/api/weigh/login','/api/field-search'):
                if not 0<int(self.headers.get('Content-Length') or 0)<=2048:
                    raise ValueError('요청 내용을 확인하세요.')
                data=self.jbody()
                if not isinstance(data,dict):raise ValueError('요청 내용을 확인하세요.')
                if path=='/api/weigh/login':
                    if data:raise ValueError('계근대 프로그램만 열 수 있습니다.')
                    from mui.weigh_login341 import open_login
                    return self.send_json(open_login())
                from mui.field_search341 import find
                return self.send_json(find(data.get('mode'), data.get('q')))
            if path=='/api/automation':
                if not 0<int(self.headers.get('Content-Length') or 0)<=8192:
                    raise ValueError('자동화 설정을 확인하세요.')
                return self.send_json(CENTER.action(self.jbody(),open_local))
            if path=='/api/forms333/retry':
                if not 0<int(self.headers.get('Content-Length') or 0)<=4096:
                    raise ValueError('다시 작성할 폴더를 선택하세요.')
                j=self.jbody()
                return self.send_json(DRAFTS.retry(j.get('mode'),j.get('name')))
            if path=='/api/forms333/run':
                if not 0<int(self.headers.get('Content-Length') or 0)<=512:
                    raise ValueError('자동실행할 서류 종류를 확인하세요.')
                j=self.jbody()
                return self.send_json(DRAFTS.run_all(j.get('mode') or None,j.get('force') is True))
            if path=='/api/forms333/skeleton':
                if int(self.headers.get('Content-Length') or 0)>512:
                    raise ValueError('요청을 확인하세요.')
                return self.send_json(DRAFTS.skeleton())
            if path=='/api/forms333/pdf':
                if not 0<int(self.headers.get('Content-Length') or 0)<=512:
                    raise ValueError('작성본을 선택하세요.')
                return self.send_json(DRAFTS.print_again(self.jbody().get('id')))
            if path=='/api/forms333/open':
                if not 0<int(self.headers.get('Content-Length') or 0)<=512:
                    raise ValueError('폴더 종류를 확인하세요.')
                body=self.jbody()
                kind=body.get('kind')
                # 4.0.3 수집 양식 폴더(12번 폴더, 없으면 내장 양식 폴더)도 열 수 있게 한다.
                # 4.0.5 업체별 자동화 양식 폴더(없으면 만든다).
                folder=(templates333.source_dir('collect')[0] if kind=='template' else
                        DRAFTS.open_form(body.get('mode'),body.get('name')) if kind=='form' else DRAFTS.open_folder(kind))
                open_local(folder)
                return self.send_json(dict(ok=True))
            if path=='/api/forms333/template':
                if not 0<int(self.headers.get('Content-Length') or 0)<=1024:
                    raise ValueError('수집 양식을 선택하세요.')
                name=str(self.jbody().get('name') or '')
                if name and name not in {x['name'] for x in templates333.collect_choices() if x['ok']}:
                    raise ValueError('고른 수집 양식을 쓸 수 없습니다. 양식 폴더를 확인하세요.')
                cfgmod.save(STORE.root, dict(forms=dict(collectTemplate=name)))
                info = templates333.status(samples())
                info['drafts'] = DRAFTS.status()
                return self.send_json(info)
            if path=='/api/mcp332':
                if not 0<int(self.headers.get('Content-Length') or 0)<=4096:
                    raise ValueError('조회 조건의 길이를 확인하세요.')
                return self.send_json(mcp332.action(STORE.root,self.jbody()))
            if path in ('/api/bids332','/api/cash332'):
                if not 0<int(self.headers.get('Content-Length') or 0)<=131072:
                    raise ValueError('한 번에 저장할 수 있는 분량을 초과했어요.')
                mod = bids332 if path=='/api/bids332' else cash332
                return self.send_json(mod.action(STORE.root,self.jbody()))
            if path=='/api/cas331':
                if not 0<int(self.headers.get('Content-Length') or 0)<=4096:
                    raise ValueError('자료 연결 경로의 길이를 확인하세요.')
                return self.send_json(cas331.action(STORE.root,self.jbody()))
            if path=='/api/quick33':
                if not 0<int(self.headers.get('Content-Length') or 0)<=540672:
                    raise ValueError('저장 범위를 초과했습니다.')
                return self.send_json(*hub33.quick(STORE.root,self.jbody()))
            if path=='/api/care33':
                return self.send_json(care33.configure(STORE.root,self.jbody()))
            if path=='/api/forms33':
                from mui import formcheck33
                return self.send_json(formcheck33.scan(True))
            if path=='/api/koen-index/seal':
                return self.send_json(koen_index.set_seal(self.jbody()))
            if path=='/api/pc-folders':
                from mui import pc_folders
                return self.send_json(pc_folders.handle(self.jbody(),STORE.root))
            if path=='/api/ollama-start':
                from mui.ollama26 import connect
                j=self.jbody()
                return self.send_json(connect(probe=False,preferred=j.get('model') or local_assist.LOCAL_MODEL))
            if path.startswith('/api/lumi-team/'):
                return team_api.handle(self, path)
            if path == '/api/report':
                self.report_action(self.jbody())
            elif path == '/api/contract-attach':
                self.send_json(contract_chain.attach(self.jbody()))
            elif path == '/api/assistant':
                from mui import cloud27
                body=self.jbody()
                answer=mcp332.assistant(STORE.root,body)
                if answer is not None:
                    return self.send_json(answer)
                if isinstance(body,dict) and body.get('model'):
                    ollama26.ensure_ready(body['model'])
                self.send_json(cloud27.query(STORE.root,body))
            elif path == '/api/local-models':
                self.send_json(ollama26.status())
            elif path.startswith('/api/intake/'):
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
            elif path == '/api/sites/use':
                raise ValueError('이전 작성본은 보관함에서 열어 주세요. 새 작성에는 현장 원자료를 첨부하세요.')
            elif path == '/api/agenda':
                self.send_json(agenda.save(STORE.root, self.jbody()))
            elif path == '/api/records/notes':
                self.send_json(records.update(STORE.root, self.jbody()))
            elif path == '/api/records/refresh':
                self.send_json(records.refresh())
            elif path == '/api/records/open':
                args = self.jbody()
                if args.get('kind')=='agenda':
                    f = agenda.linked_source(STORE.root,args.get('key'))
                else:
                    f = records.file_for(args)
                location = str(f)
                if location.startswith(chr(92)*2 + '?' + chr(92)) and len(location)<264:
                    location = location[4:]
                self.send_json(dict(opened=open_local(location, select=bool(args.get('folder')))))
            elif path == '/api/session':
                sid = uuid.uuid4().hex[:12]
                d = WORK / sid
                d.mkdir(parents=True, exist_ok=True)
                with LOCK:
                    SESSIONS[sid] = dict(dir=d, files=[], created=time.time())
                release_sessions()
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
                    with autodraft333.GATE:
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
                items = uploads.folder_files(src)
                if any(not x.resolve().is_relative_to(src.resolve()) for x in items):
                    raise ValueError('선택한 폴더 밖으로 연결된 경로는 별도로 추가하세요.')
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
                if kind not in ('folder', 'xlsx', 'pdf'):
                    return self.send_json(dict(error='지원하지 않는 서류 종류입니다.'), 400)
                try:
                    if kind == 'folder':
                        STORE.get(j['id'])
                        return self.send_json(dict(opened=open_local(STORE.path_of(j['id']))))
                    target = result_file(j['id'], kind)
                    if not target.is_file():
                        raise FileNotFoundError()
                except FileNotFoundError:
                    return self.send_json(dict(error='이 건의 저장 파일을 찾을 수 없습니다. 저장 폴더를 확인해 주세요.'), 400)
                try:
                    opened = open_local(target)
                except OSError:
                    return self.send_json(dict(opened=False, fallback='download'))
                self.send_json(dict(opened=opened))
            elif path == '/api/archive/delete':
                ids = self.jbody().get('ids') or []
                self.send_json(STORE.delete(ids))
            elif path in ('/api/permits404/open', '/api/permits404/folders'):
                from mui import permits404
                if not 0 < int(self.headers.get('Content-Length') or 0) <= 8192:
                    raise ValueError('요청 내용을 확인하세요.')
                j = self.jbody()
                if not isinstance(j, dict):
                    raise ValueError('요청 내용을 확인하세요.')
                if path == '/api/permits404/open':
                    item = permits404.resolve(STORE.root, j.get('id', ''))
                    open_local(item['path'], select=j.get('folder') is True)
                    self.send_json(dict(ok=True))
                else:
                    permits404.save_folders(j.get('folders') or [])
                    self.send_json(permits404.public(STORE.root, refresh=True))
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
                care33.report(STORE.root,'server',e)
                traceback.print_exc()
            self.send_json(dict(error=str(e)), 403 if isinstance(e, PermissionError) else 400 if isinstance(e, ValueError) else 500)


class LocalServer(ThreadingHTTPServer):
    request_queue_size = 64
    # Windows에서 구버전이 점유한 포트에 다시 바인딩하지 않는다.
    allow_reuse_address = False

    def server_bind(self):
        if os.name == 'nt':
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def start_server():
    configured = os.environ.get('MUI_PORT')
    ports = (int(configured),) if configured else range(8765, 8805)
    for port in ports:
        try:
            return LocalServer(('127.0.0.1', port), Handler)
        except OSError:
            if configured:
                raise
    return LocalServer(('127.0.0.1', 0), Handler)


def cleanup_work():
    if WORK.is_dir():
        for d in WORK.iterdir():
            try:
                if d.is_dir() and time.time() - d.stat().st_mtime > 2 * 86400:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                pass


def sync_only():
    """창을 열지 않고, 서버와 동일한 색인 갱신을 한 번 실행한다."""
    cas331.background(STORE.root)
    for delay in (0, 3, 8, 15, 20):
        if delay:
            time.sleep(delay)
        state = records.refresh_now(on_change=site_archive.sync)
        if not state.get('busy'):
            break
    from mui import pc_folders
    pc_folders.refresh(STORE.root)
    result = {key: state.get(key) for key in (
        'checked', 'changed', 'changedNow', 'added', 'updated', 'removed', 'busy',
        'contracts', 'unavailable', 'pendingCount', 'syncError', 'contractError')}
    if result['changedNow'] is False:
        result.update(added=0, updated=0, removed=0)
    failures = ('busy', 'unavailable', 'pendingCount', 'syncError', 'contractError')
    result['ok'] = bool(state.get('checked')) and not any(state.get(k) for k in failures)
    if (state.get('contracts') or {}).get('unavailable'):
        result['ok'] = False
    print(json.dumps(result, ensure_ascii=False, default=str))
    return 0 if result['ok'] else 1


KST = dt.timezone(dt.timedelta(hours=9))
DAILY_OWNER = WORK / '자료갱신담당'


def next_daily(now, last_check):
    today = now.astimezone(KST).replace(hour=9, minute=0, second=0, microsecond=0)
    if last_check and dt.datetime.fromisoformat(last_check).astimezone(KST) >= today:
        return today + dt.timedelta(days=1)
    return today


def daily_after_close(owner, state):
    # 창과 웹서버를 닫고 현재 로그인 세션에서 파일 갱신만 기다린다.
    daily=cfgmod.load(STORE.root)['ui']['dailySync']
    if not daily and not CENTER.background():
        return
    due = next_daily(dt.datetime.now(KST), state.get('checked'))
    while True:
        time.sleep(60)
        try:
            if DAILY_OWNER.read_text('ascii') != owner or not STORE.root.is_dir():
                return
        except OSError:
            return
        def still_owner():
            try:
                return DAILY_OWNER.read_text('ascii')==owner and STORE.root.is_dir()
            except OSError:
                return False
        CENTER.tick(still_owner)
        if not daily:
            if CENTER.watching_forms() and still_owner():DRAFTS.tick(still_owner)
            if not CENTER.background():return
            continue
        DRAFTS.tick(still_owner)
        if not still_owner():
            return
        cas331.background(STORE.root)
        care33.background(STORE.root)
        now = dt.datetime.now(KST)
        if now < due:
            continue
        result = records.refresh_now(on_change=site_archive.sync)
        from mui import pc_folders
        pc_folders.refresh(STORE.root)
        if result.get('busy'):
            continue
        retry = any(result.get(k) for k in ('syncError', 'contractError', 'pendingCount', 'unavailable'))
        if retry or result.get('contracts', {}).get('unavailable'):
            due = now + dt.timedelta(minutes=15)
        else:
            due = next_daily(now, result.get('checked'))
        print('자료 자동 갱신', result.get('checked'), result.get('info'))


DRAFTS=autodraft333.Drafts((ROOT.parent.parent if ROOT.parent.name=='LUMI_16' else ROOT)/'자동작성',
                            STORE.root,Handler._options)


from mui.automation34 import Center
CENTER=Center(STORE.root,DRAFTS,ROOT)

def main():
    WORK.mkdir(parents=True, exist_ok=True)
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    if APP_MODE:                      # 콘솔 창이 없으니 기록은 파일로 남긴다
        log = open(WORK / '실행기록.txt', 'a', encoding='utf-8', buffering=1)
        sys.stdout = sys.stderr = log
        print('\n==== %s 시작 %s' % (VERSION, time.strftime('%Y-%m-%d %H:%M:%S')))
    with startup_guard():
        url = running_instance()
        if url:
            open_window(url)
            return
        cleanup_work()
        httpd = start_server()
        port = httpd.server_port
        url = f'http://127.0.0.1:{port}/'
        state = dict(port=port, url=url, pid=os.getpid(), version=VERSION)
        tmp = STATE_FILE.with_suffix('.tmp')
        tmp.write_text(json.dumps(state), 'utf-8')
        os.replace(tmp, STATE_FILE)
        owner = uuid.uuid4().hex
        if APP_MODE and not os.environ.get('MUI_NO_BROWSER'):
            DAILY_OWNER.write_text(owner, 'ascii')

    from mui import library
    threading.Thread(target=lambda: library.load(str(STORE.root), refresh=True), daemon=True).start()
    if not os.environ.get('MUI_NO_BROWSER'):
        ollama26.auto_start()
        care33.start(STORE.root,lambda:open_window(url+'#care-search'))
    ended=threading.Event()
    def current():
        if ended.is_set():
            return False
        if APP_MODE and not os.environ.get('MUI_NO_BROWSER'):
            try:
                return DAILY_OWNER.read_text('ascii')==owner
            except OSError:
                return False
        return True

    def refresh_documents():
        from mui import pc_folders
        while current():
            try:pc_folders.refresh(STORE.root)
            except Exception as exc:print('등록 폴더 갱신 보류',type(exc).__name__)
            ended.wait(60)

    def prepare_drafts():
        while current():
            DRAFTS.tick(current)
            ended.wait(30)

    def automation_worker():
        while current():
            CENTER.tick(current)
            CENTER.flag.wait(15)
            CENTER.flag.clear()
    threading.Thread(target=automation_worker,daemon=True,name='automation-center').start()
    def weigh_db_worker():
        # 4.0.8: 카스 계근 DB를 1분마다 읽는다(연결 정보가 있을 때만, 읽기 전용).
        from mui import cas_db405
        while current():
            try:
                if cas_db405.configured():
                    cas331.tick(STORE.root)
            except Exception as e:  # noqa: BLE001
                care33.report(STORE.root, 'worker', e)
            try:                                       # 4.0.9: 단가 엑셀 중 바뀐 것만 다시 읽기(한 번에 20초까지)
                from mui import prices409
                prices409.refresh(STORE.root)
            except Exception as e:  # noqa: BLE001
                care33.report(STORE.root, 'worker', e)
            time.sleep(cas_db405.wait(STORE.root))          # 4.0.22: 실패하면 10초→30초→1분→5분
    threading.Thread(target=weigh_db_worker,daemon=True,name='weigh-db').start()
    threading.Thread(target=refresh_documents,daemon=True,name='eco-folder-watch').start()
    threading.Thread(target=prepare_drafts,daemon=True,name='eco-draft-watch').start()
    records.start(on_change=site_archive.sync)
    from mui import audit26
    threading.Thread(target=audit26.watch,daemon=True,name='eco-quantity-watch').start()
    threading.Thread(target=field_data.warm, args=(STORE.root,), daemon=True).start()
    print(f'{VERSION} 실행 중: {url}  (이 창을 닫으면 종료됩니다)')
    threading.Timer(0.5, lambda: open_window(url)).start()
    if APP_MODE:
        threading.Thread(target=watchdog, args=(httpd,), daemon=True).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        ended.set()
        care33.stop()
        ollama26.stop_watching()
        httpd.server_close()
        state = records.stop()
        with startup_guard():
            release_state()
    if APP_MODE and not os.environ.get('MUI_NO_BROWSER'):
        daily_after_close(owner, state)


if __name__ == '__main__':
    if SYNC_ONLY:
        sys.exit(sync_only())
    main()
