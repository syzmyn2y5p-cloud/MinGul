"""원문을 조회하고 숫자는 코드로만 계산한다. 외부 전송이나 원장 쓰기는 하지 않는다."""
import re
from datetime import datetime, timedelta, timezone
from . import companies
from . import field_data as fd
from . import permit_source

def intent(s):
    if re.search(r'계약|정산|출고|수금|입금|입고|기성|사업계획|실적보고|환경업무',s):
        return ''
    if re.search(r'작성|신규|만들|새로신청',s) and not re.search(r'작성본|작성한',s):
        return ''
    if re.search(r'잔량|잔여|남은|남았|남아|남는|남을|발급가능|더발급|더받을|소진|허가초과|허가별',s):
        return 'permits'
    if not re.search(r'원본|원문|공문|신청서|작성본|허가증|승인서|신고확인|다운로드|발급량|파일',s) and re.search(
            r'수집(?:신고|허가|신청)?승인|수집허가(?:현황|내역|$)|(?:수집)?허가(?:원장|총량|물량|수량|량|건수|몇톤|몇건)',s):
        return 'approval'
    if re.search(r'허가증|신고확인|수리공문|허가서|수집승인|증명서?원문|증명서?원본|벌채허가|허가원본|허가원문|발급공문|허가공문',s):
        return 'docs'
    if re.search(r'증명서?발급|발급(?:량|분|내역|현황|건수|받|한|된|실적|수량|기록|이력|목록|건|은|이|도|은요|얼마|몇|총|했|됐|되|$)|인증량|증명량|증명실적|증명내역|증명서몇',s):
        return 'issued'
    return ''

def terms(text):
    s=re.sub(r'(?:미이용\s*)?산림\s*바이오매스|우리(?:회사)?|미이용|초과|입목\s*벌채\s*허가증?|벌채\s*허가증?|수집\s*(?:허가증?|신고\s*확인서?|승인|신고|허가서)|증명서?\s*(?:발급)?|인증서?|허가증?|허가서|수리\s*공문|원문|원본|서류|더\s*발급받을\s*수\s*있는\s*양은?|발급|허가|수집|신청|연결|내역|잔여|남은|잔량|발급량|수량|중량|물량|여력|신고확인|실적|공문|가능|대상|현황|남았[가-힣]*|남아[가-힣]*|몇\s*(?:건|톤|개)|얼마[가-힣]*|또는|전체|확인해?줘?|보고용|요약해?줘?|정리해?줘?|찾아[가-힣]*|보여[가-힣]*|알려[가-힣]*|조회해?줘?|다운로드|다운받기|파일|같은\s*현장|그\s*중에서?|그중|저기서|거기서|이\s*업체|이번엔|그러면|여기서|지금|나머지|다시|얼만데|어떻게|아직|더\s*받을|소진|부탁해?|받기|자료|계산해?줘?|현장별|업체별|차수별', ' ',text,flags=re.I)
    s=re.sub(r'(?<!\d)(20\d\d)\s*년\s*(?:(\d{1,2})\s*월)?',lambda m:m[1]+('-'+m[2].zfill(2) if m[2] else ''),s)
    s=re.sub(r'[^\w가-힣 -]',' ',s)
    result=[]
    for word in s.split():
        if word in ('좀','좀더','줘','만','것','건','거','이','가','도','서','그','수','은','는','에','을','를','중','의','로','랑','와','과','이랑','다','내','중에','있어','만큼','중에서','건수','중인','자료들','받을','있는','되나','없어','량','별','수도','으로','까지','기준','전부','다음','전체','있나','소재지','이거','거기','그러면','제발','관련','해줘','최근','몇','해','보기','거야','까지의'):continue
        word=re.sub(r'(?<=..)(?:에서|만의|으로|까지|이랑|에는|도|은|는|의|를|을|만)$','',word)
        if word:result.append(word)
    return ' '.join(result)[:150]

