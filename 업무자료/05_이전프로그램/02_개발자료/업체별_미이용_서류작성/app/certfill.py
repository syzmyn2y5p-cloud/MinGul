"""Fill a chosen supplier's eight-sheet certificate workbook using its actual layout."""
from __future__ import annotations
import io
import math
import re
import struct
from decimal import Decimal
from tempfile import TemporaryFile
from zipfile import ZipFile
from copy import copy
from datetime import date, datetime
from pathlib import Path
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.comments import Comment
from openpyxl.drawing.image import Image as XLImage
from openpyxl.worksheet.pagebreak import Break
from openpyxl.utils import get_column_letter as col
from openpyxl.utils.cell import range_boundaries, coordinate_from_string, column_index_from_string
from PIL import Image, ImageOps
from lxml import etree

TABS=['발급신청서','공급계약서','원목생산업','제재업','세금계산서','사진대지','계측증명서','거래처']
def validate(names):
    if len(names)!=8 or any(tag not in n.replace(' ','') for n,tag in zip(names,TABS)):
        raise ValueError('선택한 파일은 업체별 증명 발급신청 샘플의 8개 시트 구성과 일치하지 않습니다.')
def txt(value):return '' if value is None else str(value).strip()
def num(value):
    if value is None or str(value).strip()=='':return None
    try: n=float(str(value).replace(',','').strip())
    except (ValueError,TypeError):return None
    return n if math.isfinite(n) and n>=0 else None
def korean_date(v):
    if isinstance(v,(datetime,date)):return v.strftime('%Y년 %m월 %d일')
    s=txt(v);m=re.fullmatch(r'(\d{4})[-.](\d{1,2})[-.](\d{1,2})\.?',s)
    return f'{m[1]}년 {int(m[2])}월 {int(m[3])}일' if m else s
def rgb(book,index):
    c=book.colour_map.get(index)
    return ('FF' + ''.join(f'{x:02X}' for x in c)) if c and len(c)==3 else None
def _styles(book):
    lines=[None,'thin','medium','dashed','dotted','thick','double','hair','mediumDashed','dashDot','mediumDashDot','dashDotDot','mediumDashDotDot','slantDashDot']
    pats=[None,'solid','mediumGray','darkGray','lightGray','darkHorizontal','darkVertical','darkDown','darkUp','darkGrid','darkTrellis','lightHorizontal','lightVertical','lightDown','lightUp','lightGrid','lightTrellis','gray125','gray0625']
    horiz=[None,'left','center','right','fill','justify','centerContinuous','distributed']
    vert=['top','center','bottom','justify','distributed']
    styles=[]
    for xf in book.xf_list:
        f=book.font_list[xf.font_index];bd=xf.border;bg=xf.background;al=xf.alignment
        font=Font(name=f.name,size=f.height/20 if f.height else 11,bold=bool(f.bold or f.weight>=700),italic=bool(f.italic),strike=bool(f.struck_out),underline={1:'single',2:'double',33:'singleAccounting',34:'doubleAccounting'}.get(f.underline_type),color=rgb(book,f.colour_index),charset=f.character_set,family=f.family if f.family<=5 else None,vertAlign={1:'superscript',2:'subscript'}.get(f.escapement))
        sides={sn:Side(style=lines[style] if style<len(lines) else None,color=rgb(book,getattr(bd,sn+'_colour_index'))) for sn in ('left','right','top','bottom') for style in [getattr(bd,sn+'_line_style')]}
        fc=rgb(book,bg.pattern_colour_index) or 'FF000000';bc=rgb(book,bg.background_colour_index) or 'FFFFFFFF'
        fill=PatternFill(patternType=pats[bg.fill_pattern] if bg.fill_pattern<len(pats) else None,fgColor=fc,bgColor=bc)
        align=Alignment(horizontal=horiz[al.hor_align],vertical=vert[min(4,al.vert_align)],textRotation=al.rotation if 0<=al.rotation<=180 or al.rotation==255 else 0,wrapText=bool(al.text_wrapped),shrinkToFit=bool(al.shrink_to_fit),indent=al.indent_level)
        nf=book.format_map.get(xf.format_key);styles.append((font,Border(**sides),fill,align,nf.format_str if nf else 'General'))
    return styles
