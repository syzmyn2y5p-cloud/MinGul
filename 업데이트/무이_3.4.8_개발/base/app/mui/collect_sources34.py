"""수집신고 서류에서 시트명과 열 위치에 의존하지 않고 명시된 항목을 대조한다."""
import datetime as dt
import math
from collections import defaultdict
import re

from . import forest_tables, species
from .ledger import Source


def tight(v):
    return re.sub(r'\s+', '', str(v if v is not None else '')).replace('：', ':').replace('（','(').replace('）',')')


_AREA = re.compile(r'(?P<name>벌채(?:예정)?면적|허가면적|수집(?:예정|대상)?면적|전체면적|총면적|표준지(?:조사)?면적|표본면적|조사구면적)'
                   r'[:(【\[]*(?P<head>ha|㏊|헥타르|㎡|m[2²]|제곱미터)?[)\]】:=]*'
                   r'(?P<value>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?P<unit>ha|㏊|헥타르|㎡|m[2²]|제곱미터)?(?![\d.,])',re.I)
_DATE = r'(20\d\d)[.\-/년](\d{1,2})[.\-/월](\d{1,2})[.일]?'
_PERIOD = re.compile(r'(수집(?:예정|허가|승인)?기간|벌채(?:허가)?기간|허가기간|신고기간|벌채(?:허가)?종료일|허가종료일|사업기간):?'
                     r'((?:(?:수집)?(?:허가|승인|수리|신고)일(?:로부터|부터)?[~∼～-]?)?'+_DATE+
                     r'(?:(?:부터|[~∼～—–-])'+_DATE+r')?(?:까지)?)')
_LABELS = dict(fellingAreaHa='벌채면적(ha)',surveyAreaHa='전체 면적(ha)',plotAreaM2='표준지면적(㎡)',
               collectAreaM2='수집면적(㎡)',collectPeriod='수집기간',permitPeriod='허가기간',
               holder='수허가자 또는 매수자',holderAddress='신고인 주소',holderBirth='신고인 생년월일',
               permitNo='벌채 허가(신고)번호', permitDate='허가(신고) 일자', workType='작업종')


def area_fields(text):
    for m in _AREA.finditer(tight(text)):
        name, head, val, unit = m.groups()
        if not (head or unit):
            continue
        is_ha = lambda s: s.lower() in ('ha','㏊','헥타르')
        if head and unit and is_ha(head) != is_ha(unit):
            continue
        value = float(val.replace(',', ''))
        if not math.isfinite(value) or value <= 0:
            continue
        ha = is_ha(unit or head)
        if name.startswith(('표준지','표본','조사구','수집')):
            yield ('collectAreaM2' if name.startswith('수집') else 'plotAreaM2'), (round(value*10000,8) if ha else value)
        else:
            yield ('fellingAreaHa' if name.startswith(('벌채','허가')) else 'surveyAreaHa'), (value if ha else value/10000)


def _date(values):
    try:
        return dt.date(*(int(v) for v in values)).isoformat()
    except (TypeError,ValueError):
        return None


def birth(raw):
    """후반 번호를 남기지 않는다. 달력에서 성립하는 생년월일만 받는다."""
    from .collect_extract import loose_birth
    raw = tight(raw).rstrip('.')
    m = re.fullmatch(r'((?:19|20)\d\d)[./년-]?(\d{1,2})[./월-]?(\d{1,2})일?(?:00:00:00)?',raw)
    if m and len(raw) >= 8:
        value = _date(m.groups())
        if value and value <= dt.date.today().isoformat():
            return value.replace('-','.')
        return
    m = re.fullmatch(r'(\d{6})[-―–]?([1-8])[\d*＊xX×]{0,6}',raw)
    if m:
        return birth(('19' if m[2] in '1256' else '20')+m[1])
    hit = loose_birth('생년월일 '+raw)
    if hit:
        return hit[0]


def sheet_rows(grid):
    rows = defaultdict(dict)
    for (r,c), v in grid.items():
        rows[r][c] = v
    return [(r,rows[r]) for r in sorted(rows)]


def _line(row):
    return ' '.join(str(row[c]).strip() for c in sorted(row))


def _pages(doc):
    from .collect_extract import _grid, _ref
    for sheet, sh in doc.sheets.items():
        if sh.get('state','visible') != 'visible':
            continue
        grid = _grid(sh)
        # 조회표처럼 필드가 전혀 없는 시트는 건너뛴다.
        if not any(isinstance(v,str) and re.search(r'면적|기간|종료일|위임|신고인|허가|수임|신고번호|생년|수허가|벌채종|작업종', tight(v)) for v in grid.values()):
            continue
        yield [(f'{sheet}!{_ref(r,min(row))}:{_ref(r,max(row))}',_line(row)) for r,row in sheet_rows(grid)]
    for i,text in enumerate(doc.all_page_texts(),1):
        yield [(f'{i}쪽 {k}행', s.strip()) for k,s in enumerate(text.splitlines(),1) if s.strip()]


