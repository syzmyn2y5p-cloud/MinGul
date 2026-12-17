"""수집신청·증명신청 공통 판독. 앞면 칸과 공문 근거를 같은 항목끼리만 연결한다."""
import datetime as dt
import re
from collections import defaultdict
from decimal import Decimal

from . import companies, collect_extract as ce, parcel
from .ledger import Ledger, Source

_N = r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
_U = r"(?:㎡|m[2²'’′￢』]|ha|㏊|제곱미터|평방미터|헥타르)"
_DATE = r'20[0-9oO]{2}[./년-][0-9oO]{1,2}[./월-][0-9oO]{1,2}(?!\d)'
_PAIR_NO = r'[가-힣]{2,13}(?:과|팀|소|단|센터|실|국|청|부|원|지사)-\d{1,8}'
_NO = _PAIR_NO+r'(?!\d)'
_BODY = r'(?:허가(?:\(?신고\)?)?(?:또는)?(?:매각)?|매각|신고)(?:[·ㆍ･]?\(?산림사[업입]\)?)?'
_HOLDER = r'수허가자(?:(?:또는|/|·)매수자)?'
_LABELS = dict(permitNo='벌채 허가(신고)번호',permitDate='벌채 허가(신고)일자',
               holder='수허가자 또는 매수자',applicantAddress='신청인 주소',holderAddress='수허가자 주소',
               fellingCount='벌채 본수',fellingAreaHa='벌채면적(ha)',collectAreaM2='수집면적(㎡)')
_FIX = str.maketrans('（）：－–—‐−','():-----')


def tight(text):
    return re.sub(r'\s+', '', str(text or '')).translate(_FIX)


def day(text):
    # 숫자 칸에 한해서만 OCR o/O를 바로잡는다. 기간 시작일을 허가일자로 대신하지 않는다.
    m = re.fullmatch(_DATE, text)
    if m:
        try:
            return dt.date(*(int(n) for n in re.split('[./년월-]', text.lower().replace('o','0')))).isoformat()
        except ValueError:
            return None


def count(raw, line=None):
    """본수 한 칸. 표의 여러 칸이 공백 없이 붙어 한 수로 읽힌 것은 쓰지 않는다."""
    raw=str(raw).rstrip('본')
    if not re.fullmatch(r'\d{1,3}(?:,\d{3})+|\d{1,7}',raw):
        return  # 쉼표 없이 8자리 이상
    if line is not None:
        token=r'\s*,\s*'.join(raw.split(','))
        if not re.search(r'(?<![\d.])'+token+r'(?![\d.])',str(line)):
            return  # 원문에서는 서로 떨어진 숫자
    return int(raw.replace(',',''))


def area(raw, unit, collect=False):
    value = Decimal(raw.replace(',',''))
    if value <= 0:
        return
    ha = unit.lower() in ('ha', '㏊', '헥타르')
    if ha != collect:
        return float(value)
    return float(value * 10000 if collect else value / 10000)


def owner(text):
    s = re.split(r'임산물소재지|벌[채재]목적|허가기간|(?:주)?소재지|연락처|전화|생년월일|주소|성명',tight(text).strip(':|'))
    v = s[0].strip('.,|')
    if (re.fullmatch(r'[가-힣a-zA-Z0-9㈜㈔㈀()·&,]{2,38}',v)
            and re.search('[가-힣a-zA-Z]',v)
            and not re.search('허가|벌[재채]|신청인|신고인|임산물|산림사업|사항|전화|면적|본수|기간|일자|번호|또는|매수자',v)):
        return v


def front(t):
    t = tight(t)
    return (not re.search('증명서?발급신청서|증명신청서',t[:360])
            and ('수집' in t or '42호의2서식' in t)
            and ('수허가자' in t or ('매각' in t and '번호' in t and '일자' in t))
            and re.search('변경신고서|허가신청서|수집신고서|42호의2서식|수집예정수량|허가기간',t))


