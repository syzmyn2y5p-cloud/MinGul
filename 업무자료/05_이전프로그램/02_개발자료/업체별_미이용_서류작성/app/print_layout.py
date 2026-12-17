"""Set one A4 page per visible form or attachment page without rebuilding the sample workbook."""
from copy import deepcopy
from pathlib import Path
import os
import posixpath
import re
from zipfile import ZipFile, ZIP_DEFLATED

from lxml import etree as ET
from openpyxl.utils.cell import get_column_letter, range_boundaries
from openpyxl.formula.translate import Translator, TranslatorError

X='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
R='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
P='{http://schemas.openxmlformats.org/package/2006/relationships}'
C='{http://schemas.openxmlformats.org/package/2006/content-types}'
DR='{http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing}'
REL=R[1:-1]+'/'
WS_TYPE='application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml'
DRAW_TYPE='application/vnd.openxmlformats-officedocument.drawing+xml'

def xml(data):return ET.fromstring(data)
def dump(e):return ET.tostring(e,encoding='utf-8',xml_declaration=True,standalone=True)
def rels(part):
    folder,name=posixpath.split(part)
    return f'{folder}/_rels/{name}.rels'
def target(part,t):return t.lstrip('/') if t.startswith('/') else posixpath.normpath(posixpath.join(posixpath.dirname(part),t))
def rid(node):return node.get(R+'id')
def remove(root,node):
    if node is not None:root.remove(node)
def bounds(expr):
    return range_boundaries(expr.rsplit('!',1)[-1].replace('$',''))
def area(col1,row1,col2,row2):
    return f'{get_column_letter(col1)}{row1}:{get_column_letter(col2)}{row2}'
def qname(name):
    return "'"+name.replace("'","''")+"'!"
def quoted(name,box):
    c1,r1,c2,r2=box
    return f'{qname(name)}\u0024{get_column_letter(c1)}\u0024{r1}:\u0024{get_column_letter(c2)}\u0024{r2}'
def tag(e):return ET.QName(e).localname

# Worksheet child order as prescribed by the OOXML schema.
ORDER=('sheetPr dimension sheetViews sheetFormatPr cols sheetData sheetCalcPr sheetProtection protectedRanges scenarios autoFilter sortState dataConsolidate customSheetViews mergeCells phoneticPr conditionalFormatting dataValidations hyperlinks printOptions pageMargins pageSetup headerFooter rowBreaks colBreaks customProperties cellWatches ignoredErrors smartTags drawing legacyDrawing legacyDrawingHF drawingHF picture oleObjects controls webPublishItems tableParts extLst').split()
def child(root,name):
    elem=root.find(X+name)
    if elem is None:
        elem=ET.Element(X+name);idx=ORDER.index(name)
        later=next((c for c in root if tag(c) in ORDER and ORDER.index(tag(c))>idx),None)
        if later is None:root.append(elem)
        else:root.insert(root.index(later),elem)
    return elem

def setup(sh,orientation,copy_view=False):
    prop=child(sh,'sheetPr');fit=prop.find(X+'pageSetUpPr')
    if fit is None:fit=ET.SubElement(prop,X+'pageSetUpPr')
    fit.set('fitToPage','1');fit.set('autoPageBreaks','0')
    views=child(sh,'sheetViews')
    if len(views)==0:ET.SubElement(views,X+'sheetView',workbookViewId='0')
    for v in views.findall(X+'sheetView'):
        v.set('view','normal')
        v.attrib.pop('zoomScalePageLayoutView',None)
        if copy_view:
            v.set('topLeftCell','A1');v.set('tabSelected','0')
            for entry in v:
                if entry.tag==X+'selection':
                    entry.set('activeCell','A1');entry.set('sqref','A1')
    page=child(sh,'pageSetup')
    for name in ('scale','firstPageNumber','useFirstPageNumber',R+'id'):page.attrib.pop(name,None)
    page.set('paperSize','9');page.set('usePrinterDefaults','0')
    page.set('fitToWidth','1');page.set('fitToHeight','1');page.set('orientation',orientation)
    for name in ('rowBreaks','colBreaks'):remove(sh,sh.find(X+name))

