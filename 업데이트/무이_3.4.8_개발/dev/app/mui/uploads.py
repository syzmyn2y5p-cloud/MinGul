"""첨부 자료를 접수 단위의 임시폴더에서만 처리한다."""
import hashlib
import shutil
import tempfile
import zipfile
from pathlib import Path

from .classify import SHEETS, IMAGE

SUPPORTED = SHEETS | IMAGE | {'.pdf', '.hwp', '.hwpx', '.csv', '.txt', '.tsv'}
EXTRAS = {'desktop.ini', 'thumbs.db', '.ds_store'}


def housekeeping(name):
    return name.lower() in EXTRAS or name.startswith(('~$', '._'))


def folder_files(src):
    """폴더 선택과 자동작성은 같은 범위로 순회한다. 연결된 외부 폴더는 열지 않는다."""
    src = Path(src)
    base = src.resolve()
    result = []

    def walk(p):
        if (p.is_symlink() or getattr(p, 'is_junction', lambda: False)()
                or not p.resolve().is_relative_to(base)):
            raise ValueError('폴더 바로가기 대신 실제 현장 폴더를 넣어 주세요.')
        if p.is_dir():
            for child in sorted(p.iterdir()):
                if not housekeeping(child.name) and child.name != '__MACOSX':
                    walk(child)
        elif p.is_file():
            result.append(p)

    walk(src)
    return result


def entries(path, name, relative):
    if path.suffix.lower() != '.zip':
        return [(path, name, relative)]
    items = []
    folder = Path(tempfile.mkdtemp(dir=path.parent, prefix='zip-'))
    # 내부 ZIP까지 같은 용량·개수 한도를 공유한다. 원래 하위 경로는 근거와 차수 구분용이다.
    archives = [(path, relative, 0)]
    total = count = 0
    while archives:
        source, prefix, depth = archives.pop()
        label = Path(prefix).name if depth else name
        try:
            archive = zipfile.ZipFile(source)
        except zipfile.BadZipFile:
            # 손상된 압축 한 건 때문에 같은 폴더의 나머지 자료까지 사라지지 않게 한다.
            items.append((source, label, prefix))
            continue
        with archive as z:
            members = set(z.namelist())
            if 'xl/workbook.xml' in members or 'Contents/section0.xml' in members:
                items.append((source, label, prefix))
                continue
            before = count
            unreadable = False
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
                if '__MACOSX' in parts or housekeeping(leaf):
                    continue
                suffix = Path(leaf).suffix.lower()
                if any(p in ('.', '..', '') or ':' in p or p.endswith(('.', ' ')) for p in parts):
                    raise ValueError('압축 파일 내부 경로를 확인해 주세요.')
                if suffix == '.zip' and depth >= 3:
                    raise ValueError('여러 겹의 ZIP은 압축을 풀어 한 현장씩 추가해 주세요.')
                total += info.file_size
                count += 1
                if total > 1024**3 or count > 500:
                    raise ValueError('한 현장씩 압축을 풀어 추가해 주세요. ZIP 한 개는 1GB, 500개까지 읽습니다.')
                # 미지원 파일도 경로·해시를 남긴다. 압축 내부 이름을 저장 경로로 쓰지 않는다.
                ext = suffix if suffix in SUPPORTED or suffix == '.zip' else '.bin'
                dest = folder / (str(count) + ext)
                try:
                    with z.open(info) as src, dest.open('wb') as dst:
                        shutil.copyfileobj(src, dst)
                except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
                    unreadable = True
                    continue
                rel = prefix + '/' + '/'.join(parts)
                if suffix == '.zip':
                    archives.append((dest, rel, depth+1))
                else:
                    items.append((dest, leaf, rel))
            if unreadable or before == count:
                items.append((source, label, prefix))
    if not items:
        raise ValueError('ZIP 안에 읽을 수 있는 공문·기초자료·현장 첨부가 없습니다.')
    return items


def register(session, files):
    fingerprints = session.setdefault('fingerprints', set())
    added = []
    for path, name, relative in files:
        with path.open('rb') as f:
            digest = hashlib.file_digest(f, 'sha256').hexdigest()
        # 경로별 원본 목록을 보존하고, 완전히 같은 업로드 재시도만 여기서 합친다.
        # 다른 경로 사본의 수량 중복은 분석 단계에서 내용 해시로 방지한다.
        key = digest, str(relative).replace('\\', '/')
        if key in fingerprints:
            continue
        fingerprints.add(key)
        session['files'].append((path, name, relative))
        added.append(dict(name=name, rel=relative, size=path.stat().st_size, sha256=digest))
    if added:
        session.pop('analysis', None)
    return added
