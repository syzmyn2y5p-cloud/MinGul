"""운영 원장: 증명서 배분·잔량, 제품 생산·출고·품질, 계약·수금.

공장원료 입고 원장(intake)과 같은 SQLite 파일에 표를 더한다. 그래서 입고 전표와 증명 배분, 원료 재고와 생산 투입이
한 거래(트랜잭션) 안에서 맞물린다.

규칙
- 중량은 g 정수, 금액은 원 정수로 보관한다(소수 오차 없음).
- 지우지 않는다. 잘못 넣은 기록은 '취소'로 표시하고 사유와 시각을 남긴다.
- 넘치는 배분·투입·출고는 받지 않는다(잔량을 넘으면 거부). 동시에 들어온 요청은 원장 잠금으로 한 건씩 처리한다.
- 증명서 한 장의 배분 합계 ≤ 증명 수량, 전표 한 건의 연결 합계 ≤ 전표 입고량.
"""
import json
import re
import time
from decimal import Decimal, InvalidOperation

SCHEMA = """
CREATE TABLE IF NOT EXISTS ops_meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS biomass_cert (
  id INTEGER PRIMARY KEY,
  cert_no TEXT NOT NULL UNIQUE,
  issue_date TEXT, period_start TEXT, period_end TEXT,
  site TEXT, collector TEXT, applicant TEXT,
  qty_g INTEGER NOT NULL CHECK (qty_g > 0),
  note TEXT, source TEXT,
  created_at TEXT NOT NULL, created_by TEXT NOT NULL,
  voided_at TEXT, void_reason TEXT
);
CREATE TABLE IF NOT EXISTS cert_alloc (
  id INTEGER PRIMARY KEY,
  cert_id INTEGER NOT NULL REFERENCES biomass_cert(id),
  ticket_id INTEGER NOT NULL REFERENCES weigh_ticket(id),
  qty_g INTEGER NOT NULL CHECK (qty_g > 0),
  request_key TEXT UNIQUE,
  note TEXT,
  allocated_at TEXT NOT NULL, actor TEXT NOT NULL,
  reversed_at TEXT, reversed_by TEXT, reverse_reason TEXT
);
CREATE INDEX IF NOT EXISTS ix_alloc_cert ON cert_alloc (cert_id);
CREATE INDEX IF NOT EXISTS ix_alloc_ticket ON cert_alloc (ticket_id);
CREATE TABLE IF NOT EXISTS prod_lot (
  id INTEGER PRIMARY KEY,
  lot_code TEXT NOT NULL UNIQUE,
  prod_date TEXT NOT NULL,
  line TEXT, product TEXT NOT NULL DEFAULT '목재펠릿',
  output_g INTEGER NOT NULL CHECK (output_g > 0),
  input_g INTEGER NOT NULL DEFAULT 0 CHECK (input_g >= 0),
  note TEXT,
  created_at TEXT NOT NULL, created_by TEXT NOT NULL,
  voided_at TEXT, void_reason TEXT
);
CREATE TABLE IF NOT EXISTS prod_input (
  id INTEGER PRIMARY KEY,
  prod_lot_id INTEGER NOT NULL REFERENCES prod_lot(id),
  stock_lot_id INTEGER NOT NULL REFERENCES stock_lot(id),
  qty_g INTEGER NOT NULL CHECK (qty_g > 0),
  movement_id INTEGER REFERENCES stock_movement(id)
);
CREATE INDEX IF NOT EXISTS ix_pin_lot ON prod_input (prod_lot_id);
CREATE INDEX IF NOT EXISTS ix_pin_stock ON prod_input (stock_lot_id);
CREATE TABLE IF NOT EXISTS customer_contract (
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL UNIQUE,
  customer TEXT NOT NULL, contractor TEXT, item TEXT, destination TEXT,
  qty_g INTEGER CHECK (qty_g IS NULL OR qty_g >= 0),
  unit_price INTEGER, amount INTEGER,
  start_date TEXT, end_date TEXT,
  status TEXT NOT NULL DEFAULT '진행', note TEXT,
  created_at TEXT NOT NULL, created_by TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS shipment (
  id INTEGER PRIMARY KEY,
  ship_no TEXT NOT NULL UNIQUE,
  ship_date TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT '차량',
  contract_id INTEGER REFERENCES customer_contract(id),
  customer TEXT, destination TEXT, plate_no TEXT, carrier TEXT,
  net_g INTEGER NOT NULL CHECK (net_g > 0),
  arrive_g INTEGER CHECK (arrive_g IS NULL OR arrive_g > 0), arrive_date TEXT,
  note TEXT,
  created_at TEXT NOT NULL, created_by TEXT NOT NULL,
  voided_at TEXT, void_reason TEXT,
  product TEXT
);
CREATE INDEX IF NOT EXISTS ix_ship_contract ON shipment (contract_id);
CREATE TABLE IF NOT EXISTS ship_lot (
  id INTEGER PRIMARY KEY,
  shipment_id INTEGER NOT NULL REFERENCES shipment(id),
  prod_lot_id INTEGER NOT NULL REFERENCES prod_lot(id),
  qty_g INTEGER NOT NULL CHECK (qty_g > 0)
);
CREATE INDEX IF NOT EXISTS ix_slot_ship ON ship_lot (shipment_id);
CREATE INDEX IF NOT EXISTS ix_slot_lot ON ship_lot (prod_lot_id);
CREATE TABLE IF NOT EXISTS quality_test (
  id INTEGER PRIMARY KEY,
  test_date TEXT NOT NULL,
  target_kind TEXT NOT NULL, target_id INTEGER, target_label TEXT,
  lab TEXT, report_no TEXT,
  moisture REAL, ash REAL, lhv REAL, fines REAL, durability REAL, bulk REAL, chlorine REAL, sulfur REAL, nitrogen REAL,
  note TEXT,
  created_at TEXT NOT NULL, created_by TEXT NOT NULL,
  voided_at TEXT, void_reason TEXT
);
CREATE TABLE IF NOT EXISTS billing (
  id INTEGER PRIMARY KEY,
  contract_id INTEGER NOT NULL REFERENCES customer_contract(id),
  bill_month TEXT NOT NULL, bill_date TEXT,
  qty_g INTEGER,
  supply_amount INTEGER NOT NULL CHECK (supply_amount >= 0),
  vat INTEGER NOT NULL DEFAULT 0, offset_amount INTEGER NOT NULL DEFAULT 0,
  invoice_no TEXT,
  doc_report INTEGER NOT NULL DEFAULT 0, doc_cert INTEGER NOT NULL DEFAULT 0, doc_statement INTEGER NOT NULL DEFAULT 0,
  note TEXT,
  created_at TEXT NOT NULL, created_by TEXT NOT NULL,
  voided_at TEXT, void_reason TEXT
);
CREATE TABLE IF NOT EXISTS receipt (
  id INTEGER PRIMARY KEY,
  contract_id INTEGER NOT NULL REFERENCES customer_contract(id),
  billing_id INTEGER REFERENCES billing(id),
  recv_date TEXT NOT NULL,
  amount INTEGER NOT NULL CHECK (amount > 0),
  note TEXT,
  created_at TEXT NOT NULL, created_by TEXT NOT NULL,
  voided_at TEXT, void_reason TEXT,
  kind TEXT NOT NULL DEFAULT '입금'
);
"""
OPS_VERSION = 2          # 2 (무이 1.6): 출고에 제품(product), 수금에 구분(kind: 입금/선금)
PRODUCTS = ('목재칩', '목재펠릿')      # 남원공장 제품


def product_of(value, required=False, default=None):
    """제품 이름을 목재칩·목재펠릿 가운데 하나로 맞춘다(‘펠릿’, ‘우드칩’처럼 적어도 알아본다)."""
    t = re.sub(r'\s+', '', str(value or ''))
    if not t:
        if required:
            raise ValueError('제품(목재칩·목재펠릿)을 고르세요.')
        return default
    if '펠릿' in t or '펠렛' in t or 'pellet' in t.lower():
        return '목재펠릿'
    if '칩' in t or 'chip' in t.lower():
        return '목재칩'
    raise ValueError(f'제품 ‘{value}’은(는) 목재칩·목재펠릿 가운데 하나로 적어 주세요.')
QUALITY_ITEMS = [   # key, 이름, 단위, 기준 키, 방향
    ('moisture', '수분', '%', 'moistureMax', 'max'), ('ash', '회분', '%', 'ashMax', 'max'), ('lhv', '저위발열량', 'kcal/kg', 'lhvMin', 'min'),
    ('fines', '미세분', '%', 'finesMax', 'max'), ('durability', '내구성', '%', 'durabilityMin', 'min'), ('bulk', '겉보기밀도', 'kg/㎥', 'bulkMin', 'min'),
    ('chlorine', '염소', '%', 'chlorineMax', 'max'), ('sulfur', '황', '%', 'sulfurMax', 'max'), ('nitrogen', '질소', '%', 'nitrogenMax', 'max'),
]
TARGET_KINDS = ('생산로트', '출하', '계약 월 성적서', '원료')      # '출하'는 저장값(화면에는 ‘출고’로 보인다)


# ---------------------------------------------------------------- 공통
def now():
    return time.strftime('%Y-%m-%d %H:%M:%S')


# 이전 청구에는 차수와 대상 기간을 추정해 넣지 않는다. 신규 청구는 등록 당시의 방식을 보존한다.
BILLING_SCHEMA = """
CREATE TABLE IF NOT EXISTS billing_preference (
  contract_id INTEGER PRIMARY KEY REFERENCES customer_contract(id),
  mode TEXT NOT NULL CHECK(mode IN ('자동', '기성', '일반'))
);
CREATE TABLE IF NOT EXISTS billing_detail (
  billing_id INTEGER PRIMARY KEY REFERENCES billing(id),
  mode TEXT NOT NULL CHECK(mode IN ('기성', '일반')),
  stage_no INTEGER CHECK(stage_no > 0),
  period_start TEXT, period_end TEXT, due_date TEXT, unit_price INTEGER,
  doc_progress INTEGER NOT NULL, doc_invoice INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_billing_contract ON billing(contract_id);
CREATE INDEX IF NOT EXISTS ix_receipt_contract ON receipt(contract_id);
CREATE INDEX IF NOT EXISTS ix_receipt_billing ON receipt(billing_id);
"""


def ensure(conn):
    """운영 표가 없으면 만든다(입고 원장 파일 안에)."""
    row = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='ops_meta'").fetchone()
    if row is None:
        conn.executescript('BEGIN IMMEDIATE;' + SCHEMA + BILLING_SCHEMA +
                           f"INSERT OR IGNORE INTO ops_meta (k, v) VALUES ('version', '{OPS_VERSION}'); COMMIT;")
    _migrate(conn)
    return conn


def _migrate(conn):
    """기존 1.5·1.6 원장과 호환되는 추가 표와 칸만 만든다."""
    def version():
        row = conn.execute("SELECT v FROM ops_meta WHERE k='version'").fetchone()
        if row and int(row[0]) > OPS_VERSION:
            raise RuntimeError('운영 자료가 이 프로그램보다 새 버전으로 만들어졌습니다. 최신 무이로 열어 주세요.')
        return int(row[0]) if row else 0

    def missing_columns():
        columns = lambda table: {r[1] for r in conn.execute(f'PRAGMA table_info({table})')}
        return 'product' not in columns('shipment'), 'kind' not in columns('receipt')

    if version() == OPS_VERSION and not any(missing_columns()) and _one(conn, "SELECT 1 FROM sqlite_master WHERE type='table' AND name='billing_detail'"):
        return
    with _Tx(conn):
        # 첫 접속이 겹쳐도 이미 추가된 칸을 다시 만들지 않는다.
        version()
        needs_product, needs_kind = missing_columns()
        if needs_product:
            conn.execute("ALTER TABLE shipment ADD COLUMN product TEXT")
        if needs_kind:
            conn.execute("ALTER TABLE receipt ADD COLUMN kind TEXT NOT NULL DEFAULT '입금'")
        for statement in BILLING_SCHEMA.split(';'):
            if statement.strip():
                conn.execute(statement)
        conn.execute("INSERT OR REPLACE INTO ops_meta (k, v) VALUES ('version', ?)", (str(OPS_VERSION),))