def wrap_contact_cell(parts,sheet,strings):
    cell=sheet.find(X+"sheetData/"+X+"row/"+X+"c[@r='J8']")
    if cell is None:return
    text=''.join(cell.itertext())
    value=cell.findtext(X+'v','')
    if cell.get('t')=='s' and value.isdigit():text=strings[int(value)]
    if '@' not in text:return
    styles=xml(parts['xl/styles.xml'])
    formats=styles.find(X+'cellXfs')
    current=int(cell.get('s','0'))
    copied=deepcopy(formats[current])
    alignment=copied.find(X+'alignment')
    if alignment is None:alignment=ET.SubElement(copied,X+'alignment')
    if alignment.get('wrapText')=='1' and alignment.get('shrinkToFit') in (None,'0'):return
    alignment.set('wrapText','1');alignment.set('shrinkToFit','0')
    copied.set('applyAlignment','1')
    cell.set('s',str(len(formats)));formats.append(copied);formats.set('count',str(len(formats)))
    parts['xl/styles.xml']=dump(styles)

def separate_title(name,index,used):
    stem=re.sub(r'^\d+(?:-\d+)?\.', '',name).strip() or '첨부'
    i=index
    while True:
        tail=f' 별지{i:02d}'
        value=stem[:31-len(tail)]+tail
        if value.casefold() not in used:used.add(value.casefold());return value
        i+=1

def range_shift(ref,start,end,offset):
    c1,r1,c2,r2=bounds(ref)
    if not start<=r1<=r2<=end:return ''
    val=area(c1,r1-offset,c2,r2-offset)
    return val if ':' in ref else val.split(':')[0]

def has_value(row):
    return any(c.find(X+'v') is not None or c.find(X+'is') is not None or c.find(X+'f') is not None for c in row.findall(X+'c'))

def crop(sh, start,end, offset, appendix=False):
    # A first page may contain the approved form and a formula-backed master ledger.
    # Extra tabs only copy proven row ranges and the cells the user can edit.
    for row in list(sh.find(X+'sheetData')):
        rn=int(row.get('r','0'))
        if rn<start or rn>end:
            sh.find(X+'sheetData').remove(row);continue
        if not offset:continue
        row.set('r',str(rn-offset))
        for cell in row.findall(X+'c'):
            at=cell.get('r');ct=re.match(r'([A-Z]+)',at).group(1)+str(rn-offset)
            cell.set('r',ct)
            f=cell.find(X+'f')
            if f is not None and f.text and f.get('t','normal')=='normal':
                try:f.text=Translator('='+f.text,origin=at).translate_formula(ct)[1:]
                except (ValueError,TypeError,TranslatorError):pass
    for group,sub in (('mergeCells','mergeCell'),('hyperlinks','hyperlink')):
        parent=sh.find(X+group)
        if parent is None:continue
        for elem in list(parent):
            ref=range_shift(elem.get('ref'),start,end,offset)
            if ref:elem.set('ref',ref)
            else:parent.remove(elem)
        if not len(parent):sh.remove(parent)
        elif 'count' in parent.attrib:parent.set('count',str(len(parent)))
    if appendix:
        for name in ('dataValidations','conditionalFormatting','tableParts','extLst','legacyDrawing','legacyDrawingHF','drawingHF','picture','oleObjects','controls','autoFilter','sortState'):
            for e in list(sh.findall(X+name)):sh.remove(e)

def source_draw(parts,path,sh):
    dr=sh.find(X+'drawing');rp=rels(path)
    if dr is None or rp not in parts:return None
    sr=xml(parts[rp])
    item=next((rel for rel in sr if rel.get('Id')==rid(dr)),None)
    if item is None:return None
    dp=target(path,item.get('Target'))
    return (dp,xml(parts[dp]))

def anchor_row(anchor):
    e=anchor.find(DR+'from/'+DR+'row')
    return int(e.text)+1 if e is not None else 1

