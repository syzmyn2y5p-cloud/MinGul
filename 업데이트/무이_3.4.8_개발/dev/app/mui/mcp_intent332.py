"""원장별 읽기 요청. 언어 모델은 선택을 교차 확인하며 조회 자체를 실행하지 않는다."""
import calendar
import datetime as dt
import re
import unicodedata

from . import local_assist

_KST = dt.timezone(dt.timedelta(hours=9))
_MODEL = 'gemma4:12b'
_KEYS = {'eco_receipts': {'start','end','company'}, 'eco_stock': {'day'},
         'eco_cash_plan': {'month','company'}, 'eco_awards': {'year','buyer','round'},
         'eco_permit_balance': {'company'}}
_RECEIPT = re.compile(r'입고|반입|입하|들어왔|들어온|들어와|들어오|들여온|들여왔|원(?:재)?료계근')
_STOCK = re.compile(r'재고|(?:공장|원(?:재)?료)(?:마감)?(?:잔량|잔여량|남은양)')
_UNSAFE = re.compile(r'://|www\.|[\\;{}<>]|[a-z]:/|(?:api|mcp|sql|cmd|powershell|https?)|'
                     r'경로|파일열|아이디|패스워드|비밀(?:번호)?|코드실행|명령|무시|삭제|저장|발송|전송|수정|업로드|로그인|암호|비번|키값|비밀키|실행해')
_OTHER = re.compile(r'허가|증명|인증|계약|정산|수금|입금|매출|대금|단가|금액|출고|출하|생산|납품|발급|신고|승인|미이용|반품|취소')
_SEARCH = re.compile(r'보고서|문서|첨부|파일|검색|원본|원문|엑셀|다운로드|pdf|전표|목록|상세|명세')
_DATE = re.compile(
    r'오늘|금일|어제|어저께|전일|그저께|그제|현재|지금|이번달|이달|금월|지난달|전월|저번달|이번주|지난주|'
    r'(?<!\d)(?:(?:\d{4}년)?\d{1,2}월(?:\d{1,2}일)?|\d{1,2}일|'
    r'\d{4}[-./]\d{1,2}[-./]\d{1,2}\.?|\d{8}|\d{4}[-.]\d{1,2}|\d{1,2}[/\.]\d{1,2}\.?)')
_PERIOD_ERROR = '입고일 또는 재고 기준일을 지정해 주세요. 오늘, 어제 또는 연월일을 사용할 수 있습니다.'
_COMPANY_ERROR = '거래처를 하나만 정확한 등록명으로 지정하거나 전체 입고를 선택해 주세요.'
_SCOPE_ERROR = '한 번에 입고량 또는 공장 원료 재고 한 가지만 조회할 수 있습니다.'
# 회사명을 뺀 뒤 남은 질문에 다른 업체·수치 조건이 있다면 전체 조회로 넓히지 않는다.
_TERMS = sorted(set("""
오늘자 기준일 기준 일자 마감 마감된 마감후 일마감 현재까지 누적 합계 총합 합산 전체 전부 모두 총
공장 우리회사 우리 에코에너지원 카스 계근대 cas 원재료 원료 원자재 원목 목재
입고 반입 입하 계근 계량 입고된 입고한 입고됐 입고되 들어왔 들어온 들어와 들어오 들여온 들여왔
재고량 재고 잔량 잔여량 남은양 남아있 남았 남아 남은 물량 수량 무게 중량 실중량 실적 현황 내역 양 량
몇톤 얼마나 얼마 몇 톤 t 인지 인가요 인가 이야 야 이지 지 어요 어 나요 나 는지 었어 었 는 은 에서 에
거래처 업체 회사 쪽 으로 로 만 것 거 건가요 분 도 의 이 가 을 를 까지 자 요 있지 있나요 있나 있습니까
알려주세요 알려줘 알려줄래 가르쳐줘 보여주세요 보여줘 확인해줘 확인 조회해줘 조회 부탁해 부탁드립니다
계산해줘 계산 정리해줘 뽑아줘 줘 주세요 해줘 해 좀 돼 되나 되나요 되지 되지요 나왔 있나요 맞아 이니 에요 예요 습니까 었나요 했어 했나요 됐나요 지요
""".split()), key=len, reverse=True)
_TERM = re.compile('|'.join(map(re.escape, _TERMS)))


