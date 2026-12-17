"""수집신청용 산림경영계획서. 원표의 임소반과 경급을 키로 야장을 대조한다."""
from collections import defaultdict
import re
from . import forest_tables as ft, parcel, readers
from .ledger import Source
from .collect_extract import comp_label

def body_site(docs):
    """관공서·소유자 주소나 잘못 붙인 제목보다 조사서 소재지와 신고내역을 우선한다."""
    evidence = defaultdict(list)
    reports=set()
    checks=defaultdict(set)
    for doc in docs:
        if doc.group not in ('design','permit') or not doc.in_scope:continue
        for i,t in enumerate(doc.all_page_texts()):
            t=re.sub(r'[\s\u3000]+',' ',t)
            for candidate in parcel.find_all(t):
                if candidate.ri and candidate.sigun and candidate.eup:
                    checks[(candidate.sigun,candidate.eup,candidate.key)].add((doc.sha256,i))
            for m in re.finditer(r'산\s*림\s*[Iㅣ|]?\s*소\s*재\s*지|임\s*산\s*물\s*소\s*재\s*지|산\s*림\s*사\s*업\s*신\s*고\s*내\s*역',t):
                text=t[m.end():m.end()+170]
                text=re.split('산림소유자|경영계획구명칭|작성자|벌채목적|직위|주민등록|수허가자',text)[0] if not re.search('신고내역',ft.tight(m[0])) else text
                text=re.sub(r'([가-힣]{1,4}(?:시|군))\s+([가-힣]{1,5})\s+(면|읍)\s',r'\1 \2\3 ',text)
                p=next((x for x in parcel.find_all(text) if x.ri and x.sigun and x.eup),None)
                if p:
                    key=(p.sigun,p.eup,p.key)
                    evidence[key].append((p,doc.sha256,i))
                    if '신고내역' in ft.tight(m[0]) and '임소반' in ft.tight(text):reports.add(key)
    if len(evidence)!=1:
        # 임황조사 두 필지 이상. 같은 리의 각 지번이 두 쪽 이상에 등장하고 전부 본문과 일치할 때만
        # 원자료상 나열 순서를 쓴다. 관청 및 대리인의 주소는 이 경로에서 제외한다.
        repeated={k for k,v in checks.items() if len(v)>=2 and k in evidence}
        proposed={}
        for doc in docs:
            if not doc.in_scope or doc.group not in ('design','permit'):continue
            for candidate in parcel.filename_parcels(doc.name):
                if not candidate.ri or not candidate.extra_lots:continue
                region=candidate.sigun,candidate.eup,candidate.ri
                matched={k for k in repeated if (k[0],k[1],k[2][0])==region}
                lots={evidence[k][0][0].lot for k in matched}
                if lots=={candidate.lot,*candidate.extra_lots}:
                    proposed[candidate.display()]=candidate
        if len(proposed)==1:return next(iter(proposed.values()))
        return None
    hits=next(iter(evidence.values()))
    key=next(iter(evidence))
    if len({(s,i) for _,s,i in hits}|checks[key])<2 and key not in reports:return None
    best=max((p for p,_,_ in hits),key=lambda p:len(p.display()))
    return parcel.with_evidence(best,*(p for p,_,_ in hits))

def _id(lines):
    tags=[]
    for s in lines:
        s=ft.tight(s).replace('_','-')
        m=re.search(r'(?:임?소?반)[:.：•]*(\d+-\d+(?:-\d+-\d+)?)',s)
        if m:tags.append(m[1])
    if not tags:return
    return comp_label(tags[0]) or (comp_label('-'.join(tags)) if len(tags)==2 else None)

def _species(lines):
    for t in lines:
        m=re.match(r'^(?:수?종|임상)[:.：•]*([가-힣]{2,16}?)(?:성명|명[:.：]|조사자|직:|$)',ft.tight(t))
        if m:return m[1]
        if re.match('^[:•]*기활(?:성명|명|$)',ft.tight(t)):return '기타활엽수'

