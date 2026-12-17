"""Preserve a verified submission's own parcel, survey and arithmetic context."""
from copy import deepcopy
import re
from uuid import uuid4
from lxml import etree

from . import parcel
from .xlsxbook import Book, Sheet, Q, RNS, PKG


def expand_sheets(book, names, needed):
    """Copy the unused quantity layout, print settings and local names before renaming."""
    if needed <= len(names):
        return
    template = book[names[-1]]
    source = book.sheet_order.index(template.name)
    sheets = book.workbook.find(Q('sheets'))
    rels = etree.fromstring(book.raw('xl/_rels/workbook.xml.rels'))
    content_types = etree.fromstring(book.raw('[Content_Types].xml'))
    template_type = next(item for item in content_types if item.get('PartName') == '/' + template.part)
    xml = book.raw(template.part)
    local_names = [item for item in book.workbook.iter(Q('definedName')) if item.get('localSheetId') == str(source)]
    sid = max(int(s.get('sheetId')) for s in sheets)
    source_rel_part = book._rels_part(template.part)
    # 추가 소반은 기존 수량표 다음에 연속 배치한다. 뒤쪽 인쇄 이름의 시트 범위도 이동한다.
    start = source + 1
    extra = needed - len(names)
    for item in book.workbook.iter(Q('definedName')):
        local_idx = item.get('localSheetId')
        if local_idx is not None and int(local_idx) >= start:
            item.set('localSheetId', str(int(local_idx) + extra))
    for view in book.workbook.iter(Q('workbookView')):
        for attr in ('firstSheet', 'activeTab'):
            if int(view.get(attr, 0)) >= start:
                view.set(attr, str(int(view.get(attr)) + extra))
    for number in range(len(names) + 1, needed + 1):
        name = f'수량표 ({number})'
        sid += 1
        while book.has_part(f'xl/worksheets/sheet{sid}.xml') or f'rId{sid}' in book.wb_rels:
            sid += 1
        rid = f'rId{sid}'
        part = f'xl/worksheets/sheet{sid}.xml'
        root = etree.fromstring(xml)
        for attr in list(root.attrib):
            if attr.endswith('}uid'):
                root.set(attr, '{' + str(uuid4()).upper() + '}')
        book.put(part, etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True))
        if book.has_part(source_rel_part):
            book.put(book._rels_part(part), book.raw(source_rel_part))
        override = deepcopy(template_type)
        override.set('PartName', '/' + part)
        content_types.append(override)
        rel = etree.SubElement(rels, f'{{{PKG}}}Relationship', Id=rid, Type=RNS + '/worksheet', Target=part[3:])
        book.wb_rels[rid] = rel
        sheet = etree.Element(Q('sheet'), name=name, sheetId=str(sid))
        sheets.insert(start, sheet)
        sheet.set(f'{{{RNS}}}id', rid)
        for previous in local_names:
            item = deepcopy(previous)
            item.set('localSheetId', str(start))
            item.text = (item.text or '').replace(template.name, name)
            previous.getparent().append(item)
        book.sheets[name] = Sheet(book, name, part, 'visible')
        book.sheet_order.insert(start, name)
        start += 1
        names.append(name)
    book.sheets = {name: book.sheets[name] for name in book.sheet_order}
    book._wb_dirty = True
    book.put('xl/_rels/workbook.xml.rels', etree.tostring(rels, encoding='UTF-8', xml_declaration=True))
    book.put('[Content_Types].xml', etree.tostring(content_types, encoding='UTF-8', xml_declaration=True))


def local_lookup(book, source):
    """외부 [69] 적용수종 원장의 검증된 77종을 신규 사본의 빈 숨김 영역에서 참조한다."""
    import hashlib
    import json
    from . import species

    if not all(book.has_sheet(name) for name in ('적용수종', '전환계수', '조재율표')):
        return None
    sheet = book['적용수종']
    dim = sheet.tree.find(Q('dimension'))
    if (sheet.state != 'hidden' or dim is None or dim.get('ref') != 'A1:I64'
            or any(re.fullmatch(r'[K-P][0-9]+', ref) for ref in sheet.cells())
            or sheet.tree.find(Q('mergeCells')) is not None):
        return None
    if source.read('A4')[1] != 'VLOOKUP(E4,[69]적용수종!$A$2:$F$300,2,0)':
        return None
    fields = ('수종', '단재적 수종', '조재율 수종', '전환계수 수종', '비중 구분', '비중')
    values = [tuple(row.get(field) for field in fields) for row in species.ROWS.values()]
    # 수집신고 샘플 3종에 포함된 externalLink69.xml A2:F78의 전 항목과 일치한 원장만 허용.
    raw = json.dumps(values, ensure_ascii=False, separators=(',', ':')).encode('utf8')
    if hashlib.sha256(raw).hexdigest() != '90ecb6c3676bec250ce66cb871dcf263abb0948eb7af1477f772b67569502582':
        return None
    for i, row in enumerate([fields, *values], 1):
        for col, value in zip('KLMNOP', row):
            sheet.set(f'{col}{i}', float(value) if col == 'P' and i > 1 else value, exact=True)
    dim.set('ref', f'A1:P{len(values)+1}')
    for row in sheet.sheet_data.iter(Q('row')):
        row.attrib.pop('spans', None)
    return "'적용수종'!$K$2:$P$" + str(len(values) + 1)


