"""Local evidence extraction. Keep the page, sheet row or original paragraph locator."""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import re
import struct
import subprocess
import tempfile
import threading
import zipfile
import zlib
from pathlib import Path
from decimal import Decimal
from xml.etree import ElementTree as ET

MAX_FILE = 200 * 1024 * 1024
MAX_ZIP_ITEM = 80 * 1024 * 1024
MAX_XML = 170 * 1024 * 1024
MAX_RECORDS = 30000
MAX_TEXT = 4_000_000
MAX_PDF_PAGES = 200
MAX_OCR_PAGES = 50
MAX_COL = 240
_PDF_LOCK = threading.RLock()

def warning(loc, message):
    return {'loc':loc, 'text':'', 'warning':message}

def record(loc, text, **fields):
    return {'loc':loc,'text':text,**fields}

def _clean(s):
    return ''.join(c if c in '\n\r\t' or ord(c)>=32 and not 0xd800<=ord(c)<=0xdfff else ' ' for c in s).replace('\r\n','\n').replace('\r','\n').strip()

def _string(v):
    if v is None: return ''
    if isinstance(v,dt.datetime):
        return v.date().isoformat() if v.time()==dt.time() else v.isoformat(sep=' ')
    if isinstance(v,(dt.date,dt.time)): return v.isoformat()
    if isinstance(v,float) and v.is_integer(): return str(int(v))
    if isinstance(v,float):return format(Decimal(format(v,'.15g')),'f')
    return _clean(str(v))[:30000]

def _column(n):
    col=''
    while n:
        n,r=divmod(n-1,26)
        col=chr(65+r)+col
    return col

def _table_line(sheet,number,values,cached=()):
    while values and not values[-1]: values.pop()
    if not values:return None
    cells={_column(i)+str(number):v for i,v in enumerate(values,1) if v}
    line=record(f'{sheet}!A{number}:{_column(len(values))}{number}', '\t'.join(values), sheet=sheet, row=number, cells=cells)
    if cached:line['formula_cells']=list(cached)
    return line

def _decode(data):
    if data.startswith((b'\xff\xfe',b'\xfe\xff')):return data.decode('utf-16')
    for enc in ('utf-8-sig','cp949'):
        try: return data.decode(enc)
        except UnicodeDecodeError:pass
    raise ValueError('텍스트 인코딩을 확인하세요. UTF-8 또는 CP949로 저장한 파일이 필요합니다.')

def _flat(path):
    text=_decode(path.read_bytes())
    if path.suffix.lower() in ('.csv','.tsv'):
        sep='\t' if path.suffix.lower()=='.tsv' else ','
        try:sep=csv.Sniffer().sniff(text[:6000],delimiters=',;\t').delimiter
        except csv.Error:pass
        for i,row in enumerate(csv.reader(io.StringIO(text),delimiter=sep),1):
            value=_table_line('CSV',i,[_string(x) for x in row[:MAX_COL]])
            if value: yield value
            if len(row)>MAX_COL:yield warning('CSV','240열을 초과한 열은 읽지 않았습니다.')
    else:
        lines=text.splitlines()
        for i in range(0,len(lines),35):
            value='\n'.join(lines[i:i+35]);value=_clean(value)
            if value:yield record(f'줄 {i+1}–{min(i+35,len(lines))}',value)

def _safe_zip(z):
    if sum(i.file_size for i in z.infolist())>MAX_XML or len(z.infolist())>10000:
        raise ValueError('압축 해제 후 자료 크기가 커서 분할본을 선택해야 합니다.')
    if any(i.flag_bits&1 for i in z.infolist()):raise ValueError('암호화된 원본입니다. 암호를 해제한 사본을 사용하세요.')

def _zipxml(z,name):
    if z.getinfo(name).file_size>MAX_ZIP_ITEM:raise ValueError('문서 구성 파일이 너무 큽니다. 시트 또는 쪽을 나누세요.')
    return ET.fromstring(z.read(name))

def _hidden_ledger(name):
    # Named delivery source tabs are often hidden under the printable certificate.
    # A shared directory or an earlier batch is not this filing's movement ledger.
    return bool(re.search(r'계근|계량|계측|계중',name) and not re.search(r'이전|과거|샘플|견본|참조|예시|백업|이력|전차수',name))


