"""신규 수집신청의 입력 경계와 소반별 벌채·잔존 수량 검산."""
import math
import re


def raw_inputs(docs):
    """완성된 신청서만 대조용으로 남긴다. 재적·표준지 원표나 같은 현장 재접수는 거르지 않는다."""
    result = []
    for doc in docs:
        tabs = {re.sub(r'\s+', '', str(name)) for name in (getattr(doc, 'sheets', None) or {})}
        complete = any(name in tabs for name in ('허가신청서', '수집허가신청서', '미이용산림바이오매스수집허가신청서'))
        complete = complete or ('집계표' in tabs and '미이용예정수량조사서' in tabs)
        if complete or (getattr(doc, 'group', '') == 'baseline' and not tabs):
            continue
        result.append(doc)
    return result


def removal_count(cp):
    """별도 잔존량이 있으면 임분 전체 추계가 벌채 수량으로 넘어가지 않도록 한다."""
    if cp.get('manualCount') is not None:
        return cp['manualCount']
    if cp.get('fellCount') is not None:
        return cp['fellCount']
    if not cp.get('thin'):
        return cp.get('countEstimate')
    stand, remain = cp.get('standCount'), cp.get('remainCount')
    if stand is None:
        stand = cp.get('countEstimate')
    if stand is not None and remain is not None and 0 <= remain <= stand:
        return math.floor(stand + .5) - math.floor(remain + .5)
    return None


def reconcile_remain(case, cp):
    """공문의 벌채 본수와 재적을 보존하고 정합성이 확인되는 범위에서만 잔존량을 계산한다."""
    if not cp.get('thin'):
        return
    name = cp['label']
    for metric, standing, removed, residual, unit, tol in (
            ('본수', 'standCountOfficial', 'officialCount', 'officialRemain', '본', .001),
            ('재적', 'standVolume', 'officialVolume', 'remainVolume', '㎥', .005)):
        whole, cut, rem = cp.get(standing), cp.get(removed), cp.get(residual)
        if cut is None:
            msg = f'소반 {name} 벌채 {metric} 미확인 · 소반 전체 값을 대입하지 않았습니다.'
            case.L.note(msg, '확인')
            case.blocking.append(msg)
            continue
        if whole is None:
            if rem is not None and rem >= 0:
                cp[standing] = round(cut + rem, 6)
                case.L.note(f'소반 {name} 전체 {metric} = 벌채 {cut:,}{unit} + 잔존 {rem:,}{unit}', '산식')
            continue
        diff = round(whole - cut, 6)
        if diff < -tol or (rem is not None and abs(diff-rem) > tol):
            shown = f'{rem:,}{unit}' if rem is not None else '미확인'
            msg = (f'소반 {name} {metric} 대조 · 전체 {whole:,}{unit} − 벌채 {cut:,}{unit} = {diff:,}{unit}'
                   f' · 자료의 잔존 {shown}. 원문과 단위를 확인하세요.')
            case.L.note(msg, '충돌')
            case.checks.append(('잔존 '+metric, msg, '소반별 원표와 신고수리증'))
            case.blocking.append(msg)
        if diff >= 0:
            cp[residual] = diff
            if metric == '본수':
                cp['remainFrom'] = '소반 전체 − 벌채 본수'