def linked_measure(book, sheet, r, lookup, info, conv, rate):
    """활성 측정행에서 원래의 조회식과 내부 계수로 계산한 값이 같을 때만 연동한다."""
    if not lookup:
        return
    from . import formula as fx

    expected = dict(zip('ABCD', [info[name] for name in ('단재적 수종', '조재율 수종', '전환계수 수종', '비중 구분')]))
    expected.update(M=conv[0], N=conv[1], Q=rate)
    formulas = {col: f'VLOOKUP(E{r},{lookup},{index},0)' for index, col in enumerate('ABCD', 2)}
    formulas.update(M=f"VLOOKUP(C{r},'전환계수'!$A$2:$D$13,2,0)",
                    N=f"VLOOKUP(C{r},'전환계수'!$A$2:$D$13,3,0)",
                    Q=f"INDEX('조재율표'!$A$2:$G$52,MATCH(F{r},'조재율표'!$A$2:$A$52,0),MATCH(B{r},'조재율표'!$A$2:$G$2,0))")
    ctx = fx.Context(book)
    # 단재적 I는 실측 원값을 나중에 넣을 수 있으므로 K에서는 곱하기 전의 비중을 검산한다.
    ratio = f'VLOOKUP(E{r},{lookup},6,0)'
    if ctx.eval_formula(ratio, sheet.name) == float(info['비중']):
        sheet.set(f'K{r}', None, formula=f'{ratio}*I{r}*1000', exact=True)
    for col, formula in formulas.items():
        if expected[col] is not None and ctx.eval_formula(formula, sheet.name) == expected[col]:
            sheet.set(f'{col}{r}', None, formula=formula, exact=True)


def needs_conversion(prior):
    """기존 집계표와 해당 신청서의 산입 재적이 일치할 때만 표준 환산 차이를 판정한다."""
    from . import biomass_conversion as biomass

    rows, fields = (prior or {}).get('species') or [], (prior or {}).get('fields') or {}
    valid = lambda x: type(x) in (float, int) and 0 <= x < float('inf')
    if not rows or not valid(fields.get('volume')) or not valid(fields.get('tons')):
        return False
    volumes, mass = [], {'침':0., '활':0.}
    changed = False
    for item in rows:
        kind, raw = item.get('tree'), item.get('raw') or []
        for product, offset in [('main', 0), ('by', 2)]:
            if not item.get(product):
                continue
            if kind not in mass or len(raw) != 4 or not valid(raw[offset+1]):
                return False
            kg, volume = raw[offset:offset+2]
            tons = volume * biomass.factor(kind == '침')
            volumes.append(volume)
            mass[kind] += tons
            if valid(kg) and abs(kg / 1000 - tons) > 1e-7:
                changed = True
    if not volumes or sum(volumes) <= 0 or abs(sum(volumes) - fields['volume']) > .005001:
        return False
    return (changed or abs(sum(mass.values()) - fields['tons']) > 1e-7 or
            any(valid(fields.get(key)) and abs(mass[tree] - fields[key]) > 1e-7
                for tree, key in [('침','conifer'), ('활','broadleaf')]))


def source_matches(docs, prior, vendor, applicant, batch):
    """Require distinct permit and design evidence, all assigned to the same archived revision."""
    if (not prior or prior.get('conflict') or prior['vendor'] != vendor or vendor != applicant
            or (prior.get('batch') or '1차') != (batch or '1차')):
        return False
    docs = [d for d in docs if getattr(d, 'subtype', '') != 'holder_fragment']
    roles = prior.get('sources', {})
    evidence = {d.sha256 for d in docs if d.group in ('design', 'permit')}
    if len(evidence) < 2 or not evidence.issubset(roles) or any(not d.in_scope for d in docs):
        return False
    if not {'design', 'permit'}.issubset({roles[key] for key in evidence}):
        return False
    for item in prior.get('attachments', []):
        if item.get('role') not in ('permit', 'design', 'both'):
            continue
        filename = re.split(r'[/\\]', item.get('member') or item['path'])[-1]
        if re.search(r'미이용.*수집(?:허가|신고|신청)', re.sub(r'\s+', '', filename)):
            continue  # 별도 보관된 최종 신청서 PDF
        if item['sha'] not in evidence:
            return False
    # Do not rebuild from an old design if the new permit or a replacement table is present.
    return all(d.sha256 == prior['sha'] or d.sha256 in roles for d in docs)


