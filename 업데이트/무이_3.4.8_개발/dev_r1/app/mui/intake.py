"""원재료 입고(화면 이름. 폴더·표 이름은 예전 그대로 _공장원료입고): 카스(CAS) 계근 CSV·엑셀 가져오기 → 전표 판별 → 정상 전표만 입고 원장에 저장.

업무 규칙은 이 파일에만 둔다. 화면(app/web)과 서버(app/server.py)는 여기 함수를 부를 뿐이다.

흐름
  read_table   올린 파일 사본을 표로 읽는다 (CSV: 문자 인코딩·구분자 판별, 엑셀: 모든 시트).
  inspect      머리글 행과 열 맞춤(사업장·계근대·영업일·전표번호·총중량·공차…)을 추정한다.
  analyze      행마다 정상·중복·보류·제외를 판별한다. 원장은 바꾸지 않는다.
  commit       한 거래 안에서 다시 판별하고, 고른 정상 전표만 전표·재고 원장에 전기한다.
  조회         확정 전표, 보류와 사유, 가져오기 회차 기록, 원본 파일·행.

기준 (에코에너지원_데이터설계.xlsx 검증규칙 W01·W02·S01·S03, 시험사례 T01·T02)
  - 전표 고유키 = 사업장 + 계근대 + 영업일(전표일) + 전표번호.
  - 같은 키·같은 값은 중복(무변경), 같은 키·다른 값은 충돌(보류, 원래 확정값 유지).
  - 순중량 = 총중량 − 공차중량. 공차가 비었으면 0으로 채우지 않고 보류한다.
  - 수량은 kg 소수 셋째 자리(= g 정수)로 저장하고 원전표 표기와 단위는 그대로 남긴다.
  - 재고 = 입고 전기의 합. 같은 파일을 여러 번 넣어도 전기는 전표마다 한 번뿐이다.
"""
import csv
import datetime as _dt
import hashlib
import io
import json
import os
import re
import shutil
import threading
import time
import uuid
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

try:
    import sqlite3
except ImportError as _e:  # 번들 실행기에 _sqlite3 구성요소가 빠진 경우
    sqlite3 = None
    _SQLITE_ERROR = str(_e)

FOLDER = '_공장원료입고'
LEDGERS = {
    'live': dict(label='실제 자료', db='입고원장.db', files='원본파일'),
}
SCHEMA_VERSION = 1
COMMIT_LOCK = threading.Lock()
MAX_PREVIEW_ROWS = 20000

# ---------------------------------------------------------------- 열 정의
# (키, 화면 이름, 머리글 후보, 계근 순서 이름 후보)
FIELDS = [
    ('site', '사업장', ('사업장', '사업장명', '공장', '공장명'), ()),
    ('scale', '계근대', ('계근대', '계량대', '계근대id', '계량대id', '계량기', '저울'), ()),
    ('date', '영업일', ('영업일', '전표일', '전표일자', '계량일자', '계량일', '계근일자', '계근일', '입고일', '입고일자', '일자', '날짜'), ()),
    ('ticket', '전표번호', ('전표번호', '계근번호', '계량번호', '전표no', '계근표번호', '전표'), ()),
    ('plate', '차량', ('차량번호', '차량', '차번', '차량no'), ()),
    ('trip', '회차', ('회차',), ()),
    ('gross', '총중량', ('총중량', '만차중량', '실차중량', 'gross'), ('1차중량',)),
    ('tare', '공차중량', ('공차중량', '공차', 'tare'), ('2차중량',)),
    ('deduct', '감량', ('감량', '감량중량', '공제중량'), ()),
    ('net', '순중량(대조)', ('순중량', '실중량', '정량', 'net'), ()),
    ('unit', '단위', ('단위', '중량단위'), ()),
    ('gross_at', '총중량 계근시각', ('총중량시간', '총중량시각', '만차시간', '만차시각'), ('1차시간', '입고시간')),
    ('tare_at', '공차 계근시각', ('공차시간', '공차시각'), ('2차시간', '출고시간')),
    ('supplier', '납품업체', ('납품업체', '거래처', '거래처명', '업체', '업체명', '공급자'), ()),
    ('origin', '소재지', ('소재지', '산지', '발생지', '현장'), ()),
    ('item', '품목', ('납품품목', '품목', '품명'), ()),
    ('cat1', '대분류', ('대분류',), ()),
    ('cat2', '중분류', ('중분류',), ()),
    ('work_code', '작업코드', ('작업코드',), ()),
    ('note', '비고', ('비고', '감량사유', '메모'), ()),
]
FIELD_LABEL = {k: label for k, label, _s, _o in FIELDS}
FIXABLE = ('site', 'scale', 'date', 'unit')        # 열이 없으면 고정값을 쓸 수 있는 항목
ORDER_NAMED = re.compile(r'^[12]차')
WEIGHT_FIELDS = ('gross', 'tare', 'deduct', 'net')
TOTAL_WORDS = re.compile(r'^(합계|소계|총계|총합계|누계|계|total|sum)$', re.I)

VERDICT_LABEL = {'new': '정상', 'dup': '중복', 'hold': '보류', 'skip': '제외', 'unselected': '선택 안 함'}
REASON = {
    'NO_SITE': '사업장이 없습니다',
    'NO_SCALE': '계근대가 없습니다',
    'NO_DATE': '영업일이 없습니다',
    'BAD_DATE': '영업일을 날짜로 읽을 수 없습니다',
    'NO_TICKET': '전표번호가 없습니다',
    'NO_GROSS': '총중량 누락',
    'NO_TARE': '공차 누락',
    'ZERO_TARE': '공차중량이 0으로 적혀 있습니다(미계근일 수 있어 확정하지 않음)',
    'ZERO_GROSS': '총중량이 0으로 적혀 있습니다',
    'BAD_NUM': '중량을 숫자로 읽을 수 없습니다',
    'BAD_UNIT': '단위를 알 수 없습니다',
    'PRECISION': 'kg 소수 셋째 자리보다 잘게 적혀 있습니다',
    'NEGATIVE': '중량이 음수입니다',
    'GROSS_LT_TARE': '총중량이 공차중량보다 작거나 같습니다',
    'NET_NOT_POSITIVE': '감량을 빼면 실중량이 0 이하입니다',
    'NET_MISMATCH': '파일의 순중량이 총중량 − 공차(− 감량)와 다릅니다',
    'CONFLICT': '기존 전표와 중량 충돌',
    'CONFLICT_INFILE': '같은 파일 안에서 같은 전표번호의 값이 서로 다릅니다',
    'ATTR_DIFF': '기존 전표와 중량은 같고 차량·소재지·업체·품목이 다릅니다',
    'SIMILAR': '차량·계근시각·중량이 같은 기존 전표가 있습니다(날짜나 번호만 바뀐 같은 계근일 수 있음)',
    'TOTAL_ROW': '합계 행이라 전표로 세지 않습니다',
    'EMPTY_ROW': '전표 내용이 없는 행입니다',
    'DUP_DB': '이미 확정된 전표와 같습니다',
    'DUP_FILE': '같은 파일의 앞 행과 같습니다',
}


# ---------------------------------------------------------------- 표기
def _now():
    return time.strftime('%Y-%m-%d %H:%M:%S')


def actor():
    """이 프로그램에는 아직 로그인·권한이 없다. 작업 이력에는 PC 사용자 이름을 남긴다."""
    return 'PC 사용자 ' + (os.environ.get('USERNAME') or os.environ.get('USER') or '미확인')


def kg_text(g):
    """g 정수 → 'kg' 표기. 미입력은 None (화면에서 '-')."""
    if g is None:
        return None
    d = Decimal(int(g)) / Decimal(1000)
    shown=d.quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)
    if d and not shown:
        return '<0.01' if d>0 else '−0.01 초과'
    return f'{shown:,.2f}'


def t_text(g):
    if g is None:
        return None
    value=Decimal(int(g)) / Decimal(1000000)
    shown=value.quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)
    if value and not shown:
        return '<0.01' if g>0 else '−0.01 초과'
    return f'{shown:,.2f}'


def cell_text(v):
    """원본 칸 값을 사람이 보던 모양에 가깝게 문자열로."""
    if v is None:
        return ''
    if isinstance(v, bool):
        return 'TRUE' if v else 'FALSE'
    if isinstance(v, _dt.datetime):
        if v.year <= 1900:                                  # 엑셀의 시각만 있는 칸
            return v.strftime('%H:%M:%S')
        if (v.hour, v.minute, v.second) == (0, 0, 0):
            return v.strftime('%Y-%m-%d')
        return v.strftime('%Y-%m-%d %H:%M:%S')
    if isinstance(v, _dt.date):
        return v.isoformat()
    if isinstance(v, _dt.time):
        return v.strftime('%H:%M:%S')
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if v != v or v in (float('inf'), float('-inf')):
            return str(v)
        return str(int(v)) if v.is_integer() and abs(v) < 1e15 else repr(v)
    return str(v)


