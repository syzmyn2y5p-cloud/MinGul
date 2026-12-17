"""현장 통계표: 보관함 작성본과 수집·증명 원본을 함께 집계한다.

열: 구분, 출처, 현장(소재지), 업무, 신청인, 현장 업체, 유통/공급처, 수허가자, 허가번호,
    벌채면적㎡, 수집재적㎥, 수집중량t, 침엽t, 활엽t, 수집기간/증명기간, 계근t, 작성일.
"""
import re
from pathlib import Path

from . import companies, filecatalog, library, parcel, rounds, site_archive

COLUMNS = [('source', '출처'), ('kind', '업무'), ('site', '현장(소재지)'), ('applicant', '신청인'), ('vendor', '현장 업체'),
           ('delegate', '수임인(대행)'), ('supplier', '유통/공급처'), ('holder', '수허가자'), ('permitNo', '허가번호·증명번호'), ('areaM2', '벌채면적(㎡)'),
           ('volume', '수집재적(㎥)'), ('totalT', '수집 신청(t)'), ('coniferT', '침엽(t)'), ('broadleafT', '활엽(t)'),
           ('period', '수집·증명기간'), ('weighT', '계근(t)'), ('weighCount', '계근 횟수'), ('date', '기준일'),
           ('batch', '차수'), ('approvedT', '증명서 허가량(t)·참고'), ('dateBasis', '날짜 기준'), ('excludedReason', '합계 제외 사유')]
NUM = {'areaM2', 'volume', 'totalT', 'coniferT', 'broadleafT', 'weighT', 'weighCount', 'approvedT'}


def _num(v):
    if v is None or v == '':
        return None
    if isinstance(v, (int, float)):
        return v
    s = re.sub(r'[^\d.\-]', '', str(v))
    try:
        return float(s) if s not in ('', '.', '-') else None
    except ValueError:
        return None


def _vendor_from_rel(rel):
    first = str(rel or '').replace('\\', '/').split('/')[0]
    keys = companies.find(first) or []
    return companies.label(keys[0]) if keys else (first if first and not first.endswith('.xlsx') else '')


def _canon(name):
    keys = companies.find(name or '') if name else []
    return companies.label(keys[0]) if keys else name


def _plain(s):
    return re.sub(r'\s+', ' ', str(s or '')).strip()


def _identity(row):
    # 같은 현장의 1·2·3차를 구분하고 계측 기간이 서로 다른 신청서도 보존한다.
    site = _plain(row.get('site'))
    if not site or site == '소재지 미확인':
        return None
    location = re.sub(r'\s+', '', site)
    for province in sorted(parcel.PROVINCES, key=len, reverse=True):
        if site.startswith(province + ' ') and not province.endswith('시'):
            location = location[len(province):]
            break
    vendor = _plain(row.get('vendor'))
    permit = re.sub(r'\s+', '', str(row.get('permitNo') or ''))
    is_cert = row['kind'] in ('증명신청', 'cert')
    cycle = (rounds.batch(row.get('batch', row.get('path'))) if is_cert
             else rounds.batch(row.get('batch') or row.get('path') or site))
    # 명시적으로 차수가 없는 증명 신청을 첫 신청으로 바꾸지 않는다.
    key = (vendor, location, is_cert, permit, cycle)
    if is_cert:
        key += (row.get('period'), row.get('weighT'), row.get('weighCount'))
    if permit and permit not in ('미확인', '-'):
        return key
    # 번호가 없는 서로 다른 신청을 주소 하나만으로 합치지 않는다.
    if row.get('period') or row.get('holder') or row.get('totalT') is not None or row.get('weighT') is not None:
        return key + tuple(row.get(f) for f in ('holder', 'period', 'areaM2', 'volume', 'totalT', 'weighT', 'weighCount'))
    return None


def _year(value):
    # 작성일이 '2026 년 8 월 일'처럼 불완전하면 연도까지만 사용한다.
    match = re.match(r'^\s*(?:(?:접수일|작성일)\s*[:：]?\s*)?((?:19|20)\d{2})(?:\d{4}\s*$|(?=\D|$))', str(value or ''))
    return int(match[1]) if match else None


def _source_key(filename):
    if not filename:
        return None
    path = Path(filename)
    if path.is_absolute():
        try:
            path = filecatalog.physical(path).relative_to(filecatalog.physical(filecatalog.DESKTOP))
        except ValueError:
            return None
    if not path.parts or path.parts[0] not in filecatalog.FOLDERS.values() or '..' in path.parts:
        return None
    return filecatalog.filekey(path.as_posix())


