"""업무 목록 읽기 속도. 사용: python bench_overview.py <app 폴더> [건수]. 꾸민 업무만 쓴다."""
import json, os, sys, tempfile, time
from pathlib import Path
app = Path(sys.argv[1]).resolve(); n = int(sys.argv[2]) if len(sys.argv) > 2 else 300
sys.path.insert(0, str(app))
with tempfile.TemporaryDirectory() as tmp:
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, TMP=tmp, TEMP=tmp)
    from lumiteam import engine as e
    assert Path(e.DB).resolve().is_relative_to(Path(tmp).resolve())
    text = ('시험 행 · 납품량 1,234.56 t · 금액 12,345,678 원\n' * 260)[:11800]
    with e.conn() as db:
        for i in range(n):
            j = dict(id='%032x' % i, project='eco', title='시험 업무 %03d' % i, request='시험', source=text, rules='', created=e.stamp(),
                     mode='local', depth='analysis', formal=True, status='review', error='', approved=False, final=text[:6000],
                     steps=[dict(role='local', label='시험', provider='local', model='gemma4:12b', text=text[:6000], at=e.stamp())])
            e.write(db, j)
    size = Path(e.DB).stat().st_size
    e.overview('eco')
    t = time.perf_counter()
    for _ in range(10):
        out = e.overview('eco')
    ms = (time.perf_counter() - t) / 10 * 1000
    assert len(out['items']) == n
    print('업무 %d건 · 기록 파일 %.1f MB · 목록 읽기 평균 %.1f ms' % (n, size / 1e6, ms))
