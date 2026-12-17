"""업무 용어와 동의어는 보정하되, 원문에 없던 업체·필지·기간은 넣지 않는다."""
from datetime import datetime, timedelta, timezone
import re

from . import local_assist

_ALIASES = (
    (r'(?i:SGC)(?:\s*에너지)?|에스지씨\s*에너지', '에스지씨에너지'),
    (r'(?:한국\s*)?남동\s*발전|(?i:\bKOEN\b)', '남동발전'),
    (r'(?:씨지앤|씨지엔|(?i:CGN))\s*(?:대산\s*전력)?', 'CGN'),
    (r'한화\s*에너지', '한화에너지'),
)

def contract_terms(text):
    now = datetime.now(timezone(timedelta(hours=9)))
    for key, shift in [('올해|금년',0),('작년|지난해',-1),('내년',1)]:
        text = re.sub(key, f' {now.year+shift}년 ',text)
    for key, shift in [('이번\\s*달|이달',0),('지난\\s*달|전월',-1)]:
        y,m=divmod(now.year*12+now.month-1+shift,12)
        text = re.sub(key, f' {y}년 {m+1}월 ',text)
    for alias, replacement in _ALIASES:
        text = re.sub(alias, ' '+replacement+' ',text)
    text = re.sub(r'(?<!\d)(?:(20\d\d)\s*년\s*)?(\d{1,2})\s*월',lambda a:f' {a[1] or now.year}-{int(a[2]):02d} ', text)
    text = re.sub(r'(?<!\d)(20\d\d)\s*년',r' \1 ',text)
    text = re.sub(r'(?<=시스템)이(?=\s|$)|(?<=파워)가(?=\s|$)|(?<=에너지)가(?=\s|$)|(?<=발전)이(?=\s|$)|(?<=산업개발)이(?=\s|$)|(?<!\S)건들(?=\s|$)',' ',text)
    text = re.sub(r'(?i:\bSP\s*0?(\d{1,2})(?!\d))',lambda m:'SP'+m[1].zfill(2),text)
    text = re.sub(r'체결(?:한|된)?|맺(?:은|었던)|계약\s*한|계약\s*된|발주처|거래처|계약자|공급사|계약\s*단가|단가(?:가|는|를|도|랑)?|계약\s*건(?:들)?(?=\s|$)|톤당|각각|건별|계약별|수량과|수량이|총\s*금액(?:이|은)?|총\s*수량(?:이|은)?',' ',text)
    text = re.sub(r'(?<=[가-힣])(?:이랑|하고)(?=\s|$)|(?<=계약)(?:이|가|에)(?=\s|$)', ' ',text)
    text = re.sub(r'계약(?:서)?\s*(?:물량|수량|금액|총액|규모|톤수|량|액|건수|현황표?)',' 계약 ',text)
    text = re.sub(r'얼마(?:나|야|예요|지|인가요|인지|일까|인가)?|몇\s*(?:건|톤|개|원)|금액|수량|총액|물량|톤수|건수|총합|합산|합계|그래프|통계|요약(?:해)?(?:줘|주세요)?|정리(?:해)?(?:줘|주세요)?|검색|봐줘|계약일\s*기준|부가세\s*포함|[?？!]',' ',text)
    text = re.sub(r'(?<=[가-힣])(?:에서|으로|하고|이랑|은|는|의|도|만|과|와|을|를)(?=\s|$)', ' ', text)
    return ' '.join(w for w in text.split() if w not in {'은','는','가','이','에','의','에서','하고','일','요','로','이야','까지','쯤','야','요약','총','전체','좀','좀더','줘','해주세요','해줘','인지','돼','돼요','맞아','지금'})

def _human(text):
    pairs = (
        (r'(?:돈이?\s*)?입금\s*(?:이\s*)?(?:들어온|됐[가-힣]*|된|받은)|수금\s*(?:받은|된|한)\s*(?:금액|것)?',' 수금 완료 '),
        (r'받을\s*돈|들어올\s*돈|입금\s*예정|수금\s*예정액',' 수금 예정 '),
        (r'(?:공장(?:에서|을)\s*)?(?:나간|내보낸|실어\s*보낸)\s*(?:제품|물건|양|물량)?',' 출하 '),
        (r'(?<!입금 )들어온\s*(?:원료|물건|재료|양|물량)|공장에\s*들어온|들어온(?=\s*원목)',' 입고 '),
        (r'원목이(?=\s*(?:몇|얼마|총))','원목 '),
        (r'(?:얼마나|얼마)\s*(?:되는지|됐어|되나요|되는거야|됐나|돼요?)',' 얼마 '),
        (r'(?:쪽에|쪽으로|으로)\s*(?=출하|납품)',' '),
    )
    for pat,repl in pairs:
        text=re.sub(pat,repl,text)
    return ' '.join(text.split())