def _physical_rows(ws):
    """Visit stored Excel rows, including rows beyond a stale sheet dimension, without allocating empty rectangles."""
    from openpyxl.worksheet._reader import WorkSheetParser
    with ws._get_source() as src:
        parser=WorkSheetParser(src,ws._shared_strings,data_only=ws.parent.data_only,epoch=ws.parent.epoch,
                               date_formats=ws.parent._date_formats,timedelta_formats=ws.parent._timedelta_formats)
        yield from parser.parse()


def _xlsx(path):
    from openpyxl import load_workbook
    with zipfile.ZipFile(path) as z:_safe_zip(z)
    a=b=None;empty_forms=[];has_values=False
    try:
        a=load_workbook(path,read_only=True,data_only=False,keep_links=False)
        b=load_workbook(path,read_only=True,data_only=True,keep_links=False)
        for ws in a:
            if ws.sheet_state!='visible' and not _hidden_ledger(ws.title):
                yield warning(ws.title,'숨김 참고 시트는 신청에 사용하지 않았습니다.')
                continue
            cs=b[ws.title];nform=0;has_rows=False
            for (r,row),(cache_row,crow) in zip(_physical_rows(ws),_physical_rows(cs)):
                if r!=cache_row:raise ValueError('계산값과 행 위치가 일치하지 않습니다.')
                cells={};cached=[];summary_formulas={};raw_numbers={};number_formats={};typed={}
                for x,y in zip(row,crow):
                    coln=x['column'];addr=_column(coln)+str(r);typ=x['data_type']
                    if typ=='f':
                        nform+=1;v=None if y['data_type']=='e' else y['value']
                        if v is not None:cached.append(addr)
                        if isinstance(x['value'],str) and re.match(r'^=\s*(?:SUM|SUBTOTAL)\s*\(',x['value'],re.I):
                            summary_formulas[addr]=x['value']
                    else:v=None if typ=='e' else x['value']
                    if v is None or v=='':continue
                    cells[addr]=_string(v)
                    if isinstance(v,bool):typed[addr]='bool'
                    elif isinstance(v,(int,float)):typed[addr]='number'
                    elif isinstance(v,(dt.datetime,dt.date,dt.time)):typed[addr]='date'
                    if isinstance(v,float) and Decimal(str(v))!=Decimal(cells[addr]):raw_numbers[addr]=str(v)
                    if x.get('style_id') and isinstance(v,(int,float)) and not isinstance(v,bool):
                        from openpyxl.cell.read_only import ReadOnlyCell
                        fmt=ReadOnlyCell(ws,**x).number_format
                        if fmt not in (None,'General'):number_formats[addr]=fmt
                if cells:
                    has_rows=True;has_values=True
                    lastcol=max(int(x['column']) for x in row if _column(x['column'])+str(r) in cells)
                    # A sparsely populated far-right cell retains its true coordinate in cells.
                    if lastcol<=MAX_COL:line='\t'.join(cells.get(_column(col)+str(r),'') for col in range(1,lastcol+1))
                    else:line='\t'.join(cells.values())
                    out=record(f'{ws.title}!A{r}:{_column(lastcol)}{r}',line,sheet=ws.title,row=r,cells=cells)
                    out['typed_cells']=typed
                    if cached:out['formula_cells']=cached
                    if summary_formulas:out['formula_sources']=summary_formulas
                    if raw_numbers:out['raw_numbers']=raw_numbers
                    if number_formats:out['number_formats']=number_formats
                    yield out
                elif summary_formulas:
                    yield record(f'{ws.title}!{r}행 합계식','',sheet=ws.title,row=r,cells={},formula_sources=summary_formulas)
            if nform:yield warning(ws.title,'수식은 실행하지 않았습니다. 계산 셀은 파일에 저장된 결과가 있을 때만 읽었습니다.')
            if not has_rows and re.search('신청서|허가증|신고서|수량조사서',ws.title):
                empty_forms.append((ws.title,ws._worksheet_path))
        if empty_forms and not has_values:
            yield from _scanned_form_sheets(path,empty_forms)
    finally:
        if a:a.close()
        if b:b.close()