def _scan(lines):
    from .collect_extract import person_address
    person = None
    active = False
    for i,(loc,raw) in enumerate(lines):
        text = tight(raw)
        if re.search('변경전|당초|정정전',text):
            continue
        if not re.search(r'\d',text) and i+1 < len(lines) and re.search('면적|기간|종료일|생년월일|주소|신고인|성명|위임인|위임자|허가번호',text):
            if re.fullmatch(r'(?:위임인|위임자|신고인|수허가자)?(?:성명|주소|생년월일|주민등록번호|[가-힣]+면적(?:\(.+?\))?|[가-힣]+기간|허가번호):?',text):
                raw += ' '+lines[i+1][1]
                loc += ' ~ '+lines[i+1][0]
                text = tight(raw)
        for key,value in area_fields(text):
            yield key,value,loc,None
        for m in _PERIOD.finditer(text):
            start = _date(m.group(3,4,5))
            end = _date(m.group(6,7,8)) if m[6] else None
            if not start or (m[6] and (not end or end < start)):
                continue
            if m[1].startswith('수집'):
                yield 'collectPeriod',m[2],loc,None
            elif end or '종료일' in m[1] or '까지' in m[2]:
                yield 'permitPeriod',m[2],loc,None
        m = re.match(r'(?:벌채)?(?:허가\(신고\)|허가|신고|공문)번호:?(?:제)?([가-힣]{2,10}과-\d{1,8})', text)
        if m:
            yield 'permitNo',m[1],loc,None
        m = re.match(r'(?:벌채)?(?:허가|신고수리|수리)일(?:자)?:?'+_DATE,text)
        if m and _date(m.groups()):
            yield 'permitDate',_date(m.groups()),loc,None
        m = re.match(r'(?:벌채종|작업종):?(모두베기|솎아베기|골라베기|택벌|개벌)',text)
        if m:
            yield 'workType',m[1],loc,None
        if re.search(r'수임[인자]|대리인|수탁자|신청인|산림소재지|임산물소재지|담당자',text):
            active,person = False,None
            continue
        role = re.match(r'^(?:위임인|위임자|신고인|수허가자|허가를받은자)(?:\(위임[인자]\))?:?',text)
        if role:
            active = True
            text = re.sub(r'^또는매수자:?','',text[role.end():])
            if not text:
                person = None
        if not active:
            continue
        if role or text.startswith('성명'):
            m = re.match(r'(?:성명|이름)?[:]?([가-힣]{2,5}?)(?=주소|생년|주민|전화|연락|$)',text)
            if m and m[1] not in ('또는매수자','또는','매수자','주소','성명','이름','생년월일','전화번호','연락처','위임자','위임인','법인명'):
                person = m[1]
                yield 'holder',person,loc,None
        m = re.search(r'(?:생년월일|주민(?:등록)?번호):?((?:(?:19|20)\d\d[./년-]?\d{1,2}[./월-]?\d{1,2}일?|\d{6}(?:[-―–][1-8][\d*＊xX×]{0,6})?))(?!\d)',text)
        if m and birth(m[1]):
            yield 'holderBirth',birth(m[1]),loc,person
        m = re.search(r'주\s*소\s*[:：]?\s*(.+)',raw)
        if m:
            addr = person_address(m[1])
            if addr:
                yield 'holderAddress',addr,loc,person