def _page_biff(book,sheet,idx):
    pos=book._sh_abs_posn[idx];mem=book.mem
    while pos+4<=len(mem):
        code,n=struct.unpack_from('<HH',mem,pos);p=pos+4;pos=p+n
        if code in (0x26,0x27,0x28,0x29) and n==8:
            setattr(sheet.page_margins,{0x26:'left',0x27:'right',0x28:'top',0x29:'bottom'}[code],struct.unpack_from('<d',mem,p)[0])
        elif code in (0x83,0x84) and n==2:
            setattr(sheet.print_options,'horizontalCentered' if code==0x83 else 'verticalCentered',bool(struct.unpack_from('<H',mem,p)[0]))
        elif code==0x00A1 and n>=34:
            paper,scale,first,wide,tall,flags=struct.unpack_from('<6H',mem,p)
            sheet.page_setup.paperSize=paper or 9;sheet.page_setup.scale=scale;sheet.page_setup.fitToWidth=wide;sheet.page_setup.fitToHeight=tall
            sheet.page_setup.orientation='portrait' if flags&2 else 'landscape'
            sheet.page_margins.header,sheet.page_margins.footer=struct.unpack_from('<dd',mem,p+16)
        elif code==0x81 and n>=2:
            sheet.sheet_properties.pageSetUpPr.fitToPage=bool(struct.unpack_from('<H',mem,p)[0]&256)
        elif code==10:break
    for defined in book.name_obj_list:
        if defined.name=='Print_Area' and defined.scope==idx and defined.result:
            area=defined.result.text.rsplit('!',1)[-1]
            if re.fullmatch(r'\$?[A-Z]+\$?\d+:\$?[A-Z]+\$?\d+',area):sheet.print_area=area
def _read_xls(path,only=None,target=None):
    import xlrd
    book=xlrd.open_workbook(str(path),on_demand=True,formatting_info=True,logfile=io.StringIO())
    if only is None:validate(book.sheet_names())
    wb=target if target is not None else Workbook()
    if target is None:wb.remove(wb.active)
    styles=_styles(book);out=[];cache={}
    try:
        for idx,title in enumerate(book.sheet_names()):
            if only is not None and title!=only:continue
            src=book.sheet_by_index(idx)
            ws=wb.create_sheet(src.name);raw={};out.append(raw)
            ws.sheet_view.showGridLines=bool(src.show_grid_lines)
            ws.sheet_format.defaultRowHeight=src.default_row_height/20;ws.sheet_format.defaultColWidth=src.defcolwidth or 8.43
            for i,ci in src.colinfo_map.items():
                cd=ws.column_dimensions[col(i+1)];cd.width=max(0,ci.width/256);cd.hidden=bool(ci.hidden);cd.outlineLevel=ci.outline_level
            for i,ri in src.rowinfo_map.items():
                rd=ws.row_dimensions[i+1];rd.height=ri.height/20;rd.hidden=bool(ri.hidden);rd.outlineLevel=ri.outline_level
            for ri in range(src.nrows):
                for ci,cs in enumerate(src.row(ri)):
                    if cs.ctype==0:continue
                    o=ws.cell(ri+1,ci+1)
                    if cs.xf_index not in cache:
                        o.font,o.border,o.fill,o.alignment,o.number_format=styles[cs.xf_index]
                        cache[cs.xf_index]=copy(o._style)
                    else:o._style=copy(cache[cs.xf_index])
                    if cs.ctype not in (0,6):raw[o.coordinate]=cs.value
            for r0,r1,c0,c1 in src.merged_cells:
                ws.merge_cells(start_row=r0+1,end_row=r1,start_column=c0+1,end_column=c1)
            ws.sheet_state='visible' if not src.visibility else 'hidden'
            _page_biff(book,ws,idx)
    finally:book.release_resources()
    return wb,out
