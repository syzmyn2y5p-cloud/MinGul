"""4.0.13 원재료 입고 보고서 엑셀(일일 보고 · 거래처·현장별 · 일자별 · 월별 현황 · 계근 전표).

밍굴 12-16 17:47: 엑셀 받기를 보고서 모양으로(단가·톤수, 현장·거래처), 'DB·읽기 전용·파일' 같은 말은 빼고,
1차·2차 시각을 모두 채우고, 일일 보고를 만든다. 17:48 생산현황(원재료현황) 엑셀 모양을 참고한다.
계근 전표는 cas_db405.view, 단가는 prices409(원재료팀 구매현황), 제품 출고는 product412.view를 쓴다.
"""
import datetime as dt
import io
import re
import time
from pathlib import Path

from . import cas_db405 as db

WEEK = '월화수목금토일'
NAVY, GREY, SUB, PINK = '1F3A5F', 'F2F2F2', 'E8EEF5', 'FDE9EF'
T_FMT, W_FMT, KG_FMT, P_FMT = '#,##0.00', '#,##0', '#,##0', '#,##0'
NOTE = '계근 수치는 일보 마감 대조 전이라 잠정입니다. 단가는 원재료팀 구매현황 기준(부가세 제외 공급가)이고, 구매현황에 아직 없는 전표는 추정 단가입니다.'


def _d(s):
    return dt.date.fromisoformat(s)


def _wd(s):
    return WEEK[_d(s).weekday()]


def price_label(x):
    if x.get('price'):
        if x.get('priceSure'):
            return '확정'
        return '반영 전(추정)' if x.get('pricePending') else '추정'
    if str(x.get('cat1') or '').startswith('연료용'):
        return '연료용 단가 미등록'
    return '단가 없음'


def _kgnum(s):
    if s in (None, '', '-'):
        return None
    try:
        return float(str(s).replace(',', ''))
    except ValueError:
        return None


# ---------------------------------------------------------------- 묶기
class Acc:
    __slots__ = ('n', 'g', 'amt', 'pg', 'first', 'last')

    def __init__(self):
        self.n = self.g = self.amt = self.pg = 0
        self.first = self.last = ''

    def add(self, x):
        self.n += 1
        self.g += x['acceptG']
        if x.get('price'):
            self.amt += x.get('amount') or 0
            self.pg += x['acceptG']
        a, b = _times(x)
        if a and (not self.first or a < self.first):
            self.first = a
        if b and b > self.last:
            self.last = b
        return self

    @property
    def t(self):
        return round(self.g / 1e6, 2)

    @property
    def avg(self):
        return round(self.amt / (self.pg / 1e6)) if self.pg else None


def _times(x):
    """(1차, 2차) 계근 시각. 카스에 1·2차가 뒤바뀌어 적힌 전표(2026년 3건)도 먼저 잰 시각을 1차로."""
    a, b = x.get('grossAt') or '', x.get('tareAt') or ''
    return (a, b) if not a or not b or a <= b else (b, a)


def _group(rows, key):
    out = {}
    for x in rows:
        out.setdefault(key(x), Acc()).add(x)
    return out


def _cat(x):
    c = x.get('cat1') or '(빈칸)'
    return '연료용' if c.startswith('연료용') and c != '연료용펠릿' else c


def _order_cat(k):
    return ({'미이용': 0, '연료용': 1, '연료용펠릿': 2}.get(k, 9), k)


