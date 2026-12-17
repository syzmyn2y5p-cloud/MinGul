# -*- coding: utf-8 -*-
"""대조 실행 도우미. 사용: run.py <cert|collect> <dev|base> <tag> [--only 글자] [--diag] [--nokeys]
결과는 대조\\결과\\<tag>.json, 로그는 <tag>.log. 끝에 로그 꼬리를 찍는다."""
import os
import subprocess
import sys
from pathlib import Path

mode, tree, tag = sys.argv[1:4]
rest = sys.argv[4:]
root = Path(r'C:\Users\gksal\OneDrive\문서\ChatGPT\에코에너지원')
w = root / '무이_3.4.8_개발'
py = root / 'LUMI_16' / '루미무이' / 'runtime' / 'python.exe'
out = w / '대조' / '결과' / f'{tag}.json'
if mode == 'cert':
    cmd = [str(py), str(w / '대조' / 'cert_regress.py'), str(w / tree), r'C:\Users\gksal\OneDrive\Desktop\15.미이용 인증서', str(out)]
    keys = w / '대조' / 'keys_cert.json'
else:
    cmd = [str(py), str(w / '대조' / 'site_regress.py'), str(w / tree), r'C:\Users\gksal\OneDrive\Desktop\13.미이용 수집신청서', str(out)]
    keys = w / '대조' / 'keys_collect.json'
if '--nokeys' not in rest:
    cmd += ['--keys', str(keys)]
if '--only' in rest:
    cmd += ['--only', rest[rest.index('--only') + 1]]
if '--diag' in rest:
    cmd.append('--diag')
env = dict(os.environ, PYTHONUTF8='1')
log = out.with_suffix('.log')
with open(log, 'w', encoding='utf-8') as fh:
    rc = subprocess.call(cmd, stdout=fh, stderr=subprocess.STDOUT, env=env, cwd=str(w / '대조'))
lines = log.read_text(encoding='utf-8', errors='replace').splitlines()
print('\n'.join(lines[-14:]))
print('exit', rc)
