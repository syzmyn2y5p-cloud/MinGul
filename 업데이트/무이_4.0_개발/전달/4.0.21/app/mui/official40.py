"""4.0.1 공문 기준(밍굴 2026-12-16): 수집신고의 벌채 정보는 지자체 공문과 신고수리증에 적힌 그대로 쓴다.

- 허가(신고)번호 = 공문 뒷장의 시행번호, 허가(신고)일자 = 그 시행일(괄호 안 날짜)
- 수허가자 = 신고수리증의 신고인(이름·주소는 위임장에도 쓴다)
- 수종·재적·본수 = 신고수리증의 신청수량, 기초자료 수종별 합계와 대조
- 임령·평균 흉고·평균 수고 = 벌채예정수량조사서
앞 단계가 다른 쪽에서 읽은 값이 있어도 위 원문에서 읽히면 그 값으로 바꾸고 메모를 남긴다.
"""
import datetime as _dt
import re

from . import forest_tables
from .ledger import Source

_LABELS = {'주민번호', '수민번호', '주민등록번호', '연락처', '사업자번호', '성명', '생년월일', '신고인', '주소', '산림', '소재지', '산림소재지', '명칭', '사업면적', '용도', '방법', '종류', '수확', '벌채',
           '신청인', '수허가자', '전화번호', '기간', '수량', '수종', '면적', '재적', '본수', '단재적', '비고', '수고', '흉고직경', '계'}


def tight(text):
    return re.sub(r'\s+', '', str(text or ''))


def _drop(L, test):
    """앞 단계가 남긴 메모 가운데 공문 기준으로 바로잡아 더는 맞지 않는 것을 지운다."""
    try:
        L.notes[:] = [n for n in L.notes if not test(n[0], n[1])]
    except Exception:  # noqa: BLE001
        pass


def _docs(case):
    for d in getattr(case, 'docs', []) or []:
        if getattr(d, 'in_scope', True) and getattr(d, 'group', '') in ('permit', 'design') and not getattr(d, 'wrong_round', False):
            yield d


def _texts(doc):
    try:
        return list(doc.all_page_texts())
    except Exception:  # noqa: BLE001
        return []


def _scans(doc, i):
    page = doc.pages[i] if i < len(doc.pages) else None
    if page and page.get('lines') and len(tight(page.get('text'))) > 80:
        yield page
    yield from forest_tables.ocr_pages(doc, i)


def _src(doc, i, what):
    return Source(doc.name, f'{i + 1}쪽 {what}', sha256=getattr(doc, 'sha256', ''))


def _accept_pages(case):
    for d in _docs(case):
        for i, text in enumerate(_texts(d)):
            if '신고수리증' in tight(text):
                yield d, i, text


_SURNAME = '김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민진지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국어은편용라나봉사부예경복피두감음빈동온호범좌팽승간상시갈단견당화창'


def _looks_name(value):
    # 이름에 거의 쓰지 않는 소리(으·느·를·며…)가 섞였거나 성이 아닌 글자로 시작하면 흐린 판독이다.
    return bool(re.fullmatch(f'[{_SURNAME}][가-힣]{{1,3}}', value or '')) and not re.search('[으느는를을며의에과와던했]', value[1:])


def _better_name(case, name, old):
    """신고수리증 칸의 글자(name)로 앞서 읽은 값(old)을 바꿔도 되는지."""
    if not old:
        return _looks_name(name)
    if not _looks_name(name):
        return False
    if re.search('조합|임업|산림|회사|법인|원목|목재|공사|시청|군청|관리소', old) or not _looks_name(old):
        return True
    seen = [tight(t) for d in _docs(case) for t in _texts(d)]
    return sum(name in t for t in seen) >= 1 or sum(old in t for t in seen) <= 1


