"""증명신청의 수집예정 재적·수종 등. 이번 접수의 수집 단계 근거만 읽는다."""
from collections import defaultdict
import re

from .ledger import Source
from . import collect_extract, scan333
from .permit_fields342 import tight, owner, area, front, _N, _U

_CUBIC = r'(?:㎥|m(?:³|3|\^3)|입방미터)'
_TON = r'(?:톤|t(?:on)?)'
_PURPOSE = r'(?:수확(?:벌채)?|수종갱신|숲가꾸기|산지개발|산지전용|산불피해목|(?:소나무)?재선충(?:병)?(?:방제)?|산림병해충방제|도시숲[·ㆍ]?생활숲[·ㆍ]?가로수|풍해[·ㆍ]수해[·ㆍ]설해피해목|기타)'
_WORK = r'(?:소구역모두베기|단목벌채|단목베기|모두베기|골라베기|모수작업|왜림작업|솎아베기|산물수집|개벌|택벌|간벌|모수림작업|위생벌)'
_SPECIES = r'(?:[가-힣]{0,10}(?:나무류?|엽수류?|잣나무|송|백합|편백|삼나무|기활|기침|굴참|상수리|신갈|리기다|아까시|오리나무|버즘|메타세쿼이아|로시다|포플러))'
_NAMES = _SPECIES + r'(?:[,·ㆍ/\.]'+_SPECIES+r')*(?:등|외(?:\d{1,2}(?:종|수종)?)?)?'
_ROW = re.compile(r'(?<![\d,.\-])('+_N+r')\s+('+_N+r')\s+('+_N+r')\s*$')
def _num(x):
    return float(x.replace(',', ''))

def _flat(raw):
    # 배포용 한글의 미리보기에는 셀마다 <…>가 붙어 있다. 칸을 이어 붙이면
    # ‘소나무 외 2’와 바로 옆의 수량이 합쳐지므로 숫자를 읽기 전에 경계를 남긴다.
    return re.sub(r'[<>|]', ' ', raw or '').strip()

def _purpose(s):
    if s.startswith('수확'): return '수확'
    if '재선충' in s or '병해충' in s: return '산림병해충 방제'
    if s.startswith('도시숲'): return '도시숲·생활숲·가로수'
    if s.startswith('산불'): return '산불 피해목'
    if s.startswith('산지'): return '산지개발'
    if s.startswith('풍해'): return '풍해·수해·설해 피해목'
    return s.replace('ㆍ','·')

def _species(s):
    group=re.fullmatch(r'((?:침|활)엽수류?)\(('+_NAMES+r')\)',s or '')
    if group: return group[1]+' ('+group[2]+')'
    if s and re.fullmatch(_NAMES,s) and not re.search('목적|수량|합계|벌채|신고|바이오|미이용|비고|작업|수종갱신|용도',s):
        return re.sub(r'외(\d*)',lambda m:' 외'+(' '+m[1] if m[1] else ''),s)

def _party(raw):
    header=re.split(r'임\s*산\s*물\s*소\s*재\s*지|벌\s*채\s*면\s*적',raw)[0][:650]
    person=re.search(r'(?:성명(?:\(업체명\))?|\(업체명\)|수집자)[:：]?(.{2,32}?)(?=전화|연락처|주소|0\d{1,2}[-)])', tight(header))
    if person:
        name=owner(person[1])
        if name and name.count('(')==name.count(')') and not re.search('업체명|또는|담당|귀하|연락|법인명',name):
            yield 'collectorName',name
    addr=re.split(r'주\s*소\s*[:：]?',header,maxsplit=1)
    if len(addr)>1:
        val=collect_extract.person_address(addr[1])
        if val: yield 'collectorAddress',val

