"""Fill the user's original AI 샘플2, AI 샘플 or 전주원목 workbook in place in a new ZIP.
Only print form labels, internal calculation tables and the current case survive."""
from pathlib import Path, PurePosixPath
from zipfile import ZipFile, ZIP_DEFLATED
from decimal import Decimal, InvalidOperation
import re, posixpath, hashlib, os, tempfile
from lxml import etree as ET
from urllib.parse import quote
from functools import lru_cache

X='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
R='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
PK='{http://schemas.openxmlformats.org/package/2006/relationships}'
CT='{http://schemas.openxmlformats.org/package/2006/content-types}'
NS=R[1:-1]
PARSER=ET.XMLParser(resolve_entities=False,no_network=True,huge_tree=True)
def xml(b):return ET.fromstring(b,parser=PARSER)
def dump(x):return ET.tostring(x,encoding='utf-8',xml_declaration=True,standalone=True)
@lru_cache(maxsize=3)
def plot_capacity(template):
    with ZipFile(template) as workbook:
        sheets=xml(workbook.read('xl/workbook.xml')).find(X+'sheets')
        return sum(1 for sheet in sheets if re.fullmatch(r'수량표(?: \(\d+\))?',sheet.get('name','')))
def strings(s):return set(s.split())
def has(v):return v is not None and str(v).strip()!=''
def num(v):
    if not has(v):return None
    if isinstance(v,(int,float,Decimal)) and not isinstance(v,bool):
        n=Decimal(str(v))
        return n if n.is_finite() and n>=0 else None
    s=str(v).strip()
    if not re.fullmatch(r'(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?',s):return None
    n=Decimal(s.replace(',',''))
    return n if n.is_finite() else None
def ha(v):
    n=num(v);return n/10000 if n is not None else None
def dt(v):
    if not has(v):return ''
    s=str(v).strip();m=re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})',s)
    return f'{m[1]}년 {int(m[2])}월 {int(m[3])}일' if m else s
def span(a,b):return (dt(a)+' ~ '+dt(b)) if has(a) and has(b) else (dt(a)+'부터' if has(a) else dt(b)+'까지' if has(b) else '')
def subtotal(v,a,b):
    if has(v):return num(v)
    ns=[num(a),num(b)]
    return sum(ns) if None not in ns else None
def colno(col):
    n=0
    for c in col:n=n*26+ord(c)-64
    return n
def addr_col(addr):return re.match(r'[A-Z]+',addr).group(0)
def clear(c):
    for t in list(c):
        if t.tag in (X+'v',X+'f',X+'is'):c.remove(t)
    c.attrib.pop('t',None)
def text_value(c,ss):
    v=c.findtext(X+'v')
    if c.get('t')=='s' and v is not None:return ss[int(v)]
    if c.get('t')=='inlineStr':return ''.join(t.text or '' for t in c.iter(X+'t'))
    return v or ''
class Sheet:
    def __init__(self,r,ss):
        self.r=r;self.ss=ss;self.sd=r.find(X+'sheetData')
        self.rows={int(t.get('r')):t for t in self.sd.findall(X+'row')}
        self.cs={c.get('r'):c for c in self.sd.iter(X+'c')}
    def value(self,a):return text_value(self.cs[a],self.ss) if a in self.cs else ''
    def cell(self,a):
        if a in self.cs:return self.cs[a]
        col=addr_col(a);n=int(a[len(col):]);row=self.rows.get(n)
        if row is None:
            row=ET.Element(X+'row',r=str(n));self.sd.insert(next((i for i,t in enumerate(self.sd) if int(t.get('r',0))>n),len(self.sd)),row);self.rows[n]=row
        c=ET.Element(X+'c',r=a);j=colno(col)
        row.insert(next((i for i,t in enumerate(row) if t.tag==X+'c' and colno(addr_col(t.get('r')))>j),len(row)),c);self.cs[a]=c
        return c
    def put(self,a,v):
        c=self.cell(a);clear(c)
        if not has(v):return
        if isinstance(v,(Decimal,int,float)) and not isinstance(v,bool):ET.SubElement(c,X+'v').text=format(v,'f') if isinstance(v,Decimal) else str(v)
        else:
            c.set('t','inlineStr');ET.SubElement(ET.SubElement(c,X+'is'),X+'t').text=str(v).strip()
    def formula(self,a,expr,cached=None):
        c=self.cell(a);clear(c);ET.SubElement(c,X+'f').text=expr
        if has(cached):
            if isinstance(cached,str):c.set('t','str')
            ET.SubElement(c,X+'v').text=str(cached)
    def reset(self,fn):
        for a,c in self.cs.items():
            if not fn(a,c):clear(c)
    def fields(self,values):
        for a,v in values.items():self.put(a,v)