def g_of(value, unit='t', what='수량', allow_zero=False, required=True):
    """화면에서 받은 톤(또는 kg) 값을 g 정수로. 1g보다 작은 자리는 받지 않는다."""
    if value is None or str(value).strip() == '':
        if required:
            raise ValueError(f'{what}을(를) 적어 주세요.')
        return None
    try:
        d = Decimal(str(value).replace(',', '').strip())
    except InvalidOperation:
        raise ValueError(f'{what}은(는) 숫자로 적어 주세요: {value}')
    g = d * (Decimal(1000000) if unit == 't' else Decimal(1000))
    if g != g.to_integral_value():
        raise ValueError(f'{what}은(는) g 단위보다 작게 적을 수 없습니다: {value}')
    g = int(g)
    if g < 0 or (g == 0 and not allow_zero):
        raise ValueError(f'{what}은(는) 0보다 커야 합니다.')
    return g


def won_of(value, what='금액', required=True, allow_negative=False):
    if value is None or str(value).strip() == '':
        if required:
            raise ValueError(f'{what}을(를) 적어 주세요.')
        return None
    try:
        d = Decimal(str(value).replace(',', '').replace('원', '').strip())
    except InvalidOperation:
        raise ValueError(f'{what}은(는) 숫자로 적어 주세요: {value}')
    if d != d.to_integral_value():
        raise ValueError(f'{what}은(는) 원 단위 정수로 적어 주세요: {value}')
    if d < 0 and not allow_negative:
        raise ValueError(f'{what}은(는) 0 이상이어야 합니다.')
    return int(d)


def date_of(value, what='날짜', required=True):
    s = str(value or '').strip()
    if not s:
        if required:
            raise ValueError(f'{what}을(를) 적어 주세요.')
        return None
    m = re.fullmatch(r'(\d{4})[-./]\s*(\d{1,2})[-./]\s*(\d{1,2})\.?', s)
    if not m:
        raise ValueError(f'{what}은(는) 2026-12-07처럼 적어 주세요: {value}')
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        time.strptime(f'{y:04d}-{mo:02d}-{d:02d}', '%Y-%m-%d')
    except ValueError:
        raise ValueError(f'없는 날짜입니다: {value}')
    return f'{y:04d}-{mo:02d}-{d:02d}'


def month_of(value, what='청구 월'):
    m = re.fullmatch(r'(\d{4})[-./]\s*(\d{1,2})', str(value or '').strip())
    if not m or not 1 <= int(m.group(2)) <= 12:
        raise ValueError(f'{what}은(는) 2026-11처럼 적어 주세요.')
    return f'{int(m.group(1)):04d}-{int(m.group(2)):02d}'


def text_of(value, what='', required=False, limit=120):
    s = re.sub(r'\s+', ' ', str(value or '')).strip()[:limit]
    if required and not s:
        raise ValueError(f'{what}을(를) 적어 주세요.')
    return s or None


def t_text(g):
    if g is None:
        return '-'
    return f'{Decimal(int(g)) / Decimal(1000000):,.3f}'


def audit(conn, kind, rid, who, action, detail=None):
    conn.execute('INSERT INTO audit_event (event_key, record_kind, target_record_id, actor_subject, action_code, occurred_at, before_after) VALUES (?,?,?,?,?,?,?)',
                 (f'ops:{kind}:{rid}:{action}:{time.time_ns()}', kind, rid, who, action, now(), json.dumps(detail or {}, ensure_ascii=False, default=str)))


class _Tx:
    """원장 잠금(BEGIN IMMEDIATE) 안에서 실행하고, 실패하면 전부 되돌린다."""

    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        self.conn.execute('BEGIN IMMEDIATE')
        return self.conn

    def __exit__(self, et, ev, tb):
        if et is None:
            self.conn.execute('COMMIT')
        elif self.conn.in_transaction:
            self.conn.execute('ROLLBACK')
        return False


def _one(conn, sql, args=()):
    return conn.execute(sql, args).fetchone()


def _base_col(basis):
    return 'net_g' if basis == 'net' else 'accept_g'


# ---------------------------------------------------------------- 증명서
def _cert_row(conn, cid):
    r = _one(conn, 'SELECT * FROM biomass_cert WHERE id=?', (cid,))
    if r is None:
        raise ValueError('없는 증명서입니다.')
    return r


def _cert_allocated(conn, cid):
    return _one(conn, 'SELECT COALESCE(SUM(qty_g), 0) FROM cert_alloc WHERE cert_id=? AND reversed_at IS NULL', (cid,))[0]


def _ticket_allocated(conn, tid):
    return _one(conn, 'SELECT COALESCE(SUM(qty_g), 0) FROM cert_alloc WHERE ticket_id=? AND reversed_at IS NULL', (tid,))[0]


def _cert_public(conn, r):
    alloc = _cert_allocated(conn, r['id'])
    n = _one(conn, 'SELECT COUNT(*) FROM cert_alloc WHERE cert_id=? AND reversed_at IS NULL', (r['id'],))[0]
    return dict(id=r['id'], certNo=r['cert_no'], issueDate=r['issue_date'], periodStart=r['period_start'], periodEnd=r['period_end'], site=r['site'],
                collector=r['collector'], applicant=r['applicant'], qtyG=r['qty_g'], allocatedG=alloc, remainG=r['qty_g'] - alloc, allocCount=n,
                note=r['note'], source=r['source'], createdAt=r['created_at'], createdBy=r['created_by'], voidedAt=r['voided_at'], voidReason=r['void_reason'],
                status='취소' if r['voided_at'] else ('배분 완료' if alloc >= r['qty_g'] else ('일부 배분' if alloc else '미배분')))


def cert_add(conn, j, who):
    no = text_of(j.get('certNo'), '증명서 번호', required=True, limit=60)
    qty = g_of(j.get('qtyT'), 't', '증명 수량(톤)')
    ps, pe = date_of(j.get('periodStart'), '수집기간 시작', required=False), date_of(j.get('periodEnd'), '수집기간 끝', required=False)
    if ps and pe and ps > pe:
        raise ValueError('수집기간의 시작이 끝보다 늦습니다.')
    with _Tx(conn):
        if _one(conn, 'SELECT 1 FROM biomass_cert WHERE cert_no=?', (no,)):
            raise ValueError(f'증명서 번호 {no}는 이미 등록되어 있습니다.')
        cid = conn.execute('INSERT INTO biomass_cert (cert_no, issue_date, period_start, period_end, site, collector, applicant, qty_g, note, source, created_at, created_by)'
                           ' VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                           (no, date_of(j.get('issueDate'), '발급일', required=False), ps, pe, text_of(j.get('site')), text_of(j.get('collector')), text_of(j.get('applicant')),
                            qty, text_of(j.get('note'), limit=300), text_of(j.get('source'), limit=200) or '직접 입력', now(), who)).lastrowid
        audit(conn, 'biomass_cert', cid, who, '증명서 등록', dict(번호=no, 수량t=t_text(qty)))
    return _cert_public(conn, _cert_row(conn, cid))


def cert_update(conn, cid, j, who):
    """수량·기간·메모를 고친다. 수량은 이미 배분한 양보다 작게 줄일 수 없다."""
    with _Tx(conn):
        r = _cert_row(conn, cid)
        if r['voided_at']:
            raise ValueError('취소한 증명서는 고칠 수 없습니다.')
        qty = g_of(j.get('qtyT'), 't', '증명 수량(톤)') if j.get('qtyT') not in (None, '') else r['qty_g']
        alloc = _cert_allocated(conn, cid)
        if qty < alloc:
            raise ValueError(f'이미 {t_text(alloc)}t을 배분해서 증명 수량을 {t_text(qty)}t으로 줄일 수 없습니다.')
        vals = dict(issue_date=date_of(j['issueDate'], '발급일', required=False) if 'issueDate' in j else r['issue_date'],
                    period_start=date_of(j['periodStart'], '수집기간 시작', required=False) if 'periodStart' in j else r['period_start'],
                    period_end=date_of(j['periodEnd'], '수집기간 끝', required=False) if 'periodEnd' in j else r['period_end'],
                    site=text_of(j['site']) if 'site' in j else r['site'], collector=text_of(j['collector']) if 'collector' in j else r['collector'],
                    applicant=text_of(j['applicant']) if 'applicant' in j else r['applicant'], note=text_of(j['note'], limit=300) if 'note' in j else r['note'])
        conn.execute('UPDATE biomass_cert SET qty_g=?, issue_date=?, period_start=?, period_end=?, site=?, collector=?, applicant=?, note=? WHERE id=?',
                     (qty, vals['issue_date'], vals['period_start'], vals['period_end'], vals['site'], vals['collector'], vals['applicant'], vals['note'], cid))
        audit(conn, 'biomass_cert', cid, who, '증명서 수정', dict(전=dict(수량t=t_text(r['qty_g'])), 후=dict(수량t=t_text(qty))))
    return _cert_public(conn, _cert_row(conn, cid))


def cert_void(conn, cid, reason, who):
    reason = text_of(reason, '취소 사유', required=True, limit=200)
    with _Tx(conn):
        r = _cert_row(conn, cid)
        if r['voided_at']:
            raise ValueError('이미 취소한 증명서입니다.')
        if _cert_allocated(conn, cid):
            raise ValueError('배분이 남아 있는 증명서는 취소할 수 없습니다. 먼저 배분을 취소해 주세요.')
        conn.execute('UPDATE biomass_cert SET voided_at=?, void_reason=? WHERE id=?', (now(), reason, cid))
        audit(conn, 'biomass_cert', cid, who, '증명서 취소', dict(사유=reason))
    return _cert_public(conn, _cert_row(conn, cid))


def certs(conn, q=None, include_void=True):
    sql, args = 'SELECT * FROM biomass_cert WHERE 1=1', []
    if q:
        sql += ' AND (cert_no LIKE ? OR site LIKE ? OR collector LIKE ? OR applicant LIKE ?)'
        args += ['%' + q + '%'] * 4
    if not include_void:
        sql += ' AND voided_at IS NULL'
    sql += " ORDER BY voided_at IS NOT NULL, COALESCE(issue_date, created_at) DESC, id DESC"
    return [_cert_public(conn, r) for r in conn.execute(sql, args).fetchall()]


def _alloc_public(a):
    return dict(id=a['id'], certId=a['cert_id'], ticketId=a['ticket_id'], qtyG=a['qty_g'], note=a['note'], allocatedAt=a['allocated_at'], actor=a['actor'],
                reversedAt=a['reversed_at'], reversedBy=a['reversed_by'], reverseReason=a['reverse_reason'])


def cert_detail(conn, cid, basis='accept'):
    r = _cert_row(conn, cid)
    col = _base_col(basis)
    rows = conn.execute(f'SELECT a.*, t.business_date, t.ticket_no, t.scale_key, t.plate_no, t.supplier, t.origin, t.item, t.{col} AS base_g FROM cert_alloc a'
                        ' JOIN weigh_ticket t ON t.id = a.ticket_id WHERE a.cert_id=? ORDER BY a.reversed_at IS NOT NULL, t.business_date, a.id', (cid,)).fetchall()
    allocs = [dict(_alloc_public(a), date=a['business_date'], ticketNo=a['ticket_no'], scale=a['scale_key'], plate=a['plate_no'], supplier=a['supplier'],
                   origin=a['origin'], item=a['item'], ticketG=a['base_g']) for a in rows]
    return dict(cert=_cert_public(conn, r), allocations=allocs, usage=cert_usage(conn, cid))


def alloc_tickets(conn, basis='accept', q=None, only_open=False, limit=3000):
    """입고 전표별 입고량·증명 연결량·미연결량."""
    col = _base_col(basis)
    sql = (f"SELECT t.id, t.business_date, t.ticket_no, t.scale_key, t.plate_no, t.supplier, t.origin, t.item, t.{col} AS base_g,"
           " COALESCE((SELECT SUM(a.qty_g) FROM cert_alloc a WHERE a.ticket_id = t.id AND a.reversed_at IS NULL), 0) AS alloc_g"
           " FROM weigh_ticket t WHERE t.status='확정'")
    args = []
    if q:
        sql += ' AND (t.ticket_no LIKE ? OR t.plate_no LIKE ? OR t.supplier LIKE ? OR t.origin LIKE ?)'
        args += ['%' + q + '%'] * 4
    if only_open:
        sql = f'SELECT * FROM ({sql}) WHERE alloc_g < base_g'
    sql += ' ORDER BY business_date, id LIMIT ?'
    args.append(-1 if limit is None else int(limit))          # None이면 전부(엑셀로 받을 때)
    return [dict(id=r['id'], date=r['business_date'], ticketNo=r['ticket_no'], scale=r['scale_key'], plate=r['plate_no'], supplier=r['supplier'], origin=r['origin'],
                 item=r['item'], baseG=r['base_g'], allocatedG=r['alloc_g'], openG=r['base_g'] - r['alloc_g']) for r in conn.execute(sql, args).fetchall()]


