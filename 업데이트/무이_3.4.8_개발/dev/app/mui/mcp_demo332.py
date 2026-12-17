"""통합관리의 독립 MCP 연결 테스트. 업무 원장에 접근하지 않으며 선택한 무루 시험만 기존 PC 내 모델로 연결한다."""
import json
from pathlib import Path
import subprocess
import sys
from threading import Lock

_NOTICE = '가상 시험 전용 · 회사 실적 아님'
_INFO = {'name': 'eco-demo', 'version': '1.0.0'}
_VERSIONS = ('2026-07-28', '2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05')
_PROTOCOL = 'io.modelcontextprotocol/protocolVersion'
_CAPS = {'tools': {'listChanged': False}}
_RECEIPTS, _STOCK = 'eco_receipts_demo', 'eco_stock_demo'
_D1, _D2 = '2026-12-01', '2026-12-02'
_ALL, _A, _B = '전체', '가상목재', '가상목재유통'
# 첨부 시험의 가상 전표. 중량은 정수 kg이며 결과 표시 때만 t로 변환한다.
_TICKETS = (
    ('T01', _D1, _A, 10000, '정상'),
    ('T02', _D1, _A, 2000, '정상'),
    ('T03', _D1, _A, 5000, '예정'),
    ('T04', _D1, _A, 7000, '취소'),
    ('T05', _D1, _B, 20000, '정상'),
    ('T06', _D2, _B, 12340, '정상'),
)
_LOCK = Lock()
_LIMIT = 8192


def _tool(name, description, **properties):
    return dict(name=name, description=_NOTICE+'. '+description,
                inputSchema=dict(type='object', properties=properties, required=list(properties),
                                 additionalProperties=False),
                annotations=dict(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False))


_DATE = dict(type='string', enum=[_D1, _D2], description='시험 날짜')
_COMPANY = dict(type='string', enum=[_ALL, _A, _B], description='업체명 전체 일치. 합계는 전체를 선택')
_TOOLS = [
    _tool(_RECEIPTS, '원료 입고일 기준 정상 전표의 합계와 제외 건을 조회한다.', date=_DATE, company=_COMPANY),
    _tool(_STOCK, '기준일의 공장 전체 원료 재고 잔량과 마감 상태를 조회한다. 입고량과 별도이다.', date=_DATE),
]


def _answer(tool, args):
    props = tool['inputSchema']['properties']
    if not isinstance(args, dict) or args.keys() != props.keys():
        return None
    if any(args[key] not in spec['enum'] for key, spec in props.items()):
        return None
    base = dict(notice=_NOTICE, date=args['date'], unit='t')
    if tool['name'] == _STOCK:
        closed = args['date'] == _D1
        return dict(base, scope='공장 전체', stock_t='47.50' if closed else None,
                    state='마감 확정' if closed else '재고 자료 없음', source='S01' if closed else None)
    included, excluded, kg = [], [], 0
    for ticket, date, vendor, weight, state in _TICKETS:
        if date != args['date'] or args['company'] not in (_ALL, vendor):
            continue
        if state == '정상':
            included.append(ticket)
            kg += weight
        else:
            excluded.append(dict(id=ticket, reason=state))
    return dict(base, company=args['company'], count=len(included),
                receipts_t=f'{kg/1000:.2f}' if included else None,
                state='정상 전표 집계' if included else '해당 전표 없음', included=included, excluded=excluded)


def _error(rid, code, message, **extra):
    return dict(jsonrpc='2.0', id=rid, error=dict(code=code, message=message, **extra))


def _handle(request):
    if not isinstance(request, dict):
        return _error(None, -32600, 'Invalid Request')
    rid, method = request.get('id'), request.get('method')
    if request.get('jsonrpc') != '2.0' or not isinstance(method, str) or type(rid) not in (int, str, type(None)):
        return _error(None, -32600, 'Invalid Request')
    if 'id' not in request:
        return None
    params = request.get('params', {})
    if not isinstance(params, dict) or not isinstance(params.get('_meta', {}), dict):
        return _error(rid, -32602, 'Invalid params')
    version = params.get('_meta', {}).get(_PROTOCOL)
    if version is not None and version != _VERSIONS[0]:
        return _error(rid, -32022, 'Unsupported protocol version', data=dict(supported=_VERSIONS, requested=version))

    def result(**data):
        if method == 'server/discover' or version == _VERSIONS[0]:
            data.update(resultType='complete', _meta={'io.modelcontextprotocol/serverInfo': _INFO})
        return dict(jsonrpc='2.0', id=rid, result=data)

    if method == 'initialize':
        requested = params.get('protocolVersion')
        return result(protocolVersion=requested if requested in _VERSIONS[1:] else _VERSIONS[1],
                      serverInfo=_INFO, capabilities=_CAPS, instructions=_NOTICE)
    if method == 'server/discover':
        return result(supportedVersions=_VERSIONS, capabilities=_CAPS, instructions=_NOTICE)
    if method == 'ping':
        return result()
    if method == 'tools/list':
        return result(tools=_TOOLS)
    if method == 'tools/call':
        tool = next((spec for spec in _TOOLS if spec['name'] == params.get('name')), None)
        if tool is None:
            return _error(rid, -32602, 'Unknown tool')
        data = _answer(tool, params.get('arguments')) if params.keys() <= {'name', 'arguments', '_meta'} else None
        text = json.dumps(data, ensure_ascii=False) if data else '가상 시험의 날짜와 업체 선택값을 확인하세요.'
        return result(content=[dict(type='text', text=text)], isError=data is None)
    return _error(rid, -32601, 'Method not found')


