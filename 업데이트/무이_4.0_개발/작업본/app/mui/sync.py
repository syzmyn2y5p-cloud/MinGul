"""지정 폴더에서 바뀐 파일만 색인하고 반영 대기 목록을 보존한다."""
import datetime as dt
import json
import os
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

from . import filecatalog as fc


def _entries(folder):
    stack = [folder]
    while stack:
        with os.scandir(stack.pop()) as entries:
            for entry in entries:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if not getattr(entry, 'is_junction', lambda: False)():
                        stack.append(entry.path)
                elif entry.is_file(follow_symlinks=False):
                    yield Path(entry.path), entry.stat(follow_symlinks=False)


def _folder_delta(conn, code, dirname):
    desktop = fc.physical(fc.DESKTOP)
    folder = desktop / dirname
    if folder.is_symlink() or os.path.isjunction(folder):
        raise OSError('폴더 연결은 자료 경로로 사용할 수 없습니다.')
    sql = 'SELECT id,folder,path,name,extension,mtime,size,level FROM docs WHERE folder=?'
    old = {row['id']: row for row in conn.execute(sql, (code,))}
    rows, events = [], []
    from .numeric_history import numbered
    budget = 24
    total = kept = volume = 0
    for path, stat in _entries(folder):
        total += 1
        volume += stat.st_size
        if not fc.allowed(path):
            continue
        kept += 1
        rel = path.relative_to(desktop).as_posix()
        key = fc.filekey(rel)
        previous = old.pop(key, None)
        if (previous and previous['mtime'] == stat.st_mtime_ns and
                previous['size'] == stat.st_size and previous['path'] == rel):
            # First update: inspect numbered evidence immediately, other old books in bounded batches.
            if previous['level'] != '경로' or not fc.history_candidate(code, path, stat):
                continue
            if not numbered(path):
                if budget <= 0:
                    continue
                budget -= 1
            row = fc.catalog_row(key, code, rel, path, stat, rich=False)
            rows.append(row)
            # 검색 분류만 바뀐 파일을 실적 원장 갱신 및 새 파일 목록에 올리지 않는다.
            tags = set(row[9].split())
            if row[-1]!='서식 본문' and not numbered(path):
                continue
            if not ((code == 13 and '허가신청서' in tags) or (code == 15 and '발급신청서' in tags)):
                continue
        else:
            rows.append(fc.catalog_row(key, code, rel, path, stat, rich=False))
        events.append(dict(id=key, folder=code, path=rel, name=path.name,
                           extension=path.suffix[1:].upper(), mtime=stat.st_mtime_ns,
                           size=stat.st_size, action='updated' if previous else 'added'))
    events.extend(dict(row, action='removed') for row in old.values())
    return rows, events, (code, total, kept, volume, 0)


def _prepare(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS source_updates (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS last_scan (id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS work_changes (
            id TEXT PRIMARY KEY, action TEXT NOT NULL, detected TEXT NOT NULL);
    """)
    latest = conn.execute('SELECT payload FROM last_scan WHERE id=1').fetchone()
    return json.loads(latest[0]) if latest else {}


def _apply(conn, previous, stamp):
    rows, events, sizes, unavailable = [], [], [], []
    known = {row[0]: tuple(row) for row in conn.execute('SELECT * FROM sizes')}
    for code, dirname in fc.FOLDERS.items():
        try:
            changed, updates, size = _folder_delta(conn, code, dirname)
        except OSError:
            # 동기화 중 일부 디렉터리 접근에 실패한 경우 기존 목록을 삭제하지 않는다.
            unavailable.append(code)
            continue
        rows.extend(changed)
        events.extend(updates)
        if known.get(code) != size:
            sizes.append(size)
    with conn:
        conn.executemany('DELETE FROM docs WHERE id=?',
                         [(e['id'],) for e in events if e['action']=='removed'])
        conn.executemany('INSERT OR REPLACE INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?)', rows)
        conn.executemany('INSERT OR REPLACE INTO sizes VALUES(?,?,?,?,?)', sizes)
        if events:
            # 매번 바뀐 경로만 저장한다. 원본을 옮기면 예전 경로는 자동으로 제외한다.
            conn.executemany('DELETE FROM work_changes WHERE id=?',
                [(e['id'],) for e in events if e['action']=='removed'])
            conn.executemany('INSERT OR REPLACE INTO work_changes VALUES(?,?,?)',
                [(e['id'],e['action'],stamp) for e in events
                 if e['action']!='removed' and e['folder'] in (*fc.SOURCE_FOLDERS, 5, 6, 8, 9, 10, 11)])
            conn.executemany('INSERT OR REPLACE INTO source_updates VALUES(?,?)',
                             [(e['id'], json.dumps(e, ensure_ascii=False)) for e in events])
            counts = Counter(e['action'] for e in events)
            latest = sorted(events, key=lambda e: e['mtime'], reverse=True)[:20]
            previous = dict(changed=stamp, added=counts['added'], updated=counts['updated'],
                            removed=counts['removed'], recent=latest)
            conn.execute('INSERT OR REPLACE INTO last_scan VALUES(1,?)',
                         (json.dumps(previous, ensure_ascii=False),))
    return previous, unavailable, bool(events)


def scan(dest, on_change):
    """폴더별 변경과 처리 대기를 함께 기록하고, 반영 실패는 다음 확인 때 재시도한다."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(dest, timeout=10)) as conn:
        conn.row_factory = sqlite3.Row
        fc.prepare_catalog(conn)
        previous = _prepare(conn)
        stamp = dt.datetime.now().isoformat(timespec='seconds')
        report, unavailable, changed_now = _apply(conn, previous, stamp)
        fc.fingerprint_sources(conn, limit=120)
        queued = conn.execute('SELECT id, payload FROM source_updates').fetchall()
        pending = [json.loads(row['payload']) for row in queued]
        messages = []
        if pending and on_change:
            try:
                retry = set(on_change(pending) or [])
            except Exception as exc:
                messages.append('업무자료 반영 재시도 예정 · ' + str(exc)[:160])
            else:
                completed = [item for item in queued if item['id'] not in retry]
                with conn:
                    conn.executemany('DELETE FROM source_updates WHERE id=? AND payload=?', completed)
                pending = [item for item in pending if item['id'] in retry]
                if completed:
                    messages.append(f'변경 파일 {len(completed):,}개 반영')
                if pending:
                    messages.append(f'파일 {len(pending):,}개 판독 대기 · 자동 재시도')
        if unavailable:
            messages.append('폴더 확인 필요 · ' + ', '.join(str(x) + '번' for x in unavailable))
        if not messages:
            messages.append('파일 목록 확인 ' + stamp[11:16])
        return dict(report, checked=stamp, changedNow=changed_now, info=' / '.join(messages),
                    unavailable=unavailable, pendingCount=len(pending))
