"""현장 증빙에서 원문과 위치가 있는 값만 제안한다. 관청/서류 종류별 값은 별개 키를 사용한다."""
from __future__ import annotations

import collections
import datetime as dt
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from pathlib import Path

from weigh import weigh,weigh_rows

COLLECT, SURVEY, PERMIT = "수집 신청서", "수집예정수량조사서", "수집허가증"
CERTAPP, ISSUED = "증명 발급신청서", "발급 증명서"
HARVEST, DESIGN, CONTRACT = "벌채·산림사업 증빙", "설계·조사 자료", "공급계약서"
WEIGH, TAX, POA, UNKNOWN = "계근자료", "세금계산서", "위임장", "기타 증빙"

def norm(v):
    return unicodedata.normalize("NFKC", str(v)).replace("ㆍ", "·").replace("･", "·").replace("∼", "~").replace("～", "~").replace("㎥","m3")

def flat(v):
    return re.sub(r"\s+", "", norm(v))

def compact(v):
    return re.sub(r"\s+"," ",norm(v)).strip()

def issued_title(label):
    """An issued biomass certificate or covering letter, excluding application forms and scale receipts."""
    t=flat(label)
    if '신청서' in t[:90] or re.search(r'계(?:량|근|측)증명서',t[:40]):
        return False
    return bool(re.search(r'미이용(?:산림)?(?:바이오매스)?증명서(?:정정|발급|재발급|\(|_|\.|$)|^\(?정정\)?증명서|^증명서(?:발급|\(제?20\d{2}|[ _-]*제?20\d{2})',t))

def doc_role(name, body):
    fn=flat(Path(name).name)
    head=flat(body.lstrip()[:1250])
    title=head[:425]
    # 법정 양식 번호는 문서 첫머리의 ‘별지’ 표지에서만 판별한다.
    m=re.search(r'\[별지제?42호의([23456])서식\]',head[:145])
    if m:return {'2':COLLECT,'3':SURVEY,'4':PERMIT,'5':CERTAPP,'6':ISSUED}[m[1]]
    if "미이용산림바이오매스수집예정수량조사서" in title[:160]:return SURVEY
    if "미이용산림바이오매스증명서발급신청서" in title[:190]:return CERTAPP
    if issued_title(fn) or re.search(r'제목미이용(?:산림)?바이오매스증명서(?:정정|재발급|발급)(?!신청|요청)',title):return ISSUED
    if re.search(r'수집변경신고수리|수집(?:변경)?허가증발급(?:알림|안내|통보)',fn+title[:130]):return PERMIT
    if "미이용산림바이오매스수집허가증" in title[:155]:return PERMIT
    if re.search(r'미이용산림바이오매스증명서.{0,20}(?:발급번호|1[.])',title) or ("증명수량" in head and "발급번호" in title):return ISSUED
    if '미이용산림바이오매스수집' in title[:140] and '신청서' in title and '변경신고서' in title:return COLLECT
    if re.search('계량증명서|계측증명서|계근증명서|계량확인서|계근표',title[:140]):return WEIGH
    if re.search(r'미이용.*증명.*발급신청서',fn):return CERTAPP
    if re.search(r'수집.*(?:변경신고서|허가신청서|수집신고서)|수집신청서|수집신고|수집허가신고',fn):return COLLECT
    if re.search(r'수집.*(?:변경)?허가증|수집허가알림|수집허가통보',fn):return PERMIT
    if re.search(r'증명서.*(?:발급신청|발급요청)',fn):return CERTAPP
    if re.search(r'미이용.*증명서|증명서발급통보',fn):return ISSUED
    if re.search(r'계근|계측|계량|중량집계',fn):return WEIGH
    if re.search(r'세금계산서|전자계산서',fn) or re.search(r'전자(?:세금)?계산서',title[:100]):return TAX
    if re.search(r'공급계약|매매계약|매입계약',fn+title[:120]):return CONTRACT
    if re.match(r'^(?:허가)?위임장',title) or fn.startswith('위임장'):return POA
    if re.search(r'수집예정수량조사서',fn):return SURVEY
    if re.search(r'입목벌채|벌채허가|벌채신고|산림사업신고|산림경영계획.*(?:인가|승인)|국유임산물매각|산지전용허가',fn+title[:200]):return HARVEST
    if re.search(r'설계서|수량산출|표준지|산림경영계획|방제계획|공사계약|사업계획서|작업지시',fn+title[:190]):return DESIGN
    return UNKNOWN

def classify(filename,records):
    if issued_title(Path(filename).stem):return ISSUED
    if design_plot(filename,records):return DESIGN
    return doc_role(filename,"\n".join(str(r.get('text','')) for r in records[:18]))

def design_plot(filename,records):
    """The subcompartment design workbook identifies itself in the visible '값' worksheet."""
    if Path(filename).suffix.lower() not in ('.xlsm','.xlsx'):return {}
    cells={}
    for row in records:
        if row.get('sheet')=='값' and row.get('row') in (5,9,10,11):
            cells.update(row.get('cells',{}))
    if not all(flat(cells.get(a,''))==v for a,v in [('A5','산림소재지'),('A9','소반'),('A10','총지적'),('A11','소반면적')]):return {}
    site=compact(cells.get('B5',''));code=compact(cells.get('B9',''))
    if not parcel_anchor(site) or not re.fullmatch(r'\d+(?:-\d+){2,3}',code):return {}
    return {'site':site,'code':code,'landArea':str(cells.get('B10','')),'plotArea':str(cells.get('B11',''))}

NUM=r'(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)'
DATE=r'(?<!\d)[‘’\']?(20\d{2}|\d{2})\s*[./년-]\s*(\d{1,2})\s*[./월-]\s*(\d{1,2})(?:\s*일)?(?!\d)'
UNITS={'ton':'t','톤':'t','t':'t','kg':'kg','킬로그램':'kg','m3':'m3','m³':'m3','㎥':'m3','m2':'m2','m²':'m2','㎡':'m2','ha':'ha','헥타르':'ha','본':'본'}
def dates(s):
    out=[]
    for m in re.finditer(DATE,norm(s)):
        y,mo,day=map(int,m.groups());y=y+2000 if y<100 else y
        try:out.append(dt.date(y,mo,day).isoformat())
        except ValueError:pass
    return out

def sheet_date(raw):
    """Dates typed as YYMMDD or YYYYMMDD are common in the labelled date cells of company applications."""
    ds=dates(raw)
    if len(ds)==1:return ds[0]
    exact=re.fullmatch(r'(\d{6}|20\d{6})(?:\.0)?(?:\s*~)?',compact(raw))
    if not exact:return ''
    v=exact[1].zfill(6)
    if len(v)==6:v='20'+v
    try:return dt.date(int(v[:4]),int(v[4:6]),int(v[6:])).isoformat()
    except ValueError:return ''