def _sync_lot_status(conn, tid, basis):
    col = _base_col(basis)
    t = _one(conn, f'SELECT {col} AS base_g FROM weigh_ticket WHERE id=?', (tid,))
    a = _ticket_allocated(conn, tid)
    st = '대기' if a == 0 else ('증명 연결' if a >= t['base_g'] else '일부 연결')
    conn.execute('UPDATE stock_lot SET eligibility_status=? WHERE received_ticket_id=?', (st, tid))


def _allocate_in_tx(conn, cert_id, ticket_id, qty, who, basis, note, request_key):
    c = _cert_row(conn, cert_id)
    if c['voided_at']:
        raise ValueError('취소한 증명서에는 배분할 수 없습니다.')
    col = _base_col(basis)
    t = _one(conn, f"SELECT id, ticket_no, business_date, status, {col} AS base_g FROM weigh_ticket WHERE id=?", (ticket_id,))
    if t is None or t['status'] != '확정':
        raise ValueError('확정된 입고 전표가 아닙니다.')
    remain = c['qty_g'] - _cert_allocated(conn, cert_id)
    if qty > remain:
        raise ValueError(f'증명서 {c["cert_no"]}의 잔량은 {t_text(remain)}t입니다. {t_text(qty)}t은 배분할 수 없습니다(초과 {t_text(qty - remain)}t).')
    open_g = t['base_g'] - _ticket_allocated(conn, ticket_id)
    if qty > open_g:
        raise ValueError(f'전표 {t["business_date"]} {t["ticket_no"]}의 미연결 입고량은 {t_text(open_g)}t입니다. {t_text(qty)}t은 연결할 수 없습니다.')
    aid = conn.execute('INSERT INTO cert_alloc (cert_id, ticket_id, qty_g, request_key, note, allocated_at, actor) VALUES (?,?,?,?,?,?,?)',
                       (cert_id, ticket_id, qty, request_key, text_of(note, limit=200), now(), who)).lastrowid
    _sync_lot_status(conn, ticket_id, basis)
    audit(conn, 'cert_alloc', aid, who, '증명 배분', dict(증명서=c['cert_no'], 전표=f'{t["business_date"]} {t["ticket_no"]}', 수량t=t_text(qty),
                                                    증명잔량t=t_text(remain - qty), 전표미연결t=t_text(open_g - qty)))
    return aid


def allocate(conn, cert_id, ticket_id, qty_t, who, basis='accept', note='', request_key=None):
    """증명서 수량을 입고 전표 한 건에 배분한다. 잔량이나 전표 입고량을 넘으면 거부한다."""
    qty = g_of(qty_t, 't', '배분 수량(톤)')
    if request_key:
        done = _one(conn, 'SELECT * FROM cert_alloc WHERE request_key=?', (request_key,))
        if done:                                    # 같은 요청을 다시 보낸 경우(화면 재시도): 두 번 넣지 않는다
            return dict(_alloc_public(done), already=True)
    with _Tx(conn):
        aid = _allocate_in_tx(conn, int(cert_id), int(ticket_id), qty, who, basis, note, request_key)
    return dict(_alloc_public(_one(conn, 'SELECT * FROM cert_alloc WHERE id=?', (aid,))), already=False)


def allocate_many(conn, cert_id, items, who, basis='accept', note=''):
    """여러 전표에 한꺼번에 배분한다. 하나라도 넘치면 전부 넣지 않는다."""
    plan = [(int(i['ticketId']), g_of(i.get('qtyT'), 't', '배분 수량(톤)')) for i in items or []]
    if not plan:
        raise ValueError('배분할 전표를 고르세요.')
    out = []
    with _Tx(conn):
        for tid, qty in plan:
            out.append(_allocate_in_tx(conn, int(cert_id), tid, qty, who, basis, note, None))
    return dict(count=len(out), ids=out, cert=_cert_public(conn, _cert_row(conn, cert_id)))


def alloc_reverse(conn, alloc_id, reason, who, basis='accept'):
    reason = text_of(reason, '취소 사유', required=True, limit=200)
    with _Tx(conn):
        a = _one(conn, 'SELECT * FROM cert_alloc WHERE id=?', (alloc_id,))
        if a is None:
            raise ValueError('없는 배분입니다.')
        if a['reversed_at']:
            raise ValueError('이미 취소한 배분입니다.')
        conn.execute('UPDATE cert_alloc SET reversed_at=?, reversed_by=?, reverse_reason=? WHERE id=?', (now(), who, reason, alloc_id))
        _sync_lot_status(conn, a['ticket_id'], basis)
        audit(conn, 'cert_alloc', alloc_id, who, '증명 배분 취소', dict(사유=reason, 수량t=t_text(a['qty_g'])))
    return _alloc_public(_one(conn, 'SELECT * FROM cert_alloc WHERE id=?', (alloc_id,)))


def _norm(s):
    return re.sub(r'[\s()㈜.,·\-]|주식회사|유한회사', '', str(s or ''))


def alloc_suggest(conn, cert_id, basis='accept'):
    """증명서 잔량을 채울 전표 제안: 소재지·업체가 맞는 전표 먼저, 수집기간 안의 날짜순."""
    c = _cert_row(conn, cert_id)
    remain = c['qty_g'] - _cert_allocated(conn, cert_id)
    site, coll = _norm(c['site']), _norm(c['collector'])
    cands = []
    for t in alloc_tickets(conn, basis, only_open=True):
        why = []
        o, s = _norm(t['origin']), _norm(t['supplier'])
        m_site = None if not (site and o) else (o in site or site in o or (len(o) >= 4 and o[-6:] in site))
        m_coll = None if not (coll and s) else (s in coll or coll in s)
        if m_site:
            why.append('소재지 일치')
        elif m_site is False:
            why.append('소재지 다름')
        if m_coll:
            why.append('업체 일치')
        elif m_coll is False:
            why.append('업체 다름')
        in_period = (not c['period_start'] or t['date'] >= c['period_start']) and (not c['period_end'] or t['date'] <= c['period_end'])
        if c['period_start'] or c['period_end']:
            why.append('수집기간 안' if in_period else '수집기간 밖')
        # 자동 제안 대상: 수집기간 안이고, 소재지가 다르지 않으며, 소재지나 업체가 맞거나(둘 다 비교할 값이 없으면 날짜순)
        ok = in_period and m_site is not False and (m_site or m_coll or (m_site is None and m_coll is None))
        score = (2 if m_site else 0) + (1 if m_coll else 0)
        cands.append((0 if ok else 1, -score, t['date'], t['id'], t, why, ok))
    cands.sort(key=lambda x: x[:4])
    left, out = remain, []
    for _k, _s, _d, _i, t, why, ok in cands[:300]:
        take = min(left, t['openG']) if ok and left > 0 else 0
        out.append(dict(t, suggestG=take, why=why, match=ok))
        left -= take
    return dict(cert=_cert_public(conn, c), remainG=remain, items=out, coveredG=remain - left)


def alloc_summary(conn, basis='accept'):
    col = _base_col(basis)
    c = _one(conn, 'SELECT COUNT(*) n, COALESCE(SUM(qty_g), 0) q FROM biomass_cert WHERE voided_at IS NULL')
    a = _one(conn, 'SELECT COALESCE(SUM(a.qty_g), 0) FROM cert_alloc a JOIN biomass_cert c ON c.id = a.cert_id WHERE a.reversed_at IS NULL AND c.voided_at IS NULL')[0]
    t = _one(conn, f"SELECT COUNT(*) n, COALESCE(SUM({col}), 0) q FROM weigh_ticket WHERE status='확정'")
    linked = _one(conn, 'SELECT COALESCE(SUM(qty_g), 0) FROM cert_alloc WHERE reversed_at IS NULL')[0]
    return dict(certCount=c['n'], certG=c['q'], allocatedG=a, remainG=c['q'] - a, ticketCount=t['n'], ticketG=t['q'], linkedG=linked, unlinkedG=t['q'] - linked,
                basis=basis, basisLabel='순중량' if basis == 'net' else '감량 후 실중량')


def cert_usage(conn, cid):
    """이 증명서가 연결된 전표가 들어간 생산 로트와 그 로트의 출고."""
    lots = conn.execute('SELECT DISTINCT p.id, p.lot_code, p.prod_date, p.output_g FROM cert_alloc a JOIN stock_lot s ON s.received_ticket_id = a.ticket_id'
                        ' JOIN prod_input i ON i.stock_lot_id = s.id JOIN prod_lot p ON p.id = i.prod_lot_id'
                        ' WHERE a.cert_id=? AND a.reversed_at IS NULL AND p.voided_at IS NULL ORDER BY p.prod_date, p.id', (cid,)).fetchall()
    out = []
    for p in lots:
        ships = conn.execute('SELECT s.ship_no, s.ship_date, s.customer, l.qty_g FROM ship_lot l JOIN shipment s ON s.id = l.shipment_id'
                             ' WHERE l.prod_lot_id=? AND s.voided_at IS NULL ORDER BY s.ship_date, s.id', (p['id'],)).fetchall()
        out.append(dict(lotId=p['id'], lotCode=p['lot_code'], prodDate=p['prod_date'], outputG=p['output_g'],
                        shipments=[dict(shipNo=s['ship_no'], date=s['ship_date'], customer=s['customer'], qtyG=s['qty_g']) for s in ships]))
    return out


# ---------------------------------------------------------------- 생산
def raw_lots(conn, only_open=True):
    rows = conn.execute("SELECT s.id, s.lot_code, s.eligibility_status, t.id AS ticket_id, t.business_date, t.ticket_no, t.supplier, t.origin, t.item, t.net_g,"
                        " (SELECT COALESCE(SUM(m.delta_g), 0) FROM stock_movement m WHERE m.stock_lot_id = s.id) AS remain_g"
                        " FROM stock_lot s JOIN weigh_ticket t ON t.id = s.received_ticket_id ORDER BY t.business_date, t.id").fetchall()
    return [dict(id=r['id'], lotCode=r['lot_code'], status=r['eligibility_status'], ticketId=r['ticket_id'], date=r['business_date'], ticketNo=r['ticket_no'],
                 supplier=r['supplier'], origin=r['origin'], item=r['item'], netG=r['net_g'], remainG=r['remain_g']) for r in rows if not only_open or r['remain_g'] > 0]


def prod_plan(conn, input_t, until=None):
    """원료 투입량을 선입선출로 원료 로트에 나눈다(미리보기)."""
    return _prod_plan_g(conn, g_of(input_t, 't', '원료 투입량(톤)'), until)


def _prod_plan_g(conn, need, until=None):
    left, items = need, []
    for lot in raw_lots(conn):
        if left <= 0:
            break
        if until and lot['date'] > until:
            continue
        take = min(left, lot['remainG'])
        items.append(dict(lot, useG=take))
        left -= take
    return dict(needG=need, items=items, coveredG=need - left, shortG=left)


def _next_code(conn, table, col, prefix, day):
    base = f'{prefix}-{day.replace("-", "")}-'
    n = _one(conn, f'SELECT COUNT(*) FROM {table} WHERE {col} LIKE ?', (base + '%',))[0] + 1
    while _one(conn, f'SELECT 1 FROM {table} WHERE {col}=?', (f'{base}{n:02d}',)):
        n += 1
    return f'{base}{n:02d}'


