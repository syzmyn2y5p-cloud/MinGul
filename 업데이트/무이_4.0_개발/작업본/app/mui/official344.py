"""지자체 원문에서 같은 시행번호·시행일을 한 건으로 묶고 허가 항목별 이력을 적용한다."""
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from types import SimpleNamespace
import datetime
import re

from . import cert_permit341 as cp, permit_fields342 as pf, official332 as old
from .ledger import Ledger, Source
from .permit_fields342 import tight, day, _DATE, _NO, _N

_LABELS = dict(pf._LABELS, latestPermitNo='최종 벌채 시행번호', latestPermitDate='최종 벌채 시행일',
    approvalNo='수집 승인 시행번호',approvalDate='수집 승인 시행일', permitPeriod='벌채 허가기간',
    approvedPeriod='수집 허가기간', approvedTotal='수집 승인량(톤)', plannedConifer='침엽수(톤)',
    plannedBroadleaf='활엽수(톤)', acceptAreaHa='공문 벌채면적(ha)', acceptCount='공문 벌채본수',
    acceptVolume='공문 벌채재적(㎥)', fellingVolume='벌채재적(㎥)', holderBirth='수허가자 생년월일',
    collectorName='수집 신고인',collectorAddress='수집 신고인 주소',purpose='벌채목적',
    approvedSpeciesText='허가증 수종', purposeText='벌채목적', workType='작업종', logVolume='수집 허가 재적(㎥)',
    extPermitNo='벌채 변경 시행번호', extPermitDate='벌채 변경 시행일')
_DISP = re.compile(r'(?<!관련)(?:시행(?:번호)?|문서번호)[:：]?('+_NO+r')')
_REF = re.compile(r'(?:최초|당초|기존)(?:벌채|입목|산림사업|허가|신고|수리|매각|시행|공문|번호|일자|[.():·/])*?'
                  r'('+_NO+r')(?:호)?(?:\(|\[|,|시행일[:：]?)('+_DATE+r')')
_SKIP = re.compile(r'증명서?(?:발급|교부|송부)|보완(?:요청|통보)|반려|불허|취소|수수료|착수계|준공|계약체결|민원처리기간')
_COL = re.compile(r'수집(?:\(?변경\)?|신청|기간|수량|계획|의|신고|[·ㆍ()])*(?:허가|승인|변경|수리|연장|연기)|수집신청.{0,15}승인')
_LOG = re.compile(r'벌채|산림사업(?:시행|변경)?신고|산림경영계획|입목매각|임산물매각|입목수확|벌목허가|생산재매각')
_CHANGE = re.compile(r'변경|연장|연기|정정|정오|수정')
_BOX = re.compile(r'\[[^\]]{0,2}\]')
def permit_form(text):
    """'수집 [ √ ] 허가증 [ ] 신고증'처럼 선택 표시가 끼어 있는 허가증 서식 면."""
    t=_BOX.sub('',tight(text))
    return bool(re.search(r'수집\(?(?:변경)?\)?허가증',t[:260]) and '허가수량' in t and '벌채면적' in t)
def kind(text):
    """제목 우선. 본문의 증명서 발급 안내나 인용 문서는 제목으로 삼지 않는다."""
    t=tight(text)
    heading=t.partition('제목')[2] or t
    head=re.split(r'(?:1[.)]귀|귀하께서|귀하의|귀가정|귀사의|1\.민원|시행(?:번호)?[:：]?[가-힣]+과-)', heading[:104])[0]
    if re.match(r'산림경영계획(?:변경)?인가(?:알림|통보|승인|[([])',head):
        return ''  # 경영계획 인가 이후 발급되는 산림사업 신고 수리와 구분
    if _SKIP.search(head[:60]) or re.search('신청서|작성예시|사실확인서',head[:46]):
        return ''
    if _COL.search(head):
        return 'collect'
    if _LOG.search(head) and re.search('수리|허가|인가|통보|연장|연기|변경|신고|승인|매각',head):
        return 'log'
    return ''

def dispatch(text):
    for i,line in enumerate(text.splitlines()):
        m=_DISP.search(tight(line))
        if not m:
            continue
        tail=tight(line)[m.end():]
        if not tail or re.fullmatch(r'호?[\[(]?',tail):
            tail+=''.join(tight(s) for s in text.splitlines()[i+1:i+2])
        tail=re.split('접수|수신|전결',tail)[0]
        # OCR에서 30.)가 3이)로 읽힐 수 있다. 단일 숫자로 잘라 3일로 만들지 않는다.
        damaged=re.search(r'(20\d\d[./-]\d\d?[./-][123])이(?=[.)\]])',tail)
        if damaged:
            candidate=day(damaged[1]+'0')
            signed=re.search(r'전결[:：]?('+_DATE+r')',tight(text))
            if signed and candidate and day(signed[1])==candidate:
                yield m[1],candidate
            continue
        d=re.match(r'(?:호|\.|,|[\[(]|시행일(?:자)?|:)*('+_DATE+r')(?=$|[일.)\]])',tail)
        if d and day(d[1]):
            yield m[1],day(d[1])
    # 시행일이 괄호 안에 있으나 OCR에서 점만 탈락한 경우
    for m in re.finditer(r'시\s*행\s*([가-힣]{2,12}과-\d{1,8})\s*\(\s*(20\d\d)[.\s]+(\d\d?)[.\s]+(\d\d?)\s*\.?\s*\)',text):
        date=day('.'.join(m.groups()[1:]))
        if date:
            yield m[1],date

@dataclass
class Event:
    doc: object
    domain: str
    number: str
    date: str
    changed: bool
    index: int
    pages: list
    def source(self,i,label):
        return Source(self.doc.name,f'{i+1}쪽 {label}',sha256=self.doc.sha256)
    @property
    def order(self):
        return self.date, self.changed

