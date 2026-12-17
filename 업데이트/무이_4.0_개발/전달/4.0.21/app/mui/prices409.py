"""4.0.9 원재료 입고 단가 연결(밍굴 12-16 15:39 "각 단가랑 업체별 … 통계내기가 편하니까").

카스 계근 DB에는 단가·금액 열이 없다(메인 컴퓨터 1번 재실행 결과, 12-16 15:47).
그래서 원재료팀이 이미 만드는 엑셀에서 단가를 찾아 DB 전표에 붙인다.

- 읽는 곳: 바탕화면 '3.에코에너지원 보고\\에코에너지원 단가 자료', '1.에코에너지원 자료\\원재료 구매현황',
  '1.에코에너지원 자료\\26년원재료팀자료'(+ 설정.json '단가폴더'에 더한 폴더). 원본 엑셀은 읽기만 한다.
- 읽는 표: 머리줄에 거래처(업체명)와 단가가 함께 있는 표. 구매현황(전표마다 한 줄), 월 마감자료, 입고계획 진행현황,
  네고·단가협의 표가 여기에 맞는다. 매출·부산물·미지급·세금계산서·운송비 파일은 읽지 않는다.
- 차량번호·기사 열은 읽지 않는다. 남기는 값은 날짜(월)·업체·소재지·품목·분류·수량·단가·금액뿐이다.
- 화면 '단가표'에 사람이 넣은 단가가 가장 먼저다(보관함 cas331\\단가표409.json).

전표 하나에 붙는 단가 순서
 1. 단가표(사람이 넣은 것)          → 확정
 2. 구매현황 같은 날·같은 업체·같은 실중량 → 확정(그 줄의 공급가 금액 사용)
 3. 같은 업체·같은 현장(지번)·같은 품목, 같은 달 마감 → 확정
 4. 같은 업체·같은 현장, 지난 단가     → 추정
 5. 같은 업체·같은 품목, 1년 안 최근 단가 → 추정
 6. 없음 → '단가 없음'(통계에 단가 있는 중량 비율로 따로 보임)
금액 = 실중량(t) × 단가, 부가세 빼고(공급가). 구매현황 줄과 맞으면 그 줄의 ①+② 금액.
"""
import datetime as dt
import json
import os
import re
import threading
import time
from pathlib import Path

VERSION = '4.0.15'
KEY = '단가폴더'
MAX_DEPTH = 6
SKIP_PATH = re.compile(r'매출|부산물|미지급|대금|지출계획|재고수불|세금계산서|계산서|운송비|운반비|톱밥|~\$')
SKIP_SHEET = re.compile(r'피벗|갑지|요약|체크리스트|설정|기준$')
LO, HI = 10000, 400000            # 원/톤, 이 밖이면 단가로 보지 않음
ITEMS = ('가지목', '가지칩', '잡목칩', '파쇄칩', '원목칩', '목피', '잡목', '펠릿', '톱밥')
_LOCK = threading.Lock()
_MLOCK = threading.Lock()          # 단가표 저장(폴더 읽기와 따로)
_SCAN = {}                         # 폴더 목록을 다시 훑은 시각
_INDEX = {}                        # 경로 → (지문, 색인)


# ---------------------------------------------------------------- 위치
def _base(store):
    from . import cas331
    b = cas331.location(store)
    b.mkdir(parents=True, exist_ok=True)
    return b


def cache_path(store):
    return _base(store) / 'prices409.json'


def manual_path(store):
    return _base(store) / '단가표409.json'


def default_folders():
    home = Path.home()
    out = []
    for desk in (home / 'OneDrive' / 'Desktop', home / 'Desktop', home / 'OneDrive' / '바탕 화면'):
        for rel in ('3.에코에너지원 보고/에코에너지원 단가 자료', '1.에코에너지원 자료/원재료 구매현황', '1.에코에너지원 자료/26년원재료팀자료'):
            p = desk / rel
            if p.is_dir():
                out.append(p)
    return out


