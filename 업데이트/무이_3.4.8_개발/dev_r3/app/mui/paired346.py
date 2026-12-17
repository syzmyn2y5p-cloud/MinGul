"""합철 산림조사야장의 수종별 7열 재적조서. 원본 숫자와 수종별 합계를 모두 대조한다."""
import re
from collections import defaultdict
from PIL import ImageChops, ImageStat
from . import forest_tables as ft


def _digits(pic, mid, left, right):
    """한 줄의 숫자 획만 잘라 크기를 맞춘다. 점과 표 선은 표본에서 제외한다."""
    s = pic.width/595
    cell = pic.crop(tuple(round(n*s) for n in (left,mid-7,right,mid+7)))
    mask = cell.point(lambda x: 255 if x < 150 else 0)
    spans = []
    for i,present in enumerate(mask.getprojection()[0]):
        if present:
            if not spans or i > spans[-1][1]+1:
                spans.append([i,i])
            else:
                spans[-1][1] = i
    for a,b in spans:
        if b == a:
            continue
        glyph = mask.crop((a,0,b+1,mask.height))
        glyph = glyph.crop(glyph.getbbox())
        if 5.5*s <= glyph.height <= 10*s and 1.2*s <= glyph.width < 6.7*s:
            yield glyph.resize((15,24)), glyph.width/glyph.height


def _read(parts, library):
    result = ''
    for pic,aspect in parts:
        scores = {}
        for key,templates in library.items():
            scores[key] = min(ImageStat.Stat(ImageChops.difference(pic,p)).mean[0]+80*abs(aspect-a)
                              for p,a in templates)
        rank = sorted(scores,key=scores.get)
        if len(rank)<2 or scores[rank[0]]>53 or scores[rank[1]]-scores[rank[0]]<9:
            return None
        result += rank[0]
    return int(result) if result else None


def _numbers(scans, pic):
    """OCR의 경급·수고·본수 공란만 같은 쪽에서 이미 읽은 숫자의 모양으로 복원한다."""
    library=defaultdict(list)
    rows=[]
    for line in scans[0]['lines']:
        mid=line['mid']
        if '합계' in ft.tight(line['text']):
            break
        if mid<250 or (rows and mid-last_mid < 12):
            continue
        same=[v for page in scans for v in page['lines'] if abs(v['mid']-mid)<3.8]
        def column(a,b):
            return {''.join(w for x,_,_,_,w in v['runs'] if a <= x < b) for v in same}
        data=[]
        for a,b,digits in ((49,88,0),(104,142,0),(164,207,0),(226,273,4),(293,354,3),(397,447,2),(477,528,2)):
            values=set()
            for text in column(a,b):
                if digits:
                    text=re.sub(r'^이(?=\d+$)','0.',text)
                    if re.fullmatch(r'\d+\.\d{'+str(digits)+'}',text):
                        values.add(text.replace('.',''))
                elif re.fullmatch(r'\d{1,3}',text):
                    values.add(text)
            if len(values)>1:
                return
            val=next(iter(values),None)
            parts=list(_digits(pic,mid-1.3 if a<90 else mid,a,b))
            data.append((val,parts))
        if not data[3][0]:
            if data[4][0] or data[5][0]:
                return
            continue
        last_mid=mid
        rows.append(data)
        for val,parts in data:
            if val and len(val)==len(parts):
                for digit,part in zip(val,parts):
                    library[digit].append(part)
    if len(library)<8:
        return
    return [[int(val) if val else _read(parts,library) for val,parts in row] for row in rows]

def _header(scans):
    heads=[' '.join(ft.tight(l['text']) for l in scan['lines'] if l['mid']<285) for scan in scans]
    text=' '.join(heads)
    if not ('표준지면적' in text and '경급수고본수단재적' in text and 'ha당재적' in text):
        return
    geometry=set()
    for head in heads:
        m=re.search(r'표준지면적\([^)]{1,6}\)(0\.\d+)ha', head)
        if m:
            a=re.search(r'(\d+\.\d+)ha',head[m.end():])
            if a:
                geometry.add((float(a[1]),round(float(m[1])*10000,4)))
    species=set()
    if '해송' in text:
        species.add('해송')
    if '기타활엽수' in text:
        species.add('기타활엽수')
    if '참나무류' in text and '상수리' in text:
        species.add('상수리나무')
    if len(geometry)!=1 or len(species)!=1:
        return False
    area,plot=geometry.pop()
    if not 0<plot<=area*10000:
        return False
    return area,plot,species.pop()


