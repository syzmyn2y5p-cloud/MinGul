# -*- coding: utf-8 -*-
"""작업본을 임시 사본으로 떠서 13번(수집)·15번(증명) 전 현장을 나눠서 동시에 대조한다. 원본은 읽기만.
사용: python run421.py <이름표> [collect|cert|both] [동시 개수] [추가 인자...]   결과: 대조/결과421/<이름표>_*.json"""
import json, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
WORK = Path(os.environ.get('RUN421_SRC') or HERE.parent / '작업본')
DESK = Path.home() / 'OneDrive' / 'Desktop'
tag = sys.argv[1]
what = sys.argv[2] if len(sys.argv) > 2 else 'both'
n = int(sys.argv[3]) if len(sys.argv) > 3 else 3
extra = sys.argv[4:]
out = HERE / '결과421'; out.mkdir(exist_ok=True)
tree = Path(tempfile.gettempdir()) / ('mui421_' + tag)
shutil.rmtree(tree, ignore_errors=True); tree.mkdir(parents=True)
shutil.copytree(WORK / 'app', tree / 'app', ignore=shutil.ignore_patterns('__pycache__', 'files.sqlite', 'files.lock'))
shutil.copytree(WORK / '양식원본', tree / '양식원본'); shutil.copy2(WORK / '버전.json', tree / '버전.json')
env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1')
jobs = []
for kind, script, folder in (('collect', 'site_regress.py', '13.미이용 수집신청서'), ('cert', 'cert_regress.py', '15.미이용 인증서')):
    if what in (kind, 'both'):
        for k in range(n):
            o = out / f'{tag}_{kind}_{k}.json'
            log = open(out / f'{tag}_{kind}_{k}.log', 'w', encoding='utf-8')
            cmd = [sys.executable, '-B', str(HERE / script), str(tree), str(DESK / folder), str(o), '--shard', f'{k}/{n}'] + extra
            jobs.append((kind, o, subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, cwd=str(HERE)), log))
t0 = time.time()
for kind, o, p, log in jobs:
    print(kind, o.name, 'exit', p.wait(), round(time.time() - t0), flush=True); log.close()
for kind in ('collect', 'cert'):
    rs, found = [], 0
    for kd, o, p, log in jobs:
        if kd == kind and o.exists():
            rs += json.loads(o.read_text(encoding='utf-8'))['results']
    if not rs: continue
    done = [r for r in rs if r.get('ok')]
    (out / f'{tag}_{kind}.json').write_text(json.dumps(dict(results=rs), ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(kind, 'sites', len(rs), 'made', len(done), 'err', len(rs) - len(done), 'same', sum(r['same'] for r in done), '/', sum(r['total'] for r in done), 'blocked', sum(1 for r in done if r['blocking']))
shutil.rmtree(tree, ignore_errors=True)