def folders():
    extra = []
    try:
        from . import library
        extra = [Path(str(x).strip()) for x in (library.load_settings().get(KEY) or []) if str(x).strip()]
    except Exception:
        extra = []
    seen, res = set(), []
    for p in list(default_folders()) + extra:
        k = os.path.normcase(os.path.abspath(str(p)))
        if k not in seen and Path(p).is_dir():
            seen.add(k)
            res.append(Path(p))
    return res


# ---------------------------------------------------------------- 글자 정리
def vendor_key(v):
    s = re.sub(r'\(주\)|㈜|주식회사|유한회사|\(유\)|\s+', '', str(v or ''))
    return s


def item_key(v):
    s = re.sub(r'\s+', '', str(v or ''))
    fire = '산불' if re.search(r'화재|산불', s) else ''        # 산불피해목은 단가가 따로라 나눈다
    for k in ITEMS:
        if k in s:
            return fire + k
    return s


_LOT = re.compile(r'(?<![가-힣])([가-힣]{1,5}[리동가])\s*(산\s*\d+(?:-\d+)?|\d+(?:-\d+)?)')


def site_keys(v):
    """지번 열쇠(리·동 + 번지)들과 리·동 이름들. '산65, 산108'처럼 여러 지번도 모두."""
    s = re.sub(r'([시군구면읍])(?=[가-힣])', r'\1 ', str(v or ''))          # 붙여 쓴 '대산면운교리'도 나눔
    s = re.sub(r'번지|외\s*\d*\s*필지|외\s*\d+', ',', s)
    lots, places = set(), set()
    last = None
    for part in re.split(r'[,/·]|및', s):
        m = _LOT.search(part)
        if m:
            last = m.group(1)
            lots.add(m.group(1) + re.sub(r'\s+', '', m.group(2)))
            places.add(m.group(1))
        elif last:
            n = re.match(r'\s*\(?(산?\s*\d+(?:-\d+)?)', part)
            if n:
                lots.add(last + re.sub(r'\s+', '', n.group(1)))
    if not places:
        for m in re.finditer(r'(?<![가-힣])([가-힣]{1,5}[리동])(?![가-힣])', s):
            places.add(m.group(1))
    return lots, places


def _num(v):
    if v is None or v == '':
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(',', '').strip())
    except ValueError:
        return None


def _h(v):
    return re.sub(r'\s+', '', str(v or ''))


# ---------------------------------------------------------------- 표 읽기
def _grid(cells):
    from openpyxl.utils.cell import coordinate_from_string, column_index_from_string
    rows = {}
    for ref, (val, _f) in cells.items():
        col, r = coordinate_from_string(ref)
        rows.setdefault(r, {})[column_index_from_string(col)] = val
    return rows


def _columns(head):
    """머리줄 → 쓰는 열 번호. 차량번호·기사 열은 고르지 않는다."""
    m = {}
    for c, v in head.items():
        h = _h(v)
        if not h or re.search(r'차량|기사|운전|전화|연락', h):
            continue
        def put(k):
            m.setdefault(k, c)
        if h in ('거래처', '업체명', '업체', '거래처명', '납품업체'):
            put('v')
        elif h.startswith('소재지') and '변경' not in h:
            put('s')
        elif h == '현장주소':
            put('s')
        elif h in ('시,군', '시군', '지역'):
            put('r')
        elif h in ('소분류', '납품품목'):
            put('i')
        elif h == '품목':
            put('i2')
        elif h == '중분류':
            m['c'] = c
        elif h == '대분류':
            put('c')
        elif h.startswith('적용시점') or h == '적용일':
            put('from')
        elif h == '날짜' or h == '입고일' or h == '일자':
            put('d')
        elif h == '월' or h == '입고월' or h == '수집신청월':
            put('mo')
        elif h == '입고년':
            put('yr')
        elif h.startswith('입고수량') or h.startswith('수량(톤)'):
            put('q')
        elif h == '실중량':
            put('w')
        elif h == '1차시간':
            put('t1')
        elif h.startswith('계약단가'):
            put('u_contract')
        elif h.startswith('도입단가'):
            put('u_buy')
        elif h.startswith('협의단가'):
            put('u_nego')
        elif h.startswith('가지/잡목단가'):
            put('u_wood')
        elif h.startswith('칩/운반단가'):
            put('u_chip')
        elif h.startswith('단가(원/톤)') or h == '단가':
            put('u')
        elif h.startswith('①+②'):
            put('a')
    return m