_FIELDS = ('permits','issued','docs','approval')
_EXCLUDE = re.compile(r'계약|정산|수금|입금|입고|출고|기성|사업계획|통계|보고|환경|매출|생산|작성|신규|만들|저장|수정|삭제|전송|발송')
_PERIOD = re.compile(r'(?<![\d산-])(?:(20\d{2}|\d{2})년(?:도)?(?:\s*(\d{1,2})월)?|(20\d{2})[./-](\d{1,2})(?!\d)(?:월)?|(\d{1,2})월|(20\d{2})(?![\d-]))')
_UNSUPPORTED = re.compile(r'분기|상반기|하반기|주간|이번주|지난주|[매월연년일]별|분기별|업체별|현장별|차수별|지역별|[월년]말|[월년]초|어제|오늘|내일|[월년]부터|[월년]까지|[월년]이후|[월년]이전|[월년]기준|월\d{1,2}일|20\d\d[./-]\d{1,2}[./-]\d|\d+(?:개월|일간|주일|차|톤|[tT])|최근|연말|연초|이번해말|지난주|주별|날짜별|마지막|최신|전년대비|금액|단가|최대|최소|가장|많이|평균|비교|순위|많은순|적은순|제외|빼고|이상|이하|미만|기간별|누적|상위|하위|타사|[~∼～]')
_HELP = '업체명·필지·허가번호와 연도 또는 한 달을 지정해 주세요. 잔량은 허가일, 발급 내역은 발급일 기준으로 조회합니다.'


def _period(raw, prior):
    today=datetime.now(timezone(timedelta(hours=9))).date()
    last=today.replace(day=1)-timedelta(days=1)
    raw=re.sub(r'지난달|저번달',f'{last.year}년{last.month}월',raw)
    raw=re.sub(r'이번달|이달',f'{today.year}년{today.month}월',raw)
    raw=re.sub('올해|금년|이번해',f'{today.year}년',raw)
    raw=re.sub('작년|지난해|전년도?',f'{today.year-1}년',raw)
    if '전체기간' in raw or '기간전체' in raw:
        prior=''
        raw=raw.replace('전체기간','').replace('기간전체','')
    found=list(_PERIOD.finditer(raw))
    if not found:
        return raw,prior
    if len(found)!=1:
        raise ValueError
    match=found[0]
    year=match[1] or match[3] or match[6] or prior[:4] or str(today.year)
    year='20'+year if len(year)==2 else year
    month=match[2] or match[4] or match[5]
    if month and not 1<=int(month)<=12:
        raise ValueError
    return raw[:match.start()]+' '+raw[match.end():],year+('-'+month.zfill(2) if month else '')


def _keywords(text):
    text=re.sub(r'유한회사|주식회사|㈜|\((?:주|유)\)',' ',text)
    text=re.sub(r'(?<=산)\s+(?=\d)','',text)
    text=re.sub(r'(산\d+)\s*[-－]\s*(\d+)',r'\1-\2',text)
    text=re.sub(r'건수|몇건|몇톤|됐(?:어|나|나요|지|는지)?|했(?:어|나|나요|지|는지)?|된\s*것|몇차례|얼마지|어느정도|몇이나|조회하고싶어|거래처|산림바이오매스|허가공문|발급공문|관련\s*서류|관련\s*파일',' ',text)
    for vendor in companies.find(text):
        text=re.sub(re.escape(vendor)+r'(?:이|가|에서|의|에게|에|쪽|것)(?=\s|$|[?？])',lambda _:vendor,text)
    text=re.sub(r'발급(?:해?준|현황|받은|받았|내역|한|된|건수|이력|수량|기록|목록|량|분|실적|건)|허가(?:번호|수량|량|내역)|발급일|허가일|기간전체|전체기간|잔량(?:이|은|도)?(?:있는|남는)?|미연결|연결안된|누락|확인필요|신고확인서|발급가능한|모든|그(?:업체|현장|필지|곳|회사|거|것)|같은(?:업체|현장|필지)|그중(?:에서|에)?|어디|현재|지금|합계|합산|총량|총합|총몇|목록|내역|이력|기록|문서|다운받을수있게|다운받아|받고싶어|정도|필지|현장|업체|대해서|남는|나왔[가-힣]*|나간|중에서|중에|한번|좀|얼마나|얼만큼|얼만지|있을까|있니|있나요|되나요|인지|또한|그럼|그러면|관련된|만보여|따로|자세히|이어서|추가로|기준으로|기준',' ',text)
    result=terms(text)
    return ' '.join(w for w in result.split() if w not in ('총','있','발','가능한','가능해','없나','요','중','거야','거','줘요','내','것','이번','들','야','한','건만','건도','건이','으로','에','거는','것도','있는지','거나','했어','해줘요','회사','분','이야','거기','같은','받은','번','다른','된','있는것','거만','몇개','건은','은요','는요','인가요','주세요','해줄래','내줘','까지','해봐','내역도','거도','그리고','나'))


