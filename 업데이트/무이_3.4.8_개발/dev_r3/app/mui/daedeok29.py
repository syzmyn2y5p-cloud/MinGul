"""DARI 성적서 읽기. 정량한계, 분석 기준, 동일시료와 재발행을 구분한다."""
import re, hashlib, datetime, threading
_LOAD = threading.RLock()
_NO=r'[DKF]-\d{2}-\d{4,6}(?:-\d)?(?:/M\d+)?'
_DT=r'(20\d{2})[.년/-] *([01]?\d)[.월/-] *([0-3]?\d)'
_BASE={'ar':'인수','ad':'기건','d':'건조','-':'','daf':'무수무회'}
_TAGS={'직경':'지름','함수율':'수분','총 수분':'수분','총 황함량':'총황','크롬':'크로뮴',
       'Diameter':'지름','Length':'길이','Unit Volume Mass':'겉보기밀도','Fines':'미세분','Durability':'내구성',
       'Total Moisture':'수분','Ash content':'회분','Biomass Content':'바이오매스함량','Volatile Matter':'휘발분',
       'particles':'비유동입자총량','Fixed Carbon':'고정탄소','Other Additives':'기타첨가물','(Material Appearance)':'이물질','Na + K':'나트륨+칼륨'}
_SYM=dict(zip('As Cd Cr Cu Pb Hg Ni Zn Cl S N H C Al Ca K Mg Na Mn P Si Ti Fe Co V Sb Sn Tl Br F'.split(),
'비소 카드뮴 크로뮴 구리 납 수은 니켈 아연 염소 황 질소 수소 탄소 알루미늄 칼슘 칼륨 마그네슘 나트륨 망간 인 규소 티타늄 철 코발트 바나듐 안티몬 주석 탈륨 브롬 불소'.split()))
_REG=['지름','길이','겉보기밀도','미세분','내구성','수분','회분','순발열량(MJ)','질소','황','염소','크로뮴','니켈','구리','아연','비소','카드뮴','수은','납']
def _find(pattern,s):
    m=re.search(pattern,s,re.M|re.I)
    return m.group(1).strip() if m else ''
def _date(pattern,s):
    m=re.search(pattern+_DT,s,re.M|re.I)
    if m:
        try:return datetime.date(*(int(k) for k in m.groups())).isoformat()
        except ValueError:pass
    return ''
def _number(x):
    x=x.replace(' ','').replace(',','')
    if x.startswith(('<','>','≤','≥')):return x
    return float(x) if '.' in x else int(x)
def _name(s):
    s=re.sub(r'^(?:\d\)|.*?\)\s+(?=Biomass Content|기타첨가물))','',s).strip('* ')
    sm=re.match(r'([A-Z][a-z]?) \(',s)
    if sm:return _SYM.get(sm[1],s)
    return _TAGS.get(s,s)
def _reg(text):
    # 19개 항목 순서와 실제 결과열 수가 모두 맞는 고정 공문 서식만 허용.
    titles=text.split('검사항목')[-1].replace('크롬','크로뮴')
    labels=['직경','길이','겉보기밀도','미세분','내구성','함수율','회분','순발열량','질소','황','염소']+_REG[11:]
    if not re.search('.*?'.join(labels),titles,re.S):return []
    vals=re.findall(r'^(?:D10,.*?12±1|D08, 8 ± 1|3\.15.*?≤ *\d+|[≥≤] *[\d.]+) *([<>]? *\d+(?:\.\d+)?) *$',text,re.M)
    if len(vals)!=19:return []
    return [(name,_number(v), ['mm','mm','kg/m³'][i] if i<3 else 'MJ/kg' if i==7 else 'mg/kg' if i>10 else '%',
             '건조' if i in (6,8,9,10) or i>10 else '습량' if i==5 else '') for i,(name,v) in enumerate(zip(_REG,vals))]