# ---------------------------------------------------------------- 생산현황(밍굴 생산현황 엑셀, 있으면)
def production(home=None):
    """바탕화면 '1.에코에너지원 자료'·'3.에코에너지원 보고' 아래 '생산현황' 엑셀 최신본에서 월생산량·가동일수·월판매량을 읽는다."""
    home = Path(home or Path.home())
    roots = []
    for d in (home / 'OneDrive' / 'Desktop', home / 'Desktop', home / 'OneDrive' / '바탕 화면'):
        for n in ('1.에코에너지원 자료', '3.에코에너지원 보고'):
            if (d / n).is_dir():
                roots.append(d / n)
    files = []
    for r in roots:
        try:
            for p in r.rglob('*생산현황*.xls*'):
                if p.name.startswith('~$') or len(p.relative_to(r).parts) > 4:
                    continue
                files.append(p)
        except OSError:
            continue
    if not files:
        return None
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    from openpyxl import load_workbook
    for p in files[:3]:
        try:
            wb = load_workbook(p, read_only=True, data_only=True)
        except Exception:  # noqa: BLE001
            continue
        try:
            ws = next((wb[n] for n in wb.sheetnames if '생산' in n), None)
            if ws is None:
                continue
            grid = [list(r) for r in ws.iter_rows(min_row=1, max_row=60, max_col=30, values_only=True)]
        finally:
            wb.close()
        cols = {}
        for row in grid:
            hit = {i: int(m[1]) for i, v in enumerate(row) if isinstance(v, str) and (m := re.fullmatch(r'\s*(\d{1,2})월\s*', v))}
            if len(hit) >= 3:
                cols = hit
                break
        if not cols:
            continue
        out = {}
        for row in grid:
            name = next((str(v).strip() for v in row[:4] if isinstance(v, str) and v.strip() in ('월생산량', '가동일수', '월판매량', '재고')), None)
            if name and name not in out:
                out[name] = {mo: (float(row[i]) if isinstance(row[i], (int, float)) else None) for i, mo in cols.items() if i < len(row)}
        if out.get('월생산량'):
            y = re.search(r'(20\d\d)', p.name)
            return dict(year=y[1] if y else None, name=p.name, rows=out)
    return None


# ---------------------------------------------------------------- 엑셀 꾸미기
class Sheet:
    def __init__(self, wb, title, widths, first=False):
        self.ws = wb.active if first else wb.create_sheet()
        self.ws.title = title
        for i, w in enumerate(widths, 1):
            from openpyxl.utils import get_column_letter
            self.ws.column_dimensions[get_column_letter(i)].width = w
        self.cols = len(widths)
        self.r = 1
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        self.F, self.P, self.A = Font, PatternFill, Alignment
        thin = Side(style='thin', color='A6A6A6')
        self.B = Border(left=thin, right=thin, top=thin, bottom=thin)
        ws = self.ws
        ws.sheet_view.showGridLines = False
        ws.page_setup.orientation = 'landscape'
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_options.horizontalCentered = True
        ws.page_margins.left = ws.page_margins.right = 0.4

    def title(self, text, sub=''):
        ws = self.ws
        ws.merge_cells(start_row=self.r, start_column=1, end_row=self.r, end_column=self.cols)
        c = ws.cell(self.r, 1, text)
        c.font = self.F(bold=True, size=16, color=NAVY)
        c.alignment = self.A(horizontal='center', vertical='center')
        ws.row_dimensions[self.r].height = 30
        self.r += 1
        if sub:
            ws.merge_cells(start_row=self.r, start_column=1, end_row=self.r, end_column=self.cols)
            c = ws.cell(self.r, 1, sub)
            c.font = self.F(size=10, color='595959')
            c.alignment = self.A(horizontal='center')
            self.r += 1
        self.r += 1

    def note(self, text, color='7F7F7F'):
        self.ws.merge_cells(start_row=self.r, start_column=1, end_row=self.r, end_column=self.cols)
        c = self.ws.cell(self.r, 1, text)
        c.font = self.F(size=9, color=color)
        c.alignment = self.A(wrap_text=True, vertical='top')
        self.ws.row_dimensions[self.r].height = 26
        self.r += 1

    def section(self, text):
        self.r += 1
        c = self.ws.cell(self.r, 1, '■ ' + text)
        c.font = self.F(bold=True, size=12, color=NAVY)
        self.r += 1

    def head(self, cells, spans=None):
        """cells: 머리글(None = 위 묶음 머리와 두 줄 합침). spans: [(시작열, 끝열, 글)] 묶음 머리."""
        ws = self.ws
        if spans:
            for a, b, text in spans:
                tall = all(i - 1 >= len(cells) or cells[i - 1] is None for i in range(a, b + 1))
                for col in range(a, b + 1):
                    self._hcell(self.r, col, text if col == a else None)
                    if tall:
                        self._hcell(self.r + 1, col, None)
                if b > a or tall:
                    ws.merge_cells(start_row=self.r, start_column=a, end_row=self.r + (1 if tall else 0), end_column=b)
            self.r += 1
        for i, h in enumerate(cells, 1):
            if h is None:
                continue
            self._hcell(self.r, i, h)
        self.r += 1

    def _hcell(self, r, col, text):
        c = self.ws.cell(r, col, text)
        c.font = self.F(bold=True, color='FFFFFF', size=10)
        c.fill = self.P('solid', fgColor=NAVY)
        c.alignment = self.A(horizontal='center', vertical='center', wrap_text=True)
        c.border = self.B

    def row(self, values, fmts=None, kind=''):
        ws = self.ws
        for i, v in enumerate(values, 1):
            c = ws.cell(self.r, i, v)
            c.border = self.B
            f = (fmts or [None] * len(values))[i - 1] if fmts and i - 1 < len(fmts) else None
            if f and isinstance(v, (int, float)):
                c.number_format = f
                c.alignment = self.A(horizontal='right')
            elif isinstance(v, str):
                c.alignment = self.A(horizontal='left', vertical='center', wrap_text=len(v) > 24)
            if kind == 'sub':
                c.fill = self.P('solid', fgColor=SUB)
                c.font = self.F(bold=True)
            elif kind == 'total':
                c.fill = self.P('solid', fgColor=PINK)
                c.font = self.F(bold=True)
            elif kind == 'grey':
                c.fill = self.P('solid', fgColor=GREY)
        self.r += 1

    def empty(self, text='해당 없음'):
        self.ws.merge_cells(start_row=self.r, start_column=1, end_row=self.r, end_column=self.cols)
        c = self.ws.cell(self.r, 1, text)
        c.alignment = self.A(horizontal='center')
        c.font = self.F(color='7F7F7F')
        c.border = self.B
        self.r += 1


