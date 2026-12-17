"""Extract one case/batch's weighed raw material. Never infer the unit from magnitude."""
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from unicodedata import normalize

NUM = r'(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?'
UNIT = r'(?:킬로그램|킬로그람|㎏|kg|ton(?:ne)?s?|톤|t)'
QTY = re.compile(r'^\s*('+NUM+r')\s*('+UNIT+r')?\s*$', re.I)
DAY = re.compile(r'(?<!\d)(20\d{2})\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})(?!\d)')
NET = ('실중량','순중량','정미중량','실계근량','실계근중량','정산중량','실계량','netweight')
GROUP = ('수종','수종구분','수종분류','대분류','중분류','납품품목','품목','품명')
BAD = object()

def norm(v):
    return re.sub(r'\s+', '', normalize('NFKC',str(v or '')).strip().lower())

def day(v):
    t = str(v or '')
    m = DAY.search(t)
    if not m:
        m = re.fullmatch(r'(20\d{2})(\d{2})(\d{2})',t.strip())
    if not m: return None
    try: return date(*[int(s) for s in m.groups()]).isoformat()
    except ValueError: return None

def get_unit(s):
    n=normalize('NFKC',str(s or '')).lower().strip()
    m=re.search(r'(?<![a-z])('+UNIT+r')(?![a-z0-9])',n,re.I)
    if m: return 'kg' if m[1].lower() in ('kg','㎏','킬로그램','킬로그람') else 't'
    return None

def label(v):
    n=norm(v)
    return re.sub(r'(?:\('+UNIT+r'\)|\['+UNIT+r'\]|/'+UNIT+r'|(?:톤|㎏|kg)$)', '',n,flags=re.I).strip('()[]')

def real(v,unit=None):
    """Return a tonne value or BAD for an ambiguous/malformed cell."""
    s=normalize('NFKC',str(v if v is not None else '')).strip()
    m=QTY.fullmatch(s)
    if not m:return BAD
    direct=get_unit(m[2]) if m[2] else None
    if direct and unit and direct!=unit:return BAD
    u=direct or unit
    if not u:return BAD
    try:
        q=Decimal(m[1].replace(',','')); return q/(1000 if u=='kg' else 1)
    except InvalidOperation:return BAD

def fmt(q):
    return format(q,'f').rstrip('0').rstrip('.') if '.' in format(q,'f') else format(q,'f')

def kind(v):
    t=norm(v)
    c='침엽' in t; b='활엽' in t
    return ('c' if c else 'b') if c!=b else None

def sheetrows(recs):
    groups=defaultdict(list)
    for rr in recs:
        if not rr.get('sheet') or not rr.get('row'):continue
        txt=rr.get('text','')
        parts=txt.split('\t')
        if 'cells' in rr and isinstance(rr['cells'],dict) and rr['cells']:
            cells={}
            for addr,val in rr['cells'].items():
                m=re.fullmatch(r'([A-Za-z]+)\d+',str(addr))
                if not m:continue
                ix=0
                for ch in m[1].upper():ix=ix*26+ord(ch)-64
                if 0<ix<=16384:cells[ix-1]=str(val if val is not None else '').strip()
            if cells:parts=[cells.get(ix,'') for ix in range(max(cells)+1)]
        if any(norm(v) for v in parts):groups[rr['sheet']].append((int(rr['row']),parts))
    return groups

def at(vals,k):
    return vals[k] if k is not None and k<len(vals) else ''

