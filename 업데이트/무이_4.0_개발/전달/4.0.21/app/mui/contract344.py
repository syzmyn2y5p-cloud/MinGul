"""증명 신청에 첨부한 수집허가·신고 근거와 명시적으로 지정한 당사자만 연결한다."""
import re
from . import companies, parcel, party421
from .ledger import Source
from .seals341 import _name, _compact

FIELDS = ('collectorCompany', 'collectorReg', 'collectorAddress', 'collectorRep')


def preview(docs):
    from . import official344
    fn = getattr(official344, 'preview_collector', None)
    return fn(docs) if fn else ''


def _identity(name):
    """상호 전체나 동일한 상호·대표 조합만 인정하며 파일명 부분 일치는 쓰지 않는다."""
    n = _name(name)
    if not n:
        return ''
    flat = re.sub(r'[()·,:]', '', n)
    ids = set()
    for key, meta in companies.COMPANIES.items():
        rep = _name(companies.value(key, 'contract', 'collectorRep'))
        names = {_name(x) for x in (key, meta.get('short'), meta.get('label'),
                 companies.value(key, 'contract', 'collectorCompany')) if x}
        if n in names or (rep and any(flat in (s+rep, rep+s) for s in names)):
            ids.add(key)
    return next(iter(ids)) if len(ids) == 1 else n


def _input(raw):
    name = str(raw or '').strip()
    if name in ('', 'auto'):
        return ''
    if len(name) > 64 or name[0] in '=+@-#' or re.search(r'[\x00-\x1f]', name):
        raise ValueError('계약 당사자는 이름 또는 상호만 입력하세요.')
    return name


def _record(book, name):
    """거래처 세부정보가 없으면 미상으로 둔다. 양식의 예시 당사자는 사용하지 않는다."""
    key = _identity(name)
    values = [companies.value(key, 'contract', f) for f in FIELDS]
    t = book['7.거래처'] if book.has_sheet('7.거래처') else None
    rows = set()
    if t and key:
        for r in range(2, 200):
            text = t.read('B'+str(r))[0]
            if text and _name(text) in {_name(key), _name(name), _name(values[0])}:
                rows.add(tuple(t.read(col+str(r))[0] for col in 'BCDE'))
    row = next(iter(rows)) if len(rows) == 1 else None
    if row and (not values[0] or all(not x or not y or _name(x) == _name(y) for x, y in zip(values[1:], row[1:]))):
        values = [x or y for x, y in zip(values, row)]
    if not values[0]:
        values[0] = name
    if values[2]:
        values[2] = parcel.full_address(str(values[2]))
    return key, values, row


def _addr_key(value):
    # 도로번호와 동 번호가 붙지 않도록 숫자 사이의 경계를 보존한다.
    addr = re.sub(r'(?<=\d)[,\s(]+(?=\d)', '|', parcel.full_address(value))
    return parcel.short_province(re.sub(r'[,()]', '', _compact(addr)))


def _collector_record(case, book, legal, manual):
    """허가증에 개인명만 인쇄되면 이번 신청서의 상호 또는 같은 대표의 주소로 확인한다."""
    L = case.L
    applicant = L.get('applicationCollector')
    if not legal:
        # 충돌한 신고인 대신 다른 신청서의 이름을 자동으로 채우지 않는다.
        if manual:
            return manual, Source('사용자 지정', '수집자')
        if applicant and not L.has_conflict('collectorName') and not L.has_conflict('applicationCollector'):
            return applicant, L.facts['applicationCollector'].sources[0]
        return '', None
    sources = L.facts['collectorName'].sources
    src = sources[0] if sources else Source('수집허가증', '수집자')
    person = _compact(legal)
    if companies.get(_identity(legal)) or not re.fullmatch('[가-힣]{2,5}', person):
        return legal, src
    # 업체명만 같거나, 같은 이름을 가진 대표자가 한 명뿐이라는 이유로 연결하지 않는다.
    def consistent(name):
        if not name or _identity(name) == _identity(legal):
            return False
        _, values, _ = _record(book, name)
        return _compact(values[3]) == person
    if consistent(manual):
        L.note('허가증의 수집자와 지정 업체의 대표명이 일치해 해당 업체를 기재했습니다.', '계약서')
        return manual, Source('사용자 지정', '허가증 수집자와 지정 업체 대표명 일치')
    if applicant and not L.has_conflict('applicationCollector') and consistent(applicant):
        L.note('허가증의 수집자와 첨부 수집신청서의 업체 대표명이 일치합니다.', '계약서')
        return applicant, L.facts['applicationCollector'].sources[0]
    address = _addr_key(L.get('collectorAddress'))
    if not address or L.has_conflict('collectorAddress'):
        return legal, src
    matches = {}
    def register(company, rep, addr):
        if company and _compact(rep) == person and _addr_key(addr) == address:
            matches[_identity(company)] = company
    for k in companies.COMPANIES:
        register(k, companies.value(k, 'contract', 'collectorRep'), companies.value(k, 'contract', 'collectorAddress'))
    if book.has_sheet('7.거래처'):
        t = book['7.거래처']
        for row in range(2, 200):
            register(t.read(f'B{row}')[0], t.read(f'E{row}')[0], t.read(f'D{row}')[0])
    if len(matches) == 1:
        company = next(iter(matches.values()))
        _, values, _ = _record(book, company)
        if _compact(values[3]) == person and _addr_key(values[2]) == address:
            L.note('허가증 수집자의 성명과 주소가 모두 일치하는 한 업체를 연결했습니다.', '계약서')
            return company, src
    return legal, src