def move_drawing(parts,drawing,path,newpath,sh,source_rels,start,end,offset,types,serial):
    dr=sh.find(X+'drawing')
    if not drawing or dr is None:return
    dp,orig=drawing;new=deepcopy(orig)
    for anc in list(new):
        rn=anchor_row(anc)
        if not start<=rn<=end:
            new.remove(anc);continue
        if offset:
            for marker in ('from','to'):
                n=anc.find(DR+marker+'/'+DR+'row')
                if n is not None:n.text=str(int(n.text)-offset)
    link=next((x for x in source_rels if x.get('Id')==rid(dr)),None)
    if not len(new):
        sh.remove(dr)
        if link is not None:source_rels.remove(link)
        return
    if serial:
        newdp=f'xl/drawings/ecoPrint{serial}.xml'
        ET.SubElement(types,C+'Override',PartName='/'+newdp,ContentType=DRAW_TYPE)
        link.set('Target',posixpath.relpath(newdp,posixpath.dirname(newpath)))
        if rels(dp) in parts:parts[rels(newdp)]=parts[rels(dp)]
    else:newdp=dp
    parts[newdp]=dump(new)

def compact_weigh(sh,stop):
    # Do not spend half a printed sheet on the sample's unused weigh tickets.
    # Keep their cells and the original total formulas intact.
    for row in sh.find(X+'sheetData'):
        n=int(row.get('r'))
        if not 3<=n<=stop:continue
        net=row.find(X+"c[@r='J"+str(n)+"']/"+X+'v')
        if net is not None and net.text is not None:
            row.attrib.pop('hidden',None)
            continue
        if any(c.find(X+'f') is not None or c.find(X+'v') is not None or c.find(X+'is') is not None for c in row.findall(X+'c')):
            continue
        row.set('hidden','1')

def referenced_rows(sh,start,end):
    return [int(r.get('r')) for r in sh.find(X+'sheetData') if start<=int(r.get('r'))<=end and has_value(r)]

def row_text(row):
    return ''.join(t.text or '' for t in row.iter(X+'t'))

def ledger_info(sh,start,end):
    data=[]
    for row in sh.find(X+'sheetData'):
        rn=int(row.get('r'))
        if not start<=rn<=end:continue
        net=next((c for c in row.findall(X+'c') if c.get('r')==f'J{rn}'),None)
        if rn>=3 and net is not None and net.get('t','n')=='n' and net.find(X+'v') is not None:data.append(rn)
    if len(data)<=48:return []
    batches=(len(data)+39)//40
    chunk=(len(data)+batches-1)//batches
    return data[chunk::chunk]

def ledger_header(sh,source):
    sheetdata=sh.find(X+'sheetData')
    for row in reversed(list(source.find(X+'sheetData'))[:2]):
        if int(row.get('r'))<=2:sheetdata.insert(0,deepcopy(row))
    header_merges=[m for m in source.findall(X+'mergeCells/'+X+'mergeCell') if bounds(m.get('ref'))[3]<=2]
    if header_merges:
        parent=child(sh,'mergeCells')
        for m in header_merges:parent.append(deepcopy(m))
        parent.set('count',str(len(parent)))

def linked_ledger(sh,title,offset):
    # Continuations display the same editable weigh ledger. Preserve caches for PDF readers.
    for cell in sh.iter(X+'c'):
        ref=cell.get('r');col,rs=re.fullmatch(r'([A-Z]+)([0-9]+)',ref).groups()
        if int(rs)<=2:continue
        original=col+str(int(rs)+offset)
        val=cell.find(X+'v');inline=cell.find(X+'is');f=cell.find(X+'f')
        if val is None and inline is None and f is None:continue
        if inline is not None:
            txt=''.join(t.text or '' for t in inline.iter(X+'t'))
            cell.remove(inline);val=ET.SubElement(cell,X+'v');val.text=txt;cell.set('t','str')
        if cell.get('t')=='s':continue
        if f is None:
            f=ET.Element(X+'f');cell.insert(0,f)
        f.attrib.clear();f.text=qname(title)+original

def dimensions(sh,box):
    dim=child(sh,'dimension')
    rows=[int(r.get('r')) for r in sh.find(X+'sheetData')]
    cols=[get_column_letter(box[2])]
    from openpyxl.utils.cell import column_index_from_string
    cmax=max([box[2]]+[column_index_from_string(re.match('[A-Z]+',c.get('r'))[0]) for c in sh.iter(X+'c')])
    dim.set('ref',area(1,1,cmax,max(rows or [1],default=1)))