def _pages(doc):
    if not getattr(doc,'in_scope',True) or getattr(doc,'wrong_round',False) or getattr(doc,'sheets',None):
        return []
    if getattr(doc,'group','') in ('photo','photos','tax','weigh','seal','register','design') or getattr(doc,'subtype','')=='holder_fragment':
        return []
    return cp.physical(doc) if getattr(doc,'pages',None) else []

def events(doc):
    pages=_pages(doc)
    if not pages:
        return []
    raw=doc.all_page_texts()
    groups=[]
    for i,s in enumerate(pages):
        t=tight(s)
        title='제목' in t[:330]
        if title or not groups or (groups[-1][1] and _DISP.search(t) and kind(s)):
            groups.append(([],[]))
        part,pairs=groups[-1]
        part.append((i,s))
        if pf.front(s) or re.search(r'^(?:미이용산림바이오매스)?증명서?발급신청서|증명서발급내역',t[:220]):
            continue
        for n,d in set(dispatch(s))|set(dispatch(raw[i])):
            pairs.append((n,d,i))
    result=[]
    for part,pairs in groups:
        text=part[0][1]
        t=tight(text)
        domain=kind(text) or kind(raw[part[0][0]])
        if (not domain and '제목' not in t[:330] and '수집허가증' in t[:200] and
                '허가수량' in t and '벌채면적' in t and not pf.front(text)):
            domain='collect'
        if not domain and '제목' not in t[:330] and not _SKIP.search(t[:190]) and any(permit_form(s) and not pf.front(s) for _,s in part):
            # 표지 공문이 저해상도 스캔이라 제목을 읽지 못해도 허가증 서식 면이 있으면 수집 허가 자료다.
            domain='collect'
        if not domain and '제목' not in t[:330] and not _SKIP.search(t[:190]):
            domain=next((kind(s) for _,s in part if re.search('수집변경?허가증|수집허가증|산림사업신고수리증',tight(s)[:200])), '')
        if not domain:
            continue
        title=(t.partition('제목')[2] or t)[:57]
        changed=bool(_CHANGE.search(re.split(r'1[.)]|귀하|시행',title)[0]))
        if not changed and not re.search('제목',t[:300]):
            changed=bool(_CHANGE.search(doc.name))
        if len({(n,d) for n,d,i in pairs})==1:
            n,d,i=pairs[0]
            result.append(Event(doc,domain,n,d,changed,i,part))
        elif changed:
            nos={m[1]:i for i,s in part for m in _DISP.finditer(tight(s))}
            if len(nos)==1:
                n,i=next(iter(nos.items()))
                result.append(Event(doc,domain,n,'',True,i,part))
            elif any('허가수량' in tight(s) for i,s in part):
                result.append(Event(doc,domain,'','',True,part[0][0],part))
        elif not pairs and domain=='log' and '수량(본)' in t and '사업기간' in t:
            result.append(Event(doc,domain,'','',changed,part[0][0],part))
        elif not pairs and domain=='collect' and any('허가수량' in tight(s) or re.search('수집(?:변경)?허가증',tight(s)[:210])
                or ('수집면적' in tight(s) and re.search(r'수집량\((?:㎥|m[³3])\)',tight(s),re.I)) for _,s in part):
            result.append(Event(doc,domain,'','',changed,part[0][0],part))
    return result

def newest(permits,values):
    """공문별 소반·합계 충돌이 개정으로 설명될 때만 해소한다."""
    if len({x for x,s in values})<2:
        return values
    ranks={(e.doc.sha256,i+1):e.order for doc in permits for e in events(doc) if e.date for i,s in e.pages}
    keys=[ranks.get((s.sha256,int(s.loc.split('쪽')[0]))) for _,s in values]
    if all(keys):
        return [v for k,v in zip(keys,values) if k==max(keys)]
    return values

def current(text):
    out=[]
    for line in text.splitlines():
        # 한글 미리보기의 빈 셀 <->는 변경 화살표가 아니다.
        t=tight(line).replace('<->','<>')
        if '변경후' in t or '→' in t or '->' in t:
            h=re.match(r'.*?(수집(?:예정|허가|승인)?(?:기간|수량|량|재적)|벌채(?:기간|면적|수량|본수|재적|목적)|허가기간|사업기간|본수|재적|침엽수|활엽수)',t)
            t=re.split(r'변경후|→|->',t)[-1].lstrip(']:.( )')
            line=(h[1] if h and h[1] not in t else '')+t
        elif '변경전' in t or '당초' in t and '변경' in t:
            continue
        out.append(line)
    return '\n'.join(out)

def span(text,collection):
    label='수집(?:허가|예정|승인)?기간' if collection else '(?:벌채|사업|허가|작업|산림사업)기간'
    period=None
    lines=text.splitlines()
    for i,line in enumerate(lines):
        t=tight(line)
        if not re.search(label+r'|연기기간|연장기간|변경후',t):
            continue
        if not collection and '수집' in t:
            continue
        if '변경전' in t and '변경후' not in t and not re.search('→|->',t):
            continue
        part=re.split(r'변경후|→|->',t)[-1]
        found=re.findall(_DATE,part)
        if len(found)<2 and i+1<len(lines) and re.match(r'^[~∼-]?20\d\d',tight(lines[i+1])):
            found.extend(re.findall(_DATE,tight(lines[i+1])))
        if len(found)==2:
            start,end=map(day,found)
            if start and end and start<=end:
                period=(start,end,bool(re.search('연기기간|연장기간',t)))
    if period is None and not collection:
        period=_span_rows(lines)
    return period

