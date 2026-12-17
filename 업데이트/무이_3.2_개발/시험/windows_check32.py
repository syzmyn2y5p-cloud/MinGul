"""밍굴컴(Windows)에서 3.2를 확인한다. 실제 설치 폴더는 읽기만 하고, 시험 사본에서만 적용·시험·되돌리기·작성을 한다.

사용(설치본의 파이썬으로): <설치>\\runtime\\python.exe -B -X utf8 windows_check32.py [분 단위 대조 시간, 기본 25]
위치는 스스로 찾는다: 이 파일은 <에코에너지원>\\무이_3.2_개발\\시험 에 있고, 설치본은 <에코에너지원>\\LUMI_16\\루미무이.
결과: <무이_3.2_개발>\\시험결과\\windows_결과32.txt (끝나면 마지막 줄에 CHECK32-END)
업무 자료의 내용(이름·주소·연락처·금액)은 찍지 않는다. 건수와 합계, 같음/다름만 적는다.
도장 그림은 복사하지 않는다(시험 사본에는 같은 이름의 빈 그림만 둔다). 끝나면 시험 사본을 지운다.
"""
import hashlib, json, os, shutil, subprocess, sys, time, zipfile
from http.client import HTTPConnection
from pathlib import Path

HERE = Path(__file__).resolve().parent
work = HERE.parent
company = work.parent
install = company / 'LUMI_16' / '루미무이'
folder13 = Path(os.environ.get('USERPROFILE', str(Path.home()))) / 'OneDrive' / 'Desktop' / '13.미이용 수집신청서'
minutes = float(sys.argv[1]) if len(sys.argv) > 1 else 25.0
quick = len(sys.argv) > 2 and sys.argv[2] == 'quick'      # quick: 실자료 메뉴 건수와 13번 폴더 대조는 건너뛴다
results = work / '시험결과'
results.mkdir(exist_ok=True)
out_txt = results / ('windows_결과32_묶음확인.txt' if len(sys.argv) > 2 and sys.argv[2] == 'quick' else 'windows_결과32.txt')
update_cmd, restore_cmd = work / '루미무이_3.2_업데이트.cmd', work / '루미무이_3.2_되돌리기.cmd'
trial_root = work / '시험사본'
PY = [sys.executable, '-B', '-X', 'utf8']
lines = []


def say(*a):
    text = ' '.join(str(x) for x in a)
    lines.append(text)
    print(text, flush=True)
    try:
        out_txt.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    except OSError:
        pass


def run(args, timeout=900, env=None, cwd=None):
    try:
        r = subprocess.run(args, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout, env=env, cwd=cwd)
        return r.returncode, (r.stdout + r.stderr)
    except subprocess.TimeoutExpired:
        return -9, '시간 초과'


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def marks(text):
    got = [s.strip() for s in text.splitlines() if s.strip().startswith(('PASS', 'FAIL', 'NOT RUN', '합계'))]
    return got


def blank_png(path):
    """도장 그림 자리에 둘 빈 그림(투명 1칸)."""
    import struct, zlib
    raw = b'\x00\x00\x00\x00\x00'
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 6, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b'')
    Path(path).write_bytes(png)


def copy_trial(dest):
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    shutil.copytree(install / 'app', dest / 'app', ignore=shutil.ignore_patterns('__pycache__', 'files.lock', 'seals'))
    seals = install / 'app' / 'data' / 'seals'
    n = 0
    if seals.is_dir():
        for p in seals.rglob('*'):
            if p.is_file():
                q = dest / 'app' / 'data' / 'seals' / p.relative_to(seals)
                q.parent.mkdir(parents=True, exist_ok=True)
                if p.suffix.lower() == '.png':
                    blank_png(q)
                elif p.suffix.lower() == '.json':
                    shutil.copy2(p, q)
                n += 1
    for name in ('버전.json', '사용안내.md'):
        shutil.copy2(install / name, dest / name)
    if (install / '양식원본').is_dir():
        shutil.copytree(install / '양식원본', dest / '양식원본')
    else:
        (dest / '양식원본' / '증명').mkdir(parents=True)
        (dest / '양식원본' / '수집').mkdir(parents=True)
    return sum(1 for p in dest.rglob('*') if p.is_file()), n


