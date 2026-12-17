"""3.3 · 단위가 있는 표를 날짜·필지·거래처·품목으로 조회한다.

파싱 가능한 범위에서만 Decimal로 계산한다. 필터가 모호하면 미확인으로
반환하며, 제외행·보류행과 원래의 셀 주소를 같은 결과에 남긴다.
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
import re
from . import verified as v


# 질문 종류, 질문에서 찾는 말, 수량/금액 열, 허용 날짜 열(앞일수록 우선).
_KINDS = (
    ('수금 예정액', '수금계획|수금예정|입금예정', '수금예정액|입금예정액|예정금액|예정액|수금계획', '수금예정일|입금예정일|예정일'),
    ('실입금액', '실제입금|입금|수금', '실입금액|실제입금액|입금액|수금액|수금실적', '실제입금일|실입금일|입금일|수금일'),
    ('입고량', '입고|반입', '입고량|입고중량|반입량|입고수량|순입고량', '입고일|입고일자|입고일시|반입일|입고월'),
    ('출하량', '출하|출고', '출하량|출고량|출하수량|출고수량', '출하일|출고일|출하일자|출고일자|출하일시|출하월'),
    ('납품량', '납품', '납품량|납품수량|납품물량', '납품일|납품일자|납품월'),
    ('생산량', '생산', '생산량|생산수량', '생산일|생산일자|생산월'),
    ('발급량', '발급량|발급수량', '발급량|발급수량|증명발급량', '발급일|발급일자|발급월'),
    ('계근량', '계근|계량', '실중량|계근량|계량중량|계측량', '계근일|계근일자|계근일시|계측일'),
)
_QCOL = re.compile(r'^(.+?)[(\[](kg|㎏|톤|t|원)[)\]]$',re.I)
_COMP = re.compile(r'^(?:거래처|회사|회사명|업체|업체명|거래처명|수집자|공급사|계약자|발주처|납품처)$')
_SITE = re.compile(r'현장|필지|지번|소재지|산지주소')
_ITEM = re.compile(r'품목|제품명|원료명|수종|품명|품종')
_STATE = re.compile(r'상태|비고|진행|확정여부|처리결과|구분|메모|취소여부|반품여부')
_PARCEL = re.compile(r'산\s*(\d+)(?:\s*[-‐‑–－]\s*(\d+))?(?!\d|\s*[-‐‑–－]\s*\d)')
_ITEM_WORDS = {'목재펠릿':'펠릿','우드펠릿':'펠릿','연료용펠릿':'연료용펠릿','목재칩':'칩','우드칩':'칩'}
_PRODUCT = re.compile(r'(?:목재|우드|연료용)?펠릿|(?:목재|우드)?칩|미이용|원목|톱밥|가지목|파쇄목')
_DATE = re.compile(r'(?<!\d)(20\d\d)\s*[년./-]\s*(\d{1,2})(?!\d)(?:\s*[월./-]\s*(\d{1,2})(?!\d))?\s*[일월]?')
_Y = re.compile(r'(?<!\d)(20\d\d)\s*년')
_M = re.compile(r'(?<!\d)(\d{1,2})\s*월')
_SUMMARY = re.compile(r'합계|합산|몇톤|얼마|총량|총액|물량|집계|총수량|입고량|출하량|출고량|수금액|수금계획|입금액|납품량|발급량|생산량|계근량|정산액|실적')
_VOID = re.compile('취소|삭제|무효|폐기')
_PLAN = re.compile('예정|계획|추정|예상|목표|예측')
_BLOCK = re.compile('반품|반송|미연결|미확인|확인필요|대기|충돌|보류|미확정|잠정|누락|오류|미입금|미수금|일부입금|미정산|중복|수식저장값없음|미처리|미입고|미출고|미납품|미완료|미발급|미수령|미승인|미등록|불일치')
_POS = re.compile('완료|실적|확정|입금됨|승인|정상입고|납품완료')
_FLAGS = re.compile(r'예정|계획|반품|미정산|미입금|취소|예상|미확인|제외|합산|한정|빼|빼고|만포함|이상|이하|제외|부터|까지만|이전|이후|대신')
_VALID = re.compile('정상|등록|실적|입고|출고|출하|납품|발급|확정|승인|수금|입금|완료|생산|처리|계량|계근|정산|유효')
_ZERO = Decimal('0')


def _key(s):
    return v._norm(s).replace('펠렛','펠릿').replace('㎏','kg')


def _product(text):
    x=_key(text)
    return _ITEM_WORDS.get(x,x)


def _parcels(text):
    return {(int(a), int(b) if b else None) for a,b in _PARCEL.findall(text)}


def _sheet_rows(source):
    # 붙여넣은 TSV도 추출기의 A1=값 형식으로 읽되 물리 행 번호를 보존한다.
    if '\t' in source and not re.search(r'(?m)^\s*[A-Z]+\d+=',source):
        from .evidence import _label
        lines=[]
        i=0
        for s in source.splitlines():
            i+=1
            if v._FILE.fullmatch(s.strip()) or v._MARK.fullmatch(s.strip()):i=0
            if '\t' in s:
                lines.append(' | '.join(f'{_label(j)}{i}={t}' for j,t in enumerate(s.split('\t'),1) if t.strip()))
            else:
                lines.append(s)
        source='\n'.join(lines)
    return v._read_rows(source)


def _calendar(text):
    # 한 기간만 자연어로 확정한다. 혼합·구간 필터는 임의로 OR하지 않는다.
    now=date.today()
    aliases={'오늘':now.isoformat(),'이번달':f'{now.year}-{now.month:02}',
             '지난달':(now.replace(day=1)-timedelta(days=1)).isoformat()[:7],
             '올해':str(now.year)+'년'}
    for tag,period in aliases.items():
        text=text.replace(tag,period)
    periods=[]
    def capture(m):
        y,mo,d=m.groups()
        periods.append((int(y),int(mo),int(d) if d else None))
        return ' '
    rest=_DATE.sub(capture,text)
    periods.extend((int(y),None,None) for y in _Y.findall(rest))
    periods.extend((None,int(m),None) for m in _M.findall(rest))
    rest=_M.sub(' ',_Y.sub(' ',rest))
    if len(set(periods))>1 or re.search(r'(?<!\d)\d+일|전월|분기|상반기|하반기|어제|저번|최근|~|부터|이후|이전',rest):
        raise ValueError('조회 기간을 한 날짜, 한 달 또는 한 해로 지정해 주세요.')
    if not periods:return (),rest,''
    y,m,d=periods[0]
    if not y:raise ValueError('정확한 기준 연도도 입력해 주세요.')
    try:date(y,m or 1,d or 1)
    except ValueError:raise ValueError('기준일을 확인해 주세요.') from None
    if m==0 or d==0:raise ValueError('기준일을 확인해 주세요.')
    return (y,m,d),rest,'-'.join((str(x) if i==0 else f'{x:02}') for i,x in enumerate((y,m,d)) if x)


def _date(text):
    text=re.sub(r'\s*\(원값.*$', '', text.strip())
    text=re.sub(r'[ T]\d\d?:\d\d(?::\d\d)?$', '', text)
    m=_DATE.fullmatch(text) or re.fullmatch(r'(20\d\d)(\d\d)(\d\d)',text)
    if not m:
        m=_DATE.match(text)
        if not m or not re.fullmatch(r'[ T]\d\d?:\d\d(?::\d\d)?',text[m.end():]):
            return ()
    year,month,day=m.groups()
    try:date(int(year),int(month),int(day or '1'))
    except ValueError:return ()
    return int(year),int(month),int(day) if day else None


def _cols(row,pat):
    return [val for h,val in row.fields if pat.search(_key(h))]


def _filters(rows,request,kind,rules):
    # 짧은 명령을 분해한 뒤 남는 미확인 단어는 조건 누락을 막기 위해 재질문한다.
    text=request.replace('이번 달','이번달').replace('지난 달','지난달').replace('저번달','지난달').replace('펠렛','펠릿').lower()
    dateparts,rest,period=_calendar(text)
    rest=_key(rest)
    rest=re.sub(r'(?:입고)?(?:취소|예정)(?:건|분)?제외','',rest)
    if _FLAGS.search(_key(rules)) or re.search(r'만(?:조회|집계)|산\s*\d|[0-9]+월|거래처|현장|품목|필지|금액|입고|수금',rules):
        raise ValueError('업무 기준에 별도 계산 조건이 있습니다. 조회 조건으로 옮긴 뒤 중복 규칙을 정리해 주세요.')
    if re.search(r'취소포함|예정포함|반품포함|기준변경|이상|이하|제외|빼고|오직|아닌|말고|상위|하위|취소만|예정만|반품만|미정산|미수금',rest):
        raise ValueError('조건을 다시 지정해 주세요. 이 조회는 정상 행만 계산하고 취소·예정·반품은 구분합니다.')
    companies={_key(value) for row in rows for value in _cols(row,_COMP) if len(_key(value))>=2}
    matched={c for c in companies if c in rest}
    matched={c for c in matched if not any(c!=d and c in d for d in matched)}
    if len(matched)>1:raise ValueError('거래처를 한 곳만 선택해 주세요.')
    company=next(iter(matched),'')
    if company:rest=rest.replace(company,'')
    parcels=_parcels(rest)
    if len(parcels)>1:raise ValueError('필지를 한 곳만 지정해 주세요.')
    rest=_PARCEL.sub('',rest)
    # 현장 전체 또는 정확히 기재된 행정구역을 확인한다.
    site=''
    for word in sorted({_key(x) for row in rows for x in _cols(row,_SITE) if x},key=len,reverse=True):
        name=_PARCEL.sub('',word)
        if len(name)>=2 and name in rest:
            site=name
            rest=rest.replace(name,'')
            break
    raw_products=_PRODUCT.findall(rest)
    products={_product(t) for t in raw_products}
    if len(products)>1:raise ValueError('품목을 한 가지씩 조회해 주세요.')
    product=next(iter(products),'')
    rest=_PRODUCT.sub('',rest)
    codes={(int(a), int(b) if b else None) for a,b in v._SP.findall(rest)}
    if len(codes)>1:raise ValueError('계약번호를 하나만 입력해 주세요.')
    rest=v._SP.sub('',rest)
    rest=re.sub(kind[1],'',rest)
    rest=re.sub('정식|요약|각각|산출|알려주세요|표시해줘|계산해줘|보고해줘|한눈에|납품처','',rest)
    rest=re.sub(r'실제|업무보고서|보고서|작성해|작성|만들어|해주세요|해줘|알려줘|보여줘|해줄래|인가요|입니까|정리해|정리|검산|얼마|몇톤|원재료|공장|기준|거래처|업체|현장|필지|품목|전체|실적|합계|총량|총액|합산|집계|수량|물량|금액|계산|결과|월별|만조회|조회|정상|이중|중에서|여기서|여기에서|한정|보고용|건수|상세|내역|납품처|계약번호','',rest)
    rest=re.sub(r'[.,?!·:()\-/]','',rest)
    if not re.fullmatch(r'(?:은|는|의|을|를|에|에서|중|로|만|총|량|액|과|와|하고|일|줘|해|주세요)*',rest):
        raise ValueError('해석하지 못한 조건이 있습니다. 거래처·필지·품목·기간을 표의 값으로 지정해 주세요.')
    parcel='산'+'-'.join(str(z) for z in next(iter(parcels)) if z is not None) if parcels else ''
    labels=[x for x in (company,site,parcel,product,period) if x]
    if codes:labels.append('SP'+'-'.join(str(z) for z in next(iter(codes)) if z is not None))
    return dateparts,company,parcels,site,product,codes,labels


def _state(row,plan):
    note=' '.join(_key(x) for x in _cols(row,_STATE))
    for name,value in row.fields:
        if _key(name) in ('취소여부','반품여부') and _key(value) in ('y','1','예','true'):
            note+=' '+_key(name)[:2]
    if re.search('미취소|취소아님|취소철회|취소해제|취소예정|반품취소|취소건복구',note):
        return 'held','취소·반품 처리 확인'
    if _VOID.search(note):
        if _POS.search(note):return 'held','상태·비고 충돌'
        return 'excluded','취소 또는 무효'
    if _BLOCK.search(note):
        return 'held','반품 원전표·처리 방식 확인' if '반품' in note else '처리 상태 확인'
    if _PLAN.search(note):
        if _POS.search(note):return 'held','실적과 예정 충돌'
        if not plan:return 'excluded','예정 또는 계획'
    if plan and _POS.search(note):return 'excluded','이미 처리한 실적'
    states=[_key(x) for h,x in row.fields if re.fullmatch('상태|처리상태|진행상태',_key(h))]
    if states and any(not (_VALID.search(s) or _PLAN.search(s)) for s in states):
        return 'held','상태 미확인'
    return None


def _reason(row,conditions,when,plan):
    dateparts,company,parcels,site,product,codes,_=conditions
    if company:
        companies=[_key(x) for x in _cols(row,_COMP) if x]
        if not companies:return 'held','거래처 미기재'
        if company not in companies:return 'excluded','거래처 다름'
    if codes:
        values=[val for h,val in row.fields if re.search('계약번호|계약명|계약코드',_key(h))]
        known={(int(a),int(b) if b else None) for val in values for a,b in v._SP.findall(val)}
        if not known or len(known)>1:return 'held','계약번호 확인'
        if codes!=known:return 'excluded','계약번호 다름'
    if parcels or site:
        address=' '.join(x for x in _cols(row,_SITE) if x)
        if not address:return 'held','소재지 미기재'
        if site and site not in _key(address):return 'excluded','소재지 다름'
        if parcels:
            found=_parcels(address)
            if not found or len(found)>1 or re.search(r'외\s*\d+\s*필지',address):return 'held','필지별 내역 확인'
            if parcels!=found:return 'excluded','필지 다름'
    if product:
        values=[x for x in _cols(row,_ITEM) if x]
        if not values:return 'held','품목 미기재'
        if product not in {_product(x) for x in values}:return 'excluded','품목 다름'
    if dateparts:
        if not when:return 'held','해당 기준일 미확인'
        if dateparts[2] and not when[2]:return 'held','일자 확인'
        if any(q is not None and q!=d for q,d in zip(dateparts,when)):
            return 'excluded','기준 기간 밖'
    if any(v._TOTAL.fullmatch(_key(val)) for _,val in row.fields):return 'excluded','이미 합산된 행'
    return _state(row,plan)


def _display(result,monthly):
    metric,unit=result['metric'],result['unit']
    groups=[('included','포함'),('excluded','제외'),('held','보류')]
    labels=' · '.join(result['filters'])
    inc=result['included']
    total=result['total']
    if result.get('error'):main='조회 보류 · '+result['error']
    elif result['partial']:main='일부 자료만 읽어 전체 합계를 보류했습니다.'
    elif result['held']:main='보류 행이 있어 전체 합계를 확정하지 않았습니다.'
    elif not inc:main='조건에 맞는 실적이 없습니다. 수량 0으로 간주하지 않습니다.'
    else:main=f'{metric} {total} {unit} · {len(inc):,}건 합산'
    lines=[main,'조건  '+labels,' · '.join(f'{label} {len(result[k]):,}건' for k,label in groups)]
    if result['held'] and result.get('subtotal') is not None:
        lines.append(f"확인된 행의 소계 {result['subtotal']} {unit} · 전체 합계 미확정")
    if total is not None and monthly:
        lines.extend(f'{m}  {value} {unit}' for m,value in sorted(result['monthly'].items()))
    if result.get('formula'):lines.append('수식은 원본에 저장된 결과입니다. 원본을 다시 계산해 최신값을 확인하세요.')
    for k,label in groups:
        for item in result[k][:10]:
            suffix=(item['value']+' '+unit) if k=='included' else item['reason']
            lines.append(f"{label}  {suffix}  〔{item['ref'][:180]}〕")
        if len(result[k])>10:lines.append(f"{label} 근거 {len(result[k]):,}건 중 앞 10건 표시 · 전체 근거는 집계 내역에서 확인")
    lines.append('로컬 검산 · AI 해석 미실행 · 모델 전달 0행')
    return '\n'.join(lines)


def query(source,request,rules=''):
    """구조화된 단일 지표 요청. 결과는 JSON 직렬화 가능하며 미지원 서술형 질문은 None."""
    q=_key(request)
    if not source.strip() or not (_SUMMARY.search(q) or re.search('잔량|잔여|검산|청구|정산',q)):return None
    parsed=_sheet_rows(source)
    rows=[r for r in parsed if r.fields]
    if not rows:return None
    specific=_specific(rows,source,request,rules)
    if specific:return specific
    if not _SUMMARY.search(q):return None
    available=[]
    implicit=not any(re.search(k[1],q) for k in _KINDS) and bool(re.search('합계|총량|총액|합산|집계|몇톤',q))
    for kind in _KINDS:
        if not implicit and not re.search(kind[1],q):continue
        if any(re.fullmatch(kind[2],m[1]) for r in rows for h,_ in r.fields
               if (m:=_QCOL.fullmatch(_key(h)))):
            available.append(kind)
    if not available:
        if not any(re.search(k[1],q) for k in _KINDS):return None
        if not any(_QCOL.fullmatch(_key(h)) for r in rows for h,_ in r.fields):return None
        if not re.search('합계|합산|집계|총액|실적|입고량|몇톤|얼마',q):return None
        available=[]
    kind=available[0] if available else None
    result=dict(included=[],excluded=[],held=[],filters=[],monthly={},partial=bool(v._PARTIAL.search(source)),
                metric=kind[0] if kind else '집계',unit='원' if kind and '액' in kind[0] else 't',
                total=None,subtotal=None,formula='수식 저장값' in source)
    monthly='월별' in q
    def blocked(why):
        result['error']=why
        result['text']=_display(result,monthly)
        return result
    if not available:return blocked('물어본 지표와 단위가 적힌 열이 필요합니다.')
    if any(not r.fields and re.search(r'\d',r.raw) and not v._CONTEXT.match(r.raw) for r in parsed):
        return blocked('표 밖의 숫자 행이 있습니다. 같은 머리글을 가진 표만 선택해 주세요.')
    if len(available)>1:return blocked('조회할 지표를 한 가지씩 지정해 주세요.')
    try:filters=_filters(rows,request,kind,rules)
    except ValueError as exc:return blocked(str(exc))
    dateparts,company,parcels,site,product,codes,labels=filters
    result['filters']=labels
    tables=defaultdict(list)
    for row in rows:tables[row.table].append(row)
    signatures=set()
    dates=[]
    processed=[]
    for table,records in tables.items():
        cols=[_key(h) for h,_ in records[0].fields]
        metrics=[(idx,m[2]) for idx,h in enumerate(cols)
                 if (m:=_QCOL.fullmatch(h)) and re.fullmatch(kind[2],m[1])]
        if not metrics:
            result['excluded'].extend(dict(ref=r.citation(),value='',reason='다른 지표의 표') for r in records)
            continue
        if len(metrics)!=1:return blocked('같은 지표의 열이 여러 개입니다. 집계 열을 정해 주세요.')
        col,unit=metrics[0]
        if (unit=='원')!=(result['unit']=='원'):return blocked('단위가 지표와 맞지 않습니다.')
        day=next((d for d in kind[3].split('|') if d in cols),'')
        if (dateparts or monthly) and not day:return blocked('기준일 열이 없습니다. '+kind[3].split('|')[0]+'을 확인해 주세요.')
        if day and cols.count(day)!=1:return blocked('기준일 열이 여러 개입니다.')
        if day:dates.append(day)
        if len(set(cols))!=len(cols):return blocked('열 이름이 중복됩니다. 필요한 열만 남겨 주세요.')
        # 동일 내용의 파일 사본은 한 번만 반영한다. 일부만 겹치면 별도 보류한다.
        signature=tuple(r.fields for r in records)
        repeated=signature in signatures
        signatures.add(signature)
        for r in records:
            if [_key(k) for k,_ in r.fields]!=cols:
                return blocked('머리글과 맞지 않는 열이 있습니다. 집계할 범위를 확인하세요.')
            raw=r.fields[col][1]
            rn=re.search(r'\d+',r.ref)
            address=r.columns[col]+rn[0] if rn else r.ref
            ref=' '.join(x for x in (r.path,address) if x)
            item=dict(ref=ref,value=raw,reason='')
            when=_date(r.fields[cols.index(day)][1]) if day else ()
            vote=('excluded','같은 표 사본') if repeated else _reason(r,filters,when,kind[0]=='수금 예정액')
            if not vote and monthly and not when:vote='held','기준월 미확인'
            n=v._safe_number(raw)
            if not vote and (n is None or n<0 or unit=='원' and n!=n.to_integral_value()):
                vote='held','음수·누락·수식·단위 확인'
            if vote:
                status,item['reason']=vote
                result[status].append(item)
                continue
            amount=n/Decimal(1000) if unit=='kg' else n
            month=f'{when[0]}-{when[1]:02}' if when else ''
            vat=tuple(_key(val) for h,val in r.fields if re.search('부가세|세금기준|과세',h))
            processed.append((item,r,amount,month,vat))
    if dates:result['filters'].insert(0,'·'.join(dict.fromkeys(dates))+' 기준')
    if not any(filters[:6]):labels.append('제공 표 전체')
    if len({r.table for _,r,_,_,_ in processed})>1:return blocked('다른 표의 거래가 섞여 있습니다. 집계할 표를 하나만 선택해 주세요.')
    if result['unit']=='원' and len({vat for *_,vat in processed})>1:return blocked('부가세 기준이 서로 달라 합산하지 않았습니다.')
    from collections import Counter
    duplicates=Counter(r.fields for _,r,*_ in processed)
    subtotal=_ZERO
    bucket=defaultdict(Decimal)
    fmt=v._fmt if result['unit']=='원' else v._quantity
    for item,row,number,month,_ in processed:
        if duplicates[row.fields]>1:
            item['reason']='행 중복 · 전표와 회차 확인'
            result['held'].append(item)
            continue
        item.update(value=fmt(number),reason='조건 일치')
        result['included'].append(item)
        subtotal+=number
        bucket[month]+=number
    if result['included'] and not result['partial']:
        result['subtotal']=fmt(subtotal)
        if not result['held']:
            result['total']=fmt(subtotal)
            if monthly:result['monthly']={m:fmt(n) for m,n in bucket.items()}
    result['text']=_display(result,monthly)
    return result


def report(result,formal=False,analysis=False):
    text=result['text']
    if result.get('specific'):return (result['metric']+' 업무보고서\n\n' if formal else '')+text
    if not formal and not analysis:return text
    title=result['metric']+(' 업무보고서' if formal else ' 검산 결과')
    lines=text.splitlines()
    sections=[title,'','1. 주요 결과',lines[0],'','2. 범위와 계산 기준',*lines[1:3]]
    if result['unit']=='t':
        sections.append('원문의 t·톤은 그대로, kg은 1,000으로 나눈 뒤 합산합니다. 소수 둘째 자리 표시는 합산 후 적용합니다.')
    else:
        sections.append('원화 원단위로 집계하며 부가세를 임의로 가감하지 않습니다.')
    sections.extend(['','3. 계산 근거와 제외 사유',*lines[3:-1],'','4. 확인할 사항'])
    if result.get('error'):sections.append('지시·자료 다시 쓰기에서 위 조건만 수정해 재조회하세요.')
    elif result['partial']:sections.append('자료 전체를 다시 불러와 누락한 행을 확인하세요.')
    elif result['held']:sections.append('보류한 거래의 원전표·처리 내역을 먼저 확인하세요.')
    else:sections.append('집계 범위는 제공 표에 한정됩니다. 다른 원장과 연결하기 전에 중복 여부를 확인하세요.')
    sections.extend(['',lines[-1]])
    return '\n'.join(sections)

def _specific(rows,source,request,rules):
    # 한 건의 단위가 명확한 계산표만 허용. 일반 문장의 숫자는 수치 원장으로 취급하지 않는다.
    if not any(r.fields for r in rows):return None
    names={_key(h) for r in rows for h,_ in r.fields}
    q=_key(request)
    invoice={'인정량(t)','청구량(t)','단가(원/t)','부가세'}<=names and re.search('청구|검산|정산|인정',q)
    permit={'승인량(t)','근거차감량(t)','미연결량(t)'}<=names and re.search('잔량|잔여',q)
    if not (invoice or permit):return None
    result=dict(included=[],excluded=[],held=[],filters=['제공한 단일 행'],monthly={},
                partial=bool(v._PARTIAL.search(source)),metric='청구 검산' if invoice else '잠정 잔량',
                unit='원' if invoice else 't',total=None,subtotal=None,formula=False)
    def stop(why):
        result['error']=why
        result['text']=_display(result,False)
        return result
    if len(rows)!=1 or len(_sheet_rows(source))!=1 or result['partial'] or rules.strip() or (invoice and permit):
        return stop('한 거래나 허가 한 건의 계산표만 넣고 적용 근거를 확인해 주세요.')
    if re.search('조정|취소|반품|수식|예정|단가변경|반올림|잠정|추정|중복|보류',source):
        return stop('변경 조건·상태가 있는 원본은 개별 검토가 필요합니다.')
    if re.sub('검수|인정|금액|청구|정산|검산|내역|잔량|잔여|미이용|수집|허가|승인|잠정|표|정식|업무보고서|보고서|업무|작성|해줘|계산|차이|액|량|수량|초과|확인|해|산출|보기|알려줘|와|과|을|를|[.?!,·]','',q):
        return stop('추가 조건을 확인하고 한 건의 계산만 요청해 주세요.')
    r=rows[0]
    by={_key(h):a for h,a in r.fields}
    if len(by)!=len(r.fields):return stop('같은 이름의 열을 한 개로 정리해 주세요.')
    if invoice:
        fields=['인정량(t)','청구량(t)','단가(원/t)']
        if _key(by['부가세']) not in ('별도','부가세별도','vat별도'):return stop('부가세 별도 기준을 확인하세요.')
    else:
        fields=['승인량(t)','근거차감량(t)','미연결량(t)']
    values=[v._safe_number(by[k]) for k in fields]
    if any(n is None or n<0 for n in values):return stop('수치 누락 또는 음수입니다. 원본을 확인하세요.')
    a,b,c=values
    if invoice:
        if any(n!=n.to_integral_value() or len(n.as_tuple().digits)>26 for n in (a*c,b*c)):
            return stop('원 단위 반올림 규칙을 확인하세요.')
        label='청구 초과액' if b>a else '청구 부족액' if b<a else '차이'
        result['metric']=label
        result['total']=v._fmt(abs(b-a)*c)
        lines=[f'{label} {result["total"]}원 · 부가세 별도',
               f'인정액 {v._fmt(a*c)}원 · 청구액 {v._fmt(b*c)}원 · 단가 {v._fmt(c)}원/t',
               f'인정 {v._quantity(a)} t · 청구 {v._quantity(b)} t',
               '입금 여부는 확인이 필요합니다. 계약과 최종 날인 정산 자료를 확인하세요.']
    else:
        result['total']=v._quantity(a-b)
        lines=[f'잠정 잔량 {result["total"]} t',
               f'승인 {v._quantity(a)} t − 근거 차감 {v._quantity(b)} t',
               f'미연결 {v._quantity(c)} t · 차감 보류',
               '동일 허가에 연결된 차감량만 반영했습니다. 다른 입고량은 합산하지 않았습니다.']
    result['included'].append(dict(ref=r.citation(),value=result['total'],reason=result['metric']))
    result['text']='\n'.join([*lines,'근거  〔'+r.citation()+'〕','로컬 검산 · AI 해석 미실행 · 모델 전달 0행'])
    result['specific']=True
    return result