def _pair_amounts(s, unit):
    """허가수량은 단위가 한 가지일 때만 빈 숫자를 보완한다. 외 N을 수량에 합치지 않는다."""
    rx=r'(?:^|[\s,;])('+_N+r')\s*('+_CUBIC+'|'+_TON+r'|본)?\s*(?:\(\s*('+_N+r')\s*('+_CUBIC+'|'+_TON+r')\s*\))?(?=\s|$)'
    matches=list(re.finditer(rx,s,re.I))
    if len(matches)!=1: return
    match=matches[0]
    if re.search(r'외\s*$',s[:match.start()]) and len(match[1])<3 and not match[2]: return
    for num,kind in ((match[1],match[2] or unit),(match[3],match[4])):
        if not num or not kind or _num(num)<=0:continue
        if re.fullmatch(_CUBIC,kind,re.I):yield 'logVolume',_num(num)
        elif re.fullmatch(_TON,kind,re.I):yield 'approvedTotal',_num(num)

def _permit(raw):
    clean=_flat(raw)
    t=tight(clean)
    t=re.sub(r'('+_N+r')만(㎡|m²|m2)',lambda m:str(area(m[1],'ha',True))+'㎡' if _num(m[1]) else m[0],t)
    # 서식 머리글은 '수집 [ √ ] 허가증 [ ] 신고증'처럼 선택 표시가 사이에 낄 수 있다.
    if not re.search(r'수집(?:\(?변경\)?)?허가증',re.sub(r'\[[^\]]{0,2}\]','',t[:350])) or '허가수량' not in t:return
    yield from _party(clean)
    # 벌채면적과 수집면적은 다른 항목. 한 쪽의 값으로 다른 쪽을 채우지 않는다.
    for name,key in [('벌채','fellingAreaHa'),('수집','collectAreaM2')]:
        m=re.search(name+r'면적(?:\(('+_U+r')\))?:?('+_N+r')(?![\d,.])('+_U+r')?',t,re.I)
        if m and (m[3] or m[1]):
            yield key,area(m[2],m[3] or m[1],name=='수집')
    zone=re.split(r'수\s*집\s*기\s*간',clean,1)[0]
    part=re.split(r'허\s*가\s*수\s*량',zone,1)[-1]
    if '수종' not in tight(part):return
    title=re.search(r'수\s*량\s*\(([^)]{1,25})\)',part)
    if not title:return
    unit=tight(title[1])
    body=part[title.end():]
    cell=tight(body)
    marker=re.search(_PURPOSE,cell)
    work=re.search(_WORK,cell)
    if marker:
        labels=list(dict.fromkeys(_purpose(m) for m in re.findall(_PURPOSE,cell[:work.start() if work else marker.end()])))
        if labels: yield 'purposeText',' · '.join(labels)
    if work:
        matches=list(dict.fromkeys(re.findall(_WORK,cell)))
        if matches:yield 'workType',' · '.join(matches)
    # 수종과 중량은 인쇄된 열 경계 또는 한글의 셀 경계에서만 분리한다.
    rows=re.split(r'미\s*이\s*용\s*(?:산\s*림\s*)?바\s*이\s*오\s*매\s*스|펄프\s*,?\s*칩\s*등|연료용',body)
    if len(rows)==1:
        cut=re.search(_WORK,body)
        if not cut:return
        rest=body[cut.end():]
    else:
        rest=rows[-1]
    rest=re.sub(r'\s*외\s*(\d{1,2})(수?종)?(?=\s+\d)',r'외\1\2',rest)
    # 미리보기 본수 뒤의 괄호 안에는 부연설명이 올 수 있어 수종 열과 합치지 않는다.
    rest=re.sub(r'본\s*\([^)]+\)','본',rest)
    names=[]
    pieces=re.split(r'(?:^|\s)(?:'+_N+r'(?:\s*(?:'+_CUBIC+'|'+_TON+r'|본))?(?:\s*\(\s*'+_N+r'(?:톤|㎥)\s*\))?|-)(?=\s|$)',rest,flags=re.I)
    for field in pieces[:-1]:
        field=re.sub(_WORK,'',field).strip(' -')
        if not field:continue
        if re.search(re.escape(field)+r'\s+(?:-|0(?:\.0+)?)(?:톤)?(?=\s|$)',rest):continue
        field=re.sub(r'(?<=[가-힣])\s+(?=나무(?:류|\b))','',field)
        compact=re.sub(r'\s*[,·ㆍ/]\s*',',',field)
        # 다음 줄로 접힌 수종명은 먼저 이어 붙인다. 공백만으로 구분한 수종 목록은 따로 보존한다.
        labels=compact.split()
        if all(_species(v) for v in labels):
            v=', '.join(_species(x) for x in labels)
        else:
            v=_species(tight(compact))
        if v and v not in names and v not in ('나무','엽수'):names.append(v)
    if names:
        yield 'approvedSpeciesText',', '.join(names)
    subtotal=re.search(r'(?:^|\s)(?:합계|총계|계)\s+('+_N+r'(?:\s*(?:'+_CUBIC+'|'+_TON+r'))?(?:\s*\(\s*'+_N+r'\s*(?:'+_CUBIC+'|'+_TON+r')\s*\))?)(?=\s|$)',rest,re.I)
    if subtotal:
        yield from _pair_amounts(subtotal[1],unit)
    elif len(names)==1:
        tail=re.sub(r'외\s*\d{1,2}(?:수?종)?(?=\s+\d)', '외종', rest)
        pairs=list(_pair_amounts(tail,unit))
        if not pairs:
            # 재적과 톤수에 각 단위가 찍혀 있고 같은 수종 칸에 위아래로 표시된 경우.
            pair=re.search(r'\s('+_N+r')\s*'+_CUBIC+r'\s+('+_N+r')\s*'+_TON+r'\s*$',tail,re.I)
            if pair:
                pairs=[('logVolume',_num(pair[1])),('approvedTotal',_num(pair[2]))]
        yield from pairs