def _write_party(case, book, c, r, name, src):
    key, label, ref = (('collector', '수집자', 'P1') if r == 35 else ('certDistributor', '유통자', 'P2'))
    L = case.L
    party, values, row = _record(book, name) if name else ('', [None] * 4, None)
    proof = None
    if name and not companies.get(party):
        values, proof = party421.details(case, name, values)      # 4.0.21: 사업자등록증으로 빈칸 채움
    if r == 35 and party and L.get('collectorAddress') and _identity(L.get('collectorName')) == party:
        values[2] = parcel.full_address(L.get('collectorAddress'))
    if r == 35:
        case.collector_key = party
    else:
        case.distributor_key = party
    c.set(ref, values[0])
    if name:
        fact = L.put(key, values[0], '공급계약서 '+label, src)
        if proof is not None and proof not in fact.sources:
            fact.sources.append(proof)
        if r == 35 and L.get('collectorName'):
            for field in ('collectorName', 'collectorAddress'):
                if L.get(field):
                    for origin in L.facts[field].sources[:1]:
                        if origin not in fact.sources:
                            fact.sources.append(origin)
        L.target(key, '2.공급계약서!'+ref)
        L.target(key, f'2.공급계약서!F{r}:F{r+3}')
        absent = [title for title, v in zip(('사업자번호','주소','대표자'), values[1:]) if not v]
        if absent:
            L.missing(key+'Details', '공급계약서 '+label+' 정보', ' · '.join(absent)+' 확인 필요')
        else:
            L.note(f'{label} {values[0]} · '+('회사 원장' if companies.get(party) else '사업자등록증' if proof else '양식 7.거래처')+'과 명의를 대조했습니다.', '계약서')
    elif r == 35:
        L.missing(key, '공급계약서 수집자', '수집 허가·신고인 명의가 확인되지 않습니다. 수집자를 지정하세요.')
    for i, val in enumerate(values):
        cell = f'F{r+i}'
        formula = c.read(cell)[1]
        if formula and 'VLOOKUP' in formula and row and row[0] == values[0] and val and val == row[i]:
            selector = '$P$'+ref[-1]
            c.set(cell, val, formula=f'''=IFERROR(VLOOKUP({selector},'7.거래처'!$B$2:$E$199,{i+1},FALSE()),"")''')
        elif not name and formula and 'VLOOKUP' in formula and '7.거래처' in formula and book.has_sheet('7.거래처'):
            selector = '$P$'+ref[-1]
            c.set(cell, None, formula=f'''=IF({selector}="","",IFERROR(VLOOKUP({selector},'7.거래처'!$B$2:$E$199,{i+1},FALSE()),""))''')
        else:
            c.set(cell, val)


def apply(case, book, c):
    L = case.L
    manual = _input(case.options.get('certCollector'))
    distro = _input(case.options.get('certDistributor'))
    legal = L.get('collectorName')
    collector, src = _collector_record(case, book, legal, manual)
    if legal and manual and _identity(manual) not in (_identity(legal), _identity(collector)):
        case._no_collector_seal = True
        L.note(f'수집자 지정값 {manual}과 수집허가·신고인 {legal}이 다릅니다. 허가·신고인을 기재하고 직인은 비웠습니다.', '충돌')
        case.checks.append(('수집자 명의', legal, '지정값과 다름 · 날인 전 확인'))
    via = Source('사용자 지정', '유통자 추가')
    if not distro:
        distro, auto = party421.distributor(case, collector, _identity)      # 4.0.21: 계약·위임 자료가 있을 때만 3자
        via = auto or via
    if distro and _identity(distro) in (_identity(collector), _identity(companies.FOREST)):
        raise ValueError('유통자는 수집자 및 공급처와 다른 업체로 지정하세요. 직접 공급은 유통자 없음을 선택하세요.')
    if _identity(collector) == _identity(companies.FOREST):
        L.note('수집자와 포레스트 공급처가 동일합니다. 실제 계약 당사자를 확인하세요.', '충돌')
        case._no_collector_seal = True
    _write_party(case, book, c, 35, collector, src)
    _write_party(case, book, c, 43, distro, via)
    # 표준 서명란 3개를 항상 한 쪽에 유지한다. 2자 거래는 유통자 상호·직인만 빈칸이다.
    case.log_register_key = case.distributor_key or case.collector_key
    c.hide_rows(35, 46, hidden=False)
    if _compact(c.read('H4')[0]) == '공급처' and not c.read('H4')[1]:
        c.set('H4', '공 급 처')
    for row, role in ((35, '수집자'), (39, '공급처'), (43, '유통자')):
        if _compact(c.read('B'+str(row))[0]) == role and not c.read('B'+str(row))[1]:
            c.set('B'+str(row), ' '.join(role))
    if distro:
        # 원본의 3자 거래 조항이 접혀 있어도 실제 유통자를 지정한 경우는 표시한다.
        for row, start in ((15, '유통자는수집자로부터'), (16, '단,수집자와유통자는')):
            if _compact(c.read(f'B{row}')[0]).startswith(start):
                c.hide_rows(row, row, hidden=False)
        L.note('3자 계약 · 유통자의 위임 근거와 실제 계약서를 확인하세요.', '계약서')
    else:
        # 지정 양식의 표준 문장만 직접 공급에 맞추며 원본 파일은 변경하지 않는다.
        for addr, old, replacement in (
                ('B14', '유통자에게 공급한다.', '공급처에 직접 공급한다.'),
                ('B24', '수집자 또는 유통자', '수집자'), ('B28', '수집자 또는 유통자', '수집자'),
                ('B31', '수집자와 유통자가', '수집자가')):
            txt, formula = c.read(addr)
            if not formula and old in str(txt):
                c.set(addr, txt.replace(old, replacement))
        for row, start in ((15,'유통자는수집자로부터'), (16, '단,수집자와유통자는')):
            if _compact(c.read(f'B{row}')[0]).startswith(start):
                c.hide_rows(row,row)
    case.checks.append(('공급계약서', '3자 계약' if distro else '2자 계약', ' → '.join(
        x for x in [L.get('collector') or '수집자 확인', L.get('certDistributor'), '포레스트'] if x)))