def filtered(rows, query):
    """현장 통계 화면의 필터를 같은 조건으로 엑셀에 적용한다."""
    year, vendor, kind = (query.get(k) for k in ('year', 'vendor', 'kind'))
    term = re.sub(r'\s+', '', query.get('q') or '').casefold()
    result = []
    for row in rows:
        value = row.get('sourceYear')
        if year == 'current' and (value is None or value < 2026):
            continue
        if year == 'past' and (value is None or value >= 2026):
            continue
        if year and year not in ('current', 'past') and year != (str(value) if value else 'unknown'):
            continue
        if vendor and vendor != (row.get('vendor') or row.get('applicant') or '업체 미지정'):
            continue
        if kind and row.get('kind') != kind:
            continue
        text = ''.join(str(row.get(k) or '') for k in ('site', 'permitNo', 'holder'))
        if term and term not in re.sub(r'\s+', '', text).casefold():
            continue
        result.append(row)
    return result


def rows(store, store_root):
    out, groups = [], {}
    # 보관함에서 다시 생성한 같은 건은 최근 저장본이 우선이다.
    for r in sorted(store.list(), key=lambda x: x.get('savedAt') or '', reverse=True):
        st = r.get('stats') or {}
        kind = r.get('kind')
        if kind not in ('collect', 'cert'):
            continue
        if st.get('isHistorical'):
            # 원본 복원은 신규 신청 실적에 넣지 않는다. 보관함에서 원본 열기는 가능하다.
            continue
        receipt = st.get('receiptDate')
        row = dict(source='무이 보관함', id=r.get('id'), kind=r.get('kindLabel') or kind, site=r.get('site'),
                   applicant=st.get('applicantName') or r.get('applicant'), vendor=r.get('vendor'),
                   date=receipt or (r.get('savedAt') or '')[:10], dateBasis='접수일' if receipt else '저장일',
                   batch=rounds.batch(r.get('batch')))
        if kind == 'collect':
            row.update(delegate=st.get('delegateCompany'), holder=st.get('holder'), permitNo=st.get('permitNo'), areaM2=st.get('fellingAreaM2'),
                       volume=st.get('collectVolume'), totalT=st.get('collectTotalT'), coniferT=st.get('collectConiferT'),
                       broadleafT=st.get('collectBroadleafT'), period=st.get('collectPeriod'))
        else:
            per = ' ~ '.join(x for x in (st.get('periodStart'), st.get('periodEnd')) if x)
            if st.get('measurementReview'):
                row['excludedReason'] = '계측 전표 또는 중량 단위 확인 필요'
                if st.get('priorMeasurementCount'):
                    row['excludedReason'] = f"기존 전표 {st['priorMeasurementCount']}건 포함 · 이전 신청·발급과 중복 확인 필요"
            row.update(permitNo=st.get('approvalNo'), approvedT=st.get('approvedTotalT'), weighT=st.get('weighTotalT'),
                       weighCount=st.get('weighCount'), period=per, supplier=st.get('supplier'),
                       vendor=st.get('collector') or r.get('vendor'))
        out.append(row)
    originals = list(site_archive.stats_rows())
    out.extend(originals)
    # 수집 원장을 읽은 경우 13번 폴더의 양식·사본·참고본을 구버전 색인에서 다시 더하지 않는다.
    primary_collect = any(row.get('kind') == '수집허가 신청' for row in originals)
    lib = library.load(str(store_root))
    for e in sorted(lib.get('files', []), key=lambda x: x.get('mtime') or 0, reverse=True):
        if e.get('kind') != 'collect' or not e.get('values') or site_archive.superseded(e.get('path')):
            continue
        path = Path(e.get('path') or e.get('rel') or '')
        if primary_collect and filecatalog.FOLDERS[13] in path.parts:
            continue
        if any(label in str(path) for label in ('샘플', '예시', '견본')):
            continue
        v = e['values']
        site = _plain(v.get('site'))
        if not site or _num(v.get('collectTotalT')) is None:
            continue
        source = '증명 첨부 신청서' if filecatalog.FOLDERS[15] in path.parts else '과거 제출본'
        out.append(dict(source=source, path=e.get('path'), kind='수집허가 신청', site=site,
                        applicant=_plain(v.get('applicantName')), vendor=_vendor_from_rel(e.get('rel')),
                        delegate=_plain(v.get('delegateCompany')), holder=_plain(v.get('holder')).replace(' ', ''),
                        permitNo=_plain(v.get('permitNo')), areaM2=_num(v.get('fellingAreaM2')),
                        volume=_num(v.get('collectVolume')), totalT=_num(v.get('collectTotalT')),
                        coniferT=_num(v.get('collectConiferT')), broadleafT=_num(v.get('collectBroadleafT')),
                        period=_plain(v.get('collectPeriod')), date=_plain(v.get('writtenDate')),
                        batch=rounds.batch(e.get('rel') or e.get('path'))))
    unique = []
    for row in out:
        row['sourceYear'] = _year(row.get('date'))
        row.setdefault('dateBasis', '작성일')
        key = _source_key(row.get('path'))
        if key:
            row['fileKey'] = key
        for k in NUM:
            n = _num(row.get(k))
            row[k] = n
        if not row.get('vendor') or row.get('vendor') == '업체 미지정':
            row['vendor'] = re.sub(r'^.*\((.+)\)$', r'\1', str(row.get('applicant') or '')) or '업체 미확인'
        row['vendor'] = _canon(row['vendor'])
        for k in ('delegate', 'supplier'):
            if row.get(k):
                row[k] = _canon(row[k])
        row['period'] = re.sub(r'^수집승인일로부터\s*', '~ ', str(row.get('period') or '')) or None
        key = _identity(row)
        if key and row.get('excludedReason'):
            key += (row['excludedReason'],)
        if key is not None:
            # 같은 허가번호라도 면적·중량이 다른 파일을 사본으로 단정하지 않는다.
            versions = groups.setdefault(key, {})
            signature = tuple(row.get(k) for k in ('period', *sorted(NUM)))
            if signature in versions:
                continue
            versions[signature] = row
        unique.append(row)
    for versions in groups.values():
        if len(versions) <= 1:
            continue
        for row in versions.values():
            row['excludedReason'] = '동일 현장·허가·차수의 수량 또는 기간 상이'
    return unique