def _application_fields(doc):
    """PDF 수집신청서와 위임장은 읽기 순서가 뒤집힐 수 있어 인쇄 좌표의 행으로 대조한다."""
    from .collect_extract import person_address
    pages = [[' '.join(str(run[4]) for run in line.get('runs', [])) or line.get('text','')
              for line in page.get('lines',[])] for page in doc.pages]
    principals = set()
    for i,lines in enumerate(pages,1):
        body = tight(' '.join(lines))
        if '수허가자' not in body or '벌채면적' not in body or '수집기간' not in body:
            continue
        # 표제만 남은 빈 신청서에서 ‘또는 매수자’가 이름으로 잡히지 않게 한다.
        holders = [m[1] for line in lines if (m:=re.search(r'수허가자(?:또는매수자)?[:]?([가-힣]{2,5})$',tight(line)))
                   and m[1] not in ('또는매수자','매수자','성명')]
        if len(set(holders)) != 1:
            continue
        person = holders[0]
        principals.add(person)
        yield 'holder',person,f'{i}쪽 수허가자',None
        for j,line in enumerate(lines,1):
            s = tight(line)
            loc = f'{i}쪽 {j}행'
            # 해당 신청서의 허가번호와 일자가 나란히 있는 행에만 적용한다.
            m = re.fullmatch(r'([가-힣]{2,10}과-\d{1,8})'+_DATE,s)
            if m and _date(m.group(2,3,4)):
                yield 'permitNo',m[1],loc,person
                yield 'permitDate',_date(m.group(2,3,4)),loc,person
            for key,val,_,_ in _scan([(loc,line)]):
                if key in ('permitPeriod','collectPeriod','workType','fellingAreaHa','collectAreaM2'):
                    yield key,val,loc,person
    if len(principals)!=1:
        return
    person = next(iter(principals))
    for i,lines in enumerate(pages,1):
        body = tight(' '.join(lines))
        if '위임장' not in body or '생년월일' not in body:
            continue
        # 첫 명의 블록이 신청서의 수허가자와 일치하고 다음 수임인 블록과 구분되어야 한다.
        heads = [j for j,line in enumerate(lines) if '(성명)' in tight(line)]
        if len(heads)<2 or tight(lines[heads[0]]).split('(성명)')[-1]!=person:
            continue
        block = lines[heads[0]:heads[1]]
        if not any(tight(line).endswith('대표자'+person) for line in block):
            continue
        for k,line in enumerate(block):
            loc = f'{i}쪽 위임인 {heads[0]+k+1}행'
            if '생년월일' in tight(line):
                raw = tight(line).split('생년월일')[-1].lstrip(':')
                if not raw and k+1<len(block):
                    raw=block[k+1]
                value = birth(raw)
                if value:
                    yield 'holderBirth',value,loc,person
            if '주소' in tight(line):
                address = person_address(re.sub(r'^.*?주\s*소\s*[:：]?\s*','',line))
                if address:
                    yield 'holderAddress',address,loc,person


def supplement(case,docs):
    """우선 채택된 공문·원표는 보존하고, 비어 있는 칸만 상호 일치하는 근거로 보완한다."""
    L = case.L
    candidates = defaultdict(list)
    for doc in docs:
        # 증명 발급 목록에는 타 필지·다른 차수의 수집기간이 함께 올 수 있다.
        first = tight(doc.page_text(0)) if doc.pages else ''
        certificate = bool(re.search(r'증명서?(?:발급)?신청서|미이용산림바이오매스증명서',first))
        application = bool(doc.suffix=='.pdf' and '수허가자' in first and '수집기간' in first)
        if application:
            for key,val,loc,person in _application_fields(doc):
                candidates[key].append((val,Source(doc.name,loc,sha256=doc.sha256),person,'application'))
        for lines in _pages(doc):
            for key,val,loc,person in _scan(lines):
                if certificate and key in ('holder','holderAddress','holderBirth','collectPeriod','collectAreaM2','permitPeriod','permitNo','permitDate'):
                    continue
                if application and key in ('holderAddress','holderBirth'):
                    continue
                if doc.sha256 in getattr(case,'_combined_books',set()) and key in ('surveyAreaHa','plotAreaM2','fellingAreaHa','collectAreaM2'):
                    continue
                if case.multi and key in ('surveyAreaHa','plotAreaM2','fellingAreaHa'):
                    continue
                candidates[key].append((val,Source(doc.name,loc,sha256=doc.sha256),person,doc.group))
    for key in ('holder', *[k for k in candidates if k!='holder']):
        holder = tight(L.get('holder') or case.lv('holder') or case.lv('delegatorName'))
        values = [(v,s,g) for v,s,p,g in candidates[key] if not p or p==holder]
        if not values or L.get(key) is not None or (key in L.facts and L.facts[key].status=='충돌'):
            continue
        if key in ('holderAddress','holderBirth') and (not holder or case.name_doubt):
            continue
        preferred = ('application','permit') if key in ('collectPeriod','holderAddress','holderBirth') else ('permit','application')
        primary = next(([(v,s,g) for v,s,g in values if g==role] for role in preferred if any(g==role for _,_,g in values)),[])
        if primary:
            values = primary
        if len({v for v,_,_ in values}) > 1:
            msg = f'{_LABELS[key]} 자료가 서로 다릅니다. ' + ' / '.join(s.label() for _,s,_ in values[:4])
            L.note(msg,'충돌')
            if {'holderAddress':'delegatorAddress','holderBirth':'delegatorId'}.get(key,key) not in (case.options.get('overrides') or {}):
                case.blocking.append(msg)
            continue
        for val,src,_ in values:
            L.put(key,val,_LABELS[key],src,note='첨부 자료의 명시 항목')


def _measure(v,unit=''):
    t = tight(v)
    m = re.fullmatch(r'(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?'+unit,t,re.I)
    if m:
        value = float(m[1].replace(',','') + '.' + (m[2] or '0'))
        return value if math.isfinite(value) else None


def area_m2(value):
    return _measure(value, r'(?:㎡|m2|m²)?')


