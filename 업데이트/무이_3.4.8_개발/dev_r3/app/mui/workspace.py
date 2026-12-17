"""이전 창이 열려 있을 때도 같은 원장 하나를 사용한다."""
from pathlib import Path
import os


def resolve_store(root, *, migrate=True):
    custom = os.environ.get('MUI_STORE')
    if custom:
        return Path(custom)
    current = root / '보관함'
    marker = root / '보관함이전대기'
    if not marker.is_file():
        return current

    old = root.parent / '무이_루미_1.6.2'
    previous = old / '보관함'
    if current.is_dir():
        if previous.exists():
            raise RuntimeError('이전 원장과 현재 원장이 모두 있습니다. 최근 작업분을 확인하세요.')
        marker.unlink(missing_ok=True)
        return current
    if not previous.is_dir() or previous.is_symlink() or previous.resolve() != previous.absolute():
        raise RuntimeError('기존 보관함 위치를 확인하세요.')
    if not migrate:
        return previous
    servers = (old, root.parent / '무이_루미_1.6.4', root)
    if any((folder / '작업임시' / 'server.json').is_file() for folder in servers):
        return previous
    # 창이 모두 닫힌 뒤 첫 시작에서 같은 디스크 안의 폴더 이름만 변경한다.
    try:
        previous.rename(current)
    except OSError:
        if previous.is_dir() and not current.exists():
            return previous
        if not current.is_dir() or previous.exists():
            raise
    marker.unlink(missing_ok=True)
    return current
