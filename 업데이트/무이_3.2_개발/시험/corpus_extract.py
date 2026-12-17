# -*- coding: utf-8 -*-
"""역산용 자료 추출 (밍굴컴에서 설치본 파이썬으로 실행, 원본은 읽기만 한다).

  A. 13번·15번 폴더의 엑셀을 열어 시트별 값과 수식을 JSON으로 뽑는다.
  B. 13번 폴더 현장별 공문·기초자료 PDF를 앱과 같은 방식(Windows 글자 읽기)으로 읽어 둔다.
  C. 두 폴더의 전체 파일 목록을 남긴다.

결과는 이 파일 옆 out 폴더에 zip으로 모은다. 원본 폴더와 설치본에는 아무것도 쓰지 않는다.
사용: python corpus_extract.py [--minutes 25] [--skip-pdf] [--only 13|15] [--root13 경로] [--root15 경로] [--app 경로]
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import traceback
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / 'out'
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RNS = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
PNS = '{http://schemas.openxmlformats.org/package/2006/relationships}'
KEEP = re.compile(r'적용수종|전환계수|신청|조사서|집계|수량|위임|야장|재적|소반|경영|데이터|조서|내역|현황|계근|증명|확인|공급|계약|사진|목록|대장|\d-\d')
CAP_MAIN, CAP_REST = 6000, 40


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def shared_strings(z):
    try:
        raw = z.open('xl/sharedStrings.xml')
    except KeyError:
        return []
    out = []
    for _ev, el in ET.iterparse(raw):
        if el.tag == NS + 'si':
            parts = []
            for t in el.iter(NS + 't'):
                parts.append(t.text or '')
            # 윗주(rPh)는 뺀다
            ph = ''.join((t.text or '') for r in el.iter(NS + 'rPh') for t in r.iter(NS + 't'))
            s = ''.join(parts)
            if ph and s.endswith(ph):
                s = s[:len(s) - len(ph)]
            out.append(s)
            el.clear()
    return out


def xlsx_extract(path):
    info = {'sheets': []}
    with zipfile.ZipFile(path) as z:
        wb = ET.parse(z.open('xl/workbook.xml')).getroot()
        rels = ET.parse(z.open('xl/_rels/workbook.xml.rels')).getroot()
        target = {r.get('Id'): r.get('Target') for r in rels.iter(PNS + 'Relationship')}
        strings = None
        for sh in wb.iter(NS + 'sheet'):
            name = sh.get('name')
            state = sh.get('state') or 'visible'
            t = target.get(sh.get(RNS + 'id')) or ''
            member = t.lstrip('/') if t.startswith('/') else 'xl/' + t
            row = {'name': name, 'state': state, 'cells': {}}
            info['sheets'].append(row)
            if '/worksheets/' not in member and 'worksheets/' not in member:
                row['kind'] = 'chart'
                continue
            cap = CAP_MAIN if (state == 'visible' or KEEP.search(name or '')) else CAP_REST
            if strings is None:
                strings = shared_strings(z)
            n = 0
            try:
                with z.open(member) as raw:
                    for _ev, el in ET.iterparse(raw):
                        tag = el.tag
                        if tag == NS + 'c':
                            ref = el.get('r')
                            typ = el.get('t')
                            v = el.find(NS + 'v')
                            f = el.find(NS + 'f')
                            val = None
                            if typ == 's' and v is not None and v.text is not None:
                                i = int(v.text)
                                val = strings[i] if 0 <= i < len(strings) else ''
                            elif typ == 'inlineStr':
                                val = ''.join((t.text or '') for t in el.iter(NS + 't'))
                            elif v is not None and v.text is not None:
                                if typ in ('str', 'e'):
                                    val = v.text
                                elif typ == 'b':
                                    val = v.text == '1'
                                else:
                                    try:
                                        num = float(v.text)
                                        val = int(num) if num.is_integer() and abs(num) < 1e15 else num
                                    except ValueError:
                                        val = v.text
                            formula = None
                            if f is not None:
                                if f.text:
                                    formula = '=' + f.text
                                    if f.get('t') == 'shared':
                                        formula += '  {si%s %s}' % (f.get('si'), f.get('ref') or '')
                                elif f.get('t') == 'shared':
                                    formula = '{si%s}' % f.get('si')
                            if val is not None or formula is not None:
                                row['cells'][ref] = [val, formula] if formula else [val]
                                n += 1
                            el.clear()
                        elif tag == NS + 'dimension':
                            row['dim'] = el.get('ref')
                        elif tag == NS + 'row':
                            el.clear()
                            if n >= cap:
                                row['truncated'] = True
                                break
                        elif tag == NS + 'mergeCell':
                            row.setdefault('merged', []).append(el.get('ref'))
                        elif tag == NS + 'pageSetup':
                            row['pageSetup'] = dict(el.attrib)
            except Exception as exc:  # 한 시트가 깨져도 나머지는 남긴다
                row['error'] = repr(exc)[:200]
    return info


def xls_extract(path):
    import xlrd
    info = {'sheets': []}
    wb = xlrd.open_workbook(str(path), on_demand=True)
    for i, name in enumerate(wb.sheet_names()):
        sh = wb.sheet_by_index(i)
        state = {0: 'visible', 1: 'hidden', 2: 'veryHidden'}.get(sh.visibility, str(sh.visibility))
        cap = CAP_MAIN if (state == 'visible' or KEEP.search(name or '')) else CAP_REST
        row = {'name': name, 'state': state, 'cells': {}, 'dim': '%dx%d' % (sh.nrows, sh.ncols)}
        info['sheets'].append(row)
        n = 0
        for r in range(sh.nrows):
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                if cell.ctype in (0, 6) or cell.value == '':
                    continue
                v = cell.value
                if cell.ctype == 2 and float(v).is_integer() and abs(v) < 1e15:
                    v = int(v)
                elif cell.ctype == 5:
                    v = '#ERR%s' % v
                row['cells'][xlrd.formula.cellname(r, c)] = [v]
                n += 1
            if n >= cap:
                row['truncated'] = True
                break
        wb.unload_sheet(i)
    return info


def walk(root):
    for base, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            yield Path(base) / name


def listing(root, out_name):
    rows = []
    for p in walk(root):
        try:
            st = p.stat()
            rows.append([p.relative_to(root).as_posix(), st.st_size, int(st.st_mtime)])
        except OSError:
            continue
    (OUT / out_name).write_text(json.dumps(rows, ensure_ascii=False), encoding='utf-8')
    return rows


def phase_workbooks(root, tag, log, deadline):
    work = OUT / ('wb_' + tag)
    work.mkdir(parents=True, exist_ok=True)
    done = fail = skipped = 0
    index = []
    files = [p for p in walk(root) if p.suffix.lower() in ('.xlsx', '.xlsm', '.xls') and not p.name.startswith('~$')]
    files.sort(key=lambda p: -p.stat().st_mtime)
    for p in files:
        rel = p.relative_to(root).as_posix()
        key = hashlib.sha1(rel.encode('utf-8')).hexdigest()[:16]
        dst = work / (key + '.json')
        st = p.stat()
        index.append([key, rel, st.st_size, int(st.st_mtime)])
        if dst.exists():
            skipped += 1
            continue
        if time.time() > deadline:
            continue
        try:
            info = xls_extract(p) if p.suffix.lower() == '.xls' else xlsx_extract(p)
            info.update(rel=rel, size=st.st_size, mtime=int(st.st_mtime), sha256=sha256_file(p))
            dst.write_text(json.dumps(info, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
            done += 1
        except Exception as exc:
            fail += 1
            dst.with_suffix('.err').write_text(rel + '\n' + traceback.format_exc(), encoding='utf-8')
            log('  workbook fail %s: %r' % (key, exc))
    (work / '_index.json').write_text(json.dumps(index, ensure_ascii=False), encoding='utf-8')
    left = len(files) - sum(1 for k, *_ in index if (work / (k + '.json')).exists() or (work / (k + '.err')).exists())
    log('workbooks %s: files %d, new %d, already %d, failed %d, left %d' % (tag, len(files), done, skipped, fail, left))
    return left


def phase_pdf(root, app_dir, log, deadline):
    """13번 폴더 현장 폴더의 PDF를 앱과 같은 방법으로 읽는다(시험 사본의 모듈 사용)."""
    sys.path.insert(0, str(app_dir))
    os.environ.setdefault('MUI_NO_BROWSER', '1')
    from mui.evidence import Doc  # noqa
    work = OUT / 'pdf_13'
    work.mkdir(parents=True, exist_ok=True)
    base = next((d for d in root.iterdir() if d.is_dir() and d.name.startswith('수집신청자료')), None)
    if not base:
        log('pdf: 수집신청자료 folder not found')
        return 0
    files = []
    for p in walk(base):
        if p.suffix.lower() != '.pdf':
            continue
        rel = p.relative_to(root).as_posix()
        if '수집신청 소반 2개이상' in rel:
            continue
        files.append(p)
    files.sort(key=lambda p: -p.stat().st_mtime)
    index, done, fail, skipped = [], 0, 0, 0
    for p in files:
        rel = p.relative_to(root).as_posix()
        key = hashlib.sha1(rel.encode('utf-8')).hexdigest()[:16]
        dst = work / (key + '.json')
        index.append([key, rel, p.stat().st_size])
        if dst.exists():
            skipped += 1
            continue
        if time.time() > deadline:
            continue
        try:
            t0 = time.time()
            d = Doc(p, p.name, rel)
            pages = len(d.pages)
            if pages <= 40:
                d.run_ocr()
            rec = {'rel': rel, 'sha256': d.sha256, 'pages': pages, 'group': d.group, 'subtype': d.subtype,
                   'error': d.error, 'seconds': round(time.time() - t0, 1),
                   'layer': [pg.get('text', '') for pg in d.pages],
                   'results': d.ocr_layout}
            dst.write_text(json.dumps(rec, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
            done += 1
        except Exception as exc:
            fail += 1
            dst.with_suffix('.err').write_text(rel + '\n' + traceback.format_exc(), encoding='utf-8')
            log('  pdf fail %s: %r' % (key, exc))
    (work / '_index.json').write_text(json.dumps(index, ensure_ascii=False), encoding='utf-8')
    left = len(files) - sum(1 for k, *_ in index if (work / (k + '.json')).exists() or (work / (k + '.err')).exists())
    log('pdf 13: files %d, new %d, already %d, failed %d, left %d' % (len(files), done, skipped, fail, left))
    return left


def pack(folder, name):
    src = OUT / folder
    if not src.is_dir():
        return 0
    dst = OUT / name
    tmp = dst.with_suffix('.tmp')
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(src.iterdir()):
            if p.is_file():
                z.write(p, p.name)
    os.replace(tmp, dst)
    return dst.stat().st_size


def find_root(prefix):
    for desk in (Path.home() / 'OneDrive' / 'Desktop', Path.home() / 'Desktop'):
        if desk.is_dir():
            hit = sorted(d for d in desk.iterdir() if d.is_dir() and d.name.startswith(prefix))
            if hit:
                return hit[0]
    return None


def find_app():
    docs = [Path.home() / 'OneDrive' / '문서', Path.home() / 'OneDrive' / 'Documents', Path.home() / 'Documents']
    for d in docs:
        for hit in d.glob('ChatGPT/*/LUMI_16/루미무이/app/server.py'):
            return hit.parent
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--minutes', type=float, default=25)
    ap.add_argument('--skip-pdf', action='store_true')
    ap.add_argument('--only', default='')
    ap.add_argument('--root13', default='')
    ap.add_argument('--root15', default='')
    ap.add_argument('--app', default='')
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    lines = []

    def log(text):
        lines.append(text)
        print(text.encode('ascii', 'replace').decode('ascii'), flush=True)
        (OUT / 'log.txt').write_text('\n'.join(lines), encoding='utf-8')

    deadline = time.time() + a.minutes * 60
    r13 = Path(a.root13) if a.root13 else find_root('13.')
    r15 = Path(a.root15) if a.root15 else find_root('15.')
    log('start %s  python %s' % (time.strftime('%Y-%m-%d %H:%M:%S'), sys.version.split()[0]))
    log('root13 found: %s, root15 found: %s' % (bool(r13 and r13.is_dir()), bool(r15 and r15.is_dir())))
    left = {}
    if r13 and a.only in ('', '13'):
        listing(r13, 'list_13.json')
        left['wb13'] = phase_workbooks(r13, '13', log, deadline)
        log('zip workbooks_13 %d bytes' % pack('wb_13', 'workbooks_13.zip'))
    if r15 and a.only in ('', '15'):
        listing(r15, 'list_15.json')
        left['wb15'] = phase_workbooks(r15, '15', log, deadline)
        log('zip workbooks_15 %d bytes' % pack('wb_15', 'workbooks_15.zip'))
    if r13 and not a.skip_pdf and a.only in ('', '13'):
        app = Path(a.app) if a.app else find_app()
        if not app:
            log('pdf: app folder not found, skipped')
        else:
            trial = Path(tempfile.mkdtemp(prefix='mui_corpus_'))
            try:
                # 설치본은 건드리지 않고, 임시 사본의 모듈로 읽는다.
                shutil.copytree(app, trial / 'app', ignore=shutil.ignore_patterns('__pycache__'))
                sys.dont_write_bytecode = True
                left['pdf13'] = phase_pdf(r13, trial / 'app', log, deadline)
            except Exception as exc:
                log('pdf phase error: %r' % (exc,))
                (OUT / 'pdf_error.txt').write_text(traceback.format_exc(), encoding='utf-8')
            finally:
                shutil.rmtree(trial, ignore_errors=True)
            log('zip pdf_13 %d bytes' % pack('pdf_13', 'pdf_13.zip'))
    log('left %s' % json.dumps(left))
    log('RESULT %s' % ('DONE' if not any(left.values()) else 'PARTIAL'))
    log('end %s' % time.strftime('%Y-%m-%d %H:%M:%S'))


if __name__ == '__main__':
    main()