def _holder(case):
    """신고수리증의 신고인 칸: 제목과 ‘산림 소재지’ 줄 사이에서 이름(한글 2~4자)과 주소 줄을 찾는다."""
    for d, i, _ in _accept_pages(case):
        for scan in _scans(d, i):
            lines = sorted(scan['lines'], key=lambda l: l['mid'])
            # 제목 줄만 인정한다(공문 본문·붙임 목록에 나오는 ‘신고수리증’ 글자는 제목이 아니다)
            top = next((l['mid'] for l in lines if tight(l['text']).endswith('신고수리증') and len(tight(l['text'])) <= 24), None)
            if top is None or any(tight(l['text']).startswith(('수신', '제목')) for l in lines):
                continue
            site = [l for l in lines if l['mid'] > top and re.search(r'(?:리|동|가)산?\d+(?:-\d+)?(?:번지|임)?$', tight(l['text']))
                    and not re.search(r'(?:로|길)\d', tight(l['text']))]
            label = next((l['mid'] for l in lines if l['mid'] > top and '소재지' in tight(l['text'])), None)
            ends = [x for x in ([s['mid'] for s in site[:1]] + [label]) if x]
            bottom = min(ends) if ends else top + 140
            if any('경영계획구' in tight(l['text']) and l['mid'] < bottom for l in lines):
                bottom = min(bottom, next(l['mid'] for l in lines if '경영계획구' in tight(l['text'])))
            name = address = None
            for l in lines:
                if not top < l['mid'] < bottom + 1:
                    continue
                runs = sorted(l['runs'], key=lambda r: r[0])
                t = tight(l['text'])
                if not address and re.search(r'(?:로|길)\d+|(?:리|동)\d+(?:-\d+)?(?:번지)?$', t) and re.search(r'[시군구]', t):
                    parts = [r[4].strip() for r in runs if tight(r[4]) not in _LABELS]
                    address = re.sub(r'\s+', ' ', ' '.join(p for p in parts if p)).strip()
                    continue
                buf = ''
                for r in runs + [(0, 0, 0, 0, '|')]:
                    w = tight(r[4])
                    if re.fullmatch(r'[가-힣]{1,4}', w) and w not in _LABELS and not w.endswith(('번호', '번')):
                        buf += w
                        continue
                    if 2 <= len(buf) <= 4 and buf not in _LABELS and not name:
                        name = buf
                    buf = ''
            if name:
                return name, address, _src(d, i, '신고수리증 신고인')
    return None