def _year(texts, path):
    for t in texts:
        m = re.search(r'(20\d\d)\s*년?', str(t or ''))
        if m:
            return int(m.group(1))
        m = re.search(r'(?<!\d)(\d\d)\s*년', str(t or ''))
        if m:
            return 2000 + int(m.group(1))
    for part in reversed(Path(path).parts):
        m = re.search(r'(?<!\d)(20\d\d)(?!\d)', part) or re.search(r'(?<!\d)(\d\d)\.(\d\d)(?!\d)', part) or re.search(r'(?<!\d)(\d\d)년', part)
        if m:
            y = int(m.group(1))
            return y if y > 2000 else 2000 + y
    return None


def _month_of(v):
    m = re.search(r'(\d{1,2})', str(v or ''))
    if m and 1 <= int(m.group(1)) <= 12:
        return int(m.group(1))
    return None


def _price(row, col):
    for k in ('u_contract', 'u_buy', 'u_nego', 'u'):
        if k in col:
            n = _num(row.get(col[k]))
            if n and LO <= n <= HI:
                return n
    s = sum(_num(row.get(col[k])) or 0 for k in ('u_wood', 'u_chip') if k in col)
    return s if LO <= s <= HI else None


def read_book(path):
    """엑셀 하나 → 단가 줄 목록. 줄 = dict(k, p, d, v, s, i, c, q, u, a, w, t1, f)."""
    from . import readers
    books = readers.workbook_sheets(path)
    titles = list(books)
    has_all = any('전체' in t for t in titles)
    out = []
    fname = Path(path).name
    for title, sh in books.items():
        if SKIP_SHEET.search(title) or (has_all and re.search(r'(대한|에코)\s*$', title) and '전체' not in title):
            continue
        rows = _grid(sh.get('cells') or {})
        if not rows:
            continue
        top = sorted(rows)[:14]
        hr = None
        for r in top:
            hs = [_h(v) for v in rows[r].values()]
            if any(h in ('거래처', '업체명', '업체', '거래처명', '납품업체') for h in hs) and any('단가' in h for h in hs):
                hr = r
                break
        if hr is None:
            continue
        col = _columns(rows[hr])
        if 'v' not in col:
            continue
        titles_above = [v for r in sorted(rows) if r < hr for v in rows[r].values()] + [title, fname]
        year = _year(titles_above, path)
        head_month = None
        for v in rows[hr].values():                   # '07월' 처럼 머리줄 첫 칸에 달이 있는 마감자료
            if re.fullmatch(r'\d{1,2}월', _h(v)):
                head_month = _month_of(v)
        if head_month is None:
            m = re.search(r'(\d{1,2})\s*월', ' '.join(str(t) for t in titles_above if t))
            head_month = _month_of(m.group(1)) if m else None
        kind = 'ticket' if 'w' in col and 'd' in col else 'rule' if 'from' in col else 'plan' if 'yr' in col else 'nego' if 'u_nego' in col else 'month'
        last_from = ''
        vendor = last_site = ''
        for r in sorted(rows):
            if r <= hr:
                continue
            row = rows[r]
            first = ' '.join(_h(row[c]) for c in sorted(row)[:3])
            if '합계' in first or '소계' in first:
                continue
            v = str(row.get(col['v']) or '').strip()
            carry = kind in ('plan', 'rule') and not v
            if carry:
                v = vendor                              # 진행현황은 같은 업체·현장이면 이름을 비워 둔다
            if not v or v in ('합계', '소계') or '무상' in str(row.get(col.get('s')) or ''):
                continue
            vendor = v
            u = _price(row, col)
            if not u:
                continue
            day = ''
            d = row.get(col['d']) if 'd' in col else None
            if isinstance(d, dt.datetime):
                day = d.date().isoformat()
            elif isinstance(d, dt.date):
                day = d.isoformat()
            elif isinstance(d, (int, float)) and 36000 < d < 60000:
                day = (dt.date(1899, 12, 30) + dt.timedelta(days=int(d))).isoformat()      # 날짜 서식이 빠진 엑셀 일련번호
            elif d and re.match(r'20\d\d-\d\d-\d\d', str(d)):
                day = str(d)[:10]
            period = day[:7]
            if kind == 'rule':                         # '2026.03.10부터' · '26.03.12부터(신규현장부터)' · 빈칸 = 윗줄
                fm = re.search(r'(20\d\d|\d\d)[.\-/년]\s*(\d{1,2})[.\-/월]\s*(\d{1,2})', str(row.get(col['from']) or ''))
                if fm:
                    yy = int(fm.group(1)); yy = yy if yy > 2000 else 2000 + yy
                    last_from = '%04d-%02d-%02d' % (yy, int(fm.group(2)), int(fm.group(3)))
                day = last_from
                period = day[:7]
                if not day:
                    continue
            if not period:
                y = year
                if 'yr' in col:
                    y = _year([row.get(col['yr'])], path) or year
                mo = _month_of(row.get(col['mo'])) if 'mo' in col else None
                mo = mo or head_month
                if y and mo:
                    period = '%04d-%02d' % (y, mo)
                elif y:
                    period = '%04d-01' % y
            if not period:
                continue
            site = str(row.get(col['s']) or row.get(col.get('r')) or '').strip() if 's' in col or 'r' in col else ''
            if carry and not site:
                site = last_site
            last_site = site
            item = str(row.get(col.get('i')) or row.get(col.get('i2')) or '').strip()
            w = _num(row.get(col['w'])) if 'w' in col else None
            t1 = row.get(col['t1']) if 't1' in col else None
            if isinstance(t1, (dt.time, dt.datetime)):
                t1 = t1.strftime('%H:%M')
            elif t1:
                t1 = str(t1)[:5]
            q = _num(row.get(col['q'])) if 'q' in col else None
            a = _num(row.get(col['a'])) if 'a' in col else None
            out.append(dict(k=kind, p=period, d=day, v=v, s=site[:80], i=item[:20], c=str(row.get(col.get('c')) or '')[:20],
                            q=q, u=round(u), a=round(a) if a else None, w=w, t1=t1 or '', f=fname, sh=title[:30]))
    return out