def _heights(scan):
    lines=readers.group_lines(scan['runs'],tol=6.0)
    if '수고조사야장' not in ft.tight(scan['text'])[:65]:return
    start=next((j for j,l in enumerate(lines) if '직경급' in ft.tight(l['text'])),None)
    if start is None:return
    heads=[l['text'] for l in lines[:start]]
    key,sp=_id(heads),_species(heads)
    if not sp:
        # 같은 행 오른쪽의 조사자 글자가 수종명에 붙은 경우 왼쪽 칸만 재판독.
        sp=_species([' '.join(t for x,_,_,_,t in line['runs'] if x<295) for line in lines[:start]])
    if not key or not sp:return
    titles=[(x,ft.tight(t)) for l in lines[max(0,start-2):start+5] for x,_,_,_,t in l['runs']]
    lim=next((x for x,t in titles if t.startswith('합')),None)
    end=next((x for x,t in titles if '적용' in t),None)
    if not lim or (end and lim>=end):return
    end=end or 1000
    result=defaultdict(set)
    for line in lines[start+1:]:
        nums=[(x,float(t)) for x,_,_,_,t in line['runs'] if re.fullmatch(r'\d{1,3}(?:\.\d+)?',t)]
        if not nums or nums[0][0]>lim*.32 or not nums[0][1].is_integer():continue
        dbh=int(nums[0][1])
        raw=tuple(v for x,v in nums[1:] if x<lim-4 and 0<v<90)
        applied=[v for x,v in nums[1:] if x>=end-4 and 0<v<90]
        if raw or len(applied)==1:
            result[dbh].add((raw,applied[0] if len(applied)==1 else None))
    return (key,sp),result

def _stand(scans):
    """임황조사의 임령과 수고·경급. 총재적과 수종까지 일치하는 단일 행만 연결."""
    for page,scan in scans:
        lines=readers.group_lines(scan['runs'],tol=6.0)
        for j,l in enumerate(lines):
            if not all(x in ft.tight(l['text']) for x in ('임령','수고','경급')):continue
            for r in lines[j+1:j+15]:
                m=re.search(r'([가-힣]{2,12})\s+(\d{1,3})\s+(\d{1,2}(?:\.\d+)?)/[\d.~\-]+\s+(\d{1,3}(?:\.\d+)?)/[\d.~\-]+\s+([\d,.]+)$',r['text'])
                if m and re.fullmatch(r'\d+(\.\d+)?',m[5].replace(',','')):
                    yield (m[1],float(m[5].replace(',','')),int(m[2]),float(m[3]),float(m[4]),page)