def _cells(lines):
    """제목과 바로 밑 행을 좌표로 연결. 같은 줄의 두 수치는 서로 합치지 않는다."""
    for i,ln in enumerate(lines):
        runs=ln.get('runs') or []
        if not runs:
            continue
        head=tight(''.join(r[4] for r in runs))
        if ('매각' in head or '허가' in head) and '번호' in head and '일자' in head:
            fields=('permitNo','permitDate')
        elif re.search('벌[채재]면적',head) and '본수' in head:
            fields=('fellingAreaHa','fellingCount')
        elif '벌채면적' in head and '수집면적' in head:
            fields=('fellingAreaHa','collectAreaM2')
        elif re.search(r'수허가자(?:또는|/|·)매수자$',head):
            fields=('holder',)
        else:
            continue
        # 각 라벨 시작점. 왼쪽 섹션의 줄바꿈은 제외한다.
        starts=[]
        for x,y,x2,y2,word,*_ in runs:
            starts.extend([x]*len(tight(word)))
        left=starts[0]
        if len(fields)==2:
            p=head.index('번호' if fields[0]=='permitNo' else '면적')+2
            j=re.search(r'허가|매각|본수|수집면적',head[p:])
            if not j or p+j.start()>=len(starts):
                continue
            cut=starts[p+j.start()]-10
            if cut<=left+10:
                continue
        for row in lines[i+1:i+5]:
            if row.get('mid',0)-ln.get('mid',0)>47:
                break
            rr=row.get('runs',[])
            t=tight(''.join(r[4] for r in rr))
            if re.search('허가기|허가기간|수허가자|임산물소재지|수집기간|신청인|본수|면적',t):
                break
            if len(fields)==1:
                v=owner(''.join(r[4] for r in rr if r[0]>=left-12))
                if v:
                    yield 'holder',v
                    break
                continue
            a,b=(tight(''.join(r[4] for r in rr if r[0]>=left-12 and (r[0]<cut)==side)) for side in (True,False))
            if fields[0]=='permitNo':
                a=re.sub(r'([가-힣])-?\1-',r'\1-',a)
                if re.fullmatch(_NO,a):
                    yield 'permitNo',a
                m=re.fullmatch('('+_DATE+r')[일.]?',b)
                if m:
                    yield 'permitDate',day(m[1])
                if re.search(r'\d',a+b):
                    break
            else:
                if re.fullmatch(_N,a):
                    u=re.search(_U,head,re.I)
                    if u:
                        yield fields[0],area(a,u[0])
                if fields[1]=='fellingCount' and re.fullmatch(r'(?:\d{1,3}(?:,\d{3})+|\d+)본?',b):
                    yield fields[1],count(b)
                if fields[1]=='collectAreaM2' and re.fullmatch(_N,b):
                    u=re.search(_U,head[head.index('수집면적'):],re.I)
                    if u:
                        yield fields[1],area(b,u[0],True)
                if re.search(r'\d',a+b):
                    break


def form_values(text, lines=()):
    """일자와 번호의 인쇄 순서·PDF 글자층 순서가 달라도 같은 칸을 읽는다."""
    t=tight(text)
    out={}
    for key,field,pat in (('permitNo','번호',_NO),('permitDate','일자',_DATE)):
        m=re.search(_BODY+field+r':?('+pat+')',t)
        if m:
            out[key]=day(m[1]) if key=='permitDate' else m[1]
    pair=re.search(_BODY+r'번호[|:]?(?:'+_BODY+r')?일자[|:]?('+_PAIR_NO+r')[|:]?('+_DATE+r')',t)
    if pair:
        out.update(permitNo=pair[1],permitDate=day(pair[2]))
    for key,value in _cells(lines):
        if value and not out.get(key):
            out[key]=value
    for s in text.splitlines():
        label=re.search(_HOLDER+r':?(.+)$',tight(s))
        if label and not out.get('holder'):
            out['holder']=owner(label[1])
    if not out.get('holder'):
        m=re.search(_HOLDER+r':?(.{2,38}?)(?=임산물소재지|벌채목적|허가기간)',t)
        if m:
            out['holder']=owner(m[1])
    return {k:v for k,v in out.items() if v is not None}


