"""성적서 비교 엑셀. 원문 값과 단순평균의 집계 대상을 따로 보존한다."""
import io
import math
import re
import unicodedata
import zipfile
from collections import defaultdict
from decimal import Decimal
from functools import lru_cache
from openpyxl import Workbook
from openpyxl.chart import BarChart,Reference
from openpyxl.chart.series import SeriesLabel
from openpyxl.chart.data_source import NumData,NumVal,AxDataSource,StrRef,StrData,StrVal
from openpyxl.styles import Alignment,Border,Font,PatternFill,Side
from openpyxl.utils import get_column_letter as col
from openpyxl.worksheet.page import PageMargins
from openpyxl.worksheet.hyperlink import Hyperlink
from openpyxl.worksheet.properties import PageSetupProperties
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

_NAVY='1A304B'
_TEAL='116056'
_BLUE='255981'
_CLAY='854718'
_GRAY='495E72'
_INK='193149'
_WHITE='FFFFFF'
_NUM='#,##0;[Red]-#,##0;0'
_METRICS=['저위발열량','수분','회분','내구성','미세분','겉보기밀도','고위발열량','염소','황','질소','길이','지름']
_KINDS=['사후검사','성분검사','사전검사','규격검사']
_LABS=['대덕분석기술연구원','인터텍','한국SGS']


def origin(r):
    name=str(r.get('origin') or '').strip().upper()
    if name in {'KOREA','SOUTH KOREA','REPUBLIC OF KOREA','대한민국','한국','국내산'}:return '국내산'
    if name in {'베트남','VIET NAM','VIETNAM','태국','THAILAND','MALAYSIA','말레이시아','인도네시아','INDONESIA','수입산'}:return '수입산'
    return '미확인'


def _classification(r,name,value):
    if r.get('status')!='확인':return r.get('status') or '보류'
    if name in (r.get('omitAvg') or ()):return '시료 중복·보류'
    if type(value) not in (int,float) or not math.isfinite(value):return '문자·검출한계'
    if not r.get('month'):return '월 미확인'
    return '포함'


def _key(r,name):
    return (r.get('company') or '미지정',r.get('month') or '',r.get('lab') or '미확인',
            r.get('kind') or '미확인',r.get('purpose') or r.get('kind') or '미기재',r.get('basis') or '미기재',
            origin(r),name,(r.get('units') or {}).get(name) or '미기재',
            (r.get('bases') or {}).get(name) or '미기재')


def _number(x):
    return type(x) in (int,float) and math.isfinite(x)


def _text(x):
    return ILLEGAL_CHARACTERS_RE.sub('',str(x if x is not None else '')).replace('\r','')


@lru_cache(maxsize=3500)
def _span(s):
    return sum(2.2 if unicodedata.east_asian_width(c) in 'WFA' else 1.08 for c in s)


