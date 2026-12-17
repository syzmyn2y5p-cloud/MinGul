"""허가·발급 원문과 입고전표는 독립 원장이다. 조회 때 원장을 변경하지 않는다."""
from pathlib import Path
from decimal import Decimal, ROUND_HALF_UP
import re

def mime(p):
    return {'.xlsx':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            '.xls':'application/vnd.ms-excel','.xlsm':'application/vnd.ms-excel.sheet.macroEnabled.12',
            '.pdf':'application/pdf','.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg',
            '.hwp':'application/x-hwp','.hwpx':'application/hwp+zip'}.get(p.suffix.lower(),'application/octet-stream')

def snapshot(refresh=False):
    from . import balance_source
    return balance_source.snapshot(refresh=refresh)

def warm(store):
    import traceback
    from . import permit_source
    for task in (snapshot,lambda:permit_source.list_permits(store=store)):
        try: task()
        except Exception: traceback.print_exc()

def sum_known(rows,key):
    values=[r[key] for r in rows if r.get(key) is not None]
    return sum(values) if values else None

def summary(data):
    permits=data.get('permits',[])
    actual=[r for r in data['rows'] if not r.get('external')]
    return dict(permitCount=len(permits),issuedCount=len(actual),issuedG=sum_known(actual,'qtyG'),
                remainingG=sum_known([r for r in permits if (r.get('remainingG') or 0)>=0],'remainingG'),matchedCount=sum(valid(r) for r in permits),excessCount=sum((r.get('remainingG') or 0)<0 for r in permits),
                asOf=data.get('asOf',''))

def valid(r):
    return r.get('remainingG') is not None and r['remainingG']>=0

def matches(r,q):
    hay=' '.join(str(r.get(k) or '') for k in ('site','vendor','collector','company','applicant','permitNo','certNo','authority','name','round','kind','issueDate','permitDate','date'))
    compact=re.sub(r'\s','',hay).casefold()
    for token in q.casefold().split():
        if token not in compact:
            return False
        if re.fullmatch(r'20\d\d(?:-\d\d(?:-\d\d)?)?',token):
            # 발급 행에도 remainingG가 있다. 해당 필드는 행 유형 판별에 쓰지 않는다.
            when='issueDate' if 'qtyG' in r or 'issueDate' in r else 'permitDate' if 'remainingG' in r else ''
            if when and not str(r.get(when) or '').startswith(token):
                return False
        for lot in re.findall(r'산\d+(?:-\d+)?',token):
            if not any(re.search(re.escape(lot)+r'(?![\d-])',re.sub(r'\s+','',str(r.get(k) or ''))) for k in ('site','name','permitNo','certNo')):
                return False
    return True

def filtered(data,q):
    mode=q.get('tab') or 'permits'
    if mode not in ('permits','issued','external'):raise ValueError('허가 또는 발급 목록을 선택하세요.')
    rows=data.get('permits',[]) if mode=='permits' else [r for r in data.get('rows',[]) if bool(r.get('external'))==(mode=='external')]
    if q.get('scope')=='approval':
        from . import balance_source
        if mode!='permits':raise ValueError('수집 승인은 허가 내역에서만 볼 수 있습니다.')
        rows=balance_source.approval_rows(rows,year='2026+')
    def accept(r):
        scope=q.get('scope')
        if scope=='matched' and not valid(r):return False
        if scope=='excess' and (r.get('remainingG') or 0)>=0:return False
        if scope=='open' and (r.get('remainingG') or 0)<=0:return False
        if scope=='pending' and r.get('remainingG') is not None:return False
        if q.get('company') and (r.get('company') or r.get('collector'))!=q['company']:return False
        return matches(r,str(q.get('q',''))[:200])
    return [r for r in rows if accept(r)]

def tons(g):
    if g is None:
        return '-'
    t=Decimal(str(g))/1000000
    shown=t.quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)
    if t and not shown:
        return '<0.01' if t>0 else '−0.01 초과'
    return f'{shown:,.2f}'