# ---------------------------------------------------------------- 폴더 훑기(백그라운드, 바뀐 파일만)
def _files():
    res = []
    for root in folders():
        base_depth = len(root.parts)
        for dirpath, dirnames, filenames in os.walk(root):
            if len(Path(dirpath).parts) - base_depth >= MAX_DEPTH:
                dirnames[:] = []
            dirnames[:] = [d for d in dirnames if not SKIP_PATH.search(d)]
            for n in filenames:
                if n.lower().endswith(('.xlsx', '.xlsm', '.xls')) and not SKIP_PATH.search(n):
                    res.append(Path(dirpath) / n)
    return res


def _load(path, default):
    try:
        return json.loads(Path(path).read_text('utf-8'))
    except (OSError, ValueError):
        return default


def _save(path, obj):
    tmp = Path(str(path) + '.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False), 'utf-8')
    os.replace(tmp, path)


def refresh(store, budget=20.0, rescan=600):
    """바뀐 단가 파일만 다시 읽는다(한 번에 budget초까지). 원본은 열기만 한다."""
    with _LOCK:
        cp = cache_path(store)
        cache = _load(cp, {'version': VERSION, 'files': {}, 'scanAt': 0})
        if cache.get('version') != VERSION:
            cache = {'version': VERSION, 'files': {}, 'scanAt': 0}
        now = time.time()
        key = str(cp)
        listing = _SCAN.get(key)
        if not listing or now - listing[0] > rescan:
            try:
                listing = (now, [str(p) for p in _files()])
            except OSError:
                listing = (now, [])
            _SCAN[key] = listing
        files = cache['files']
        alive = set(listing[1])
        changed = False
        for k in [k for k in files if k not in alive]:
            files.pop(k)
            changed = True
        start = time.time()
        pending = 0
        order = []                                     # 4.0.11: 구매현황 → 최근에 고친 파일 순서로 읽는다(설치 직후에도 최신 단가 먼저)
        for p in listing[1]:
            try:
                order.append((0 if '구매현황' in os.path.basename(p) else 1, -os.stat(p).st_mtime, p))
            except OSError:
                pass
        order.sort()
        for _, _, p in order:
            try:
                st = os.stat(p)
            except OSError:
                continue
            sig = [int(st.st_mtime), st.st_size]
            old = files.get(p)
            if old and old.get('sig') == sig:
                continue
            if time.time() - start > budget:
                pending += 1
                continue
            try:
                rows = read_book(p)
                err = ''
            except Exception as e:  # noqa: BLE001  읽지 못한 파일은 이유만 남기고 넘어간다
                rows, err = [], type(e).__name__
            files[p] = dict(sig=sig, rows=rows, err=err)
            changed = True
        cache['scanAt'] = now
        cache['pending'] = pending
        if changed or not cp.exists():
            _save(cp, cache)
        return dict(files=len(files), pending=pending, rows=sum(len(f['rows']) for f in files.values()))


# ---------------------------------------------------------------- 사람이 넣는 단가표
def manual(store):
    return _load(manual_path(store), {'rows': []}).get('rows') or []


def manual_add(store, row):
    v = str(row.get('supplier') or '').strip()[:60]
    if not v:
        raise ValueError('업체를 적어 주세요.')
    try:
        u = float(str(row.get('price') or '').replace(',', ''))
    except ValueError:
        raise ValueError('단가는 숫자로 적어 주세요(원/톤).')
    if not LO <= u <= HI:
        raise ValueError(f'단가는 톤당 {LO:,}~{HI:,}원 사이로 적어 주세요.')
    start = str(row.get('from') or '').strip()[:10]
    if start and not re.fullmatch(r'20\d\d-\d\d-\d\d', start):
        raise ValueError('적용 시작일은 2026-03-01 처럼 적어 주세요.')
    end = str(row.get('to') or '').strip()[:10]
    if end and not re.fullmatch(r'20\d\d-\d\d-\d\d', end):
        raise ValueError('적용 끝일은 2026-03-31 처럼 적어 주세요.')
    with _MLOCK:
        data = _load(manual_path(store), {'rows': []})
        rid = '%x' % int(time.time() * 1000)
        data.setdefault('rows', []).append(dict(id=rid, supplier=v, item=str(row.get('item') or '').strip()[:20],
                                                origin=str(row.get('origin') or '').strip()[:80], start=start, end=end,
                                                price=round(u), note=str(row.get('note') or '').strip()[:80],
                                                at=dt.datetime.now().strftime('%Y-%m-%d %H:%M')))
        _save(manual_path(store), data)
    return rid


def manual_delete(store, rid):
    with _MLOCK:
        data = _load(manual_path(store), {'rows': []})
        before = len(data.get('rows') or [])
        data['rows'] = [r for r in data.get('rows') or [] if r.get('id') != rid]
        _save(manual_path(store), data)
    return before != len(data['rows'])


# ---------------------------------------------------------------- 색인과 붙이기
def stamp(store):
    sig = []
    for p in (cache_path(store), manual_path(store)):
        try:
            st = p.stat()
            sig.append((int(st.st_mtime_ns), st.st_size))
        except OSError:
            sig.append(None)
    return (VERSION, tuple(sig))


class Index:
    def __init__(self, rows, man):
        self.man = []
        for r in man:
            lots, places = site_keys(r.get('origin'))
            self.man.append((vendor_key(r['supplier']), item_key(r.get('item')) if r.get('item') else '', lots, places, r))
        self.tickets = {}
        self.site = {}
        self.vi = {}
        self.rules = {}
        self.times = {}
        for r in rows:
            vk = vendor_key(r['v'])
            ik = item_key(r['i'])
            if r['k'] == 'rule':                       # 구매현황 '메모'의 단가조정(적용일부터)
                self.rules.setdefault((vk, ik), []).append((r['d'], r))
                continue
            if r['k'] == 'ticket' and r['d'] and r.get('w'):
                if r['w'] > 0:                          # 반품(음수) 줄은 전표와 맞추지 않는다
                    self.tickets.setdefault((r['d'], vk), []).append(r)
                    if r['t1']:
                        self.times.setdefault((r['d'], r['t1']), []).append(r)
            lots, _places = site_keys(r['s'])
            for lot in lots:
                self.site.setdefault((vk, lot), []).append((r['p'], ik, r))
            self.vi.setdefault((vk, ik), []).append((r['p'], r))
        for d in (self.site, self.vi, self.rules):
            for k in d:
                d[k].sort(key=lambda x: x[0])
        self.lastTicket = max((d for d, _v in self.tickets), default='')   # 4.0.11: 구매현황에 들어온 마지막 날
        self.files = len({r['f'] for r in rows})
        self.rows = len(rows)

    def find(self, x):
        """전표(dict) → (단가, 금액 또는 None, 근거, 확정 여부, 출처)."""
        vk = vendor_key(x['supplier'])
        ik = item_key(x['item'])
        day = x['date']
        lots, places = site_keys(x['origin'])
        best = None
        for mv, mi, ml, mp, r in self.man:
            if mv != vk or (mi and mi != ik) or (r.get('start') and r['start'] > day) or (r.get('end') and r['end'] < day):
                continue
            if r.get('origin') and not ((ml and ml & lots) or (not ml and mp and mp & places)):
                continue
            # 4.0.21: ‘연료용잡목’ 단가가 미이용 ‘잡목’ 전표에 붙지 않게(이름을 줄이면 둘 다 ‘잡목’이 된다)
            if mi and ('연료용' in str(r.get('item') or '')) != ('연료용' in str(x['item'] or '')):
                continue
            score = (bool(r.get('origin')), bool(mi), r.get('start') or '')
            if best is None or score > best[0]:
                best = (score, r)
        if best:
            r = best[1]
            return r['price'], None, '단가표', True, (r.get('note') or '화면 단가표')
        kg = x['acceptG'] / 1000
        t1 = (x.get('grossAt') or '')[11:16]
        same = self.tickets.get((day, vk), ())
        for r in same:                                 # 같은 날·업체·실중량(10kg 안), 1차 시각이 있으면 시각도
            if abs((r['w'] or 0) - kg) <= 10 and (not r['t1'] or not t1 or r['t1'] == t1):
                self.last = r
                return r['u'], r['a'], '구매현황', True, r['f']
        fuel = str(x.get('cat1') or '').startswith('연료용')
        if not fuel and not getattr(self, 'noShift', False):
            # 4.0.15: 원재료팀이 하루 앞뒤 날짜로 적은 전표(같은 업체·실중량 10kg 안, 후보가 하나일 때만)
            d0 = dt.date.fromisoformat(day) if day else None
            near = []
            for k in (-1, 1):
                if not d0:
                    break
                d1 = (d0 + dt.timedelta(days=k)).isoformat()
                near += [r for r in self.tickets.get((d1, vk), ()) if abs((r['w'] or 0) - kg) <= 10]
            if len(near) == 1 and not any(abs((r['w'] or 0) - kg) <= 10 for r in same):
                r = near[0]
                self.last = r
                return r['u'], r['a'], '구매현황(날짜 하루 차이)', True, f"{r['f']} · 구매현황 날짜 {r['d']}"
        for r in () if fuel else same:                 # 같은 날·업체·1차 시각(구매현황에서 감량을 고친 전표). 연료용은 중량이 맞을 때만
            if t1 and r['t1'] == t1:
                return r['u'], round(kg / 1000 * r['u']), '구매현황(중량 다름)', True, f"{r['f']} · 구매현황 실중량 {r['w']:,.0f}kg"
        for r in self.times.get((day, t1), ()) if t1 and not fuel else ():   # 같은 날·1차 시각·실중량, 업체 이름만 다름
            if abs((r['w'] or 0) - kg) <= 10:
                return r['u'], r['a'], '구매현황(업체 이름 다름)', True, f"{r['f']} · 구매현황 업체 {r['v']}"
        if fuel:
            # 4.0.11: 연료용 잡목·수입 펠릿은 원재료팀 구매현황(미이용) 범위 밖 → 미이용 단가로 추정하지 않는다
            return None, None, '구매현황 대상 아님(연료용)', False, ''
        month = day[:7]
        hit = None
        for lot in lots:
            for p, i, r in self.site.get((vk, lot), ()):
                if p > month:
                    break
                same_item = (i == ik)
                cand = (same_item, p, r)
                if hit is None or (cand[0], cand[1]) > (hit[0], hit[1]):
                    hit = cand
        if hit and hit[0] and hit[1] == month:
            r = hit[2]
            return r['u'], None, '마감·현장 단가', True, f"{r['f']} ({hit[1]})"
        rule = None
        for start, r in self.rules.get((vk, ik), ()):
            if start > day:
                break
            rule = r
        if rule:
            return rule['u'], None, '업체 단가 조정(적용일부터)', False, f"{rule['f']} · {rule['sh']} ({rule['d']}부터)"
        if hit:
            same_item, p, r = hit
            sure = same_item and p == month
            return r['u'], None, ('마감·현장 단가' if sure else '같은 현장 지난 단가'), sure, f"{r['f']} ({p})"
        lo = (dt.date.fromisoformat(day) - dt.timedelta(days=366)).isoformat()[:7] if day else ''
        last = None
        for p, r in self.vi.get((vk, ik), ()):
            if p > month:
                break
            if p >= lo:
                last = (p, r)
        if last:
            p, r = last
            return r['u'], None, '같은 업체·품목 최근 단가', False, f"{r['f']} ({p})"
        return None, None, '단가 없음', False, ''


_IDX = {}


def index(store):
    st = stamp(store)
    hit = _IDX.get(str(store))
    if hit and hit[0] == st:
        return hit[1]
    cache = _load(cache_path(store), {'files': {}})
    rows = [r for f in (cache.get('files') or {}).values() for r in f.get('rows') or []]
    idx = Index(rows, manual(store))
    _IDX[str(store)] = (st, idx)
    return idx


def attach(store, items):
    """정상 전표 목록에 단가·금액을 붙인다(제자리). 바뀐 것이 없으면 다시 하지 않는다."""
    idx = index(store)
    used, late = set(), []
    for x in items:
        idx.last = None
        u, a, basis, sure, src = idx.find(x)
        if idx.last is not None:
            if basis == '구매현황(날짜 하루 차이)':
                late.append((x, id(idx.last)))
            else:
                used.add(id(idx.last))
        x['price'] = u
        x['amount'] = (a if a else round(x['acceptG'] / 1e6 * u)) if u else None
        x['priceBasis'] = basis
        x['priceSure'] = sure
        x['priceSrc'] = src
        # 4.0.11: 구매현황 마지막 날 뒤의 전표는 아직 원재료팀 마감 전 → '추정' 대신 '반영 전'으로 보인다
        x['pricePending'] = bool(u and not sure and idx.lastTicket and x['date'] > idx.lastTicket)
    for x, rid in late:                                # 같은 날 전표가 이미 쓴 구매현황 줄이면 하루 차이 매칭은 취소
        if rid in used:
            idx.noShift = True
            u, a, basis, sure, src = idx.find(x)
            idx.noShift = False
            x.update(price=u, amount=(a if a else round(x['acceptG'] / 1e6 * u)) if u else None, priceBasis=basis, priceSure=sure, priceSrc=src,
                     pricePending=bool(u and not sure and idx.lastTicket and x['date'] > idx.lastTicket))
            continue
        used.add(rid)
    try:
        from . import price415
        price415.track(store, items)
    except Exception:  # noqa: BLE001
        pass
    return idx


def sources(store):
    cache = _load(cache_path(store), {'files': {}})
    files = cache.get('files') or {}
    used = []
    for p, f in files.items():
        if f.get('rows') or f.get('err'):
            ps = sorted({r['p'] for r in f.get('rows') or []})
            used.append(dict(file=Path(p).name, folder=Path(p).parent.name, rows=len(f.get('rows') or []), err=f.get('err') or '',
                             first=ps[0] if ps else '', last=ps[-1] if ps else ''))
    used.sort(key=lambda r: (r['last'], r['rows']), reverse=True)
    return dict(folders=[str(p) for p in folders()], files=len(files), withPrices=sum(1 for u in used if u['rows']), list=used[:300],
                pending=cache.get('pending', 0), scanAt=cache.get('scanAt', 0))