def _areas(s):
    for m in re.finditer(r'(벌[채재]|수집)면적(?:\(('+_U+r')\))?:?(?:합계|총)?('+_N+r')(?![\d.,])('+_U+r')?',s,re.I):
        if not (m[2] or m[4]) or (m[2] and m[4] and m[2].lower() in ('ha','㏊') and m[4].lower() not in ('ha','㏊')):
            continue
        if re.search('소반|표준지|ha당|변경전',s[max(0,m.start()-12):m.start()],re.I):
            continue
        collect=m[1]=='수집'
        yield ('collectAreaM2' if collect else 'fellingAreaHa'),area(m[3],m[4] or m[2],collect)


def _numbers(text, official):
    t=tight(text)
    for line in re.sub(r'(?<=[적수)])\s*\n\s*(?=\d)', ' ', text).splitlines():
        s=tight(line)
        if '변경후' in s:
            s=s.rsplit('변경후',1)[1]
        elif '변경전' in s or '→' in s:
            continue
        yield from _areas(s)
        if re.search('표준지|잔존본수|ha당|조림본수|/ha|소반별',s,re.I) and not re.search('총벌채본수|벌채본수합계',s):
            continue
        if not re.search('벌[채재](?:예정)?본수',s) and (re.search('조림사유|조림목관리|식재|조림수종|조림목|조림계획|조림본수',s)
                or re.search('본수(?:계|합계|\\(본\\))?[:\\d,.]{1,14}(?:본)?조림(?:사유|목관리|수종|면적)',t)):
            continue
        m=re.search(r'(?:벌[채재](?:예정)?본수|전체본수|총본수|본수(?:합계|계|\(본\))|^본수)(?:\(본\))?:?(?:총)?(\d{1,3}(?:,\d{3})+|\d+)(?![\d,.])(?:본)?(?=$|[가-힣|])',s)
        if m:
            yield 'fellingCount',count(m[1],line)
    if official and ('벌채본수' in t or '벌채수량' in t) and not re.search('표준지|잔존본수|ha당|변경전|조림본수|조림사유|조림목관리|식재|본이상|본이하',t):
        # 수집 승인 표의 본수는 재적·중량과 같은 행에 놓이기도 한다.
        counts=set()
        for line in text.splitlines():
            for v in re.findall(r'(?<![\d,.])(\d{1,3}(?:,\d{3})+|\d+)본(?!수|당|/|이상|이하)',tight(line)):
                counts.add(count(v,line))
        counts.discard(None)
        if len(counts)==1:
            yield 'fellingCount',counts.pop()
    if '벌채면적' in t and '수집면적' in t and '허가수량' in t:
        section=t.split('허가수량')[0]
        sizes=[area(m[1],m[2],True) for m in re.finditer(r'(?<![\d.,])('+_N+')('+_U+')',section,re.I)]
        if len(sizes)==2 and sizes[0] and sizes[0]==sizes[1]:
            yield 'fellingAreaHa',sizes[0]/10000
            yield 'collectAreaM2',sizes[1]