def _scanned_form_sheets(path,sheets):
    """Some actual collection applications contain a full-page picture and no cell text."""
    from PIL import Image,ImageOps
    import posixpath
    def linked(z,part,kind):
        rel_path=posixpath.join(posixpath.dirname(part),'_rels',posixpath.basename(part)+'.rels')
        if rel_path not in z.namelist():return []
        result=[]
        for r in _zipxml(z,rel_path):
            if r.get('TargetMode')=='External' or not str(r.get('Type','')).endswith('/'+kind):continue
            dest=r.get('Target','')
            name=posixpath.normpath(dest.lstrip('/') if dest.startswith('/') else posixpath.join(posixpath.dirname(part),dest))
            if name.startswith('xl/') and name in z.namelist():result.append(name)
        return result
    with zipfile.ZipFile(path) as z,tempfile.TemporaryDirectory(prefix='eco-sheet-') as temp:
        folder=Path(temp);pages=[]
        for sheet,part in sheets[:12]:
            loc=sheet+' · 셀 대신 삽입된 스캔'
            seen=set()
            for drawing in linked(z,part.lstrip('/'),'drawing'):
                for name in linked(z,drawing,'image'):
                    if name in seen or len(pages)>=12:continue
                    seen.add(name)
                    if z.getinfo(name).file_size>MAX_ZIP_ITEM:continue
                    if Path(name).suffix.lower() not in ('.png','.jpg','.jpeg','.tif','.tiff','.bmp'):continue
                    with Image.open(io.BytesIO(z.read(name))) as im:
                        if min(im.size)<500 or im.width*im.height>90000000:continue
                        pic=ImageOps.exif_transpose(im);pic.thumbnail((3200,3200))
                        file=f'{len(pages)+1:03}.png';pic.convert('RGB').save(folder/file)
                    pages.append((file,loc))
            yield warning(loc,'이 시트는 셀 수치가 없는 그림 양식입니다. OCR 후보는 다른 원본의 동일 값과 대조합니다.')
        if pages:yield from _ocr_records(folder,pages)

def _xls(path):
    import xlrd
    book=xlrd.open_workbook(str(path),on_demand=True,formatting_info=True,logfile=io.StringIO())
    try:
        for i,name in enumerate(book.sheet_names()):
            ws=book.sheet_by_index(i)
            if getattr(ws,'visibility',0) and not _hidden_ledger(name):
                yield warning(name,'숨김 시트는 현재 현장 입력의 근거에서 제외했습니다.')
                book.unload_sheet(i);continue
            for r in range(ws.nrows):
                vals=[];raw_numbers={};typed={};formats={}
                for c in range(ws.row_len(r)):
                    cell=ws.cell(r,c);v=cell.value
                    if cell.ctype==xlrd.XL_CELL_DATE:
                        try:v=xlrd.xldate_as_datetime(v,book.datemode)
                        except (TypeError,ValueError,OverflowError):pass
                    if cell.ctype in (xlrd.XL_CELL_ERROR,xlrd.XL_CELL_BLANK,xlrd.XL_CELL_EMPTY):v=''
                    addr=_column(c+1)+str(r+1)
                    if cell.ctype==xlrd.XL_CELL_NUMBER:typed[addr]='number'
                    elif cell.ctype==xlrd.XL_CELL_BOOLEAN:typed[addr]='bool'
                    elif cell.ctype==xlrd.XL_CELL_DATE:typed[addr]='date'
                    if addr in typed:
                        xf=book.xf_list[ws.cell_xf_index(r,c)];fmt=book.format_map.get(xf.format_key)
                        if fmt:formats[addr]=fmt.format_str
                    vals.append(_string(v))
                    if isinstance(v,float) and Decimal(str(v))!=Decimal(vals[-1]):raw_numbers[_column(c+1)+str(r+1)]=str(v)
                out=_table_line(name,r+1,vals)
                if out:
                    out['typed_cells']=typed
                    if formats:out['number_formats']=formats
                    if raw_numbers:out['raw_numbers']=raw_numbers
                    yield out
            book.unload_sheet(i)
        yield warning('통합문서','구형 XLS는 저장된 셀 값을 읽었습니다. 수식 여부와 최종 수치는 원본에서 확인하세요.')
    finally:book.release_resources()

def _tag(e):return e.tag.rsplit('}',1)[-1]
def _paragraph(e):
    parts=[]
    def visit(t):
        tag=_tag(t)
        if tag in ('tbl','tr','tc','del'):return
        if tag=='t':parts.append(t.text or '');return
        if tag in ('tab','tabChar'):parts.append('\t');return
        if tag in ('br','lineBreak','cr'):parts.append('\n');return
        for child in t:visit(child)
    visit(e);return _clean(''.join(parts))

