"""Initial values for the sample's editable equations, from this application's observations."""
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
from pathlib import Path
import json
import re

def decimal(value):
    return Decimal(str(value)) if value is not None and value!='' else None

def source_number(worksheet, addr, value, calculated):
    """A different documented calculation stays the source figure when the sample cannot reproduce it."""
    if value is None:return
    from collectfill import Sheet, X
    v=decimal(value);cell=worksheet.cell(addr)
    if calculated is None or abs(v-calculated) > max(Decimal('0.00000002'),abs(v)*Decimal('0.000000001')):
        Sheet.put(worksheet,addr,v)
    elif cell.find(X+'f') is not None:
        node=cell.find(X+'v')
        if node is None:
            from lxml import etree
            node=etree.SubElement(cell,X+'v')
        node.text=format(v,'f')
    else:
        Sheet.put(worksheet,addr,v)

def finish_plot(sheet, plot, heading, ref):
    """Cache printed results. Never populate a plot that has no current measurements."""
    from collectfill import Sheet, X
    observations=plot.get('trees',[])
    if not observations:return
    total_row=heading-2
    kinds=list(dict.fromkeys(r['species'] for r in observations))
    rows=[]
    for idx,raw in enumerate(observations,4):
        d={c:decimal(raw.get(k)) for c,k in [('F','dbhCm'),('G','heightM'),('H','count'),('I','unitM3'),('K','unitKg'),('M','branch'),('N','leaf'),('Q','yieldPct')]}
        labels=raw.get('speciesLookups',{})
        for col,val in labels.items():
            if col in 'ABCD' and val:Sheet.put(sheet,col+str(idx),str(val))
        # Template-local reference tables are permitted for exactly labelled species. An
        # ambiguous "소나무" remains generic and does not receive another pine's coefficients.
        species={'리기다':'리기다소나무'}.get(raw['species'],raw['species'])
        maps=ref.get('names',{}).get(species,{})
        for column, key in [('A','volume'),('B','yield'),('C','conversion'),('D','densityType')]:
            if column not in labels and maps.get(key):
                Sheet.put(sheet,column+str(idx),maps[key])
        if d['I'] is None and maps.get('volume') and d['F'] is not None and d['G'] is not None:
            stock=ref['sheets'].get(maps['volume'])
            if stock and d['F']==int(d['F']) and d['G']==int(d['G']) and 6<=d['F']<=130 and 3<=d['G']<=100:
                from openpyxl.utils import get_column_letter
                addr=get_column_letter(int(d['F'])-4)+str(int(d['G']))
                raw_vol=stock.value(addr)
                if raw_vol:d['I']=decimal(raw_vol);source_number(sheet,'I'+str(idx),d['I'],d['I'])
        density=maps.get('density')
        if d['I'] is not None and density is not None:
            expected=d['I']*density*1000
            if d['K'] is None or (not plot.get('legacyPlot') and abs(d['K']-expected)<Decimal('0.00000001')):
                d['K']=expected
                Sheet.formula(sheet,'K'+str(idx),f'IF(ISNUMBER(I{idx}),I{idx}*{density}*1000,"")',expected)
        coeff_species=labels.get('C') or maps.get('conversion') or (species if species in ref['branches'] else None)
        coefficients=ref['branches'].get(coeff_species)
        if coefficients:
            for col,val in zip('MN',coefficients):
                if d[col] is None and val is not None:
                    d[col]=val;Sheet.put(sheet,col+str(idx),val)
        yieldkey=labels.get('B') or maps.get('yield')
        rate=ref['yield'].get((yieldkey,d['F']))
        if d['Q'] is None and rate is not None:d['Q']=rate;Sheet.put(sheet,'Q'+str(idx),rate)
        def calc(col,deps,fn):
            vals=[d[k] for k in deps];d[col]=fn(*vals) if None not in vals else None
        def round4(x):return x.quantize(Decimal('0.0001'),rounding=ROUND_HALF_UP)
        calc('J','HI',lambda n,v:n*v)
        calc('L','HK',lambda n,v:n*v)
        calc('O','LMN',lambda a,b,c:round4(a*(b+c)))
        calc('P','JMN',lambda a,b,c:round4(a*(b+c)))
        calc('R','LQ',lambda a,b:a*(1-b/100))
        calc('S','JQ',lambda a,b:a*(1-b/100))
        if plot.get('legacyPlot'):
            for c,expr in [('T',f'L{idx}*Q{idx}%'),('U',f'J{idx}*Q{idx}%'),('V',f'O{idx}+R{idx}'),('W',f'P{idx}+S{idx}')]:
                deps={'T':'LQ','U':'JQ','V':'OR','W':'PS'}[c]
                fields=','.join(k+str(idx) for k in deps)
                Sheet.formula(sheet,c+str(idx),f'IF(COUNT({fields})=2,{expr},"")')
            calc('T','LQ',lambda a,b:a*b/100);calc('U','JQ',lambda a,b:a*b/100)
            calc('V','OR',lambda a,b:a+b);calc('W','PS',lambda a,b:a+b)
        else:
            calc('T','FLR',lambda f,l,r:l-r if f>10 else Decimal(0))
            calc('U','FJS',lambda f,j,s:j-s if f>10 else Decimal(0))
            calc('V','FLOR',lambda f,l,o,r:l+o if f<=10 else o+r)
            calc('W','FJPS',lambda f,j,p,s:j+p if f<=10 else p+s)
        for c in 'JLOPRSTUVW':
            origin=raw.get('results',{}).get(c)
            source_number(sheet,c+str(idx),origin if origin is not None else d[c],d[c])
            if origin is not None:d[c]=decimal(origin)
        rows.append(d)
    totals={}
    for c in 'HJLOPRSTUVW':
        values=[r[c] for r in rows]
        if None not in values:
            totals[c]=sum(values);source_number(sheet,c+str(total_row),totals[c],totals[c])
    area=decimal(plot.get('areaM2'));sample=decimal(plot.get('sampleAreaM2'))
    original=plot.get('summaryCache',{})
    live={}
    if sample is not None and sample>0 and area is not None and area>0:
        for n,k in [(2,'J'),(3,'H'),(4,'U'),(5,'T'),(6,'W'),(7,'V')]:
            if k not in totals:continue
            live['K'+str(n)]=totals[k]*area/sample
            live['G'+str(n+2)]=totals[k]*10000/sample
        # Carry the workbook's original rounding for the summary (which differs
        # among the three registered forms). Cache a result only for a live formula.
        for key in set(live)|set(original):
            col=key[0];off=int(key[1:])
            if col=='G' and off<4:continue
            coord=col+str(heading+off);value=live.get(key)
            formula=sheet.cell(coord).findtext(X+'f','')
            precision=re.search(r'ROUND\([^()]*,(\d+)\)',formula,re.I)
            if value is not None and precision:
                value=value.quantize(Decimal(1).scaleb(-int(precision[1])),rounding=ROUND_HALF_UP)
            source_number(sheet,coord,original.get(key,value),value)
    category_totals={}
    for i,kind in enumerate(kinds[:6],heading+14):
        source=plot.get('speciesCache',{}).get(kind,{})
        group=[r for obs,r in zip(observations,rows) if obs['species']==kind]
        values={}
        for c,src in zip('IJKL','TUVW'):
            if all(r[src] is not None for r in group):
                values[c]=sum(r[src] for r in group)
                # An unresolved different species should not suppress this species' sum.
                if src not in totals:
                    addr=c+str(i);key=f'H{i}'
                    end=total_row-1
                    cond=f'COUNTIF(E4:E{end},{key})=SUMPRODUCT(--(E4:E{end}={key}),--ISNUMBER({src}4:{src}{end}))'
                    Sheet.formula(sheet,addr,f'IF(AND({key}<>"",{cond}),SUMIF(E4:E{end},{key},{src}4:{src}{end}),"")',values[c])
        if sample and area:
            for c,k in zip('MNOPQRST','IJKLIJKL'):
                if k in values:values[c]=values[k]*(area if c in 'QRST' else 10000)/sample
        for c in 'IJKLMNOPQRST':
            v=source.get(c,values.get(c));source_number(sheet,c+str(i),v,values.get(c))
            if v is not None:category_totals.setdefault(c,[]).append(decimal(v))
    for c,vs in category_totals.items():
        if len(vs)==len(kinds):source_number(sheet,c+str(heading+20),sum(vs),sum(vs))

