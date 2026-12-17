"""Read attached collection applications (including scans) when preparing a certificate.

The original application is evidence of the felling permit and the planned split.
Only the collection permit / dispatch can supply approval facts. Never use a
completed certificate from a neighbour folder, or infer an amount from its name.
"""
import datetime as dt
import re
from decimal import Decimal
from . import classify, readers
from .ledger import Source

_NUM = r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,6})?'
_DATE = r'(20\d{2})[.년/\-](\d{1,2})[.월/\-](\d{1,2})(?!\d)'
_DEPT = r'([가-힣]{2,12}(?:과|팀|소|단|센터|실))[-—–‐－](\d{2,7})(?!\d)'
_LABELS = {
    'permitNo': '벌채 허가(신고)번호', 'permitDate': '벌채 허가(신고)일자',
    'holder': '수허가자 또는 매수자', 'fellingCount': '본수', 'workType': '작업종',
    'speciesText': '수종', 'purposeText': '벌채목적', 'authority': '자치단체/국유림관리소',
    'collectAreaM2': '수집면적(㎡)', 'plannedConifer': '수집예정량 침엽수(톤)',
    'plannedBroadleaf': '수집예정량 활엽수(톤)', 'approvedTotal': '수집 허가수량 계(톤)',
    'approvalDate': '미이용 수집 승인일자', 'applicationTotal': '수집신청서 기재 합계(톤)',
}


def _date(m):
    if m:
        try:
            return dt.date(*(int(x) for x in m.groups())).strftime('%Y.%m.%d')
        except ValueError:
            pass


def _tight(s):
    return re.sub(r'\s+', '', s)


def _number(s):
    s = _tight(s)
    if re.fullmatch(_NUM, s):
        return Decimal(s.replace(',', ''))


def _lines(doc, i):
    page = doc.pages[i]
    levels = getattr(doc, 'ocr_layout', {}).get(str(i)) or {}
    layout = next((r for r in levels.values() if r.get('words') and r.get('text') == doc.page_text(i)), None)
    if layout:
        scale = (page.get('width') or 595) / (layout.get('w') or 1)
        runs = [(x*scale, y*scale, (x+w)*scale, (y+h)*scale, t)
                for x,y,w,h,t,*_ in layout['words']]
        return readers.group_lines(runs, tol=4.5)
    return page.get('lines', [])


def _put(case, doc, i, key, value, where='', *, application=False):
    if value is None or value == '':
        return
    ledger = case.L
    label = _LABELS[key]
    source = Source(doc.name, f'{i+1}쪽 {where or label}', sha256=doc.sha256)
    previous = ledger.get(key)
    fact = ledger.put(key, value, label, source, status='기존작성본' if application else '확인')
    if previous is not None and fact.alternatives and fact.alternatives[-1][1] is source:
        ledger.note(f'{label} · {fact.sources[0].label()}와 {source.label()}의 값이 달라 앞의 원문을 유지했습니다.', '충돌')


def _permit(case, doc, i, text):
    if '수집' not in text:
        return
    # Issuance day on some certificates is blank. Prefer an explicit date of
    # dispatch, then a dated 전결 for the very same approval letter.
    if not case.L.get('approvalDate') and '정정' not in text and re.search(r'수집(?:변경)?(?:허가증발급|승인|허가알림|허가통보)', text):
        dispatch = re.search(r'시행(?:문서)?(?:번호)?[:：]?' + _DEPT, text)
        if dispatch and '-'.join(dispatch.groups()) == case.L.get('approvalNo'):
            issue = _date(re.match(r'[\(\[:：]?' + _DATE, text[dispatch.end():]))
            signed = _date(re.search(r'전결[:：]?' + _DATE, text))
            if issue or signed:
                _put(case, doc, i, 'approvalDate', issue or signed, '수집 승인 공문 ' + ('시행일' if issue else '전결일'))
                if not issue:
                    case.L.note('허가증의 일자가 비어 있어 수집 승인 공문의 전결일을 사용했습니다.', '근거')
    if '수집허가증' not in text or '허가수량' not in text:
        return
    if not case.L.get('collectAreaM2'):
        # OCR frequently reads ㎡ as m2 in the left box and m』 in the right.
        head = text.split('허가수량')[0]
        zone = text.split('벌채면적')[-1].split('벌채목적')[0]
        areas = re.findall(r'(' + _NUM + r')(?:㎡|m[²2』˙·])', zone, re.I)
        if '수집면적' in head and len(areas) == 2 and _number(areas[0]) == _number(areas[1]) and _number(areas[0]) > 0:
            _put(case, doc, i, 'collectAreaM2', float(_number(areas[1])), '벌채면적·수집면적(㎡) 동일')
    body = text.split('허가수량', 1)[1].split('수집기간', 1)[0]
    # A single total printed as '소나무 외 123.45톤 (…㎥)' is not a conifer-only approval.
    tonnes = re.findall(r'(?<![\d.,])(' + _NUM + r')톤', body)
    if len(tonnes) == 1 and '수량(톤)' in body and _number(tonnes[0]) > 0:
        _put(case, doc, i, 'approvedTotal', float(_number(tonnes[0])), '허가수량 중량(톤)')