def _tally(doc,i,end):
    pages=[]
    for idx in range(i+1,end):
        scans=list(ft.ocr_pages(doc,idx))
        if not any('표준지매목조사야장' in ft.tight(scan['text'])[:45] for scan in scans):
            continue
        values=set()
        diameters=[]
        for scan in scans:
            seq=[]
            for l in scan['lines']:
                if l['mid']>620:
                    values.update(int(t) for x,_,_,_,t in l['runs'] if 480<x<530 and re.fullmatch(r'\d{1,4}',t))
                if l['mid']<200:
                    continue
                v=''.join(t for x,_,_,_,t in l['runs'] if 53<=x<105)
                m=re.fullmatch(r'(\d{1,3})(?:cm|m)?',v)
                if m:
                    seq.append(int(m[1]))
            diameters.append(seq)
        if len(values)==1:
            pages.append((idx+1,values.pop(),diameters))
    return pages[0] if len(pages)==1 else None


def _checked(doc,i,scans,meta,end):
    area,plot,name=meta
    tally=_tally(doc,i,end)
    if not tally:
        return
    page,count,diameters=tally
    with ft.readers.render_page(doc.path,i,220).convert('L') as pic:
        values=_numbers(scans,pic)
    if not values:
        return
    if any(v[0] is None for v in values):
        ok={tuple(seq) for seq in diameters if len(seq)==len(values) and
            all(v[0] is None or v[0]==d for v,d in zip(values,seq))}
        if len(ok)!=1:
            return
        for v,d in zip(values,ok.pop()):
            v[0]=d
    plots={int(m[1]) for scan in scans for l in scan['lines']
           if (m:=re.search(r'표준지개소수(\d+)',ft.tight(l['text'])))}
    if len(plots)!=1 or min(plots)<=0:
        return
    points=plots.pop()
    rows=[]
    for d,h,n,u,vol,per,whole in values:
        if not all((d,h,n,u,vol,per,whole)) or not (6<=d<=200 and d%2==0 and 1<=h<=80 and 0<n<=999):
            return
        if rows and d<=rows[-1]['dbh']:
            return
        # 단재적 4자리와 재적 3자리의 표시 반올림구간이 겹쳐야 한다.
        if abs(u*n-10*vol)*2>n+10:
            return
        # 이 서식의 각 경급은 개소당 표준지, 합계는 전체 표준지 기준이다.
        per100=vol*1000*points/plot
        if abs(per100-per)>.500001 or abs(per100*area-whole)>.500001 + 500*points*area/plot:
            return
        rows.append(dict(dbh=d,height=h,count=n,unitVol=u/10000,vol=vol/1000,speciesRaw=name,
                         src=f'{i+1}쪽 표준지재적조서 {name} 경급 {d}'))
    stems=sum(v[2] for v in values)
    total=sum(v[4] for v in values)
    summaries=set()
    for scan in scans:
        for l in scan['lines']:
            if '합계' not in ft.tight(l['text']):
                continue
            nums=[t for near in scan['lines'] if abs(near['mid']-l['mid'])<5 for x,_,_,_,t in near['runs'] if x>150]
            if len(nums)==4 and re.fullmatch(r'\d+ \d+\.\d{3} \d+\.\d{2} \d+\.\d{2}',' '.join(nums)):
                summaries.add(tuple(int(s.replace('.','')) for s in nums))
    if len(summaries)!=1:
        return
    sn,sv,sp,sw=summaries.pop()
    if sn!=stems or sv!=total or abs(total*1000/plot-sp)>.500001 or abs(total*1000/plot*area-sw)>.500001 + 500*area/plot:
        return
    warning=None
    if count!=stems:
        warning=f'{name} 재적조서 {i+1}쪽 {stems}본과 매목야장 {page}쪽 {count}본이 다릅니다. 제출 전 원자료를 확인하세요.'
    return rows,warning


def _harvest(scanned):
    plans=set()
    for i,scans in scanned.items():
        for scan in scans:
            if not re.search(r'벌[채치]예정수량조사서',ft.tight(scan['text'])[:45]):
                continue
            for l in scan['lines']:
                if '모두베기' not in ft.tight(l['text']):
                    continue
                nums=[w for x,_,_,_,w in l['runs'] if 253<x<330]
                if len(nums)==2 and re.fullmatch(r'\d{1,3}(?:,\d{3})+|\d+',nums[0]) and re.fullmatch(r'\d+\.\d{2}',nums[1]):
                    plans.add((i+1,int(nums[0].replace(',','')),float(nums[1])))
    if len(plans)==1:
        return plans.pop()