def norm_header(h):
    """머리글 비교용: 공백·괄호 속 단위 제거, 소문자."""
    t = re.sub(r'\s+', '', str(h or '')).lower()
    unit = None
    m = re.search(r'[\(\[（](kg|㎏|t|톤|ton|mt)[\)\]）]', t)
    if m:
        unit = 'kg' if m.group(1) in ('kg', '㎏') else 't'
        t = t[:m.start()] + t[m.end():]
    t = re.sub(r'[\(\[（].*?[\)\]）]', '', t)
    return t.replace('.', '').replace('_', '').replace('-', ''), unit


def col_letter(i):
    s = ''
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


# ---------------------------------------------------------------- 파일 읽기
def sha256_of(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _decode(data):
    if data.startswith(b'\xef\xbb\xbf'):
        return data[3:].decode('utf-8'), 'UTF-8 (BOM)'
    for enc, label in (('utf-8', 'UTF-8'), ('cp949', 'CP949 (한글 윈도우)')):
        try:
            return data.decode(enc), label
        except UnicodeDecodeError:
            continue
    return data.decode('latin-1'), '알 수 없음 (글자가 깨질 수 있음)'


def _read_csv(path):
    text, enc = _decode(Path(path).read_bytes())
    head = '\n'.join(text.splitlines()[:20])
    counts = {d: head.count(d) for d in (',', '\t', ';', '|')}
    delim = max(counts, key=lambda d: counts[d]) if any(counts.values()) else ','
    rows = [[c for c in rec] for rec in csv.reader(io.StringIO(text, newline=''), delimiter=delim)]
    return dict(kind='csv', encoding=enc, delimiter={',': '쉼표', '\t': '탭', ';': '세미콜론', '|': '세로줄'}[delim],
                sheets=[dict(name='(CSV)', state='visible', rows=rows, formulas=set())])


def _read_workbook(path):
    """엑셀은 기존 서류 작성기의 읽기 함수(readers.workbook_sheets)를 그대로 쓴다. 값만 읽고 원본은 건드리지 않는다."""
    from openpyxl.utils import column_index_from_string
    from . import readers
    sheets = []
    for name, sh in readers.workbook_sheets(str(path)).items():
        grid, formulas = {}, set()
        max_r = max_c = 0
        for ref, (value, formula) in sh['cells'].items():
            m = re.match(r'([A-Z]+)(\d+)$', ref)
            if not m:
                continue
            r, c = int(m.group(2)), column_index_from_string(m.group(1))
            if value is None and not formula:
                continue
            grid[(r, c)] = cell_text(value)
            if formula:
                formulas.add((r, c - 1))
            max_r, max_c = max(max_r, r), max(max_c, c)
        rows = [[grid.get((r, c), '') for c in range(1, max_c + 1)] for r in range(1, max_r + 1)]
        sheets.append(dict(name=name, state=sh.get('state') or 'visible', rows=rows, formulas=formulas))
    return dict(kind=Path(path).suffix.lower().lstrip('.'), encoding=None, delimiter=None, sheets=sheets)


def read_table(path):
    ext = Path(path).suffix.lower()
    if ext in ('.csv', '.txt', '.tsv'):
        return _read_csv(path)
    if ext in ('.xlsx', '.xlsm', '.xls'):
        return _read_workbook(path)
    raise ValueError('계근 CSV(.csv) 또는 엑셀(.xlsx, .xls) 파일만 가져올 수 있습니다.')


# ---------------------------------------------------------------- 머리글·열 맞춤 추정
def _match_fields(header):
    """머리글 한 줄 → {field: (col, order_named)}. 정식 이름이 먼저, 계근 순서 이름(1차·2차)은 후보로만."""
    normed = [norm_header(h)[0] for h in header]
    found = {}
    for key, _label, names, order_names in FIELDS:
        for cand, order in ((names, False), (order_names, True)):
            if key in found:
                break
            for name in cand:
                n = norm_header(name)[0]
                if n in normed:
                    found[key] = (normed.index(n), order)
                    break
    return found


def guess_header_row(rows, limit=50):
    best, best_score = None, 0
    for i, row in enumerate(rows[:limit]):
        f = _match_fields(row)
        score = len(f) + (2 if 'gross' in f or 'tare' in f or 'net' in f else 0)
        if score > best_score and len(f) >= 2:
            best, best_score = i + 1, score
    return best


def suggest(header, profile=None):
    """열 맞춤 제안. profile = 같은 머리글로 지난번에 확정한 맞춤(머리글 이름 기준)."""
    normed = [norm_header(h)[0] for h in header]
    mapping, notes = {}, []
    if profile:
        for key, spec in (profile.get('mapping') or {}).items():
            if 'header' in spec:
                n = norm_header(spec['header'])[0]
                if n in normed:
                    mapping[key] = dict(col=normed.index(n))
            elif 'fixed' in spec or spec.get('surrogate'):
                mapping[key] = dict(spec)
        if mapping:
            notes.append('같은 머리글로 지난번에 저장한 열 맞춤을 불러왔습니다.')
    if not mapping:
        for key, (col, _order) in _match_fields(header).items():
            mapping[key] = dict(col=col)
    unit_hint = next((u for u in (norm_header(header[m['col']])[1] for k, m in mapping.items()
                                   if k in WEIGHT_FIELDS and 'col' in m) if u), None)
    mapping.setdefault('site', dict(fixed='남원공장'))
    mapping.setdefault('scale', dict(fixed='1호'))
    mapping.setdefault('unit', dict(fixed=unit_hint or 'kg'))
    if 'ticket' not in mapping and 'plate' in mapping and ('gross_at' in mapping or 'tare_at' in mapping):
        mapping['ticket'] = dict(surrogate=True)
    return mapping, notes


def header_signature(header):
    return hashlib.sha256('|'.join(norm_header(h)[0] for h in header).encode('utf-8')).hexdigest()[:16]


def inspect_sheet(sh, profiles=None, header_row=None):
    """한 시트의 머리글 행·열·맞춤 제안과 앞부분 원본 행. header_row를 주면 그 행을 머리글로 본다."""
    rows = sh['rows']
    found = guess_header_row(rows)
    hr = int(header_row) if header_row else (found or 1)
    hr = max(1, min(hr, max(len(rows), 1)))
    width = max((len(r) for r in rows), default=0)
    header = (list(rows[hr - 1]) if rows else [])
    header += [''] * (width - len(header))
    usable = bool(_match_fields(header))
    if usable:
        mapping, notes = suggest(header, (profiles or {}).get(header_signature(header)))
    else:
        mapping, notes = dict(site=dict(fixed='남원공장'), scale=dict(fixed='1호'), unit=dict(fixed='kg')), []
    return dict(name=sh['name'], state=sh['state'], rowCount=len(rows), headerRow=hr, headerFound=bool(found) if not header_row else usable,
                columns=[dict(index=i, letter=col_letter(i), header=header[i]) for i in range(width)], mapping=mapping, notes=notes,
                head=[dict(row=i + 1, cells=list(r) + [''] * (width - len(r))) for i, r in enumerate(rows[:hr + 5])])


def inspect(table, settings=None):
    """올린 파일의 시트별 머리글 행·열·맞춤 제안."""
    profiles = (settings or {}).get('profiles') or {}
    out = [inspect_sheet(sh, profiles) for sh in table['sheets']]
    best = next((i for i, s in enumerate(out) if s['headerFound']), 0)
    return dict(kind=table['kind'], encoding=table['encoding'], delimiter=table['delimiter'], sheets=out, sheet=out[best]['name'] if out else None)


# ---------------------------------------------------------------- 값 읽기
def parse_date(text):
    t = str(text or '').strip()
    if not t:
        return None, 'NO_DATE'
    m = re.match(r'^(\d{4})\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})\s*일?(\s|$|T)', t) or re.match(r'^(\d{4})(\d{2})(\d{2})$', t)
    if not m:
        return None, 'BAD_DATE'
    try:
        return _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat(), None
    except ValueError:
        return None, 'BAD_DATE'


def norm_time(text):
    t = str(text or '').strip()
    m = re.match(r'^(\d{1,2}):(\d{2})(?::(\d{2}))?$', t)
    if m:
        return '%02d:%02d:%02d' % (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))
    return t