def assign_removal(cp, report, fell):
    """신고조서의 벌채 열과 ha당 잔존 열을 구분한다. 0은 자료 없음과 구별한다."""
    first = lambda a,b: b if a is None else a
    whole = cp.get('standVolume')
    area = first(report.get('fellAreaHa'),cp.get('areaHa'))
    count = first(report.get('fellCount'),fell.get('count'))
    volume = first(report.get('fellVolume'),fell.get('volume'))
    rem_n = report.get('remainCountPerHa')
    rem_v = report.get('remainVolPerHa')
    partial = bool(re.search('솎아|간벌|골라|택벌|모수작업', str(cp.get('workType') or '')))
    thin = partial or bool(rem_n or rem_v)
    cp['fellCount'] = count
    if thin:
        cp['thin'] = True
        cp['remainCount'] = round(rem_n*area, 4) if rem_n is not None and area else None
        cp['remainVolume'] = round(rem_v*area, 6) if rem_v is not None and area else None
        if volume is None and whole is not None and cp['remainVolume'] is not None and whole>=cp['remainVolume']:
            volume = round(whole-cp['remainVolume'],6)
        elif volume is not None and whole is None and cp['remainVolume'] is not None:
            cp['standVolume'] = round(volume+cp['remainVolume'],6)
        elif volume is not None and whole is not None and cp['remainVolume'] is None and whole>=volume:
            cp['remainVolume'] = round(whole-volume,6)
        cp['volume'] = volume
    else:
        cp['volume'] = first(volume,whole)
        if whole is None:
            cp['standVolume'] = volume


def protect_area_cells(case, book):
    """빈 면적의 SUM과 그 참조식이 0㎡로 변환되지 않도록 하고 추후 직접 입력 시 원 수식을 살린다."""
    s,a=book['미이용예정수량조사서'],book['허가신청서']
    L=case.L
    first,last=17+case.off_g,17+case.off_g+len(case.qsheets)-1
    def guard(sh, ref, condition):
        expr=sh.read(ref)[1]
        if expr:
            sh.set(ref,None,formula=f'IF({condition},{expr},"")',exact=True)
    # 총량의 원자료가 불완전해도 수리증에서 확인한 모두베기 수량은 일반현황에 연결한다.
    if not case.multi:
        held=getattr(case,'retained344',None)
        if held and L.get('acceptCount') is not None and L.get('acceptVolume') is not None:
            # 기존 H17→T12와 K17→V12 수식이 순환참조를 만들지 않도록 벌채량부터 확정.
            s.set('H17',L.get('acceptCount'),exact=True)
            s.set('K17',L.get('acceptVolume'),exact=True)
            s.set('T12',None,formula='H17+T17',exact=True)
            s.set('V12',None,formula='K17+V17',exact=True)
            if L.get('acceptAreaHa') is not None:
                s.set('H12',round(held['area']+L.get('acceptAreaHa'),6),exact=True)
            L.note('일반현황은 수리증의 벌채 수량과 잔존 수량을 더했습니다. 벌채예정 본수·재적에는 잔존분을 넣지 않습니다.','산식')
        elif (case.pending_quantity and L.get('acceptVolume') is not None and not L.get('standAreaHa')
              and re.sub(r'\s+', '', str(L.get('workType') or '')) in ('모두','모두베기','개벌')):
            s.set('K17',L.get('acceptVolume'),exact=True)
            s.set('V12',None,formula='K17',exact=True)
            L.target('acceptVolume','미이용예정수량조사서!V12')
    if L.get('fellingAreaM2') is None:
        for row in range(first,last+1):
            guard(s,f'N{row}',f'E{row}>0')
        guard(s,case.sref('E20'),f'COUNT(E{first}:E{last})={last-first+1}')
        guard(s,case.sref('N20'),f'COUNT(N{first}:N{last})={last-first+1}')
        guard(a,'D24',f'ISNUMBER(미이용예정수량조사서!{case.sref("E20")})')
    elif case.multi:
        areas=[c.get('areaHa') for c in case.comps]
        if None in areas or abs(sum(areas)*10000 - L.get('fellingAreaM2'))>.5:
            s.set(case.sref('E20'),L.get('fellingAreaM2'),exact=True)
            msg='벌채면적은 공문 합계를 적용했습니다. 소반별 면적의 배분은 원표를 확인하세요.'
            L.note(msg,'충돌')
            case.blocking.append(msg)
    if L.get('collectAreaM2') is None:
        guard(s,case.sref('E31'),f'ISNUMBER({case.sref("E25")})')
        guard(a,'D29',f'ISNUMBER(미이용예정수량조사서!{case.sref("E31")})')
    if L.get('fellingCount') is None:
        guard(a,'J24',f'ISNUMBER(미이용예정수량조사서!{case.sref("H20")})')