def mark(x):return '[√] ' if x else '[  ] '
def collection_applicant(applicant,representative,verbatim=False):
    applicant=str(applicant or '').strip()
    representative=str(representative or '').strip()
    if not applicant:return representative
    if verbatim or not representative:return applicant
    name=r'\s*'.join(re.escape(ch) for ch in re.sub(r'\s+','',representative))
    if name and re.search(r'(?:^|[\s(（,·:/]|대표(?:이사|자)?)'+name+r'(?=$|[\s()（）,·:/])',applicant):
        return applicant
    return applicant+' '+representative

def set_forms(s,u,d):
    keep=strings('A1 A2 A5 L5 A6 C6 E6 I6 A8 B8 G8 B9 A11 B11 B13 G13 B16 B17 B18 B19 B23 G23 B24 G24 A26 B26 D26 E26 E27 H27 D28 H28 J28 L28 B30 B31 B32 B33 A34 A35 A38 L38 C40 A43 B43 L43')
    s.reset(lambda a,c:a in keep)
    v=lambda k:d.get(k,'');n=lambda k:num(v(k))
    mode=v('mode');pur=v('purpose');app=v('applicant');rep=v('representative')
    who=collection_applicant(app,rep,d.get('_literalApplicant',False) or d.get('_applicantBasis') in ('forest','vendor'))
    options=['수확','수종갱신','숲가꾸기','산지개발','산림병해충 방제','도시숲·생활숲·가로수','산불 피해목','풍해·수해·설해 피해목','기타']
    chk=lambda opts:'   '.join(mark(pur==o)+o for o in opts)
    held=set(d.get('_held') or [])
    automatic=d.get('_automatic') is True
    def linked(sheet,addr,expression,value):
        sheet.formula(addr,expression,value)
    tot=None if 'plannedTotalSource' in held else subtotal(v('plannedTotalSource') if has(v('plannedTotalSource')) else v('plannedTotal'),v('plannedCon'),v('plannedBroad'))
    pers={'F2':mark(mode=='신규허가')+'허가신청서','F3':mark(mode=='변경허가')+'변경허가신청서','F4':mark(mode=='변경신고')+'변경신고서','D8':who,'J8':v('phone'),'D9':v('address'),'D11':v('harvestAuthority'),'D13':v('harvestNo'),'J13':dt(v('harvestDate')),'D16':span(v('harvestFrom'),v('harvestTo')),'D17':v('holder'),'D18':v('site'),'D19':chk(options[:4]),'D20':chk(options[4:6]),'D21':chk(options[6:8]),'D22':chk(options[8:]),'D23':v('workType'),'J23':v('species'),'D30':span(v('planFrom'),v('planTo')),'D31':v('changeReason'),'D33':v('changeDetails') if mode in ['변경허가','변경신고'] else '', 'F35':'허가(변경허가)를 신청합니다.' if mode in ['신규허가','변경허가'] else '', 'F36':'변경신고 합니다.' if mode=='변경신고' else '', 'A37':dt(v('applyDate'))}
    rec=str(v('authority') or '').strip().removesuffix('귀하').strip()
    mm=re.match(r'(.+?)(지사|장|수)$',rec)
    pers.update(A40=mm[1] if mm else rec,B40=mm[2] if mm else '')
    # Keep a documented conditional start or a partially completed filing date verbatim.
    if v('planPeriodText'):pers['D30']=v('planPeriodText')
    if v('harvestPeriodText'):pers['D16']=v('harvestPeriodText')
    if not v('applyDate') and v('applyDateText'):pers['A37']=v('applyDateText')
    s.fields(pers);linked(s,'H38','IF(D8="","",D8)',who)
    keep=strings('A1 A2 A3 A4 B4 F4 L4 R4 U4 A9 B9 F9 H9 J9 M9 Q9 S9 U9 S11 T11 U11 V11 A14 B14 C14 E14 H14 N14 R14 U14 H15 K15 N15 P15 R15 T15 U15 V15 H16 K16 N16 P16 C20 A22 B22 E22 J22 J23 O23 O24 R24 U24 B31 A33 U33 A36 A37')
    u.reset(lambda a,c:a in keep)
    sm={'수확':'B6','숲가꾸기':'F6','수종갱신':'L6','산불 피해목':'R6','풍해·수해·설해 피해목':'R6','산지개발':'U6','도시숲·생활숲·가로수':'U6','기타':'U6'}
    if pur in sm:u.put(sm[pur],'√')
    linked(u,'B12','IF(허가신청서!D18="","",허가신청서!D18)',v('site'))
    linked(u,'B17','IF(허가신청서!D23="","",허가신청서!D23)',v('workType'))
    u.fields({'F12':v('landType'),'J12':v('treeAge'),'M12':n('meanDbh'),'Q12':n('meanHeight'),'H12':ha(v('harvestAreaM2')),'T12':n('treeCount'),'V12':n('standingVolume'),'C17':v('species'),'E20':n('harvestAreaM2'),'H20':n('treeCount'),'N20':ha(v('collectAreaM2')),'E31':n('collectAreaM2'),'J31':n('plannedVolume'),'O31':tot,'R31':n('plannedCon'),'U31':n('plannedBroad'),'A32':dt(v('surveyDate')),'J33':v('surveyorGrade'),'R33':v('surveyor'),'J34':v('surveyLicense')})
    for a,b,key in [('S12','T12','treeCount'),('U12','V12','standingVolume')]:
        area=ha(v('harvestAreaM2'));value=n(key)
        linked(u,a,f'IF(OR(H12="",H12=0,{b}=""),"",{b}/H12)',value/area if area and value is not None else None)
    for a,b,val in [('D24','E20',n('harvestAreaM2')),('J24','H20',n('treeCount')),('D29','E31',n('collectAreaM2')),('E29','J31',n('plannedVolume')),('H29','O31',tot),('J29','R31',n('plannedCon')),('L29','U31',n('plannedBroad'))]:
        ref='미이용예정수량조사서!'+b;linked(s,a,f'IF({ref}="","",{ref})',val)
    rows=v('surveySpeciesRows') or v('speciesRows') or []
    for rr,sp in enumerate(rows[:6],25):
        u.fields({f'{col}{rr}':(sp.get(key) if key=='species' else num(sp.get(key))) for col,key in [('B','species'),('E','areaM2'),('J','volume'),('R','coniferT'),('U','broadleafT')]})
        u.put('O'+str(rr),subtotal(sp.get('totalT'),sp.get('coniferT'),sp.get('broadleafT')))
    for col in ('E','J','O','R','U'):
        addr=col+'31'
        held_col={'E':'collectAreaM2','J':'plannedVolume','O':'plannedTotalSource','R':'plannedCon','U':'plannedBroad'}
        if not has(u.value(addr)) and held_col[col] not in held and d.get('speciesRowsComplete') is True:
            u.formula(addr,f'IF(COUNT({col}25:{col}30)=0,"",SUM({col}25:{col}30))')
    for row,entry in enumerate((d.get('surveyHarvestRows') or [])[:3],17):
        for k,value in entry.items():
            if k in ('B','C','E','H','K','N','P','R','T','U','V') and has(value):
                u.put(k+str(row),value if k in ('B','C') else num(value))
    for entry in d.get('surveyHarvestTotals') or []:
        for c,value in entry.items():
            if c in ('E','H','K','N','P','R','T','U','V') and has(value):
                # A separately established official count/area takes priority.
                if c=='H' and has(v('treeCount')) or c=='E' and has(v('harvestAreaM2')):continue
                u.put(c+'20',num(value))
    if has(v('harvestVolume')):
        # K is the felling volume. V12 is the standing inventory, and 신청서 E29
        # is the proposed collectible biomass volume. They have distinct source fields.
        u.put('K20',n('harvestVolume'))
        if len(d.get('surveyHarvestRows') or [])==1:
            u.put('K17',n('harvestVolume'))
    from front13 import front_footer,source_precision
    source_precision(s,u,d)
    front_footer(s,u,d)
    return []
