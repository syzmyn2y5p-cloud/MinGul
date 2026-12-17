"""무이 3.2 추가·수정 시험. 인수: 격리 개발 사본의 app 폴더.

실제 업무 자료, 실제 모델, 네트워크를 쓰지 않는다. 임시 폴더 안에서만 읽고 쓴다.
같은 시험을 3.1 기준본과 3.2 개발본에 각각 돌려 '고치기 전 실패 / 고친 뒤 통과'를 확인한다.
증명서 양식 시험은 app 옆의 '양식원본/증명' 폴더가 있을 때만 돌고, 없으면 NOT RUN으로 적는다.
출력: 항목마다 PASS / FAIL / NOT RUN, 마지막 줄에 합계.
"""
import io, json, os, re, shutil, sys, tempfile, threading, types
from http.client import HTTPConnection
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main(app):
    if not (app / 'mui/collect.py').is_file():
        raise SystemExit('개발 사본의 app 경로를 지정하세요.')
    sys.path.insert(0, str(app))
    sys.path.insert(0, str(HERE))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        box = Path(tmp).resolve()
        os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, MUI_NO_BROWSER='1', MUI_STORE=str(box / 'store'),
                          MUI_LIBRARY=str(box / 'docs'), TMP=tmp, TEMP=tmp, TMPDIR=tmp, MUI_PORT='0')
        tempfile.tempdir = tmp
        import server
        from mui import collect, collect_extract, species, settings, cert, cert_media, paper_style, parcel
        if Path(server.__file__).resolve() != app / 'server.py' or server.STORE.root.resolve() != box / 'store':
            raise RuntimeError('격리 경로 불일치')
        server.Handler.log_message = lambda *args: None
        h = server.LocalServer(('127.0.0.1', 0), server.Handler)
        threading.Thread(target=h.serve_forever, daemon=True).start()
        bad, skipped, total = [], [], [0]

        def check(name, ok, note=''):
            total[0] += 1
            print('PASS' if ok else 'FAIL', name, note)
            if not ok:
                bad.append(name)

        def not_run(name, why):
            skipped.append(name)
            print('NOT RUN', name, why)

        def attempt(name, fn):
            """고치기 전 코드에는 없는 함수도 있으므로 예외는 그 항목의 실패로 적는다."""
            try:
                ok, note = fn()
            except Exception as exc:                      # noqa: BLE001
                ok, note = False, f'{type(exc).__name__}: {str(exc)[:80]}'
            check(name, ok, note)

        def call(method, path, body=None):
            c = HTTPConnection('127.0.0.1', h.server_port, timeout=60)
            data = json.dumps(body).encode() if body is not None else None
            c.request(method, path, body=data, headers={'X-Mui': '1', 'Content-Type': 'application/json'})
            r = c.getresponse()
            out = r.read()
            c.close()
            return r.status, out

        Case = collect.CollectCase

        # ------------------------------------------------------------ 1. 수집신청: 공식 수량 맞춤 수식
        attempt('보정 수식: 계산식 끝에 보정값을 붙임',
                lambda: (Case._formula_tail('=K58/G58', '-9.53') == '=K58/G58-9.53', ''))
        attempt('보정 수식: IF 양식은 조건과 빈칸 처리를 그대로 둠',
                lambda: (Case._formula_tail('=IF(G59>0,ROUND(H54/G59*10000,0),"")', '+7')
                         == '=IF(G59>0,ROUND(H54/G59*10000,0)+7,"")', ''))
        attempt('보정 수식: 자릿수를 주면 ROUND로 감쌈',
                lambda: (Case._formula_tail('=G60*G58', '+1.5', wrap=2) == '=ROUND(G60*G58+1.5,2)', ''))
        attempt('보정 수식: 부호 표기(+2690, -9.53)',
                lambda: ((Case._signed(2690.0, 2), Case._signed(-9.53, 2)) == ('+2690', '-9.53'), ''))

        # ------------------------------------------------------------ 2. 수종·기간 판독
        attempt('수종: 참나무류를 참나무로 연결', lambda: (species.canonical('참나무류')[0] == '참나무', species.canonical('참나무류')[0]))
        text = '최초 사업기간 2026. 07. 03. ~ 2026. 08. 31.\n연기 기간 2026. 09. 01. ~ 2026. 10. 31.\n'
        attempt('기간연장 공문: 당초 기간과 연기 기간을 읽음',
                lambda: (collect_extract.ext_periods(text) == (('2026.07.03', '2026.08.31'), ('2026.09.01', '2026.10.31')),
                         str(collect_extract.ext_periods(text))))

        # ------------------------------------------------------------ 2-1. 표준지 여러 곳: 제출본처럼 한 곳만 수량표에
        class Notes:
            def __init__(self):
                self.items = []

            def note(self, text, kind=''):
                self.items.append(text)

        def plots_case(target):
            # 표준지 세 곳(각 400㎡): ha당 재적 176.75 / 128.925 / 129.0㎥, 본수 40 / 38 / 47
            spec = {1: (40, 7.07), 2: (38, 5.157), 3: (47, 5.16)}
            rows, sp = [], []
            for n, (cnt, vol) in spec.items():
                rows += [dict(speciesRaw='소나무', dbh=20, height=12, count=cnt - 5, unitVol=None, vol=vol * 0.8, src=f'표 {n}', plot=n),
                         dict(speciesRaw='신갈나무', dbh=12, height=9, count=5, unitVol=None, vol=vol * 0.2, src=f'표 {n}', plot=n)]
                sp += [dict(species='소나무', count=cnt - 5, plot=n), dict(species='신갈나무', count=5, plot=n)]
            cp = dict(label='1-0-4', rows=rows, species=sp, plotAreas={1: 400.0, 2: 400.0, 3: 400.0}, areaHa=9.8)
            notes = Notes()
            collect_extract._pick_plot(cp, '1-0-4', '기초자료', notes, target)
            return cp, notes

        def pick_near():
            cp, notes = plots_case(144.89)
            ok = (cp.get('plotPicked') == 3 and sum(r['count'] for r in cp['rows']) == 47 and cp['plotM2raw'] == 400.0
                  and cp['plotPool']['sample'] == 125 and len(cp['species']) == 2 and len(notes.items) == 1 and '3번' in notes.items[0])
            return ok, f"고른 표준지 {cp.get('plotPicked')}, 본수 {sum(r['count'] for r in cp['rows']):g}"

        attempt('표준지 여러 곳: 공식 ha당 재적에 가깝고 본수가 많은 한 곳만 씀(40·38·47본 → 47본)', pick_near)
        attempt('표준지 여러 곳: 공식 값과 뚜렷하게 가까운 곳이 있으면 그곳',
                lambda: (plots_case(176.0)[0].get('plotPicked') == 1, str(plots_case(176.0)[0].get('plotPicked'))))
        attempt('표준지 여러 곳: 공식 재적을 모르면 본수가 가장 많은 곳',
                lambda: (plots_case(None)[0].get('plotPicked') == 3, str(plots_case(None)[0].get('plotPicked'))))

        # ------------------------------------------------------------ 2-2. 소반 범위: 벌채 계획이 잡힌 소반만
        def plan_sheet():
            g = {(19, 2): '임 목 생 산', (19, 3): '지번', (19, 4): '임반', (19, 5): '소반', (19, 6): '계 획', (19, 12): '실 행',
                 (20, 6): '연도별', (20, 7): '사업 종별', (20, 8): '작업 종별', (20, 9): '수종', (20, 10): '면적 (ha)', (20, 11): '재적(㎥) (본수)',
                 (20, 12): '연도별', (20, 16): '면적 (ha)', (20, 17): '재적(㎥) (본수)',
                 (21, 3): '산1', (21, 4): '1-0', (21, 5): '2-0', (21, 6): 2025, (21, 7): '주벌', (21, 8): '모두', (21, 10): 3.7, (21, 11): 491.92,
                 (24, 2): '시 설', (26, 10): 0.1}
            plan = collect_extract._production_plan(g)
            ok = len(plan) == 1 and plan[0]['label'] == '1-0-2' and plan[0]['areaHa'] == 3.7 and plan[0]['volume'] == 491.92 and plan[0]['work'] == '모두'
            return ok, str(plan)[:90]
        attempt('소반 범위: 경영계획 시트의 임목생산 계획 줄(소반·면적·재적)을 읽음', plan_sheet)

        def scope_case(plans):
            notes = []
            case = types.SimpleNamespace(comps=[dict(label='1-0-1', areaHa=1.2), dict(label='1-0-2', areaHa=3.7)],
                                         L=types.SimpleNamespace(note=lambda m, t='': notes.append(m)))
            got = Case._scope_by_plan(case, [types.SimpleNamespace(production_plan=plans)])
            return got, [c['label'] for c in case.comps], notes

        def scope_plan():
            one = dict(label='1-0-2', areaHa=3.7, volume=491.92, year=2025, kind='주벌', work='모두')
            got, labels, notes = scope_case([one])
            got2, labels2, _ = scope_case([one, dict(label='1-0-1', areaHa=1.2, volume=14.88, year=2027, kind='간벌', work='솎아')])
            got3, labels3, _ = scope_case([])
            ok = got is True and labels == ['1-0-2'] and len(notes) == 1 and '1-0-1(1.2ha)' in notes[0] \
                and got2 is None and labels2 == ['1-0-1', '1-0-2'] and got3 is None and len(labels3) == 2
            return ok, f'{got} {labels} / 계획이 전부면 {got2} {len(labels2)}곳 / 계획 없음 {got3}'
        attempt('소반 범위: 임목생산 계획이 잡힌 소반만 쓰고, 계획이 전부이거나 없으면 그대로', scope_plan)

        def scope_permit():
            def run(accepted):
                case = types.SimpleNamespace(comps=[dict(label='1-0-1', areaHa=1.2), dict(label='1-0-2', areaHa=3.7)],
                                             L=types.SimpleNamespace(note=lambda m, t='': None))
                return Case._scope_by_permit(case, accepted), [c['label'] for c in case.comps]
            a, b, c = run([]), run([4.9]), run([3.7])
            ok = a == (None, ['1-0-1', '1-0-2']) and b == (False, ['1-0-1', '1-0-2']) and c == (True, ['1-0-2'])
            return ok, f'면적 모름 {a[0]} · 전체 합과 같음 {b[0]} · 일부와 같음 {c[0]} {c[1]}'
        attempt('소반 범위: 공문 면적을 모르면 판단 보류, 전체와 같으면 그대로, 일부와 같으면 그 소반만', scope_permit)

        def source_units():
            rows = [dict(count=10, unitVol=0.5), dict(count=4, unitVol=0.25)]          # 표준지 재적 6.0㎥
            f = Case._source_units_match
            same = f(rows, 2.4, 1500.0, 96.0)                                           # 6.0 × 10000 ÷ 1500 × 2.4 = 96.0
            rounded = f([dict(count=10, unitVol=0.5), dict(count=4, unitVol=0.2582)], 2.4, 1500.0, 96.5)   # 96.5248 ≒ 96.5
            off = f(rows, 2.4, 1500.0, 96.32)
            blank = f([dict(count=10, unitVol=0.5), dict(count=4, unitVol=None)], 2.4, 1500.0, 96.0)
            return same and rounded and not off and not blank, f'같음 {same} · 소수 첫째 자리에서 같음 {rounded} · 다름 {off} · 단재적 빠짐 {blank}'
        attempt('단재적: 기초자료 단재적으로 공식 재적이 그대로 나올 때만 기초자료 값을 씀', source_units)

        # ------------------------------------------------------------ 3. 설정 기본값과 이전 값 이어받기
        store = box / 'set1'
        store.mkdir()
        f = settings.load(store)['forms']
        check('설정 기본값: 수집기간 최근 제출본 기준일', f.get('collectTerm') == 'recent', str(f.get('collectTerm')))
        check('설정 기본값: 작성일의 일 비움·사진 인쇄 크기·소재지 줄임',
              (f.get('writtenDay'), f.get('photoSize'), f.get('siteStyle')) == ('blank', 'print', 'province'),
              str((f.get('writtenDay'), f.get('photoSize'), f.get('siteStyle'))))
        check('설정 기본값: 표준지 여러 곳은 한 곳만(제출본 방식)', f.get('plotUse') == 'one', str(f.get('plotUse')))

        def bad_plot():
            try:
                settings.save(store, {'forms': {'plotUse': '엉뚱한 값'}})
            except ValueError:
                return True, ''
            return False, '잘못된 값이 저장됨'

        attempt('설정 검사: 표준지 사용 기준의 잘못된 값은 거절', bad_plot)

        def term_file():
            st = box / 'set3'
            st.mkdir()
            got = settings.save(st, {'forms': {'plotUse': 'all'}})
            on_disk = json.loads((settings._dir(st) / '설정.json').read_text(encoding='utf-8'))['forms']
            settings.save(st, {'forms': {'collectTerm': '3m'}})
            kept = json.loads((settings._dir(st) / '설정.json').read_text(encoding='utf-8'))['forms'].get('collectTerm')
            ok = (got['forms']['collectTerm'] == 'recent' and 'collectTerm' not in on_disk and on_disk.get('plotUse') == 'all'
                  and settings.load(st)['forms']['collectTerm'] == '3m' and kept == '3m')
            return ok, f"파일에 기본값 적음: {'collectTerm' in on_disk} · 고른 값 {kept}"

        attempt('설정 파일: 수집기간 기본값은 적지 않고(3.1로 되돌려도 저장 가능) 고른 값은 적음', term_file)
        old = box / 'set2'
        folder = settings._dir(old)
        folder.mkdir(parents=True)
        (folder / '설정.json').write_text(json.dumps({'forms': {'collectTerm': '60d'}}), encoding='utf-8')
        check('설정 이어받기: 3.1의 기본값 60일은 새 기본으로 시작', settings.load(old)['forms'].get('collectTerm') == 'recent')
        (folder / '설정.json').write_text(json.dumps({'forms': {'collectTerm': '3m', 'termVersion': 2}}), encoding='utf-8')
        check('설정 이어받기: 직접 고른 값(3개월)은 유지', settings.load(old)['forms'].get('collectTerm') == '3m')

        def bad_site():
            try:
                settings.save(store, {'forms': {'siteStyle': '엉뚱한 값'}})
            except ValueError:
                return True, ''
            return False, '오류 없이 저장됨'
        attempt('설정 저장: 모르는 소재지 표기는 거부', bad_site)
        attempt('설정 저장: 사진 원본 크기 선택이 저장됨',
                lambda: (settings.save(store, {'forms': {'photoSize': 'original'}}) is not None
                         and settings.load(store)['forms']['photoSize'] == 'original', ''))

        # ------------------------------------------------------------ 4. 화면 주소
        status, out = call('GET', '/api/ping')
        check('버전 표시 3.2', status == 200 and '3.2' in json.loads(out).get('version', ''), out.decode('utf-8', 'replace')[:60])
        status, out = call('GET', '/api/case')
        check('필요한 값이 빠진 요청은 400과 안내 문구', status == 400 and '빠졌습니다' in out.decode('utf-8', 'replace'), f'상태 {status}')
        page = (app / 'web/index.html').read_text(encoding='utf-8')
        check('화면 제목: ERP + AI 업무관리 시스템', 'ERP + AI 업무관리 시스템' in page)
        crew = (app / 'web/assistant2.js').read_text(encoding='utf-8')
        check('외부 AI 팀 표시: 루미 팀장·무이 책임·무루 선임·로컬 보조',
              all(x in crew for x in ('루미 팀장', '무이 책임', '무루 선임', 'Gemma 4 12B', 'aw-crew-flow')))

        # ------------------------------------------------------------ 5. 증명서 사진 크기
        attempt('사진 크기 기준: 기본 3200픽셀, 원본 선택이면 줄이지 않음',
                lambda: ((cert_media._photo_limit({}), cert_media._photo_limit({'photoSize': 'original'})) == (3200, 0), ''))
        from PIL import Image
        pics = box / 'pics'
        pics.mkdir()
        big = Image.effect_noise((4000, 3000), 40).convert('RGB')
        big.save(pics / 'big.jpg', quality=90)
        small = Image.new('RGB', (1600, 1200), (90, 120, 80))
        small.save(pics / 'small.jpg', quality=90)
        mpo_ok = True
        try:
            big.save(pics / 'drone.jpg', format='MPO', save_all=True, append_images=[small], quality=90)
            with Image.open(pics / 'drone.jpg') as probe:
                mpo_ok = probe.format == 'MPO'
        except Exception:                                # noqa: BLE001
            mpo_ok = False

        def images(names, options):
            notes = []
            case = types.SimpleNamespace(options=options, blocking=[], L=types.SimpleNamespace(note=lambda m, t='': notes.append(m)))
            docs = [types.SimpleNamespace(sha256=n, suffix='.jpg', path=pics / n, name=n) for n in names]
            case.scoped = lambda kind: docs
            out = {}
            for doc, _, picture, _ in cert_media._images(case, 'tax', None):
                data, size, kind = picture
                out[doc.name] = (len(data), max(size), kind)
            return out, notes, case.blocking

        def photo_print():
            out, notes, blocking = images(['big.jpg', 'small.jpg'], {})
            b, s = out['big.jpg'], out['small.jpg']
            ok = (b[1] == 3200 and b[2] == 'jpeg' and b[0] < (pics / 'big.jpg').stat().st_size
                  and s[0] == (pics / 'small.jpg').stat().st_size and not blocking)
            return ok, f'큰 사진 {b[1]}픽셀 {b[2]} · 작은 사진 원본 그대로 {s[0] == (pics / "small.jpg").stat().st_size}'
        attempt('사진 넣기: 큰 JPEG는 3200픽셀 JPEG로, 작은 사진은 원본 그대로', photo_print)

        def photo_original():
            out, _, _ = images(['big.jpg'], {'photoSize': 'original'})
            return out['big.jpg'][0] == (pics / 'big.jpg').stat().st_size and out['big.jpg'][1] == 4000, str(out['big.jpg'][1:])
        attempt('사진 넣기: 원본 크기 선택이면 파일 그대로', photo_original)
        if mpo_ok:
            def photo_mpo():
                out, _, blocking = images(['drone.jpg'], {})
                d = out['drone.jpg']
                return d[2] == 'jpeg' and d[1] == 3200 and d[0] < 8_000_000 and not blocking, f'{d[1]}픽셀 {d[2]} {d[0] // 1024}KB'
            attempt('사진 넣기: 드론 사진(MPO)은 무손실 그림이 아니라 JPEG로', photo_mpo)
        else:
            not_run('사진 넣기: 드론 사진(MPO)', '이 환경의 그림 도구가 MPO를 만들지 못함')

        # ------------------------------------------------------------ 6. 증명서 표기
        def site_text():
            stub = types.SimpleNamespace(options={}, full_site='전북특별자치도 임실군 임실읍 현곡리 산137')
            short = cert.CertCase.site_text(stub)
            stub.options = {'siteStyle': 'full'}
            return short.startswith('전북 임실군') and cert.CertCase.site_text(stub).startswith('전북특별자치도'), short[:10]
        attempt('소재지: 시·도를 줄여 쓰고, 설정이 전체 이름이면 그대로', site_text)

        templates = sorted((app.parent / '양식원본' / '증명').glob('*.xlsx')) if (app.parent / '양식원본' / '증명').is_dir() else []
        if templates:
            import border_raw
            from mui.xlsxbook import Book
            work = box / 'tpl'
            work.mkdir()

            def date_cell():
                book = Book(str(templates[0]))
                sheet = next(iter(book.sheets.values()))
                hits = [ref for ref in ('I19', 'S5') if isinstance(cert.CertCase._date_cell(book, sheet, ref, '2026-09-17'), int)]
                value = cert.CertCase._date_cell(book, sheet, 'I19', '2026-09-17')
                plain = cert.CertCase._date_cell(book, sheet, 'A1', '2026-09-17')
                return value == 260917 and plain == '2026-09-17', f'숫자로 넣는 칸 {hits} · 일반 칸은 글자 그대로 {plain == "2026-09-17"}'
            attempt('날짜 칸: 표시 형식이 있는 칸은 여섯 자리 숫자(260917)로', date_cell)

            def frames():
                edges = broken = sheets = 0
                for i, src in enumerate(templates[:3]):
                    dst = work / f't{i}.xlsx'
                    shutil.copy(src, dst)
                    paper_style.polish(str(dst), 'cert')
                    book = border_raw.Book(str(dst))
                    for k in range(1, len(book.sheets)):          # 1번 발급신청서는 법정 서식의 쪽 테두리라 따로 본다
                        sh = book.sheet(k)
                        if sh['state'] != 'visible':
                            continue
                        for fr in border_raw.frames(sh):
                            sheets += 1
                            edges += fr['edges']
                            broken += fr['thin'] + fr['none']
                return broken == 0 and edges > 300, f'양식 {min(3, len(templates))}개 · 표 {sheets}개 · 바깥 변 {edges} 중 끊긴 곳 {broken}'
            attempt('표 바깥 테두리: 다듬은 뒤 끊긴 곳 0 (2번 시트부터)', frames)

            def tones():
                dst = work / 'tone.xlsx'
                shutil.copy(templates[0], dst)
                paper_style.polish(str(dst), 'cert')
                import zipfile
                from lxml import etree
                with zipfile.ZipFile(dst) as z:
                    st = etree.fromstring(z.read('xl/styles.xml'))
                ns = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
                fills = st.xpath('//m:fills/m:fill/m:patternFill/m:fgColor/@rgb', namespaces=ns)
                xfs = st.xpath('//m:cellXfs/m:xf/@fillId', namespaces=ns)
                all_fills = st.xpath('//m:fills/m:fill', namespaces=ns)
                used = set()
                for fid in set(xfs):
                    node = all_fills[int(fid)].find('m:patternFill/m:fgColor', ns)
                    if node is not None and node.get('rgb'):
                        used.add(node.get('rgb')[-6:].upper())
                legacy = {x.upper() for x in paper_style.CERT_TONE} - {x.upper() for x in paper_style.CERT_TONE.values()}
                left = sorted(used & legacy)
                return not left and bool(fills), f'쓰는 바탕색 {len(used)}가지 · 남은 옛 색 {left}'
            attempt('증명서 색: 옛 구분색이 남지 않고 세 가지 색으로 모임', tones)
        else:
            for name in ('날짜 칸 여섯 자리 숫자', '표 바깥 테두리', '증명서 색 통일'):
                not_run(name, '양식원본/증명 폴더 없음')

        h.shutdown()
        print('합계', total[0] - len(bad), '/', total[0], '· NOT RUN', len(skipped))
        return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main(Path(sys.argv[1]).resolve()))
