"""밍굴컴(Windows)에서 3.1을 확인한다. 실제 설치 폴더는 읽기만 하고, 시험 사본에서만 적용·시험·되돌리기를 한다.

사용(설치본의 파이썬으로): <설치>\\runtime\\python.exe -B -X utf8 windows_check.py <설치 폴더(루미무이)> <무이_3.1_개발 폴더>
결과: <무이_3.1_개발>\\시험결과\\windows_결과.txt (화면에도 같은 내용)
업무 자료의 내용은 출력하지 않는다. 시험 입력은 모두 꾸민 값이다.
"""
import hashlib, json, os, shutil, subprocess, sys, time, zipfile
from http.client import HTTPConnection
from pathlib import Path

install = Path(sys.argv[1]).resolve()
if not (install / '버전.json').is_file() or not (install / 'app' / 'server.py').is_file():
    raise SystemExit('설치 폴더(버전.json과 app이 있는 루미무이 폴더)를 첫 인수로 주세요: ' + str(install))
work = Path(sys.argv[2]).resolve()
tests = work / '시험'
update_cmd, restore_cmd = work / '루미무이_3.1_업데이트.cmd', work / '루미무이_3.1_되돌리기.cmd'
trial = work / '시험사본' / '루미무이'
lines = []
PY = [sys.executable, '-B', '-X', 'utf8']


def say(*a):
    text = ' '.join(str(x) for x in a)
    lines.append(text)
    print(text, flush=True)


def run(args, timeout=900, env=None):
    r = subprocess.run(args, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout, env=env)
    return r.returncode, (r.stdout + r.stderr)