def prod_add(conn, j, who):
    """생산 로트 등록. 원료 투입량은 선입선출로 원료 로트에서 뺀다(원료 재고가 모자라면 거부, allowShort면 모자란 만큼 '원료 미연결')."""
    day = date_of(j.get('prodDate'), '생산일')
    out_g = g_of(j.get('outputT'), 't', '생산량(톤)')
    in_g = g_of(j.get('inputT'), 't', '원료 투입량(톤)', required=False) or 0
    with _Tx(conn):
        code = text_of(j.get('lotCode'), limit=40) or _next_code(conn, 'prod_lot', 'lot_code', 'P', day)
        if _one(conn, 'SELECT 1 FROM prod_lot WHERE lot_code=?', (code,)):
            raise ValueError(f'생산 로트 번호 {code}는 이미 있습니다.')
        pid = conn.execute('INSERT INTO prod_lot (lot_code, prod_date, line, product, output_g, input_g, note, created_at, created_by) VALUES (?,?,?,?,?,?,?,?,?)',
                           (code, day, text_of(j.get('line'), limit=40), product_of(j.get('product'), default='목재펠릿'), out_g, in_g,
                            text_of(j.get('note'), limit=300), now(), who)).lastrowid
        linked = 0
        if in_g and j.get('linkRaw', True):
            plan = _prod_plan_g(conn, in_g, until=day)
            if plan['shortG'] and not j.get('allowShort'):
                raise ValueError(f'{day}까지 입고된 원료 재고는 {t_text(plan["coveredG"])}t이라 투입량 {t_text(in_g)}t에 {t_text(plan["shortG"])}t 모자랍니다. '
                                 '입고 전표를 먼저 넣거나 ‘모자란 만큼은 원료 미연결로 기록’을 선택하세요.')
            for k, it in enumerate(plan['items'], 1):
                mid = conn.execute('INSERT INTO stock_movement (stock_lot_id, event_key, entry_no, event_kind, delta_g, posted_at, source_record_id) VALUES (?,?,?,?,?,?,?)',
                                   (it['id'], f'PROD:{pid}', k, '생산투입', -it['useG'], now(), pid)).lastrowid
                conn.execute('INSERT INTO prod_input (prod_lot_id, stock_lot_id, qty_g, movement_id) VALUES (?,?,?,?)', (pid, it['id'], it['useG'], mid))
                linked += it['useG']
        audit(conn, 'prod_lot', pid, who, '생산 로트 등록', dict(로트=code, 제품=product_of(j.get('product'), default='목재펠릿'), 생산일=day, 생산t=t_text(out_g), 투입t=t_text(in_g), 원료연결t=t_text(linked)))
    return prod_detail(conn, pid)


def prod_void(conn, pid, reason, who):
    reason = text_of(reason, '취소 사유', required=True, limit=200)
    with _Tx(conn):
        p = _one(conn, 'SELECT * FROM prod_lot WHERE id=?', (pid,))
        if p is None:
            raise ValueError('없는 생산 로트입니다.')
        if p['voided_at']:
            raise ValueError('이미 취소한 생산 로트입니다.')
        if _one(conn, 'SELECT 1 FROM ship_lot l JOIN shipment s ON s.id = l.shipment_id WHERE l.prod_lot_id=? AND s.voided_at IS NULL', (pid,)):
            raise ValueError('이 로트로 출고한 기록이 있어 취소할 수 없습니다. 먼저 출고를 취소해 주세요.')
        for k, i in enumerate(conn.execute('SELECT * FROM prod_input WHERE prod_lot_id=?', (pid,)).fetchall(), 1):
            conn.execute('INSERT INTO stock_movement (stock_lot_id, event_key, entry_no, event_kind, delta_g, posted_at, reverses_id, source_record_id) VALUES (?,?,?,?,?,?,?,?)',
                         (i['stock_lot_id'], f'PROD-VOID:{pid}', k, '생산투입 취소', i['qty_g'], now(), i['movement_id'], pid))   # 원료 재고를 되돌린다
        conn.execute('UPDATE prod_lot SET voided_at=?, void_reason=? WHERE id=?', (now(), reason, pid))
        audit(conn, 'prod_lot', pid, who, '생산 로트 취소', dict(사유=reason))
    return prod_detail(conn, pid)


_LOT_SELECT = """
    SELECT p.*,
           COALESCE((SELECT SUM(l.qty_g) FROM ship_lot l JOIN shipment s ON s.id=l.shipment_id
                     WHERE l.prod_lot_id=p.id AND s.voided_at IS NULL), 0) AS shipped,
           COALESCE((SELECT SUM(i.qty_g) FROM prod_input i WHERE i.prod_lot_id=p.id), 0) AS linked
    FROM prod_lot p
"""


def _prod_public(p):
    shipped, linked = p['shipped'], p['linked']
    void = bool(p['voided_at'])
    return dict(id=p['id'], lotCode=p['lot_code'], prodDate=p['prod_date'], line=p['line'], product=p['product'], outputG=p['output_g'], inputG=p['input_g'],
                linkedInputG=0 if void else linked, shippedG=shipped, remainG=0 if void else p['output_g'] - shipped,
                yieldPct=round(p['output_g'] / p['input_g'] * 100, 1) if p['input_g'] else None, note=p['note'], createdAt=p['created_at'], createdBy=p['created_by'],
                voidedAt=p['voided_at'], voidReason=p['void_reason'])


def prod_lots(conn, q=None, date_from=None, date_to=None, only_open=False):
    sql, args = _LOT_SELECT + ' WHERE 1=1', []
    if q:
        sql += ' AND (lot_code LIKE ? OR line LIKE ? OR note LIKE ?)'
        args += ['%' + q + '%'] * 3
    if date_from:
        sql += ' AND prod_date >= ?'
        args.append(date_from)
    if date_to:
        sql += ' AND prod_date <= ?'
        args.append(date_to)
    sql += ' ORDER BY prod_date DESC, id DESC'
    out = [_prod_public(p) for p in conn.execute(sql, args).fetchall()]
    return [x for x in out if not only_open or (x['remainG'] > 0 and not x['voidedAt'])]


def prod_detail(conn, pid):
    p = _one(conn, _LOT_SELECT + ' WHERE id=?', (pid,))
    if p is None:
        raise ValueError('없는 생산 로트입니다.')
    ins = conn.execute('SELECT i.qty_g, s.lot_code, t.id AS ticket_id, t.business_date, t.ticket_no, t.supplier, t.origin FROM prod_input i JOIN stock_lot s ON s.id = i.stock_lot_id'
                       ' JOIN weigh_ticket t ON t.id = s.received_ticket_id WHERE i.prod_lot_id=? ORDER BY t.business_date, t.id', (pid,)).fetchall()
    ships = conn.execute('SELECT s.id, s.ship_no, s.ship_date, s.customer, l.qty_g, s.voided_at FROM ship_lot l JOIN shipment s ON s.id = l.shipment_id WHERE l.prod_lot_id=?'
                         ' ORDER BY s.ship_date, s.id', (pid,)).fetchall()
    return dict(lot=_prod_public(p),
                inputs=[dict(rawLot=i['lot_code'], ticketId=i['ticket_id'], date=i['business_date'], ticketNo=i['ticket_no'], supplier=i['supplier'], origin=i['origin'], qtyG=i['qty_g']) for i in ins],
                shipments=[dict(id=s['id'], shipNo=s['ship_no'], date=s['ship_date'], customer=s['customer'], qtyG=s['qty_g'], voided=bool(s['voided_at'])) for s in ships],
                quality=quality_list(conn, target=('생산로트', pid)))


# ---------------------------------------------------------------- 출고
def ship_plan(conn, net_t, until=None, product=None):
    """출고량을 선입선출로 같은 제품의 생산 로트에 나눈다(미리보기)."""
    return _ship_plan_g(conn, g_of(net_t, 't', '출고량(톤)'), until, product_of(product))


def _lot_product(value):
    """생산 로트의 제품. 비어 있으면 목재펠릿(1.5까지의 기본값), 알 수 없는 이름이면 None(어느 제품 출고에도 쓰지 않는다)."""
    try:
        return product_of(value, default='목재펠릿')
    except ValueError:
        return None


def _ship_plan_g(conn, need, until=None, product=None):
    """product가 있으면 그 제품의 로트만 쓴다(목재칩 재고로 목재펠릿 출고를 채우지 않는다)."""
    left, items, other = need, [], 0
    for lot in reversed(prod_lots(conn, date_to=until, only_open=True)):
        if product and _lot_product(lot['product']) != product:
            other += lot['remainG']
            continue
        if left <= 0:
            continue
        take = min(left, lot['remainG'])
        items.append(dict(lot, useG=take))
        left -= take
    return dict(needG=need, items=items, coveredG=need - left, shortG=left, product=product, otherProductG=other)


def _contract_row(conn, cid):
    r = _one(conn, 'SELECT * FROM customer_contract WHERE id=?', (cid,))
    if r is None:
        raise ValueError('없는 계약입니다.')
    return r


def ship_add(conn, j, who):
    """출고 등록(차량 한 대 또는 월 합계 한 줄). 제품 로트는 선입선출로 연결한다."""
    day = date_of(j.get('shipDate'), '출고일')
    net = g_of(j.get('netT'), 't', '출고량(톤)')
    arrive = g_of(j.get('arriveT'), 't', '도착 계량(톤)', required=False)
    kind = '월합계' if j.get('kind') == '월합계' else '차량'
    with _Tx(conn):
        cid = int(j['contractId']) if j.get('contractId') else None
        c = _contract_row(conn, cid) if cid else None
        product = product_of(j.get('product'))
        if product is None and c is not None and c['item']:
            try:
                product = product_of(c['item'])           # 계약 품목이 목재칩·목재펠릿이면 그 제품으로 본다
            except ValueError:
                product = None
        if product and c is not None and c['item']:
            try:
                want = product_of(c['item'])
            except ValueError:
                want = None
            if want and want != product and not j.get('allowOtherProduct'):
                raise ValueError(f'계약 {c["code"]}의 품목은 {want}인데 {product} 출고로 등록하려고 합니다. 제품을 확인해 주세요.')
        no = text_of(j.get('shipNo'), limit=40) or _next_code(conn, 'shipment', 'ship_no', 'S', day)
        if _one(conn, 'SELECT 1 FROM shipment WHERE ship_no=?', (no,)):
            raise ValueError(f'출고 번호 {no}는 이미 있습니다.')
        if cid and not j.get('allowOverlap'):
            # 같은 계약·같은 달에 차량별 출고와 월 합계가 함께 있으면 납품 실적과 재고가 두 번 잡힌다
            other = '차량' if kind == '월합계' else '월합계'
            o = _one(conn, "SELECT COUNT(*) n, COALESCE(SUM(net_g), 0) g FROM shipment WHERE contract_id=? AND kind=? AND substr(ship_date, 1, 7)=? AND voided_at IS NULL",
                     (cid, other, day[:7]))
            if o['n']:
                raise ValueError(f'이중 계상 주의: 계약 {c["code"]}의 {day[:7]}에는 {"차량별 출고" if other == "차량" else "월 합계 출고"} {o["n"]}건({t_text(o["g"])}t)이 이미 있습니다. '
                                 f'{"월 합계" if kind == "월합계" else "차량별 출고"}를 또 넣으면 납품 실적과 제품 재고가 두 번 잡힙니다. '
                                 '둘 중 하나만 남기거나, 따로 나간 물량이 맞으면 ‘같은 달에 겹쳐도 등록’을 표시하고 등록하세요.')
        sid = conn.execute('INSERT INTO shipment (ship_no, ship_date, kind, contract_id, customer, destination, plate_no, carrier, net_g, arrive_g, arrive_date, note, created_at, created_by, product)'
                           ' VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           (no, day, kind, cid, text_of(j.get('customer')) or (c['customer'] if c else None), text_of(j.get('destination')) or (c['destination'] if c else None),
                            text_of(j.get('plateNo'), limit=30), text_of(j.get('carrier'), limit=60), net, arrive,
                            date_of(j.get('arriveDate'), '도착일', required=False) or (day if arrive else None), text_of(j.get('note'), limit=300), now(), who, product)).lastrowid
        linked = 0
        if j.get('linkLots', True):
            plan = _ship_plan_g(conn, net, until=day, product=product)
            if plan['shortG'] and not j.get('allowShort'):
                what = f'{product} 재고' if product else '제품 재고'
                extra = f' (다른 제품 재고 {t_text(plan["otherProductG"])}t은 쓰지 않습니다.)' if product and plan['otherProductG'] else ''
                raise ValueError(f'{day}까지 생산된 {what}는 {t_text(plan["coveredG"])}t이라 출고량 {t_text(net)}t에 {t_text(plan["shortG"])}t 모자랍니다.{extra} '
                                 '생산 로트를 먼저 넣거나 ‘모자란 만큼은 로트 미연결로 기록’을 선택하세요.')
            for it in plan['items']:
                conn.execute('INSERT INTO ship_lot (shipment_id, prod_lot_id, qty_g) VALUES (?,?,?)', (sid, it['id'], it['useG']))
                linked += it['useG']
        audit(conn, 'shipment', sid, who, '출고 등록', dict(번호=no, 제품=product, 출고일=day, 출고t=t_text(net), 로트연결t=t_text(linked), 계약=c['code'] if c else None))
    return ship_detail(conn, sid)


def ship_arrive(conn, sid, arrive_t, arrive_date, who):
    arrive = g_of(arrive_t, 't', '도착 계량(톤)')
    with _Tx(conn):
        s = _one(conn, 'SELECT * FROM shipment WHERE id=?', (sid,))
        if s is None or s['voided_at']:
            raise ValueError('없는 출고이거나 취소한 출고입니다.')
        day = date_of(arrive_date, '도착일', required=False) or s['ship_date']
        conn.execute('UPDATE shipment SET arrive_g=?, arrive_date=? WHERE id=?', (arrive, day, sid))
        audit(conn, 'shipment', sid, who, '도착 계량 입력', dict(전=t_text(s['arrive_g']), 후=t_text(arrive), 도착일=day))
    return ship_detail(conn, sid)