def parse_unit(text):
    t = re.sub(r'\s+', '', str(text or '')).lower()
    if t in ('kg', '㎏', 'kgs', '킬로그램'):
        return 'kg'
    if t in ('t', '톤', 'ton', 'tons', 'mt', 'm/t'):
        return 't'
    return None


def parse_weight(text, unit):
    """원전표 표기 → g 정수. 반환 (g 또는 None, 오류코드 또는 None). 공란은 (None, None)."""
    t = str(text if text is not None else '').strip().replace(',', '').replace(' ', '')
    if t == '' or t == '-':
        return None, None
    try:
        d = Decimal(t)
    except InvalidOperation:
        return None, 'BAD_NUM'
    if not d.is_finite():
        return None, 'BAD_NUM'
    g = d * (Decimal(1000) if unit == 'kg' else Decimal(1000000))
    if g != g.to_integral_value():
        return None, 'PRECISION'
    return int(g), None


def _clean(text):
    return re.sub(r'\s+', ' ', str(text or '')).strip()


# ---------------------------------------------------------------- 원장 (SQLite)
SCHEMA = """
CREATE TABLE IF NOT EXISTS evidence_file (
  id INTEGER PRIMARY KEY,
  doc_type TEXT NOT NULL,
  file_sha256 TEXT NOT NULL UNIQUE,
  file_name TEXT NOT NULL,
  byte_size INTEGER NOT NULL,
  storage_key TEXT NOT NULL,
  first_seen_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS import_batch (
  id INTEGER PRIMARY KEY,
  batch_no INTEGER NOT NULL UNIQUE,
  commit_token TEXT NOT NULL UNIQUE,
  file_id INTEGER NOT NULL REFERENCES evidence_file(id),
  file_name TEXT NOT NULL,
  sheet_name TEXT,
  header_row INTEGER NOT NULL,
  encoding TEXT,
  header_json TEXT NOT NULL,
  mapping_json TEXT NOT NULL,
  committed_at TEXT NOT NULL,
  actor TEXT NOT NULL,
  n_rows INTEGER NOT NULL, n_new INTEGER NOT NULL, n_dup INTEGER NOT NULL, n_hold INTEGER NOT NULL,
  n_skip INTEGER NOT NULL, n_unselected INTEGER NOT NULL,
  new_net_g INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS weigh_ticket (
  id INTEGER PRIMARY KEY,
  site TEXT NOT NULL,
  scale_key TEXT NOT NULL,
  business_date TEXT NOT NULL,
  ticket_no TEXT NOT NULL,
  key_kind TEXT NOT NULL,
  ticket_kind TEXT NOT NULL DEFAULT '원료입고',
  plate_no TEXT, trip TEXT,
  gross_g INTEGER NOT NULL CHECK (gross_g > 0),
  tare_g INTEGER NOT NULL CHECK (tare_g > 0),
  deduct_g INTEGER CHECK (deduct_g IS NULL OR deduct_g >= 0),
  net_g INTEGER NOT NULL CHECK (net_g > 0),
  accept_g INTEGER NOT NULL CHECK (accept_g > 0),
  gross_at TEXT, tare_at TEXT,
  src_unit TEXT NOT NULL, src_gross TEXT, src_tare TEXT, src_deduct TEXT, src_net TEXT,
  supplier TEXT, origin TEXT, item TEXT, cat1 TEXT, cat2 TEXT, work_code TEXT, note TEXT,
  source_method TEXT NOT NULL DEFAULT 'CAS 파일',
  status TEXT NOT NULL DEFAULT '확정',
  import_key TEXT NOT NULL,
  source_file_id INTEGER NOT NULL REFERENCES evidence_file(id),
  source_row_id INTEGER NOT NULL,
  confirmed_at TEXT NOT NULL,
  confirmed_by TEXT NOT NULL,
  UNIQUE (site, scale_key, business_date, ticket_no),
  CHECK (net_g = gross_g - tare_g)
);
CREATE INDEX IF NOT EXISTS ix_ticket_similar ON weigh_ticket (site, scale_key, plate_no, gross_g, tare_g);
CREATE TABLE IF NOT EXISTS intake_hold (
  id INTEGER PRIMARY KEY,
  hold_key TEXT NOT NULL UNIQUE,
  site TEXT, scale_key TEXT, business_date TEXT, ticket_no TEXT,
  reason_codes TEXT NOT NULL,
  reason_text TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT '보류',
  resolved_at TEXT, resolved_note TEXT, resolved_ticket_id INTEGER REFERENCES weigh_ticket(id),
  existing_ticket_id INTEGER REFERENCES weigh_ticket(id),
  first_row_id INTEGER NOT NULL,
  last_row_id INTEGER NOT NULL,
  seen_count INTEGER NOT NULL DEFAULT 1,
  first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  gross_g INTEGER, tare_g INTEGER, deduct_g INTEGER, net_g INTEGER, diff_g INTEGER
);
CREATE TABLE IF NOT EXISTS import_row (
  id INTEGER PRIMARY KEY,
  batch_id INTEGER NOT NULL REFERENCES import_batch(id),
  row_no INTEGER NOT NULL,
  raw_json TEXT NOT NULL,
  verdict TEXT NOT NULL,
  reason_codes TEXT NOT NULL DEFAULT '',
  reason_text TEXT NOT NULL DEFAULT '',
  site TEXT, scale_key TEXT, business_date TEXT, ticket_no TEXT, plate_no TEXT,
  unit TEXT, gross_g INTEGER, tare_g INTEGER, deduct_g INTEGER, net_g INTEGER,
  ticket_id INTEGER REFERENCES weigh_ticket(id),
  hold_id INTEGER REFERENCES intake_hold(id),
  UNIQUE (batch_id, row_no)
);
CREATE INDEX IF NOT EXISTS ix_row_ticket ON import_row (ticket_id);
CREATE INDEX IF NOT EXISTS ix_row_hold ON import_row (hold_id);
CREATE TABLE IF NOT EXISTS stock_lot (
  id INTEGER PRIMARY KEY,
  lot_code TEXT NOT NULL UNIQUE,
  lot_kind TEXT NOT NULL DEFAULT '원료',
  site TEXT NOT NULL,
  item TEXT,
  received_ticket_id INTEGER NOT NULL UNIQUE REFERENCES weigh_ticket(id),
  eligibility_status TEXT NOT NULL DEFAULT '대기',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stock_movement (
  id INTEGER PRIMARY KEY,
  stock_lot_id INTEGER NOT NULL REFERENCES stock_lot(id),
  event_key TEXT NOT NULL,
  entry_no INTEGER NOT NULL,
  event_kind TEXT NOT NULL,
  delta_g INTEGER NOT NULL CHECK (delta_g <> 0),
  posted_at TEXT NOT NULL,
  reverses_id INTEGER REFERENCES stock_movement(id),
  source_record_id INTEGER NOT NULL,
  UNIQUE (event_key, stock_lot_id, entry_no)
);
CREATE TABLE IF NOT EXISTS audit_event (
  id INTEGER PRIMARY KEY,
  event_key TEXT NOT NULL UNIQUE,
  record_kind TEXT NOT NULL,
  target_record_id INTEGER NOT NULL,
  actor_subject TEXT NOT NULL,
  action_code TEXT NOT NULL,
  occurred_at TEXT NOT NULL,
  before_after TEXT NOT NULL,
  reason TEXT
);
"""


class Ledger:
    """보관함/_공장원료입고 아래의 입고 원장 하나. 운영 원장."""

    def __init__(self, store_root, name='live'):
        if name not in LEDGERS:
            raise ValueError('없는 원장입니다')
        if sqlite3 is None:
            raise RuntimeError('이 실행 묶음에 SQLite 구성요소(runtime/DLLs/_sqlite3.pyd, sqlite3.dll)가 없습니다: ' + _SQLITE_ERROR)
        self.name = name
        self.demo = False
        self.label = LEDGERS[name]['label']
        self.dir = Path(store_root) / FOLDER
        self.db_path = self.dir / LEDGERS[name]['db']
        self.files_dir = self.dir / LEDGERS[name]['files']

    def connect(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys = ON')
        conn.execute('PRAGMA synchronous = FULL')
        v = conn.execute('PRAGMA user_version').fetchone()[0]
        if v == 0:
            conn.executescript('BEGIN IMMEDIATE;' + SCHEMA + f'PRAGMA user_version = {SCHEMA_VERSION}; COMMIT;')
        elif v > SCHEMA_VERSION:
            conn.close()
            raise RuntimeError('입고 원장이 이 프로그램보다 새 버전으로 만들어졌습니다. 최신 무이로 열어 주세요.')
        return conn

# ---------------------------------------------------------------- 설정
def load_settings(store_root):
    p = Path(store_root) / FOLDER / '설정.json'
    try:
        return json.loads(p.read_text('utf-8'))
    except (OSError, ValueError):
        return {}


def save_settings(store_root, cfg):
    d = Path(store_root) / FOLDER
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f'설정.json.{os.getpid()}.tmp'
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), 'utf-8')
    os.replace(tmp, d / '설정.json')


