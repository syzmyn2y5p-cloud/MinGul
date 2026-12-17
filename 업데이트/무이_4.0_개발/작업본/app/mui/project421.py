"""4.0.21: 산지개발·숲가꾸기·방제처럼 신고수리증이 없는 사업의 면적과 수종별 합계를 기초자료에서 얻는다.

1) 산지전용 입목축적조사서의 ‘수종 면적(㎡) ha당본수 전체본수 ha당재적 전체재적’ 줄:
   ha당 값 × 면적 = 전체 값이 본수·재적 모두 맞는 줄만 쓴다(평장리 산100).
2) ‘사업면적·조사면적·면적 : 1.80ha’ 줄: 같은 값이 두 번 이상 나오고 가장 많은 값 하나일 때만 쓴다(모룡리 817, 강산리 산140).
"""
import collections
import re

_N = r'(\d[\d,]*(?:\.\d+)?)'


def _f(t):
    return float(t.replace(',', ''))


def table(doc, lines_of):
    """(면적㎡, [(수종, 본수, 재적)], 전체 본수, 전체 재적, 쪽) 또는 None"""
    for i in range(len(doc.pages)):
        parts, whole, area = {}, None, None
        for raw in lines_of(doc, i):
            m = re.match(r'^\s*([가-힣]+(?:\s*\([가-힣]+\))?)\s+' + r'\s+'.join([_N] * 5) + r'\s*$', raw)
            if not m:
                continue
            a, hn, n, hv, v = (_f(x) for x in m.groups()[1:])
            ha = a / 10000
            if a < 500 or abs(hn * ha - n) > max(1.5, n * .01) or abs(hv * ha - v) > max(.05, v * .01) or not 0.005 <= v / max(n, 1) <= 4:
                continue
            name = re.sub(r'\s', '', m[1])
            if re.search(r'계', name):
                whole, area = (n, v), a
            else:
                parts[name], area = (n, v), area or a
        if area and (whole or parts):
            if not whole:
                whole = sum(n for n, _ in parts.values()), round(sum(v for _, v in parts.values()), 2)
            return area, [(k, n, v) for k, (n, v) in parts.items()], whole[0], whole[1], i + 1
    return None


def areas(docs, lines_of):
    """(면적㎡, 문서, 쪽) — 이름 붙은 면적 줄의 다수값"""
    votes, where = collections.Counter(), {}
    for d in docs:
        for i in range(len(d.pages)):
            seen = set()
            for raw in lines_of(d, i):
                t = re.sub(r'\s+', '', raw)
                for m in re.finditer(r'(?:(?:사업|조사|임야|소반|벌채|전용|개발)?면적적?[:：]|단목벌채|사업량[:：]|모두베기)(\d[\d,]*(?:\.\d+)?)(㎡|m2|m²|ha|㏊)', t, re.I):
                    if re.search(r'표준지(?:조사)?$', t[:m.start()]):
                        continue
                    v = _f(m[1]) * (10000 if m[2].lower() in ('ha', '㏊') else 1)
                    if v >= 500:
                        seen.add(round(v))
            for v in seen:
                votes[v] += 1
                where.setdefault(v, (d, i + 1))
    top = votes.most_common(2)
    if not top or top[0][1] < 2 or len(top) > 1 and top[0][1] == top[1][1]:
        return None
    return (top[0][0], *where[top[0][0]])


def fill(case, docs, lines_of, src_of, put_area):
    L = case.L
    if L.get('fellingAreaHa') or L.get('fellingAreaM2'):
        return
    docs = [d for d in docs if getattr(d, 'pages', None) and getattr(d, 'in_scope', True)]
    for d in docs:
        if d.group != 'design':
            continue
        got = table(d, lines_of)
        if not got:
            continue
        a, parts, n, v, page = got
        src = src_of(d, page, '입목축적조사서 수종별 합계')
        put_area(L, round(a / 10000, 4), src)
        if L.get('fellingCount') in (None, ''):
            L.put('fellingCount', float(n), '벌채 본수', src, status='확인', override=True, note='ha당 본수 × 면적과 맞음')
        if L.get('fellingVolume') in (None, ''):
            L.put('fellingVolume', float(v), '벌채재적(㎥)', src, status='확인', override=True, note='ha당 재적 × 면적과 맞음')
        if parts and not L.get('fellingSpeciesRows') and abs(sum(x[1] for x in parts) - n) <= max(2, n * .01):
            L.put('fellingSpeciesRows', [dict(species=s, count=c, volume=w) for s, c, w in parts], '수종별 벌채량', src, status='확인', override=True)
        L.note(f'{src.label()}에서 면적 {a:,.0f}㎡ · {n:,.0f}본 · {v:,.2f}㎥를 읽어 빈칸을 채웠습니다.', '자동')
        return
    got = areas(docs, lines_of)
    if got:
        a, d, page = got
        put_area(L, round(a / 10000, 4), src_of(d, page, '면적'))
        L.note(f'벌채면적: 허가 공문에 면적이 없어 기초자료에 여러 번 적힌 사업 면적 {a:,.0f}㎡로 적었습니다. 원본과 한 번 대조하세요.', '확인')
