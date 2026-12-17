"""Place current-case source pages inside the chosen certificate workbook."""
from __future__ import annotations

import io
import hashlib
import re
from collections import defaultdict
from pathlib import Path, PurePosixPath
from PIL import Image, ImageChops, ImageStat
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.pagebreak import Break
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from certfill import _add_img, _area, _cols_width, _pages, _reduced_pil, put


IMAGE_TYPES = {'.jpg','.jpeg','.png','.bmp','.webp','.tif','.tiff'}
TEXT_TYPES = {'.xls','.xlsx','.xlsm','.csv','.tsv','.txt','.docx','.hwpx','.hwp'}
CATEGORIES = {'contract':1,'tax':4,'photo':5,'weigh':6}
MAX_ROW = 1048576


def clean(value):
    return ILLEGAL_CHARACTERS_RE.sub('',str(value or '')).strip()


def compact(value):
    return re.sub(r'\s+','',clean(value))


def role(a):
    name=compact(a.get('name') or Path(str(a.get('path',''))).name)
    k=compact(a.get('evidenceRole') or a.get('kind') or a.get('role'))
    s=name+' '+k
    if '제재업' in s:return 3,''
    if '원목생산업' in s:return 2,''
    if '공급계약' in s or '공급약정' in s:return 1,''
    if '세금계산서' in s or '매입계산서' in s:return 4,''
    if re.search(r'(반출전|벌채전|작업전|작업이전|전경전|전사진)',s):return 5,'전'
    if re.search(r'(반출후|벌채후|작업후|작업이후|후사진)',s):return 5,'후'
    if re.search(r'(드론|위성|사진|현장촬영|현장전경)',name) or k in ('사진','현장사진','현장전경'):return 5,'시점 미확인'
    if re.search(r'계량|계근|계측|계중',s):return 6,''
    if '사업자등록' in s:return 7,''
    if a.get('category') in CATEGORIES:
        tab=CATEGORIES[a['category']]
        return tab,'시점 미확인' if tab==5 else ''
    return 0,''


def issued(a):
    name=compact(a.get('name'))
    k=compact(a.get('kind'))
    return ('발급완료' in k or '기발급' in k or '발급증명서' in k or
            '증명서발급알림' in name or bool(re.match(r'^(미이용산림바이오매스)?증명서\((?:제)?\d{4}[-－]',name)))


def application(a):
    s=compact(a.get('name'))
    return (('증명발급신청서' in s or '증명서발급신청서' in s or '증명신청서' in s) or
            compact(a.get('kind')) in ('증명발급신청서','증명서발급신청서','증명신청서') or
            a.get('archiveBaseline') is True)


def local_link(value):
    link=clean(value)
    parts=PurePosixPath(link).parts
    if (len(parts) not in (3,4) or parts[:2]!=('..','첨부원본') or
            any(not re.fullmatch(r'[\w가-힣.-]+',p) or p in ('.','..') for p in parts[2:]) or
            not re.search(r'[0-9a-fA-F]{14}(?:\.[A-Za-z0-9]{1,10})?$',parts[-1])):
        return ''
    return '/'.join(parts)


