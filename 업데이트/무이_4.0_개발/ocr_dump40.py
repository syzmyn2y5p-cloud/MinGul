"""스캔 PDF를 설치본의 판독기로 읽어 쪽별 판독 결과를 json으로 남긴다. 설치본·원본은 읽기만 한다.
사용: python.exe -B -X utf8 ocr_dump40.py <설치본 루미무이 폴더> <PDF> <결과 json>"""
import sys, json, hashlib
from pathlib import Path
sys.dont_write_bytecode = True
root, pdf, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
sys.path.insert(0, str(root / 'app'))
from mui import readers
pages = readers.pdf_pages(str(pdf))
res = dict(sha256=hashlib.sha256(pdf.read_bytes()).hexdigest(), pages=len(pages), dpi={})
for dpi in (220, 300):
    rows = []
    for i in range(len(pages)):
        img = readers.render_page(str(pdf), i, dpi)
        try:
            got = readers.read_layout([img])
            rows.append(got[0] if got else None)
        except Exception as exc:
            rows.append(dict(error=type(exc).__name__ + ': ' + str(exc)[:200]))
        finally:
            img.close()
        print('dpi', dpi, 'page', i + 1, 'ok' if rows[-1] and not rows[-1].get('error') else 'fail', flush=True)
    res['dpi'][str(dpi)] = rows
out.write_text(json.dumps(res, ensure_ascii=False), 'utf8')
print('DUMP-END', out, out.stat().st_size)
