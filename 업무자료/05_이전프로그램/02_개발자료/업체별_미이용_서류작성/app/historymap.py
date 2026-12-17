"""Labelled cells from completed Korean company applications, with source locations."""
import re
from extract import COLLECT, SURVEY, CONTRACT, CERTAPP, PERMIT, add, cleanstr, compact, flat, dates, sheet_date, parcel_anchor

PURPOSES=('수확','수종갱신','숲가꾸기','산지개발','산림병해충 방제','도시숲·생활숲·가로수','산불 피해목','풍해·수해·설해 피해목','기타')
MODES={'허가신청서':'신규허가','변경허가신청서':'변경허가','변경신고서':'변경신고'}
MARK=r'(?:\[\s*[√✓✔vV●■]\s*\]|[☑☒])'

def checked(out,sheet,cells,addresses,options,key,role):
    for addr in addresses:
        raw=str(cells.get(addr,''))
        for match in re.finditer(MARK+r'\s*([^\[☑☒□]+)',raw):
            text=re.sub('[・ᆞㆍ]','·',flat(match[1])).strip()
            for name,value in options.items():
                if text==flat(name):
                    add(out,key,value,sheet+'!'+addr,raw,role)
                    break

def receiver(out,sheet,cells,addrs,role):
    # Preserve all parts of the literal recipient field (e.g. A30='장 흥 군', C30='수').
    text=flat(''.join(str(cells.get(k,'')) for k in addrs))
    if not text.endswith('귀하'):return
    value=text[:-2]
    if re.fullmatch(r'[가-힣·]{2,32}(?:시장|군수|구청장|도지사|청장|국유림관리소장|지방산림청장|관리소장)',value):
        add(out,'authority',value,sheet+'!' + '+'.join(addrs),'수신 '+value,role)

def enrich_collection(sheet,cells,old):
    out=[]
    checked(out,sheet,cells,('F2','F3','F4'),MODES,'mode',COLLECT)
    start=17 if old else 19
    checked(out,sheet,cells,['D'+str(n) for n in range(start,start+4)],{k:k for k in PURPOSES},'purpose',COLLECT)
    receiver(out,sheet,cells,('A38',) if old else ('A40','B40','C40'),COLLECT)
    for addr,first,last in [(('D14' if old else 'D16'),'harvestFrom','harvestTo'),(('D27' if old else 'D30'),'planFrom','planTo')]:
        raw=cells.get(addr,'');found=dates(raw)
        if len(found)==2:
            add(out,first,found[0],sheet+'!'+addr,raw,COLLECT)
            add(out,last,found[1],sheet+'!'+addr,raw,COLLECT)
        elif len(found)==1:
            normalized=flat(raw)
            if re.search(r'(?:승인|허가)일(?:로)?부터|^~|까지$',normalized):
                add(out,last,found[0],sheet+'!'+addr,raw,COLLECT)
            elif re.search(r'부터$|~$',normalized):
                add(out,first,found[0],sheet+'!'+addr,raw,COLLECT)
    return out

def enrich_certificate(sheet,cells,offset):
    out=[]
    checked(out,sheet,cells,['D'+str(n+offset) for n in (12,13,14)],{k:k for k in PURPOSES},'purpose',CERTAPP)
    receiver(out,sheet,cells,[col+str(30+offset) for col in ('A','B','C','D')],CERTAPP)
    return out

def survey_info(sheet,cells):
    out=[]
    if not (flat(cells.get('B9',''))=='소재지' and flat(cells.get('F9',''))=='지목'):return out
    def emit(key,addr,val):
        if val:add(out,key,val,sheet+'!'+addr,cells.get(addr,''),SURVEY)
    for index in range(26,36):
        if not flat(cells.get('A'+str(index),'')).startswith('작성자:'):continue
        date_addr='A'+str(index-1)
        emit('surveyDate',date_addr,sheet_date(cells.get(date_addr,'')))
        from front13 import monthly_date
        emit('surveyDateText',date_addr,monthly_date(cells.get(date_addr,'')))
        # Position of the grade, name and certificate number differs by generation.
        for col in ('G','J','M','P','R','T'):
            addr=col+str(index);v=compact(cells.get(addr,''))
            if '산림' in v and '기술' in v:emit('surveyorGrade',addr,cleanstr('surveyorGrade',v))
            if col in ('M','P','R','T') and re.fullmatch(r'[가-힣](?: *[가-힣]){1,3}',v) and not re.search('서명|작성자|기술|자격|등급',flat(v)):emit('surveyor',addr,v)
            addr=col+str(index+1);v=flat(cells.get(addr,''))
            license_no=re.fullmatch(r'\(?자격번호[:：]([A-Za-z가-힣\d-]{5,32})\)?',v)
            if license_no:emit('surveyLicense',addr,license_no[1])
        break
    for label,addr,key in [('지목','F12','landType'),('임령','J12','treeAge'),('평균가슴','M12','meanDbh'),('평균수고','Q12','meanHeight')]:
        if label not in flat(cells.get(addr[:-2]+'9','')):continue
        raw=cells.get(addr,'')
        if key in ('meanDbh','meanHeight'):
            # Composite measurements such as '26/18~40' explicitly include a range:
            # only the printed mean preceding the slash is available as a number.
            m=re.fullmatch(r'(\d+(?:\.\d+)?)(?:\s*/\s*\d+(?:\.\d+)?\s*[~-]\s*\d+(?:\.\d+)?)?',str(raw).strip())
            if m:emit(key,addr,m[1])
        elif cleanstr(key,raw):emit(key,addr,cleanstr(key,raw))
    return out

