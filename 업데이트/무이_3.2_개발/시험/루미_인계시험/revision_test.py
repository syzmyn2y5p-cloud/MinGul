"""격리 개발본의 개정번호 회귀 시험. 인수는 app 폴더."""
import io, json, os, sys, tempfile, threading
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlencode

def main(app):
    if not (app / "lumiteam/engine.py").is_file():
        raise SystemExit("개발 사본의 app 경로를 지정하세요.")
    sys.path.insert(0, str(app))
    with tempfile.TemporaryDirectory() as tmp:
        box = Path(tmp).resolve()
        os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, MUI_NO_BROWSER="1",
            MUI_STORE=str(box/"store"), MUI_LIBRARY=str(box/"docs"),
            TMP=tmp, TEMP=tmp, MUI_PORT="0")
        import server
        from lumiteam import engine as e
        from pypdf import PdfReader
        from openpyxl import load_workbook

        if (Path(server.__file__).resolve() != app/"server.py" or
            not e.DB.resolve().is_relative_to(box) or
            server.STORE.root.resolve() != box/"store"):
            raise RuntimeError("격리 경로 불일치")
        server.Handler.log_message = lambda *args: None
        h = server.LocalServer(("127.0.0.1", 0), server.Handler)
        thread = threading.Thread(target=h.serve_forever, daemon=True)
        thread.start()
        bad = []

        def check(name, ok):
            print("PASS" if ok else "FAIL", name)
            if not ok:
                bad.append(name)

        def download(ext, rev):
            query = {"project":"eco", "id":key}
            if rev is not None:
                query["rev"] = rev
            c = HTTPConnection("127.0.0.1", h.server_port, timeout=30)
            try:
                c.request("GET", "/api/lumi-team/export."+ext+"?"+urlencode(query),
                    headers={"Origin":f"http://127.0.0.1:{h.server_port}", "X-Mui":"1"})
                r = c.getresponse()
                return r.status, r.getheader("Content-Type",""), r.read()
            finally:
                c.close()

        def body(ext, data):
            if ext == "pdf":
                return "".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages)
            book = load_workbook(io.BytesIO(data), read_only=True)
            try:
                return "\n".join(str(v) for s in book for row in s.values for v in row if v is not None)
            finally:
                book.close()

        try:
            j = e.create(dict(project="eco", mode="handoff", request="시험 문서",
                              source="가상 시료", formal=True))
            key = j["id"]
            def change(action, **kw):
                return e.change(dict(project="eco", id=key, rev=j["rev"], action=action, **kw))
            for stage in range(4):
                j = change("reply", stage=stage, answer="이전 판본")
            old = j["rev"]
            j = change("approve", final="시험 문서\n최종판본문")
            for ext in ("pdf", "xlsx"):
                for label, rev in (("이전", old), ("누락", None), ("현재", j["rev"])):
                    status, mime, data = download(ext, rev)
                    newer = status == 200 and "최종판본문" in "".join(body(ext, data).split())
                    print(ext, label, status, "최신본문 포함", newer)
                    check(ext+" "+label, newer if label=="현재" else
                          status in (400,409,412,428) and "json" in mime)
            event = threading.Event()
            job = e.create(dict(project="eco", mode="handoff", request="중단 시험"))
            task = job["id"]
            with e.conn() as db:
                job.update(status="running", mode="local", manualOnly=False)
                e.write(db, job)
                e.running[task] = event
            try:
                for label, rev in (("이전", job["rev"]-1), ("현재", job["rev"])):
                    event.clear()
                    try:
                        e.change(dict(project="eco", id=task, rev=rev, action="stop"))
                        refused = False
                    except ValueError:
                        refused = True
                    check("중단 "+label, (refused and not event.is_set()) if label=="이전"
                          else (not refused and event.is_set()))
            finally:
                e.running.pop(task, None)
        finally:
            h.shutdown()
            h.server_close()
            thread.join(timeout=3)
        return int(bool(bad))

if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]).resolve()))