def header(vals):
    out={}
    for i,x in enumerate(vals):
        v=label(x)
        if v in ('계량일자','계근일','계근일자','계량일','계측일자','계측일','계근일시','계량일시','입고일자','반입일자','입고일','반입일','날짜','일자'):out['date']=i
        elif v in ('침엽','침엽수','침엽수량','침엽수중량','침엽수실중량'):out['c']=i
        elif v in ('활엽','활엽수','활엽수량','활엽수중량','활엽수실중량'):out['b']=i
        elif v in NET or (v in ('계근중량','중량','계근량','계량중량','합계') and get_unit(x)):out['net']=i
        elif v in ('계근번호','계량번호','계량증명번호','계측번호','계근표번호','전표번호','계근증번호'):out['id']=i
        elif v in ('단위','중량단위'):out['unit']=i
        elif v in ('소재지','임산물소재지','사업지','현장','현장명','산지'):out['site']=i
        elif v in ('차량번호','차번','차량등록번호'):out['vehicle']=i
        elif v in ('공급자','납품업체','공급업체','납품업체명','공급자업체명','납품처명'):out['supplier']=i
        elif v in ('총중량','총중','계근총중량','grossweight'):out['gross']=i
        elif v in ('공차중량','공차','차중량','tareweight'):out['tare']=i
        elif v in ('1차중량','1차계근량'):out['firstWeight']=i
        elif v in ('2차중량','2차계근량'):out['secondWeight']=i
        elif v in ('1차시간','1차시각','입차시간'):out['firstTime']=i
        elif v in ('2차시간','2차시각','출차시간'):out['secondTime']=i
        elif v in GROUP:out.setdefault('sp',[]).append(i)
    if 'net' in out or 'c' in out or 'b' in out:return out

def uni_text(vals):
    # Units in a later summary or a gross-weight column must never spill into row details.
    joins=' '.join(vals)
    if m:=re.fullmatch(r'\s*[\[(]?\s*(?:중량\s*)?단\s*위\s*[:：=]\s*('+UNIT+r')\s*[\])]?\s*',joins,re.I):return get_unit(m[1])
    return None

def table(sheet,rows):
    data=[];issues=[];head=None;units={};decl=None;keys=set()
    for row,vals in rows:
        standalone=uni_text(vals)
        if standalone:decl=standalone;continue
        h=header(vals)
        if h and ('date' in h or 'id' in h or 'c' in h and 'b' in h):
            head=h;units={k:get_unit(vals[h[k]]) for k in ('c','b','net','gross','tare','firstWeight','secondWeight') if k in h}; continue
        if not head:continue
        txt=' '.join(vals)
        # Skip totals, captions and separators rather than counting them as deliveries.
        if any(re.fullmatch(r'(?:(?:차수별|현장별|월별|전체|계량내역|미이용)?(?:합계|소계|총계|누계)|계)',norm(v)) for v in vals):
            continue
        raw_date=at(vals,head.get('date')); d=day(raw_date); ident=at(vals,head.get('id')).strip()
        if ident in ('-', '—'):ident=''
        if raw_date and not d and ident:
            issues.append(f'{sheet} {row}행의 계근일자를 읽을 수 없습니다.'); continue
        if not (d or ident):
            qty_cells=[at(vals,head.get(k)) for k in ('net','c','b') if k in head]
            if any(QTY.fullmatch(x) for x in qty_cells) and 'date' in head and not any(norm(v).startswith(('총차량','합계','총계','소계','누계','수집기간')) for v in vals):
                issues.append(f'{sheet} {row}행에서 중량은 있으나 계근일 또는 전표번호를 읽을 수 없습니다.')
            continue
        lineunit=get_unit(at(vals,head.get('unit'))) or decl
        def read(k):
            if k not in head or not at(vals,head[k]).strip():return None
            return real(at(vals,head[k]),units.get(k) or lineunit)
        c,b,net=(read(k) for k in ('c','b','net'))
        if any(v is BAD for v in (c,b,net)):
            issues.append(f'{sheet} {row}행의 중량 숫자 또는 단위(kg·톤)를 확인하세요.');continue
        tagset={x for i in head.get('sp',[]) for x in [kind(at(vals,i))] if x}
        group=tagset.pop() if len(tagset)==1 else None
        if c is not None and b is not None:
            if net is not None and net!=c+b:issues.append(f'{sheet} {row}행 실중량과 침·활엽수 합계가 다릅니다.');continue
            net=c+b
        if net is None and c is None and b is None:
            issues.append(f'{sheet} {row}행에 일자 또는 전표번호는 있으나 확인 가능한 중량이 없습니다.');continue
        if net is None:
            issues.append(f'{sheet} {row}행에서 전체 중량을 확정할 수 없습니다. 해당 없는 수종은 숫자 0으로 구분하세요.');continue
        if c is not None and c>net or b is not None and b>net:
            issues.append(f'{sheet} {row}행에서 수종별 중량이 실중량을 초과합니다.');continue
        if c is None and b is None and group in ('c','b'):
            c,b=(net,Decimal(0)) if group=='c' else (Decimal(0),net)
        content=tuple(norm(v) for v in vals)
        site=at(vals,head.get('site'))
        new={'date':d,'id':ident,'net':net,'c':c,'b':b,'row':row,'site':site.strip(),'signature':content,'source':sheet}
        for key in ('vehicle','supplier','firstTime','secondTime'):
            txt=at(vals,head.get(key)).strip()
            if txt:new[key]=txt
        for key in ('gross','tare','firstWeight','secondWeight'):
            val=read(key)
            if val is not None and val is not BAD:new[key+'Kg']=fmt(val*1000)
        data.append(new)
    return data,issues