def _application_front(case, doc, i, text, original):
    def put(key, value, where=''):
        _put(case, doc, i, key, value, where, application=True)
    permit_label = r'매각(?:[·ㆍ･]?\(?산림사[업입]\)?)?'
    m = re.search(permit_label + r'번호[:：]?' + _DEPT, text)
    if m:
        put('permitNo', '-'.join(m.groups()))
    m = re.search(permit_label + r'일자[:：]?' + _DATE, text)
    put('permitDate', _date(m))
    m = re.search(r'본수\(본\)[:：]?(\d{1,3}(?:,\d{3})+|\d+)(?![\d.,위])', text)
    if m and (',' in m[1] or len(m[1]) < 8):    # 쉼표 없이 8자리 이상은 표의 여러 칸이 붙은 값
        count = int(m[1].replace(',', ''))
        if count:
            put('fellingCount', count, '본수(본)')
    # Stop at the next printed field, never at the applicant or the agent.
    m = re.search(r'수허가자(?:또는|/|·)매수자[:：]?([가-힣㈜()·,0-9]{2,36}?)(?=임산물소재지|벌채목적|허가기간)', text)
    if not m:
        lines = re.sub(r'[^\S\n]', '', original)
        m = re.search(r'수허가자(?:또는|/|·)\n*매수자[:：]?\n*([가-힣㈜()·,0-9]{2,36})(?=\n|$)', lines)
    if m and not re.search(r'소재지|허가|벌채|산림사업|신고|신청|기간|산림소재|임산물|면적|일자|번호|작업종',m[1]):
        put('holder', m[1])
    m = re.search(r'국유림관리소([가-힣]{1,8}?[시군구])청?(?=허가|벌채|산림|공원|$)', text)
    if not m:
        m = re.search(r'국유림관리소\n+([가-힣]{1,8}?[시군구])청?(?=\n|$)', re.sub(r'[^\S\n]','',original))
    if m:
        put('authority',m[1])
    m = re.search(r'작업종(모두베기|골라베기|모수작업|왜림작업|솎아베기|산물수집)',text)
    if m:
        put('workType',m[1])
    m = re.search(r'수종([가-힣,·]{2,35}?)(?=본수\(|벌채면적|수집면적|작업종)',text)
    if m and re.fullmatch(r'(?:[가-힣]*(?:나무류?|엽수|기활|기침)외?[,·]?)+',m[1]):
        put('speciesText',m[1])
    marks = re.findall(r'\[[√✔✓vV]\](수확|수종갱신|숲가꾸기|산지개발|산림병해충방제|산불피해목|기타)',text)
    if len(marks) == 1:
        put('purposeText',marks[0], '벌채목적 선택란')