def qty(v,unit=None,sourceunit=None):
    if isinstance(v,bool):return None
    s=compact(v).replace(' ','')
    m=re.fullmatch('('+NUM+r')([A-Za-z0-9³²㎥㎡가-힣]*)',s,re.I)
    if not m:return None
    try:x=Decimal(m[1].replace(',',''))
    except InvalidOperation:return None
    declared=UNITS.get(m[2].lower(),m[2]) if m[2] else sourceunit
    if unit and unit!=declared:
        if unit=='m2' and declared=='ha':x*=10000
        elif unit=='t' and declared=='kg':x/=1000
        else:return None
    if x<0 or x>Decimal('1e12') or (unit=='본' and x!=int(x)):return None
    return format(x,'f').rstrip('0').rstrip('.') if '.' in format(x,'f') else str(x)

def protect(s):
    return re.sub(r'(?<!\d)\d{6}[-\s]?[1-8]\d{6}(?!\d)','[식별번호]',compact(s))[:164]

def cleanstr(k,value):
    v=compact(value).strip(' :：|•,;')
    if not v or len(v)>150 or v.startswith(('=','[')) or re.search(r'[(]서명|영업비밀|제출해야|첨부하는|제출하여야|제출하여|\\|시행규칙|코드번호',v):return ''
    if k.endswith('Phone') or k=='phone':
        # In many originals the labelled telephone cell includes an email in parentheses.
        v=re.sub(r'\s*\(\s*[^\s()@]+@[^\s()@]+\s*\)\s*$','',v).strip()
        m=re.fullmatch(r'0\d{1,2}[- .)]?\d{3,4}[- .]?\d{4}',v);return v if m else ''
    if k in ('changeDetails','changeReason') and re.fullmatch(r'(?:별도수집또는)?변경(?:을)?신청한경우(?:에)?만(?:작성|기재)(?:합니다)?[.]?',flat(v)):return ''
    if k in ('harvestNo','permitNo','certIssuedNo','certReceipt'):
        v=re.sub(r'^(?:발급번호|승인번호|허가번호|문서번호|접수번호)\s*[:：]?\s*','',v)
        if k=='harvestNo' and re.fullmatch(r'[가-힣]{2,24}(?:고시|공고)\s+제\s*20\d{2}\s*[-–]\s*\d{1,7}\s*호',v):return v
        return v if re.fullmatch(r'(?:제\s*)?(?:[가-힣A-Za-z]+\s*[-－]\s*\d[\dA-Za-z-]*|(?:20)?\d{2,4}[-–]\d{1,6}|\d{2,8})\s*호?',v) else ''
    if k=='site':
        if re.search(r'배치하여야|배치해야|조사하여야|필지별\s*최소|작성합니다|기재합니다',v):return ''
        if not (re.search(r'(?:리|동|면|읍|군|구|시|산|일원)',flat(v)) and re.search(r'\d|일원|필지',v)):return ''
    if k in ('representative','certRepresentative','supplyRepresentative','holder','applicant','certApplicant','supplyCompany'):
        if any(t in flat(v) for t in ['등록번호','사업자번호','전화번호','발급일자','업체명','법인명','산림소유자','서명또는인']):return ''
    if re.search(r'\d{6}[-\s]?[1-8]\d{6}',v):return ''
    return v

def add(out,k,v,loc,excerpt,role):
    if v is None or v=='':return
    out.append(dict(key=k,value=v,location=str(loc),excerpt=protect(excerpt),role=role))

def header(cells,addr,term):return term in flat(cells.get(addr,''))
def table_values(sheet,rows):
    cells={};raw_numbers={};formats={}
    for r in rows:
        cells.update(r.get('cells',{}))
        raw_numbers.update(r.get('raw_numbers',{}))
        formats.update(r.get('number_formats',{}))
    out=[]
    def emit(role,coord,k,typ='s',unit=None):
        raw=cells.get(coord)
        if raw is None or compact(raw).startswith('='):return
        if typ=='date':
            val=sheet_date(raw)
        elif typ=='qty':
            displayed=''
            if role in (COLLECT,SURVEY) and coord in formats:
                from detailrows import printed_number
                _,displayed=printed_number(raw,formats[coord])
            val=qty(displayed or raw,unit,unit)
        elif typ=='ha':val=qty(raw,'m2','ha')
        else:val=cleanstr(k,raw)
        evidence=k+' = '+str(raw)
        if typ=='qty' and displayed and str(displayed)!=str(raw):evidence+=' (원본 표시 '+str(displayed)+')'
        if coord in raw_numbers:evidence+=' (저장 실수 '+raw_numbers[coord]+', 유효숫자 15자리)'
        add(out,k,val,sheet+'!'+coord,evidence,role)
    from historymap import enrich_collection, enrich_certificate, contract_rows, survey_info
    if '공급계약서' in flat(cells.get('A1','')) and header(cells,'B4','임산물소재지'):
        return contract_rows(sheet,cells), True
    current=header(cells,'B18','임산물소재지') and header(cells,'B24','벌채면적') and header(cells,'E26','수집예정수량')
    legacy=header(cells,'B16','임산물소재지') and header(cells,'B22','벌채면적') and header(cells,'E23','수집예정수량') and header(cells,'I25','합계')
    if current or legacy:
        dateslots=[('harvestPeriodText','D14' if legacy else 'D16'),('planPeriodText','D27' if legacy else 'D30'),
                   ('applyDateText','A34' if legacy else 'A37')]
        for key,addr in dateslots:
            raw=cells.get(addr)
            if raw and len(str(raw))<110 and re.search(r'\d',str(raw)) and ('기간' not in str(raw) or dates(raw)):
                add(out,key,compact(raw),sheet+'!'+addr,str(raw),COLLECT)
        if legacy:
            for k,a in dict(applicant='D7',phone='K7',address='D8',harvestAuthority='D9',harvestNo='D11',holder='D15',site='D16',workType='D21',species='K21',changeReason='D28',changeDetails='D30').items():emit(COLLECT,a,k)
            for k,a in [('harvestDate','K11'),('applyDate','A34')]:emit(COLLECT,a,k,'date')
            for a,k,u in [('D22','harvestAreaM2','m2'),('K22','treeCount','본'),('D26','collectAreaM2','m2'),('E26','plannedVolume','m3'),('I26','plannedTotalSource','t'),('J26','plannedCon','t'),('L26','plannedBroad','t')]:emit(COLLECT,a,k,'qty',u)
            out.extend(enrich_collection(sheet,cells,True))
            return out,True
        out.extend(enrich_collection(sheet,cells,False))
        for k,a in dict(applicant='D8',phone='J8',address='D9',harvestAuthority='D11',harvestNo='D13',holder='D17',site='D18',workType='D23',species='J23',changeReason='D31',changeDetails='D33').items():emit(COLLECT,a,k)
        for k,a in [('harvestDate','J13'),('applyDate','A37')]:emit(COLLECT,a,k,'date')
        for a,k,u in [('D24','harvestAreaM2','m2'),('J24','treeCount','본'),('D29','collectAreaM2','m2'),('E29','plannedVolume','m3'),('H29','plannedTotalSource','t'),('J29','plannedCon','t'),('L29','plannedBroad','t')]:emit(COLLECT,a,k,'qty',u)
        return out, True
    if any('증명서발급신청서' in flat(cells.get(a,'')) for a in ('A1','A2','A3')):
        a=6 if header(cells,'A6','신청자') else 5 if header(cells,'A5','신청자') else 0
        if (a and header(cells,'B'+str(a+5),'임산물소재지')
                and header(cells,'B'+str(a+15),'수집량') and header(cells,'F'+str(a+16),'합계')):
            def at(col,n):return col+str(n+a-6)
            for k,c,n in [('certApplicant','D',6),('certPhone','I',6),('certAddress','D',7),('harvestAuthority','D',8),('harvestNo','D',9),('holder','D',10),('site','D',11),('workType','D',15),('species','I',15),('permitNo','D',19),('supplyCompany','D',25),('supplyRepresentative','H',25),('supplyPhone','J',25)]:
                emit(CERTAPP,at(c,n),k)
            for k,c,n in [('harvestDate','I',9),('permitDate','I',19),('certDate','A',28),('actualFrom','D',20),('actualTo','H',20)]:emit(CERTAPP,at(c,n),k,'date')
            for k,c,n,u in [('treeCount','I',16,'본'),('logVolume','D',18,'m3'),('permitPlannedTotal','H',18,'t'),('actualVolume','D',23,'m3'),('actualTotalSource','F',23,'t'),('actualCon','H',23,'t'),('actualBroad','J',23,'t'),('pelletT','F',26,'t'),('chipT','J',26,'t')]:emit(CERTAPP,at(c,n),k,'qty',u)
            h=flat(cells.get(at('B',16),'')).lower()
            if 'ha' in h:emit(CERTAPP,at('D',16),'collectAreaM2','ha')
            elif 'm2' in h:emit(CERTAPP,at('D',16),'collectAreaM2','qty','m2')
            out.extend(enrich_certificate(sheet,cells,a-6))
            return out,True
    if header(cells,'A2','수집예정수량조사서') and header(cells,'R24','침엽수'):
        emit(SURVEY,'B12','site')
        for a,k,u in [('E20','harvestAreaM2','m2'),('H20','treeCount','본'),('E31','collectAreaM2','m2'),('J31','plannedVolume','m3'),('O31','plannedTotalSource','t'),('R31','plannedCon','t'),('U31','plannedBroad','t')]:emit(SURVEY,a,k,'qty',u)
        out.extend(survey_info(sheet,cells))
        return out, True
    if header(cells,'A2','수집예정수량조사서') and header(cells,'B9','소재지'):
        # Older surveys have a variable species table. Their sum may be on the
        # main application; do not read an individual species row as a total.
        emit(SURVEY,'B12','site')
        out.extend(survey_info(sheet,cells))
        return out, True
    return out, False