class _Book:
    def __init__(self,data):
        self.wb=Workbook()
        self.wb.remove(self.wb.active)
        self.wb.properties.creator='에코에너지원'
        self.wb.properties.title='펠릿 시험성적서 비교'
        self.wb.calculation.calcMode='auto'
        self.wb.calculation.fullCalcOnLoad=True
        self.wb.calculation.iterate=False
        self.styles={}
        self.cache=defaultdict(dict)
        self.widths={}
        filters=data.get('filters') or {}
        self.period=' · '.join(str(filters[k])+{'year':'년','month':'월'}.get(k,'') for k in ('year','month','company','lab','kind','origin') if filters.get(k))
        self.period=('발급월 · ' if filters.get('by')=='issued' else '')+(self.period or '전체 기간')
        self.asof=_text(data.get('updated'))[:10]

    def cell(self,ws,i,j,value,*,color=_INK,bg=_WHITE,size=10,bold=False,align='center',fmt='General',formula=None,line=True):
        cell=ws.cell(i,j)
        if formula is not None:
            cell.value=formula
            self.cache[ws.title][cell.coordinate]=str(value)
        elif _number(value):
            cell.value=value
        elif value is not None:
            cell.value=_text(value)
            cell.data_type='s'
        key=(color,bg,size,bold,align,fmt,line)
        style=self.styles.get(key)
        if style is None:
            cell.font=Font(name='맑은 고딕',size=size,bold=bold,color=color)
            cell.alignment=Alignment(horizontal=align,vertical='center',wrap_text=fmt=='General',
                                     indent=int(align!='center'))
            cell.fill=PatternFill('solid',fgColor=bg)
            cell.border=Border(bottom=Side(style='thin',color='D8E2E9')) if line else Border()
            cell.number_format=fmt
            self.styles[key]=cell._style
        else:
            cell._style=style
        return cell

    def caption(self,ws,i,start,end,text,**style):
        if start!=end:ws.merge_cells(start_row=i,start_column=start,end_row=i,end_column=end)
        return self.cell(ws,i,start,text,align='left',line=False,**style)

    def tab(self,name,heading,note,headers,widths,freeze='D6',accent=_TEAL,large=True):
        assert len(headers)==len(widths)
        ws=self.wb.create_sheet(name)
        ws.sheet_properties.pageSetUpPr=PageSetupProperties(fitToPage=True)
        ws.sheet_properties.tabColor=accent
        ws.sheet_view.showGridLines=False
        ws.sheet_view.zoomScale=90
        ws.sheet_format.defaultRowHeight=20
        ws.column_dimensions['A'].width=2.0
        self.widths[name]=widths
        end=len(headers)+1
        for j,w in enumerate(widths,2):ws.column_dimensions[col(j)].width=w
        self.caption(ws,2,2,end,heading+'     |     '+self.period,bg=_NAVY,color=_WHITE,size=15,bold=True)
        self.cell(ws,3,2,name,color=accent,bold=True,line=False)
        self.caption(ws,3,3,end,note,color=_GRAY)
        ws.row_dimensions[2].height=34
        ws.row_dimensions[3].height=34
        ws.row_dimensions[4].height=6
        for j,h in enumerate(headers,2):
            self.cell(ws,5,j,h,bold=True,color=_WHITE,bg=accent)
        ws.row_dimensions[5].height=35
        ws.freeze_panes=freeze
        ws.print_title_rows='2:5'
        ws.page_setup.orientation='landscape'
        ws.page_setup.paperSize=ws.PAPERSIZE_A3 if large else ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth=1
        ws.page_setup.fitToHeight=0
        ws.print_options.horizontalCentered=True
        ws.page_margins=PageMargins(left=.32,right=.32,top=.46,bottom=.52,header=.21,footer=.23)
        ws.oddFooter.left.text='에코에너지원   |   '+name
        ws.oddFooter.center.text='&P / &N'
        ws.oddFooter.right.text='자료 확인  '+self.asof if self.asof else ''
        return ws

    def row(self,ws,i,values,*,left=(),bold=(),blue=(),warn=(),ints=(),calc=None,links=None):
        widths=self.widths[ws.title]
        assert len(values)==len(widths),(ws.title,len(values))
        height=1
        for j,(x,w) in enumerate(zip(values,widths),2):
            numeric=_number(x)
            fill=('EFF5FB' if i%2==0 else 'F7FAFD') if j in blue else ('F5F8FA' if i%2==0 else _WHITE)
            fg=_BLUE if j in blue or (links and j in links) else _INK
            if j in warn:fg=_CLAY;fill='FFF2E3'
            if not numeric:
                height=max(height,sum(max(1,math.ceil(_span(line)/max(1,w-3))) for line in _text(x).split('\n')))
            cell=self.cell(ws,i,j,x,color=fg,bg=fill,bold=j in bold,
                           align='right' if numeric else 'left' if j in left else 'center',
                           fmt=('#,##0' if j in ints else _NUM) if numeric else 'General',
                           formula=(calc or {}).get(j))
            if links and j in links:
                cell.hyperlink=Hyperlink(ref=cell.coordinate,location=links[j],display=_text(x))
        ws.row_dimensions[i].height=min(403,max(22,6+16*height))

    def finish(self,ws,last,*,filter_rows=True):
        right=col(1+len(self.widths[ws.title]))
        if filter_rows and last>5:ws.auto_filter.ref=f'B5:{right}{last}'
        ws.print_area=f'B2:{right}{max(5,last)}'

    def dump(self):
        # Keep real formulas and preload their independently calculated values for readers without Excel.
        buf=io.BytesIO()
        self.wb.save(buf)
        buf.seek(0)
        out=io.BytesIO()
        parts={f'xl/worksheets/sheet{i}.xml':self.cache[n] for i,n in enumerate(self.wb.sheetnames,1) if n in self.cache}
        with zipfile.ZipFile(buf) as src,zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as target:
            for info in src.infolist():
                data=src.read(info)
                if info.filename in parts:
                    cached=parts[info.filename]
                    seen=set()
                    def replace(m):
                        ref=m[2].decode('ascii')
                        if ref not in cached:return m[0]
                        seen.add(ref)
                        return m[1]+cached[ref].encode('ascii')+b'</v>'
                    data=re.sub(rb'(<c r="([A-Z]+\d+)"[^>]*><f>[^<]*</f><v>)</v>',replace,data)
                    if seen!=set(cached):
                        raise ValueError('성적서의 집계 수식을 저장하지 못했습니다.')
                target.writestr(info,data)
        return out.getvalue()