def _money_cells(a):
    return [a.n or None, a.t if a.g else None, a.avg, a.amt or None]


M4 = [W_FMT, T_FMT, P_FMT, W_FMT]


# ---------------------------------------------------------------- 시트
def _daily(wb, ok, day, outs, first):
    y0, m0 = day[:4] + '-01-01', day[:7] + '-01'
    today = [x for x in ok if x['date'] == day]
    month = [x for x in ok if m0 <= x['date'] <= day]
    year = [x for x in ok if y0 <= x['date'] <= day]
    s = Sheet(wb, '일일 보고', [22, 34] + [15] * 12, first=first)
    s.title('에코에너지원 원재료 입고 일일 보고',
            f'기준일 {day} ({_wd(day)}) · 작성 {time.strftime("%Y-%m-%d %H:%M")}')
    # 요약
    s.section('입고 요약 (당일 · 이번 달 누계 · 올해 누계)')
    s.head([None, None, '대수', '입고량(톤)', '평균단가(원/톤)', '금액(원)', '대수', '입고량(톤)', '평균단가(원/톤)', '금액(원)', '대수', '입고량(톤)', '평균단가(원/톤)', '금액(원)'],
           spans=[(1, 2, '구분'), (3, 6, f'당일 {day[5:]}'), (7, 10, f'{int(day[5:7])}월 누계'), (11, 14, f'{day[:4]}년 누계')])
    cats = sorted({_cat(x) for x in year}, key=_order_cat)
    gs = [_group(rows, _cat) for rows in (today, month, year)]
    for k in cats:
        cells = [k, '']
        for g in gs:
            cells += _money_cells(g.get(k, Acc()))
        s.row(cells, [None, None] + M4 * 3)
        s.ws.merge_cells(start_row=s.r - 1, start_column=1, end_row=s.r - 1, end_column=2)
    cells = ['합계', '']
    for rows in (today, month, year):
        a = Acc()
        for x in rows:
            a.add(x)
        cells += _money_cells(a)
    s.row(cells, [None, None] + M4 * 3, 'total')
    s.ws.merge_cells(start_row=s.r - 1, start_column=1, end_row=s.r - 1, end_column=2)

    # 품목별
    s.section('품목별 입고 (원재료현황 방식)')
    s.head([None, None, '대수', '입고량(톤)', '투입비율(%)', '단가(원/톤)', '금액(원)', '대수', '입고량(톤)', '단가(원/톤)', '금액(원)'],
           spans=[(1, 1, '구분'), (2, 2, '품목'), (3, 7, '당일'), (8, 11, '이번 달 누계')])
    td = _group(today, lambda x: (_cat(x), db.item_group(x)))
    mo = _group(month, lambda x: (_cat(x), db.item_group(x)))
    tg = sum(x['acceptG'] for x in today) or 1
    for c in sorted({k[0] for k in mo}, key=_order_cat):
        keys = sorted((k for k in mo if k[0] == c), key=lambda k: -mo[k].g)
        for k in keys:
            a, b = td.get(k, Acc()), mo[k]
            s.row([c, k[1], a.n or None, a.t if a.g else None, round(a.g * 100 / tg, 1) if a.g else None, a.avg, a.amt or None] + _money_cells(b),
                  [None, None, W_FMT, T_FMT, '0.0', P_FMT, W_FMT] + M4)
        a, b = Acc(), Acc()
        for x in today:
            if _cat(x) == c:
                a.add(x)
        for x in month:
            if _cat(x) == c:
                b.add(x)
        s.row([c + ' 계', '', a.n or None, a.t if a.g else None, round(a.g * 100 / tg, 1) if a.g else None, a.avg, a.amt or None] + _money_cells(b),
              [None, None, W_FMT, T_FMT, '0.0', P_FMT, W_FMT] + M4, 'sub')

    # 거래처·현장
    s.section(f'당일 거래처 · 현장별 입고 ({day})')
    s.head(['거래처', '현장(소재지)', '대수', '입고량(톤)', '단가(원/톤)', '금액(원)', '품목', '첫 1차 계근', '마지막 2차 계근', '단가 구분'])
    if not today:
        s.empty('당일 입고 없음')
    sup = _group(today, lambda x: x['supplier'])
    for name in sorted(sup, key=lambda k: -sup[k].g):
        rows = [x for x in today if x['supplier'] == name]
        sites = _group(rows, lambda x: x.get('origin') or '(현장 미기재)')
        for site in sorted(sites, key=lambda k: -sites[k].g):
            a = sites[site]
            rr = [x for x in rows if (x.get('origin') or '(현장 미기재)') == site]
            items = ', '.join(sorted({x['item'] for x in rr}))
            labels = ', '.join(sorted({price_label(x) for x in rr}))
            s.row([name, site] + _money_cells(a) + [items, a.first[11:16], a.last[11:16], labels], [None, None] + M4)
        if len(sites) > 1:
            a = sup[name]
            s.row([name + ' 계', ''] + _money_cells(a) + ['', a.first[11:16], a.last[11:16], ''], [None, None] + M4, 'sub')
    if today:
        a = Acc()
        for x in today:
            a.add(x)
        s.row(['당일 합계', ''] + _money_cells(a) + ['', a.first[11:16], a.last[11:16], ''], [None, None] + M4, 'total')

    # 제품 출고
    if outs is not None:
        s.section('당일 제품 출고 (공장 출고 계근)')
        s.head(['납품처', '', '대수', '출고량(톤)', f'{int(day[5:7])}월 누계(톤)', f'{day[:4]}년 누계(톤)'])
        s.ws.merge_cells(start_row=s.r - 1, start_column=1, end_row=s.r - 1, end_column=2)
        od = [t for t in outs if t['date'] == day]
        om = [t for t in outs if m0 <= t['date'] <= day]
        oy = [t for t in outs if y0 <= t['date'] <= day]
        names = sorted({t['customer'] for t in oy}, key=lambda c: -sum(t['grams'] for t in oy if t['customer'] == c))
        for c in names:
            n = sum(1 for t in od if t['customer'] == c)
            s.row([c, '', n or None, round(sum(t['grams'] for t in od if t['customer'] == c) / 1e6, 2) if n else None,
                   round(sum(t['grams'] for t in om if t['customer'] == c) / 1e6, 2), round(sum(t['grams'] for t in oy if t['customer'] == c) / 1e6, 2)],
                  [None, None, W_FMT, T_FMT, T_FMT, T_FMT])
            s.ws.merge_cells(start_row=s.r - 1, start_column=1, end_row=s.r - 1, end_column=2)
        s.row(['합계', '', len(od), round(sum(t['grams'] for t in od) / 1e6, 2), round(sum(t['grams'] for t in om) / 1e6, 2), round(sum(t['grams'] for t in oy) / 1e6, 2)],
              [None, None, W_FMT, T_FMT, T_FMT, T_FMT], 'total')
        s.ws.merge_cells(start_row=s.r - 1, start_column=1, end_row=s.r - 1, end_column=2)
    s.r += 1
    s.note('※ ' + NOTE + ' 대수는 계근 전표 수, 입고량은 실중량(감량 뺀 값)입니다.')
    s.ws.print_title_rows = None
    return dict(tickets=len(today), grams=sum(x['acceptG'] for x in today))


