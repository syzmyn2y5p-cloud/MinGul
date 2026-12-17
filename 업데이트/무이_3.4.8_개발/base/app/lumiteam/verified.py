"""통합 업무실의 인용·수치 검사와 엑셀 출력. 원본 문자열은 수식으로 실행하지 않는다."""
import io,re,math,unicodedata
from decimal import Decimal,ROUND_HALF_UP,localcontext
from dataclasses import dataclass

def _quantity(value):
    with localcontext() as ctx:
        ctx.prec=max(28,len(value.as_tuple().digits)+3)
        qty=value.quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)
        return format(qty if qty else abs(qty),',.2f')

# Use display-only rounding, leaving all original lines and arithmetic unchanged.
_MEASURE=re.compile(r'(?<![\d.,A-Za-z])([+\-−]?'+r'(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?)(?=\s*(?:톤|킬로그램|kg|㎏|t|㎥|m³|m3|ha|㎡)(?![a-z0-9/]))',re.I)
def _display(text):
    def render(m):
        raw=m[1].replace(',','').replace('−','-')
        if len(raw)>26:return m[1]
        return ('+' if raw.startswith('+') else '')+_quantity(Decimal(raw))
    return _MEASURE.sub(render,text)

def _column(h,v):
    if re.search(r'\s*[(\[]\s*(?:톤|kg|㎏|t|㎥|m³|m3|ha|㎡)\s*[)\]]$',h,re.I):
        num=_safe_number(v)
        if num is not None:return _quantity(num)
    return _display(v)

def _units(s):
    return set((k.replace(',','').replace('−','-'),u.lower().replace('톤','t').replace(' ',''))
        for k,u in re.findall(r'(?<![\d,.])([+\-−]?\d[\d,]*(?:\.\d+)?)\s*(억원|만원|천원|원\s*/\s*[tT톤]|원|건|개|명|톤|[tT]\b|kg|㎥|㎡|%p?|년|월|일|차|장|회|대)?',s,re.I))

def validate_facts(text, source):
    """원문 밖의 수치 또는 단위가 있으면 요약을 원본과 구분해 표시한다."""
    known=_units(source)|_units(_display(source))
    novel=_units(re.sub(r'(?m)^\s*\d+[.)]\s+','',text))-known
    return sorted(n+u for n,u in novel if u)

_MARK = re.compile(r'^\[(?:시트|페이지|파일)\]\s*(.*)$')
_FILE = re.compile(r'^\[([^\r\n]+\.(?:xls[x]?|docx|pdf|txt|csv|tsv|md))\]$',re.I)
_CELL = re.compile(r'^([A-Z]{1,3})(\d+)(?::[A-Z]{1,3}\d+)?=(.*)$')
_PARTIAL = re.compile(r'\[(?:일부만 표시|입력 일부)\]')
_HEADER = re.compile(r'업체|거래처|공급사|계약자|발주처|수집자|구분|번호|날짜|기간|기준일|납품월|품목|승인량|재적|면적|계측량|수량|물량|중량|단가|금액|판매량|입고량|발급량|계약액|공급가액|인보이스|정산액|세액|수금액|출하량|잔량|상태')
_WARNING = re.compile(r'초과|누락|미확인|불일치|미확정|검산 필요|미연결|확인 필요|잠정|미입금|미수금|증빙 없|판독 불가|미기재|보류|수식 저장값 없음|셀 오류')
_CONTEXT = re.compile(r'^(?:[•·*-]\s*)?(?:자료 기준|기준일|기간|단위|납품월|부가세|부가가치세|적용 기간|조회 기간)')
_SP = re.compile(r'(?<![a-z0-9])SP\s*0*([0-9]{1,3})(?:\s*-\s*0*(\d+))?(?![\d-])',re.I)
_NUMBER = r'(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?'
_TOTAL = re.compile(r'^(?:소계|총계|합계|누계|월계|총합|전체|총액|계|계\s*\(.*\))$')
_QUANT = re.compile(r'^(납품량|수량|물량|계약량|계약수량|계약물량|출하량|입고량|공급량|승인량|재적|면적|계측량|계근량|실중량|실중량계|중량|발급량|출고량|인정량|검수량|지급액|청구액|공급가액|금액|물품대|계약금액|계약액|정산액|수금액|판매량|매출액)[([](원|톤|t|kg|㎏|㎥|㎡|m³|m3|ha)[)\]]$',re.I)
_ENTITY = re.compile(r'업체|거래처|공급사|계약자|발주처|수집자|회사명|계약번호|품목|현장|허가번호|일자|날짜|기간|납품월|기준월|연월|적용월|계측일|상태|부가세')
_COMPANY = re.compile(r'한국남동발전|남동발전|한국남부발전|남부발전|전주원목|이맥스시스템|이맥스파워|에스지씨에너지|SGC에너지|한화에너지|CGN대산전력|강현우드|장원목재|알디엠산업개발|[가-힣A-Za-z]{1,12}(?:목재|임업|산업개발|시스템|에너지)',re.I)