def text_refs(parts,wb,location_map):
    if not location_map:return
    titles={s.split('!')[0].encode() for s in location_map}
    # Attachment directory entries refer to cells by name. Repoint its printed text as well.
    pattern=re.compile('|'.join(re.escape(s) for s in sorted(location_map,key=len,reverse=True))+r'(?!\d)')
    for path in list(parts):
        if not path.startswith('xl/worksheets/') or not path.endswith('.xml') or '_rels/' in path:continue
        if not any(t in parts[path] for t in titles):continue
        root=xml(parts[path]);dirty=False
        for item in root.iter(X+'t'):
            if item.text and '!' in item.text:
                new=pattern.sub(lambda m:location_map[m.group()],item.text)
                if new!=item.text:item.text=new;dirty=True
        if dirty:parts[path]=dump(root)

def shown_value(cell,strings):
    if cell is None:return ''
    value=cell.findtext(X+'v')
    if cell.get('t')=='s' and value and value.isdigit():return strings[int(value)]
    if value is not None:return value
    return ''.join(x.text or '' for x in cell.iter(X+'t'))

def unused_collection_sheet(sh,title,drawing,strings):
    if not (re.fullmatch(r'수량표\s*\([0-9]+\)',title) or title in ('자격증','원목생산업')):return False
    cells_by_ref={cell.get('r'):cell for cell in sh.iter(X+'c')}
    def value(ref):
        return shown_value(cells_by_ref.get(ref),strings).strip()
    if re.fullmatch(r'수량표\s*\([0-9]+\)',title):
        heading=value('E1').replace(' ','')
        if heading and heading!='미이용산림바이오매스수량표':return False
        end=next((int(row.get('r')) for row in sh.find(X+'sheetData')
                  if shown_value(row.find(X+"c[@r='E"+row.get('r')+"']"),strings).replace(' ','')=='합계'),None)
        if not end:return False
        cells=['E'+str(i) for i in range(4,end)]+[x+str(i) for i in range(4,end) for x in ('F','G','H')]
        return not any(value(addr) for addr in cells)
    if title not in ('자격증','원목생산업'):return False
    has_current_picture=False
    if drawing:
        for anc in drawing[1]:
            props=anc.find('.//'+DR+'cNvPr')
            if props is not None and not (props.get('name') or '').startswith('원본 그림 자리'):
                has_current_picture=True
                break
    if has_current_picture or sh.find(X+'hyperlinks') is not None:return False
    if title=='자격증':
        # Static labels occupy column A. Current registration, name and issue data go next to them.
        return not any(value(col+str(i)) for i in (5,6,7,8,9,10,11,12,13,14) for col in 'BCDEFGHIJKL')
    # Even when no bitmap could be shown, keep a typed registration on paper.
    return not any(shown_value(cell,strings).strip() for cell in sh.iter(X+'c') if cell.get('r')!='A1')

def regions(sh,name,kind,box,drawing):
    c1,r1,c2,r2=box
    cuts=[]
    if kind=='collect':
        interval={'기타첨부':52,'원목생산업':45,'자격증':33}.get(name)
        if interval and drawing:
            anchors=drawing[1]
            if any((a.find('.//'+DR+'cNvPr') is not None and (a.find('.//'+DR+'cNvPr').get('name') or '').startswith('첨부 ')) for a in anchors):
                cuts=list(range(interval+1,r2+1,interval))
    else:
        cuts=[int(e.get('id'))+1 for e in sh.findall(X+'rowBreaks/'+X+'brk') if r1<int(e.get('id'))+1<=r2]
        if name.endswith(('거래처','첨부목록')):
            # Keep the original-source hyperlink index on its own page, away from certificates.
            headings=[int(row.get('r')) for row in sh.find(X+'sheetData') if row_text(row)=='첨부 원본과 엑셀 반영 위치']
            for header in headings:
                cuts.extend(range(header,r2+1,24))
    bounds_=sorted(set([r1]+cuts+[r2+1]))
    return [(left,right-1) for left,right in zip(bounds_,bounds_[1:])]