def _office_xml(z,name,title):
    root=_zipxml(z,name);npara=0;ntbl=0;buf=[]
    def flush():
        if buf:
            a,b=buf[0][0],buf[-1][0]
            out=record(f'{title}·문단 {a}–{b}','\n'.join(s for _,s in buf))
            buf.clear();return [out]
        return []
    def walk(e):
        nonlocal npara,ntbl
        tag=_tag(e)
        if tag=='tbl':
            yield from flush();ntbl+=1;ident=ntbl
            rows=[c for c in e if _tag(c)=='tr']
            for i,r in enumerate(rows,1):
                vals=[]
                for cell in r:
                    if _tag(cell)!='tc':continue
                    vals.append(' '.join(t for p in cell.iter() if _tag(p)=='p' and (t:=_paragraph(p))))
                if any(vals):yield record(f'{title}·표 {ident}·{i}행','\t'.join(vals),table=ident,row=i)
            return
        if tag=='p':
            npara+=1;s=_paragraph(e)
            if s:buf.append((npara,s))
            if len(buf)>=20:yield from flush()
            def nested(t):
                for k in t:
                    if _tag(k)=='tbl':yield from walk(k)
                    else:yield from nested(k)
            yield from nested(e);return
        for c in e:yield from walk(c)
    yield from walk(root);yield from flush()

def _office(path):
    with zipfile.ZipFile(path) as z:
        _safe_zip(z)
        if path.suffix.lower()=='.docx':names=['word/document.xml']
        else:names=sorted((n for n in z.namelist() if re.fullmatch(r'Contents/section\d+\.xml',n)),key=lambda s:int(re.search(r'(\d+)\.xml',s)[1]))
        if not names:raise ValueError('한글 문서 본문 XML을 찾지 못했습니다.')
        for i,n in enumerate(names,1):yield from _office_xml(z,n,f'본문 {i}')

def _hwp_text(data):
    parts=[];start=i=0
    while i+1<len(data):
        code=data[i]|data[i+1]<<8
        if code>=32:i+=2;continue
        if i>start:parts.append(data[start:i].decode('utf-16-le',errors='replace'))
        if code==9:parts.append('\t')
        elif code in (10,13):parts.append('\n')
        elif code in (30,31):parts.append(' ')
        if code in (1,2,3,4,5,6,7,8,9,11,12,14,15,16,17,18,19,20,21,22,23):i+=16
        else:i+=2
        start=i
    if start<len(data):parts.append(data[start:].decode('utf-16-le',errors='replace'))
    return _clean(''.join(parts))

def _hwp_part(raw,sec):
    # HWP 5 table control -> table specification -> cell paragraph-list headers.
    tables=[];cursor=0;num=0;serial=0;buf=[]
    def paras():
        if not buf:return []
        a,b=buf[0][0],buf[-1][0]
        result=record(f'본문 {sec+1}·문단 {a}–{b}','\n'.join(t for _,t in buf))
        buf.clear()
        return [result]
    def table_rows(table):
        for y,row in sorted(table['rows'].items()):
            values=['']*(max(row,default=-1)+1)
            for col,contents in row.items():values[col]=' '.join(contents)
            if any(values):
                yield record(f"본문 {sec+1}·표 {table['id']}·{y+1}행",'\t'.join(values),table=table['id'],row=y+1)
    while cursor+4<=len(raw):
        h=struct.unpack_from('<I',raw,cursor)[0];cursor+=4
        tag=h&1023;level=(h>>10)&1023;size=h>>20
        if size==4095:
            if cursor+4>len(raw):raise ValueError('HWP 본문 레코드가 손상됐습니다.')
            size=struct.unpack_from('<I',raw,cursor)[0];cursor+=4
        if cursor+size>len(raw):raise ValueError('HWP 본문 길이가 맞지 않습니다.')
        v=raw[cursor:cursor+size];cursor+=size
        while tables and level<=tables[-1]['level']:yield from table_rows(tables.pop())
        if tag==71 and v[:4]==b' lbt':
            yield from paras();serial+=1
            tables.append({'level':level,'id':serial,'rows':{},'dims':None,'cell':None})
            continue
        t=tables[-1] if tables else None
        if t and level==t['level']+1 and tag==77 and size>=8:
            nr,nc=struct.unpack_from('<HH',v,4)
            if 0<nr<=10000 and 0<nc<=MAX_COL:t['dims']=nr,nc
        if t and level==t['level']+1 and tag==72:
            t['cell']=None
            if t['dims'] and size>=16:
                x,y,spanx,spany=struct.unpack_from('<4H',v,8)
                nr,nc=t['dims']
                if x<nc and y<nr and 0<spanx<=nc-x and 0<spany<=nr-y:
                    t['cell']=t['rows'].setdefault(y,{}).setdefault(x,[])
        if tag!=67:continue
        num+=1;txt=_hwp_text(v)
        if not txt:continue
        if t and t['cell'] is not None and level>t['level']+1:t['cell'].append(txt)
        else:
            buf.append((num,txt))
            if len(buf)>=35:yield from paras()
    while tables:yield from table_rows(tables.pop())
    yield from paras()