def ship_void(conn, sid, reason, who):
    reason = text_of(reason, '취소 사유', required=True, limit=200)
    with _Tx(conn):
        s = _one(conn, 'SELECT * FROM shipment WHERE id=?', (sid,))
        if s is None:
            raise ValueError('없는 출고입니다.')
        if s['voided_at']:
            raise ValueError('이미 취소한 출고입니다.')
        conn.execute('UPDATE shipment SET voided_at=?, void_reason=? WHERE id=?', (now(), reason, sid))
        audit(conn, 'shipment', sid, who, '출고 취소', dict(사유=reason))
    return ship_detail(conn, sid)


def _ship_public(conn, s):
    linked = _one(conn, 'SELECT COALESCE(SUM(qty_g), 0) FROM ship_lot WHERE shipment_id=?', (s['id'],))[0]
    c = _one(conn, 'SELECT code FROM customer_contract WHERE id=?', (s['contract_id'],)) if s['contract_id'] else None
    return dict(id=s['id'], shipNo=s['ship_no'], shipDate=s['ship_date'], kind=s['kind'], product=s['product'], contractId=s['contract_id'], contractCode=c['code'] if c else None,
                customer=s['customer'], destination=s['destination'], plateNo=s['plate_no'], carrier=s['carrier'], netG=s['net_g'], arriveG=s['arrive_g'],
                arriveDate=s['arrive_date'], diffG=(s['arrive_g'] - s['net_g']) if s['arrive_g'] else None, linkedG=linked, unlinkedG=s['net_g'] - linked,
                note=s['note'], createdAt=s['created_at'], createdBy=s['created_by'], voidedAt=s['voided_at'], voidReason=s['void_reason'])


def shipments(conn, q=None, date_from=None, date_to=None, contract_id=None, limit=3000):
    sql, args = 'SELECT * FROM shipment WHERE 1=1', []
    if q:
        sql += ' AND (ship_no LIKE ? OR customer LIKE ? OR plate_no LIKE ? OR destination LIKE ? OR carrier LIKE ?)'
        args += ['%' + q + '%'] * 5
    if date_from:
        sql += ' AND ship_date >= ?'
        args.append(date_from)
    if date_to:
        sql += ' AND ship_date <= ?'
        args.append(date_to)
    if contract_id:
        sql += ' AND contract_id = ?'
        args.append(int(contract_id))
    sql += ' ORDER BY ship_date DESC, id DESC LIMIT ?'
    args.append(-1 if limit is None else int(limit))          # None이면 전부(엑셀로 받을 때)
    return [_ship_public(conn, s) for s in conn.execute(sql, args).fetchall()]


def trace(conn, sid, basis='accept'):
    """납품 한 건 역추적: 출고 → 생산 로트 → 원료 입고 전표 → 미이용 증명서."""
    s = _one(conn, 'SELECT * FROM shipment WHERE id=?', (sid,))
    if s is None:
        raise ValueError('없는 출고입니다.')
    col = _base_col(basis)
    lots, raw_total, raw_linked, raw_cert = [], Decimal(0), Decimal(0), Decimal(0)
    for l in conn.execute('SELECT l.qty_g, p.* FROM ship_lot l JOIN prod_lot p ON p.id = l.prod_lot_id WHERE l.shipment_id=? ORDER BY p.prod_date, p.id', (sid,)).fetchall():
        f = Decimal(l['qty_g']) / Decimal(l['output_g'])                 # 이 로트 생산량 가운데 이번 출고에 실린 비율
        tickets = []
        for i in conn.execute(f'SELECT i.qty_g, t.id, t.business_date, t.ticket_no, t.supplier, t.origin, t.{col} AS base_g FROM prod_input i JOIN stock_lot k ON k.id = i.stock_lot_id'
                              ' JOIN weigh_ticket t ON t.id = k.received_ticket_id WHERE i.prod_lot_id=? ORDER BY t.business_date, t.id', (l['id'],)).fetchall():
            cs = conn.execute('SELECT c.cert_no, a.qty_g FROM cert_alloc a JOIN biomass_cert c ON c.id = a.cert_id WHERE a.ticket_id=? AND a.reversed_at IS NULL ORDER BY a.id',
                              (i['id'],)).fetchall()
            alloc = sum(c['qty_g'] for c in cs)
            ratio = min(Decimal(1), Decimal(alloc) / Decimal(i['base_g'])) if i['base_g'] else Decimal(0)
            used = Decimal(i['qty_g']) * f
            raw_linked += used
            raw_cert += used * ratio
            tickets.append(dict(ticketId=i['id'], date=i['business_date'], ticketNo=i['ticket_no'], supplier=i['supplier'], origin=i['origin'], inputG=i['qty_g'],
                                usedG=int(used), certs=[dict(certNo=c['cert_no'], qtyG=c['qty_g']) for c in cs], certPct=round(float(ratio) * 100, 1)))
        raw_total += Decimal(l['input_g']) * f
        lots.append(dict(lotId=l['id'], lotCode=l['lot_code'], prodDate=l['prod_date'], qtyG=l['qty_g'], outputG=l['output_g'], inputG=l['input_g'],
                         sharePct=round(float(f) * 100, 1), tickets=tickets, quality=quality_list(conn, target=('생산로트', l['id']))))
    pub = _ship_public(conn, s)
    return dict(shipment=pub, lots=lots, rawG=int(raw_total), rawLinkedG=int(raw_linked), rawCertG=int(raw_cert),
                certPct=round(float(raw_cert / raw_total) * 100, 1) if raw_total else None,
                gaps=[x for x in [
                    f'출고량 가운데 {t_text(pub["unlinkedG"])}t은 생산 로트와 연결되지 않았습니다.' if pub['unlinkedG'] else '',
                    f'원료 환산 {t_text(int(raw_total))}t 가운데 {t_text(int(raw_total - raw_linked))}t은 입고 전표와 연결되지 않았습니다.' if raw_total - raw_linked >= 1 else '',
                    f'연결된 원료 {t_text(int(raw_linked))}t 가운데 {t_text(int(raw_linked - raw_cert))}t은 증명서 배분이 없습니다.' if raw_linked - raw_cert >= 1 else '',
                ] if x])


def ship_detail(conn, sid, basis='accept'):
    t = trace(conn, sid, basis)
    return dict(t, quality=quality_list(conn, target=('출하', sid)))


# ---------------------------------------------------------------- 품질
def judge(values, limits):
    """기준값(설정에서 직접 넣은 값)과 비교한다. 기준을 하나도 안 넣었으면 판정하지 않는다."""
    limits = limits or {}
    set_keys = [(k, name, unit, lk, d) for k, name, unit, lk, d in QUALITY_ITEMS if limits.get(lk) is not None]
    if not set_keys:
        return dict(verdict='판정 안 함', fails=[], missing=[])
    fails, missing = [], []
    for k, name, unit, lk, d in set_keys:
        v = values.get(k)
        if v is None:
            missing.append(name)
        elif (d == 'max' and v > limits[lk]) or (d == 'min' and v < limits[lk]):
            fails.append(f'{name} {v:g}{unit} ({"상한" if d == "max" else "하한"} {limits[lk]:g})')
    return dict(verdict='부적합' if fails else ('일부 항목 없음' if missing else '적합'), fails=fails, missing=missing)


def _num(v, what):
    if v is None or str(v).strip() == '':
        return None
    try:
        x = float(str(v).replace(',', ''))
    except ValueError:
        raise ValueError(f'{what}은(는) 숫자로 적어 주세요: {v}')
    if x < 0:
        raise ValueError(f'{what}은(는) 0 이상이어야 합니다.')
    return x


def quality_add(conn, j, who):
    day = date_of(j.get('testDate'), '시험일')
    kind = j.get('targetKind') if j.get('targetKind') in TARGET_KINDS else '생산로트'
    vals = {k: _num(j.get(k), name) for k, name, _u, _l, _d in QUALITY_ITEMS}
    if all(v is None for v in vals.values()):
        raise ValueError('시험값을 하나 이상 적어 주세요.')
    tid, label = None, text_of(j.get('targetLabel'), limit=80)
    with _Tx(conn):
        if j.get('targetId'):
            tid = int(j['targetId'])
            if kind == '생산로트':
                p = _one(conn, 'SELECT lot_code FROM prod_lot WHERE id=?', (tid,))
                label = p['lot_code'] if p else label
            elif kind == '출하':
                s = _one(conn, 'SELECT ship_no FROM shipment WHERE id=?', (tid,))
                label = s['ship_no'] if s else label
            elif kind == '계약 월 성적서':
                c = _one(conn, 'SELECT code FROM customer_contract WHERE id=?', (tid,))
                label = ((c['code'] + ' ') if c else '') + (label or '')
        qid = conn.execute('INSERT INTO quality_test (test_date, target_kind, target_id, target_label, lab, report_no, moisture, ash, lhv, fines, durability, bulk, chlorine, sulfur, nitrogen,'
                           ' note, created_at, created_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           (day, kind, tid, label, text_of(j.get('lab'), limit=60), text_of(j.get('reportNo'), limit=60), vals['moisture'], vals['ash'], vals['lhv'], vals['fines'],
                            vals['durability'], vals['bulk'], vals['chlorine'], vals['sulfur'], vals['nitrogen'], text_of(j.get('note'), limit=300), now(), who)).lastrowid
        audit(conn, 'quality_test', qid, who, '품질 시험 등록', dict(대상=f'{kind} {label or ""}', 시험일=day))
    return qid


def quality_void(conn, qid, reason, who):
    reason = text_of(reason, '취소 사유', required=True, limit=200)
    with _Tx(conn):
        if _one(conn, 'SELECT 1 FROM quality_test WHERE id=? AND voided_at IS NULL', (qid,)) is None:
            raise ValueError('없는 시험이거나 이미 취소했습니다.')
        conn.execute('UPDATE quality_test SET voided_at=?, void_reason=? WHERE id=?', (now(), reason, qid))
        audit(conn, 'quality_test', qid, who, '품질 시험 취소', dict(사유=reason))
    return True


def quality_list(conn, limits=None, target=None, include_void=False):
    sql, args = 'SELECT * FROM quality_test WHERE 1=1', []
    if target:
        sql += ' AND target_kind=? AND target_id=?'
        args += list(target)
    if not include_void:
        sql += ' AND voided_at IS NULL'
    sql += ' ORDER BY test_date DESC, id DESC'
    out = []
    for r in conn.execute(sql, args).fetchall():
        vals = {k: r[k] for k, *_ in QUALITY_ITEMS}
        out.append(dict(id=r['id'], testDate=r['test_date'], targetKind=r['target_kind'], targetId=r['target_id'], targetLabel=r['target_label'], lab=r['lab'],
                        reportNo=r['report_no'], note=r['note'], voidedAt=r['voided_at'], **vals, **judge(vals, limits)))
    return out


# ---------------------------------------------------------------- 계약 실적
def _billing_mode(contract, preference):
    if preference in ('일반', '기성'):
        return preference
    customer = ''.join(contract['customer'].upper().split())
    return '기성' if '남동발전' in customer or 'KOEN' in customer else '일반'


