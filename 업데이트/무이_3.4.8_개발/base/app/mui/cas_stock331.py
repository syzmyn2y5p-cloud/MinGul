"""CAS 원료 일일 잔량 가져오기. 원료 입고 전표에서 잔량을 계산하지 않는다."""
import csv
import datetime as dt
import io
import re
import unicodedata
import zipfile
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

_MAX_BYTES = 16 * 1024 * 1024
_MAX_SHEETS, _MAX_ROWS, _MAX_COLS = 24, 50000, 128
_DATES = {'일자', '날짜', '기준일', '기준일자', '영업일', '영업일자', '재고기준일', '재고기준일자', '재고일자', '재고일', '마감일자', '마감일', '계량일자', '계근일자'}
_STATUS = {'마감', '마감여부', '마감상태', '마감구분', '확정여부', '확정상태', '상태'}
_DETAIL = {'구분', '항목', '항목명', '합계구분', '분류', '품목', '품목명', '대분류', '소분류', '창고', '창고명', '업체', '업체명', '거래처', '거래처명', '원료명', '원료구분', '원료종류', '수종', '현장', '현장명', '사업소', '공장명', '공장', '저장소', '보관장소', '저장고', '사일로'}
_TOTAL = {'전체', '합계', '총계', '총합계', '일계', '일합계', '일일합계', '원료합계', '원재료합계', '전체합계'}
_RAW = re.compile(r'원재료|원료|원자재')
_BLOCK = re.compile(r'계약|허가|증명|출하계획|납품계획|수주|발주|펠릿재고|제품재고|예상재고|예정재고|추정재고|재고예상|재고예정|재고추정|모의|샘플|연습용')
_UNITS = {'kg': 'kg', '킬로그램': 'kg', 't': 't', 'ton': 't', 'tons': 't', '톤': 't'}
_SUFFIX = re.compile(r'(?:\((kg|킬로그램|t|tons?|톤)\)|\[(kg|킬로그램|t|tons?|톤)\]|(kg|킬로그램|t|tons?|톤))$')
_STOCK = re.compile(r'(?:원재료|원료|원자재)?(?:일일|당일|기말|현재|마감|일마감|최종)?(?:재고(?:잔량|량|수량)?|잔량)(?:합계)?')


class _Limit(ValueError):
    pass


def _text(value):
    return unicodedata.normalize('NFKC', '' if value is None else str(value)).strip().lower()


def _key(value):
    return ''.join(_text(value).split())


def _split_unit(text):
    match = _SUFFIX.search(text)
    if not match:
        return text, ''
    return text[:match.start()], _UNITS[next(x for x in match.groups() if x)]


def _day(value):
    if isinstance(value, dt.datetime):
        if value.time() != dt.time():
            raise ValueError()
        value = value.date()
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = _text(value).removesuffix(' 00:00:00').replace(' ', '')
    m = re.fullmatch(r'([0-9]{4})(?:[./-]|년)([0-9]{1,2})(?:[./-]|월)([0-9]{1,2})[.일]?', text)
    if not m:
        m = re.fullmatch(r'([0-9]{4})([0-9]{2})([0-9]{2})', text)
    if not m:
        raise ValueError()
    return dt.date(*map(int, m.groups())).isoformat()


def _grams(value, declared):
    raw, suffix = _split_unit(_text(value))
    raw = raw.strip()
    units = {x for x in (*declared, suffix) if x}
    if len(units) != 1 or not units <= {'t', 'kg'}:
        raise ValueError('단위 누락 또는 충돌')
    if len(raw) > 24 or not re.fullmatch(r'(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?', raw):
        raise ValueError('빈칸·미계산 수식·음수 또는 숫자 형식 오류')
    grams = Decimal(raw.replace(',', '')) * (1000 if 'kg' in units else 1000000)
    if grams != grams.to_integral_value() or grams > 2**53 - 1:
        raise ValueError('그램 미만 또는 수치 범위 초과')
    return int(grams)