def current_ledger_name(store_root):
    return 'live'


# ---------------------------------------------------------------- 전표 판별
def _value_of(cells, spec):
    if not spec:
        return ''
    if 'col' in spec:
        c = spec['col']
        return cells[c] if isinstance(c, int) and 0 <= c < len(cells) else ''
    return spec.get('fixed', '')


def confirmations(header, mapping):
    """저장 전에 사용자가 직접 확인해야 하는 열 맞춤. 서버가 commit에서 다시 검사한다."""
    out = []
    order = []
    for key in ('gross', 'tare'):
        spec = mapping.get(key) or {}
        if 'col' in spec and 0 <= spec['col'] < len(header) and ORDER_NAMED.match(norm_header(header[spec['col']])[0]):
            order.append(f"{header[spec['col']].strip()} → {FIELD_LABEL[key]}")
    if order:
        out.append(dict(id='ORDER', text='이 파일의 중량 열은 계근 순서 이름입니다 (' + ', '.join(order) + '). 두 번 계근한 순서만으로 총중량과 공차를 정하지 않으니, '
                        '이 맞춤이 맞는지 원전표로 확인해 주세요. 원료 입고는 실은 차가 먼저 올라가므로 보통 1차가 총중량입니다. 반대로 고른 경우 총중량이 공차보다 작은 행은 보류됩니다.'))
    if (mapping.get('ticket') or {}).get('surrogate'):
        out.append(dict(id='SURROGATE', text='이 파일에는 전표번호 열이 없습니다. 영업일 + 차량번호 + 첫 계근시각으로 전표를 구분합니다(대체키). '
                        '계근대에서 날짜를 바꾼 전표는 다른 전표로 보일 수 있어, 차량·계근시각·중량이 같은 기존 전표가 있으면 보류로 보여 드립니다. 전표번호를 함께 내보낼 수 있으면 그 열을 쓰는 편이 안전합니다.'))
    return out


def validate_mapping(header, mapping):
    problems = []
    for key in ('site', 'scale', 'date', 'ticket', 'gross', 'tare', 'unit'):
        spec = mapping.get(key) or {}
        if not ('col' in spec or str(spec.get('fixed') or '').strip() or spec.get('surrogate')):
            problems.append(f'{FIELD_LABEL[key]} 열(또는 고정값)을 골라 주세요.')
    spec = mapping.get('ticket') or {}
    if spec.get('surrogate') and not ('col' in (mapping.get('plate') or {}) and ('col' in (mapping.get('gross_at') or {}) or 'col' in (mapping.get('tare_at') or {}))):
        problems.append('전표번호 열이 없을 때는 차량과 계근시각 열이 있어야 전표를 구분할 수 있습니다.')
    cols = [(k, s['col']) for k, s in mapping.items() if isinstance(s, dict) and 'col' in s]
    for k, c in cols:
        if not isinstance(c, int) or c < 0 or c >= len(header):
            problems.append(f'{FIELD_LABEL.get(k, k)} 열 위치가 파일 범위를 벗어났습니다.')
    seen = {}
    for k, c in cols:
        if k in WEIGHT_FIELDS and c in seen:
            problems.append(f'{FIELD_LABEL[k]}와 {FIELD_LABEL[seen[c]]}에 같은 열을 골랐습니다.')
        if k in WEIGHT_FIELDS:
            seen[c] = k
    fixed_unit = (mapping.get('unit') or {}).get('fixed')
    if fixed_unit is not None and 'col' not in (mapping.get('unit') or {}) and parse_unit(fixed_unit) is None:
        problems.append('단위 고정값은 kg 또는 t 로 적어 주세요.')
    return problems


def _ticket_row(conn, key):
    return conn.execute('SELECT * FROM weigh_ticket WHERE site=? AND scale_key=? AND business_date=? AND ticket_no=?', key).fetchone()


def _source_of(conn, ticket):
    r = conn.execute('SELECT r.row_no, b.batch_no, b.file_name, b.sheet_name FROM import_row r JOIN import_batch b ON b.id = r.batch_id WHERE r.id=?',
                     (ticket['source_row_id'],)).fetchone()
    return dict(ticketId=ticket['id'], batchNo=r['batch_no'], file=r['file_name'], sheet=r['sheet_name'], row=r['row_no']) if r else dict(ticketId=ticket['id'])


def _diff_text(old, new):
    """기존 확정값과 새 값의 차이 문장. 차이 방향 = 새 값 − 기존 값."""
    parts = []
    for label, k in (('총중량', 'gross_g'), ('공차', 'tare_g'), ('감량', 'deduct_g'), ('순중량', 'net_g')):
        a, b = old[k] or 0, new[k] or 0
        if a != b:
            parts.append(f'{label} {kg_text(a)} → {kg_text(b)} kg ({"+" if b - a > 0 else "−"}{kg_text(abs(b - a))})')
    return ', '.join(parts)


def _hold_key(key, codes, vals, cells):
    base = [key[0], key[1], key[2], key[3], sorted(codes), vals.get('gross_g'), vals.get('tare_g'), vals.get('deduct_g')]
    if not (key[2] and key[3]):
        base.append([_clean(c) for c in cells])
    return hashlib.sha256(json.dumps(base, ensure_ascii=False).encode('utf-8')).hexdigest()