def contract_save(conn, j, who):
    """계약 등록 또는 수정(id가 있으면 수정)."""
    code = text_of(j.get('code'), '계약 번호', required=True, limit=40)
    customer = text_of(j.get('customer'), '발전사(거래처)', required=True, limit=60)
    qty = g_of(j.get('qtyT'), 't', '계약 수량(톤)', allow_zero=True, required=False)
    price = won_of(j.get('unitPrice'), '단가(원/톤)', required=False)
    amount = won_of(j.get('amount'), '계약금액(원)', required=False)
    if amount is None and qty and price:
        amount = int(Decimal(qty) * Decimal(price) / Decimal(1000000))
    sd, ed = date_of(j.get('startDate'), '계약 시작일', required=False), date_of(j.get('endDate'), '계약 종료일', required=False)
    if sd and ed and sd > ed:
        raise ValueError('계약 시작일이 종료일보다 늦습니다.')
    status = j.get('status') if j.get('status') in ('진행', '완료', '중지') else '진행'
    vals = (code, customer, text_of(j.get('contractor'), limit=60), text_of(j.get('item'), limit=60), text_of(j.get('destination'), limit=80), qty, price, amount, sd, ed,
            status, text_of(j.get('note'), limit=300))
    with _Tx(conn):
        cid = int(j['id']) if j.get('id') else None
        if _one(conn, 'SELECT 1 FROM customer_contract WHERE code=? AND id IS NOT ?', (code, cid)):
            raise ValueError(f'계약 번호 {code}는 이미 있습니다.')
        if cid:
            _contract_row(conn, cid)
            conn.execute('UPDATE customer_contract SET code=?, customer=?, contractor=?, item=?, destination=?, qty_g=?, unit_price=?, amount=?, start_date=?, end_date=?, status=?, note=?'
                         ' WHERE id=?', vals + (cid,))
            audit(conn, 'customer_contract', cid, who, '계약 수정', dict(번호=code))
        else:
            cid = conn.execute('INSERT INTO customer_contract (code, customer, contractor, item, destination, qty_g, unit_price, amount, start_date, end_date, status, note, created_at, created_by)'
                               ' VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)', vals + (now(), who)).lastrowid
            audit(conn, 'customer_contract', cid, who, '계약 등록', dict(번호=code, 수량t=t_text(qty)))
        if 'billingMode' in j:
            mode = j['billingMode']
            if mode not in ('자동', '기성', '일반'):
                raise ValueError('청구 방식은 자동·기성·일반 중에서 골라 주세요.')
            conn.execute('INSERT OR REPLACE INTO billing_preference(contract_id, mode) VALUES (?,?)', (cid, mode))
    return _contract_public(conn, _contract_row(conn, cid))


def _contract_totals(conn, cid=None):
    # 출고·청구·수금을 각각 계약별로 합친다. 상세행을 서로 조인하면 금액이 중복된다.
    def grouped(table, columns):
        sql = f'SELECT contract_id, {columns} FROM {table} WHERE voided_at IS NULL'
        args = ()
        if cid is not None:
            sql += ' AND contract_id=?'
            args = (cid,)
        return {r['contract_id']: r for r in conn.execute(sql + ' GROUP BY contract_id', args)}

    shipments = grouped('shipment', """COUNT(*) n, SUM(net_g) net, COALESCE(SUM(arrive_g), 0) arr,
                                       SUM(CASE WHEN arrive_g IS NULL THEN net_g ELSE 0 END) pending""")
    bills = grouped('billing', """COUNT(*) n, SUM(supply_amount) sup, SUM(vat) vat,
                                   SUM(offset_amount) off, COALESCE(SUM(qty_g), 0) q""")
    receipts = grouped('receipt', """SUM(CASE WHEN kind='선금' THEN amount ELSE 0 END) advance,
                                     SUM(CASE WHEN kind<>'선금' THEN amount ELSE 0 END) paid,
                                     SUM(CASE WHEN kind<>'선금' AND billing_id IS NULL THEN amount ELSE 0 END) unlinked""")
    sql = 'SELECT contract_id, mode FROM billing_preference'
    preferences = dict(conn.execute(sql if cid is None else sql + ' WHERE contract_id=?', () if cid is None else (cid,)))
    return shipments, bills, receipts, preferences


def _contract_public(conn, c, totals=None):
    shipments, bills, receipts, preferences = totals or _contract_totals(conn, c['id'])
    s = shipments.get(c['id'], dict(n=0, net=0, arr=0, pending=0))
    b = bills.get(c['id'], dict(n=0, sup=0, vat=0, off=0, q=0))
    cash = receipts.get(c['id'], dict(paid=0, advance=0, unlinked=0))
    r, adv = cash['paid'], cash['advance']
    preference = preferences.get(c['id'], '자동')
    delivered = s['arr'] + s['pending']          # 도착 계량이 있으면 도착량, 아직 없으면 출고량으로 본다
    due = b['sup'] + b['vat'] - b['off']         # 선금 상계를 뺀 청구액. 선금으로 받은 돈은 여기서 또 빼지 않는다(이중 차감 방지)
    return dict(id=c['id'], code=c['code'], customer=c['customer'], contractor=c['contractor'], item=c['item'], destination=c['destination'], qtyG=c['qty_g'],
                unitPrice=c['unit_price'], amount=c['amount'], startDate=c['start_date'], endDate=c['end_date'], status=c['status'], note=c['note'],
                shipCount=s['n'], shippedG=s['net'], arrivedG=s['arr'], deliveredG=delivered, remainG=(c['qty_g'] - delivered) if c['qty_g'] is not None else None,
                progressPct=round(delivered / c['qty_g'] * 100, 1) if c['qty_g'] else None,
                billingMode=_billing_mode(c, preference), billingPreference=preference, unlinkedReceived=cash['unlinked'],
                billCount=b['n'], billedQtyG=b['q'], billedSupply=b['sup'], billedVat=b['vat'], offset=b['off'], billedDue=due, received=r, outstanding=due - r,
                advanceReceived=adv, advanceBalance=adv - b['off'], cashIn=adv + r)


def contracts(conn, q=None):
    sql, args = 'SELECT * FROM customer_contract WHERE 1=1', []
    if q:
        sql += ' AND (code LIKE ? OR customer LIKE ? OR contractor LIKE ? OR destination LIKE ?)'
        args += ['%' + q + '%'] * 4
    sql += " ORDER BY status='진행' DESC, COALESCE(end_date, '9999') DESC, id DESC"
    totals = _contract_totals(conn)
    return [_contract_public(conn, c, totals) for c in conn.execute(sql, args)]


def _billing_rows(conn, cid=None):
    sql = """SELECT b.*, d.mode, d.stage_no, d.period_start, d.period_end, d.due_date, d.unit_price,
                    d.doc_progress, d.doc_invoice,
                    COALESCE((SELECT SUM(r.amount) FROM receipt r WHERE r.billing_id=b.id
                              AND r.kind<>'선금' AND r.voided_at IS NULL), 0) received
             FROM billing b LEFT JOIN billing_detail d ON d.billing_id=b.id"""
    if cid is not None:
        sql += ' WHERE b.contract_id=?'
    sql += ' ORDER BY b.contract_id, b.voided_at IS NOT NULL, b.bill_month, d.stage_no, b.id'
    rows = []
    for b in conn.execute(sql, () if cid is None else (cid,)):
        due = b['supply_amount'] + b['vat'] - b['offset_amount']
        balance = due - b['received']
        status = '일부 수금' if b['received'] else '수금 예정'
        if b['voided_at']:
            status = '취소'
        elif balance < 0:
            status = '초과 입금'
        elif balance == 0:
            status = '수금 완료' if due else '정산 완료'
        rows.append(dict(id=b['id'], contractId=b['contract_id'], month=b['bill_month'], date=b['bill_date'], qtyG=b['qty_g'],
                         mode=b['mode'] or '기존 청구', stageNo=b['stage_no'], periodStart=b['period_start'], periodEnd=b['period_end'],
                         unitPrice=b['unit_price'], dueDate=b['due_date'], supply=b['supply_amount'], vat=b['vat'], offset=b['offset_amount'],
                         due=due, received=b['received'], outstanding=balance, status=status, invoiceNo=b['invoice_no'],
                         docReport=bool(b['doc_report']), docCert=bool(b['doc_cert']), docStatement=bool(b['doc_statement']),
                         docProgress=bool(b['doc_progress']), docInvoice=bool(b['doc_invoice']), note=b['note'],
                         voidedAt=b['voided_at'], voidReason=b['void_reason']))
    return rows


def contract_detail(conn, cid):
    c = _contract_row(conn, cid)
    mm = {}
    for m in conn.execute("SELECT substr(ship_date, 1, 7) m, COUNT(*) n, SUM(net_g) net FROM shipment WHERE contract_id=? AND voided_at IS NULL GROUP BY 1", (cid,)).fetchall():
        mm.setdefault(m['m'], dict(month=m['m'], count=0, shippedG=0, arrivedG=0, arrivedCount=0)).update(count=m['n'], shippedG=m['net'])
    # 도착 계량은 도착한 달에 잡는다(11/30 출고, 12/1 도착이면 11월 출고·12월 도착)
    for m in conn.execute("SELECT substr(COALESCE(arrive_date, ship_date), 1, 7) m, COUNT(*) n, SUM(arrive_g) arr FROM shipment"
                          " WHERE contract_id=? AND voided_at IS NULL AND arrive_g IS NOT NULL GROUP BY 1", (cid,)).fetchall():
        mm.setdefault(m['m'], dict(month=m['m'], count=0, shippedG=0, arrivedG=0, arrivedCount=0)).update(arrivedG=m['arr'], arrivedCount=m['n'])
    monthly = [mm[k] for k in sorted(mm)]
    bills = _billing_rows(conn, cid)
    recs = [dict(id=r['id'], date=r['recv_date'], amount=r['amount'], kind=r['kind'], billingId=r['billing_id'], note=r['note'], voidedAt=r['voided_at'])
            for r in conn.execute('SELECT * FROM receipt WHERE contract_id=? ORDER BY voided_at IS NOT NULL, recv_date, id', (cid,)).fetchall()]
    return dict(contract=_contract_public(conn, c), monthly=monthly, billing=bills, receipts=recs, shipments=shipments(conn, contract_id=cid, limit=500))


def billing_add(conn, j, who):
    cid = int(j.get('contractId') or 0)
    month = month_of(j.get('month'))
    bill_date = date_of(j.get('date'), '청구일', required=False)
    due_date = date_of(j.get('dueDate'), '입금 예정일', required=False)
    if bill_date and due_date and due_date < bill_date:
        raise ValueError('입금 예정일이 청구일보다 빠릅니다.')
    inv = text_of(j.get('invoiceNo'), limit=60)
    with _Tx(conn):
        c = _contract_row(conn, cid)
        pref = _one(conn, 'SELECT mode FROM billing_preference WHERE contract_id=?', (cid,))
        mode = _billing_mode(c, pref[0] if pref else '자동')
        if j.get('billingMode') and j['billingMode'] != mode:
            raise ValueError('계약의 청구 방식이 변경되었습니다. 계약을 다시 열어 주세요.')
        progress = mode == '기성'
        stage = None
        if progress:
            value = str(j.get('stageNo') or '').strip()
            if not re.fullmatch(r'[0-9]{1,6}', value) or int(value) < 1:
                raise ValueError('기성 차수는 1~999999 사이의 정수로 적어 주세요.')
            stage = int(value)
            if _one(conn, """SELECT 1 FROM billing b JOIN billing_detail d ON d.billing_id=b.id
                             WHERE b.contract_id=? AND d.stage_no=? AND b.voided_at IS NULL""", (cid, stage)):
                raise ValueError(f'이 계약의 {stage}차 기성은 이미 등록돼 있습니다.')
        start = date_of(j.get('periodStart'), '대상 시작일', required=progress)
        end = date_of(j.get('periodEnd'), '대상 종료일', required=progress)
        if bool(start) != bool(end) or (start and start > end):
            raise ValueError('대상 시작일과 종료일을 날짜 순서대로 적어 주세요.')
        qty = g_of(j.get('qtyT'), 't', '청구 수량(톤)', required=progress)
        price = won_of(j.get('unitPrice'), '청구 단가', required=False)
        supply = won_of(j.get('supply'), '공급가액', required=qty is None or price is None)
        if supply is None:
            supply = qty * price // 1_000_000
        vat = won_of(j.get('vat'), '부가세', required=False)
        vat = supply // 10 if vat is None else vat
        offset = won_of(j.get('offset'), '선금 상계', required=False) or 0
        if offset > supply + vat:
            raise ValueError('선금 상계가 청구액(공급가액+부가세)보다 큽니다.')
        if inv:
            # 같은 청구번호(세금계산서 번호)를 두 번 넣으면 청구액이 두 배로 잡힌다
            d = _one(conn, 'SELECT * FROM billing WHERE contract_id=? AND invoice_no=? AND voided_at IS NULL', (cid, inv))
            if d is not None:
                if (d['supply_amount'], d['vat'], d['offset_amount']) == (supply, vat, offset):
                    raise ValueError(f'청구번호 {inv}는 같은 금액({supply + vat:,}원)으로 이미 등록되어 있습니다. 두 번 넣지 않았습니다.')
                raise ValueError(f'청구번호 {inv}가 다른 금액으로 이미 등록되어 있습니다(기존 {d["supply_amount"] + d["vat"]:,}원, 이번 {supply + vat:,}원). '
                                 '정정 발행이면 기존 청구를 먼저 취소하고, 나눠 발행한 것이면 청구번호를 구분해 주세요.')
        bid = conn.execute('INSERT INTO billing (contract_id, bill_month, bill_date, qty_g, supply_amount, vat, offset_amount, invoice_no, doc_report, doc_cert, doc_statement, note,'
                           ' created_at, created_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           (cid, month, bill_date, qty, supply, vat, offset,
                            inv, int(bool(j.get('docReport'))), int(bool(j.get('docCert'))), int(bool(j.get('docStatement'))),
                            text_of(j.get('note'), limit=300), now(), who)).lastrowid
        conn.execute("""INSERT INTO billing_detail (billing_id, mode, stage_no, period_start, period_end,
                            due_date, unit_price, doc_progress, doc_invoice) VALUES (?,?,?,?,?,?,?,?,?)""",
                     (bid, mode, stage, start, end, due_date, price, int(bool(j.get('docProgress'))), int(bool(j.get('docInvoice')))))
        audit(conn, 'billing', bid, who, mode + ' 청구 등록',
              dict(계약=c['code'], 차수=stage, 월=month, 시작=start, 종료=end, 공급가액=supply, 부가세=vat, 상계=offset))
    return bid