def _quantity(case):
    """신고수리증 신청수량: ‘639.44㎥ (2,254본)’. 소수점이 안 읽힌 ‘639 44’도 받는다."""
    L = case.L
    sv, sc = L.get('surveyVolume40'), L.get('surveyCount40')
    for d, i, text in _accept_pages(case):
        seen = [text] + [s.get('text', '') for s in forest_tables.ocr_pages(d, i)]
        # 4.0.21: ‘잔존면적·본수·군상수 (133.62㎥/315본)’은 남기는 나무라 신청수량이 아니다(원덕리 산85)
        seen = [re.sub(r'(?:군상수|잔존(?:면적|본수|수량)?)[^\d가-힣]{0,3}\(\d[^()]{0,24}본\)', '잔존', tight(t)) for t in seen]
        best = None
        for t in map(tight, seen):
            for m in re.finditer(r'(\d[\d,]*)([.•·]?)(\d{2})m.{0,3}?\(?(\d[\d,]*)본', t):
                whole, dot, frac, cnt = m[1].replace(',', ''), m[2], m[3], int(m[4].replace(',', ''))
                vol = float(whole + '.' + frac)
                score = (2 if dot else 0) + (3 if sv and abs(vol - sv) <= 0.02 else 0) + (3 if sc and cnt == sc else 0)
                if not dot and not (sv and abs(vol - sv) <= 0.02):
                    continue                       # 소수점이 안 읽혔으면 기초자료 합계와 같을 때만 쓴다
                if best is None or score > best[0]:
                    best = (score, vol, cnt)
            # 4.0.15: 수종 줄이 여럿이고 마지막 값의 본수가 앞 줄 본수의 합이면 그 값이 합계(소수점 없이 ‘431 m³/2,044본’도)
            seq = [(float(m[1].replace(',', '') + ('.' + m[2] if m[2] else '')), int(m[3].replace(',', '')))
                   for m in re.finditer(r'(\d[\d,]*)(?:[.•·](\d{1,2}))?m.{0,3}?\(?(\d[\d,]*)본', t)]
            if len(seq) >= 2 and sv and sc and abs(sum(v for v, _ in seq) - sv) <= 0.05 and sum(c for _, c in seq) == sc:
                # 소반·수종별 줄만 있고 합계 줄이 없는 신고수리증: 줄의 합이 기초자료 합계와 같으면 그 합(삼락리 산201·239·239-4)
                vol, cnt = round(sum(v for v, _ in seq), 2), sum(c for _, c in seq)
                if best is None or 16 > best[0]:
                    best = (16, vol, cnt)
            if len(seq) >= 3 and seq[-1][1] == sum(c for _, c in seq[:-1]):
                vol, cnt = seq[-1]
                score = 10 + (3 if sv and abs(vol - sv) <= 0.02 else 0) + (3 if sc and cnt == sc else 0)
                if best is None or score > best[0]:
                    best = (score, vol, cnt)
            # 4.0.15: 수종 줄이 여럿이면 ‘합계’ 줄(소수점 없이 ‘431 m³/2,044본’도)을 앞세운다
            for m in re.finditer(r'합계(\d[\d,]*)(?:[.•·](\d{1,2}))?m.{0,3}?\(?(\d[\d,]*)본', t):
                vol = float(m[1].replace(',', '') + ('.' + m[2] if m[2] else ''))
                cnt = int(m[3].replace(',', ''))
                score = 6 + (3 if sv and abs(vol - sv) <= 0.02 else 0) + (3 if sc and cnt == sc else 0)
                if best is None or score > best[0]:
                    best = (score, vol, cnt)
        # 4.0.15: 같은 쪽의 판독 전부에서 ‘합계 = 두 줄의 합’을 찾는다(본수는 정확히, 재적은 앞자리가 빠진 판독까지)
        cands = set()
        for t in map(tight, seen):
            for m in re.finditer(r'(\d[\d,]*)(?:[.•·](\d{1,2}))?m.{0,3}?\(?(\d{1,3}(?:,\d{3})+|\d{1,5})본', t):
                try:
                    cands.add((float(m[1].replace(',', '') + ('.' + m[2] if m[2] else '')), int(m[3].replace(',', ''))))
                except ValueError:
                    pass
        cl = sorted(x for x in cands if x[1] > 0 and x[0] / x[1] < 5)    # 그루당 5㎥ 넘는 값(면적 ㎡ 등)은 수량이 아님
        for vt, ct in cl:
            for va, ca in cl:
                for vb, cb in cl:
                    if (va, ca) >= (vb, cb) or ca + cb != ct or (vt, ct) in ((va, ca), (vb, cb)):
                        continue
                    if abs(vt - (va + vb)) <= 0.02:
                        hit = (14, vt, ct)
                    elif f'{va + vb:.2f}'.endswith(f'{vt:.2f}'):
                        hit = (13, round(va + vb, 2), ct)
                    elif f'{vt - vb:.2f}'.endswith(f'{va:.2f}') or f'{vt - va:.2f}'.endswith(f'{vb:.2f}'):
                        hit = (13, vt, ct)
                    else:
                        continue
                    if best is None or hit[0] > best[0] or (hit[0] == best[0] and hit[2] > best[2]):
                        best = hit
        if best and cl:
            big = max(cl, key=lambda x: x[1])
            if best[2] == big[1] and any(c < best[2] and v > best[1] for v, c in cl):
                # 합계 본수인데 재적이 수종 한 줄보다 작다 → 앞자리가 빠진 판독(‘7.42’ ← 627.42). 같은 파일의 다른 쪽에서 끝자리가 같은 값을 찾는다
                floor_v = max(v for v, c in cl if c < best[2])
                tail = f'{best[1]:.2f}'
                found = {}
                for t in _texts(d):
                    for x in re.findall(r'(?<![\d.])(\d{1,3}(?:,\d{3})*\.\d{2})(?!\d)', t or ''):
                        v = float(x.replace(',', ''))
                        if v > floor_v and f'{v:.2f}'.endswith(tail):
                            found[v] = found.get(v, 0) + 1
                if found:
                    v = max(found, key=found.get)
                    case.L.note(f'신고수리증 합계 재적이 ‘{best[1]:g}’로 읽혀(수종 한 줄보다 작음) 같은 파일의 신고서·조사서에 적힌 {v:,.2f}㎥로 적었습니다. 원본과 한 번 대조하세요.', '공문')
                    best = (12, v, best[2])
        if best:
            return best[1], best[2], _src(d, i, '신고수리증 신청수량' if best[0] < 10 else '신고수리증 신청수량 합계'), best[0]
    return None


