"""보관함: every generated case kept by vendor / site / 업무 / 차수, reopened and downloaded later."""
import json
import os
import tempfile
import re
import shutil
import threading
import time
from pathlib import Path

LOCK = threading.Lock()
KIND_LABEL = {'collect': '수집허가 신청', 'cert': '증명신청'}


def safe(name):
    return re.sub(r'[\\/:*?"<>|]+', '_', str(name or '')).strip() or '_'


def _public(data):
    """구버전 보관함도 Excel·PDF만 노출한다. 각 건의 내부 근거는 파일 안에서 유지한다."""
    r = {k: v for k, v in data.items() if k not in ('reviewName', 'zipName', '_evidence')}
    r['files'] = {k: v for k, v in data.get('files', {}).items() if k in ('xlsx', 'pdf') and v}
    r['pdfName'] = r['files'].get('pdf')
    r.setdefault('pdfError', '')
    return r


def _stage(folder, data):
    with tempfile.NamedTemporaryFile(dir=folder, prefix='mui-save-', delete=False) as t:
        path = Path(t.name)
    try:
        if isinstance(data, bytes):
            path.write_bytes(data)
        else:
            shutil.copyfile(data, path)
        return path
    except BaseException:
        path.unlink(missing_ok=True)
        raise


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def case_dir(self, vendor, site, kind, batch):
        return self.root / safe(vendor or '업체 미지정') / safe(site or '소재지 미확인') / KIND_LABEL.get(kind, kind) / safe('작성본' if kind == 'collect' else batch or '작성본')

    def save(self, record, files):
        """files: {key: Path}.  Copies them into the case folder and writes case.json."""
        with LOCK:
            d = self.case_dir(record['vendor'], record['site'], record['kind'], record.get('batch'))
            cid = time.strftime('%Y%m%d-%H%M%S')
            n = 1
            while (d / cid).exists():
                n += 1
                cid = time.strftime('%Y%m%d-%H%M%S') + f'-{n}'
            target = d / cid
            target.mkdir(parents=True)
            stored = {}
            for key, src in files.items():
                if src and Path(src).is_file():
                    dst = target / Path(src).name
                    shutil.copy2(src, dst)
                    stored[key] = dst.name
            record = dict(record, id=self._id(target), files=stored, savedAt=time.strftime('%Y-%m-%d %H:%M:%S'))
            if record['kind'] == 'cert' and ((record.get('verify') or {}).get('weighSummary') or {}).get('review'):
                record['stats'] = dict(record.get('stats') or {}, measurementReview=True)
                if record['verify']['weighSummary'].get('priorCount'):
                    record['stats']['priorMeasurementCount'] = record['verify']['weighSummary']['priorCount']
            (target / 'case.json').write_text(json.dumps(record, ensure_ascii=False, indent=1, default=str), 'utf-8')
            return _public(record)

    def _id(self, path):
        return path.relative_to(self.root).as_posix()

    def path_of(self, cid):
        p = (self.root / cid).resolve()
        if self.root.resolve() not in p.parents:
            raise ValueError('보관함 밖의 경로입니다')
        return p

    def get(self, cid):
        p = self.path_of(cid) / 'case.json'
        return _public(json.loads(p.read_text('utf-8-sig')))

    def file(self, cid, key):
        rec = self.get(cid)
        name = rec['files'].get(key)
        if not name:
            raise FileNotFoundError(key)
        folder = self.path_of(cid)
        path = folder / name
        suffixes = {'xlsx': ('.xlsx', '.xlsm', '.xls'), 'pdf': ('.pdf',)}
        if (name != path.name or ':' in name or path.suffix.lower() not in suffixes.get(key, ())
                or path.is_symlink() or path.resolve().parent != folder):
            raise ValueError('보관함의 신청서 파일명을 확인하세요.')
        return path

    def attach_pdf(self, cid, source, metadata):
        """재인쇄 도중 사용자가 수정한 원본이나 다른 PDF를 덮어쓰지 않는다."""
        from .submission_pdf import digest, PrintProblem
        with LOCK:
            folder = self.path_of(cid)
            xlsx = self.file(cid, 'xlsx')
            index = folder / 'case.json'
            original = index.read_bytes()
            data = json.loads(original.decode('utf-8-sig'))
            record = _public(data)
            target = self.file(cid, 'pdf') if 'pdf' in record['files'] else xlsx.with_suffix('.pdf')
            previous = (record.get('verify') or {}).get('pdfSha256')
            record['files']['pdf'] = target.name
            record.update(pdfName=target.name, pdfError='',
                          verify={**(record.get('verify') or {}), **metadata})
            if '_evidence' in data:
                record['_evidence'] = data['_evidence']
            temp = _stage(folder, source)
            draft = backup = None
            try:
                draft = _stage(folder, json.dumps(record, ensure_ascii=False, indent=1).encode('utf-8'))
                if (digest(xlsx) != metadata['pdfSourceSha256'] or index.read_bytes() != original
                        or digest(temp) != metadata['pdfSha256']):
                    raise PrintProblem('인쇄 중에 파일이 변경되었습니다. 다시 시도하세요.')
                if target.is_symlink() or (target.exists() and digest(target) != previous):
                    raise PrintProblem('같은 이름의 PDF가 있습니다. 보관함 폴더에서 확인하세요.')
                if target.exists():
                    backup = _stage(folder, target)
                os.replace(temp, target)
                try:
                    os.replace(draft, index)
                except Exception:
                    if digest(target) == metadata['pdfSha256']:
                        if backup:
                            os.replace(backup, target)
                        else:
                            target.unlink()
                    raise
                return target
            finally:
                for path in (temp, draft, backup):
                    if path:
                        path.unlink(missing_ok=True)

    def list(self, vendor=None, site=None, kind=None):
        out = []
        for p in sorted(self.root.glob('*/*/*/*/*/case.json'), key=lambda x: x.parent.name, reverse=True):
            if p.relative_to(self.root).parts[0].startswith('_'):
                continue
            try:
                r = _public(json.loads(p.read_text('utf-8-sig')))
            except Exception:
                continue
            if vendor and r.get('vendor') != vendor:
                continue
            if site and site not in (r.get('site') or ''):
                continue
            if kind and r.get('kind') != kind:
                continue
            out.append({k: r.get(k) for k in ('id', 'vendor', 'site', 'kind', 'kindLabel', 'batch', 'applicant', 'savedAt', 'pdfName', 'pdfError', 'xlsxName',
                                              'counts', 'files', 'stats', 'vendorId')})
        return out

    def delete(self, ids):
        """선택한 건을 보관함/_휴지통/<시각>/ 아래로 옮긴다(되살릴 수 있게). 빈 상위 폴더는 정리."""
        trash = self.root / '_휴지통' / time.strftime('%Y%m%d-%H%M%S')
        moved = []
        with LOCK:
            for cid in ids:
                try:
                    p = self.path_of(cid)
                except ValueError:
                    continue
                if not (p / 'case.json').is_file():
                    continue
                dst = trash / cid
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(p), str(dst))
                moved.append(cid)
                q = p.parent
                while q != self.root and q.is_dir() and not any(q.iterdir()):
                    q.rmdir()
                    q = q.parent
        return dict(deleted=moved, trash=str(trash) if moved else None)