def _notice(raw):
    raw=_flat(raw)
    t=tight(raw)
    # 공문에서 수집 예정 재적과 중량을 각각 단위가 있는 열로 읽는다.
    for ln in raw.splitlines():
        s=tight(ln)
        if re.search('조림|표준지|소반별|당초|변경전|ha당|증감|벌채재적',s,re.I):continue
        m=re.search(r'수집(?:허가|승인|예정)?(?:수량|량|재적)(?:\('+_CUBIC+r'\):?('+_N+r')(?![\d,.])|:?('+_N+r')'+_CUBIC+r')',s,re.I)
        if m:
            yield 'logVolume',_num(m[1] or m[2])
        approved=re.search(r'(?:승인|허가)수량\('+_TON+r'\):?('+_N+r')(?![\d,.])',s,re.I)
        if approved and '수집량' in s:
            yield 'approvedTotal',_num(approved[1])
    head=re.search(r'수집면적\(('+_U+r')\)(?:미이용(?:산림)?바이오매스)?(?:수집(?:량|수량|재적)|재적)\('+_CUBIC+r'\)(?:승인|허가|수집)?(?:수량|량|중량)\('+_TON+r'\)',t,re.I)
    if not head:return
    body=re.split(r'붙\s*임|전\s*결|시\s*행\s*[가-힣]+과-',raw,1)[0]
    records=[(m,s) for s in body.splitlines() if (m:=_ROW.search(s))]
    if len(records)!=1:return
    line,row=records[0]
    if not all(_num(v)>0 for v in line.groups()):return
    yield 'collectAreaM2',area(line[1],head[1],True)
    yield 'logVolume',_num(line[2])
    yield 'approvedTotal',_num(line[3])
    if '벌채목적' in t[:head.start()]:
        mark=re.match(_PURPOSE,t[head.end():])
        if mark: yield 'purposeText',_purpose(mark[0])
    if '수집자수집면적' in t:
        field=owner(row[:line.start()].strip())
        if field and re.fullmatch(r'[가-힣]{2,4}',field) and not re.search(_PURPOSE+'|산림|소재지',field):
            yield 'collectorName',field