def _hwp(path):
    from xlrd.compdoc import CompDoc
    data=path.read_bytes()
    if not data.startswith(bytes.fromhex('d0cf11e0a1b11ae1')):raise ValueError('HWP 5 형식만 읽을 수 있습니다. HWPX 또는 텍스트 PDF로 저장한 사본을 사용하세요.')
    doc=CompDoc(data,logfile=io.StringIO());head=doc.get_named_stream('FileHeader')
    if not head or not head.startswith(b'HWP Document File'): raise ValueError('HWP 5 문서 머리말을 찾지 못했습니다.')
    flags=int.from_bytes(head[36:40],'little')
    if flags&6:raise ValueError('암호 또는 배포용 보안이 설정된 HWP입니다. 잠금 해제된 사본을 사용하세요.')
    for sec in range(100):
        raw=doc.get_named_stream('BodyText/Section'+str(sec))
        if raw is None:
            if not sec:raise ValueError('HWP 본문을 읽지 못했습니다.')
            break
        if flags&1:
            decomp=zlib.decompressobj(-15);raw=decomp.decompress(raw,MAX_ZIP_ITEM+1)
            if len(raw)>MAX_ZIP_ITEM or decomp.unconsumed_tail:raise ValueError('HWP 본문 분할본을 사용하세요.')
        yield from _hwp_part(raw,sec)
    else:yield warning('본문','앞의 100개 본문 구역만 읽었습니다.')

