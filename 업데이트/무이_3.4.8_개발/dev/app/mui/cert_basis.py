"""증명서에 사용되는 수집신청의 원본과 침·활엽 산출 근거를 연결한다."""
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from types import SimpleNamespace
import json
import re
import zipfile

from . import parcel, readers, site_archive, site_reader, weigh
from .ledger import Source
from .rounds import batch


def matched_site(value, target):
    return any(parcel.same(item, target) for item in parcel.filename_parcels(str(value or "")))


def _key(text):
    return re.sub(r'\s+', '', str(text or ''))


def _match(case, record):
    if not weigh.vendor_matches(record.get('vendor'), [case.vendor]):
        return False
    fields = record['fields']
    if not matched_site(fields.get('site'), case.parcel):
        return False
    for field in ('permitNo', 'collectAreaM2'):
        actual = case.L.get(field) or case.baseline.get(field, (None,))[0]
        candidate = fields.get(field)
        if actual and candidate:
            if field == 'permitNo' and _key(actual) != _key(candidate):
                return False
            if field == 'collectAreaM2' and weigh._num(actual) != weigh._num(candidate):
                return False
    return True


def linked_collection(case):
    """13번 원본을 우선하고 보관함에서는 동일 업체의 수집신청서만 열어 본다."""
    if not case.vendor:
        return None
    valid = {}
    for entry in site_archive.catalog():
        if not site_archive.selectable(entry) or not _match(case, entry):
            continue
        try:
            path = site_archive.verified(entry)
        except (ValueError, OSError, zipfile.BadZipFile):
            case.L.note('수집신청 원본 변경 또는 이동. 갱신 후 다시 확인하세요. ' + entry['site'], '범위')
            continue
        valid[entry['sha']] = (entry, path)
    folder = getattr(case, 'store_root', None)
    if not valid and folder and folder.is_dir():
        for path in sorted(folder.glob('*/*/수집허가 신청/*/*/case.json'), reverse=True):
            try:
                info = json.loads(path.read_text('utf-8-sig'))
                if not weigh.vendor_matches(info.get('vendorId') or info.get('vendor'), [case.vendor]):
                    continue
                if not matched_site(info.get('site'), case.parcel) or info.get('blocking'):
                    continue
                source = (path.parent / info['files']['xlsx']).resolve()
                if not source.is_relative_to(folder.resolve()) or not source.is_file():
                    continue
                sha = site_archive.digest(source)
                item = site_reader.parse_sheets(readers.workbook_sheets(source), source.name, sha)
                if item and site_archive.selectable(item) and _match(case, item):
                    valid[sha] = (item, source)
            except (ValueError, OSError, KeyError, zipfile.BadZipFile):
                continue
    candidates = {}
    for item, path in valid.values():
        f = item['fields']
        key = (f.get('permitNo'), f.get('permitDate'), f.get('collectAreaM2'), f.get('conifer'),
               f.get('broadleaf'), f.get('holder'), f.get('purpose'), _key(f.get('site')))
        candidates.setdefault(key, (item, path))
    if len(candidates) > 1:
        case.L.note('같은 필지에 여러 수집허가가 있어 임의로 합산하지 않았습니다. 이 건의 수집신청서를 첨부하세요.', '범위')
        return None
    if not candidates:
        return None
    item, source = next(iter(candidates.values()))
    return SimpleNamespace(name=Path(item.get('member') or source).name, sha256=item['sha'],
                           sheets=readers.workbook_sheets(source)), item