_LOOSE=r'(20\d\d)[.년/-]\|?(?:(\d{1,2})[.월/-]\|?(\d{1,2})|(\d{2})(\d{2}))(?!\d)[.일]?'
def _span_rows(lines):
    """신고수리증 표의 '사업기간' 표제와 두 날짜가 여러 줄로 나뉜 스캔 판독.

    표제 바로 뒤에 시작일·종료일이 이어질 때만 읽는다. 종료일의 점이 빠진 것(2026.12 31)은 월·일 두 자리씩으로 읽는다."""
    rows=[tight(x) for x in lines]
    found=set()
    for i,t in enumerate(rows):
        # 두 줄짜리 표제 '산림사업 / 기간' 사이 높이에 날짜 줄이 놓인 칸
        if (0<i<len(rows)-1 and re.fullmatch(_LOOSE+r'[~∼-]+'+_LOOSE,t) and re.match('기간',rows[i+1])
                and any(re.search(r'(?:사업|벌채|허가|작업)$',r) for r in rows[max(0,i-2):i]) and '수집' not in ''.join(rows[max(0,i-2):i])):
            rows[i]='사업기간'+t
            t=rows[i]
        m=re.search(r'(?:벌채|사업|허가|작업)기간',t)
        if not m and i and re.match('기간',t) and re.search(r'(?:사업|벌채|허가|작업)$',rows[i-1]):
            m=re.match('기간',t)
        if not m or re.search('수집|변경전|처리기간|연기|연장',t):
            continue
        chunk=t[m.end():]+'|'+'|'.join(rows[i+1:i+4])
        hit=re.match(r'[:|]*'+_LOOSE+r'[|~∼-]*(?:부터)?[|~∼-]*'+_LOOSE,chunk)
        if not hit:
            continue
        g=hit.groups()
        try:
            start,end=(datetime.date(int(p[0]),int(p[1] or p[3]),int(p[2] or p[4])).isoformat() for p in (g[:5],g[5:]))
        except ValueError:
            continue
        if start<=end:
            found.add((start,end))
    if len(found)==1:
        return (*found.pop(),False)

def purpose(text):
    for row in old.purpose_text(text).splitlines():
        # ‘벌채목적 □수확 ☑수종갱신’에서 표제보다 실제 선택 표시를 우선한다.
        marks=list(re.finditer(r'(?:☑|☒|■|\[[√✔✓∨vV]\])(?=(?:'+old._CHOICE+r'))',row))
        if len(marks)>1:
            continue  # 복수 선택은 수집신청서의 복수 항목 판독에 맡긴다.
        marker=marks[0] if marks else re.search(r'벌채목적|사업명|사업구분|사업종류|작업명',row)
        if not marker or re.search('예시|보기용|공통사항',row):
            continue
        tail=row[marker.end():].lstrip(':·()')
        if re.search('예시|해당없|비해당|아님|예방수칙|수확숲가꾸기|수확수종갱신|수종갱신피해목',tail):
            continue
        for r,v in [(r'(?:소나무)?재선충','산림병해충 방제'),('산불(?:로인한)?피해','산불 피해목'),
                    ('수종갱신','수종갱신'),('수확','수확'),('(?:산불예방)?숲가꾸기|솎아베기','숲가꾸기'),
                    ('산지개발|산지전용','산지개발'),('산림병해충방제','산림병해충 방제'),
                    ('도시숲|생활숲|가로수','도시숲·생활숲·가로수'),('풍해|수해|설해','풍해·수해·설해 피해목')]:
            if re.match(r,tail):
                return v,'재선충' in tail[:8]


def _person(t,collect):
    """수집 신고인과 벌채 수허가자를 서로 대체하지 않는다."""
    rows=t.splitlines()
    for i,line in enumerate(rows):
        s=tight(line)
        marker=r'(?:수집자|신청인|신고인|허가받은자)' if collect else r'(?:수허가자(?:또는매수자)?|신고인|매수자|신청인)'
        person=re.search(marker+r'(?:성명)?(?:\(업체명\))?:?(.+)',s)
        if not person and re.search('신고수리증|허가증|사업신고|수집신고증',tight(t)[:200]):
            person=re.search(r'(?:^성명|\(업체명\)|^명):?(.+)',s)
        if person:
            name=re.split(r'(?:0\d{1,2}-|대표자?|.{0,1}나\.소재지|임산물|귀하|전화|생년|주민|소재지|주소|[0-9]{5,}|[가-힣]?\((?:전라|강원|경기|충청|광주|대구|대전|경상|전북|전남|서울))',person[1])[0]
            name=pf.owner(name.strip(' |'))
            if (name and not re.search(r'귀하|변경|업체명|소유|사항|수집|관련|또는|법인|수확|개인|해당|일자|정보|첨부|본인|접수|연락|산림|동의|우편|자료|반드시|날인|신청|내용|서명|산물|^인$',name)
                    and name.count('(')==name.count(')') and len(name)<=25):
                yield ('collectorName' if collect else 'holder'),name
        if not collect:
            birth=re.search(r'(?:생년월일|주민등록번호):?((?:19|20)\d\d[./년-]\d\d?[./월-]\d\d?|\d{6})(?!\d)',s)
            if birth and not re.search('대리인|담당자|법인등록번호',s):
                parsed=pf.ce.loose_birth('생년월일 '+birth[1])
                if parsed:
                    yield 'holderBirth',parsed[0]
        if re.search('주소',s) and not re.search('소재지|담당자|민원실|대리인',s):
            v=re.split(r'주\s*소\s*[:：]?',line,maxsplit=1)[-1].strip()
            if not v and i+1<len(rows):
                v=rows[i+1]
            addr=pf.ce.person_address(v)
            if addr and re.search(marker+'|성명|업체명',tight(''.join(rows[max(0,i-4):i+1]))):
                yield ('collectorAddress' if collect else 'holderAddress'),addr

