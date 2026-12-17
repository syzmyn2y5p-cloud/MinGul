"""Append printable overflow detail to the template package without reserializing its sheets."""
import math
import unicodedata
from collections import defaultdict, namedtuple
from copy import deepcopy
from openpyxl.styles.numbers import BUILTIN_FORMATS_REVERSE
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string
import os
import posixpath
import re
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree as ET
from openpyxl.utils import get_column_letter

X = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
P = '{http://schemas.openxmlformats.org/package/2006/relationships}'
C = '{http://schemas.openxmlformats.org/package/2006/content-types}'
WORKSHEET_REL = R[1:-1] + '/worksheet'
WORKSHEET_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml'
DETAIL = [
    ('areaM2','수집면적\n(㎡)'),('volume','예정 재적\n(㎥)'),('totalT','예정 중량\n(톤)'),
    ('coniferT','침엽수\n(톤)'),('broadleafT','활엽수\n(톤)'),
    ('mainObservedKg','표준지 주산물\n(kg)'),('mainObservedM3','표준지 주산물\n(㎥)'),
    ('byObservedKg','표준지 부산물\n(kg)'),('byObservedM3','표준지 부산물\n(㎥)'),
    ('mainHaKg','ha당 주산물\n(kg/ha)'),('mainHaM3','ha당 주산물\n(㎥/ha)'),
    ('byHaKg','ha당 부산물\n(kg/ha)'),('byHaM3','ha당 부산물\n(㎥/ha)'),
    ('mainKg','전체 주산물\n(kg)'),('mainM3','전체 주산물\n(㎥)'),
    ('byKg','전체 부산물\n(kg)'),('byM3','전체 부산물\n(㎥)'),
]
MEASURES = [
    ('species','수종'),('dbhCm','흉고직경\n(cm)'),('heightM','수고\n(m)'),('count','본수\n(본)'),
    ('unitM3','단재적\n(㎥/본)'),('unitKg','단목중량\n(kg/본)'),('branch','가지\n계수'),('leaf','잎\n계수'),('yieldPct','조재율\n(%)'),
]
RESULTS = [
    ('J','재적\n(㎥)'),('L','전체중량\n(kg)'),('O','가지·잎\n(kg)'),('P','가지·잎\n(㎥)'),
    ('R','초두부\n(kg)'),('S','초두부\n(㎥)'),('T','주산물\n(kg)'),('U','주산물\n(㎥)'),
    ('V','부산물\n(kg)'),('W','부산물\n(㎥)'),
]

def _chunks(values, size):
    for start in range(0, len(values), size):
        yield start, values[start:start+size]

def _xml(root):
    return ET.tostring(root, encoding='utf-8', xml_declaration=True, standalone=True)

EvidenceCell=namedtuple('EvidenceCell','kind value style')


def _label(value):
    return re.sub(r'[\x00-\x08\x0B\x0C\x0E-\x1F]', '', str(value))[:32767]

def _source(row):
    """Use only recorded source coordinates; the sequence is a separate column."""
    ref = row.get('sourceLoc') or row.get('loc') or ''
    if ref:return str(ref)
    srcrow = row.get('sourceRow')
    return str(srcrow) if srcrow not in (None,'') else ''