def _matches(row, query):
    if not fd.matches(row,query):
        return False
    # 산24-2 must never include 산24-21 or 산24-2-1.
    hay=' '.join(re.sub(r'\s+','',str(row.get(k) or '')) for k in ('site','name','permitNo','certNo'))
    for n in re.findall(r'산\d+(?:-\d+)?',query):
        if not re.search(re.escape(n)+r'(?![\d-])',hay):
            return False
    return True


def _refuse(previous, reason):
    return dict(page='alloc',field=True,title='조회 조건 확인',context=previous,arg={},message=reason,
                cite='허가·발급 원장 조회 범위',hits=[],count=None,numericMetrics={})


def ask(store,text,req):
    raw=re.sub(r'\s+','',text).rstrip('?!？.')
    previous=req.get('context') if isinstance(req.get('context'),dict) else {}
    previous=previous if previous.get('type') in _FIELDS else {}
    key=intent(raw)
    if _compare_approval(raw):
        return _approval_vs_intake(store,raw,req)
    if _EXCLUDE.search(raw) and not re.search(r'작성본|작성한',raw):
        return None
    if previous and re.search('원문|원본|관련서류|다운로드',raw):
        key='docs'
    if not key and previous and (re.search(r'^(?:그중|그럼|거기서|이번엔|그업체|같은현장|이번달|지난달|작년|올해)|[은는](?:요)?$',raw)
            or _PERIOD.fullmatch(raw) or raw in ('내역','내역도','전체','전부','전체기간','미연결','초과','목록','발급','이번달','이달','지난해','올해','작년')):
        key=previous['type']
    if not key:
        return None
    if key=='approval':
        # 허가량, 잔량, 공문 연결분은 서로 다른 집합이다.
        if re.search(r'20(?:0\d|1\d|2[0-5])년|202[0-5]이후',raw):
            return _refuse(previous,'허가 원장 조회는 2026년 이후 허가일 기준입니다. 이전 허가는 허가증 원문에서 확인하세요.')
        text=re.sub(r'2026\s*년?\s*이후',' 전체기간 ',text)
        text=re.sub(r'(?:수집\s*(?:신고|신청|허가)?\s*승인|(?:수집\s*)?허가)\s*(?:원장|총량|량|물량|수량|건수|현황|내역|합계|된\s*양)?(?:이|가|은|는|을|를|도|에)?',' ',text)
        text=re.sub(r'수집자\s*기준|요약|누적량?|얼마[가-힣]*|(?:총\s*)?몇\s*(?:톤|건|[tT])[가-힣]*|합계|어느\s*정도',' ',text)
    if re.search(r'신청인별|신청자별|수집자별|발급대상자별|수집업체별|수집자기준|신청인기준|발급자기준',raw):
        return _refuse(previous,'허가 잔량은 수집자, 발급 내역은 원장 업체 기준으로만 조회합니다.')
    # 기재일이 있는 발급·허가 원장은 특정 날짜도 조회한다.
    exact_day=None
    daypat=r'(?<![\d산-])(?:(?:(20\d{2}|\d{2})\s*(?:년|[./-])\s*)?(\d{1,2})\s*월\s*(\d{1,2})\s*일|(20\d\d)[./-](\d{1,2})[./-](\d{1,2})(?!\d)|오늘|어제|내일)'
    days=list(re.finditer(daypat,text))
    if days and len(days)==1 and key!='docs':
        m=days[0]
        today=datetime.now(timezone(timedelta(hours=9))).date()
        if m[0] in ('오늘','어제','내일'):
            exact_day=(today+timedelta(days={'오늘':0,'어제':-1,'내일':1}[m[0]])).isoformat()
        else:
            yr=m[1] or m[4] or str(today.year)
            try:exact_day=datetime(int('20'+yr if len(yr)==2 else yr),int(m[2] or m[5]),int(m[3] or m[6])).date().isoformat()
            except ValueError:return _refuse(previous,'조회 날짜가 유효하지 않습니다.')
        text=text[:m.start()]+' '+text[m.end():]
    if _UNSUPPORTED.search(re.sub(r'\s+','',text)) or len(days)>1:
        return _refuse(previous,'요청한 조건으로 합계를 확정할 수 없습니다. '+_HELP)
    old=str(previous.get('search',previous.get('q','')))[:150]
    inherited=str(previous.get('period',''))
    if not re.fullmatch(r'20\d\d(?:-(?:0[1-9]|1[0-2])(?:-\d{2})?)?',inherited):
        inherited=''
    reset=bool(re.search('전체(?!기간)|모든|전부|다른업체',raw))
    if reset:
        old=inherited=''
    # Keep word boundaries so two names and addresses stay separate.
    spaced=re.sub(r'(\d+)\s*(년|월)\s*',r'\1\2',text)
    spaced=re.sub(r'(?<=년)\s+(?=\d)','',spaced)
    for label in ('지난달','이번달','저번달','그중','그업체','그현장','그필지','같은업체','같은현장','같은필지','전체기간','올해','지난해','지난달','작년','기간전체','발급내역','발급건수','발급현황','허가잔량','발급수량','증명발급','허가량','발급공문','허가공문','허가번호','허가내역','건수'):
        spaced=re.sub(r'\s*'.join(label),label,spaced)
    try:
        clean,period=_period(spaced,'' if exact_day else inherited)
        if period and exact_day:raise ValueError
        if exact_day:period=exact_day
    except ValueError:
        return _refuse(previous,'기간은 한 번에 한 해 또는 한 달만 조회할 수 있습니다. '+_HELP)
    if re.search(r'\d+\s*(?:년|월|일|개월|분기|주간)',clean):
        return _refuse(previous,'기간 표현을 확인해 주세요. '+_HELP)
    if key=='approval' and period and period[:4]<'2026':
        return _refuse(previous,'허가 원장 조회는 2026년 이후 허가일 기준입니다. 이전 허가는 허가증 원문에서 확인하세요.')
    search=_keywords(clean)
    if not search:
        search=old
    elif old and not reset:
        if re.search('그중|거기서|여기서|같은현장|같은필지',raw):
            search=' '.join(dict.fromkeys((old+' '+search).split()))
        elif not companies.find(search) and re.search(r'[가-힣]+(?:군|시|면|읍|리|동)|산\d',search):
            vendors=companies.find(old)
            if len(vendors)==1:
                search=vendors[0]+' '+search
    if len(companies.find(search))>1:
        return _refuse(previous,'업체를 한 곳씩 지정해 주세요. '+_HELP)
    if key=='docs' and period:
        return _refuse(previous,'원문 목록의 날짜는 파일 수정일이라 승인·발급 기간으로 원문 수를 확정할 수 없습니다. 전체 기간의 원문을 요청하거나 발급 내역을 조회해 주세요.')
    scope='excess' if '초과' in raw else 'open' if re.search('남은|잔량있는|가능한|잔량이있는',raw) else ('pending' if re.search('미연결|연결안된|누락|확인필요',raw) else '')
    if scope and key!='permits':
        return _refuse(previous,'초과·미연결·남은 수량은 허가 잔량에서만 구분할 수 있습니다.')
    if not scope and key=='permits' and previous.get('type')=='permits' and previous.get('scope') in ('open','excess','pending') and not reset and not intent(raw):
        scope=previous['scope']
    q=' '.join(v for v in (search,period) if v)
    label=('허가일 ' if key in ('permits','approval') else '발급일 ')+period if period else ''
    prefix=' · '.join(v for v in (search,label) if v) or '전체'
    prefix+=' · '
    context=dict(q=q,type=key,period=period,search=search,scope=scope)
    if key=='docs':
        source=permit_source.list_permits(store=store)
        docs=[r for r in source['rows'] if _matches(r,q)]
        wanted=('벌채' if '벌채' in raw else '증명서' if '증명' in raw or '인증' in raw else '허가증' if '허가' in raw else '공문' if '공문' in raw else '신고' if '신고' in raw else '')
        if '수집허가증' in raw or '수집허가서' in raw:
            wanted='수집허가증'
        elif '발급공문' in raw:
            wanted='증명발급공문'
        elif '허가공문' in raw or '수집승인' in raw:
            wanted='수집승인공문'
        elif not wanted and previous.get('type') in ('permits','issued'):
            wanted='허가증' if previous['type']=='permits' else '증명서'
        if not wanted and previous.get('type')=='docs':
            wanted=str(previous.get('kind',''))[:20]
        context['kind']=wanted
        exact=[r for r in docs if wanted in r['kind']]
        types={r['kind'] for r in exact}
        kind=next(iter(types)) if len(types)==1 else ''
        return dict(page='permits',field=True,title=prefix+'원문',context=context,arg={'q':q,'kind':kind,'matchKind':wanted if not kind else ''},
            message=f'조건에 맞는 원문은 {len(exact):,}개입니다.' if exact else '해당 원문을 찾지 못했습니다. 업체명이나 지번 일부로 다시 검색하세요.',
            cite='수집신청서 · 미이용 인증서 폴더  /  같은 파일은 한 번만 표시',
            hits=[dict(id=r['id'],label=r.get('site') or r['name'],detail=' · '.join(a for a in (r.get('vendor'),r['kind'],r['name']) if a),download=True) for r in exact[:6]],
            count=len(exact),numericMetrics={'건수':len(exact)})
    data=fd.snapshot()
    arg=dict(tab=key,q=q,scope=scope if key=='permits' else '')
    if key=='approval':
        arg.update(tab='permits',scope='approval')
        context['scope']='approval'
    # Match the ledger's company selector. A cert's applicant or collector may differ from its company.
    firms=companies.find(search)
    if len(firms)==1 and firms[0] in search:
        arg['company']=firms[0]
    if key=='approval':
        return _approval(data,arg,context,req)
    day_field='permitDate' if key=='permits' else 'issueDate'
    rows=[r for r in fd.filtered(data,dict(arg,q=search)) if _matches(r,search)
          and (not period or str(r.get(day_field) or '')[:len(period)]==period)]
    metrics={'건수':len(rows)}
    meta=[str(data.get('source') or '발급 원장'), '최근 발급 '+str(data.get('asOf') or '–')]
    if arg.get('company'):
        meta.append('업체 기준' if key=='issued' else '수집자 기준')
    if period:
        meta.append(label)
    if not rows:
        message='일치하는 자료가 없습니다. 업체명이나 지번, 조회 기간을 확인하세요.'
    elif key=='permits':
        paired=[r for r in rows if fd.valid(r)]
        metrics['잔량 확인 건수']=len(paired)
        if not paired:
            message=f'허가 {len(rows):,}건을 찾았습니다. 발급 내역과 연결되지 않아 잔량을 확정할 수 없습니다.'
        else:
            total=lambda k:fd.tons(fd.sum_known(paired,k))
            for name,col in [('연결 기준 잔량(t)','remainingG'),('연결 허가량(t)','permitG'),('연결 발급량(t)','issuedG')]:
                if all(x.get(col) is not None for x in paired):
                    metrics[name]=total(col)
            message=f"계산 가능한 {len(paired):,}건의 잔량은 {total('remainingG')} t입니다.\n허가 {total('permitG')} t  −  발급 {total('issuedG')} t"
            excess=sum((r.get('remainingG') or 0)<0 for r in rows)
            if len(paired)+excess<len(rows):message+=f"\n근거가 부족한 {len(rows)-len(paired)-excess:,}건은 합계에서 제외했습니다."
            if excess:message+=f'\n허가량 초과 {excess}건도 잔량 합계에서 제외했습니다.'
    else:
        known=[r for r in rows if r.get('qtyG') is not None]
        message=f"발급 {len(rows):,}건 중 수량을 확인한 내역이 없습니다."
        if known:
            metrics['발급량(t)']=fd.tons(fd.sum_known(known,'qtyG'))
            metrics['수량 확인 건수']=len(known)
            message=f"발급 {len(rows):,}건, 확인된 수량은 {metrics['발급량(t)']} t입니다."
            if len(known)!=len(rows):
                message+=f" 수량 미확인 {len(rows)-len(known):,}건은 제외했습니다."
    if key=='permits' and rows and not paired and any((x.get('remainingG') or 0)<0 for x in rows):
        over=[x for x in rows if (x.get('remainingG') or 0)<0]
        metrics['초과량(t)']=fd.tons(-fd.sum_known(over,'remainingG'))
        message=f"허가량보다 발급량이 많은 {len(over)}건의 초과분은 {fd.tons(-fd.sum_known(over,'remainingG'))} t입니다. 잔량 합계에서 제외했습니다." 
    hits=[]
    for row in rows[:6]:
        n=row.get('remainingG') if key=='permits' else row.get('qtyG')
        value=('초과 '+fd.tons(-n)+' t') if key=='permits' and n is not None and n<0 else ('잔량 ' if key=='permits' else '발급 ')+fd.tons(n)+' t' if n is not None else '연결 확인'
        info=[row.get('permitNo' if key=='permits' else 'certNo'),row.get('company') or row.get('collector'),value]
        hits.append(dict(id=row['id'],label=row.get('site') or row.get('location') or '소재지 미기재',
                         detail=' · '.join(str(v) for v in info if v),download=bool(row.get('downloadable'))))
    answer=dict(page='alloc',field=True,title=prefix+('허가 잔량' if key=='permits' else '증명 발급량'),arg=arg,
                message=message,context=context,count=len(rows),numericMetrics=metrics,hits=hits,cite='  /  '.join(meta))
    if rows and req.get('group'):
        from .work_assistant import _attach_details
        _attach_details(answer,rows,key,req['group'],[])
    return answer



