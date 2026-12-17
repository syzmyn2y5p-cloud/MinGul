"""발전사별 근거가 있는 입찰·낙찰 기록과 사용자 보완 기록을 분리한다."""
import datetime as dt
import io, json, hashlib, sqlite3, uuid, re
from pathlib import Path
from contextlib import closing
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import lru_cache
from urllib.parse import urlparse

BUYERS=('한국남동발전','한국남부발전')
BID_STATES=('공고','공고안','취소')
RESULT_STATES=('낙찰','결과 미확인','개찰 참고','계약 확인','미낙찰','유찰')
STATES=BID_STATES+RESULT_STATES
UNITS=('t','kg','m³')
CHECKS=('미조회','확인','검색 결과 없음','로그인 필요','조회 불가','미공개')
VIEWS={'bid':'입찰','award':'낙찰','pending':'결과확인'}

VATS=('포함','별도','미확인')
LOCAL='직접 입력'
FILE=Path(__file__).with_name('bid_sources332.json')
DATES=('bidDeadline','bidDate','awardDate','sourceDate')
NUMS=('noticeQty','qty','price','amount')
TEXT=dict(buyer=20,round=90,notice=100,item=90,origin=80,status=20,winner=150,
          vat=16,bidDeadline=10,bidDate=10,awardDate=10,sourceDate=10,source=240,ref=280,note=950,qtyUnit=4,bidId=100,kepco=20,igunsul=20)
def year_of(q):
    y=str(q.get('year') or '2026')
    if not re.fullmatch('20[0-9]{2}',y): raise ValueError('연도를 확인하세요.')
    return int(y)

def _root(store):
    root=Path(store).resolve()
    p=root/'_업무관리'/'발전사입찰.sqlite'
    if p.resolve()!=p.absolute():raise ValueError('입찰 자료 보관 경로를 확인하세요.')
    return p

def connect(store):
    path=_root(store)
    path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(str(path),timeout=8)
    db.executescript('''
       CREATE TABLE IF NOT EXISTS bids(id TEXT PRIMARY KEY, rev INTEGER, deleted INTEGER, data TEXT);
       CREATE TABLE IF NOT EXISTS edits(id TEXT, rev INTEGER, at TEXT, event TEXT, before TEXT, after TEXT, PRIMARY KEY(id,rev));
    ''')
    return db

@lru_cache(maxsize=1)
def verified_rows():
    data=json.loads(FILE.read_text('utf-8-sig'))
    out={}
    for row in data:
        key=row['id']
        if key in out:raise ValueError('원본 식별자가 중복됐습니다.')
        out[key]=row
    from . import bids_kospo410            # 4.0.10: 남부발전 하동 개찰결과 6건(json은 설치 묶음에 못 넣어 모듈로 더함)
    return bids_kospo410.extend(out)

def _source_path(r):
    rel=Path(r.get('path') or '')
    if not rel.parts or rel.drive or rel.root or '..' in rel.parts or ':' in str(rel):return None
    if rel.suffix.lower() not in ('.pdf','.xls','.xlsx','.png','.jpg','.jpeg','.hwp','.hwpx','.docx','.pptx'):return None
    folder=(Path.home()/'OneDrive'/'Desktop').resolve()
    p=folder/rel
    if p.resolve()!=p.absolute() or not p.is_file():return None
    return p