def _count(rows):
    return len({(r.get('lab',''),r.get('no') or r.get('id') or r.get('filename')) for r in rows})


def _summary(book,rows,names):
    ws=book.tab('회사별 현황','펠릿 시험성적서 현황',
          '발급기관·성적서 번호별 1건입니다. 거래처는 발급처·의뢰사와 다를 수 있으며 보관 경로와 계약을 참고합니다. 사후검사와 성분검사를 구분했습니다.',
          ['거래처','확인 합계','대덕분석','인터텍','한국SGS','사후검사','성분검사','사전검사','규격검사','기타 검사','보류·초안'],
          [23,14,13,13,13,13,13,13,13,13,14],freeze='C6',accent=_BLUE,large=False)
    for i,name in enumerate([*names,'전체'],6):
        chosen=rows if name=='전체' else [r for r in rows if r.get('company')==name]
        ok=[r for r in chosen if r.get('status')=='확인']
        counts=[_count(ok)]
        counts.extend(_count(r for r in ok if r.get('lab')==lab) for lab in _LABS)
        counts.extend(_count(r for r in ok if r.get('kind')==kind) for kind in _KINDS)
        counts.append(_count(r for r in ok if r.get('kind') not in _KINDS))
        counts.append(_count(r for r in chosen if r.get('status')!='확인'))
        values=[name,*counts]
        book.row(ws,i,values,bold=(2,3),blue=(3,),ints=range(3,13),warn=(12,) if counts[-1] else ())
        if name=='전체':
            for j,x in enumerate(values,2):
                book.cell(ws,i,j,x,align='center' if j==2 else 'right',bg='D9ECEA',color=_TEAL,
                          bold=True,fmt='#,##0' if j>2 else 'General')
            ws.row_dimensions[i].height=25
    last=6+len(names)
    book.caption(ws,last+1,2,12,'기준월은 발급월·채취월·입고월 등을 구분합니다. 미지정은 납품처를 확인할 수 없는 문서입니다. 숫자 0은 조회 범위에서 확인된 성적서가 없다는 뜻입니다.',color=_GRAY)
    ws.row_dimensions[last+1].height=33
    if len(names)>1 and any(r.get('status')=='확인' for r in rows):
        chart=BarChart()
        chart.type='bar'
        chart.grouping='clustered'
        chart.title='회사별 시험성적서 수 (건)'
        chart.height=9.0 if len(names)<=10 else 10.5
        chart.width=24.7
        chart.y_axis.scaling.min=0
        chart.y_axis.numFmt='0'
        chart.y_axis.majorUnit=max(1,math.ceil(max(ws.cell(i,3).value for i in range(6,last))/6))
        chart.x_axis.tickLblPos='low'
        chart.legend.position='r'
        chart.add_data(Reference(ws,min_col=4,max_col=6,min_row=5,max_row=last-1),titles_from_data=True)
        chart.gapWidth=60
        for j,(series,color) in enumerate(zip(chart.series,('275E8B','198377','B25D32')),4):
            vals=[ws.cell(i,j).value for i in range(6,last)]
            series.val.numRef.numCache=NumData(formatCode='0',ptCount=len(vals),pt=[NumVal(idx=n,v=v) for n,v in enumerate(vals)])
            series.cat=AxDataSource(strRef=StrRef(f=f"'회사별 현황'!$B$6:$B${last-1}",
                    strCache=StrData(ptCount=len(names),pt=[StrVal(idx=n,v=v) for n,v in enumerate(names)])))
            series.tx=SeriesLabel(v=ws.cell(5,j).value)
            series.graphicalProperties.solidFill=color
            series.graphicalProperties.line.noFill=True
        ws.add_chart(chart,f'B{last+2}')
        last+=16 if len(names)<=10 else 19
    else:last+=1
    book.caption(ws,last+1,2,12,'정수로 반올림해 작은 값은 0으로 보일 수 있습니다. 계산과 판정은 원래 수치 기준입니다. 자료 번호로 원본 위치를 확인하세요.',color=_TEAL,bold=True)
    ws.row_dimensions[last+1].height=32
    book.finish(ws,last+1,filter_rows=False)
    ws.page_setup.fitToHeight=1