def spaced(label):
    return r'[ \t]*'.join(re.escape(c) for c in norm(label) if not c.isspace())

def matches(line, label):
    return re.search(spaced(label),line,re.I)

def unique_keyword(line):
    return (len(line)<145 and not re.search(r'법률|시행령|시행규칙|기재하는|기재합니다|제출해야|첨부서류|서류를|제출하시|☞|붙임\s*\d|증빙서류|발급받으',line))

def offers(role):
    # Every entry has a document role; in particular an issued certificate does not populate application quantities.
    base=[('site',['임산물소재지','사업대상지 위치','사업대상지','사업위치','대상지소재지','산림소재지','벌채구역의 위치','벌채대상지 소재지','허가대상지 소재지'], 's'),
          ('workType',['작업종'],'s'), ('species',['수종'],'s'),
          ('holder',['수허가자 또는 매수자','수허가자','매수자'],'s')]
    if role in (HARVEST,DESIGN,SURVEY,COLLECT,PERMIT,CERTAPP): base.extend([
        ('harvestAreaM2',['벌채면적'],'area'),('treeCount',['벌채본수','총본수','본수'],'trees')])
    if role in (DESIGN,HARVEST):base.extend([('site',['사업장소','위치','사업지','공사현장','사업 현장','사업장 위치'],'s')])
    if role in (COLLECT,CERTAPP,HARVEST):base.extend([
        ('harvestAuthority',['벌채관할기관','벌채허가기관','지방자치단체/국유림관리소'],'s'),
        ('harvestNo',['벌채허가번호','벌채신고번호','벌채허가(신고)번호','허가(신고) 또는 매각(산림사업)번호','산림사업 신고수리번호'],'s'),
        ('harvestDate',['벌채허가일자','벌채허가일','벌채신고일자','허가(신고) 또는 매각(산림사업)일자'],'date')])
    if role in (PERMIT, CERTAPP):base.extend([
        ('permitNo',['수집허가번호','수집승인번호'],'s'),
        ('permitDate',['수집승인일자','수집허가일자','수집허가일'],'date'),
        ('permitPlannedTotal',['허가증 기재 수집예정중량','수집허가량'],'ton')])
    if role in (COLLECT,SURVEY,PERMIT,CERTAPP):base.append(('collectAreaM2',['수집면적'],'area'))
    if role in (COLLECT,SURVEY):base.extend([
        ('plannedTotalSource',['미이용 수집예정중량','수집예정중량','수집예정량','수집예정수량'],'ton'),
        ('plannedVolume',['미이용 수집예정재적','수집예정재적'],'volume'),
        ('plannedCon',['수집예정 침엽수 중량','예정 침엽수'],'ton'),
        ('plannedBroad',['수집예정 활엽수 중량','예정 활엽수'],'ton')])
    if role==COLLECT:base.extend([('applyDate',['신청서 작성일','신청서 작성일자'],'date'),('applicant',['신청업체명','신청인 업체명','신청인(업체명)'],'s')])
    if role==CERTAPP:base.extend([
        ('actualTotalSource',['실제 수집중량','실제 수집량'],'ton'),('actualVolume',['실제 수집재적'],'volume'),
        ('supplyCompany',['공급처 업체명','공급 대상 업체명'],'s'),
        ('supplyRepresentative',['공급처 대표자'],'s'),('supplyPhone',['공급처 전화번호'],'s')])
    if role==ISSUED:
        # An existing issued paper is only evidence for receipt fields, never the next batch's application.
        return [('certIssuedNo',['발급번호','증명서 발급번호'],'s'),
                ('certIssuedT',['증명수량','증명 중량'],'ton'),
                ('certIssuedDate',['증명서 발급일자','발급일자'],'date'),
                ('certIssuer',['발급기관'],'s')]
    if role==CONTRACT:
        return [('supplyCompany',['공급받는자 업체명','공급받는자 상호','공급 대상 업체명','공급대상업체','공급처 업체명','공급받는자','매수인 상호','매수인 업체명'],'s'),
                ('supplyRepresentative',['공급처 대표자','매수인 대표자'],'s'),
                ('supplyPhone',['공급처 전화번호','매수인 전화번호'],'s')]+base[:1]
    if role==TAX:
        return [('supplyCompany',['공급받는자 상호','공급받는자 업체명','공급받는자 법인명'],'s')]
    if role in (UNKNOWN,WEIGH):return []
    return base

