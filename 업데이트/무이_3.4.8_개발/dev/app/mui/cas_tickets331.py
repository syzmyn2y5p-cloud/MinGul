"""카스 원료 계량 내보내기 전표만 읽는다. 재고나 마감 잔량을 추정하지 않는다."""
import csv
import datetime as dt
import hashlib
import io
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

_FIELDS = ('계량일자', '차량번호', '1차시간', '2차시간', '1차중량', '2차중량',
           '감량', '실중량', '납품업체', '대분류', '납품품목')
_GROUPS = {'미이용', '연료용', '연료용펠릿'}


def _text(v):
    return '' if v is None else str(v).strip()


def _compact(v):
    return ''.join(_text(v).split())


def _day(v):
    if isinstance(v, dt.datetime):
        return v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    s = _text(v).removesuffix(' 00:00:00')
    m = re.fullmatch(r'(\d{4})[./-](\d{1,2})[./-](\d{1,2})\.?', s)
    if not m:
        m = re.fullmatch(r'(\d{4})(\d{2})(\d{2})', s)
    if not m:
        raise ValueError()
    return dt.date(*map(int, m.groups())).isoformat()


def _clock(v):
    if isinstance(v, dt.datetime):
        v = v.time()
    if isinstance(v, dt.time):
        return v.isoformat(timespec='seconds')
    if type(v) in (int, float) and 0 <= v < 1:
        return (dt.datetime.min + dt.timedelta(seconds=round(v * 86400))).strftime('%H:%M:%S')
    m = re.fullmatch(r'(\d{1,2}):(\d{2})(?::(\d{2})(?:\.0+)?)?', _text(v))
    if not m:
        raise ValueError()
    return dt.time(*map(int, m.groups('0'))).isoformat()


def _grams(value):
    # 원본은 kg. 소수 g 또는 잘못된 자릿수 구분은 임의 반올림하지 않는다.
    s = _text(value)
    if not re.fullmatch(r'[+-]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?', s):
        raise ValueError()
    q = Decimal(s.replace(',', '')) * 1000
    if not q.is_finite() or q != q.to_integral_value() or q < 0:
        raise ValueError()
    return int(q)


