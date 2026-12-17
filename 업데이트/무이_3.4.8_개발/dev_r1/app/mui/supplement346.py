"""수종별 벌채예정수량조사결과서와 소반별 벌채예정수량 조서의 교차 검산."""
from collections import defaultdict
from decimal import Decimal
from statistics import median
import re

from . import forest_tables as ft, readers
from .ledger import Source


def _single(options):
    values = set(options)
    return next(iter(values)) if len(values) == 1 else None


def _summary(scans):
    # 가. 일반현황과 나. 벌채 예정수량이 위아래에 배치된 산림조합 양식.
    stands, cuts, totals = {}, {}, set()
    for page in scans:
        words = ft.tight(page['text'])
        if not all(t in words for t in ('일반현황', '임소반', '수집량', '예정수량', '잔존재적', '(ha)')):
            continue
        for line in page['lines']:
            runs = line['runs']
            y = line['mid']
            if 280 < y < 470:
                lot = ' '.join(t for x,_,_,_,t in runs if 195 <= x < 235)
                match = re.fullmatch(r'(\d+)\s*-\s*(\d+)\s*[- ]\s*(\d+)(?:-0)?', lot)
                if not match:
                    continue
                def column(a,b):
                    return ''.join(t for x,_,_,_,t in runs if a <= x < b)
                area,count,vol = column(235,261),column(447,487),column(534,590)
                if not (re.fullmatch(r'\d+\.\d{2,4}',area) and re.fullmatch(r'\d+(?:,\d{3})*',count)
                        and re.fullmatch(r'\d+(?:,\d{3})*\.\d{2,4}',vol)):
                    continue
                label = '-'.join(match.groups())
                value = (label,Decimal(area),int(count.replace(',','')),Decimal(vol.replace(',','')))
                if label in stands and stands[label] != value:
                    return
                stands[label] = value
            elif 570 < y < 790:
                vals = [v.replace(',','') for x,_,_,_,v in runs if 145<x<411 and re.fullmatch(r'\d+(?:,\d{3})*(?:\.\d+)?',v)]
                if len(vals)!=5 or vals[0]!=vals[3] or vals[2]!=vals[4] or not vals[1].isdigit():
                    continue
                row = Decimal(vals[0]),int(vals[1]),Decimal(vals[2])
                if min(row)<=0:
                    return
                if '모두베기' in ft.tight(line['text']):
                    if row[0] in cuts and abs(cuts[row[0]][0]-y)>5:
                        return
                    if row[0] in cuts and cuts[row[0]][1]!=row:
                        return
                    cuts[row[0]] = y,row
                elif not any(x<140 and t not in ('계','합계') for x,_,_,_,t in runs):
                    totals.add(row)
    if not stands or len(stands)!=len(cuts) or len(totals)!=1:
        return
    cuts = [r for _,r in sorted(cuts.values())]
    total = totals.pop()
    sums = tuple(sum(c) for c in zip(*cuts))
    if sums[0]!=total[0] or sums[2]!=total[2] or abs(sums[1]-total[1])>1:
        return
    for (_,a,n,v),(ac,nc,vc) in zip(stands.values(),cuts):
        if a<ac or n<nc or v<vc:
            return
        # 같은 순서로 적힌 일반현황과 예정수량은 면적비에 따른 축적까지 재대조.
        if abs(v*ac/a-vc)>Decimal('.05') or abs(n*ac/a-nc)>1:
            return
    return list(zip(stands.values(),cuts)),total,sums


