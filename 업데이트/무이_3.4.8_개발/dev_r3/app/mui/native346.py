"""문자층 재적조서. 기재된 임소반·개소·수종과 행 합계가 확인된 문서만 채택한다."""
from collections import defaultdict
import re

from . import forest_tables, yield_rules


def _tight(s):
    return re.sub(r'\s+', '', s).replace('：', ':').replace('㏊', 'ha')


def _require(ok):
    if not ok:
        raise ValueError('표 머리글이나 원문 합계 불일치')


def _find(pattern, s):
    m = re.search(pattern, s)
    _require(m)
    return m[1]


def _label(text):
    from .collect_extract import comp_label
    key = comp_label(text)
    _require(key)
    return key


def _row(sp, d, h, n, u, v, page, mode):
    _require(yield_rules.canonical(sp)[0])
    _require(1 <= d <= 200 and 1 <= h <= 70 and n > 0 and u > 0 and v > 0)
    if mode == 'stand':
        # 산출서는 행별 재적이 소수 셋째 자리까지 기재된다.
        _require(abs(u*n-v) <= .00101)
    elif mode == 'total':
        # 적용된 본수에는 소수부가 보이지 않는다. 기재 본수와 재적은 각각 보존한다.
        _require(u*n-.000051 <= v < u*(n+1)+.000051)
    else:
        _require(abs(u*n-v) < .000051)
    return dict(speciesRaw=sp, dbh=d, height=h, count=n, unitVol=u, vol=v,
                src=f'{page}쪽 {sp} 경급 {d}㎝')


def _sum(rows, n, v, tol=.000051):
    _require(rows and sum(r['count'] for r in rows) == n)
    _require(abs(sum(r['vol'] for r in rows)-v) <= tol)


def _block(label, rows, loc, area, plot, volume, **extra):
    _require(area > 0 and plot > 0 and volume > 0 and rows)
    return dict(label=label, records=rows, location=loc, area=area, plot=plot,
                volume=volume, sourceGrid=True, **extra)


def _sample(lines, page):
    head = ''.join(_tight(x) for x in lines[:7])
    site = _find(r'조사지역:(.+?)영림계획구', head)
    area = float(_find(r'개소면적:([\d.]+)ha', head))
    plot = float(_find(r'표준지면적:([\d.]+)ha', head))*10000
    pos = int(_find(r'표준지개수:(\d+)개소', head))
    _require(0 < plot <= area*10000)
    start = next(i for i, t in enumerate(lines) if '평균수고' in _tight(t) and '단재적' in _tight(t))
    _require('직경급' in _tight(lines[start]) and 'ha당재적' in _tight(lines[start]))
    rows, group, names = [], [], []
    for line in lines[start+1:]:
        line = line.replace(',', '').strip()
        s = line.split()
        if s[0] in ('소계', '합계'):
            _require(len(s) == 5)
            n, v, per, total = int(s[1]), float(s[2]), float(s[3]), float(s[4])
            _require(abs(v*10000/plot-per) < .000051 and abs(per*area-total) < .000051)
            if s[0] == '합계':
                _require(not group and not names)
                _sum(rows, n, v)
                return site, area, plot, pos, rows, total
            sp = ''.join(names)
            # ‘참나무류 (신갈나무)’처럼 괄호에 적용 수종을 명시한 경우.
            named = re.fullmatch(r'참나무류\(([가-힣]+)\)', sp)
            sp = named[1] if named else sp
            part = [_row(sp, *a, page, 'sample') for a in group]
            _sum(part, n, v)
            rows.extend(part)
            names, group = [], []
            continue
        if not re.search(r'\d', line):
            names.append(_tight(line))
            continue
        _require(len(s) >= 7)
        if len(s) > 7:
            names.append(''.join(s[:-7]))
        d, h, n = map(int, s[-7:-4])
        u, v, per, total = map(float, s[-4:])
        _require(abs(v*10000/plot-per) < .000051 and abs(per*area-total) < .000051)
        group.append((d, h, n, u, v))
    raise ValueError('합계 없음')


