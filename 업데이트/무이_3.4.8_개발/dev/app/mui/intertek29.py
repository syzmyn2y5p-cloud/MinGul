import ctypes
import pypdfium2 as fp

import re
def _rows(page):
    """Read baselines by column. Never use PDF stream order or specification thresholds."""
    text = page.get_textpage()
    lines = {}
    try:
        if text.count_chars() > 30000: return []
        dx,dy=ctypes.c_double(),ctypes.c_double()
        for i in range(text.count_chars()):
            c = chr(fp.raw.FPDFText_GetUnicode(text,i))
            if c.isspace() or c == '\x00':continue
            if not fp.raw.FPDFText_GetCharOrigin(text,i,dx,dy):continue
            x,y=dx.value,dy.value
            if y < 240:continue
            key=round(y)
            lines.setdefault(key,[]).append((x,c))
    finally:
        text.close()
    rows=[]
    for k in sorted(lines, reverse=True):
        if rows and rows[-1][0]-k<=1: rows[-1][1].extend(lines[k])
        else:rows.append((k,lines[k]))
    return [(y,sorted(v,key=lambda z:z[0])) for y,v in rows]
def _col(row,a=0,b=620):
    return ''.join(c for x,c in row if a<=x<b)

from datetime import date
import threading

_LOCK = threading.RLock()
_MON = {'JAN':1,'FEB':2,'MAR':3,'APR':4,'MAY':5,'JUN':6,
        'JUL':7,'AUG':8,'SEP':9,'OCT':10,'NOV':11,'DEC':12}
_METALS={'As':'비소','Cd':'카드뮴','Cr':'크롬','Cu':'구리','Pb':'납','Hg':'수은','Ni':'니켈','Zn':'아연'}
_LAB={'Diameter':'지름','Length':'길이','Bulkdensity':'겉보기밀도','Totalmoisture':'수분','Ash':'회분',
      'Fines':'미세분','Durability':'내구성','Mechanicaldurability':'내구성','Grosscalorificvalue':'고위발열량',
      'Netcalorificvalue':'저위발열량','Sulfur':'황','Chlorine':'염소','Nitrogen':'질소',
      'DeformationTemperature':'회융점(DT)','Deformationtemperature':'회융점(DT)',
      'MaterialAppearance':'이물질','Othersubstance':'이물질','Carbon':'탄소','Hydrogen':'수소',
      'Volatilematter':'휘발분','Fixedcarbon':'고정탄소','Biomasscontent':'바이오매스 함량',
      'DNAtest(RiceDNA)':'쌀 DNA','DNAtest(RubberTreeDNA)':'고무나무 DNA',
      '<3.15mm':'분쇄 입도 <3.15 mm','<2.0mm':'분쇄 입도 <2.0 mm','<1.0mm':'분쇄 입도 <1.0 mm'}
_OXIDES=['SiO2','Al2O3','Fe2O3','CaO','MgO','Na2O','K2O','P2O5','TiO2','SO3']
_PRINCIPAL={'지름','길이','겉보기밀도','수분','회분','미세분','내구성','고위발열량','저위발열량','황','염소','질소'}

def _page_data(page):
    tp=page.get_textpage()
    try:
        text=re.sub(r'\s+','',tp.get_text_bounded()).upper()
    finally:
        tp.close()
    if not ('REPORTOFANALYSIS' in text and 'INTERTEK' in text and 'TESTRESULT' in text):
        return None
    rows=_rows(page)
    s='\n'.join(_col(r) for _,r in rows)
    head=re.search(r'REPORTNO[.:]+(KR[A-Z0-9-]+)DATE:([A-Z]+)\.?(\d{1,2}),(\d{4})',s.upper())
    if not head or not any(_col(r,346,428)=='TESTRESULT' and _col(r).startswith('TESTITEM') for _,r in rows):
        return None
    no,m,d,y=head.groups()
    dt=date(int(y),_MON[m[:3]],int(d)).isoformat()
    amendment=re.search(r'AMENDMENTTOREPORT[,.:]*(KR[A-Z0-9-]+)',text)
    if amendment and re.fullmatch(re.escape(amendment[1])+r'-R\d+',no):
        s+='\nAMENDS:'+amendment[1]
    return no,dt,s,rows