def _addresses(text, applicant, form):
    rows=[s.strip() for s in text.splitlines() if s.strip()]
    for i,s in enumerate(rows):
        if '주소' not in tight(s):
            continue
        prefix=tight(' '.join(rows[max(0,i-4):i]+[re.split(r'주\s*소',s)[0]]))
        role=re.search(r'(신청인|신고인|수허가자|허가받은자|매수자|위임인|소유자)(?!.*(?:신청인|신고인|수허가자|허가받은자|매수자|위임인|소유자))',prefix)
        if not role or '소재지' in prefix[role.end():] or role[0] in ('위임인','소유자'):
            continue
        who=prefix[role.end():]
        if role[0]=='신청인' or (form and role[0]=='신고인'):
            found=companies.find(prefix if form else who)
            if (found and applicant not in found) or (not found and (form or who and not re.fullmatch(r'[\(\):|]*',who))):
                continue
            key='applicantAddress'
        else:
            key='holderAddress'
        parts=re.split(r'주\s*소\s*[:：]?',s,maxsplit=1)
        if len(parts)<2:
            continue
        v=parts[-1].strip() or (rows[i+1] if i+1<len(rows) else '')
        addr=ce.person_address(v)
        if addr:
            yield key,addr


def _back_area(lines):
    """뒷장의 수집면적 열만 읽는다. 옆 열은 재적과 중량이다."""
    for i,row in enumerate(lines):
        runs=row.get('runs') or []
        heading=tight(''.join(s[4] for s in runs))
        if not re.search('면적|수집',heading):
            continue
        for r in lines[i:i+6]:
            units=[(x[0],tight(x[4]).strip('()')) for x in r.get('runs',[]) if re.fullmatch(r'\(?'+_U+r'\)?',tight(x[4]),re.I)]
            if not units:
                continue
            for data in lines[i+1:i+11]:
                vals=[(x[0],tight(x[4])) for x in data.get('runs',[]) if re.fullmatch(_N,tight(x[4]))]
                if len(vals)>=4 and abs(vals[0][0]-units[0][0])<24:
                    return area(vals[0][1],units[0][1],True)
            break


def permit_site(case):
    """공문과 계량 원문이 일치할 때에만 부번 구분점이 추가 필지로 갈라진 것을 복구한다."""
    target=case.parcel
    doc=parcel.parse(case.L.get('permitParcel') or '')
    if not doc or not target or not getattr(target,'extra_lots',None) or target.key!=doc.key:
        return target
    def split(p):
        return tuple(n for lot in p.extra_lots for n in lot.split('-'))
    if len(target.extra_lots)<=len(doc.extra_lots) or split(target)!=split(doc):
        return target
    if any(getattr(target,k) and getattr(doc,k) and getattr(target,k)!=getattr(doc,k) for k in ('sigun','gu','eup')):
        return target
    tickets=[parcel.parse(str(row['site'])) for row in case.rows if row.get('site')]
    tickets=[p for p in tickets if p and p.key==doc.key and p.extra_lots]
    if tickets and all(p.extra_lots==doc.extra_lots and parcel.same(p,doc) for p in tickets):
        from copy import copy
        target=copy(target)
        target.extra_lots=doc.extra_lots
        case.L.note('허가증과 계량표에 같은 부번이 있어 해당 지번의 붙임표를 유지했습니다.','근거')
    return target


