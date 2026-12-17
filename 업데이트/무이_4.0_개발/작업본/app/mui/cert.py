"""Certificate (증명서 발급신청서): decide every value from this case's evidence, then fill a vendor sample.

Sources, strongest first:
  1. this case's primary documents (수집허가증, 공급계약서, 계근 자료, 등록증, 사진, 세금계산서, 벌채 공문)
  2. a collection application supplied for this certificate, only for fields not shown on the permit
  3. the company registry, only for identified parties
Archived output workbooks are comparison material, never a source of new certificate values.
"""
import re
from decimal import Decimal
from pathlib import Path

from PIL import Image

from . import collect_extract as ce, cert_permit341, contract344
from . import companies, parcel, readers, weigh, cert_basis, cert_media, cert_layout, site_reader
from .cert_templates import (CONVERTED, convert_to_xlsx, resolve as resolve_template,
                             sample_list, vendor_name as sample_vendor)
from .ledger import Ledger, Source
from .xlsxbook import Book, Q
from .numeric_history import find_measurements, find_sheet

ROOT = Path(__file__).resolve().parent.parent.parent
SAMPLES = ROOT / '양식원본' / '증명'
PURPOSES = ['수확', '수종갱신', '숲가꾸기', '산지개발', '산림병해충 방제', '도시숲·생활숲·가로수', '산불 피해목', '풍해·수해·설해 피해목', '기타']
DATA_FIRST = 3      # 6.계측증명서, 끝 행은 양식마다 다름


def compact(t):
    return re.sub(r'\s+', '', t or '')


def spaced(name):
    return ' '.join(name) if name and len(name) == 3 else name


def find_sample(vendor_key):
    if not vendor_key:
        return None
    c = companies.get(vendor_key) or {}
    labels = {sample_vendor(n) for n in [vendor_key] + c.get('aliases', []) if n}
    matches = [s for s in sample_list() if sample_vendor(s['label']) in labels]
    return matches[0] if matches else None


def cert_scope(docs, batch='', target=None):
    """신청인이 지정한 차수만 표시한다. 근거 파일의 경로나 계근 순번과 구분한다."""
    value = '' if batch is None else str(batch).strip()
    if value in ('', '없음'):
        return ''
    match = re.fullmatch(r'([1-9][0-9]{0,3})(?:차분?)?', value)
    if not match:
        raise ValueError('차수는 비워 두거나 1~9999 사이의 정수로 선택하세요.')
    return match[1] + '차'


# ---------------------------------------------------------------- readers

_NUMBER = r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'


def _approved_weights(table):
    """Aggregate tonnes only. Imperfect species lists are not interpreted as a single conifer."""
    from . import species
    def number(t):
        return float(t.replace(',', ''))
    body = re.split(r'바이오매스|목재칩|우드칩등', table)[-1].strip()
    if not body or '수량' in body:
        return None
    # A total with volume and weight pairs is not the first species' individual quantity.
    # 재적은 '390,58㎥'처럼 소수점이 쉼표로 찍힌 것까지 통째로 지운다(남은 숫자가 톤수에 붙지 않게).
    body = re.sub(r'[\d,.]*\d(?:㎥|m³|본)', '', body)
    # '침엽수(소나무 등)' 같은 설명 괄호만 지운다. '기타활엽수(549.34톤)'의 괄호는 허가 중량이다.
    body = re.sub(r'([침활]엽수)종?\((?![\d,.]+톤)[^)]*\)', r'\1', body)
    body = re.sub(r'[()]', '', body)
    total_match = re.search(r'(?:합계|총계|계)톤?(' + _NUMBER + ')', body)
    total = number(total_match.group(1)) if total_match else None
    if total_match:
        body = re.sub(r'(?:합계|총계|계)톤?' + _NUMBER + '톤?', '', body)
    pieces = re.findall(r'([^0-9.,]+?)톤?(' + _NUMBER + r')톤?', body)
    split = [0.0, 0.0]
    labels = []
    for label, tonnes in pieces:
        label = label.strip('톤·,')
        if label in ('침엽수', '소나무류', '소나무'):
            k = 0
        elif label in ('활엽수', '참나무류', '참나무'):
            k = 1
        else:
            canonical = species.ALIASES.get(label, label)
            if canonical not in species.ROWS:
                labels = []
                break
            k = 0 if species.conifer(canonical) else 1
        labels.append(label)
        split[k] += number(tonnes)
    if labels and (len(pieces) != len(re.findall(_NUMBER, body)) or
                   re.search(r'외|/|[가-힣],[가-힣]|[가-힣]$', re.sub('톤$', '', body))):
        labels = []
    if labels and (total is None or abs(sum(split) - total) < 0.005):
        return round(sum(split), 6), [round(x,6) for x in split], labels
    if total is None:
        values = re.findall('(' + _NUMBER + r')톤', body)
        if len(values) == 1:
            total = number(values[0])
    return (total, None, []) if total is not None else None


def _document_date(yyyymmdd):
    date = weigh._date(yyyymmdd)
    return date.replace('-', '.') if date else None


_DEPARTMENT = r'((?:산림|공원|녹지|숲)[가-힣]{0,6}과)[-—–‐－](\d{2,6})(?!\d)'


def _dispatch(pages, recognized):
    """An official dispatch may be on the following signature page, without the word 수집."""
    issued = {}
    for i,t in enumerate(pages):
        if i not in recognized and (i-1 not in recognized or '제목' in t):
            continue
        for match in re.finditer(r'(?:시행(?:문서)?(?:번호)?|승인번호|문서번호)[:：]?' + _DEPARTMENT, t):
            if re.match(r'(?:\([^)]{0,22}\))?호?(?:로)?접수(?:된|한)',t[match.end():]):
                continue
            issued[f'{match[1]}-{match[2]}'] = i
    return issued


def _column_weights(text):
    """Some scans read down columns. Require an independent total equal to the listed tonnes."""
    from . import species
    tail = text.partition('허가수량')[2]
    tail = re.split(r'수집기간|20\d\d[.년]|목재의지속',tail,1)[0]
    amounts = [Decimal(s.replace(',','')) for s in re.findall('('+_NUMBER+r')톤',tail)]
    if len(amounts)<2 or sum(amounts[:-1])!=amounts[-1] or amounts[-1]<=0:
        return None
    total = float(amounts[-1])
    names = sorted(set(species.ROWS) | {'소나무', '침엽수','활엽수','참나무'}, key=len, reverse=True)
    rows = re.findall('|'.join(map(re.escape,names)),text.partition('허가수량')[0].split('수집허가증')[-1].split('비고')[-1])
    if len(rows)!=len(amounts)-1:
        return total, None, []
    conifers = sum(v for name,v in zip(rows, amounts) if name in ('소나무','침엽수') or species.conifer(name))
    return total, [float(conifers), float(amounts[-1]-conifers)], rows


_UNIT_LABEL = r'(?:수[량련].{0,10}?본[,.]?[톤된t]\)?|수량\((?:톤|m|㎥)[^가-힣\d]{0,8})'


def _unit_label_weights(text):
    """4.0.25: 판독 순서가 섞여 '수량(㎥,본,톤)' 칸 이름 뒤에 숫자가 오는 허가증. 톤 값이 하나로 모일 때만 합계로 쓴다.
    소수점이 빠진 같은 값(61423톤·614.23톤)은 하나로 보고, '42일8톤'처럼 깨진 숫자가 있으면 쓰지 않는다."""
    m = re.search(_UNIT_LABEL, text)
    if not m:
        return None
    tail = re.split(r'목재의|「|증명업무|에따라|수집기간|20\d\d[.년]\d', text[m.end():m.end() + 120], 1)[0]
    found = []
    for x in re.finditer('(' + _NUMBER + r')(?:톤|t[o0]n)', tail):
        if x.start() and re.match(r'[^\d본톤된.,\s(:]', tail[x.start() - 1]) and x.start() > 1 and tail[x.start() - 2].isdigit():
            return None      # 숫자 사이에 글자가 끼어 깨진 값
        found.append(x[1])
    if not found and m[0].startswith('수량(톤'):
        found = re.findall(r'\((' + _NUMBER + r')\)', tail)
    if not found:
        return None
    dec = {f.replace(',', '') for f in found if '.' in f}
    plain = {f.replace(',', '') for f in found if '.' not in f}
    if dec and any(p not in {d.replace('.', '') for d in dec} for p in plain):
        return None          # 소수점이 빠진 같은 값이 아닌 다른 숫자가 섞여 있으면 쓰지 않는다
    vals = dec or plain
    if len(vals) != 1:
        return None
    total = float(next(iter(vals)))
    return (total, None, []) if total > 0 else None