class Page:
    def __init__(self, widths, styles):
        if sum(widths)<95:
            widths=[round(w*95/sum(widths),2) for w in widths]
        self.styles = styles
        self.last_col = get_column_letter(len(widths))
        self.root = ET.Element(X+'worksheet', nsmap={None:X[1:-1]})
        prop = ET.SubElement(self.root,X+'sheetPr')
        ET.SubElement(prop,X+'pageSetUpPr',fitToPage='1',autoPageBreaks='0')
        self.dimension = ET.SubElement(self.root,X+'dimension')
        view = ET.SubElement(ET.SubElement(self.root,X+'sheetViews'),X+'sheetView',workbookViewId='0',showGridLines='0')
        ET.SubElement(view,X+'selection',sqref='A1',activeCell='A1')
        ET.SubElement(self.root,X+'sheetFormatPr',defaultRowHeight='17')
        cols = ET.SubElement(self.root,X+'cols')
        for i,width in enumerate(widths,1):
            ET.SubElement(cols,X+'col',min=str(i),max=str(i),width=str(width),customWidth='1')
        self.rows = ET.SubElement(self.root,X+'sheetData')
        self.merges = []
        self.count = 0

    def row(self, values, style='number', height=18, merge=False):
        self.count += 1
        r = ET.SubElement(self.rows,X+'row',r=str(self.count),ht=str(height),customHeight='1')
        for i,value in enumerate(values,1):
            kind = 'label' if style=='number' and isinstance(value,str) else style
            c = ET.SubElement(r,X+'c',r=f'{get_column_letter(i)}{self.count}',s=self.styles[kind])
            if isinstance(value,EvidenceCell):
                c.set('s',value.style)
                if value.kind=='text':
                    c.set('t','inlineStr')
                    ET.SubElement(ET.SubElement(c,X+'is'),X+'t').text=_label(value.value)
                else:
                    c.set('t',value.kind)
                    ET.SubElement(c,X+'v').text=_label(value.value)
                continue
            if value is None or value=='':continue
            if isinstance(value,(int,float,Decimal)) and not isinstance(value,bool) and math.isfinite(value):
                ET.SubElement(c,X+'v').text = str(value)
            else:
                c.set('t','inlineStr')
                ET.SubElement(ET.SubElement(c,X+'is'),X+'t').text = _label(value)
        if merge:self.merges.append(f'A{self.count}:{self.last_col}{self.count}')

    def heading(self,title,subtitle):
        self.row([title],'title',36,True)
        self.row([subtitle],'note',23,True)

    def finish(self):
        area = f'A1:{self.last_col}{self.count}'
        self.dimension.set('ref',area)
        if self.merges:
            mc = ET.SubElement(self.root,X+'mergeCells',count=str(len(self.merges)))
            for ref in self.merges:ET.SubElement(mc,X+'mergeCell',ref=ref)
        ET.SubElement(self.root,X+'printOptions',horizontalCentered='1')
        ET.SubElement(self.root,X+'pageMargins',left='.28',right='.28',top='.32',bottom='.32',header='.12',footer='.12')
        ET.SubElement(self.root,X+'pageSetup',paperSize='9',orientation='landscape',fitToWidth='1',fitToHeight='1',usePrinterDefaults='0')
        return _xml(self.root),f'$A$1:${self.last_col}${self.count}'

def _reference_tables(z,sheets,relationships):
    from collectfill import Sheet
    from plot_values import reference_tables
    links={r.get('Id'):r.get('Target') for r in relationships}
    files={s.get('name'):links[s.get(R+'id')] for s in sheets if s.get(R+'id') in links}
    required={'적용수종','전환계수','조재율표'}
    if not required<=set(files):
        return {'names':{},'branches':{},'yield':{},'density':{},'sheets':{}}
    strings=[]
    if 'xl/sharedStrings.xml' in z.namelist():
        strings=[''.join(t.text or '' for t in si.iter(X+'t')) for si in ET.fromstring(z.read('xl/sharedStrings.xml'))]
    class RefSheets(dict):
        def __missing__(self,key):
            part=files[key]
            part=part.lstrip('/') if part.startswith('/') else posixpath.normpath('xl/'+part)
            sheet=Sheet(ET.fromstring(z.read(part)),strings)
            self[key]=sheet
            return sheet

        def get(self,key,default=None):
            return self[key] if key in files else default
    return reference_tables(RefSheets())


def _resolved_chunk(plot,chunk,ref):
    """Use the same source precedence and species tables as the main quantity form."""
    from collectfill import Sheet
    from plot_values import finish_plot
    worksheet=ET.Element(X+'worksheet')
    ET.SubElement(worksheet,X+'sheetData')
    sheet=Sheet(worksheet,[])
    # A group of printed lines is not a whole forest plot. Do not carry whole-plot totals.
    snapshot={'trees':chunk,'legacyPlot':plot.get('legacyPlot')}
    finish_plot(sheet,snapshot,len(chunk)+7,ref)
    resolved=[]
    for i,record in enumerate(chunk,4):
        values=dict(record)
        for col,key in [('I','unitM3'),('K','unitKg'),('M','branch'),('N','leaf'),('Q','yieldPct')]:
            found=sheet.value(f'{col}{i}')
            if values.get(key) is None and found!='':
                values[key]=Decimal(found)
        numbers=dict(record.get('results') or {})
        for col,_ in RESULTS:
            found=sheet.value(f'{col}{i}')
            if numbers.get(col) is None and found!='':
                numbers[col]=Decimal(found)
        values['results']=numbers
        resolved.append(values)
    return resolved