def _trees(scan):
    if '표준지재적조서' not in ft.tight(scan['text'])[:60]:return
    lines=readers.group_lines(scan['runs'],tol=6.0)
    header=next((l for l in lines if all(t in ft.tight(l['text']) for t in ('단재적','본수','총재적','수고'))),None)
    if not header:return
    heads=[l['text'] for l in lines if l['mid']<header['mid']]
    label,sp=_id(heads),_species(heads)
    if not sp:
        sp=next((ft.tight(l['text']) for l in lines if header['mid']<l['mid']<header['mid']+23 and re.fullmatch('[가-힣]{2,12}',ft.tight(l['text']))),None)
    area=next((m for row in heads if (m:=re.search(r'^(?:면?[적저]|면지|면)[:.：•]+(\d+\.\d+)ha',ft.tight(row),re.I))),None)
    title=' '.join(map(ft.tight,heads))
    # '0.'이 '이'로 읽힌 ha 칸. 뒤에서 재적 × 면적 / 표준지와 총재적 검산을 통과해야 한다.
    title,corrected=re.subn(r'(지면적[:.：•]*)이(?=\d{2,4}ha)',r'\g<1>0.',title,flags=re.I)
    plot=re.search(r'(?:표준)?지면적[:.：•]*(\d+\.\d+)ha',title,re.I)
    if not (label and sp and plot and area):return
    plot,area=float(plot[1]),float(area[1])
    if not 0<plot<=area:return
    tokens=header['runs']
    def column(k):
        for j,token in enumerate(tokens):
            if k in token[4]:return token[0]
            if k.startswith(token[4]) and k in ''.join(r[4] for r in tokens[j:j+len(k)]):return token[0]
    cols=[column(k) for k in ('수고','본수','단재적','ha당','총재적')]
    if None in cols or len(set(cols))!=5 or cols!=sorted(cols):return
    h,c,u,ha,total=cols
    dx=c-h
    cuts=[h-.25*dx,c-.25*dx,u-.25*dx,(u+ha)/2,ha-.25*dx,total-.25*dx]
    rows={}
    marks={}
    zero_vol=[]
    sums=set()
    measured_only=set()
    volumes=set()
    raw_vols=[]
    for j,line in enumerate(lines):
        if line['mid']<=header['mid']:continue
        fields=['']*7
        for x,_,_,_,t in line['runs']:
            fields[sum(x>=v for v in cuts)]+=ft.tight(t).replace(',','')
        d,z,n,unit,vol,vha,vt=fields
        if re.fullmatch(r'\d+\.\d+',vt):volumes.add(float(vt))
        if re.search('合計|소계|합계',d) and n.isdigit() and re.fullmatch(r'\d+\.\d+',vol):
            sums.add((int(n),float(vol)))
        if re.search('소계|합계',d) and not n and re.fullmatch(r'\d+\.\d+',vol):
            measured_only.add(float(vol))
        if re.fullmatch(r'\d+\.\d+',vol) and float(vol)>0 and not re.search('소계|합계|재계',d):
            raw_vols.append((unit,n,float(vol)))
        if not n.isdigit() or not int(n) or re.search('소계|합계|재계',d):continue
        if not d and unit and vol and 0<j<len(lines)-1:
            # 경급 열의 인쇄 눈금과 두 이웃 간격이 함께 확인되는 때만 누락 눈금을 복원.
            a,b=lines[j-1],lines[j+1]
            def fixed(r):
                v=r['runs'][0]
                return int(v[4]) if v[0]<cuts[0] and v[4].isdigit() else None
            x,y=fixed(a),fixed(b)
            if x and y and y-x==4 and 24<b['mid']-a['mid']<35 and abs(a['mid']+b['mid']-2*line['mid'])<4:
                d=str(x+2)
        if not d.isdigit():continue
        if not 1<=int(d)<=200 or int(d) in rows:return
        if re.fullmatch(r'0\.0+',vol):zero_vol.append(d)
        if not z and n.isdigit():marks[int(d)]=(line['mid'],h+.30*dx)
        rows[int(d)]=(float(z) if re.fullmatch(r'\d{1,2}(?:\.\d+)?',z) and 0<float(z)<90 else None,int(n))
    if not rows or len(volumes)!=1:return
    total=next(iter(volumes))
    sample=sum(n for _,n in rows.values())
    valid={v for n,v in sums if n==sample and v>0 and abs(v*area/plot-total)<=.015}
    warn=''
    if not sums and len(measured_only)==1 and len(rows)==len(raw_vols):
        # 단재적×본수, 측정재적 합, 면적 환산 총재적까지 모두 일치하는 경우.
        measured=next(iter(measured_only))
        if (abs(sum(v for u,n,v in raw_vols)-measured)<.00006 and
                all(n.isdigit() and re.fullmatch(r'\d+\.\d+',u) and abs(int(n)*float(u)-v)<.00006 for u,n,v in raw_vols)
                and abs(measured*area/plot-total)<=.015):
            valid.add(measured)
            warn='표본 소계 본수 판독이 불명확해 단재적 곱과 재적 합계로 검산했습니다.'
    if len(valid)!=1 or total<=0:return
    if len(sums)>1:warn='소계와 합계가 달라 측정행 본수와 면적 환산 재적이 같은 값으로 계산했습니다. 원표 확인이 필요합니다.'
    if zero_vol:warn+=' 경급 '+', '.join(zero_vol)+'cm에 측정 본수가 있으나 원표 재적은 0입니다. 수량표 계산값과 대조하세요.'
    if corrected:warn+=' 표준지면적의 소수점을 환산 총재적으로 대조했습니다. 원표를 확인하세요.'
    return label,sp,area,plot,total,rows,valid.pop(),warn,marks