def _dispatch(case):
    """공문 뒷장: ‘시행 산림과-15650 (2026. 10. 7.)’. ‘-1’이 ‘의’로 읽히는 스캔을 바로잡는다."""
    out = []
    for d in _docs(case):
        for i, text in enumerate(_texts(d)):
            seen = [text] + [s.get('text', '') for s in forest_tables.ocr_pages(d, i)]
            hit = None
            for t in seen:
                m = re.search(r'시\s*행\s*([가-힣]{2,10}(?:과|팀|소|실|단))\s*(의|[-–—ㅡ~])\s*(\d{2,6})', t)
                if not m:                    # ‘산림 정 원 과-7635’처럼 부서 이름 글자가 벌어진 스캔
                    m = re.search(r'시\s*행\s*((?:[가-힣]\s?){2,9}(?:과|팀|소|실|단))\s*(의|[-–—ㅡ~])\s*(\d{2,6})', t)
                if m:
                    hit = hit or m
                    if m[2] != '의':
                        hit = m
                        break
            if not hit:
                continue
            number = ('1' + hit[3]) if hit[2] == '의' else hit[3]
            date = None
            for t in seen:
                for y, mo, dd in re.findall(r'\(\s*(20\d\d)\s*[.\-/ ]\s*(\d{1,2})\s*[.\-/ ]\s*(\d{1,2})\s*\.?\s*\)', t):
                    try:
                        date = date or _dt.date(int(y), int(mo), int(dd))
                    except ValueError:
                        pass
            if not date:                     # 괄호 없이 ‘전결 2026. 6. 5.’ 또는 시행번호 바로 뒤 줄에 날짜만 적는 양식
                for t in seen:
                    flat = re.sub(r'\s+', ' ', t)
                    k = flat.find(hit[0])
                    near = flat[max(0, k - 120):k + 160] if k >= 0 else ''
                    for y, mo, dd in (re.findall(r'전결\s*(20\d\d)\s*[., ]\s*(\d{1,2})\s*[., ]\s*(\d{1,2})', near)
                                      + re.findall(r'(?<![\d~])(20\d\d)\s*\.\s*(\d{1,2})\s*\.\s*(\d{1,2})\s*\.?(?!\s*[~\d])', flat[k + len(hit[0]):k + len(hit[0]) + 60] if k >= 0 else '')):
                        try:
                            date = date or _dt.date(int(y), int(mo), int(dd))
                        except ValueError:
                            pass
            if not date:                     # 결재란에 날짜 하나만 적히는 양식(무주군): 그 쪽에 날짜가 하나뿐일 때만 쓴다
                flat = re.sub(r'\s+', ' ', text)
                found = set()
                for y, mo, dd in re.findall(r'(?<![\d~.])(20\d\d)\s*\.\s*(\d{1,2})\s*\.\s*(\d{1,2})\s*\.?(?!\s*[~\d])', flat):
                    try:
                        found.add(_dt.date(int(y), int(mo), int(dd)))
                    except ValueError:
                        pass
                if len(found) == 1:
                    date = found.pop()
            out.append(dict(dept=re.sub(r'\s+', '', hit[1]), number=number, digits=hit[3], misread=hit[2] == '의', date=date, src=_src(d, i, '공문 시행번호·시행일')))
    return out