def _base_sheet(doc, cert, applicant):
    """기초자료의 명시된 벌채 계만 사용한다. 표준지 표본 본수나 ha당 본수는 제외한다."""
    from .numeric_history import find_sheet
    if find_sheet(doc.sheets,'1.발급신청서'):
        return
    if find_sheet(doc.sheets,'허가신청서') or find_sheet(doc.sheets,'신청서'):
        if not cert:
            return
        vals=ce.read_collect_workbook(doc)
        if 'address' in vals and applicant in companies.find(str(vals.get('applicantName',('',))[0])):
            v,sheet,ref,_=vals['address']
            if ce.person_address(v):
                yield 'applicantAddress',ce.person_address(v),f'{sheet}!{ref}',2
        if not cert:
            return
        for k in ('fellingCount','fellingAreaM2','collectAreaM2','permitNo','permitDate','holder'):
            if k not in vals:
                continue
            v,sheet,ref,_=vals[k]
            loc=f'{sheet}!{ref}'
            if k in ('permitNo','permitDate','holder'):
                if k=='permitDate':
                    from .weigh import _date
                    v=_date(v)
                elif k=='holder':
                    v=owner(v)
                elif not re.fullmatch(_NO,tight(v)):
                    continue
                if v:
                    yield k,v,loc,2
                continue
            if isinstance(v,(int,float)) and v>0:
                yield ('fellingAreaHa' if k=='fellingAreaM2' else k),v/10000 if k=='fellingAreaM2' else v,loc,2
        return
    if doc.group in ('weigh','tax','photo') or not (doc.group=='design' or any(re.search('기초자료|조사서|신고조서|재적|수량표|소반',tight(x)) for x in doc.sheets)):
        return
    for name,sheet in doc.sheets.items():
        g=ce._grid(sheet)
        for (r,c),v in g.items():
            if not re.fullmatch(r'(?:총|전체)?벌채(?:예정)?본수(?:합계|계)?(?:\(본\))?',tight(v)):
                continue
            raw=ce._right(g,r,c,n=4)
            if re.fullmatch(r'[\d,]+(?:\.0+)?본?',tight(raw)):
                yield 'fellingCount',int(float(tight(raw).rstrip('본').replace(',',''))),f'{name} {r}행 벌채본수',1
    if not cert:
        return
    comps=ce.read_design_workbook(doc,Ledger(),None,plot_use='all')
    if comps and all(cp.get('fellCount') is not None for cp in comps):
        yield 'fellingCount',sum(cp['fellCount'] for cp in comps),'기초자료 소반별 벌채본수 합계',1