_MAIN=(
    ('저위발열량','kcal/kg','인수'),('수분','%','인수'),('회분','%','건조'),
    ('내구성','%','인수'),('미세분','%','인수'),('겉보기밀도','kg/m³','인수'),
)


def _highlights(book,keys,groups,groupids):
    """Keep the six common measures side by side, without pooling labs or sample bases."""
    chosen=defaultdict(dict)
    for key in keys:
        if key[7:] in _MAIN:
            chosen[key[:7]][key[7:]]=key
    if not chosen:return
    ws=book.tab('주요 성적','월별 주요 시험 결과',
        '회분은 건조 기준, 나머지는 인수 기준입니다. 평균에 쓸 수 있는 수치가 없으면 빈칸으로 둡니다. 항목별 표본 수와 다른 측정 기준은 월별 비교에서 확인하세요.',
        ['회사','기준월','시험기관','검사 종류','검사 용도','월 기준','산지 구분']+[f'{m} ({u})' for m,u,_ in _MAIN],
        [20,14,20,15,15,16,14,20,14,14,15,15,20],freeze='D6',accent=_TEAL)
    ids="'월별 비교'!$N$6:$N$"+str(len(keys)+5)
    means="'월별 비교'!$M$6:$M$"+str(len(keys)+5)
    for i,(scope,lookup) in enumerate(chosen.items(),6):
        values=list(scope)
        calc={}
        for j,metric in enumerate(_MAIN,9):
            if metric not in lookup:
                values.append(None)
                continue
            key=lookup[metric]
            vals=groups[key]
            values.append(float(sum(Decimal(str(x)) for x in vals)/len(vals)))
            calc[j]=f'=INDEX({means},MATCH("{groupids[key]}",{ids},0))'
        book.row(ws,i,values,bold=(9,),blue=(9,),calc=calc)
    book.finish(ws,len(chosen)+5)


def _group_order(key):
    name,month,lab,kind,purpose,basis,region,field,unit,standard=key
    rank=_METRICS.index(field) if field in _METRICS else len(_METRICS)
    month=int(month.replace('-','')) if re.fullmatch(r'\d{4}-\d{2}',month) else -1
    return (-month,rank,field,unit,standard,name,lab,kind,purpose,basis,region)


