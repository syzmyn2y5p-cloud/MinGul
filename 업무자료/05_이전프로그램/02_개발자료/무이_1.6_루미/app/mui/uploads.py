"""첨부 자료를 접수 단위의 임시폴더에서만 처리한다."""
import hashlib
import shutil
import tempfile
import zipfile
from pathlib import Path

from .classify import SHEETS, IMAGE

SUPPORTED = SHEETS | IMAGE | {'.pdf', '.hwp', '.hwpx', '.csv', '.txt', '.tsv'}


def entries(path, name, relative):
    if path.suffix.lower() != '.zip':
        return [(path, name, relative)]
    items = []
    folder = Path(tempfile.mkdtemp(dir=path.parent, prefix='zip-'))
    with zipfile.ZipFile(path) as z:
        total = 0
        for info in z.infolist():
            if info.is_dir():
                continue
            item = info.filename
            if not info.flag_bits & 0x800:
                try:
                    item = item.encode('cp437').decode('cp949')
                except UnicodeError:
                    pass
            parts = item.replace('\\','/').split('/')
            leaf = parts[-1]
            if '__MACOSX' in parts or leaf.startswith(('~$', '._')):
                continue
            if Path(leaf).suffix.lower() not in SUPPORTED:
                continue
            if any(p in ('.', '..', '') or ':' in p for p in parts):
                raise ValueError('압축 파일 내부 경로를 확인해 주세요.')
            total += info.file_size
            if total > 1024**3 or len(items) >= 500:
                raise ValueError('한 현장씩 압축을 풀어 추가해 주세요. ZIP 한 개는 1GB, 500개까지 읽습니다.')
            dest = folder / (str(len(items)) + Path(leaf).suffix.lower())
            with z.open(info) as src, dest.open('wb') as dst:
                shutil.copyfileobj(src, dst)
            items.append((dest, leaf, relative + '/' + '/'.join(parts)))
    if not items:
        raise ValueError('ZIP 안에 읽을 수 있는 공문·기초자료·현장 첨부가 없습니다.')
    return items


def register(session, files):
    fingerprints = session.setdefault('fingerprints', set())
    added = []
    for path, name, relative in files:
        with path.open('rb') as f:
            digest = hashlib.file_digest(f, 'sha256').hexdigest()
        if digest in fingerprints:
            continue
        fingerprints.add(digest)
        session['files'].append((path, name, relative))
        added.append(dict(name=name, rel=relative, size=path.stat().st_size))
    if added:
        session.pop('analysis', None)
    return added