def _period(wb, ok, f, t, outs):
    rows = [x for x in ok if f <= x['date'] <= t]
    s = Sheet(wb, '거래처·현장별', [26, 34, 9, 13, 14, 16, 30, 10])
    s.title('원재료 입고 거래처 · 현장별 현황', f'기간 {f} ~ {t} · 작성 {time.strftime("%Y-%m-%d %H:%M")}')
    s.head(['거래처', '현장(소재지)', '대수', '입고량(톤)', '평균단가(원/톤)', '금액(원)', '품목', '구분'])
    sup = _group(rows, lambda x: x['supplier'])
    for name in sorted(sup, key=lambda k: -sup[k].g):
        rr = [x for x in rows if x['supplier'] == name]
        sites = _group(rr, lambda x: (x.get('origin') or '(현장 미기재)'))
        for site in sorted(sites, key=lambda k: -sites[k].g):
            r2 = [x for x in rr if (x.get('origin') or '(현장 미기재)') == site]
            s.row([name, site] + _money_cells(sites[site]) + [', '.join(sorted({db.item_group(x) for x in r2})), ', '.join(sorted({_cat(x) for x in r2}))],
                  [None, None] + M4)
        s.row([name + ' 계', f'현장 {len(sites)}곳'] + _money_cells(sup[name]) + ['', ''], [None, None] + M4, 'sub')
    a = Acc()
    for x in rows:
        a.add(x)
    s.row(['합계', f'거래처 {len(sup)}곳'] + _money_cells(a) + ['', ''], [None, None] + M4, 'total')
    s.ws.freeze_panes = 'A5'
    s.ws.print_title_rows = '4:4'

    s = Sheet(wb, '일자별', [12, 6, 9, 13, 13, 13, 14, 16, 13, 9])
    s.title('원재료 입고 일자별 현황', f'기간 {f} ~ {t}')
    s.head(['일자', '요일', '대수', '미이용(톤)', '연료용(톤)', '합계(톤)', '평균단가(원/톤)', '금액(원)', '제품 출고(톤)', '출고 대수'])
    days = _group(rows, lambda x: x['date'])
    od = {}
    for o in outs or []:
        if f <= o['date'] <= t:
            d = od.setdefault(o['date'], [0, 0])
            d[0] += o['grams']
            d[1] += 1
    tot = [0, 0, 0, 0, 0, 0]
    for d in sorted(set(days) | set(od)):
        rr = [x for x in rows if x['date'] == d]
        a = days.get(d, Acc())
        w = sum(x['acceptG'] for x in rr if _cat(x) == '미이용')
        fu = a.g - w
        o = od.get(d, [0, 0])
        s.row([d, _wd(d), a.n, round(w / 1e6, 2), round(fu / 1e6, 2), a.t, a.avg, a.amt or None, round(o[0] / 1e6, 2) if o[1] else None, o[1] or None],
              [None, None, W_FMT, T_FMT, T_FMT, T_FMT, P_FMT, W_FMT, T_FMT, W_FMT], 'grey' if _wd(d) in '토일' else '')
        for i, v in enumerate((a.n, w, fu, o[0], o[1], a.amt)):
            tot[i] += v
    a = Acc()
    for x in rows:
        a.add(x)
    s.row(['합계', '', tot[0], round(tot[1] / 1e6, 2), round(tot[2] / 1e6, 2), a.t, a.avg, a.amt or None, round(tot[3] / 1e6, 2), tot[4]],
          [None, None, W_FMT, T_FMT, T_FMT, T_FMT, P_FMT, W_FMT, T_FMT, W_FMT], 'total')
    s.ws.freeze_panes = 'A5'
    s.ws.print_title_rows = '4:4'


