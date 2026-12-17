"""현장 원본의 인가 내역, 산림소유자, 작성자, 신고인과 위임인을 구분한다."""
import re
from collections import defaultdict
from decimal import Decimal

from . import cert_permit341, collect_extract as ce, parcel
from .collect_sources34 import birth, tight
from .independent343 import for_review
from .ledger import Source


def _source(doc, page, detail):
    return Source(doc.name, f'{page + 1}쪽 {detail}', sha256=doc.sha256)


def _raw_pages(case):
    for doc in getattr(case, '_field_docs', case.docs):
        if (not getattr(doc, 'in_scope', False) or getattr(doc, 'wrong_round', False)
                or doc.suffix != '.pdf' or doc.group == 'baseline' or for_review(doc, 'collect')):
            continue
        # 판독 엔진의 열 순서가 아니라 한 행에 있는 값끼리 대조한다.
        pages = cert_permit341.physical(doc)
        located = [p for page in pages for p in parcel.find_all(page) if p.san]
        same = bool(case.parcel and any(parcel.same(p, case.parcel) for p in located))
        if located and not same:
            continue
        yield doc, pages, same


# '주벌'은 기존 산림조사야장 분류에 따른 수확이다. '모두베기'만으로는 목적을 정하지 않는다.
_PLAN = re.compile(
    r'(?:^|\s)(산?\d{1,5}(?:-\d+)?)\s+(\d+(?:[-_]\d+){1,3})\s+'
    r'(20\d\d)년?\s+(주벌|수종갱신|간벌)\s+(모두베기|골라베기|솎아베기|개벌|택벌)\s+'
    r'[가-힣· ,]{1,35}?\s+(\d+(?:\.\d+)?)\s+(\d[\d,]*(?:\.\d+)?)\s*(?:㎥|m³|m3)?\s*$')


def _plans(doc, pages, case):
    ledger = case.L
    year = re.search(r'20\d\d', str(ledger.get('permitPeriod') or ledger.get('permitDate') or ''))
    volume = ledger.get('acceptVolume')
    if not year or not isinstance(volume, (float, int)) or volume <= 0:
        return
    for i, text in enumerate(pages):
        if not re.search(r'산림경영계획(?:변경)?인가내역|임목생산계획', tight(text)):
            continue
        lines = text.splitlines()
        for j, row in enumerate(lines):
            m = _PLAN.search(row)
            if not m:
                continue
            header = tight(''.join(lines[max(0, j-7):j]))
            if not all(s in header for s in ('지번', '임소반', '연도', '사업종', '작업종', '면적', '재적')):
                continue
            lot, comp, when, kind, work, ha, cubic = m.groups()
            if (lot != case.parcel.lot or when != year[0] or Decimal(cubic.replace(',', '')) != Decimal(str(volume))
                    or Decimal(ha) <= 0 or (ledger.get('workType') and work != tight(ledger.get('workType')))
                    or (kind == '간벌') != (work == '솎아베기')):
                continue
            detail = f'인가 내역 {lot} 임소반 {comp} · {when}년 {kind} {work} · {ha}ha · {cubic}㎥'
            yield dict(ce.FELL_KINDS)[kind], kind, _source(doc, i, detail)


def _owners(doc, pages, holder):
    """인가신청서와 경영계획서 표에서 반복 확인된 소유자 주소만 참고로 기록."""
    for i, text in enumerate(pages):
        t = tight(text)
        if not all(k in t for k in ('산림경영계획', '산림소유자', '조사자', '작성자')):
            continue
        if not re.search(r'작성자.{0,10}성명:?' + re.escape(holder) + r'(?![가-힣])', t):
            continue
        m = re.search(r'성명:?([가-힣]{2,28})주민등록(?:번호)?산림소유자주소', t)
        name = m[1] if m else None
        if not name or name == holder:
            continue
        for row in text.splitlines():
            if '산림소유자주소' not in tight(row):
                continue
            addr = ce.person_address(re.split(r'주\s*소\s*[:：]?', row, maxsplit=1)[-1])
            if not addr:
                continue
            for other, page in enumerate(pages):
                if i == other:
                    continue
                if any('산림소유자성명' + name + '주민등록' in tight(r) and tight(addr) in tight(r)
                       for r in page.splitlines()):
                    yield name, addr, _source(doc, i, f'산림소유자 성명·주소, 작성자 성명 / {other+1}쪽 소유자 표 대조')


_ROLE = re.compile(r'^(?:\d+[.)])?(위임인|위임자|신고인|수허가자|허가받은자)(?:또는매수자)?[:|]?'
                   r'(?:상호)?(?:\(성명\)|성명|이름)?[:|]?')
_STOP = re.compile(r'수임[인자]|대리인|수탁자|담당자|신청인|조사자|대표자|작성자|소재지|소유자|위임받')
_BIRTH = re.compile(r'(생년월일|주민(?:등록)?번호)[:|]?((?:19|20)\d\d[./년-]?\d\d?[./월-]?\d\d?일?'
                    r'|\d{6}(?:[-―–][1-8][\d*＊xX×]{0,6})?)(?![\d-])')


