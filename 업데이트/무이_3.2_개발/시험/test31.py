"""무이 3.1 추가 수정 시험. 인수: 격리 개발 사본의 app 폴더.

실제 업무 자료, 실제 모델, 네트워크를 쓰지 않는다. 임시 폴더 안에서만 읽고 쓴다.
같은 시험을 3.0.2 원본과 3.1 개발본에 각각 돌려 '고치기 전 실패 / 고친 뒤 통과'를 확인한다.
출력: 항목마다 PASS 또는 FAIL, 마지막 줄에 합계.
"""
import io, json, os, re, sys, tempfile, threading, time
from http.client import HTTPConnection
from pathlib import Path

FIXED_REQUEST = '아래 집계의 기준과 주요 내역, 확인할 사항을 정식 업무보고서로 작성해 줘.'
PERMIT = '\n'.join([
    '시험업체 · 허가 잔량 · sample.xlsx · 최근 발급 2026-11-30 · 수집자 기준',
    '연결 기준 잔량 300.00 t · 조회 5건',
    '연결 허가량 1,000.00 t · 잔량 확인 4건',
    '연결 발급량 700.00 t',
    '발급 내역과 연결된 허가만 집계합니다. 미연결 내역에 따라 추가 발급 가능량은 달라질 수 있습니다.',
    '근거가 부족한 1건은 합계에서 제외했습니다.'])