def _column_values(lines):
    """Find the three labelled columns rather than trusting the PDF text run order."""
    for n,line in enumerate(lines):
        if '합계침엽수활엽수' not in _tight(line['text']):
            continue
        marks = []
        s = ''
        for x,_,right,_,t in line['runs']:
            t = _tight(t)
            marks.extend(x+(right-x)*(j+.5)/max(1,len(t)) for j in range(len(t)))
            s += t
        j = s.index('합계침엽수활엽수')
        centers = [(marks[j+a]+marks[j+b])/2 for a,b in [(0,1),(2,4),(5,7)]]
        step = min(centers[1]-centers[0],centers[2]-centers[1])
        if step < 8:
            continue
        for row in lines[n+1:n+6]:
            if row['mid']-line['mid'] > 46 or '수집기간' in _tight(row['text']):
                break
            values = []
            for c in centers:
                val = ''.join(t for x,_,right,_,t in row['runs'] if abs((x+right)/2-c) < step*.47)
                values.append(_number(val))
            if all(v is not None for v in values):
                return values
            # PDF writers may combine the whole numeric row into one run.
            nums = [_number(t) for t in row['text'].split() if re.fullmatch(_NUM, t)]
            if len(nums) == 5 and abs(nums[2]-nums[3]-nums[4]) <= Decimal('0.01'):
                return nums[2:]
    return None


def _stacked_pair(raw):
    rows = [r.strip() for r in (raw or '').splitlines() if r.strip()]
    found = []
    for n,row in enumerate(rows[:-1]):
        cells = rows[n+1].split()
        if _tight(row) == '침엽수활엽수' and len(cells) == 2 and all(re.fullmatch(_NUM, c) for c in cells):
            found.append([_number(c) for c in cells])
    if len(found) == 1:
        return found[0]


def _back(case, doc, i, text):
    if not ('침엽수' in text and '활엽수' in text and ('수집예정수량' in text or '수집기간' in text)):
        return
    amounts = _column_values(_lines(doc, i))
    if not amounts:
        match = [re.search(k+r'(?::|：)?(?:\(톤\))?(' + _NUM + r')(?![\d.,])',text) for k in ('합계','침엽수','활엽수')]
        if not all(match):
            # 글자 순서가 칸 단위로 풀린 PDF: 머리줄 '침엽수 활엽수' 바로 아래 줄에 두 수가 나란히 있다.
            pair = _stacked_pair(doc.all_page_texts()[i])
            if not (match[0] and pair) or abs(sum(pair)-_number(match[0][1])) > Decimal('0.01'):
                return
            amounts = [_number(match[0][1]), *pair]
        else:
            amounts = [_number(m[1]) for m in match]
    total, c, b = amounts
    if not total or not c+b:
        return
    put = lambda k, v, loc: _put(case,doc,i,k,float(v),loc,application=True)
    # 신청서가 여러 벌(최초·변경)이면 벌마다 배분을 남겨 두고, 최종 허가량과 합계가 같은 벌을 고를 수 있게 한다.
    case.__dict__.setdefault('app_splits348', []).append(
        (float(total), float(c), float(b), Source(doc.name, f'{i+1}쪽 수집예정수량 침엽수·활엽수(톤)', sha256=doc.sha256)))
    put('applicationTotal',total,'수집예정수량 합계(톤)')
    put('plannedConifer',c,'수집예정수량 침엽수(톤)')
    put('plannedBroadleaf',b,'수집예정수량 활엽수(톤)')
    if c+b != total:
        case.L.note(f'{doc.name} {i+1}쪽 · 침엽수 {c:,} + 활엽수 {b:,} = {c+b:,}톤, '
                    f'기재 합계 {total:,}톤과 {c+b-total:+,}톤 차이. 원문 수치와 허가수량을 각각 보존했습니다.', '수량')
    approved = case.L.get('approvedTotal')
    if approved is not None and Decimal(str(approved)) != total:
        case.L.note(f'수집신청서 합계 {total:,}톤과 허가증 {approved:,}톤이 달라 허가증을 우선합니다.', '수량')