def analyze(conn, sheet, spec):
    """행마다 판별한다. 원장은 읽기만 한다.

    sheet = read_table()['sheets'][i],  spec = {'headerRow': n, 'mapping': {...}}
    반환 dict(rows=[...], header=[...], counts=..., totals=...)
    """
    rows = sheet['rows']
    hr = int(spec.get('headerRow') or 1)
    if hr < 1 or hr > max(len(rows), 1):
        raise ValueError('머리글 행 번호가 파일 범위를 벗어났습니다.')
    width = max((len(r) for r in rows), default=0)
    header = (list(rows[hr - 1]) if rows else []) + [''] * (width - len(rows[hr - 1]) if rows else 0)
    mapping = spec.get('mapping') or {}
    problems = validate_mapping(header, mapping)
    if problems:
        raise ValueError(' '.join(problems))
    if len(rows) - hr > MAX_PREVIEW_ROWS:
        raise ValueError(f'한 번에 {MAX_PREVIEW_ROWS:,}행까지 가져올 수 있습니다. 파일을 기간별로 나눠 주세요.')
    surrogate = bool((mapping.get('ticket') or {}).get('surrogate'))
    data_cols = [s['col'] for k, s in mapping.items() if isinstance(s, dict) and 'col' in s]
    weight_cols = [mapping[k]['col'] for k in WEIGHT_FIELDS if 'col' in (mapping.get(k) or {})]
    out, infile = [], {}

    for idx in range(hr, len(rows)):
        row_no = idx + 1
        cells = list(rows[idx]) + [''] * (width - len(rows[idx]))
        has_formula = any((row_no, c) in sheet.get('formulas', ()) for c in weight_cols)
        if not any(str(c).strip() for c in cells) and not has_formula:
            continue                                            # 완전히 빈 줄은 입력행으로 세지 않는다
        res = dict(row=row_no, cells=cells, verdict='new', codes=[], notes=[], key=None, keyKind='대체키' if surrogate else '전표번호',
                   plate=None, trip=None, unit=None, src={}, vals={}, ref=None, holdId=None, known=None, extra={})
        out.append(res)
        g = lambda k: str(_value_of(cells, mapping.get(k)) or '').strip()   # noqa: E731

        # 합계 행·내용 없는 행
        first_text = next((str(c).strip() for c in cells if str(c).strip()), '')
        ident_empty = not g('plate') and not ('col' in (mapping.get('date') or {}) and g('date')) and not ('col' in (mapping.get('ticket') or {}) and g('ticket'))
        any_weight = any(str(cells[c]).strip() for c in weight_cols)
        if TOTAL_WORDS.match(first_text.replace(' ', '')) or has_formula or (ident_empty and any_weight):
            res.update(verdict='skip', codes=['TOTAL_ROW'])
            continue
        if not any(str(cells[c]).strip() for c in data_cols):
            res.update(verdict='skip', codes=['EMPTY_ROW'])
            continue

        codes = res['codes']
        site, scale = _clean(g('site')), _clean(g('scale'))
        if not site:
            codes.append('NO_SITE')
        if not scale:
            codes.append('NO_SCALE')
        date, err = parse_date(g('date'))
        if err:
            codes.append(err)
        plate = _clean(g('plate'))
        gross_at, tare_at = norm_time(g('gross_at')), norm_time(g('tare_at'))
        if surrogate:
            first_time = min([t for t in (gross_at, tare_at) if t], default='')
            ticket = f'{plate}@{first_time}' if plate and first_time else ''
        else:
            ticket = _clean(g('ticket'))
        if not ticket:
            codes.append('NO_TICKET')
        unit = parse_unit(g('unit'))
        if unit is None:
            codes.append('BAD_UNIT')
        res.update(key=[site, scale, date or '', ticket], plate=plate or None, trip=_clean(g('trip')) or None, unit=unit,
                   src=dict(gross=g('gross'), tare=g('tare'), deduct=g('deduct'), net=g('net'), unit=g('unit'), date=g('date')),
                   extra=dict(gross_at=gross_at or None, tare_at=tare_at or None, supplier=_clean(g('supplier')) or None, origin=_clean(g('origin')) or None,
                              item=_clean(g('item')) or None, cat1=_clean(g('cat1')) or None, cat2=_clean(g('cat2')) or None,
                              work_code=_clean(g('work_code')) or None, note=_clean(g('note')) or None))
        vals = res['vals']
        if unit:
            for k in WEIGHT_FIELDS:
                v, e = parse_weight(g(k), unit)
                vals[k + '_g'] = v
                if e and e not in codes:
                    codes.append(e)
            gr, ta, de, fn = vals['gross_g'], vals['tare_g'], vals['deduct_g'], vals['net_g']
            file_net = fn
            vals['file_net_g'] = file_net
            vals['net_g'] = None
            if any(v is not None and v < 0 for v in (gr, ta, de)):
                codes.append('NEGATIVE')
            if gr is None and 'BAD_NUM' not in codes and 'PRECISION' not in codes:
                codes.append('NO_GROSS')
            elif gr == 0:
                codes.append('ZERO_GROSS')
            if ta is None and 'BAD_NUM' not in codes and 'PRECISION' not in codes:
                codes.append('NO_TARE')                      # 공차 누락: 0으로 채워 확정하지 않는다
            elif ta == 0:
                codes.append('ZERO_TARE')
            if gr is not None and ta is not None and gr >= 0 and ta >= 0:
                if gr > 0 and ta > 0 and gr <= ta:
                    codes.append('GROSS_LT_TARE')
                elif gr > ta:
                    vals['net_g'] = gr - ta                  # W02: 순중량 = 총중량 − 공차중량
                    vals['accept_g'] = vals['net_g'] - (de or 0)
                    if vals['accept_g'] <= 0:
                        codes.append('NET_NOT_POSITIVE')
                    if file_net is not None and file_net != vals['accept_g']:
                        codes.append('NET_MISMATCH')
                        res['notes'].append(f'파일 순중량 {kg_text(file_net)} kg, 계산 {kg_text(vals["accept_g"])} kg (차이 {"+" if file_net - vals["accept_g"] > 0 else "−"}{kg_text(abs(file_net - vals["accept_g"]))} kg)')
        if codes:
            res['verdict'] = 'hold'

        # 원장·같은 파일과 대조 (W01)
        key = tuple(res['key'])
        complete = all(key) and vals.get('net_g') is not None and vals.get('gross_g') is not None
        if not all(key):
            continue
        old = _ticket_row(conn, key)
        if old is not None:
            res['ref'] = _source_of(conn, old)
            if not complete:
                continue                                        # 누락 사유가 먼저다. 기존 전표는 참고로만 연결
            new = dict(gross_g=vals['gross_g'], tare_g=vals['tare_g'], deduct_g=vals.get('deduct_g'), net_g=vals['net_g'])
            if (old['gross_g'], old['tare_g'], old['deduct_g'] or 0) != (new['gross_g'], new['tare_g'], new['deduct_g'] or 0):
                res['verdict'] = 'hold'
                codes.append('CONFLICT')
                res['notes'].append(_diff_text(old, new) + ' · 원래 확정값을 유지합니다')
                res['vals']['diff_g'] = new['net_g'] - old['net_g']
            elif not codes:
                attr = [(lab, old[col], val) for lab, col, val in (('차량', 'plate_no', res['plate']), ('소재지', 'origin', res['extra']['origin']),
                                                                    ('납품업체', 'supplier', res['extra']['supplier']), ('품목', 'item', res['extra']['item']))
                        if val is not None and old[col] is not None and _clean(old[col]) != val]
                if attr:
                    res['verdict'] = 'hold'
                    codes.append('ATTR_DIFF')
                    res['notes'].append(', '.join(f'{lab} {a} → {b}' for lab, a, b in attr) + ' · 원래 전표는 그대로 둡니다')
                else:
                    res['verdict'] = 'dup'
                    codes.append('DUP_DB')
            continue
        if key in infile:
            first = infile[key]
            res['ref'] = dict(row=first['row'], sameFile=True)
            same = (first['vals'].get('gross_g'), first['vals'].get('tare_g'), first['vals'].get('deduct_g') or 0) == (vals.get('gross_g'), vals.get('tare_g'), vals.get('deduct_g') or 0)
            if same and first['verdict'] in ('new', 'dup') and not codes:
                res['verdict'] = 'dup'
                codes.append('DUP_FILE')
            elif not same and complete:
                for r2 in (first, res):
                    if 'CONFLICT_INFILE' not in r2['codes']:
                        r2['codes'].append('CONFLICT_INFILE')
                    r2['verdict'] = 'hold'
                first['notes'].append(f'{row_no}행과 값이 다릅니다')
                res['notes'].append(f'{first["row"]}행과 값이 다릅니다')
            continue
        infile[key] = res
        if complete and not codes and res['extra']['gross_at'] and res['extra']['tare_at'] and res['plate']:
            sim = conn.execute('SELECT * FROM weigh_ticket WHERE site=? AND scale_key=? AND plate_no=? AND gross_g=? AND tare_g=? AND gross_at=? AND tare_at=? LIMIT 1',
                               (key[0], key[1], res['plate'], vals['gross_g'], vals['tare_g'], res['extra']['gross_at'], res['extra']['tare_at'])).fetchone()
            if sim is not None:
                res['verdict'] = 'hold'
                codes.append('SIMILAR')
                res['ref'] = _source_of(conn, sim)
                res['notes'].append(f'기존 전표 {sim["business_date"]} {sim["ticket_no"]}')

    # 이미 같은 사유로 보류해 둔 행인지 표시
    for res in out:
        if res['verdict'] == 'hold':
            hk = _hold_key(res['key'] or ['', '', '', ''], res['codes'], res['vals'], res['cells'])
            res['holdKey'] = hk
            h = conn.execute('SELECT id, status, seen_count FROM intake_hold WHERE hold_key=?', (hk,)).fetchone()
            if h is not None:
                res['holdId'] = h['id']
                res['known'] = f'이미 보류 목록에 있는 행입니다(보류 {h["id"]}번). 새로 만들지 않고 그 보류에 연결합니다'
    return dict(header=header, rows=out, counts=_counts(out), totals=_totals(out))


def _counts(rows):
    c = dict(rows=len(rows), new=0, dup=0, hold=0, skip=0)
    for r in rows:
        c[r['verdict']] = c.get(r['verdict'], 0) + 1
    return c


def _totals(rows):
    new = [r for r in rows if r['verdict'] == 'new']
    return dict(newNetG=sum(r['vals']['net_g'] for r in new), newAcceptG=sum(r['vals']['accept_g'] for r in new))


def reason_text(res):
    parts = [REASON.get(c, c) for c in res['codes']]
    text = ' · '.join(parts)
    if res.get('notes'):
        text += ' (' + '; '.join(res['notes']) + ')'
    return text