def _crosscheck(scanned, tables, label, area, plan, label_for):
    """한 파일 내 같은 리의 야장·재적조서·조사서·수리증을 대조한다."""
    def lines(i):
        return [ft.tight(l['text']) for s in scanned[i] for l in s['lines']]
    def locations(i):
        return {town for t in lines(i) for town in re.findall(r'([가-힣]{2}리산\d+)',t)}
    first=tables[0][0]
    places=locations(first-1)
    if not places:
        return
    for i,_ in tables:
        if not places.intersection(locations(i)):
            return
        stamps={label_for(m.replace(',','-').replace('.','-')) for t in lines(i)
                for m in re.findall(r'반(\d+-\d+[,\.]\d+-\d+)',t)}
        if stamps and stamps!={label}:
            return
    page,n,volume=plan
    if not places.intersection(locations(page-1)):
        return
    permits=[i for i in scanned if any(t.endswith('산림사업신고수리증') for t in lines(i)) and any('사업면적' in t for t in lines(i))]
    if len(permits)!=1:
        return
    i=permits[0]
    if not places.intersection(locations(i)):
        return
    text=lines(i)
    sizes={int(m.replace(',','')) for t in text for m in re.findall(r'사업면적(\d[\d,]*)m',t)}
    counts={int(m.replace(',','')) for t in text for m in re.findall(r'계.{1,18}?m[,，]+(\d{1,3}(?:,\d{3})+)본',t)}
    if len(sizes)!=1 or counts!={n}:
        return
    volumes={float(m) for t in text for m in re.findall(r'계(\d+\.\d+)m',t)}
    if volumes and volumes!={volume}:
        return
    warnings=[]
    permit=sizes.pop()
    if permit!=round(area*10000):
        warnings.append(f'수리증 {i+1}쪽 사업면적 {permit:,}㎡와 재적조서 {first+1}쪽 {area*10000:,.0f}㎡가 달라 조사 면적 기준의 계산값은 검토용입니다.')
    stamps={label_for(m) for t in text for m in re.findall(r'(?<!\d)\d+-\d+-\d+-\d+(?!\d)',t)}
    if stamps and stamps!={label}:
        warnings.append(f'소반 표기가 다릅니다. 수리증 {i+1}쪽은 {", ".join(sorted(stamps))}, 산림조사야장 {first}쪽은 {label}입니다.')
    if not volumes:
        warnings.append(f'수리증 {i+1}쪽 합계 재적 판독이 불분명해 조사서 {page}쪽 예정량 {volume:,.2f}㎥를 대조해야 합니다.')
    return warnings


def species_plots(doc,ledger,label_for):
    """한 야장·한 소반에 연결된 수종별 조서만 사용한다. 시료를 벌채 본수로 환산하지 않는다."""
    if not doc.ocr_layout:
        return []
    scanned={i:list(ft.ocr_pages(doc,i)) for i in range(len(doc.pages))}
    tables=[]
    for i,scans in scanned.items():
        meta=_header(scans)
        if meta is False:
            return []
        if meta:
            tables.append((i,meta))
    if len(tables)<2 or len({m[2] for i,m in tables})!=len(tables) or len({m[:2] for i,m in tables})!=1:
        return []
    first=tables[0][0]
    area,plot,_=tables[0][1]
    survey=[i for i,scans in scanned.items() if any('산림조사야장' in ft.tight(s['text'])[:45] for s in scans)]
    if survey!=[first-1]:
        return []
    text=' '.join(ft.tight(l['text']) for s in scanned[first-1] for l in s['lines'])
    labels={label_for(m.replace('.','-').replace(',','-')) for m in re.findall(r'임반/소반[:：]?(\d+-\d+[-,.]\d+-\d+)',text)}
    if len(labels)!=1 or not all(labels) or '모두베기' not in text or f'면적{area:.2f}' not in text:
        return []
    label=labels.pop()
    plan=_harvest(scanned)
    if not plan:
        return []
    survey_page,n,volume=plan
    records=[]
    problems=_crosscheck(scanned,tables,label,area,plan,label_for)
    if problems is None:
        return []
    for pos,(i,meta) in enumerate(tables):
        end=tables[pos+1][0] if pos+1<len(tables) else min(len(doc.pages),i+5)
        checked=_checked(doc,i,scanned[i],meta,end)
        if not checked:
            return []
        rows,problem=checked
        records.extend(rows)
        if problem:
            problems.append(problem)
    pages=', '.join(str(i+1) for i,m in tables)
    loc=f'{pages}쪽 표준지재적조서 · {survey_page}쪽 벌채예정수량조사서'
    ledger.note(f'{loc}. 수종별 단재적·본수와 재적 소계를 검산했고 OCR 공란은 같은 쪽 숫자 모양과 매목야장으로 대조했습니다. '
                f'벌채예정 {n:,}본·{volume:,.2f}㎥는 표본 확대값과 구분했습니다.', '검산')
    return [ft.put_comp(doc,ledger,label,records,loc,area,plot,volume=volume,fellCount=n,
                        workType='모두베기',sourceHash=doc.sha256,plotReview344=' '.join(problems))]