def apply(path,kind,site=None):
    """Return old printed addresses mapped to the new single-page attachment tabs."""
    path=Path(path)
    with ZipFile(path) as z:parts={n:z.read(n) for n in z.namelist()}
    wb=xml(parts['xl/workbook.xml']);wrels=xml(parts['xl/_rels/workbook.xml.rels']);types=xml(parts['[Content_Types].xml'])
    sheets=wb.find(X+'sheets')
    defns=wb.find(X+'definedNames')
    if defns is None:defns=ET.SubElement(wb,X+'definedNames')
    areas={int(n.get('localSheetId')):n for n in defns if n.get('name')=='_xlnm.Print_Area' and n.get('localSheetId') is not None}
    sheetrels={n.get('Id'):n.get('Target') for n in wrels}
    names={n.get('name').casefold() for n in sheets}
    max_id=max(int(n.get('sheetId')) for n in sheets)
    serial=0;loc={};anchor_runs=[]
    strings=[''.join(t.text or '' for t in i.iter(X+'t')) for i in xml(parts['xl/sharedStrings.xml'])] if 'xl/sharedStrings.xml' in parts else []
    for ix,node in enumerate(list(sheets)):
        if node.get('state','visible')!='visible':continue
        title=node.get('name');p=target('xl/workbook.xml',sheetrels[rid(node)])
        original=xml(parts[p]);defined=areas.get(ix)
        if site and not title.startswith('첨부 원본'):
            from addresses13 import update_sheet
            update_sheet(original,strings,site)
        try:box=bounds(defined.text) if defined is not None else bounds(original.find(X+'dimension').get('ref'))
        except (ValueError,AttributeError,TypeError):continue
        if any(x is None for x in box):continue
        c1,r1,c2,r2=box
        drawing=source_draw(parts,p,original)
        if kind=='collect' and unused_collection_sheet(original,title,drawing,strings):
            node.set('state','hidden')
        runs=regions(original,title,kind,box,drawing)
        local_starts=[]
        ledger_end=0
        if kind=='cert' and '계측' in title:
            ledger_end=runs[0][1]
            local_starts=ledger_info(original,runs[0][0],ledger_end)
            if local_starts:
                starts=[runs[0][0],*local_starts,ledger_end+1]
                runs=[(a,b-1) for a,b in zip(starts,starts[1:])]+runs[1:]
        page=original.find(X+'pageSetup')
        orient=page.get('orientation','portrait') if page is not None else 'portrait'
        if kind=='collect' and (title.startswith('수량표') or title=='집계표'):orient='landscape'
        if kind=='cert' and ('계측' in title or title.startswith('첨부표')):
            orient='landscape' if c2-c1>=6 else orient
        if defined is None:
            defined=ET.SubElement(defns,X+'definedName',name='_xlnm.Print_Area',localSheetId=str(ix))
        if kind=='cert' and '계측' in title:compact_weigh(original,ledger_end)
        rp=rels(p);original_rels=xml(parts[rp]) if rp in parts else ET.Element(P+'Relationships',nsmap={None:P[1:-1]})
        for idx,(start,end) in enumerate(runs):
            sh=deepcopy(original) if len(runs)>1 else original
            newtitle=separate_title(title,idx,names) if idx else title
            continuation=start in local_starts
            table_continuation=bool(idx and title.startswith('첨부표_'))
            has_heading=continuation or table_continuation
            offset=(start-3 if has_heading else start-1) if idx else 0
            newp=p
            relroot=deepcopy(original_rels)
            if idx:
                serial+=1;max_id+=1
                rel_id='rIdEcoPrint'+str(serial)
                newp=f'xl/worksheets/ecoPrint{serial}.xml'
                ET.SubElement(wrels,P+'Relationship',Id=rel_id,Type=REL+'worksheet',Target='worksheets/'+posixpath.basename(newp))
                ET.SubElement(sheets,X+'sheet',name=newtitle,sheetId=str(max_id),attrib={R+'id':rel_id})
                ET.SubElement(types,C+'Override',PartName='/'+newp,ContentType=WS_TYPE)
                defitem=ET.SubElement(defns,X+'definedName',name='_xlnm.Print_Area',localSheetId=str(len(sheets)-1))
                anchor_runs.append((title,start,end,newtitle,offset))
                for old in referenced_rows(original,start,end):
                    loc[f'{title}!A{old}']=f'{newtitle}!A{old-offset}'
                if drawing:
                    for anc in drawing[1]:
                        old=anchor_row(anc)
                        if start<=old<=end:loc[f'{title}!A{old}']=f'{newtitle}!A{old-offset}'
            else:defitem=defined
            if len(runs)>1:
                kept_end=ledger_end if not idx and local_starts else end
                crop(sh,start,kept_end,offset,appendix=bool(idx))
                if not idx and local_starts:
                    for row in sh.find(X+'sheetData'):
                        if int(row.get('r'))>end:row.set('hidden','1')
                if has_heading:
                    ledger_header(sh,original)
                if continuation:
                    linked_ledger(sh,title,offset)
                if table_continuation:
                    source_link=original.find(X+"hyperlinks/"+X+"hyperlink[@ref='A1']")
                    if source_link is not None:child(sh,'hyperlinks').append(deepcopy(source_link))
                move_drawing(parts,drawing,p,newp,sh,relroot,start,end,offset,types,serial if idx else 0)
                # Document comments (weigh ticket IDs) stay on the editable primary ledger.
                if idx:
                    for rel in list(relroot):
                        if not (rel.get('Type','').endswith('/hyperlink') or rel.get('Type','').endswith('/drawing')):
                            relroot.remove(rel)
                if len(relroot):parts[rels(newp)]=dump(relroot)
                dimensions(sh,box)
            setup(sh,orient,copy_view=bool(idx))
            defitem.text=quoted(newtitle,(c1,1 if has_heading else start-offset,c2,end-offset))
            parts[newp]=dump(sh)
    if kind=='collect':
        front=next((i for i,node in enumerate(sheets) if node.get('name')=='허가신청서' and node.get('state','visible')=='visible'),None)
        if front is not None:
            for view in wb.findall(X+'bookViews/'+X+'workbookView'):
                view.set('activeTab',str(front))
                view.set('firstSheet',str(front))
            for i,node in enumerate(sheets):
                if node.get('state','visible')!='visible':continue
                rel=next((r for r in wrels if r.get('Id')==rid(node)),None)
                if rel is None:continue
                dest=target('xl/workbook.xml',rel.get('Target'))
                sh=xml(parts[dest]);changed=False
                for view in sh.findall(X+'sheetViews/'+X+'sheetView'):
                    if i==front:
                        wrap_contact_cell(parts,sh,strings)
                        view.set('tabSelected','1');view.set('topLeftCell','A1')
                        for select in view.findall(X+'selection'):
                            select.set('activeCell','A1');select.set('sqref','A1')
                        changed=True
                    elif view.get('tabSelected')=='1':
                        view.set('tabSelected','0');changed=True
                if changed:parts[dest]=dump(sh)
    text_refs(parts,wb,loc)
    parts['xl/workbook.xml']=dump(wb);parts['xl/_rels/workbook.xml.rels']=dump(wrels);parts['[Content_Types].xml']=dump(types)
    tmp=path.with_suffix('.print.tmp')
    try:
        with ZipFile(tmp,'w',ZIP_DEFLATED,compresslevel=3) as z:
            for name,raw in parts.items():z.writestr(name,raw)
        os.replace(tmp,path)
    finally:
        if tmp.exists():tmp.unlink()
    return loc

def relocate(attachments,mapping):
    for item in attachments:
        proof=item.get('_certPlacement')
        if not proof:continue
        spots=proof.get('positions',[])
        if not spots:continue
        proof['positions']=[mapping.get(pos,pos) for pos in spots]
        names=[pos.rsplit('!',1)[0] for pos in proof['positions'] if '!' in pos]
        for sheet in list(names):
            if sheet.startswith('첨부표_') or '계측증명서' in sheet:
                for old,new in mapping.items():
                    if old.startswith(sheet+'!') and new.endswith('!A3'):
                        names.append(new.rsplit('!',1)[0])
        proof['sheets']=list(dict.fromkeys(names))
