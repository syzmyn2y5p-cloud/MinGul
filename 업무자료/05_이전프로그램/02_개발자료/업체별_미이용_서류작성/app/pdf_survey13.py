
"""Read the visible columns of a submitted quantity survey from its native PDF text."""
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import re

from front13 import qty


def numeric_row(row):
    return [qty(segment[2]) for segment in row]


def aligned(row,anchors):
    values={}
    for left,right,value in row:
        n=qty(value)
        if n is None:continue
        key,gap=min(((k,abs(end-right)) for k,end in anchors.items()),key=lambda item:item[1])
        if gap>17 or key in values:return None
        values[key]=format(n,'f')
    return values


def details(records):
    from extract import flat
    results={};locations={}
    for rec in records:
        layout=rec.get('positionedLines') or []
        head=flat(rec.get('text','')[:330])
        if rec.get('ocr') or '미이용산림바이오매스수집예정수량조사서' not in head:continue
        fields={}
        for i,row in enumerate(layout):
            if not row or flat(row[0][2]) not in ('계','합계'):continue
            amounts=numeric_row(row[1:])
            if len(row)==6 and all(v is not None for v in amounts):
                section=next((n for n in range(i-1,-1,-1) if '침엽수활엽수' in flat(''.join(t for _,_,t in layout[n]))),None)
                if section is None:continue
                keys=('areaM2','volume','totalT','coniferT','broadleafT')
                anchors={k:part[1] for k,part in zip(keys,row[1:])}
                entries=[];standalone=[]
                for parts in layout[section+1:i]:
                    if len(parts)==1 and qty(parts[0][2]) is not None and abs(parts[0][1]-anchors['areaM2'])<=12:
                        standalone.append(qty(parts[0][2]));continue
                    if len(parts)<3 or not re.fullmatch(r'[가-힣A-Za-z()\s·]{2,32}',parts[0][2].strip()):continue
                    if parts[0][1]>=anchors['areaM2']-10:continue
                    parsed=aligned(parts[1:],anchors)
                    if parsed and {'volume','totalT'}<=set(parsed):entries.append(dict(species=parts[0][2].strip(),**parsed))
                if entries and len(standalone)==1 and standalone[0]==amounts[0] and not any('areaM2' in e for e in entries):
                    entries[0]['areaM2']=format(standalone[0],'f')
                if entries and len(entries)<=6:
                    fields['surveySpeciesRows']=entries
            if len(row)==10 and all(n is not None for n in amounts[:5]):
                # Confirm the dedicated felling-table units. Dashes remain unfilled, not manufactured zeroes.
                heads=flat(''.join(t for parts in layout[max(0,i-20):i] for _,_,t in parts))
                if not all(k in heads for k in ('벌채량','수집량','잔존본수','잔존재적')):continue
                labels=('E','H','K','N','P','R','T','U','V')
                anchors={k:p[1] for k,p in zip(labels,row[1:])}
                totals=aligned(row[1:],anchors)
                if not totals or len(totals)<5:continue
                entries=[]
                start=next((j for j in range(i-1,-1,-1) if '잔존본수' in flat(''.join(p[2] for p in layout[j]))),None)
                if start is None:continue
                worktypes={flat(p[2]) for line in layout[start:i] for p in line
                           if flat(p[2]) in ('모두베기','골라베기','솎아베기','모수작업','친환경벌채')}
                for parts in layout[start+1:i]:
                    if len(parts)<6 or not re.fullmatch(r'[가-힣()·\s]{2,22}',parts[0][2]):continue
                    if qty(parts[1][2]) is None:continue
                    values=aligned(parts[1:],anchors)
                    if values and {'E','H','K','N','P'}<=set(values):
                        entry={'C':parts[0][2],**values}
                        if len(worktypes)==1:entry['B']=next(iter(worktypes))
                        entries.append(entry)
                if entries and len(entries)<=3:
                    fields['surveyHarvestRows']=entries
                    fields['surveyHarvestTotals']=[totals]
        if fields:
            if any(k in results and results[k]!=v for k,v in fields.items()):return {},[]
            results.update(fields)
            for key in fields:locations[key]=rec.get('loc','PDF')
    trace=[dict(type=key,loc=locations[key]+' 수집예정수량조사서 인쇄열',excerpt='행 '+str(len(rows))+'개 · 합계행의 열 위치 대조 · 대시는 수치로 변환하지 않음') for key,rows in results.items()]
    return results,trace


def comparable_sources(key,entries):
    if key not in ('surveySpeciesRows','surveyHarvestRows','surveyHarvestTotals'):return None
    workbook=[rows for name,rows in entries if Path(name).suffix.lower() in ('.xlsx','.xlsm','.xls')]
    pdf=[rows for name,rows in entries if Path(name).suffix.lower()=='.pdf']
    if not workbook or not pdf or len(workbook)+len(pdf)!=len(entries):return None
    original=workbook[0]
    if any(rows!=original for rows in workbook[1:]):return None
    for copy in pdf:
        if len(copy)!=len(original):return None
        for printed,raw in zip(copy,original):
            for field,value in printed.items():
                a,b=qty(raw.get(field,'')),qty(value)
                if b is None:
                    if re.sub(r'\s+','',str(raw.get(field,'')))!=re.sub(r'\s+','',str(value)):return None
                elif a is None or a.quantize(Decimal(1).scaleb(b.as_tuple().exponent),rounding=ROUND_HALF_UP)!=b:
                    return None
    return original