@lru_cache(maxsize=256)
def _digest(path,mtime,size):
    with open(path,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def _actual(r):
    try:
        p=_source_path(r)
        if not p:return None
        s=p.stat()
        if not r.get('sha256') or _digest(p,s.st_mtime_ns,s.st_size)!=r['sha256'].lower():return None
        return p
    except (OSError,ValueError):return None

def source_file(key):
    parts=key.rsplit('~',1)
    r=verified_rows().get(parts[0])
    if r and len(parts)>1:
        index=int(parts[1]) if re.fullmatch('[0-9]{1,3}',parts[1]) else -1
        other=r.get('evidence',[])
        r=other[index] if 0<=index<len(other) else None
    p=_actual(r) if r else None
    if not p:raise ValueError('원본이 이동했거나 변경됐습니다. 파일 찾기에서 확인하세요.')
    return p

def _public(row):
    obj={k:row.get(k) for k in (*TEXT,*NUMS,'id','year')}
    for k in ('contractPrice','contractNo','contractDate','contractAmount','priceFormula','conflict','bidQty','bidId','priceUndisclosed'):
        if k in row:obj[k]=row[k]
    obj['evidence']=[dict(source=e.get('source'),ref=e.get('ref'),download=bool(_actual(e))) for e in row.get('evidence',[])]
    link=row.get('url','')
    if link and urlparse(link).scheme=='https' and urlparse(link).hostname:obj['url']=link
    obj['qtyUnit']=row.get('qtyUnit') or 't'
    obj['rank']=row.get('rank')
    obj.update(rev=0,manual=False,download=False,stale=False)
    if row.get('path'):
        obj['download']=bool(_actual(row))
        obj['stale']=not obj['download']
    return obj

def _read(db):
    records={key:_public(r) for key,r in verified_rows().items()}
    for key,rev,dropped,data in db.execute('SELECT id,rev,deleted,data FROM bids'):
        if dropped:
            records.pop(key,None)
            continue
        r=json.loads(data)
        r.update(rev=rev,id=key,manual=True,download=False,stale=False)
        if key in records:
            r['original']=records[key]
            r['download']=records[key]['download']
            r['stale']=records[key]['stale'] and (not r.get('source') or r['source']==records[key]['source'])
            for name in ('contractPrice','contractNo','contractDate','contractAmount','priceFormula','conflict','bidQty','evidence','url','priceUndisclosed'):
                if name in r['original']:r[name]=r['original'][name]
        records[key]=r
    for key,rev in db.execute("SELECT id,MAX(rev) FROM edits GROUP BY id"):
        if key in records:records[key]['rev']=rev
    for r in records.values():
        r['qtyUnit']=r.get('qtyUnit') or 't'
        r['rank']=r.get('rank')
        for source in ('kepco','igunsul'):r[source]=r.get(source) or '미조회'
    return records

def _num(value,field):
    if value in (None,''):return None
    raw=str(value).strip()
    if not re.fullmatch(r'(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,6})?',raw):raise ValueError('수량과 단가는 0보다 큰 숫자로 입력하세요.')
    d=Decimal(raw.replace(',',''))
    if d<=0 or d>=Decimal(10)**(15 if field=='amount' else 11):raise ValueError('수량·단가·금액의 범위를 확인하세요.')
    if field=='amount' and d!=int(d):raise ValueError('금액은 원 단위로 입력하세요.')
    if len(d.normalize().as_tuple().digits)>15:
        raise ValueError('엑셀에 정확하게 담을 수 있도록 유효 숫자 15자리 이내로 입력하세요.')
    return int(d) if d==int(d) else float(d)

def normalize(raw):
    if not isinstance(raw,dict):raise ValueError('저장 항목을 확인하세요.')
    r={'year':year_of(raw)}
    for k,n in TEXT.items():
        v=str(raw.get(k) or '').strip()
        if len(v)>n or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f]',v):raise ValueError('입력 길이 또는 문자를 확인하세요.')
        r[k]=v
    for k in NUMS:r[k]=_num(raw.get(k),k)
    if r['buyer'] not in BUYERS or r['status'] not in STATES or r['vat'] not in VATS:raise ValueError('발전사·상태·부가세 기준을 선택하세요.')
    if not (r['round'] or r['notice']) or not r['item']:raise ValueError('공고번호 또는 차수와 품목을 입력하세요.')
    r['qtyUnit']=r['qtyUnit'] or 't'
    if r['qtyUnit'] not in UNITS:raise ValueError('수량 단위를 확인하세요.')
    rank=raw.get('rank')
    if rank in (None,''):r['rank']=None
    elif str(rank) in ('1','2','3'):r['rank']=int(rank)
    else:raise ValueError('낙찰 순위는 1~3순위 또는 미확인으로 입력하세요.')
    if r['status'] in BID_STATES:
        if r['bidId'] or r['rank']:raise ValueError('입찰 공고에는 낙찰 순위를 넣을 수 없습니다.')
    if r['status']=='유찰' and r['rank']:raise ValueError('유찰된 공고에는 업체 순위가 없습니다.')
    for site in ('kepco','igunsul'):
        r[site]=r[site] or '미조회'
        if r[site] not in CHECKS:raise ValueError('조회 결과를 선택하세요.')
    if '확인' in (r['kepco'],r['igunsul']) and not r['source']:
        raise ValueError('확인한 근거 자료명을 입력하세요.')
    for k in DATES:
        if r[k]:
            try:r[k]=dt.date.fromisoformat(r[k]).isoformat()
            except ValueError:raise ValueError('날짜를 확인하세요.')
    if r['awardDate'] and r['bidDate'] and r['awardDate']<r['bidDate']:raise ValueError('낙찰일이 입찰일보다 빠릅니다.')
    if r['status']=='결과 미확인' and (r['qty'] or r['price'] or r['amount'] or r['awardDate']):
        raise ValueError('순위별 개찰 정보가 있으면 개찰 참고로 등록하세요.')
    if r['status']=='결과 미확인' and '확인' in (r['kepco'],r['igunsul']):
        raise ValueError('결과를 확인했다면 낙찰·개찰 참고 등 해당 구분을 선택하세요.')
    if r['status']=='낙찰':
        if not r['source'] or not r['winner'] or not r['qty'] or not r['price']:
            raise ValueError('낙찰은 낙찰자·수량·단가·근거를 함께 입력하세요.')
        calc=(Decimal(str(r['qty']))*Decimal(str(r['price']))).quantize(Decimal('1'),rounding=ROUND_HALF_UP)
        if calc>=10**15:raise ValueError('낙찰금액 범위를 확인하세요.')
        if r['amount'] and int(calc)!=r['amount']:raise ValueError('수량 × 단가와 금액이 다릅니다. 단가와 금액의 부가세 기준을 맞춰 주세요.')
        r['amount']=int(calc)
    if r['status'] in ('공고','공고안','유찰','취소') and (r['winner'] or r['qty'] or r['price'] or r['amount'] or r['awardDate']):
        raise ValueError('공고·유찰·취소 건에서는 계약 및 낙찰 정보를 비워 주세요.')
    return r


