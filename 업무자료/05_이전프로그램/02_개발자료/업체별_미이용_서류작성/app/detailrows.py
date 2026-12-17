"""Extract detail tables only where the sheet labels establish their meaning and units."""
import re
import unicodedata
from collections import defaultdict
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP

def norm(v):
    return re.sub(r'[\s()（）\[\]·ㆍ_\-]+','',unicodedata.normalize('NFKC',str(v)).lower())

def vals(row):
    return {re.sub(r'\d+$','',cell):str(value).strip() for cell,value in row.get('cells',{}).items()}

def quantity(s):
    raw=str('' if s is None else s).strip().replace(',','')
    if not re.fullmatch(r'\d+(?:\.\d+)?',raw):return None
    d=Decimal(raw)
    return int(d) if d==int(d) else float(d)

def printed_number(raw,fmt):
    """Apply an explicit fixed-point Excel format. Callers retain the raw value in the trace."""
    value=quantity(raw)
    if value is None:return None,''
    # Neither "_" (width padding) nor "*" (repeat the next character) changes
    # numeric precision. The company survey uses both in its accounting format.
    mask=re.sub(r'[_*].','',str(fmt or '').split(';')[0]).strip()
    m=re.fullmatch(r'(?:#,##)?0(?:\.(0+))?',mask)
    if not m:return value,str(raw)
    digits=len(m[1] or '')
    dec=Decimal(str(raw).replace(',',''))
    shown=dec.quantize(Decimal(1).scaleb(-digits),rounding=ROUND_HALF_UP)
    return quantity(format(shown,'f')),format(shown,'f')

SPEC={'species':['수종','수종명'],'areaM2':['수집면적㎡','수집면적m2'],'volume':['수집예정재적㎥','미이용재적㎥','수집재적㎥','재적㎥'],'coniferT':['침엽수톤','침엽톤','침엽수t'],'broadleafT':['활엽수톤','활엽톤','활엽수t'],'totalT':['합계톤','미이용중량톤','수집예정량톤','총중량톤'],'mainKg':['주산물중량kg','주산물kg'],'mainM3':['주산물재적㎥','주산물㎥'],'byKg':['부산물중량kg','부산물kg'],'byM3':['부산물재적㎥','부산물㎥']}
PLOT={'code':['소반','소반코드','표준지번호'],'species':['수종','수종명'],'dbhCm':['흉고직경cm','가슴높이지름cm'],'heightM':['수고m','나무높이m'],'count':['본수본','본수'],'site':['소재지','임산물소재지','지번'],'areaM2':['대상면적㎡','벌채면적㎡','소반면적㎡'],'sampleAreaM2':['표준지면적㎡','조사면적㎡'],'date':['조사일','조사일자']}
def _flat_tables(records):
    sheets=defaultdict(list)
    for r in records:
        if r.get('cells'):sheets[r.get('sheet','')].append(r)
    output={'speciesRows':[],'plots':[]};trace=[];warnings=[]
    for sheet,items in sheets.items():
        cfg={};typ='';plots={}
        for r in items:
            v=vals(r);heads={a:norm(b) for a,b in v.items()}
            new=False
            for kind,d,minimum in [('plots',PLOT,{'code','species','dbhCm','heightM','count'}),('speciesRows',SPEC,{'species'})]:
                cols={key:col for key,aliases in d.items() for col,c in heads.items() if c in {norm(i) for i in aliases}}
                if minimum<=cols.keys() and (kind=='plots' or any(k in cols for k in ['coniferT','broadleafT','mainKg','byKg','totalT'])):
                    cfg=cols;typ=kind;new=True;break
            if new:continue
            if not cfg:continue
            b={k:v.get(col,'') for k,col in cfg.items()}
            if not b.get('species') or re.search('소계|합계|총계|계$|^단위',b['species']):continue
            if any(c in b['species'] for c in '\\/:') or len(b['species'])>24:continue
            numeric={k:quantity(val) for k,val in b.items() if k not in {'species','code','site','date'} and val}
            if not numeric or None in numeric.values():continue
            if typ=='speciesRows':
                output[typ].append({'species':b['species'],**numeric})
            else:
                if not b['code'] or not {'dbhCm','heightM','count'}<=numeric.keys():continue
                plot=plots.setdefault(b['code'],{'code':b['code'],'trees':[]})
                for k in ['site','date']:
                    if b.get(k):plot[k]=b[k]
                for k in ['areaM2','sampleAreaM2']:
                    if k in numeric:plot[k]=numeric[k]
                plot['trees'].append({k:val for k,val in {'species':b['species'],**numeric}.items() if k in ['species','dbhCm','heightM','count']})
            trace.append({'type':typ,'loc':r.get('loc',''),'excerpt':str(b)[:230]})
        output['plots'].extend(plots.values())
    if len(output['speciesRows'])>6:warnings.append('수종 조사행이 기본 양식의 6행을 넘습니다. 추가 수종은 별지에 표시합니다.')
    return output,trace,warnings