def serve(app_root, box, store=None, library=True):
    for name in ('store', 'docs', 'local'):
        (box / name).mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, MUI_NO_BROWSER='1', MUI_PORT='0', MUI_STORE=str(store or (box / 'store')),
               LOCALAPPDATA=str(box / 'local'), APPDATA=str(box / 'local'))
    if library:
        env['MUI_LIBRARY'] = str(box / 'docs')
    else:
        env.pop('MUI_LIBRARY', None)
    env.pop('MUI_APP', None)
    state_file = app_root / '작업임시' / 'server.json'
    if state_file.is_file():
        state_file.unlink()
    log = open(box / 'server.log', 'w', encoding='utf-8')
    proc = subprocess.Popen(PY + [str(app_root / 'app' / 'server.py')], cwd=str(app_root / 'app'), env=env, stdout=log, stderr=subprocess.STDOUT)
    port = None
    for _ in range(480):
        if state_file.is_file():
            try:
                port = int(json.loads(state_file.read_text('utf-8-sig'))['port'])
                break
            except (ValueError, KeyError):
                pass
        if proc.poll() is not None:
            break
        time.sleep(0.25)
    return proc, port, log


def call(port, path, timeout=180):
    c = HTTPConnection('127.0.0.1', port, timeout=timeout)
    t = time.perf_counter()
    c.request('GET', path, headers={'X-Mui': '1', 'Origin': 'http://127.0.0.1:%d' % port})
    r = c.getresponse()
    raw = r.read()
    kind = r.getheader('Content-Type') or ''
    c.close()
    return r.status, raw, kind, (time.perf_counter() - t) * 1000


def stop(proc, log):
    try:
        proc.terminate()
        proc.wait(timeout=20)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
    log.close()


def top_numbers(obj):
    """맨 위 칸의 숫자와 목록 길이만(값·이름은 적지 않는다)."""
    out = []
    if isinstance(obj, dict):
        for k, v in list(obj.items())[:14]:
            if isinstance(v, bool) or any(w in str(k).lower() for w in ('amount', 'price', 'won', 'pay', 'money')):
                continue                   # 금액은 적지 않는다
            if isinstance(v, (int, float)):
                out.append('%s=%s' % (k, ('%.2f' % v).rstrip('0').rstrip('.') if isinstance(v, float) else v))
            elif isinstance(v, list):
                out.append('%s=%d건' % (k, len(v)))
            elif isinstance(v, dict):
                out.append('%s=%d칸' % (k, len(v)))
    elif isinstance(obj, list):
        out.append('%d건' % len(obj))
    return ', '.join(out)[:200]


def regress(label, app_root, out_json, budget):
    if out_json.is_file():
        try:
            first = json.loads(out_json.read_text('utf-8')).get('summary') or {}
            if not first.get('linkOff'):           # 1차 결과(기존 작성본을 찾아 쓰던 방식)는 이름을 바꿔 남긴다
                keep = out_json.with_name(out_json.stem + '_1차_기존작성본사용.json')
                if not keep.exists():
                    out_json.replace(keep)
        except (OSError, ValueError):
            pass
    code, text = run(PY + [str(HERE / 'site_regress.py'), str(app_root), str(folder13), str(out_json), '--budget', str(int(budget))],
                     timeout=int(budget) + 1500)
    if not out_json.is_file():
        say('  ' + label, '· 결과 파일 없음 · 종료 코드', code, '·', (text.strip().splitlines() or [''])[-1][:160])
        return None
    d = json.loads(out_json.read_text('utf-8'))
    s = d['summary']
    recent = [r for r in d['results'] if r.get('ok') and (r.get('written') or '') >= '2026-07']
    say('  ' + label, '· 현장', s.get('found'), '· 작성', s['made'], '· 작성 실패', s['errors'], '· 미실행(시간)', s.get('notRun'),
        '· 같은 칸 %d/%d' % (s['same'], s['total']), '· 막힘 현장', s['blocked'], '· %s초' % s['seconds'])
    say('    7월 이후 제출본', len(recent), '곳 · 같은 칸 %d/%d' % (sum(r['same'] for r in recent), sum(r['total'] for r in recent)),
        '· 표준지 여러 곳에서 한 곳 고른 현장', sum(1 for r in d['results'] if r.get('plotPick')))
    return d