def candidates(items):
    if not items:return [],[]
    seen={};unique=[];issues=[];repeated=0
    for r in items:
        key=('receipt',r['date'],r['id']) if r['id'] else ('row',r['signature'])
        old=seen.get(key)
        if old:
            if not r['id']:
                issues.append('전표번호 없이 내용이 완전히 같은 계근 행이 있습니다. 중복 여부를 확인하세요.');continue
            if any(old.get(k)!=r.get(k) for k in ('net','c','b','site','vehicle','supplier','firstTime','secondTime','grossKg','tareKg','firstWeightKg','secondWeightKg')):
                issues.append('동일 일자·전표번호에 다른 중량 또는 현장이 있습니다. 원전표를 확인하세요.');continue
            repeated+=1;continue
        seen[key]=r;unique.append(r)
    sites={norm(r['site']) for r in unique if r['site']}
    if len(sites)>1:issues.append('계근자료에 현장이 둘 이상 있습니다. 현장·차수별 자료로 나누어 확인하세요.')
    if issues:return [],list(dict.fromkeys(issues))
    parts=defaultdict(list)
    for x in unique:parts[x['source']].append(x['row'])
    loc=' / '.join(f'{s} {min(ids)}~{max(ids)}행' if isinstance(ids[0],int) else '·'.join(ids) for s,ids in parts.items())
    n=len(unique);note=f'계근 원자료 {n}건의 실중량 합계(톤)'
    if repeated:note+=' · 동일 일자·전표번호 중복 제외 '+str(repeated)+'건'
    output=[]
    def put(k,v,text):
        output.append({'key':k,'value':v,'location':loc,'excerpt':text,'role':'계근자료'})
    for src,dest in [('net','actualTotalSource'),('c','actualCon'),('b','actualBroad')]:
        if all(r[src] is not None for r in unique):
            value=fmt(sum(r[src] for r in unique));put(dest,value,note+' = '+value)
    ds=[i['date'] for i in unique]
    if all(ds):
        put('actualFrom',min(ds),f'계근 {n}건 중 최초 일자');put('actualTo',max(ds),f'계근 {n}건 중 최종 일자')
    return output,[]

def pdfitems(records):
    items=[];warnings=[]
    for rec in records:
        s=normalize('NFKC',str(rec.get('text','')))
        if not s or rec.get('sheet'):continue
        clean=s.replace('실 중 량','실중량').replace('순 중 량','순중량')
        pat=r'(?:실중량|순중량|정미중량|실계근량|net\s*weight)\s*(?:\(\s*('+UNIT+r')\s*\))?\s*[:：]?\s*('+NUM+r')\s*('+UNIT+r')?'
        matches=list(re.finditer(pat,clean,re.I))
        if len(matches)!=1:
            if len(matches)>1:warnings.append(f"{rec.get('loc','')}에 여러 개의 계근 실중량이 있습니다. 건별 계근표 또는 계근 엑셀로 확인하세요.")
            continue
        m=matches[0];q=real(m[2]+(m[3]or''), get_unit(m[1]))
        if q is BAD:warnings.append(f"{rec.get('loc','')} 실중량 단위를 명시한 원본이 필요합니다.");continue
        md=re.search(r'(?:계근일(?:자|시)?|계량일(?:자|시)?|계측일(?:자|시)?)\s*[:：]?\s*([^\n]{1,30})',clean)
        mid=re.search(r'(?:계근|계량|전표)\s*번\s*호\s*[:：]?\s*([A-Za-z\d][-A-Za-z\d]{1,30})',clean)
        group=re.search(r'(?:수종|품목)\s*[:：]\s*([^\n]{1,25})',clean)
        cat=kind(group[1]) if group else None
        items.append(dict(net=q,id=mid[1] if mid else '',date=day(md[1]) if md else None,site='',c=q if cat=='c' else Decimal(0) if cat=='b' else None,b=q if cat=='b' else Decimal(0) if cat=='c' else None,row=rec.get('loc','PDF'),source='PDF',signature=norm(clean)))
    return items,warnings