_HEADER = {
    'sp': r'수종(?:명)?|나무종류|species',
    'd': r'(?:흉고(?:직경|지름|경)?|가슴높이(?:직경|지름)|경급|직경|dbh)(?:\(?cm\)?|\(?㎝\)?)?',
    'h': r'(?:수고|나무높이|높이|height)(?:\(?m\)?|\(?ｍ\)?)?',
    'n': r'(?:본수|수량|입목본수|측정본수|조사본수|표본본수|그루수|count)(?:\(?본\)?|\(?그루\)?)?',
    'u': r'(?:단재적|단목재적|수간재적|단위재적|unitvol)(?:\(?[㎥m³3]+\)?)?',
    'sub': r'(?:임소반|소반|소반번호|임소반번호)',
}


def _header(row):
    fields = {}
    for c,v in row.items():
        if isinstance(v,str):
            for k,pat in _HEADER.items():
                if re.fullmatch(pat,tight(v),re.I):
                    fields.setdefault(k,c)
    return fields if {'sp','d','h','n'} <= fields.keys() else {}


def tables(grid,sheet,key,ledger,doc):
    """같은 측정값의 반복행도 보존한다. 합계·소계 행은 더하지 않는다."""
    from .collect_extract import comp_label
    if not any(isinstance(v,str) and re.fullmatch(_HEADER['sp'],tight(v),re.I) for v in grid.values()):
        return []
    rows = sheet_rows(grid)
    heads = [(idx,fields) for idx,(_,row) in enumerate(rows) if (fields:=_header(row))]
    if not heads:
        return []
    groups = defaultdict(list)
    areas = defaultdict(set)
    for r,row in rows:
        for k,v in area_fields(_line(row)):
            areas[k].add(v)
    for ix,(idx,fields) in enumerate(heads):
        head,_ = rows[idx]
        official = head==2 and (fields['d'],fields['n']) in ((6,8),(7,9))
        if official and 'u' not in fields and '재적' in str(rows[idx][1].get(fields['n']+1,'')):
            fields['u'] = fields['n']+1
        stop = heads[ix+1][0] if ix+1<len(heads) else len(rows)
        records, bad = [], []
        for r,row in rows[idx+1:stop]:
            sp = tight(row.get(fields['sp']))
            if sp in ('계','합계','총계','전체면적','구분') or re.match(r'^(?:합계|총계|전체면적|표준지면적|벌채면적|수집면적|수집기간)',tight(_line(row))):
                if sp in ('계','합계','총계'):
                    total = _measure(row.get(fields['n']),r'본?')
                    if total is not None and total!=sum(x[1]['count'] for x in records):
                        bad.append(r)
                break
            if sp=='소계':
                continue
            # PDF에서 병합된 '계' 표제가 사라지고 본수·재적 합계만 왼쪽으로 당겨진 행.
            if (records and sheet.endswith('쪽') and fields['sp']==1 and fields['n']==4
                    and _measure(sp)==sum(x[1]['count'] for x in records)
                    and len(row)>=5 and all(_measure(row.get(col)) is not None for col in (2,3,4))):
                break
            d,h,n = (_measure(row.get(fields[k]),u) for k,u in
                     [('d',r'(?:cm|㎝)?'),('h',r'm?'),('n',r'(?:본|그루)?')])
            if not any((d,h,n)):
                if sp and species.canonical(sp)[0] and any(row.get(fields[k]) is not None for k in ('d','h','n')):
                    bad.append(r)
                continue
            if not (sp and not sp.startswith('#') and d and d<=200 and h and h<=80 and n and n.is_integer()):
                bad.append(r)
                continue
            unit = _measure(row.get(fields.get('u')),r'(?:㎥|m3|m³)?')
            sub = tight(row.get(fields.get('sub')))
            label = comp_label(sub) or (sub if re.fullmatch(r'\d+(?:-\d+)?',sub) else key)
            records.append((label,dict(speciesRaw=sp,dbh=d,height=h,count=int(n),unitVol=unit or None,
                                        vol=None,src=f'{doc.name} [{sheet}] {r}행')))
        if bad:
            message=f'{doc.name} [{sheet}] {", ".join(map(str,bad[:8]))}행의 수종·경급·수고·본수 또는 합계를 확인하세요.'
            ledger.note(message,'검산')
            doc.collect_table_errors = list(dict.fromkeys(getattr(doc,'collect_table_errors',[])+[message]))
            continue
        for label,rec in records:
            groups[label].append(rec)
    result = []
    for label,records in groups.items():
        area = plot = None
        if len(groups)==1:
            for k in ('surveyAreaHa','fellingAreaHa'):
                if len(areas[k])==1:
                    area = next(iter(areas[k]))
                    break
            if len(areas['plotAreaM2'])==1:
                plot = next(iter(areas['plotAreaM2']))
            if official:
                for (r,c),v in grid.items():
                    if tight(v).rstrip(':')=='전체면적':
                        area = area or _measure(grid.get((r,7)))
                    elif tight(v).rstrip(':')=='표준지면적':
                        plot = plot or _measure(grid.get((r,7)))
        cp = forest_tables.put_comp(doc,ledger,label,records,f'[{sheet}] {rows[heads[0][0]][0]}행 수량표',area=area,plot=plot,
                                    sourceGrid=True,explicitLabel=bool(comp_label(label) or str(label).isdigit()),sourceHash=doc.sha256)
        result.append(cp)
    return result


