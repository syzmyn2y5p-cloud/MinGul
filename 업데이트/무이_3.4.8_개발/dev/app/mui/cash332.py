"""월별 수금 예상. 실제 청구·입금·미수금 원장은 읽거나 변경하지 않는다."""
import calendar
import datetime as dt
import hashlib
import io
import json
import re
import sqlite3
from contextlib import closing
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from . import cash_import333 as sources

KST = dt.timezone(dt.timedelta(hours=9))
VAT = {'net': '별도', 'gross': '포함', 'zero': '미적용'}
_SCHEMA = """
CREATE TABLE IF NOT EXISTS forecast (
    id INTEGER PRIMARY KEY, revision INTEGER NOT NULL, month TEXT NOT NULL,
    match_key TEXT NOT NULL, content TEXT NOT NULL, changed TEXT NOT NULL,
    removed INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS forecast_identity
    ON forecast(month,match_key) WHERE removed=0;
CREATE TABLE IF NOT EXISTS changes (
    id INTEGER PRIMARY KEY, entry INTEGER NOT NULL, revision INTEGER NOT NULL,
    changed TEXT NOT NULL, action TEXT NOT NULL,
    prior_month TEXT, next_month TEXT, prior_json TEXT, next_json TEXT,
    UNIQUE(entry,revision)
);
CREATE INDEX IF NOT EXISTS changes_before ON changes(prior_month);
CREATE INDEX IF NOT EXISTS changes_after ON changes(next_month);
"""


def _open(store):
    base = Path(store).resolve()
    db = base/'_업무관리'/'회사수금계획.sqlite'
    if db.resolve() != db.absolute():
        raise ValueError('수금계획 저장 경로를 확인해 주세요.')
    db.parent.mkdir(exist_ok=True, parents=True)
    con = sqlite3.connect(str(db), timeout=8)
    try:
        con.executescript(_SCHEMA)
        con.row_factory = sqlite3.Row
        return con
    except Exception:
        con.close()
        raise


def _now():
    return dt.datetime.now(KST).replace(microsecond=0).isoformat(sep=' ')[:19]


def _month(v):
    if not isinstance(v, str) or not re.fullmatch(r'[0-9]{4}-(0[1-9]|1[0-2])', v) or v[:4] == '0000':
        raise ValueError('계획월을 연도와 월로 선택해 주세요.')
    return v


def _next(month):
    y, m = map(int, month.split('-'))
    return _month(f'{y + int(m == 12):04}-{m % 12 + 1:02}')


def _text(v, label, limit, required=False):
    if v is None:
        v = ''
    if not isinstance(v, str) or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]', v):
        raise ValueError(label+' 입력을 확인해 주세요.')
    v = ' '.join(v.split())
    if required and not v:
        raise ValueError(label+' 입력이 필요합니다.')
    if len(v) > limit:
        raise ValueError(f'{label} 항목은 {limit}자까지 입력할 수 있습니다.')
    return v


def _numeric(v, label, decimals, limit, required=False):
    s = str(v).strip() if v is not None else ''
    if not s and not required:
        return 0
    suffix = r'(?:\.[0-9]{1,2})?' if decimals else ''
    if len(s) > 24 or not re.fullmatch(r'(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)'+suffix, s):
        raise ValueError(label+('은 0보다 큰 숫자로 소수 둘째 자리까지 입력하세요.' if decimals else '는 0원 이상 원 단위로 입력하세요.'))
    n = Decimal(s.replace(',', ''))
    if (required and n <= 0) or n >= limit:
        raise ValueError(label+' 입력 범위를 확인해 주세요.')
    return f'{n:.2f}' if decimals else int(n)


