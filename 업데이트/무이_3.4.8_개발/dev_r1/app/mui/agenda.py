"""수기 업무와 원본에 연결한 후속 조치. 모든 편집은 버전별로 남긴다."""
from contextlib import closing
import datetime as dt
import re
import sqlite3
from . import records

AREAS = ('환경 업무', '공장 운영', '사업 경영', '수집·증명', '계약·정산', '입찰', '수금', '계약 만료')
STATES = ('진행 중', '검토 중', '회신 대기', '보류', '처리 완료')


def _db(store):
    c = records._connect(store)
    c.execute("""CREATE TABLE IF NOT EXISTS actions(
        id TEXT NOT NULL, version INTEGER NOT NULL, area TEXT NOT NULL,
        title TEXT NOT NULL, owner TEXT NOT NULL, status TEXT NOT NULL,
        due TEXT NOT NULL, memo TEXT NOT NULL, source TEXT NOT NULL,
        updated TEXT NOT NULL, PRIMARY KEY(id,version))""")
    return c


def entries(store):
    with closing(_db(store)) as c:
        rows = c.execute("""SELECT a.* FROM actions a
              JOIN (SELECT id, MAX(version) version FROM actions GROUP BY id)
              b ON a.id=b.id AND a.version=b.version
              ORDER BY a.due='',a.due,a.updated DESC""")
        return [dict(r) for r in rows]


def timeline(store, key):
    with closing(_db(store)) as c:
        return [dict(r) for r in c.execute(
            'SELECT * FROM actions WHERE id=? ORDER BY version DESC', (key,))]


def save(store, obj):
    key = obj.get('id')
    version = obj.get('version')
    if not isinstance(key, str) or not re.fullmatch(r'[a-f0-9]{32}', key):
        raise ValueError('등록할 업무를 다시 열어 주세요.')
    if type(version) is not int or version < 0:
        raise ValueError('업무 이력을 확인하세요.')
    area = obj.get('area')
    status = obj.get('status')
    if area not in AREAS or status not in STATES:
        raise ValueError('분야와 진행 상태를 선택하세요.')
    due = obj.get('due') or ''
    if due:
        due = dt.date.fromisoformat(due).isoformat()
    title, owner, memo = (str(obj.get(k) or '').strip() for k in ('title','owner','memo'))
    if not title or len(title)>180 or len(owner)>60 or len(memo)>4000:
        raise ValueError('제목은 1~180자, 담당은 60자, 메모는 4,000자까지 입력하세요.')
    source = obj.get('source') or ''
    if version == 0 and source:
        with closing(sqlite3.connect(records._index().as_uri()+'?mode=ro', uri=True)) as catalog:
            if not catalog.execute('SELECT 1 FROM docs WHERE path=?', (source,)).fetchone():
                raise ValueError('연결할 파일을 목록에서 다시 선택해 주세요.')
    fields = (area,title,owner,status,due,memo,source)
    with closing(_db(store)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        prev = c.execute('SELECT * FROM actions WHERE id=? ORDER BY version DESC LIMIT 1',(key,)).fetchone()
        if prev and source != prev['source']:
            raise ValueError('연결한 원본이 다른 업무입니다.')
        if (prev['version'] if prev else 0) != version:
            if prev and prev['version']==version+1 and tuple(prev)[2:-1]==fields:
                return dict(prev)
            raise ValueError('다른 창에서 수정한 내역이 있습니다. 최신 내용을 불러와 주세요.')
        updated = dt.datetime.now().isoformat(timespec='seconds')
        c.execute('INSERT INTO actions VALUES(?,?,?,?,?,?,?,?,?,?)',
                  (key, version+1, *fields, updated))
        return dict(c.execute('SELECT * FROM actions WHERE id=? AND version=?',
                              (key,version+1)).fetchone())


def linked_source(store, key):
    rows = timeline(store, key)
    if rows and rows[0]['source']:
        return records.original(rows[0]['source'])
    raise ValueError('연결된 원본이 없습니다.')