def metric(value,kind):
    u={'ton':r'(?P<u>ton|톤|t|kg)(?![A-Za-z가-힣])','area':r'(?P<u>m2|ha)(?![A-Za-z0-9])','volume':r'(?P<u>m3)(?![A-Za-z0-9])','trees':r'(?P<u>본)(?![가-힣])'}[kind]
    return list(re.finditer(r'(?<![-\d.,])('+NUM+r')\s*'+u,norm(value),re.I))
def number_off(v,kind):
    hits=metric(v,kind)
    if len(hits)!=1:return ''
    m=hits[0]
    return qty(m[1],{'ton':'t','area':'m2','volume':'m3','trees':'본'}[kind],UNITS.get(m['u'].lower(),m['u']))
def valid_string(k, raw):
    if k=='species' and not re.search(r'나무|낙엽송|해송|곰솔|편백|삼나무|상수리|리기다|잣송|침엽|활엽|느티|단풍|산벚|혼효|가시목|아까시|참죽|산수유|이팝|졸참|기타수종|굴참',flat(raw)):return ''
    if k=='workType' and not re.search(r'베기|벌채|간벌|택벌|개벌|숲가꾸기|솎기|맹아|갱신|제거|숲조성|모수작업|병해충방제|군상벌|수확|단목|미세먼지',flat(raw)):return ''
    if k=='species' and any(t in flat(raw) for t in ('재적','수집량','허가량','단위','중량','바이오매스')):return ''
    if k in ('supplyCompany','holder','certIssuer','applicant','harvestAuthority','supplyRepresentative'):
        if re.search(r'[:：=]|[{}/]|(대표자|주소|메일|성명|전화|연락|업태|종사업장|사업장|등록번호|계약일|생년|명세서)',raw):return ''
    if k=='site' and re.search(r'목적|수허가|본수|재적|수량|면적|수집시간|성명|연락처|[가-힣]+과\s*[-]|\d{2,3}[-.]\d{3,4}[-.]\d{4}',raw):return ''
    if k=='workType' and re.search(r'수종|면적|수집|재적',raw):return ''
    return cleanstr(k,raw)

def collection_identity(role,lines,loc):
    """Keep the permit holder, application party, contract collector and harvesting reference distinct."""
    out=[]
    if role not in (PERMIT,COLLECT):return out
    head=flat(' '.join(lines[:12]))
    is_form=(role==PERMIT and '제42호의4서식' in head) or (role==COLLECT and '제42호의2서식' in head)
    if is_form:
        for i,line in enumerate(lines[:16]):
            m=re.match(r'^성\s*명(?:\s*\(\s*업\s*체\s*명\s*\))?\s*\t+\s*([^\t]+)',line)
            if not m:continue
            party=cleanstr('applicant',m[1])
            if not party or not re.fullmatch(r'[가-힣A-Za-z0-9 .&()·-]{2,49}',party):continue
            if not re.search(r'\((?:주|유|합|사)\)|주식회사|유한회사|영농조합법인|산림조합|협동조합|농업회사법인',party):continue
            if role==COLLECT:add(out,'applicant',party,loc,'수집 신청서 성명(업체명) · '+party,role)
            else:
                add(out,'collectorCompany',party,loc,'수집 허가 명의 · '+party+' (공급계약의 수집업체 명의 대조 필요)',role)
                out[-1]['review']=True
            break
    if role==PERMIT:
        official=any(re.match(r'^제목[:：]?미이용(?:산림)?바이오매스수집허가(?:증발급|알림|통보|승인)',flat(s)) and not re.search('변경|정정|취소|재발급|신청|요청',flat(s)) for s in lines[:14])
        if official and re.search(r'허가하[오였]|허가사항|승인하[오였]',flat(' '.join(lines))):
            for line in lines:
                m=re.match(r'^시\s*행\s+([가-힣]{2,16}\s*[-－]\s*\d{1,8})(?=\s|$)',line)
                if m:add(out,'permitNo',flat(m[1]).replace('－','-'),loc,'수집 허가 발급 공문 · 시행 '+m[1],role)
    if role==COLLECT and is_form:
        for n,line in enumerate(lines):
            if '매각(산림사업)번호' not in flat(line):continue
            no=next((flat(t) for t in line.split('\t') if re.fullmatch(r'제20\d{2}-\d{1,7}호',flat(t))),None)
            start=max(0,n-2)
            issuer=next((compact(t) for l in lines[start:n] for t in l.split('\t') if re.fullmatch(r'[가-힣]{2,24}(?:고시|공고)',compact(t))),None)
            if no and issuer:
                add(out,'harvestNo',cleanstr('harvestNo',issuer+' '+no),loc,'매각(산림사업)번호 · '+issuer+' '+no,role)
                if '매각(산림사업)일자' in flat(line):
                    dd=[d for l in lines[start:n] if re.fullmatch(r'20\d{2}[.\-/]\s*\d{1,2}[.\-/]\s*\d{1,2}\.?',l) for d in dates(l)]
                    if len(dd)==1:add(out,'harvestDate',dd[0],loc,'매각(산림사업) 일자 · '+dd[0],role)
    return out