def export(path,q):
    from openpyxl import Workbook
    from math import ceil
    from unicodedata import east_asian_width
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter as col
    data=snapshot()
    mode=q.get('tab') or 'permits'
    rows=filtered(data,q)
    wb=Workbook()
    ws=wb.active
    ws.title={'permits':'허가별 잔량','issued':'증명 발급','external':'별도 발급내역'}[mode]
    if q.get('scope')=='approval':
        ws.title='수집 승인'
    fields=[('permitDate','허가일',16),('site','소재지',45),('collector','수집자',22)] if mode=='permits' else [('company','업체',20),('site','소재지',45),('collector','수집자',22)]
    if mode=='permits':
        fields=[('permitNo','허가번호',27)]+fields+[('permitG','허가량 (t)',18),('issuedG','발급량 (t)',18),('remainingG','잔량 · 초과는 음수 (t)',26)]
    else:
        fields=[('certNo','증명서 번호',28),('issueDate','발급일',15)]+fields+[('qtyG','발급량 (t)',18),('permitNo','연결 허가번호',26)]
    fields+=[('note','비고',42),('source','근거 파일',65),('location','시트·행',30)]
    for i,(k,label,width) in enumerate(fields,1):
        ws.column_dimensions[col(i)].width=width
        cell=ws.cell(1,i,label)
        cell.font=Font(name='맑은 고딕',bold=True,color='FFFFFF')
        cell.fill=PatternFill('solid',fgColor='234B71')
        cell.alignment=Alignment(horizontal='center',vertical='center')
    ws.row_dimensions[1].height=28
    for n,r in enumerate(rows,2):
        height=22
        for i,(k,_,width) in enumerate(fields,1):
            value=r.get(k)
            if k=='company' and not value:value=r.get('collector')
            cell=ws.cell(n,i)
            if k.endswith('G') and value is not None:
                if k=='remainingG' and r.get('issuedG') is not None and r.get('permitG') is not None and r['permitG']-r['issuedG']==value:
                    cell.value=f'=ROUND(E{n}-F{n},6)'
                else:cell.value=Decimal(value)/1000000
                cell.number_format='#,##0.00;[Red]-#,##0.00;0.00'
            else:
                cell.value=str(value if value is not None and value!='' else '-')
                cell.data_type='s'
            cell.font=Font(name='맑은 고딕',size=11,color='173653',bold=k=='remainingG')
            cell.fill=PatternFill('solid',fgColor='DAEAFB' if k=='remainingG' else ('F0F5FB' if n%2 else 'FFFFFF'))
            wrap=k in ('note','source','location','site','permitNo','certNo','permitDate','issueDate')
            if wrap and value:
                lines=sum(max(1,ceil(1.2*sum(2 if east_asian_width(c) in 'WFA' else 1 for c in line)/(width-2))) for line in str(value).splitlines())
                height=max(height,min(395,lines*17+5))
            pos='right' if k.endswith('G') else 'left' if k in ('note','source','location') else 'center'
            cell.alignment=Alignment(vertical='center',horizontal=pos,wrap_text=wrap,shrink_to_fit=not wrap)
        ws.row_dimensions[n].height=height
    ws.auto_filter.ref=ws.dimensions
    ws.freeze_panes='B2'
    ws.print_title_rows='1:1'
    ws.sheet_view.showGridLines=False
    ws.oddFooter.center.text=_dates(rows,mode)+'   |   &P / &N'
    ws.page_setup.orientation='landscape'
    ws.print_area=ws.dimensions
    ws.page_setup.paperSize=ws.PAPERSIZE_A3
    ws.sheet_properties.pageSetUpPr.fitToPage=True
    ws.page_setup.fitToWidth=1
    ws.page_setup.fitToHeight=0
    if q.get('scope')=='approval':
        _approval_sheet(wb,rows)
    wb.save(path)


def _dates(rows,mode):
    key='permitDate' if mode=='permits' else 'issueDate'
    last=max((r.get(key) or '' for r in rows),default='')
    return ('최근 허가일 ' if mode=='permits' else '최근 발급일 ')+(last or '—')


def _approval_sheet(wb,rows):
    """허가량만 집계한다. 승인량 미기재 행은 개수만 표시한다."""
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    ws=wb.create_sheet('월별 승인량')
    for i,width in enumerate([18,16,16,16,23],1):
        ws.column_dimensions[get_column_letter(i)].width=width
    for idx,txt in enumerate(('수집 승인  |  2026년 이후 허가일 기준',
                  '허가원장 중 원문과 연결된 내역입니다. 단위나 수량이 불명확한 자료는 합산하지 않습니다.',
                  '공장 입고량과는 별도 집계입니다.  ·  '+_dates(rows,'permits')),1):
        ws.merge_cells(f'A{idx}:E{idx}')
        c=ws.cell(idx,1,txt)
        c.font=Font(name='맑은 고딕',bold=idx==1,size=16 if idx==1 else 11,color='FFFFFF' if idx==1 else '234B71')
        c.fill=PatternFill('solid',fgColor='173653' if idx==1 else 'EFF5FA')
        c.alignment=Alignment(horizontal='center',vertical='center',wrap_text=True)
        ws.row_dimensions[idx].height=38 if idx==1 else 26
    ws.append(['허가월','조회(건)','수량 확인(건)','미확인(건)','승인량(t)'])
    months={}
    for r in rows:
        key=(r.get('permitDate') or '')[:7]
        months.setdefault(key if re.fullmatch(r'20\d\d-(?:0[1-9]|1[0-2])',key) else '월 미확인',[]).append(r)
    for m,group in [*sorted(months.items()),('합계',rows)]:
        count=sum(r.get('permitG') is not None for r in group)
        total=sum_known(group,'permitG')
        ws.append([m,len(group),count,len(group)-count,Decimal(total)/1000000 if total is not None else '—'])
    for i in range(4,ws.max_row+1):
        ws.row_dimensions[i].height=28
        for c in ws[i]:
            c.font=Font(name='맑은 고딕',bold=i in (4,ws.max_row),size=11,color='FFFFFF' if i==4 else '173653')
            c.fill=PatternFill('solid',fgColor='234B71' if i==4 else 'DCEFEB' if i==ws.max_row else 'F0F5FB' if i%2==0 else 'FFFFFF')
            c.alignment=Alignment(horizontal='center' if i==4 or c.column==1 else 'right',vertical='center',indent=int(i!=4 and c.column!=1),shrink_to_fit=True)
            if i>4 and c.column>1:c.number_format='#,##0.00' if c.column==5 else '#,##0'
    ws.freeze_panes='B5'
    ws.sheet_view.showGridLines=False
    ws.print_title_rows='1:4'
    ws.print_area=ws.dimensions
    ws.page_setup.paperSize=ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage=True
    ws.page_setup.fitToWidth=1
    ws.page_setup.fitToHeight=0
    ws.oddFooter.center.text='&P / &N'


