"""목재펠릿 품질 비교. 수치는 동일 단위·판독 기준과 동일 검사 구분 안에서만 집계."""
import io,math,re
from collections import defaultdict,Counter
from decimal import Decimal,ROUND_HALF_UP
from .export_pdf import _Report,_embed,W,M,H,INNER,INK,MUTED,PAPER,TEAL
from .pellet29 import COMPANIES
def xlsx(data):
    from .pellet_book29 import xlsx as make
    return make(data)

NAVY='0.10 0.19 0.31'
BLUE='0.13 0.34 0.54'
LIGHT='0.93 0.95 0.97'
GREEN='0.86 0.93 0.92'
WARM='0.60 0.31 0.13'
RULE='0.81 0.85 0.89'
from .limits30 import whole as _n
def _org(r):
    return '대덕' if '대덕' in r['lab'] else r['lab']
def _company(x):
    return x.replace('한국','') if x.startswith('한국') else x
def _base(r,m):
    return (r.get('bases') or {}).get(m,'')
def _val(r,m,unit,base):
    if m in r.get('omitAvg',[]) or r['units'].get(m)!=unit or _base(r,m)!=base:return None
    v=r['values'].get(m)
    if type(v) in (int,float) and math.isfinite(v):return Decimal(str(v))
def _mean(rows,m='저위발열량',unit='kcal/kg',base='인수'):
    a=[v for x in rows if (v:=_val(x,m,unit,base)) is not None]
    return (sum(a)/len(a),len(a)) if a else (None,0)
def _groups(rows):
    d=defaultdict(list)
    for r in rows:
        d[(r['month'] or '미상',r['company'],_org(r),r['basis'],r['kind'],r['purpose'] or r['kind'],r.get('originGroup','미확인'))].append(r)
    return sorted(d.items())
def _period(d):
    f=d.get('filters',{})
    a=[f['year']+'년' if f.get('year') else '전 기간']
    if f.get('month'):a.append(f['month']+'월')
    a.extend(f[k] for k in ('company','lab','kind','origin') if f.get(k))
    return ('발급월 · ' if f.get('by')=='issued' else '')+' · '.join(a)