def _sheets(records):
    tables=defaultdict(dict)
    for row in records:
        if row.get('cells') and not row.get('ocr'):
            tables[row['sheet']][int(row['row'])]=vals(row)
    return tables


def _code(value):
    s=re.sub(r'\s','',str(value or ''))
    return s if re.fullmatch(r'\d+(?:-\d+){2,3}',s) else ''


def _plot_pages(records):
    plots={};trace=[];bad=set();warnings=[]
    for row in records:
        t=row.get('text','')
        if row.get('sheet') or row.get('ocr') or '수종별벌채예정수량조사결과서' not in re.sub(r'\s','',t):
            continue
        code=re.search(r'임\s*소\s*반\s*:[ \t]*([0-9][0-9 \-]*[0-9])(?=\s*(?:작\s*업|\t|\n))',t)
        site=re.search(r'임야소재지\s*:\s*(.+?)(?:\t|조사년월일|\n)',t)
        sp=re.search(r'(?:^|\n)수\s*종\s*:\s*([가-힣A-Za-z]{1,20})',t)
        area=re.search(r'사\s*업\s*면\s*적\s*:\s*([\d,.]+)\s*ha',t,re.I)
        sample=re.search(r'조\s*사\s*면\s*적\s*:\s*([\d,.]+)\s*ha',t,re.I)
        date=re.search(r'조사년월일\s*:\s*(\d{4})년\s*(\d+)월\s*(\d+)일',t)
        if not (code and site and sp and area and sample and date): continue
        # Some field sheets print two pairs side by side. Preserve both pairs as printed.
        key=re.sub(r'[ ]+',' ',re.sub(r' *- *','-',code[1].strip()))
        if not re.fullmatch(r'\d+(?:[- ]\d+){2,3}',key):continue
        sizes=[quantity(m[1]) for m in (area,sample)]
        if not all(sizes):bad.add(key);continue
        size,ssize=(float(Decimal(str(q))*10000) for q in sizes)
        species=sp[1];trees=[];reported=None
        for line in t.splitlines():
            cells=line.split()
            if cells[:1]==['계'] and len(cells)>=3:reported=quantity(cells[1])
            if len(cells)!=9:continue
            nums=[quantity(i) for i in cells]
            if None in nums:continue
            dbh,height,n,stem,total=nums[:5]
            if n<=0 or int(n)!=n or min(dbh,height,stem)<=0:continue
            trees.append(dict(species=species,dbhCm=dbh,heightM=height,count=n,unitM3=stem))
        if not trees or reported!=sum(a['count'] for a in trees):
            bad.add(key);continue
        data={'code':key,'sourceKind':'실측결과서','site':site[1].strip(),'areaM2':size,'sampleAreaM2':ssize,'date':f'{date[1]}-{int(date[2]):02}-{int(date[3]):02}'}
        old=plots.setdefault(key,{**data,'trees':[]})
        if any(old[k]!=v for k,v in data.items()) or any(a['species']==species for a in old['trees']):
            bad.add(key);continue
        old['trees']+=trees
        trace.append({'type':'plots','loc':row['loc'],'excerpt':f'{key} · {data["site"]} · {species} {len(trees)}경급 {reported}본 · 표준지 {ssize:g}㎡ · 사업면적 {size:g}㎡'})
    if bad:
        warnings.append('수종·소반·본수 합계 또는 조사면적이 서로 달라 세부 수량표 묶음 전체를 보류했습니다. '+', '.join(sorted(bad)))
        return [],trace,warnings
    return list(plots.values()),trace,warnings