def receipt_add(conn, j, who):
    cid = int(j.get('contractId') or 0)
    amount = won_of(j.get('amount'), '입금액')
    if amount <= 0:
        raise ValueError('입금액은 0보다 커야 합니다.')
    kind = '선금' if j.get('kind') == '선금' else '입금'
    with _Tx(conn):
        c = _contract_row(conn, cid)
        bid = int(j['billingId']) if j.get('billingId') else None
        if kind == '선금' and bid:
            raise ValueError('선금은 특정 청구에 붙이지 않습니다. 청구를 등록할 때 ‘선금 상계’에 쓴 만큼 줄어듭니다.')
        if bid:
            balance = _one(conn, """SELECT b.supply_amount + b.vat - b.offset_amount - COALESCE(SUM(r.amount), 0)
                                    FROM billing b LEFT JOIN receipt r ON r.billing_id=b.id AND r.voided_at IS NULL AND r.kind<>'선금'
                                    WHERE b.id=? AND b.contract_id=? AND b.voided_at IS NULL GROUP BY b.id""", (bid, cid))
            if balance is None:
                raise ValueError('이 계약에서 유효한 청구를 골라 주세요.')
            if amount > balance[0]:
                raise ValueError(f'선택한 청구의 남은 금액은 {balance[0]:,}원입니다. 입금액을 확인해 주세요.')
        rid = conn.execute('INSERT INTO receipt (contract_id, billing_id, recv_date, amount, note, created_at, created_by, kind) VALUES (?,?,?,?,?,?,?,?)',
                           (cid, bid, date_of(j.get('date'), '입금일'), amount, text_of(j.get('note'), limit=300), now(), who, kind)).lastrowid
        audit(conn, 'receipt', rid, who, '선금 수령 등록' if kind == '선금' else '수금 등록', dict(계약=c['code'], 입금액=amount))
    return rid


def money_void(conn, table, rid, reason, who):
    if table not in ('billing', 'receipt'):
        raise ValueError('취소할 수 없는 기록입니다.')
    reason = text_of(reason, '취소 사유', required=True, limit=200)
    with _Tx(conn):
        if _one(conn, f'SELECT 1 FROM {table} WHERE id=? AND voided_at IS NULL', (rid,)) is None:
            raise ValueError('없는 기록이거나 이미 취소했습니다.')
        if table == 'billing' and _one(conn, 'SELECT 1 FROM receipt WHERE billing_id=? AND voided_at IS NULL', (rid,)):
            raise ValueError('이 청구에 연결된 수금이 있습니다. 수금을 먼저 취소해 주세요.')
        conn.execute(f'UPDATE {table} SET voided_at=?, void_reason=? WHERE id=?', (now(), reason, rid))
        audit(conn, table, rid, who, ('청구' if table == 'billing' else '수금') + ' 취소', dict(사유=reason))
    return True


# ---------------------------------------------------------------- 한눈에 보기
def overview(conn, basis='accept'):
    a = alloc_summary(conn, basis)
    p = _one(conn, 'SELECT COUNT(*) n, COALESCE(SUM(output_g), 0) o, COALESCE(SUM(input_g), 0) i FROM prod_lot WHERE voided_at IS NULL')
    s = _one(conn, 'SELECT COUNT(*) n, COALESCE(SUM(net_g), 0) net, COALESCE(SUM(arrive_g), 0) arr FROM shipment WHERE voided_at IS NULL')
    linked = _one(conn, 'SELECT COALESCE(SUM(l.qty_g), 0) FROM ship_lot l JOIN shipment s ON s.id = l.shipment_id JOIN prod_lot p ON p.id = l.prod_lot_id'
                        ' WHERE s.voided_at IS NULL AND p.voided_at IS NULL')[0]
    raw = _one(conn, 'SELECT COALESCE(SUM(delta_g), 0) FROM stock_movement')[0]
    cs = contracts(conn)
    monthly = {}
    for r in conn.execute("SELECT substr(prod_date, 1, 7) m, SUM(output_g) q FROM prod_lot WHERE voided_at IS NULL GROUP BY 1").fetchall():
        monthly.setdefault(r['m'], dict(month=r['m'], prodG=0, shipG=0))['prodG'] = r['q']
    for r in conn.execute("SELECT substr(ship_date, 1, 7) m, SUM(net_g) q FROM shipment WHERE voided_at IS NULL GROUP BY 1").fetchall():
        monthly.setdefault(r['m'], dict(month=r['m'], prodG=0, shipG=0))['shipG'] = r['q']
    q = _one(conn, 'SELECT COUNT(*) FROM quality_test WHERE voided_at IS NULL')[0]
    return dict(alloc=a, prod=dict(count=p['n'], outputG=p['o'], inputG=p['i'], yieldPct=round(p['o'] / p['i'] * 100, 1) if p['i'] else None, productStockG=p['o'] - linked),
                ship=dict(count=s['n'], netG=s['net'], arrivedG=s['arr']), rawStockG=raw, qualityCount=q,
                contract=dict(count=len(cs), active=sum(1 for c in cs if c['status'] == '진행'), qtyG=sum(c['qtyG'] or 0 for c in cs), deliveredG=sum(c['deliveredG'] for c in cs),
                              billedDue=sum(c['billedDue'] for c in cs), received=sum(c['received'] for c in cs), outstanding=sum(c['outstanding'] for c in cs)),
                monthly=[monthly[k] for k in sorted(monthly)][-12:])


def recent_events(conn, limit=12):
    return [dict(at=r['occurred_at'], who=r['actor_subject'], action=r['action_code'], kind=r['record_kind'], detail=r['before_after'])
            for r in conn.execute('SELECT * FROM audit_event ORDER BY id DESC LIMIT ?', (int(limit),)).fetchall()]


# ---------------------------------------------------------------- 엑셀로 받기
def export_rows(conn, basis='accept', limits=None):
    """시트 이름 → (머리글, 행들). 서버가 엑셀로 쓴다."""
    T = lambda g: None if g is None else round(g / 1000000, 3)
    out = {}
    out['증명서 잔량'] = (['증명서 번호', '발급일', '소재지', '수집자', '신청인', '증명 수량(t)', '배분(t)', '잔량(t)', '상태', '비고'],
                     [[c['certNo'], c['issueDate'], c['site'], c['collector'], c['applicant'], T(c['qtyG']), T(c['allocatedG']), T(c['remainG']), c['status'], c['note']] for c in certs(conn)])
    out['전표별 증명 연결'] = (['영업일', '전표번호', '차량', '납품업체', '소재지', '입고량(t)', '증명 연결(t)', '미연결(t)'],
                        [[t['date'], t['ticketNo'], t['plate'], t['supplier'], t['origin'], T(t['baseG']), T(t['allocatedG']), T(t['openG'])] for t in alloc_tickets(conn, basis, limit=None)])
    out['배분 내역'] = (['증명서 번호', '영업일', '전표번호', '배분(t)', '배분 시각', '작업자', '취소 시각', '취소 사유'],
                    [[r['cert_no'], r['business_date'], r['ticket_no'], T(r['qty_g']), r['allocated_at'], r['actor'], r['reversed_at'], r['reverse_reason']] for r in conn.execute(
                        'SELECT c.cert_no, t.business_date, t.ticket_no, a.* FROM cert_alloc a JOIN biomass_cert c ON c.id = a.cert_id JOIN weigh_ticket t ON t.id = a.ticket_id ORDER BY a.id').fetchall()])
    out['제품 생산'] = (['로트', '생산일', '라인', '제품', '생산량(t)', '원료 투입(t)', '원료 연결(t)', '수율(%)', '출고(t)', '제품 재고(t)', '취소'],
                    [[p['lotCode'], p['prodDate'], p['line'], p['product'], T(p['outputG']), T(p['inputG']), T(p['linkedInputG']), p['yieldPct'], T(p['shippedG']), T(p['remainG']), p['voidedAt']] for p in prod_lots(conn)])
    out['제품 출고'] = (['출고 번호', '출고일', '구분', '제품', '계약', '거래처', '도착지', '차량', '운송사', '출고(t)', '도착(t)', '도착일', '차이(t)', '로트 연결(t)', '취소'],
                    [[s['shipNo'], s['shipDate'], s['kind'], s['product'], s['contractCode'], s['customer'], s['destination'], s['plateNo'], s['carrier'], T(s['netG']), T(s['arriveG']),
                      s['arriveDate'], T(s['diffG']), T(s['linkedG']), s['voidedAt']] for s in shipments(conn, limit=None)])
    out['품질'] = (['시험일', '대상', '대상 번호', '시험기관', '성적서 번호'] + [f'{n}({u})' for _k, n, u, _l, _d in QUALITY_ITEMS] + ['판정', '기준 미달 항목'],
                 [[q['testDate'], q['targetKind'], q['targetLabel'], q['lab'], q['reportNo']] + [q[k] for k, *_ in QUALITY_ITEMS] + [q['verdict'], ', '.join(q['fails'])]
                  for q in quality_list(conn, limits)])
    contract_map = {c['id']: c for c in contracts(conn)}
    out['계약·수금'] = (['계약 번호', '거래처', '계약자', '품목', '도착지', '계약 수량(t)', '단가(원/t)', '계약금액(원)', '시작', '종료', '출고(t)', '도착(t)', '납품(t)', '잔량(t)', '진행률(%)',
                     '청구 공급가액', '부가세', '선금 상계', '청구액(상계 후)', '입금', '미수금', '선금 수령', '선금 잔액', '현금 유입 합계', '상태', '청구 방식', '청구량(t)', '미연결 입금(원)'],
                    [[c['code'], c['customer'], c['contractor'], c['item'], c['destination'], T(c['qtyG']), c['unitPrice'], c['amount'], c['startDate'], c['endDate'], T(c['shippedG']), T(c['arrivedG']),
                      T(c['deliveredG']), T(c['remainG']), c['progressPct'], c['billedSupply'], c['billedVat'], c['offset'], c['billedDue'], c['received'], c['outstanding'],
                      c['advanceReceived'], c['advanceBalance'], c['cashIn'], c['status'], c['billingMode'], c['billedQtyG'] / 1e6, c['unlinkedReceived']]
                     for c in contract_map.values()])
    # 취소 건은 합산하지 않도록 유효한 거래만 내보낸다. 청구 번호가 없는 건도 ID로 입금을 연결한다.
    bills = {b['id']: b for b in _billing_rows(conn) if not b['voidedAt']}
    headers = ['계약 번호', '거래처', '청구 ID', '방식', '기성 차수', '대상 시작', '대상 종료', '납품 월', '청구일', '입금 예정일',
               '청구량(t)', '단가(원/t)', '공급가액(원)', '부가세(원)', '상계(원)', '청구액(원)', '연결 입금(원)', '잔액(원)', '상태',
               '계산서·청구 번호', '기성청구서', '세금계산서', '시험성적서', '미이용 증명서', '거래명세서', '메모']
    rows = []
    for b in bills.values():
        c = contract_map[b['contractId']]
        docs = ['제출' if b[key] else None for key in ('docProgress', 'docInvoice', 'docReport', 'docCert', 'docStatement')]
        rows.append([c['code'], c['customer'], b['id'], b['mode'], b['stageNo'], b['periodStart'], b['periodEnd'], b['month'], b['date'], b['dueDate'],
                     b['qtyG'] / 1e6 if b['qtyG'] is not None else None, b['unitPrice'], b['supply'], b['vat'], b['offset'], b['due'], b['received'],
                     b['outstanding'], b['status'], b['invoiceNo'], *docs, b['note']])
    out['기성·청구내역'] = (headers, rows)
    receipts = []
    for r in conn.execute('SELECT * FROM receipt WHERE voided_at IS NULL ORDER BY contract_id, recv_date, id'):
        c = contract_map[r['contract_id']]
        b = bills.get(r['billing_id'], {})
        receipts.append([c['code'], c['customer'], r['recv_date'], r['kind'], r['amount'], r['billing_id'], b.get('stageNo'),
                         b.get('month'), b.get('invoiceNo'), r['note']])
    out['수금내역'] = (['계약 번호', '거래처', '입금일', '구분', '입금액(원)', '청구 ID', '기성 차수', '납품 월', '계산서·청구 번호', '메모'], receipts)
    return out