def public_row(res):
    """화면·검토용 한 행."""
    v = res['vals']
    return dict(row=res['row'], cells=res['cells'], verdict=res['verdict'], verdictLabel=VERDICT_LABEL[res['verdict']],
                codes=res['codes'], reason=reason_text(res), key=res['key'], keyKind=res['keyKind'], plate=res['plate'], trip=res['trip'],
                unit=res['unit'], src=res['src'], grossKg=kg_text(v.get('gross_g')), tareKg=kg_text(v.get('tare_g')), deductKg=kg_text(v.get('deduct_g')),
                netKg=kg_text(v.get('net_g')), acceptKg=kg_text(v.get('accept_g')), ref=res['ref'], holdId=res['holdId'], known=res['known'])


# ---------------------------------------------------------------- 확정 (한 거래)
def _import_key(key, vals):
    return hashlib.sha256(json.dumps([list(key), vals.get('gross_g'), vals.get('tare_g'), vals.get('deduct_g')], ensure_ascii=False).encode('utf-8')).hexdigest()[:32]


def commit(ledger, file_path, file_name, table, sheet_name, spec, selected=None, ack=(), token=None, who=None):
    """미리보기와 같은 조건으로 다시 판별하고, 고른 정상 전표만 저장한다.

    selected = 저장할 원본 행 번호들 (None이면 정상 전표 전부).
    같은 token으로 다시 부르면 처음 결과를 그대로 돌려준다(확정 버튼 두 번 눌림 방지).
    """
    sheet = next((s for s in table['sheets'] if s['name'] == sheet_name), None)
    if sheet is None:
        raise ValueError('고른 시트가 파일에 없습니다.')
    token = token or uuid.uuid4().hex
    who = who or actor()
    sha = sha256_of(file_path)
    with COMMIT_LOCK:
        conn = ledger.connect()
        try:
            conn.execute('BEGIN IMMEDIATE')                     # S03: 원장 잠금 후 직렬 처리
            done = conn.execute('SELECT id FROM import_batch WHERE commit_token=?', (token,)).fetchone()
            if done is not None:
                conn.execute('ROLLBACK')
                return dict(batch_detail(conn, done['id']), already=True)
            a = analyze(conn, sheet, spec)
            need = [c['id'] for c in confirmations(a['header'], spec.get('mapping') or {})]
            missing = [c for c in need if c not in set(ack or ())]
            if missing:
                raise ValueError('저장 전에 열 맞춤 확인란에 표시해 주세요.')
            now = _now()
            f = conn.execute('SELECT * FROM evidence_file WHERE file_sha256=?', (sha,)).fetchone()
            if f is None:
                ledger.files_dir.mkdir(parents=True, exist_ok=True)
                storage = f'{sha[:16]}__{re.sub(r"[^0-9A-Za-z가-힣._ ()-]+", "_", file_name)[:120]}'
                if not (ledger.files_dir / storage).exists():
                    shutil.copy2(file_path, ledger.files_dir / storage)   # 원본 사본을 지문 이름으로 보관
                file_id = conn.execute('INSERT INTO evidence_file (doc_type, file_sha256, file_name, byte_size, storage_key, first_seen_at) VALUES (?,?,?,?,?,?)',
                                       ('계근표', sha, file_name, Path(file_path).stat().st_size, f'{LEDGERS[ledger.name]["files"]}/{storage}', now)).lastrowid
            else:
                file_id = f['id']
            batch_no = (conn.execute('SELECT COALESCE(MAX(batch_no), 0) FROM import_batch').fetchone()[0]) + 1
            pick = None if selected is None else {int(x) for x in selected}
            rows = a['rows']
            for r in rows:
                if r['verdict'] == 'new' and pick is not None and r['row'] not in pick:
                    r['verdict'] = 'unselected'
            n = dict(rows=len(rows), new=0, dup=0, hold=0, skip=0, unselected=0)
            for r in rows:
                n[r['verdict']] += 1
            new_net = sum(r['vals']['net_g'] for r in rows if r['verdict'] == 'new')
            batch_id = conn.execute(
                'INSERT INTO import_batch (batch_no, commit_token, file_id, file_name, sheet_name, header_row, encoding, header_json, mapping_json, committed_at, actor,'
                ' n_rows, n_new, n_dup, n_hold, n_skip, n_unselected, new_net_g) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (batch_no, token, file_id, file_name, sheet['name'], int(spec.get('headerRow') or 1), table.get('encoding'), json.dumps(a['header'], ensure_ascii=False),
                 json.dumps(spec.get('mapping') or {}, ensure_ascii=False), now, who, n['rows'], n['new'], n['dup'], n['hold'], n['skip'], n['unselected'], new_net)).lastrowid
            for r in rows:
                key, v, x = r['key'] or [None, None, None, None], r['vals'], r['extra']
                text = reason_text(r)
                row_id = conn.execute(
                    'INSERT INTO import_row (batch_id, row_no, raw_json, verdict, reason_codes, reason_text, site, scale_key, business_date, ticket_no, plate_no, unit,'
                    ' gross_g, tare_g, deduct_g, net_g) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (batch_id, r['row'], json.dumps(r['cells'], ensure_ascii=False), r['verdict'], ','.join(r['codes']), text, key[0] or None, key[1] or None,
                     key[2] or None, key[3] or None, r['plate'], r['unit'], v.get('gross_g'), v.get('tare_g'), v.get('deduct_g'), v.get('net_g'))).lastrowid
                if r['verdict'] == 'new':
                    tid = conn.execute(
                        'INSERT INTO weigh_ticket (site, scale_key, business_date, ticket_no, key_kind, plate_no, trip, gross_g, tare_g, deduct_g, net_g, accept_g, gross_at, tare_at,'
                        ' src_unit, src_gross, src_tare, src_deduct, src_net, supplier, origin, item, cat1, cat2, work_code, note, import_key, source_file_id, source_row_id,'
                        ' confirmed_at, confirmed_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                        (key[0], key[1], key[2], key[3], r['keyKind'], r['plate'], r['trip'], v['gross_g'], v['tare_g'], v.get('deduct_g'), v['net_g'], v['accept_g'],
                         x['gross_at'], x['tare_at'], r['unit'], r['src']['gross'], r['src']['tare'], r['src']['deduct'] or None, r['src']['net'] or None,
                         x['supplier'], x['origin'], x['item'], x['cat1'], x['cat2'], x['work_code'], x['note'], _import_key(key, v), file_id, row_id, now, who)).lastrowid
                    lot_id = conn.execute('INSERT INTO stock_lot (lot_code, site, item, received_ticket_id, created_at) VALUES (?,?,?,?,?)',
                                          (f'RM-{tid:06d}', key[0], x['item'], tid, now)).lastrowid
                    conn.execute('INSERT INTO stock_movement (stock_lot_id, event_key, entry_no, event_kind, delta_g, posted_at, source_record_id) VALUES (?,?,?,?,?,?,?)',
                                 (lot_id, f'IN:{tid}', 1, '입고', v['net_g'], now, tid))   # S01: 재고 = 전기 합계. 전표마다 한 번만 전기
                    conn.execute('UPDATE import_row SET ticket_id=? WHERE id=?', (tid, row_id))
                    for h in conn.execute("SELECT id FROM intake_hold WHERE status='보류' AND site=? AND scale_key=? AND business_date=? AND ticket_no=? AND existing_ticket_id IS NULL",
                                          (key[0], key[1], key[2], key[3])).fetchall():
                        conn.execute("UPDATE intake_hold SET status='해소', resolved_at=?, resolved_note=?, resolved_ticket_id=? WHERE id=?",
                                     (now, f'{batch_no}회차 {r["row"]}행에서 완전한 전표가 확정되었습니다', tid, h['id']))
                elif r['verdict'] == 'dup' and r['ref'] and r['ref'].get('ticketId'):
                    conn.execute('UPDATE import_row SET ticket_id=? WHERE id=?', (r['ref']['ticketId'], row_id))
                elif r['verdict'] == 'hold':
                    existing = (r['ref'] or {}).get('ticketId')
                    h = conn.execute('SELECT id FROM intake_hold WHERE hold_key=?', (r['holdKey'],)).fetchone()
                    if h is None:
                        hid = conn.execute(
                            'INSERT INTO intake_hold (hold_key, site, scale_key, business_date, ticket_no, reason_codes, reason_text, existing_ticket_id, first_row_id, last_row_id,'
                            ' first_seen_at, last_seen_at, gross_g, tare_g, deduct_g, net_g, diff_g) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (r['holdKey'], key[0] or None, key[1] or None, key[2] or None, key[3] or None, ','.join(r['codes']), text,
                             existing, row_id, row_id, now, now, v.get('gross_g'), v.get('tare_g'), v.get('deduct_g'), v.get('net_g'), v.get('diff_g'))).lastrowid
                    else:
                        hid = h['id']
                        conn.execute('UPDATE intake_hold SET seen_count = seen_count + 1, last_seen_at=?, last_row_id=? WHERE id=?', (now, row_id, hid))
                        conn.execute('UPDATE import_row SET reason_text=? WHERE id=?', (text + f' · 기존 보류 {hid}번에 연결', row_id))
                    conn.execute('UPDATE import_row SET hold_id=?, ticket_id=? WHERE id=?', (hid, existing, row_id))
            conn.execute('INSERT INTO audit_event (event_key, record_kind, target_record_id, actor_subject, action_code, occurred_at, before_after) VALUES (?,?,?,?,?,?,?)',
                         (f'intake-commit:{token}', 'import_batch', batch_id, who, '원재료 입고 가져오기 확정', now,
                          json.dumps(dict(파일지문=sha, 입력행=n['rows'], 반영=n['new'], 중복=n['dup'], 보류=n['hold'], 제외=n['skip'], 선택안함=n['unselected'], 반영순중량kg=kg_text(new_net), 반영순중량g=new_net), ensure_ascii=False)))
            conn.execute('COMMIT')
            return dict(batch_detail(conn, batch_id), already=False)
        except Exception:
            if conn.in_transaction:
                conn.execute('ROLLBACK')                        # 실패한 거래는 전부 취소
            raise
        finally:
            conn.close()