def survey_plots(doc,ledger):
    """단재적·재적이 누락돼도 경급별 실측행 합계가 확인되면 서식의 단재적표로 다시 계산."""
    scans=[(i+1,next(ft.ocr_pages(doc,i),None)) for i in range(len(doc.pages))]
    scans=[(p,s) for p,s in scans if s]
    plots=[(p,s) for p,s in scans if '표준지재적조서' in ft.tight(s['text'])[:60]]
    if not plots:return []
    heights=defaultdict(list)
    for page,s in scans:
        info=_heights(s)
        if info:heights[info[0]].append((page,info[1]))
    stand=list(_stand(scans))
    grouped=defaultdict(dict)
    warnings=defaultdict(list)
    failed=[]
    for page,scan in plots:
        entry=_trees(scan)
        if not entry:
            failed.append(page)
            continue
        label,sp,area,plot,vol,raw,measured,warn,marks=entry
        glyphs=None
        if warn:warnings[label].append(f'{page}쪽 {sp} · {warn}')
        trees=[]
        refs=set()
        for d,(z,n) in sorted(raw.items()):
            if not z:
                choices=defaultdict(set)
                for pg,vals in heights[label,sp]:
                    for individual,applied in vals.get(d,()):
                        # 수고가 비어 있는 경급에서 적용수고 또는 일치하는 실측 전수만 채택.
                        if individual and len(individual)!=n:continue
                        if applied:
                            choices[applied].add(pg)
                        elif len(individual)==n and len(set(individual))==1:
                            choices[individual[0]].add(pg)
                # 표의 세로선으로 누락되는 두 개의 '1'만 좌표와 획 모양으로 재판독한다.
                if not choices and d in marks and getattr(doc,'path',None):
                    if glyphs is None:
                        glyphs=set()
                        try:
                            with readers.render_page(doc.path,page-1,220) as image, image.convert('L') as gray:
                                glyphs={key for key,pos in marks.items() if ft._paired_ones(gray,*pos)}
                        except Exception:
                            ledger.note(f'{doc.name} {page}쪽 수고 셀 원화상 대조 불가','확인')
                    if d in glyphs:
                        choices[11].add(page)
                        ledger.note(f'{doc.name} {page}쪽 소반 {label} {sp} 경급 {d}cm · 표준지재적조서 수고 칸의 두 숫자 획을 재판독해 11m 확인','검산')
                if len(choices)!=1:break
                z,pp=next(iter(choices.items()))
                refs.update(pp-{page})
            trees.append(dict(speciesRaw=sp,dbh=d,height=z,count=n,unitVol=None,vol=None,
                              src=f'{page}쪽 {sp} 경급 {d}'))
        if len(trees)!=len(raw) or sp in grouped[label]:
            failed.append(page)
            continue
        grouped[label][sp]=(area,plot,vol,trees,page,refs,measured)
    out=[]
    for label,parts in grouped.items():
        geo={(a,b) for a,b,*_ in parts.values()}
        if len(geo)!=1:
            failed.extend(v[4] for v in parts.values())
            continue
        area,plot=geo.pop()
        vol=round(sum(v[2] for v in parts.values()),4)
        pages=sorted(v[4] for v in parts.values())
        hp=sorted({pg for v in parts.values() for pg in v[5]})
        loc=', '.join(map(str,pages))+'쪽 표준지재적조서'
        if hp:loc+=' · '+', '.join(map(str,hp))+'쪽 수고조사야장'
        rows=[r for v in parts.values() for r in v[3]]
        cp=ft.put_comp(doc,ledger,label,rows,loc,area,round(plot*10000,4),volume=vol,sourceHash=doc.sha256,
                       sourceGrid=True, recovery346=True, explicitLabel=True)
        st={(age,h,d,p) for name,v,age,h,d,p in stand if name in parts and abs(v-vol)<.005}
        if len(st)==1 and len(parts)==1:
            age,h,d,p=st.pop()
            cp.update(age=age,height=h,dbh=d,surveySheet=f'{p}쪽 임황조사')
        ledger.note(f'{doc.name} {loc} · 소반 {label} {len(rows)}행 {cp["sampleCount"]}본, 표준지 {cp["plotM2"]:g}㎡. 경급별 본수 합계를 대조하고 단재적은 양식 수종표로 재계산했습니다.','검산')
        if warnings[label]:cp['plotReview344']=' '.join(warnings[label])
        out.append(cp)
    if failed:
        msg=doc.name+' '+', '.join(map(str,failed))+'쪽 표준지재적조서의 임소반·수고·경급별 본수 또는 소계가 일치하지 않습니다.'
        ledger.note(msg,'확인')
        if out:
            # 일부 페이지만 성공하면 읽은 실측행은 보존하고 부분합을 전체량으로 확정하지 않는다.
            out[0]['plotReview344']=out[0]['holdQuantity346']=msg+' 판독된 행을 수량표에 남겼습니다.'
    return out