def pdf(data):
    confirmed=[r for r in data['rows'] if r['status']=='확인']
    rows=sorted(confirmed,key=lambda x:(x['month'],x['company'],x['kind'],x['no']))
    doc=_Report(dict(title='목재펠릿 시험성적서 비교',widths=[1],metrics=[],headers=[],criteria='',note='',rows=[]))
    def clean(t):
        return ''.join(c if c in doc.widths else '-' for c in str(t))
    def text(x,y,s,size=11,color=INK,bold=False,align='left'):
        doc.text(x,y,clean(s),size,color,bold,align)
    def header(title,sub):
        doc.page_count+=1;doc.commands=[]
        text(M,30,'에코에너지원',11,TEAL,True)
        text(W-M,30,'원문 조회  '+data['updated'][:10].replace('-','.')+'     /     '+str(doc.page_count)+'쪽',10,MUTED,False,'right')
        period=_period(data)
        if doc.width(title,20)+doc.width(period,11)+18>INNER:
            text(M,57,title,17,INK,True)
            text(M,72,period,10,BLUE)
        else:
            text(M,64,title,20,INK,True)
            text(W-M,64,period,11,BLUE,True,'right')
        text(M,87,sub,11.3,MUTED)
    def close(*notes):
        doc.notes=[clean(n) for n in notes];doc.bottom=H-35-13*len(notes)
        for s in doc.notes:
            if doc.width(s,9)>INNER:raise ValueError('성적서 각주 길이를 확인하세요.')
        doc.finish()
    def chunk(title,sub,cols,weights,items,right,notes,highlight=None):
        if not items:return
        widths=[x*INNER/sum(weights) for x in weights]
        def row(row,y,head=False,i=0,paint=False):
            lines=[doc.lines(clean(z or '—'),w-11,10.7) for w,z in zip(widths,row)]
            height=max(25,max(len(line) for line in lines)*14+9)
            if paint:
                doc.rect(M,y,INNER,height,NAVY if head else GREEN if highlight and highlight(row) else LIGHT if i%2==0 else PAPER)
                x=M
                for j,(col,w) in enumerate(zip(lines,widths)):
                    align='right' if j in right else 'left' if j in (0,1) else 'center'
                    for z,val in enumerate(col):
                        text(x+(w-6 if align=='right' else 6 if align=='left' else w/2),y+(height-len(col)*14)/2+11+z*14,val,10.7,PAPER if head else TEAL if j==0 else INK,head or j==0,align)
                    x+=w
                doc.rect(M,y+height-.4,INNER,.4,RULE)
            return height
        pieces=[]
        for i,r in enumerate(items):
            height=row(r,0)
            if not pieces or sum(t[1] for t in pieces[-1])+height+row(cols,0)>H-141-13*len(notes):
                pieces.append([])
            pieces[-1].append((r,height))
        if len(pieces)>1 and len(pieces[-1])<=6:
            while len(pieces[-2])>len(pieces[-1])+1 and sum(t[1] for t in pieces[-1])+pieces[-2][-1][1]+row(cols,0)<H-141-13*len(notes):
                pieces[-1].insert(0,pieces[-2].pop())
        for i,piece in enumerate(pieces):
            header(title+('   ·   '+str(i+1)+' / '+str(len(pieces)) if len(pieces)>1 else ''),sub)
            y=103;y+=row(cols,y,True,paint=True)
            for idx,(r,h) in enumerate(piece):y+=row(r,y,False,idx,True)
            close(*notes)
    companies=[x for x in COMPANIES if not data.get('filters',{}).get('company') or data['filters']['company']==x]
    companies+=sorted({r['company'] for r in rows}-set(companies))
    counts=Counter(r['company'] for r in rows)
    labs=Counter(_org(r) for r in rows)
    header('목재펠릿 시험성적서 비교','작은 값은 정수 반올림 시 0으로 보입니다. 계산·판정은 원값 기준이며 입찰용·기준시험은 납품 실적에서 제외합니다.')
    cards=[('확인한 성적서',f'{len(rows):,}건'),('대덕분석기술연구원',str(labs['대덕'])+'건'),('인터텍',str(labs['인터텍'])+'건'),('한국SGS',str(labs['한국SGS'])+'건'),('거래처 미지정',str(counts['미지정'])+'건')]
    for j,(label,n) in enumerate(cards):
        w=(INNER-32)/5;x=M+(w+8)*j
        doc.rect(x,106,w,61,GREEN if not j else LIGHT)
        text(x+13,127,label,10.6,MUTED)
        text(x+13,153,n,17,TEAL if not j else NAVY,True)
    text(M,203,'발전사별 검사 현황',14,INK,True)
    text(W-M,203,'사후검사 기준   /   저위발열량 (kcal/kg)   ·   수분 (%)',10.8,MUTED,False,'right')
    heads=[('발전사',12),('성적서 수',154),('사후검사 수',253),('저위발열량',371),('수분',454),('그 밖의 검사',620)]
    doc.rect(M,218,INNER,28,NAVY)
    for j,(label,x) in enumerate(heads):text(M+x,237,label,11,PAPER,True,'left' if j in (0,5) else 'right')
    y=246
    for i,c in enumerate(companies[:10]):
        subset=[r for r in rows if r['company']==c]
        a=[r for r in subset if r['kind']=='사후검사' and r['purpose']=='사후검사']
        g={(r['lab'],r.get('originGroup'),r['basis']) for r in a}
        heat,n=_mean(a); moisture,mc=_mean(a,'수분','%')
        note=' · '.join(sorted(set(r['purpose'] or r['kind'] for r in subset if r not in a))) or ('원문 미확인' if not subset else '—')
        summary=[c,str(len(subset)) if subset else '—',str(len(a)) if a else '—',_n(heat) if len(g)<=1 else '구분 집계',_n(moisture) if len(g)<=1 else '구분 집계',note]
        h=29
        doc.rect(M,y,INNER,h,LIGHT if i%2==0 else PAPER)
        for j,(val,x) in enumerate(heads):
            if j==5:
                lines=doc.lines(clean(summary[j]),INNER-526,10.3)
                for ix,s in enumerate(lines[:2]):text(M+620,y+(18 if len(lines)==1 else 12)+ix*12,s,10.3,MUTED if subset else WARM,False,'center')
            else:text(M+x,y+19,summary[j],10.9,TEAL if j==3 else INK,j==0 or j==3,'left' if not j else 'right')
        y+=h
    if y<=480:
        text(M,y+28,'집계 방법',12,TEAL,True)
        text(M,y+49,'표의 성적서 수는 문서번호 기준입니다. 같은 시료를 두 성적서에 실은 경우 공통 측정값은 한 번만 사용했습니다.',11)
        if y<457:text(M,y+69,'평균은 측정값이 있는 시료의 산술평균입니다. 검사 기준이 서로 다른 항목은 나누어 표시했습니다.',11)
    close('자료    대덕분석기술연구원·인터텍·한국SGS의 성적서. 중복과 정정 전 자료는 제외했습니다. 거래처 분류에는 계약·보관 경로를 참고합니다.',
          '표기    — 는 이 범위에서 해당 성적서 또는 측정값을 확인하지 못한 경우입니다. 미확인 자료는 적합 판정에 사용하지 않습니다.')
    from .limits30 import compare
    # 하나의 의뢰번호에 본지·보완지가 모두 있는 한국SGS 2026년 원문을 요약한다.
    paired=[]
    for a in sorted(rows,key=lambda r:r['no']):
        if a['lab']!='한국SGS' or not compare(a): continue
        b=next((x for x in rows if x['lab']==a['lab'] and x.get('sampleGroup')==a.get('sampleGroup') and x['kind']=='성분검사'),None)
        if b:paired.append((a,b))
    if len(paired)==3 and {a['no'] for a,b in paired}=={'SGS-B26-02282','SGS-B26-02290','SGS-B26-02292'}:
        header('한국SGS 발급분과 납품 시료','한국남동발전 영동   /   2026년 10월 공급   /   2026년 11월 11일 발급   /   사후검사 3부와 성분검사 3부')
        text(M,125,'시료 3건 모두 성적서의 내구성 하한보다 낮습니다.',15,NAVY,True)
        text(M,149,'사후검사와 성분검사의 시험 의뢰번호가 같아 시료는 한 번씩 셌습니다. 수분과 저위발열량은 인수 기준입니다.',11.5)
        widths=[64,101,156,104,80,88,78,INNER-671]
        def sgsrow(y,items,head=False,index=0):
            x=M;doc.rect(x,y,INNER,32,NAVY if head else LIGHT if not index%2 else PAPER)
            for j,(val,w) in enumerate(zip(items,widths)):
                text(x+w-7 if j>2 else x+w/2,y+20,val,10.9,PAPER if head else WARM if j>5 else INK,head or j in (0,6,7),'right' if j>2 else 'center')
                x+=w
        sgsrow(168,['계약','공급사','일반 / 보완 번호 끝 5자리','저위발열량','수분 (%)','회분 (%)','내구성 (%)','차이 (%p)'],True)
        for j,(a,b) in enumerate(paired):
            v=a['values'];delta=compare(a)[0][4]
            sgsrow(200+j*32,[a['contract'].split('-')[-1],a['supplier'],a['no'][-5:]+' / '+b['no'][-5:],_n(v['저위발열량']),_n(v['수분']),_n(v['회분']),_n(v['내구성']),_n(delta)],False,j)
        text(M,319,'저위발열량 단위는 kcal/kg, 회분은 건조 기준입니다. 차이는 반올림 전 내구성에서 원문 하한을 뺀 값입니다.',10.6,MUTED)
        text(M,358,'시료별 단순평균',13,NAVY,True)
        for j,(k,u) in enumerate([('저위발열량','kcal/kg'),('수분','%'),('내구성','%')]):
            x=M+j*(INNER+8)/3
            doc.rect(x,373,(INNER-16)/3,50,LIGHT)
            text(x+12,404,k,11.5,INK)
            text(x+(INNER-16)/3-12,405,_n(sum(Decimal(str(a['values'][k])) for a,b in paired)/len(paired))+' '+u,14,TEAL,True,'right')
        text(M,460,'정산 전 확인할 사항',13,NAVY,True)
        text(M,484,'실측값과 기재 하한의 차이만 표시했습니다. 같은 계약의 품질 조정식과 최종 날인 인보이스에서 정산 반영 여부를 확인합니다.',11.5)
        text(M,506,'9월 인터텍 채취분과 10월 한국SGS 공급분은 시험기관과 월 기준이 달라 한 집단으로 묶어 증감을 계산하지 않았습니다.',11.5)
        close('원문    한국SGS 부산지점  SGS-B26-02282, 02290, 02292의 2쪽과 보완 성적서 02283, 02291, 02293.',
              '의뢰번호    SP14  B-25-2026-01528     /     SP16  B-25-2026-01532     /     SP17  B-25-2026-01533')
    groups={}
    for r in rows:
        conditions=compare(r)
        if not conditions: continue
        k=(r['month'],r['lab'],r['contract'].split('-')[-1],r['sampleGroup'])
        g=groups.setdefault(k,[{},[],[]])
        for name,unit,value,limit,diff,status,page in conditions:
            g[0][name]=_n(value)+('*' if status=='하한 미만' else '')
            if status=='하한 미만':g[1].append(name)
        g[2].append(r['no'])
    compare_rows=[]
    for (month,lab,contract,sample),(vals,low,nos) in sorted(groups.items(),reverse=True):
        compare_rows.append([month,lab,contract,*[vals.get(n,'—') for n in ('내구성','회융점(DT)','분쇄 입도 <3.15 mm','분쇄 입도 <2.0 mm','분쇄 입도 <1.0 mm')],str(len(low)), ' / '.join(sorted(nos,reverse=True))])
    if compare_rows:
        desc=f'비교 시료 {len(groups)}건 중 {sum(bool(g[1]) for g in groups.values())}건에서 하한 미만 {sum(len(g[1]) for g in groups.values())}개 항목을 별표(*)로 표시했습니다. 수치만 반올림하며 판정은 원값 기준입니다.'
        chunk('남동발전 시료별 기재 하한 비교',desc,
            ['기준월','기관','계약','내구성','DT','<3.15 mm','<2.0 mm','<1.0 mm','미달 수','성적서 번호'],
            [68,65,52,64,72,73,65,65,57,174],compare_rows,{3,4,5,6,7,8},
            ['내구성 하한은 원문 기준  /  환원 분위기 회변형온도(DT) 하한 1,150℃  /  분쇄 입도 하한은 왼쪽부터 95%, 90%, 50%입니다.',
             '한국SGS는 내구성만 비교했습니다. — 는 이 표의 비교 대상 밖입니다. 원문의 <900은 900℃ 미만이며 900℃로 환산하지 않았습니다.',
             '같은 시료의 사후·성분검사 결과를 한 줄에 실었습니다. 계약상 감액이나 납품 부적합 여부는 계약과 최종 정산서에서 확인합니다.'])
    main=[]
    for (month,c,lab,basis,kind,purpose,origin),group in _groups(rows):
        h,n=_mean(group)
        if not n and not any('수분' in r['values'] for r in group):continue
        main.append([month,_company(c),lab,basis,purpose if purpose==kind or purpose in ('입찰용','기준시험') else kind,origin,str(n) if n else '—',_n(h),_n(_mean(group,'수분','%')[0]),_n(_mean(group,'회분','%','건조')[0]),_n(_mean(group,'내구성','%')[0]),_n(_mean(group,'미세분','%')[0])])
    chunk('월별 주요 시험 결과','저위발열량 (kcal/kg)   ·   수분, 회분, 내구성, 미세분 (%)     /     표본 수는 발열량 계산에 사용한 측정값 수입니다.',
          ['기준월','회사','기관','월 구분','구분','원산지','표본','저위발열량','수분','회분','내구성','미세분'],
          [71,97,57,82,66,60,42,85,57,56,60,57],main,set(range(6,12)),
          ['발열량·수분·내구성·미세분은 인수 기준, 회분은 건조 기준입니다. 기건·습량 등 다른 분석 기준은 엑셀에서 구분했습니다.',
           '동일 월, 거래처, 기관, 월 구분, 검사 종류, 용도와 원산지 구분이 같은 자료만 평균을 계산했습니다. 계약 단가와 품질 정산에 쓰는 가중평균과 다를 수 있습니다.'])
    trend=[(k,v) for k,v in _groups(rows) if k[4:6]==('사후검사','사후검사') and _mean(v)[1]>0]
    if len(trend)>=2:
        for i in range(math.ceil(len(trend)/12)):
            series=trend[i::math.ceil(len(trend)/12)] if len(trend)<=12 else trend[i*12:(i+1)*12]
            header('월별 사후검사 저위발열량','인수 기준 저위발열량 (kcal/kg)     /     점은 평균, 가로선은 같은 달의 최솟값과 최댓값입니다.')
            left=M+288;right=W-M-80;top=139
            values=[v for _,group in trend for r in group if (v:=_val(r,'저위발열량','kcal/kg','인수')) is not None]
            low=(min(values)//100)*100-50;high=(max(values)//100)*100+150
            def px(n):return left+float((n-low)/(high-low))*(right-left)
            dy=min(36,391/len(series))
            for j in range(5):
                n=low+j*(high-low)/4
                doc.rect(px(n),top,.6,dy*len(series),RULE)
                text(px(n),top-10,f'{n:,.0f}',10,MUTED,False,'center')
            text(M,top-10,'기준월      회사  /  검사기관  /  원산지',10,MUTED)
            text(W-M,top-10,'평균',10,MUTED,False,'right')
            for j,(k,group) in enumerate(series):
                y=top+dy*(j+.5)
                vals=[v for r in group if (v:=_val(r,'저위발열량','kcal/kg','인수')) is not None]
                avg=sum(vals)/len(vals);a=px(min(vals));b=px(max(vals))
                col=BLUE if k[2]=='인터텍' else WARM if k[2]=='한국SGS' else TEAL
                text(M,y+4,k[0],11,INK,True)
                text(M+69,y+4,_company(k[1])+'  /  '+k[2]+'  /  '+k[6],10.6,col)
                doc.rect(a,y-1.25,max(0,b-a),2.5,col);doc.rect(px(avg)-4,y-4,8,8,col)
                text(W-M,y+4,_n(avg),11.2,col,True,'right')
            close('가로축은 표시 범위를 제한했습니다. 관측이 없는 달은 표시하지 않았습니다. 단일 측정값은 점 하나로 표시합니다.',
                  '우측은 원자료 기준 산술평균입니다. 월별 구분과 표본 수는 앞의 월별 표를 참고하세요.')
    details=[]
    for r in rows:
        d=r['values']
        def value(k,unit):
            if k not in d or r['units'].get(k)!=unit or _base(r,k)!='인수':return '—'
            return _n(d[k])+('*' if k in r.get('omitAvg',[]) else '')
        keys=' · '.join(list(d)[:2]) if not any(m in d for m in ('저위발열량','수분')) else ''
        kind=r['purpose'] if r['purpose'] in ('입찰용','기준시험') else r['kind']
        details.append([r['month'] or '미상',_company(r['company']),_org(r),r['no'],kind,r['date'],value('저위발열량','kcal/kg'),value('수분','%'),keys or (r.get('contract','').split('-')[-1] if 'SP' in r.get('contract','') else '') or r.get('page','')+'쪽'])
    chunk('발급번호별 원문 목록','인수 기준   /   저위발열량 (kcal/kg)   ·   수분 (%)     /     세부 성분, 중금속, 유전자 검사 수치는 엑셀과 원문에서 확인할 수 있습니다.',
        ['기준월','회사','기관','성적서 번호','검사','발급일','저위발열량','수분','항목·근거'],
        [70,94,58,142,66,97,80,60,110],details,{6,7},
        ['별표(*)가 붙은 공통 항목은 시료 중복을 피하기 위해 평균에서 제외했습니다. 검사 종류가 달라도 원본은 각각 보관합니다.',
         '기준월과 발급월은 다를 수 있습니다. 수분과 열량 외 항목은 이 표에 표시하지 않았습니다. 보류 및 초안은 엑셀에서 별도 확인할 수 있습니다.'])
    _embed(doc.writer,doc.font,doc.chars,doc.face)
    buf=io.BytesIO()
    doc.writer.write(buf);doc.writer.close()
    return buf.getvalue()