def _monthly(book,keys,groups,valid_last):
    ws=book.tab('월별 비교','회사별 월별 펠릿 측정값',
        '회사, 시험기관, 검사·용도, 월 기준, 산지 구분, 항목, 단위와 측정 기준이 같은 수치의 산술평균입니다. 수치가 없는 항목은 측정 내역에서 확인하세요.',
        ['회사','기준월','시험기관','검사 종류','검사 용도','월 기준','산지 구분','측정 항목','단위','측정 기준','측정 수','평균','묶음 번호'],
        [21,14,20,15,15,15,15,30,13,15,12,16,15],freeze='D6',accent=_TEAL)
    if keys:
        gid=f"'측정 내역'!$M$6:$M${valid_last}"
        values=f"'측정 내역'!$J$6:$J${valid_last}"
        for i,key in enumerate(keys,6):
            vals=groups[key]
            n=len(vals)
            avg=sum((Decimal(str(value)) for value in vals),Decimal(0))/n
            # Cached numbers allow local previews. Filtering or sorting does not change group identity.
            calc={12:f'=COUNTIF({gid},$N{i})',13:f'=IF(L{i}=0,"",AVERAGEIF({gid},$N{i},{values}))'}
            book.row(ws,i,[*key,n,float(avg),f'G{i-5:05d}'],ints=(12,),blue=(13,),bold=(13,),left=(9,),calc=calc)
        book.finish(ws,len(keys)+5)
    else:
        book.caption(ws,6,2,14,'선택한 자료에서 평균을 계산할 수 있는 수치가 없습니다.',color=_CLAY)
        book.finish(ws,6,filter_rows=False)


def _sources(book,rows):
    ws=book.tab('성적서','시험성적서와 의뢰 내역','같은 성적서라도 시료가 다르면 각각 표시합니다. 자료 번호로 원본 위치를 확인할 수 있습니다.',
        ['자료 번호','회사','기준월','월 기준','발급일','시험기관','성적서 번호','검사 종류','검사 용도','산지 구분','원문 산지','의뢰·공급사','시료','계약','상태'],
        [14,21,13,17,16,24,24,15,15,13,16,25,29,24,13],freeze='E6',accent=_BLUE)
    src=book.tab('원본 위치','성적서 원본과 판독 근거',
        '원본 경로에는 압축파일 안의 경로가 포함될 수 있습니다. SHA-256은 파일 내용으로 계산한 식별값입니다.',
        ['자료 번호','성적서 번호','쪽','원문 참고','파일명','저장 위치','SHA-256'],
        [14,24,10,42,40,66,40],freeze='D6',accent=_GRAY)
    for i,r in enumerate(rows,6):
        ident=f'R{i-5:04d}'
        path=r.get('path','')
        doc=r.get('no') or '번호 미확인'
        values=[ident,r.get('company'),r.get('month'),r.get('basis'),r.get('date'),r.get('lab'),doc,
                r.get('kind'),r.get('purpose'),origin(r),r.get('origin'),r.get('supplier'),r.get('sample'),
                r.get('contract'),r.get('status')]
        book.row(ws,i,values,left=(13,14,15),bold=(2,8),warn=(16,) if r.get('status')!='확인' else (),
                 links={2:f"'원본 위치'!B{i}"})
        book.row(src,i,[ident,doc,r.get('page'),r.get('note'),r.get('filename') or path.split('/')[-1],path,
                          r.get('id') or r.get('sha256')],left=(5,6,7,8),bold=(2,),links={2:f"'성적서'!B{i}"})
    book.finish(ws,5+len(rows))
    book.finish(src,5+len(rows))