def finish(spec, before_install):
    say('\n[8] 마무리')
    after_install = {rel: (sha(install / rel) if (install / rel).is_file() else '') for rel in spec['files']}
    say('실제 설치본 대상 파일 변화', '없음' if after_install == before_install else '있음(확인 필요)')
    shutil.rmtree(trial_root, ignore_errors=True)
    say('시험 사본 삭제', '완료' if not trial_root.exists() else '일부 남음')


def main():
    say('무이 3.2 Windows 확인 ·', time.strftime('%Y-%m-%d %H:%M:%S'))
    say('파이썬', sys.version.split()[0], '·', '설치본 runtime' if 'runtime' in str(Path(sys.executable).parent).lower() else '다른 파이썬')
    if not (install / '버전.json').is_file():
        say('설치 폴더를 찾지 못함')
        return
    spec = json.loads(zipfile.ZipFile(update_cmd).read('manifest.json'))
    say('묶음 지문 · 업데이트', sha(update_cmd)[:16], '· 되돌리기', sha(restore_cmd)[:16], '· 대상 파일', len(spec['files']))

    say('\n[1] 실제 설치본 (읽기만)')
    version = json.loads((install / '버전.json').read_text('utf-8-sig')).get('version')
    state = {}
    for rel, v in spec['files'].items():
        p = install / rel
        h = sha(p) if p.is_file() else ''
        state[rel] = '3.1' if h == v['old'] else '3.2' if h == v['new'] else '다름'
    say('버전 표시', version, '· 대상', len(state), '개 상태', {k: list(state.values()).count(k) for k in sorted(set(state.values()))})
    for rel, st in state.items():
        if st == '다름':
            say('  3.1 지문과 다른 파일:', rel)
    before_install = {rel: (sha(install / rel) if (install / rel).is_file() else '') for rel in spec['files']}
    ready = all(st == '3.1' for st in state.values()) and version == '3.1'

    say('\n[2] 시험 사본 (도장 그림은 빈 그림으로 대신함)')
    a, b = trial_root / 'A' / '루미무이', trial_root / 'B' / '루미무이'
    na, seals = copy_trial(a)
    say('사본 A 파일', na, '개 · 도장 자리', seals, '개 · 원장·보관함·실행기는 복사하지 않음')
    if not ready:
        say('설치본이 3.1 지문과 달라 묶음 적용 시험을 할 수 없음. 여기서 멈춤.')
        return

    say('\n[3] 업데이트 묶음 적용·되돌리기 (사본 A)')
    code, text = run(PY + [str(HERE / 'package_trial32.py'), str(a), str(update_cmd), str(restore_cmd)])
    got = marks(text)
    say('  PASS', sum(s.startswith('PASS') for s in got), '· FAIL', sum(s.startswith('FAIL') for s in got), '· 종료 코드', code)
    for s in got:
        if s.startswith('FAIL'):
            say('   ', s[:200])

    say('\n[4] 3.2 적용 뒤 자동시험 (사본 A)')
    nb, _ = copy_trial(b)            # B는 3.1 그대로 두고 비교에 쓴다
    code, text = run(PY + [str(update_cmd), str(a), 'update'])
    say('  적용', '성공' if code == 0 else '실패', (text.strip().splitlines() or [''])[-1][:120])
    applied = json.loads((a / '버전.json').read_text('utf-8-sig')).get('version')
    say('  사본 A 버전', applied, '· 사본 B 버전', json.loads((b / '버전.json').read_text('utf-8-sig')).get('version'))
    for label, script in (('3.2 시험(test32)', HERE / 'test32.py'), ('3.1 시험(test31)', HERE / 'test31.py'),
                          ('루미 출력·중단 시험(revision_test)', HERE / '루미_인계시험' / 'revision_test.py')):
        if not script.is_file():
            say('  ' + label, '· NOT RUN: 시험 파일 없음')
            continue
        code, text = run(PY + [str(script), str(a / 'app')])
        got = marks(text)
        say('  ' + label, '· PASS', sum(s.startswith('PASS') for s in got), '· FAIL', sum(s.startswith('FAIL') for s in got),
            '· NOT RUN', sum(s.startswith('NOT RUN') for s in got), '· 종료 코드', code)
        for s in got:
            if s.startswith(('FAIL', 'NOT RUN', '합계')):
                say('    ', s[:200])
        if code and not got:
            say('    ', text[-300:].replace('\n', ' / '))

    say('\n[5] 사본 A 서버 실제 실행 (빈 보관함)')
    box = trial_root / '격리'
    t0 = time.perf_counter()
    proc, port, log = serve(a, box)
    if not port:
        say('  서버가 켜지지 않음 · 종료 코드', proc.poll())
    else:
        try:
            say('  켜짐 %.1f초' % (time.perf_counter() - t0))
            st, raw, _k, ms = call(port, '/api/ping')
            say('  ping', st, json.loads(raw).get('version'), '%.0fms' % ms)
            for path in ('/api/home', '/api/home', '/api/settings', '/api/meta'):
                st, raw, _k, ms = call(port, path)
                say('  %s %s %.0fms %d바이트' % (path, st, ms, len(raw)))
            st, raw, _k, ms = call(port, '/api/settings')
            forms = (json.loads(raw).get('settings') or {}).get('forms') or {}
            say('  설정 기본값', {k: forms.get(k) for k in ('collectTerm', 'writtenDay', 'siteStyle', 'plotUse', 'photoSize')})
            st, raw, _k, ms = call(port, '/api/case')
            say('  값이 빠진 요청', st)
        finally:
            stop(proc, log)

    if quick:
        say('\n[6]·[7] 건너뜀(quick)')
        return finish(spec, before_install)
    say('\n[6] 실제 자료로 메뉴별 건수 (보관함 사본 + 실제 자료 폴더 읽기, 사본 A 서버)')
    real_store = install / '보관함'
    store_copy = trial_root / '보관함사본'
    if real_store.is_dir():
        size = sum(p.stat().st_size for p in real_store.rglob('*') if p.is_file())
        count = sum(1 for p in real_store.rglob('*') if p.is_file())
        say('  보관함 %d개 파일 · %.1fMB' % (count, size / 1048576))
        locked = False
        try:
            lock = json.loads((real_store / '_설정' / '잠금.json').read_text('utf-8'))
            locked = bool(lock.get('hash') and lock.get('salt'))
        except (OSError, ValueError):
            locked = False
        if locked:
            say('  화면 잠금이 켜져 있어 보관함을 복사하지 않고 메뉴별 건수도 읽지 않음 · NOT RUN (잠금을 건드리지 않음)')
        elif size <= 600 * 1048576:
            if store_copy.exists():
                shutil.rmtree(store_copy, ignore_errors=True)
            shutil.copytree(real_store, store_copy, ignore=shutil.ignore_patterns('*.lock', '_휴지통'))
            box2 = trial_root / '격리2'
            proc, port, log = serve(a, box2, store=store_copy, library=False)
            if not port:
                say('  서버가 켜지지 않음 · 종료 코드', proc.poll())
            else:
                try:
                    text = (a / 'app' / 'server.py').read_text(encoding='utf-8')
                    import re
                    routes = set(re.findall(r"path == '(/[^']*)'", text))
                    for group in re.findall(r"path in \(([^)]*)\)", text):
                        routes.update(re.findall(r"'(/[^']*)'", group))
                    stat = {}
                    slow = []
                    for path in sorted(r for r in routes if r.startswith('/api/')):
                        try:
                            st, raw, kind, ms = call(port, path)
                        except Exception as exc:
                            stat['오류'] = stat.get('오류', 0) + 1
                            say('   ', path, '호출 오류', type(exc).__name__)
                            continue
                        stat[st] = stat.get(st, 0) + 1
                        if ms > 3000:
                            slow.append('%s %.1f초' % (path, ms / 1000))
                        if st == 500:
                            say('   ', path, '500')
                        if st == 200 and 'json' in kind:
                            try:
                                nums = top_numbers(json.loads(raw))
                            except ValueError:
                                nums = ''
                            if nums:
                                say('   ', path, '·', nums)
                    say('  읽기 주소 응답', dict(sorted(stat.items(), key=lambda kv: str(kv[0]))), '· 3초 넘은 주소', slow or '없음')
                    st, raw, kind, ms = call(port, '/api/data-audit')
                    if st == 200:
                        d = json.loads(raw)
                        say('  자료 점검: 문제', len(d.get('issues') or []), '건 · 확인할 파일', d.get('pendingFiles'), '· 잔량', {k: v for k, v in (d.get('balance') or {}).items() if isinstance(v, (int, float))})
                        for it in (d.get('issues') or [])[:8]:
                            say('    -', str(it)[:70])
                finally:
                    stop(proc, log)
        else:
            say('  보관함이 커서 복사하지 않음 · NOT RUN')
    else:
        say('  보관함 폴더 없음 · NOT RUN')

    say('\n[7] 13번 폴더 전체로 수집신청 다시 만들기와 제출본 대조 (한 버전에 최대 %d분)' % minutes)
    say('  대조할 때는 새 현장처럼 만든다: 앱이 같은 현장의 기존 작성본(= 대조할 제출본)을 찾아 그 값을 가져다 쓰지 못하게 막음')
    if folder13.is_dir():
        d32 = regress('3.2 (사본 A)', a, results / '대조13_3.2.json', minutes * 60)
        d31 = regress('3.1 (사본 B)', b, results / '대조13_3.1.json', minutes * 60)
        if d32 and d31:
            A = {r['site']: r for r in d31['results']}
            both = [(A[r['site']], r) for r in d32['results'] if r['site'] in A]
            say('  두 버전 모두 돌린 현장', len(both), '· 3.1 작성 실패', sum(1 for x, _y in both if not x.get('ok')), '· 3.2 작성 실패', sum(1 for _x, y in both if not y.get('ok')))
            ok = [(x, y) for x, y in both if x.get('ok') and y.get('ok')]
            say('  둘 다 작성된 현장', len(ok), '· 같은 칸 3.1 %d → 3.2 %d (비교 칸 %d)' % (sum(x['same'] for x, _ in ok), sum(y['same'] for _, y in ok), sum(y['total'] for _, y in ok)))
            worse = [y['site'] for x, y in ok if y['same'] < x['same']]
            say('  3.2에서 같은 칸이 줄어든 현장', len(worse), worse[:10])
            import re as _re
            down_kind = {}
            detail = []
            for x, y in ok:
                ix, iy = dict((n, o) for n, o in x.get('items') or []), dict((n, o) for n, o in y.get('items') or [])
                ny = dict((n, t) for n, t in y.get('diff') or [])
                down = [n for n in ix if ix[n] and n in iy and not iy[n]]
                for n in down:
                    k = _re.sub(r'\d+', '#', n)
                    down_kind[k] = down_kind.get(k, 0) + 1
                if down:
                    detail.append((y['same'] - x['same'], y['site'], x, y, down, ny))
            say('  3.1에서 같았는데 3.2에서 달라진 칸이 있는 현장', len(detail), '· 종류별', dict(sorted(down_kind.items(), key=lambda kv: -kv[1])[:12]))
            for delta, site, x, y, down, ny in sorted(detail, key=lambda t: t[0])[:8]:
                say('    %s · 3.1 %d/%d → 3.2 %d/%d' % (_re.sub(r'\([^)]*\)', '', site)[:34], x['same'], x['total'], y['same'], y['total']))
                for n in down[:8]:
                    say('       %s : %s' % (n, str(ny.get(n))[:60]))
            notrun = (d32['summary'].get('notRun'), d31['summary'].get('notRun'))
            say('  시간 한도로 돌리지 못한 현장 · 3.2 %s곳 · 3.1 %s곳' % notrun)
            picks = [r for r in d32['results'] if r.get('plotPick')]
            for r in picks[:20]:
                hit = dict((n, o) for n, o in r.get('items') or [])
                say('    표준지 고른 현장', r['site'][:36], '· 표준지면적', '같음' if hit.get('수량표1 표준지면적') else '다름', '· 측정 본수', '같음' if hit.get('수량표1 측정 본수') else '다름')
            errs = [r for r in d32['results'] if not r.get('ok')]
            for r in errs[:12]:
                say('    3.2 작성 실패', r['site'][:36], '·', str(r.get('error'))[:60])
    else:
        say('  13번 폴더를 찾지 못함 · NOT RUN')

    finish(spec, before_install)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:            # noqa: BLE001
        say('중단 ·', type(exc).__name__, str(exc)[:200])
    say('CHECK32-END')