def _read_xlsx(path,only=None,target=None):
    # Start with the selected sheet layouts; copy no prior values, media or external links.
    src=load_workbook(path,data_only=False,keep_links=False)
    if only is None:validate(src.sheetnames)
    wb=target if target is not None else Workbook()
    if target is None:wb.remove(wb.active)
    raws=[]
    for s in src:
        if only is not None and s.title!=only:continue
        w=wb.create_sheet(s.title);raw={};raws.append(raw)
        w.sheet_view.showGridLines=s.sheet_view.showGridLines;w.sheet_state=s.sheet_state
        w.sheet_format=copy(s.sheet_format);w.page_setup=copy(s.page_setup);w.page_setup.id=None
        w.sheet_properties.pageSetUpPr=copy(s.sheet_properties.pageSetUpPr)
        w.page_margins=copy(s.page_margins);w.print_options=copy(s.print_options)
        area=str(s.print_area or '').rsplit('!',1)[-1]
        if re.fullmatch(r'\$?[A-Z]+\$?\d+:\$?[A-Z]+\$?\d+',area):w.print_area=area
        for key,dim in s.column_dimensions.items():
            cd=w.column_dimensions[key];cd.width=dim.width;cd.hidden=dim.hidden;cd.min=dim.min;cd.max=dim.max;cd.outlineLevel=dim.outlineLevel
        for i,dim in s.row_dimensions.items():
            rd=w.row_dimensions[i];rd.height=dim.height;rd.hidden=dim.hidden;rd.outlineLevel=dim.outlineLevel
        for cc in s._cells.values():
            if cc.__class__.__name__=='MergedCell':continue
            o=w[cc.coordinate];o.font=copy(cc.font);o.border=copy(cc.border);o.fill=copy(cc.fill);o.alignment=copy(cc.alignment);o.number_format=cc.number_format
            if cc.data_type!='f' and cc.value is not None:raw[cc.coordinate]=cc.value
        for merged in s.merged_cells.ranges:w.merge_cells(str(merged))
    src.close();return wb,raws

# Only static captions at predetermined form locations may be reused as text.
FIRST="A1 A2 A4 K4 A5 C5 F5 I5 A6 B6 G6 B7 A8 B8 B9 G9 B10 B11 B12 B15 G15 B16 G16 B17 D17 H17 A19 B19 G19 B20 B21 D21 F21 F22 H22 J22 B24 D24 H24 J24 A26 D26 H26 A27 D30 A32 B32 K32"
CONTRACT="A1 B4 F4 G4 H4 B7 B9 A11 B13 B14 B15 B16 B18 C18 B19 B20 B21 B22 B23 B24 B25 B26 B27 B28 B29 B30 B31 A33 B35 E35 J35 E36 E37 E38 B39 E39 J39 E40 E41 E42 B43 E43 J43 E44 E45 E46 O1 O2 O3 O4 O5 O6 O7"
def addr_offset(addr,delta):
    c,r=coordinate_from_string(addr);return f'{c}{r+delta}'
def put(ws,addr,v):
    if v is None or v=='':return
    cell=ws[addr]
    if cell.__class__.__name__=='MergedCell':
        raise ValueError('선택한 샘플의 병합 셀 위치가 확인된 구조와 다릅니다. 위치 '+ws.title+'!'+addr)
    cell.value=v
    if isinstance(v,str):cell.data_type='s'
def formula(ws,addr,expr,value,cache):
    ws[addr]=expr
    cache[addr]=str(value)
def static(ws,raw,addresses):
    for a in addresses:
        v=raw.get(a)
        if isinstance(v,str) and not re.search(r'(?:\d{3}[- ]?\d{3,4}[- ]?\d{4}|\d{3}-\d{2}-\d{5}|@|https?://)',v) and not v.startswith('='):put(ws,a,v)
def _area(ws):
    area=str(ws.print_area or '').rsplit('!',1)[-1]
    return range_boundaries(area) if area else (1,1,ws.max_column,ws.max_row)
