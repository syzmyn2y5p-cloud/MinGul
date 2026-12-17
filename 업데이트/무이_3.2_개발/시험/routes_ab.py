"""기존 기능 퇴행 확인용. 한 소스 트리의 서버를 격리해 켜고, 읽기 주소 전부와 화면 파일의 응답을 기록한다.

사용: python routes_ab.py <app 폴더> <결과.json>
두 트리(3.0.2 원본, 3.1 개발본)의 결과 파일을 compare_ab.py로 비교한다.
실제 업무 자료를 쓰지 않는다(빈 보관함 + 프로그램이 넣는 예시 자료).
"""
import hashlib, json, os, re, sys, tempfile, threading
from http.client import HTTPConnection
from pathlib import Path


def main(app, out):
    sys.path.insert(0, str(app))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        box = Path(tmp).resolve()
        os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, MUI_NO_BROWSER='1', MUI_STORE=str(box / 'store'),
                          MUI_LIBRARY=str(box / 'docs'), TMP=tmp, TEMP=tmp, TMPDIR=tmp, MUI_PORT='0')
        tempfile.tempdir = tmp
        import server
        server.Handler.log_message = lambda *args: None
        h = server.LocalServer(('127.0.0.1', 0), server.Handler)
        threading.Thread(target=h.serve_forever, daemon=True).start()
        text = (app / 'server.py').read_text(encoding='utf-8')
        routes = sorted(set(re.findall(r"path == '(/[^']*)'", text)) | set(re.findall(r"path in \(([^)]*)\)", text) and []))
        for group in re.findall(r"path in \(([^)]*)\)", text):
            routes.extend(re.findall(r"'(/[^']*)'", group))
        for mod, prefix in (('mui/ops.py', '/api/ops/'),):
            body = (app / mod).read_text(encoding='utf-8')
            routes.extend(prefix + n for n in re.findall(r"name == '([a-z0-9_.-]+)'", body))
        routes = sorted(set(routes))
        result = {}

        def norm(data, kind):
            if 'spreadsheetml' in kind:
                import io
                from openpyxl import load_workbook
                bk = load_workbook(io.BytesIO(data))
                s = json.dumps([[ws.title, [[c.value if not hasattr(c.value, 'isoformat') else '<TIME>' for c in row] for row in ws.iter_rows()]] for ws in bk.worksheets],
                                  ensure_ascii=False, default=str).replace(str(app.parent), '<ROOT>')
                return re.sub(r'20\d\d-\d\d-\d\d[ T]\d\d:\d\d(:\d\d)?', '<TIME>', s)
            if 'json' in kind or 'text' in kind or 'javascript' in kind or 'html' in kind or 'css' in kind:
                s = data.decode('utf-8', 'replace')
                s = s.replace(tmp, '<TMP>').replace(str(box), '<TMP>').replace(str(app.parent), '<ROOT>')
                s = re.sub(r'루미 × 무이 3\.[0-9.]+', '<VERSION>', s)
                s = re.sub(r'20\d\d-\d\d-\d\d[ T]\d\d:\d\d(:\d\d)?', '<TIME>', s)
                s = re.sub(r'"(seconds|elapsed|ms|port|pid|checkedAt|at|updated|token|session|stamp|mtime|age)": ?[-0-9.e"a-f]+', r'"\1":0', s)
                if 'json' in kind:
                    try:
                        s = json.dumps(json.loads(s), ensure_ascii=False, sort_keys=True)   # 항목 순서는 비교하지 않는다
                    except ValueError:
                        pass
                return s
            return None

        for method in ('GET',):
            for path in routes:
                c = HTTPConnection('127.0.0.1', h.server_port, timeout=60)
                try:
                    c.request(method, path, headers={'X-Mui': '1'})
                    r = c.getresponse()
                    data = r.read()
                    kind = r.getheader('Content-Type') or ''
                    s = norm(data, kind)
                    if s is not None and os.environ.get('AB_BODIES'):
                        d = Path(os.environ['AB_BODIES']); d.mkdir(parents=True, exist_ok=True)
                        (d / (path.strip('/').replace('/', '_') or 'root')).write_text(s, encoding='utf-8')
                    result[path] = dict(status=r.status, kind=kind.split(';')[0],
                                        sha=hashlib.sha256(s.encode() if s is not None else data).hexdigest()[:16],
                                        keys=sorted(json.loads(s)) if s and 'json' in kind and s.lstrip().startswith('{') else None)
                except Exception as exc:
                    result[path] = dict(status='error', note=type(exc).__name__)
                finally:
                    c.close()
        h.shutdown()
        Path(out).write_text(json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True), encoding='utf-8')
        print('주소', len(result), '개 기록')


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve(), sys.argv[2])