def _people(e):
    raw=e.doc.all_page_texts()
    for i,s in e.pages:
        if e.domain=='collect':
            from .permit345 import official
            for key,value in official(current(s)):
                if key in ('collectorName','collectorAddress'):
                    yield key,value,i
            for view in (s,raw[i]):
                head=tight(view)
                m=re.search(r'수집(?:변경)?허가증(?:성명|명)(?:\(업체명\))?:?(.{2,33}?)(?=전화|0\d{1,2}-|\(업체명\)|주소|임산물)',head)
                if m:
                    v=pf.owner(m[1])
                    if v and v.count('(')==v.count(')') and '업체명' not in v:
                        yield 'collectorName',v,i
                m=re.search(r'신청인[:：]?(.{2,23}?)(?:나\.소재지|다\.수집면적)',head)
                if m and pf.owner(m[1]):
                    yield 'collectorName',pf.owner(m[1]),i
        if i>e.index and not re.search('신고수리증|수리종|허가증|수집면적|산림사업신고|허가수량',tight(s)[:400]):
            continue
        if re.search(r'신고수리증|허가증|신고인|수허가자',tight(s)[:220]):
            for ln in s.splitlines()[:16]:
                addr=pf.ce.person_address(ln)
                if addr and not re.search('소재지|담당자|귀하|수신|임산물|시행',ln):
                    yield 'collectorAddress' if e.domain=='collect' else 'holderAddress',addr,i
        for k,v in _person(s,e.domain=='collect'):
            yield k,v,i

def preview_collector(docs):
    found=defaultdict(set)
    for doc in docs:
        for event in events(doc):
            if event.domain=='collect':
                for k,v,i in _people(event):
                    if k=='collectorName':
                        found[event.order].add(v)
    if found:
        names=found[max(found)]
        if len(names)==1:
            return next(iter(names))
    return ''

def _num(s):
    return float(s.replace(',',''))

def _weights(text):
    pattern=r'(?:톤|t(?:[o0]n)?)(?![a-z])'
    cubic=r"(?:㎥|m(?:³|3|\^3)|입방미터)"
    t=tight(text)
    if '허가수량' in t and '수집기간' in t:
        table=t.split('허가수량',1)[1].split('수집기간',1)[0]
        # 구서식은 앞쪽이 재적이고 괄호 안이 중량이다. 합계 열까지 합이 맞아야 한다.
        unitrows=re.findall(r'(침엽수|활엽수|합계)('+_N+r')(m3|[^\d(]{1,3})\(('+_N+r')톤\)',table)
        if len(unitrows)==3 and [r[0] for r in unitrows]==['침엽수','활엽수','합계']:
            vols=[Decimal(r[1].replace(',','')) for r in unitrows]
            tons=[Decimal(r[3].replace(',','')) for r in unitrows]
            if vols[0]+vols[1]==vols[2] and any('m' in r[2] or '㎥' in r[2] for r in unitrows):
                yield 'logVolume',float(vols[2])
            if tons[0]+tons[1]==tons[2]:
                for key,val in zip(('plannedConifer','plannedBroadleaf','approvedTotal'),tons):
                    yield key,float(val)
        if re.search(r'수량\(톤\)',table):
            totals=re.findall('('+_N+')톤',table)
            if len(totals)==1:
                yield 'approvedTotal',_num(totals[0])
            for key,label in (('plannedConifer','침엽수종'),('plannedBroadleaf','활엽수종')):
                m=re.search(label+r'\([^)]+\)('+_N+')',table)
                if m:
                    yield key,_num(m[1])
    for s in map(tight,text.splitlines()):
        if re.search('표준지|ha당|/ha|변경전|잔존|예시|당초|추가분|증가량|증감',s,re.I):
            continue
        for key,rx in [('plannedConifer',r'(?:(?<!기타)침엽수|[-·]침)'),('plannedBroadleaf',r'(?:(?<!기타)활엽수|[-·]활)'),
                       ('approvedTotal',r'(?:수집(?:예정|허가|승인)?(?:량|수량|중량)|허가수량|합계|^계|^중량)')]:
            m=re.search(rx+r'(?:\(톤\))?[:.]?('+_N+r')'+pattern,s,re.I)
            if m:
                yield key,_num(m[1])
        if not re.search('벌채재적|벌채수량|ha당|잔존|소반별',s,re.I):
            m=re.search(r'(?:원목|수집(?:허가|승인)?)?재적(?:량)?[:.]?('+_N+r')'+cubic,s,re.I)
            if not m:
                m=re.search(r'(?:원목|수집(?:허가|승인)?)?재적\('+cubic+r'\):?('+_N+r')(?![\d,.])',s,re.I)
            if not m and not re.search(r'침엽수|활엽수|소나무|참나무',s):
                m=re.search(_N+pattern+r'\(('+_N+r')'+cubic+r'\)',s,re.I)
            if m:
                yield 'logVolume',_num(m[1])
    # 허가증 수량 칸 'N톤 (N㎥)'. 글자 추출에서 위첨자가 빠져 '(Nm)'로 읽힌 것도 재적이다.
    for m in re.finditer(r'(?:수량\(톤\)|합계|허가수량)[^()]{0,55}?'+_N+pattern+r'\(('+_N+r')(?:'+cubic+r'|m(?=\)))\)',tight(text),re.I):
        if not re.search('침엽수|활엽수|소나무|참나무',m[0]):
            yield 'logVolume',_num(m[1])