def stated_summary(sheet,rows):
    """Only accept an explicit unit-bearing total from a distinctly headed summary."""
    current=False;found={};locs={}
    names={'실중량합계':'net','순중량합계':'net','총실중량':'net','총순중량':'net','총계':'net','합계':'net','침엽수':'c','활엽수':'b'}
    for row,vals in rows:
        if any(norm(v) in ('계량내역합계','계근내역합계','계근실적합계','계근집계','계량집계','계측합계') for v in vals):
            current=True
        if not current:continue
        for i,x in enumerate(vals):
            k=names.get(label(x))
            if not k:continue
            # Require an immediately adjoining amount cell. Do not consume another label's quantity.
            if i+1>=len(vals):continue
            unit=get_unit(x)
            if i+2<len(vals) and re.fullmatch(UNIT,normalize('NFKC',str(vals[i+2])).strip(),re.I):unit=get_unit(vals[i+2])
            q=real(vals[i+1],unit)
            if q is BAD:continue
            if k in found and found[k]!=q:return [],['계량내역 합계표 안에 서로 다른 합계가 있습니다.']
            found[k]=q;locs[k]=row
    if 'net' not in found:return [],[]
    if 'c' in found and 'b' in found and found['net']!=found['c']+found['b']:return [],['계량내역 합계표의 총계와 침엽수·활엽수 합계가 다릅니다.']
    if any(found[k]>found['net'] for k in ('c','b') if k in found):return [],['계량내역 합계표의 수종별 수량이 총계보다 큽니다.']
    return [{'key':{'net':'actualTotalSource','c':'actualCon','b':'actualBroad'}[k],'value':fmt(v),'location':f'{sheet} {locs[k]}행','excerpt':f'계량내역 합계표의 명시 중량 {fmt(v)}톤 (계근행 검산 전)','role':'계근자료'} for k,v in found.items()],[]

CAS_HEADER = ('계량일자', '작업코드', '차량번호', '1차시간', '2차시간',
              '1차중량', '2차중량', '감량', '실중량', '소재지', '납품업체',
              '대분류', '중분류', '납품품목')
CAS_SUM = re.compile(r'=(?:SUM\((J\d+:J\d+)\)|SUBTOTAL\((?:9|109),(J\d+:J\d+)\))', re.I)


def cas_header(values):
    # "0건" is a title in these files, not an authoritative number of deliveries.
    return (len(values) >= 15 and re.fullmatch(r'[\d,]+건', norm(values[0]))
            and tuple(norm(value) for value in values[1:15]) == CAS_HEADER
            and not any(label(v) in ('단위', '중량단위') for v in values[15:]))


def cas_kg(value):
    token = normalize('NFKC', str(value or '')).strip().replace('−', '-')
    if not re.fullmatch(r'[+-]?' + NUM, token):
        return None
    return Decimal(token.replace(',', ''))