def _named(doc, pages, holder):
    """동일 인명의 명시된 역할 안에서만 주소와 생년월일을 보완한다."""
    for i, page in enumerate(pages):
        if not re.search(r'위임장|신고수리증|벌채허가증|산림사업신고', tight(page)[:300]):
            continue
        rows = [row for row in page.splitlines() if row.strip()]
        for j, row in enumerate(rows):
            role = _ROLE.match(tight(row))
            if not role:
                continue
            block = [row]
            for line in rows[j+1:j+7]:
                if _STOP.search(tight(line)) or _ROLE.match(tight(line)) or '성명' in tight(line) and len(block) > 1:
                    break
                block.append(line)
            body = tight(''.join(block))
            match = _ROLE.match(body)
            if not match or not re.match(re.escape(holder) + r'(?=생년|주민|주소|전화|연락|$)', body[match.end():]):
                continue
            src = _source(doc, i, f'{role[1]} 성명 일치 · 같은 인적사항 구역')
            yield 'name', holder, src
            for line in block:
                if _STOP.search(tight(line)):
                    break
                parts = re.split(r'주\s*소\s*[:：|]?', line, maxsplit=1)
                if len(parts) == 2:
                    addr = ce.person_address(parts[1])
                    if addr:
                        yield 'delegatorAddress', addr, src
                dob = _BIRTH.search(tight(line))
                if dob and (dob[1] == '생년월일' or '-' in dob[2]):
                    value = birth(dob[2])
                    if value:
                        yield 'delegatorId', value, src


def resolve(case):
    """현재 공문·기초자료 판독과 성명 직접입력 후, 벌채목적 결정 전에 호출한다."""
    L = case.L
    holder = tight(L.get('holder'))
    plans, owners, approved = [], [], []
    details = case._named346 = defaultdict(list)
    case._role346 = False
    for doc, pages, same in _raw_pages(case):
        if same:
            plans.extend(_plans(doc, pages, case))
            if holder:
                owners.extend(_owners(doc, pages, holder))
                for i, page in enumerate(pages):
                    t = tight(page)
                    who = re.search('수신([가-힣]{2,28})귀하', t[:220])
                    if who and '제목산림경영계획인가' in t[:300]:
                        approved.append((who[1], _source(doc, i, '산림경영계획 인가 수신인')))
        if holder and not case.name_doubt:
            for key, value, src in _named(doc, pages, holder):
                details[key].append((value, src))
    if plans and len({p[0] for p in plans}) == 1 and not L.get('designPurpose') and 'purpose' not in getattr(case, 'official344', {}):
        for purpose, kind, src in plans:
            L.put('designPurpose', purpose, '기초자료 벌채 계획', src, status='판단',
                  note=f'경영계획 인가 내역 사업종별 ‘{kind}’ · 신고 필지·연도·재적 대조')
    if len({(n, a) for n, a, _ in owners}) != 1:
        return
    name, address, src = owners[0]
    if {n for n, _ in approved} != {name}:
        return
    note = '경영계획상 소유자 정보로, 수허가자나 위임인으로 확정하지 않습니다.'
    for key, value, label in (('planOwner346', name, '산림소유자(참고)'), ('planAddress346', address, '산림소유자 주소(참고)')):
        L.put(key, value, label, src, status='참고', note=note)
    L.facts['planOwner346'].sources.append(approved[0][1])
    f = L.facts['holder']
    if (not details.get('name') and f.status != '직접입력' and f.sources
            and all('수신' in s.loc for s in f.sources)):
        case._role346 = True
        f.status = '후보'
        f.need = '산림사업 신고 공문의 수신인은 경영계획서 작성자와 동명이며 소유자는 별도 명의입니다. 신고인과 위임인이 누구인지 원문에서 확인하세요.'
        f.note = f.need
        L.note(f.need, '확인')


def confirm_delegator(case):
    """위임인 산출 직후, 화면 직접입력 전에 원본의 역할과 대조한다."""
    L = case.L
    purpose, plan = L.facts.get('purpose'), L.facts.get('designPurpose')
    if plan and purpose and plan.status == '판단' and plan.sources and plan.sources[0] in purpose.sources:
        purpose.status = '판단'
        purpose.note = f'{plan.note} → 신청서 ‘{purpose.value}’ 체크'
    if getattr(case, '_role346', False):
        # 공문 수신인 후보는 유지한다. 위임의 증빙 없이 명의와 인영을 확정하지 않는다.
        f = L.conflict('delegatorName', '위임장 또는 신고수리증에서 위임인 명의를 확인하세요. 수신인과 산림소유자는 서로 다른 명의입니다.')
        f.note = f.need
        L.target('delegatorName', '위임장!J7')
        for key, title in (('delegatorAddress', '주소'), ('delegatorId', '생년월일')):
            f = L.fact(key, '위임인 ' + title)
            f.need = f'확인된 위임인의 {title}이 기재된 위임장 또는 신고수리증이 필요합니다. 산림소유자와 작성자 정보는 별도로 구분했습니다.'
            if f.value:
                L.conflict(key, f.need)
        return
    for key, label in (('delegatorAddress', '위임인 주소'), ('delegatorId', '위임인 생년월일')):
        values = getattr(case, '_named346', {}).get(key)
        if not values or not L.get('delegatorName'):
            continue
        fact = L.fact(key, label)
        if fact.status in ('충돌', '직접입력'):
            continue
        norm = lambda v: tight(parcel.full_address(str(v))) if key == 'delegatorAddress' else re.sub(r'\D', '', str(v))
        candidates = {norm(v) for v, _ in values}
        if L.get(key):
            candidates.add(norm(L.get(key)))
        if len(candidates) != 1:
            L.conflict(key, f'{label} 판독값이 서로 다릅니다. 위임인 명의와 해당 원문을 확인하세요.')
            continue
        if not L.get(key):
            value, src = values[0]
            fact = L.put(key, value, label, src, status='판독', note='첨부 원문의 같은 명의·역할 구역')
            fact.need = ''
