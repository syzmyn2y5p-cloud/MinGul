"""현장 통계표: 보관함 작성본 + 밍굴컴 과거 수집신청 작성본을 한 표로.

열: 구분, 출처, 현장(소재지), 업무, 신청인, 현장 업체, 유통/공급처, 수허가자, 허가번호,
    벌채면적㎡, 수집재적㎥, 수집중량t, 침엽t, 활엽t, 수집기간/증명기간, 계근t, 작성일.
"""
import re
from pathlib import Path

from . import companies, library, parcel

COLUMNS = [('source', '출처'), ('kind', '업무'), ('site', '현장(소재지)'), ('applicant', '신청인'), ('vendor', '현장 업체'),
           ('delegate', '수임인(대행)'), ('supplier', '유통/공급처'), ('holder', '수허가자'), ('permitNo', '허가번호·증명번호'), ('areaM2', '벌채면적(㎡)'),
           ('volume', '수집재적(㎥)'), ('totalT', '수집 신청(t)'), ('coniferT', '침엽(t)'), ('broadleafT', '활엽(t)'),
           ('period', '수집·증명기간'), ('weighT', '계근(t)'), ('weighCount', '계근 횟수'), ('date', '작성일'),
           ('batch', '차수'), ('approvedT', '증명서 허가량(t)·참고')]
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
    # 신청 허가량은 현장별 한 번만, 증명 전표는 차수별로 집계한다.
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
    key = (vendor, location, is_cert, permit)
    if is_cert:
        key += (row.get('batch') or '1차',)
    if permit and permit not in ('미확인', '-'):
        return key
    # 번호가 없는 서로 다른 신청을 주소 하나만으로 합치지 않는다.
    if row.get('period') or row.get('holder') or row.get('totalT') is not None or row.get('weighT') is not None:
        return key + tuple(row.get(f) for f in ('holder', 'period', 'areaM2', 'volume', 'totalT', 'weighT', 'weighCount'))
    return None


def rows(store, store_root):
    out, seen = [], set()
    # 보관함에서 다시 생성한 같은 건은 최근 저장본이 우선이다.
    for r in sorted(store.list(), key=lambda x: x.get('savedAt') or '', reverse=True):
        st = r.get('stats') or {}
        kind = r.get('kind')
        if kind not in ('collect', 'cert'):
            continue
        row = dict(source='무이 보관함', id=r.get('id'), kind=r.get('kindLabel') or kind, site=r.get('site'),
                   applicant=st.get('applicantName') or r.get('applicant'), vendor=r.get('vendor'),
                   date=(r.get('savedAt') or '')[:10], batch=r.get('batch') or '1차')
        if kind == 'collect':
            row.update(delegate=st.get('delegateCompany'), holder=st.get('holder'), permitNo=st.get('permitNo'), areaM2=st.get('fellingAreaM2'),
                       volume=st.get('collectVolume'), totalT=st.get('collectTotalT'), coniferT=st.get('collectConiferT'),
                       broadleafT=st.get('collectBroadleafT'), period=st.get('collectPeriod'))
        else:
            per = ' ~ '.join(x for x in (st.get('periodStart'), st.get('periodEnd')) if x)
            row.update(permitNo=st.get('approvalNo'), approvedT=st.get('approvedTotalT'), weighT=st.get('weighTotalT'),
                       weighCount=st.get('weighCount'), period=per, supplier=st.get('supplier'),
                       vendor=st.get('collector') or r.get('vendor'))
        out.append(row)
    lib = library.load(str(store_root))
    for e in sorted(lib.get('files', []), key=lambda x: x.get('mtime') or 0, reverse=True):
        if e.get('kind') != 'collect' or not e.get('values'):
            continue
        v = e['values']
        site = _plain(v.get('site'))
        out.append(dict(source='과거 제출본', path=e.get('path'), kind='수집허가 신청', site=site,
                        applicant=_plain(v.get('applicantName')), vendor=_vendor_from_rel(e.get('rel')),
                        delegate=_plain(v.get('delegateCompany')), holder=_plain(v.get('holder')).replace(' ', ''),
                        permitNo=_plain(v.get('permitNo')), areaM2=_num(v.get('fellingAreaM2')),
                        volume=_num(v.get('collectVolume')), totalT=_num(v.get('collectTotalT')),
                        coniferT=_num(v.get('collectConiferT')), broadleafT=_num(v.get('collectBroadleafT')),
                        period=_plain(v.get('collectPeriod')), date=_plain(v.get('writtenDate'))))
    unique = []
    for row in out:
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
        if key is not None and key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique


def totals(rs):
    by = {}
    for r in rs:
        k = r.get('vendor') or r.get('applicant') or '업체 미확인'
        t = by.setdefault(k, dict(vendor=k, count=0, volume=0.0, totalT=0.0, weighT=0.0))
        t['count'] += 1
        for f in ('volume', 'totalT', 'weighT'):
            t[f] += r.get(f) or 0
    return sorted(by.values(), key=lambda t: -t['totalT'])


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
    widths = [13, 15, 30, 18, 14, 16, 18, 10, 22, 16, 16, 16, 14, 14, 26, 13, 12, 18, 10, 24]
    for i, w in enumerate(widths):
        from openpyxl.utils import get_column_letter
        ws.column_dimensions[get_column_letter(i + 1)].width = w
    for row in ws.iter_rows(min_row=2):
        for c, (k, _) in zip(row, COLUMNS):
            if k in NUM and c.value is not None:
                c.number_format = '#,##0' if k == 'weighCount' else '#,##0.00##'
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
            c.number_format = '#,##0.00##'
    for col, w in zip('ABCDE', (20, 8, 14, 16, 12)):
        t.column_dimensions[col].width = w
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(path))
    return path