def evidence_rows(case):
    """결과 메타데이터. 표본 본수와 공문상 벌채 본수를 구분하여 표시한다."""
    records=[]
    for cp in case.comps:
        rows=cp.get('crows') or []
        fact=case.L.facts.get('comp.'+cp['label'])
        evidence=list(dict.fromkeys(s.label() for s in fact.sources)) if fact else []
        records.append(dict(label=cp['label'],ref=' · '.join(evidence[:3]),
            species=list(dict.fromkeys(r.get('species') for r in rows if r.get('species'))),
            count=sum(r['count'] for r in rows) if rows else None,rows=len(rows),
            plot=None if cp.get('expandedCounts') else cp.get('plotM2'),
            area=cp.get('areaHa') if case.multi else case.L.get('surveyAreaHa') or cp.get('areaHa'),
            trees=cp.get('officialCount') if case.multi else case.L.get('fellingCount'),
            volume=cp.get('officialVolume') if case.multi else case.L.get('fellingVolume'),
            sheet=cp.get('sheet') or '수량표'))
    return records


def reported_rows(case,permits):
    """행별 본수와 재적이 한 쌍으로 분리된 신고 공문. 임소반 단위로 한 번만 반영."""
    latest=getattr(case,'_sources344',{}).get('latestPermitNo')
    if not latest or not latest.sha256:return
    from .collect_extract import comp_label
    from decimal import Decimal
    L=case.L
    selected=[]
    for doc in permits:
        if doc.sha256!=latest.sha256:continue
        for idx,page in enumerate(doc.all_page_texts()):
            t=ft.tight(page)
            if '산림사업신고내역' not in t or '임소반' not in t:continue
            if t.count('모두베기')==1 and L.get('acceptAreaHa') and L.get('acceptCount') and L.get('acceptVolume'):
                labels=re.findall(r'(?<![\d-])\d+-\d+-\d+-\d+(?![\d-])',page)
                if len(set(labels))==1:
                    case.reported_label346=comp_label(labels[0])
            if t.count('모두베기')<2 or '솎아베기' in t or '수량(본)' not in t or '재적(' not in t:continue
            lines=[ft.tight(r) for r in page.splitlines() if ft.tight(r)]
            start=next(j for j,r in enumerate(lines) if '신고내역' in r) if any('신고내역' in r for r in lines) else None
            if start is None:continue
            lines=lines[start:next((k for k in range(start,len(lines)) if lines[k].startswith('붙임')),len(lines))]
            head=re.compile(r'^(\d+-\d+-\d+-\d+)모두베기(\d+\.\d{1,4})(?=[가-힣]|$)')
            starts=[i for i,v in enumerate(lines) if head.match(v)]
            if len(starts)!=t.count('모두베기'):continue
            data={}
            for a,b in zip(starts,starts[1:]+[len(lines)]):
                name,area=head.match(lines[a]).groups()
                label=comp_label(name)
                fields=[m.groups() for r in lines[a+1:b] if (m:=re.fullmatch(r'([가-힣]+(?:[,·][가-힣]+)*)(\d+(?:,\d{3})*(?:\.\d+)?)',r))]
                if len(fields)!=2 or fields[0][0]!=fields[1][0] or '.' in fields[0][1] or '.' not in fields[1][1]:break
                area,count,volume=Decimal(area),int(fields[0][1].replace(',','')),Decimal(fields[1][1].replace(',',''))
                if min(area,count,volume)<=0 or not label or label in data:break
                data[label]=(area,count,volume)
            if len(data)==len(starts):selected.append((doc,idx,data))
    if len(selected)!=1:return
    doc,idx,data=selected[0]
    pairs=(('acceptAreaHa','신고면적(ha)'),('acceptCount','신고본수'),('acceptVolume','신고재적(㎥)'))
    total={key:float(sum(values[j] for values in data.values())) for j,(key,_) in enumerate(pairs)}
    official=getattr(case,'official344',{})
    if any(k in official and official[k]!=v for k,v in total.items()):
        msg='공문 소반별 합계와 기존 공문 판독이 다릅니다. 최종 신고내역을 확인하세요.'
        L.note(msg,'충돌')
        case.blocking.append(msg)
        return
    for name,(area,n,vol) in data.items():
        src=Source(doc.name,f'{idx+1}쪽 신고내역 · 소반 {name}',sha256=doc.sha256)
        for (key,_),v in zip(pairs,(area,n,vol)):
            case.official_details[name,key]=(float(v),src)
    src=Source(doc.name,f'{idx+1}쪽 신고내역 · 소반 {len(data)}개 합산',sha256=doc.sha256)
    for key,title in pairs:
        L.put(key,total[key],title,src,note='공문 명시값',override=True)
    L.put('workType','모두베기','작업종',src,note='공문 명시값',override=True)
    case.reported_multi346=data
    L.note(src.label()+' · 본수와 재적은 표본 환산치 대신 공문의 소반별 수량을 적용했습니다.','검산')