def page_candidates(role,rec):
    loc=str(rec.get('loc','본문'));raw=str(rec.get('text',''));out=[]
    lines=[norm(l).strip() for l in raw.splitlines() if l.strip()]
    if not lines:return out
    specs=offers(role)
    def indicate(k,v,line):
        if v is not None and v!='':add(out,k,v,loc,line,role)
    for ix,line in enumerate(lines):
        if re.search(r'\d[ ]+\d',line) and metric(line,'volume') and metric(line,'ton'):
            # A broken numeric text run must not become the last token of a single printed number.
            continue
        if not unique_keyword(line):continue
        following=lines[ix+1] if ix+1<len(lines) else ''
        # Use only a line explicitly carrying the issuance date, or one isolated date immediately followed by issuer.
        if role==ISSUED and re.fullmatch(r'\s*(?:20\d{2})\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일[.\s]*',line):
            if re.search(r'(시장|군수|구청장|지방산림청장|국유림관리소장)(?:\(인\)|직인)?$',flat(following)):
                dtv=dates(line)
                if dtv:indicate('certIssuedDate',dtv[0],line);indicate('certIssuer',compact(following),following)
        for k,labels,kind in specs:
            m=next((x for lab in labels if (x:=matches(line,lab))),None)
            if not m:continue
            prefix=flat(line[:m.start()])
            if k in ('treeCount','species','workType') and ('수종별' in flat(line) or len(line)>110):continue
            if prefix and k not in ('treeCount','species','workType','collectAreaM2') and not re.fullmatch(r'(?:[□◦○·■ㆍ*●:|가-힣0-9.)(-]{0,6})',prefix):continue
            tail=line[m.end():].strip(' \t:：|')
            if tail.startswith(('을','를','이 경우','에 따라','에 대해','서식')):continue
            # Pair a label with a value on the same line, or with a known field's immediately following value.
            if kind=='s':
                if k in ('permitNo','certIssuedNo','harvestNo'):
                    n=re.match(r'^(?:제\s*)?(?:[가-힣A-Za-z]+\s*[-－]\s*\d[\dA-Za-z-]*|20\d{2}[-–]\s*\d{1,6}|\d{2,8})\s*호?(?!\d)',tail)
                    if n:indicate(k,cleanstr(k,n[0]),line)
                    continue
                # Text drawn from exactly one cell/piece of the same row; a registration officer's address must not flow into another party.
                if tail:
                    val=re.split(r'(?:\t+|\s{3,})(?=[가-힣A-Za-z(])',tail,maxsplit=1)[0]
                    if k=='site':val=tail.split('\t')[0] # indented Korean place names often span columns
                elif k in ('site','holder','workType','species','harvestAuthority') and following and unique_keyword(following):
                    val=re.sub(r'^\((?:신고|산림사업)\)\s+','',following)
                    if k!='site':val=re.split(r'\s{3,}|\t',val,maxsplit=1)[0]
                else:continue
                # Reject a cell that merely gives the name of the next header.
                if any(matches(val,other) for kk,otherlist,_ in specs if kk!=k for other in otherlist):continue
                indicate(k,valid_string(k,val),line if tail else line+' / '+following)
            elif kind=='date':
                ds=dates(tail)
                if len(ds)==1:indicate(k,ds[0],line)
            elif kind in ('ton','area','volume','trees'):
                if re.search(r'변경전.*변경후|당초.*변경|기정.*변경',flat(line)):continue
                x=number_off(tail,kind)
                if x:indicate(k,x,line)
                elif tail:
                    # e.g. '수집면적(ha) 2.15'; a missing unit is not silently accepted.
                    u=re.match(r'^\(\s*(㎡|m2|ha|톤|ton|t|kg|m3|본)\s*\)\s*('+NUM+r')(?![\d.])(?:\s|$)',tail,re.I)
                    if u:
                        unit={'ton':'t','area':'m2','volume':'m3','trees':'본'}[kind]
                        indicate(k,qty(u[2],unit,UNITS.get(u[1].lower(),u[1])),line)
        dd=dates(line)
        fline=flat(line)
        if len(dd)==2 and re.search(r'~|부터|까지',line):
            if '허가기간' in fline and role in (HARVEST,COLLECT):a,b='harvestFrom','harvestTo'
            elif '수집기간' in fline and role==PERMIT:a,b=None,'permitEnd'
            elif '수집기간' in fline and role==COLLECT:a,b='planFrom','planTo'
            elif '수집기간' in fline and role==CERTAPP:a,b='actualFrom','actualTo'
            else:a=b=None
            if a:indicate(a,dd[0],line)
            if b:indicate(b,dd[1],line)
        if role in (COLLECT,CERTAPP):
            mark=re.compile(r'\[\s*[√vV✓✔☑]\s*\]\s*([가-힣·ㆍ\s]+?)(?=\s*\[|$)')
            for x in mark.finditer(line):
                val=flat(x[1])
                if val in ('허가신청서','변경허가신청서','변경신고서') and role==COLLECT:
                    indicate('mode',{'허가신청서':'신규허가','변경허가신청서':'변경허가','변경신고서':'변경신고'}[val],line)
                for purpose in ('수확','수종갱신','산지개발','숲가꾸기','산림병해충 방제','도시숲·생활숲·가로수','산불 피해목','풍해·수해·설해 피해목','기타'):
                    if val==flat(purpose):indicate('purpose',purpose,line)
        if role in (COLLECT,CERTAPP,SURVEY):
            # Official quantitative table prints 재적, 합계, 침엽수, 활엽수 above a single line of data.
            head=flat(' '.join(lines[max(0,ix-7):ix]))
            if not all(h in head for h in ['침엽수','활엽수']) or not re.search(r'합계|중량',head):continue
            ts=metric(line,'ton');vs=metric(line,'volume')
            if len(ts)==3 and len(vs)==1:
                vols=number_off(vs[0].group(0),'volume')
                vals=[number_off(m.group(0),'ton') for m in ts]
                if all(v is not None and v!='' for v in vals) and abs(Decimal(vals[0])-Decimal(vals[1])-Decimal(vals[2]))<=Decimal('.01'):
                    pre='actual' if role==CERTAPP else 'planned'
                    indicate(pre+'Volume',vols,line)
                    for suf,v in zip(['TotalSource','Con','Broad'],vals):indicate(pre+suf,v,line)
    out.extend(table_lines(role,lines,loc))
    out.extend(collection_identity(role,lines,loc))
    if rec.get('ocr') or 'OCR' in loc.upper():
        for c in out:c['ocr']=True
    return out

def grouped(records):
    sheets=collections.defaultdict(list);pages=[]
    for r in records:
        if not r.get('text') and not r.get('cells'):continue
        if isinstance(r.get('cells'),dict) and r.get('sheet'):sheets[str(r['sheet'])].append(r)
        else:pages.append(r)
    return sheets,pages

def weigh_subset(filename,records):
    base=classify(filename,records)
    if base==ISSUED:return []
    sheets,pages=grouped(records)
    found=[r for sh,rs in sheets.items() for r in rs if re.search(r'계근|계량|계측|중량집계',sh)]
    if found:return found
    if base==WEIGH or Path(filename).suffix.lower()=='.csv':return records
    return []

def diagnostics(filename,records):
    if plot:=design_plot(filename,records):
        note='소반 설계서 원문 · 값!B5 산림소재지 '+plot['site']+' · 값!B9 소반 '+plot['code']
        for key,ref in [('landArea','값!B10 총지적'),('plotArea','값!B11 소반면적')]:
            if plot[key]:note+=' · '+ref+' '+plot[key]
        return [note+' · 표 머리에 면적 단위가 없어 신청면적·수집량으로 환산하지 않았습니다. 소반별 소재지는 현장 대조에만 사용합니다.']
    if classify(filename,records)==ISSUED:
        return ['기관 발급·정정 문서는 참고 원본으로 보관합니다. 현재 차수의 신청값이나 발급 상태로 자동 반영하지 않습니다.']
    subset=weigh_subset(filename,records)
    notices=list(weigh(subset)[1]) if subset else []
    if '샘플' in Path(filename).stem or '양식' in Path(filename).stem:
        notices.append('파일명이 견본·양식입니다. 현장 증빙 자동 채움에서 제외했습니다.')
    return list(dict.fromkeys(notices))