def _clean(v):
    return re.sub(r'\s+','',str(v or '')).casefold()

def _key(r):
    return (r['year'],r['buyer'],_clean(r.get('notice')) or _clean(r.get('round')),_clean(r.get('item')))

def _notice(r):
    return r.get('status') in BID_STATES

def _related(a,b):
    if a.get('bidId') and b.get('bidId'):return a['bidId']==b['bidId']
    return _key(a)==_key(b)

def _validate_link(row,records,prev):
    if not row.get('bidId'):return
    parent=records.get(row['bidId'])
    if not parent or parent['status']!='공고':
        raise ValueError('연결할 입찰 공고가 없거나 취소된 공고입니다.')
    if row['buyer']!=parent['buyer'] or row['year']!=parent['year']:
        raise ValueError('입찰 공고의 발전사와 기준 연도를 확인하세요.')
    # 기존 계약과 새로 연결할 때에는 계약서와 공고의 식별자가 서로 다를 수 있다.
    if not prev and _key(row)!=_key(parent):raise ValueError('공고번호 또는 품목이 변경됐습니다. 공고를 다시 선택하세요.')

def _validate_changes(r,key,records,prev):
    if prev and _notice(r)!=_notice(prev):raise ValueError('입찰은 유지하고 낙찰 결과를 따로 등록하세요.')
    _validate_link(r,records,prev)
    for k,other in records.items():
        if k==key:continue
        if key and other.get('bidId')==key and (_key(r)!=_key(prev) or r['status']!='공고'):
            raise ValueError('연결된 낙찰 결과가 있습니다. 연결을 먼저 해제하세요.')
        if not _related(other,r) or _notice(other)!=_notice(r):continue
        if _notice(r):raise ValueError('같은 입찰 공고가 있습니다. 기존 공고를 수정하세요.')
        if '유찰' in (other['status'],r['status']):raise ValueError('유찰과 다른 결과를 함께 저장할 수 없습니다.')
        if any(v['status']=='결과 미확인' and not v.get('rank') and not v.get('winner') for v in (r,other)):
            raise ValueError('이 공고의 기존 결과를 수정하세요. 업체별로 구분하려면 순위나 업체명을 입력하세요.')
        if r.get('rank') and other.get('rank')==r['rank']:
            raise ValueError(str(r['rank'])+'순위가 이미 등록됐습니다. 해당 행을 수정하세요.')
        if _clean(r.get('winner'))==_clean(other.get('winner')) and (r.get('winner') or r.get('rank')==other.get('rank')):
            raise ValueError('같은 공고에 동일 업체 또는 미확인 결과가 있습니다. 기존 행을 수정하세요.')