def _server():
    stream = sys.stdin.buffer
    while True:
        line = stream.readline(_LIMIT+1)
        if not line:
            return
        if len(line) > _LIMIT:
            while line and not line.endswith(b'\n'):
                line = stream.readline(_LIMIT+1)
            response = _error(None, -32600, 'Invalid Request')
        else:
            try:
                response = _handle(json.loads(line.decode('utf-8')))
            except (ValueError, RecursionError):
                response = _error(None, -32700, 'Parse error')
        if response is not None:
            sys.stdout.buffer.write((json.dumps(response, ensure_ascii=False)+'\n').encode('utf-8'))
            sys.stdout.buffer.flush()


def _exchange(requests, timeout=8):
    requests.insert(1, dict(jsonrpc='2.0', method='notifications/initialized'))
    payload = ''.join(json.dumps(q, ensure_ascii=False)+'\n' for q in requests).encode('utf-8')
    script = Path(__file__).resolve()
    response = subprocess.run([sys.executable, '-I', '-B', '-S', '-X', 'utf8', str(script), '--demo'],
                              cwd=str(script.parent), input=payload, capture_output=True, timeout=timeout,
                              check=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    lines = response.stdout.splitlines()
    if len(lines) != len(requests)-1:
        raise ValueError('시험 응답 형식')
    results = []
    for i, line in enumerate(lines, 1):
        msg = json.loads(line)
        if msg.get('jsonrpc') != '2.0' or msg.get('id') != i or 'error' in msg:
            raise ValueError('시험 응답 형식')
        results.append(msg['result'])
    return results


def _run():
    # 한 자식 프로세스의 표준입출력만 사용한다. 사용자가 명령, 인수, 경로를 지정할 수 없다.
    requests = []

    def add(method, **params):
        requests.append(dict(jsonrpc='2.0', id=len(requests)+1, method=method, params=params))

    add('initialize', protocolVersion=_VERSIONS[1], clientInfo=dict(name='eco-trial', version='1.0.0'), capabilities={})
    add('tools/list')
    for company in (_A, _ALL):
        add('tools/call', name=_RECEIPTS, arguments=dict(date=_D1, company=company))
    for date in (_D1, _D2):
        add('tools/call', name=_STOCK, arguments=dict(date=date))
    add('tools/call', name=_RECEIPTS, arguments=dict(date=_D2, company=_ALL))
    add('tools/call', name=_RECEIPTS, arguments=dict(date=_D1, company='가상'))
    add('tools/call', name=_STOCK, arguments=dict(date=_D1, company=_ALL))
    results = _exchange(requests)
    if (results[0]['protocolVersion'] != _VERSIONS[1] or results[0]['serverInfo'] != _INFO or
            results[0]['capabilities'] != _CAPS or results[1]['tools'] != _TOOLS):
        return False
    if any(r['isError'] is not True for r in results[7:]):
        return False
    data = []
    for r in results[2:7]:
        if r['isError'] is not False or len(r['content']) != 1 or r['content'][0]['type'] != 'text':
            return False
        data.append(json.loads(r['content'][0]['text']))
    vendor, total, closed, absent, day2 = data
    if any(row['notice'] != _NOTICE or row['unit'] != 't' for row in data):
        return False
    excluded = [dict(id='T03', reason='예정'), dict(id='T04', reason='취소')]
    for row, date, company, ids, amount, skipped in (
        (vendor, _D1, _A, ['T01', 'T02'], '12.00', excluded),
        (total, _D1, _ALL, ['T01', 'T02', 'T05'], '32.00', excluded),
        (day2, _D2, _ALL, ['T06'], '12.34', [])):
        if (row['company'], row['date'], row['count'], row['included'], row['receipts_t'], row['excluded']) != (
                company, date, len(ids), ids, amount, skipped):
            return False
    return (closed['scope'] == absent['scope'] == '공장 전체'
            and (closed['date'], closed['stock_t'], closed['state'], closed['source']) == (_D1, '47.50', '마감 확정', 'S01')
            and (absent['date'], absent['stock_t'], absent['state'], absent['source']) == (_D2, None, '재고 자료 없음', None))


def selftest():
    """설정의 연결 테스트 버튼 전용. 운영 연결 상태·원장·AI에는 영향이 없다."""
    if not _LOCK.acquire(blocking=False):
        return dict(ok=False, message='연결 테스트가 이미 진행 중입니다.')
    try:
        if not _run():
            return dict(ok=False, message='테스트 응답이 기준과 일치하지 않습니다. 테스트를 다시 진행하세요.')
        return dict(ok=True, message='예시 전표 확인 · 2026년 12월 1일 가상목재 12.00 t(2건), '
                    '전체 32.00 t(3건), 마감 재고 47.50 t · 12월 2일 재고 자료 없음')
    except subprocess.TimeoutExpired:
        return dict(ok=False, message='연결 테스트가 8초 안에 응답하지 않았습니다.')
    except (OSError, subprocess.SubprocessError, TypeError, AttributeError, IndexError, KeyError, ValueError, RecursionError):
        return dict(ok=False, message='MCP 테스트 서버의 실행 또는 응답을 확인하지 못했습니다.')
    finally:
        _LOCK.release()


def _model_trial():
    # 모델은 시험용 도구 선택만 한다. 조회는 고정된 질문·날짜·도구 검증을 통과한 뒤에만 수행한다.
    from . import local_assist

    hello = dict(jsonrpc='2.0', id=1, method='initialize',
                 params=dict(protocolVersion=_VERSIONS[1], clientInfo=dict(name='eco-trial', version='1.0.0'),
                             capabilities={}))
    setup, listing = _exchange([hello, dict(jsonrpc='2.0', id=2, method='tools/list')], timeout=4)
    tools = listing['tools']
    if setup.get('serverInfo') != _INFO or tools != _TOOLS:
        return dict(ok=False, message='테스트 도구 목록을 확인할 수 없습니다.')
    request = dict(model='gemma4:12b', stream=False, think=False,
                   options=dict(temperature=0, num_ctx=4096, num_predict=180),
                   tools=[dict(type='function', function=dict(name=t['name'], description=t['description'],
                                                               parameters=t['inputSchema'])) for t in tools],
                   messages=[dict(role='system', content='가상 시험용 도구 하나만 한 번 호출한다. 날짜는 YYYY-MM-DD로 지정하고 업체명은 정확히 일치시킨다.'),
                             dict(role='user', content='2026-12-01 가상목재의 정상 입고량을 조회해 줘.')])
    try:
        output = local_assist._call('chat', request, timeout=35)
    except (ValueError, OSError):
        return dict(ok=False, message='이 PC의 무루 12B가 응답하지 않았습니다. Ollama 실행 상태와 gemma4:12b 설치 여부를 확인하세요.')
    calls = output.get('message', {}).get('tool_calls', [])
    if (output.get('model', 'gemma4:12b') != 'gemma4:12b' or output.get('error') or output.get('done') is False or
            not isinstance(calls, list) or len(calls) != 1):
        return dict(ok=False, message='무루 12B의 도구 선택을 확인하지 못해 조회를 보류했습니다.')
    choice = calls[0].get('function', {})
    args = dict(date=_D1, company=_A)
    if choice.get('name') != _RECEIPTS or choice.get('arguments') != args:
        return dict(ok=False, message='무루가 선택한 도구 또는 조회 조건이 가상 질문과 달라 조회를 보류했습니다.')
    # 모델 출력 자체를 전달하지 않는다. 허용한 상수만 별도 프로세스로 전달한다.
    _, result = _exchange([hello, dict(jsonrpc='2.0', id=2, method='tools/call',
                                       params=dict(name=_RECEIPTS, arguments=args))], timeout=4)
    expected = dict(notice=_NOTICE, date=_D1, unit='t', company=_A, count=2, receipts_t='12.00',
                    state='정상 전표 집계', included=['T01', 'T02'],
                    excluded=[dict(id='T03', reason='예정'), dict(id='T04', reason='취소')])
    if (result['isError'] is not False or len(result['content']) != 1 or
            result['content'][0]['type'] != 'text' or json.loads(result['content'][0]['text']) != expected):
        return dict(ok=False, message='가상 조회 결과가 시험 전표와 일치하지 않습니다.')
    return dict(ok=True, message='무루 12B 도구 선택과 예시 자료 조회 확인 · 2026년 12월 1일 가상목재 12.00 t · '
                '정상 T01·T02, 예정 T03·취소 T04 제외')


def modeltest():
    """무루 12B 가상 시험 버튼 전용. 모델을 설치하거나 서버를 기동하지 않는다."""
    if not _LOCK.acquire(blocking=False):
        return dict(ok=False, message='연결 테스트가 이미 진행 중입니다.')
    try:
        return _model_trial()
    except (OSError, subprocess.SubprocessError, TypeError, AttributeError, IndexError, KeyError,
            ValueError, ImportError, RecursionError):
        return dict(ok=False, message='무루 12B 또는 MCP 테스트 서버 응답을 확인하지 못했습니다.')
    finally:
        _LOCK.release()


if __name__ == '__main__' and sys.argv[1:] == ['--demo']:
    _server()