def _plot_workbook(tables):
    plots=[];trace=[];warnings=[]
    survey=tables.get('미이용예정수량조사서',{})
    sites={}
    if norm(survey.get(9,{}).get('B',''))=='소재지' and norm(survey.get(9,{}).get('H',''))=='면적ha' and norm(survey.get(11,{}).get('V',''))=='전체':
        for n,v in sorted(survey.items()):
            if n<12:continue
            if norm(v.get('B','')) in ('계','합계','총계'):break
            code=_code(v.get('F'));site=' '.join(v.get('B','').split());a=quantity(v.get('H'))
            if code and site and a:
                sites[code]=None if code in sites else (site,float(Decimal(str(a))*10000),n)
    for sheet,rs in tables.items():
        head=rs.get(2,{})
        new=[norm(head.get(c,'')) for c in 'EFGH']==['수종','흉고','수고','본수']
        old=[norm(head.get(c,'')) for c in 'BGHI']==['수종','흉고','수고','본수']
        title=rs.get(1,{}).get('E' if new else 'A','')
        if not (new or old) or '미이용산림바이오매스수량표' not in norm(title):
            continue
        group=r'\d+(?:[ -]+\d+){2,3}'
        named=re.fullmatch(r'수량표(?:\s*\((.*?)\))?',sheet)
        numeric=re.fullmatch(group+r'(?:\s*[,·]\s*'+group+r')*',sheet)
        if not named and not numeric:
            continue
        # A plain "수량표" is a valid case sheet. A suffix "(2)" is the Excel
        # tab's ordinal, not a subcompartment number.
        in_title=re.search(r'\(\s*('+group+r')\s*\)',title)
        code=(in_title[1] if in_title else sheet if numeric else
              named[1] if named and named[1] and re.fullmatch(group,named[1]) else '')
        species_col='E' if new else 'B'
        geometry='FGH' if new else 'GHI'
        units='IKMNQ' if new else 'JLNOS'
        stored='JLOPRSTUVW' if new else 'KMQRTUVWXY'
        align='ABCD' if new else 'CECF'
        heads=[i for i,z in rs.items() if '수량요약표' in norm(z.get('E',''))]
        if not heads:
            heads=[i for i,z in rs.items() if norm(z.get('E' if new else 'B','')).rstrip(':：')=='전체면적']
        if len(heads)!=1:continue
        stop=heads[0]; trees=[];total=None;err=False
        for n,z in sorted(rs.items()):
            if not 4<=n<stop:continue
            sp=z.get(species_col,'').strip()
            dbh,height,count=[quantity(z.get(k)) for k in geometry]
            if norm(sp) in ('합계','계','총계') or norm(z.get('A','')) in ('계','합계','총계') or (not sp and dbh is None and height is None and count is not None):
                total=count;continue
            if not sp and not any(v is not None for v in (dbh,height,count)):continue
            if not sp or not all((dbh,height,count)) or int(count)!=count or not re.fullmatch(r'[가-힣a-zA-Z]{1,25}',sp):
                err=True;continue
            x=dict(species=sp,dbhCm=dbh,heightM=height,count=count,sourceRow=n)
            for col,key in zip(units,('unitM3','unitKg','branch','leaf','yieldPct')):
                v=quantity(z.get(col))
                if v is not None:x[key]=v
            x['results']={dest:quantity(z[col]) for dest,col in zip('JLOPRSTUVW',stored) if quantity(z.get(col)) is not None}
            x['speciesLookups']={dest:z[col] for dest,col in zip('ABCD',align) if z.get(col)}
            trees.append(x)
        if not trees:
            continue
        if err or (total is not None and total!=sum(t['count'] for t in trees)):
            warnings.append(f'{sheet}: 수종·측정행과 합계 본수를 대조할 수 없어 해당 수량표를 보류했습니다.');continue
        plot={'code':code,'sourceKind':'현장수량표','sourceSheet':sheet,'trees':trees,'legacyPlot':old}
        for z in rs.values():
            label=norm(z.get('E' if new else 'B','')).rstrip(':：')
            if label in ('전체면적','표준지면적'):
                area=quantity(z.get('G')) if 'G' in z else quantity(z.get('F'))
                if area:plot['areaM2' if label=='전체면적' else 'sampleAreaM2']=float(Decimal(str(area))*(10000 if label=='전체면적' else 1))
        source_site=next((z.get('D') for z in tables.get('허가신청서',{}).values() if norm(z.get('B',''))=='임산물소재지' and z.get('D')),'')
        if source_site:plot['workbookSite']=source_site
        site_ref=sites.get(code)
        if site_ref and site_ref[1]==plot.get('areaM2'):
            plot['workbookSite']=site_ref[0]
            trace.append({'type':'plots','loc':f'미이용예정수량조사서!B{site_ref[2]}:H{site_ref[2]}','excerpt':f'소반 {code} 및 면적 일치. 조사서 소재지 {site_ref[0]}'})
        if new:
            plot['summaryCache']={f'{c}{n}':quantity(rs.get(stop+n,{}).get(c)) for n in range(2,10) for c in 'GK' if quantity(rs.get(stop+n,{}).get(c)) is not None}
            plot['speciesCache']={rs[rr]['H']:{c:quantity(rs[rr].get(c)) for c in 'IJKLMNOPQRST' if quantity(rs[rr].get(c)) is not None}
                                  for rr in range(stop+14,stop+20) if re.fullmatch('[가-힣a-zA-Z]{1,25}',rs.get(rr,{}).get('H',''))}
        else:
            plot['summaryCache']={f'{c}{n+2}':quantity(rs.get(stop+n,{}).get(src))
                for n in range(8) for c,src in [('G','G'),('K','Q')] if (c=='G' or n>=2) and quantity(rs.get(stop+n,{}).get(src)) is not None}
            plot['summaryCache']={**{k:v for k,v in plot['summaryCache'].items() if k.startswith('G')},
                                 **{f'K{n}':quantity(rs.get(stop+n,{}).get('Q')) for n in range(2,8) if quantity(rs.get(stop+n,{}).get('Q')) is not None}}
        plots.append(plot);trace.append({'type':'plots','loc':f'{sheet}!{species_col}4:{"W" if new else "Y"}{stop-1}','excerpt':f'{code or sheet} · 현재 첨부 측정 {len(trees)}행, {sum(t["count"] for t in trees)}본. 수종·단재적·단목중량·계수·조재율·수식 저장값 대조.'})
    return plots,trace,warnings