_LOCAL = local_assist.LOCAL_MODELS


def model_for_request(preferred):
    # 기존 창에서 보내는 구버전 요청도 외부로 전달하지 않는다.
    if preferred is None or preferred=='':
        return '', ''
    if not isinstance(preferred,str) or preferred not in _LOCAL:
        raise ValueError('이 PC에서 사용할 담당 AI를 다시 선택하세요.')
    if preferred==_LOCAL[-1]:
        preferred=_LOCAL[0]
    try:
        model=local_assist.resolve_model(preferred)
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError):
        model=''
    if model not in _LOCAL:
        return '', 'Ollama 연결 대기'
    note='' if model==preferred else '임시 사용'
    return model, note


def _given(text):
    compact=re.sub(r'\s+','',text)
    if re.search('수금|입금|미수금', compact):return '수금'
    if re.search('계약|기성|준공',compact):return '계약'
    if re.search('입고|반입',compact):return '입고'
    if re.search('출하|출고|납품',compact):return '출하'
    if re.search('작성|새신청|만들어|보고서',compact):return '작성'
    from . import field_assist
    if key:=field_assist.intent(compact):
        return {'approval':'수집 허가량','issued':'증명 발급량','permits':'허가 잔량','docs':'허가증'}.get(key,'원문')
    if '통계' in compact:return '통계'
    return ''

def prepare(question, model, context, response=None):
    original=_human(_spoken(question))
    compact=re.sub(r'[\s?？!]','',original)
    if context.get('type') in ('issued','permits','approval') and re.fullmatch(r'(?:그럼|그러면|그중)?(?:월별|업체별|거래처별)(?:로|은|는|도|요|정리|보여줘|알려줘|해줘)*',compact):
        original={'issued':'증명 발급량 ','approval':'수집 허가량 ','permits':'허가 잔량 '}[context['type']]+original
    if context.get('type') in ('contracts','operations') and re.fullmatch(r'(?:그럼|그러면|그중)?(?:월별|업체별|거래처별|계약자별|발주처별|품목별)(?:로|은|는|도|요|정리|보여줘|알려줘|해줘)*',compact):
        previous=str(context.get('last') or '')[:145]
        if previous and _given(previous):
            original=previous+' '+original
    if context.get('type')=='operations' and re.fullmatch(r'(?:그럼|그러면|그중)?(?:이번달|지난달|다음달|올해|작년|(?:20)?\d{2}년(?:\d{1,2}월)?|\d{1,2}월)(?:은|는|만|도|요)*',compact):
        period=re.sub(r'그중|그럼|그러면|[은는만도요]+$','',compact)
        prior=str(context.get('q') or '')[:160]
        if re.search(r'입고|출하|수금|입금|출고',prior):
            original=prior+' '+period
    if context.get('type')=='contracts' and not _given(original):
        if re.fullmatch(r'(?:그중|그럼|그러면)?(?:이번달|지난달|올해|작년|(?:20)?\d{2}년(?:\d{1,2}월)?|\d{1,2}월)(?:은|는|만|도|요)*',compact):
            who=re.sub(r'(?<!\S)20\d\d(?:-\d\d)?(?=\s|$)',' ',str(context.get('q') or '')[:120])
            period=re.sub('그중|그럼|그러면|[은는만도요]+$','',compact)
            original=f'{who} {period} 계약'
        elif re.fullmatch(r'[가-힣A-Za-z0-9]+(?:은|는|도)(?:요)?',compact):
            original=re.sub(r'(?:은|는|도)(?:요)?$','',compact)+' 계약'
    if not model:
        return original, ''
    model, status = model_for_request(model)
    if not model:
        return original, status+' · 원장을 직접 조회했습니다.'
    try:
        hint=local_assist.parse_question(question,model)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError):
        return original, local_assist.model_label(model)+' 응답을 확인하지 못해 일반 검색으로 조회했습니다.'
    if response is not None:
        response['respondedModel']=model
        response['modelNotice']=status
    explicit=_given(original)
    intent=hint['intent']
    if explicit=='수집 허가량':
        return original,local_assist.model_label(model)+' · 수집 허가 원장 조회'
    if explicit:
        label=local_assist.model_label(model)
        return original, (label+' 분류보다 질문에 명시한 조건을 우선했습니다.' if explicit!=intent else label+' · '+intent)
    if intent=='기타' or re.search('신청|계근|입고|출하|잔량|보고서|지워|삭제|보내|발송',original):
        return original,'질문의 표현을 그대로 검색했습니다.'
    # 금액, 날짜, 수종, 업체, 지번을 놓치는 조건 축약을 막는다.
    if intent not in ('허가 잔량','증명 발급량','허가증','증명서 원본','계약','입고','출하','수금','환경업무','과거 구매','파일 찾기'):
        return original,''
    terms=hint['terms']
    rest=question
    for word in sorted(terms,key=len,reverse=True):
        rest=rest.replace(word,' ')
    rest=re.sub(r'몇|얼마[가-힣]*|어느|어떻게|되[가-힣]*|나가[가-힣]*|나갔[가-힣]*|보냈[가-힣]*|들어왔[가-힣]*|주고받은|체결[가-힣]*|남았[가-힣]*|받은|남은|물량|금액|수량|대금|거래|요약[가-힣]*|보여[가-힣]*|알려[가-힣]*|정리[가-힣]*|해줘|줄래|인가요|했어|[?？!.,]',' ',rest)
    residue=[w for w in rest.split() if w not in ('은','는','이','가','을','를','에','에서','쪽에','한테','까지','으로','도','의','로','만','건','톤','원','개','좀','총','더','걸','게','야','지','죠','줘','요')]
    if not terms or residue or re.search(r'\d',rest):
        return original+' '+intent, 'AI가 분류한 업무 · '+intent+'  |  원문 조건 유지'
    return ' '.join([*terms,intent]), 'AI가 분류한 업무 · '+intent+'  |  '+' · '.join(terms)