def _tickets(wb, ok, f, t):
    rows = sorted((x for x in ok if f <= x['date'] <= t), key=lambda x: (x['date'], x.get('tareAt') or '', x['ticketNo']))
    heads = ['일자', '전표번호', '1차 계근 시각', '2차 계근 시각', '거래처', '현장(소재지)', '구분', '분류', '품목',
             '총중량(kg)', '공차(kg)', '감량(kg)', '실중량(kg)', '실중량(톤)', '단가(원/톤)', '금액(원)', '단가 구분', '단가 근거']
    s = Sheet(wb, '계근 전표', [11, 9, 18, 18, 22, 30, 9, 11, 14, 11, 11, 9, 11, 10, 11, 13, 12, 24])
    s.title('원재료 입고 계근 전표', f'기간 {f} ~ {t} · {len(rows):,}건')
    s.head(heads)
    top = s.r - 1
    fm = [None, None, None, None, None, None, None, None, None, KG_FMT, KG_FMT, KG_FMT, KG_FMT, T_FMT, P_FMT, W_FMT]
    ws = s.ws
    NUMCOLS = [i for i, f in enumerate(fm, 1) if f]
    for x in rows:
        t1, t2 = _times(x)
        vals = [x['date'], int(x['ticketNo']) if str(x['ticketNo']).isdigit() else x['ticketNo'], t1, t2,
                x['supplier'], x.get('origin') or '', x.get('cat1') or '', x.get('cat2') or '', x.get('item') or '',
                _kgnum(x.get('grossKg')), _kgnum(x.get('tareKg')), _kgnum(x.get('deductKg')), x['acceptG'] / 1000, round(x['acceptG'] / 1e6, 3),
                x.get('price'), x.get('amount'), price_label(x), _basis(x)]
        ws.append(vals)                               # 전표 수가 많아(한 해 약 3만) 테두리 없이 빠르게 쓴다
        for i in NUMCOLS:
            c = ws.cell(s.r, i)
            if c.value is not None:
                c.number_format = fm[i - 1]
        s.r += 1
    a = Acc()
    for x in rows:
        a.add(x)
    s.row(['합계', f'{a.n:,}건', '', '', '', '', '', '', '', None, None, None, a.g / 1000, a.t, a.avg, a.amt or None, '', ''], fm, 'total')
    ws.freeze_panes = ws.cell(top + 1, 3)
    ws.auto_filter.ref = f'A{top}:R{s.r - 2}'
    ws.print_title_rows = f'{top}:{top}'
    return len(rows)