def _species_summary(tables):
    rs=tables.get('집계표',{})
    if not rs:return [],[]
    h=rs.get(10,{});units=rs.get(11,{})
    if not all(k in norm(h.get(c,'')) for c,k in [('C','수종'),('L','전체주산물'),('N','전체부산물')]):return [],[]
    if [norm(units.get(c,'')) for c in 'LMNO']!=['kg','m3','kg','m3']:return [],[]
    result=[];trace=[]
    fields={'D':'mainObservedKg','E':'mainObservedM3','F':'byObservedKg','G':'byObservedM3','H':'mainHaKg','I':'mainHaM3','J':'byHaKg','K':'byHaM3','L':'mainKg','M':'mainM3','N':'byKg','O':'byM3'}
    for row,v in sorted(rs.items()):
        if row<12:continue
        if norm(v.get('C','')) in ('계','합계','총계'):break
        species=v.get('C','')
        if species in ('','0','0.0'):continue
        if not re.fullmatch('[가-힣A-Za-z]{1,22}',species):return [],[]
        payload={key:quantity(v.get(col)) for col,key in fields.items()}
        if any(payload[k] is None for k in ['mainKg','mainM3','byKg','byM3']):return [],[]
        result.append(dict(species=species,sourceSheet='집계표',sourceRow=row,**{k:u for k,u in payload.items() if u is not None}))
        trace.append({'type':'speciesRows','loc':f'집계표!C{row}:O{row}','excerpt':f'{species} · 전체 주산물 {payload["mainM3"]}㎥ · 전체 부산물 {payload["byM3"]}㎥. 수집 대상은 허가 범위로 결정.'})
    return result,trace