def _stand(case):
    """벌채예정수량조사서 일반현황의 임령, 야장의 평균 직경·수고."""
    age = None
    pairs = []
    for d in _docs(case):
        for i, text in enumerate(_texts(d)):
            c = tight(text)
            if not age and '일반현황' in c:
                for t in [text] + [s.get('text', '') for s in forest_tables.ocr_pages(d, i)]:
                    m = re.search(r'(?<![\d.])(\d{1,3})/(\d{1,3})[-~∼](\d{1,3})(?![\d.])', tight(t))
                    if m and int(m[2]) <= int(m[1]) <= int(m[3]):
                        age = (f'{m[1]}/{m[2]}~{m[3]}', _src(d, i, '벌채예정수량조사서 일반현황 임령'))
                        break
            if '야장' in c and '직경' in c:
                for s in forest_tables.ocr_pages(d, i):
                    for l in s['lines']:
                        m = re.search(r'직경(\d{1,2})cm수고[:.•]?(\d{1,2})m', tight(l['text']))
                        if m:
                            pairs.append((int(m[1]), int(m[2]), _src(d, i, '벌채예정수량조사야장 평균 직경·수고')))
                            break
                    else:
                        continue
                    break
    return age, pairs


def apply(case):
    L = case.L
    get = L.get
    try:
        h = _holder(case)
        if h:
            name, address, src = h
            old = tight(get('holder'))
            if old != name and not _better_name(case, name, old):
                # 4.0.21: 흐린 칸을 ‘며소으느’처럼 잘못 읽은 글자로 제대로 읽은 이름을 바꾸지 않는다(세심리 산79-1).
                L.note(f'신고수리증 신고인 칸의 글자가 흐려 다른 쪽에서 읽은 ‘{old}’을 수허가자로 두었습니다. 원본과 한 번 대조하세요.', '판독')
                address = address if get('holderAddress') is None else None
            elif old != name:
                L.put('holder', name, '수허가자 또는 매수자', src, status='확인', note='공문 기준: 신고수리증의 신고인', override=True)
                if old:
                    L.note(f'수허가자를 신고수리증의 신고인으로 적었습니다(앞서 다른 쪽에서 읽힌 ‘{old}’은 쓰지 않음).', '공문')
            if address and not get('delegatorAddress'):
                L.put('holderAddress', address, '신고인 주소', src, status='확인', override=True)
                L.put('delegatorAddress', address, '위임인 주소', src, status='확인', note='공문 기준: 신고수리증의 신고인 주소', override=True)
        q = _quantity(case)
        if q:
            vol, cnt, src, score = q
            if score >= 10:
                # 수종별 줄 가운데 한 줄만 ‘수리 재적·본수’로 잡혔으면 합계로 바로잡는다(남산리 산92: 80.47㎥ → 합계 431㎥)
                for key, value, label in (('acceptVolume', vol, '수리 재적(㎥)'), ('acceptCount', cnt, '수리 본수')):
                    old = get(key)
                    if old is not None and abs(float(old) - value) > 0.005:
                        L.put(key, value, label, src, status='확인', note='신고수리증 신청수량 합계(수종별 줄의 합)', override=True)
                        L.note(f'{label}: 신고수리증의 수종 한 줄 {float(old):,g}을 합계 {value:,g}로 바로잡았습니다(수종별 본수 합 = 합계).', '공문')
            for key, value, label in (('fellingVolume', vol, '벌채재적(㎥)'), ('fellingCount', float(cnt), '벌채 본수')):
                f = L.facts.get(key)
                if not f or f.value is None or f.status in ('미확인', '충돌') or abs(float(f.value) - value) > 0.005:
                    L.put(key, value, label, src, status='확인', note='공문 기준: 신고수리증 신청수량', override=True)
            sv, sc = get('surveyVolume40'), get('surveyCount40')
            if sv and sc:
                same = abs(sv - vol) <= 0.02 and sc == cnt
                if same:                               # 공문과 기초자료가 같으니 앞 단계의 ‘값이 다르다’ 메모는 지운다
                    _drop(L, lambda lv, t: lv == '충돌' and t.startswith(('벌채 본수', '벌채재적')))
                L.note(f'신고수리증 신청수량 {vol:,.2f}㎥ · {cnt:,}본과 기초자료 수종별 합계 {sv:,.2f}㎥ · {sc:,}본이 '
                       + ('같습니다.' if same else '다릅니다. 원본을 확인하세요.'), '검산' if same else '충돌')
        names = get('surveySpecies40')
        if names and not get('speciesText'):
            L.put('speciesText', ','.join(dict.fromkeys(names)), '수종', L.facts['surveySpecies40'].sources[0], status='확인',
                  note='기초자료 벌채예정수량조사서의 수종 이름(신고수리증 신청수량과 합계 일치)')
        cur = tight(get('permitNo'))
        for x in _dispatch(case):
            digits = re.sub(r'\D', '', cur.split('-')[-1]) if cur else ''
            if cur and digits not in (x['digits'], x['number']):
                continue                             # 다른 공문(변경 공문 등)의 번호는 건드리지 않는다
            no = f"{x['dept']}-{x['number']}"
            if x['misread'] and cur != no:
                L.put('permitNo', no, '벌채 허가(신고)번호', x['src'], status='확인',
                      note='공문 기준: 시행번호. 스캔에서 ‘-1’이 ‘의’로 읽혀 바로잡음', override=True)
                L.facts['permitNo'].need = '스캔 판독을 바로잡은 번호입니다. 공문 뒷장의 시행번호와 한 번 대조하세요.'
                _drop(L, lambda lv, t: f'‘{x["dept"]}-{x["digits"]}’로 적었습니다' in t)
                L.note(f'공문 시행번호가 ‘{x["dept"]}의 {x["digits"]}’로 읽혔습니다. ‘-1’이 ‘의’로 읽힌 것으로 보고 ‘{no}’로 적었습니다. 원본과 대조하세요.', '공문')
            elif not cur:
                L.put('permitNo', no, '벌채 허가(신고)번호', x['src'], status='확인', note='공문 기준: 시행번호', override=True)
            if x['date']:
                iso = x['date'].isoformat()
                old = str(get('permitDate') or '')
                if old != iso:
                    L.put('permitDate', iso, '허가(신고) 일자', x['src'], status='확인', note='공문 기준: 시행번호 옆 시행일', override=True)
                    if old:
                        L.note(f'허가(신고) 일자를 공문 시행일 {x["date"]:%Y.%m.%d}로 적었습니다(신고수리증의 수리일 {old}은 쓰지 않음).', '공문')
            break
        age, pairs = _stand(case)
        if age and not get('ageText'):
            L.put('ageText', age[0], '임령', age[1], status='확인')
        if pairs and len({p[:2] for p in pairs}) == 1:
            if not get('avgDbh'):
                L.put('avgDbh', pairs[0][0], '평균가슴높이지름(㎝)', pairs[0][2], status='확인')
            if not get('avgHeight'):
                L.put('avgHeight', pairs[0][1], '평균수고(m)', pairs[0][2], status='확인')
    except Exception as exc:  # noqa: BLE001
        L.note(f'공문 기준 대조 중 오류가 있어 건너뛰었습니다({type(exc).__name__}).', '판독')