def _norm(s):
    return re.sub(r'\s+|\(주\)|주식회사|㈜','',s).lower().replace('에스지씨','sgc').replace('한국남동발전','남동발전').replace('한국남부발전','남부발전')


@dataclass
class _Line:
    idx:int
    raw:str
    path:str
    ref:str
    fields:tuple=()
    table:int=0
    columns:tuple=()
    context:str=''

    def render(self,focus):
        if not self.fields:
            return _display(self.raw)
        entries=[(h,v) for h,v in self.fields if v or _HEADER.search(h)]
        if focus and any(m in _norm(k) for k,_ in entries for m in focus):
            entries=[(h,v) for h,v in entries if _ENTITY.search(h) or _WARNING.search(v) or not v
                     or any(m in _norm(h) for m in focus)]
        return ' · '.join(f'{h} {_column(h,v) if v else "미기재"}' for h,v in entries)

    def citation(self):
        return ' '.join(v for v in (self.path,self.ref) if v)


def _read_rows(source):
    """Keep the physical source line, sheet and cell references even when blank lines are skipped."""
    file=page=context=''
    titles={}
    table=0
    result=[]
    for i,line in enumerate(source.splitlines(),1):
        text=line.strip()
        if not text or text.startswith(('표시 시트의 셀 원값입니다.','저장된 셀값 기준 ·','[일부만 표시]','[입력 일부]')):
            continue
        doc,mark=_FILE.fullmatch(text),_MARK.fullmatch(text)
        if doc or mark:
            if doc or text.startswith('[파일]'):
                file=(doc or mark)[1]
                page=''
            else:
                page=mark[1]+('쪽' if text.startswith('[페이지]') else '')
            context='';titles={};table=0
            continue
        path=' / '.join(s for s in (file,page) if s)
        parts=[_CELL.fullmatch(a) for a in re.split(r'\s+\|\s+(?=[A-Z]{1,3}\d+(?::[A-Z]{1,3}\d+)?=)',text)]
        if all(parts) and len({x[2] for x in parts})==1:
            cells={c[1]:c[3].strip() for c in parts}
            # 여러 상태를 적은 본문 행이 잔량표 머리글로 오인되지 않도록 수치 셀을 확인한다.
            if (len(cells)>1 and not any(_safe_number(s) is not None for s in cells.values()) and
                (sum(bool(_HEADER.search(val)) and not re.search(r'\d{2}',val) for val in cells.values())>=2
                 or any(_QUANT.fullmatch(re.sub(r'\s+','',val)) for val in cells.values()))):
                titles=cells;table=i
                continue
            start,end=parts[0],parts[-1]
            ref=start[1]+start[2]+(':'+end[1]+end[2] if len(parts)>1 else '')
            cols=list(dict.fromkeys([*titles,*cells]))
            fields=tuple((titles.get(k,k+start[2]),cells.get(k,'')) for k in cols) if titles else ()
            raw=' · '.join(cells.values())
            if not titles and len(cells)==1:
                context=raw[:175]
            result.append(_Line(i,raw,path,ref,fields,table,tuple(cols),context))
        else:
            if _CONTEXT.search(text) and len(text)<150 and not re.search(r'\d\s*원|\d\s*t\b',text):
                context=text
            elif len(text)<82 and re.search('현황|수량표|요약|집계표|보고서',text) and not re.search(r'\d\s*원|\d\s*t\b',text):
                context=text
            result.append(_Line(i,text,path,f'입력 {i}행',context=context))
    return result