def official(text):
    """번호별 이력 처리 직전에 붙임 허가증 및 본문 승인표의 근거를 공급한다."""
    if front(text) or '증명서발급신청서' in tight(text)[:160]:return
    yield from _permit(text)
    yield from _notice(text)


def _pegs(lines):
    """신청내용 표의 재적 머리글과 합계·침엽수·활엽수 아래 첫 수치행만 연결한다."""
    for j,line in enumerate(lines):
        if '합계침엽수활엽수' not in tight(line['text']):continue
        group=lines[max(0,j-5):j+1]
        headers=tight(''.join(row['text'] for row in group))
        if '수집예정수량' not in headers or not re.search(r'재적\('+_CUBIC+r'\)',headers,re.I):continue
        marks=[]
        for head in group:
            words=''
            centers=[]
            for x,_,right,_,item,*_ in head.get('runs',[]):
                letters=tight(item)
                words+=letters
                centers.extend(x+(right-x)*(k+.5)/len(letters) for k in range(len(letters)))
            pos=re.search(r'재적\('+_CUBIC+r'\)',words,re.I)
            if pos:marks.append((centers[pos.start()]+centers[pos.end()-1])/2)
        for row in lines[j+1:j+5]:
            if row.get('mid',0)-line.get('mid',0)>45 or '수집기간' in tight(row['text']):break
            fields=[r for r in row.get('runs',[]) if re.fullmatch(_N,tight(r[4]))]
            if marks:
                vals=[_num(tight(r[4])) for r in fields if abs((r[0]+r[2])/2-marks[0])<24]
                split=scan333._column_values(lines[j:j+5])
                if len(vals)==1 and split and split[0]>0:
                    return vals[0],float(split[0])
            # 열마다 숫자가 한 개이고 중량 세 칸의 합이 맞을 때만 전체 행 순서를 신뢰한다.
            numeric=[_num(s) for s in row['text'].split() if re.fullmatch(_N,s)]
            if len(numeric)==5 and abs(numeric[2]-numeric[3]-numeric[4])<=.010001:
                return numeric[1],numeric[2]


def _text_volume(page):
    """한글의 셀 나열 또는 위치 정보가 없는 수집신고 표. 숫자의 단위를 임의 변환하지 않는다."""
    flat=_flat(page)
    p=re.search(r'수\s*집\s*예\s*정\s*수\s*량',flat)
    if not p:return
    zone=re.split(r'수\s*집\s*기\s*간|별\s*도\s*수\s*집|변\s*경\s*사\s*유',flat[p.end():][:400],1)[0]
    if not re.search(r'재적\('+_CUBIC+r'\)',tight(zone),re.I):return
    m=re.search(r'활\s*엽\s*수\s+('+_N+r')(?:\s*'+_U+r')?\s+('+_N+r')\s+('+_N+r')\s+('+_N+r'|-)\s+('+_N+r'|-)(?=$|\s)',zone,re.I)
    if m and abs(_num(m[3])-sum(_num(x) for x in m.groups()[3:] if x!='-')) <= .010001:
        return _num(m[2]),_num(m[3])
    m=re.search(r'재적\('+_CUBIC+r'\):?('+_N+r')(?:중량\(톤\))?합계:?('+_N+r')(?![\d.,])',tight(zone),re.I)
    if m:return _num(m[1]),_num(m[2])