# ---------------------------------------------------------------- 조회
def summary(conn):
    t = conn.execute("SELECT COUNT(*) n, COALESCE(SUM(net_g), 0) net, COALESCE(SUM(accept_g), 0) acc FROM weigh_ticket WHERE status='확정'").fetchone()
    stock = conn.execute('SELECT COALESCE(SUM(delta_g), 0) FROM stock_movement').fetchone()[0]
    moves = conn.execute('SELECT COUNT(*) FROM stock_movement').fetchone()[0]
    holds = conn.execute("SELECT COUNT(*) FROM intake_hold WHERE status='보류'").fetchone()[0]
    b = conn.execute('SELECT COUNT(*) n, COALESCE(SUM(n_rows), 0) r FROM import_batch').fetchone()
    return dict(tickets=t['n'], netKg=kg_text(t['net']), netT=t_text(t['net']), netG=t['net'], acceptKg=kg_text(t['acc']), acceptG=t['acc'],
                stockKg=kg_text(stock), stockG=stock, stockMoves=moves, openHolds=holds, batches=b['n'], loggedRows=b['r'])


def _ticket_public(r):
    return dict(id=r['id'], site=r['site'], scale=r['scale_key'], date=r['business_date'], ticketNo=r['ticket_no'], keyKind=r['key_kind'], plate=r['plate_no'], trip=r['trip'],
                grossKg=kg_text(r['gross_g']), tareKg=kg_text(r['tare_g']), deductKg=kg_text(r['deduct_g']), netKg=kg_text(r['net_g']), acceptKg=kg_text(r['accept_g']),
                netG=r['net_g'], acceptG=r['accept_g'], unit=r['src_unit'], srcGross=r['src_gross'], srcTare=r['src_tare'], srcDeduct=r['src_deduct'], srcNet=r['src_net'],
                grossAt=r['gross_at'], tareAt=r['tare_at'], supplier=r['supplier'], origin=r['origin'], item=r['item'], cat1=r['cat1'], cat2=r['cat2'],
                workCode=r['work_code'], note=r['note'], status=r['status'], confirmedAt=r['confirmed_at'], confirmedBy=r['confirmed_by'], method=r['source_method'])


def tickets(conn, q=None, date_from=None, date_to=None, limit=2000):
    sql, args = "SELECT t.*, b.batch_no, b.file_name, r.row_no FROM weigh_ticket t JOIN import_row r ON r.id = t.source_row_id JOIN import_batch b ON b.id = r.batch_id WHERE 1=1", []
    if date_from:
        sql += ' AND t.business_date >= ?'
        args.append(date_from)
    if date_to:
        sql += ' AND t.business_date <= ?'
        args.append(date_to)
    if q:
        sql += " AND (t.ticket_no LIKE ? OR t.plate_no LIKE ? OR t.supplier LIKE ? OR t.origin LIKE ? OR t.scale_key LIKE ?)"
        args += ['%' + q + '%'] * 5
    sql += ' ORDER BY t.business_date, t.scale_key, t.ticket_no LIMIT ?'
    args.append(int(limit))
    return [dict(_ticket_public(r), batchNo=r['batch_no'], file=r['file_name'], row=r['row_no']) for r in conn.execute(sql, args).fetchall()]


def _row_public(conn, row_id):
    r = conn.execute('SELECT r.*, b.batch_no, b.file_name, b.sheet_name, b.header_json, b.committed_at, b.encoding, f.file_sha256, f.storage_key '
                     'FROM import_row r JOIN import_batch b ON b.id = r.batch_id JOIN evidence_file f ON f.id = b.file_id WHERE r.id=?', (row_id,)).fetchone()
    if r is None:
        return None
    return dict(batchNo=r['batch_no'], file=r['file_name'], sheet=r['sheet_name'], row=r['row_no'], sha256=r['file_sha256'], stored=r['storage_key'], at=r['committed_at'],
                header=json.loads(r['header_json']), cells=json.loads(r['raw_json']), verdict=r['verdict'], verdictLabel=VERDICT_LABEL.get(r['verdict'], r['verdict']),
                reason=r['reason_text'], grossKg=kg_text(r['gross_g']), tareKg=kg_text(r['tare_g']), deductKg=kg_text(r['deduct_g']), netKg=kg_text(r['net_g']), unit=r['unit'])


def _appearances(conn, where, arg):
    rs = conn.execute(f'SELECT r.id FROM import_row r JOIN import_batch b ON b.id = r.batch_id WHERE {where} ORDER BY b.batch_no, r.row_no', (arg,)).fetchall()
    return [_row_public(conn, x['id']) for x in rs]


def ticket_detail(conn, tid):
    r = conn.execute('SELECT * FROM weigh_ticket WHERE id=?', (int(tid),)).fetchone()
    if r is None:
        raise ValueError('없는 전표입니다')
    lot = conn.execute('SELECT * FROM stock_lot WHERE received_ticket_id=?', (r['id'],)).fetchone()
    moves = conn.execute('SELECT * FROM stock_movement WHERE stock_lot_id=? ORDER BY id', (lot['id'],)).fetchall() if lot else []
    holds_ = conn.execute('SELECT id FROM intake_hold WHERE existing_ticket_id=? OR resolved_ticket_id=? ORDER BY id', (r['id'], r['id'])).fetchall()
    return dict(ticket=_ticket_public(r), source=_row_public(conn, r['source_row_id']), seen=_appearances(conn, 'r.ticket_id = ?', r['id']),
                lot=dict(code=lot['lot_code'], status=lot['eligibility_status']) if lot else None,
                moves=[dict(kind=m['event_kind'], deltaKg=kg_text(m['delta_g']), at=m['posted_at'], eventKey=m['event_key']) for m in moves],
                holds=[hold_detail(conn, h['id'], brief=True) for h in holds_])


def _hold_public(h):
    return dict(id=h['id'], site=h['site'], scale=h['scale_key'], date=h['business_date'], ticketNo=h['ticket_no'], codes=h['reason_codes'].split(','), reason=h['reason_text'],
                status=h['status'], resolvedAt=h['resolved_at'], resolvedNote=h['resolved_note'], seen=h['seen_count'], firstSeen=h['first_seen_at'], lastSeen=h['last_seen_at'],
                grossKg=kg_text(h['gross_g']), tareKg=kg_text(h['tare_g']), deductKg=kg_text(h['deduct_g']), netKg=kg_text(h['net_g']),
                diffKg=None if h['diff_g'] is None else ('+' if h['diff_g'] > 0 else '−' if h['diff_g'] < 0 else '') + kg_text(abs(h['diff_g'])), existingTicketId=h['existing_ticket_id'])


def holds(conn, status=None):
    sql = 'SELECT h.*, b.batch_no, b.file_name, r.row_no FROM intake_hold h JOIN import_row r ON r.id = h.first_row_id JOIN import_batch b ON b.id = r.batch_id'
    args = []
    if status:
        sql += ' WHERE h.status = ?'
        args.append(status)
    sql += ' ORDER BY h.id'
    return [dict(_hold_public(h), batchNo=h['batch_no'], file=h['file_name'], row=h['row_no']) for h in conn.execute(sql, args).fetchall()]