def _survey_species(tables):
    rows=tables.get('미이용예정수량조사서',{})
    heads=[n for n,v in rows.items() if norm(v.get('B',''))=='수종' and norm(v.get('E',''))=='수집면적m2' and norm(v.get('J',''))=='수집량']
    if len(heads)!=1:return [],[]
    n=heads[0];u=rows.get(n+1,{});labels=rows.get(n+2,{})
    if norm(u.get('J',''))!='재적m3' or norm(u.get('O',''))!='중량톤' or [norm(labels.get(c,'')) for c in 'ORU']!=['합계','침엽수','활엽수']:return [],[]
    out=[];tr=[]
    keys={'E':'areaM2','J':'volume','O':'totalT','R':'coniferT','U':'broadleafT'}
    for i in sorted(k for k in rows if k>=n+3):
        v=rows.get(i,{});sp=v.get('B','').strip()
        if norm(sp) in ('계','합계','총계'):
            if not out:return [],[]
            for c,k in keys.items():
                reported=quantity(v.get(c))
                if reported is None:continue
                numbers=[Decimal(str(r[k])) for r in out if r.get(k) is not None]
                if not numbers or abs(sum(numbers)-Decimal(str(reported)))>Decimal('0.000001'):return [],[]
            return out,tr
        values={k:quantity(v.get(c)) for c,k in keys.items()}
        if sp in ('','0','0.0') and not any(values.values()):continue
        if not re.fullmatch(r'[가-힣A-Za-z]{1,24}',sp) or values['totalT'] is None:return [],[]
        out.append({'species':sp,'sourceRow':i,'sourceSheet':'미이용예정수량조사서',**{k:f for k,f in values.items() if f is not None}})
        tr.append({'type':'surveySpeciesRows','loc':f'미이용예정수량조사서!B{i}:U{i}','excerpt':f'{sp} 예정재적 {values["volume"]}㎥ / 예정중량 {values["totalT"]}톤 (저장값)'})
    return [],[]