def _extract(e,case,cert):
    collect=e.domain=='collect'
    pages=[(i,s) for i,s in e.pages if not pf.front(s) and not re.search(
        r'발급신청서|수량조사서|산림조사야장|목재생산업등록증|안전가이드|위임장|^신고조건|^허가조건',tight(s)[:90])]
    if not pages:
        return
    if collect:
        from .cert import read_collect_permit
        tmp=Ledger()
        proxy=SimpleNamespace(name=e.doc.name,sha256=e.doc.sha256,user_selected=getattr(e.doc,'user_selected',False),
                              all_page_texts=lambda:[current(s) for _,s in pages],ocr_layout={})
        read_collect_permit(proxy,tmp,getattr(case,'parcel',None))
        for key in ('approvedTotal','plannedConifer','plannedBroadleaf','approvedPeriod','workType','collectAreaM2','fellingAreaHa','purposeText'):
            if key=='approvedTotal' and any(re.search(r'합계[\d,.]+[^\d(]{1,3}\([\d,.]+톤\)',tight(s)) for _,s in pages):
                continue
            if key=='approvedTotal' and not re.search(r'허가수량|수집허가내역|수집승인내역',tight(''.join(s for _,s in pages))):
                continue
            if tmp.get(key) is not None:
                loc=tmp.facts[key].sources[0].loc
                p=re.match(r'(\d+)쪽',loc)
                yield key,tmp.get(key),pages[int(p[1])-1 if p else 0][0],0
    for key,v,i in _people(e):
        yield key,v,i,1
    for i,text in pages:
        body=current(text)
        t=tight(body)
        if i>e.index and not re.search(r'신고수리증|수집(?:변경)?허가증|벌채허가증|허가수량|신고수리내역|허가내역|신청수량',t[:500]):
            continue
        if re.search('수집허가내역|수집승인내역',t) and '지번' in t:
            continue # 필지별 행은 read_collect_permit에서만
        period=span(text,collect)
        if period:
            yield 'approvedPeriod' if collect else 'permitPeriod',period,i,3
        for k,v in pf._numbers(body,True):
            if not v or collect and k=='fellingCount':
                continue
            if not cert:
                k={'fellingCount':'acceptCount','fellingAreaHa':'acceptAreaHa'}.get(k,k)
            yield k,v,i,1
        if collect:
            from .permit345 import official
            for key,value in official(body):
                yield key,value,i,4
            for key,value in _weights(current(e.doc.all_page_texts()[i])):
                if key=='logVolume':
                    yield key,value,i,1
            for key,value in _weights(body):
                yield key,value,i,2
            continue
        if '수량(본)' in t and '사업기간' in t:
            for k,v in _stacked_quantity(e.doc,i,cert):
                yield k,v,i,3
        for k,v,sub,_ in old._amounts(body):
            if sub or k not in ('acceptCount','acceptVolume'):
                continue
            yield ({'acceptCount':'fellingCount','acceptVolume':'fellingVolume'}[k] if cert else k),v,i,2
        for row in body.splitlines():
            s=tight(row)
            m=re.search(r'(?:벌채|신청|입목)(?:수량|량|재적)[:.]?('+_N+r')(?:㎥|m3|m³)\(?([\d,]+)본',s)
            if m and pf.count(m[2],row):
                yield 'fellingCount' if cert else 'acceptCount',pf.count(m[2],row),i,2
                yield 'fellingVolume' if cert else 'acceptVolume',_num(m[1]),i,2
            m=re.search(r'(?:벌채방법|작업종|작업종류|벌채종류)[:.]?(모두베기|골라베기|모수작업|왜림작업|솎아베기|산물수집)',s)
            if m:
                yield 'workType',m[1],i,1
        mark=purpose(body)
        if mark:
            yield 'purposeText' if cert else 'purpose',mark[0],i,2
            yield '_pine',mark[1],i,2

def _application_split(case):
    total=getattr(case,'official344',{}).get('approvedTotal')
    if total is None:
        return
    rows={(c,b):s for t,c,b,s in getattr(case,'app_splits348',()) if abs(t-total)<=.010001 or abs(c+b-total)<=.010001}
    if len(rows)==1:
        (c,b),s=next(iter(rows.items()))
        return c,b,s

def reapply(case):
    """보조 판독 및 계산 중 오래된 값으로 돌아가지 않도록 원문 우선순위를 복원."""
    for k,value in getattr(case,'official344',{}).items():
        src=case._sources344[k]
        fact=case.L.fact(k,_LABELS.get(k,k))
        if fact.status=='직접입력':
            continue
        if value is None:
            pick=_application_split(case) if k in ('plannedConifer','plannedBroadleaf') else None
            if pick:
                # 변경 허가증에 수종별 중량이 없을 때: 합계가 최종 허가량과 같은 수집(변경)신청서의 배분으로 채운다.
                fact.value,fact.status,fact.need=pick[k=='plannedBroadleaf'],'기존작성본',''
                fact.note='최종 허가량과 합계가 같은 수집(변경)신청서의 침·활엽수 배분'
                if pick[2] not in fact.sources:
                    fact.sources.insert(0,pick[2])
                case.L.note(f'{_LABELS[k]} · 변경 허가증에 수종별 중량이 없어 {pick[2].label()}의 배분을 썼습니다. 허가증 원문과 대조하세요.','확인')
                continue
            case.L.conflict(k,'시행일 또는 같은 순위의 원문 대조 필요')
            continue
        if fact.value==value and fact.status=='확인' and fact.sources and fact.sources[0]==src:
            continue
        old._put(case,k,value,_LABELS.get(k,k),src,'벌채 최초 시행 근거' if k in ('permitNo','permitDate') else '항목별 최종 유효 공문')
        fact.need=''

def _pair(values,prefix,number,date,src,cert):
    values[prefix+'No']=number,src
    values[prefix+'Date']=(date.replace('-','.') if cert else date) or None,src

def _hint(e):
    """시행일을 읽지 못한 공문의 선후 근거. 같은 문서의 전결일과 허가증 발급일."""
    found=[]
    for _,s in e.pages:
        t=tight(s)
        found.extend(day(m[1]) for m in re.finditer(r'전결[:：]?('+_DATE+r')',t))
        if re.search(r'허가증|신고증|수리증',_BOX.sub('',t)[:260]):
            found.extend(day('.'.join(m.groups())) for m in re.finditer(r'(20\d\d)년(\d{1,2})월(\d{1,2})일',t))
    found=[d for d in found if d]
    return max(found) if found else ''

def _sequence(batch):
    """적용 순서. 시행일이 없는 변경 공문은 전결일·발급일, 그것도 없으면 '변경' 표시로 최초 공문 뒤에 둔다."""
    dated=[e.date for e in batch if e.date]
    keys={}
    for e in batch:
        keys[id(e)]=e.order
        if e.date or not e.changed:
            continue
        hint=_hint(e)
        if hint:
            keys[id(e)]=(hint,True)
        elif dated and not any(q.date and q.changed for q in batch) and sum(1 for q in batch if q.changed and not q.date)==1:
            keys[id(e)]=(max(dated),True,1)
    return keys