PARTY={'수집자':('collectorCompany','collectorReg','collectorAddress','collectorRep'),
       '공급처':('supplyCompany','supplyReg','supplyAddress','supplyRepresentative'),
       '유통자':('distributorCompany','distributorReg','distributorAddress','distributorRep')}

def contract_rows(sheet,cells):
    """The former five-row '수허가자 / 발급대상자 / 공급처' differs from the four-row '수집자' form."""
    out=[]
    def emit(k,addr,val):
        if val:add(out,k,val,sheet+'!'+addr,cells.get(addr,''),CONTRACT)
    for n in range(28,52):
        label=flat(cells.get('B'+str(n),''))
        if label=='발급대상자' and flat(cells.get('B'+str(n+1),''))=='(유통자)':label='유통자'
        if label not in PARTY:continue
        if not all(flat(cells.get('E'+str(n+i),'')) in allowed for i,allowed in enumerate((('상호','업체명'),('사업자번호','사업자등록번호'),('주소',),('대표이사','대표자')))):continue
        for i,key in enumerate(PARTY[label]):
            addr='F'+str(n+i);v=compact(cells.get(addr,''))
            if not v or flat(v) in ('상호','업체명','사업자번호','대표이사','미기재','해당없음','직인','0','-'):continue
            if key.endswith('Reg') and not re.fullmatch(r'\d{3}[- ]?\d{2}[- ]?\d{5}',v):continue
            emit(key,addr,cleanstr(key,v))
    for n in range(15,24):
        if '계약일자' in flat(cells.get('B'+str(n),'')):
            addr='C'+str(n);emit('contractDate',addr,sheet_date(cells.get(addr,'')))
    return out

# An old batch can supplement stable permit particulars only after a separate
# current document proves *both* permit and site. Harvest number is not a
# substitute for the biomass collection approval number.
CARRY_FIELDS={'harvestAuthority','harvestNo','harvestDate','purpose','workType','species','treeCount','logVolume','collectAreaM2','holder','permitDate','permitPlannedTotal'}
def permit_carryover(files,choices,baseline_candidates):
    active={f['id']:f for f in files if f.get('kind') in (PERMIT,CERTAPP) and not f.get('referenceReason') and not f.get('attachmentHold')}
    result=[]
    def norm_site(s):
        s=flat(s)
        for full,short in [('전라북도','전북'),('전북특별자치도','전북'),('전라남도','전남'),('경상남도','경남'),('경상북도','경북'),('충청남도','충남'),('충청북도','충북'),('강원특별자치도','강원'),('강원도','강원'),('경기도','경기')]:
            if s.startswith(full):return short+s[len(full):]
        return s
    def same_sites(historical,current):
        if len(historical)!=1 or len(current)!=1:return False
        left=next(iter(historical));right=next(iter(current))
        if left==right:return True
        pattern=r'^(전북|전남|경남|경북|충남|충북|강원|경기)?([가-힣]{1,12}(?:시|군|구).+)$'
        a,b=re.match(pattern,left),re.match(pattern,right)
        return bool(a and b and parcel_anchor(left) and a[2]==b[2] and (not a[1] or not b[1] or a[1]==b[1]))
    for source in files:
        sid=source['id'];reason=source.get('referenceReason','')
        if not ('차수' in reason or '기간' in reason) or source.get('attachmentHold') or sid not in baseline_candidates:continue
        history=baseline_candidates[sid]
        def old(key):return {flat(c['value']) for c in history if c['key']==key and not c.get('review') and not c.get('ocr')}
        sites={norm_site(s) for s in old('site')};nos=old('permitNo')
        if len(sites)!=1 or len(nos)!=1:continue
        def current(key,ident):
            return {flat(c['value']) for c in choices.get(key,[]) if c.get('id')==ident and not c.get('review') and not c.get('ocr')}
        matched=False
        for ident,f in active.items():
            if ident in baseline_candidates or re.search(r'변경|정정|취소|갱신',f['name']):continue
            if current('permitNo',ident)==nos and same_sites(sites,{norm_site(s) for s in current('site',ident)}):
                # Different approval dates identify an amendment even with a reused number.
                issued=current('permitDate',ident)
                if issued and old('permitDate') and old('permitDate')!=issued:continue
                matched=True;break
        if not matched:continue
        for c in history:
            if c['key'] not in CARRY_FIELDS or c.get('review') or c.get('ocr') or c.get('role')!=CERTAPP:continue
            # Fill missing facts only. A present-day value (including one that
            # needs review) takes precedence over a preceding batch.
            if any(x.get('id')!=sid for x in choices.get(c['key'],[])):continue
            loc=c.get('location') or c.get('loc') or ''
            result.append(dict(key=c['key'],value=c['value'],file=source['name'],id=sid,loc=loc,excerpt='동일 소재지·수집승인번호 대조 · '+c.get('excerpt',''),review=False,ocr=False))
    return result