def _approval(data,arg,context,req):
    # 승인 집계는 현황과 같은 범위만 사용한다. 미기재는 0으로 만들지 않는다.
    rows=fd.filtered(data,arg)
    known=[r for r in rows if r.get('permitG') is not None]
    unknown=len(rows)-len(known)
    amount=fd.sum_known(known,'permitG')
    period=context.get('period') or '2026년 이후'
    if re.fullmatch('20[0-9]{2}',period):period+='년'
    title=' · '.join(v for v in (context.get('search'),'허가일 '+period,'수집 허가량') if v)
    metrics={'허가 건수':len(rows),'수량 확인 건수':len(known)}
    if amount is not None:
        metrics['수집 허가량(t)']=fd.tons(amount)
        message=f"수집 허가량 {fd.tons(amount)} t · 허가 {len(rows):,}건 중 수량 확인 {len(known):,}건"
    elif rows:
        message=f"허가 {len(rows):,}건의 수량이나 단위를 확인할 수 없어 합계를 표시하지 않았습니다."
    else:
        message='일치하는 허가 내역이 없습니다. 수집자·필지와 허가일을 확인하세요.'
    if unknown and amount is not None:
        metrics['수량 미확정 건수']=unknown
        message+=f" · 수량 미확정 {unknown:,}건"
    hints=['허가 원장에 기재된 수량입니다. 신청서 기재 승인량과 공장 입고 계근량은 별도로 집계합니다.']
    hits=[]
    for r in rows[:6]:
        value='허가 '+fd.tons(r['permitG'])+' t' if r.get('permitG') is not None else '수량 미확정'
        detail=' · '.join(str(s) for s in (r.get('permitNo'),r.get('collector'),r.get('permitDate'),value) if s)
        hits.append(dict(id=r['id'],label=r.get('site') or r.get('location') or '소재지 미기재',
                         detail=detail,download=bool(r.get('downloadable'))))
    result=dict(page='alloc',field=True,title=title,arg=arg,message=message,context=context,
                count=len(rows),numericMetrics=metrics,hits=hits,cite=data.get('source') or '수집 허가 원장')
    if rows:
        from .work_assistant import _attach_details
        _attach_details(result,rows,'approval',req.get('group'),hints)
    elif data.get('issues') and not data.get('permits'):
        result.update(message='허가 원장 연결 상태를 확인하세요. 현재 조회할 수 없습니다.',count=None)
    return result