@lru_cache(maxsize=1)
def _sample_mappings():
    source=json.loads(Path(__file__).with_name('species_lookup13.json').read_text('utf-8'))
    return {key:dict(volume=vol, **{'yield':rate}, conversion=branch,
                     densityType=group, density=Decimal(density))
            for key,vol,rate,branch,group,density in source['rows']}


def reference_tables(sheets):
    names={};branches={};rates={}
    table=sheets['적용수종']
    for n in table.rows:
        k=table.value('A'+str(n));typ=table.value('C'+str(n))
        if k and typ in ('침','활'):
            names[k]=dict(type=typ,volume=table.value('B'+str(n)))
        ky=table.value('H'+str(n))
        if ky in names:names[ky]['yield']=table.value('I'+str(n))
    # All three selected masters use the same six-column table for row lookups.
    # The digest-verified table contains method parameters only. No case quantities are included.
    for species,verified in _sample_mappings().items():
        if verified['volume'] in sheets:
            names.setdefault(species,{}).update(verified)
    table=sheets['전환계수']
    for n in table.rows:
        k=table.value('A'+str(n))
        if k in names:branches[k]=tuple(decimal(table.value(c+str(n))) for c in 'BC')
    table=sheets['조재율표']
    for n in table.rows:
        size=table.value('A'+str(n))
        if not re.fullmatch(r'\d+(\.\d+)?',size):continue
        for c in 'BCDEFG':
            k=table.value(c+'2');val=table.value(c+str(n))
            if k and re.fullmatch(r'\d+(\.\d+)?',val):rates[k,decimal(size)]=decimal(val)
    return {'names':names,'branches':branches,'yield':rates,'sheets':sheets}