def page_tables(doc,ledger):
    """문자층·한글 본문·OCR의 행에 수종과 세 측정 열이 함께 있는 별지."""
    from .collect_extract import comp_label
    out = []
    for page,text in enumerate(doc.all_page_texts(),1):
        if not re.search(r'수종|species',tight(text),re.I):
            continue
        lines = text.splitlines()
        if page <= len(doc.pages) and doc.pages[page-1].get('lines'):
            lines = [r['text'] for r in doc.pages[page-1]['lines']]
        grid = {}
        for i,line in enumerate(lines,1):
            line = re.sub(r'\s+(?=\((?:cm|m|본|㎝|㎥|m³)\))','',line,flags=re.I)
            for j,v in enumerate(re.split(r'[\s|]+',line.strip()),1):
                grid[i,j] = v
        label = next((comp_label(s) for s in lines[:8] if re.search(r'소반|수량표',tight(s)) and comp_label(s)),None)
        out.extend(tables(grid,f'{page}쪽',label or '측정',ledger,doc))
    return out


def remove_copies(case,parts):
    """동일한 측정표의 다른 저장본은 한 번만 센다. 명시적으로 다른 소반과 표 안의 반복행은 남긴다."""
    from .collect_extract import comp_label
    out = []
    seen = defaultdict(list)
    address = case.parcel.display() if case.parcel else ''
    for cp in parts:
        if cp.get('part') or not cp.get('rows'):
            out.append(cp)
            continue
        signature = tuple(sorted((species.canonical(r['speciesRaw'],address)[0] or r['speciesRaw'],r['dbh'],r['height'],r['count']) for r in cp['rows']))
        prev = next((p for p in seen[signature] if (cp.get('sourceGrid') or p.get('sourceGrid')) and not (
             (p.get('explicitLabel') or comp_label(p['label'])) and (cp.get('explicitLabel') or comp_label(cp['label'])) and p['label']!=cp['label'])),None)
        if prev:
            if any(prev.get(k) and cp.get(k) and abs(prev[k]-cp[k])>1e-6 for k in ('areaHa','plotM2')):
                msg='같은 측정표의 전체면적 또는 표준지면적이 다릅니다. 소반 구분을 확인하세요.'
                case.L.note(msg,'충돌')
                case.blocking.append(msg)
            else:
                for k in ('areaHa','plotM2'):
                    prev[k]=prev.get(k) or cp.get(k)
                case.L.note(f'{cp["sheets"][0]} 동일 수종·경급·수고·본수의 사본을 한 번만 집계했습니다.','검산')
            continue
        seen[signature].append(cp)
        out.append(cp)
    return out



