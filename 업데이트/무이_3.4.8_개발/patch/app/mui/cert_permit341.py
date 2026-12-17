"""수집 승인 공문, 수집허가증, 필지별 허가내역을 각 면의 문맥과 좌표로 읽는다."""
import re
from decimal import Decimal
from . import parcel, weigh
from .ledger import Source

_F = r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
_DATE = r'20\d\d(?:[.년/\s-]+\d{1,2})(?:[.월/\s-]+\d{1,2})(?:일)?(?!\d)'


def tight(t):
    return re.sub(r'\s+', '', t or '')


def day(s):
    if not s:
        return None
    t = re.sub(r'\s*([./년월-])\s*',r'\1',s.strip())
    return (weigh._date(t) or '').replace('-', '.') or None


def is_permit(doc):
    """신청서 제출 안내가 적힌 허가 공문도 승인자료다. 과거 증명서 발급 공문과 구분한다."""
    if getattr(doc,'sheets',None) or not getattr(doc,'pages',None):
        return False
    from .official344 import kind
    for text in doc.all_page_texts():
        t = tight(text)
        if '제목' in t[:290] and kind(text)=='collect':
            return True
        # 허가증 서식은 '수집 [ √ ] 허가증 [ ] 신고증'처럼 선택 표시가 사이에 낀다.
        if re.search(r'수집\(?(?:변경)?\)?허가증',re.sub(r'\[[^\]]{0,2}\]','',t[:400])) and any(k in t for k in ('허가수량','수집을허가','수집면적')):
            return True
        if ('수집허가내역' in t or '수집승인내역' in t) and '침엽수' in t and '활엽수' in t:
            return True
        if (re.search(r'수집(?:변경)?(?:허가증발급|신청.{0,40}승인|승인통[보지]|허가통보|허가알림)', t[:560])
                and re.search(r'시행|수신|제목|문서번호',t)
                and not re.search(r'제목.{0,50}증명서발급',t[:350])):
            return True
    return False


def is_issued(doc):
    """기발급 증명서 송부 공문의 시행번호는 벌채·수집 허가번호가 아니다."""
    return any(re.search(r'제목.{0,45}증명서발급(?!신청)|증명서발급내역|증명서를(?:붙임과같이)?발급',
                         tight(text)[:650]) for text in doc.all_page_texts())


def mend_dispatch(text):
    """스캔 판독에서 '시행 산림휴양과6214'처럼 시행번호의 붙임표만 빠진 것을 되살린다."""
    # 공문 아랫단의 시행 줄만 본다: 줄 첫머리 '시행 ○○과' 다음이 3~8자리 수이고 그 뒤가 줄 끝·괄호(시행일)·접수일 때.
    # 본문 속 문장이나 날짜(2026. 9. 2.)는 번호가 아니므로 건드리지 않는다.
    return re.sub(r'(?m)^([ \t]*시\s*행\s*[가-힣]{2,12}과)[ \t]*(?=\d{3,8}[ \t]*(?:\(|접\s*수|\r?$))', r'\1-', text or '')


def physical(doc):
    """OCR 읽기 순서가 열 우선이면 수량·주소·날짜가 다른 줄에 섞인다. 원위치 행으로 복원한다."""
    from . import scan333
    out=[]
    for i,raw in enumerate(doc.all_page_texts()):
        if str(i) in getattr(doc,'ocr_layout',{}) and raw==getattr(doc,'ocr',{}).get(i):
            lines=scan333._lines(doc,i)
            if lines:
                raw='\n'.join(line['text'] for line in lines)
        out.append(mend_dispatch(raw))
    return out


def site(text, target=None):
    # 수량이 지번 바로 다음 줄에 붙어 '산139-1'이 '산139-19'가 되는 오류를 막는다.
    candidates=[]
    for line in text.splitlines():
        line=re.sub(r'임\s*산\s*물\s*소\s*재\s*지[:：]?', ' ', line)
        for p in parcel.find_all(line):
            if target and parcel.same(p,target):
                return p
            candidates.append(p)
    return candidates[0] if len(candidates)==1 else None


def dispatch_date(text, number):
    clean=lambda t:re.sub(r'[\s—–‐－-]+','',t)
    lines=[s for s in text.splitlines() if s.strip()]
    for index,line in enumerate(lines):
        if clean(number) not in clean(line) or not re.search('시행|문서번호|승인번호',tight(line)):
            continue
        tail=re.split(re.escape(number.split('-')[-1]),line,1)[-1]
        for candidate in (tail,*lines[index+1:index+2]):
            if re.match(r'\s*(?:접수|수신)',candidate):
                break
            date=re.search(_DATE,candidate)
            if date and day(date[0]):
                return day(date[0]),'시행일'
    return None,''  # 전결일과 시행일을 혼용하지 않는다.


def period(text):
    for line in text.splitlines():
        if '수집기간' not in tight(line):
            continue
        dates=[day(d) for d in re.findall(_DATE,line)]
        if len(dates)==2 and all(dates) and dates[0]<=dates[1]:
            return '~'.join(dates)