def collect_candidates(records):
    candidates=[]
    def emit(k,v,loc,note,review=False):
        if v is not None and v!='':
            candidates.append(dict(key=k,value=v,location=loc,excerpt=note,role='수집신청·조사 원문',review=review))
    for rr in records:
        t=rr.get('text','');h=re.sub(r'\s','',t)
        if rr.get('sheet') or rr.get('ocr'):continue
        if '벌채대상지일반현황' in h and '임소반' in h and 'ha당전체ha당전체' in h:
            m=re.search(r'(?m)^\s*계\s+([\d,.]+)\s+([\d,]+)\s+([\d,.]+)\s*$',t)
            if m:
                emit('harvestAreaM2',float(Decimal(m[1].replace(',',''))*10000),rr['loc'],'벌채대상지 일반현황 합계행 · 면적(ha) × 10,000')
                emit('treeCount',quantity(m[2]),rr['loc'],'벌채대상지 일반현황 합계행 · 전체본수')
                emit('standingVolume',quantity(m[3]),rr['loc'],'벌채대상지 일반현황 합계행 · 전체 재적(㎥)')
        elif '벌채예정수량' in h and '소반계' in h and '잔존본수' in h and '벌채량' in h:
            m=re.search(r'(?m)^\s*계\s+([\d,.]+)\s+([\d,]+)\s+([\d,.]+)\s+[\d,.]+\s+[\d,.]+\s+[\d,.]+\s+[\d,.]+\s*$',t)
            if m:
                emit('treeCount',quantity(m[2]),rr['loc'],'벌채예정수량 소반별 명세 합계 · 일괄 보정 금지')
                emit('harvestVolume',quantity(m[3]),rr['loc'],'벌채예정수량 명세 합계행 · 벌채재적(㎥)')
    tabs=_sheets(records)
    rs=tabs.get('허가신청서',{})
    if (norm(rs.get(24,{}).get('B',''))=='벌채면적m2' and '본수' in norm(rs.get(24,{}).get('G','')) and norm(rs.get(28,{}).get('H',''))=='합계'
        and '재적' in norm(rs.get(27,{}).get('E','')) and '중량톤' in norm(rs.get(27,{}).get('H',''))):
        for row,col,k,desc in [(24,'D','harvestAreaM2','벌채면적'),(24,'J','treeCount','전체본수'),(29,'D','collectAreaM2','수집면적'),(29,'E','plannedVolume','수집예정 재적(㎥)'),(29,'H','plannedTotalSource','수집예정 중량(톤)'),(29,'J','plannedCon','수집예정 침엽수(톤)'),(29,'L','plannedBroad','수집예정 활엽수(톤)')]:
            rec=next((r for r in records if r.get('sheet')=='허가신청서' and r.get('row')==row),{})
            cell=f'{col}{row}'
            raw=rec.get('raw_numbers',{}).get(cell,rs.get(row,{}).get(col))
            value,display=printed_number(raw,rec.get('number_formats',{}).get(cell))
            if value is not None:emit(k,value,'허가신청서!'+cell,f'{desc} · 저장값 {raw} / 서식 표시 {display}')
    return candidates

def structured(records):
    output,trace,warnings=_flat_tables(records)
    tabs=_sheets(records)
    plots,ptr,pwarn=_plot_workbook(tabs) if tabs else _plot_pages(records)
    if plots:
        if output['plots'] and output['plots']!=plots:
            warnings.append('측정표 유형 사이에 상세행 차이가 있어 소반별 입력을 보류했습니다.');output['plots']=[]
        else:output['plots']=plots
    if pwarn and not plots:output['plots']=[]
    species,strace=_species_summary(tabs)
    if species:
        if output['speciesRows'] and output['speciesRows']!=species:
            warnings.append('수종별 상세표와 집계표를 함께 확인하세요. 자동 병합을 보류했습니다.');output['speciesRows']=[]
        else:output['speciesRows']=species
    survey,survey_trace=_survey_species(tabs)
    if survey:output['surveySpeciesRows']=survey
    survey_table=tabs.get('미이용예정수량조사서',{})
    ranges=[i for i,r in survey_table.items() if norm(r.get('B',''))=='벌채종' and norm(r.get('H',''))=='벌채량' and norm(r.get('N',''))=='수집량']
    if len(ranges)==1:
        start=ranges[0]+3;harvest=[]
        for n in range(start,start+6):
            r=survey_table.get(n,{})
            if norm(r.get('C','')) in ('계','합계','총계'):
                if harvest:
                    output['surveyHarvestRows']=harvest
                    output['surveyHarvestTotals']=[{c:quantity(r[c]) for c in ('E','H','K','N','P','R','T','U','V') if quantity(r.get(c)) is not None}]
                    survey_trace.append({'type':'벌채예정수량','loc':f'미이용예정수량조사서!B{start}:V{n}','excerpt':'대상지별 벌채·수집·잔존 수량과 합계행 원문. 수집예정 중량 항목과 구분.'})
                break
            if r.get('C') and quantity(r.get('E')) is not None:
                harvest.append({c:(r[c] if c in ('B','C') else quantity(r[c])) for c in ('B','C','E','H','K','N','P','R','T','U','V') if r.get(c) is not None})
    return output,trace+ptr+strace+survey_trace,warnings+pwarn