def combine_books(case, books, values, pdf_rows):
    """각 작성본의 가시 수량표를 소반과 원행으로 비교한다. 신청서·집계표의 기재 합계는 더하지 않는다."""
    from collections import Counter
    from types import SimpleNamespace
    from . import collect_extract as ce, yield_rules

    address = case.parcel.display() if case.parcel else ''
    def key(row):
        raw = row['speciesRaw']
        return yield_rules.canonical(raw,address)[0] or raw, row['dbh'], row['height'], row['count']

    def conflict(msg):
        case.L.note(msg, '충돌')
        if msg not in case.blocking:
            case.blocking.append(msg)

    def unit_map(rows):
        return sorted((key(r), r.get('unitVol') or 0) for r in rows)

    parts = []
    for doc in books:
        for name in ce.quantity_sheets(doc.sheets):
            sheet = doc.sheets[name]
            item = ce.read_collect_workbook(SimpleNamespace(sheets={'수량표':sheet}))
            if not item.get('measurement'):
                continue
            raw, _, refs, _ = item['measurement']
            where = f'{doc.name} {name}!{refs}'
            label = None
            for title in (sheet['cells'].get('E1',('',))[0], sheet['cells'].get('A1',('',))[0], name):
                match = re.search(r'(?:수량표|임소반|소반)[:(]?(\d+(?:-\d+){0,3})\)?$', tight(title)) or re.fullmatch(r'(\d+(?:-\d+){0,3})',tight(title))
                if match:
                    label = ce.comp_label(match[1]) or match[1]
                    break
            rows = [dict(speciesRaw=r['species'], dbh=r['dbh'], height=r['height'], count=r['count'],
                         unitVol=_measure(r.get('unitVol')), vol=None, src=f'{doc.name} {name} {r["row"]}행') for r in raw]
            if not all(0 < r['dbh'] <= 200 and 0 < r['height'] <= 80 and math.isfinite(r['count'])
                       and r['count'].is_integer() for r in rows):
                conflict(f'{where} 직경·수고·본수의 값과 단위를 확인하세요.')
                continue
            area = _measure(item.get('areaHa',(None,))[0])
            plot = _measure(item.get('plotAreaM2',(None,))[0])
            grouped = defaultdict(dict)
            for (r,c),v in ce._grid(sheet).items():
                grouped[r][c] = v
            for r,row in grouped.items():
                for field,value in area_fields(_line(row)):
                    if field not in ('surveyAreaHa','plotAreaM2'):
                        continue
                    expected = area if field=='surveyAreaHa' else plot
                    if expected and abs(expected-value)>1e-6:
                        conflict(f'{doc.name} {name}!{r}행의 면적 단위를 확인하세요. 전체 면적은 ha, 표준지면적은 ㎡로 대조합니다.')
                    if field=='surveyAreaHa':
                        area = value
                    else:
                        plot = value
            col, ncol = ('B','I') if refs.startswith('B') else ('E','H')
            for ref,(v,_) in sheet['cells'].items():
                if not re.fullmatch(col+r'\d+',ref) or tight(v) not in ('계','합계','총계'):
                    continue
                n = _measure(sheet['cells'].get(ncol+ref[1:],(None,))[0],r'본?')
                if n is not None and n != sum(r['count'] for r in rows):
                    conflict(f'{where} 측정행 본수 합과 {ncol}{ref[1:]}의 {n:g}본이 다릅니다.')
                break
            total = _measure(item.get('totalCountQty',(None,))[0])
            parts.append(dict(doc=doc, where=where, label=label, rows=rows, area=area, plot=plot, total=total,
                              signature=Counter(map(key,rows)), location=f'{name}!{refs}'))
    if len({p['doc'].sha256 for p in parts}) < 2:
        return set()

    # 합본을 먼저 비교하면 합본 + 수종별 별지를 받더라도 같은 원행을 재산입하지 않는다.
    parts.sort(key=lambda p:(-len(p['rows']),not p['label'],not p['area'],not p['plot']))
    kept = []
    for p in parts:
        sig, who = p['signature'], p['where']
        # 기초자료 또는 같은 소반의 더 긴 원표가 이미 담고 있는 행은 한 번만 센다.
        hit = next((q for q in kept if not (p['label'] and q['label'] and p['label']!=q['label'])
                    and sig <= q['signature']),None)
        if hit:
            if (any(p[k] and hit[k] and abs(p[k]-hit[k])>1e-6 for k in ('area','plot'))
                    or (sig==hit['signature'] and p['total'] and hit['total'] and p['total']!=hit['total'])):
                conflict(f'{who}와 {hit["where"]}의 측정행은 겹치고 면적 또는 전체 본수가 다릅니다.')
            a,b = unit_map(p['rows']),unit_map(hit['rows'])
            if sig==hit['signature'] and any(x and y and abs(x-y)>1e-7 for (_,x),(_,y) in zip(a,b)):
                conflict(f'{who}와 {hit["where"]}의 단재적(㎥/본)이 다릅니다.')
            if sig==hit['signature']:
                for k in ('area','plot','label'):
                    hit[k] = hit[k] or p[k]
                for field,unit in (('collectVolume','㎥'),('collectTotalT','t')):
                    x,y = (_measure(values[q['doc'].sha256].get(field,(None,))[0]) for q in (p,hit))
                    if x is not None and y is not None and abs(x-y)>1e-6:
                        conflict(f'{who}와 {hit["where"]}의 동일 원행에 대한 신청 합계가 다릅니다. {x:g}{unit} / {y:g}{unit}')
            case.L.note(f'{who} {len(p["rows"])}행은 {hit["where"]}에 포함되어 한 번만 집계했습니다.','검산')
            continue
        kept.append(p)
    if len(kept)==1 and len(parts)==2 and not case.comps and not pdf_rows and len(kept[0]['rows'])==len(parts[1]['rows']):
        # 완전한 사본 한 쌍은 종전의 구양식 단재적·계수 판독을 유지한다.
        return set()

    if pdf_rows:
        existing = Counter(map(key,pdf_rows))
        combined = sum((p['signature'] for p in kept),Counter())
        if existing != combined:
            conflict('기초자료 PDF와 작성본들의 측정행 범위가 다릅니다. PDF 원표를 유지하고 작성본 합계는 별도로 검토합니다.')
            return set()
        case.L.note('기초자료 PDF와 소반별 작성본의 측정행 합계가 같아 한 번만 반영했습니다.','검산')
        pdf_rows.clear()

    previous = list(case.comps)
    for p in kept:
        current = next((cp for cp in previous if p['signature'] <= Counter(map(key,cp['rows'])) and not (
            p['label'] and ce.comp_label(cp['label']) and p['label']!=cp['label'])),None)
        if current:
            for attr,k in (('areaHa','area'),('plotM2','plot')):
                if current.get(attr) and p[k] and abs(current[attr]-p[k])>1e-6:
                    conflict(f'{p["where"]}의 전체 면적 또는 표준지면적이 기초자료와 다릅니다.')
                current[attr] = current.get(attr) or p[k]
            case.L.note(f'{p["where"]}은 기초자료 원행에 포함되어 한 번만 반영했습니다.', '검산')
            continue
        label = p['label']
        if not label:
            matches = {cp['label'] for cp in case.comps if p['area'] and p['plot'] and
                       p['area']==cp.get('areaHa') and p['plot']==cp.get('plotM2')}
            if case.comps and len(matches)!=1:
                conflict(f'{p["where"]}에 소반 번호가 없고 면적도 다른 원표와 대응되지 않습니다. 소반 구분을 확인하세요.')
                continue
            label = next(iter(matches),'측정')
        if any(cp['label']!=label and not ce.comp_label(cp['label']) and not cp.get('explicitLabel') for cp in case.comps):
            conflict(f'{p["where"]}의 소반과 다른 원표의 소반을 대조할 수 없어 합산하지 않았습니다.')
            continue
        cp = forest_tables.put_comp(p['doc'],case.L,label,p['rows'],p['location'],area=p['area'],plot=p['plot'],
                                    sourceGrid=True, explicitLabel=bool(p['label']), planMeasured=True)
        case.comps.append(cp)
        case.L.note(f'{p["where"]} → 소반 {label} 측정 {len(p["rows"])}행 · 표본 {cp["sampleCount"]:g}본. 신청서 합계는 더하지 않았습니다.','검산')
    return {p['doc'].sha256 for p in parts}

