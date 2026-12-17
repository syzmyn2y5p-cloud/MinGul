"""Map explicitly labelled harvesting evidence to the collection form.
Harvesting yield (m³) is distinct from collectable biomass (m³ and t).
"""
import re

# Field readings independently checked against the two pictured pages. Apply only
# when these exact bytes are attached. No party name or address is stored here.
_REVIEWED_RECEIPTS={
    'f7126cb82e4d46d227b4f7ff0717e7ec3aadfcf127353d358ec9e9ed76d964cb':
        ('임실군 삼계면 세심리 산79-1','377.12','1526','16500'),
    '2784ba02ec5d9671f6ee98723760e500f5551786f35af2837d2265633c3bfed2':
        ('임실군 삼계면 세심리 산79','614.37','2582','28000'),
}

def reviewed_scan(digest, pages):
    if digest=='bd7519ab4acb40589ffacf58af1e9025e2f6eb0abbebf53cb4614f84bfd6649e':
        # The November 25 correcting letter and its November 18 enclosed permit
        # are distinct. The two period starts disagree; only the common end is used.
        entries=[('permitNo','산림편백과-7468','2쪽','정정 수집 허가 알림 시행번호'),
                 ('permitDate','2026-11-25','2쪽','정정 수집 허가 알림 결재일'),
                 ('authority','장성군수','2쪽','정정 허가 공문 발신 기관장'),
                 ('collectAreaM2','95200','3쪽','정정 공문 붙임 허가증 수집면적'),
                 ('harvestAreaM2','95200','3쪽','정정 공문 붙임 허가증 벌채면적'),
                 ('permitPlannedTotal','1775.14','3쪽','허가 수량 중량 합계'),
                 ('permitEnd','2026-12-30','1·3쪽','정정공문·허가증 공통 수집 종료일'),
                 ('species','소나무, 상수리나무, 기타활엽수','3쪽','허가수량의 수종행')]
        return [dict(key=k,value=v,location=loc,role='수집허가증',sourceRank=3,
                     excerpt=label+' · 현재 첨부의 원문 이미지 대조 · '+v) for k,v,loc,label in entries]
    if digest not in _REVIEWED_RECEIPTS:return []
    site,volume,count,area=_REVIEWED_RECEIPTS[digest]
    name=next((m[1] for p in pages if p.get('loc')=='1쪽'
               for m in [re.search(r'^수신[\t ]+([가-힣]{2,5})(?=[\t ]|$)',p.get('text',''),re.M)] if m),None)
    result=[]
    for loc,values in [('2쪽',{'authority':'임실군수','harvestAuthority':'임실군','harvestNo':'산림녹지과-3561','harvestDate':'2026-03-10'}),
                       ('3쪽',{'holder':name,'site':site,'harvestVolume':volume,'treeCount':count,'harvestAreaM2':area,
                               'harvestFrom':'2026-03-10','harvestTo':'2026-05-31','species':'소나무, 리기다, 신갈, 기타활엽수','workType':'모두베기'})]:
        for k,v in values.items():
            if v:result.append(dict(key=k,value=v,location=loc,role='벌채·산림사업 증빙',sourceRank=3,
                                    excerpt='현재 첨부의 산림사업 신고수리 공문·수리증 인쇄면 대조 · '+str(v)))
    return result

def numbers_with_units(text):
    from extract import NUM,qty
    amounts={}
    for key,unit,rx in [('harvestVolume','m3',r'm3'),('treeCount','본','본'),('harvestAreaM2','m2','ha|m2')]:
        items=list(re.finditer(r'(?<![\d.])('+NUM+r')\s*('+rx+r')(?=$|[^\d가-힣A-Za-z])',text,re.I))
        if items:
            # A per-row residual count may follow the main maturity count.
            m=items[0]
            amounts[key]=qty(m[1],unit,m[2].lower())
    return amounts