def export_xlsx(conn, out_path, demo=False, basis='accept', limits=None):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    head_fill, head_font = PatternFill('solid', fgColor='EFE9DA'), Font(bold=True, color='352E29')
    first = True
    for title, (headers, rows) in export_rows(conn, basis, limits).items():
        ws = wb.active if first else wb.create_sheet()
        first = False
        ws.title = title
        ledger_label = '연습용 자료' if demo else '실제 자료'
        ws.append([f'에코에너지원 {ledger_label} · {title} · {now()} 기준'])
        ws['A1'].font = Font(bold=True, size=12, color='352E29')
        ws.append(headers)
        for c in ws[2]:
            c.fill, c.font, c.alignment = head_fill, head_font, Alignment(horizontal='center')
        for r in rows:
            ws.append(r)
            for i, value in enumerate(r, 1):
                if isinstance(value, str) and value.startswith('='):
                    ws.cell(ws.max_row, i).data_type = 's'
        for i, h in enumerate(headers, 1):
            col = ws.cell(row=2, column=i).column_letter
            ws.column_dimensions[col].width = max(10, min(44, max(len(str(x[i - 1] if x[i - 1] is not None else '')) for x in [headers] + rows) * 1.5 + 2))
            if '(t)' in h or '원' in h or '금액' in h or '가액' in h or '부가세' in h or '상계' in h or '수금' in h:
                for cell in ws[col][2:]:
                    if isinstance(cell.value, (int, float)):
                        cell.alignment, cell.number_format = Alignment(horizontal='right'), ('#,##0.000###' if '(t)' in h else '#,##0')
        ws.freeze_panes = 'A3'
        ws.auto_filter.ref = f'A2:{col}{ws.max_row}'
        ws.print_title_rows = '1:2'
    wb.save(str(out_path))
    return out_path


# ---------------------------------------------------------------- 화면 요청 연결
def api_get(conn, name, q, ctx):
    basis, limits = ctx.get('basis', 'accept'), ctx.get('limits')
    if name == 'overview':
        return dict(overview(conn, basis), recent=recent_events(conn))
    if name == 'certs':
        return dict(items=certs(conn, q.get('q') or None), summary=alloc_summary(conn, basis))
    if name == 'cert':
        return cert_detail(conn, int(q['id']), basis)
    if name == 'alloc/tickets':
        return dict(items=alloc_tickets(conn, basis, q.get('q') or None, only_open=q.get('open') == '1'), summary=alloc_summary(conn, basis))
    if name == 'alloc/suggest':
        return alloc_suggest(conn, int(q['cert']), basis)
    if name == 'prod':
        return dict(items=prod_lots(conn, q.get('q') or None, q.get('from') or None, q.get('to') or None), rawStockG=sum(x['remainG'] for x in raw_lots(conn)))
    if name == 'prod/detail':
        return prod_detail(conn, int(q['id']))
    if name == 'prod/plan':
        return prod_plan(conn, q.get('t'), q.get('until') or None)
    if name == 'ship':
        return dict(items=shipments(conn, q.get('q') or None, q.get('from') or None, q.get('to') or None, q.get('contract') or None),
                    productStockG=sum(x['remainG'] for x in prod_lots(conn, only_open=True)))
    if name == 'ship/detail':
        return ship_detail(conn, int(q['id']), basis)
    if name == 'ship/plan':
        return ship_plan(conn, q.get('t'), q.get('until') or None, q.get('product') or None)
    if name == 'quality':
        return dict(items=quality_list(conn, limits), limits=limits or {},
                    items_def=[dict(key=k, name=n, unit=u, limitKey=lk, dir=d) for k, n, u, lk, d in QUALITY_ITEMS], kinds=list(TARGET_KINDS))
    if name == 'contracts':
        return dict(items=contracts(conn, q.get('q') or None), products=list(PRODUCTS))
    if name == 'contract':
        return contract_detail(conn, int(q['id']))
    raise KeyError(name)


def api_post(conn, name, j, ctx):
    who, basis, limits = ctx['who'], ctx.get('basis', 'accept'), ctx.get('limits')
    if name == 'cert/add':
        return cert_add(conn, j, who)
    if name == 'cert/update':
        return cert_update(conn, int(j['id']), j, who)
    if name == 'cert/void':
        return cert_void(conn, int(j['id']), j.get('reason'), who)
    if name == 'alloc/add':
        if j.get('items'):
            return allocate_many(conn, int(j['certId']), j['items'], who, basis, j.get('note') or '')
        return allocate(conn, int(j['certId']), int(j['ticketId']), j.get('qtyT'), who, basis, j.get('note') or '', j.get('requestKey') or None)
    if name == 'alloc/reverse':
        return alloc_reverse(conn, int(j['id']), j.get('reason'), who, basis)
    if name == 'prod/add':
        return prod_add(conn, j, who)
    if name == 'prod/void':
        return prod_void(conn, int(j['id']), j.get('reason'), who)
    if name == 'ship/add':
        return ship_add(conn, j, who)
    if name == 'ship/arrive':
        return ship_arrive(conn, int(j['id']), j.get('arriveT'), j.get('arriveDate'), who)
    if name == 'ship/void':
        return ship_void(conn, int(j['id']), j.get('reason'), who)
    if name == 'quality/add':
        return dict(id=quality_add(conn, j, who))
    if name == 'quality/void':
        return dict(ok=quality_void(conn, int(j['id']), j.get('reason'), who))
    if name == 'contract/save':
        return contract_save(conn, j, who)
    if name == 'billing/add':
        return dict(id=billing_add(conn, j, who))
    if name == 'receipt/add':
        return dict(id=receipt_add(conn, j, who))
    if name == 'billing/void':
        return dict(ok=money_void(conn, 'billing', int(j['id']), j.get('reason'), who))
    if name == 'receipt/void':
        return dict(ok=money_void(conn, 'receipt', int(j['id']), j.get('reason'), who))
    raise KeyError(name)


# ---------------------------------------------------------------- 연습용 예시 자료
DEMO_TICKETS = [   # 가상 자료(실제 업체·차량·현장 아님): 영업일, 전표번호, 차량, 총중량, 공차, 납품업체, 소재지
    ('2026-11-02', 'D001', '예시차01', 38200, 14200, '예시원목', '예시군 가상면 보기리 산1'),
    ('2026-11-02', 'D002', '예시차02', 39400, 14400, '예시원목', '예시군 가상면 보기리 산1'),
    ('2026-11-03', 'D003', '예시차01', 37900, 14200, '예시원목', '예시군 가상면 보기리 산1'),
    ('2026-11-04', 'D004', '예시차03', 40100, 15100, '보기임업', '예시군 시험면 연습리 산22'),
    ('2026-11-05', 'D005', '예시차02', 38800, 14400, '예시원목', '예시군 가상면 보기리 산1'),
    ('2026-11-06', 'D006', '예시차03', 39600, 15100, '보기임업', '예시군 시험면 연습리 산22'),
    ('2026-11-09', 'D007', '예시차01', 38000, 14200, '예시원목', '예시군 가상면 보기리 산1'),
    ('2026-11-10', 'D008', '예시차03', 40500, 15100, '보기임업', '예시군 시험면 연습리 산22'),
]


def seed_demo(led, who):
    """연습용 자료에만 가상 예시(입고 → 증명 배분 → 생산 → 출고 → 품질 → 계약·청구·수금)를 넣는다."""
    import csv
    import io
    import tempfile
    from pathlib import Path
    from . import intake
    if not led.demo:
        raise ValueError('예시 자료는 연습용 자료에만 넣을 수 있습니다.')
    conn = ensure(led.connect())
    try:
        if _one(conn, "SELECT 1 FROM biomass_cert WHERE cert_no LIKE '예시-%'"):
            raise ValueError('예시 자료가 이미 들어 있습니다. 다시 넣으려면 연습용 자료를 비운 뒤에 하세요.')
    finally:
        conn.close()
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator='\r\n')
    w.writerow(['사업장', '계근대', '영업일', '전표번호', '차량', '총중량', '공차중량', '순중량', '단위', '납품업체', '소재지', '품목'])
    for d, no, plate, gross, tare, sup, origin in DEMO_TICKETS:
        w.writerow(['예시공장', '1호', d, no, plate, gross, tare, gross - tare, 'kg', sup, origin, '원목(예시)'])
    path = Path(tempfile.mkdtemp(prefix='mui-demo-')) / '예시_원재료입고.csv'
    path.write_bytes(buf.getvalue().encode('utf-8-sig'))
    table = intake.read_table(path)
    ins = intake.inspect(table)
    sh = next(s for s in ins['sheets'] if s['name'] == ins['sheet'])
    intake.commit(led, path, path.name, table, sh['name'], dict(headerRow=sh['headerRow'], mapping=dict(sh['mapping'])), who=who)
    conn = ensure(led.connect())
    try:
        tid = {r['ticket_no']: r['id'] for r in conn.execute("SELECT id, ticket_no FROM weigh_ticket WHERE site='예시공장'").fetchall()}
        c1 = cert_add(conn, dict(certNo='예시-증명-001', issueDate='2026-11-12', periodStart='2026-11-01', periodEnd='2026-11-30', site='예시군 가상면 보기리 산1',
                                 collector='예시원목', applicant='예시 신청인', qtyT='100', note='가상 예시'), who)
        c2 = cert_add(conn, dict(certNo='예시-증명-002', issueDate='2026-11-14', periodStart='2026-11-01', periodEnd='2026-11-30', site='예시군 시험면 연습리 산22',
                                 collector='보기임업', applicant='예시 신청인', qtyT='60', note='가상 예시'), who)
        for no, qty in [('D001', '24'), ('D002', '25'), ('D003', '23.7'), ('D005', '17.3')]:
            allocate(conn, c1['id'], tid[no], qty, who)
        for no, qty in [('D004', '25'), ('D006', '24.5')]:
            allocate(conn, c2['id'], tid[no], qty, who)
        k1 = contract_save(conn, dict(code='예시-계약-A', customer='예시발전', contractor='예시 계약자', item='목재펠릿', destination='예시 발전소', qtyT='300',
                                      unitPrice='300000', startDate='2026-11-01', endDate='2027-01-31'), who)
        prod_add(conn, dict(prodDate='2026-11-05', line='1라인', outputT='42', inputT='72.7'), who)
        prod_add(conn, dict(prodDate='2026-11-07', line='1라인', outputT='29', inputT='49.4'), who)
        prod_add(conn, dict(prodDate='2026-11-11', line='2라인', outputT='28.5', inputT='48.5'), who)
        ships = []
        for d, plate, net, arr in [('2026-11-06', '예시출고01', '24.5', '24.46'), ('2026-11-08', '예시출고02', '25.1', '25.08'), ('2026-11-10', '예시출고01', '21', '21.02'),
                                   ('2026-11-12', '예시출고02', '24.6', None)]:
            ships.append(ship_add(conn, dict(shipDate=d, contractId=k1['id'], plateNo=plate, carrier='예시운송', netT=net, arriveT=arr), who))
        lots = prod_lots(conn)
        quality_add(conn, dict(testDate='2026-11-06', targetKind='생산로트', targetId=lots[-1]['id'], lab='자체(예시)', moisture='8.9', ash='1.6', lhv='4320', fines='0.7',
                               durability='97.8', bulk='655'), who)
        quality_add(conn, dict(testDate='2026-11-12', targetKind='생산로트', targetId=lots[0]['id'], lab='자체(예시)', moisture='9.4', ash='1.8', lhv='4280', fines='0.9',
                               durability='97.5', bulk='648'), who)
        b = billing_add(conn, dict(contractId=k1['id'], month='2026-11', date='2026-11-30', qtyT='70.56', supply='21168000', docReport=True, docCert=True, docStatement=True), who)
        receipt_add(conn, dict(contractId=k1['id'], billingId=b, date='2026-12-05', amount='12000000', note='가상 예시'), who)
        return dict(tickets=len(tid), certs=2, lots=3, shipments=len(ships), contracts=1)
    finally:
        conn.close()