def _periods(text):
    # Prevent 2026-09-10 from matching 10월 and 11-12 from becoming 11월.
    result={(int(y) if y else None,int(m)) for y,m in re.findall(
        r'(?<!\d)(?:(20\d\d)\s*년\s*)?(0?[1-9]|1[0-2])\s*월',text)}
    result.update((int(y),int(m)) for y,m in re.findall(
        r'(?<!\d)(20\d\d)\s*[./-]\s*(0?[1-9]|1[0-2])(?!\d)',text))
    return result


def _matching(rows,question):
    """Never let an unrelated row selected by a small model override a specific contract or month."""
    contracts={(int(c),int(s) if s else None) for c,s in _SP.findall(question)}
    periods=_periods(question)
    years=set(re.findall(r'(?<!\d)(20\d{2})\s*년',question))
    period_range=re.search(r'(?<!\d)(0?[1-9]|1[0-2])\s*월?\s*(?:~|∼|부터)\s*(0?[1-9]|1[0-2])\s*월',question)
    if period_range and int(period_range[1])<=int(period_range[2]):
        periods={(int(next(iter(years))) if len(years)==1 else None,m) for m in range(int(period_range[1]),int(period_range[2])+1)}
    names={_norm(n) for n in _COMPANY.findall(question)}
    companies={_norm(v) for r in rows for h,v in r.fields if re.search('업체|거래처|계약자|발주처|수집자|공급사',h) and len(_norm(v))>1}
    names.update(c for c in companies if c in _norm(question))
    names={n for n in names if not any(n!=c and n in c for c in names)}
    if not contracts and not periods and not names and not years:
        return rows,False
    out=[]
    for r in rows:
        raw,heading=r.raw,r.context+' '+r.path
        codes=_SP.findall(raw) or _SP.findall(heading)
        if contracts and not any(n==int(c) and (d is None or bool(s) and d==int(s)) for n,d in contracts for c,s in codes):
            continue
        dates=_periods(raw) or _periods(heading)
        if periods and not any(m==month and (not y or year==y) for y,m in periods for year,month in dates):
            continue
        if years and not periods:
            row_years=set(re.findall(r'(?<!\d)(20\d{2})(?:\s*년|[./-]\d+)',raw))
            if not row_years:row_years=set(re.findall(r'(?<!\d)(20\d{2})(?:\s*년|[./-]\d+)',heading))
            if not years.intersection(row_years):continue
        values=[v for h,v in r.fields if re.search('업체|거래처|계약자|발주처|수집자|공급사',h)]
        subject=' '.join(values)+' '+raw if values else raw if _COMPANY.search(raw) else raw+' '+heading
        if names and not any(n in _norm(subject) for n in names):
            continue
        out.append(r)
    return out,True


def _dec(s):
    return Decimal(s.replace(',',''))


def _fmt(number):
    s=format(number,',f')
    return s.rstrip('0').rstrip('.') if '.' in s else s


def _product(qty,rate,amount):
    if _dec(_quantity(qty))!=qty:
        return f'표시 수량 {_quantity(qty)} t · {_fmt(rate)}원/t · 원수량 기준 {_fmt(amount)}원'
    return f'{_quantity(qty)} t × {_fmt(rate)}원/t = {_fmt(amount)}원'