def _format_main(w,d,offset,raw,warnings):
    def at(a):return addr_offset(a,offset) if int(re.search(r'\d+',a).group())>=5 else a
    def value(k):return txt(d.get(k))
    def quantity(k):return num(d.get(k))
    def add(a,v):put(w,at(a),v)
    stat=[at(a) for a in FIRST.split() if not(offset and a in ('A5','C5','F5','I5'))]
    static(w,raw,stat)
    for a,k in {'I6':'certPhone','D7':'certAddress','D8':'harvestAuthority','D9':'harvestNo','D10':'holder','D11':'site','D15':'workType','I15':'species','D19':'permitNo','D25':'supplyCompany','H25':'supplyRepresentative','J25':'supplyPhone'}.items():add(a,value(k))
    company=value('certApplicant');rep=value('certRepresentative')
    compact=lambda s: re.sub(r'\s+', '',s)
    person=(rep+' ('+company+')') if company and rep and compact(rep) not in compact(company) else company or rep
    add('D6',person);add('A29','신청인  '+person+'    (서명 또는 인)')
    # I9/I19 are printed date cells. Literal text avoids date serial locale errors.
    add('I9',korean_date(d.get('harvestDate')));add('I19',korean_date(d.get('permitDate')))
    purposes=[['수확','수종갱신','산지개발'],['숲가꾸기','산림병해충 방제','도시숲·생활숲·가로수'],['산불 피해목','풍해·수해·설해 피해목','기타']]
    norm=lambda v:re.sub(r'[\sㆍ·]','',v)
    for i,g in enumerate(purposes,12):add('D'+str(i),'   '.join(('[√] ' if norm(x)==norm(value('purpose')) else '[ ] ')+x for x in g))
    area=quantity('collectAreaM2')
    unit=txt(raw.get(at('B16'))).lower()
    if area is not None and 'ha' in unit:area/=10000
    elif area is not None and not any(x in unit for x in ['㎡','m2','m²']):area=None;warnings.append('증명신청서 면적 단위를 확인할 수 없어 수집면적을 비워 두었습니다.')
    add('D16',area)
    for a,k in [('I16','treeCount'),('D18','logVolume'),('H18','permitPlannedTotal'),('D23','actualVolume'),('F23','actualTotal'),('H23','actualCon'),('J23','actualBroad'),('F26','pelletT'),('J26','chipT')]:add(a,quantity(k))
    if value('actualFrom'):add('D20',value('actualFrom')+'  ~')
    if value('actualTo'):add('H20',value('actualTo'))
    add('A28',korean_date(d.get('certDate')));add('A30',re.sub(r'\s*귀하$','',value('authority')));add('D30','귀하')
    # Sheet names, row order, merged areas and off-form helper labels are copied.
    static(w,raw,['M3','N3','R3','T3','V3','N4','O4','P4','R4','T4','U4','M5','R5','T5','M6','R6','T6','R7','T7','R8','T8','M9','M12','M13'])
    for a,k in [('S3','permitPlannedTotal'),('S4','permitNo'),('S5','permitDate'),('S6','actualFrom'),('S7','actualTo'),('U3','purpose'),('U5','actualCon'),('U6','actualBroad'),('U7','site'),('U8','collectAreaM2')]:put(w,a,d.get(k))
    # Helper cells are outside the printed face. Preserve the distinction between
    # a permit's planned quantity and this application's weighed quantity.
    if raw.get('N3') and raw.get('N4'):
        put(w,'N5',quantity('permitPlannedTotal'))
    if raw.get('V3'):
        put(w,'V5',quantity('actualTotal'))

