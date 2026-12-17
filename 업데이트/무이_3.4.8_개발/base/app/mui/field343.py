"""산림 소재지와 수종별 표준지재적조서. 이번 지번과 조사표의 독립 검산에만 사용."""
from collections import defaultdict
from datetime import date
import re
from . import forest_tables as ft, parcel, readers
from .ledger import Source

def forest_site(docs,read,notes):
    # 공문 수신지, 지자체 소재지, 위임인 주소를 현장 주소로 잘못 채택하지 않는다.
    found=defaultdict(list)
    for d in docs:
        if d.group not in ('design','permit','contract'):
            continue
        for p in parcel.filename_parcels(d.name):
            if isinstance(p,parcel.Parcel) and p.ri:
                found[p.key].append((d,p))
    if len(found)!=1:
        return None
    key,items=next(iter(found.items()))
    names=[p for _,p in items]
    if any(not parcel.same(x,y) for x in names for y in names):
        return None
    best=max(names,key=lambda x:len(x.display()))
    evidence=[p for doc in docs if doc.group in ('permit','design','contract') for p in read(doc)
              if isinstance(p,parcel.Parcel) and p.key==key]
    agrees=[p for p in evidence if parcel.same(best,p) and (p.eup or p.sigun)]
    if not agrees or (len({d.sha256 for d,_ in items})<2 and len(agrees)<2):
        return None
    if any(not parcel.same(best,p) for p in evidence):
        notes.append('공문과 기초자료에서 같은 지번의 읍·면 표기가 다릅니다. 파일명과 기초자료에서 함께 확인한 '+best.display()+'를 표시했습니다. 원문을 확인하세요.')
    return parcel.with_evidence(best,*agrees)

def official_table(case,permits):
    """산림사업 신고내역 한 소반. 본수, 면적, 재적과 사업기간이 분리된 표만 적용한다."""
    if not isinstance(case.parcel,parcel.Parcel):
        return
    found={}
    for d in permits:
        for i,text in enumerate(d.all_page_texts()):
            t=ft.tight(text).replace('～','~')
            if not ('산림사업신고내역' in t and '면적(ha)' in t and '수량(본)' in t and '사업기간' in t):
                continue
            t=t.split('산림사업신고내역',1)[1].split('붙임',1)[0]
            if (case.parcel.ri or '') not in t or t.count('모두베기')!=1 or '솎아베기' in t:
                continue
            if case.parcel.lot not in t:
                continue
            # 공백 제거 전의 지번 끝과 임소반 시작을 분리한다. 산34-1 1-0-1-0 → 11-0-1-0 방지.
            site=(case.parcel.ri or '')+case.parcel.lot
            if site in t:
                t=t.split(site,1)[1]
            ids=re.findall(r'(?<![\d-])(\d+-\d+-\d+-\d+)\s*모두베기',text)
            if len(ids)==1 and ids[0]+'모두베기' in t:
                t=t[t.index(ids[0]+'모두베기'):]
            m=re.search(r'(\d+-\d+-\d+-\d+)모두베기(\d+\.\d{1,4})[가-힣,·()]+(\d[\d,]*?)(20\d\d\.\d\d?\.\d\d?)\.?~[가-힣,·()]+(\d+\.\d{1,4}?)(20\d\d\.\d\d?\.\d\d?)',t)
            if not m:continue
            try:
                start,end=(date(*map(int,m[k].split('.'))) for k in (4,6))
            except ValueError:continue
            data=(m[1],float(m[2]),int(m[3].replace(',','')),float(m[5]),start,end)
            if start<=end and all(x>0 for x in data[1:4]):
                found[data]=Source(d.name,f'{i+1}쪽 산림사업 신고내역',sha256=d.sha256)
    if len(found)!=1:return
    (label,area,count,vol,start,end),src=next(iter(found.items()))
    L=case.L
    for key,value,title in [('acceptAreaHa',area,'신고 면적(ha)'),('acceptCount',count,'신고 본수'),
        ('acceptVolume',vol,'신고 재적(㎥)'),('workType','모두베기','작업종'),
        ('permitPeriod',f'{start:%Y.%m.%d} ~ {end:%Y.%m.%d}','사업기간')]:
        if L.get(key) is not None and L.get(key)!=value and key.startswith('accept'):
            L.note(f'{title} 판독값 {L.get(key)}과 신고내역 표기 {value}이 달라 신고내역을 표시했습니다.','충돌')
        L.put(key,value,title,src,note='공문 명시값',override=True)
    case.reported_area343=(area,src)
    from .collect_extract import comp_label
    case.reported_label346=comp_label(label)