def _value(raw):
    if raw in ('Negative','Positive'):return '음성' if raw=='Negative' else '양성'
    m=re.fullmatch(r'(Lessthan|<|≤|>)?(\d+(?:\.\d+)?)',raw)
    if not m:return None
    op,n=m.groups()
    if op:return ('<' if op=='Lessthan' else op)+n
    return float(n) if '.' in n else int(n)

def _items(rows,rec):
    old=rec['company']=='한국서부발전'
    stop=250 if old else 219
    labels=[(y,_col(row,0,stop)) for y,row in rows]
    in_table=False
    for i,(y,row) in enumerate(rows):
        name=labels[i][1]
        if name=='TESTITEM':in_table=True;continue
        if name.startswith(('-Remark','-ENDOF','-TOBE')):break
        if not in_table:continue
        val=_value(_col(row,346,428))
        if val is None:continue
        unit=_col(row,stop,322 if old else 278)
        if not name:
            name=next((n for yy,n in labels if abs(yy-y)<=8 and (
                ('calorificvalue' in n and unit in ('kcal/kg','J/g')) or (unit=='℃' and 'Deformation' in n)
                or (unit=='%' and ('Biomasscontent' in n or 'DNAtest' in n)))), '')
        basis=''
        if unit=='mg/kg':
            metal=next((s for s in _METALS if name.endswith(s)),None)
            if metal is None:continue
            key=_METALS[metal]
            basis='건조'
        elif unit=='%' and name in _OXIDES+['FeO','NaO','KO','PO','TiO','SO','SiO','AlO']:
            # PDF 기준선 아래에 놓인 화학식 아래첨자를 같은 항목으로 복원한다.
            if name not in _OXIDES:
                sub=next((n for yy,n in labels if y-4<=yy<y and n.isdigit()),'')
                name=next((s for s in _OXIDES if re.sub(r'\d','',s)==name and re.sub(r'\D','',s)==sub),'')
            if not name:continue
            key='회분 중 '+name
            basis='건조'
        else:
            name=name.lstrip(';')
            plain=name if name.startswith('DNAtest') else name.split('(')[0]
            key=_LAB.get(plain)
            if not key:continue
            if 'Airdriedbasis' in name:basis='기건'
            elif 'Drybasis' in name:basis='건조'
            elif 'Asreceivedbasis' in name:basis='인수'
            if key in ('지름','길이') and unit!='mm':continue
            if key.endswith('발열량') and unit not in ('kcal/kg','J/g'):continue
            if key=='겉보기밀도' and not unit:
                unit=next((_col(r,stop,278) for yy,r in rows if abs(yy-y)<=3 and _col(r,stop,278).startswith('kg/m')), '')
            if key=='겉보기밀도' and unit in ('kg/m','kg/m3'):unit='kg/m³'
            if key=='겉보기밀도' and unit!='kg/m³':continue
            if basis=='기건' or (key.endswith('발열량') and basis=='건조'):key+='('+basis+')'
            if unit=='J/g':key+='(J/g)'
        if key in rec['values'] and val!=rec['values'][key]:
            rec['status']='보류'
            rec['note']+=' · 동일 항목에 다른 값 존재'
            continue
        rec['values'][key]=val
        rec['units'][key]='판정' if val in ('음성','양성') else unit
        rec['bases'][key]=basis