def extract(filename, records, workflow=''):
    if re.search(r'샘플|견본|작성예시|작성예제',Path(filename).stem):return []
    if design_plot(filename,records):return []
    base=classify(filename,records);sheets,pages=grouped(records);out=[]
    if base==ISSUED:return []
    from collect_source11 import harvest_page,collection_face,survey_forest_volume
    for page in pages:
        from front13 import read_page
        out.extend(read_page(page))
        out.extend(harvest_page(page))
        out.extend(collection_face(page))
        out.extend(survey_forest_volume(page))
    if pages and base in (PERMIT,HARVEST):
        from historymap import official_cover
        cover=official_cover(base,pages)
        if base==HARVEST:
            for candidate in cover:candidate['sourceRank']=3
        out.extend(cover)
        if base==PERMIT and not pages[0].get('ocr'):
            for line in str(pages[0].get('text','')).splitlines():
                title=re.search(r'^\s*제\s*목\s*[:：]?\s*미이용\s*(?:산림)?\s*바이오매스\s*수집\s*허가증\s*발급\s*(?:알림|안내|통보)\s*\(([^()]{3,100})\)',line)
                if title and parcel_anchor(title[1]):
                    add(out,'site',title[1].strip(),pages[0].get('loc','1쪽'),line,base)
    for sheet,rows in sheets.items():
        values,matched=table_values(sheet,rows);out.extend(values)
        if matched:continue
        if re.search(r'계근|계량|계측|원목생산업|제재업|사진|거래처|동의|참고|가정|샘플|복사본',sheet):continue
        if re.search(r'수량표|축적표|단재적|바이오매스계수|상수표|지역별',sheet):continue
        from collect_source11 import collection_table,harvest_sheet
        out.extend(collection_table(sheet,rows))
        out.extend(harvest_sheet(sheet,rows))
        body='\n'.join(str(r.get('text','')) for r in rows[:9])
        role=doc_role(sheet,body)
        if role==UNKNOWN and len(sheets)==1:role=base
        for r in rows:out.extend(page_candidates(role,r))
    for ix,page in enumerate(pages):
        raw=page.get('text','')
        role=doc_role('',str(raw))
        if role==UNKNOWN:
            if ix and base in (COLLECT,CERTAPP,SURVEY,PERMIT,ISSUED):
                # One PDF may bundle a request, certificate and dozens of unrelated reference pages.
                if ix!=1 or base not in (COLLECT,CERTAPP) or '수집예정수량' not in flat(raw[:950]):continue
            role=base
        if base in (HARVEST,DESIGN) and role in (HARVEST,DESIGN):role=base
        if role!=ISSUED:out.extend(page_candidates(role,page))
    from collect_source11 import delegation_block,delegation_page
    form_sites=[entry['value'] for entry in out if entry['key']=='site' and entry.get('role')==COLLECT
                and parcel_anchor(entry['value'])]
    if not form_sites and parcel_anchor(Path(filename).stem):
        form_sites=[Path(filename).stem]
    if base==POA or form_sites:
        for sheet,rows in sheets.items():
            if '위임' in flat(sheet):out.extend(delegation_block(sheet,rows,form_sites))
        for page in pages:
            out.extend(delegation_page(page,form_sites))
    subset=weigh_subset(filename,records)
    if subset:
        ag,_=weigh(subset)
        if any(r.get('ocr') or 'OCR' in str(r.get('loc','')).upper() for r in subset):
            for c in ag:c['ocr']=True
        out.extend(ag)
    # Candidates which legitimately differ remain separate for the user's comparison.
    seen=set();dedup=[]
    for c in out:
        key=(c['key'],str(c['value']),c['location'])
        if c['value']!='' and key not in seen:
            dedup.append(c);seen.add(key)
    return dedup