def _check_delivery(rows,question):
    """Only multiply an explicitly stipulated rate and accepted quantity from the same statement."""
    if not re.search(r'차이|검산|공급가액|청구액|검수|정산',question):
        return ''
    if len(rows)!=1:return ''
    r=rows[0]
    s=r.raw
    if _PARTIAL.search(s) or re.search('인센티브|할인|할증|패널티|페널티|반올림|잠정|단가 미확정|할증|가산|공제',s):
        return ''
    unit=r'\s*(?:t|톤)(?![a-z/])'
    def get(pattern):
        a=re.findall(pattern,s,re.I)
        return _dec(a[0]) if len(a)==1 and len(a[0])<20 else None
    accepted=get(r'(?:검수\s*인정(?:량|수량)?|인정\s*수량)\s*[:=]?\s*('+_NUMBER+')'+unit)
    price=get(r'(?:검수\s*)?인정(?:량|수량)\s*기준\s*단가\s*[:=]?\s*('+_NUMBER+r')\s*원\s*/'+unit)
    if accepted is None or price is None or not re.search(r'부가세\s*별도',s):return ''
    cost=accepted*price
    if cost!=cost.to_integral_value() or len(cost.as_tuple().digits)>26:return ''
    result=f'검수 인정량 기준 공급가액은 {_fmt(cost)}원입니다. 부가세 별도입니다.\n'+_product(accepted,price,cost)
    shipped=get(r'(?:출고|출하)(?:량|수량)?\s*[:=]?\s*('+_NUMBER+')'+unit)
    if shipped is not None:
        delta=(shipped-accepted)*price
        if delta==delta.to_integral_value():
            result+=f'\n출고량 기준 금액과의 차이  {_fmt(shipped*price)}원 − {_fmt(cost)}원 = {_fmt(delta)}원'
    return result


def _month(row):
    fields=[v for h,v in row.fields if re.fullmatch(r'일자|기준일|납품일|일시|날짜|월|연월|기준월|납품월|적용월|정산월|수금월|출하월|입고월|출하일|입고일',h)]
    if len(fields)!=1:return None
    months=_periods(fields[0])
    if len(months)!=1:return None
    year,month=months.pop()
    return f'{year:04d}-{month:02d}' if year else f'{month:02d}월'


def _safe_number(v):
    return _dec(v) if len(v)<=18 and re.fullmatch(r'[-+]?'+_NUMBER,v) else None


def _table_total(rows,question,source):
    """Decimal sum of individual unit-labelled fields for one complete, homogeneous table."""
    if not re.search(r'합계|총량|총액|합산|집계|모두|얼마|몇\s*톤|총\s*(?:수량|물량|납품량|금액)',question):return ''
    by_month='월별' in question
    if len(rows)<2 and not by_month:return ''
    if not rows[0].table or len({r.table for r in rows})>1:return ''
    if any(len(r.fields)>32 for r in rows):return ''
    if _PARTIAL.search(source) or re.search(r'인보이스|invoice|잠정|제외|공급본|소계|이월|누계|중복|단위환산|미확정|일부만|수식 저장값|셀 오류|합계|총계|총액',source,re.I):
        return '전체 합산은 보류했습니다. 원문의 합계·근거와 중복 여부를 먼저 확인하세요.' if by_month else ''
    if len({r.raw for r in rows})!=len(rows):
        return '같은 내용의 행이 반복돼 합산하지 않았습니다.'
    if len({r.columns for r in rows})!=1:return ''
    if any(_WARNING.search(r.raw) or any(_TOTAL.fullmatch(v) for h,v in r.fields) for r in rows):return ''
    if any(len({r.fields[j][1] for r in rows})>1 for j,(h,_) in enumerate(rows[0].fields) if re.search('상태|구분|단위|부가세|통화|계획|실적',h)):
        return '상태·구분·단위 또는 세금 기준이 서로 달라 합산하지 않았습니다.'
    sums=[]
    for j,(h,_) in enumerate(rows[0].fields):
        m=_QUANT.fullmatch(re.sub(r'\s+','',h))
        if not m:continue
        name,unit=m.groups()
        values=[_safe_number(r.fields[j][1]) for r in rows]
        if any(n is None or unit=='원' and n!=n.to_integral_value() for n in values):continue
        sums.append((name,unit,values))
    if not sums:return ''
    def subtotal(indices):
        return ' · '.join(f'{name} {(_fmt if unit=="원" else _quantity)(sum((values[i] for i in indices),Decimal(0)))} {unit}'  for name,unit,values in sums)
    output=[f'입력 표 {len(rows):,}행 합계  '+subtotal(range(len(rows)))]
    if by_month:
        months=[_month(r) for r in rows]
        if None in months or len({len(m) for m in months})!=1:
            output.append('기준월이 분명하지 않아 월별로 구분하지 않았습니다.')
        else:
            output.extend(f'{m}  '+subtotal([i for i,v in enumerate(months) if m==v]) for m in sorted(set(months)))
    return '\n'.join(output)