def _plot_pages(plots, styles,ref):
    widths = [9,13,12,12,12,12,12,12,12,12,12,12]
    for plot in plots:
        rows = list(plot.get('trees') or [])
        if not rows:continue
        site = plot.get('site') or plot.get('workbookSite') or ''
        code = str(plot.get('code') or '')
        area, sample = plot.get('areaM2'),plot.get('sampleAreaM2')
        meta = [f'소반 {code}' if code else '', site, str(plot.get('date') or ''),
                f'대상 {area} ㎡' if area is not None else '', f'표준지 {sample} ㎡' if sample is not None else '']
        source = ' · '.join(str(v) for v in (plot.get('sourceFile'),plot.get('sourceSheet') or plot.get('sourceLoc')) if v)
        for start,chunk in _chunks(rows,9):
            chunk=_resolved_chunk(plot,chunk,ref)
            page = Page(widths,styles)
            page.heading('소반 측정명세', ' · '.join(s for s in meta if s))
            if source:page.row(['원문  '+source], 'note',20,True)
            page.row(['순번','원문 행',*[title for _,title in MEASURES]], 'head',32)
            for i,row in enumerate(chunk,start+1):
                page.row([i,_source(row),*[row.get(k) for k,_ in MEASURES]])
            page.row(['수량표 계산 결과'], 'head',21,True)
            page.row(['순번','수종',*[title for _,title in RESULTS]], 'head',32)
            for i,row in enumerate(chunk,start+1):
                measured = row.get('results') or {}
                page.row([i,row.get('species'),*[measured.get(k) for k,_ in RESULTS]])
            yield '소반 측정명세',page

def _species_pages(species_tables, styles):
    for key, records in (species_tables or {}).items():
        if not records:continue
        label={'speciesRows':'수종별 집계','surveySpeciesRows':'수집예정수량조사'}.get(key,str(key))
        columns=[(k,title) for k,title in DETAIL if any(row.get(k) is not None for row in records)]
        # Keep the observed, per-hectare and total units as printed; do not derive missing quantities.
        groups=list(_chunks(columns,6)) if columns else [(0,[])]
        for _,group in groups:
            for start,block in _chunks(records,19):
                page=Page([8,13,20]+[17]*len(group),styles)
                source=' · '.join(dict.fromkeys(str(row['sourceSheet']) for row in block if row.get('sourceSheet')))
                page.heading('수종별 명세', ' · '.join(v for v in [label, source] if v))
                page.row(['순번','원문 행','수종',*[t for _,t in group]],'head',37)
                for i,row in enumerate(block,start+1):
                    page.row([i,_source(row),row.get('species'),*[row.get(k) for k,_ in group]])
                yield '수종별 명세',page

def _styles(z,sheets,relationships):
    default=dict.fromkeys(('title','head','number','label','note'),'0')
    named={s.get('name'):s.get(R+'id') for s in sheets}
    files={r.get('Id'):r.get('Target') for r in relationships}
    target=files.get(named.get('수량표'))
    if not target:return default
    path=target.lstrip('/') if target.startswith('/') else posixpath.normpath('xl/'+target)
    standard=ET.fromstring(z.read(path))
    styles={c.get('r'):c.get('s','0') for c in standard.iter(X+'c')}
    return {k:styles.get(cell,'0') for k,cell in [('title','E1'),('head','E2'),('number','F4'),('label','E4'),('note','E4')]}

def append(path,plots,species_tables):
    """Append only supplied overflow; references and values are taken from this application."""
    if not plots and not any((species_tables or {}).values()):return []
    def generate(z,sheets,rels,styles,modified):
        yield from _species_pages(species_tables,styles)
        ref=_reference_tables(z,sheets,rels) if plots else {}
        yield from _plot_pages(plots or (),styles,ref)
    return _append_pages(path,generate)