def _one_group_species(text):
    """4.0.25: 허가증 본문(소재지~증명업무지침)의 수종이 모두 침엽수 또는 모두 활엽수면 그 쪽(0/1)을 돌려준다."""
    from . import species
    body = text.partition('임산물소재지')[2] or text
    body = re.split(r'증명업무지침|에따라위와같이', body, 1)[0]
    names = sorted(set(species.ROWS) | set(species.ALIASES) | {'소나무', '해송', '편백', '상수리나무', '참나무', '침엽수', '활엽수'}, key=len, reverse=True)
    hits = re.findall('|'.join(map(re.escape, names)), body)
    groups = set()
    for h in hits:
        if h in ('침엽수', '소나무', '소나무류', '해송', '곰솔', '편백', '낙엽송', '잣나무'):
            groups.add(0); continue
        if h in ('활엽수', '참나무', '상수리나무'):
            groups.add(1); continue
        canonical = species.ALIASES.get(h, h)
        if canonical not in species.ROWS:
            return None
        groups.add(0 if species.conifer(canonical) else 1)
    if '외' in re.sub(r'외\d+필지|외\d+', '', body) and hits:
        return None          # '소나무 외'처럼 다른 수종이 더 있다는 표시
    return next(iter(groups)) if len(groups) == 1 else None


def read_collect_permit(doc, L, target=None, compartment=None):
    """수집 허가증 본문과 앞 공문을 구분하고 동일 현장의 허가수량만 읽는다."""
    page_text = cert_permit341.physical(doc)
    pages = [compact(text) for text in page_text]
    bodies = []
    recognized = set()
    rejected = False
    for i, t in enumerate(pages):
        if '수집' not in t or not any(k in t for k in ('허가증', '승인', '수집을허가', '수집허가')):
            continue
        m = re.search(r'임산물소재지(.+?)벌채면적', t)
        site = cert_permit341.site(page_text[i], target) or (parcel.parse(m[1]) if m else None)
        if not site and '수집허가증' in t and '임산물소재지' in t:
            locations = parcel.find_all(t.partition('임산물소재지')[2])
            if len(locations)==1:
                site = locations[0]
        if site and target and not getattr(doc, 'user_selected', False) and not parcel.same(site, target):
            rejected = True
            continue
        recognized.add(i)
        if '허가수량' in t and ('수집면적' in t or ('수집허가증' in t and site and target)):
            bodies.append((i, t, site))
    issued = _dispatch(pages, recognized) if not rejected else {}
    if len(issued)>1:
        L.note(f'{doc.name}에 시행번호가 여러 개 있습니다. 해당 현장의 승인 공문을 구분하세요.', '충돌')
    if len(bodies) > 1:
        matched = [row for row in bodies if target and parcel.same(row[2], target)]
        if len(matched) != 1 and compartment:
            # 4.0.25: 한 파일에 소반별 허가증이 여러 장이면 같은 현장 파일명에 적힌 소반 번호의 쪽만 쓴다.
            by_sub = [row for row in bodies if re.search(r'\(\d+-\d+-' + compartment + r'\)', row[1])]
            if len(by_sub) == 1:
                matched = by_sub
                L.note(f'{doc.name}에 소반별 허가증이 여러 장입니다. 이번 현장 파일명의 {compartment}소반 허가증 쪽을 썼습니다.', '근거')
        if len(matched) == 1:
            bodies = matched
        elif len({t for _, t, _ in bodies}) > 1:
            L.note(f'{doc.name}에 다수의 수집허가증이 있습니다. 이번 현장의 허가증 면을 확인하세요.', '충돌')
            return False
    correction = False
    if len(issued)==1:
        number, page = next(iter(issued.items()))
        correction = any('정정' in pages[k] for k in (page-1,page) if k in recognized)
        L.put('approvalNo', number, '미이용 수집 승인번호',
              Source(doc.name, f'{page+1}쪽 시행번호', sha256=doc.sha256))
        dt, src = cert_permit341.dispatch_date(page_text[page], number)
        if dt and not correction:
            L.put('approvalDate', dt, '미이용 수집 승인일자',
                  Source(doc.name, f'{page+1}쪽 승인 공문 {src}', sha256=doc.sha256))
    if not bodies:
        found = cert_permit341.read_rows(doc, L, target, page_text) if not rejected else False
        return bool(issued or found)
    i, t, site = bodies[0]
    def put(key, value, label, item):
        if value is not None:
            L.put(key, value, label, Source(doc.name, f'{i+1}쪽 {item}', sha256=doc.sha256))
    if site:
        put('permitParcel', site.display(), '허가증 소재지', '임산물 소재지')
    for kind, key, title in [('수집','collectAreaM2','수집면적(㎡)'), ('벌채','fellingAreaHa','벌채면적(ha)')]:
        m = re.search(kind + r'면적[:：]?(?:총)?(' + _NUMBER + r')(㎡|m2|m²|ha)', t, re.I)
        if m:
            area = float(m[1].replace(',','')) * (10000 if m[2].lower() == 'ha' else 1)
            put(key, round(area if kind=='수집' else area/10000, 6), title, kind + '면적')
    confirmed = (getattr(doc, 'user_selected',False) or (site and target and parcel.same(site,target))) and '수집허가증' in t
    if confirmed and L.get('collectAreaM2') is None:
        areas = re.findall('(' + _NUMBER + r')(?:㎡|m2|m²)',t,re.I)
        if len(areas)==2 and areas[0]==areas[1]:
            put('collectAreaM2',float(areas[0].replace(',','')),'수집면적(㎡)','벌채·수집면적 일치')
    table = re.search(r'허가수량(.+?)수집기간', t)
    values = cert_permit341.weights(page_text[i]) if confirmed else None
    if not values or not values[1]:
        values = (_approved_weights(table[1]) if table else None) or values
    if not values and confirmed:
        values = _column_weights(t)
    label_only = False
    if not values and confirmed:
        values = _unit_label_weights(t)
        label_only = bool(values)
    if values:
        total, parts, names = values
        put('approvedTotal', total, '수집 허가수량 계(톤)', '허가수량')
        group = _one_group_species(t) if label_only else None
        if group is not None and L.get('plannedConifer') is None and L.get('plannedBroadleaf') is None:
            put('plannedConifer', total if group == 0 else 0.0, '수집예정량 침엽수(톤)', '허가수량·수종(한 갈래)')
            put('plannedBroadleaf', total if group == 1 else 0.0, '수집예정량 활엽수(톤)', '허가수량·수종(한 갈래)')
    match = re.search(r'수집기간(20\d\d\.\d{1,2}\.\d{1,2})\.?[~∼-](20\d\d\.\d{1,2}\.\d{1,2})', t)
    aligned_period = cert_permit341.period(page_text[i])
    if aligned_period:
        put('approvedPeriod', aligned_period, '수집 허가기간', '수집기간')
    elif match:
        dates = [_document_date(x) for x in match.groups()]
        if all(dates):
            put('approvedPeriod', '~'.join(dates), '수집 허가기간', '수집기간')
    dates = re.findall(r'20\d\d년\d{1,2}월\d{1,2}일|20\d{6}(?=년월일)', t)
    if dates:
        if correction:
            put('collectPermitDate', _document_date(dates[-1]), '수집허가증 발급일', '허가일')
            L.note(f'{doc.name}의 정정 시행번호와 허가증 발급일을 구분했습니다. 정정일은 동일 시행번호 자료로 확인합니다.', '근거')
        else:
            put('approvalDate', _document_date(dates[-1]), '미이용 수집 승인일자', '허가일')
    m = re.search(r'(수확|수종갱신|숲가꾸기|산지개발|산불피해목|산림병해충방제|방제)(?:벌채|모두베기|골라베기|솎아베기)', t)
    if m:
        put('purposeText', m[1], '벌채목적', '벌채목적')
    m = re.search(r'(모두베기|골라베기|모수작업|왜림작업|솎아베기|산물수집)', t)
    if m:
        put('workType', m[1], '작업종', '작업종')
    from .regions import SIGUN
    for name in SIGUN:
        if name+'수' in t[-110:] or name+'장' in t[-110:]:
            put('authority', name, '자치단체/국유림관리소', '허가기관')
            break
    cert_permit341.read_rows(doc, L, target, page_text)
    if values and parts:
        # 허가내역에 해당 필지의 침·활엽 합계가 인쇄돼 있으면 이 명시값이 우선이다.
        # 개별 수종별 반올림값을 더한 결과가 다를 때 하위 근거와 차이도 보존한다.
        for key,value,label in (('plannedConifer',parts[0],'수집예정량 침엽수(톤)'),
                                ('plannedBroadleaf',parts[1],'수집예정량 활엽수(톤)')):
            prior=L.get(key)
            put(key,value,label,'허가수량 수종·중량')
            if prior is not None and abs(prior-value) >= 0.000001:
                L.note(f'{label} · 필지별 허가내역 {prior:,.2f}톤 우선. {i+1}쪽 수종별 표시량의 합은 '
                       f'{value:,.2f}톤으로 {value-prior:+,.2f}톤 차이가 있습니다.', '수량')
        put('approvedSpeciesText', ', '.join(names), '허가증 수종', '허가수량')
    return True