def set_summary(sh,d):
    sh.reset(lambda a,c:a=='B3' or (int(re.search(r'\d+',a)[0]) in (10,11) and colno(addr_col(a))<=15) or a=='C18')
    for row,sp in enumerate((d.get('speciesRows') or [])[:6],12):
        sh.put('C'+str(row),sp.get('species'))
        for col,key in [('D','mainObservedKg'),('E','mainObservedM3'),('F','byObservedKg'),('G','byObservedM3'),('H','mainHaKg'),('I','mainHaM3'),('J','byHaKg'),('K','byHaM3'),('L','mainKg'),('M','mainM3'),('N','byKg'),('O','byM3')]:
            sh.put(col+str(row),num(sp.get(key)))
    for col in 'DEFGHIJKLMNO':
        if d.get('_automatic'):
            counts=[num(sh.value(f'{col}{r}')) for r in range(12,18) if sh.value(f'C{r}')]
            if counts and None not in counts:
                sh.formula(col+'18',f'IF(COUNT({col}12:{col}17)<>COUNTA(C12:C17),"",SUM({col}12:{col}17))',sum(counts))
        else:sh.formula(col+'18',f'IF(COUNT({col}12:{col}17)=0,"",SUM({col}12:{col}17))')

def set_plot(sh,plot,work):
    # These templates have identical columns but different numbers of measurement rows.
    heading=next((int(re.search(r'\d+',a)[0]) for a in sh.cs if a.startswith('E') and '수량요약표' in re.sub(r'\s+','',sh.value(a))),None)
    if not heading:raise ValueError('수량표 머리글을 식별하지 못했습니다.')
    last=heading-3;total=last+1;headsum=heading+12;tail=heading+24
    def fixed(a,c):
        row=int(re.search(r'\d+',a)[0]);col=addr_col(a)
        if row<=3:return colno(col)<=23 and c.get('t') in ('s','inlineStr')
        if row==total:return col=='E'
        if row==heading:return col=='E'
        if row==heading+1:return col in ('E','G','I','K')
        if heading+2<=row<=heading+9:return col in ('E','I') and row!=heading+9 and c.get('t') in ('inlineStr','s')
        if headsum<=row<=headsum+1:return colno(col)<=20 and c.get('t') in ('s','inlineStr')
        if row==headsum+8:return col=='H'
        return row>=tail and colno(col)<=18 and c.get('t') in ('s','inlineStr')
    sh.reset(fixed)
    sh.put('E1','미이용 산림바이오매스 수량표'+(' ('+str(plot['code'])+')' if has(plot.get('code')) else ''))
    source_rows=plot.get('trees') or []
    if len(source_rows)>last-3:raise ValueError(f'수량표 측정행은 장당 {last-3}개입니다. 표준지 단위를 나누거나 원본을 보완하세요.')
    for i in range(4,last+1):
        record=source_rows[i-4] if i-4<len(source_rows) else {}
        sh.fields({f'E{i}':record.get('species'),f'F{i}':num(record.get('dbhCm')),f'G{i}':num(record.get('heightM')),f'H{i}':num(record.get('count'))})
        # Columns A:I in this sample's 적용수종 table are three different lookups.
        # The source workbook's external six-column lookup cannot be rebound to that range.
        sh.formula(f'A{i}',f'IF(E{i}="","",IFERROR(VLOOKUP(E{i},적용수종!$A$2:$C$300,2,0),""))')
        sh.fields({f'{c}{i}':num(record.get(key)) for c,key in [('K','unitKg'),('M','branch'),('N','leaf'),('Q','yieldPct')]})
        if has(record.get('unitM3')):
            sh.put(f'I{i}',num(record['unitM3']))
        else:
            sh.formula(f'I{i}',f'IF(OR(A{i}="",COUNT(F{i}:G{i})<>2,F{i}<6,G{i}<3,INT(F{i})<>F{i},INT(G{i})<>G{i}),"",IFERROR(IF(COUNT(OFFSET(INDIRECT(A{i}&"!$A$2"),G{i}-2,F{i}-5))=1,OFFSET(INDIRECT(A{i}&"!$A$2"),G{i}-2,F{i}-5),""),""))')
        ff={'J':('HI',f'H{i}*I{i}'),'L':('HK',f'H{i}*K{i}'),'O':('LMN',f'ROUND(L{i}*SUM(M{i},N{i}),4)'),'P':('JMN',f'ROUND(J{i}*SUM(M{i},N{i}),4)'),'R':('LQ',f'L{i}-(L{i}*Q{i}%)'),'S':('JQ',f'J{i}-(J{i}*Q{i}%)'),'T':('FLR',f'IF(F{i}>10,L{i}-R{i},0)'),'U':('FJS',f'IF(F{i}>10,J{i}-S{i},0)'),'V':('FLOR',f'IF(F{i}<=10,L{i}+O{i},O{i}+R{i})'),'W':('FJPS',f'IF(F{i}<=10,J{i}+P{i},P{i}+S{i})')}
        for c,(deps,expr) in ff.items():
            refs=','.join(f'{k}{i}' for k in deps)
            sh.formula(c+str(i),f'IF(COUNT({refs})={len(deps)},{expr},"")')
    for c in 'HJLOPRSTUVW':
        sh.formula(c+str(total),f'IF(OR(COUNT(H4:H{last})=0,COUNT({c}4:{c}{last})<>COUNT(H4:H{last})),"",SUM({c}4:{c}{last}))')
    area='G'+str(heading+2);sample='G'+str(heading+3)
    sh.put(area,ha(plot.get('areaM2')));sh.put(sample,num(plot.get('sampleAreaM2')));sh.put('I'+str(heading+9),plot.get('site') or plot.get('workbookSite') or (work.get('site') if plot else None));sh.put('A'+str(heading+9),dt(plot.get('date')))
    for k,c in [(2,'J'),(3,'H'),(4,'U'),(5,'T'),(6,'W'),(7,'V')]:
        a='K'+str(heading+k);sh.formula(a,f'IF(OR({area}="",{sample}="",{sample}=0,{c}{total}=""),"",{c}{total}*{area}*10000/{sample})')
    for k,j in [(4,2),(5,3),(6,4),(7,5),(8,6),(9,7)]:
        a='K'+str(heading+j);sh.formula('G'+str(heading+k),f'IF(OR({a}="",{area}="",{area}=0),"",{a}/{area})')
    distinct=list(dict.fromkeys(x.get('species') for x in source_rows if x.get('species')))
    if len(distinct)>6:raise ValueError('한 수량표의 수종별 요약은 6종까지입니다. 표준지를 확인하세요.')
    for ix in range(6):
        row=headsum+2+ix;s='H'+str(row);sh.put(s,distinct[ix] if ix<len(distinct) else None)
        for c,detail in zip('IJKL','TUVW'):sh.formula(c+str(row),f'IF(OR({s}="",{detail}{total}=""),"",SUMIF(E4:E{last},{s},{detail}4:{detail}{last}))')
        for a,b in zip('MNOPQRST','IJKLIJKL'):
            amt=f'{b}{row}*10000/{sample}'+(f'*{area}' if a in 'QRST' else '')
            sh.formula(a+str(row),f'IF(OR({s}="",{b}{row}="",{area}="",{sample}="",{sample}=0),"",{amt})')
    lastsum=headsum+8
    for c in 'IJKLMNOPQRST':sh.formula(c+str(lastsum),f'IF(COUNT({c}{headsum+2}:{c}{lastsum-1})=0,"",SUM({c}{headsum+2}:{c}{lastsum-1}))')