def _append_pages(path,generate):
    path=Path(path)
    names=[]
    staged=None
    try:
        with ZipFile(path) as source:
            book=ET.fromstring(source.read('xl/workbook.xml'))
            rels=ET.fromstring(source.read('xl/_rels/workbook.xml.rels'))
            types=ET.fromstring(source.read('[Content_Types].xml'))
            sheets=book.find(X+'sheets')
            defs=book.find(X+'definedNames')
            if defs is None:
                defs=ET.Element(X+'definedNames')
                after=next((n for n in book if ET.QName(n).localname in ('calcPr','oleSize','customWorkbookViews','pivotCaches','extLst')),None)
                if after is None:book.append(defs)
                else:book.insert(book.index(after),defs)
            used={s.get('name').casefold() for s in sheets}
            rel_ids={r.get('Id') for r in rels}
            sheet_id=max(int(s.get('sheetId')) for s in sheets)
            originals=set(source.namelist())
            styles=_styles(source,sheets,rels)
            modified={}
            for prefix,page in generate(source,sheets,rels,styles,modified):
                idx=1
                while f'{prefix} {idx:02}'.casefold() in used:idx+=1
                title=f'{prefix} {idx:02}';names.append(title);used.add(title.casefold())
                sheet_id+=1
                part=f'xl/worksheets/ecoOverflow{sheet_id}.xml'
                while part in originals:
                    sheet_id+=1;part=f'xl/worksheets/ecoOverflow{sheet_id}.xml'
                rid=f'rIdEcoOverflow{sheet_id}'
                while rid in rel_ids:rid+='x'
                rel_ids.add(rid)
                index=len(sheets)
                ET.SubElement(sheets,X+'sheet',name=title,sheetId=str(sheet_id),attrib={R+'id':rid})
                ET.SubElement(rels,P+'Relationship',Id=rid,Type=WORKSHEET_REL,Target=part[3:])
                ET.SubElement(types,C+'Override',PartName='/'+part,ContentType=WORKSHEET_TYPE)
                buf,ref=page.finish();modified[part]=buf
                ET.SubElement(defs,X+'definedName',name='_xlnm.Print_Area',localSheetId=str(index)).text=f"'{title}'!{ref}"
            if not names:return []
            modified.update({'xl/workbook.xml':_xml(book),'xl/_rels/workbook.xml.rels':_xml(rels),'[Content_Types].xml':_xml(types)})
            with NamedTemporaryFile(dir=path.parent,prefix='overflow-',suffix='.xlsx',delete=False) as tmp:
                staged=Path(tmp.name)
            with ZipFile(staged,'w',ZIP_DEFLATED,compresslevel=4) as dest:
                for item in source.infolist():
                    dest.writestr(item,modified.pop(item.filename,source.read(item)))
                for name,data in modified.items():dest.writestr(name,data)
        os.replace(staged,path)
    finally:
        if staged is not None:staged.unlink(missing_ok=True)
    return names



class EvidenceStyles:
    def __init__(self, data, base):
        self.root=ET.fromstring(data)
        self.xfs=self.root.find(X+'cellXfs');self.formats=self.root.find(X+'numFmts')
        self.base=base
        self.ids=dict(BUILTIN_FORMATS_REVERSE)
        if self.formats is not None:
            self.ids.update({e.get('formatCode'):int(e.get('numFmtId')) for e in self.formats})
        self.next_id=max([163,*self.ids.values()])+1
        self.cache={};self.changed=False

    def get(self,fmt,kind):
        fmt=fmt or ('yyyy-mm-dd' if kind=='d' else 'General')
        key=(fmt,kind=='text')
        if key in self.cache:return self.cache[key]
        if fmt not in self.ids:
            if self.formats is None:
                self.formats=ET.Element(X+'numFmts');self.root.insert(0,self.formats)
            self.ids[fmt]=self.next_id;self.next_id+=1
            ET.SubElement(self.formats,X+'numFmt',numFmtId=str(self.ids[fmt]),formatCode=fmt)
            self.formats.set('count',str(len(self.formats)))
        base=int(self.base['label' if kind=='text' else 'number'])
        xf=deepcopy(self.xfs[base]);xf.set('numFmtId',str(self.ids[fmt]));xf.set('applyNumberFormat','1')
        align=xf.find(X+'alignment')
        if align is None:align=ET.SubElement(xf,X+'alignment')
        align.set('wrapText','1');align.set('vertical','center')
        align.set('horizontal','left' if kind=='text' else 'right')
        xf.set('applyAlignment','1')
        self.cache[key]=str(len(self.xfs));self.xfs.append(xf);self.xfs.set('count',str(len(self.xfs)));self.changed=True
        return self.cache[key]