def cas_records(records):
    """Identify the exact Eco raw-material export and check every movement.

    Its kilogram convention is independently documented in the Hakseon-ri
    internal measurement summaries (kg subtotal divided by 1,000 for tonnes).
    A near-matching sheet with unknown units never inherits this profile.
    """
    sheets = sheetrows(records)
    matched = [(sheet, row) for sheet, rows in sheets.items() for row, values in rows if cas_header(values)]
    if not matched:
        return None
    if len(matched) != 1:
        return [], ['같은 파일에 사내 계량 원본 표가 여러 개 있습니다. 현장·차수별 표를 확인하세요.']
    sheet, heading = matched[0]
    for name, rows in sheets.items():
        if name != sheet and any(header(values) or any(norm(value) == '계량내역합계' for value in values) for _, values in rows):
            return [], ['사내 원본과 별도 계량표가 한 파일에 있습니다. 적용할 표를 확인하세요.']
    locations = {rec['row']: rec for rec in records if rec.get('sheet') == sheet and rec.get('row')}
    movements, issues, summaries = [], [], []
    seen = set()
    for number, values in sheets[sheet]:
        if (unit := uni_text(values)) and unit != 'kg':
            return [], [f'{sheet} {number}행의 표시 단위가 사내 계량 원본 kg 단위와 다릅니다.']
        if number <= heading or uni_text(values):
            continue
        field = lambda index: at(values, index).strip()
        when = day(field(1))
        if not when:
            amount = cas_kg(field(9))
            if field(1) or any(field(i) for i in (2, 3, 4, 5, 6, 7, 8, 10, 11)):
                # A labelled final row may carry its label in any of these columns.
                if amount is None or not any(norm(v) in ('합계', '총계', '실중량합계', '전체합계') for v in values):
                    issues.append(f'{sheet} {number}행이 온전한 계량일자·운행행인지 확인하세요.')
                    continue
            if field(9):
                cell = 'J' + str(number)
                formula = str(locations.get(number, {}).get('formula_sources', {}).get(cell, ''))
                label_found = any(norm(v) in ('합계', '총계', '실중량합계', '전체합계') for v in values)
                summaries.append((number, amount, formula, label_found))
            continue
        first, second, loss, kg = (cas_kg(field(k)) for k in (6, 7, 8, 9))
        if None in (first, second, loss, kg) or min(first, second, loss) < 0:
            issues.append(f'{sheet} {number}행의 1·2차중량, 감량, 실중량(kg)을 확인하세요.')
            continue
        if first - second - loss != kg:
            issues.append(f'{sheet} {number}행에서 1차중량−2차중량−감량과 실중량이 다릅니다. 원전표를 확인하세요.')
            continue
        returned = '반품' in norm(field(14))
        if (kg < 0) != returned:
            issues.append(f'{sheet} {number}행은 실중량 부호와 품목의 반품 표기가 맞지 않습니다.')
            continue
        if any(not field(i) for i in (3, 4, 5, 10, 11)):
            issues.append(f'{sheet} {number}행의 소재지·납품업체·차량·입출차 시간이 누락됐습니다.')
            continue
        identity = (when, norm(field(3)), norm(field(4)), norm(field(5)))
        if identity in seen:
            issues.append(f'{sheet} {number}행에 같은 일자·차량·입출차 시간의 운행이 중복됩니다.')
            continue
        seen.add(identity)
        net = kg / 1000
        # The raw "가지목"/"잡목칩" codes are products and do not identify conifer/broadleaf.
        kinds = {group for i in (12, 13, 14) if (group := kind(field(i)))}
        category = next(iter(kinds)) if len(kinds) == 1 else None
        c = net if category == 'c' else Decimal(0) if category == 'b' else None
        b = net if category == 'b' else Decimal(0) if category == 'c' else None
        movements.append(dict(date=when, id='', net=net, c=c, b=b, row=number, site=field(10),
                              supplier=field(11), vehicle=field(3), firstTime=field(4), secondTime=field(5),
                              firstWeightKg=fmt(first), secondWeightKg=fmt(second), deductKg=fmt(loss),
                              workCode=field(2), major=field(12), middle=field(13), product=field(14),
                              source=sheet, signature=identity, cas=True))
    if len({norm(r['site']) for r in movements}) > 1 or len({norm(r['supplier']) for r in movements}) > 1:
        issues.append('계량 원본에 소재지 또는 납품업체가 둘 이상입니다. 현장·업체별로 확인하세요.')
    if movements:
        total = sum(row['net'] for row in movements) * 1000
        span = f"J{movements[0]['row']}:J{movements[-1]['row']}"
        for n, amount, formula, labelled in summaries:
            compact = re.sub(r'[\s$]', '', formula)
            match = CAS_SUM.fullmatch(compact)
            matches_span = bool(match and (match[1] or match[2]).upper() == span)
            if n <= movements[-1]['row'] or amount != total or not (matches_span or labelled and not formula):
                issues.append(f'{sheet} J{n}의 무일자 중량을 거래행 또는 전체 합계로 확인할 수 없습니다. 원본을 확인하세요.')
    elif not issues:
        issues.append('사내 계량 원본에서 계량 운행행을 확인할 수 없습니다.')
    return movements, issues