def totals(rs):
    by = {}
    for r in rs:
        if r.get('excludedReason'):
            continue
        k = r.get('vendor') or r.get('applicant') or '업체 미확인'
        t = by.setdefault(k, dict(vendor=k, count=0, volume=None, totalT=None, weighT=None))
        t['count'] += 1
        for f in ('volume', 'totalT', 'weighT'):
            if r.get(f) is not None:
                t[f] = (t[f] or 0) + r[f]
    return sorted(by.values(), key=lambda t: -(t['totalT'] or 0))


def to_xlsx(rs, path):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = '현장 통계'
    ws.append([lab for _, lab in COLUMNS])
    for r in rs:
        ws.append([r.get(k) for k, _ in COLUMNS])
    head = PatternFill('solid', fgColor='DDEBDD')
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = head
        c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    widths = [13, 15, 30, 18, 14, 16, 18, 10, 22, 16, 16, 16, 14, 14, 26, 13, 12, 22, 10, 24, 14, 44]
    for i, w in enumerate(widths):
        from openpyxl.utils import get_column_letter
        ws.column_dimensions[get_column_letter(i + 1)].width = w
    for row in ws.iter_rows(min_row=2):
        for c, (k, _) in zip(row, COLUMNS):
            if k in NUM and c.value is not None:
                c.number_format = '#,##0' if k == 'weighCount' else '#,##0.00'
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = ws.dimensions
    t = wb.create_sheet('업체별 합계')
    t.append(['업체', '건수', '수집재적(㎥)', '수집 신청(t)', '계근(t)'])
    for c in t[1]:
        c.font = Font(bold=True)
        c.fill = head
    for x in totals(rs):
        t.append([x['vendor'], x['count'], x['volume'], x['totalT'], x['weighT']])
        for c in t[t.max_row][2:]:
            c.number_format = '#,##0.00'
    for col, w in zip('ABCDE', (20, 8, 14, 16, 12)):
        t.column_dimensions[col].width = w
    annual = wb.create_sheet('연도별 통계')
    metrics = ('areaM2', 'volume', 'totalT', 'coniferT', 'broadleafT', 'weighT')
    annual.append(['기준연도', '작성·제출본(건)'] + [dict(COLUMNS)[f] for f in metrics] + ['합계 제외(건)'])
    for cell in annual[1]:
        cell.font = Font(bold=True)
        cell.fill = head
    grouped = {}
    for row in rs:
        grouped.setdefault(row.get('sourceYear'), []).append(row)
    for year in sorted(grouped, key=lambda v: v or 0, reverse=True):
        group = [r for r in grouped[year] if not r.get('excludedReason')]
        values = [[r[key] for r in group if r.get(key) is not None] for key in metrics]
        annual.append([year or '연도 미상', len(grouped[year])] + [sum(nums) if nums else None for nums in values] + [len(grouped[year]) - len(group)])
        for cell in annual[annual.max_row][2:-1]:
            cell.number_format = '#,##0.00'
    annual.freeze_panes = 'B2'
    for col in 'ABCDEFGHI':
        annual.column_dimensions[col].width = 20
    for sh in wb:
        sh.print_title_rows='1:1'
        sh.print_area=sh.dimensions
        sh.sheet_properties.pageSetUpPr.fitToPage=True
        sh.page_setup.orientation='landscape'
        sh.page_setup.paperSize=sh.PAPERSIZE_A3
        sh.page_setup.fitToWidth, sh.page_setup.fitToHeight=1,0
        sh.freeze_panes=sh.freeze_panes or 'B2'
        sh.auto_filter.ref=sh.dimensions
        for row in sh.iter_rows(min_row=2):
            for cell in row:
                if cell.number_format.startswith('#,##0'):
                    cell.alignment=Alignment(horizontal='right',vertical='center',shrink_to_fit=True)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(path))
    return path