def main(app):
    if not (app / 'lumiteam/engine.py').is_file():
        raise SystemExit('개발 사본의 app 경로를 지정하세요.')
    sys.path.insert(0, str(app))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        box = Path(tmp).resolve()
        os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, MUI_NO_BROWSER='1', MUI_STORE=str(box / 'store'),
                          MUI_LIBRARY=str(box / 'docs'), TMP=tmp, TEMP=tmp, TMPDIR=tmp, MUI_PORT='0')
        tempfile.tempdir = tmp
        import server
        from lumiteam import engine as e, verified as v, formal29 as f, providers
        from openpyxl import load_workbook
        if (Path(server.__file__).resolve() != app / 'server.py' or not e.DB.resolve().is_relative_to(box)
                or server.STORE.root.resolve() != box / 'store'):
            raise RuntimeError('격리 경로 불일치')
        server.Handler.log_message = lambda *args: None
        h = server.LocalServer(('127.0.0.1', 0), server.Handler)
        threading.Thread(target=h.serve_forever, daemon=True).start()
        bad = []
        total = [0]

        def check(name, ok, note=''):
            total[0] += 1
            print('PASS' if ok else 'FAIL', name, note)
            if not ok:
                bad.append(name)

        def call(method, path, body=None):
            c = HTTPConnection('127.0.0.1', h.server_port, timeout=60)
            data = json.dumps(body).encode() if body is not None else None
            c.request(method, path, body=data, headers={'X-Mui': '1', 'Content-Type': 'application/json'})
            r = c.getresponse()
            out = r.read()
            c.close()
            return r.status, r.getheader('Content-Type') or '', out

        # ---------------------------------------------------------------- 1. 엑셀 내보내기: 숫자가 두 칸으로 갈라지지 않는다
        figure = '1,234,567,890.25'
        long_line = '가' * 474 + figure + ' 원 ' + '나' * 300 + ' 2026-12-13 ' + '다' * 470 + ' 98,765.43 t'
        job = dict(id='t', project='eco', title='시험', created='2026-12-13 10:00:00', status='review', request='시험 요청',
                   source=long_line, rules='', final=long_line, mode='local', approved=False, depth='analysis',
                   steps=[dict(role='local', label='시험', provider='local', model='gemma4:12b', text=long_line, at='2026-12-13 10:00:00')])
        book = load_workbook(io.BytesIO(v.export(job)))
        split = joined = 0
        for ws in book.worksheets:
            cells = [(ws.cell(r, 1).value, ws.cell(r, 2).value or '') for r in range(2, ws.max_row + 1)]
            groups = []
            for tag, text in cells:
                if tag == '계속' and groups:
                    groups[-1].append(text)
                else:
                    groups.append([text])
            for g in groups:
                for a, b in zip(g, g[1:]):
                    if re.search(r'[\d.,]$', a) and re.match(r'[\d.,]', b):
                        split += 1
                if len(g) > 1 and ''.join(g) == long_line:
                    joined += 1
        check('엑셀 긴 값: 숫자가 칸 사이에서 갈라지지 않음', split == 0, f'갈라진 곳 {split}')
        check('엑셀 긴 값: 나눈 칸을 이으면 원문과 같음', joined >= 3, f'원문과 같은 묶음 {joined}')
        whole = [c.value for ws in book.worksheets for row in ws.iter_rows() for c in row if isinstance(c.value, str)]
        check('엑셀 긴 값: 금액이 한 칸에 온전히 있음', any(figure in t for t in whole))

        # ---------------------------------------------------------------- 2. 내보내기 임시 폴더가 남지 않는다
        def leftovers(prefix):
            return [p.name for p in Path(tempfile.gettempdir()).iterdir() if p.name.startswith(prefix)]
        for route, prefix in (('/api/ops/export.xlsx', 'mui-ops-'), ('/api/intake/export.xlsx', 'mui-intake-')):
            status, kind, data = call('GET', route)
            ok = status == 200 and data[:2] == b'PK'
            if ok:
                load_workbook(io.BytesIO(data)).close()
            check(route + ' 내려받기 200 · 엑셀로 열림', ok, f'상태 {status}')
            check(route + ' 뒤 임시 폴더 남지 않음', not leftovers(prefix), f'남은 폴더 {len(leftovers(prefix))}')

        # ---------------------------------------------------------------- 3. 정형 집계 보고서는 모델을 부르지 않는다
        calls = []

        def fake_chat(data):
            calls.append(data)
            ids = data['format']['properties']['key']['items']['enum']
            return json.dumps(dict(key=ids[:2], checks=[dict(row=ids[0], question='기준일을 확인했습니까?')]))
        real_chat = providers._chat
        providers._chat = fake_chat
        try:
            fixed_job = dict(request=FIXED_REQUEST, source=PERMIT, rules='', depth='analysis', formal=True)
            text = f.generate(fixed_job, 'gemma4:12b')
            check('정형 집계 보고서: 모델 호출 0회', len(calls) == 0, f'호출 {len(calls)}회')
            check('정형 집계 보고서: 본문에 계산값(300.00, 1,000.00, 700.00)', all(x in text for x in ('300.00', '1,000.00', '700.00')))
            (box / 'fixed.txt').write_text(str(text), encoding='utf-8')
            calls.clear()
            custom = f.generate(dict(fixed_job, request='허가 잔량을 업체별로 정리해 보고서로 써 줘.'), 'gemma4:12b')
            check('맞춤 요청 보고서: 이전처럼 모델 1회 호출', len(calls) == 1 and bool(custom.strip()), f'호출 {len(calls)}회')
            calls.clear()
            ruled = f.generate(dict(fixed_job, rules='금액은 부가세 별도로 쓴다.'), 'gemma4:12b')
            check('업무 기준이 있는 요청: 이전처럼 모델 1회 호출', len(calls) == 1 and bool(ruled.strip()), f'호출 {len(calls)}회')
        finally:
            providers._chat = real_chat
        out = Path(os.environ.get('MUI_TEST_OUT', tmp))
        out.mkdir(parents=True, exist_ok=True)
        (out / 'fixed_report.txt').write_text(str(text), encoding='utf-8')

        # ---------------------------------------------------------------- 4. 오래 쓰지 않은 신청의 판독 결과를 내려놓는다
        ids = []
        for i in range(5):
            status, _, data = call('POST', '/api/session', {})
            ids.append(json.loads(data)['session'])
        old = time.time() - 3 * 3600
        with server.LOCK:
            for i, sid in enumerate(ids):
                s = server.SESSIONS[sid]
                s['docs'] = {'x': object()}
                s['analysis'] = {'mode': 'collect'}
                s['files'] = [('p', 'n', 'r')]
                s['created'] = s['used'] = old + i
        call('POST', '/api/session', {})
        with server.LOCK:
            held = [sid for sid in ids if 'analysis' in server.SESSIONS[sid] or 'docs' in server.SESSIONS[sid]]
            alive = [sid for sid in ids if sid in server.SESSIONS and server.SESSIONS[sid]['files']]
        check('신청 메모리: 3시간 지난 신청 5개 중 최근 것만 판독 결과 유지', len(held) <= 2, f'판독 결과가 남은 신청 {len(held)}개')
        check('신청 메모리: 신청과 올린 파일 목록은 그대로', len(alive) == 5)
        with server.LOCK:
            for sid in ids:
                s = server.SESSIONS[sid]
                s['docs'] = {'x': object()}
                s['analysis'] = {'mode': 'collect'}
                s['used'] = time.time()
        call('POST', '/api/session', {})
        with server.LOCK:
            fresh = [sid for sid in ids if 'analysis' in server.SESSIONS[sid]]
        check('신청 메모리: 방금 쓴 신청은 건드리지 않음', len(fresh) == 5, f'유지 {len(fresh)}개')

        # ---------------------------------------------------------------- 5. 행 고르기 요청이 모델 창을 넘지 않는다
        seen = {}

        def fake_select(model, prompt):
            seen['chars'] = len(json.dumps(prompt, ensure_ascii=False))
            seen['rows'] = len(prompt['자료'])
            return [1]
        real_select = providers.select_lines
        providers.select_lines = fake_select
        try:
            rows = ['납품 %03d차 · 시험업체 · 납품량 %d,%03d.%02d t · 금액 %d,%03d,%03d 원 · 비고 %s' %
                    (i, 1 + i % 9, i * 7 % 1000, i % 100, 10 + i, i * 13 % 1000, i * 17 % 1000, '확인' * 30) for i in range(1, 111)]
            source = '\n'.join(rows)[:12000]
            answer = v.grounded_local(dict(request='시험업체 납품량과 금액을 정리해 줘', source=source, rules='', depth='analysis'), 'gemma4:12b')
            check('행 고르기: 모델에 보내는 글자 수 7,000자 이하', seen.get('chars', 10 ** 6) <= 7000, f"{seen.get('chars')}자 · {seen.get('rows')}행")
            check('행 고르기: 결과 본문은 그대로 만들어짐', bool(answer.strip()) and '〔' in answer)
            short = v.grounded_local(dict(request='시험업체 납품량을 알려 줘', source='\n'.join(rows[:6]), rules='', depth='general'), 'gemma4:12b')
            check('행 고르기: 짧은 자료는 모든 행을 보냄', seen.get('rows') == 6 and bool(short.strip()), f"{seen.get('rows')}행")
        finally:
            providers.select_lines = real_select

        # ---------------------------------------------------------------- 6. 업무 목록: 내용 같음 + 멈춘 업무 바로잡기
        made = []
        for i in range(60):
            j = e.create(dict(project='eco', mode='handoff', request='시험 업무 %02d' % i, source='행 %d\n' % i * 400, rules=''))
            made.append(j['id'])
        with e.conn() as db:
            stuck = e.fetch(db, 'eco', made[7])
            stuck['status'] = 'running'
            db.execute('UPDATE job SET body=? WHERE id=?', (json.dumps(stuck, ensure_ascii=False), stuck['id']))
        listing = e.overview('eco')
        again = e.overview('eco')      # 멈춘 업무를 바로잡은 뒤의 목록
        expect = []
        with e.conn() as db:
            for (key,) in db.execute('SELECT id FROM job WHERE p=? ORDER BY updated DESC,rowid DESC', ('eco',)).fetchall():
                rec = json.loads(db.execute('SELECT body FROM job WHERE id=?', (key,)).fetchone()[0])
                expect.append({k: rec[k] for k in ('id', 'title', 'status', 'updated', 'mode')})
        check('업무 목록: 항목과 순서가 저장된 본문과 같음', again['items'] == expect and len(expect) == 60 and
              sorted(x['id'] for x in listing['items']) == sorted(made))
        check('업무 목록: 앱이 꺼져 멈춘 업무는 중단으로 표시', next(x for x in listing['items'] if x['id'] == made[7])['status'] == 'paused')
        began = time.perf_counter()
        for _ in range(20):
            e.overview('eco')
        spent = (time.perf_counter() - began) / 20 * 1000
        (out / 'overview_ms.txt').write_text('%.2f' % spent, encoding='utf-8')
        print('INFO 업무 목록 60건 읽기 평균 %.2f ms' % spent)

        # ---------------------------------------------------------------- 7. 처리 기록의 작성 방식 표시
        note = {}
        real_ready = None
        try:
            import mui.ollama26 as o
            real_ready, real_resolve = o.ensure_ready, providers.resolve_local
            o.ensure_ready = lambda preferred=None: dict(ok=True, model='gemma4:12b', state='standby')
            providers.resolve_local = lambda preferred=None: 'gemma4:12b'
            providers._chat = fake_chat
            j = e.create(dict(project='eco', mode='local', model='gemma4:12b', request=FIXED_REQUEST, source=PERMIT, rules='', formal=True))
            for _ in range(100):
                j = e.get('eco', j['id'])
                if j['status'] != 'running':
                    break
                time.sleep(0.05)
            note = j
        finally:
            if real_ready:
                o.ensure_ready, providers.resolve_local, providers._chat = real_ready, real_resolve, real_chat
        label = note.get('steps', [{}])[-1].get('label', '') if note.get('steps') else ''
        check('정형 집계 업무: 검토 대기로 끝남', note.get('status') == 'review', note.get('error', ''))
        check('정형 집계 업무: 처리 기록에 모델이 쓴 것으로 적지 않음', '모델 호출 없음' in label and 'Gemma' not in label, label)

        h.shutdown()
        print('합계', total[0] - len(bad), '/', total[0])
        return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main(Path(sys.argv[1]).resolve()))