def cas_totals(items, issues):
    if issues:
        return [], list(dict.fromkeys(issues))
    choices, problems = candidates(items)
    if problems:
        return [], problems
    refunds = [r for r in items if r['net'] < 0]
    basis = '사내 원료 계량 원본 15열 일치 · 실중량 kg ÷ 1,000 · 감량 반영값'
    if not refunds:
        for c in choices:
            c['excerpt'] += ' · ' + basis
        return choices, []
    incoming = sum(r['net'] for r in items if r['net'] > 0)
    returned = sum(r['net'] for r in refunds)
    total = incoming + returned
    rows = ', '.join(str(r['row']) for r in refunds[:10])
    msg = f"반품 {len(refunds)}행({refunds[0]['source']} {rows}행). 입고 {fmt(incoming)}톤, 반품 {fmt(returned)}톤, 계량 순합계 {fmt(total)}톤. 이번 차수의 인정 범위와 수집기간을 확인하세요."
    # Return dates need not define the legal collection period. Do not insert those dates or trips.
    choices = [c for c in choices if c['key'] == 'actualTotalSource' and total >= 0]
    for c in choices:
        c.update(review=True, excerpt=msg + ' · ' + basis)
    return choices, [msg]



def weigh(records):
    company = cas_records(records)
    if company is not None:
        return cas_totals(*company)
    groups=sheetrows(records);out=[];warnings=[]
    for name,rows in groups.items():
        items,issues=table(name,rows)
        if issues:
            warnings.append(f'{name} 계근 합계 보류. '+issues[0]+(f' 외 {len(issues)-1}행.' if len(issues)>1 else ''));continue
        values,issues=candidates(items)
        summary,secondary=stated_summary(name,rows)
        if issues or secondary:
            warnings+=issues+secondary;continue
        if values and summary:
            primary={v['key']:v['value'] for v in values}
            if any(v['key'] in primary and primary[v['key']]!=v['value'] for v in summary):
                warnings.append(f'{name}의 계근 원행 합계와 표에 기재된 합계가 다릅니다.');continue
        out.extend(values or summary)
    if not groups:
        items,issues=pdfitems(records)
        if issues:return [],list(dict.fromkeys(issues))
        out,warnings=candidates(items)
    return out,warnings

def weigh_rows(records):
    """Traceable net weights for one coherent attachment, in original row order.

    Numeric fields have explicit units and decimal strings. A declared 1차/2차
    weight is kept distinct from 총중량/공차중량.
    """
    groups=sheetrows(records);all_rows=[]
    company = cas_records(records)
    if company is not None:
        all_rows, issues = company
        if issues or any(r['net'] < 0 for r in all_rows):
            return []
    elif groups:
        for sheet,rows in groups.items():
            scanned,issues=table(sheet,rows)
            if issues:return []
            _,summary_problems=stated_summary(sheet,rows)
            if summary_problems:return []
            if scanned:
                verified,problems=weigh([r for r in records if r.get('sheet')==sheet])
                if not verified or problems:return []
            all_rows.extend(scanned)
    else:
        all_rows,issues=pdfitems(records)
        if issues:return []
    _,problems=candidates(all_rows)
    if problems:return []
    seen=set(); result=[]
    for r in all_rows:
        if r['id']:
            unique=(r['date'],r['id'])
            if unique in seen:continue
            seen.add(unique)
        row=r['row']
        out={'netT':fmt(r['net']),'netKg':fmt(r['net']*1000),'location':f"{r['source']}!{row}행" if isinstance(row,int) else row}
        if r['date']:out['date']=r['date']
        for k,target in [('id','weighNo'),('c','coniferT'),('b','broadleafT'),('site','site'),('supplier','supplier'),('vehicle','vehicle'),('grossKg','grossKg'),('tareKg','tareKg'),('firstWeightKg','firstWeightKg'),('secondWeightKg','secondWeightKg'),('firstTime','firstTime'),('secondTime','secondTime'),('workCode','workCode'),('deductKg','deductKg'),('major','major'),('middle','middle'),('product','product')]:
            val=r.get(k)
            if isinstance(val,Decimal):out[target]=fmt(val)
            elif val is not None and str(val).strip():out[target]=str(val)
        result.append(out)
    return result

