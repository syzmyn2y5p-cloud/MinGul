"""4.0.21: 공급계약서 당사자. 세금계산서 공급자로 유통자를 찾고, 사업자등록증으로 수집자 칸을 채운다.

기준(밍굴 2026-12-17): 2자 계약이 기본이다. 유통자의 계약·위임 자료가 현장 폴더에 있을 때만 3자로 적고,
애매하면 2자로 두고 확인 목록에 남긴다.
"""
import re
from . import companies
from .ledger import Source

REG = re.compile(r'(?<!\d)(\d{3})\s*[-–—~_]\s*(\d{2})\s*[-–—~_]\s*(\d{5})(?!\d)')


SURNAME = '김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민진지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국어은편용'


def _person(value):
    return bool(re.fullmatch(f'[{SURNAME}][가-힣]{{1,3}}', value or ''))


def _tight(value):
    return re.sub(r'[\s()（）㈜·,.\[\]]|주식회사|유한회사', '', str(value or ''))


def _regs(text):
    return {'-'.join(m) for m in REG.findall(text or '')}


def _known():
    return {companies.value(k, 'contract', 'collectorReg'): k for k in companies.COMPANIES
            if k != companies.FOREST and companies.value(k, 'contract', 'collectorReg')}


def supplier(case):
    """이번 세금계산서의 공급자. 여러 장이 서로 다르면 정하지 않는다."""
    known, hits, source = _known(), set(), None
    for d in case.docs:
        if not d.in_scope or d.group != 'tax':
            continue
        text = '\n'.join(d.all_page_texts())
        found = {known[r] for r in _regs(text) if r in known} or {k for k in companies.find(text) if k != companies.FOREST}
        if len(found) == 1:
            hits |= found
            source = source or Source(d.name, '공급자', sha256=d.sha256)
        elif found:
            return '', None
    return (next(iter(hits)), source) if len(hits) == 1 else ('', None)


def _papers(case, key):
    """유통자 이름이 나오는 계약·위임 자료. 공사도급계약서와 허가 신청용 위임장은 아니다."""
    names = {_tight(x) for x in [key, *(companies.get(key) or {}).get('aliases', [])] if x}
    rep = _tight(companies.value(key, 'contract', 'collectorRep'))
    for d in case.docs:
        if not d.in_scope or d.group in ('tax', 'weigh', 'photo', 'permit', 'design', 'baseline'):
            continue
        text = _tight(d.name + ' ' + ' '.join(d.all_page_texts()))
        if not re.search(r'위임|유통자|공급계약|매매계약|매입계약|양도', text) or re.search(r'공사도급|공사계약|허가위임장', text):
            continue
        if any(n in text for n in names) or (len(rep) >= 3 and rep in text):
            return d
    return None


def distributor(case, collector, identity):
    """(유통자 이름, 출처). 자료가 없으면 빈값이고 확인할 일만 남긴다."""
    key, source = supplier(case)
    if not key or not collector or identity(collector) == identity(key):
        return '', None
    rep = _tight(companies.value(key, 'contract', 'collectorRep'))
    if rep and rep in _tight(collector):
        return '', None
    paper = _papers(case, key)
    if paper is not None:
        case.L.note(f'3자 계약(유통자: {companies.label(key)}) · {paper.name}의 계약·위임 자료로 정했습니다.', '계약서')
        return key, Source(paper.name, '유통자 계약·위임', sha256=paper.sha256)
    case.L.missing('distributorCheck', '공급계약서 유통자 확인',
                   f'세금계산서 공급자({companies.label(key)})가 수집자({collector})와 다릅니다. 2자 계약으로 적었습니다. '
                   f'3자 계약이면 {companies.label(key)}의 계약·위임 자료를 넣거나 유통자를 골라 주세요.')
    return '', None


def details(case, name, values):
    """‘이명순(형제원목)’은 상호와 대표로 나누고, 빈 사업자번호는 같은 상호의 사업자등록증에서만 채운다."""
    values = list(values)
    m = re.fullmatch(r'\s*([가-힣]{2,4})\s*[(（]\s*([^()（）]{2,20})\s*[)）]\s*', str(values[0] or ''))
    if m and not values[3] and not values[1]:
        first, second = m[1].strip(), m[2].strip()
        if _person(first) and not (_person(second) and not _person(first)):
            values[0], values[3] = second, first          # 이명순(형제원목)
        elif _person(second):
            values[0], values[3] = first, second          # 산엔산(이지영)
    elif not values[3]:
        # 칸이 붙어 읽힌 ‘㈜퍼스트에너지김선중’은 자료에 ‘㈜퍼스트에너지 김선중’처럼 떨어져 적힌 곳이 있을 때만 나눈다.
        whole = re.sub(r'\s', '', str(values[0] or ''))
        shop0, tail = whole[:-3], whole[-3:]
        if len(_tight(shop0)) >= 3 and _person(tail):
            apart = re.compile(r'\s*'.join(map(re.escape, _tight(shop0))) + r'[\s(（,]+' + r'\s*'.join(tail))
            if any(apart.search('\n'.join(d.all_page_texts())) for d in case.docs):
                values[0], values[3] = shop0, tail
    shop, rep = _tight(values[0]), _tight(values[3])
    if values[1] and values[3] or len(shop) < 3:
        return values, None
    for d in case.docs:
        if '사업자등록증' not in re.sub(r'\s+', '', d.name):
            continue
        text = '\n'.join(d.all_page_texts())
        flat = _tight(text)
        if shop not in flat and shop not in _tight(d.name) or (rep and rep not in flat and shop not in flat):
            continue
        regs = _regs(text) - set(_known()) - {companies.value(companies.FOREST, 'cert', 'supplyReg')}
        if not values[1] and len(regs) == 1:
            values[1] = next(iter(regs))
        if not values[3]:
            r = re.search(r'(?:성명|대표자)\s*[(（]?(?:대표자|성명)?[)）]?\s*[:：]?\s*((?:[가-힣]\s?){2,4})(?=\s|$)', text)
            if r:
                values[3] = re.sub(r'\s', '', r[1])
        return values, Source(d.name, '사업자등록증', sha256=d.sha256)
    return values, None