def _basis(x):
    b = str(x.get('priceBasis') or '')
    return '원재료팀 구매현황' if b.startswith('구매현황') and x.get('priceSure') else b.replace('구매현황 대상 아님(연료용)', '연료용 단가표 필요')


def _monthly(wb, ok, year, outs, prod):
    rows = [x for x in ok if x['date'][:4] == year]
    s = Sheet(wb, '월별 현황', [12, 18, 12] + [11] * 12 + [13])
    s.title(f'{year}년 월별 원재료 입고 · 제품 출고 현황', '원재료현황 방식(투입량·단가·금액) · 금액은 부가세 제외 공급가')
    months = [f'{m}월' for m in range(1, 13)]
    fm = [None, None, None] + [T_FMT] * 13
    keys = sorted({(_cat(x), db.item_group(x)) for x in rows}, key=lambda k: (_order_cat(k[0]), k[1]))
    by = {}
    for x in rows:
        by.setdefault((_cat(x), db.item_group(x)), {}).setdefault(int(x['date'][5:7]), Acc()).add(x)
    cm = {}
    for x in rows:
        cm.setdefault(_cat(x), {}).setdefault(int(x['date'][5:7]), Acc()).add(x)
    allm = {}
    for x in rows:
        allm.setdefault(int(x['date'][5:7]), Acc()).add(x)

    def block(name, unit, get, fmt, total='sum'):
        s.section(name)
        s.head(['구분', '품목', '단위'] + months + ['합계' if total == 'sum' else '연간'])
        for k in keys:
            vals = [get(by[k].get(m)) for m in range(1, 13)]
            s.row([k[0], k[1], unit] + vals + [_tot(by[k], get, total)], [None, None, None] + [fmt] * 13)
        for c in sorted(cm, key=_order_cat):
            vals = [get(cm[c].get(m)) for m in range(1, 13)]
            s.row([c + ' 계', '', unit] + vals + [_tot(cm[c], get, total)], [None, None, None] + [fmt] * 13, 'sub')
        vals = [get(allm.get(m)) for m in range(1, 13)]
        s.row(['합계', '', unit] + vals + [_tot(allm, get, total)], [None, None, None] + [fmt] * 13, 'total')

    block('입고량', '톤', lambda a: a.t if a else None, T_FMT)
    block('단가 (단가 있는 전표 가중평균)', '원/톤', lambda a: a.avg if a else None, P_FMT, total='avg')
    block('금액', '원', lambda a: (a.amt or None) if a else None, W_FMT)
    block('대수', '대', lambda a: a.n if a else None, W_FMT)

    s.section('제품 생산 · 출고')
    s.head(['구분', '항목', '단위'] + months + ['합계'])
    om = {}
    for o in outs or []:
        if o['date'][:4] == year:
            d = om.setdefault(int(o['date'][5:7]), [0, 0])
            d[0] += o['grams']
            d[1] += 1
    vals = [round(om[m][0] / 1e6, 2) if m in om else None for m in range(1, 13)]
    s.row(['제품 출고', '공장 출고 계근', '톤'] + vals + [round(sum(v or 0 for v in vals), 2)], fm)
    vals = [om[m][1] if m in om else None for m in range(1, 13)]
    s.row(['제품 출고', '출고 대수', '대'] + vals + [sum(v or 0 for v in vals)], [None, None, None] + [W_FMT] * 13)
    note = ''
    if prod and (prod.get('year') in (None, year)):
        for key, label, f in (('월생산량', '월생산량', T_FMT), ('가동일수', '가동일수', '0.0'), ('월판매량', '월판매량(생산현황)', T_FMT)):
            r = prod['rows'].get(key)
            if r:
                vals = [r.get(m) for m in range(1, 13)]
                s.row(['생산현황', label, '일' if key == '가동일수' else '톤'] + vals + [round(sum(v or 0 for v in vals), 2)], [None, None, None] + [f] * 13, 'grey')
        pr = prod['rows'].get('월생산량') or {}
        vals = []
        for m in range(1, 13):
            a, p = allm.get(m), pr.get(m)
            vals.append(round(p / (a.g / 1e6) * 100, 1) if a and a.g and p else None)
        s.row(['수율', '생산량 ÷ 원재료 입고', '%'] + vals + [None], [None, None, None] + ['0.0'] * 13, 'grey')
        note = f"생산량·가동일수는 '{prod['name']}'에서 읽었습니다. 수율은 같은 달 원재료 입고량(계근) 기준이라 투입량 기준 수율과 다를 수 있습니다."
    else:
        note = "생산량: 바탕화면 '1.에코에너지원 자료' 아래 '생산현황' 엑셀이 있으면 월생산량·가동일수·수율을 함께 넣습니다."
    s.r += 1
    s.note('※ ' + NOTE + ' ' + note)
    s.ws.freeze_panes = 'D1'