def table_lines(role,lines,loc):
    """Only accept unlabelled numeric cells if the preceding row provides a complete, unit-checked column layout."""
    out=[]
    if role not in (CERTAPP,COLLECT,SURVEY,PERMIT,HARVEST):return out
    for ix,line in enumerate(lines):
        f=flat(line);head=flat(' '.join(lines[max(0,ix-6):ix])).lower()
        cols=[compact(v) for v in re.split(r'\t+|\s{2,}',line) if compact(v)]
        def emit(key,value,ev=None):add(out,key,value,loc,ev or line,role)
        prev=flat(''.join(lines[max(0,ix-2):ix]))
        after=flat(''.join(lines[ix+1:ix+3]))
        if role in (COLLECT,CERTAPP) and '\t' in line:
            def tidy(t):
                # Administrative document references and dates have no embedded space.
                return flat(t)
            tokens=[v.strip() for v in line.split('\t') if v.strip()]
            validno=[t for t in tokens if re.fullmatch(r'[가-힣]{2,14}-[0-9]{1,8}',tidy(t))]
            validdates=[dates(tidy(t)) for t in tokens if re.fullmatch(r'\d{4}[-./]\d{1,2}[-./]\d{1,2}\.?',tidy(t))]
            if len(validno)==len(validdates)==1 and validdates[0]:
                if ('수집승인번호' in after or '수집승인번호' in prev) and role==CERTAPP:
                    emit('permitNo',tidy(validno[0]));emit('permitDate',validdates[0][0])
                elif ('허가(신고)또는매각' in prev or '산림사업)번호' in after or '사업번호' in after):
                    emit('harvestNo',tidy(validno[0]));emit('harvestDate',validdates[0][0])
            if ('업체명' in prev and '대표자' in prev and '전화번호' in prev and '공급처' in prev and role==CERTAPP and len(tokens)==3):
                for k,v in zip(['supplyCompany','supplyRepresentative','supplyPhone'],tokens):emit(k,valid_string(k,v))
        if role in (COLLECT,CERTAPP) and '국유림관리소' in after[:14] and '단체/' in prev and re.fullmatch(r'[가-힣]{2,14}(?:시|군|구|도|청|관리소)',f):
            emit('harvestAuthority',f)
        if role==CERTAPP and '생산예정량' in prev and '미이용산림바이오매스(톤)' in prev and len(cols)==1:
            emit('permitPlannedTotal',qty(cols[0],'t','t')) if re.search(r'ton|t$|톤',cols[0],re.I) else None
        if role==CERTAPP and len(cols) in (3,4) and flat(cols[0])=='목재펠릿' and flat(cols[2])=='목재칩':
            emit('pelletT',qty(cols[1],'t','t'))
            if len(cols)==4:emit('chipT',qty(cols[3],'t','t'))
        if role==PERMIT:
            if re.match(r'^(?:합계|총계|계)\s*[:：]?',f) and '톤' in head and ('허가' in head or '예정수량' in head):
                vv=number_off(line,'ton');emit('permitPlannedTotal',vv)
            if '미이용산림바이오매스수집허가증' in f or '제42호의4서식' in f:continue
        if role in (COLLECT,CERTAPP,SURVEY):
            # Unit table row can contain glyph spaces within one numeric cell while the real column gaps are tabs.
            if '\t' in line and len(cols) in (4,5):
                cells=[re.sub(r'(?<=\d) +(?=\d)', '',v) for v in cols]
                if all(re.fullmatch(NUM+r'(?:\s*(?:m[23]|ton|kg|t|톤|본|ha))?',v,re.I) for v in cells):
                    line='\t'.join(cells)
            pat=r'^(?:'+NUM+r'\s*(?:m[23]|ton|kg|t|톤|본|ha)?\s*){2,5}$'
            if re.search(r'\d[ ]+\d',line) or not re.fullmatch(pat,line.strip(),re.I):continue
            vals=list(re.finditer('('+NUM+r')\s*(m[23]|ton|kg|t|톤|본|ha)?',line,re.I))
            if len(vals)==2:
                # Both headers must be on the immediately preceding line(s), with units.
                prev=flat(lines[ix-1]).lower() if ix else ''
                area='수집면적' if role==CERTAPP else '벌채면적'
                if area in prev and '본수' in prev and ('m2' in prev or 'ha' in prev) and '(본)' in prev:
                    emit('collectAreaM2' if role==CERTAPP else 'harvestAreaM2',qty(vals[0][0],'m2','ha' if 'ha' in prev else 'm2'))
                    emit('treeCount',qty(vals[1][0],'본','본'))
            if len(vals) not in (4,5) or ('침엽수' not in head or '활엽수' not in head or '합계' not in head):continue
            if '재적' not in head or ('톤' not in head and 'ton' not in head and 'ton' not in line.lower()):continue
            if len(vals)==5:
                if role!=COLLECT or '수집면적' not in head or 'm2' not in head:continue
                emit('collectAreaM2',qty(vals[0][0],'m2','m2'));vals=vals[1:]
            prefix='actual' if role==CERTAPP else 'planned'
            values=[qty(m[0],u,u) for m,u in zip(vals,('m3','t','t','t'))]
            if any(v is None for v in values) or abs(Decimal(values[1])-Decimal(values[2])-Decimal(values[3]))>Decimal('.01'):continue
            for suffix,v in zip(['Volume','TotalSource','Con','Broad'],values):emit(prefix+suffix,v,'재적 / 합계 / 침엽수 / 활엽수 · '+line)
    if role==PERMIT:
        # 별지 제42호의4: 수집허가증은 일부 지자체에서 총계 행 없이 괄호 속 중량 하나만 인쇄한다.
        # 톤 후보가 복수인 경우 수종별 값을 임의 합산하지 않는다.
        table=[];begun=False
        for j,line in enumerate(lines):
            f=flat(line);prev=flat(lines[j-1]) if j else '';nxt=flat(lines[j+1]) if j+1<len(lines) else ''
            if '허가수량' in f:begun=True
            if '수집기간' in f:
                begun=False
                ds=dates(line)
                if ds and (len(ds)==2 or re.search(r'~|부터|까지',line)):add(out,'permitEnd',ds[-1],loc,line,role)
            if begun:table.append(line)
            if matches(line,'임산물') and '소재지' in nxt[:6]:
                ix=matches(line,'임산물').end();v=valid_string('site',line[ix:].strip(' :：\t'));add(out,'site',v,loc,line,role)
            if '벌채면적' in f and ('수집면적' in nxt or '수집면적' in prev or '수집면적' in f):
                ar=metric(line,'area')
                if len(ar)==2:
                    for k,m in zip(['harvestAreaM2','collectAreaM2'],ar):add(out,k,number_off(m.group(0),'area'),loc,line,role)
            if re.fullmatch(r'20\d{2}년\d{1,2}월\d{1,2}일',f) and re.search(r'(?:시장|군수|구청장|산림청장|국유림관리소장).*$',nxt):
                ds=dates(f)
                if ds:add(out,'permitDate',ds[0],loc,line,role)
        if table:
            hits=[]
            for l in table:
                if '변경전' in flat(l) or '당초' in flat(l):hits=[];break
                for m in metric(l,'ton'):
                    hits.append((number_off(m.group(0),'ton'),l))
            if len(hits)==1:add(out,'permitPlannedTotal',hits[0][0],loc,'허가수량 · '+hits[0][1],role)
    return out

def details(filename,records):
    if '샘플' in Path(filename).stem or '양식' in Path(filename).stem:return {}
    subset=weigh_subset(filename,records)
    if not subset:return {}
    rows=weigh_rows(subset)
    for row in rows:
        if 'OCR' in str(row.get('location','')).upper():row['ocr']=True
    return {'weighRows':rows} if rows else {}

def batch_tags(text):
    """Only explicit batch labels. Parcel numbers and 1차중량/2차시간 are not batch labels."""
    s=norm(text)
    if re.search(r'\d+\s*[-~·,ㆍ]\s*\d+\s*차', s) and re.search(r'(?:^|[_ (·])\d+\s*[-~·,ㆍ]\s*\d+\s*차',s):
        return ()
    values=re.findall(r'(?<![0-9가-힣])(?:제\s*)?([1-9][0-9]{0,2})\s*차(?=$|[^0-9가-힣])',s)
    return tuple(sorted({int(v) for v in values}))

def parcel_anchor(text):
    """Literal locality and parcel used to flag possible mixing; no fuzzy address auto-merge."""
    s=norm(text)
    # Keep the mountain prefix. Ordinary parcel 23 and 산23 can identify different parcels.
    found=re.search(r'([가-힣0-9]+(?:리|동))\s*(산\s*)?(\d+(?:\s*-\s*\d+)?)\s*(?:번지|임)?',s)
    if found:
        locality=found[1]
        if locality.endswith('산림지리'):return ''
        return locality+' '+('산' if found[2] else '')+flat(found[3])
    return ''

def scope_evidence(filename,records,kind,candidates,relative_path=''):
    """Non-identifying reconciliation keys read from this file; never used as new fill values."""
    scope_kind=kind if kind in (WEIGH,ISSUED,CERTAPP,COLLECT,SURVEY,PERMIT,HARVEST,DESIGN,CONTRACT,POA) else classify(filename,records)
    meta={'name':filename,'kind':scope_kind,'sites':[],'batches':[],'from':'','to':'','tonnes':''}
    if scope_kind==ISSUED or scope_kind==UNKNOWN:return meta
    if scope_kind in (CERTAPP,WEIGH):
        parts=Path(str(relative_path or filename).replace('\\','/')).parts
        file_tags=batch_tags(Path(parts[-1]).stem) if parts else ()
        dir_tags=next((tags for part in reversed(parts[:-1]) if (tags:=batch_tags(part))),())
        meta['batches']=list(file_tags or dir_tags)
    vals=collections.defaultdict(set)
    for c in candidates:
        if c.get('ocr'):continue
        vals[c['key']].add(str(c['value']))
    anchors={p for s in vals['site'] if (p:=parcel_anchor(s))}
    if scope_kind==DESIGN and (plot:=design_plot(filename,records)):
        anchors.add(parcel_anchor(plot['site']))
    if scope_kind==WEIGH:
        for sheet,data in grouped(records)[0].items():
            site_col=date_col=None
            for row in data:
                cells=row.get('cells',{})
                cols={re.sub(r'\d+$','',a):str(v) for a,v in cells.items()}
                reverse={flat(v):col for col,v in cols.items()}
                if '소재지' in reverse and ('계량일자' in reverse or '계근일자' in reverse):
                    site_col=reverse['소재지'];date_col=reverse.get('계량일자') or reverse.get('계근일자')
                    continue
                if site_col and sheet_date(cols.get(date_col,'')):
                    anchor=parcel_anchor(cols.get(site_col,''))
                    if anchor:anchors.add(anchor)
    meta['sites']=sorted(anchors)
    for field,key in [('actualFrom','from'),('actualTo','to'),('actualTotalSource','tonnes')]:
        if len(vals[field])==1:meta[key]=next(iter(vals[field]))
    return meta