_BREAKDOWN=re.compile(r'수집자\s*별|월\s*별|매\s*달|달\s*별|월\s*마다|거래처\s*별|업체\s*별|회사\s*별|납품처\s*별|공급사\s*별|발주처\s*별|계약자\s*별|품목\s*별|현장\s*별')
_RANK=re.compile(r'(?:(?:어느|어떤)\s*)?(?:거래처|업체|회사|발전사|납품처)(?:가|는|별)?\s*(?:가장|제일)\s*많이|(?:제일|가장)\s*(?:많은|많이|큰)\s*(?:업체|거래처|회사|납품처)|(?:상위\s*\d{1,2}\s*(?:개|곳|군데|위)?|순위|많은\s*순)')
_COMPARE=re.compile(r'(?<!\d)(\d{1,2})\s*월\s*(?:이랑|하고|과|와|대비|vs|VS|,)\s*(\d{1,2})\s*월')

def _spoken(text):
    # 말투만 정리한다. 숫자와 회사 이름, 원료·품목 조건은 임의로 줄이지 않는다.
    text=re.sub(r'이맥스\s+(파워|시스템)',r'이맥스\1',text)
    text=re.sub(r'(?<=\d)\s+(?=[년월일])','',text)
    text=re.sub(r'(?:입금\s*)?받아야\s*(?:하는|할|될)\s*(?:돈|금액|대금)(?:이|은)?|입금\s*받을\s*돈',' 수금 예정 ',text)
    text=re.sub(r'입금(?:된|됐던|받은|이\s*된)?\s*(?:돈|금액)|수금\s*(?:한|된)\s*(?:돈|금액)|받은\s*돈',' 수금 완료 ',text)
    text=re.sub(r'입금(?:됐어|됐지|됐나|받았어|된|했어|확인)|수금됐[가-힣]*',' 수금 완료 ',text)
    text=re.sub(r'입금(?:\s*예정|\s*계획)|입금될|들어올\s*대금|받을\s*대금',' 수금 예정 ',text)
    text=re.sub(r'입금(?=\s|$|액|[?？])','수금',text)
    if re.search('수금|입금|받을\\s*돈',text):
        text=re.sub(r'(?:예정|계획)\s*(?:및|과|하고|·|,|/|이랑|과의)?\s*완료|완료\s*(?:및|과|하고|·|,|/|이랑|와)?\s*예정','계획',text)
        text=re.sub(r'(?:수금|입금)\s*(예정|완료)\s*(?:금액|대금|돈|액)',' 수금 \\1 ',text)
        text=re.sub(r'계획표|예정일정|예정분','계획',text)
    if re.search(r'물량|몇\s*톤|제품|펠[릿렛]|칩|원료|원목|공장',text) and not re.search('수금|입금|계약|발송|메일|문자',text):
        text=re.sub(r'보냈(?:어|는지|었어|지|나|나요)?|내보냈(?:어|지|나)?|보낸|나갔(?:어|는지|지|나)?',' 출하 ',text)
        text=re.sub(r'들어왔(?:어|는지|지|나|나요)?|반입(?:한|된)?',' 입고 ',text)
    text=re.sub(r'(?:출하|출고|납품)(?:했던|했어|했나|했지|했고|됐어|됐지|됐나|됐는지|한|된)(?=\s|$|[?？])','출하',text)
    text=re.sub(r'입고(?:했던|했어|했나|했지|했고|됐어|됐지|됐나|됐는지|한|된)(?=\s|$|[?？])','입고',text)
    if re.search(r'들어온|입고|출하|납품|수금|출고|나간|증명|잔량|계약|발급|반입',text):
        text=re.sub(r'(?<=[가-힣])(?:쪽으로|쪽에|한테|에게)(?=\s|$)', ' ',text)
        text=re.sub(r'(?<=[가-힣])로(?=\s*(?:펠[릿렛]|목재칩|제품|몇|출하|납품))',' ',text)
        text=re.sub(r'(?<=톤)(?:이야|인데|이더라|인가요|인지|이었어|이었지|이니|일까|이나)|(?<=원)(?:이야|인가요|인지|이었지|이니|일까)','',text)
        text=re.sub(r'(?:원료|제품|목재칩|펠릿|펠렛|수량|입고량|출하량|납품량|총액|금액)(?:이|가|을|를|은|는|도)(?=\s|$|[?？])',lambda m:m[0][:-1],text)
        text=re.sub(r'총\s*몇\s*(?:건|톤|원|대|개)|(?:이거|한번|좀|다시)\s*(?=정리|알려|보여)|(?:해줄래|해줘요|부탁해요|알려줄래)(?:요)?(?=\s|$|[?？])',' ',text)
    if re.search('증명|잔량|발급',text) and not re.search(r'[~∼～]|(?:년|월|일)\s*(?:까지|부터|이후|이전)',text):
        text=re.sub(r'누적(?:량)?',' ',text)
    if re.search(r'증명|잔량|발급|허가',text):
        text=re.sub(r'받을\s*수\s*있는\s*(?:양|수량|물량)(?:이|을|은)?', ' 잔량 ',text) if not re.search('더\\s*발급',text) else text
        text=re.sub(r'발급\s*받(?:았[가-힣]*|은)|발급\s*된\s*양','발급량',text)
        text=re.sub(r'(?:발급량|잔여량|잔량)\s*양(?:은|이|을)?',lambda m:m[0].split('양')[0],text)
        text=re.sub(r'더\s*발급\s*받을\s*수\s*있는\s*(?:양|수량|물량)(?:은|이|을)?',' 잔량 ',text)
        text=re.sub(r'(?<![가-힣])양(?:은|이|을)?(?=\s|[?？]|$)',' ',text)
    return ' '.join(text.split())


