"""보관함: every generated case kept by vendor / site / 업무 / 차수, reopened and downloaded later."""
import json
import re
import shutil
import threading
import time
from pathlib import Path

LOCK = threading.Lock()
KIND_LABEL = {'collect': '수집허가 신청', 'cert': '증명신청'}


def safe(name):
    return re.sub(r'[\\/:*?"<>|]+', '_', str(name or '')).strip() or '_'


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def case_dir(self, vendor, site, kind, batch):
        return self.root / safe(vendor or '업체 미지정') / safe(site or '소재지 미확인') / KIND_LABEL.get(kind, kind) / safe(batch or '1차')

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
            (target / 'case.json').write_text(json.dumps(record, ensure_ascii=False, indent=1, default=str), 'utf-8')
            return record

    def _id(self, path):
        return path.relative_to(self.root).as_posix()

    def path_of(self, cid):
        p = (self.root / cid).resolve()
        if self.root.resolve() not in p.parents:
            raise ValueError('보관함 밖의 경로입니다')
        return p

    def get(self, cid):
        p = self.path_of(cid) / 'case.json'
        return json.loads(p.read_text('utf-8'))

    def file(self, cid, key):
        rec = self.get(cid)
        name = rec['files'].get(key)
        if not name:
            raise FileNotFoundError(key)
        return self.path_of(cid) / name

    def list(self, vendor=None, site=None, kind=None):
        out = []
        for p in sorted(self.root.glob('*/*/*/*/*/case.json'), key=lambda x: x.parent.name, reverse=True):
            if p.relative_to(self.root).parts[0].startswith('_'):
                continue
            try:
                r = json.loads(p.read_text('utf-8'))
            except Exception:
                continue
            if vendor and r.get('vendor') != vendor:
                continue
            if site and site not in (r.get('site') or ''):
                continue
            if kind and r.get('kind') != kind:
                continue
            out.append({k: r.get(k) for k in ('id', 'vendor', 'site', 'kind', 'kindLabel', 'batch', 'applicant', 'savedAt', 'zipName', 'xlsxName',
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