def _reference_volume(case, doc, value, weight, loc):
    L = case.L
    if not isinstance(value, (float, int)) or value <= 0 or not isinstance(weight, (float, int)) or weight <= 0:
        return
    approved = L.get('approvedTotal')
    if approved is not None and abs(approved-weight) > .010001:
        L.note(f'{doc.name} 수집 예정량과 승인량이 달라 신청 재적을 원목 재적으로 가져오지 않았습니다.', '대조')
        return
    src = Source(doc.name, loc, sha256=doc.sha256)
    if L.get('logVolume') is None:
        L.put('logVolume', value, '수집예정 원목 재적(㎥)', src, status='참고', note='이번 첨부 수집신청서의 수집예정수량 재적')
    elif abs(value-L.get('logVolume')) > .01:
        L.note(f'{doc.name} 수집예정 재적 {value:,.2f}㎥ · 선순위 근거 {L.get("logVolume"):,.2f}㎥와 다릅니다.', '대조')


def paper_volume(case):
    for doc in case.docs:
        if not doc.in_scope or doc.suffix not in ('.pdf','.hwp','.hwpx','.jpg','.png','.jpeg'):
            continue
        for page, body in enumerate(doc.all_page_texts() or [doc.search_text()], 1):
            text = _compact(body)
            if '수집예정수량' not in text or '발급신청서' in text[:50]:
                continue
            found = re.search(r"수집예정수량.{0,100}?재적(?:\(m[3'’]?\)|m3)?[:：]?(\d[\d,]*(?:\.\d+)?)합계[:：]?(\d[\d,]*(?:\.\d+)?)중량", text)
            if found:
                value, weight = [float(x.replace(',', '')) for x in found.groups()]
                _reference_volume(case, doc, value, weight, f'{page}쪽 수집예정수량 · 재적 / 합계')



def fill_volume(case, a):
    L = case.L
    # 수종 두 칸의 반올림차는 원자료에 남기고 앞면·계약 예정량은 공문 총량으로 표시한다.
    total, conifer, broadleaf = (L.get(k) for k in ('approvedTotal','plannedConifer','plannedBroadleaf'))
    if all(isinstance(v, (int,float)) for v in (total, conifer, broadleaf)) and abs(total-conifer-broadleaf) >= .00499999:
        if (a.read('H18')[1] or '').replace('$','') == 'S3' and (a.read('S3')[1] or '').replace('$','') == 'N5':
            a.set('S3', total)
            L.target('approvedTotal', f'{a.name}!S3')
            L.note('발급신청서와 공급계약서는 승인 총량을 표시하고 원본 수종별 배분 수식은 보존했습니다.', '수량')
    for r in range(13, 24):
        if '원목' not in _compact(a.read(f'D{r}')[0]) or '미이용' not in _compact(a.read(f'H{r}')[0]):
            continue
        ref = f'D{r+1}'
        if not a.read(ref)[1]:
            a.set(ref, L.get('logVolume'))
            a.set_format(ref, num_fmt='#,##0.00##')
            L.target('logVolume', f'{a.name}!{ref}')
            if L.get('logVolume') is None:
                L.missing('logVolume', '수집예정 원목 재적(㎥)', '수집허가증·첨부 수집신청서의 수집예정수량 재적을 확인하세요.')
        return
    L.note('발급신청서에 원목·미이용 수집예정량 칸을 찾지 못했습니다. 양식을 확인하세요.', '계약서')