def action(store,payload):
    if not isinstance(payload,dict) or payload.get('action') not in ('save','delete','restore'):raise ValueError('작업을 확인하세요.')
    job=payload['action']
    key=payload.get('id') or ''
    if not isinstance(key,str) or len(key)>100:raise ValueError('식별자를 확인하세요.')
    with closing(connect(store)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        records=_read(db)
        prev=records.get(key)
        if key and (not prev or payload.get('rev')!=prev['rev']):raise ValueError('변경된 행입니다. 새로고침 후 다시 시도하세요.')
        if not key and job!='save':raise ValueError('선택한 행이 없습니다.')
        archive=key in verified_rows()
        if job=='delete' and archive:raise ValueError('원본 기록은 삭제할 수 없습니다.')
        if job=='restore' and (not archive or not prev['manual']):raise ValueError('복구할 원본이 없습니다.')
        if job=='save':
            r=normalize(payload.get('row'))
            _validate_changes(r,key,records,prev)
        elif job=='delete' and any(item.get('bidId')==key for item in records.values()):
            raise ValueError('연결된 결과가 있어 공고를 삭제할 수 없습니다. 결과의 연결을 먼저 해제하세요.')
        elif job=='restore':
            _validate_changes(_public(verified_rows()[key]),key,records,prev)
            r={}
        else:r={}
        ident=key or 'user_'+uuid.uuid4().hex
        rev=db.execute('SELECT COALESCE(MAX(rev),0)+1 FROM edits WHERE id=?',(ident,)).fetchone()[0]
        before=json.dumps(prev,ensure_ascii=False)
        after=json.dumps(r,ensure_ascii=False)
        at=dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec='seconds')
        db.execute('INSERT INTO edits VALUES(?,?,?,?,?,?)',(ident,rev,at,job,before,after))
        if job=='restore':
            db.execute('DELETE FROM bids WHERE id=?',(ident,))
        else:db.execute('INSERT OR REPLACE INTO bids VALUES(?,?,?,?)',(ident,rev,int(job=='delete'),after))
        return dict(ok=True,id=ident,rev=rev)

def _view(q):
    view=q.get('view') or 'bid'
    if view not in VIEWS:raise ValueError('입찰 또는 낙찰 분류를 확인하세요.')
    return view

def export_name(q):
    return '발전사_'+VIEWS[_view(q)]+'_'+str(year_of(q))+'.xlsx'

def _verified(r):
    return bool(r['status']=='낙찰' and r.get('winner') and r.get('qty') and (r.get('price') or r.get('priceUndisclosed'))
                and r.get('source') and not r.get('stale'))

def _reason(r):
    if r.get('stale'):return '원본 변경 또는 이동'
    if r.get('included'):
        if '확인' in (r['kepco'],r['igunsul']):return '사이트 결과 직접 입력'
        return '직접 입력' if r.get('manual') else '사내 원본'
    if r['status']=='낙찰':return '낙찰 근거 보완 필요'
    if r['status']=='결과 미확인' and r.get('virtual'):return '공고와 연결된 결과 없음'
    return r['status']

def _sort(r):
    return (r['buyer'],re.sub(r'\d+',lambda m:m[0].zfill(6),r.get('round') or ''),
            r.get('notice') or '',r.get('rank') or 9,r['id'])