def official_cover(role,pages):
    """An official cover/signature may span two PDF pages. Do not read unrelated enclosures."""
    from decimal import Decimal
    from extract import HARVEST
    ordered=sorted([p for p in pages if re.fullmatch(r'[12]쪽(?: \(OCR\))?',str(p.get('loc','')))],key=lambda p:(int(p['loc'][0]),bool(p.get('ocr'))))
    first=next((p for p in ordered if p['loc'].startswith('1쪽')),None)
    if not first:return []
    lines=first.get('text','').splitlines();formtitle=next((str(v) for v in lines[:16] if re.match(r'^제\s*목',v.strip())),None)
    if not formtitle:return []
    title=flat(formtitle)
    if role==PERMIT:
        if not re.match(r'^제목[:：]?미이용(?:산림)?바이오매스수집허가(?:증발급|알림|통보|승인)',title) or re.search(r'변경|취소|재발급|발급요청|발급신청',title):return []
        if not re.search(r'허가합니다|허가증을발급합니다|허가사항|허가하오니',flat(first['text'])):return []
    elif role==HARVEST:
        if not re.match(r'^제목[:：]?(?:산림경영계획)?산림사업신고수리|^제목[:：]?입목벌채허가',title):return []
    else:return []
    records=[]
    for p in ordered:
        for line in p['text'].splitlines():
            m=re.match(r'^시\s*행\s+([가-힣]{2,16}\s*[-－]\s*\d{1,8})(?=\s|$)',line)
            if m:
                records.append((p,line,m))
    if len({flat(m[1]) for _,_,m in records})>1:return []
    out=[]
    for p,line,m in records:
        k='permit' if role==PERMIT else 'harvest'
        add(out,k+'No',flat(m[1]).replace('－','-'),p['loc'],'발송 공문 · '+line,role)
        if p.get('ocr') or first.get('ocr'):out[-1]['ocr']=True
        ds=dates(line)
        if len(ds)==1:
            add(out,k+'Date',ds[0],p['loc'],'발송 공문 · '+line,role)
            if p.get('ocr') or first.get('ocr'):out[-1]['ocr']=True
    if role!=PERMIT:return out
    first_lines=[compact(x) if '\t' not in x else x.strip() for x in lines]
    hdr=next((i for i,l in enumerate(first_lines) if re.fullmatch(r'수집면적\(m2\)재적\(m3\)중량\(톤\)',flat(l).lower())),None)
    if hdr is None:return out
    window=first_lines[hdr+1:hdr+4]
    if len(window)!=3:return out
    # Locate the area/volume pair only in the exact three-column tabbed row.
    middle=window[1].split('\t')
    number=r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
    purpose=next((s for s in PURPOSES if flat(middle[0])==flat(s)),None)
    if len(middle)!=3 or not purpose or not all(re.fullmatch(number,v.strip()) for v in middle[1:]):return out
    con=re.search(r'침엽수\s+('+number+r')(?=\s|$)',window[0])
    broad=re.search(r'활엽수\s+('+number+r')(?=\s|$)',window[2])
    if not con or not broad:return out
    core=out;out=[]
    # Combine only an explicit locality in the subject and the issuer printed
    # on this same letter. No province or missing parcel is inferred.
    subjects=re.findall(r'\(([^()]*)\)',formtitle)
    villages=[x.strip() for x in subjects if parcel_anchor(x)]
    issuers=set()
    for p in ordered:
        if p.get('ocr'):continue
        for line in p['text'].splitlines()[:4]:
            if re.fullmatch(r'[가-힣]{1,10}(?:시장|군수|구청장)',flat(line)):
                issuers.add(re.sub(r'청장$|장$|수$','',flat(line)))
    if len(villages)==1 and len(issuers)==1:
        site=villages[0];issuer=next(iter(issuers))
        if not re.search(r'[가-힣]+(?:시|군|구)(?:\s|$)',site) and re.match(r'^[가-힣]+(?:읍|면|동)\s+',site):
            add(out,'site',issuer+' '+site,first['loc'],'허가 공문 제목 '+site+' · 발신 '+issuer,role)
    add(out,'purpose',purpose,first['loc'],window[1],role)
    add(out,'collectAreaM2',middle[1].strip().replace(',',''),first['loc'],first_lines[hdr]+' · '+window[1],role)
    total=sum(Decimal(x[1].replace(',','')) for x in (con,broad))
    add(out,'permitPlannedTotal',format(total,'f'),first['loc'],f'허가수량 중량(톤) · 침엽수 {con[1]} + 활엽수 {broad[1]}',role)
    ends=dates(window[2])
    if len(ends)==1 and ('~' in window[2] or '까지' in window[2]):add(out,'permitEnd',ends[0],first['loc'],window[2],role)
    if first.get('ocr'):
        for x in out:x['ocr']=True
    return core+out
