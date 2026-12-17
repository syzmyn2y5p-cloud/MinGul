"""4.0.21: 수집허가증 ‘허가수량’의 재적(㎥)과 중량(톤)을 나눠 읽는다.

지자체마다 허가수량 칸을 ‘306.23㎥(288.84톤)’, ‘4,503.83㎥/3,852.73톤’, ‘100.00톤(120.00㎥)’처럼 적는다.
앞의 재적을 톤으로 읽으면 예정 미이용(톤)이 부풀고 원목 재적 칸은 비었다(사산리 산35, 읍내리 산41, 수정리 산94-1).
판독이 ㎥를 ‘m,’ ‘m•’처럼 깨뜨려도 두 수의 크기와 ‘톤’ 글자로 구분한다.
"""
import re

from .ledger import Source

_N = r'(\d{1,3}(?:,\d{3})+\.\d+|\d+\.\d+)'
_M = r'(?:㎥|m(?:³|3|\^3)?[^\d(/톤]{0,2})'
_VT = re.compile(_N + _M + r'?[(/]{1,2}' + _N + r'\)?(?:㎥|' + _M + r')?(?:톤|ton|t\b)', re.I)
_TV = re.compile(_N + r'톤\(?' + r'[(/]' + _N + _M, re.I)


def _num(s):
    return float(s.replace(',', ''))


def pairs(text):
    """한 쪽에서 (재적, 톤) 짝을 모두 찾는다. 톤은 재적보다 크지 않고 절반보다 작지 않다."""
    t = re.sub(r'\s+', '', text or '')
    out = []
    if not re.search(r'허가수량|수집(?:을)?허가|수집승인|수집허가증|수집예정', t):
        return out
    for m in _VT.finditer(t):
        out.append((_num(m[1]), _num(m[2])))
    for m in _TV.finditer(t):
        out.append((_num(m[2]), _num(m[1])))
    return [(v, w) for v, w in out if w > 0 and v * 0.5 <= w <= v * 1.0001]


def fix(case):
    L = case.L
    total = L.get('approvedTotal')
    if not total:
        return
    near = lambda a, b: a is not None and b is not None and abs(a - b) <= 0.0151
    hits = []
    for d in case.docs:
        if not getattr(d, 'in_scope', True) or not getattr(d, 'pages', None) or d.group in ('weigh', 'tax', 'photo', 'register', 'seal'):
            continue
        for i, text in enumerate(d.all_page_texts()):
            for v, w in pairs(text):
                hits.append((v, w, Source(d.name, f'{i + 1}쪽 허가수량 {v:,.2f}㎥({w:,.2f}톤)', sha256=d.sha256)))
    planned = [L.get('plannedConifer'), L.get('plannedBroadleaf')]
    split = sum(planned) if None not in planned else None
    app = L.get('applicationTotal')
    for v, w, src in hits:
        if near(v, total) and not near(w, total) and (split is None or near(split, w) or not near(split, v)):
            L.put('approvedTotal', w, '수집 허가수량 계(톤)', src, status='확인', override=True,
                  note=f'허가수량 {v:,.2f}은 재적(㎥), {w:,.2f}이 중량(톤)')
            L.put('logVolume', v, '수집예정 원목 재적(㎥)', src, status='확인', override=True)
            L.facts['logVolume'].need = ''
            _split_total(case, w)
            L.note(f'{src.label()} · 앞의 값은 재적(㎥)이라 원목 재적에, 톤 값은 허가수량에 적었습니다.', '수량')
            return
        if near(w, total) and L.get('logVolume') is None and 'logVolume' not in getattr(case, 'official344', {}):
            L.put('logVolume', v, '수집예정 원목 재적(㎥)', src, status='확인', override=True)
            L.facts['logVolume'].need = ''
            return
    # 허가증에 ㎥ 값만 있을 때: 함께 낸 수집신청서의 재적·톤과 맞으면 같은 방식으로 나눈다.
    from . import permit345
    for d in case.docs:
        if not getattr(d, 'in_scope', True) or not getattr(d, 'pages', None):
            continue
        try:
            values = [x for x in permit345._app_values(d) if x[0] == 'applicationVolume']
        except Exception:  # noqa: BLE001
            continue
        for _k, (v, w), i in values:
            if near(v, total) and not near(v, w) and (near(app, w) or near(split, w)):
                src = Source(d.name, f'{i + 1}쪽 수집예정수량 재적 {v:,.2f}㎥ · 합계 {w:,.2f}톤', sha256=d.sha256)
                L.put('approvedTotal', w, '수집 허가수량 계(톤)', src, status='확인', override=True,
                      note=f'허가증의 {total:,.2f}은 신청서 재적(㎥)과 같아 톤은 신청서 합계를 씀')
                L.put('logVolume', v, '수집예정 원목 재적(㎥)', src, status='확인', override=True)
                L.facts['logVolume'].need = ''
                _split_total(case, w)
                L.note(f'허가증 허가수량 {total:,.2f}은 재적(㎥)입니다. 톤은 같은 신청서의 {w:,.2f}톤을 썼습니다.', '수량')
                return


def _split_total(case, tons):
    """톤이 정해진 뒤 예전 총량(재적)으로 정해진 원문 우선값이 되살아나지 않게 한다."""
    own = getattr(case, 'official344', None)
    if isinstance(own, dict):
        own.pop('approvedTotal', None)
        own.pop('logVolume', None)