def _samples(pages, indices):
    parts = [_sample(pages[i], i+1) for i in indices]
    site, area, plot = parts[0][:3]
    _require(all(p[:3] == (site, area, plot) for p in parts))
    _require(sorted(p[3] for p in parts) == list(range(1, len(parts)+1)))
    records = [r for p in parts for r in p[4]]
    plot = round(plot*len(parts), 6)
    total = sum(p[5] for p in parts)/len(parts)
    # 여러 개소가 같은 조사구역에 속하려면 앞장 수종별 ha당 본수도 일치해야 한다.
    form = pages[indices[0]-1] if indices[0] else []
    _require('벌채예정수량조사서' in _tight(''.join(form[:4])))
    bysp = defaultdict(int)
    for r in records:
        bysp[r['speciesRaw']] += r['count']
    counts = [tuple(map(float,m.groups())) for t in form
              if (m := re.search(r' (\d+) (\d+) ([\d.]+) ([\d.]+)$', t.replace(',', '')))]
    counts = [z for z in counts if z[2] > 0 and z[3] > 0]
    for raw in bysp.values():
        per = raw*10000/plot
        found = next((x for x in counts if abs(x[0]-per) < .001 and abs(x[1]-per*area) <= .50001), None)
        _require(found)
        counts.remove(found)
    matches = [m for t in form if (m := re.fullmatch(r'(\d+) ([\d.]+) \2 0 0 0 0', t.replace(',', '')))]
    _require(len(matches)==1)
    count, declared = int(matches[0][1]), float(matches[0][2])
    _require(abs(count-sum(bysp.values())*area*10000/plot) <= len(bysp)*.50001)
    _require(abs(declared-total) <= .00501*len(bysp))
    loc = '·'.join(str(i+1) for i in indices)+'쪽 표준지 재적조서'
    note = (f'{loc}의 {len(parts)}개소를 같은 조사구역 {area:g}ha로 확인했습니다. '
            f'표준지 합계 {plot:g}㎡, 표본 {sum(bysp.values())}본, 환산 재적 {total:g}㎥. '
            f'{indices[0]}쪽 벌채예정수량조사서의 수종별 반올림 후 합계는 {count:,}본, {declared:g}㎥입니다.')
    kind = '모두베기' if '모두베기' in _tight(''.join(form)) else None
    return [_block('조사구역', records, loc, area, plot, declared, fellCount=count,
                   workType=kind, nativeNote=note, sampleEstimate=total)]


def _stand(pages, ix):
    lines = pages[ix]
    head = ''.join(_tight(x) for x in lines[:8])
    key = _label(_find(r'임소반:([\d-]+)', head))
    stand = float(_find(r'임소반:[\d-]+면적:([\d.]+)ha', head))
    plot = float(_find(r'표준지면적:([\d.]+)ha', head))*10000
    _require(0 < plot <= stand*10000)
    start = next(i for i, t in enumerate(lines) if '수종경급수고본수단재적재적ha당재적총재적' in _tight(t))
    rows = []
    for t in lines[start+1:]:
        s = t.replace(',','').split()
        if _tight(t).startswith('소계'):
            _require(_tight(''.join(s[:-4])) == '소계')
            n, v, per, stock = int(s[-4]), float(s[-3]), float(s[-2]), float(s[-1])
            _sum(rows,n,v)
            _require(abs(v*10000/plot-per)<.01001 and abs(per*stand-stock)<.01001)
            break
        _require(len(s)==6)
        rows.append(_row(s[0], int(s[1]), int(s[2]), int(s[3]), float(s[4]), float(s[5]), ix+1, 'stand'))
    else:
        raise ValueError('소계 없음')
    plans = []
    for i, page in enumerate(pages[:ix]):
        t = _tight(''.join(page)).replace(',','')
        if '산림조사야장' not in t or '임반/소반:'+key not in t and '임반/소반'+key not in t:
            continue
        if '벌채종주벌(모두베기)' not in t:
            continue
        for a,vv in re.findall(r'면적([\d.]+)ha재적([\d.]+)㎥',t):
            plans.append((i+1,float(a),float(vv)))
    _require(len(plans)==1)
    page, area, volume = plans[0]
    _require(0<area<=stand and abs(area*per-volume)<.011)
    loc = f'{page}쪽 산림조사야장·{ix+1}쪽 표준지 재적조서 및 축적 산출서'
    note = (f'{loc}. 소반 {key}의 입목지 {stand:g}ha·{stock:g}㎥와 '
            f'벌채면적 {area:g}ha·{volume:g}㎥를 구분했습니다. 표본 {n}본, 기재 재적 합계 {v:g}㎥.')
    return _block(key, rows, loc, area, round(plot,6), volume, standHa=stand, stockTotal=stock,
                  surveySheet=f'{page}쪽 산림조사야장', workType='모두베기', fellKind='주벌', nativeNote=note)