def _validate(j):
    month = _month(j.get('month'))
    due = _text(j.get('due'), '수금 예정일', 10)
    if due:
        try:
            if not due.startswith(month+'-') or dt.date.fromisoformat(due).isoformat() != due:
                raise ValueError()
        except ValueError:
            raise ValueError('수금 예정일은 계획월 안에서 선택해 주세요.') from None
    vat = j.get('vat', 'net')
    adj = j.get('adjustVat', vat)
    if not all(isinstance(x, str) and x in VAT for x in (vat, adj)):
        raise ValueError('부가세 기준을 확인해 주세요.')
    row = dict(month=month, due=due, company=_text(j.get('company'), '발전사·거래처', 80, True),
               item=_text(j.get('item'), '품목', 60, True), contract=_text(j.get('contract'), '계약·차수', 90),
               qty=_numeric(j.get('qty'), '예상 수량', True, 10**8, True),
               price=_numeric(j.get('price'), '예상 단가', True, 10**9, True),
               vat=vat, adjustVat=adj, bonus=_numeric(j.get('bonus'), '인센티브', False, 10**14),
               penalty=_numeric(j.get('penalty'), '페널티', False, 10**14),
               source=_text(j.get('source'), '예측 근거', 180), note=_text(j.get('note'), '메모', 320))
    _calc(row)
    return row


def _trunc(n, div):
    return n // div if n >= 0 else -((-n)//div)


def _calc(row):
    # 원 단위 물품대 반올림. 같은 세액 기준끼리 조정 후 부가세는 원 미만 절사.
    base = int((Decimal(row['qty'])*Decimal(row['price'])).quantize(Decimal('1'), ROUND_HALF_UP))
    if base == 0 or base >= 10**14:
        raise ValueError('예상 물품대는 1원 이상 100조 원 미만이어야 합니다.')
    adj = row['bonus']-row['penalty']
    amounts = dict.fromkeys(VAT, 0)
    amounts[row['vat']] += base
    amounts[row['adjustVat']] += adj
    excluded = _trunc(amounts['net'], 10)
    included = _trunc(amounts['gross'], 11)
    supply = base+adj-included
    tax = excluded+included
    if min(supply, tax, supply+tax) < 0:
        raise ValueError('조정 후 공급가액 또는 부가세가 음수입니다. 페널티와 부가세 기준을 확인하세요.')
    return dict(base=base, adjustment=adj, supply=supply, tax=tax, expected=supply+tax)


def _match(row):
    return json.dumps([''.join(row[k].casefold().split()) for k in ('due', 'company', 'item', 'contract')], ensure_ascii=False)


def _read(conn, month, yearly=False):
    where = 'month BETWEEN ? AND ?' if yearly else 'month=?'
    params = (month[:4]+'-01', month[:4]+'-12') if yearly else (month,)
    rs = conn.execute('SELECT * FROM forecast WHERE removed=0 AND '+where, params)
    out = []
    for r in rs:
        data = json.loads(r['content'])
        out.append(dict(data, id=r['id'], revision=r['revision'], changed=r['changed'], **_calc(data)))
    return sorted(out, key=lambda x: (x['month'], x['due'] or '99', x['company'], x['id']))


def _key(rows):
    return hashlib.sha256(json.dumps([(r['id'], r['revision']) for r in rows]).encode()).hexdigest()


def _aggregate(rows):
    qty = sum((Decimal(r['qty']) for r in rows), Decimal(0))
    totals = {k:sum(r[k] for r in rows) for k in ('supply','tax','expected','bonus','penalty')}
    if any(x >= 10**15 for x in totals.values()):
        raise ValueError('계획 금액 합계가 엑셀의 정수 표시 범위를 넘습니다.')
    return dict(count=len(rows), qty=f'{qty:.2f}', companies=len(set(r['company'] for r in rows)), **totals)


def _history(conn, month):
    result = []
    sql = """SELECT h.*, f.revision AS current_rev, f.removed FROM changes h
             JOIN forecast f ON h.entry=f.id WHERE prior_month=? OR next_month=?
             ORDER BY h.id DESC LIMIT 80"""
    for h in conn.execute(sql, (month, month)):
        before = json.loads(h['prior_json']) if h['prior_json'] else None
        after = json.loads(h['next_json']) if h['next_json'] else None
        if before:
            before.update(_calc(before))
        if after:
            after.update(_calc(after))
        result.append(dict(id=h['entry'], revision=h['revision'], changed=h['changed'], action=h['action'],
                           before=before, after=after,
                           restorable=bool(h['removed'] and h['revision']==h['current_rev'])))
    return result