def confirm_pair_totals(case, permits):
    """수리증 수종별 재적/본수에 독립적인 합계가 있을 때 첫 수종만 총계로 오인하지 않는다."""
    from decimal import Decimal
    from .ledger import Source
    L=case.L
    choices=[]
    for doc in permits:
        for i,text in enumerate(doc.all_page_texts()):
            flat=re.sub(r'\s+','',text)
            if '신청수량' not in flat or '합계' not in flat or '수집허가' in flat:
                continue
            part=re.split(r'잔존면적|잔존본수',flat.split('신청수량',1)[1])[0]
            pairs=[(Decimal(v.replace(',','')),int(n.replace(',',''))) for v,n in re.findall(
                r'([\d,]+\.\d+)(?:㎥|m(?:3|³|[，,.\'’]))[/／]([\d,]+)본',part,re.I)]
            if len(pairs)<3 or any(n<=0 or v<=0 for v,n in pairs):
                continue
            volume,count=pairs[-1]
            if sum(n for v,n in pairs[:-1])!=count or abs(sum(v for v,n in pairs[:-1])-volume)>Decimal('.01'):
                continue
            choices.append((doc,i,flat,float(volume),count,pairs[:-1]))
    if len(choices)!=1:
        return
    doc,i,flat,volume,count,rows=choices[0]
    if any(case.L.get(k) not in (None,value) and not any(float(row[j])==case.L.get(k) for row in rows)
           for j,(k,value) in enumerate([('acceptVolume',volume),('acceptCount',count)])):
        return
    if 'latestPermitNo' in getattr(case,'official344',{}) and case._sources344['latestPermitNo'].sha256!=doc.sha256:
        return
    src=Source(doc.name,f'{i+1}쪽 신청수량 수종별 합계',sha256=doc.sha256)
    values={'acceptVolume':volume,'acceptCount':count}
    labels={'acceptVolume':'벌채 재적(㎥)','acceptCount':'벌채 본수','acceptAreaHa':'벌채면적(ha)'}
    if '잔존면적' in flat:
        rem=flat.split('잔존면적',1)[1][:82]
        tail=re.search(r'([\d,]+\.\d+)ha([\d,]+\.\d+)(?:㎥|m(?:3|³|[，,.\'’]))([\d,]+)본',rem,re.I)
        if tail:
            held=dict(area=float(tail[1].replace(',','')),volume=float(tail[2].replace(',','')),count=int(tail[3].replace(',','')))
            case.retained344=held
            L.put('remain',f'{held["count"]:,}본 · {held["volume"]:,.2f}㎥','잔존본수·잔존재적',src)
            design=L.get('fellingAreaHa')
            if design and L.get('acceptAreaHa')==held['area']:
                m2=round(design*10000)
                if re.search(r'(?<![\d,])'+f'{m2:,}'+r'(?:㎡|m[²2\'’,])',flat,re.I):
                    values['acceptAreaHa']=design
    for k,v in values.items():
        if L.get(k) not in (None,v):
            L.note(f'{labels[k]} 기존 판독 {L.get(k):,} → 수리증 합계 {v:,} · {src.label()}','검산')
        L.put(k,v,labels[k],src,note='신청수량 세부 합계 대조',override=True)
        L.facts[k].need=''
        if hasattr(case,'_sources344'):
            case._sources344[k]=src
            case.official344[k]=v
    if re.search(r'소나무류(?:제외\(존치\)|존치)',flat):
        case.retain_pine344=True
        L.note(f'{src.label()} · 소나무류는 원표에 보존하고 공문의 존치 지시에 따라 수집예정량에서 뺐습니다.','수종')