def verify_area(case):
    reported=getattr(case,'reported_area343',None)
    if not reported or len(case.comps)!=1 or case.manual:
        return
    area,src=reported
    plot=case.comps[0].get('areaHa')
    if not plot or abs(area-plot)<1e-7:
        return
    L=case.L
    cp=case.comps[0]
    label=getattr(case,'reported_label346',None)
    if (label and label==cp.get('label') and not cp.get('thin') and not cp.get('fullCount')
            and cp.get('rows') and cp.get('plotM2') and 0<cp['plotM2']<=area*10000
            and area>0 and L.get('acceptCount') and L.get('acceptVolume')
            and re.sub(r'\s+','',str(L.get('workType') or '')) in ('모두베기','개벌')):
        msg=(f'소반 {label} · 신고면적 {area:g}ha 기준으로 계산했습니다. 조사표 {plot:g}ha와 면적이 달라 제출 전 대상 범위를 확인하세요.')
        L.put('planArea346',plot,'조사표 원면적(ha)',L.facts['comp.'+cp['label']].sources[0])
        for k in ('fellingAreaHa','surveyAreaHa','surveyAreaHaGeneral'):
            L.put(k,area,'공문 적용 면적(ha)',src,note=msg,override=True)
        case.checks.append(('신고면적과 조사면적',f'{area:g}ha 적용',msg))
        L.note(msg,'충돌')
        case.blocking.append(msg)
        return
    msg=f'공문 신고내역 {area:g}ha와 표준지재적조서 전체 면적 {plot:g}ha가 다릅니다. 벌채 대상 범위를 확인한 뒤 수량표를 다시 계산하세요.'
    if msg not in case.blocking:
        case.blocking.append(msg)
        L.note(msg,'충돌')
    case.area_conflict343=msg
    case.ambiguous_scope=True
    L.put('fellingAreaHa',area,'벌채면적(ha)',src,note='공문 명시값',override=True)
    L.put('surveyAreaHa',plot,'조사 전체 면적(ha)',L.facts['comp.'+case.comps[0]['label']].sources[0],override=True)