def _resolve(case,batch,cert):
    collection=batch[0].domain=='collect'
    L=case.L
    done={}
    period_start=None
    keys=_sequence(batch)
    for moment in sorted(set(keys.values())):
        candidates=defaultdict(list)
        same=[e for e in batch if keys[id(e)]==moment]
        prior_total=done.get('approvedTotal',(None,))[0]
        for e in same:
            for k,v,i,rank in _extract(e,case,cert):
                if v is None or v=='':
                    continue
                if k in ('permitPeriod','approvedPeriod'):
                    if isinstance(v,tuple):
                        start,end,extension=v
                        if extension and period_start and period_start<start:
                            start=period_start
                        v=('~' if collection else ' ~ ').join((start,end)).replace('-','.')
                candidates[k].append((rank,v,e.source(i,_LABELS.get(k,k))))
        for k,items in candidates.items():
            high=max(x[0] for x in items)
            selected=[(v,s) for rank,v,s in items if rank==high]
            if len({v for v,s in selected})!=1:
                L.note(f'{_LABELS.get(k,k)} · {selected[0][1].label()} 등 동일 순위 자료의 값이 달라 원문 확인이 필요합니다.','충돌')
                if len(same)>1:
                    done[k]=None,selected[0][1]
                continue
            value,src=selected[0]
            if k in ('permitPeriod','approvedPeriod'):
                period_start=value.split('~')[0].strip().replace('.','-')
            if k in done and done[k][0]!=value:
                L.note(f'{_LABELS.get(k,k)} 변경 · {done[k][1].label()} → {src.label()}','근거')
            done[k]=value,src
        if collection:
            # 총량만 고친 경우 기승인 재적을 새 수량의 재적으로 복사하지 않는다.
            if (prior_total and 'logVolume' in done and 'logVolume' not in candidates and
                    'approvedTotal' in candidates and done.get('approvedTotal',(None,))[0] is not None
                    and abs(prior_total-done['approvedTotal'][0])>.010001):
                done.pop('logVolume')
                L.note('최종 수집 승인량이 달라져 변경 전 재적을 사용하지 않습니다. 변경 후 신청서나 허가증 재적을 확인하세요.','수량')
            # 변경 공문이 총량만 정정하면 임의로 과거 침·활 비율을 옮기지 않는다.
            a,b='plannedConifer','plannedBroadleaf'
            if all(x in done and done[x][0] is not None for x in (a,b)):
                total=float(sum(Decimal(str(done[x][0])) for x in (a,b)))
                if (a in candidates or b in candidates) and 'approvedTotal' not in candidates:
                    done['approvedTotal']=total,done[a][1]
                elif 'approvedTotal' in done and done['approvedTotal'][0] is not None and abs(done['approvedTotal'][0]-total)>.000001:
                    if a in candidates and b in candidates:
                        L.note('공문 명시 수집량과 침·활엽수 합계가 다릅니다. 공문과 허가증의 반올림 및 정정 여부를 확인하세요.','검산')
                    for x in (a,b):
                        if x not in candidates:
                            done[x]=None,done['approvedTotal'][1]
                    if a not in candidates or b not in candidates:
                        L.note('최종 허가량과 기존 침·활엽수 합계가 다릅니다. 변경 후 수종별 수집량을 확인하세요.','충돌')
    pairs=[e for e in batch if e.date]
    final=max(batch,key=lambda e:keys[id(e)])
    if (collection and final.changed and not final.date
            and sum(1 for e in batch if keys[id(e)]==keys[id(final)])==1
            and (final.number or len(batch)>1)
            and (len(batch)==1 or keys[id(final)]!=final.order or all(not e.changed for e in batch if e is not final))
            and not any(q.number==final.number for q in pairs if final.number)):
        # 마지막 변경 공문: 수량·기간은 이 공문 값이고, 앞선 승인번호·일자는 변경 전 값이라 쓰지 않는다.
        hint=_hint(final)
        src=final.source(final.index,'변경 공문 · '+('전결일·발급일' if hint else '시행일 판독 불가'))
        if final.number:
            done['approvalNo']=final.number,src
            done['approvalDate']=((hint.replace('-','.') if cert else hint) or None),src
            L.note(f'{src.label()} · 변경 공문의 시행일을 읽지 못해 '+('같은 문서의 전결일·허가증 발급일을 승인일자로 썼습니다.' if hint
                   else '승인일자를 비웠습니다. 원문에서 시행일을 확인하세요.'),'확인')
        else:
            done['approvalNo']=done['approvalDate']=None,src
            L.note(f'{src.label()} · 변경 허가 공문의 시행번호를 읽지 못했습니다. 앞선 승인번호·일자는 변경 전 값이라 쓰지 않았습니다. '
                   '수량과 기간은 변경 허가증 값을 썼습니다. 원문에서 시행번호·시행일을 확인하세요.','충돌')
        return done
    unpaired=[e for e in batch if e.changed and e.number and not e.date and not any(q.number==e.number for q in pairs)
              and keys[id(e)]==e.order]
    if unpaired:
        e=unpaired[0]
        src=e.source(e.index,'시행일 누락 · 변경 공문')
        L.note(f'{src.label()} · 변경 공문에 시행일이 없어 선후관계를 확정할 수 없습니다. 원문 대조 필요.','충돌')
        if collection:
            # 단독 변경 공문도 이전 시행일·접수일과 섞지 않는다.
            done['approvalNo']=e.number if not pairs and len(unpaired)==1 else None,src
            done['approvalDate']=None,src
            if pairs:
                for key in ('approvedTotal','plannedConifer','plannedBroadleaf','approvedPeriod','logVolume'):
                    if key in done:
                        done[key]=None,src
            return done
    if not pairs:
        return done
    last=max(e.order for e in pairs)
    latest=[e for e in pairs if e.order==last]
    e=latest[0]
    src=e.source(e.index,'최종 시행번호·일자')
    if len({a.number for a in latest})>1:
        L.note(f'{last[0]} · 서로 다른 시행번호의 공문이 같은 날 발급되어 변경 순서를 확인해야 합니다.','충돌')
        _pair(done,'approval' if collection else 'latestPermit',None,'',src,cert)
    else:
        _pair(done,'approval' if collection else 'latestPermit',e.number,e.date,src,cert)
        if not collection and e.changed:
            _pair(done,'extPermit',e.number,e.date,src,cert)
    if not collection:
        originals=[(e.date,e.number,e.source(e.index,'최초 벌채 시행번호·일자')) for e in pairs if not e.changed]
        for e in pairs:
            if e.changed:
                for i,s in e.pages:
                    for m in _REF.finditer(tight(s)):
                        n=re.sub(r'^(?:벌채|신고|당초|허가|시행|공문|번호|수리)+','',m[1])
                        dt=day(m[2])
                        if dt and dt<=e.date and n!=e.number:
                            originals.append((dt,n,e.source(i,'변경 공문에 명시된 당초 시행 근거')))
        if originals:
            first=min(x[0] for x in originals)
            d,n,s=next(x for x in originals if x[0]==first)
            if len({no for dt,no,src in originals if dt==first})==1:
                _pair(done,'permit',n,d,s,cert)
            else:
                _pair(done,'permit',None,'',s,cert)
        elif L.get('permitNo') in {e.number for e in pairs}:
            _pair(done,'permit',None,'',src,cert)
            L.note('벌채 변경 공문에 최초 신고 시행 근거가 없어 매각·허가번호와 일자를 확인해야 합니다.','확인')
    if not collection and unpaired:
        src=unpaired[0].source(unpaired[0].index,'벌채 변경 시행일 확인')
        done['latestPermitDate']=done['latestPermitNo']=None,src
    return done