def _height(doc,i,y,center,known):
    # 누락된 수고는 같은 쪽 대응 열의 글자 모양으로만 복원한다.
    from PIL import ImageChops, ImageFilter
    image = readers.render_page(doc.path,i,300).convert('L')
    k = image.width/595
    def sample(mid):
        cell = image.crop(tuple(round(p*k) for p in (center-9,mid-6.6,center+9,mid+6.6)))
        ink = cell.point(lambda v:255 if v<115 else 0).filter(ImageFilter.MedianFilter(3))
        # 타원형 직인 점, 스캔 잡음은 세로 화소가 5개 이하인 가장자리만 제거.
        cols = [x for x in range(ink.width) if sum(ink.crop((x,0,x+1,ink.height)).tobytes())>5*255]
        if not cols:
            return
        ink = ink.crop((max(cols[0]-7,0),0,cols[-1]+1,ink.height))
        box = ink.getbbox()
        if not box:
            return
        return ink.crop(box)
    try:
        crop = sample(y)
        if crop is None:
            return
        spans=[]
        for x,p in enumerate(crop.getprojection()[0]):
            if not p:
                continue
            if not spans or x>spans[-1][1]+1:
                spans.append([x,x])
            else:
                spans[-1][1]=x
        spans=[(a,b) for a,b in spans if b-a>2]
        if len(spans)==2 and 5<(spans[1][0]-spans[0][0])/k<7 and 7<crop.height/k<10:
            def one(a,b):
                glyph=crop.crop((a,0,b+1,crop.height))
                base=glyph.crop((0,glyph.height//2,glyph.width,glyph.height))
                return (1.5<glyph.width/k<3.5 and base.getbbox() and base.getbbox()[0]>.35*glyph.width
                        and all(base.getprojection()[1]) and glyph.crop((0,0,glyph.width//2,glyph.height//2)).getbbox())
            if all(one(a,b) for a,b in spans):
                return 11
        def holes(glyph):
            from PIL import ImageOps, ImageDraw
            bordered=ImageOps.expand(glyph,1)
            ImageDraw.floodfill(bordered,(0,0),255)
            count=0
            for x in range(glyph.width+2):
                for y in range(glyph.height+2):
                    if not bordered.getpixel((x,y)):
                        ImageDraw.floodfill(bordered,(x,y),255)
                        count+=1
            return count
        matches=set()
        for mid,value in known:
            other=sample(mid)
            if other is None or holes(other)!=holes(crop) or abs(other.width-crop.width)>3 or abs(other.height-crop.height)>3:
                continue
            other=other.resize(crop.size)
            def unmatched(a,b):
                return sum(ImageChops.subtract(a,b.filter(ImageFilter.MaxFilter(5))).tobytes())/sum(a.tobytes())
            if max(unmatched(crop,other),unmatched(other,crop))<.012:
                matches.add(value)
        return _single(matches)
    finally:
        image.close()


def _species(doc,i,scans):
    areas,plots,names,headers=set(),set(),set(),[]
    for page in scans:
        for l in page['lines']:
            t = ft.tight(''.join(t for x,_,_,_,t in l['runs'] if x<280))
            if 145<l['mid']<225:
                match = re.search(r'(사업|조사)면[적조간즈][:：.]?(\d+\.\d{2,4})',t)
                if match:
                    (areas if match[1]=='사업' else plots).add(Decimal(match[2]))
            if 210<l['mid']<245:
                for x,_,_,_,v in l['runs']:
                    if 97<x<172 and re.fullmatch(r'[가-힣]{2,10}',v):
                        names.add(v)
            if 260<l['mid']<310 and all(w in ft.tight(l['text']) for w in ('경급','수고','본수','단재적')):
                headers.append(l['mid'])
    area,plot,name = map(_single,(areas,plots,names))
    if not headers or not name or not area or not plot or not 0<plot<=area:
        return
    cells={}
    centers=[]
    for page in scans:
        for l in page['lines']:
            mid=l['mid']
            if not max(headers)+9<mid<785:
                continue
            y=next((k for k in cells if abs(k-mid)<4),mid)
            row=cells.setdefault(y,[set() for _ in range(5)])
            values=['']*5
            for x,_,end,_,v in l['runs']:
                j=sum(x>=lim for lim in (111,200,276,377))
                if x>=490:
                    continue
                values[j]+=v
                if j==1 and v.isdigit():
                    centers.append((x+end)/2)
            for j,s in enumerate(values):
                s=ft.tight(s).replace(',','.')
                if re.fullmatch(r'\d+' if j<3 else r'\d+\.\d{2,5}',s):
                    row[j].add(int(s) if j<3 else Decimal(s))
    if not cells or not centers:
        return
    data=[]
    proof={}
    printed=Decimal(0)
    for y,row in sorted(cells.items()):
        if any(len(v)>1 for v in row):
            return
        dbh,h,n,u,v=map(_single,row)
        if u is not None:
            if not dbh or dbh%2 or not 4<=dbh<=150 or u<=0:
                return
            if n is None and v and v%u==0:
                n=int(v/u)
                proof[y]=' · 본수는 재적÷단재적, 소계 대조'
            if v is None:
                proof[y]=' · 재적 칸 미판독, 본수×단재적 계산'
            if not n or (v is not None and v!=u*n):
                return
            if v is not None:
                printed+=v
            data.append((y,dbh,h,n,u))
    if not data or len({r[1] for r in data})!=len(data):
        return
    bottom=cells[max(cells)]
    n,v=_single(bottom[2]),_single(bottom[4])
    if not v or bottom[3] or n!=sum(r[3] for r in data):
        return
    computed=sum(r[3]*r[4] for r in data)
    if computed.quantize(v)!=v and printed.quantize(v)!=v:
        return
    rows=[]
    known=[(y,h) for y,_,h,_,_ in data if h]
    for y,dbh,h,n,u in data:
        src=f'{i+1}쪽 {name} 경급 {dbh}' + proof.get(y,'')
        if not h:
            h=_height(doc,i,y,median(centers),known)
            src+=' · 수고 원본 글자 대조'
        if not h or not 1<=h<=80:
            return
        rows.append(dict(speciesRaw=name,dbh=dbh,height=h,count=n,unitVol=float(u),vol=float(n*u),src=src))
    return area,plot,name,rows,v,computed


def survey_plots(doc,ledger):
    """각 소반의 면적이 서로 다르고 조사결과서의 면적으로 유일하게 연결될 때만 반영."""
    if not getattr(doc,'ocr_layout',None) or doc.suffix!='.pdf' or doc.group not in ('design','permit'):
        return []
    summary=[]
    parts=defaultdict(list)
    doubts=[]
    for i in range(len(doc.pages)):
        scans=list(ft.ocr_pages(doc,i))
        if not scans:
            continue
        words=''.join(ft.tight(p['text']) for p in scans)
        if '일반현황' in words and '예정수량' in words:
            values=_summary(scans)
            if values:
                summary.append((i+1,values))
        if '수종별벌채예정수량조사결과서' not in words or '단재적' not in words:
            continue
        if '모두베기' not in words:
            return []
        try:
            result=_species(doc,i,scans)
        except (OSError,ValueError,ArithmeticError):
            return []
        if not result:
            return []
        area,plot,name,rows,printed,computed=result
        if computed.quantize(printed)!=printed:
            doubts.append(f'{i+1}쪽 {name} 재적 소계 {printed}㎥와 본수×단재적 합 {computed}㎥ 불일치')
        parts[area].append((plot,name,rows,i+1))
    if len(summary)!=1 or not parts:
        return []
    page,(groups,total,sums)=summary[0]
    if {cut[0] for _,cut in groups}!=set(parts):
        return []
    if total[1]!=sums[1]:
        doubts.append(f'{page}쪽 벌채 본수 계 {total[1]:,}본과 소반별 합 {sums[1]:,}본 불일치 · 소반별 합을 검토용으로 표시')
    ready=[]
    for (label,whole,trees,stock),(area,count,volume) in groups:
        subset=parts[area]
        plot=_single(t[0] for t in subset)
        if not plot or len({t[1] for t in subset})!=len(subset):
            return []
        rows=[r for p,n,rs,j in subset for r in rs]
        pages=', '.join(str(t[3]) for t in subset)
        estimate=round(sum(r['count'] for r in rows)*area/plot,2)
        # 산림조합의 표본별 합계를 전체 또는 벌채대상 중 한 쪽과도 대조할 수 없다면
        # 스캔 누락 가능성이 있으므로 소반 일부만으로 수량표를 생성하지 않는다.
        if min(abs(estimate-count),abs(estimate-trees))>1:
            return []
        vol_est=round(sum(Decimal(str(r['vol'])) for r in rows)*area/plot,4)
        if abs(estimate-count)>1 or abs(vol_est-volume)>Decimal('.01'):
            doubts.append(f'{label} 표본 환산 {estimate:,}본·{vol_est:,}㎥와 벌채예정 {count:,}본·{volume:,}㎥ 차이')
        ready.append((label,whole,trees,stock,area,count,volume,plot,rows,pages))
    comps=[]
    for label,whole,trees,stock,area,count,volume,plot,rows,pages in ready:
        location=f'{page}쪽 벌채예정수량 {label} · {pages}쪽 수종별 조사결과'
        cp=ft.put_comp(doc,ledger,label,rows,location,float(area),float(plot*10000),
            standHa=float(whole),stockTotal=float(stock),standCount=trees,survey346=True,
            fellCount=count,volume=float(volume),workType='모두베기',sourceHash=doc.sha256,
            planMeasured=True,surveySheet=f'{page}쪽 벌채예정수량')
        comps.append(cp)
        ledger.note(f'{doc.name} {location} · 일반현황 {whole}ha {trees:,}본 {stock}㎥ · 벌채예정 {area}ha {count:,}본 {volume}㎥','검산')
    if doubts:
        comps[0]['plotReview344']=f'{doc.name} · ' + ' / '.join(doubts)+' · 원조서 확인 전 제출 보류'
    src=Source(doc.name,f'{page}쪽 벌채예정수량 소반별 합계',sha256=doc.sha256)
    for k,val,title in (('fellingAreaHa',float(sums[0]),'벌채면적(ha)'),('fellingCount',sums[1],'벌채 본수'),('fellingVolume',float(sums[2]),'벌채재적(㎥)')):
        old=ledger.get(k)
        if old is not None and old!=val:
            source=ledger.facts[k].sources[0]
            if source.sha256!=doc.sha256:
                continue
            ledger.note(f'{source.label()} 기존 판독 {old} → {page}쪽 {title} 합계 {val}','검산')
        ledger.put(k,val,title,src,status='계산',override=True)
    return comps


def survey_totals(case,book):
    """일반현황에는 소반 전체를, 예정량에는 조서상 벌채 수량을 따로 기재."""
    for k,cp in enumerate(case.comps):
        if not cp.get('survey346'):
            continue
        s=book['미이용예정수량조사서']
        for col,value in [('H',cp['standHa']),('T',cp['standCount']),('V',cp['stockTotal'])]:
            s.set(f'{col}{12+k}',value,exact=True)
        count=cp.get('officialCount') if case.multi else case.L.get('fellingCount')
        volume=cp.get('officialVolume') if case.multi else case.L.get('fellingVolume')
        row=17+case.off_g+k
        s.set(f'H{row}',count,exact=True)
        s.set(f'K{row}',volume,exact=True)
        case.L.target('comp.'+cp['label'],f'미이용예정수량조사서!H{12+k}:V{12+k} · H{row}:K{row}')