def direct_terms(expr):
    """Recognize fixed additions after a scaled subtotal, never evaluate file-supplied code."""
    stripped = re.sub(r'[\s$]', '', expr or '').upper()
    match = re.fullmatch(r'=?K(\d+)\*\(G\d+\*10000\)/G\d+((?:[+-]\d+(?:\.\d+)?)+)', stripped)
    if not match:
        return ()
    return tuple(float(x) for x in re.findall(r'[+-]\d+(?:\.\d+)?', match[2]))


class SealSource(Book):
    """Excel 상대 경로와 다른 내보내기 앱의 패키지 절대 경로를 모두 처리한다."""
    def drawing_of(self, sheet_name):
        name = super().drawing_of(sheet_name)
        return name.lstrip('/') if name else None


class _OriginalSheet(Sheet):
    """입력칸만 고칠 때는 조회용 공유 수식 확장을 하지 않는다."""
    def _expand_shared(self):
        pass


def _original_book(path):
    book = Book(path)
    book.sheets = {name: _OriginalSheet(book, name, sheet.part, sheet.state)
                   for name, sheet in book.sheets.items()}
    return book


def _has_formula(sheet, ref):
    cell = sheet.cells().get(ref)
    return cell is not None and cell.find(Q('f')) is not None


def _signature_cell(sheet, default=None):
    """날짜가 쓰인 행은 소반 수에 따라 이동한다. 서명부 A열에서만 찾는다."""
    candidates = []
    for ref in sheet.cells():
        if not re.fullmatch(r'A\d+', ref) or int(ref[1:]) < 20:
            continue
        text = re.sub(r'\s+', '', str(sheet.read(ref)[0] or ''))
        if re.fullmatch(r'(?:작성일[:：]?)?(?:(?:20\d{2})?년\d{0,2}월\d{0,2}일|\[실제제출일입력\])', text):
            candidates.append(ref)
    if len(candidates) == 1:
        return candidates[0]
    if not candidates and default and sheet.anchor(default) == default:
        value, expr = sheet.read(default)
        if not expr and (value is None or re.fullmatch(r'20\d\d[./-]\d{1,2}[./-]\d{1,2}\.?', str(value).strip())):
            return default
    raise ValueError(f'{sheet.name} 작성일 위치를 찾을 수 없습니다. 원자료로 다시 계산을 선택하세요.')


def write_receipt_dates(path, row, receipt, formatted):
    """새 신청 사본의 작성일·조사일·위임일만 변경하고 저장 후 날짜 셀을 다시 읽는다."""
    if path.suffix.lower() not in ('.xlsx', '.xlsm') or row.get('sheet') not in ('허가신청서', '신청서'):
        raise ValueError('신청서가 이미지 또는 구형 양식입니다. 새 신청은 공문·재적 자료를 넣고 다시 계산하세요.')
    book = _original_book(path)
    app = book[row['sheet']]
    old = row.get('refs', {}).get('site', '').endswith('!D16')
    ref = _signature_cell(app, ('A34' if old else 'A37') if app.name == '허가신청서' else None)
    changes = {}
    notes = []

    def put(sheet, addr, value):
        cell = sheet.anchor(addr)
        if _has_formula(sheet, cell):
            # 구형 서식에서 날짜를 수식으로 참조할 때 원식을 값으로 덮지 않는다.
            notes.append(f'{sheet.name}!{cell}의 날짜가 수식으로 연결돼 있습니다. 접수일을 확인하세요.')
            return
        cell = sheet.set(addr, value)
        changes[sheet.name, cell] = value

    put(app, ref, formatted)
    for name in book.sheet_order:
        sheet = book[name]
        if name.strip() == '미이용예정수량조사서':
            authors = [int(c[1:]) for c in sheet.cells() if re.fullmatch(r'A\d+', c)
                       and re.fullmatch(r'작성자[:：]?', re.sub(r'\s+', '', str(sheet.read(c)[0] or '')))]
            fallback = f'A{authors[0]-1}' if len(authors) == 1 else None
            put(sheet, _signature_cell(sheet, fallback), formatted)
        if name.strip() == '위임장':
            date_rows = [i for i in (38, 39) if all(str(sheet.read(col + str(i))[0]).strip() == label
                         for col, label in zip('OQS', '년월일'))]
            if len(date_rows) != 1:
                notes.append('위임장 날짜가 그림 또는 다른 서식에 있습니다. 새 위임장 날짜를 확인하세요.')
                continue
            for col, value in zip('LPR', (receipt.year, receipt.month, receipt.day)):
                put(sheet, col + str(date_rows[0]), value)

    book.save(path)
    saved = Book(path)
    for (name, cell), value in changes.items():
        if saved[name].read(cell)[0] != value:
            raise ValueError(f'{name}!{cell}에 접수일이 저장되지 않았습니다.')
    return [f'{name}!{cell}' for name, cell in changes], notes