def apply(case,docs,cert=False):
    notices=[]
    plans=set()
    logging_report=False
    for d in docs:
        try:
            notices.extend(events(d))
            if not cert:
                for txt in _pages(d)[:1]:
                    head=tight(txt).partition('제목')[2][:82]
                    if re.match(r'산림경영계획(?:변경)?인가(?:알림|통보|승인|[([])',head):
                        plans.add(d.sha256)
                    elif re.search('산림사업신고|입목벌채',head):
                        logging_report=True
        except Exception as exc:
            case.L.note(f'{d.name} · 시행이력 판독 실패 ({type(exc).__name__})','판독')
    values={}
    for domain in (('collect','log') if cert else ('log',)):
        batch=[e for e in notices if e.domain==domain]
        if not batch:
            continue
        try:
            values.update(_resolve(case,batch,cert))
        except Exception as exc:
            case.L.note(f'{"수집" if domain=="collect" else "벌채"} 시행이력 대조 실패 ({type(exc).__name__})','판독')
    if not cert and 'permitPeriod' not in values and not case.L.get('permitPeriod') and not case.L.get('extPeriod'):
        recovered_all=[]
        for doc in docs:
            if getattr(doc,'group','')=='permit' and getattr(doc,'in_scope',True) and not getattr(doc,'wrong_round',False):
                try:
                    recovered=_recover_rows(doc)
                    if recovered:
                        case.L.note(f'{recovered[1].label()} · 표제와 날짜가 여러 줄로 나뉘어 읽힌 사업기간입니다. 원문과 대조하세요.','확인')
                    else:
                        recovered=_recover_period(doc)
                    if recovered:
                        recovered_all.append(recovered)
                except Exception as exc:
                    case.L.note(f'{doc.name} · 기간 보조 판독 실패 ({type(exc).__name__})','판독')
        if len({p[0] for p in recovered_all})==1:
            values['permitPeriod']=recovered_all[0]
    if logging_report and plans and 'permitNo' not in values:
        previous=case.L.facts.get('permitNo')
        if previous and previous.sources and previous.sources[0].sha256 in plans:
            src=previous.sources[0]
            values['permitNo']=values['permitDate']=None,src
            case.L.note('산림경영계획 인가와 산림사업 신고수리 공문이 따로 있습니다. 신고수리 시행번호·일자를 확인하세요.','충돌')
    case._pine344=values.pop('_pine',(False,None))[0]
    case.official344={k:v for k,(v,s) in values.items()}
    case._sources344={k:s for k,(v,s) in values.items()}
    if 'permitPeriod' in values and not cert:
        case.L.facts.pop('extPeriod',None)
    reapply(case)



def _recover_rows(doc):
    """기간 행의 표제와 날짜가 여러 줄로 나뉜 수리증·신고 공문. 문서에서 한 가지 기간만 읽힐 때 쓴다."""
    found={}
    for i,text in enumerate(cp.physical(doc)):
        t=tight(text)
        if '수집허가증' in t or not re.search('신고수리|수리증|벌채허가|산림사업신고|산림사업기간|입목벌채',t):
            continue
        p=_span_rows(text.splitlines())
        if p:
            found.setdefault(p[:2],i)
    if len(found)==1:
        (start,end),i=next(iter(found.items()))
        return ' ~ '.join((start,end)).replace('-','.'),Source(doc.name,f'{i+1}쪽 사업기간(줄 나뉨 판독)',sha256=doc.sha256)

def _recover_period(doc):
    """수리증의 기간 행이 깨진 경우 해당 영역을 서로 다른 해상도로 두 번 대조."""
    from . import readers
    for i,text in enumerate(cp.physical(doc)):
        t=tight(text)
        if not re.search('신고수리증|벌채허가증',t) or '수집허가증' in t:
            continue
        layouts=getattr(doc,'ocr_layout',{}).get(str(i),{})
        if not layouts:
            continue
        level=next(iter(layouts.values()))
        rows=[w[1]/level['h'] for w in level.get('words',()) if w[4]=='기간' and level.get('h')]
        if len(rows)!=1:
            continue
        results=[]
        for dpi in (150,200):
            with readers.render_page(doc.path,i,dpi) as img:
                w,h=img.size
                with img.crop((0,round(max(0,rows[0]-.05)*h),round(w*.88),round(min(1,rows[0]+.05)*h))) as part:
                    txt=readers.ocr_images([part])[0]
                    dates=re.findall(_DATE,re.sub(r'(?<=\d),(?=\d)', '.', tight(txt)))
                    if len(dates)==2 and '~' in txt and all(day(d) for d in dates):
                        results.append(tuple(day(d) for d in dates))
        if len(results)==2 and results[0]==results[1] and results[0][0]<=results[0][1]:
            return ' ~ '.join(results[0]).replace('-','.'),Source(doc.name,f'{i+1}쪽 수리증 기간 두 해상도 일치',sha256=doc.sha256)