def _contract(ws,raw,d,cache):
    # This is the editable, unsigned standard agreement in the chosen sample.
    # Actual signed exhibits are displayed separately with their own dates and parties.
    static(ws,raw,CONTRACT.split())
    def q(k):return num(d.get(k))
    title=txt(raw.get('A1') or '미이용 산림바이오매스 공급계약서')
    title=re.sub(r'\s*\((?:대조용 · 원본 별첨|작성용 · 체결본 미첨부)\)\s*$','',title)
    put(ws,'A1',title)
    ws['A1'].comment=Comment('선택한 샘플의 작성용 계약서입니다. 실제 체결된 계약의 서명과 날짜는 이번 신청의 첨부 원본에서 확인하세요.','양식 안내')
    profile=d.get('_sampleProfile') or {}
    cells={'B5':'site','H5':'supplyCompany','C19':'permitNo','F35':'collectorCompany',
           'F36':'collectorReg','F37':'collectorAddress','F38':'collectorRep','F39':'supplyCompany',
           'F40':'supplyReg','F41':'supplyAddress','F42':'supplyRepresentative',
           'F43':'distributorCompany','F44':'distributorReg','F45':'distributorAddress','F46':'distributorRep'}
    alternate={'F39':'supplyContractCompany','F42':'supplyContractRepresentative'}
    for cell,field in cells.items():
        value=d.get(field)
        record=profile.get(field,{})
        # The contract and cover may print a different spacing/abbreviation of the same name.
        if value and record.get('value')==value:
            record=profile.get(alternate.get(cell),record)
            value=record.get('value',value)
            ws[cell].comment=Comment(str(record.get('file',''))+' · '+str(record.get('loc','')),'양식 원본')
        put(ws,cell,value)
    # The historical contract date belongs to the attached executed document.
    # This freshly populated form has no independent signature or execution date.
    area=q('collectAreaM2')
    if area is not None:
        hectares=Decimal(str(area))/10000
        put(ws,'F5',float(hectares));formula(ws,'F7','=SUM(F5:F6)',hectares,cache)
    amount=q('permitPlannedTotal')
    if amount is not None:
        put(ws,'G5',amount);formula(ws,'G7','=SUM(G5:G6)',amount,cache)

def _cols_width(ws,low,high):
    total=0
    for i in range(low,high+1):
        dims=next((v for k,v in ws.column_dimensions.items() if (v.min or column_index_from_string(k))<=i<=(v.max or column_index_from_string(k))),None)
        total+=max(12,7*(dims.width if dims and dims.width else ws.sheet_format.defaultColWidth or 8.43)+5)
    return total

def _reduced_pil(pic):
    pic=ImageOps.exif_transpose(pic)
    if pic.mode in ('RGBA','LA') or 'transparency' in pic.info:
        rgba=pic.convert('RGBA');bg=Image.new('RGB',rgba.size,'white');bg.paste(rgba,mask=rgba.getchannel('A'));pic=bg
    else:pic=pic.convert('RGB')
    pic.thumbnail((1300,1650));bio=io.BytesIO();pic.save(bio,'JPEG',quality=86,optimize=True);bio.seek(0);return bio
def _pages(file):
    suffix=file.suffix.lower()
    if suffix=='.pdf':
        import pypdfium2 as pf
        doc=pf.PdfDocument(str(file))
        try:
            for page_idx in range(len(doc)):
                page=doc[page_idx]
                try:
                    w,h=page.get_size();bitmap=page.render(scale=min(1.85,1650/max(1.,w,h)))
                    try:yield _reduced_pil(bitmap.to_pil())
                    finally:bitmap.close()
                finally:page.close()
        finally:doc.close()
    elif suffix in ('.jpg','.jpeg','.png','.bmp','.webp','.tif','.tiff'):
        with Image.open(file) as pic:
            # Drone JPEG/MPOs commonly include a second preview of the same
            # shot. Its MP entry explicitly identifies it as a thumbnail.
            mp=(pic._getmp() or {}).get(45058,[]) if pic.format=='MPO' else []
            for i in range(getattr(pic,'n_frames',1)):
                if i and i<len(mp) and 'Thumbnail' in str(mp[i].get('Attribute',{}).get('MPType','')):continue
                pic.seek(i);yield _reduced_pil(pic)
def _add_img(ws,box,blob):
    c1,r1,c2,r2=box;img=XLImage(blob);w=_cols_width(ws,c1,c2)-5
    h=sum((ws.row_dimensions[i].height or ws.sheet_format.defaultRowHeight or 16.5)*96/72 for i in range(r1,r2+1))-5
    ratio=min(w/img.width,h/img.height);img.width=max(1,img.width*ratio);img.height=max(1,img.height*ratio)
    ws.add_image(img,f'{col(c1)}{r1}')
def _attachment_tab(a):
    from certmedia import role
    return role(a)