def _compare_approval(raw):
    # 비교 질의는 한 장부에 여러 업무어를 넣어 필터링하지 않는다.
    return bool(re.search(r'수집(?:신고|허가|신청)?승인|수집허가(?!증)|허가량',raw)
        and not re.search(r'허가증|발급량|잔량|다운로드|원본|원문|계약|수금|공문찾',raw)
        and (re.search('입고|반입',raw) or
             re.search(r'[\d,]+(?:\.\d+)?만?(?:톤|[tT])',raw) and
             re.search('왜|맞|기존|만있|만나|밖에|이전|원래',raw) and not re.search('이상|이하|미만|초과',raw)))


def _approval_vs_intake(store,raw,req):
    from . import records
    from .work_assistant import _total,_show
    from datetime import datetime,timedelta,timezone
    # 연도 외 조건이 있다면 범위를 넓혀서 서로 다른 업체·기간을 비교하지 않는다.
    current=datetime.now(timezone(timedelta(hours=9))).year
    question=raw.replace('2026년이후','').replace('2026이후','').replace('올해',str(current)+'년').replace('작년',str(current-1)+'년')
    years=re.findall(r'(?<!\d)(20\d\d)년',question)
    clean=re.sub(r'(?<!\d)20\d\d년|[\d,]+(?:\.\d+)?만?(?:톤|[tT])','',question)
    clean=re.sub(
        r'수집|승인|허가|신고|원장|신청서?|공장|입고|원재료|원료|반입|기존|현재|전체|통합|'
        r'물량|중량|수량|계근|왜|이전|얼마나|얼마|된|총|량|합계|내역|원래|연결|기준|확인|다시|'
        r'한번|이것|부분|제대로|검토|비교|차이|다른|다르|틀린|틀리|안맞|원인|이유|차가|맞는|맞아|'
        r'만있는|있는게|게|넘는데|맞나|무슨|보여|알려|설명|정리|해줘|그런|이야|인가요|밖에|없어|'
        r'나요|나는|더|많아|적어|거야|해서|인데|있는|건지|인지|이랑|하고|또|그럼|그건|난다|많은|'
        r'좀|어떻게|쉽게|그리고|하나|[이은는에가을를과와도만의그한건및로서요지나야줘데좀?!？.,·/]', '',clean)
    if clean or req.get('group') or re.search('이후|이전(?:에는)?20|까지|부터',question) or len(years)>1 or (years and int(years[0])<2026):
        return _refuse({},'허가량과 입고량은 전체 또는 연도별로 비교합니다. 예) 2026년 수집 허가량과 원재료 입고량 비교')
    year=years[0] if years else ''
    arg=dict(tab='permits',scope='approval',q=year)
    date_label=year+'년' if year else '2026년 이후'
    data=fd.snapshot()
    permits=fd.filtered(data,arg)
    notes=records.current(store)
    def subset(kind):
        return [r for r in records.rows(kind,notes) if (str(r.get('sourceYear'))==year if year else (r.get('sourceYear') or 0)>=2026)]
    applications=subset('collect')
    received=[r for r in subset('inbound') if r.get('counted')]
    granted=[r for r in permits if r.get('permitG') is not None]
    linked=[r for r in applications if r['details'].get('승인 수량(t)') is not None]
    grounds=fd.sum_known(granted,'permitG')
    total=_total(r.get('tons') for r in received)
    matched=_total(r['details']['승인 수량(t)'] for r in linked)
    detail=records._weigh_metrics('inbound',received,permits,year or '2026+')
    descriptions=[
      ('수집 허가량',fd.tons(grounds) if grounds is not None else None,f'허가일 기준 {len(permits):,}건 중 수량 확인 {len(granted):,}건'),
      ('공장 원재료 입고량',_show(total) if total is not None else None,'공장 계근 기준'),
      ('입고 중 미이용 품목',_show(detail['biomassTons']) if detail.get('biomassTons') is not None else None,'입고 원장의 품목명 기준'),
      ('신청서 기재 승인량',_show(matched) if matched is not None else None,f'신청서 {len(applications):,}건 중 승인량 기재 {len(linked):,}건')]
    metrics={k+'(t)':v for k,v,_ in descriptions if v is not None}
    lines=[k+' '+(v+' t' if v is not None else '미확인')+' · '+note for k,v,note in descriptions]
    caveats=['신청서 기재 승인량은 승인 수량이 적힌 신청서만 합산합니다. 수집 허가량에 더하지 않습니다.',
             '허가일과 실제 입고일이 다르고 입고에는 다른 품목도 포함될 수 있습니다. 두 수량의 차이만으로 미승인 입고나 잔량을 판단할 수 없습니다.']
    if len(permits)>len(granted):caveats.insert(0,f'허가 {len(permits)-len(granted):,}건은 수량 또는 단위 미확정입니다.')
    caveats.extend(k+' 미확인' for k,v,_ in descriptions if v is None)
    label='허가 원장·신청서·공장 입고'
    return dict(page='alloc',field=True,title=date_label+' · 수집 허가량과 원재료 입고량',arg=arg,
                context={},hits=[],compared=True,count=len(permits)+len(received)+len(applications),
                message='\n'.join(lines+caveats),numericMetrics=metrics,summaryLines=caveats,cite=label)
