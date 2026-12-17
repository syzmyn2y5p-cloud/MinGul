"""숲가꾸기·매목조사 원장의 열 구조와 소반별 합계 대조."""
import math
import re
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from . import parcel
from .collect_extract import comp_label
from .forest_tables import put_comp
from .ledger import Source


def _text(v):
    return re.sub(r'\s+', '', str(v if v is not None else ''))


def _positive(x):
    return type(x) in (int, float) and math.isfinite(x) and x > 0


def _same(a, b):
    return _positive(a) and _positive(b) and abs(a - b) < 1e-6


def _v(sheet):
    return lambda ref: sheet['cells'].get(ref, (None,))[0]


def _error(doc, ledger, why):
    message = f'{doc.name} {why}'
    ledger.note(message, '확인')
    doc.collect_table_errors = list(dict.fromkeys([*getattr(doc, 'collect_table_errors', []), message]))


def _end(v, col, start, title):
    return next((i for i in range(start, 3001) if _text(v(f'{col}{i}')) == title), None)


def _row(doc, name, i, sp, dbh, height, count, unit):
    if not re.fullmatch('[가-힣()0-9]+', sp) or not all(map(_positive, (dbh, height, count, unit))):
        return None
    if dbh > 200 or height > 80 or int(count) != count:
        return None
    return dict(speciesRaw=sp, dbh=dbh, height=height, count=int(count), unitVol=unit,
                vol=round(count*unit, 8), src=f'{doc.name} [{name}] {i}행')


def _thinning(doc, ledger, pair):
    (name, v), (cut_name, cut) = pair
    m = re.fullmatch(r'(\d+-\d+)\s+(\d+-\d+)', str(v('C4')).strip())
    area, plot = v('H3'), v('H4')
    if not m or not _positive(area) or not _positive(plot) or plot > area:
        return
    label = comp_label('-'.join(m.groups()))
    if any(not v(k) or v(k) != cut(k) for k in ('C3','C4','H3','H4')):
        return
    tables = []
    for tab, cell in pair:
        end = _end(cell, 'A', 7, '합계')
        if not end:
            return
        rows, sp = [], ''
        n = vol = 0
        for i in range(7, end):
            raw, dbh, count, h, u, total, volume = [cell(f'{c}{i}') for c in 'ABCDEHI']
            if _text(dbh) == '계':
                sp = ''
                continue
            if raw:
                sp = _text(raw)
            if count in (None, '', 0) and total in (None, '', 0):
                continue
            row = _row(doc, tab, i, sp, dbh, h, count, u)
            if not row or not _positive(total) or not _positive(volume):
                return
            rows.append(row)
            n += total
            vol += volume
        if not (_same(sum(r['count'] for r in rows), cell(f'C{end}')) and
                _same(n, cell(f'H{end}')) and _same(vol, cell(f'I{end}'))):
            return
        tables.append((rows, n, round(vol, 6), end))
    (rows, n, vol, end), (removed, count, volume, last) = tables
    def tally(records):
        counts = defaultdict(int)
        for r in records:
            counts[r['speciesRaw'],r['dbh']] += r['count']
        return counts
    standing = tally(rows)
    if count > n or volume > vol or any(c > standing[k] for k,c in tally(removed).items()):
        return
    location = f'{cut_name}!A7:I{last} · H3:H4 · 전체 임분 {name}!A7:I{end}'
    ledger.note(f'{doc.name} 소반 {label} 전체 {n:g}본 중 제거 {count:g}본, 잔존 {n-count:g}본. 수량표에는 제거목 표본 {sum(r["count"] for r in removed):g}본만 적용했습니다.', '검산')
    return put_comp(doc, ledger, label, removed, location, area, round(plot*10000, 6),
                    thin=True, standHa=area, standCount=n, standVolume=vol, stockTotal=vol,
                    survey346=True, standRows=rows,
                    fellCount=count, volume=volume, remainCount=n-count,
                    remainVolume=round(vol-volume, 6), purpose='숲가꾸기',
                    workType='솎아베기', fellKind='솎아베기', volumeSheet=cut_name, planMeasured=True)