def weights(text):
    """면적·기간과 섞이지 않는 '계 1,200.00 톤' 및 수종별 세부 행을 판독한다."""
    from . import species
    names=sorted(set(species.ROWS)|set(species.ALIASES)|{'침엽수','소나무','소나무류','활엽수','기침','기활','참나무'},key=len,reverse=True)
    labels='|'.join(re.escape(n) for n in names)
    sums=[Decimal(0),Decimal(0)]
    total=None
    used=[]
    for line in text.splitlines():
        t=tight(line)
        accum=re.search(r'(?:^|합|총)계[:：]?('+_F+r')톤',t)
        if accum:
            total=Decimal(accum[1].replace(',',''))
            continue
        label=re.search(r'('+labels+r')[:：]?('+_F+r')톤',t)
        if not label or re.search(r'외|포함|혼합',t):
            continue
        key=label[1]
        if key in ('기침','소나무','소나무류','침엽수'):
            group=0
        elif key in ('기활','활엽수','참나무'):
            group=1
        else:
            canonical=species.ALIASES.get(key,key)
            if canonical not in species.ROWS:
                continue
            group=0 if species.conifer(canonical) else 1
        sums[group]+=Decimal(label[2].replace(',',''))
        used.append(key)
    if total and used and sum(sums)==total:
        return float(total),[float(v) for v in sums],used
    if total:
        return float(total),None,[]


def read_rows(doc, ledger, target, sheets):
    """여러 임지의 허가 내역을 담은 공문은 필지별 행과 허가증을 연결한다. 합계행은 다른 현장을 포함한다."""
    if not target or not getattr(target,'main',None):
        return False
    items=[]
    for i,page in enumerate(sheets):
        t=tight(page)
        if not ('수집허가내역' in t or '수집승인내역' in t or
                ('수집예정량' in t and '지번' in t and '수집기간' in t)):
            continue
        if '침엽수' not in t or '활엽수' not in t or '톤' not in t:
            continue
        lines=[line for line in page.splitlines() if line.strip()]
        for j,line in enumerate(lines,1):
            # 지번 뒷자리가 다른 필지, 예를 들어 산139-10과 산139-1은 합치지 않는다.
            hit=re.search(r'(?<![산\d-])'+re.escape(target.lot)+r'(?=\s|$)',line)
            if not hit:
                continue
            pre=tight(line[:hit.start()])
            where=target.ri
            if where and not any(pre.endswith(n) for n in (where,where[:-1]) if n):
                continue
            if not target.san and pre.endswith('산'):
                continue
            row=re.split(r'20\d{2}[.년/-]',line[hit.end():],1)[0]
            nums=[Decimal(v.replace(',','')) for v in re.findall(r'(?<![^\s])('+_F+r')(?=\s|$)',row)]
            if len(nums)<4:
                continue
            total,c,b=nums[-3:]
            if total<=0 or c+b!=total:
                continue
            area=nums[0]*10000 if len(nums)>=5 and re.search(r'면적.{0,20}(?:ha|㏊)',t,re.I) else None
            dates=[day(d) for d in re.findall(_DATE,line)]
            if len(dates)==1 and j<len(lines):
                end=re.match(r'^[~∼\s]*('+_DATE+')', lines[j])
                if end:
                    dates.append(day(end[1]))
            window='~'.join(dates[:2]) if len(dates)>=2 and all(dates[:2]) and dates[0]<=dates[1] else None
            items.append((i,j,total,c,b,area,window))
    if not items:
        return False
    if len({x[2:] for x in items})>1:
        ledger.note('같은 지번의 허가내역이 여러 건입니다. 허가증 본문과 각 필지별 수량을 확인하세요.','충돌')
        return False
    for i,j,total,c,b,area,window in items:
        if window:
            approved=ledger.get('approvedPeriod')
            if approved and window!=approved:
                ledger.note(f'허가증 수집기간 {approved} · {i+1}쪽 {target.lot} 내역 {window}. '
                            '두 기재가 다릅니다. 신청서의 실제 수집기간은 계량일자로 작성했습니다.','충돌')
            ledger.put('approvedPeriod',window,'수집 허가기간',
                       Source(doc.name,f'{i+1}쪽 허가내역 {j}행 · {target.lot}',sha256=doc.sha256))
        official=ledger.get('approvedTotal')
        if official and total!=Decimal(str(official)):
            ledger.note(f'{i+1}쪽 {target.lot} 내역 {total}톤과 허가증 {official}톤이 다릅니다. '
                        '허가증을 우선하고 다른 합계의 배분값은 적용하지 않았습니다.','충돌')
            continue
        for key,value,label in [('approvedTotal',total,'수집 허가수량 계(톤)'),('plannedConifer',c,'수집예정량 침엽수(톤)'),
                                ('plannedBroadleaf',b,'수집예정량 활엽수(톤)'),('collectAreaM2',area,'수집면적(㎡)')]:
            if value is None:
                continue
            src=Source(doc.name,f'{i+1}쪽 허가내역 {j}행 · {target.lot}',sha256=doc.sha256)
            before=ledger.get(key)
            ledger.put(key,float(value),label,src)
            if before is not None and Decimal(str(before))!=value:
                ledger.note(f'{label} · 허가증 {before}와 필지별 내역 {value}가 다릅니다. 허가증을 우선했습니다.','충돌')
    return True