def _sheets(path):
    ext = path.suffix.lower()
    if ext == '.xls':
        import xlrd
        wb = xlrd.open_workbook(str(path), on_demand=True)
        try:
            for name in wb.sheet_names():
                sh = wb.sheet_by_name(name)
                def rows():
                    for i in range(sh.nrows):
                        values = sh.row_values(i, 0, 120)
                        for j, typ in enumerate(sh.row_types(i, 0, 120)):
                            if typ == xlrd.XL_CELL_DATE:
                                values[j] = xlrd.xldate_as_datetime(values[j], wb.datemode)
                            elif typ == xlrd.XL_CELL_ERROR:
                                values[j] = None
                        yield values
                yield name, rows()
        finally:
            wb.release_resources()
    elif ext in ('.xlsx', '.xlsm'):
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True, keep_links=False)
        try:
            for sh in wb.worksheets:
                yield sh.title, sh.iter_rows(values_only=True, max_col=min(sh.max_column or 120, 120))
        finally:
            wb.close()
    elif ext in ('.csv', '.tsv'):
        data = path.read_bytes()
        try:
            text = data.decode('utf-16' if data.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig')
        except UnicodeDecodeError:
            text = data.decode('cp949')
        header = next((s for s in text[:64000].splitlines() if '계량일자' in _compact(s)), text[:4096])
        delim = max((',', '\t', ';', '|'), key=header.count)
        yield 'CSV', csv.reader(io.StringIO(text, newline=''), delimiter=delim, strict=True)


_STATUS = ('상태', '전표상태', '처리상태', '계량상태', '계근상태', '입고상태', '진행상태', '마감상태')
_FLAGS = {'취소여부': 'cancelled', '취소': 'cancelled', '예정여부': 'planned',
          '반품여부': 'returned', '반품': 'returned', '중복여부': 'duplicate'}
_DONE = {'정상', '확정', '완료', '마감', '마감완료', '계근완료', '계량완료', '입고', '입고완료',
         '처리완료', '2차완료', '계근확정', '계량확정', '정상입고', '입고확정', 'confirmed', 'completed', 'normal', 'closed', 'received', 'ok'}


def _ticket_state(fields):
    states = [_compact(fields[k]).casefold() for k in _STATUS if k in fields]
    # Only explicit ticket markers in free text. Future payment or delivery
    # notes are not evidence that an otherwise measured receipt is scheduled.
    notes = [_compact(fields.get(k)).casefold() for k in ('비고', '대분류', '납품품목')]
    if not states and not any(k in fields for k in _FLAGS) and not any(
            re.search(r'취소|무효|삭제|반품|반송|예정|대기|예약|미완료|미연결|미매칭|미등록|중복|[a-z]', text)
            for text in notes):
        return '', False
    flags = set()
    ambiguous = False
    for k, why in _FLAGS.items():
        if k not in fields:
            continue
        flag = _compact(fields[k]).casefold()
        if flag in ('예', 'y', 'yes', '1', '1.0', 'true', k.removesuffix('여부')):
            flags.add(why)
        elif flag not in ('n', 'no', '아니오', '아니요', '0', '0.0', 'false', '미취소', '정상'):
            ambiguous = True
    for why, terms in (('cancelled', ('취소', '무효', '삭제', 'cancel', 'void')),
                       ('returned', ('반품', '반송', 'return')),
                       ('planned', ('예정', '대기', '예약', '미완료', 'planned', 'pending')),
                       ('unlinked', ('미연결', '미매칭', '미등록', 'unlinked')),
                       ('duplicate', ('중복', 'duplicate'))):
        if why in flags or any(term in text for text in states for term in terms):
            return why, False
        if any(text in terms or any(re.search(
                r'(?:^|입고|계근|계량|전표|물품|품목)' + term + r'(?:$|건|처리|완료|의심|[:(])', text)
                for term in terms) for text in notes if text):
            return why, False
        if why == 'returned' and any('반품' in text or '반송' in text for text in notes):
            return why, False
        if why == 'cancelled' and any('취소' in text and not re.search('미취소|취소아님|취소없음', text) for text in notes):
            return why, False
    if ambiguous or any(s not in _DONE for s in states):
        return 'unknown', False
    return '', bool(states)


def parse(path: Path) -> dict:
    """순번이 바뀐 재출력 자료도 계량일자·차량·1차시각으로 연결한다. 중복 판단은 호출부가 한다."""
    path = Path(path)
    result = dict(recognized=False, rows=0, excluded=0, warnings=[], tickets=[], rejected=[], auditComplete=True)
    problems = {}

    def warn(label, sheet, row):
        info = problems.setdefault(label, [0, []])
        info[0] += 1
        if len(info[1]) < 4:
            info[1].append(f'{sheet} {row}행')

    try:
        for sheet, rows in _sheets(path):
            idx = None
            for n, row in enumerate(rows, 1):
                if idx is None:
                    if n > 40:
                        break
                    labels = [re.sub(r'[(（\[](kg|㎏)[)）\]]$', '', _compact(v), flags=re.I) for v in row]
                    if not all(label in labels for label in _FIELDS):
                        if {'계량일자', '차량번호', '1차시간', '2차시간', '납품업체', '대분류'} <= set(labels):
                            result['auditComplete'] = False
                            warn('계근 파일의 열 이름·중량 단위(kg) 확인', sheet, n)
                        continue
                    result['recognized'] = True
                    if any(labels.count(name) != 1 for name in (*_FIELDS, *_STATUS, *_FLAGS, '비고') if name in labels):
                        result['auditComplete'] = False
                        warn('같은 이름의 열이 둘 이상 있어 시트 제외', sheet, n)
                        break
                    idx = {name: labels.index(name) for name in (*_FIELDS, '비고', *_STATUS, *_FLAGS) if name in labels}
                    continue

                fields = {k: row[j] if j < len(row) else None for k, j in idx.items()}
                if not any(_text(v) for v in fields.values()):
                    continue
                if _compact(fields['계량일자']) in ('계량일자', '계', '합계', '총계', '소계'):
                    continue
                result['rows'] += 1
                group = _compact(fields['대분류'])
                item = _text(fields['납품품목'])
                company = _text(fields['납품업체'])
                plate = _compact(fields['차량번호']).upper()
                day, first, last = '', '', ''
                try:
                    day = _day(fields['계량일자'])
                    first = _clock(fields['1차시간'])
                    last = _clock(fields['2차시간'])
                except (ValueError, OverflowError):
                    pass
                key = (hashlib.sha256(f'{day}|{plate}|{first}'.encode('utf-8')).hexdigest()
                       if day and plate and first else '')

                def reject(reason, message=''):
                    result['rejected'].append(dict(date=day, company=company, reason=reason, key=key))
                    if message:
                        warn(message, sheet, n)

                reason, verified = _ticket_state(fields)
                if reason:
                    reject(reason, '전표 상태 확인' if reason == 'unknown' else '')
                    continue
                if group and group not in _GROUPS:
                    reject('other_group')
                    continue
                if _compact(company) in ('', '-', '미확인', '미지정', '미등록', '미연결', '불명'):
                    reject('unlinked', '납품업체 미연결')
                    continue
                if not all((group, plate, item, day, first, last)):
                    reject('unknown', '대분류·차량·품목·계량일시 확인')
                    continue
                try:
                    a, b, cut, net = (_grams(fields[x]) for x in ('1차중량', '2차중량', '감량', '실중량'))
                except (ValueError, InvalidOperation, OverflowError):
                    reject('invalid_weight', '중량 누락 또는 단위 확인')
                    continue
                if a < b:
                    reject('outbound')
                    continue
                if b <= 0 or net <= 0 or a - b - cut != net:
                    reject('invalid_weight', '중량 산식 또는 0kg 확인')
                    continue
                verification = 'confirmed' if verified else 'missing_status'
                if last < first:
                    warn('2차가 1차보다 이른 전표 · 원본 계량일자로 집계', sheet, n)
                    verified = False
                    verification = 'time_order'
                result['tickets'].append(dict(date=day, time=last, company=company, item=item,
                                              group=group, grams=net, key=key, row=n, sheet=sheet,
                                              verified=verified, verification=verification))
    except Exception as exc:
        # 파싱 중단 시 부분 결과를 정상 원장으로 사용하지 않는다.
        result['tickets'].clear()
        result['rejected'].clear()
        result['auditComplete'] = False
        result['warnings'].append(f'계량 파일 읽기 중단 · {type(exc).__name__}')
    for label, (count, places) in problems.items():
        result['warnings'].append(f'{label} {count}건 ({" / ".join(places)})')
    result['excluded'] = result['rows'] - len(result['tickets'])
    if result['recognized'] and not result['rows']:
        result['warnings'].append('계량 머리글만 있고 전표가 없습니다.')
    return result
