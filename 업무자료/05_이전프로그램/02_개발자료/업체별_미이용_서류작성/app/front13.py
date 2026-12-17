
"""Read only the printed boxes of the current collection form and survey."""
from decimal import Decimal
import re


def monthly_date(value):
    pattern=r'(20\d{2})\s*년\s*(\d{1,2})\s*월\s*일'
    m=re.fullmatch(pattern,str(value or '').strip())
    if m and 1<=int(m[2])<=12:
        return f'{m[1]}년 {int(m[2])}월    일'
    return ''


def front_footer(front,survey,data):
    # Printed form text remains present independently of the boxes selected above.
    front.put('F35','허가(변경허가)를 신청합니다.')
    front.put('F36','변경신고 합니다.')
    if not data.get('surveyDate') and (partial:=monthly_date(data.get('surveyDateText'))):
        survey.put('A32',partial)
    if data.get('surveyLicense'):
        survey.put('J34','( 자격번호 : '+str(data['surveyLicense']).strip()+' )')


def qty(value):
    value=str(value).strip().replace(',','')
    return Decimal(value) if re.fullmatch(r'\d+(?:\.\d+)?',value) else None


def read_page(record):
    from extract import flat, norm, parcel_anchor, dates
    lines=[ln.strip() for ln in norm(record.get('text','')).splitlines() if ln.strip()]
    if not lines:return []
    head=flat(''.join(lines[:8]))
    front=('미이용산림바이오매스수집' in head and '허가신청서' in head and '변경신고서' in head)
    survey='미이용산림바이오매스수집예정수량조사서' in head
    if not (front or survey):return []
    line_text=lambda low,high:flat(''.join(lines[low:high])).lower()
    out=[]
    def offer(key,value,raw):
        if value is not None and value!='':
            out.append(dict(key=key,value=str(value),location=record.get('loc','본문'),role='수집 신청서' if front else '수집예정수량조사서',
                            ocr=bool(record.get('ocr')),excerpt=raw[:240]))
    table_fields=('collectAreaM2','plannedVolume','plannedTotalSource','plannedCon','plannedBroad')
    for i,line in enumerate(lines):
        compact=flat(line)
        parts=[p.strip() for p in line.split('\t') if p.strip()]
        window=line_text(max(0,i-10),i)
        if front and parts and flat(parts[0]) in ('미이용산림','미이용','바이오매스'):parts=parts[1:]
        if survey and parts and flat(parts[0]) in ('계','합계'):parts=parts[1:]
        values=[qty(s) for s in parts]
        # Five explicit numeric columns under the m²/m³/t, total/conifer/broadleaf
        # headings. A page number, a harvesting subtotal or an adjacent parcel cannot match.
        header=(('수집예정수량' in window or '수집량' in window or survey) and
                '재적(m3)' in window and ('중량(톤)' in window or '중량(t)' in window) and
                '합계침엽수활엽수' in window)
        if survey and not header:
            section=line_text(max(0,i-23),i)
            header='수집면적(m2)' in section and '재적(m3)' in section and '합계침엽수활엽수' in section
        if len(values)==5 and all(v is not None for v in values) and header and (front or flat(line).startswith(('계','합계'))):
            for key,value in zip(table_fields,values):
                offer(key,format(value,'f'),'수집 예정수량 인쇄행 · '+line)
        if front:
            m=re.search(r'수\s*집\s*기\s*간\s+(.+)$',line)
            if m and re.search(r'20\d{2}',m[1]):
                period=m[1].strip();offer('planPeriodText',period,line)
                period_dates=dates(period)
                if len(period_dates)==2:
                    offer('planFrom',period_dates[0],line);offer('planTo',period_dates[1],line)
                elif len(period_dates)==1 and re.search(r'(승인|허가)일(?:로)?부터|까지$',flat(period)):
                    offer('planTo',period_dates[0],line)
            if compact=='별도수집' and i+2<len(lines) and flat(lines[i+2]) in ('또는변경사유','또는변경사유:'):
                reason=lines[i+1]
                if len(reason)<110 and not re.search(r'서명|\d{6}[- ]?\d{7}',reason):
                    offer('changeReason',reason,reason)
        if survey:
            if part_date:=monthly_date(line):
                if any(flat(v).startswith('작성자:') for v in lines[i+1:i+5]):
                    offer('surveyDateText',part_date,line)
            if re.fullmatch(r'산림\s*(경영|공학|복지)\s*기술자\s*기술\s*(특급|고급|중급|초급)',line):
                offer('surveyorGrade',line,line)
            author=re.fullmatch(r'작\s*성\s*자\s*[:：]\s*([가-힣](?:\s*[가-힣]){1,3})',line)
            if author:offer('surveyor',author[1],line)
            license=re.fullmatch(r'\(?자격번호[:：]([A-Za-z\d-]{5,32})\)?',compact)
            if license:offer('surveyLicense',license[1],line)
            if len(parts)==10 and parcel_anchor(parts[0]) and parts[1] in ('임','임야') and len(values)==10:
                for k,pos in [('treeCount',7),('standingVolume',9),('meanDbh',4),('meanHeight',5)]:
                    if values[pos] is not None:offer(k,format(values[pos],'f'),line)
                offer('site',parts[0],line);offer('landType',parts[1],line)
                offer('treeAge',parts[3],line)
                if values[2] is not None:offer('harvestAreaM2',format(values[2]*10000,'f'),line)
    return out