def pdf(path,q):
    """같은 필터의 원장과 PDF를 사용한다. 판정 보류 수량은 미기재로 표시한다."""
    from . import export_pdf
    data=snapshot()
    mode=q.get('tab') or 'permits'
    rows=filtered(data,q)
    scope=q.get('scope')
    approval=scope=='approval'
    criteria=['허가일 2026년 이후' if approval else
              {'open':'잔량 있음','matched':'계산 가능','excess':'허가량 초과','pending':'연결 확인 필요'}.get(scope,'전체')]
    criteria.extend([str(q.get(k) or '').strip()[:75] for k in ('company','q')])
    criteria.append(_dates(rows,mode))
    def metric(label,items,key):
        val=sum_known(items,key)
        return (label,tons(val)+' t' if val is not None else '—')
    metrics=[('조회 내역',f'{len(rows):,}건')]
    if approval:
        count=sum(r.get('permitG') is not None for r in rows)
        metrics.extend([('수량 확인',f'{count:,}건'),('수량 미확인',f'{len(rows)-count:,}건'),metric('수집 승인량',rows,'permitG')])
        title='수집 승인 내역'
        headers=['허가일','허가번호','수집자','소재지','승인량(t)']
        widths=[14,23,18,56,14]
        keys=['permitDate','permitNo','collector','site','permitG']
        note='허가원장 중 원문과 연결된 내역입니다. 단위나 수량이 불명확한 자료는 합산하지 않습니다. 승인량은 공장 계근 실적과 별도입니다.'
    elif mode=='permits':
        paired=[r for r in rows if valid(r)]
        metrics.extend([metric('허가량',paired,'permitG'),metric('연결 발급량',paired,'issuedG'),metric('허가 잔량',paired,'remainingG')])
        title='허가별 증명 잔량'
        headers=['허가일','허가번호','수집자','소재지','허가량(t)','발급량(t)','잔량(t)']
        widths=[14,20,14,39,13,13,13]
        keys=['permitDate','permitNo','collector','site','permitG','issuedG','remainingG']
        note=f'집계는 허가 및 발급량이 연결되고 잔량이 음수가 아닌 {len(paired):,}건 기준입니다. 음수는 발급량 초과, —는 자료 확인이 필요한 건입니다.'
    else:
        linked=sum(bool(r.get('matched')) for r in rows)
        metrics.extend([metric('발급량',rows,'qtyG'),('허가 연결',f'{linked:,}건')])
        title='증명 발급 내역' if mode=='issued' else '별도 발급 내역'
        headers=['발급일','증명서 번호','업체','소재지','발급량(t)','연결 허가번호']
        widths=[14,25,16,37,13,21]
        keys=['issueDate','certNo','company','site','qtyG','permitNo']
        note='증명서 발급일 기준입니다. 별도 발급 내역은 자체 발급과 구분해 집계합니다.'
    def cell(r,k):
        value=r.get(k)
        if k=='company' and not value:value=r.get('collector')
        if value is None or value=='':return '수량 미확인' if approval and k=='permitG' else '—'
        if k.endswith('G'):
            if 0<abs(value)<5000:return '<0.01' if value>0 else '>-0.01'
            return value/1000000
        return value
    report=dict(title=title,criteria=' · '.join(v for v in criteria if v),headers=headers,
                widths=widths,metrics=metrics,rows=[[cell(r,k) for k in keys] for r in rows],note=note)
    export_pdf.pdf(path,report)