def _one(doc,i,scan,label_for):
    lines=scan['lines']
    header=next((r for r in lines if all(k in ft.tight(r['text']) for k in ('단재적','본수','총재적','수고'))),None)
    if not header:return
    mid=header['mid']
    title=[ft.tight(r['text']) for r in lines if r['mid']<mid]
    label=next((label_for(t) for t in title if re.search(r'\d+-\d+-\d+-\d+',t)),None)
    area=next((re.search(r'^(?:면?[적저])[:.：](\d+\.\d+)ha',t) for t in title if re.match(r'^(?:면?[적저])[:.：]\d+\.\d+ha',t)),None)
    plot=next((re.search(r'표준지면적[:.：](\d+\.\d+)ha',t) for t in title if re.search(r'표준지면적[:.：]\d+\.\d+ha',t)),None)
    if not (label and area and plot):return
    area,plot=float(area[1]),float(plot[1])
    if not 0<plot<=area:return
    columns=[next((r[0]for r in header['runs'] if tag in r[4] or (tag=='수고' and r[4]=='수')),None)
             for tag in ('수고','본수','단재적','ha당','총재적')]
    if None in columns or columns!=sorted(columns):return
    h,c,u,x,y=columns
    gap=c-h
    if gap<35:return
    cuts=[h-gap*.25,c-gap*.25,u-gap*.25,(u+x)/2,x-gap*.25,y-gap*.25]
    species=next((ft.tight(r['text']) for r in lines if mid<r['mid']<mid+24 and re.fullmatch('[가-힣]{2,14}',ft.tight(r['text']))),None)
    if not species:return
    def cells(r):
        out=['']*7
        for xx,_,_,_,v in r['runs']:
            out[sum(xx>=lim for lim in cuts)]+=ft.tight(v)
        return out
    rows=[]
    subtotal=per_ha=volume=None
    extras=None
    for line in lines:
        if line['mid']<=mid:continue
        dbh,height,count,unit,measured,ha,total=cells(line)
        if '소계' in dbh and count.isdigit() and re.fullmatch(r'\d+\.\d+',measured):
            subtotal=int(count),float(measured)
        if '합계' in dbh and all(re.fullmatch(r'\d+\.\d+',v) for v in (ha,total)):
            per_ha,volume=float(ha),float(total)
        if not count.isdigit() or not unit or not measured or not all(re.fullmatch(r'\d+\.\d{3,5}',v)for v in (unit,measured)):
            continue
        if not dbh or not height:
            if extras is None:
                img=readers.render_page(doc.path,i,300)
                try:
                    result=readers.read_layout([img])[0]
                    doc.ocr_layout.setdefault(str(i),{})['reg300']=result
                    extras=list(ft.ocr_pages(doc,i))
                finally:img.close()
            for col,v in enumerate((dbh,height)):
                if v:continue
                cand={cells(l)[col] for other in extras for l in other['lines'] if abs(l['mid']-line['mid'])<3 and cells(l)[col].isdigit()}
                if len(cand)==1:
                    if col==0:dbh=cand.pop()
                    else:height=cand.pop()
            if not height:
                img=readers.render_page(doc.path,i,330).convert('L')
                try:
                    if ft._paired_ones(img,line['mid'],h+gap*.3):height='11'
                finally:img.close()
        if not dbh.isdigit() or not height.isdigit() or not (1<=int(dbh)<=200 and 0<int(height)<100):return
        if abs(float(unit)*int(count)-float(measured))>.00006:return
        rows.append(dict(speciesRaw=species,dbh=int(dbh),height=int(height),count=int(count),unitVol=float(unit),vol=float(measured),src=f'{i+1}쪽 {species} 경급 {dbh}'))
    vol=round(sum(r['vol'] for r in rows),4)
    if not rows or subtotal!=(sum(r['count'] for r in rows),vol) or not per_ha or not volume:return
    if abs(vol/plot-per_ha)>.011 or abs(vol/plot*area-volume)>.011:return
    return label,area,plot,species,volume,rows

def species_plots(doc,ledger,label_for):
    """각 수종이 별도 페이지인 조서를 수종별 소계·총재적으로 검산해 한 번만 확장한다."""
    sets=defaultdict(dict)
    for i in range(len(doc.pages)):
        scan=next(ft.ocr_pages(doc,i),None)
        if not scan or '표준지재적조서' not in ft.tight(scan['text'])[:45]:continue
        part=_one(doc,i,scan,label_for)
        if not part:return []
        key,area,plot,sp,vol,rows=part
        if sp in sets[key]:return []
        sets[key][sp]=(area,plot,vol,rows,i+1)
    output=[]
    for label,parts in sets.items():
        geometries={(a,b)for a,b,*_ in parts.values()}
        if len(geometries)!=1:return []
        area,plot=geometries.pop()
        records=[r for _,_,_,rows,_ in parts.values()for r in rows]
        vol=round(sum(v[2] for v in parts.values()),4)
        pages=', '.join(str(v[-1]) for v in parts.values())
        output.append(ft.put_comp(doc,ledger,label,records,f'{pages}쪽 표준지재적조서 수종별 소계',area,round(plot*10000,4),
                                  volume=vol,standVolume=vol,sourceHash=doc.sha256))
    return output