def _survey(case, doc, indices):
    """Expand '소나무 외' only from the same filing's reconciled detailed table."""
    from . import species
    ledger = case.L
    main = ledger.get('speciesText') or ''
    if not main.endswith('외') or not ledger.get('fellingCount') or not ledger.get('applicationTotal'):
        return
    origin = ledger.facts['speciesText'].sources[0]
    if origin.sha256 != doc.sha256:
        return
    labels = sorted(set(species.ROWS) | {'소나무','참나무','기활','기침'}, key=len, reverse=True)
    shorten = {'중부지방소나무':'소나무','강원지방소나무':'소나무','기타활엽수':'기활','기타침엽수':'기침'}
    for idx in indices:
        # Existing PDF text and OCR only. Do not scan licence / identity pages.
        lines = _lines(doc,idx)
        for pos,line in enumerate(lines):
            title = _tight(line['text'])
            if '중량(톤)' not in title or '본수' not in title or '재적' not in title:
                continue
            entries = []
            for row in lines[pos+1:pos+14]:
                s = _tight(row['text'])
                numeric = [v for v in (_number(r[4]) for r in row['runs']) if v is not None]
                if len(numeric) < 3:
                    continue
                _, weight, count = numeric[-3:]
                if '합계' in s:
                    if (not entries or count != ledger.get('fellingCount') or
                            weight != Decimal(str(ledger.get('applicationTotal'))) or
                            sum(w for _,w,_ in entries) != weight):
                        break
                    names = list(dict.fromkeys(n for n,_,_ in entries))
                    if len(names) < 2 or main[:-1] not in names or len(','.join(names)) > 19:
                        break
                    combined = sum(c for _,_,c in entries)
                    if combined != count:
                        ledger.note(f'{doc.name} {idx+1}쪽 · 수종별 본수 합 {combined:,}본, '
                                    f'신청서 및 조사서 합계 {count:,}본. 기재 합계를 유지했습니다.', '수량')
                    source = Source(doc.name, f'{idx+1}쪽 조사서 수집량 수종', sha256=doc.sha256)
                    ledger.put('speciesText',','.join(names),'수종',source,status='기존작성본',override=True)
                    return
                name = next((x for x in labels if x in s), None)
                if not name or not weight or count <= 0 or count != int(count):
                    break
                entries.append((shorten.get(name,name), weight, count))


def apply(case):
    """Supplement the main permit reader before the prior Excel workbook fallback."""
    applications = []
    for doc in case.docs:
        if not doc.in_scope or doc.suffix not in classify.IMAGE | {'.pdf', '.hwp', '.hwpx'}:   # 4.0.24: 한글 신청서도
            continue
        if doc.group not in ('baseline','permit','design','other'):
            continue
        try:
            if doc.group == 'baseline' or (re.search(r'신청서', doc.name) and doc.suffix not in ('.hwp', '.hwpx')):   # 4.0.24: 분류가 달라도 신청서 스캔은 앞 2쪽 판독
                doc.run_ocr(pages=range(min(2,len(doc.pages))))
            pages = doc.all_page_texts()
            from .cert_permit341 import mend_dispatch
            compact = [_tight(mend_dispatch(t)) for t in pages]
            if doc.group == 'permit':
                for i,txt in enumerate(compact):
                    _permit(case,doc,i,txt)
            # Multi-page scans can include appendices. Read the form, not the
            # same words from a table of contents or a previous certificate.
            fronts = [i for i,t in enumerate(compact)
                      if '수허가자' in t and ('벌채면적' in t or '임산물소재지' in t)
                      and ('변경신고서' in t or '42호의2서식' in t or '수집예정수량' in t or '허가신청서' in t)
                      and not ('증명서발급신청서' in t or '증명발급신청서' in t)]
            if fronts:
                applications.append((doc,fronts,compact,pages))
        except Exception as exc:
            case.L.note(f'{doc.name} · 신청서 추가 판독 실패 ({type(exc).__name__})', '판독')
    for doc,fronts,compact,pages in applications:
        for i in fronts:
            try:
                _application_front(case,doc,i,compact[i],pages[i])
                for j in range(i,min(i+2,len(pages))):
                    _back(case,doc,j,compact[j])
                if len(fronts) == 1:
                    _survey(case,doc,range(i+1,min(i+6,len(pages))))
            except Exception as exc:
                case.L.note(f'{doc.name} {i+1}쪽 · 신청서 표 판독 실패 ({type(exc).__name__})', '판독')