def normalize_copy(path, row, *, read_only=False, site_text=None):
    """Change only known address fields in the generated copy. Preserve the underlying calculation."""
    if path.suffix.lower() not in ('.xlsx', '.xlsm') or row.get('sheet') != '허가신청서':
        return [], []
    book = _original_book(path)
    changed, adjustments = [], []
    application = book['허가신청서']
    site_ref = row['refs'].get('site', '').split('!')[-1]
    if site_ref not in ('D16', 'D18'):
        return changed, adjustments
    original_site = application.read(site_ref)[0]
    target = parcel.parse(original_site)
    if not target or not target.sigun:
        return changed, adjustments

    def replace(sheet, ref, location=False, main=False):
        if read_only:
            return
        value, formula = sheet.read(ref)
        if not isinstance(value, str) or not value.strip():
            return
        if _has_formula(sheet, ref):
            # 원본의 직접 주소 참조는 수식을 수정하지 않고 표시값만 동기화한다.
            source = re.fullmatch(r"'?(허가신청서|미이용예정수량조사서)'?!(D16|D18|B\d+)",
                                  (formula or '').replace('$', '').strip())
            if not source or not book.has_sheet(source[1]):
                return
            cached = book[source[1]].read(source[2])[0]
            if not isinstance(cached, str) or not cached.strip() or cached == value:
                return
            cell = sheet.cells()[ref]
            sheet.clear_formula_cache(ref)
            book._store_value(cell, cached, formula_result=True)
        else:
            normalized = parcel.full_address(value, target.province if location else '')
            if main or (location and sheet.name.strip() == '위임장'):
                provided = parcel.parse(site_text or '')
                if (provided and target.key == provided.key and parcel.same(provided, target)
                        and parcel.same(parcel.parse(value), target)):
                    normalized = site_text
                elif main:
                    normalized = parcel.site_address(value)
            if normalized == value:
                return
            sheet.set(ref, normalized)
        changed.append(f'{sheet.name}!{ref}')

    replace(application, site_ref, location=True, main=True)
    replace(application, 'D9' if site_ref == 'D18' else 'D8')
    for name in book.sheet_order:
        sheet = book[name]
        if sheet.state != 'visible':
            continue
        if name.strip() == '위임장':
            for addr in ('J16', 'J28'):
                replace(sheet, addr)
            replace(sheet, 'J31', location=True)
        if name == '미이용예정수량조사서':
            for r in range(12, 12 + len(book.sheet_order)):
                value = sheet.read('B' + str(r))[0]
                if not isinstance(value, str) or not parcel.parse(value):
                    break
                replace(sheet, 'B' + str(r), location=True)
        if '수량표' not in name:
            header = ''.join(str(sheet.read(c + '2')[0] or '') for c in 'EFGHI')
            if not re.search(r'(?:흉고|경급).*수고.*본수', re.sub(r'\s+', '', header)):
                continue
        for ref in tuple(sheet.cells()):
            if ref.startswith('I'):
                value = sheet.read(ref)[0]
                if isinstance(value, str) and parcel.parse(value):
                    replace(sheet, ref, location=True)
            if ref.startswith('S'):
                _, expression = sheet.read(ref)
                terms = direct_terms(expression)
                if terms:
                    adjustments.append((name + '!' + ref, expression, sum(terms)))
    if changed:
        book.save(path)
    return changed, adjustments


def prior_survey(cells, label, area, row=None):
    """Match a physical block by code plus area. Fall back to row order only if independently verified."""
    for ref, (text, _) in cells.items():
        if not re.fullmatch(r'B\d+', ref) or not isinstance(text, str):
            continue
        code = re.search(r'\((\d+(?:-\d+){1,4})\)', text)
        if code and code[1].removesuffix('-0') == label.removesuffix('-0'):
            row = int(ref[1:])
            break
    if not row or not area or cells.get(f'H{row}', (None,))[0] != area:
        return {}
    return {key: cells[f'{col}{row}'][0] for key, col in
            [('age', 'J'), ('dbh', 'M'), ('height', 'Q'), ('jimok', 'F'), ('standVolume', 'V')]
            if cells.get(f'{col}{row}', (None,))[0] not in (None, '', 0)}


def row_values(cells, row):
    """Use directly entered values only when the very same archived measurement supplies the input."""
    values = {}
    for col in 'KMNQ':
        value, formula = cells.get(f'{col}{row}', (None, None))
        if formula or not isinstance(value, (int, float)) or value < 0:
            return None
        values[col] = value
    if values['K'] <= 0 or values['Q'] > 100:
        return None
    return values
