"""Combine checked weighing trips for one site, supplier and application batch."""
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
import re
from unicodedata import normalize


MASSES = ('netKg', 'netT', 'grossKg', 'tareKg', 'firstWeightKg', 'secondWeightKg',
          'deductKg', 'coniferT', 'broadleafT')
ATTRIBUTES = ('site', 'supplier', 'vehicle', 'workCode', 'major', 'middle', 'product')


def key_text(value):
    if value is None:
        return ''
    return re.sub(r'\s+', '', normalize('NFKC', str(value))).casefold()


def number(value):
    try:
        n = Decimal(str(value).strip().replace(',', ''))
        return n if n.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def clock(value):
    # Minute-only labels are insufficient to prove that two records are one movement.
    m = re.fullmatch(r'(\d{1,2}):([0-5]\d):([0-5]\d)(\.\d+)?', key_text(value))
    if not m or int(m[1]) > 23:
        return None
    return Decimal(int(m[1])*3600 + int(m[2])*60 + int(m[3])) + Decimal(m[4] or '0')


def same_observations(a, b):
    for k in MASSES:
        av, bv = a.get(k), b.get(k)
        if key_text(av) and key_text(bv) and number(av) != number(bv):
            return False
    for key in ATTRIBUTES:
        av, bv = key_text(a.get(key)), key_text(b.get(key))
        if av and bv and av != bv:
            return False
    for k in ('firstTime', 'secondTime'):
        av, bv = key_text(a.get(k)), key_text(b.get(k))
        if av and bv and av != bv:
            ca, cb = clock(av), clock(bv)
            if ca is None or cb is None:
                # An explicit receipt may carry minute-only times in one source.
                ma = re.fullmatch(r'(\d{1,2}):([0-5]\d)(?::[0-5]\d(?:\.\d+)?)?', av)
                mb = re.fullmatch(r'(\d{1,2}):([0-5]\d)(?::[0-5]\d(?:\.\d+)?)?', bv)
                if not ma or not mb or tuple(map(int, ma.groups())) != tuple(map(int, mb.groups())):
                    return False
            elif ca != cb:
                return False
    return True


def interval(row):
    first, last = clock(row.get('firstTime')), clock(row.get('secondTime'))
    if first is None or last is None:
        return None
    return first, last + (86400 if last < first else 0)


def merge_runs(files_with_rows):
    """Return (de-duplicated rows, '') or ([], reason). No partial aggregates."""
    merged = []
    tickets = {}
    timed = {}
    by_day = defaultdict(list)
    by_vehicle = defaultdict(list)
    all_sites, all_suppliers = set(), set()
    # Each output movement keeps the owner of its first observation. The evidence list
    # preserves every source/row address used to classify other observations as copies.
    owners = []
    for source_index, (f, rows) in enumerate(files_with_rows):
        filename = str(f.get('name', ''))
        if not rows:
            return [], '개별 운행을 확인하지 못한 계량파일이 있습니다. 원전표를 확인하세요.'
        for raw in rows:
            if not isinstance(raw, dict):
                return [], '계량파일의 운행 행을 확인할 수 없습니다.'
            when, plate = key_text(raw.get('date')), key_text(raw.get('vehicle'))
            ticket = key_text(raw.get('weighNo'))
            try:
                if not when or date.fromisoformat(when).isoformat() != when:
                    raise ValueError
            except ValueError:
                return [], '계근일자를 확인하지 못해 운행을 통합하지 않았습니다.'
            if (not key_text(raw.get('netKg')) or any(key_text(raw.get(k)) and
                    (number(raw.get(k)) is None or number(raw.get(k)) < 0) for k in MASSES)):
                return [], '중량이 누락되었거나 반품·음수 행이 있습니다. 원전표를 확인하세요.'
            if key_text(raw.get('netT')) and number(raw['netT'])*1000 != number(raw['netKg']):
                return [], '동일 운행의 kg·톤 실중량이 일치하지 않습니다.'
            if site := key_text(raw.get('site')):
                all_sites.add(site)
            if supplier := key_text(raw.get('supplier')):
                all_suppliers.add(supplier)
            if len(all_sites)>1 or len(all_suppliers)>1:
                return [], '소재지 또는 납품업체 표기가 다른 계량 행은 함께 합산할 수 없습니다.'
            times = interval(raw)
            time_key = (when, plate, times) if plate and times else None
            receipt_key = (when, ticket) if ticket else None
            matches = {idx for idx in (tickets.get(receipt_key), timed.get(time_key)) if idx is not None}
            if len(matches)>1:
                return [], '계근 전표번호와 차량·입출차 시각이 서로 다른 운행을 가리킵니다.'
            matched = next(iter(matches), None)
            # A different plate is enough to distinguish two no-ticket trips. A row
            # lacking a plate must be checked against every other source on that day.
            pool = (by_vehicle[(when, plate)] + by_vehicle[(when,'')]) if plate else by_day[when]
            for index in pool:
                if index == matched or owners[index] == {source_index}:
                    continue
                other = merged[index]
                other_ticket = key_text(other.get('weighNo'))
                other_plate = key_text(other.get('vehicle'))
                other_times = interval(other)
                if ticket and other_ticket and ticket != other_ticket:
                    # A vehicle cannot be on two weighbridges in overlapping intervals.
                    if not (plate and plate == other_plate and times and other_times):
                        continue
                if plate and other_plate and plate == other_plate and times and other_times:
                    if times[1] < other_times[0] or other_times[1] < times[0]:
                        continue
                return [], '같은 날 다른 파일의 운행이 겹칠 수 있습니다. 차량·계근전표·두 계근시각을 확인하세요.'
            evidence = {'file':filename, 'location':str(raw.get('location',''))}
            if matched is None:
                idx=len(merged)
                merged.append({**raw, 'sourceFile':filename, 'sourceRows':[evidence]})
                owners.append({source_index})
                by_vehicle[(when,plate)].append(idx)
                by_day[when].append(idx)
            else:
                idx=matched
                previous=merged[idx]
                old_ticket = key_text(previous.get('weighNo'))
                if (ticket and old_ticket and ticket!=old_ticket) or not same_observations(previous, raw):
                    return [], '같은 전표 또는 차량·입출차 시각에 중량·품목·번호가 다릅니다. 원전표를 확인하세요.'
                if source_index in owners[idx] and not ticket:
                    return [], '한 파일에서 전표번호 없는 동일 차량·입출차 시각이 반복됩니다.'
                owners[idx].add(source_index)
                previous['sourceRows'].append(evidence)
                # Only a proven matching identity may contribute an extra recorded
                # field. Moving from an unknown to a known plate also updates matching.
                old_plate = key_text(previous.get('vehicle'))
                for key in MASSES + ATTRIBUTES + ('firstTime', 'secondTime', 'weighNo'):
                    if not key_text(previous.get(key)) and key_text(raw.get(key)):
                        previous[key]=raw[key]
                if not old_plate and plate:
                    by_vehicle[(when,'')].remove(idx)
                    by_vehicle[(when,plate)].append(idx)
                if raw.get('ocr'):
                    previous['ocr']=True
            row=merged[idx]
            if (final_ticket := key_text(row.get('weighNo'))):
                tickets[(when,final_ticket)]=idx
            final_times=interval(row)
            final_plate=key_text(row.get('vehicle'))
            if final_plate and final_times:
                timed[(when,final_plate,final_times)]=idx
    return merged, ''