def _weigh(w,raw,d,notes,cache):
    static(w,raw,['A1']+[col(i)+'2' for i in range(1,16)])
    footer=next((int(re.search(r'\d+',a)[0]) for a,v in raw.items() if isinstance(v,str) and '계량내역합계' in v.replace(' ','') and a.startswith('F')),None)
    if not footer:return
    for row in range(footer,footer+5):
        for letter in 'BCDEFGHIJ':
            addr=f'{letter}{row}';v=raw.get(addr)
            if v in ('계량내역 합계','총계','침엽수','활엽수','톤','총 차량대수','수집기간'):static(w,raw,[addr])
    rows=d.get('weighRows') or []
    if not isinstance(rows,list) or not rows:return
    if len(rows)>footer-3:
        extra=len(rows)-(footer-3)
        if footer+extra+20>1048576:raise ValueError('계측 행 수가 Excel 시트 한도를 초과합니다.')
        c0,r0,c1,r1=_area(w);suffix=[copy(rng) for rng in w.merged_cells.ranges if rng.min_row>=footer]
        if any(rng.min_row<footer<=rng.max_row for rng in w.merged_cells.ranges):raise ValueError('계측증명서 합계 앞의 병합 구조를 확인하세요.')
        for rng in suffix:w.unmerge_cells(str(rng))
        w.insert_rows(footer,extra)
        for ix in sorted((i for i in w.row_dimensions if i>=footer),reverse=True):
            dim=w.row_dimensions[ix];del w.row_dimensions[ix];dim.index=ix+extra;w.row_dimensions[ix+extra]=dim
        for rng in suffix:rng.shift(row_shift=extra);w.merge_cells(str(rng))
        for ix in range(footer,footer+extra):
            w.row_dimensions[ix].height=w.row_dimensions[footer-1].height
            for c in range(1,16):w.cell(ix,c)._style=copy(w.cell(footer-1,c)._style)
        for br in w.row_breaks.brk:
            if br.id>=footer:br.id+=extra
        w.print_area=f'{col(c0)}{r0}:{col(c1)}{r1+extra}';w.print_title_rows='1:2'
        w.sheet_properties.pageSetUpPr.fitToPage=True;w.page_setup.fitToWidth=1;w.page_setup.fitToHeight=0
        notes.append(f'계측 원행 {len(rows)}건을 모두 담기 위해 계측증명서에 {extra}행을 추가했습니다.')
        footer+=extra
    keys=['group','date','workCode','vehicle','firstTime','secondTime','firstWeightKg','secondWeightKg','deductKg','netKg','site','supplier','major','middle','product']
    for j,row in enumerate(rows):
        if not isinstance(row,dict):continue
        vals=[row.get(k) for k in keys]
        if not vals[0]:vals[0]=j+1
        for i in [6,7,8,9]:vals[i]=num(vals[i])
        if j< footer-3:
            for i,v in enumerate(vals,1):put(w,f'{col(i)}{j+3}',v)
            note=' · '.join(filter(None,[txt(row.get('sourceFile')),txt(row.get('location')),('전표 '+txt(row['weighNo'])) if row.get('weighNo') else '']))
            if note:w.cell(j+3,1).comment=Comment(note,'원본 자료')
    if len(rows)<=footer-3 and all(isinstance(r,dict) and num(r.get('netKg')) is not None for r in rows):
        kg=sum(Decimal(str(num(r['netKg']))) for r in rows)
        formula(w,f'D{footer+1}',f'=SUM(J3:J{footer-1})',kg,cache)
        formula(w,f'I{footer+1}',f'=SUM(J3:J{footer-1})/1000',kg/1000,cache)
        put(w,f'D{footer+2}',len(rows))
        put(w,f'D{footer+3}',d.get('actualFrom'))
        put(w,f'G{footer+3}',d.get('actualTo'))
    for k,off in [('actualCon',1),('actualBroad',2)]:put(w,f'G{footer+off}',num(d.get(k)))