def _sheets(path):
    with path.open('rb') as f:
        data = f.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES:
        raise _Limit('원료 재고 파일 16MB 초과')
    ext = path.suffix.lower()
    if ext == '.csv':
        if data.startswith((b'\xff\xfe', b'\xfe\xff')):
            text = data.decode('utf-16')
        else:
            try:
                text = data.decode('utf-8-sig')
            except UnicodeDecodeError:
                text = data.decode('cp949')
        delim = '\t' if any('\t' in line and (',' not in line or line.count('\t') > line.count(',')) for line in text[:4096].splitlines()[:32]) else ','
        yield 'CSV', csv.reader(io.StringIO(text, newline=''), delimiter=delim, strict=True)
    elif ext in ('.xlsx', '.xls') and data.startswith(b'PK'):
        from openpyxl import load_workbook
        with zipfile.ZipFile(io.BytesIO(data)) as arc:
            parts = arc.infolist()
            if len(parts) > 1024 or sum(p.file_size for p in parts) > 64*1024*1024:
                raise _Limit('원료 재고 엑셀의 압축 해제 한도 초과')
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
        try:
            if len(book.sheetnames) > _MAX_SHEETS:
                raise _Limit('원료 재고 시트 수 초과')
            for sh in book.worksheets:
                if sh.sheet_state != 'visible':
                    continue
                if (sh.max_row or 0) > _MAX_ROWS or (sh.max_column or 0) > _MAX_COLS:
                    raise _Limit('원료 재고 표 범위 초과')
                sh.reset_dimensions()
                yield sh.title, sh.iter_rows(values_only=True)
        finally:
            book.close()
    elif ext == '.xls':
        import xlrd
        book = xlrd.open_workbook(file_contents=data, on_demand=True, ragged_rows=True)
        try:
            if book.nsheets > _MAX_SHEETS:
                raise _Limit('원료 재고 시트 수 초과')
            def rows(sheet):
                for i in range(sheet.nrows):
                    out = sheet.row_values(i)
                    for j, kind in enumerate(sheet.row_types(i)):
                        if kind == xlrd.XL_CELL_DATE:
                            out[j] = xlrd.xldate_as_datetime(out[j], book.datemode)
                        elif kind in (xlrd.XL_CELL_BOOLEAN, xlrd.XL_CELL_ERROR):
                            out[j] = None
                    yield out
            for i in range(book.nsheets):
                sh = book.sheet_by_index(i)
                if not sh.visibility:
                    if sh.nrows > _MAX_ROWS or sh.ncols > _MAX_COLS:
                        raise _Limit('원료 재고 표 범위 초과')
                    yield sh.name, rows(sh)
                book.unload_sheet(i)
        finally:
            book.release_resources()
    else:
        raise _Limit('원료 재고는 XLS·XLSX·CSV만 지원합니다.')