def _measure(text):
    out=[]; prev=''
    for line in text.splitlines():
        if re.match(r'^(?:유전자분석|DNA Test|brasiliensis\))',line,re.I):
            m=re.search(r'(Negative|Positive)',line,re.I)
            if m:out.append(('유전자분석(고무나무)' if 'brasiliensis' in line.lower() else '유전자분석(왕겨)',m[1],'-',''))
            continue
        m=re.match(r'^(?:(.{1,60}?) )?(ar|d|ad|daf|-) (wt%|%|mg/kg|kg/㎥|mm|MJ/kg|kcal/kg|℃) ([<>≤≥]? *(?:\d{1,3}(?:[ ,]\d{3})+|\d+)(?:\.\d+)?)(?:\s|$)',line)
        if not m:
            if re.match(r'^(?:저위발열량|고위발열량|Net Calorific Value|Gross Calorific Value|Ash Fusion Temperature|Ash content|회분|.*?회분용융거동온도|회융점온도|유전자분석|[A-Z][a-z]? \([A-Za-z]+\)|\d\)[A-Z][A-Za-z0-9]+\*)',line):prev=line
            continue
        key,b,u,v=m.groups();key=key or prev
        if u=='kg/㎥':v=v.split(' ')[0]
        if u not in ('MJ/kg','kcal/kg') and 'Calorific' in key:continue
        if not key:continue
        if u in ('MJ/kg','kcal/kg'):
            if re.match('Net|저위',key):key='저위발열량'
            elif re.match('Gross|고위',key):key='고위발열량'
            else:continue
            if b!='ar':key+='('+_BASE[b]+')'
            if u=='MJ/kg':key+='(MJ)'
        elif u=='℃':
            m=re.search(r'\b(IDT|DT|HT|FT|ST)\b',key) or re.search(r'\b(IDT|DT|HT|FT|ST)\b',prev)
            key='회융점 '+(m[1] if m else '')+(' (산화)' if '산화' in key else ' (환원)' if '환원' in key or 'Reducing' in key else '')
        else:
            key=_name(key)
            if key=='Cl':key='회 성분 Cl'
        out.append((key,_number(v),{'kg/㎥':'kg/m³','wt%':'%'}.get(u,u),_BASE[b]))
    return out

def _classify(path,header,num):
    # 규격 통지서는 여러 납품처에 제출될 수 있어 보관 폴더를 납품처로 간주하지 않음.
    if num.startswith('F-'):return '미지정','규격검사','규격확인','규격·품질검사 결과 통지서 · 납품 실적 아님'
    if num in ('K-26-11899','D-26-11900') and '오션엔지니어링' in header:
        return '한국서부발전','성분검사','기준시험','오션엔지니어링 6.25 시험의뢰서·견적서의 태안 기준 · 발주·납품 미확인'
    direct=bool(re.search('KOREA SOUTH-EAST POWER|KOEN.YD',header,re.I))
    codes={'한국남동발전':'남동발전|KOEN|남동 SP','한국남부발전':'남부발전|KOSPO','한국서부발전':'서부발전|KOWEPO',
    '한국중부발전':'중부발전|KOMIPO','SGC에너지':'에스지씨에너지|SGC','한화에너지':'한화에너지','CGN대산전력':'CGN|대산전력','OCI SE':'OCI ?SE'}
    customers=[k for k,rgx in codes.items() if re.search(rgx,path,re.I)]
    co='한국남동발전' if direct else customers[0] if len(customers)==1 else '미지정'
    why='발전사 의뢰 또는 시료번호' if direct else '보관 폴더·파일명 기준' if co!='미지정' else '발전사 미확인'
    if '입찰' in path:return co,'성분검사','입찰용',why+' · 입찰용'
    if '사전' in path:return co,'사전검사','사전검사',why
    if '사후' in path or ('입고기간' in header and co!='미지정') or (co=='SGC에너지' and '대금청구' in path and num!='D-26-12022'):
        return co,'사후검사','사후검사',why
    return co,'성분검사','성분검사',why
