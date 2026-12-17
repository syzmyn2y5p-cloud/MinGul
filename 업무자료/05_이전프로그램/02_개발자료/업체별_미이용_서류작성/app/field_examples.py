"""Attach a verified set of documents from one designated field case."""
from contextlib import contextmanager
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json

from vendors import desktops

HERE = Path(__file__).resolve().parent
PORTABLE = HERE.parent / '현장예시'
CASES = json.loads((HERE / 'field_examples.json').read_text(encoding='utf-8'))
PUBLIC_FIELDS = ('name', 'category', 'role', 'size')


@lru_cache(maxsize=80)
def _digest_at(path, size, modified):
    # The transfer into the job is independently hashed and checked by Job.add.
    h = sha256()
    with path.open('rb') as src:
        for chunk in iter(lambda: src.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _matches(path, digest, expected_size=None):
    try:
        stat = path.stat()
        return (path.is_file() and (expected_size is None or stat.st_size == expected_size)
                and _digest_at(path, stat.st_size, stat.st_mtime_ns) == digest)
    except OSError:
        return False


def _original_path(site_folder, item):
    parent = site_folder.parent if item.get('sourceLocation') == 'vendor' else site_folder
    return parent / item['source']


def _source(case):
    folder = PORTABLE / case['id']
    if folder.exists():
        if all(_matches(folder / f['name'], f['sha256'], f['size']) for f in case['files']):
            return folder, True
        return None
    for desktop in desktops():
        folder = desktop / case['sourceDir']
        if folder.is_dir() and all(_matches(_original_path(folder, f), f['sourceSha256']) for f in case['files']):
            return folder, False
    return None


def list_examples():
    result = []
    for case in CASES:
        files = [{k: f[k] for k in PUBLIC_FIELDS} for f in case['files']]
        result.append({**{k: case[k] for k in ('id', 'site', 'mode', 'vendorId', 'caseNote')},
                       'available': bool(_source(case)), 'files': files})
    return result


@contextmanager
def _open_input(folder, portable, f):
    path = folder / f['name'] if portable else _original_path(folder, f)
    if portable or 'page' not in f:
        with path.open('rb') as src:
            yield src
        return
    # The portable folder is optional. Reproduce the same whitelisted page from an exact local original.
    from pypdf import PdfReader, PdfWriter
    with path.open('rb') as src, BytesIO() as dest:
        writer = PdfWriter()
        writer.add_page(PdfReader(src).pages[f['page'] - 1])
        writer.write(dest)
        dest.seek(0)
        yield dest


def attach(job, example_id):
    case = next((case for case in CASES if case['id'] == example_id), None)
    if case is None:
        raise ValueError('선택한 현장 예시를 찾을 수 없습니다.')
    with job.lock:
        if job.files:
            raise ValueError('현장 예시는 새 작업에서 선택하세요. 현재 첨부한 파일은 그대로 보관됩니다.')
        source = _source(case)
        if not source:
            raise ValueError('현장 예시 파일이 일부 누락되었거나 원본과 다릅니다. 현장예시 폴더를 확인하세요.')
        folder, portable = source
        # New job directories are dedicated to this job. A read error cannot leave a partially usable case.
        original_paths = set(job.path.iterdir())
        original_state = job.state
        try:
            for f in case['files']:
                rel = '/'.join((case['vendorId'], case['site'], f['name']))
                with _open_input(folder, portable, f) as stream:
                    count = len(job.files)
                    job.add(f['name'], stream, f['size'], relative_path=rel, category=f['category'])
                if len(job.files) != count + 1 or job.files[-1]['hash'] != f['sha256']:
                    raise ValueError('현장 예시 자료를 원본과 대조할 수 없습니다. ' + f['name'])
                record = job.files[-1]
                record['exampleEvidence'] = {
                    'source': f['source'], 'sourceSha256': f['sourceSha256'], 'role': f['role'],
                    **({'page': f['page']} if 'page' in f else {})}
        except Exception:
            job.files.clear()
            job.state = original_state
            for path in set(job.path.iterdir()) - original_paths:
                if path.is_file():
                    path.unlink(missing_ok=True)
            raise
    return {'mode': case['mode'], 'vendor': case['vendorId'],
            'collectTemplate': 'auto', 'certTemplate': 'auto', 'applicantBasis': 'auto'}