def relative_links(sheet,parts,sheetpath,atts):
    usable=[]
    for a in atts:
        n=a.get('archive_path') or a.get('relative_path') or ''
        if not n:continue
        p=PurePosixPath(str(n).replace('\\','/'))
        if p.is_absolute() or '..' in p.parts or ':' in p.as_posix():continue
        usable.append((a.get('name') or p.name,p.as_posix()))
    if not usable:return False
    sheet.put('A1','첨부 원본')
    links=ET.Element(X+'hyperlinks');nextel=next((el for el in sheet.r if el.tag in {X+'printOptions',X+'pageMargins',X+'pageSetup',X+'headerFooter',X+'drawing',X+'extLst'}),None)
    sheet.r.insert(sheet.r.index(nextel) if nextel is not None else len(sheet.r),links)
    rfile=posixpath.join(posixpath.dirname(sheetpath),'_rels',posixpath.basename(sheetpath)+'.rels')
    rel=xml(parts[rfile]) if rfile in parts else ET.Element(PK+'Relationships',nsmap={None:PK[1:-1]})
    for i,(name,target) in enumerate(usable,1):
        addr=f'C{i+2}';sheet.put(addr,name);rid='rIdFile'+str(i)
        ET.SubElement(links,X+'hyperlink',ref=addr,attrib={R+'id':rid})
        ET.SubElement(rel,PK+'Relationship',Id=rid,Type=NS+'/hyperlink',Target=quote(target,safe='/.-_'),TargetMode='External')
    # Excel resolves external hyperlink addresses relative to the workbook's folder.
    rfile=posixpath.join(posixpath.dirname(sheetpath),'_rels',posixpath.basename(sheetpath)+'.rels');parts[rfile]=dump(rel)
    dim=sheet.r.find(X+'dimension')
    if dim is not None:dim.set('ref','A1:G'+str(max(181,len(usable)+2)))
    return True