def apply_collection(case, doc, record):
    """수집신청 신청값은 승인서의 명시적인 침·활엽 허가량보다 후순위다."""
    case.collection_doc = doc
    case.collection_source = doc.name
    fields, refs = record['fields'], record['refs']
    for key in ('authority', 'permitNo', 'permitDate', 'holder', 'workType', 'speciesText',
                'fellingCount', 'collectAreaM2', 'purpose', 'site'):
        val = fields.get(key)
        if val not in (None, '', '-', 'ㅡ', '미확인') and key in refs and not str(val).startswith('#'):
            if key == 'site':
                case.full_site = parcel.full_address(val)
            else:
                case.baseline.setdefault(key, (val, doc.name + ' · ' + refs[key]))
    if case.baseline_doc is None:
        case.baseline_doc = doc
    if case.L.get('plannedConifer') is not None and case.L.get('plannedBroadleaf') is not None:
        return
    split = [fields.get(k) for k in ('conifer', 'broadleaf')]
    if not all(isinstance(v, (int, float)) and v >= 0 for v in split) or not sum(split):
        return
    total = fields.get('tons')
    if isinstance(total, (int, float)) and abs(sum(split) - total) > 0.010001:
        case.L.note(f'{doc.name} 수집 총량과 침·활엽 합계가 다릅니다.', '충돌')
        if not getattr(doc,'user_selected',False):
            return
    approved = case.L.get('approvedTotal')
    direct = getattr(doc,'user_selected',False)
    places = (2, 1) if approved and not direct else (2,)
    rounded = None
    for precision in places:
        quantum = Decimal(1).scaleb(-precision)
        pair = [float(Decimal(str(v)).quantize(quantum, rounding=ROUND_HALF_UP)) for v in split]
        if not approved or abs(sum(pair) - approved) < 0.005:
            rounded = pair
            break
    if rounded is None and direct:
        rounded = pair
    if rounded is None:
        case.L.note(f'수집신청 침엽수 {split[0]:,.4f}톤·활엽수 {split[1]:,.4f}톤과 '
                    f'승인 근거의 예정량 {approved:,.2f}톤이 다릅니다. 배분 근거를 확인하세요.', '충돌')
        return
    for key, name, val in zip(('plannedConifer','plannedBroadleaf'), ('conifer','broadleaf'), rounded):
        if case.baseline.get(key, (None,))[0] is None:
            case.baseline[key] = (val, doc.name + ' · ' + refs.get(name, '수집신청 수량'))
    case.L.note(f'{doc.name} · 침엽수 {split[0]:.8g}, 활엽수 {split[1]:.8g}톤. 각 수종을 소수 {precision}자리로 반올림한 뒤 합산합니다.', '계산')


def matching_evidence(case, read_baseline):
    """15번의 동일 계근 원본·같은 차수에서만 기존 승인정보를 찾고 전표·사진은 가져오지 않는다."""
    from . import records
    from .numeric_history import find_sheet
    evidence = {doc.sha256 for doc in case.scoped('weigh') if doc.sheets and not find_sheet(doc.sheets, '1.발급신청서')}
    if len(evidence) != 1 or not case.vendor:
        return
    index = site_archive.DATA / 'cert_index.json'
    history = site_archive.DATA / 'cert.json'
    if not (index.is_file() and history.is_file()):
        return
    entries = json.loads(index.read_text('utf-8-sig'))['entries']
    matched = []
    for entry in json.loads(history.read_text('utf-8-sig')):
        detail = entry['details']
        file = entry['path']
        if not entry.get('counted') or not weigh.vendor_matches(entry['company'], [case.vendor]):
            continue
        if entries.get(detail.get('원계근 자료'), {}).get('sha') not in evidence:
            continue
        if not matched_site(detail.get('신청서 기재 소재지'), case.parcel):
            continue
        cycle = batch(case.options.get('batch'))
        if cycle != batch(file):
            continue
        matched.append(file)
    if len(matched) != 1:
        return
    try:
        path = records.original(matched[0])
        digest = site_archive.digest(path)
        if entries.get(matched[0], {}).get('sha') != digest:
            return
        sheets = readers.workbook_sheets(path)
        title = find_sheet(sheets, '1.발급신청서')
        if not title:
            return
        info = read_baseline(SimpleNamespace(sheets=sheets))
    except (ValueError, OSError, KeyError, zipfile.BadZipFile):
        return
    for key in ('approvalNo', 'permitNo'):
        expected = case.L.get(key) or case.baseline.get(key, (None,))[0]
        if expected and _key(expected) != _key(info.get(key, (None,))[0]):
            return
    for key, label in (('approvalNo', '미이용 수집 승인번호'), ('approvalDate', '미이용 수집 승인일자'),
                       ('permitNo', '벌채 허가(신고)번호'), ('collectAreaM2', '수집면적(㎡)')):
        value, ref = info.get(key, (None, ''))
        if key == 'approvalDate':
            value = (weigh._date(value) or '').replace('-', '.')
        if value and not case.L.get(key):
            case.L.put(key, value, label, Source(path.name, ref, sha256=digest), status='연결작성본')
    pair = [info.get(k, (None,))[0] for k in ('plannedConifer', 'plannedBroadleaf')]
    if all(isinstance(x, (float,int)) and x >= 0 for x in pair) and sum(pair) > 0:
        if not case.L.get('approvedTotal'):
            case.L.put('approvedTotal', round(sum(pair), 6), '동일 계근 작성본 수집예정량(톤)',
                       Source(path.name, title+'!O5:P5', sha256=digest), status='연결작성본')
    case.L.note(path.name + ' · 같은 업체·현장·계근 원본이 일치한 발급신청서의 허가·승인정보를 참조했습니다.', '근거')
    return SimpleNamespace(name=path.name, sha256=digest, sheets={}), info