def hidden_field_sheets(doc, ledger):
    """숨긴 자료표 중 실제 측정행이 있는 시트만 별도로 안내한다. 예약·조회 시트는 합산하지 않는다."""
    from .collect_extract import _grid
    for sheet, item in doc.sheets.items():
        if item.get('state','visible') == 'visible':
            continue
        if not any(isinstance(value,str) and re.fullmatch(_HEADER['sp'],tight(value),re.I)
                   for value,_ in item['cells'].values()):
            continue
        fields = {}
        for i,row in sheet_rows(_grid(item)):
            fields = _header(row) or fields
            if (fields and tight(row.get(fields['sp'])) not in ('','계','합계','총계','소계')
                    and all(_measure(row.get(fields[k])) for k in ('d','h','n'))):
                ledger.note(f'{doc.name} [{sheet}] {i}행부터 숨긴 측정자료가 있습니다. 숨긴 표는 집계에서 제외했습니다. 적용할 시트는 표시한 사본으로 확인하세요.', '확인')
                break


def _pdf_totals(doc, names):
    """동일 첨부의 수종별 집계표 kg·㎥ → 조사서 → 신청서 표시값이 맞는 산입 열만 확인한다."""
    summary, survey, totals, declared = {}, {}, [], []
    for page_no, page in enumerate(doc.pages,1):
        lines = page.get('lines', [])
        body = tight(' '.join(row['text'] for row in lines))
        table = '전체주산물' in body and '전체부산물' in body and '집계표' in body and '수량표' not in body
        form = '수허가자' in body and '수집기간' in body
        report = '수량조사서' in body and not form
        if not (table or form or report):
            continue
        for r,row in enumerate(lines,1):
            cells=[tight(run[4]) for run in row['runs']]
            numeric = [n for s in cells if (n:=_measure(s)) is not None]
            if form and len(numeric)==5:
                declared.append((page_no,numeric))
                continue
            if report and '계' in cells and len(numeric)==5:
                totals.append((page_no,numeric))
                continue
            matches = [n for n in names if n in cells]
            if len(matches)!=1:
                continue
            sp=matches[0]
            if table and len(numeric)==12:
                if sp in summary:
                    return
                summary[sp] = (*numeric[-4:],page_no,r)
            elif report and len(numeric) in (3,4):
                if sp in survey:
                    return
                survey[sp] = (*numeric[-3:],page_no,r)
    if set(names)!=summary.keys() or set(names)!=survey.keys() or len(totals)!=1:
        return
    # 원본 표시 수치는 소수 둘째 자리까지다. 각각의 표시 행과 합계에 최대 0.005의 반올림 오차만 허용한다.
    page_no, values = totals[0]
    approved = [p for p,row in declared if row==values]
    if len(approved)!=1:
        return
    area,volume,tons,conifer,broad = values
    if min(area,volume,tons)<=0 or abs(tons-conifer-broad)>.015001:
        return
    chosen = {}
    from_kg = {True:0.,False:0.}
    for sp in names:
        mainkg,main,bykg,by,sheet,line=summary[sp]
        v,t,category,report_page,report_line=survey[sp]
        matches=[]
        for included in (False,True):
            # ‘주산물 0’인 행은 포함 여부가 결과에 영향을 주지 않는다.
            if included and not main and not mainkg:
                continue
            expected = by + (main if included else 0)
            kg = bykg + (mainkg if included else 0)
            if abs(v-expected)<=(.015001 if included else .010001) and abs(kg/1000-t)<=.005011 and abs(t-category)<1e-7:
                matches.append(included)
        if len(matches)!=1:
            return
        chosen[sp] = (matches[0],True)
        from_kg[species.conifer(sp)] += (bykg + (mainkg if matches[0] else 0))/1000
    if (abs(sum(v[0] for v in survey.values())-volume)>.005001*(1+len(names)) or
            abs(from_kg[True]-conifer)>.005001+.00001*len(names) or
            abs(from_kg[False]-broad)>.005001+.00001*len(names) or
            abs(sum(from_kg.values())-tons)>.005001+.00001*len(names)):
        return
    where=f'{approved[0]}쪽 신청서 · {page_no}쪽 조사서 · {next(iter(summary.values()))[-2]}쪽 집계표'
    return dict(selected=chosen,summary=summary,survey=survey,area=area,volume=volume,tons=tons,
                src=Source(doc.name,where,sha256=doc.sha256))