def merge_plots(groups):
    """Match the field sheets before combining PDF observations with case-workbook measurements."""
    if not groups or any(not g for g in groups):return []
    rank=lambda g:(g[0].get('sourceKind')=='현장수량표',len(str(g[0].get('code',''))))
    ordered=sorted(groups,key=rank,reverse=True)
    result=deepcopy(ordered[0])
    if any(p.get('sourceKind') not in ('실측결과서','현장수량표') for g in ordered for p in g):return []
    def equivalent_code(first,second):
        a,b=re.findall(r'\d+',first),re.findall(r'\d+',second)
        return a==b or (len(a)==4 and a[-1]=='0' and b==a[:-1]) or (len(b)==4 and b[-1]=='0' and a==b[:-1])
    def same_site(first,second):
        a,b=[re.sub(r'(?<=\d)임$','',' '.join(s.split())).split() for s in (first,second)]
        return a==b or (min(len(a),len(b))>=4 and (a[-len(b):]==b or b[-len(a):]==a))
    for group in ordered[1:]:
        if len(group)!=len(result):return []
        used=set()
        for plot in result:
            def eligible(p):
                if plot['code'] and p['code']:
                    # A case workbook can label a combined collection area by several codes.
                    # Do not misread its second code as another set of measured trees.
                    if equivalent_code(plot['code'],p['code']):return True
                if p.get('sourceKind')=='실측결과서' and plot.get('sourceKind')=='현장수량표':
                    return (not plot['code'] or ',' in plot['code']) and len(plot.get('trees',[]))==len(p.get('trees',[])) and all(
                        all(tree.get(k) is not None and tree[k]==raw.get(k) for k in ('dbhCm','heightM','count','unitM3'))
                        for tree,raw in zip(plot['trees'],p['trees']))
                return False
            matches=[(i,p) for i,p in enumerate(group) if eligible(p)]
            if len(matches)!=1 or matches[0][0] in used:return []
            idx,other=matches[0];used.add(idx)
            if any(plot.get(k) is None or plot[k]!=other.get(k) for k in ('areaM2','sampleAreaM2')):return []
            sites=[p[k] for p in (plot,other) for k in ('site','workbookSite') if p.get(k)]
            if sites and not all(same_site(sites[0],s) for s in sites[1:]):return []
            if not plot['code'] and other.get('code'):plot['code']=other['code']
            if other.get('workbookSite'):plot.setdefault('workbookSite',other['workbookSite'])
            for k in ('site','date'):
                if other.get(k):
                    if plot.get(k) and plot[k]!=other[k]:return []
                    plot[k]=other[k]
            if len(plot['trees'])!=len(other['trees']):return []
            for tree,src in zip(plot['trees'],other['trees']):
                if any(tree.get(k) is None or tree[k]!=src.get(k) for k in ('dbhCm','heightM','count','unitM3')):return []
                if src['species']!=tree['species']:
                    # A field record may only say 소나무. The more precise species name is
                    # taken literally from the paired current-case workbook, never inferred from location.
                    if not (other['sourceKind']=='실측결과서' and plot['sourceKind']=='현장수량표'
                            and tree['species'] in {'소나무':('강원지방소나무','중부지방소나무'),'리기다':('리기다소나무',)}.get(src['species'],())):return []
                    tree['surveySpecies']=src['species']
                for k in ('unitKg','branch','leaf','yieldPct'):
                    if k in src:
                        if k in tree and src[k]!=tree[k]:return []
                        tree[k]=src[k]
    return result