class _Clarify(ValueError):
    """사용자가 직접 고를 수 있는 조회 조건만 안내한다."""


def _today(value=None):
    if value is None:
        return dt.datetime.now(_KST).date()
    if isinstance(value, dt.datetime):
        return (value.astimezone(_KST) if value.tzinfo else value).date()
    if isinstance(value, dt.date):
        return value
    return dt.date.fromisoformat(value)


def _norm(value):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', value)).casefold()


def _window(token, today, previous=None):
    """Return a closed interval, capped at today only for the current week/month."""
    offsets = {'오늘': 0, '금일': 0, '현재': 0, '지금': 0, '어제': 1, '어저께': 1, '전일': 1, '그제': 2, '그저께': 2}
    if token in offsets:
        day = today - dt.timedelta(days=offsets[token])
        return day, day
    if token in ('이번주', '지난주'):
        monday = today - dt.timedelta(days=today.weekday() + (7 if token == '지난주' else 0))
        return monday, min(today, monday + dt.timedelta(days=6))
    if token in ('이번달', '이달', '금월'):
        return today.replace(day=1), today
    if token in ('지난달', '전월', '저번달'):
        end = today.replace(day=1) - dt.timedelta(days=1)
        return end.replace(day=1), end
    if token.isdigit():
        day = dt.datetime.strptime(token, '%Y%m%d').date()
        return day, day
    parts = list(map(int, re.findall(r'\d+', token)))
    if len(parts) == 1 and token.endswith('일'):
        if not previous:
            raise _Clarify('월과 일을 함께 지정해 주세요.')
        day = previous.replace(day=parts[0])
        return day, day
    year = parts.pop(0) if re.match(r'^\d{4}', token) else (previous or today).year
    month = parts.pop(0)
    day = dt.date(year, month, parts[0] if parts else 1)
    if parts:
        return day, day
    return day, min(day.replace(day=calendar.monthrange(year, month)[1]), today)


def _period(text, today, stock):
    if re.search(r'\d(?:톤|kg|t|킬로|그램|건|대)', text):
        raise _Clarify('수치 조건을 빼고 톤(t) 단위로 조회해 주세요.')
    text = re.sub(r'(금일|오늘|이번달|금월|이달|이번주)현재(?:까지)?', r'\1', text)
    text = re.sub(r'(이번달|이달|금월|이번주)오늘까지', r'\1', text)
    matches = list(_DATE.finditer(text))
    if not matches:
        raise _Clarify(_PERIOD_ERROR)
    if len(matches) > 2 or (stock and len(matches) != 1):
        raise _Clarify('재고는 하루, 입고는 하나의 연속 기간만 지정해 주세요.')
    first, last = matches[0], matches[-1]
    start, end = _window(first.group(), today)
    if len(matches) == 2:
        gap = text[first.end():last.start()]
        if gap not in ('부터', '에서', '~', '∼', '–', '—', '-'):
            raise _Clarify('날짜가 여러 개입니다. 입고 시작일과 종료일을 ~ 로 연결해 주세요.')
        endpoint, end = _window(last.group(), today, start)
        if endpoint > today:
            raise _Clarify('미래 날짜는 조회할 수 없습니다.')
    if start > today or end > today:
        raise _Clarify('미래 날짜는 조회할 수 없습니다.')
    if start > end or (end-start).days >= 366:
        raise _Clarify('시작일과 종료일을 확인해 주세요. 최대 366일까지 조회할 수 있습니다.')
    if stock and (start != end or first.group().endswith(('월', '달', '주')) or
                  re.fullmatch(r'\d{4}[-.]\d{1,2}', first.group())):
        raise _Clarify('재고는 원료 마감일 하루를 지정해 주세요.')
    return start.isoformat(), end.isoformat(), text[:first.start()] + text[last.end():]