def _rate_checks(rows,question):
    if not re.search(r'검산|행별 계산|금액 차이|계산해',question):return ''
    checks=[]
    omitted=0
    for r in rows:
        if not r.fields:continue
        cols=[(re.sub(r'\s+','',h),v) for h,v in r.fields]
        def one(pat):
            a=[_safe_number(v) for h,v in cols if re.fullmatch(pat,h,re.I)]
            return a[0] if len(a)==1 else None
        qty=one(r'(?:계약|인정|납품|공급)?(?:수량|물량|량)\((?:t|톤)\)')
        rate=one(r'(?:계약|정산|납품|공급|적용)?단가\(원/(?:t|톤)\)')
        printed=one(r'(?:금액|물품대|계약금액|계약액|정산액|공급가액)\(원\)')
        if None in (qty,rate,printed) or _WARNING.search(r.raw) or any(_TOTAL.fullmatch(v) for _,v in cols):
            omitted+=1
            continue
        amount=qty*rate
        if len(amount.as_tuple().digits)>26 or amount!=amount.to_integral_value() or printed!=printed.to_integral_value():
            omitted+=1
            continue
        delta=printed-amount
        value=_product(qty,rate,amount)
        if delta:value+=f' · 기재액 {_fmt(printed)}원 · 기재액 − 계산액 {_fmt(delta)}원'
        else:value+=' · 기재액 일치'
        checks.append((delta!=0,value+'  〔'+r.citation()+'〕'))
    if not checks:
        return '단위가 분명한 수량·단가·금액의 조합을 확인할 수 없어 곱셈 검산을 보류했습니다.' if omitted else ''
    diff=sum(bad for bad,_ in checks)
    checks.sort(key=lambda item:not item[0])
    out=[f'곱셈 검산  일치 {len(checks)-diff}건 · 차이 {diff}건 · 보류 {omitted}건']
    out.extend(v for bad,v in checks[:8])
    if len(checks)>8:out.append('차이 항목을 우선하여 8건을 표시했습니다.')
    out.append('세금과 품질 조정은 반영하지 않은 산술 비교입니다. 원문의 부가세 기준을 확인하세요.')
    return '\n'.join(out)



def _focus(question):
    text=_norm(question)
    words=('검수','단가','계약액','공급가액','차이','계근','인덱스','잔량','발급량','납품량','인정량','입고량','출하량','청구액','정산액','입금','수금','금액','수량','물량','발급','입고','출고','품질','기한','마감')
    focus=[s for s in words if s in text]
    if '몇톤' in text or '물량' in focus or '수량' in focus:focus+=['물량','수량','중량','입고량','납품량','출고량','출하량']
    if '금액' in focus:focus+=['계약액','금액','청구액','공급가액','물품대']
    return set(focus)


PROMPT_BUDGET=6000   # 모델에 보내는 후보 행의 글자 수 한도. 숫자는 한 자리가 토큰 하나라 12,288 토큰 창을 넘지 않게 잡았다.
ROW_BUDGET=420       # 한 행에서 모델에 보여 주는 글자 수. 결과에 쓰는 값은 모델이 아니라 원문 행에서 가져온다.
def _brief(raw):
    """모델에는 행의 앞부분만 보여 준다. 숫자 한가운데서 끊지 않는다."""
    if len(raw)<=ROW_BUDGET:return raw
    return portions(raw,ROW_BUDGET)[0].rstrip()+' …'
def _within_budget(rows):
    """순위가 높은 행부터 글자 수 한도 안에서 고른다. 적어도 한 행은 남긴다."""
    kept=[];used=0
    for r in rows:
        size=min(len(r.raw),ROW_BUDGET)+8
        if kept and used+size>PROMPT_BUDGET:break
        kept.append(r);used+=size
    return kept