def _section(pages, ix, end):
    text = _tight(''.join(pages[ix])).replace(',', '')
    area = int(_find(r'벌채면적(\d+)㎡', text))
    volume = float(_find(r'벌채재적([\d.]+)㎥', text))
    key = _label(_find(r'임반([\d-]+)', text)+'-'+_find(r'소반([\d-]+)', text))
    summary = {}
    for t in pages[ix]:
        m = re.fullmatch(r'([가-힣]+)(\d+)본\1([\d.]+)㎥', _tight(t).replace(',', ''))
        if m:
            _require(m[1] not in summary)
            summary[m[1]] = int(m[2]), float(m[3])
    count, stated = summary.pop('계')
    _require(count==sum(k[0] for k in summary.values()) and abs(stated-volume)<1e-7)
    _require(abs(sum(k[1] for k in summary.values())-volume)<.0001)
    records = []
    for i in range(ix+1,end):
        lines = pages[i]
        if not lines or _tight(lines[0]) != '재적조서':
            continue
        head = _tight(''.join(lines[:8]))
        _require(head.endswith('흉고본수수고단재적재적비고직경'))
        label = _label(_find(r'임반:([\d-]+)',head)+'-'+_find(r'소반:([\d-]+)',head))
        _require(label==key)
        sp = _find(r'수종:([가-힣]+?)신고인:',head)
        n, v = summary.pop(sp)
        rows = []
        previous = 0
        for line in lines[8:-1]:
            s = line.replace(',', '').split()
            d = int(s[0])
            _require(d>previous)
            previous = d
            if len(s)==1 or s[1:]==['-']*4:
                continue
            _require(len(s)==5)
            num, h, u, vv = int(s[1]), int(s[2]), float(s[3]), float(s[4])
            if num==h==u==vv==0:
                continue
            rows.append(_row(sp, d, h, num, u, vv, i+1, 'total'))
        foot = lines[-1].replace(',','').split()
        _require(len(foot)==3 and foot[0]=='계' and int(foot[1])==n and float(foot[2])==v)
        _sum(rows,n,v,.00501+len(rows)*.00005)
        records.extend(rows)
    _require(not summary and records)
    loc = f'{ix+1}~{end}쪽 재적조서 집계표와 수종별 별지'
    note = (f'{loc}의 임소반 {key}, 벌채면적 {area:,}㎡, 벌채 본수 {count:,}본, '
            f'벌채재적 {volume:g}㎥를 대조했습니다. 별지의 본수는 전체 벌채 본수여서 '
            '면적비를 다시 곱하지 않습니다. 기재 본수×단재적과 재적 열에 차이가 있어 각각 보존했습니다.')
    return _block(key, records, loc, area/10000, area, volume, fellCount=count,
                  expandedCounts=True, nativeNote=note)