def _ocr(folder):
    ps=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
    helper=Path(__file__).with_name('ocr.ps1')
    if not ps.exists() or not helper.exists():return {},'Windows 로컬 OCR 도구를 찾지 못했습니다.'
    try:
        res=subprocess.run([str(ps),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(helper),'-Folder',str(folder)],capture_output=True,timeout=140,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if res.returncode:return {},'Windows OCR 실행 권한과 한국어 OCR 언어팩을 확인하세요.'
        obj=json.loads(res.stdout.decode('utf-8-sig'));rows={r['name']:r for r in obj.get('rows',[])}
        if obj.get('error'):return {},'Windows 한국어 OCR 언어팩이 필요합니다. PC 설정에서 한국어 문자 인식을 설치하거나 텍스트 PDF를 사용하세요.'
        return rows,''
    except (OSError,ValueError,subprocess.SubprocessError):return {},'Windows 로컬 OCR 응답을 받지 못했습니다.'

def _ocr_records(folder,pages):
    rows,err=_ocr(folder)
    for key,loc in pages:
        item=rows.get(key,{})
        txt=_clean(item.get('text',''))
        if txt:yield record(loc+' (OCR)',txt,ocr=True)
        else:yield warning(loc+' (OCR)',err or '글자를 판독하지 못했습니다. 선명한 원본 또는 텍스트 문서를 사용하세요.')

def _pdf_text(textpage, pdfium, positions=None):
    """Reassemble native text by its printed baselines; PDF object order can be arbitrary."""
    from ctypes import c_double, byref
    from statistics import median
    count=textpage.count_chars()
    if count<1:return ''
    if count>20000:return _clean(textpage.get_text_bounded())
    chars=[]
    for i in range(count):
        u=pdfium.raw.FPDFText_GetUnicode(textpage,i)
        if u<32 or u>0x10ffff or 0xd800<=u<=0xdfff:continue
        ch=chr(u)
        if ch.isspace() and pdfium.raw.FPDFText_IsGenerated(textpage,i):continue
        try:
            x0,y0,x1,y1=textpage.get_charbox(i)
            ox,oy=c_double(),c_double()
            if not pdfium.raw.FPDFText_GetCharOrigin(textpage,i,byref(ox),byref(oy)):continue
            chars.append((oy.value,x0,x1,ch,i,max(1,min(80,y1-y0))))
        except (ValueError,OverflowError,RuntimeError):continue
    if not chars:return _clean(textpage.get_text_bounded())
    typical=median(x[5] for x in chars);tol=max(1.0,min(3.2,.26*typical))
    lines=[]
    for c in sorted(chars,key=lambda x:(-x[0],x[1])):
        if lines and abs(lines[-1][0]-c[0])<=tol:lines[-1][1].append(c)
        else:lines.append((c[0],[c]))
    text=[]
    for _,row in lines:
        parts=[];right=None;seen=set();previous_index=None
        segments=[]
        for _,x0,x1,ch,original_index,height in sorted(row,key=lambda a:(a[1],a[4])):
            key=round(x0,1),ch
            if key in seen:continue
            seen.add(key)
            if right is not None and ch!=' ':
                gap=x0-right
                if gap>max(10,1.35*typical):
                    while parts and parts[-1]==' ':parts.pop()
                    parts.append('\t')
                    if positions is not None:segments.append([])
                elif original_index!=previous_index+1 and gap>max(1.9,.29*min(typical,height)) and parts and parts[-1] not in (' ','\t'):parts.append(' ')
            parts.append(' ' if ch.isspace() else ch)
            if positions is not None:
                if not segments:segments.append([])
                segments[-1].append((x0,x1,ch))
            previous_index=original_index
            right=max(right,x1) if right is not None else x1
        value=''.join(parts).strip()
        if value:
            text.append(value)
            if positions is not None:
                positions.append([(round(min(a for a,_,_ in sg),2),round(max(b for _,b,_ in sg),2),''.join(ch for _,_,ch in sg).strip())
                                  for sg in segments if sg and ''.join(ch for _,_,ch in sg).strip()])
    return _clean('\n'.join(text))



def _pdf(path):
    # PDFium is a process-global C library, including across separate documents.
    with _PDF_LOCK:
        yield from _pdf_one(path)

def _pdf_one(path):
    import pypdfium2 as pdfium
    doc=pdfium.PdfDocument(str(path));scheduled=0
    try:
        with tempfile.TemporaryDirectory(prefix='eco-ocr-') as temp:
            folder=Path(temp);pending=[]
            for idx in range(min(len(doc),MAX_PDF_PAGES)):
                page=doc[idx];loc=f'{idx+1}쪽'
                try:
                    textpage=page.get_textpage()
                    positions=[]
                    try:
                        head=re.sub(r'\s','',textpage.get_text_bounded()[:10000])
                        keep_positions='수집예정수량조사서' in head and '벌채목적' in head and '수집면적' in head
                        txt=_pdf_text(textpage,pdfium,positions if keep_positions else None)
                    finally:textpage.close()
                    # A small machine-readable footer often sits on a scanned page.
                    chars=len(re.sub(r'[\W_]+','',txt));w,h=page.get_size();native_scale=None
                    if chars<220 and w>0 and h>0:
                        for image in page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE]):
                            left,bottom,right,top=image.get_bounds();iw,ih=image.get_px_size()
                            if abs((right-left)*(top-bottom))>=w*h*.60 and min(iw,ih)>120:
                                native_scale=max(iw/max(1,abs(right-left)),ih/max(1,abs(top-bottom)))
                                break
                    sparse=chars<25 or native_scale is not None
                    if txt:yield record(loc,txt,**({'positionedLines':positions} if positions else {}))
                    if not sparse:continue
                    if scheduled>=MAX_OCR_PAGES:
                        if scheduled==MAX_OCR_PAGES:yield warning(loc,'스캔 쪽 OCR은 파일당 50쪽까지입니다. 남은 쪽을 다른 PDF로 나누세요.')
                        scheduled+=1;continue
                    scheduled+=1
                    w,h=page.get_size()
                    if w<=0 or h<=0:yield warning(loc,'쪽 크기를 읽지 못했습니다.');continue
                    scale=min(native_scale or 3.0,3200/max(w,h))
                    bitmap=page.render(scale=scale)
                    try:bitmap.to_pil().convert('RGB').save(folder/f'{idx+1:05}.png')
                    finally:bitmap.close()
                    pending.append((f'{idx+1:05}.png',loc))
                    if len(pending)==8:
                        yield from _ocr_records(folder,pending)
                        for key,_ in pending:(folder/key).unlink()
                        pending=[]
                except Exception as exc:yield warning(loc,'일부 PDF 쪽을 처리하지 못했습니다. '+type(exc).__name__)
                finally:page.close()
            if pending:yield from _ocr_records(folder,pending)
            if len(doc)>MAX_PDF_PAGES:yield warning('전체','텍스트 읽기는 파일당 처음 200쪽까지입니다. 남은 본문을 나누세요.')
    finally:doc.close()