def _evidence_cell(rec,addr,raw,formats):
    typ=rec.get('typed_cells',{}).get(addr)
    fmt=rec.get('number_formats',{}).get(addr)
    kind='text';value=str(raw)
    if typ=='number':
        kind='n';value=rec.get('raw_numbers',{}).get(addr,value)
    elif typ=='bool':
        kind='b';value='1' if value.lower() in ('true','1') else '0'
    elif typ=='date':
        # ISO 8601 dates and times are valid SpreadsheetML scalar cells. For a time
        # alone use a day fraction so the workbook's time format remains applicable.
        from datetime import datetime,time
        try:
            if '-' in value:
                value=datetime.fromisoformat(value).isoformat();kind='d'
            else:
                t=time.fromisoformat(value);value=(t.hour*3600+t.minute*60+t.second+t.microsecond/1e6)/86400;kind='n'
                fmt=fmt or 'hh:mm:ss'
        except ValueError:pass
    return EvidenceCell(kind,value,formats.get(fmt,kind))

def _width(s):
    return sum(2 if unicodedata.east_asian_width(ch) in 'WF' else 1 for ch in str(s))

def _break_text(value,width,max_lines=7):
    lines=[];line='';used=0
    for ch in str(value):
        w=_width(ch)
        if ch=='\n':
            lines.append(line+'\n');line='';used=0
        elif line and used+w>width:
            lines.append(line);line=ch;used=w
        else:
            line+=ch;used+=w
    if line or not lines:lines.append(line)
    return [(''.join(lines[n:n+max_lines]),len(lines[n:n+max_lines])) for n in range(0,len(lines),max_lines)]

def _sheet_subsets(rows, columns, widths):
    groups=[];part=[];used=0
    for col in columns:
        need=widths[col]
        if part and used+need>123:
            groups.append(part);part=[];used=0
        part.append(col);used+=need
    if part:groups.append(part)
    for group in groups:
        active=set(group)
        yield group,[(n,row) for n,row in rows if active.intersection(row)]

def _table_pages(name,title,recs,styles,formats):
    rows=[];widths={}
    for rec in recs:
        cells={}
        for addr,v in rec.get('cells',{}).items():
            try:
                col,row=coordinate_from_string(addr);col=column_index_from_string(col)
            except ValueError:continue
            if v is None or v=='':continue
            record=_evidence_cell(rec,addr,v,formats)
            cells[col]=record
            shown=max((_width(line) for line in str(v).splitlines()),default=0)
            widths[col]=max(widths.get(col,10),min(34,shown+2))
        if cells:rows.append((rec['row'],cells))
    for cols,cluster in _sheet_subsets(rows,sorted(widths),widths):
        if not cluster:continue
        headers=['원문 행',*[get_column_letter(c)+'열' for c in cols]]
        def page_top():
            pg=Page([11,*[widths[c] for c in cols]],styles)
            pg.heading('첨부표 · '+title,name+'  /  '+title)
            pg.row(headers,'head',23);return pg
        page=page_top();used=0
        for n,vals in cluster:
            spans=[]
            for col in cols:
                value=vals.get(col)
                if value is None:spans.append([(None,1)]);continue
                if value.kind=='text':
                    spans.append([(value._replace(value=s),line_count) for s,line_count in _break_text(value.value,max(7,widths[col]-2))])
                else:spans.append([(value,1)])
            for j in range(max(len(v) for v in spans)):
                items=[cells[j] if j<len(cells) else (None,1) for cells in spans]
                height=max(18,max(lines for value,lines in items)*15+3)
                if used and used+height>445:
                    yield _table_name(title),page
                    page=page_top();used=0
                page.row([str(n) if not j else f'{n} (계속)',*[v for v,_ in items]],height=height)
                used+=height
        if used:yield _table_name(title),page