def _app_values(doc):
    pages=doc.all_page_texts()
    prev=False
    for i,raw in enumerate(pages):
        head=front(raw)
        if not head and not prev:continue
        prev=head
        body=tight(_flat(raw))
        if re.search(r'증명서?발급신청서|증명서발급내역',body[:350]):continue
        if head:
            m=re.search(r'(?:성명\(업체명\)|성명\(상호\))([^<>]{2,36}?)(?=전화번호|연락처|주소)',body)
            if m:
                name=owner(m[1])
                if name and name.count('(')==name.count(')') and '업체명' not in name:
                    yield 'applicationCollector',name,i
            m=re.search(r'작업종(?:개벌\()?('+_WORK+r')\)?수종(.{2,95}?)(?=\[|벌채면적|벌채목적|본수\()',body)
            if m:
                v=_species(m[2])
                if v:yield 'applicationSpeciesText',v,i
        if '수집예정수량' in body:
            pair=_pegs(scan333._lines(doc,i)) or _text_volume(raw)
            if pair and min(pair)>0:yield 'applicationVolume',pair,i


def complete(case):
    """공문을 먼저 읽은 뒤 이번 신청서의 예정 재적과 수종을 교차 확인한다."""
    from . import contract344
    L=case.L
    found=defaultdict(list)
    for doc in case.docs:
        if not getattr(doc,'in_scope',True) or getattr(doc,'wrong_round',False) or not getattr(doc,'pages',None):
            continue
        if doc.group in ('weigh','tax','photo','register','seal'):continue
        try:
            for key,value,i in _app_values(doc):
                label={'applicationCollector':'신청인 성명(업체명)','applicationVolume':'수집예정수량 재적(㎥)·중량 합계','applicationSpeciesText':'수종'}[key]
                found[key].append((value,Source(doc.name,f'{i+1}쪽 수집신청서 {label}',sha256=doc.sha256)))
        except Exception as exc:
            L.note(f'{doc.name} · 수집신청서 열 판독 실패 ({type(exc).__name__})','판독')
    for k,title in [('applicationCollector','수집신청서 신청인'),('applicationSpeciesText','수집신청서 수종')]:
        if len({v for v,s in found[k]})==1:
            v,s=found[k][0]
            L.put(k,v,title,s,status='참고')
    for k,base,title in [('collectorName','applicationCollector','수집신청인'),('speciesText','applicationSpeciesText','수종')]:
        f=L.facts.get(k)
        if f and f.status in ('직접입력','충돌'):continue
        official=L.get('approvedSpeciesText') if k=='speciesText' else None
        if official and (not L.get(k) or f.status in ('기존작성본','참고')):
            prior=L.get(k)
            if prior and tight(prior)!=tight(official) and not L.get(base):
                L.put(base,prior,'수집신청서 수종',f.sources[0],status='참고')
            L.put(k,official,title,L.facts['approvedSpeciesText'].sources[0],override=True)
        elif not L.get(k) and L.get(base):
            L.put(k,L.get(base),title,L.facts[base].sources[0],status='참고')
    if 'logVolume' in getattr(case,'official344',{}) and case.official344['logVolume'] is None:
        case.L.conflict('logVolume','최종 변경 공문과 수집신청서의 재적을 확인하세요.')
        return
    total=L.get('approvedTotal')
    values=[]
    for (v,t),src in found['applicationVolume']:
        if total is not None and abs(total-t)>.010001:
            L.note(f'{src.label()} {v:,.2f}㎥ · 신청 {t:,.2f}톤과 승인 {total:,.2f}톤이 다릅니다. 최종 변경 근거를 확인하세요.','대조')
            continue
        values.append((v,src))
    if len({v for v,s in values})>1:
        L.note('같은 신청에 첨부한 수집신청서의 재적이 서로 다릅니다. 최종 신청서와 변경 공문을 확인하세요.','충돌')
        return
    for v,src in values:
        L.put('applicationVolume',v,'수집신청서 재적(㎥)',src,status='참고')
        value=L.get('logVolume')
        if value is not None and abs(value-v)>.010001:
            L.note(f'{src.label()} {v:,.2f}㎥ · 선순위 재적 {value:,.2f}㎥와 다릅니다. 원문 확인이 필요합니다.','대조')
        L.put('logVolume',v,'수집예정 원목 재적(㎥)',src,status='참고')
    if not values:
        contract344.paper_volume(case)