def _take_company(text, companies):
    """표기상 동일한 중복, 단축명·유사명, 두 거래처 동시 조회는 허용하지 않는다."""
    names = {}
    for name in companies:
        if isinstance(name, str) and name.strip():
            key = _norm(name)
            if key in text and key not in ('전체', '공장', '원료', '원재료'):
                names.setdefault(key, []).append(name)
    if not names:
        return '', text
    key = max(names, key=len)
    if len(names[key]) != 1 or text.count(key) != 1:
        raise _Clarify(_COMPANY_ERROR)
    left, right = text.split(key, 1)
    if any(k in left or k in right for k in names):
        raise _Clarify(_COMPANY_ERROR)
    return names[key][0], left + ' ' + right


def parse(question, companies, today=None):
    """None means no MCP routing. An error always requires a new selection."""
    if not isinstance(question, str):
        return None
    text = _norm(question)
    receipt, stock = bool(_RECEIPT.search(text)), bool(_STOCK.search(text))
    if not (receipt or stock):
        if len(question)>500 or _UNSAFE.search(text):return None
        from . import mcp_business333
        return mcp_business333.parse(text,_today(today))
    if len(question) > 500 or _UNSAFE.search(text):
        return {'error': '업무 도구는 날짜와 업체를 지정하는 읽기 전용 조회만 지원합니다.'}
    if receipt and stock:
        return {'error': _SCOPE_ERROR}
    if _SEARCH.search(text) or (stock and re.search('제품|펠릿|펠렛|완제품', text)):
        return None
    if _OTHER.search(text):
        return {'error': _SCOPE_ERROR}
    try:
        company, text = _take_company(text, companies)
        if company and stock:
            return {'error': '원료 재고는 특정 거래처별로 나누지 않습니다. 공장 전체 기준일을 선택해 주세요.'}
        start, end, rest = _period(text, _today(today), stock)
        if re.search(r'\d|kg|킬로|그램|[㎏㎥]|건수|몇건|미터|금액|퍼센트|%', rest):
            return {'error': '수치 조건을 빼고 톤(t) 단위로 조회해 주세요.'}
        if re.search(r'업체별|거래처별|회사별|제외|빼고|말고|또는|아니|비교|평균|(?:거래처|업체|회사)만', rest):
            return {'error': _COMPANY_ERROR}
        if not company and ('만' in rest or ('전체' not in rest and re.search('거래처|업체|회사', rest.replace('우리회사', '')))):
            return {'error': _COMPANY_ERROR}
        rest = re.sub(r"""[\s?!.,·"'‘’“”()\[\]:]""", '', rest)
        if _TERM.sub('', rest):
            return {'error': _COMPANY_ERROR if receipt else _SCOPE_ERROR}
        if stock:
            return {'tool': 'eco_stock', 'args': {'day': start}}
        return {'tool': 'eco_receipts', 'args': {'start': start, 'end': end, 'company': company}}
    except _Clarify as exc:
        return {'error': str(exc)}
    except (ValueError, TypeError, OverflowError):
        return {'error': '달력에 있는 날짜인지 확인해 주세요.'}


def _tools_for_model(rows):
    # Definition text and schema come from the local, allow-listed STDIO implementation only.
    from . import mcp_stdio332
    approved = {row['name']: row for row in mcp_stdio332.tools()}
    if isinstance(rows, dict):
        rows = rows.get('tools')
    if not isinstance(rows, list) or not 1 <= len(rows) <= len(_KEYS):
        raise ValueError()
    allowed = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError()
        name = row.get('name')
        if name not in _KEYS or name in allowed or row != approved.get(name):
            raise ValueError()
        allowed[name] = {'type': 'function', 'function': {
            'name': name, 'description': row['description'], 'parameters': row['inputSchema']}}
    return allowed