def hold_detail(conn, hid, brief=False):
    h = conn.execute('SELECT * FROM intake_hold WHERE id=?', (int(hid),)).fetchone()
    if h is None:
        raise ValueError('없는 보류입니다')
    out = _hold_public(h)
    if brief:
        return out
    out['rows'] = _appearances(conn, 'r.hold_id = ?', h['id'])
    if h['existing_ticket_id']:
        t = conn.execute('SELECT * FROM weigh_ticket WHERE id=?', (h['existing_ticket_id'],)).fetchone()
        out['existing'] = dict(ticket=_ticket_public(t), source=_row_public(conn, t['source_row_id']))
    return out


def batches(conn):
    rs = conn.execute('SELECT b.*, f.file_sha256 FROM import_batch b JOIN evidence_file f ON f.id = b.file_id ORDER BY b.batch_no DESC').fetchall()
    return [_batch_public(b) for b in rs]


def _batch_public(b):
    return dict(id=b['id'], batchNo=b['batch_no'], file=b['file_name'], sheet=b['sheet_name'], headerRow=b['header_row'], encoding=b['encoding'], sha256=b['file_sha256'],
                at=b['committed_at'], actor=b['actor'], rows=b['n_rows'], new=b['n_new'], dup=b['n_dup'], hold=b['n_hold'], skip=b['n_skip'], unselected=b['n_unselected'],
                newNetKg=kg_text(b['new_net_g']), newNetG=b['new_net_g'])


def batch_detail(conn, bid):
    b = conn.execute('SELECT b.*, f.file_sha256 FROM import_batch b JOIN evidence_file f ON f.id = b.file_id WHERE b.id=?', (int(bid),)).fetchone()
    if b is None:
        raise ValueError('없는 가져오기 기록입니다')
    rows = conn.execute('SELECT * FROM import_row WHERE batch_id=? ORDER BY row_no', (b['id'],)).fetchall()
    return dict(batch=_batch_public(b), header=json.loads(b['header_json']), mapping=json.loads(b['mapping_json']),
                rows=[dict(row=r['row_no'], cells=json.loads(r['raw_json']), verdict=r['verdict'], verdictLabel=VERDICT_LABEL.get(r['verdict'], r['verdict']), reason=r['reason_text'],
                           key=[r['site'], r['scale_key'], r['business_date'], r['ticket_no']], plate=r['plate_no'], unit=r['unit'], grossKg=kg_text(r['gross_g']),
                           tareKg=kg_text(r['tare_g']), deductKg=kg_text(r['deduct_g']), netKg=kg_text(r['net_g']),
                           acceptKg=kg_text(None if r['net_g'] is None else r['net_g'] - (r['deduct_g'] or 0)), ticketId=r['ticket_id'], holdId=r['hold_id']) for r in rows],
                summary=summary(conn))


def seen_before(conn, sha):
    rs = conn.execute('SELECT b.batch_no, b.committed_at, b.file_name FROM import_batch b JOIN evidence_file f ON f.id = b.file_id WHERE f.file_sha256=? ORDER BY b.batch_no', (sha,)).fetchall()
    return [dict(batchNo=r['batch_no'], at=r['committed_at'], file=r['file_name']) for r in rs]


def remember_profile(store_root, header, mapping, ack):
    """같은 머리글의 파일을 다음에 올리면 이번 열 맞춤을 먼저 보여 준다."""
    cfg = load_settings(store_root)
    prof = {}
    for k, s in (mapping or {}).items():
        if 'col' in s and 0 <= s['col'] < len(header):
            prof[k] = dict(header=header[s['col']])
        elif 'fixed' in s:
            prof[k] = dict(fixed=s['fixed'])
        elif s.get('surrogate'):
            prof[k] = dict(surrogate=True)
    cfg.setdefault('profiles', {})[header_signature(header)] = dict(mapping=prof, ack=sorted(set(ack or ())), savedAt=_now())
    save_settings(store_root, cfg)


# ---------------------------------------------------------------- 엑셀로 내보내기
def export_xlsx(conn, ledger, out_path):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    head_fill, head_font = PatternFill('solid', fgColor='EFE9DA'), Font(bold=True, color='352E29')
    mark = ''

    def sheet(ws, title, headers, rows, right=()):
        ws.title = title
        ws.append([f'{mark}에코에너지원 남원공장 · 원재료 입고 · {title} · {_now()} 기준'])
        ws['A1'].font = Font(bold=True, size=12, color='352E29')
        ws.append(headers)
        for c in ws[2]:
            c.fill, c.font, c.alignment = head_fill, head_font, Alignment(horizontal='center')
        for r in rows:
            ws.append(r)
        for i, h in enumerate(headers, 1):
            col = ws.cell(row=2, column=i).column_letter
            ws.column_dimensions[col].width = max(10, min(48, max(len(str(x[i - 1] if x[i - 1] is not None else '')) for x in [headers] + rows) * 1.6 + 2))
            if h in right or h.endswith('(kg)'):
                ws.column_dimensions[col].width=max(ws.column_dimensions[col].width,15)
                for cell in ws[col][2:]:
                    cell.alignment, cell.number_format = Alignment(horizontal='right',shrink_to_fit=True), '#,##0.00'
        ws.freeze_panes = 'A3'
        ws.auto_filter.ref = f'A2:{col}{ws.max_row}'
        ws.print_title_rows = '1:2'
        ws.print_area = ws.dimensions
        ws.page_setup.orientation='landscape'
        ws.page_setup.paperSize=ws.PAPERSIZE_A3

    num = lambda g: None if g is None else float(Decimal(g) / 1000)   # noqa: E731
    ts = conn.execute('SELECT t.*, b.batch_no, b.file_name, r.row_no FROM weigh_ticket t JOIN import_row r ON r.id=t.source_row_id JOIN import_batch b ON b.id=r.batch_id '
                      'ORDER BY t.business_date, t.scale_key, t.ticket_no').fetchall()
    cols = ['사업장', '계근대', '영업일', '전표번호', '키 종류', '차량', '회차', '총중량(kg)', '공차중량(kg)', '감량(kg)', '순중량(kg)', '실중량(kg)', '원 단위', '원 총중량', '원 공차',
            '납품업체', '소재지', '품목', '가져온 회차', '원본 파일', '원본 행', '확정 시각']
    sheet(wb.active, '확정 전표', cols,
          [[t['site'], t['scale_key'], t['business_date'], t['ticket_no'], t['key_kind'], t['plate_no'], t['trip'], num(t['gross_g']), num(t['tare_g']), num(t['deduct_g']), num(t['net_g']),
            num(t['accept_g']), t['src_unit'], t['src_gross'], t['src_tare'], t['supplier'], t['origin'], t['item'], t['batch_no'], t['file_name'], t['row_no'], t['confirmed_at']] for t in ts]
          + [[None] * 3 + [f'합계 {len(ts)}건'] + [None] * 6 + [num(sum(t['net_g'] for t in ts)), num(sum(t['accept_g'] for t in ts))] + [None] * 10],
          right=('총중량(kg)', '공차중량(kg)', '감량(kg)', '순중량(kg)', '실중량(kg)'))
    hs = holds(conn)
    # 화면용 kg 문자열을 숫자로 역변환하지 않고 원장 g 값으로 내보낸다.
    weights={r['id']:[num(r[k]) for k in ('gross_g','tare_g','net_g','diff_g')]
             for r in conn.execute('SELECT id,gross_g,tare_g,net_g,diff_g FROM intake_hold')}
    sheet(wb.create_sheet(), '보류', ['보류 번호', '상태', '사업장', '계근대', '영업일', '전표번호', '사유', '총중량(kg)', '공차중량(kg)', '순중량(kg)', '기존 대비 차이(kg)', '처음 본 회차', '원본 파일', '원본 행', '본 횟수', '해소 내용'],
          [[h['id'], h['status'], h['site'], h['scale'], h['date'], h['ticketNo'], h['reason'], *weights[h['id']], h['batchNo'], h['file'], h['row'], h['seen'], h['resolvedNote']] for h in hs])
    bs = batches(conn)
    sheet(wb.create_sheet(), '가져오기 기록', ['회차', '확정 시각', '파일', '시트', '파일 지문(SHA-256)', '입력행', '반영', '중복', '보류', '제외', '선택 안 함', '반영 순중량(kg)', '처리자'],
          [[b['batchNo'], b['at'], b['file'], b['sheet'], b['sha256'], b['rows'], b['new'], b['dup'], b['hold'], b['skip'], b['unselected'], num(b['newNetG']), b['actor']] for b in reversed(bs)],
          right=('반영 순중량(kg)',))
    wb.save(out_path)
    return out_path