def other_batch(meta, batch):
    if meta['kind'] not in (WEIGH,CERTAPP) or not re.fullmatch(r'[1-9]\d{0,2}',str(batch or '')):return False
    return bool(meta.get('batches')) and int(batch) not in meta['batches']

def matched_history(scopes,batch=''):
    """Disjoint older signed application may accompany a current one with positive site/period/weight evidence."""
    active=[m for m in scopes if not other_batch(m,batch)]
    weights=[m for m in active if m['kind']==WEIGH]
    # More than one weighing workbook can outline overlapping deliveries: leave that grouping to the operator.
    if len(weights)!=1:return set()
    w=weights[0]
    if len(w['sites'])!=1 or not all(w[k] for k in ('from','to','tonnes')):return set()
    apps=[m for m in active if m['kind']==CERTAPP and m['sites']==w['sites'] and all(m[k] for k in ('from','to','tonnes'))]
    def same(m):
        try:return m['from']==w['from'] and m['to']==w['to'] and Decimal(m['tonnes'])==Decimal(w['tonnes'])
        except InvalidOperation:return False
    if not any(same(m) for m in apps):return set()
    # A second document for the same dates with a conflicting quantity is a conflict, not a prior batch.
    return {m['name'] for m in apps if m['to']<w['from'] or m['from']>w['to']}

def scope_conflicts(scopes,batch=''):
    """Return file names whose bundle needs review, and Korean explanations for the evidence register."""
    applicable=[m for m in scopes if m['kind'] in (WEIGH,CERTAPP,COLLECT,PERMIT,HARVEST,SURVEY,DESIGN,CONTRACT,POA)]
    held=set();warnings=[]
    active=[m for m in applicable if not other_batch(m,batch)]
    for m in applicable:
        if other_batch(m,batch):
            held.add(m['name']);warnings.append(m['name']+' · 지정한 '+str(batch)+'차와 다른 차수의 참고 자료입니다.')
    current=[m for m in active if m['kind'] in (CERTAPP,WEIGH)]
    bc={b for m in current for b in m['batches']}
    if len(bc)>1:
        held.update(m['name'] for m in current)
        warnings.append('증명 신청서·계근 자료에 서로 다른 차수 표기가 있습니다. 이번 차수의 자료만 선택하세요.')
    site_sources=[m for m in active if m['sites']]
    for i,left in enumerate(site_sources):
        for right in site_sources[i+1:]:
            if set(left['sites']).isdisjoint(right['sites']):
                held.update(m['name'] for m in active)
                warnings.append('임산물 소재지의 대표 지번이 서로 다릅니다. '+left['name']+' ('+left['sites'][0]+') / '+right['name']+' ('+right['sites'][0]+'). 동일 허가의 복수 필지인지 확인하세요.')
                break
        if held.issuperset(m['name'] for m in active):break
    for m in current:
        if m['kind']==WEIGH and len(m['sites'])>1:
            held.update(x['name'] for x in current)
            warnings.append(m['name']+' · 하나의 계근 자료에 대표 지번이 여러 개입니다. 현장과 대상 운행을 확인하세요.')
    apps=[m for m in current if m['kind']==CERTAPP and m['from'] and m['to']]
    weights=[m for m in current if m['kind']==WEIGH]
    if len({(a['from'],a['to']) for a in apps})>1:
        held.update(m['name'] for m in current)
        warnings.append('증명 발급신청서들의 실제 수집기간이 다릅니다. 차수와 보완·정정 관계를 확인하세요.')
    if apps and weights and all(w['from'] and w['to'] for w in weights):
        day1=min(w['from'] for w in weights);day2=max(w['to'] for w in weights)
        if any((a['from'],a['to'])!=(day1,day2) for a in apps):
            held.update(m['name'] for m in current)
            warnings.append('신청서 수집기간과 계근자료 최초·최종일('+day1+' ~ '+day2+')이 다릅니다. 두 기간과 반품·별도 반출일자를 확인하세요.')
    return held,list(dict.fromkeys(warnings))

def issued_references(filename,records):
    """Audit-only metadata from issued papers. Kept off the editable application in all cases."""
    if classify(filename,records)!=ISSUED:return []
    result=[]
    qty_pat=NUM+r'(?:\s*)(?:톤|t(?:on)?)(?![a-z])'
    for r in records:
        if not r.get('text'):continue
        loc=r.get('loc','본문')
        lines=[compact(x) for x in str(r['text']).splitlines() if compact(x)]
        if not lines:continue
        for chosen in page_candidates(ISSUED,r):
            if chosen['key'] in ('certIssuedNo','certIssuedDate','certIssuer','certIssuedT'):
                result.append(chosen)
        for i,line in enumerate(lines):
            label=flat(line);docnum=None
            if re.match(r'^(?:발급번호|제?20\d{2}[-－–])',label):
                docnum=re.search(r'(?:제\s*)?20\d{2}\s*[-－–]\s*\d{1,6}\s*호',line)
            if docnum:
                res=flat(docnum[0]).replace('－','-').replace('–','-')
                add(result,'certIssuedNo',res,loc,docnum[0],ISSUED)
            line_text=line
            if re.fullmatch(r'(?:\d+[.)])?증명수량[:：]?',label) and i+1<len(lines):line_text+=' '+lines[i+1]
            m=re.search(spaced('증명수량')+r'\s*[:：]?\s*('+qty_pat+r')',line_text,re.I)
            if m:add(result,'certIssuedT',number_off(m[1],'ton'),loc,m[0],ISSUED)
            for label,key in [('목재펠릿','issuedPelletT'),('목재칩','issuedChipT')]:
                # Recognized quantity only when explicitly associated with this product on the same line.
                if not re.search(spaced(label),line):continue
                vals=metric(line,'ton')
                if len(vals)==1 and (re.search(r'생산가능량|인정|제품량',flat(line)) or re.match(r'^\(?'+spaced(label),line)):
                    m=vals[0];add(result,key,number_off(m[0],'ton'),loc,line,ISSUED)
        if r.get('ocr') or 'OCR' in str(loc).upper():
            for c in result:
                if c['location']==loc and not c.get('ocr'):
                    c['ocr']=True
    dedup={}
    for c in result:
        if c.get('ocr') and not c['excerpt'].startswith('[OCR 확인]'):c['excerpt']='[OCR 확인] '+c['excerpt']
        dedup[(c['key'],flat(c['value']),c['location'])]=c
    return list(dedup.values())