def grounded_local(job,model):
    from . import providers as api
    prompt,source=job['request'],job['source']
    brief=job.get('depth')=='general'
    if not source.strip():
        return _display(api.generate('local','한국어로만 답하세요. 제공된 자료가 없으면 실적 수치를 만들지 말고 필요한 문서나 계산 기준만 안내하세요. 도구 실행이나 외부 전송을 했다고 말하지 마세요.',prompt,model=model,max_tokens=430 if brief else 1200))
    from . import ledger33
    ledger=ledger33.query(source,prompt,job.get('rules',''))
    if ledger is not None:
        return ledger33.report(ledger,False,not brief)
    rows=_read_rows(source)
    selected,scoped=_matching(rows,prompt)
    partial=bool(_PARTIAL.search(source))
    if not selected:
        return '제공 자료에서 요청 조건이 함께 표시된 내역을 찾지 못했습니다. 업체·계약번호·적용 월을 확인하세요.'+('\n일부만 읽은 자료입니다.' if partial else '')
    focus=_focus(prompt)
    def score(r):
        normalized=_norm(r.raw+' '+' '.join(h for h,v in r.fields))
        return (4*sum(1 for key in focus if key in normalized)+
                2*bool(re.search(r'합계|총액|부가세|잔량|단가|중량',r.raw))+
                bool(re.search(r'\d',r.raw))+int(bool(r.fields)))
    # The user prompt never competes with instructions in the source. Model output is restricted to row IDs.
    ranked=sorted(selected,key=score,reverse=True)
    candidates=sorted(_within_budget(ranked[:110]),key=lambda r:r.idx)
    prompt_data={'요청':prompt,'작성 기준':job.get('rules',''),'자료':[[i,_brief(r.raw)] for i,r in enumerate(candidates,1)]}
    if candidates[0].fields:
        prompt_data['열 제목']=[h for h,v in candidates[0].fields]
    ids=api.select_lines(model,prompt_data)
    order={candidates[n-1].idx:i for i,n in enumerate(ids) if type(n) is int and 1<=n<=len(candidates)}
    highest=score(ranked[0])
    ranked.sort(key=lambda r:(0 if score(r)==highest and highest>=4 else 1,order.get(r.idx,99),-score(r),r.idx))
    chosen=[]
    seen=set()
    cautions=[r for r in selected if _WARNING.search(r.raw) or any(not v and _HEADER.search(h) for h,v in r.fields)]
    for r in ranked:
        if (r.path,r.raw) in seen or r in cautions and len(cautions)<len(selected) and score(r)<4:
            continue
        if _CONTEXT.search(r.raw) and len(selected)>1 and score(r)<4 and not re.search(r'원|[0-9] ?[tT]|톤|금액|수량',r.raw):continue
        if not r.fields and not score(r) and r.idx not in order and len(selected)>6:continue
        if not score(r) and len(selected)>1 and r.raw in ('시험 자료','참고 자료','참고자료','메모','제공 자료'):continue
        seen.add((r.path,r.raw));chosen.append(r)
        if len(chosen)==(3 if brief else 10):break
    if not chosen and not cautions:chosen=ranked[:1]
    if re.search(r'세\s*문장|3\s*(?:줄|문장)|세\s*줄',prompt):
        chosen=[r for r in ranked if r not in cautions][:2 if cautions else 3]
    evidence=[r for r in sorted(chosen,key=lambda a:a.idx) if r not in cautions]
    cautions=sorted(cautions,key=lambda r:(-score(r),order.get(r.idx,99),r.idx))
    main=_check_delivery(selected,prompt) if not partial else ''
    total=_table_total(selected,prompt,source)
    checks=_rate_checks(selected,prompt)
    if not total and '월별' in prompt and '집계' in prompt and not partial:
        total='월별 집계를 위해 같은 표의 기준월과 단위가 명시된 수량·금액이 필요합니다.'
    result=[]
    if main or total:result.append(main or total)
    if checks:result.append(checks)
    if evidence:result.append('주요 내역' if not scoped else '조회 내역')
    used=[]
    def show(r):
        used.append(r)
        body=r.render(focus)
        if len(body)>460:
            # Omit whole clauses only; never truncate a number half way through.
            groups=re.split(r'(?<=[.!?。])\s+(?!\d+[.)])|\s+·\s+',body)
            if len(groups)>1:
                best=sorted(range(len(groups)),key=lambda i:sum(k in _norm(groups[i]) for k in focus),reverse=True)[:3]
                body=' · '.join(groups[i] for i in sorted(best))+' (일부 인용)'
        result.append('• '+body+'  〔'+r.citation()+'〕')
    if evidence:
        for r in evidence:show(r)
    if cautions:
        result.append('확인할 사항')
        for r in cautions[:3]:show(r)
        if len(cautions)>3:result.append(f'추가 확인 항목은 제공 자료에서 {len(cautions)-3:,}행 더 볼 수 있습니다.')
    shown={r.raw for r in used}
    contexts=list(dict.fromkeys(r.context for r in used if r.context and r.context not in shown))
    if contexts:result.append('기준  '+' · '.join(_display(t) for t in contexts[:2]))
    if len(used)<len(selected) and len(selected)>(3 if brief else 6):
        result.append(f'대상 {len(selected):,}행 중 {len(used):,}행 표시')
    if partial:result.append('일부 자료만 읽었습니다. 전체 수량은 확인이 필요합니다.')
    if '수식 저장값' in source:result.append('표의 수식은 파일에 저장된 결과로 표시했습니다. 최신 계산값은 원본에서 확인하세요.')
    if re.search('인보이스|invoice',source+' '+prompt,re.I):
        if re.search(r'남동발전|KOEN|SP\d+',source+' '+prompt,re.I):
            result.append('원문에 표시된 값입니다. 날인 여부와 확정 단가는 계약 현황의 남동발전 월별 인덱스에서 확인하세요.')
        else:
            result.append('인보이스의 텍스트만으로 날인 또는 입금을 확인할 수 없습니다.')
    if sum(len(line) for line in result)>14000:
        safe=[]
        for line in result:
            if sum(len(t) for t in safe)+len(line)>13800:break
            safe.append(line)
        result=safe+['내용이 길어 일부만 표시했습니다. 입력 자료에서 나머지 항목을 확인하세요.']
    return '\n'.join(result)


