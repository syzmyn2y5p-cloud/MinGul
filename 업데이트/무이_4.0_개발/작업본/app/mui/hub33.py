"""사용자별 최근 작업 및 완료한 날짜 기준 업무일지."""
import datetime as dt
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from . import settings, agenda

def quick(root,obj):
    if not isinstance(obj,dict) or obj.get('action') not in ('get','set'):
        raise ValueError('작업 종류를 확인하세요.')
    who=(settings.load(root).get('profile') or {}).get('name') or ''
    if obj.get('profile')!=who:
        raise PermissionError('사용자가 바뀌었습니다. 화면을 다시 열어 주세요.')
    write=obj['action']=='set'
    if write:
        if not isinstance(obj.get('data'),dict) or type(obj.get('rev'))!=int:
            raise ValueError('저장할 내용을 확인하세요.')
        value=json.dumps(obj['data'],ensure_ascii=False,allow_nan=False,separators=(',',':'))
        if len(value.encode())>524288:
            raise ValueError('작업 보관함이 가득 찼습니다. 이전 기록을 비워주세요.')
    with closing(sqlite3.connect(Path(root)/'작업환경33.sqlite',timeout=5)) as c,c:
        c.execute('CREATE TABLE IF NOT EXISTS recent(who TEXT PRIMARY KEY, rev INTEGER, data TEXT)')
        if write:
            c.execute('BEGIN IMMEDIATE')
        rev,data=c.execute('SELECT rev,data FROM recent WHERE who=?',(who,)).fetchone() or (0,'{}')
        if not write:
            return dict(ok=True,data=json.loads(data),rev=rev),200
        if obj['rev']!=rev:
            return dict(error='다른 창에서 저장했습니다. 다시 불러오세요.',rev=rev),409
        c.execute('INSERT OR REPLACE INTO recent VALUES(?,?,?)',(who,rev+1,value))
        return dict(ok=True,rev=rev+1),200

def journal(root,day):
    date=dt.date.fromisoformat(day).isoformat() if day else dt.date.today().isoformat()
    with closing(agenda._db(root)) as c:
        rows=c.execute("""SELECT a.* FROM actions a WHERE a.updated >= ? AND a.updated < ?
            AND a.status='처리 완료'
            AND NOT EXISTS(SELECT 1 FROM actions b WHERE b.id=a.id AND
                ((b.version=a.version-1 AND b.status='처리 완료') OR
                (b.version>a.version AND b.updated < ? AND b.status!='처리 완료')))
            ORDER BY a.updated,a.id""",(date,date+'Z',date+'Z')).fetchall()
    return dict(day=date,rows=[{k:r[k] for k in ('id','area','title','memo','updated','owner','version')} for r in rows])