def read_contract_text(doc, L):
    text = '\n'.join(doc.all_page_texts())
    t = re.sub(r'[ \t\u3000]+', ' ', text)
    if not compact(t):
        return False
    src = lambda what: Source(doc.name, what, sha256=doc.sha256)
    m = re.search(r'허\s*가\s*번\s*호\s*:?\s*(산림[가-힣]{1,4}과)\s*[-—–‐]\s*(\d{2,6})(?!\d)', t)
    if m:
        L.put('approvalNo', f'{m.group(1)}-{m.group(2)}', '미이용 수집 승인번호', src('계약서 2. 허가번호'))
    m = re.search(r'면\s*적\s*\(ha\)\s*예정수량\s*\(ton\)\s*\n?\s*([\d.]+)\s+([\d,]+\.\d+)', t)
    if m:
        L.put('contractAreaHa', float(m.group(1)), '계약서 면적(ha)', src('계약서 면적'))
        L.put('contractPlannedTotal', float(m.group(2).replace(',', '')), '공급계약서 예정수량(톤)', src('계약서 예정수량(ton)'))
    m = re.search(r'계\s*약\s*일\s*자\s*:?[ ]*(20\d\d[.\-]\s*\d{1,2}[.\-]\s*\d{1,2}|\d{6})', t)
    if m:
        L.put('contractDate', m.group(1), '계약일자', src('계약서 3. 계약일자'))
    else:
        L.note(f'{doc.name}: 계약일자 칸이 비어 있습니다(원본 그대로).', '계약서')
    return True


LABELS = {  # previous certificate workbook: label in B/G/R/T -> value cell to the right
    'authority': (r'자치단체', 'D'), 'permitNo': (r'허가\(신고\)또는매각·?산림사업번호', 'D'),
    'permitDate': (r'허가\(신고\)또는매각·?산림사업일자', 'I'), 'holder': (r'수허가자또는매수자', 'D'),
    'workType': (r'작업종', 'D'), 'speciesText': (r'^수종$', 'I'), 'fellingCount': (r'본수\(본\)', 'I'),
    'approvalNo': (r'미이용수집승인번호', 'S'), 'approvalDate': (r'미이용수집승인일자', 'S'),
    'collectAreaM2': (r'수집면적\(m2\)', 'U'), 'writtenDate': None,
}


def read_baseline(doc):
    """Values of a previously written certificate workbook (sheet 1.발급신청서), with their cells."""
    tab = find_sheet(doc.sheets, '1.발급신청서')
    sh = (doc.sheets or {}).get(tab)
    if not sh:
        return {}
    cells = sh['cells']
    out = {}
    by_row = {}
    for ref, (v, f) in cells.items():
        m = re.match(r'([A-Z]+)(\d+)', ref)
        by_row.setdefault(int(m.group(2)), {})[m.group(1)] = v
    for key, spec in LABELS.items():
        if not spec:
            continue
        pat, vcol = spec
        for r, row in sorted(by_row.items()):
            hit = any(isinstance(row.get(lc), str) and re.search(pat, compact(row.get(lc))) for lc in ('B', 'G', 'R', 'T'))
            if hit and row.get(vcol) not in (None, ''):
                value = row[vcol]
                if key in ('approvalNo','approvalDate','permitNo','permitDate') and str(value).strip() in ('0','0.0','-','미확인'):
                    continue
                if key == 'collectAreaM2':
                    # 일부 도로변 작업의 구 양식은 면적란에 작업 내용 또는 대시가 있다.
                    value = weigh._num(re.sub(r'(?:㎡|m²|m2)$', '', compact(str(value)), flags=re.I))
                    if value is None or value <= 0:
                        continue
                out[key] = (value, f'{tab}!{vcol}{r}')
                break
    for r, row in sorted(by_row.items()):
        if row.get('M') and compact(str(row.get('M'))) == '무게톤':
            for col, field, other in (('O','plannedConifer','P'), ('P','plannedBroadleaf','O')):
                value = row.get(col)
                ref = f'{tab}!{col}{r}'
                # 단일 수종의 구 서식은 반대편 수량 칸이 비어 있다. 합계와 배분율도 일치해야 한다.
                ratio = by_row.get(r+1, {})
                if (value in (None, '') and isinstance(row.get('N'), (int, float)) and row['N'] > 0
                        and row.get(other) == row['N'] and ratio.get(col) == 0 and ratio.get(other) == 1):
                    value = 0
                    ref = f'{tab}!N{r}:P{r+1}'
                out[field] = (value, ref)
        a = row.get('A')
        if isinstance(a, str) and re.fullmatch(r'\s*20\d\d\s*년\s*\d{0,2}\s*월\s*\d{0,2}\s*일\s*', a):
            out['writtenDate'] = (a, f'{tab}!A{r}')
        d = row.get('D')
        if isinstance(d, str) and '[' in d and '√' in d and r < 20:
            prior, cells = out.get('purposeMarks', ('', ''))
            out['purposeMarks'] = (prior + ' ' + d, ', '.join(filter(None, (cells, f'{tab}!D{r}'))))
    return out


def page_image(path, index=0, dpi=170):
    img = readers.render_page(path, index, dpi)
    return readers.image_bytes(img)