def _metadata(text,no,dt):
    t=text.upper()
    def get(rx):
        m=re.search(rx,t)
        return m.group(1) if m else ''
    note=[]
    month='';basis=''
    if 'KOREASOUTH-EASTPOWER' in t and 'PRODUCT:WOODPELLET' in t:
        company='한국남동발전'
        contract=get(r'CONTRACTNUMBER:([A-Z0-9.\-]+)').replace('WOODPELLET','WOOD PELLET')
        supplier=get(r'SUPPLIER:([A-Z]+)')
        supplier={'EMAX':'이맥스(EMAX)','EMAXPOWER':'이맥스파워','EMAXSYSTEM':'이맥스시스템','RDM':'알디엠산업개발'}.get(supplier,supplier)
        sample=get(r'SAMPLENO[.:]+([A-Z0-9-]+)')
        sm=re.search(r'DATEOFSAMPLING:FROM\d{1,2}TO\d{1,2}([A-Z]+)\.?(\d{4})',t)
        if sm and sm[1][:3] in _MON:
            month=f'{sm[2]}-{_MON[sm[1][:3]]:02}'
            basis='시료채취월'
        if '-R' in no:note.append('개정 성적서')
    elif 'KOREAWESTERNPOWER' in t and '우드펠릿' in t:
        company='한국서부발전'
        supplier='에코에너지원' if 'CLIENT:ECOENERGYONE' in t else ''
        contract=get(r'\[([A-Z0-9-]+)\]').replace('FORESTFUEL','Forest Fuel')
        sample=get(r'RECEIPTNO[.:]+(EE[0-9-]+)')
        lot=get(r'(\d+롯트)')
        if lot:sample+=' · '+lot
        sm=re.search(r'SAMPLEDETAIL:(\d{1,2})/\d{1,2}~(\d{1,2})/\d{1,2}',t)
        if sm and sm[1]==sm[2] and 1<=int(sm[1])<=12 and int(sm[1])<=int(dt[5:7]):
            month=f'{dt[:4]}-{int(sm[1]):02}'
            basis='시료 대상월'
            note.append('Sample detail 기준 · 연도는 발급연도')
    else:return None
    if not month:
        month=dt[:7];basis='발급월'
        note.append('시료월 미확인')
    return dict(no=no,company=company,lab='인터텍',supplier=supplier,contract=contract,
                sample=sample,sampleGroup=sample,supersedes=get(r'AMENDS:(KR[A-Z0-9-]+)'),date=dt,kind='사후검사' if '-UE-' in no else '성분검사',
                month=month,basis=basis,status='확인',note=' · '.join(note),values={},units={},bases={})

def parse(blob:bytes,path:str)->list[dict]:
    """인터텍 KOEN/KOWEPO 시험성적서. 묶음 안에서도 성적서 번호로만 페이지를 연결한다."""
    if not blob.startswith(b'%PDF') or len(blob)>80*1024*1024:return []
    if not (re.search(r'KR\s*\d{2,3}[- _]|인터텍|Intertek|분석보고서|성적서|사후검사|대금청구',path,re.I)
            or b'Intertek' in blob or b'intertek' in blob):return []
    records={};pages={}
    with _LOCK:
        doc=fp.PdfDocument(blob)
        try:
            for j in range(min(100,len(doc))):
                page=doc[j]
                try:data=_page_data(page)
                finally:page.close()
                if not data:continue
                no,dt,txt,rows=data
                if no not in records:
                    rec=_metadata(txt,no,dt)
                    if not rec:continue
                    records[no]=rec
                    pages[no]=[]
                rec=records[no]
                _items(rows,rec)
                pages[no].append(j+1)
        finally:doc.close()
    result=[]
    for no,rec in records.items():
        nums=pages[no];rec['page']=str(nums[0]) if len(nums)==1 else f'{nums[0]}~{nums[-1]}'
        if not rec['values']:continue
        if rec['kind']=='사후검사' and not _PRINCIPAL.issubset(rec['values']):
            rec['status']='보류'
            rec['note']+=' · 주요 결과 누락'
        result.append(rec)
    return result