def _readings(book,measurements,groupids):
    ws=book.tab('측정 내역','항목별 측정 내역',
        '원래 정밀도로 저장하고 정수로 표시합니다. 불검출·부등호·보류·동일 시료 중복 항목은 그대로 보여 주고 평균에서 제외합니다. 같은 묶음 번호로 평균의 구성 자료를 찾을 수 있습니다.',
        ['자료 번호','회사','기준월','시험기관','성적서 번호','측정 항목','단위','측정 기준','측정값','평균 반영','검사 종류','묶음 번호','산지 구분'],
        [14,20,14,20,23,32,15,15,18,20,16,16,15],freeze='E6',accent='3D5270')
    for j,(i,r,key,value,status) in enumerate(measurements,6):
        name,month,lab,kind,purpose,basis,region,field,unit,standard=key
        groupid=groupids.get(key) if status=='포함' else None
        if value is None:value='미기재'
        if type(value) is float and not math.isfinite(value):value='판독 보류'
        book.row(ws,j,[f'R{i-5:04d}',name,month,lab,r.get('no'),field,unit,standard,value,status,kind,groupid,region],
                 left=(7,),bold=(10,),blue=(10,),warn=(11,) if status!='포함' else (),
                 links={2:f"'성적서'!B{i}"})
    book.finish(ws,5+len(measurements))


def xlsx(data):
    """Build a read-only snapshot of the selected data. No local source or external link is opened."""
    rows=list(data.get('rows') or [])
    if not rows:raise ValueError('선택한 범위에 성적서가 없습니다.')
    names=list(dict.fromkeys((data.get('companies') or [])+[r.get('company') or '미지정' for r in rows]))
    if (data.get('filters') or {}).get('company'):
        names=[data['filters']['company']]
    book=_Book(data)
    groups=defaultdict(list)
    measurements=[]
    for i,r in enumerate(rows,6):
        for name,value in (r.get('values') or {}).items():
            status=_classification(r,name,value)
            key=_key(r,name)
            measurements.append((i,r,key,value,status))
            if status=='포함':
                groups[key].append(value)
    keys=sorted(groups,key=_group_order)
    groupids={key:f'G{i:05d}' for i,key in enumerate(keys,1)}
    _summary(book,rows,names)
    _highlights(book,keys,groups,groupids)
    _monthly(book,keys,groups,5+len(measurements))
    _readings(book,measurements,groupids)
    _sources(book,rows)
    from .limits30 import compare
    conditions=[(i,r,c) for i,r in enumerate(rows,6) for c in compare(r)]
    if conditions:
        ws=book.tab('기재 하한','남동발전 시료별 원문 기재 하한',
            '2026년 인터텍 내구성·회융점·분쇄 입도와 한국SGS 내구성만 비교합니다. 표시는 정수로 반올림하며 차이와 판정은 원값 기준입니다. 부등호는 차이 계산에서 제외합니다. 계약 정산은 별도입니다.',
            ['성적서 번호','기준월','기관','계약','항목','단위','실측','기재 하한','차이 (%p, ℃)','비교','파일 쪽'],[24,14,14,11,25,9,13,14,17,15,10],freeze='D6',accent='925026')
        for j,(i,r,c) in enumerate(conditions,6):
            name,unit,value,limit,diff,status,page=c
            book.row(ws,j,[r['no'],r['month'],r['lab'],r['contract'].split('-')[-1],name,unit,value,limit,float(diff) if diff is not None else '—',status,page],
                     left=(2,6),bold=(2,11),warn=(10,11) if status=='하한 미만' else (),ints=(12,),
                     calc={10:f'=ROUND(H{j}-I{j},2)'} if diff is not None else None,links={2:f"'성적서'!B{i}"})
        book.finish(ws,5+len(conditions))
    if data.get('pending'):
        ws=book.tab('원문 확인','전체 폴더의 추가 확인 대상','회사·연도 필터를 적용하지 않은 후보 파일입니다. 성적서 건수와 측정값 집계에는 들어가지 않습니다.',
                    ['번호','파일명','확인 사유','SHA-256'],[12,78,52,45],freeze='C6',accent='815434')
        for i,p in enumerate(data['pending'],6):
            book.row(ws,i,[i-5,p.get('filename'),p.get('reason'),p.get('id')],left=(3,4,5),ints=(2,))
        book.finish(ws,5+len(data['pending']))
    return book.dump()