def parse(path: Path, unit='auto'):
    """날짜별 명시적 원료 합계 하나만 채택. 상세행과 이중으로 더하지 않는다."""
    path = Path(path)
    result = dict(recognized=False, rows=0, warnings=[], stocks=[])
    warnings = result['warnings']
    def warn(msg):
        if len(warnings) < 24:
            warnings.append(msg)
        elif len(warnings) == 24:
            warnings.append('추가 경고 생략')
    if unit not in ('auto', 'kg', 't'):
        warn('재고 단위 설정은 auto, kg, t만 지원합니다.')
        return result
    days = defaultdict(list)
    scanned = 0
    try:
        for name, rows in _sheets(path):
            title = [_key(name), _key(path.stem)]
            header = None
            for n, row in enumerate(rows, 1):
                scanned += 1
                if scanned > _MAX_ROWS or len(row) > _MAX_COLS:
                    raise _Limit('원료 재고 파일의 행·열 한도 초과')
                if not any(v is not None and v != '' for v in row):
                    continue
                if header is None:
                    if n > 32:
                        break
                    keys = [_key(v) for v in row]
                    dates = [i for i,k in enumerate(keys) if k in _DATES]
                    cols = [(i,k,u) for i,v in enumerate(keys) for k,u in [_split_unit(v)] if _STOCK.fullmatch(k)]
                    if not dates or not cols:
                        title.extend(k[:100] for k in keys if k)
                        continue
                    context = '|'.join(title + keys)
                    if not _RAW.search(context) or _BLOCK.search(context) or set(keys) & {'차량번호','계량번호','전표번호','허가번호'}:
                        break
                    if not any('재고' in k or _RAW.search(k) for _,k,_ in cols) and not re.search(
                            r'(?:원료|원재료|원자재)(?:일일|일별|마감)?(?:재고|잔량)', '|'.join(title)):
                        break
                    result['recognized'] = True
                    find = lambda fields: [i for i,k in enumerate(keys) if k in fields]
                    status = find(_STATUS)
                    units = find({'단위','재고단위','잔량단위'})
                    dimensions = find(_DETAIL)
                    if len(dates)!=1 or len(cols)!=1 or len(units)>1 or len(status)>1:
                        warn(f'{name} {n}행 · 일자·잔량·단위·상태 열 불명확')
                        break
                    di, (ci, _, cu) = dates[0], cols[0]
                    # 종종 단위가 별도 제목행에 있다. 표의 단위 열 값과 충돌하면 보류한다.
                    declared = set()
                    for label in title + keys:
                        unit_label = re.search(r'단위[:=](.+)$', label)
                        if unit_label:
                            u = unit_label.group(1).strip('()[]')
                            declared.add(_UNITS.get(u, 'unknown'))
                    for i, label in enumerate(title[:-1]):
                        if label.rstrip(':') == '단위':
                            u = title[i+1].strip('()[]')
                            declared.add(_UNITS.get(u, 'unknown'))
                    if cu:
                        declared.add(cu)
                    if unit != 'auto':
                        declared.add(unit)
                    header = keys
                    continue
                def val(i):
                    return row[i] if i < len(row) else None
                if _key(val(di)) in _DATES:
                    if [_key(x) for x in row] == header:
                        continue
                    raise _Limit(f'{name} {n}행 · 서로 다른 표 또는 단위가 이어져 재고 반영 보류')
                result['rows'] += 1
                try:
                    day = _day(val(di))
                except ValueError:
                    warn(f'{name} {n}행 · 기준일 확인 필요')
                    continue
                dims = [_key(val(i)) for i in dimensions if _key(val(i))]
                total = bool(dims) and all(k in _TOTAL for k in dims)
                detail = bool(dimensions and not total)
                row_unit = _key(val(units[0])) if units else ''
                try:
                    grams = _grams(val(ci), (*declared, _UNITS.get(row_unit, row_unit)))
                except ValueError as exc:
                    warn(f'{name} {n}행 · {exc}')
                    grams = None
                flag = _key(val(status[0])) if status else ''
                closed = flag in {'마감', '마감완료', '확정', '마감확정', '확정완료', 'closed'}
                if status and header[status[0]] in {'마감','마감여부','확정여부'}:
                    closed |= flag in {'y','예','완료','true','1','o','○'}
                days[day].append((total, detail, dict(date=day, grams=grams, row=n, sheet=name, closed=closed)))
    except _Limit as e:
        warn(str(e))
        return result
    except Exception:
        warn('원료 재고 파일 읽기 실패 · 형식·암호·저장 완료 여부 확인')
        return result
    for day, entries in sorted(days.items()):
        totals = [r for yes,_,r in entries if yes]
        direct = [r for yes,detail,r in entries if not yes and not detail]
        if len(totals) + len(direct) != 1:
            warn(f'{day} · 원료 합계 중복 또는 상세행만 있어 잔량 보류')
            continue
        stock = (totals or direct)[0]
        if stock['grams'] is not None:
            result['stocks'].append(stock)
    return result