def fill(template:Path,out:Path,data:dict,attachments:list[dict])->list[str]:
    template=Path(template);out=Path(out)
    if out.suffix.lower()!='.xlsx':raise ValueError('업체별 원본 샘플의 출력 확장자는 .xlsx입니다.')
    if template.resolve()==out.resolve():raise ValueError('원본과 다른 출력 파일을 지정하세요.')
    if template.suffix.lower()=='.xls':wb,raws=_read_xls(template)
    elif template.suffix.lower()=='.xlsx':wb,raws=_read_xlsx(template)
    else:raise ValueError('업체별 원본 Excel 샘플(.xls 또는 .xlsx)을 선택하세요.')
    warnings=[];w=wb.worksheets;f=raws[0];contract_cache={};weigh_cache={}
    if '접수번호' in txt(f.get('A5')).replace(' ','') and txt(f.get('A6'))=='신청자':offset=0
    elif txt(f.get('A5'))=='신청자':offset=-1
    else:raise ValueError('증명서 신청 샘플의 표 머리와 입력 행을 확인할 수 없습니다.')
    from cert_current import choose,add_ledger,transfer,contract_conflicts,adopt_contract_roles
    chosen=choose(attachments,data,warnings)
    adopted=adopt_contract_roles(chosen,data,warnings)
    if adopted:
        data['_adoptedContractRoles']=adopted
        data={**data,**{k:r['value'] for k,r in adopted.items()}}
    data=add_ledger(chosen,data,warnings)
    _format_main(w[0],data,offset,f,warnings)
    _contract(w[1],raws[1],data,contract_cache)
    for a in attachments:
        if a.get('referenceReason') or a.get('attachmentHold') or a.get('container'):continue
        label=txt(a.get('name',''))
        if not re.search(r'공급\s*(?:계약|약정)',label):continue
        warnings.append(label+' · 체결된 당사자·약정·날인은 이번 첨부 계약 원본에서 확인하세요. 작성용 계약서에는 지정 샘플의 당사자와 조문을 적용했습니다.')
    if not chosen and (evidence:=data.get('_contractEvidenceValues')):
        contract_conflicts(w[1],{k:(k,v) for k,v in evidence.items()},'이번 첨부 계약',warnings)

    # Source documents themselves accompany the package. Print only evidence for this case.
    static(w[4],raws[4],['A2','A6','E6','F6','A7','B7'])
    if not data.get('_automatic') or any(_attachment_tab(a)[0]==4 for a in attachments):
        put(w[4],'B6',data.get('certApplicant'))
    static(w[5],raws[5],['A2','A4','E4','F4','A5','B5','A7','E7','F7','A8','B8','A10','E10','F10','A11','B11'])
    if not data.get('_automatic'):
        for a in ('B4','B7','B10'):put(w[5],a,data.get('site'))
    _weigh(w[6],raws[6],data,warnings,weigh_cache)
    w[7].title='7.첨부목록'
    w[7].sheet_state='visible' if attachments else 'hidden'
    transfer(wb,chosen,data,offset,warnings)
    from certmedia import place
    place(wb,data,attachments,warnings)
    wb.calculation.fullCalcOnLoad=True;wb.calculation.forceFullCalc=True
    wb.properties.creator='에코에너지원';wb.properties.title='미이용 산림바이오매스 증명서 발급신청 서류'
    caches={k:v for k,v in [('xl/worksheets/sheet2.xml',contract_cache),('xl/worksheets/sheet7.xml',weigh_cache)] if v}
    if not caches:
        wb.save(out)
    else:
        # Excel recalculates on edit; previews and data-only readers also need
        # the verified initial values of the four simple formulas we create.
        with TemporaryFile() as initial:
            wb.save(initial)
            with ZipFile(initial) as original,ZipFile(out,'w') as final:
                for item in original.infolist():
                    content=original.read(item)
                    if item.filename in caches:
                        tree=etree.fromstring(content);ns={'x':tree.nsmap[None]}
                        for coord,value in caches[item.filename].items():
                            cell=tree.find(f'.//x:c[@r="{coord}"]/x:v',ns)
                            if cell is None:raise ValueError('계측·계약 합계 수식의 캐시를 확인하세요. '+coord)
                            cell.text=value
                        content=etree.tostring(tree,encoding='utf-8')
                    final.writestr(item,content)
    return warnings