def _readonly_db(store):
    db=Path(store).resolve()/'_업무관리'/'회사수금계획.sqlite'
    if db.resolve()!=db.absolute():
        raise ValueError('수금계획 저장 경로를 확인해 주세요.')
    if any(db.with_name(db.name+ext).exists() for ext in ('-wal','-journal','-shm')):
        raise ValueError('계획 변경을 저장 중입니다. 잠시 후 다시 확인해 주세요.')
    conn=sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=4) if db.is_file() else None
    if conn is not None:
        conn.row_factory=sqlite3.Row
    return conn


def calendar_forecasts(store):
    """Read current manual forecasts for the work calendar only. Do not create a database."""
    conn=_readonly_db(store)
    if conn is None:
        return []
    with closing(conn), conn:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("BEGIN")
        months=conn.execute("SELECT DISTINCT month FROM forecast WHERE removed=0")
        return [r for m in months for r in _read(conn,m[0]) if r.get('due')]


def snapshot(store, query, *, readonly=False):
    today = _now()[:10]
    month = _month(query.get('month', today[:7]))
    if readonly:
        conn=_readonly_db(store)
    else:
        conn=_open(store)
    personal,history,partners=[],[],[]
    if conn is not None:
        with closing(conn), conn:
            if readonly:
                conn.execute('PRAGMA query_only=ON')
                conn.execute('PRAGMA trusted_schema=OFF')
            conn.execute('BEGIN')
            personal=_read(conn,month,True)
            if not readonly:
                history=_history(conn,month)
                partners=[x[0] for x in conn.execute(
                    "SELECT DISTINCT json_extract(content,'$.company') FROM forecast WHERE removed=0 ORDER BY 1 LIMIT 200")]
    year,done,conflicts,sync=sources.merge(store,personal,month)
    rows=[r for r in year if r['month']==month]
    manual=[r for r in rows if not r.get('imported')]
    series=[]
    for n in range(1,13):
        key=f'{month[:4]}-{n:02}'
        series.append(dict(month=key, **_aggregate([r for r in year if r['month']==key])))
    partners=sorted(set(partners)|{r['company'] for r in year})
    return dict(month=month,today=today,rows=rows,totals=_aggregate(rows),year=_aggregate(year),
                series=series,stamp=_key(manual),history=history,partners=partners,
                completed=[r for r in done if r['month']==month],completedYear=len(done),
                conflicts=[r for r in conflicts if r['month']==month],manualCount=len(manual),sync=sync)


def _store(conn, obj, command, old=None):
    removed = int(command == '제외')
    ver = old['revision']+1 if old else 1
    stamp, payload = _now(), json.dumps(obj, ensure_ascii=False)
    values = ver, obj['month'], _match(obj), payload, stamp, removed
    if old:
        row_id = old['id']
        conn.execute('UPDATE forecast SET revision=?,month=?,match_key=?,content=?,changed=?,removed=? WHERE id=?',
                     values+(row_id,))
    else:
        row_id = conn.execute('INSERT INTO forecast(revision,month,match_key,content,changed,removed) VALUES(?,?,?,?,?,?)',
                              values).lastrowid
    conn.execute("""INSERT INTO changes(entry,revision,changed,action,prior_month,next_month,prior_json,next_json)
        VALUES(?,?,?,?,?,?,?,?)""", (row_id, ver, stamp, command, old['month'] if old and not old['removed'] else None,
        obj['month'] if not removed else None, old['content'] if old and not old['removed'] else None,
        payload if not removed else None))
    return dict(id=row_id, revision=ver, month=obj['month'], ok=True)