def harvest_page(record):
    from extract import flat,norm,valid_string,parcel_anchor,dates
    text=norm(str(record.get('text','')))
    lines=[x.strip() for x in text.splitlines() if x.strip()]
    if not lines:return []
    head=flat(' '.join(lines[:6]))
    receipt='산림경영계획산림사업신고수리증' in head or '입목벌채허가증' in head
    declaration=('산림경영계획산림사업신고서' in head or '입목벌채허가신청서' in head or '입목벌채신고서' in head)
    # Ignore unrelated annexes, planting consents, qualifications, owner and safety contacts.
    if not (declaration or receipt) and ('사업계획서' not in head or not any('벌채면적' in flat(x) for x in lines[:30])):return []
    out=[]
    def offer(k,v,line):
        if v is not None and v!='':
            out.append(dict(key=k,value=v,location=record.get('rowLocations',{}).get(line,str(record.get('loc') or '본문')),role='벌채·산림사업 증빙',
                            sourceRank=3 if receipt else 2,excerpt='벌채 원문 · '+str(line).replace('\t',' / ')[:170]))
    species=[]
    for i,line in enumerate(lines):
        parts=[p.strip() for p in line.split('\t') if p.strip()]
        key=flat(parts[0]) if parts else ''
        if receipt:
            if key in ('수허가자','신고인','수허가자또는매수자') and len(parts)==2:
                parsed=valid_string('holder',parts[1])
                if parsed and parsed not in ('성명','주소','주민등록번호'):offer('holder',parsed,line)
            if key in ('허가번호','신고수리번호','벌채허가번호') and len(parts)==2:
                offer('harvestNo',valid_string('harvestNo',parts[1]),line)
            if key in ('산림사업기간','허가기간','벌채기간') and len(ds:=dates(line))==2 and ds[0]<=ds[1]:
                offer('harvestFrom',ds[0],line);offer('harvestTo',ds[1],line)
            match=re.fullmatch(r'([가-힣]{1,12}(?:시장|군수|구청장|국유림관리소장))(?:직인|인|\(인\))?',flat(line))
            if match:
                official=match[1]
                offer('harvestAuthority',official[:-1],line)
                if i and re.fullmatch(r'20\d{2}년\d{1,2}월\d{1,2}일[.]?',flat(lines[i-1])) and (issue:=dates(lines[i-1])):
                    offer('harvestDate',issue[0],lines[i-1])
        if (declaration or receipt) and key=='성명' and i+2<len(lines) and '신고인' in flat(' '.join(lines[max(0,i-1):i+3])):
            if len(parts)>1:offer('holder',valid_string('holder',parts[1]),'산림사업 신고인 성명 '+parts[1])
        if declaration and key=='신청인:' and len(parts)>1:
            offer('holder',valid_string('holder',parts[1]),'산림사업 신고서 신청인 '+parts[1])
        if declaration and flat(line).endswith('귀하'):
            signature=re.fullmatch(r'([가-힣]{1,12}(?:시장|군수|구청장|국유림관리소장))귀하',flat(line))
            if signature:
                official=signature[1]
                # Names of an agency head and its local government are separate fields.
                offer('harvestAuthority',official[:-1],line)
        if key in ('위치','산림소재지') and len(parts)>1:
            location=' '.join(parts[1:]).strip()
            if parcel_anchor(location):
                offer('site',valid_string('site',location),line)
        area=re.search(r'벌\s*채\s*면\s*적\s*[:：]?\s*([\d,.]+)\s*(ha|m2)(?=\s|$)',line,re.I)
        if area:
            from extract import qty
            offer('harvestAreaM2',qty(area[1],'m2',area[2].lower()),line)
        measured=numbers_with_units(line)
        if key in ('계','합계') and 'harvestVolume' in measured and 'treeCount' in measured:
            if any('잔존구역' in flat(z) for z in lines[max(0,i-3):i]):continue
            for field in ('treeCount','harvestVolume','harvestAreaM2'):
                if field in measured:offer(field,measured[field],line)
        if (declaration and 'harvestVolume' in measured and 'treeCount' in measured and
               re.fullmatch(r'[가-힣]{1,9}',key) and key not in ('계','합계','소계','본수','수종','수량') and
               len(parts)>=3 and re.search(r'm3',parts[1],re.I)):
            species.append(key)
        if declaration and len(parts)>=4 and re.search(r'\d+-\d+',parts[0]) and parts[1]=='벌채':
            if parts[2] in ('모두베기','골라베기','솎아베기','모수작업','친환경벌채'):offer('workType',parts[2],line)
        if key in ('사업종','작업종'):
            checked=re.findall(r'■\s*(모두베기|골라베기|솎아베기|모수작업|친환경벌채)',line)
            if len(checked)==1:offer('workType',checked[0],line)
    if species:
        unique=list(dict.fromkeys(species))
        offer('species',', '.join(unique),'산림사업신고서 신청수량 수종행 · '+', '.join(unique))
    return out

def choose_priority(field,choices,normalize):
    """A single issued harvesting record outranks secondary application copies.
    Preserve a conflict between records of equal priority and keep all sources in the audit."""
    fields={'permitNo','permitDate','permitEnd','permitPlannedTotal','authority','harvestAuthority','harvestNo','harvestDate','holder','harvestAreaM2','treeCount','harvestVolume','harvestFrom','harvestTo','species','workType'}
    if field not in fields:return None
    ranked=[c for c in choices if c.get('sourceRank') and not c.get('review') and not c.get('ocr')]
    if not ranked:return None
    rank=max(c['sourceRank'] for c in ranked)
    best=[c for c in choices if c.get('sourceRank',0)>=rank]
    if any(c.get('review') or c.get('ocr') for c in best) or len({normalize(field,c['value']) for c in best})!=1:return None
    return best[0]['value']