def _table_name(name):
    safe=re.sub(r'[\\/*?:\[\]]','_',str(name)).strip(" '")
    return '첨부표_'+(safe[:21] or '원문')

_SKIP_SHEET=re.compile(r'(?:거래처(?:목록|대장|명부)?|업체(?:명부|주소록|대장)|(?:작성)?예시|이전차수|과거자료|샘플|입력근거|근거검토표|기존사례)')
_COLLECT_SHEET=re.compile(r'(?:허가신청서|수집신고서|수집신청서|미이용예정수량조사서|수량표(?:\(\d+\))?|수집예정수량조사서)$')
_FORM_LABELS={'참고문헌','재적표','전환계수','조재율표','적용수종'}
_CERT_SHEET=re.compile(r'^\d+(?:-\d+)?\.(?:발급신청서|공급계약서|원목생산업|제재업|세금계산서|사진대지|계측증명서|거래처)$')

def _mapped_table(title,recs,is_form,template_sheets):
    compact=re.sub(r'\s+','',title)
    if _SKIP_SHEET.search(compact) or compact in _FORM_LABELS or _CERT_SHEET.match(compact):return True
    if is_form and (compact in template_sheets or _COLLECT_SHEET.match(compact) or re.fullmatch(r'(?:소반측정명세|수종별명세)\d+',compact)):return True
    # A custom sheet's name can be arbitrary. Skip the already-mapped standard
    # columns only when every nonempty row is a recognized quantity/measurement row.
    from detailrows import SPEC,PLOT,norm
    for fields,minimum in ((PLOT,{'code','species','dbhCm','heightM','count'}),(SPEC,{'species'})):
        aliases={norm(alias):k for k,values in fields.items() for alias in values}
        for ix,rec in enumerate(recs[:8]):
            labels=list(rec['cells'].values())
            keys={aliases.get(norm(s)) for s in labels}
            if (minimum<=keys and None not in keys and
                   (fields is PLOT or bool(keys&{'coniferT','broadleafT','mainKg','byKg','totalT'}))):
                cols={coordinate_from_string(a)[0] for a in rec['cells']}
                # An unmatched extra column anywhere is original evidence and must be retained.
                if all(coordinate_from_string(a)[0] in cols for rr in recs for a in rr['cells']):return True
    return False

def append_source_tables(path,form_attachments,notes):
    """Append data from this application's unmapped Excel exhibits, preserving original coordinates."""
    from reader import read_file
    items=[a for a in form_attachments if not any(a.get(k) for k in ('container','referenceReason','attachmentHold'))
           and Path(a.get('path','')).suffix.lower() in ('.xlsx','.xls','.xlsm')]
    if not items:return []
    def generate(z,sheets,rels,styles,modified):
        formats=EvidenceStyles(z.read('xl/styles.xml'),styles)
        template_sheets={re.sub(r'\s+','',s.get('name','')) for s in sheets}
        seen=set()
        for item in items:
            tag=item.get('hash') or str(item['path'])
            if tag in seen:continue
            seen.add(tag)
            grouped=defaultdict(list)
            for rec in read_file(Path(item['path'])):
                if rec.get('sheet') and rec.get('cells'):grouped[rec['sheet']].append(rec)
                elif rec.get('warning') and not str(rec['warning']).startswith('숨김'):
                    notes.append(item['name']+' · '+str(rec.get('loc',''))+' · '+str(rec['warning']))
            src_names={re.sub(r'\s+','',name) for name in grouped}
            is_form=any(_COLLECT_SHEET.fullmatch(name) for name in src_names)
            for title,records in grouped.items():
                if _mapped_table(title,records,is_form,template_sheets):continue
                yield from _table_pages(item['name'],title,records,styles,formats)
        if formats.changed:modified['xl/styles.xml']=_xml(formats.root)
    return _append_pages(path,generate)