def _plots(doc, ledger, name, v, details):
    m = re.fullmatch(r'(\d+(?:\.\d+)?)(?:ha|㏊)', _text(v('Z2')), re.I)
    key = _text(v('P2')).removesuffix('소반')
    im = _text(v('M2')).removesuffix('임반')
    area = v('AC2')
    if not m or not im or not re.fullmatch(r'\d+-\d+', key) or not _positive(area):
        return
    area = round(area, 8)
    plot = round(float(m[1])*10000, 6)
    end = _end(v, 'A', 5, '합계')
    if not end or not 0 < plot <= area*10000:
        return
    rows, skipped, sp = [], [], ''
    for i in range(5, end):
        if v(f'A{i}'):
            sp = _text(v(f'A{i}'))
        if sp == '소계':
            continue
        dbh, count, height, unit = (v(f'{c}{i}') for c in 'BWXY')
        raw = [v(f'{c}{i}') for c in 'CDEFGHIJKLMNOPQRSTUV']
        if any(x not in ('',None,0) and not _positive(x) for x in raw):
            return
        if sum(x or 0 for x in raw) != (count or 0):
            return
        if not count:
            continue
        if _positive(dbh) and _positive(count) and not height and not unit:
            skipped.append((i,count))
            continue
        row = _row(doc, name, i, sp, dbh, height, count, unit)
        if not row:
            return
        if row['speciesRaw']=='기타':
            row['speciesRaw']='기타(수종미확인)'
        rows.append(row)
    sample = sum(r['count'] for r in rows) + sum(n for _,n in skipped)
    if not rows or sample != v(f'W{end}'):
        return
    stand, volume = v(f'Z{end}'), v(f'AC{end}')
    matches = []
    for source, tab, cell in details:
        for i in range(5,1001):
            if _text(cell(f'B{i}')) != im or _text(cell(f'C{i}')) != key:
                continue
            if not (_same(cell(f'G{i}'),area) and _same(cell(f'I{i}'),stand)
                    and _same(cell(f'K{i}'),volume)):
                continue
            per, rate, rest = (cell(f'{c}{i}') for c in 'LMP')
            if all(map(_positive,(per,rate,rest))) and _same(per+rest,stand):
                matches.append((source, tab, i, per, rate))
    if len(matches) != 1:
        _error(doc,ledger,f'[{name}] {im} {key}소반 표준지 {sample:g}본. 소반별 제거량 대조가 필요해 전체 입목을 벌채 수량으로 쓰지 않았습니다.')
        return
    source, tab, i, per, rate = matches[0]
    label = f'{im}-{key}'
    def product(q):
        return Decimal(str(q))*Decimal(str(area))
    count = int(product(per).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    whole = int(product(stand).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    cut = float(product(rate).quantize(Decimal('.01'), rounding=ROUND_HALF_UP))
    if cut > volume:
        return
    loc = f'{name}!A2:AC{end}'
    cp = put_comp(doc,ledger,label,rows,loc,area,plot,thin=True,standCount=whole,
                  standVolume=volume, standHa=area, stockTotal=volume, survey346=True,
                  fellCount=count, volume=cut, planMeasured=True,
                  workType='솎아베기', fellKind='솎아베기')
    ledger.put(f'comp.{label}.removalHa',f'{per:g}본/ha · {rate:g}㎥/ha',f'{label} ha당 제거량',
               Source(source.name,f'{tab}!G{i}:P{i}',sha256=source.sha256))
    ledger.note(f'{source.name} [{tab}] {i}행 소반 {label} 제거량 × {area:g}ha = {count:g}본 · {cut:g}㎥ (각각 본·0.01㎥ 단위 반올림).','산식')
    cp['holdQuantity346'] = f'소반 {label}의 표준지 계는 전체 입목입니다. 제거목의 경급별 측정행을 확인할 때까지 수집량 산출을 보류했습니다.'
    warnings = []
    if skipped:
        warnings.append(f'표본 {sample:g}본 중 수고·단재적이 없는 {sum(n for _,n in skipped):g}본 제외({", ".join(str(j) for j,_ in skipped)}행)')
    if any(r['speciesRaw']=='기타(수종미확인)' for r in rows):
        warnings.append('‘기타’의 침·활엽 구분 미확인')
    if warnings:
        cp['plotReview344'] = f'{doc.name} [{name}] ' + ' · '.join(warnings) + '. 원표 확인 전 수량 확정 보류.'
    return cp


def _trees(doc, tab, v):
    label = comp_label(v('E2'))
    area, plot = v('L5'), v('L3')
    if not label or not _positive(area) or not _positive(plot) or plot > area:
        return
    end = _end(v, 'B', 21, '총계')
    if not end or _text(v('E4')) not in ('개벌','모두베기'):
        return
    rows, sp = [], ''
    total, volume = 0, 0
    for i in range(21,end):
        raw, dbh, h, unit, n, vol, sample = (v(f'{c}{i}') for c in 'BCDEFHV')
        if _text(dbh) == '소계':
            sp = ''
            continue
        if raw:
            sp = _text(raw)
        if sample in (None,'',0) and n in (None,'',0):
            continue
        row = _row(doc, tab, i, sp, dbh, h, sample, unit)
        if not row or not _positive(n) or not _same(n*unit,vol) or not _same(n,v(f'N{i}')):
            return
        rows.append(row)
        total += n
        volume += vol
    if not rows or not _same(total,v('F13')) or not _same(total,v(f'F{end}')):
        return
    if not _same(sum(r['count'] for r in rows),v(f'V{end}')) or not _same(volume,v(f'H{end}')):
        return
    return dict(doc=doc, label=label, site=_text(v('E2')), area=area, plot=round(plot*10000,6),
                rows=rows, count=total, volume=round(volume,6), loc=f'{tab}!B2:V{end}')


def _combine(parts, summaries, ledger, out):
    base = parts[0]
    n = sum(b['count'] for b in parts)
    vol = round(sum(b['volume'] for b in parts), 6)
    label = base['label']
    matches = []
    for doc, tab, v in summaries:
        if comp_label(v('B5')) != label or not _same(v('H5'), base['area']):
            continue
        if not _text(v('C5')) or _text(v('C5')).split('면')[-1] not in base['site']:
            continue
        matches.append((doc, tab, v))
    valid = len(parts) == 1 and not matches
    if len(matches) == 1:
        doc, tab, v = matches[0]
        valid = _same(v('E17'),n) and _positive(v('G17')) and abs(v('G17')-vol)<.00501
        if len(parts)>1:
            valid = valid and len(parts)==2 and all(_positive(v(f'E{i}')) for i in (14,16)) and all(
                _same(p['count'],v(f'E{i}')) and _positive(v(f'G{i}')) and abs(p['volume']-v(f'G{i}'))<.00501
                for p,i in zip(sorted(parts,key=lambda b:-b['count']), sorted([14,16],key=lambda j:-v(f'E{j}'))))
    if not valid:
        _error(base['doc'], ledger, f'소반 {label}의 매목 집계와 총괄표의 본수·재적 대조가 필요해 합산하지 않았습니다.')
        return
    rows = [r for p in parts for r in p['rows']]
    cp = put_comp(base['doc'],ledger,label,rows,base['loc'],base['area'],base['plot'],
                  fellCount=n,volume=vol,standCount=n,standVolume=vol,workType='개벌',
                  fellKind='개벌',planMeasured=True,mergedBooks=len(parts), survey346=True,
                  standHa=base['area'], stockTotal=vol)
    fact = f'측정 {len(rows):,}행 · {cp["sampleCount"]:,}본 · 적용면적 {base["plot"]:,}㎡'
    if len(parts)>1:
        for p in parts[1:]:
            ledger.put(f'comp.{label}',fact,f'소반 {label} 조사 내용',Source(p['doc'].name,p['loc'],sha256=p['doc'].sha256))
        ledger.note(f'{doc.name} [{tab}] E14:G17 이용가능·이용불가 구분과 매목조사 {len(parts)}건 합계가 일치합니다. 소반 면적은 한 번만 반영했습니다.','검산')
        cp['plotReview344'] = f'소반 {label} 매목조사 총계에는 이용불가 구분이 포함되어 있어 수집량 산입 범위 확인이 필요합니다.'
        cp['holdQuantity346'] = cp['plotReview344']
    out[base['doc'].sha256].append(cp)


def _design_area(doc, tab, v, ledger):
    project, collect = v('G4'), v('J4')
    if _text(v('A4')) != '총계' or not _positive(project) or not _positive(collect) or collect>project:
        return
    for name, sh in doc.sheets.items():
        if sh.get('state','visible')=='visible':
            continue
        cell = _v(sh)
        if '소반별표준지조사현황' in _text(cell('A1')) and any(cell(f'{c}7')=='#REF!' for c in ('A','B','Y','Z')):
            ledger.note(f'{doc.name} [{name}] 숨김 시트 A7:B7 또는 Y7:Z7에 참조 오류(#REF!)가 있어 제거량 산출 근거로 사용하지 않았습니다.', '확인')
        if _text(cell('A1')) == '임소반' and _text(cell('D3')).startswith('표준지입목수량') and comp_label(name) and comp_label(cell('D1')) != comp_label(name):
            ledger.note(f'{doc.name} 숨김 시트 [{name}]의 소반과 D1({cell("D1")})이 다릅니다. 보이는 원표에서 확인된 범위만 반영했습니다.', '충돌')
            break
    ledger.put('designProjectHa',round(project,8),'설계 사업면적(ha)',Source(doc.name,f'{tab}!G4',sha256=doc.sha256))
    ledger.put('collectAreaM2',round(collect*10000,4),'산물수집면적(㎡)',Source(doc.name,f'{tab}!J4',sha256=doc.sha256),
               status='계산',note=f'대상지조서 산물수집 {collect:g}ha × 10,000')
    ledger.note(f'{doc.name} [{tab}] 사업면적 {project:g}ha와 산물수집 {collect:g}ha를 구분했습니다. 사업면적을 벌채면적으로 확정하지 않았습니다.','범위')


def read_surveys(scoped, ledger, target=None):
    """새 원장만 해시별로 반환한다. 숨김 시트·작성본·예시 자료는 읽지 않는다."""
    out, details, summaries, tasks = {}, [], [], []
    groups = defaultdict(list)
    for doc in scoped:
        if not doc.sheets or doc.group == 'baseline' or not getattr(doc,'in_scope',True):
            continue
        if any(re.search(r'신청서|수집신고서|미이용예정수량조사서|수집허가증',_text(n)) for n in doc.sheets):
            continue
        pair, cuts = [], []
        for tab, sheet in doc.sheets.items():
            if sheet.get('state','visible')!='visible' or re.search('예시|예제|견본|샘플',_text(tab)):
                continue
            v = _v(sheet)
            def match(**fields):
                return all(_text(v(k))==s for k,s in fields.items())
            if match(A1='총재적산출서',A6='수종',C6='본수(본)',D6='수고(m)',F6='ha당',H6='소반전체',A8='총계') and _text(v('B6')).startswith('직경') and '단재적' in _text(v('E6')):
                cp=_total_grid(doc,ledger,tab,v)
                if cp:out.setdefault(doc.sha256,[]).append(cp)
                continue
            if match(B3='임반',C3='소반',L3='ha당제거량',L4='본수',M4='재적(㎥)'):
                details.append((doc,tab,v))
            if match(A1='대상지내역',B2='소반',H2='벌채면적',E9='총본수',G9='총재적',B17='합계'):
                summaries.append((doc,tab,v))
            if match(A1='대상지조서',A2='임소반',G2='사업면적',J2='산물수집(ha)'):
                _design_area(doc,tab,v,ledger)
            if match(B1='매목조사재적집계표',B17='수종',F17='제거목',J17='잔존목',V18='제거목',F20='(본/대상지)',M3='ha',M5='ha'):
                tasks.append((doc,'trees',v('E2'),(tab,v)))
            if match(A1='표준지재적조사',A3='수종',B3='경급',W4='계',X3='수고',Y3='단재적',AB3='소반전체'):
                tasks.append((doc,'plot',v('C2'),(tab,v)))
            if match(A5='수종',C5='본수',F5='ha당',H5='소반전체',H6='본수') and '산림소재지' in _text(v('A3')) and '표준지면적' in _text(v('G4')):
                if match(A1='재적조서'):
                    pair.append((tab,v))
                if match(A1='제거량산출서'):
                    cuts.append((tab,v))
        if len(pair)==len(cuts)==1:
            tasks.append((doc,'thinning',pair[0][1]('C3'),pair+cuts))
    for doc, kind, address, data in tasks:
        sha = doc.sha256
        out.setdefault(sha,[])
        if target and not getattr(doc,'user_selected',False):
            point = parcel.parse(str(address or ''))
            if not point or not parcel.same(point,target):
                ledger.note(f'{doc.name} 측정표의 필지를 확인하지 못해 제외했습니다.', '범위')
                continue
        if kind=='trees':
            part = _trees(doc,*data)
            if part:
                groups[part['site'],part['area'],part['plot']].append(part)
                continue
        elif kind=='plot':
            cp = _plots(doc,ledger,*data,details)
            if cp:
                out[sha].append(cp)
                continue
        else:
            cp = _thinning(doc,ledger,data)
            if cp:
                out[sha].append(cp)
                continue
        if not getattr(doc,'collect_table_errors',None):
            _error(doc, ledger, '측정행·면적·본수·재적 합계를 확인할 수 없어 소반 수량 집계를 보류했습니다.')
    for parts in groups.values():
        _combine(parts,summaries,ledger,out)
    return out



def _total_grid(doc,ledger,tab,v):
    """수종 아래의 원행만 채택. 2단 머리글과 전체·ha당·소반전체 열을 구별한다."""
    if '면적' not in _text(v('A3')) or '표준지면적' not in _text(v('A4')):return
    if any(_text(v(k)).lower() not in ('ha','㏊') for k in ('D3','D4')):return
    area,plot,n,total,volume=(v(k) for k in ('C3','C4','C8','H8','I8'))
    if not all(_positive(x) for x in (area,plot,n,total,volume)) or area<plot:return
    records=[]
    groups=[]
    name=''
    count=expanded=0
    end=0
    for i in range(9,1001):
        a,b,c,d,e,h=(v(col+str(i))for col in 'ABCDEH')
        if _text(b)=='소계':
            if not count and not c:
                name=''
                continue
            if not name or count!=c or expanded!=h:return
            groups.append((name,count,expanded))
            end=i
            name=''
            count=expanded=0
            continue
        if a:
            if count:return
            name=_text(a)
        if c in (0,'',None):continue
        if not name or not _positive(h) or int(h)!=h:return
        r=_row(doc,tab,i,name,b,d,c,e)
        if not r:return
        records.append(r)
        count+=c
        expanded+=h
    if count or not groups or sum(x[1] for x in groups)!=n or sum(x[2] for x in groups)!=total:return
    loc=f'{tab}!A8:I{end}'
    label=comp_label(tab) or '전체'
    cp=put_comp(doc,ledger,label,records,loc,area,round(plot*10000,6),sourceHash=doc.sha256,
                volume=volume,sourceGrid=True,survey346=True,fellCount=total,standCount=total,standHa=area,stockTotal=volume,planMeasured=True,totalGrid346=True)
    warnings=[]
    if abs(cp['countEstimate']-total)>1:
        warnings.append(f'표본의 면적 환산 {cp["countEstimate"]:,.2f}본과 원표 소반전체 {total:,}본이 다릅니다.')
    for sheet,sh in doc.sheets.items():
        if sh.get('state','visible')!='visible':continue
        w=_v(sh)
        if '표준지조사내역' in _text(w('A1')) and _same(w('B3'),area) and _same(w('B4'),plot):
            names=[(_text(w('A'+str(i))),w('B'+str(i)))for i in range(7,100) if _positive(w('B'+str(i)))]
            for tree,qty,_ in groups:
                if not any(qty==k and tree==sp for sp,k in names):
                    warnings.append(f'{tab} {tree} {qty:,}본과 {sheet}의 수종 표기를 대조하세요.')
    if warnings:cp['plotReview344']=' '.join(warnings)
    ledger.note(f'{doc.name} {loc} · 표본 {n:,}본, {len(groups)}개 수종 소계 및 소반 합계 {total:,}본 대조. 비고·ha당 열 제외.','검산')
    return cp