def _image(path):
    from PIL import Image,ImageOps
    with Image.open(path) as im, tempfile.TemporaryDirectory(prefix='eco-pic-') as temp:
        folder=Path(temp);files=[];num=getattr(im,'n_frames',1)
        for i in range(min(12,num)):
            im.seek(i)
            if im.width*im.height>90000000:raise ValueError('이미지 해상도가 너무 큽니다. 9천만 화소 이하로 줄인 사본을 사용하세요.')
            o=ImageOps.exif_transpose(im);o.thumbnail((3200,3200))
            if 'A' in o.getbands():
                bg=Image.new('RGB',o.size,'white');bg.paste(o,mask=o.getchannel('A'));o=bg
            name=f'{i+1:05}.png';o.convert('RGB').save(folder/name)
            files.append((name,f'이미지 {i+1}'))
        yield from _ocr_records(folder,files)
        if num>12:yield warning('이미지','여러 장 이미지의 첫 12장만 판독했습니다.')

def read_file(path:Path)->list[dict]:
    """A warning row has text='' and warning explaining what needs manual review."""
    path=Path(path);ext=path.suffix.lower();items=[];chars=0
    try:
        if not path.is_file():raise ValueError('첨부파일을 찾지 못했습니다.')
        if path.stat().st_size>MAX_FILE:raise ValueError('파일이 200MB를 넘습니다. 첨부를 나누세요.')
        funcs={'.pdf':_pdf,'.csv':_flat,'.tsv':_flat,'.txt':_flat,'.xlsx':_xlsx,'.xlsm':_xlsx,'.xls':_xls,'.hwpx':_office,'.docx':_office,'.hwp':_hwp}
        if ext in ('.jpg','.jpeg','.png','.bmp','.tif','.tiff','.webp'):fn=_image
        else:fn=funcs.get(ext)
        if ext in ('.hwp','.hwpx'):
            with path.open('rb') as stream:signature=stream.read(8)
            if signature==bytes.fromhex('d0cf11e0a1b11ae1'):
                fn=_hwp
                if ext=='.hwpx':items.append(warning('파일','확장자는 HWPX이지만 내부 형식은 OLE입니다. 한글 문서 머리말과 보호 설정을 확인했습니다.'))
            elif signature.startswith(b'PK') and zipfile.is_zipfile(path):fn=_office
        if fn is None:raise ValueError('본문 자동읽기를 지원하지 않는 파일 형식입니다. 원본 첨부로 보관하고 확인값을 입력하세요.')
        for row in fn(path):
            text=row.get('text','')
            if chars+len(text)>MAX_TEXT or len(items)>=MAX_RECORDS:
                items.append(warning(row.get('loc','전체'),f'전체 파일 판독 한도에 도달했습니다. 여기부터 남은 행·시트는 자동 입력되지 않았습니다. 마지막으로 읽은 위치 {items[-1]["loc"] if items else "없음"}. 원본을 현장별로 나누어 첨부해 주세요.'));break
            if text or row.get('warning') or row.get('formula_sources'):items.append(row)
            chars+=len(text)
    except Exception as exc:
        detail=str(exc) if isinstance(exc,ValueError) and re.search('[가-힣]',str(exc)) else ''
        if not detail:
            en=str(exc).lower()
            if 'password' in en or 'encrypt' in en:detail='암호가 설정된 문서입니다. 잠금 해제한 사본을 사용하세요.'
            elif isinstance(exc,zipfile.BadZipFile):detail='압축구조를 읽지 못했습니다. 암호 설정·손상 여부 및 원본 확장자를 확인하세요.'
            else:detail='원본을 읽지 못했습니다. 파일 형식·암호·손상 여부를 확인하세요. ('+type(exc).__name__+')'
        items.append(warning('파일',detail))
    if not any(r.get('text') for r in items) and not any(r.get('warning') for r in items):items.append(warning('파일','선택 가능한 본문 글자가 없습니다. 이미지 첨부 또는 수기 확인이 필요합니다.'))
    return items