def opaque_page(ws,box,stream):
    """Keep the complete scanned page legible above an editable form."""
    c1,r1,c2,r2=box
    width=max(1,_cols_width(ws,c1,c2)-5)
    height=max(1,sum((ws.row_dimensions[i].height or ws.sheet_format.defaultRowHeight or 16.5)*96/72
                     for i in range(r1,r2+1))-5)
    scale=1600/max(width,height)
    size=(max(1,round(width*scale)),max(1,round(height*scale)))
    panel=Image.new('RGB',size,'white')
    with Image.open(stream) as original:
        pic=original.convert('RGB')
        ratio=min(size[0]/pic.width,size[1]/pic.height)
        pic=pic.resize((max(1,round(pic.width*ratio)),max(1,round(pic.height*ratio))),Image.Resampling.LANCZOS)
        panel.paste(pic,((size[0]-pic.width)//2,(size[1]-pic.height)//2))
    out=io.BytesIO()
    panel.save(out,format='JPEG',quality=90);out.seek(0)
    return out


def front_page(text):
    return ('증명서발급신청서' in text and
            ('접수번호' in text or ('임산물소재지' in text and '제42호의5서식' in text)))


def pdf_matches(path,data,verified_site=''):
    import pypdfium2 as pdf
    from decimal import Decimal, InvalidOperation
    from reader import _pdf_text
    from extract import parcel_anchor,dates
    doc=pdf.PdfDocument(str(path))
    try:
        if not len(doc):return False
        page=doc[0]
        try:
            tp=page.get_textpage()
            try:text=_pdf_text(tp,pdf)
            finally:tp.close()
        finally:page.close()
    finally:doc.close()
    flat=compact(text)
    if not front_page(flat):return False
    site=data.get('site')
    # A disputed field on the editable face stays blank. A matched local
    # archive can still identify its own exhibits when the permit, period
    # and measured quantity independently corroborate its cover.
    if not site and verified_site and all(data.get(k) for k in ('permitNo','actualFrom','actualTo','actualTotal')):
        site=verified_site
    parcel=compact(parcel_anchor(site or ''))
    if parcel:
        found=re.search(re.escape(parcel)+r'(?![\d-])',flat)
        if not found:return False
        count=re.search(r'외(\d+)필',compact(site))
        printed=re.search(r'외(\d+)필',flat[found.end():found.end()+35])
        if count and printed and count[1]!=printed[1]:return False
    elif len(compact(site))<8 or compact(site) not in flat:return False
    if data.get('permitNo') and compact(data['permitNo']) not in flat:return False
    period=re.search(r'수\s*집\s*기\s*간(.{0,140})',text,re.S)
    for field in ('actualFrom','actualTo'):
        if data.get(field):
            day=dates(str(data[field]))
            if not period or not day or day[0] not in dates(period[1]):return False
    if data.get('actualTotal') not in (None,''):
        match=re.search(r'수\s*집\s*량(?P<region>.{0,1700}?)업\s*체\s*명',text,re.S)
        if not match:return False
        values=re.findall(r'(?<![\d,.])([\d,]+(?:\.\d+)?)\s*(?:ton\b|t\b|톤)',match['region'],re.I)
        try:
            if not values:return False
            # Ignore only binary Excel float noise, not a discrepancy in kilograms or tonnes.
            if abs(Decimal(values[0].replace(',',''))-Decimal(str(data['actualTotal']).replace(',','')))>Decimal('0.000000001'):return False
        except InvalidOperation:return False
    return True


def match_register(page,pdf,annexes):
    images=list(page.get_objects(filter=[pdf.raw.FPDF_PAGEOBJ_IMAGE]))
    if len(images)!=1:return None
    obj=images[0];size=obj.get_px_size()
    candidates=[r for r in annexes if r['tab'] in (2,3)]
    if not candidates:return None
    bmp=obj.get_bitmap()
    if not bmp:return None
    sample=bmp.to_pil().convert('L').resize((48,64))
    matches=[]
    for rec in candidates:
        with Image.open(io.BytesIO(rec['blob'])) as im:
            if im.size!=size:continue
            small=im.convert('L').resize((48,64))
        error=ImageStat.Stat(ImageChops.difference(sample,small)).mean[0]
        if error<3:matches.append((error,rec))
    tabs={r['tab'] for _,r in matches}
    return min(matches,key=lambda kv:kv[0])[1] if len(tabs)==1 else None


def pdf_sections(path,annexes):
    """Page content, never its ordinal position, determines the destination."""
    import pypdfium2 as pdf
    doc=pdf.PdfDocument(str(path))
    try:
        for page in doc:
            try:
                txt=page.get_textpage()
                try:s=compact(txt.get_text_bounded())
                finally:txt.close()
                tab=0;rec=None
                if front_page(s):tab=0
                elif '공급계약서' in s or ('예정수량' in s and '공급계약' in s):tab=1
                elif '계량일자' in s and ('실중량' in s or '차량번호' in s):tab=6
                elif '사진대지' in s:tab=5
                elif '전자세금계산서' in s:tab=4
                elif '등록증' in s and '제재업' in s and '원목생산업' not in s:tab=3
                elif '등록증' in s and '원목생산업' in s and '제재업' not in s:tab=2
                elif not s:
                    rec=match_register(page,pdf,annexes)
                    if rec:tab=rec['tab']
                yield tab,rec
            finally:page.close()
    finally:doc.close()


class Layout:
    def __init__(self,wb):
        self.wb=wb
        self.slots=defaultdict(set)
        self.last={}
        self.images={}
        self.directory=[]

    def sheet(self,idx):return self.wb.worksheets[idx]

    def bounds(self,idx):
        if idx==7:return (1,1,5,0)
        return _area(self.sheet(idx))

    def block(self,idx,rows):
        ws=self.sheet(idx)
        _,_,cols,end=self.bounds(idx)
        top=1 if idx==7 and not idx in self.last else self.last.get(idx,end)+2
        if top+rows>MAX_ROW:raise ValueError('첨부 내용이 Excel 시트의 최대 행을 초과합니다.')
        self.last[idx]=top+rows
        ws.print_area=f'A1:{get_column_letter(cols)}{top+rows}'
        ws.sheet_properties.pageSetUpPr.fitToPage=True
        ws.page_setup.fitToWidth=1
        ws.page_setup.fitToHeight=0
        if top>1:ws.row_breaks.append(Break(id=top-1))
        return ws,cols,top

    def caption(self,ws,row,cols,label,link=''):
        ws.merge_cells(start_row=row,start_column=1,end_row=row,end_column=cols)
        c=ws.cell(row,1)
        c.value=clean(label)[:32767];c.data_type='s'
        c.font=Font(name='맑은 고딕',size=10,bold=True,color='275A75' if link else '39342F',underline='single' if link else None)
        c.alignment=Alignment(vertical='center',wrap_text=True)
        ws.row_dimensions[row].height=32
        if link:c.hyperlink=link

    def place_image(self,idx,stream,phase,label,link='',whole=False,site='',supplement=False):
        stream.seek(0)
        # Only pixel-identical previews in the same destination share a displayed image.
        image_id=(idx,hashlib.sha256(stream.getbuffer()).hexdigest())
        if image_id in self.images:return self.images[image_id],False
        ws=self.sheet(idx)
        _,_,cols,end=self.bounds(idx)
        box=None
        used=self.slots[idx]
        if supplement:pass
        elif idx in (2,3) and not used:
            box=(1,1,cols,end);used.add('full')
        elif idx==4 and not used:
            box=(1,4,8,5);used.add('full')
        elif idx==5 and whole and not used:
            box=(1,1,8,11);used.add('full')
        elif idx==5 and not whole and 'full' not in used:
            choices=[3] if phase=='전' else [6,9] if phase=='후' else [3,6,9]
            rr=next((r for r in choices if r not in used),None)
            if rr:
                used.add(rr);box=(1,rr,8,rr)
                put(ws,f'B{rr+1}',site)
                if phase not in ('전','후'):put(ws,f'B{rr+2}','현장사진 · 반출 시점 미확인')
        if box is None:
            ws,cols,top=self.block(idx,33)
            self.caption(ws,top,cols,label,link)
            for r in range(top+1,top+34):ws.row_dimensions[r].height=20
            box=(1,top+1,cols,top+33)
        if box[1]==1 and idx==5 and whole:
            stream=opaque_page(ws,box,stream)
        _add_img(ws,box,stream)
        pos=f'{ws.title}!A{box[1]}'
        self.images[image_id]=pos
        return pos,True

    def notice(self,idx,label,link):
        ws,cols,top=self.block(idx,0)
        self.caption(ws,top,cols,label,link)
        return f'{ws.title}!A{top}'

    def text(self,idx,rows,label,link):
        """Show the actual source text and cell addresses. Never execute source formulas."""
        useful=[r for r in rows if clean(r.get('text'))]
        warnings=list(dict.fromkeys(clean(r['warning']) for r in rows if r.get('warning')))
        if not useful:return '',0,warnings
        lines=[]
        for row in useful:
            loc=clean(row.get('loc'))
            value=clean(row['text']).replace('\t','   |   ')
            for para in value.splitlines():
                if not para:continue
                # Keep native text without losing long paragraphs to the cell or row height limit.
                parts=[para[i:i+180] for i in range(0,len(para),180)]
                lines.extend((loc if i==0 else '',part) for i,part in enumerate(parts))
        first='';pages=0
        for start in range(0,len(lines),22):
            part=lines[start:start+22];ws,cols,top=self.block(idx,len(part))
            self.caption(ws,top,cols,label+' · 원문 전사 '+str(pages+1),link)
            for j,(loc,txt) in enumerate(part,top+1):
                ws.merge_cells(start_row=j,start_column=1,end_row=j,end_column=cols)
                c=ws.cell(j,1);c.value=(loc+'   '+txt).strip();c.data_type='s'
                c.font=Font(name='맑은 고딕',size=10)
                c.alignment=Alignment(vertical='center',wrap_text=True)
                ws.row_dimensions[j].height=19+15*min(5,(len(c.value)+54)//55)
            if not first:first=f'{ws.title}!A{top}'
            pages+=1
        return first,pages,warnings

    def write_directory(self):
        if not self.directory:return
        ws=self.sheet(7)
        # Only this filing's attachments belong on the index. Existing company lists are omitted.
        start=self.last[7]+2 if 7 in self.last else 1
        self.caption(ws,start,5,'첨부 원본과 엑셀 반영 위치')
        for r,(filename,link,target,status) in enumerate(self.directory,start+1):
            self.caption(ws,r,5,filename+'  ·  '+target+'  ·  '+status,link)
        ws.print_area=f'A1:E{start+len(self.directory)}'
        ws.sheet_properties.pageSetUpPr.fitToPage=True;ws.page_setup.fitToWidth=1;ws.page_setup.fitToHeight=0


def place(wb,data,files,notes):
    from reader import read_file
    from cert_legacy import collect_annexes,is_verified_archive
    layout=Layout(wb)
    active=[a for a in files if isinstance(a,dict) and not (a.get('attachmentHold') or a.get('referenceReason') or a.get('container'))]
    cases={a.get('archiveCaseId') for a in active if is_verified_archive(a)}
    recover=[a for a in active if len(cases)==1 and is_verified_archive(a)]
    legacy_rows,legacy_notes=collect_annexes(recover,data) if recover else ([],[])
    notes.extend(legacy_notes)
    by_source=defaultdict(list)
    for record in legacy_rows:by_source[str(Path(record['source']).resolve()).casefold()].append(record)
    # The completed packet's photograph sheet carries its own before/after captions.
    # Standalone pictures without a documented time are added separately.
    files=sorted(active,key=lambda a:0 if is_verified_archive(a) and Path(str(a.get('path',''))).suffix.lower()=='.pdf' and a in recover else 1)
    for a in files:
        path=Path(str(a.get('path','')));name=clean(a.get('name') or path.name)
        link=local_link(a.get('workbookLink'))
        idx,phase=role(a);sheets=[];n=0;spots=[];warnings=[];disposition='본문 반영'
        def mark(index,spot,count=1):
            nonlocal n
            title=layout.sheet(index).title
            if title not in sheets:sheets.append(title)
            if spot not in spots:spots.append(spot)
            n+=count
        def add_pic(index,stream,phase,label,whole=False,supplement=False):
            spot,new=layout.place_image(index,stream,phase,label,link,whole,data.get('site',''),supplement)
            mark(index,spot)
        try:
            if not path.is_file():warnings.append('첨부 원본을 찾을 수 없음')
            elif issued(a):
                disposition='기발급 자료 보관';warnings.append('행정기관 발급 자료')
            elif application(a) and a not in recover:
                disposition='기존 신청본 보관';warnings.append('동일 현장·차수 대조 미확정')
            elif application(a) and path.suffix.lower()=='.pdf':
                if not pdf_matches(path,data,a.get('archiveSite','')):
                    disposition='기존 신청본 보관';warnings.append('신청서 표지와 현재 소재지·승인번호·수집기간·실제 수량 대조 필요')
                else:
                    sections=iter(pdf_sections(path,legacy_rows))
                    try:
                        for page,blob in enumerate(_pages(path),1):
                            target,rec=next(sections)
                            add_pic(target,blob,'',f'동일 신청 원본 · {name} · {page}쪽',whole=target==5)
                            if rec:
                                with Image.open(io.BytesIO(rec['blob'])) as img:src=_reduced_pil(img)
                                layout.images[target,hashlib.sha256(src.getbuffer()).hexdigest()]=spots[-1]
                    finally:sections.close()
            elif application(a):
                for sheet_name,cell in a.get('_currentCells',[]):
                    mark(next(i for i,ws in enumerate(wb) if ws.title==sheet_name),f'{sheet_name}!{cell}',0)
                if a.get('_currentCells'):disposition='신청서·첨부 셀 반영'
                extra=set(a.get('_currentExtraSheets') or [])
                if extra:
                    from cert_tables import attach
                    from cert_documents import pictures
                    rows=[r for r in read_file(path) if r.get('sheet') in extra or r.get('loc') in extra]
                    tabs,issues=attach(wb,a,rows,[],link)
                    warnings.extend(issues)
                    for title,cell,_,_ in tabs:
                        mark(next(i for i,ws in enumerate(wb) if ws.title==title),title+'!'+cell,0)
                    own_issues=[]
                    for label,raw in pictures(path,own_issues):
                        title=label.rsplit(' · ',1)[0]
                        if title in extra:
                            with Image.open(io.BytesIO(raw)) as img:stream=_reduced_pil(img)
                            add_pic(0,stream,'',name+' · '+label,supplement=True)
                    warnings.extend(w for w in own_issues if any(w.startswith(t+' ') for t in extra))
                for record in by_source[str(path.resolve()).casefold()]:
                    with Image.open(io.BytesIO(record['blob'])) as img:
                        stream=_reduced_pil(img)
                    add_pic(record['tab'],stream,record.get('phase') or '시점 미확인',str(record.get('title') or record['sheet'])+' · '+name)
                if not n and not a.get('_currentCells'):disposition='대조 원본 보관';warnings.append('별도 추출 가능한 등록증·증빙 이미지 없음')
            elif path.suffix.lower()=='.pdf' or path.suffix.lower() in IMAGE_TYPES:
                for page,blob in enumerate(_pages(path),1):
                    add_pic(idx,blob,phase,f'{name} · {page}쪽')
            elif path.suffix.lower() in TEXT_TYPES:
                from cert_documents import pictures
                rows=read_file(path)
                parts=0
                if any(r.get('cells') and r.get('sheet') for r in rows):
                    from cert_tables import attach
                    tables,issues=attach(wb,a,rows,data.get('weighRows') or [],link)
                    for sheet_name,cell,row_count,method in tables:
                        position=next(i for i,ws in enumerate(wb) if ws.title==sheet_name)
                        mark(position,f'{sheet_name}!{cell}',0)
                        parts+=1
                    if tables:
                        disposition='엑셀 셀 반영'
                        details=' · '.join(f'{sheet_name} {row_count}행' for sheet_name,_,row_count,_ in tables)
                        a['_spreadsheetNote']=details
                else:
                    first,parts,issues=layout.text(idx,rows,name,link)
                    if parts:mark(idx,first,parts);disposition='원문 전사'
                warnings.extend(issues)
                for loc,raw in pictures(path,warnings):
                    with Image.open(io.BytesIO(raw)) as img:
                        blob=_reduced_pil(img)
                    add_pic(idx,blob,phase,f'{name} · {loc} · 문서 안의 그림',supplement=True)
                    disposition='본문·그림 반영' if parts else '그림 반영'
            else:warnings.append('본문 미리보기를 지원하지 않는 형식')
        except Exception as exc:
            warnings.append('일부 또는 전체 내용을 표시할 수 없음 ('+type(exc).__name__+')')
        if not n and disposition=='본문 반영':
            disposition='원본 확인 필요'
            notice=' · '.join(warnings) or '표시할 본문이 없음'
            mark(idx,layout.notice(idx,name+' · '+notice,link),0)
        elif warnings and n:
            disposition+=' · 확인 사항 있음'
        if not n and not spots:spots.append('별도 첨부원본')
        details=a.get('_spreadsheetNote','')
        if a.get('_currentLedgerCount'):
            details+='내부 계근표 '+str(a['_currentLedgerCount'])+'행'
        if a.get('_currentCells'):
            warnings.extend(x.partition(' · ')[2] for x in legacy_notes if x.startswith(name+' · '))
        a['_certPlacement']={'sheets':sheets,'positions':spots.copy(),'pages':n,'disposition':disposition,'note':' · '.join([details,*warnings]).strip(' ·')}
        target=', '.join(spots[:3])+(' 외 '+str(len(spots)-3)+'곳' if len(spots)>3 else '')
        layout.directory.append((name,link,target,disposition+(f' ({n}면)' if n else '')))
        notes.extend(name+' · '+w for w in warnings)
    layout.write_directory()
