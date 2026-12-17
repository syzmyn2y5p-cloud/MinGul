"""돌고 있는 개발 서버의 읽기 주소를 모두 불러 메뉴별 자료 규모를 요약한다(값·이름은 찍지 않는다).
사용: menu_audit.py <port> <app dir> <out.json>"""
import json, re, sys, time
from http.client import HTTPConnection
from pathlib import Path
port, app, out = int(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
text = (app / 'server.py').read_text(encoding='utf-8')
routes = set(re.findall(r"path == '(/[^']*)'", text))
for group in re.findall(r"path in \(([^)]*)\)", text):
    routes.update(re.findall(r"'(/[^']*)'", group))
body = (app / 'mui/ops.py').read_text(encoding='utf-8')
routes.update('/api/ops/' + n for n in re.findall(r"name == '([a-z0-9_.-]+)'", body))
def shape(v, depth=0):
    if isinstance(v, dict):
        if depth >= 2: return f'dict{len(v)}'
        return {k: shape(x, depth + 1) for k, x in list(v.items())[:40]}
    if isinstance(v, list):
        return f'list{len(v)}' + (f' of {shape(v[0], 2)}' if v and depth < 1 else '')
    if isinstance(v, (int, float)) and not isinstance(v, bool): return v
    if isinstance(v, str): return f'str{len(v)}'
    return v
res = {}
for path in sorted(routes):
    if not path.startswith('/api/'): continue
    c = HTTPConnection('127.0.0.1', port, timeout=60)
    t = time.time()
    try:
        c.request('GET', path, headers={'X-Mui': '1'})
        r = c.getresponse(); data = r.read(); kind = r.getheader('Content-Type') or ''
        item = dict(status=r.status, bytes=len(data), seconds=round(time.time() - t, 3))
        if 'json' in kind and r.status == 200:
            try: item['shape'] = shape(json.loads(data))
            except ValueError: pass
        res[path] = item
    except Exception as exc:
        res[path] = dict(error=str(exc)[:80])
    finally:
        c.close()
json.dump(res, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
ok = [p for p, v in res.items() if v.get('status') == 200]
print('routes', len(res), 'ok', len(ok))
for p, v in sorted(res.items(), key=lambda kv: -kv[1].get('seconds', 0))[:12]:
    print(p, v.get('status'), v.get('bytes'), v.get('seconds'))