def add_attachment_previews(sheets, paths, wbn, wb, parts, attachments, notes, listed_files=0, data=None):
    from collect_attach13 import load_previews
    xdr='http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing'
    draw='http://schemas.openxmlformats.org/drawingml/2006/main'
    tag=lambda ns,n:'{'+ns+'}'+n
    previews=load_previews(parts,attachments,data or {},notes)
    if not previews:
        return
    types = xml(parts['[Content_Types].xml'])
    if not any(c.get('Extension')=='jpeg' for c in types):
        ET.SubElement(types,CT+'Default',Extension='jpeg',ContentType='image/jpeg')
    defined = wb.find(X+'definedNames')
    if defined is None:
        defined = ET.Element(X+'definedNames')
        wb.insert(wb.index(wbn)+1,defined)
    link_count = max(listed_files,len(sheets['기타첨부'].r.findall('./'+X+'hyperlinks/'+X+'hyperlink')))
    for group_no, (name, entries) in enumerate(previews.items(),1):
        sheet=sheets[name]
        info=next(n for n in wbn if n.get('name')==name)
        info.attrib.pop('state',None)
        root=ET.Element(tag(xdr,'wsDr'),nsmap={'xdr':xdr,'a':draw,'r':R[1:-1]})
        drawrels=ET.Element(PK+'Relationships',nsmap={None:PK[1:-1]})
        # Match the sample's existing scan frames. The first 기타첨부 page also carries its source list.
        period, lastcol, maxwidth = {'기타첨부':(52,'I',605),'원목생산업':(45,'J',610),'자격증':(33,'L',610)}[name]
        start=4+link_count if name=='기타첨부' else (15 if name=='자격증' else 1)
        if name=='기타첨부' and period-(start-1)%period < 18:
            start=1+period*((start-1)//period+1)
        default_height=float(sheet.r.find(X+'sheetFormatPr').get('defaultRowHeight','15'))
        final_row = start
        for ordinal,(kind, filename, page, (iw,ih), imgpath) in enumerate(entries,1):
            if ordinal>1:
                start=1+period*((start-1)//period+1)
            bottom=period*((start-1)//period+1)
            label=f'{filename} · {page}쪽' if not kind or kind=='기타 증빙' else f'{kind} · {filename} · {page}쪽'
            sheet.put('A'+str(start),label)
            firstrow=start+1
            height=sum((float(sheet.rows[n].get('ht',default_height)) if n in sheet.rows else default_height)*96/72 for n in range(firstrow,bottom))-10
            if name=='자격증' and ordinal==1:
                height=min(height,390)
            ratio=min(maxwidth/iw,max(1,height)/ih)
            anchor=ET.SubElement(root,tag(xdr,'oneCellAnchor'))
            origin=ET.SubElement(anchor,tag(xdr,'from'))
            for k,value in [('col',0),('colOff',4*9525),('row',firstrow-1),('rowOff',2*9525)]:
                ET.SubElement(origin,tag(xdr,k)).text=str(value)
            ET.SubElement(anchor,tag(xdr,'ext'),cx=str(max(1,round(iw*ratio*9525))),cy=str(max(1,round(ih*ratio*9525))))
            pic=ET.SubElement(anchor,tag(xdr,'pic')); props=ET.SubElement(pic,tag(xdr,'nvPicPr'))
            ET.SubElement(props,tag(xdr,'cNvPr'),id=str(ordinal),name=f'첨부 {ordinal}',descr=label)
            pf=ET.SubElement(props,tag(xdr,'cNvPicPr'));ET.SubElement(pf,tag(draw,'picLocks'),noChangeAspect='1')
            fillpic=ET.SubElement(pic,tag(xdr,'blipFill'));rid=f'rId{ordinal}'
            ET.SubElement(fillpic,tag(draw,'blip'),attrib={R+'embed':rid})
            stretch=ET.SubElement(fillpic,tag(draw,'stretch'));ET.SubElement(stretch,tag(draw,'fillRect'))
            shape=ET.SubElement(pic,tag(xdr,'spPr'));geom=ET.SubElement(shape,tag(draw,'prstGeom'),prst='rect');ET.SubElement(geom,tag(draw,'avLst'))
            ET.SubElement(anchor,tag(xdr,'clientData'))
            ET.SubElement(drawrels,PK+'Relationship',Id=rid,Type=NS+'/image',Target='../media/'+posixpath.basename(imgpath))
            final_row=bottom
        drawing_path=f'xl/drawings/case{group_no}.xml'
        parts[drawing_path]=dump(root)
        parts[f'xl/drawings/_rels/case{group_no}.xml.rels']=dump(drawrels)
        from collect_original import merge_preview
        if merge_preview(parts,sheet.r,paths[name],root,drawrels,dump,xml):
            del parts[drawing_path]
            del parts[f'xl/drawings/_rels/case{group_no}.xml.rels']
        else:
            ET.SubElement(types,CT+'Override',PartName='/'+drawing_path,ContentType='application/vnd.openxmlformats-officedocument.drawing+xml')
            sheet_path=paths[name];rp=posixpath.join(posixpath.dirname(sheet_path),'_rels',posixpath.basename(sheet_path)+'.rels')
            sheetrels=xml(parts[rp]) if rp in parts else ET.Element(PK+'Relationships',nsmap={None:PK[1:-1]})
            ET.SubElement(sheetrels,PK+'Relationship',Id='rIdCaseDrawing',Type=NS+'/drawing',Target='../drawings/'+posixpath.basename(drawing_path))
            parts[rp]=dump(sheetrels)
            dnode=ET.Element(X+'drawing',attrib={R+'id':'rIdCaseDrawing'})
            before=next((el for el in sheet.r if el.tag in {X+'legacyDrawing',X+'legacyDrawingHF',X+'picture',X+'oleObjects',X+'controls',X+'webPublishItems',X+'tableParts',X+'extLst'}),None)
            sheet.r.insert(sheet.r.index(before) if before is not None else len(sheet.r),dnode)
        local_id=str(list(wbn).index(info))
        area=next((n for n in defined if n.get('name')=='_xlnm.Print_Area' and n.get('localSheetId')==local_id),None)
        if area is None:area=ET.SubElement(defined,X+'definedName',name='_xlnm.Print_Area',localSheetId=local_id)
        area.text="'"+name+"'!$A$1:$"+lastcol+"$"+str(final_row)
        dim=sheet.r.find(X+'dimension')
        if dim is not None:
            endrow=max(final_row,max(sheet.rows,default=1))
            dim.set('ref','A1:'+lastcol+str(endrow))
    parts['[Content_Types].xml']=dump(types)

def fill(template,out,data,attachments=None):
    from collect_original import resolve
    from attachment_pack import application_title
    source, mode = resolve(template,data)
    if Path(out).resolve() == Path(template).resolve():
        raise ValueError('원본과 결과 경로를 분리하세요.')
    notes = _fill_original(source,out,data,attachments)
    return [f'{application_title("collect",data.get("mode"))} 적용 서식 · {source.name} ({mode})', *notes]


def _fill_original(template,out,data,attachments=None,portable=False):
    from collect_original import replace_old_evidence, use_original_formulas
    t=Path(template);out=Path(out)
    if out.resolve()==t.resolve():raise ValueError('원본과 결과 경로를 분리하세요.')
    with ZipFile(t) as z:parts={n:z.read(n) for n in z.namelist() if not n.endswith('/')}
    wb=xml(parts['xl/workbook.xml']);rels=xml(parts['xl/_rels/workbook.xml.rels']);types=xml(parts['[Content_Types].xml'])
    relmap={n.get('Id'):n.get('Target') for n in rels}
    wbn=wb.find(X+'sheets');names=[s.get('name') for s in wbn]
    required={'허가신청서','미이용예정수량조사서','집계표','수량표','위임장 ','자격증','적용수종','전환계수','조재율표','기타첨부','원목생산업'}
    if len(names) not in (46,47,52) or not required.issubset(names):raise ValueError('지정 수집 샘플 3종 중 하나를 선택하세요. 시트 구성이 다릅니다.')
    ssxml=xml(parts['xl/sharedStrings.xml']);shared=[''.join(t.text or '' for t in si.iter(X+'t')) for si in ssxml]
    paths={}
    sheets={}
    NativeSheet=use_original_formulas(Sheet)
    for sh in wbn:
        n=sh.get('name');target=relmap[sh.get(R+'id')];path=target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join('xl',target))
        paths[n]=path;sheets[n]=NativeSheet(xml(parts[path]),shared,n,portable)
    s,u=sheets['허가신청서'],sheets['미이용예정수량조사서']
    if any(re.sub(r'\s+','',w.value(a))!=v for w,a,v in [(s,'B18','임산물소재지'),(s,'B24','벌채면적(㎡)'),(u,'O24','합계'),(u,'R24','침엽수'),(u,'U24','활엽수')]):raise ValueError('신청서 위치·단위가 지정 수집 양식과 다릅니다.')
    replace_old_evidence(parts,wb,rels,types,sheets,portable)
    parts['xl/_rels/workbook.xml.rels']=dump(rels)
    parts['[Content_Types].xml']=dump(types)
    calc=wb.find(X+'calcPr')
    if calc is not None:
        calc.set('fullCalcOnLoad','1')
        calc.set('forceFullCalc','1')
    notes=set_forms(s,u,data)
    allplots=data.get('plots') or []
    plotnames=[n for n in names if re.fullmatch(r'수량표(?: \(\d+\))?',n)]
    if len(allplots)>len(plotnames):raise ValueError(f'현재 선택한 양식은 수량표 {len(plotnames)}장입니다. 초과 표준지는 별도로 분리해 주세요.')
    if len(data.get('speciesRows') or [])>6:raise ValueError('기본 조사서 수종행은 6개입니다. 수종별 현황을 분리해 주세요.')
    from plot_values import finish_plot, reference_tables
    lookup=reference_tables(sheets) if allplots else {}
    for i,name in enumerate(plotnames):
        plot=allplots[i] if i<len(allplots) else {}
        sh=sheets[name]
        set_plot(sh,plot,data)
        if plot:
            heading=next(int(a[1:]) for a in sh.cs if re.fullmatch('E[0-9]+',a) and '수량요약표' in re.sub(r'\s+','',sh.value(a)))
            finish_plot(sh,plot,heading,lookup)
    species_pairs=sorted({(r['surveySpecies'],r['species']) for p in allplots for r in p.get('trees',[]) if r.get('surveySpecies') and r['surveySpecies']!=r.get('species')})
    if species_pairs:
        notes.append('소반별 면적·흉고·수고·본수·단재적이 일치한 행의 수종 표기(실측결과서 / 현장 수량표): '+', '.join(a+' / '+b for a,b in species_pairs)+'. 출력은 현장 수량표의 수종명을 따릅니다.')
    if any(p.get('sourceKind')=='실측결과서' for p in allplots):
        notes.append('실측결과서의 본수 × 단재적으로 재적을 계산했습니다. 단목중량은 현장 수량표 원문값을 우선했습니다. 값이 없는 행은 지정 샘플에서 해당 수종의 비중이 확인될 때 단재적(㎥) × 비중 × 1,000으로 개별 단목중량(kg)을 계산합니다. 이 과정은 최종 신고 중량 환산과 별개입니다. 가지·잎 계수와 조재율은 수종을 표와 대조할 수 있는 행에 적용했습니다.')
    set_summary(sheets['집계표'],data)
    from quantities13 import restore
    restored_plots=restore(sheets,data,attachments,notes)
    if not data.get('speciesRows') and not allplots and not restored_plots:notes.append('수종별·표준지별 입력 근거가 없어 조사서 세부행과 측정 수량표는 공란입니다. 원문 조사자료로 보완하세요.')
    if not data.get('surveyDate') or not data.get('surveyor'):notes.append('조사서 작성일·실제 조사자·자격·서명을 확인하세요.')
    src=sheets['표지'];src.reset(lambda a,c:a in strings('A2 A3 B8 B9 B10 B11 B12'));src.put('A5',dt(data.get('surveyDate')))
    sh=sheets['조사개요 및 방법'];sh.reset(lambda a,c:a in strings('A2 A4 A5 A6 D6 A8 A11 A17') or 29<=int(re.search(r'\d+',a)[0])<=35);sh.put('C5',data.get('site'));sh.put('C6',ha(data.get('collectAreaM2')))
    sh=sheets['위임장 '];sh.reset(lambda a,c:a in strings('A1 A7 D7 D10 D13 D16 A19 D19 D22 D25 D28 A31 A34 O38 Q38 S38 Q41 U41 AC41 Q44 U44 AC44'));sh.put('J31',data.get('site'))
    # Grantor details belong to the attached parcel's letter. The delegate is the
    # chosen sample's party. Previous signatures, execution dates and IDs stay blank.
    profile=data.get('_sampleProfile') or {}
    delegate=data.get('_delegate') or {}
    def profile_value(key):
        entry=delegate.get(key) or profile.get(key) or {}
        return entry.get('value','') if isinstance(entry,dict) else entry
    delegate_company=profile_value('delegateCompany') or data.get('agentCompany')
    sh.fields({'J7':data.get('grantor'),'J10':data.get('grantorRepresentative'),
               'J16':data.get('grantorAddress'),'J19':delegate_company,
               'J22':profile_value('delegateRep') or data.get('agentRepresentative'),
               'J25':profile_value('delegateReg'),'J28':profile_value('delegateAddress') or data.get('agentAddress'),
               'V41':data.get('grantor'),'V44':delegate_company})
    sh=sheets['자격증'];sh.reset(lambda a,c:a in strings('A1 A5 A6 A7 A8 A9'));sh.fields({'F5':data.get('surveyLicense'),'F6':data.get('surveyorGrade'),'F7':data.get('surveyor')})
    for nm in ('원목생산','원목생산업','기타첨부'):
        if nm in sheets:sheets[nm].reset(lambda a,c:False)
    for nm,lim in [('3-0-1',22),('재선충양식',12)]:
        sh=sheets[nm]
        sh.reset(lambda a,c: (int(re.search(r'\d+',a)[0])<=3 and c.get('t') in ('s','inlineStr')) or (int(re.search(r'\d+',a)[0])>lim and addr_col(a) in ['A','B','I','L','R'] and c.get('t') in ('s','inlineStr')))
    add_attachment_previews(sheets,paths,wbn,wb,parts,attachments or [],notes,0,data)
    used=set()
    for nm,sh in sheets.items():
        for c in sh.cs.values():
            if c.get('t')=='s' and c.findtext(X+'v') is not None:used.add(int(c.findtext(X+'v')))
        if nm in {'허가신청서','미이용예정수량조사서','집계표','표지','조사개요 및 방법','위임장 ','자격증','원목생산','원목생산업','기타첨부','3-0-1','재선충양식',*plotnames}:
            parts[paths[nm]]=dump(sh.r)
    for i,elem in enumerate(ssxml):
        if i not in used:
            for child in list(elem):elem.remove(child)
            ET.SubElement(elem,X+'t')
    parts['xl/sharedStrings.xml']=dump(ssxml);parts['xl/workbook.xml']=dump(wb)
    if 'docProps/core.xml' in parts:
        core=xml(parts['docProps/core.xml'])
        for el in list(core):
            if el.tag.split('}')[-1] in ('creator','lastModifiedBy','description','keywords','subject','title'):core.remove(el)
        parts['docProps/core.xml']=dump(core)
    if 'docProps/app.xml' in parts:
        prop=xml(parts['docProps/app.xml'])
        for el in list(prop):
            if el.tag.split('}')[-1] in ('Company','Manager','TitlesOfParts','HeadingPairs','HyperlinkBase'):prop.remove(el)
        parts['docProps/app.xml']=dump(prop)
    out.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(suffix='.xlsx',dir=out.parent);os.close(fd)
    try:
        with ZipFile(tmp,'w',ZIP_DEFLATED,compresslevel=3) as z:
            for name,b in parts.items():z.writestr(name,b)
        with ZipFile(tmp) as z:
            if z.testzip() is not None:raise ValueError('수집 양식 ZIP 검산 실패')
        os.replace(tmp,out)
    finally:
        if os.path.isfile(tmp):os.unlink(tmp)
    return notes