def tail(text, pattern=('PASS', 'FAIL', '합계', 'INFO', 'JS ')):
    return [s for s in text.splitlines() if s.startswith(pattern)]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    say('무이 3.1 Windows 확인 ·', time.strftime('%Y-%m-%d %H:%M:%S'))
    say('파이썬', sys.version.split()[0], '· 실행 파일', 'runtime' in str(Path(sys.executable).parent).lower() and '설치본 runtime' or '다른 파이썬')
    spec = json.loads(zipfile.ZipFile(update_cmd).read('manifest.json'))
    say('묶음 지문 · 업데이트', sha(update_cmd)[:16], '· 되돌리기', sha(restore_cmd)[:16])

    # 1. 실제 설치본: 읽기만
    say('\n[1] 실제 설치본 (읽기만)')
    version = json.loads((install / '버전.json').read_text('utf-8-sig')).get('version')
    state = {rel: ('3.0.2' if sha(install / rel) == v['old'] else '3.1' if sha(install / rel) == v['new'] else '수정됨') for rel, v in spec['files'].items()}
    say('버전', version, '· 대상 9개 상태', {k: list(state.values()).count(k) for k in set(state.values())})
    before_install = {rel: sha(install / rel) for rel in spec['files']}

    # 2. 시험 사본 만들기
    say('\n[2] 시험 사본')
    if trial.exists():
        shutil.rmtree(trial)
    trial.mkdir(parents=True)
    shutil.copytree(install / 'app', trial / 'app', ignore=shutil.ignore_patterns('__pycache__', 'files.lock'))
    for name in ('버전.json', '사용안내.md'):
        shutil.copy2(install / name, trial / name)
    (trial / '양식원본' / '증명').mkdir(parents=True)
    (trial / '양식원본' / '수집').mkdir(parents=True)
    say('사본 파일', sum(1 for p in trial.rglob('*') if p.is_file()), '개 · 원장·보관함·실행기는 복사하지 않음')

    # 3. 적용·되돌리기 시험
    say('\n[3] 업데이트 묶음 적용·되돌리기 (시험 사본)')
    code, text = run(PY + [str(tests / 'package_trial.py'), str(trial), str(update_cmd), str(restore_cmd)])
    for s in tail(text):
        say(' ', s)
    if code:
        say('  종료 코드', code, text[-400:])

    # 4. 3.1을 시험 사본에 적용하고 자동시험
    say('\n[4] 3.1 적용 뒤 자동시험 (시험 사본)')
    code, text = run(PY + [str(update_cmd), str(trial), 'update'])
    say('  적용', '성공' if code == 0 else '실패', text.strip().splitlines()[-1] if text.strip() else '')
    env = dict(os.environ, MUI_TEST_OUT=str(work / '시험결과' / 'windows_out'))
    for label, script in (('새 시험(test31)', tests / 'test31.py'), ('루미 출력·중단 시험(revision_test)', tests / '루미_인계시험' / 'revision_test.py')):
        try:
            code, text = run(PY + [str(script), str(trial / 'app')], env=env)
            got = tail(text)
            say('  ' + label, '· PASS', sum(s.startswith('PASS') for s in got), '· FAIL', sum(s.startswith('FAIL') for s in got), '· 종료 코드', code)
            for s in got:
                if s.startswith(('FAIL', 'INFO', '합계')):
                    say('    ', s)
            if code and not got:
                say('    ', text[-500:])
        except Exception as exc:
            say('  ' + label, '실행 오류', type(exc).__name__, str(exc)[:200])
    node = shutil.which('node')
    if node:
        for label, script in (('루미 인계 화면 시험', tests / '루미_인계시험' / 'handoff-ui.cjs'), ('가리기 시험', tests / 'mask-ui.cjs')):
            code, text = run([node, str(script), str(trial / 'app' / 'lumiteam' / 'web' / 'desk.js')])
            say('  ' + label, (tail(text) or ['출력 없음'])[-1])
    else:
        say('  화면 스크립트 시험(node) · 미실행: 이 PC에 node가 없음')

    # 5. 실제 실행: 시험 사본 서버를 따로 켜서 확인
    say('\n[5] 시험 사본 서버 실제 실행')
    box = work / '시험사본' / '격리'
    for name in ('store', 'docs', 'local'):
        (box / name).mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, MUI_NO_BROWSER='1', MUI_PORT='0', MUI_STORE=str(box / 'store'), MUI_LIBRARY=str(box / 'docs'),
               LOCALAPPDATA=str(box / 'local'), APPDATA=str(box / 'local'))
    env.pop('MUI_APP', None)
    log = open(box / 'server.log', 'w', encoding='utf-8')
    started = time.perf_counter()
    proc = subprocess.Popen(PY + [str(trial / 'app' / 'server.py')], cwd=str(trial / 'app'), env=env, stdout=log, stderr=subprocess.STDOUT)
    port = None
    try:
        state_file = trial / '작업임시' / 'server.json'
        for _ in range(240):
            if state_file.is_file():
                try:
                    port = int(json.loads(state_file.read_text('utf-8-sig'))['port'])
                    break
                except (ValueError, KeyError):
                    pass
            if proc.poll() is not None:
                break
            time.sleep(0.25)
        if not port:
            say('  서버가 켜지지 않음 · 종료 코드', proc.poll())
            return

        def call(method, path, body=None, timeout=60):
            c = HTTPConnection('127.0.0.1', port, timeout=timeout)
            headers = {'X-Mui': '1', 'Origin': 'http://127.0.0.1:%d' % port}
            data = None
            if body is not None:
                data = json.dumps(body).encode()
                headers['Content-Type'] = 'application/json'
            t = time.perf_counter()
            c.request(method, path, body=data, headers=headers)
            r = c.getresponse()
            raw = r.read()
            c.close()
            return r.status, raw, (time.perf_counter() - t) * 1000
        for _ in range(60):
            try:
                status, raw, ms = call('GET', '/api/ping')
                if status == 200:
                    break
            except OSError:
                time.sleep(0.25)
        say('  켜질 때까지 %.1f초 · 버전 응답' % (time.perf_counter() - started), json.loads(raw).get('version'))
        for path in ('/', '/api/boot', '/api/home', '/api/meta', '/team-assets/desk.js'):
            status, raw, ms = call('GET', path)
            say('  GET %s · 상태 %d · %.0f ms · %d바이트' % (path, status, ms, len(raw)))
        try:
            mem = subprocess.run(['powershell', '-NoProfile', '-Command', '(Get-Process -Id %d).WorkingSet64' % proc.pid], capture_output=True, text=True, timeout=30).stdout.strip()
            say('  서버 메모리(대기) %.0f MB' % (int(mem) / 1048576))
        except Exception:
            say('  서버 메모리 · 미측정')

        team = lambda op, body, timeout=60: call('POST', '/api/lumi-team/' + op, body, timeout)
        # 5-1 직접 인계 업무 + 판본 확인 (모델 없이)
        status, raw, ms = team('start', dict(project='eco', mode='handoff', request='시험 업무: 납품량을 확인해 줘.', source='납품량 1,234.56 t\n금액 12,345,678 원', rules=''))
        job = json.loads(raw)
        say('  직접 인계 업무 만들기 · 상태', status, '· 판본', job.get('rev'))
        if status == 200:
            q = 'project=eco&id=%s&rev=%s' % (job['id'], job['rev'])
            status, raw, ms = call('GET', '/api/lumi-team/export.xlsx?' + q)
            say('  엑셀 받기(현재 판본) · 상태', status, '· 엑셀 파일', raw[:2] == b'PK')
            status, raw, ms = call('GET', '/api/lumi-team/export.pdf?' + q)
            say('  PDF 받기(아직 본문이 없는 업무) · 상태', status, '(400이면 정상: 작성이 끝난 보고서만 PDF로 받음)')
            status2, raw2, ms = team('action', dict(project='eco', id=job['id'], rev=job['rev'], action='reply', stage=0, answer='시험 답변'))
            status, raw, ms = call('GET', '/api/lumi-team/export.xlsx?' + q)
            say('  다른 창에서 내용이 바뀐 뒤 이전 판본으로 엑셀 받기 · 상태', status, '(409면 정상)')
            status, raw, ms = call('GET', '/api/lumi-team/export.xlsx?project=eco&id=' + job['id'])
            say('  판본 없이 엑셀 받기 · 상태', status, '(400이면 정상)')

        # 5-2 실제 Gemma: 설치되어 있고 응답할 때만
        status, raw, ms = team('link-state', {})
        link = json.loads(raw) if status == 200 else {}
        models = link.get('models') or []
        say('  Ollama 연결 · 상태', link.get('state'), '· gemma4:12b 설치', 'gemma4:12b' in models)
        fixed = '\n'.join(['시험업체 · 허가 잔량 · sample.xlsx · 최근 발급 2026-11-30 · 수집자 기준', '연결 기준 잔량 300.00 t · 조회 5건',
                           '연결 허가량 1,000.00 t · 잔량 확인 4건', '연결 발급량 700.00 t',
                           '발급 내역과 연결된 허가만 집계합니다. 미연결 내역에 따라 추가 발급 가능량은 달라질 수 있습니다.', '근거가 부족한 1건은 합계에서 제외했습니다.'])

        def job_run(label, request, source, wait):
            t = time.perf_counter()
            status, raw, ms = team('start', dict(project='eco', mode='local', model='gemma4:12b', request=request, source=source, rules='', formal=True), 120)
            j = json.loads(raw)
            if status != 200:
                return say('  ' + label, '· 시작 못 함 ·', str(j.get('error'))[:120])
            while time.perf_counter() - t < wait:
                status, raw, ms = team('read', dict(project='eco', id=j['id']))
                j = json.loads(raw)
                if j.get('status') != 'running':
                    break
                call('GET', '/api/ping')
                time.sleep(1)
            step = (j.get('steps') or [{}])[-1]
            say('  ' + label, '· 결과', j.get('status'), '· %.1f초' % (time.perf_counter() - t), '· 처리 기록', step.get('label', ''), '· 본문', len(j.get('final') or ''), '자',
                ('· 오류 ' + str(j.get('error'))[:120]) if j.get('error') else '')
            return j
        if 'gemma4:12b' in models:
            job_run('정형 집계 보고서(모델 호출 없어야 함)', '아래 집계의 기준과 주요 내역, 확인할 사항을 정식 업무보고서로 작성해 줘.', fixed, 60)
            rows = '\n'.join('납품 %02d차 · 시험업체 · 납품량 %d.%02d t · 금액 %d,000 원' % (i, 100 + i, i, 1000 + i) for i in range(1, 9))
            j = job_run('맞춤 보고서(실제 Gemma 4 12B)', '시험업체 납품량과 금액을 차수별로 정리해 보고서로 써 줘.', rows, 420)
            if j and j.get('status') == 'review':
                q = 'project=eco&id=%s&rev=%s' % (j['id'], j['rev'])
                status, raw, ms = call('GET', '/api/lumi-team/export.pdf?' + q)
                say('  실제 보고서 PDF 받기 · 상태', status, '· PDF 파일', raw[:4] == b'%PDF', '· %d바이트' % len(raw))
                status, raw, ms = call('GET', '/api/lumi-team/export.xlsx?' + q)
                say('  실제 보고서 엑셀 받기 · 상태', status, '· 엑셀 파일', raw[:2] == b'PK')
        else:
            say('  실제 Gemma 보고서 · 미실행: 이 PC의 Ollama에서 gemma4:12b가 보이지 않음')
    finally:
        proc.terminate()
        try:
            proc.wait(20)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
        shutil.rmtree(trial / '작업임시', ignore_errors=True)

    # 6. 시험 사본을 3.0.2로 되돌리기
    say('\n[6] 시험 사본 되돌리기')
    for p in list(trial.rglob('__pycache__')):
        shutil.rmtree(p, ignore_errors=True)
    code, text = run(PY + [str(restore_cmd), str(trial), 'restore'])
    back = all(sha(trial / rel) == v['old'] for rel, v in spec['files'].items())
    say('  되돌리기', '성공' if code == 0 else '실패', '· 대상 9개가 3.0.2 지문', back)

    shutil.rmtree(work / '시험사본', ignore_errors=True)       # 시험 사본에는 설치본의 자료 사본이 들어 있어 남기지 않는다
    say('  시험 사본 폴더 삭제', not (work / '시험사본').exists())

    # 7. 실제 설치본이 그대로인지
    say('\n[7] 실제 설치본 변화 없음', all(sha(install / rel) == h for rel, h in before_install.items()),
        '· 버전', json.loads((install / '버전.json').read_text('utf-8-sig')).get('version'))


failed = False
try:
    main()
except Exception as exc:
    import traceback
    failed = True
    say('실행 오류', type(exc).__name__, str(exc)[:300])
    say(traceback.format_exc()[-600:])
finally:
    out = work / '시험결과'
    out.mkdir(parents=True, exist_ok=True)
    (out / 'windows_결과.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
import re
if failed or any(t.strip().startswith('FAIL') or re.search(r'· FAIL [1-9]', t) or re.match(r'\s*(적용|되돌리기) 실패', t)
                 or '실행 오류' in t or '켜지지 않음' in t or '변화 없음 False' in t for t in lines):
    sys.exit(1)