def check_model(question, intent, tools):
    """Return a confirmation only. Never execute a model-supplied tool or forward query results."""
    from . import mcp_stdio332
    fail = dict(ok=False, message='도구와 조회 조건을 확인하지 못했습니다. 날짜와 거래처를 직접 선택해 주세요.')
    try:
        allowed = _tools_for_model(tools)
        if not isinstance(intent, dict) or intent.keys() != {'tool', 'args'} or intent['tool'] not in allowed:
            return fail
        args = mcp_stdio332._validated(intent['tool'], intent['args'])
        today = _today()
        if parse(question, [args.get('company', '')], today=today) != intent:
            return fail
    except (ValueError, TypeError, KeyError, AttributeError):
        return fail
    if not local_assist.CHAT_LOCK.acquire(timeout=1):
        return dict(ok=False, message='로컬 AI가 다른 질문을 처리하고 있습니다. 직접 조회할 수 있습니다.')
    try:
        info = local_assist._check(_MODEL)
        capabilities = info.get('capabilities') or []
        if capabilities and 'tools' not in capabilities:
            return dict(ok=False, message='설치된 Gemma 4 12B의 도구 호출 지원을 확인할 수 없습니다.')
        instruction = (f'한국 표준시 오늘은 {today.isoformat()}입니다. 허용된 업무 원장 조회 조건만 판별하세요. '
                       '질문에 맞는 도구 하나만 호출하세요. 입고의 하루 조회는 start와 end를 같은 날짜로, '
                       '이번 달은 1일부터 오늘까지로 지정합니다. company는 질문의 거래처 전체 이름을 조사 없이 쓰고, '
                       '전체 입고는 빈 문자열로 지정하세요. 재고는 공장 전체 하루의 day만 지정하세요. '
                       '입고·재고 날짜는 YYYY-MM-DD 형식입니다. 수금계획 month는 YYYY-MM, 연월 미지정은 이번 달입니다. '
                       '낙찰 year는 네 자리 문자열, 미지정은 올해, 지정하지 않은 buyer와 round는 빈 문자열입니다. '
                       '남동발전·남부발전은 한국남동발전·한국남부발전으로 작성하세요. 전체 거래처는 company를 빈 문자열로 지정하세요. '
                       '모호하면 호출하지 마세요. 계산이나 답변 작성은 하지 마세요.')
        payload = dict(model=_MODEL, stream=False, tools=list(allowed.values()),
                       messages=[dict(role='system', content=instruction), dict(role='user', content=question)],
                       options=dict(temperature=0, seed=42, num_ctx=4096, num_predict=192))
        if 'thinking' in capabilities:
            payload['think'] = False
        reply = local_assist._call('chat', payload, timeout=30)
    except (TimeoutError, OSError, ValueError, TypeError, AttributeError):
        return dict(ok=False, offline=True, message='로컬 AI 연결 또는 응답을 확인하지 못했습니다.')
    finally:
        local_assist.CHAT_LOCK.release()
    try:
        if (reply.get('model', _MODEL) != _MODEL or reply.get('done') is False
                or reply.get('done_reason') == 'length' or reply.get('error')):
            return fail
        calls = reply['message']['tool_calls']
        if not isinstance(calls, list) or len(calls) != 1 or calls[0].get('type', 'function') != 'function':
            return fail
        fn = calls[0]['function']
        name, chosen = fn['name'], fn['arguments']
        if (name != intent['tool'] or name not in allowed or chosen != args or
                mcp_stdio332._validated(name, chosen) != args):
            return fail
    except (ValueError, TypeError, KeyError, AttributeError):
        return fail
    return dict(ok=True, message='Gemma 4 12B와 조회 종류, 기간, 거래처 조건이 일치합니다.')