def survey_snapshot(records):
    """Keep numeric source precision, display labels and author block for one verified worksheet."""
    from extract import flat
    grouped={}
    for row in records:
        if row.get('cells') and row.get('sheet'):
            cells,formats=grouped.setdefault(row['sheet'],({},{}))
            cells.update(row['cells']);cells.update(row.get('raw_numbers',{}));formats.update(row.get('number_formats',{}))
    blocks=[]
    for sheet,(cells,formats) in grouped.items():
        if not (flat(cells.get('A2','')).endswith('수집예정수량조사서') and
                flat(cells.get('B9',''))=='소재지' and flat(cells.get('O24',''))=='합계' and
                flat(cells.get('B31','')) in ('계','합계') and flat(cells.get('C20','')) in ('계','합계')):continue
        snapshot={}
        for addr in ('V12','E31','J31','O31','R31','U31','K17','K20'):
            n=qty(cells.get(addr,''))
            if n is not None:snapshot[addr]=format(n,'.15g')
        if snapshot:blocks.append(snapshot)
    return blocks if len(blocks)==1 else []


def source_precision(front,survey,data):
    if data.get('_collectionQtyConflict'):return
    snapshots=data.get('originalSurveyNumbers') or []
    if len(snapshots)!=1:return
    values=snapshots[0]
    def compatible(key,addr):
        if key in (data.get('_held') or []):return None
        source=qty(values.get(addr,''));accepted=qty(data.get(key,''))
        if source is None or accepted is None:return None
        if source==accepted:return source
        # Only the same source value rounded to the form's printed precision.
        from decimal import ROUND_HALF_UP
        quantum=Decimal(1).scaleb(accepted.as_tuple().exponent)
        if source.quantize(quantum,rounding=ROUND_HALF_UP)==accepted:return source
        return None
    for survey_addr,front_addr,key in [('E31','D29','collectAreaM2'),('J31','E29','plannedVolume'),
             ('O31','H29','plannedTotalSource'),('R31','J29','plannedCon'),('U31','L29','plannedBroad')]:
        if (raw:=compatible(key,survey_addr)) is not None:
            survey.put(survey_addr,raw)
            ref='미이용예정수량조사서!'+survey_addr
            front.formula(front_addr,f'IF({ref}="","",{ref})',raw)
    if (raw:=compatible('standingVolume','V12')) is not None:
        survey.put('V12',raw)
        if (area:=qty(data.get('harvestAreaM2',''))) and area>0:
            survey.formula('U12','IF(OR(H12="",H12=0,V12=""),"",V12/H12)',raw/(area/10000))
    for addr in ('K17','K20'):
        if addr=='K17' and len(data.get('surveyHarvestRows') or [])!=1:continue
        if (raw:=compatible('harvestVolume',addr)) is not None:survey.put(addr,raw)


def same_printed_plan(job, keys):
    """Independently printed two-decimal subtotals can differ by 0.01 t when added."""
    if set(keys)!={'plannedCon','plannedBroad','plannedTotalSource'}:return False
    sites={}
    for key in keys:
        for c in job.fields.get(key,{}).get('choices',[]):
            if c.get('ocr') or c.get('review') or not c.get('excerpt','').startswith('수집 예정수량 인쇄행 · '):continue
            v=qty(c['value'])
            if v is None:continue
            sites.setdefault((c['id'],c['loc'],c['excerpt']),{})[key]=v
    for row in sites.values():
        if set(row)!=set(keys):continue
        if any(n.as_tuple().exponent!=-2 for n in row.values()):continue
        if abs(row['plannedCon']+row['plannedBroad']-row['plannedTotalSource'])<=Decimal('0.01'):return True
    return False