def pdf_photos(path, min_pt=60, dpi=200):
    """Photos of a photo-sheet PDF: image objects merged into regions (strips join), cropped from the rendered page."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw
    out = []
    pdf = pdfium.PdfDocument(str(path))
    # 기존 발급신청서 묶음에서 등록증·계산서까지 현장 사진으로 뽑지 않는다.
    photo_pages = []
    for pi in range(len(pdf)):
        page = pdf[pi]
        text = page.get_textpage()
        body = compact(text.get_text_bounded())
        if '사진대지' in body or re.search(r'산림에서반출[전후]사진', body):
            photo_pages.append(pi)
        text.close()
        page.close()
    for pi in photo_pages or range(len(pdf)):
        page = pdf[pi]
        w, h = page.get_size()
        boxes = []
        for obj in page.get_objects():
            if obj.type == raw.FPDF_PAGEOBJ_IMAGE:
                l, b, r, t = obj.get_bounds()
                boxes.append([l, b, r, t])
        merged = True
        while merged:
            merged = False
            for i in range(len(boxes)):
                for j in range(i + 1, len(boxes)):
                    A, B = boxes[i], boxes[j]
                    if A[0] <= B[2] + 2 and B[0] <= A[2] + 2 and A[1] <= B[3] + 2 and B[1] <= A[3] + 2:
                        boxes[i] = [min(A[0], B[0]), min(A[1], B[1]), max(A[2], B[2]), max(A[3], B[3])]
                        boxes.pop(j)
                        merged = True
                        break
                if merged:
                    break
        boxes = [x for x in boxes if x[2] - x[0] >= min_pt and x[3] - x[1] >= min_pt]
        if not boxes:
            page.close()
            continue
        img = page.render(scale=dpi / 72).to_pil().convert('RGB')
        k = dpi / 72
        boxes.sort(key=lambda x: (-x[3], x[0]))
        # 각 사진 바로 아래의 캡션만 읽는다. 같은 PDF의 '반출 전'을
        # 다음 사진이나 다음 페이지까지 적용하지 않는다.
        text = page.get_textpage()
        for l, b, r, t in boxes:
            picture = img.crop((int(l * k), int((h - t) * k), int(r * k), int((h - b) * k)))
            below = max([0, b - 62] + [top for left, _, right, top in boxes
                                       if top < b and min(right, r) > max(left, l)])
            if b > below:
                picture.info['muiCaption'] = text.get_text_bounded(l, below, r, b)
            out.append((picture, pi))
        text.close()
        page.close()
    pdf.close()
    return out


# ---------------------------------------------------------------- the case
class CertCase:
    def __init__(self, docs, options, target_parcel, vendor, applicant_key, sample_path, ledger=None):
        from copy import copy
        from .photo_preview import assigned
        from .independent343 import for_review
        self.options = options or {}
        self.docs = []
        for doc in docs:
            if not doc.in_scope or for_review(doc, 'cert'):
                continue  # 발급신청서 사본은 비교용으로만 사용
            if (self.options.get('photoTypes') or self.options.get('photoStages')) and assigned(doc, self.options):
                # 세션의 분류를 변경하면 다음 작성 때 선택 해제가 반영되지 않는다.
                doc = copy(doc)
                doc.group, doc.subtype = 'photo', ''
            self.docs.append(doc)
        self.parcel = target_parcel
        self.full_site = parcel.site_address(target_parcel, 'full')
        self.source = Path(sample_path)
        self.sample, self.template_sha = resolve_template(self.source)
        official = next((s for s in sample_list() if Path(s['path']) == self.source), None)
        self.template_vendor = sample_vendor(official['label']) if official else None
        original_name = next((filename for sha, (filename, converted_sha) in CONVERTED.items()
                              if self.template_sha in (sha, converted_sha)), None)
        self.verified_vendor = sample_vendor(Path(original_name).stem) if original_name else None
        if self.verified_vendor and self.template_vendor and self.verified_vendor != self.template_vendor:
            raise ValueError('양식 파일명의 업체와 원본 등록증 업체가 다릅니다. 거래처별 양식을 확인하세요.')
        # 파일명과 무관하게 등록한 동일 서식의 업체와 직인도 기존 14번 양식처럼 다룬다.
        self.template_vendor = self.template_vendor or self.verified_vendor
        if str(vendor or '').startswith('등록 원본'):
            vendor = None
        self.vendor = vendor or self.template_vendor
        self.applicant = applicant_key or companies.FOREST
        self.L = ledger or Ledger()
        self.L.put('certTemplate', self.source.name, '증명서 원본 양식',
                   Source(self.source.name, official['source'] if official else '등록 원본', sha256=self.template_sha),
                   status='서식근거')
        if self.template_vendor and self.vendor and sample_vendor(self.vendor) != self.template_vendor:
            self.L.note('서식 업체와 현장 업체가 다릅니다. 수집허가·신고인 기준으로 계약 당사자를 채웁니다.', '계약서')
        self.media_counts = dict(taxInvoice=0, photo=0, seals=0)
        self.photo_stages = {}
        self.rows = []
        self.baseline = {}
        self._baseline_sources = {}
        self.baseline_doc = None
        self.collection_doc = None
        self.checks = []
        self.blocking = []        # 이대로는 제출할 수 없는 문제(계측증명서 줄 초과 등)

    def scoped(self, *groups):
        return [d for d in self.docs if d.in_scope and d.group in groups]

    def _compartment_hint(self):
        """4.0.25: 계량자료 등 같은 현장 파일명의 '(1소반)'·'(1-0-1)' 소반 번호. 하나로 정해질 때만 쓴다."""
        found = set()
        for d in self.docs:
            if not d.in_scope:
                continue
            found |= set(re.findall(r'\((\d+)소반\)', d.name)) | set(re.findall(r'\(\d+-\d+-(\d+)\)', d.name))
        return next(iter(found)) if len(found) == 1 else None

    # ------------------------------------------------------------ read
    def read(self):
        L = self.L
        for d in self.docs:
            if not d.in_scope or (d.group != 'permit' and d.suffix not in ('.pdf','.hwp','.hwpx','.png','.jpg','.jpeg','.tif','.tiff','.bmp')):
                continue
            if d.group == 'permit' or d.suffix == '.pdf':
                d.run_ocr()
            # 허가증 뒤에 발급신청서 안내가 함께 있으면 문서 단위 분류가 달라질 수 있다.
            is_permit = cert_permit341.is_permit(d)
            if not is_permit and cert_permit341.is_issued(d):
                L.note(f'{d.name} · 이전 증명서 발급 공문입니다. 벌채·수집 승인번호와 분리했습니다.', '근거')
            elif is_permit or d.subtype == 'collect_permit' or '수집허가증' in compact(d.name):
                if not read_collect_permit(d, L, self.parcel, self._compartment_hint()):
                    L.note(f'{d.name}: 스캔본이라 글자를 읽지 못했습니다(Windows OCR에서 다시 판독). 승인일자·허가수량 등은 이 파일 원본을 보고 확인하세요.', '판독')
            elif d.group == 'permit':
                ce.read_permit(d, L, None)
        from . import scan333, permit_fields342
        permit_fields342.resolve(self,self.docs,cert=True)
        scan333.apply(self)
        for d in self.scoped('contract'):
            if d.suffix in ('.pdf', '.jpg', '.jpeg', '.png', '.hwp', '.hwpx'):
                d.run_ocr()
                read_contract_text(d, L)
        for d in self.scoped('design'):
            if any(find_sheet(d.sheets, form) for form in ('허가신청서', '신청서', '1.발급신청서')):
                continue
            try:
                ce.read_design(d, L)
            except Exception as e:
                L.note(f'{d.name} 판독 실패: {e}', '판독')
        self._read_measurements()
        from . import official344
        official344.reapply(self)
        self._case_workbooks()
        from . import permit345, permit_units421
        permit345.complete(self)
        permit_units421.fix(self)                # 4.0.21: 허가수량의 재적(㎥)·톤 구분
        from . import permit_form421
        permit_form421.fill(self)                # 4.0.21: 앞 단계가 못 읽은 허가증 칸
        from . import notice421
        notice421.fix(self)                      # 4.0.21: 허가번호·승인번호·일자·작업종·본수

    def _read_measurements(self):
        """파일의 대표 분류와 무관하게 선택한 모든 계측표를 읽어 전표 단위로 대조한다."""
        from . import cert_measure_pdf
        L, rows = self.L, []
        prior_issues = len(self.blocking)
        for d in self.docs:
            if not d.in_scope:
                continue
            pdf = d.suffix == '.pdf'
            if (not pdf and not d.sheets and d.group != 'weigh' and not (getattr(d, 'error', '') and
                    d.suffix in ('.xlsx', '.xls', '.xlsm', '.csv', '.tsv', '.txt'))):
                continue
            issues = []
            parsed, notes = cert_measure_pdf.read(d, issues) if pdf else weigh.read_sheets(d, issues=issues)
            for note in notes:
                L.note(note, '계근')
            self.blocking.extend(issues)
            if not parsed:
                if not issues and (d.group == 'weigh' or notes or find_measurements(d.sheets)):
                    self.blocking.append(f'{d.name} · 계측 전표 판독 0건. 날짜·차량번호·실중량 또는 수량(kg/t)을 확인하세요.')
                elif not issues and getattr(d, 'error', '') and not pdf:
                    self.blocking.append(f'{d.name} · 표를 읽지 못했습니다. 계측 내역 포함 여부를 확인하세요.')
                continue
            rows.extend(parsed)
        # 직전 발급신청서가 전표 파일을 대신하지 않도록 입력 단계에서 해당 사본을 분리했다.
        keep, pending, dup = weigh.select(rows, self.parcel, direct=True)
        self.rows = keep
        if any(not row.get('site') for row in keep):
            L.note('계근 원본에서 소재지가 비어 있는 행도 이번 첨부로 합산했습니다.', '계근')
        def origin(r):
            return r['_path'] + ' · ' + r['sheet'] + '!' + r['_cell']
        if pending:
            for r in pending:
                L.note(f'{origin(r)} · 원본 {r["_rawNet"]!s} · 합산 보류. {r["_review"]}', '계근')
            self.blocking.append(f'계측 {len(pending)}건 합산 보류. {origin(pending[0])} · {pending[0]["_review"]}')
        revisions = 0
        for skipped, used in dup:
            if skipped.get('_superseded'):
                revisions += 1
                L.note(f'{origin(skipped)} {skipped["net"]:,} kg → {origin(used)} '
                       f'{used["net"]:,} kg · {skipped["_superseded"]}', '계근 정정')
            else:
                L.note(f'{origin(skipped)} · {origin(used)}와 전표가 겹쳐 한 번만 합산했습니다.', '계근')
        for row in keep:
            if row.get('_revisionCheck'):
                issue = f'{origin(row)} · {row["_revisionCheck"]}'
                self.blocking.append(issue)
                L.note(issue, '계근 정정 확인')
        unknown = [r for r in keep if r.get('_unitCheck')]
        if unknown:
            self.blocking.append(f'수량 단위 미기재 {len(unknown)}건은 계측표 기준 kg로 잠정 집계했습니다. {origin(unknown[0])} 등 단위를 확인하세요.')
        kg = weigh.total_kg(keep) if keep else None
        self.weigh_summary = dict(seen=len(rows), included=len(keep), duplicate=len(dup),
                                  held=len(pending), kg=kg, review=not keep or len(self.blocking) > prior_issues)
        if revisions:
            self.weigh_summary['revised'] = revisions
        changes = f' · 정정 전 {revisions}건' if revisions else ''
        self.checks.append(('계측 원본 대조', f'판독 {len(rows)}건',
                            f'반영 {len(keep)}건 · 중복 {len(dup)-revisions}건{changes} · 보류 {len(pending)}건'))
        if keep:
            fact = L.put('weighTotalKg', kg, '계근 실중량 합계(kg)',
                         Source('직접 첨부한 계측표', f'{len(keep)}건 합산'), status='계산')
            for i, r in enumerate(keep, DATA_FIRST):
                fact.sources.append(Source(r['_path'], f'{r["sheet"]}!{r["_cell"]} → 6.계측증명서!J{i}',
                                           f'{r["_rawNet"]} → {r["net"]} kg', r['_sha']))
            L.put('weighCount', len(keep), '계근 차량대수', Source('계근 자료', '중복 제외'), status='계산')
            a, b = weigh.period(keep)
            L.put('periodStart', a, '수집기간 시작(계근 첫날)', Source('계근 자료', '최소 계량일자'), status='계산')
            L.put('periodEnd', b, '수집기간 끝(계근 마지막날)', Source('계근 자료', '최대 계량일자'), status='계산')
        else:
            L.missing('weighTotalKg', '계근 실중량', '첨부한 계근표에서 계량일자·차량번호·실중량을 확인하세요.')
            self.blocking.append('첨부 자료에서 유효한 계근 전표를 읽지 못했습니다.')

    def _case_workbooks(self):
        """이번에 직접 첨부한 수집신청서만 증명서의 보완 근거로 사용한다."""
        seen = set()
        for doc in self.docs:
            if not doc.in_scope or not doc.sheets or doc.sha256 in seen or find_sheet(doc.sheets, '1.발급신청서'):
                continue
            if not any(find_sheet(doc.sheets, title) for title in ('허가신청서', '신청서')):
                continue
            item = site_reader.parse_sheets(doc.sheets, doc.name, doc.sha256, direct=True)
            if not item or item.get('imageOnly'):
                self.L.note(f'{doc.name} · 수집신청서 표 구조를 판독할 수 없습니다.', '판독')
                continue
            if doc.sha256:
                seen.add(doc.sha256)
            existing = set(self.baseline)
            cert_basis.apply_collection(self, doc, item)
            for key in self.baseline.keys() - existing:
                self._baseline_sources[key] = doc
            fields, refs = item['fields'], item['refs']
            if 'volume' in refs and 'volume' not in item.get('recovered', ()):
                contract344._reference_volume(self, doc, fields.get('volume'), fields.get('tons'), refs['volume'])
            title = item['sheet']
            values = site_reader._Values(doc.sheets)
            row = next((n for n in (18,16,14) if '임산물소재지' in compact(str(values.value(title,'B'+str(n))))), None)
            if row:
                raw, cells = site_reader._read_fields(values,title,row,item['layout'])
                if raw.get('applicantName') and cells.get('applicantName'):
                    ref = Source(doc.name, cells['applicantName'], sha256=doc.sha256)
                    self.L.put('applicationCollector', raw['applicantName'], '수집신청서 신청인', ref, status='참고')
                    if not self.L.get('collectorName') and not self.L.has_conflict('collectorName'):
                        self.L.put('collectorName', raw['applicantName'], '수집신청인', ref, status='참고')

    # ------------------------------------------------------------ decide
    def from_baseline(self, key, label, transform=None, primary_ok=True):
        """Compare an attached collection application against the official permit."""
        if key not in self.baseline:
            return
        v, cell = self.baseline[key]
        if v in (None, ''):
            return
        vv = transform(v) if transform else v
        doc = self._baseline_sources.get(key, self.baseline_doc)
        cell = cell.removeprefix(doc.name + ' · ')
        src = Source(doc.name, cell, sha256=doc.sha256)
        f = self.L.facts.get(key)
        if f is not None and f.value is not None and f.status not in ('미확인',):
            same = (abs(float(f.value) - float(vv)) < 1e-6) if isinstance(f.value, (int, float)) and isinstance(vv, (int, float)) \
                else parcel.short_province(compact(str(f.value))) == parcel.short_province(compact(str(vv)))
            if same:
                f.sources.append(src)
            else:
                f.alternatives.append((vv, src))
                self.L.note(f'{label}: 현장 원본 ‘{f.value}’ / 수집신청서 {cell} ‘{vv}’ — 원본 값을 썼습니다.', '대조')
            return
        self.L.put(key, vv, label, src, status='참고',
                   note='이번 첨부 수집신청서에서 참조했습니다.')

    def decide(self):
        L = self.L
        from .permit_fields342 import permit_site
        if not getattr(self,'explicit_site',False):
            self.parcel=permit_site(self)
        self.full_site = parcel.site_address(self.parcel, 'full', L.get('permitParcel'), L.get('siteParcelPermit'))
        L.put('site', self.site_text(), '임산물 소재지', Source('이번 첨부 파일', '필지 판정'))
        b = self.from_baseline
        dot = lambda v: (weigh._date(v) or str(v)).replace('-', '.')[:10]
        b('authority', '자치단체/국유림관리소', lambda v: compact(v))
        b('permitNo', '벌채 허가(신고)번호')
        if L.get('permitDate') and '-' in str(L.get('permitDate')):
            L.facts['permitDate'].value = dot(L.get('permitDate'))
        b('permitDate', '벌채 허가(신고)일자', dot)
        b('holder', '수허가자 또는 매수자', lambda v: compact(v))
        b('workType', '작업종')
        b('speciesText', '수종')
        if not L.get('speciesText') and L.get('approvedSpeciesText'):
            L.put('speciesText', L.get('approvedSpeciesText'), '수종', L.facts['approvedSpeciesText'].sources[0])
        b('fellingCount', '본수', lambda v: int(float(v)) if str(v).replace('.', '').isdigit() else v)
        b('approvalNo', '미이용 수집 승인번호')
        b('approvalDate', '미이용 수집 승인일자', dot)
        if not L.get('authority') and self.parcel.sigun:
            L.put('authority', self.parcel.sigun, '자치단체/국유림관리소', Source('현장 주소', '소재지 시·군'),
                  status='판단', note='허가기관이 국유림관리소 등 별도 기관인지 확인')
        b('collectAreaM2', '수집면적(㎡)', lambda v: float(str(v).replace(',', '')))
        # 신청서와 허가증의 면적은 각각 별도 보관한다. 서로 다른 사업 면적도 있을 수 있다.
        for key, label in [('speciesText', '허가수종'), ('workType', '작업종'), ('fellingAreaHa', '벌채면적(ha)')]:
            if not L.get(key):
                L.missing(key, label, '수집허가증의 벌채면적과 허가내용 또는 수집신고서에서 확인하세요.')
        # purpose
        if L.get('purposeText'):
            p = L.get('purposeText')
            L.put('purpose', p if ' · ' in p else next((x for x in PURPOSES if x.startswith(p[:2])), p), '벌채목적', L.facts['purposeText'].sources[0])
        b('purpose', '벌채목적')
        if 'purposeMarks' in self.baseline:
            v, cell = self.baseline['purposeMarks']
            labs = re.findall(r'\[\s*√\s*\]\s*([^\[\]]+)', v)
            if labs:
                b2 = ' · '.join(compact(v) for v in labs)
                if L.get('purpose') and compact(L.get('purpose')) != b2:
                    L.note(f'벌채목적: 허가증 ‘{L.get("purpose")}’ / 기존 작성본 ‘{b2}’', '대조')
                elif not L.get('purpose'):
                    L.put('purpose', b2, '벌채목적', Source(self.baseline_doc.name, cell), status='참고')
        if not L.get('purpose'):
            L.missing('purpose','벌채목적','수집승인 공문이나 수집허가증의 벌채목적을 확인하세요.')
        # 허가증·신청서·계약서의 총량을 구분한다. 승인 원문이 없을 때만 예정량으로 보완한다.
        if L.get('approvedTotal') is None:
            for key, label in (('applicationTotal','수집신청서 기재 합계'), ('contractPlannedTotal','공급계약서 예정수량')):
                if L.get(key) is not None:
                    L.put('approvedTotal', L.get(key), label, L.facts[key].sources[0], status='참고')
                    break
        total = L.get('approvedTotal')
        if (L.get('contractPlannedTotal') is not None and total is not None
                and abs(total - L.get('contractPlannedTotal')) >= 0.005):
            self.checks.append(('공급계약서 예정수량', f"{L.get('contractPlannedTotal'):,.2f}톤", '허가증·신청서와 구분'))
        bc, bb = self.baseline.get('plannedConifer', (None, ''))[0], self.baseline.get('plannedBroadleaf', (None, ''))[0]
        if isinstance(bc, (int, float)) and isinstance(bb, (int, float)):
            doc = self._baseline_sources.get('plannedConifer', self.baseline_doc)
            cells = [self.baseline[k][1].removeprefix(doc.name + ' · ') for k in ('plannedConifer', 'plannedBroadleaf')]
            src = Source(doc.name, ', '.join(cells), sha256=doc.sha256)
            if total is None or abs(bc + bb - total) < 0.005:
                L.put('plannedConifer', bc, '수집예정량 침엽수(톤)', src, status='참고',
                      note='이번 첨부 작성본의 침·활엽 합계와 승인수량이 일치합니다.' if total and abs(bc + bb - total) < 0.005 else '')
                L.put('plannedBroadleaf', bb, '수집예정량 활엽수(톤)', src, status='참고')
            else:
                L.note(f'첨부 수집신청서 예정량 {bc}+{bb}={bc + bb:.2f}톤이 허가수량 {total:.2f}톤과 달라 쓰지 않았습니다.', '대조')
        if L.get('plannedConifer') is None or L.get('plannedBroadleaf') is None:
            need = (f'기재 합계 {total:.2f}톤은 확인했지만 침엽수·활엽수 나눔 근거가 없습니다. 수종별 허가수량이 적힌 허가증 쪽을 올리세요.'
                    if total else '미이용 산림바이오매스 수집 허가증(허가수량 칸)을 올리세요.')
            L.missing('plannedConifer', '수집예정량 침엽수(톤)', need)
            L.missing('plannedBroadleaf', '수집예정량 활엽수(톤)', need)
        if total is None and L.get('plannedConifer') is not None and L.get('plannedBroadleaf') is not None:
            L.put('approvedTotal', round(L.get('plannedConifer') + L.get('plannedBroadleaf'), 2), '수집예정량 계(톤)',
                  Source('계산', '침엽수+활엽수'), status='계산')
            if self.collection_doc and not L.get('approvalNo'):
                self.blocking.append('수집신청서 예정량으로 침엽수·활엽수를 배분했습니다. 수집 허가수량 확인이 필요합니다.')
        total = L.get('approvedTotal')
        # N5는 침·활엽 표시값의 수식 합계다. 허가증의 별도 합계를 덮어쓰지 않는다.
        pc, pb = L.get('plannedConifer'), L.get('plannedBroadleaf')
        if pc is not None and pb is not None:
            split = Decimal(str(pc)) + Decimal(str(pb))
            L.put('plannedSplitTotal', float(split), '수종별 중량 합계(톤)',
                  Source('1.발급신청서', '침엽수 + 활엽수'), status='계산')
            if total is not None and L.facts['approvedTotal'].status == '확인':
                delta = split - Decimal(str(total))
                L.put('permitSplitDelta', float(delta), '수종 합계와 허가수량 차이(톤)',
                      Source('계산', '수종별 합계 − 허가증 수량'), status='계산')
                self.checks.append(('수종별 중량 합계', f'{split:,.2f}톤', f'허가수량과 차이 {delta:+,.2f}톤'))
                if abs(delta) >= Decimal('0.005'):
                    self.checks.append(('양식 산식 기준', f"{split*Decimal('1.3'):,.2f}톤", '수종별 중량 합계 × 1.3'))
                    L.note(f'허가증 {total:,.2f}톤과 수종별 합계 {split:,.2f}톤을 구분했습니다. '
                           '양식의 배분 수식은 수종별 합계를 기준으로 계산합니다.', '수량')
        if not L.get('approvalDate'):
            L.missing('approvalDate', '미이용 수집 승인일자', '수집 허가증 하단의 허가 일자 또는 승인 공문의 시행일을 확인하세요.')
        if not L.get('approvalNo'):
            L.missing('approvalNo', '미이용 수집 승인번호', '수집 승인 공문의 시행번호(예: 산림녹지과-0000)가 보이는 쪽을 올리세요.')
        for key, lab in [('authority', '자치단체'), ('permitNo', '벌채 허가(신고)번호'), ('permitDate', '벌채 허가(신고)일자'),
                         ('holder', '수허가자 또는 매수자'), ('fellingCount', '본수'), ('collectAreaM2', '수집면적(㎡)')]:
            if not L.get(key):
                L.missing(key, lab, '벌채 허가(신고) 공문·신고수리증 또는 수집 허가증에서 확인하세요.')
        entered = weigh._date(self.options.get('receiptDate'))
        if entered:
            year, month, day = entered.split('-')
            # 3.2: 실제 제출본(15번 폴더 258건)은 모두 일(日)을 비워 두고 제출 때 손으로 적는다.
            if self.options.get('writtenDay', 'blank') == 'full':
                text = f'{year} 년      {month}월     {day}일'
            else:
                text = f'{year} 년      {month}월       일'
            L.put('writtenDate', text, '신청서 작성일', Source('접수일', entered), status='직접입력')
        elif self.baseline.get('writtenDate'):
            b('writtenDate', '신청서 작성일')
        if not L.get('approvedTotal') or L.get('plannedConifer') is None or L.get('plannedBroadleaf') is None:
            self.blocking.append('실계근량까지 집계했습니다. 허가수량과 침엽수·활엽수 배분 근거를 확인하세요.')
        # quantity checks
        kg = L.get('weighTotalKg')
        if total and L.facts['approvedTotal'].status != '확인':
            label = L.facts['approvedTotal'].label
            self.checks.append((label, f'{total:,.2f}톤', '허가수량 미확인'))
            L.note(f'{label} {total:,.2f}톤은 참고 수량입니다. 허가증 기재 합계는 별도 확인하세요.', '수량')
        elif kg and total:
            t = kg / 1000
            self.checks += [('계근 합계', f'{t:,.2f}톤', f'{L.get("weighCount")}건 · 중복 제외'),
                            ('허가수량(수집예정량)', f'{total:,.2f}톤', L.facts['approvedTotal'].sources[0].file),
                            ('차이', f'{t - total:+,.2f}톤 ({(t / total - 1) * 100:+.2f}%)', '계근 합계 − 허가수량'),
                            ('허가수량 기준', f'{total * 1.3:,.2f}톤', '허가수량 × 1.3')]
            L.note(f'계근 합계 {t:,.2f}톤은 허가수량 {total:,.2f}톤보다 {t - total:+,.2f}톤입니다. 허가수량 × 1.3 기준 {total * 1.3:,.2f}톤 '
                   f'{"이내" if t <= total * 1.3 + 1e-9 else "초과"}이며, 발급 여부와 인정량은 기관이 정합니다(이 프로그램은 발급을 확정하지 않습니다).', '검산')
        self.checks.append(('계근 건수', str(L.get('weighCount') or 0), '같은 날짜·차량·시간·실중량·전표번호는 한 번만'))

    def site_text(self, value=None):
        """임산물 소재지 표기. 실제 제출본(7월 이후 161건 중 153건)처럼 시·도를 줄여 쓴다(전북 임실군 …).
        siteStyle=full 이면 정식 명칭(전북특별자치도 …)."""
        # 개별 계근 전표에 명시된 추가 필지 수는 그대로 살리고 붙임 표기만 정리한다.
        # 특정 필지의 전표에 현장 전체의 ‘외 N필지’를 임의로 붙이지 않는다.
        if value and '외' in str(value):
            ticket = parcel.parse(str(value))
            if ticket and ticket.other_count and ticket.key == self.parcel.key and parcel.same(ticket, self.parcel):
                return parcel.site_address(ticket, self.options.get('siteStyle', 'province'), self.parcel)
        full = parcel.full_address(value) if value else self.full_site
        if not full or self.options.get('siteStyle', 'province') == 'full':
            return full
        return parcel.short_province(full)

    @staticmethod
    def _date_cell(book, sheet, ref, value):
        """양식의 날짜 칸이 ‘260917’ 같은 여섯 자리 숫자에 표시 형식(2026-09-17)을 입힌 칸이면 숫자로 넣는다.
        실제 제출본(7월 이후)의 허가일·승인일·계약일이 이 방식이다. 그런 칸이 아니면 글자 그대로 둔다."""
        cell = sheet.cells().get(ref)
        iso = weigh._date(value)
        if cell is None or not iso:
            return value
        st = book._styles()
        xf = st.find(Q('cellXfs')).findall(Q('xf'))[int(cell.get('s') or 0)]
        code = ''
        formats = st.find(Q('numFmts'))
        if formats is not None:
            code = next((f.get('formatCode') or '' for f in formats.findall(Q('numFmt'))
                         if f.get('numFmtId') == xf.get('numFmtId')), '')
        bare = re.sub(r'"[^"]*"|\\.', '·', code)
        if re.search(r'#{2}·+#{2}·+#{2}', bare) and not re.search(r'[ymdhs]', bare, re.I):
            year, month, day = iso.split('-')
            return int(year[2:] + month + day)
        return value

    # ------------------------------------------------------------ write
    def write(self, out_path):
        L = self.L
        from . import cert_prior421
        cert_prior421.apply(self)                # 4.0.21: 같은 현장 기존 증명 작성본과 다른 칸 고침
        book = Book(str(self.sample))
        cert_layout.relative_drawings(book)
        self.media_counts = dict(taxInvoice=0, photo=0, seals=0)
        self.photo_stages = {}
        a = book['1.발급신청서']
        m = book['6.계측증명서']

        def put(sheet, ref, value, key=None, formula=None):
            if value is None and formula is None:
                return
            if key == 'applicantPhone' and isinstance(value, str):
                from .collect_layout332 import set_phone_email
                r = set_phone_email(sheet, ref, value)
            else:
                r = sheet.set(ref, value, formula=formula)
            if key:
                if key not in L.facts:
                    L.put(key, value, key, Source('양식 작성 규칙', f'{sheet.name}!{r}'), status='계산')
                L.target(key, f'{sheet.name}!{r}')

        rows = self.label_rows(a)
        # 신청인이 달라진 경우 다른 명의의 직인을 잘못 사용하는 일을 막는다.
        original_applicant = a.read(f'D{rows["applicant"]}')[0] if rows.get('applicant') else ''
        ak = self.applicant
        found = companies.find(str(original_applicant or ''))
        if found and ak not in found and any(p['media'] for p in book.pictures(a.name)):
            raise ValueError('선택한 신청인과 양식의 신청인 직인이 일치하지 않습니다. 해당 명의 양식을 선택하세요.')
        name = companies.value(ak, 'cert', 'certApplicant') or companies.value(ak, 'collect', 'applicant')
        phone = companies.value(ak, 'cert', 'certPhone') or companies.value(ak, 'collect', 'phone')
        addr = companies.value(ak, 'cert', 'certAddress') or companies.value(ak, 'collect', 'address')
        addr = L.get('applicantAddress') or (parcel.full_address(addr) if addr else addr)
        for key, lab, val in [('applicantName', '신청자 성명(업체명)', name), ('applicantPhone', '신청자 전화번호', phone), ('applicantAddress', '신청자 주소', addr)]:
            if key=='applicantAddress' and L.get(key):
                continue
            if val:
                L.put(key, val, lab, Source(companies.source(ak, 'cert', key.replace('applicant', 'cert').replace('Name', 'Applicant')) or '회사 원장'), status='회사원장')
            else:
                L.missing(key, lab, f'{ak} 명의 증명 신청서 원본 칸이 없습니다.')
        r = rows.get('applicant')
        if r:
            for col, key in (('D', 'applicantName'), ('I', 'applicantPhone')):
                if L.get(key):
                    put(a, f'{col}{r}', L.get(key), key)
                else:
                    a.set(f'{col}{r}', None)
            if L.get('applicantAddress'):
                put(a, f'D{r + 1}', L.get('applicantAddress'), 'applicantAddress')
            else:
                a.set(f'D{r + 1}', None)
        # felling permit info
        for rk, col, key, tf in [('authority', 'D', 'authority', spaced), ('permitNo', 'D', 'permitNo', None), ('permitNo', 'I', 'permitDate', None),
                                 ('holder', 'D', 'holder', spaced), ('workType', 'D', 'workType', None), ('workType', 'I', 'speciesText', None),
                                 ('area', 'I', 'fellingCount', None)]:
            r = rows.get(rk)
            if not r:
                continue
            v = L.get(key)
            if v is None:
                a.set(f'{col}{r}', None)
            elif key == 'permitDate':
                put(a, f'{col}{r}', self._date_cell(book, a, f'{col}{r}', v), key)
            else:
                put(a, f'{col}{r}', tf(v) if tf else v, key)
        if rows.get('workType') and L.get('speciesText'):
            a.set_align(f'I{rows["workType"]}',horizontal='center',vertical='center',shrinkToFit='1',wrapText='0')
        r = rows.get('purpose')
        if r:
            p = L.get('purpose')
            for k in range(3):
                t = a.read(f'D{r + k}')[0] or ''
                selected = compact(p).replace('ㆍ', '·')
                def mark(match):
                    label = compact(match[1]).replace('ㆍ', '·')
                    tick = bool(label and label in selected)
                    return ('[ √] ' if tick else '[   ] ') + match[1].lstrip()
                t = re.sub(r'\[\s*[√✓✔Vv∨]?\s*\]([^\[]+)', mark, t)
                put(a, f'D{r + k}', t)
            if p:
                L.target('purpose', f'1.발급신청서!D{r}:D{r + 2}')
        # helper area (M~V): planned quantity, approval no/date, site, area
        hr = self.helper_rows(a)
        if hr.get('weight'):
            for col, key in (('O', 'plannedConifer'), ('P', 'plannedBroadleaf')):
                v = L.get(key)
                if v is None:
                    a.set(f'{col}{hr["weight"]}', None)
                else:
                    put(a, f'{col}{hr["weight"]}', v, key)
        for hk, key in (('approvalNo', 'approvalNo'), ('approvalDate', 'approvalDate')):
            if hr.get(hk):
                v = L.get(key)
                if v is None:
                    a.set(f'S{hr[hk]}', None)
                elif key == 'approvalDate':
                    put(a, f'S{hr[hk]}', self._date_cell(book, a, f'S{hr[hk]}', v), key)
                else:
                    put(a, f'S{hr[hk]}', v, key)
        if hr.get('site'):
            ref = f'U{hr["site"]}'
            # 전표의 소재지와 선택한 현장이 같으면 원본의 연결 수식을 유지한다.
            # 전표가 없거나 여러 필지를 한 건으로 신청한 경우에는 선택한 소재지를 우선한다.
            first_site = self.site_text(self.rows[0].get('site')) if self.rows else ''
            if first_site and first_site == self.site_text() and a.read(ref)[1] == "'6.계측증명서'!$K$3":
                if L.get('site'):
                    L.target('site', f'{a.name}!{ref}')
            else:
                put(a, ref, self.site_text() or L.get('site'), 'site')
        if rows.get('area') and L.get('collectAreaM2') is not None:
            # 1㎡ = 0.0001ha. 기존 두 자리 서식에서 2.4377이 2.44로 표시되던 문제.
            a.set_format(f'D{rows["area"]}',num_fmt='#,##0.00##')
        if hr.get('area'):
            v = L.get('collectAreaM2')
            if v is None:
                a.set(f'U{hr["area"]}', None)
            else:
                put(a, f'U{hr["area"]}', v, 'collectAreaM2')
        if hr.get('purpose'):
            a.set(f'U{hr["purpose"]}', L.get('purpose'))
        contract344.fill_volume(self, a)
        # supplier (공급처): 포레스트 by default
        r = rows.get('supplier')
        sk = companies.FOREST
        if r:
            for col, field in (('D', 'supplyCompany'), ('H', 'supplyRepresentative'), ('J', 'supplyPhone')):
                v = companies.value(sk, 'cert', field)
                if v:
                    put(a, f'{col}{r}', v, 'supply.' + field)
                    L.facts['supply.' + field].status = '회사원장'
                    L.facts['supply.' + field].label = '공급처 ' + {'supplyCompany': '업체명', 'supplyRepresentative': '대표자', 'supplyPhone': '전화번호'}[field]
        # written date
        r = rows.get('date')
        if r:
            v = L.get('writtenDate')
            put(a, f'A{r}', v if v else '        년        월        일')
            if not v:
                L.missing('writtenDate', '신청서 작성일', '제출하는 날짜를 적으세요(새 날짜를 만들어 넣지 않았습니다).')
        # weighing certificate rows
        period_row = self._weigh_sheet(m)
        self._guard_quantities(a, m, period_row)
        # 전표는 날짜순이다. 총계행을 제외한 범위에서 첫 건과 끝 건을 찾는다.
        # 원본의 XLOOKUP 수식은 일부 Excel에서 #NAME?로 보이므로 INDEX/MATCH로 연결한다.
        last = period_row - 4
        seq, dates = f'$A$3:$A{last}', f'$B$3:$B{last}'
        for key, cell, which in (('periodStart', f'D{period_row}', '1'),
                                 ('periodEnd', f'G{period_row}', f'MAX({seq})')):
            formula = m.read(cell)[1]
            if not formula or 'XLOOKUP(' in formula.upper():
                m.set(cell, None, formula=f'=IF(COUNT({seq})>0,INDEX({dates},MATCH({which},{seq},0)),"")')
            if L.get(key):
                L.target(key, f'6.계측증명서!{cell}')
        if self.rows:
            L.note(f'계측증명서 D{period_row}·G{period_row}에 첫 계량일과 마지막 계량일을 연결했습니다.', '양식')
        # contract, registrations, tax invoice, photos, seals
        self._contract(book)
        # 서식의 빈 참조 셀은 Excel에서 0으로 보인다. 승인번호·일자를 확인하기 전에는
        # 빈칸으로 유지하고 이후 S열에 값을 입력하면 신청서와 계약서가 함께 갱신된다.
        for key, ref, col in (('approvalNo','D19','P6'),('approvalDate','I19','P7')):
            row = hr.get(key)
            if not row:
                continue
            if L.get(key):
                L.target(key, f'{a.name}!{ref}')
            else:
                if (a.read(ref)[1] or '').replace('$','') == f'S{row}':
                    a.set(ref,None,formula=f'=IF(ISBLANK(S{row}),"",S{row})')
            if book.has_sheet('2.공급계약서'):
                c = book['2.공급계약서']
                formula = c.read(col)[1]
                if (formula or '').replace('$','') != f"'1.발급신청서'!S{row}":
                    continue
                if L.get(key):
                    L.target(key,f'{c.name}!{col}')
                else:
                    c.set(col,None,formula=f'=IF(ISBLANK({formula}),"",{formula})')
        self._registrations(book)
        self._tax(book)
        self._photos(book)
        self._seals(book)
        cert_layout.collate(book)
        cert_layout.drop_unused_images(book)
        for sn in ('2.공급계약서', '3.원목생산업', '3-1.제재업', '6.계측증명서'):
            if book.has_sheet(sn):
                book[sn].fit_one_page()
        cert_layout.weighing_print(book, len(self.rows))
        from . import registration343
        registration343.finish(self, book, cert=True)
        book.set_active('1.발급신청서')
        book.recalc()
        book.force_full_calc()
        book.drop_calc_chain()
        book.save(str(out_path))
        from .paper_style import polish
        polish(out_path, 'cert')
        try:
            from . import style40
            style40.finish(out_path, 'cert', [self.site_text(), getattr(self.parcel, 'display', lambda: '')() if getattr(self, 'parcel', None) else ''])
        except Exception as exc:  # noqa: BLE001
            self.L.note(f'마지막 서식 손질(셀에 맞춤·회색)을 건너뛰었습니다({type(exc).__name__}).', '서식')
        return out_path

    # ------------------------------------------------------------ layout helpers
    @staticmethod
    def label_rows(a):
        out = {}
        for r in range(1, 45):
            b = compact(str(a.read(f'B{r}')[0] or ''))
            aa = compact(str(a.read(f'A{r}')[0] or ''))
            if b.startswith('성명(업체명)'):
                out['applicant'] = r
            elif b.startswith('자치단체'):
                out['authority'] = r
            elif b.startswith('허가(신고)또는'):
                out['permitNo'] = r
            elif b.startswith('수허가자'):
                out['holder'] = r
            elif b.startswith('벌채목적'):
                out['purpose'] = r
            elif b.startswith('작업종'):
                out['workType'] = r
            elif b.startswith('수집면적'):
                out['area'] = r
            elif b.startswith('공급처'):
                out['supplier'] = r + 1
            if re.fullmatch(r'20\d\d년\d*월\d*일', aa) or (re.fullmatch(r'년월일', aa)):
                out['date'] = r
        return out

    @staticmethod
    def helper_rows(a):
        out = {}
        for r in range(1, 20):
            mm = compact(str(a.read(f'M{r}')[0] or ''))
            rr = compact(str(a.read(f'R{r}')[0] or ''))
            tt = compact(str(a.read(f'T{r}')[0] or ''))
            if mm == '무게톤':
                out['weight'] = r
            if rr.startswith('미이용수집승인번호'):
                out['approvalNo'] = r
            if rr.startswith('미이용수집승인일자'):
                out['approvalDate'] = r
            if tt == '소재지':
                out['site'] = r
            if tt.startswith('수집면적'):
                out['area'] = r
            if tt == '벌채목적':
                out['purpose'] = r
        return out

    def _guard_quantities(self, a, m, period_row):
        # 원본 정상 배분식은 유지한다. 비율이 없는 경우 빈셀을 0톤으로 확정하지 않는다.
        if a.read('O6')[1] != 'ROUND(O5/N5,4)':
            return
        def guard(sheet, ref, test):
            formula = sheet.read(ref)[1]
            if formula:
                sheet.set(ref, None, formula=f'=IF({test},{formula},"")')
        if (not self.L.get('approvedTotal') or self.L.get('plannedConifer') is None
                or self.L.get('plannedBroadleaf') is None):
            if self.L.get('approvedTotal'):
                total = float(self.L.get('approvedTotal'))
                a.set('N5', total, formula=f'=IF(COUNT(O5:P5)=2,O5+P5,{total})')
                self.L.target('approvedTotal', '1.발급신청서!N5')
            else:
                guard(a, 'N5', 'COUNT(O5:P5)=2')
            for ref in ('N6','O6','P6','U5','U6','V5','H23','J23','D23'):
                guard(a, ref, 'AND(COUNT(O5:P5)=2,N5>0)')
            for ref in ('O9','O12','O13','Q12','Q13'):
                guard(a, ref, 'AND(ISNUMBER(N5),N5>0)')
            total = period_row - 2
            split = "AND(COUNT('1.발급신청서'!O5:P5)=2,'1.발급신청서'!N5>0)"
            for row in (total, total+1):
                guard(m, f'G{row}', split)
            if self.rows:
                a.set('F23',None,formula=f"=IF(AND(COUNT(O5:P5)=2,N5>0),H23+J23,'6.계측증명서'!I{total})")
            else:
                guard(a, 'F23', 'COUNT(H23:J23)=2')
        if not self.rows:
            guard(m, f'B{period_row-3}', 'COUNTA(A3:A4)>0')
            for ref in ('D23','F23','H23','J23','F26','O12','Q12','O13','Q13'):
                guard(a, ref, "COUNTA('6.계측증명서'!A3:A4)>0")
        if not self.L.get('collectAreaM2'):
            guard(a, 'D16', 'ISNUMBER(U8)')

    def _weigh_sheet(self, m):
        L = self.L
        cols = ['seq', 'date', 'code', 'vehicle', 't1', 't2', 'w1', 'w2', 'loss', 'net', 'site', 'vendor', 'cat1', 'cat2', 'item']
        rows = self.rows
        # The 13 supplied templates have 95, 132, 138 or 145 detail rows.
        # Identify the detail block from the actual kg total before moving any cells.
        for ref in m.cells():
            if not re.fullmatch(r'D\d+', ref):
                continue
            formula = compact(m.read(ref)[1]).upper().replace('$', '')
            match = re.fullmatch(r'SUM\(J3:J(\d+)\)', formula)
            if match:
                last = int(match.group(1))
                if last >= DATA_FIRST and int(ref[1:]) == last + 2:
                    break
        else:
            raise ValueError('6.계측증명서 실중량 합계식을 확인하세요. J3부터 시작하는 원본 양식이 필요합니다.')
        cap = last - DATA_FIRST + 1
        if len(rows) > cap:
            extra = len(rows) - cap
            m.insert_rows(last, extra)
            for index in range(last, last + extra):
                m.clone_row_format(last - 1, index)
            last += extra
            L.note(f'전표 {len(rows)}건을 모두 넣기 위해 양식 {cap}줄에 {extra}줄을 추가했습니다. 인쇄 배율을 확인하세요.', '계근')
            cap = len(rows)
        for i in range(cap):
            r = DATA_FIRST + i
            if i >= len(rows):
                for k in range(15):
                    ref = f'{weigh.col(k + 1)}{r}'
                    if m.read(ref) != (None, None):
                        m.set(ref, None)
                continue
            rec = dict(rows[i], seq=i + 1)
            for k, f in enumerate(cols):
                v = rec.get(f)
                if f == 'site' and v:
                    v = self.site_text(v)
                if isinstance(v, float) and v.is_integer():
                    v = int(v)
                # 계량 원본의 실중량과 산식 결과가 일치할 때에만 실중량을 계산식으로 둔다.
                # 수분 보정·별도 공제·근거 부족 등 불일치 전표는 원본 실중량을 유지한다.
                if f == 'net' and self._net_matches(rec):
                    m.set(f'J{r}', v, formula=f'=IF(COUNT(G{r}:H{r})=2,ABS(G{r}-H{r})-I{r},"")')
                else:
                    m.set(f'{weigh.col(k + 1)}{r}', v if v not in ('',) else None)
        month = f'B{last + 1}'
        if m.read(month)[1] == 'MONTH($B$3)':
            m.set(month, None, formula='=IF(ISBLANK($B$3),"",IF(ISNUMBER($B$3),MONTH($B$3),MID($B$3,6,2)*1))')
        if rows:
            end = DATA_FIRST + len(rows) - 1
            m.hide_rows(DATA_FIRST, end, hidden=False)
            L.target('weighTotalKg', f'6.계측증명서!A{DATA_FIRST}:O{end}')
        if len(rows) < cap:
            m.hide_rows(DATA_FIRST + len(rows), last)
        return last + 4

    @staticmethod
    def _net_matches(rec):
        values = (rec.get('w1'), rec.get('w2'), rec.get('loss') or 0, rec.get('net'))
        if not all(isinstance(v, (int, float)) for v in values):
            return False
        first, second, loss, net = (Decimal(str(v)) for v in values)
        return abs(first - second) - loss == net

    def _contract(self, book):
        L = self.L
        if not book.has_sheet('2.공급계약서'):
            return
        c = book['2.공급계약서']
        contract344.apply(self, book, c)
        # 원본의 병합 셀 배열 참조 두 개만 첫 셀에 연결한다. 임의의 배열식은 건드리지 않는다.
        for ref, row in (('P4', 8), ('P5', 7)):
            if c.formula_type(ref) != 'array':
                continue
            arr = c.cells()[ref].find(Q('f'))
            expected = f"'1.발급신청서'!$U${row}:$V${row}"
            if arr.text == expected and arr.get('ref') == f'{ref}:Q{ref[1:]}':
                c.set(ref, None, formula=expected.split(':')[0], exact=True)
                c.set('Q' + ref[1:], None, exact=True)
        if not c.read('P5')[1] and c.formula_type('P5') != 'array':
            if self.helper_rows(book['1.발급신청서']).get('site') == 7:
                c.set('P5', None, formula="'1.발급신청서'!$U$7")
            else:
                c.set('P5', self.site_text())
        if not L.get('collectAreaM2'):
            for ref in ('F5', 'F7'):
                formula = c.read(ref)[1]
                if formula:
                    c.set(ref, None, formula=f'''=IF(ISNUMBER('1.발급신청서'!U8),{formula},"")''')
        # the 7.거래처 lookups point at an external copy ('[1]7.거래처'); use the sheet inside this workbook
        for r in range(30, 50):
            for col in 'F':
                v, f = c.read(f'{col}{r}')
                if f and '[1]7.거래처' in f:
                    c.set(f'{col}{r}', None, formula=f.replace("'[1]7.거래처'", "'7.거래처'"))
        sk = companies.FOREST
        for ref, field in (('F39', 'supplyContractCompany'), ('F40', 'supplyReg'), ('F41', 'supplyAddress'), ('F42', 'supplyContractRepresentative')):
            v = companies.value(sk, 'cert', field)
            if v and not c.read(ref)[1]:
                c.set(ref, parcel.full_address(v) if field == 'supplyAddress' else v)
        L.note('이번 계약의 실제 체결 여부는 계약 원본에서 확인하세요.', '계약서')
        signed = [d.name for d in self.scoped('contract') if
                  re.search(r'공급계약|공급협약|매매계약|매입계약|공급자.{0,50}수집자|수집자.{0,50}공급처',
                            compact(d.name+' '+d.search_text()))]
        if signed:
            L.put('contractSigned', ', '.join(signed), '공급계약서(첨부원본)', Source(signed[0], '이번 첨부'),
                  note='서명·날인 여부는 제출 전 계약서 원본에서 확인하세요.')
        else:
            L.missing('contractSigned', '서명된 공급계약서', '수집자·공급처가 서명·날인한 공급계약서 사본을 올리세요.')

    def _registrations(self, book):
        from . import registration343
        registration343.attach_cert(self, book)

    def _tax(self, book):
        cert_media.fill(self, book, 'tax', pdf_photos)

    def _short_applicant(self):
        ak = self.applicant
        comp = companies.value(ak, 'cert', 'supplyCompany') if ak == companies.FOREST else (companies.get(ak) or {}).get('short')
        rep = companies.value(ak, 'cert', 'certRepresentative') if ak == companies.FOREST else companies.value(ak, 'contract', 'collectorRep')
        return ' '.join(x for x in (comp, rep) if x)

    def _photos(self, book):
        cert_media.fill(self, book, 'photo', pdf_photos)

    def _seals(self, book):
        from . import seals341
        seals341.cert(self, book)