def source_basis(case):
    """원표를 직접 읽은 동일 해시의 PDF에만 적용하며 다른 현장이나 수종으로 일반화하지 않는다."""
    if case.manual or not case.species_names or case.incomplete_species or case.pending_quantity:
        return
    hashes = {cp.get('sourceHash') for cp in case.comps}
    if len(hashes)!=1 or None in hashes:
        return
    doc = next((d for d in case.docs if d.in_scope and d.suffix=='.pdf' and d.sha256 in hashes),None)
    if doc is None or not all(s in tight(doc.text) for s in ('수량표','집계표','전체주산물','전체부산물','수허가자')):
        return
    prior = _pdf_totals(doc,case.species_names)
    if not prior or (case.L.get('collectAreaM2') and abs(case.L.get('collectAreaM2')-prior['area'])>.5):
        case.L.note(f'{doc.name}의 수종별 집계표와 조사서·신청서 산입량을 일치시킬 수 없어 원본의 산입 구분을 자동 적용하지 않았습니다.', '충돌')
        return
    for sp,(main,by) in prior['selected'].items():
        _,v1,_,v2,p,r=prior['summary'][sp]
        total,t,_,spage,sr=prior['survey'][sp]
        expr=f'{v1:,.2f} + {v2:,.2f}' if main else f'{v2:,.2f}'
        case.checks.append((f'원본 산입 · {sp}',f'{total:,.2f}㎥ · {t:,.2f}t',
                            f'{doc.name} {p}쪽 {r}행 {"주산물 + 부산물" if main else "부산물"} {expr}㎥ · {spage}쪽 {sr}행 대조'))
    return prior


def compare_pdf(case,summary,volume,tons):
    prior = getattr(case,'_pdf_basis',None)
    if not prior:
        return
    case.checks.append(('첨부 신청서 원문',f'{prior["volume"]:,.2f}㎥ · {prior["tons"]:,.2f}t',prior['src'].label()))
    delta = f'재산출 차이 {volume-prior["volume"]:+,.6f}㎥ · {tons-prior["tons"]:+,.6f}t'
    case.checks.append(('첨부 신청서 대비',delta,'재적 × 침엽수 0.85·활엽수 1.00 기준. 원문 표시 합계와 비교'))
    if case.main_rule!='source':
        return
    for row,sp in case.survey_sources:
        _,main,_,by,_,_=prior['summary'][sp]
        for col,expected in (('M',main),('O',by)):
            val=summary.read(f'{col}{row}')[0]
            if not isinstance(val,(float,int)) or abs(val-expected)>.005001:
                msg=f'첨부 원본 {sp} 재적과 재산출 집계표 {col}{row}가 다릅니다. 원측정행·계수·산입 범위를 확인하세요.'
                case.L.note(msg,'충돌')
                case.blocking.append(msg)
    if abs(volume-prior['volume'])>.005001 or abs(tons-prior['tons'])>.005001:
        case.L.note(f'첨부 원본의 산입 수종을 적용했습니다. 신청서 원문 {prior["volume"]:,.2f}㎥ · {prior["tons"]:,.2f}t, '
                    f'이번 계산 {volume:,.6f}㎥ · {tons:,.6f}t. {delta}. 기존 환산식을 유지하고 가감하지 않았습니다.', '충돌')