def _tot(d, get, how):
    if how == 'avg':
        a = Acc()
        for v in d.values():
            a.amt += v.amt
            a.pg += v.pg
        return a.avg
    vals = [get(v) for v in d.values()]
    vals = [v for v in vals if isinstance(v, (int, float))]
    return round(sum(vals), 2) if vals else None


# ---------------------------------------------------------------- 진입
def latest_day(v):
    return max((x['date'] for x in v['ok']), default=time.strftime('%Y-%m-%d'))


def build(store, date_from=None, date_to=None, home=None):
    """보고서 엑셀 바이트와 이름. 기간이 없으면 마지막 입고일 하루. 일일 보고는 기간 끝 날짜 기준."""
    v = db.view(store)
    if not v:
        return None, None
    ok = [x for x in v['ok'] if x['date'] >= '2015']
    t = date_to or (date_from if date_from else latest_day(v))
    f = date_from or t
    if f > t:
        f, t = t, f
    last = latest_day(v)
    day = min(t, last) if t >= f else t
    try:
        from . import product412
        pv = product412.view(store)
        outs = pv['ok'] if pv else None
    except Exception:  # noqa: BLE001  출고를 못 읽어도 입고 보고는 만든다
        outs = None
    try:
        prod = production(home)
    except Exception:  # noqa: BLE001
        prod = None
    from openpyxl import Workbook
    wb = Workbook()
    _daily(wb, ok, day, outs, first=True)
    _period(wb, ok, f, t, outs)
    _monthly(wb, ok, day[:4], outs, prod)
    _tickets(wb, ok, f, t)
    wb.properties.creator = '에코에너지원'
    wb.properties.title = '원재료 입고 보고'
    b = io.BytesIO()
    wb.save(b)
    name = f'원재료입고_일일보고_{day.replace("-", "")}.xlsx' if f == t else f'원재료입고_보고_{f.replace("-", "")}-{t.replace("-", "")}.xlsx'
    return b.getvalue(), name