def _parse_text(pages,path):
    if not pages:return []
    head=pages[0]
    if not re.search(r'대덕분석기술연구원|DAEDEOK ANALYTICAL RESEARCH|dari\.re\.kr',head,re.I):return []
    if not re.search(r'펠[릿렛]|pellet',head,re.I):return []
    isf=('결과 통지서' in head and '발급번호' in head)
    num=(_find(r'발급번호 제 *('+_NO+r')',head) if isf else
         _find(r'^(?:Test Report Number|접수번호) +('+_NO+r')',head) or _find(r'^(?:Test Report Number|접수번호) +('+_NO+r')',(pages[1] if len(pages)>1 else '')))
    if not num:return []
    if not isf and not re.search(r'TEST REPORT|시험성적서',head,re.I):return []
    if isf:
        if len(pages)<2:return []
        supplier=_find(r'^상호 (.+?) 대표자',head)
        date=_date(r'^',head)
        items=_reg(pages[1])
    else:
        supplier=_find(r'^Supplier +([^\n]+)',head) or _find(r'^(?:의뢰자|Applicant) +([^\n]+)',head).split(' Original Issued')[0]
        date=_date(r'(?:발행일|(?<!Original )Issued date)\s+(?:Refer to test result\s+)?',head)
        if not supplier:supplier=_find(r'^\d{4}\. *\d\d\. *\d\d\n([^\n]+)\nSample picture',head)
        items=_measure('\n'.join(pages[1:] or pages))
    if not items:return []
    if re.search(r'ECO ENERGY ONE',supplier,re.I):supplier='에코에너지원(주)'
    sample=_find(r'^(?:시료 시료명|Sample Name|목재제품 명칭\(모델 명칭\)) +([^\n]+)',head) or '목재펠릿'
    order=_find(r'^비고 (\d+차)',head) or (_find(r'(\d+차)',path.split('/')[-1]) if num in ('D-26-13354','D-26-13448') else '')
    if order:sample+=' '+order
    co,kind,purpose,why=_classify(path,head,num)
    notes=[why]
    land=_find(r'^(?:제조국|Country of Origin|생산국·생산업체명\(수입품일 경우\)) +([^/\n]+)',head)
    if isf:
        land=_find(r'^생산국·생산업체명.*?\) .*?(대한민국|한국|말레이시아|인도네시아|베트남|태국)(?: |/|$)',head)
        grade=_find(r'품질검사 결과.*?\) *(I[123]) ',head)
        if grade:notes.append('산업용 '+grade)
    if land=='-':land=''
    if land:notes.append('제조국 '+land)
    if num=='D-26-13538' and '인터텍킴스코' in head+pages[-1]:notes.append('유전자 시험은 인터텍킴스코 울산시험소 수행')
    group=''
    for s in head.splitlines():
        if re.search('동일시료|same sample',s,re.I):
            codes=sorted(set(re.findall(_NO,s)))
            if len(codes)>1:
                group='+'.join(codes)
                notes.append('동일시료 '+group)
    sampledate=_date('(?:Sampling date|시료채취일) *:? *',head)
    arrival=_date('입고기간 *:? *',head)
    ref=date[:7];basis='발급월'
    if not isf:
        if arrival:ref=arrival[:7];basis='입고월'
        elif (m:=re.search(r'(\d{2,4})년 *(\d{1,2})월 입고분',sample)):
            ref=f'20{m[1][-2:]}-{int(m[2]):02d}';basis='입고월'
        elif sampledate:ref=sampledate[:7];basis='시료채취월'
        elif (m:=re.search(r'(\d{2,4})년 *(\d{1,2})월 대금청구',path)):
            ref=f'20{m[1][-2:]}-{int(m[2]):02d}';basis='청구 대상월'
    supersedes=''
    if '/M' in num:
        notes.append('수정 발행')
        n,rev=num.split('/M')
        supersedes=n+('/M'+str(int(rev)-1) if int(rev)>1 else '')
    status='초안' if 'DRAFT' in (head+path).upper() else '확인'
    if not date and status!='초안':status='보류';notes.append('발행일 미확인')
    contract=_find(r'^(?:Sample Number|계약번호) (KOEN[^\n]+)',head)
    values={};units={};bases={}
    # 한 성적서에 여러 분석기준이 있으면 회분은 건조, 기타는 인수 우선. 다른 기준도 별도 보존.
    for k,v,u,b in sorted(items,key=lambda x: x[3] != ('건조' if x[0] in ('회분','염소','황','질소','수소','탄소') else '인수')):
        if k in values:
            if bases[k]==b and units[k]==u and values[k]==v:continue
            k+=f'({b or u})'
            if k in values:status='보류';notes.append('복수 결과 확인');continue
        values[k]=v;units[k]=u;bases[k]=b
    return [dict(no=num,company=co,lab='대덕분석기술연구원',supplier=supplier or '미지정',month=ref,basis=basis,date=date,
        sample=sample,page=('1' if len(pages)==1 else f'1~{len(pages)}'),kind=kind,purpose=purpose,contract=contract,status=status,values=values,
        units=units,bases=bases,note=' · '.join(notes),sampleGroup=group,origin=land,supersedes=supersedes)]
def parse(blob,path):
    if not blob.startswith(b'%PDF') or len(blob)>80000000:return []
    try:
        from . import daedscan29
    except ImportError:
        daedscan29=None
    if daedscan29 is not None and hashlib.sha256(blob).hexdigest() in getattr(daedscan29,'SCANS',{}):
        return daedscan29.parse(blob,path)
    import pypdfium2 as pdf
    with _LOAD, pdf.PdfDocument(blob) as doc:
        pages=[]
        if len(doc)>40:return []
        for idx in range(len(doc)):
            pg=doc[idx]
            try:
                tp=pg.get_textpage()
                try:t=tp.get_text_bounded()
                finally:tp.close()
            finally:pg.close()
            if idx==0 and not re.search(r'대덕분석기술연구원|DAEDEOK ANALYTICAL RESEARCH|dari\.re\.kr',t,re.I):return []
            pages.append('\n'.join(' '.join(l.split()) for l in t.replace('\x02','\n').splitlines() if l.strip()))
    return _parse_text(pages,path.replace('\\','/'))