def survey_plots(doc, ledger):
    """원문 페이지를 전부 검산한 뒤에만 소반별로 등록한다. 작성본은 읽지 않는다."""
    if not getattr(doc,'pages',None) or getattr(doc,'group',None)=='baseline':
        return []
    pages = [[x['text'].strip() for x in p.get('lines') or [] if x.get('text','').strip()]
             for p in doc.pages]
    titles = [_tight(p[0]) if p else '' for p in pages]
    samples = [i for i,t in enumerate(titles) if t=='표준지재적조서' and
               '평균수고' in _tight(''.join(pages[i][:10]))]
    stands = [i for i,t in enumerate(titles) if t=='표준지재적조서및축적산출서']
    sums = [i for i,t in enumerate(titles) if t=='재적조서집계표' and
            '수종별벌채본수수종별벌채재적' in _tight(''.join(pages[i]))]
    if sum(bool(x) for x in (samples,stands,sums))!=1:
        return []
    try:
        if samples:
            _require(len(samples)==titles.count('표준지재적조서'))
            blocks = _samples(pages, samples)
        elif stands:
            blocks = [_stand(pages, ix) for ix in stands]
        else:
            _require(len(sums)==titles.count('재적조서집계표'))
            blocks = [_section(pages,ix,end) for ix,end in zip(sums,sums[1:]+[len(pages)])]
        _require(len({b['label'] for b in blocks})==len(blocks))
    except (ValueError, KeyError, IndexError, StopIteration, OverflowError):
        ledger.note(f'{doc.name} 재적조서의 소반·면적·수종·본수·재적이 모두 일치하는지 확인하지 못해 일부 행만 사용하지 않았습니다.', '확인')
        return []
    out = []
    for block in blocks:
        ledger.note(block.pop('nativeNote'), '검산')
        out.append(forest_tables.put_comp(doc, ledger, **block))
    return out


def confirm_species_totals(case, permits):
    """신고수리증의 수종별 행·계와 기초자료의 소반 합계가 모두 일치할 때만 바로잡는다."""
    from decimal import Decimal
    from .ledger import Source
    if not case.comps or not all(cp.get('expandedCounts') for cp in case.comps):
        return
    raw_count = sum(cp['fellCount'] for cp in case.comps)
    raw_volume = sum(Decimal(str(cp['volume'])) for cp in case.comps)
    area = sum(cp['areaHa'] for cp in case.comps)
    options = []
    for doc in permits:
        if getattr(doc, 'wrong_round', False):
            continue
        for i, page in enumerate(doc.pages,1):
            lines = [_tight(r['text']) for r in page.get('lines') or []]
            text = ''.join(lines)
            if '신고수리증' not in text or '신청수량' not in text or '본수' not in text:
                continue
            m = re.search(r'벌채면적(\d+(?:\.\d+)?)ha', text)
            if not m or abs(float(m[1])-area) > .00001:
                continue
            pairs = []
            for line in lines:
                m = re.fullmatch(r'(.+?)(\d+(?:,\d{3})*\.\d{2})(\d+(?:,\d{3})*)', line)
                if not m or not re.search(r'[가-힣]$', m[1]):
                    continue
                v, n = Decimal(m[2].replace(',','')), int(m[3].replace(',',''))
                if m[1] in ('계','합계'):
                    if (len(pairs)>=2 and sum(x[0] for x in pairs)==v==raw_volume
                            and sum(x[1] for x in pairs)==n==raw_count):
                        options.append((doc, i, pairs))
                    break
                pairs.append((v, n))
    if len(options)!=1:
        return
    doc, page, pairs = options[0]
    ledger = case.L
    official = getattr(case,'official344',{})
    srcs = getattr(case,'_sources344',{})
    if 'latestPermitNo' in official and getattr(srcs.get('latestPermitNo'),'sha256',None)!=doc.sha256:
        return
    values = [('acceptVolume', float(raw_volume), '공문 벌채재적(㎥)'),
              ('acceptCount', raw_count, '공문 벌채 본수')]
    for j,(key,value,_) in enumerate(values):
        old = ledger.get(key)
        if old not in (None,value):
            if not any(float(p[j])==old for p in pairs):
                return
            if any(s.sha256 and s.sha256!=doc.sha256 for s in ledger.facts[key].sources):
                return
    src = Source(doc.name, f'{page}쪽 신고수리증 수종별 신청수량 계', sha256=doc.sha256)
    for k,v,label in values:
        if ledger.get(k) not in (None,v):
            ledger.note(f'{src.label()} · {label} 수종 한 행의 {ledger.get(k):,}을 계 {v:,}으로 정정했습니다. '
                        f'신청수량 {len(pairs)}행과 소반별 재적조서의 합계가 일치합니다.', '검산')
        ledger.put(k,v,label,src,note='신고수리증 수종별 합계와 소반별 재적조서 일치',override=True)
        ledger.facts[k].need = ''
        srcs[k], official[k] = src, v
