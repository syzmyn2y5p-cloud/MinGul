"""3.1 업데이트 묶음의 적용·되돌리기 시험. 설치 폴더의 사본에서만 돌린다.

사용: python package_trial.py <3.0.2 사본 폴더(루미무이)> <루미무이_3.1_업데이트.cmd> <루미무이_3.1_되돌리기.cmd>
사본 폴더는 시험 중 바뀐다(끝나면 3.0.2 코드로 돌아온다). 실제 설치 폴더를 넣지 말 것.
"""
import hashlib, json, os, subprocess, sys, tempfile, zipfile
from pathlib import Path

root = Path(sys.argv[1]).resolve()
update_cmd, restore_cmd = Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve()
if root.parent.name == 'LUMI_16' and root.parent.parent.name == '에코에너지원':
    raise SystemExit('실제 설치 폴더에서는 이 시험을 돌리지 않습니다.')
bad = []
count = [0]


def check(name, ok, note=''):
    count[0] += 1
    print('PASS' if ok else 'FAIL', name, note)
    if not ok:
        bad.append(name)


def tree():
    out = {}
    for p in sorted(root.rglob('*')):
        rel = p.relative_to(root).as_posix()
        if p.is_file() and not rel.startswith(('업데이트백업/', '작업임시/', 'runtime/')) and '__pycache__' not in rel:
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def run(package, mode):
    r = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(package), str(root), mode], capture_output=True, text=True, encoding='utf-8')
    return r.returncode, (r.stdout + r.stderr).strip()


spec = json.loads(zipfile.ZipFile(update_cmd).read('manifest.json'))
names = list(spec['files'])
before = tree()
check('사본이 3.0.2 상태', all(before.get(k) == v['old'] for k, v in spec['files'].items()) and json.loads((root / '버전.json').read_text('utf-8'))['version'] == '3.0.2')

code, text = run(update_cmd, 'check')
check('확인만 하기: 아무것도 바꾸지 않음', code == 0 and tree() == before)

# 1. 적용
code, text = run(update_cmd, 'update')
after = tree()
check('적용: 정상 종료', code == 0, text.splitlines()[-1] if text else '')
check('적용: 대상 %d개가 모두 3.1 지문' % len(names), all(after.get(k) == v['new'] for k, v in spec['files'].items()))
check('적용: 대상 밖 파일 %d개는 그대로' % (len(before) - len(names)), all(after.get(k) == v for k, v in before.items() if k not in names) and set(after) == set(before))
check('적용: 버전 표시 3.1', json.loads((root / '버전.json').read_text('utf-8'))['version'] == '3.1')
backups = sorted((root / '업데이트백업').glob('적용전_3.0.2_*.zip'))
ok = False
if backups:
    with zipfile.ZipFile(backups[-1]) as z:
        ok = all(hashlib.sha256(z.read(k)).hexdigest() == v['old'] for k, v in spec['files'].items())
check('적용: 백업에 3.0.2 원본 %d개가 지문까지 맞게 들어 있음' % len(names), ok)
code, text = run(update_cmd, 'update')
check('다시 적용: 이미 적용됨으로 끝나고 변화 없음', code == 0 and '이미 3.1' in text and tree() == after and len(list((root / '업데이트백업').glob('적용전_3.0.2_*.zip'))) == len(backups))

# 2. 되돌리기
code, text = run(restore_cmd, 'restore')
check('되돌리기: 정상 종료', code == 0, text.splitlines()[-1] if text else '')
check('되돌리기: 모든 파일이 3.0.2 사본과 같은 지문', tree() == before)
code, text = run(restore_cmd, 'restore')
check('다시 되돌리기: 되돌릴 것 없음으로 끝남', code == 0 and '이미 3.0.2' in text and tree() == before)

# 3. 별도 수정된 파일이 있으면 아무것도 바꾸지 않는다
target = root / names[0]
original = target.read_bytes()
target.write_bytes(original + b'\n# local edit\n')
edited = tree()
code, text = run(update_cmd, 'update')
check('별도 수정 파일: 적용을 멈추고 아무것도 바꾸지 않음', code != 0 and '별도 수정된 파일' in text and tree() == edited)
target.write_bytes(original)

# 4. 실행 중이면 바꾸지 않는다 (상태 파일 + 응답하는 포트를 꾸민다)
import http.server, threading


class Ping(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header('Content-Length', '2'); self.end_headers(); self.wfile.write(b'ok')

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(('127.0.0.1', 0), Ping)
threading.Thread(target=srv.serve_forever, daemon=True).start()
work = root / '작업임시'
work.mkdir(exist_ok=True)
(work / 'server.json').write_text(json.dumps(dict(port=srv.server_port)), encoding='utf-8')
with tempfile.TemporaryDirectory() as td:
    zipfile.ZipFile(update_cmd).extractall(td)
    probe = ('import sys;sys.path.insert(0,%r);import update as u;from pathlib import Path\n'
             'try:\n u.update(Path(%r))\n print("APPLIED")\nexcept RuntimeError as e:\n print("REFUSED",e)\n') % (td, str(root))
    r = subprocess.run([sys.executable, '-B', '-X', 'utf8', '-c', probe], capture_output=True, text=True, encoding='utf-8')
check('실행 중: 적용을 거절하고 아무것도 바꾸지 않음', 'REFUSED' in r.stdout and tree() == before, r.stdout.strip()[:80])
srv.shutdown()
(work / 'server.json').unlink()

# 5. 교체 도중 실패하면 원래대로 되돌린다
with tempfile.TemporaryDirectory() as td:
    zipfile.ZipFile(update_cmd).extractall(td)
    probe = ('import sys;sys.path.insert(0,%r);import update as u;from pathlib import Path\n'
             'real=u.write_file;n=[0]\n'
             'def flaky(path,data):\n n[0]+=1\n if n[0]==5:raise OSError("시험용 실패")\n real(path,data)\n'
             'u.write_file=flaky\n'
             'try:\n u.update(Path(%r))\n print("APPLIED")\nexcept OSError as e:\n print("FAILED",e)\n') % (td, str(root))
    r = subprocess.run([sys.executable, '-B', '-X', 'utf8', '-c', probe], capture_output=True, text=True, encoding='utf-8')
check('도중 실패: 이미 바꾼 4개까지 원래대로 되돌림', 'FAILED' in r.stdout and tree() == before, r.stdout.strip()[:80])

print('합계', count[0] - len(bad), '/', count[0])
sys.exit(1 if bad else 0)