def _copy(conn,j,store):
    month = _month(j.get('month'))
    target = _next(month)
    current = sources.merge(store,_read(conn,month),month,False)[0]
    rows = [r for r in current if not r.get('imported')]
    target_rows,completed,_,_=sources.merge(store,[],target,False)
    if not rows or j.get('stamp') != _key(rows):
        raise ValueError('복사할 계획이 없거나 내용이 바뀌었습니다. 새로 읽어 주세요.')
    copied = skipped = shifted = 0
    last = calendar.monthrange(*map(int, target.split('-')))[1]
    for row in rows:
        obj = _validate(row)
        obj['month'] = target
        changed = False
        if obj['due']:
            day = int(obj['due'][-2:])
            changed = day > last
            obj['due'] = f'{target}-{min(day,last):02}'
        dup = conn.execute('SELECT 1 FROM forecast WHERE removed=0 AND month=? AND match_key=?',
                           (target, _match(obj))).fetchone()
        if dup or any(sources._overlap(dict(obj,**_calc(obj)),r) for r in target_rows+completed):
            skipped += 1
            continue
        _store(conn, obj, '다음 달 복사')
        copied += 1
        shifted += int(changed)
    return dict(ok=True, month=target, copied=copied, skipped=skipped, shifted=shifted)


def action(store, j):
    if not isinstance(j, dict) or j.get('action') not in ('save','delete','restore','copy'):
        raise ValueError('요청한 수금계획 작업을 확인해 주세요.')
    command = j['action']
    try:
        with closing(_open(store)) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            if command == 'copy':
                result = _copy(conn, j, store)
            else:
                old = None
                if command != 'save' or 'id' in j:
                    if type(j.get('id')) is not int or not 0 < j['id'] < 2**63:
                        raise ValueError('계획 번호를 확인해 주세요.')
                    old = conn.execute('SELECT * FROM forecast WHERE id=?', (j['id'],)).fetchone()
                    if (not old or bool(old['removed']) != (command=='restore') or
                            type(j.get('revision')) is not int or old['revision']!=j['revision']):
                        raise ValueError('다른 작업에서 내용이 바뀌었습니다. 새로 읽은 뒤 확인해 주세요.')
                if command == 'save':
                    obj = _validate(j)
                    if old and json.loads(old['content']) == obj:
                        return dict(id=old['id'], revision=old['revision'], month=old['month'], ok=True)
                    result = _store(conn, obj, '수정' if old else '등록', old)
                else:
                    result = _store(conn, json.loads(old['content']), '제외' if command=='delete' else '복원', old)
            _aggregate(_read(conn, result['month'], True))
            return result
    except sqlite3.IntegrityError as exc:
        raise ValueError('같은 날짜·거래처·품목·계약이 이미 있습니다. 기존 건을 수정하거나 계약 차수를 구분해 주세요.') from exc
    except sqlite3.OperationalError as exc:
        raise ValueError('수금계획 저장소를 열 수 없습니다. 다른 창의 작업을 마친 후 다시 시도해 주세요.') from exc



def _cached_xlsx(wb, values):
    """Excel 재계산 전 열람기도 동일한 초기 금액을 표시하도록 숫자 수식 캐시를 채운다."""
    import zipfile
    stream, out = io.BytesIO(), io.BytesIO()
    wb.save(stream)
    pattern = re.compile(rb'(<c r="([A-Z]+[0-9]+)"[^>]*><f[^>]*>[^<]+</f><v>)(</v>)')
    with zipfile.ZipFile(stream) as z, zipfile.ZipFile(out,'w') as dest:
        for entry in z.infolist():
            data = z.read(entry)
            if entry.filename in values:
                cached = values[entry.filename]
                def repl(m):
                    key = m[2].decode('ascii')
                    return m[1]+str(cached.pop(key)).encode('ascii')+m[3]
                data = pattern.sub(repl,data)
                if cached:
                    raise ValueError('엑셀 수금계획 수식을 확인해 주세요.')
            dest.writestr(entry,data)
    return out.getvalue()