def breakdown(text):
    # 사용자가 지정한 분류와 장부 조회 조건을 분리한다.
    compact=re.sub(r'\s+','',text)
    if _given(text) not in ('수금','계약','입고','출하','허가 잔량','증명 발급량','수집 허가량'):
        return text,{}
    dims=[]
    for match in _BREAKDOWN.finditer(text):
        v=match[0].replace(' ','')
        name='site' if v=='현장별' else 'month' if v in ('월별','매달','달별','월마다') else 'item' if v=='품목별' else 'supplier' if v in ('계약자별','공급사별') else 'company'
        if name not in dims:dims.append(name)
    if 'site' in dims and _given(text) not in ('허가 잔량','증명 발급량','수집 허가량'):return text,{}
    if 'item' in dims and _given(text) in ('허가 잔량','증명 발급량','수집 허가량'):return text,{}
    rank=_RANK.search(text)
    top=0
    if rank:
        n=re.search(r'상위\s*(\d+)',rank[0])
        top=min(int(n[1]),99) if n else 1 if re.search('가장|제일',rank[0]) else 99
        if not dims:dims=['company']
    if re.search('언제',text) and _given(text) in ('입고','출하') and not dims:
        dims=['month'];text=text.replace('언제',' ')
    cmp=_COMPARE.search(text)
    if cmp and abs(int(cmp[1])-int(cmp[2]))==1 and _given(text) in ('입고','출하','수금'):
        left,right=sorted([int(cmp[1]),int(cmp[2])])
        text=text[:cmp.start()]+f'{left}월~{right}월 '+text[cmp.end():]
        if 'month' not in dims:dims.insert(0,'month')
    if not dims:return text,{}
    clean=_RANK.sub(' ',text)
    clean=re.sub(r'(?:거래처|업체|납품처|회사)(?:가|는)?(?=\s*(?:어디|어느|알려|보여|[?？]|$))',' ',clean)
    clean=_BREAKDOWN.sub(' ',clean)
    clean=re.sub(r'(?<!\S)(?:각|각각|그럼|그중|으로|순|맞춰서|로|로는|로도|도|은|는|은요|는요|요|나눠서|나눠|나누어|따로|구분해|해서|하고)(?=\s|$|[?？])',' ',clean)
    clean=re.sub(r'비교(?:해서|해줘|해|표)?|정리(?:해서|해줘|해)?|알려(?:줘|주세요)|보여(?:줘|주세요)|[?？]',' ',clean)
    return ' '.join(clean.split()),dict(dims=dims,top=top,byMoney=bool(re.search('금액|계약액|단가|매출|대금|수금|입금',compact)))