def _stacked_quantity(doc,index,cert):
    """산림사업 신고내역의 '수량(본) / 재적' 상하 두 칸. 단일 사업·기간 열에 한한다."""
    from . import readers
    from PIL import Image, ImageOps, ImageFilter
    scans=getattr(doc,'ocr_layout',{}).get(str(index),{})
    if not scans:
        # PDF 문자층에서는 표 머릿글과 수종명, 두 수치의 뒤에 나란히 인쇄된 사업 기간으로 검증한다.
        raw=doc.all_page_texts()[index]
        if not all(k in tight(raw) for k in ('임소반','수량(본)','재적(㎥)','면적(ha)','사업기간')):
            return
        rows=re.findall(r'^[ \t]*([가-힣, \t]+?)('+_N+r')[ \t]+('+_DATE+r')\.?[ \t\r]*$',raw,re.M)
        methods=re.findall(r'(모두베기|골라베기|솎아베기)\s+(\d+\.\d+)',raw)
        if len(rows)!=2 or len(methods)!=1 or tight(rows[0][0])!=tight(rows[1][0]):
            return
        start,end=map(day,(rows[0][2],rows[1][2]))
        if start and end and start<=end and '.' not in rows[0][1] and '.' in rows[1][1] and pf.count(rows[0][1]):
            yield 'permitPeriod',(start,end,False)
            yield 'workType',methods[0][0]
            yield ('fellingAreaHa' if cert else 'acceptAreaHa'),float(methods[0][1])
            yield ('fellingCount' if cert else 'acceptCount'),int(_num(rows[0][1]))
            yield ('fellingVolume' if cert else 'acceptVolume'),_num(rows[1][1])
        return
    for dpi,lv in scans.items():
        if not str(dpi).isdigit() or not 80<=int(dpi)<=400 or not isinstance(lv,dict) or not lv.get('h') or not lv.get('w'):
            continue
        words=[(tight(v),x/lv['w'],y/lv['h'],w/lv['w'],h/lv['h']) for x,y,w,h,v,*_ in lv.get('words',[])]
        headers=[[r for r in words if r[0].startswith(k)] for k in ('수량(본)','재적(','사업기간','(ha)')]
        if not all(len(group)==1 for group in headers):
            continue
        head,vol,date,area=[a[0] for a in headers]
        mx=head[1]+head[3]/2
        if not (area[1]<mx<date[1] and abs(vol[1]-head[1])<.02 and head[2]<vol[2]<head[2]+.064):
            continue
        marks=sorted([r for r in words if r[1]>date[1]-.022 and r[2]>date[2] and r[0].startswith('20')],key=lambda r:r[2])
        if len(marks)!=2 or not .02<marks[1][2]-marks[0][2]<.065:
            continue
        start,end=marks[0][2],marks[1][2]
        def row(y):
            return ''.join(w[0] for w in sorted(words,key=lambda x:x[1]) if w[1]>date[1]-.022 and abs(w[2]-y)<.006)
        dates=[day(row(y).replace(',','.').rstrip('.')) for y in (start,end)]
        if all(dates) and dates[0]<=dates[1]:
            yield 'permitPeriod',(*dates,False)
        nums=[r[0] for r in words if start<r[2]<end and abs(r[1]-area[1])<.02 and re.fullmatch(r'\d+\.\d+',r[0])]
        if len(nums)==1:
            yield ('fellingAreaHa' if cert else 'acceptAreaHa'),float(nums[0])
        methods=[r[0] for r in words if start<r[2]<end and r[0] in ('모두베기','솎아베기','골라베기')]
        if len(methods)==1:
            yield 'workType',methods[0]
        if not readers.ocr_available():
            return
        samples=[]
        with readers.render_page(doc.path,index,int(dpi)) as im:
            if im.size!=(lv['w'],lv['h']):
                return
            for n,y in enumerate((start,end)):
                box=tuple(round(v*im.size[j%2]) for j,v in enumerate((mx-.088,y-.008,mx+.084,y+.021)))
                mono=ImageOps.autocontrast(im.crop(box).convert('L'),cutoff=2)
                for width in ((380,650,1050) if n==0 else (335,380,400,450,650)):
                    scaled=mono.resize((width,round(width*mono.height/mono.width)),Image.Resampling.LANCZOS)
                    variants=[scaled.filter(ImageFilter.UnsharpMask(1.7,225,3)),scaled.point(lambda v:0 if v<137 else 255)]
                    if n==1:
                        variants.append(scaled.point(lambda v:0 if v<121 else 255))
                    for img in variants:
                        samples.append((n,width,ImageOps.expand(img,border=24,fill=255).convert('RGB')))
        results=[defaultdict(set),defaultdict(set)]
        for (n,width,_),txt in zip(samples,readers.ocr_images([x[-1] for x in samples]) or []):
            regex=r'(?<![.,%\d])(\d{1,3}(?:,\d{3})+|\d{1,7})$' if n==0 else r'(?<![.,%\d])(\d{1,3}(?:,\d{3})+|\d{1,6})(\.\d{1,4})$'
            m=re.search(regex,txt.strip())
            if m:
                results[n][_num(m[0])].add(width)
        for n,counts in enumerate(results):
            accepted=[v for v,widths in counts.items() if len(widths)>=2]
            if len(accepted)==1 and accepted[0]>0:
                if n:
                    yield ('fellingVolume' if cert else 'acceptVolume'),accepted[0]
                else:
                    yield ('fellingCount' if cert else 'acceptCount'),int(accepted[0])
        return