def snapshot(store,q):
    y=year_of(q)
    view=_view(q)
    with closing(connect(store)) as db:records=list(_read(db).values())
    choices=sorted([r for r in records if r['year']==y and r['status']=='공고'],key=_sort)
    by_id={r['id']:r for r in choices}
    by_key={_key(r):r for r in choices}
    k=_clean(q.get('q'))[:100]
    rank=str(q.get('rank') or '')
    rows={v:[] for v in VIEWS}
    for r in records:
        if r['year']!=y:continue
        r['included']=_verified(r)
        r['reason']=_reason(r)
        if _notice(r):
            r['results']=[]
            rows['bid'].append(r)
        else:
            rows['award' if r['included'] else 'pending'].append(r)
    for r in rows['award']+rows['pending']:
        parent=by_id.get(r['bidId']) if r.get('bidId') else by_key.get(_key(r))
        if parent:
            parent['results'].append({k:r.get(k) for k in ('id','rank','winner','status','included')})
            r['linkedNotice']=parent.get('notice') or parent.get('round')
    for parent in choices:
        if not parent['results']:
            # 가상 행은 공고를 복사해 저장하지 않는다. 원공고 입찰일이나 수량을 낙찰 근거로 쓰지 않는다.
            r={k:parent.get(k) for k in ('buyer','round','notice','item','origin','year','qtyUnit','bidDate','bidDeadline')}
            r.update(id='waiting:'+parent['id'],bidId=parent['id'],included=False,virtual=True,
                     status='결과 미확인',rank=None,kepco='미조회',igunsul='미조회',vat='미확인')
            r['reason']=_reason(r)
            rows['pending'].append(r)
    def matches(r):
        return ((not q.get('buyer') or r['buyer']==q['buyer']) and
            (not k or k in _clean(' '.join(str(r.get(f) or '') for f in
               ('winner','notice','linkedNotice','round','buyer','item','origin','source','note','kepco','igunsul','reason')))))
    rows={v:[r for r in data if matches(r)] for v,data in rows.items()}
    result=sorted([r for r in rows[view] if (not q.get('status') or r['status']==q['status'])
                   and (not rank or str(r.get('rank') or 'unknown')==rank)
                   and (not q.get('site') or q['site'] in (r['kepco'],r['igunsul']))],key=_sort)
    groups=[]
    for name in BUYERS:
        awarded=[r for r in result if r['included'] and r['buyer']==name]
        totals={u:float(sum(Decimal(str(r['qty'])) for r in awarded if r['qtyUnit']==u))
                for u in UNITS if any(r['qtyUnit']==u for r in awarded)}
        groups.append(dict(name=name,count=len(awarded),qty=totals.get('t'),totals=totals))
    short=[{k:r.get(k) for k in ('id','year','buyer','notice','round','item','origin','qtyUnit','bidDate','bidDeadline','results')}
           for r in choices]
    status=BID_STATES if view=='bid' else ('낙찰',) if view=='award' else RESULT_STATES
    return dict(year=y,years=sorted({dt.date.today().year,y,*(r['year'] for r in records)},reverse=True),
                rows=result,groups=groups,view=view,counts={v:len(rows[v]) for v in VIEWS},notices=short,
                count=sum(g['count'] for g in groups),status=status,checks=CHECKS,units=UNITS,
                resultStates=RESULT_STATES,buyers=BUYERS)

