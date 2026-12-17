"""등록한 업무 서식의 저장된 수치를 검사한다. 파일은 읽기만 한다."""
import datetime, re, zipfile, threading, os, secrets
from collections import Counter, defaultdict
from pathlib import Path
import xml.etree.ElementTree as ET

def col_num(letters):
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


def split(ref):
    m = re.match(r'([A-Z]+)(\d+)', ref)
    return int(m.group(2)), col_num(m.group(1))


def compact(v):
    return re.sub(r'\s+', '', str(v if v is not None else ''))


def num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        t = re.sub(r'[,\s]|ton|톤|㎥|m3|ha|본|대|kg', '', v, flags=re.I)
        try:
            return float(t)
        except ValueError:
            return None
    return None


def as_date(v):
    """yymmdd 숫자·엑셀 날짜 일련번호·글자 날짜를 날짜로."""
    if v in (None, ''):
        return None
    if isinstance(v, (int, float)):
        n = int(v)
        if 200101 <= n <= 351231:
            try:
                return datetime.date(2000 + n // 10000, n // 100 % 100, n % 100)
            except ValueError:
                return None
        if 20200101 <= n <= 20351231:
            try:
                return datetime.date(n // 10000, n // 100 % 100, n % 100)
            except ValueError:
                return None
        if 40000 < n < 60000:
            return datetime.date(1899, 12, 30) + datetime.timedelta(days=n)
        return None
    m = re.search(r'(20\d\d)\D{1,3}(\d{1,2})\D{1,3}(\d{1,2})', str(v))
    if m:
        try:
            return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.fullmatch(r'\s*(\d\d)[.\-/](\d{1,2})[.\-/](\d{1,2})\.?\s*', str(v))
    if m:
        try:
            return datetime.date(2000 + int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    return None


def date_style(v):
    if v in (None, ''):
        return 'blank'
    if isinstance(v, (int, float)):
        n = int(v)
        if 200101 <= n <= 351231:
            return 'yymmdd 숫자'
        if 40000 < n < 60000:
            return '엑셀 날짜'
        return '숫자 기타'
    s = str(v).strip()
    if re.fullmatch(r'20\d\d\.\d\d\.\d\d\.?', s):
        return 'YYYY.MM.DD 글자'
    if re.fullmatch(r'20\d\d-\d\d-\d\d', s):
        return 'YYYY-MM-DD 글자'
    if re.fullmatch(r'\d\d\.\d\d\.\d\d\.?', s):
        return 'YY.MM.DD 글자'
    return '글자 기타'


class Sheet:
    def __init__(self, raw):
        self.name = raw['name']
        self.cells = {}
        for ref, v in raw['cells'].items():
            try:
                self.cells[split(ref)] = v[0]
            except Exception:
                pass
        self.rows = defaultdict(dict)
        for (r, c), v in self.cells.items():
            self.rows[r][c] = v

    def get(self, ref):
        return self.cells.get(split(ref))

    def right_of(self, r, c, stop=None):
        """같은 줄에서 c 오른쪽 첫 값."""
        for cc in sorted(self.rows.get(r, {})):
            if cc > c and (stop is None or cc < stop):
                v = self.rows[r][cc]
                if v not in (None, ''):
                    return cc, v
        return None, None

    def find(self, pattern, rows=range(1, 60), cols=range(1, 12)):
        for r in rows:
            for c in sorted(self.rows.get(r, {})):
                if c in cols and re.search(pattern, compact(self.rows[r][c])):
                    return r, c
        return None, None


def read_form(a):
    out = {}
    r, c = a.find(r'^자치단체')
    if r:
        out['authority'] = compact(a.right_of(r, c)[1])
    r, c = a.find(r'^허가\(신고\)또는매각.?산림사업번호')
    if r:
        cc, v = a.right_of(r, c)
        out['permitNo'] = compact(v)
        r2, c2 = a.find(r'^허가\(신고\)또는매각.?산림사업일자', rows=[r])
        if r2:
            out['permitDateRaw'] = a.right_of(r2, c2)[1]
            if cc and cc >= c2:
                out['permitNo'] = ''
    r, c = a.find(r'^임산물소재지')
    if r:
        out['site'] = str(a.right_of(r, c)[1] or '').strip()
    r, c = a.find(r'^벌채목적')
    if r:
        marks = ''
        for rr in range(r, r + 3):
            for cc in sorted(a.rows.get(rr, {})):
                if cc > c:
                    marks += str(a.rows[rr][cc])
        out['purposeChecked'] = re.findall(r'\[\s*[√vV✓○Oo●■]\s*\]\s*([가-힣ㆍ·\s]+?)(?=\[|$)', marks)
        out['purposeChecked'] = [compact(x) for x in out['purposeChecked']]
    r, c = a.find(r'^작업종')
    if r:
        cc, v = a.right_of(r, c)
        out['workType'] = compact(v)
        r2, c2 = a.find(r'^수종$', rows=[r])
        if r2:
            out['species'] = compact(a.right_of(r2, c2)[1])
    r, c = a.find(r'^수집면적\(ha\)')
    if r:
        cc, v = a.right_of(r, c)
        out['areaHa'] = num(v)
        r2, c2 = a.find(r'^본수\(본\)', rows=[r])
        if r2:
            out['count'] = num(a.right_of(r2, c2)[1])
    r, c = a.find(r'^미이용산림바이오매스\(톤\)')
    if r:
        out['plannedTon'] = num(a.rows.get(r + 1, {}).get(c))
        r0, c0 = a.find(r'^원목\(㎥\)', rows=[r])
        if r0:
            out['logM3'] = num(a.rows.get(r + 1, {}).get(c0))
    r, c = a.find(r'^미이용산림바이오매스수집승인번호')
    if r:
        cc, v = a.right_of(r, c)
        out['approvalNo'] = compact(v)
        r2, c2 = a.find(r'^미이용산림바이오매스수집승인일자', rows=[r])
        if r2:
            out['approvalDateRaw'] = a.right_of(r2, c2)[1]
    r, c = a.find(r'^수집기간')
    if r:
        vals = [a.rows[r][cc] for cc in sorted(a.rows[r]) if cc > c and cc < 12]
        text = ' '.join(str(v) for v in vals)
        ds = []
        for v in vals:
            if isinstance(v, (int, float)):
                d = as_date(v)
                if d:
                    ds.append(d)
            else:
                for m in re.finditer(r'(20\d\d)\D{1,3}(\d{1,2})\D{1,3}(\d{1,2})', str(v)):
                    try:
                        ds.append(datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
                    except ValueError:
                        pass
        out['periodText'] = text
        out['period'] = [str(d) for d in ds[:2]]
    r, c = a.find(r'^합계$', rows=range(15, 40))
    if r:
        vals = a.rows.get(r + 1, {})
        out['total'] = num(vals.get(c))
        r1, c1 = a.find(r'^침엽수(?:\(부산물\))?$', rows=[r])
        r2, c2 = a.find(r'^활엽수(?:\(부산물\))?$', rows=[r])
        out['conifer'] = num(vals.get(c1)) if c1 else None
        out['broadleaf'] = num(vals.get(c2)) if c2 else None
        r3, c3 = a.find(r'^재적\(㎥\)', rows=[r - 1, r])
        out['volume'] = num(vals.get(c3)) if c3 else None
    r, c = a.find(r'^목재펠릿$', rows=range(18, 45))
    if r:
        cc, v = a.right_of(r, c)
        r2, c2 = a.find(r'^목재칩$', rows=[r])
        out['pellet'] = num(v) if (cc and (not c2 or cc < c2)) else None
        if r2:
            out['chip'] = num(a.right_of(r2, c2)[1])
    for rr in range(20, 45):
        v = a.rows.get(rr, {}).get(1)
        if isinstance(v, str) and re.fullmatch(r'20\d\d년\d*월\d*일', compact(v)):
            m = re.fullmatch(r'(20\d\d)년(\d*)월(\d*)일', compact(v))
            out['written'] = dict(year=m.group(1), month=m.group(2), day=m.group(3))
    # 오른쪽 보조칸
    h = {}
    r, c = a.find(r'^무게톤$', rows=range(1, 20), cols=range(12, 24))
    if r:
        h['permitTon'] = num(a.rows[r].get(c + 1))
        h['coniferPlan'] = num(a.rows[r].get(c + 2))
        h['broadPlan'] = num(a.rows[r].get(c + 3))
        h['coniferRatio'] = num(a.rows.get(r + 1, {}).get(c + 2))
        h['broadRatio'] = num(a.rows.get(r + 1, {}).get(c + 3))
    r, c = a.find(r'^최대인증가능톤수', rows=range(1, 20), cols=range(12, 24))
    if r:
        h['maxTon'] = num(a.right_of(r, c)[1])
    r, c = a.find(r'^수집면적\(m2\)', rows=range(1, 20), cols=range(12, 24))
    if r:
        h['areaM2'] = num(a.right_of(r, c)[1])
    out['helper'] = h
    return out


def read_weigh(m):
    r0, c0 = m.find(r'^계량일자$', rows=range(1, 6), cols=range(1, 16))
    if not r0:
        return None
    heads = {compact(v): c for c, v in m.rows[r0].items()}
    col = lambda *names: next((heads[n] for n in names if n in heads), None)
    cd, c1, c2, cl, cn, cs = col('계량일자'), col('1차중량'), col('2차중량'), col('감량'), col('실중량'), col('소재지')
    ck = col('납품품목')
    rows = []
    r = r0 + 1
    while r < r0 + 400:
        vals = m.rows.get(r, {})
        d = as_date(vals.get(cd)) if cd else None
        net = num(vals.get(cn)) if cn else None
        if d is None and net is None:
            # 합계표 시작 또는 빈 줄
            if any(isinstance(v, str) and ('합계' in v or '입고량' in v) for v in vals.values()):
                break
            if not vals and all(not m.rows.get(r + k) for k in range(1, 4)):
                break
            r += 1
            continue
        if d is not None and net is not None:
            rows.append(dict(date=d, w1=num(vals.get(c1)) if c1 else None, w2=num(vals.get(c2)) if c2 else None,
                             loss=num(vals.get(cl)) if cl else None, net=net,
                             site=str(vals.get(cs) or '').strip() if cs else '', item=compact(vals.get(ck)) if ck else ''))
        r += 1
    return rows


def read_contract(c):
    out = {}
    r, col = c.find(r'^임산물소재지', rows=range(1, 12), cols=range(1, 14))
    if r:
        vals = c.rows.get(r + 1, {})
        heads = {compact(v): cc for cc, v in c.rows[r].items()}
        out['site'] = str(vals.get(col) or '').strip()
        for name, key in (('면적(ha)', 'areaHa'), ('예정수량(ton)', 'plannedTon')):
            for h, cc in heads.items():
                if h.replace(' ', '') == name:
                    out[key] = num(vals.get(cc))
    for rr in range(10, 30):
        for cc, v in c.rows.get(rr, {}).items():
            t = compact(v)
            if t.startswith('2.허가번호'):
                out['approvalNo'] = compact(c.right_of(rr, cc)[1]) or t.split(':')[-1]
            if t.startswith('3.계약일자'):
                raw = c.right_of(rr, cc)[1]
                out['contractDateRaw'] = raw if raw not in (None, '') else t.split(':')[-1]
    return out


def close(a, b, tol=0.011):
    return a is not None and b is not None and abs(a - b) <= tol


def province_style(site):
    s = (site or '').strip()
    m = re.match(r'(전북특별자치도|전라북도|전북|전라남도|전남|경상남도|경남|경상북도|경북|충청남도|충남|충청북도|충북|강원특별자치도|강원도|강원|경기도|경기|광주광역시|광주|세종특별자치시|세종|대전광역시|대전|제주특별자치도|제주)', s)
    if not m:
        return '시도 없음' if s else '빈칸'
    return '줄임' if len(m.group(1)) == 2 else '정식'


def _cert(sheets):
    form = read_form(Sheet(sheets['1.발급신청서']))
    weigh = read_weigh(Sheet(sheets['6.계측증명서'])) if '6.계측증명서' in sheets else None
    contract = read_contract(Sheet(sheets['2.공급계약서'])) if '2.공급계약서' in sheets else {}
    checks = {}
    t, cf, bl, vol = form.get('total'), form.get('conifer'), form.get('broadleaf'), form.get('volume')
    h = form.get('helper', {})
    if t is not None and cf is not None and bl is not None:
        checks['합계=침엽+활엽'] = close(t, cf + bl)
        if vol is not None:
            checks['재적=침엽/0.85+활엽'] = close(vol, cf / 0.85 + bl, 0.02)
    scale = None
    if weigh:
        s = sum(r['net'] for r in weigh)
        scale = 1000.0 if t and s > t * 500 else 1.0
        wsum = s / scale
        checks['수집량=계근 합계'] = close(t, round(wsum, 2)) if t is not None else None
        bad = 0
        for r in weigh:
            if r['w1'] is not None and r['w2'] is not None:
                if abs(abs(r['w1'] - r['w2']) - (r['loss'] or 0) - r['net']) > (0.011 * scale):
                    bad += 1
        checks['전표 실중량=|1차-2차|-감량'] = bad == 0
        form['weighCount'] = len(weigh)
        form['weighSum'] = round(wsum, 3)
        form['weighBadRows'] = bad
        if form.get('period') and len(form['period']) == 2:
            lo, hi = min(r['date'] for r in weigh), max(r['date'] for r in weigh)
            checks['수집기간=첫·끝 계량일'] = form['period'] == [str(lo), str(hi)]
            form['weighPeriod'] = [str(lo), str(hi)]
        sites = Counter(province_style(r['site']) for r in weigh)
        form['weighSiteStyle'] = sites.most_common(1)[0][0] if sites else ''
    if t is not None:
        if form.get('pellet') is not None:
            checks['펠릿=합계×0.7'] = close(form['pellet'], t * 0.7, 0.011)
        if form.get('chip') is not None:
            checks['칩=합계×0.85'] = close(form['chip'], t * 0.85, 0.011)
    if h.get('permitTon') and t is not None and cf is not None and h.get('coniferPlan') is not None:
        ratio = h['coniferPlan'] / h['permitTon']
        checks['침엽=합계×허가 침엽비율'] = (close(cf, t * round(ratio, 4), 0.011) or close(cf, t * ratio, 0.011)
                                      or close(cf, t * round(ratio, 3), 0.011) or close(cf, t * round(ratio, 2), 0.011))
        checks['허가량=침엽+활엽 예정'] = close(h['permitTon'], (h.get('coniferPlan') or 0) + (h.get('broadPlan') or 0))
        checks['이번 수집량≤허가×1.3'] = t <= h['permitTon'] * 1.3 + 0.005
        if form.get('plannedTon') is not None:
            checks['생산예정량=허가량'] = close(form['plannedTon'], h['permitTon'])
    if h.get('areaM2') and form.get('areaHa') is not None:
        checks['수집면적(ha)=㎡/10000'] = close(form['areaHa'], h['areaM2'] / 10000, 0.0051)
    if contract:
        if contract.get('areaHa') is not None and form.get('areaHa') is not None:
            checks['계약서 면적=신청서'] = close(contract['areaHa'], form['areaHa'], 0.0051)
        if contract.get('plannedTon') is not None and form.get('plannedTon') is not None:
            checks['계약서 예정수량=신청서'] = close(contract['plannedTon'], form['plannedTon'])
        if contract.get('approvalNo') and form.get('approvalNo'):
            checks['계약서 허가번호=승인번호'] = compact(contract['approvalNo']) == compact(form['approvalNo'])
        ad, cd = as_date(form.get('approvalDateRaw')), as_date(contract.get('contractDateRaw'))
        if ad and cd:
            checks['계약일자=승인일자'] = ad == cd
    pd, ad = as_date(form.get('permitDateRaw')), as_date(form.get('approvalDateRaw'))
    if pd and ad:
        checks['승인일≥벌채허가일'] = ad >= pd
    if ad and weigh:
        checks['첫 계량일≥승인일'] = min(r['date'] for r in weigh) >= ad
    blanks = [k for k in ('authority', 'permitNo', 'site', 'workType', 'species', 'areaHa', 'count', 'plannedTon',
                          'approvalNo', 'total', 'conifer', 'broadleaf', 'volume')
              if form.get(k) in (None, '', [])]
    for k in ('permitDateRaw', 'approvalDateRaw'):
        if form.get(k) in (None, ''):
            blanks.append(k)
    return form,checks,blanks

# Only three sheets are needed to check certificates. No pictures, macros or links are opened.
_N='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
_R='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
_CERT=('1.발급신청서','6.계측증명서','2.공급계약서')
_FIELDS=dict(authority='자치단체',permitNo='허가번호',site='소재지',workType='작업종',species='수종',
             areaHa='면적',count='본수',plannedTon='예정량',approvalNo='승인번호',total='합계',conifer='침엽수',
             broadleaf='활엽수',volume='재적',permitDateRaw='허가일',approvalDateRaw='승인일')

def _read(z,name):
    if z.getinfo(name).file_size>16*1024*1024:
        raise ValueError('large sheet')
    return z.read(name)

def _rows(z,member,strings):
    raw=_read(z,member)
    data={}
    for c in ET.fromstring(raw).iter(_N+'c'):
        k=c.get('r')
        v=c.findtext(_N+'v')
        t=c.get('t')
        if t=='inlineStr':
            v=''.join(e.text or '' for e in c.iter(_N+'t'))
        elif v and t=='s':
            v=strings[int(v)]
        elif v and t in (None,'n'):
            f=float(v)
            v=int(f) if f.is_integer() else f
        if t!='e' and v=='#REF!':continue
        if v not in (None,'') and k:data[k]=[v]
    return data

def _cert_name(name):
    # 수집확인서 계열의 무번호 발급신청서는 계측·공급계약서 없는 별도 양식이다.
    if not re.match(r'^\d+[.]',compact(name)):return name
    title=re.sub(r'^\d+[.]','',compact(name))
    return next((n for n in _CERT if n.split('.',1)[1]==title),name)

def _legacy(path,group):
    # BIFF8: xlrd reads cached results, does not start Excel or run macros.
    import xlrd,io
    if path.stat().st_size > 256*1024*1024:raise ValueError('large workbook')
    with xlrd.open_workbook(str(path),on_demand=True,logfile=io.StringIO()) as book:
        names={n.strip():n for n in book.sheet_names()}
        if group==15:names={_cert_name(n):raw for n,raw in names.items()}
        if group==15 and _CERT[0] not in names:return
        if group==13 and not _collect_book(names):return
        sheets={}
        for name,raw_name in names.items():
            if group==15 and name not in _CERT:continue
            sh=book.sheet_by_name(raw_name)
            if sh.visibility!=0 and group==13:continue
            cells={}
            if sh.nrows*sh.ncols>2000000:raise ValueError('sheet bounds')
            for r in range(sh.nrows):
                for c in range(sh.ncols):
                    cell=sh.cell(r,c)
                    if cell.ctype in (xlrd.XL_CELL_EMPTY,xlrd.XL_CELL_BLANK):continue
                    v=cell.value
                    if cell.ctype==xlrd.XL_CELL_ERROR:
                        v=xlrd.error_text_from_code.get(v,'#ERR')
                    elif v=='#REF!':continue
                    if v not in ('',None):
                        cells[xlrd.formula.cellname(r,c)]=[v]
            sheets[name]=dict(name=name,cells=cells)
        return sheets

def _collect_book(names):
    return '집계표' in names and ('허가신청서' in names or any('수량조사서' in n for n in names))

def _collect(sheets):
    issues=[];checked=[];broken=False
    for n,sh in sheets.items():
        hits=[k for k,v in sh['cells'].items() if v[0]=='#REF!']
        if hits:
            broken=True
            label='참조 오류' if n in ('허가신청서','집계표') or '수량조사서' in n else '수량·보조 시트 참조 오류'
            issues.append(n+'!'+', '.join(hits[:3])+' ('+str(len(hits))+'칸) '+label)
    if not broken:checked.append('셀 참조')
    if '허가신청서' in sheets:
        a=Sheet(sheets['허가신청서'])
        r,c=a.find(r'^벌채면적\(㎡\)$',cols=range(1,14))
        cut=num(a.right_of(r,c)[1]) if r else None
        r,c=a.find(r'^\(㎡\)$',cols=range(1,14))
        if r and cut is not None:
            area=num(a.rows.get(r+1,{}).get(c))
            if area is not None:
                if close(area,cut):checked.append('수집면적=벌채면적')
                else:issues.append(f'허가신청서 수집면적 {area:,.2f}㎡ · 벌채면적 {cut:,.2f}㎡ 범위 확인')
        for n,raw in sheets.items():
            if '수량조사서' not in n:continue
            b=Sheet(raw)
            for key in ('침엽수','활엽수'):
                r,c=a.find('^'+key+'$',cols=range(1,15))
                rr,cc=b.find('^'+key+'$',cols=range(12,26))
                if not r or not rr:continue
                last=next((row for row in range(rr+1,rr+16)
                           if compact(b.rows.get(row,{}).get(2))=='계'),None)
                if not last:continue
                x=num(a.rows.get(r+1,{}).get(c))
                y=num(b.rows[last].get(cc))
                if x is None or y is None:continue
                if close(x,y):checked.append(key+' 신청서=조사서')
                else:issues.append(f'{key} 신청서 {x:,.2f}t · 조사서 {y:,.2f}t 중량 확인')
            break
    return dict(issues=issues,checked=checked,cells=0)

def _modern(path,group):
    with zipfile.ZipFile(path) as z:
        rels={x.get('Id'):x.get('Target','') for x in ET.fromstring(_read(z,'xl/_rels/workbook.xml.rels'))}
        needed={}
        visible=set()
        for sh in ET.fromstring(_read(z,'xl/workbook.xml')).iter(_N+'sheet'):
            n=sh.get('name','').strip()
            if group==15:n=_cert_name(n)
            t=rels.get(sh.get(_R),'')
            if 'worksheets/' in t:
                needed[n]=t.lstrip('/') if t.startswith('/') else 'xl/'+t
                if sh.get('state','visible')=='visible':visible.add(n)
        if group==13 and not _collect_book(needed):return
        if group==15 and _CERT[0] not in needed:return
        sst=[]
        if 'xl/sharedStrings.xml' in z.namelist():
            sst=[''.join(t.text or '' for t in si.iter(_N+'t')) for si in
                 ET.fromstring(_read(z,'xl/sharedStrings.xml')).iter(_N+'si')]
        sheets={}
        for n,mem in needed.items():
            if group==15:
                if n not in _CERT:continue
                cells=_rows(z,mem,sst)
            elif n not in visible:continue
            elif n=='허가신청서' or '수량조사서' in n:
                cells=_rows(z,mem,sst)
            else:
                raw=_read(z,mem)
                if b'#REF!' not in raw:continue
                cells={c.get('r'):['#REF!'] for c in ET.fromstring(raw).iter(_N+'c')
                     if c.get('t')=='e' and c.findtext(_N+'v')=='#REF!'}
            sheets[n]=dict(name=n,cells=cells)
        return sheets

def inspect(path,group):
    sheets=_legacy(path,group) if path.suffix.lower()=='.xls' else _modern(path,group)
    if sheets is None:return
    if group==13:return _collect(sheets)
    form,checks,blanks=_cert(sheets)
    issues=[name+' 확인' for name,ok in checks.items() if ok is False]
    if blanks:issues.append('비어 있는 항목 · '+', '.join(_FIELDS[b] for b in blanks))
    if not form.get('weighCount'):issues.append('계측증명서 내역 또는 날짜·중량 확인')
    if _CERT[2] not in sheets:issues.append('공급계약서 시트 확인')
    if any(x is None for x in checks.values()):issues.append('계산에 필요한 저장값 확인')
    return dict(issues=issues,checked=[k for k,v in checks.items() if v is True],cells=len(blanks))

_lock=threading.RLock()
_cache={}
_state={'running':False,'checked':0,'results':[],'found':0,'stamp':''}
_files={}

def _crawl(root):
    for base,dirs,files in os.walk(root,followlinks=False):
        dirs[:]=[d for d in dirs if not d.startswith(('.','~','$')) and not
                 (Path(base)/d).is_symlink() and not getattr(Path(base)/d,'is_junction',lambda:False)()]
        for name in files:
            if name.startswith(('~$','.')):continue
            p=Path(base)/name
            if p.suffix.lower() in ('.xlsx','.xlsm','.xls') and not p.is_symlink():yield p

def _scan(desktop):
    global _cache,_files
    items=[];unknown=[];hits=0;files={};cache={}
    try:
        for num,label in ((13,'13.미이용 수집신청서'),(15,'15.미이용 인증서')):
            base=desktop/label
            if not base.is_dir():unknown.append(label+' 폴더 미연결');continue
            for p in _crawl(base):
                if num==15 and (p.parent==base or '샘플' in p.name):continue
                items.append((num,p))
        from .filecatalog import natural_name
        items.sort(key=lambda pair:(pair[0],natural_name(str(pair[1]))))
        with _lock:_state['found']=len(items)
        results=[];counts=Counter();passed=Counter();blanks=0
        for i,(group,p) in enumerate(items):
            try:
                info=p.stat()
                if getattr(info,'st_file_attributes',0)&0x00441000:raise OSError('online only')
                key=(p,info.st_size,info.st_mtime_ns)
                if key in _cache:
                    entry=_cache[key];hits+=1
                else:
                    entry=inspect(p,group)
                current=p.stat()
                if key!=(p,current.st_size,current.st_mtime_ns):raise OSError('changed')
                cache[key]=entry
                if entry:
                    counts[group]+=1;passed.update(entry['checked']);blanks+=entry['cells']
                    if entry['issues']:
                        token=next((k for k,v in _files.items() if v==key),None) or secrets.token_urlsafe(18)
                        files[token]=key
                        results.append(dict(group=str(group)+'번',name=str(p.relative_to(desktop/p.relative_to(desktop).parts[0])),ref=token,issues=entry['issues']))
            except Exception as e:
                unknown.append(p.name+' · '+type(e).__name__)
            with _lock:_state['checked']=i+1
        with _lock:
            _files=files;_cache=cache
            _state.update(results=results,counts=dict(counts),passed=dict(passed),blanks=blanks,other=len(items)-sum(counts.values())-len([s for s in unknown if ' · ' in s]),reused=hits,
                          unread=unknown,stamp=datetime.datetime.now().isoformat(timespec='seconds'))
    except Exception as exc:
        with _lock:_state.update(error='검사 중단 · '+type(exc).__name__)
    finally:
        with _lock:_state.update(running=False)

def scan(reload=False):
    from .filecatalog import DESKTOP
    with _lock:
        if reload and not _state['running']:
            _state.update(running=True,checked=0,found=0,error='')
            threading.Thread(target=_scan,args=(DESKTOP,),daemon=True).start()
        return dict(_state)

def original(token):
    from . import pc_folders
    with _lock:record=_files.get(token)
    if not record:raise ValueError('서식을 다시 검사하세요.')
    path,size,mtime=record
    p=pc_folders._safe(str(path),file=True)
    s=p.stat()
    if (p,s.st_size,s.st_mtime_ns)!=(path,size,mtime):raise ValueError('자료가 변경되어 다시 검사해야 합니다.')
    return p


def xlsx():
    import io, textwrap
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.page import PageMargins
    data=scan()
    if not data.get('stamp') or data.get('running') or data.get('error'):
        raise ValueError('서식 검사를 끝낸 뒤 다시 받아주세요.')
    book=Workbook()
    def table(sheet, title, names, widths, rows):
        sheet.title=title
        sheet.sheet_view.showGridLines=False
        sheet.freeze_panes='B4'
        sheet.merge_cells(start_row=1,start_column=1,end_row=1,end_column=len(names))
        sheet.merge_cells(start_row=2,start_column=1,end_row=2,end_column=len(names))
        sheet['A1']='에코에너지원  /  '+title
        sheet['A1'].font=Font(name='맑은 고딕',size=15,bold=True,color='23364F')
        sheet['A2']=data['stamp'].replace('T',' ')+'   ·   엑셀 저장값 기준   ·   확인 대상은 원본 검토 후 판단'
        sheet['A2'].font=Font(name='맑은 고딕',size=10,color='435267')
        sheet.row_dimensions[1].height=31
        sheet.row_dimensions[2].height=23
        for i,w in enumerate(widths,1):sheet.column_dimensions[get_column_letter(i)].width=w
        for j,row in enumerate([names]+rows,3):
            height=1
            for i,v in enumerate(row,1):
                cell=sheet.cell(j,i,v)
                if isinstance(v,str):
                    cell.data_type='s'
                    height=max(height,sum(max(1,len(textwrap.wrap(line,max(4,int(widths[i-1]/2)-1)))) for line in v.split('\n')))
                fill='253F60' if j==3 else ('EDF2F7' if j%2 else 'FFFFFF')
                cell.fill=PatternFill('solid',fgColor=fill)
                cell.font=Font(name='맑은 고딕',size=10,bold=j==3,color='FFFFFF' if j==3 else '1D314B')
                cell.alignment=Alignment(horizontal='center' if j==3 or i==1 else 'right' if isinstance(v,int) else 'left',vertical='center',wrap_text=True,indent=0 if j==3 else 1)
                cell.border=Border(bottom=Side(style='thin',color='C9D4E1'))
                if isinstance(v,int):cell.number_format='#,##0'
            sheet.row_dimensions[j].height=22 if j==3 else min(388,12+height*16)
        sheet.auto_filter.ref=f'A3:{get_column_letter(len(names))}{len(rows)+3}'
        sheet.print_title_rows='1:3'
        sheet.print_area=sheet.dimensions
        sheet.sheet_properties.pageSetUpPr.fitToPage=True
        sheet.page_setup.orientation='landscape'
        sheet.page_setup.paperSize=sheet.PAPERSIZE_A4
        sheet.page_setup.fitToWidth=1
        sheet.page_setup.fitToHeight=0
        sheet.page_margins=PageMargins(left=.3,right=.3,top=.5,bottom=.5,header=.2,footer=.2)
        sheet.oddFooter.center.text='&P / &N'
    out=[[x['group'],x['name'],'\n'.join(x['issues'])] for x in data['results']]
    out.extend([['보류',str(f),'자료 위치 또는 형식 확인'] for f in data['unread']])
    table(book.active,'확인 대상',['구분','원본 파일','확인할 항목'],[14,69,76],out)
    table(book.create_sheet(),'검사 범위',['분류','검사 대상 또는 통과 조건','건수'],[18,84,22],
          [['대상','13번 수집신청서',data['counts'].get(13,0)],['대상','15번 미이용 인증서',data['counts'].get(15,0)],
           ['확인','원본 확인 대상 파일',len(data['results'])],['보류','읽을 수 없는 자료 또는 폴더',len(data['unread'])]]+
          [['통과',s,n] for s,n in data['passed'].items()])
    buf=io.BytesIO()
    book.save(buf)
    return buf.getvalue()