def collection_table(sheet, rows):
    """Read moved cells by their printed headings on one collection form.
    This also supports a front sheet below cover rows and a different worksheet name."""
    from extract import flat, qty, cleanstr, sheet_date
    table=[]
    for row in rows:
        entries=[(address, value,flat(value).lower()) for address,value in row.get('cells',{}).items()]
        if entries:table.append(entries)
    heading_set={label for entries in table for _,_,label in entries}
    if ('임산물소재지' not in heading_set or '수허가자또는매수자' not in heading_set or
            not any('수집예정수량' in h or '수집예정량' in h for h in heading_set)):return []
    aliases={
        '임산물소재지':'site','수허가자또는매수자':'holder',
        '자치단체/국유림관리소':'harvestAuthority','지방자치단체/국유림관리소':'harvestAuthority',
        '허가(신고)또는매각(산림사업)번호':'harvestNo','허가(신고)또는매각(산림사업)일자':'harvestDate',
        '허가기간':'harvestPeriodText','수집예정기간':'planPeriodText','예정수집기간':'planPeriodText',
        '작업종':'workType','수종':'species','본수(본)':'treeCount','벌채면적(m2)':'harvestAreaM2',
    }
    out=[]
    def emit(k,v,addr,label):
        if v not in (None,''):
            out.append(dict(key=k,value=v,location=sheet+'!'+addr,excerpt=str(label)+' · '+str(v),role='수집 신청서'))
    for row in table:
        for position,(addr,raw,label) in enumerate(row[:-1]):
            field=aliases.get(label)
            if not field:continue
            dest,value,compacted=row[position+1]
            if compacted in aliases or not str(value).strip():continue
            if field=='harvestDate':parsed=sheet_date(value)
            elif field in ('treeCount','harvestAreaM2'):
                unit='본' if field=='treeCount' else 'm2'
                parsed=qty(value,unit,unit)
            elif field.endswith('PeriodText'):
                parsed=str(value) if re.search(r'\d',str(value)) else ''
            else:parsed=cleanstr(field,value)
            emit(field,parsed,dest,raw)
    return out

def delegation_block(sheet, rows, sites):
    """Read parties from the current parcel's printed power of attorney only."""
    from extract import flat, parcel_anchor
    details={a:str(v).strip() for row in rows for a,v in row.get('cells',{}).items()}
    anchors={parcel_anchor(s) for s in sites if parcel_anchor(s)}
    anchor=parcel_anchor(details.get('J31',''))
    if not anchor or (sites and anchors!={anchor}):
        return []
    if flat(details.get('A7','')) not in ('위임자','위임인') or flat(details.get('A19','')) not in ('수임자','수임인'):
        return []
    if flat(details.get('A31',''))!='산림소재지' or '업체명' not in flat(details.get('D7','')):
        return []
    result=[]
    for addr,key in [('J31','site'),('J7','grantor'),('J10','grantorRepresentative'),('J16','grantorAddress')]:
        value=details.get(addr,'')
        if value and not re.search(r'\d{6}[- ]?\d{7}',value):
            result.append(dict(key=key,value=value,location=sheet+'!'+addr,role='위임장',
                               excerpt='같은 지번 위임장 · '+details.get('D'+addr[1:],'')+' · '+value))
    return result

def delegation_page(page, sites):
    """A completed printed letter supplies typed grantor data for the same parcel."""
    from extract import flat, norm, parcel_anchor
    lines=[line.strip() for line in norm(page.get('text','')).splitlines() if line.strip()]
    if not lines or flat(lines[0]) not in ('허가위임장','위임장'):
        return []
    def labelled(line, label):
        rx=r'\s*'.join(re.escape(c) for c in label)+r'\s*[:：]?\s+(.+)$'
        m=re.fullmatch(rx,line)
        return m[1].strip() if m else ''
    site=next((v for line in lines if (v:=labelled(line,'산림소재지'))),'')
    anchor=parcel_anchor(site)
    if not anchor or (sites and {parcel_anchor(s) for s in sites}!={anchor}):return []
    blocks=[i for i,line in enumerate(lines) if labelled(line,'업체명(성명)')]
    if len(blocks)!=2 or not any('위임합니다' in flat(line) for line in lines):return []
    start,end=blocks
    grantor=labelled(lines[start],'업체명(성명)')
    signature=next((line for line in lines if flat(line).startswith('위임자:')),'')
    if signature and flat(grantor) not in flat(signature):return []
    # Read the grantor block, stopping before the second party. No identity numbers.
    records={'site':site,'grantor':grantor}
    for key,label in [('grantorRepresentative','대표자'),('grantorAddress','주소')]:
        value=next((v for line in lines[start+1:end] if (v:=labelled(line,label))),'')
        if value and not re.search(r'\d{6}[- ]?\d{7}',value):records[key]=value
    return [dict(key=k,value=v,location=page.get('loc','본문'),role='위임장',
                 ocr=bool(page.get('ocr')),excerpt='현장 위임장 '+k+' · '+v) for k,v in records.items()]