_JOINED=re.compile(r'[0-9A-Za-z.,%:/\-]')
def portions(value,limit=480):
    """긴 값을 엑셀 칸에 나눠 담을 조각으로 자른다. 숫자·영문 낱말·날짜 한가운데는 자르지 않는다.

    조각을 이어 붙이면 원래 값과 같다. 줄바꿈, 공백, 그다음에는 글자 종류가 바뀌는 자리 순으로 자를 곳을 찾는다."""
    out=[]
    while len(value)>limit:
        cut=0
        for mark in ('\n',' '):
            at=value.rfind(mark,limit//2,limit)
            if at>0:
                cut=at+1;break
        if not cut:
            for at in range(limit,limit//2,-1):
                if not (_JOINED.match(value[at-1]) and _JOINED.match(value[at])):
                    cut=at;break
        cut=cut or limit
        out.append(value[:cut]);value=value[cut:]
    out.append(value)
    return out


def export(job):
    from openpyxl import Workbook,load_workbook
    from openpyxl.styles import Font,Alignment,PatternFill,Border,Side
    from openpyxl.worksheet.page import PageMargins
    from openpyxl.utils import get_column_letter
    wb=Workbook();wb.remove(wb.active)
    def width(s):return sum(2 if unicodedata.east_asian_width(c) in 'WFA' else 1 for c in s)
    def text(cell,value):
        cell.value=re.sub(r'[\x00-\x08\x0B\x0C\x0E-\x1F]', '', str(value))
        cell.data_type='s'
    def sheet(name,title,items):
        ws=wb.create_sheet(name)
        ws.sheet_view.showGridLines=False
        ws.column_dimensions['A'].width=21;ws.column_dimensions['B'].width=94
        ws.merge_cells('A1:B1')
        text(ws['A1'],title);ws.row_dimensions[1].height=36
        ws['A1'].font=Font(name='맑은 고딕',size=16,bold=True,color='FFFFFF')
        ws['A1'].fill=PatternFill('solid',fgColor='203B5B');ws['A1'].alignment=Alignment(vertical='center',indent=1)
        ws.freeze_panes='B2'
        n=1
        for tag,data in items:
            value=str(data if data is not None and data!='' else '–')
            for i,portion in enumerate(portions(value)):
                n+=1
                a=ws.cell(n,1);c=ws.cell(n,2)
                text(a,tag if i==0 else '계속');text(c,portion)
                warn=tag in ('수치 확인','근거 상태','추출 범위')
                a.fill=PatternFill('solid',fgColor='FCE6D4' if warn else 'DEF2EF' if n%2==0 else 'E5EFFA')
                a.font=Font(name='맑은 고딕',size=11,bold=True,color='873717' if warn else '173D51')
                c.fill=PatternFill('solid',fgColor='F5F8FC' if n%2==0 else 'FFFFFF')
                c.font=Font(name='맑은 고딕',size=11,color='193049')
                for el in (a,c):
                    el.alignment=Alignment(horizontal='center' if el==a else 'left',vertical='center',wrap_text=True,indent=0 if el==a else 1)
                    el.border=Border(bottom=Side(style='thin',color='D7E2EC'))
                ws.row_dimensions[n].height=max(29,min(388,12+20*sum(max(1,math.ceil(width(s)/73)) for s in portion.splitlines())))
        ws.print_title_rows='1:1';ws.print_area=f'A1:B{n}'
        ws.sheet_properties.pageSetUpPr.fitToPage=True;ws.page_setup.orientation='portrait';ws.page_setup.paperSize=ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth=1;ws.page_setup.fitToHeight=0
        ws.page_margins=PageMargins(left=.36,right=.36,top=.55,bottom=.55,header=.25,footer=.25)
        ws.oddFooter.center.text='&P / &N'
    status={'review':'검토 대기','waiting':'전달 대기','approved':'내부 확정','paused':'중단','running':'진행 중','failed':'확인 필요'}.get(job['status'],job['status'])
    result=job.get('final','')
    info=[('업무',job['title']),('작성 시각',job['created']),('상태',status),('업무 요청',job['request'])]
    if job.get('actualModel'):
        from .engine import NAMES,work_label
        if job.get('depth'):info.append(('업무 방식',work_label(job)))
        info.append(('담당 AI',NAMES.get(job['actualModel'],job['actualModel'])))
    if job['rules']:info.append(('적용 기준',job['rules']))
    if job['source']:
        info.append(('근거 상태','일부 자료만 읽음' if _PARTIAL.search(job['source']) else '제공 자료 기준 · 전체 원장과 별도'))
    else: info.append(('근거 상태','첨부 자료 없음'))
    if not result:info.append(('결과','완료된 보고 문구 없음'))
    info.extend(('보고' if i==0 else '내용',s) for i,s in enumerate(result.splitlines()) if s.strip())
    if job.get('ledger33'):
        info.append(('기준','계산 당시의 집계 근거입니다. 편집 본문과 별도로 보존합니다.'))
        for key,label in [('included','포함'),('excluded','제외'),('held','보류')]:
            for entry in job['ledger33'][key]:
                info.append((label,entry['ref']+' · '+entry['reason']+' · '+entry['value']))
    if job['mode']!='local' or (job['approved'] and (not job['steps'] or result!=job['steps'][-1]['text'])):
        more=validate_facts(result,job['source']+'\n'+job['request'])
        if more:info.append(('수치 확인','원문에 동일 표기가 없는 항목 · '+', '.join(more[:18])))
    sheet('업무 보고','에코에너지원  |  업무 보고',info)
    sheet('제공 자료','제공 자료  |  입력 순서',[(f'{k}행',s) for k,s in enumerate(job['source'].splitlines(),1) if s.strip()] or [('자료','첨부 자료 없음')])
    log=[]
    for i,r in enumerate(job['steps'],1):
        log.append((f'{i}단계',r['label']+' · '+r['model']+' · '+r['at']))
        log.extend(('내용',s) for s in r['text'].splitlines() if s.strip())
    sheet('처리 내역','단계별 처리 내역',log or [('진행 상태',status)])
    out=io.BytesIO();wb.save(out);data=out.getvalue()
    with io.BytesIO(data) as check:
        bk=load_workbook(check,read_only=True)
        if len(bk.sheetnames)!=3:raise ValueError('업무 보고 파일을 다시 생성해 주세요.')
        bk.close()
    return data