def workbook(store, query):
    from openpyxl import Workbook
    from openpyxl.styles import PatternFill, Alignment, Font, Border, Side
    from openpyxl.utils import get_column_letter as col
    from openpyxl.worksheet.datavalidation import DataValidation
    from openpyxl.chart import BarChart, Reference
    from openpyxl.worksheet.page import PageMargins
    import math
    stamp = _now()
    month = _month(query.get('month', stamp[:7]))
    scope = query.get('scope','month')
    if scope not in ('month','year'):
        raise ValueError('월별 또는 연간 계획을 선택하세요.')
    yearly = scope=='year'
    with closing(_open(store)) as conn:
        rows = _read(conn,month,yearly)
    rows,done,conflicts,sync=sources.merge(store,rows,month,yearly)
    if not rows and not done:
        raise ValueError('해당 기간에 저장한 수금계획이 없습니다.')
    imported=any(r.get('imported') for r in rows)
    tot = _aggregate(rows)
    title = month[:4]+'년' + ('' if yearly else f' {int(month[-2:])}월')
    wb = Workbook()
    wb.remove(wb.active)
    wb.properties.title = title+' 회사 수금계획'
    wb.properties.creator = '에코에너지원'
    wb.calculation.fullCalcOnLoad = True
    wb.calculation.calcMode = 'auto'
    values = {}
    nf = '#,##0;[Red](#,##0);0'
    qf = '#,##0.00;[Red](#,##0.00);0.00'
    def put(sh, i, j, value, *, bg='', fg='1A324B', align='center', bold=False, fmt=None, formula=None, wrap=False, size=11):
        c = sh.cell(i,j)
        if formula:
            c.value = '='+formula
            values['xl/worksheets/sheet%d.xml'%(wb.index(sh)+1)][c.coordinate] = value
        else:
            c.value=value
            if isinstance(value,str):
                c.data_type='s'
        c.font = Font(name='맑은 고딕',size=size,bold=bold,color=fg)
        c.fill = PatternFill('solid',fgColor=bg or ('F2F6FA' if i%2==0 else 'FFFFFF'))
        c.alignment = Alignment(vertical='center',horizontal=align,wrap_text=wrap,shrink_to_fit=not wrap)
        c.border = Border(bottom=Side(style='thin',color='CBD7E3'))
        if fmt:
            c.number_format=fmt

    def sheet(name, columns, widths, text, ink='234A70', freeze='C5'):
        sh=wb.create_sheet(name)
        values['xl/worksheets/sheet%d.xml'%len(wb.worksheets)]={}
        sh.sheet_view.showGridLines=False
        sh.freeze_panes=freeze
        sh.sheet_properties.tabColor=ink
        sh.sheet_properties.pageSetUpPr.fitToPage=True
        sh.print_title_rows='1:4'
        sh.page_setup.orientation='landscape'
        sh.page_setup.paperSize=sh.PAPERSIZE_A4
        sh.page_setup.fitToWidth=1
        sh.page_setup.fitToHeight=0
        sh.page_margins=PageMargins(left=.32,right=.32,top=.45,bottom=.55,header=.2,footer=.22)
        sh.oddFooter.center.text='에코에너지원   &P / &N'
        sh.print_options.horizontalCentered=True
        for i,w in enumerate(widths,1):
            sh.column_dimensions[col(i)].width=w
        for i,(content,h) in enumerate(((title+'   '+name,34),(text,23),
                                           (f'예측 기준일  {stamp[:10]}     ·     금액은 원 단위    /    수량은 톤 단위     ·     실제 입금과 별도 관리',23)),1):
            sh.merge_cells(start_row=i,end_row=i,start_column=1,end_column=len(columns))
            put(sh,i,1,content,bold=i==1,align='left',size=16 if i==1 else 11,
                bg='193755' if i==1 else 'EDF3F8', fg='FFFFFF' if i==1 else '354F69')
            sh.row_dimensions[i].height=h
        for j,c in enumerate(columns,1):
            put(sh,4,j,c,bg=ink,fg='FFFFFF',bold=True,wrap=True)
        sh.row_dimensions[4].height=36
        return sh

    def endtable(sh, count, sums, labels=1):
        end = count+4
        n = sh.max_column
        sh.auto_filter.ref = f'A4:{col(n)}{end}'
        sh.row_dimensions[end+1].height=28
        for j in range(1,n+1):
            key = sums.get(j)
            put(sh,end+1,j,tot[key] if key else ('합계' if j==1 else None),
                formula=f'SUM({col(j)}5:{col(j)}{end})' if key else None, align='right' if key else 'center',
                bg='D5EBEE',fg='124D5A',bold=True,fmt=qf if key=='qty' else nf if key else None)
        if labels>1:
            sh.merge_cells(start_row=end+1,end_row=end+1,start_column=1,end_column=labels)
        sh.print_area=f'A1:{col(n)}{end+1}'

    def lines(text, width):
        return max(1,math.ceil(sum(2 if ord(ch)>127 else 1 for ch in text)/(width*.85)))

    if done:
        completed=sheet('원본 수금완료',['예정일','거래처','구분','공급가액','부가세','포함액','근거'],
                        [15,25,15,20,16,20,47],
                        '수금계획 원본에서 완료로 표시한 건입니다. 예상 수금액에서 제외하며 실제 입금 확인일은 별도입니다.','59647C')
        for i,row in enumerate(done,5):
            completed.row_dimensions[i].height=max(32,18*lines(row['source'],47),18*lines(row['company'],25))
            for j,k in enumerate(('due','company','kind','supply','tax','expected','source'),1):
                put(completed,i,j,row[k],wrap=j in (2,7),align='right' if j in (4,5,6) else 'center',fmt=nf if j in (4,5,6) else None)
        completed.print_area=f'A1:G{len(done)+4}'
        completed.auto_filter.ref=f'A4:G{len(done)+4}'
        if not rows:
            return _cached_xlsx(wb,values)
    main=sheet('회사 수금계획' ,['예정일','발전사·거래처','품목','계약·차수','수량\n(t)','입력 단가\n(원/t)','물품대','조정액','공급가액','부가세','예상 수금액\n(부가세 포함)'],
               [16,22,15,21,13,13,18,15,18,16,19],
               '물품대와 조정액은 각 입력 기준입니다. 단가·인센티브·페널티 및 부가세 기준은 계획 입력 시트에서 수정할 수 있습니다.')
    raw=sheet('계획 입력',['계획월','예정일','발전사·거래처','품목','계약·차수','수량\n(t)','단가\n(원/t)','단가\n부가세','인센티브\n(가산)','페널티\n(차감)','조정액\n부가세'],
              [13,15,24,16,25,15,14,12,16,16,12],
              '하늘색 칸은 입력값입니다. 조정액은 건별 총액으로 입력하고, 거래처·계약 변경과 행 추가는 앱에서 처리해 주세요.','2F617F')
    summary=sheet('월별 집계' if yearly else '거래처별 집계',
                  ['계획월' if yearly else '발전사·거래처','건수','수량 (t)','인센티브','페널티','공급가액','부가세','예상 수금액'],
                  [28,10,16,17,17,20,18,21],
                  '인센티브와 페널티는 입력한 금액 기준이며 예상 수금액에는 부가세와 조정액이 반영됩니다.','16686D','B5')
    notes=sheet('근거와 메모',['계획월','발전사·거래처','계약·차수','예측 근거','메모'],[14,25,26,47,54],
                '물품대는 원 단위 반올림, 부가세는 원 미만 절사합니다. 부가세 별도는 금액의 10%, 포함은 금액의 1/11, 미적용은 0원입니다.','4D5674')
    if done:
        # Keep the plan first, updating the cached formula destinations as well.
        wb.move_sheet(completed,offset=4)
    if imported:
        for j,title2 in ((12,'원본 공급가액'),(13,'원본 포함액')):
            raw.column_dimensions[col(j)].width=19
            put(raw,4,j,title2,bg='3E5269',fg='FFFFFF',bold=True)
        for i in (1,2,3):
            raw.unmerge_cells(f'A{i}:K{i}')
            raw.merge_cells(f'A{i}:M{i}')
        main['A2']='원본 금액은 원본 서식의 반올림과 조건을 따릅니다. 예상 수금액은 조건부 계획을 포함하며 선금과 별도 품질조정은 정산물량에 중복 합산하지 않습니다.'
        raw['A2']='하늘색은 직접 입력한 계획입니다. 회색은 원본에서 읽은 값으로, 원본 수정을 저장하면 다음 조회에서 반영됩니다.'
        notes['A2']='원본 계획은 해당 엑셀의 공급가액과 부가세 포함액을 사용합니다. 수기 계획만 물품대 반올림, 부가세 원 미만 절사 기준입니다.'
        for sh in (main,raw,notes):
            sh['A2'].alignment=Alignment(vertical='center',horizontal='left',wrap_text=True)
            sh.row_dimensions[2].height=35
    validation=DataValidation(type='list',formula1='"별도,포함,미적용"',allow_blank=False,showErrorMessage=True)
    validation.error='부가세 기준을 선택해 주세요.'
    raw.add_data_validation(validation)
    for column in 'HK':
        validation.add(f'{column}5:{column}{len(rows)+4}')
    for fields,kind in [('FG','decimal'),('IJ','whole')]:
        valid=DataValidation(type=kind,operator='greaterThan' if kind=='decimal' else 'greaterThanOrEqual',formula1='0',
                             allow_blank=False,showErrorMessage=True)
        valid.error='수량·단가는 양수, 인센티브·페널티는 0 이상의 원 단위 금액을 입력하세요.'
        raw.add_data_validation(valid)
        for column in fields:
            valid.add(f'{column}5:{column}{len(rows)+4}')

    for i,row in enumerate(rows,5):
        source_row=row.get('imported',False)
        if source_row:
            refs=[row['note']]
            if row.get('contractQty') is not None:
                refs.append(f"계약 {row['contractQty']} t")
            if row['kind']!='정산' and row.get('sourceQty') is not None:
                refs.append(f"산정 기준 {row['sourceQty']} t")
            row=dict(row,note=" · ".join(x for x in refs if x))
            for j,k in ((12,'supply'),(13,'expected')):
                put(raw,i,j,row[k],fmt=nf,align='right',bg='E6EAF0')
        h=max(25,18*max(lines(row[k],w) for k,w in [('company',22),('item',15),('contract',21)]))
        main.row_dimensions[i].height=raw.row_dimensions[i].height=h
        notes.row_dimensions[i].height=max(h,18*lines(row['source'],47),18*lines(row['note'],54))
        for j,key in enumerate(('month','due','company','item','contract','qty','price','vat','bonus','penalty','adjustVat'),1):
            val=row[key]
            fmt=None
            if j in (6,7):
                val=None if val=='' or (j==6 and source_row and (row['kind']!='정산' or row['sourceQty'] is None)) else Decimal(val)
                fmt=qf
            elif j in (9,10):
                fmt=nf
            elif j in (8,11):
                val=VAT[val]
            put(raw,i,j,val,align='right' if fmt else 'center',fmt=fmt,wrap=j in (3,4,5),
                bg='E6EAF0' if source_row else 'E3F1FC' if j>=6 else '',fg='1C5078' if j>=6 and not source_row else '1A324B')
        for j,key in enumerate(('month','company','contract','source','note'),1):
            put(notes,i,j,row[key],wrap=True,align='left' if j>=4 else 'center')
        for j,val in enumerate((row['due'] or row['month']+' 미정', row['company'],row['item'],row['contract']),1):
            put(main,i,j,val,wrap=j>1)
        def portion(label):
            return f"""(IF('계획 입력'!H{i}="{label}",G{i},0)+IF('계획 입력'!K{i}="{label}",H{i},0))"""
        inc=f'TRUNC({portion("포함")}/11,0)'
        exc=f'TRUNC({portion("별도")}/10,0)'
        for j,(key,expr) in enumerate([
            ('qty',f"'계획 입력'!F{i}"),('price',f"'계획 입력'!G{i}"),
            ('base',f'ROUND(E{i}*F{i},0)'),('adjustment',f"'계획 입력'!I{i}-'계획 입력'!J{i}"),
            ('supply',f'G{i}+H{i}-{inc}'),('tax',f'{exc}+{inc}'),('expected',f'I{i}+J{i}')],5):
            if source_row:
                if (j==5 and (row['kind']!='정산' or row['sourceQty'] is None)) or (j==6 and not row['price']):
                    put(main,i,j,None)
                    continue
                ref="'계획 입력'!"
                expr={7:f'{ref}L{i}-H{i}',9:f'G{i}+H{i}',10:f'{ref}M{i}-{ref}L{i}'}.get(j,expr)
            put(main,i,j,row[key],align='right',formula=expr,bold=j==11,fmt=qf if j in (5,6) else nf,
                fg='15515A' if j==11 else '1A324B',bg='DEF0EF' if j==11 else '')
    endtable(main,len(rows),{5:'qty',9:'supply',10:'tax',11:'expected'},4)
    endtable(raw,len(rows),{6:'qty',9:'bonus',10:'penalty'},5)
    notes.auto_filter.ref=f'A4:E{len(rows)+4}'
    notes.print_area=f'A1:E{len(rows)+4}'


    groups={}
    for r in rows:
        groups.setdefault(r['month' if yearly else 'company'],[]).append(r)
    keys=sorted(groups) if yearly else sorted(groups,key=lambda k:-sum(r['expected'] for r in groups[k]))
    def colref(title,letter):
        return "'%s'!$%s$5:$%s$%d"%(title,letter,letter,len(rows)+4)
    criteria=colref('계획 입력','A' if yearly else 'C')
    for i,key in enumerate(keys,5):
        summary.row_dimensions[i].height=max(25,18*lines(key,28))
        put(summary,i,1,key,wrap=True)
        bucket=_aggregate(groups[key])
        for j,(field,src,letter) in enumerate((('count','',''),('qty',main,'E'),('bonus',raw,'I'),
                                              ('penalty',raw,'J'),('supply',main,'I'),('tax',main,'J'),('expected',main,'K')),2):
            cond=f'--EXACT({criteria},$A{i})'
            expr=f'SUMPRODUCT({cond},{colref(src.title,letter)})' if src else f'SUMPRODUCT({cond})'
            put(summary,i,j,bucket[field],formula=expr,bold=j==8,fmt=qf if j==3 else nf,align='right')
    endtable(summary,len(keys),{2:'count',3:'qty',4:'bonus',5:'penalty',6:'supply',7:'tax',8:'expected'})
    if len(keys)>1:
        from openpyxl.worksheet.pagebreak import Break
        upto=min(12 if yearly else 8,len(keys))
        chart=BarChart()
        chart.type='bar'
        chart.title=('월별' if yearly else '거래처별'+(' 상위 8곳' if len(keys)>8 else ''))+' 예상 수금액 (원)'
        chart.legend=None
        chart.y_axis.scaling.min=0
        chart.y_axis.numFmt='#,##0'
        chart.x_axis.scaling.orientation='maxMin'
        chart.y_axis.crosses='max'
        chart.add_data(Reference(summary,min_col=8,min_row=4,max_row=4+upto),titles_from_data=True)
        chart.set_categories(Reference(summary,min_col=1,min_row=5,max_row=4+upto))
        chart.series[0].graphicalProperties.solidFill='245A81'
        chart.series[0].graphicalProperties.line.noFill=True
        chart.height=9.5 if upto<=8 else 11
        chart.width=22
        anchor=len(keys)+7
        if sum(summary.row_dimensions[n].height or 15 for n in range(1,anchor))+chart.height*28.35>550:
            summary.row_breaks.append(Break(id=anchor-1))
        summary.add_chart(chart,f'A{anchor}')
        summary.print_area=f'A1:H{anchor+int(chart.height*2)+1}'
    return _cached_xlsx(wb,values)