def resolve(case, docs, cert=False):
    from . import scan333
    found=defaultdict(list)
    refs=[]
    L=case.L
    for d in docs:
        if not d.in_scope or getattr(d,'wrong_round',False) or getattr(d,'subtype','')=='holder_fragment':
            continue
        def add(key,v,loc,rank):
            if v is None or v=='' or (isinstance(v,(int,float)) and v<=0):
                return
            if key=='fellingCount':
                if not isinstance(v,(int,float)) or int(v)!=v or v>=10**7:
                    return
                v=int(v)
            if key=='permitDate':
                v=v.replace('-','.') if cert else v.replace('.','-')
            entry=(rank,v,Source(d.name,loc,sha256=d.sha256))
            if entry not in found[key]:
                found[key].append(entry)
        try:
            if d.sheets:
                for k,v,loc,rank in _base_sheet(d,cert,case.applicant):
                    add(k,v,loc,rank)
                continue
            if not d.pages or d.group in ('photo','photos','tax','weigh','register','seal'):
                continue
            if d.group in ('baseline','permit','design') and d.suffix=='.pdf':
                d.run_ocr()
            front_pages=set()
            for i,raw in enumerate(d.all_page_texts()):
                lines=scan333._lines(d,i)
                physical='\n'.join(row['text'] for row in lines if row.get('text'))
                views=list(dict.fromkeys(filter(None,[physical,raw]+d.page_variants(i))))
                content=tight(raw)
                loc=f'{i+1}쪽 '
                is_form=any(front(s) for s in views)
                if not cert and is_form:
                    continue
                if is_form:
                    front_pages.add(i)
                if i-1 in front_pages and '수집면적' in content and '수집예정수량' in content and '합계' in content:
                    add('collectAreaM2',_back_area(lines),loc+'수집신청서 수집면적 열',2)
                if re.search(r'증명서?발급신청서|증명서발급내역|제목.{0,32}증명서발급(?!신청)',content[:400]):
                    continue
                basis=bool(re.search('재적조서|기초자료|벌채예정수량조사|표준지|산림조사야장|수종별조사',content[:130]))
                official=not basis and not is_form and (bool(re.search('수집허가증|수집신청승인|수집허가알림|허가수량|신고수리증|벌채허가증|산지전용허가|입목벌채신고|시행.{2,16}과-',content))
                           or (d.group=='permit' and '공사계약' not in content))
                rank=3 if official else 2 if is_form else 1
                for s in views:
                    t=tight(s)
                    if is_form:
                        for k,v in form_values(s,lines).items():
                            add(k,v,loc+'수집신청서 '+_LABELS[k],2)
                    if official or is_form:
                        for k,v in _addresses(s,case.applicant,is_form):
                            add(k,v,loc+_LABELS[k],rank)
                    if official and not re.search('수집신청승인|수집허가증|수집승인|수집허가알림|증명서발급',t):
                        for k,v in form_values(s).items():
                            add(k,v,loc+'공문 '+_LABELS[k],3)
                    if official or is_form or basis or d.group in ('design','baseline') or '벌채본수' in t:
                        for k,v in _numbers(s,official):
                            add(k,v,loc+('공문·허가증 ' if official else '')+_LABELS[k],rank)
                    if '호' in t or '허가' in t or '수리' in t:
                        for m in re.finditer(r'('+_NO+r')\s*[\(\[]('+_DATE+r')\.?[\)\]]',t):
                            if day(m[2]):
                                refs.append((m[1],day(m[2]),Source(d.name,loc+'같은 허가번호의 명시 일자',sha256=d.sha256)))
        except Exception as exc:
            L.note(f'{d.name} · 허가 항목 보완 판독 실패 ({type(exc).__name__})','판독')
    number=L.get('permitNo')
    numbers={v for _,v,_ in found.get('permitNo',())}
    if not number and len(numbers)==1:
        number=numbers.pop()
    if number:
        for n,value,src in refs:
            if re.fullmatch(r'(?:시행|관련|문서번호|근거|허가번호|관련근거|관련문서|관련공문|단서)?'+re.escape(tight(number)),n) and tight(number)!=tight(L.get('approvalNo')):
                item=(3,value.replace('-','.') if cert else value,src)
                if item not in found['permitDate']:
                    found['permitDate'].append(item)
    for key,items in found.items():
        priority=max(item[0] for item in items)
        best=[(v,s) for rank,v,s in items if rank==priority]
        v,src=best[0]
        dest=key
        if not cert and priority==3:
            dest={'fellingCount':'acceptCount','fellingAreaHa':'acceptAreaHa'}.get(key,key)
        old=L.facts.get(dest)
        if old and old.status in ('직접입력','충돌'):
            continue
        if len({tight(x) for x,_ in best})>1:
            L.note(f'{_LABELS[key]} · {src.label()} 등 같은 우선순위의 값이 달라 원문 확인이 필요합니다.','충돌')
            continue
        if key=='permitDate' and number and numbers and not any(tight(n)==tight(number) for n in numbers) and priority<3:
            continue
        label=_LABELS[key]
        if old and L.get(dest) is not None:
            same=(tight(old.value)==tight(v) or (isinstance(v,(float,int)) and isinstance(old.value,(float,int)) and abs(old.value-v)<1e-7))
            if not same and (priority<3 or key in ('permitNo','permitDate','holder') and old.status=='확인' and not cert):
                continue
            if not same:
                old.alternatives.append((old.value,old.sources[0] if old.sources else None))
                L.note(f'{label} · {src.label()}의 명시값을 우선했습니다. 다른 자료 값은 검토 내역에 남겼습니다.','확인')
        if old and old.status=='확인' and priority<3:
            if src not in old.sources:
                old.sources.append(src)
            continue
        for j,(value,origin) in enumerate(best):
            L.put(dest,value,label,origin,status='기존작성본' if priority==2 else '확인',
                  note='공문 명시값' if priority==3 else '',override=(j==0))
    if cert:
        for src,key in [('acceptCount','fellingCount'),('acceptAreaHa','fellingAreaHa')]:
            if L.get(src) is not None and L.get(key) is None:
                L.put(key,L.get(src),_LABELS[key],L.facts[src].sources[0])
    from . import official344
    official344.apply(case, docs, cert)

