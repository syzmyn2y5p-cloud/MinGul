# -*- coding: utf-8 -*-
"""설치본을 임시 사본으로 복사해 13번(수집신청)·15번(증명) 폴더 대조를 돌린다.
설치본·원본 폴더는 읽기만 한다. 결과는 이 파일 옆 '결과' 폴더에만 쓴다.
사용: <설치본 runtime 파이썬> run_review348.py [collect|cert|both] [예산초] [추가 인자...]
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[2]                         # ...\에코에너지원 (업데이트\무이_4.0_개발\대조)
INSTALL = BASE / 'LUMI_16' / '루미무이'
DESK = Path.home() / 'OneDrive' / 'Desktop'
what = sys.argv[1] if len(sys.argv) > 1 else 'both'
budget = sys.argv[2] if len(sys.argv) > 2 else '1500'
extra = sys.argv[3:]
out = HERE / '결과'
out.mkdir(exist_ok=True)
tree = Path(tempfile.gettempdir()) / 'mui414_review' / 'tree'
if tree.exists():
    shutil.rmtree(tree, ignore_errors=True)
tree.mkdir(parents=True, exist_ok=True)
shutil.copytree(INSTALL / 'app', tree / 'app', ignore=shutil.ignore_patterns('__pycache__', 'files.sqlite', 'files.lock'))
for name in ('양식원본', '버전.json'):
    src = INSTALL / name
    if src.is_dir():
        shutil.copytree(src, tree / name)
    elif src.is_file():
        shutil.copy2(src, tree / name)
print('TREE', (tree / '버전.json').read_text(encoding='utf-8')[:90], flush=True)
env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1')
jobs = []
if what in ('collect', 'both'):
    jobs.append(('collect', [sys.executable, str(HERE / 'site_regress.py'), str(tree), str(DESK / '13.미이용 수집신청서'),
                             str(out / 'collect414.json'), '--budget', budget] + extra))
if what in ('cert', 'both'):
    jobs.append(('cert', [sys.executable, str(HERE / 'cert_regress.py'), str(tree), str(DESK / '15.미이용 인증서'),
                          str(out / 'cert414.json'), '--budget', budget] + extra))
if what == 'diag':
    jobs.append(('collect_diag', [sys.executable, str(HERE / 'site_regress.py'), str(tree), str(DESK / '13.미이용 수집신청서'),
                                  str(out / 'collect414_diag.json'), '--budget', budget, '--diag', '--keys', str(HERE / 'keys_collect.json')] + extra))
    jobs.append(('cert_diag', [sys.executable, str(HERE / 'cert_regress.py'), str(tree), str(DESK / '15.미이용 인증서'),
                               str(out / 'cert414_diag.json'), '--budget', budget, '--diag', '--keys', str(HERE / 'keys_cert.json')] + extra))
    jobs.append(('cert_rest', [sys.executable, str(HERE / 'cert_regress.py'), str(tree), str(DESK / '15.미이용 인증서'),
                               str(out / 'cert414_rest.json'), '--budget', budget, '--skip', '80'] + extra))
procs = []
for name, cmd in jobs:
    log = open(out / (name + '414.log'), 'w', encoding='utf-8')
    procs.append((name, subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, cwd=str(HERE)), log))
t0 = time.time()
for name, p, log in procs:
    code = p.wait()
    log.close()
    tail = (out / (name + '414.log')).read_text(encoding='utf-8', errors='replace').strip().splitlines()[-1:]
    print('DONE', name, 'exit', code, 'sec', round(time.time() - t0), tail, flush=True)
shutil.rmtree(tree.parent, ignore_errors=True)
print('REVIEW414-END', flush=True)