def workbook(store,q):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment,Font,PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.page import PageMargins
    import math
    from .cash332 import _cached_xlsx
    d=snapshot(store,q)
    wb=Workbook()
    cache={}
    view=d['view']
    rows=d['rows']
    def sheet(sh,title,cols,widths,lines,num=(),subtotal=None):
        sh.title=title
        sh.sheet_view.showGridLines=False
        sh.append([str(d['year'])+'년 발전사 '+VIEWS[view]+'    ·    '+title])
        sh.merge_cells(start_row=1,start_column=1,end_row=1,end_column=len(cols))
        sh.append(cols)
        for line in lines:sh.append(list(line))
        end=sh.max_row
        if subtotal and end>2:
            sh.append(['합계']+[None]*(len(cols)-1))
            j=cols.index('수량')+1
            c=get_column_letter(j)
            sh.cell(end+1,j,f'=SUBTOTAL(109,{c}3:{c}{end})')
            sh.cell(end+1,j+1,subtotal)
            key='xl/worksheets/sheet'+str(wb.index(sh)+1)+'.xml'
            cache[key]={c+str(end+1):sum(Decimal(str(x[j-1])) for x in lines)}
        sh.freeze_panes='C3'
        sh.auto_filter.ref='A2:'+get_column_letter(len(cols))+str(end)
        sh.print_title_rows='1:2'
        sh.sheet_properties.pageSetUpPr.fitToPage=True
        sh.page_setup.orientation='landscape'
        sh.page_setup.paperSize=sh.PAPERSIZE_A3
        sh.page_setup.fitToWidth=1
        sh.page_setup.fitToHeight=0
        sh.page_margins=PageMargins(left=.3,right=.3,top=.45,bottom=.45,header=.15,footer=.15)
        sh.sheet_properties.tabColor='254560' if view=='bid' else '2A6296' if view=='award' else '736174'
        for j,width in enumerate(widths,1):sh.column_dimensions[get_column_letter(j)].width=width
        for i,row in enumerate(sh,1):
            h=34
            for j,c in enumerate(row,1):
                if 2<i<=end and isinstance(c.value,str):c.data_type='s'
                c.fill=PatternFill('solid',fgColor='183756' if i==1 else '365978' if i==2 else 'DCEBF8' if i>end else 'EFF5FA' if i%2 else 'FFFFFF')
                c.font=Font(name='맑은 고딕',size=15 if i==1 else 12,color='FFFFFF' if i<=2 else '182D47',bold=i<=2 or i>end)
                c.alignment=Alignment(horizontal='left' if i==1 or (i>2 and widths[j-1]>=26) else 'right' if j in num and i>2 else 'center',
                                      vertical='center',wrap_text=i>1 and j not in num)
                if i>2 and j in num:
                    c.number_format='#,##0.0#####' if isinstance(c.value,float) and not c.value.is_integer() or c.data_type=='f' else '#,##0'
                if i>2 and cols[j-1]=='공개 링크' and c.value:
                    c.hyperlink=c.value
                    c.value='공고 보기'
                    c.font=Font(name='맑은 고딕',size=12,color='245A81',underline='single')
                if i>1 and j not in num:
                    length=sum(max(1,math.ceil(sum(2 if ord(ch)>127 else 1 for ch in part)/(widths[j-1]*.75))) for part in str(c.value or '').split('\n'))
                    h=max(h,21*length+8)
            sh.row_dimensions[i].height=min(400,h)
        sh.print_area='A1:'+get_column_letter(len(cols))+str(sh.max_row)
    def vals(r,fields):
        return [r.get(k) for k in fields.split()]
    def ident(r):return vals(r,'buyer round notice')
    def rank(r):return str(r['rank'])+'순위' if r.get('rank') else ('—' if r['status']=='유찰' else '미확인')
    if view=='bid':
        sheet(wb.active,'입찰 공고',['발전사','회차','공고번호','품목','구분','마감일','입찰일','공고 수량','단위','상태'],
              [18,15,31,22,18,16,16,18,10,17],
              [ident(r)+vals(r,'item origin bidDeadline bidDate noticeQty qtyUnit status') for r in rows],(8,))
    elif view=='award':
        units=[u for u in UNITS if any(r['qtyUnit']==u for r in rows)] or [None]
        for i,u in enumerate(units):
            lines=[ident(r)+[rank(r)]+vals(r,'winner awardDate qty qtyUnit price vat amount') for r in rows if r['qtyUnit']==u]
            sheet(wb.active if i==0 else wb.create_sheet(),'낙찰 내역'+(' '+u if u and len(units)>1 else ''),
                  ['발전사','회차','공고번호','순위','낙찰자','낙찰일','수량','단위','단가 (원/'+(u or '단위')+')','VAT','금액 (원)'],
                  [18,14,29,12,26,16,19,9,19,11,22],lines,(7,9,11),u)
    else:
        sheet(wb.active,'결과 확인',['발전사','회차','공고번호','순위','업체','구분','확인 내용','수량','단위','단가 (원/단위)','VAT'],
              [18,14,27,12,23,16,25,18,9,19,11],
              [ident(r)+[rank(r)]+vals(r,'winner status reason qty qtyUnit price vat') for r in rows],(8,10))
    if view!='bid':
        sheet(wb.create_sheet(),'조회 현황',['발전사','회차','공고번호','순위','품목','업체','한전 전자조달','아이건설넷','구분','연결 공고'],
            [18,14,26,12,19,23,19,19,20,24],
            [ident(r)+[rank(r)]+vals(r,'item winner kepco igunsul reason linkedNotice') for r in rows])
    refs=[]
    for r in rows:
        def chunks(value,n=165):
            raw=str(value or '')
            return [raw[i:i+n] for i in range(0,len(raw),n)] or ['']
        extra=' / '.join(str(e.get('source') or '')+' '+str(e.get('ref') or '') for e in r.get('evidence',[]))
        note='\n'.join(x for x in (r.get('note'),extra) if x)
        blocks=[chunks(r.get('source')),chunks(r.get('ref'),125),chunks(note)]
        for ix in range(max(map(len,blocks))):
            refs.append(ident(r)+[rank(r) if view!='bid' else r['status'],r.get('sourceDate')]+
                    [parts[ix] if ix<len(parts) else '' for parts in blocks]+[r.get('url') if ix==0 else None])
    sheet(wb.create_sheet(),'자료 근거',['발전사','회차','번호','구분','근거 일자','근거자료','페이지·셀','비고','공개 링크'],
           [18,14,27,12,16,34,28,43,15],refs)
    details=[r for r in rows if any(r.get(k) for k in ('contractNo','contractPrice','contractDate','priceFormula'))]
    if details and view=='award':
        sheet(wb.create_sheet(),'계약 조건',['발전사','회차','순위','계약번호','계약일','단위','낙찰단가 (원)','계약단가 (원)','계약총액 (원)','연동 조건'],
              [18,15,11,24,16,9,18,18,22,43],
              [vals(r,'buyer round')+[rank(r)]+vals(r,'contractNo contractDate qtyUnit price contractPrice contractAmount priceFormula') for r in details],(7,8,9))
    return _cached_xlsx(wb,cache)

