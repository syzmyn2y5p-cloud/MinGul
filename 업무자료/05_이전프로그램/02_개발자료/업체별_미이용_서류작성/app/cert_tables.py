"""Insert Excel evidence as editable rows and columns in this application's workbook."""
import re
from collections import defaultdict
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string, get_column_letter
from openpyxl.worksheet.pagebreak import Break

def _printed_values(rows):
    for r in rows:
        for addr,value in r.get('cells',{}).items():
            try:letter,_=coordinate_from_string(addr)
            except ValueError:continue
            yield r['row'],column_index_from_string(letter),value

def _has_full_ledger(name,rows,trips):
    """Skip a second copy only for the complete standard 15-column CAS export."""
    from collections import Counter
    from decimal import Decimal, InvalidOperation
    from weigh import cas_header
    expected=[r for r in trips if name==r.get('sourceFile') or any(i.get('file')==name for i in r.get('sourceRows',[]))]
    if not expected:return False
    from cert_current import WEIGH_KEYS
    def identity(values):
        # Each of the form's fourteen case columns must survive intact in its output row.
        parts=[]
        for i,v in enumerate(values[1:15],1):
            v=str(v if v is not None else '').strip()
            parts.append(Decimal(v.replace(',','') or '0') if i in (6,7,8,9) else v)
        return tuple(parts)
    parsed=[];heading=False
    try:
        for r in rows:
            n=r['row'];values=[r['cells'].get(get_column_letter(c)+str(n),'') for c in range(1,16)]
            if not heading:
                if cas_header(values):heading=True
                else:return False
            elif re.fullmatch(r'\d+(?:\.\d+)?',values[0]):parsed.append(identity(values))
            else:return False
        return heading and Counter(parsed)==Counter(identity([t.get(k) for k in WEIGH_KEYS]) for t in expected)
    except (ValueError,InvalidOperation):
        return False


def _source_title(book,base):
    clean=re.sub(r'[\\/*?:\[\]]','_',str(base)).strip(" '") or '자료'
    stem='첨부표_'+clean[:20];name=stem;no=2
    while name in book.sheetnames:
        name=f'{stem}_{no}';no+=1
    return name

def _cell_value(cell,text,rec,addr):
    from datetime import datetime,time
    kind=rec.get('typed_cells',{}).get(addr)
    raw=str(text)
    if kind=='number':
        raw=rec.get('raw_numbers',{}).get(addr,raw)
        cell.value=float(raw) if ('.' in raw or 'e' in raw.lower()) else int(raw)
    elif kind=='bool':
        cell.value=raw.strip().lower() in ('true','1')
    elif kind=='date':
        try:cell.value=datetime.fromisoformat(raw) if '-' in raw else time.fromisoformat(raw)
        except ValueError:cell.value=raw
    else:
        cell.value=raw;cell.data_type='s'
    fmt=rec.get('number_formats',{}).get(addr)
    if fmt:cell.number_format=fmt


def attach(book,item,records,trips,link):
    grouped=defaultdict(list);notes=[]
    for r in records:
        if r.get('warning'):notes.append(str(r.get('loc',''))+' · '+r['warning'])
        if r.get('sheet') and r.get('cells'):grouped[r['sheet']].append(r)
    placements=[]
    for title,rows in grouped.items():
        if re.search(r'거래처(목록|대장)?$|업체(주소록|대장)|과거자료|이전차수|예시|샘플',title):
            notes.append(title+' · 공통 주소록·참고 시트로 원본에서 열람');continue
        extra_columns=None
        if _has_full_ledger(item['name'],rows,trips):
            ws=book.worksheets[6]
            placements.append((ws.title,'A3',len(rows)-1,'계근 본표'))
            extras=sorted({col for _,col,_ in _printed_values(rows) if col>15})
            if not extras:continue
            # Only columns outside the printed A:O ledger go to a supplement. Column A
            # links each of those records to its trip number; no gross or net weight repeats.
            extra_columns={col:i+2 for i,col in enumerate(extras)}
            extra_columns[1]=1
        # Tables keep the spreadsheet's column positions and data types, and skip empty decorative rows.
        dest=book.create_sheet(_source_title(book,'계근 부가항목' if extra_columns else title));widths=defaultdict(lambda:8)
        caption=dest.cell(1,1,item['name']+' · '+title);caption.data_type='s'
        caption.font=Font(name='맑은 고딕',bold=True,color='584739',size=11)
        if link:caption.hyperlink=link
        col_count=1;at=1
        for rec in rows:
            at+=1;longest=1
            for srcrow,col,value in _printed_values([rec]):
                source_col=col
                if extra_columns is not None:
                    if col not in extra_columns:continue
                    col=extra_columns[col]
                    if at==2 and col==1:value='계근 순번'
                pos=dest.cell(at,col);_cell_value(pos,value,rec,get_column_letter(source_col)+str(srcrow))
                pos.font=Font(name='맑은 고딕',size=10,bold=at==2)
                if at==2:pos.fill=PatternFill('solid',fgColor='EEE9E4')
                pos.alignment=Alignment(vertical='center',wrap_text=True)
                w=sum(2 if ord(c)>255 else 1 for c in str(value))
                widths[col]=max(widths[col],min(38,w+2))
                longest=max(longest,(w+34)//35,len(str(value).splitlines()))
                col_count=max(col_count,col)
            dest.row_dimensions[at].height=min(400,16*longest+4)
            if at>2 and (at-1)%26==0 and rec is not rows[-1]:
                dest.row_breaks.append(Break(id=at))
        if col_count>1:dest.merge_cells(start_row=1,start_column=1,end_row=1,end_column=col_count)
        for i,w in widths.items():dest.column_dimensions[get_column_letter(i)].width=w
        dest.row_dimensions[1].height=25
        dest.freeze_panes='A3';dest.sheet_view.showGridLines=False
        dest.print_area=f'A1:{get_column_letter(col_count)}{at}';dest.print_title_rows='1:2'
        dest.page_setup.orientation='landscape' if col_count>=7 else 'portrait'
        dest.page_setup.paperSize=dest.PAPERSIZE_A4;dest.sheet_properties.pageSetUpPr.fitToPage=True
        dest.page_setup.fitToWidth=1;dest.page_setup.fitToHeight=1
        placements.append((dest.title,'A2',len(rows),'원문 표'))
    return placements,notes