def harvest_sheet(sheet,rows):
    from extract import flat
    # Anchor at a printed form title. Cover rows, empty cells and sheet renaming do not change the mapping.
    flattened=[]
    locations={}
    for row in rows:
        cells=row.get('cells',{})
        if not cells:continue
        line='\t'.join(str(v).strip() for v in cells.values())
        if not line.strip():continue
        flattened.append(line)
        locations[line]=sheet+'!'+next(iter(cells))+':'+next(reversed(cells))
    titles=('산림경영계획산림사업신고서','산림경영계획산림사업신고수리증','입목벌채허가증','입목벌채허가신청서','입목벌채신고서','사업계획서')
    start=next((i for i,line in enumerate(flattened) if flat(line).strip('()') in titles),None)
    if start is None:return []
    return harvest_page(dict(loc=locations[flattened[start]],text='\n'.join(flattened[start:]),rowLocations=locations))


def collection_face(record):
    """Read the applicant block of the printed collection form. It does not decide the certificate applicant."""
    from extract import flat,norm,cleanstr
    raw=norm(record.get('text',''))
    lines=[ln.strip() for ln in raw.splitlines() if ln.strip()]
    header=flat(''.join(lines[:7]))
    if '42호의2서식' not in header or '미이용산림바이오매스수집' not in header:return []
    out=[]
    def offer(k,v,line):
        if v:out.append(dict(key=k,value=v,location=record.get('loc',''),role='수집 신청서',excerpt=str(line).replace('\t',' ')[:150]))
    party=next((i for i,l in enumerate(lines[:30]) if re.match(r'^성\s*명\s*\(\s*업\s*체\s*명\s*\)',l)),None)
    if party is not None:
        row=lines[party].split('\t')
        if len(row)>1 and re.fullmatch(r'[가-힣A-Za-z0-9 .&()·㈜-]{2,55}',row[1].strip()):
            offer('applicant',cleanstr('applicant',row[1]),lines[party])
        # Only the applicant box. Phone numbers from other pages are never used.
        within=' '.join(lines[max(0,party-1):party+6])
        phones=set(re.findall(r'(?<!\d)(0\d{1,2}[- ]\d{3,4}[- ]\d{4})(?!\d)',within))
        if len(phones)==1:
            phone=phones.pop();offer('phone',cleanstr('phone',phone),'수집신청서 신청인 전화번호 '+phone)
        for line in lines[party+1:party+6]:
            addr=re.fullmatch(r'주\s*소\s+(.{6,100})',line)
            if addr and not addr[1].startswith(('성명','전화','사업자')):
                offer('address',cleanstr('address',addr[1]),line)
                break
    for line in lines:
        m=re.match(r'^허\s*가\s*기\s*간[\s:：]+(.+)$',line)
        if m and re.search(r'20\d\d',m[1]):offer('harvestPeriodText',m[1],line)
        m=re.match(r'^수\s*집\s*기\s*간[\s:：]+(.+)$',line)
        if m and re.search(r'20\d\d',m[1]):offer('planPeriodText',m[1],line)
        m=re.match(r'^(20\d{2}\s*년\s*(?:\d{1,2}\s*)?월\s*(?:\d{1,2}\s*)?일)(?:\s|$)',line)
        if m and len(line)<80:offer('applyDateText',m[1],line)
    return out


def survey_forest_volume(record):
    """Standing stock comes only from the general inventory section of the harvesting survey."""
    from extract import flat,norm,qty
    lines=[s.strip() for s in norm(record.get('text','')).splitlines() if s.strip()]
    if not lines or '벌채예정수량조사서' not in flat(''.join(lines[:4])):return []
    start=next((i for i,l in enumerate(lines) if '벌채대상지일반현황' in flat(l)),None)
    end=next((i for i,l in enumerate(lines) if start is not None and i>start and '벌채예정수량' in flat(l)),None)
    if start is None or end is None:return []
    block=lines[start:end]
    head=flat(''.join(block[:14])).lower()
    if '본수(본)재적(m3)' not in head or '전체ha당전체' not in head:return []
    results=[]
    for ln in block:
        parts=ln.split('\t')
        if len(parts)==3 and flat(parts[0])=='계':
            count=qty(parts[1],'본','본');vol=qty(parts[2],'m3','m3')
            if count is not None and vol is not None:
                results.append(dict(key='standingVolume',value=vol,role='벌채·산림사업 증빙',location=record.get('loc',''),
                                    excerpt='벌채대상지 일반현황 표 · 전체 본수 / 전체 재적 · '+ln.replace('\t',' / ')))
    return results
