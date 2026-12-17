"""동일 현장의 기존 양식에서 주산물 포함 여부와 kg 단위 반올림 순서를 검증한다."""
from collections import Counter, defaultdict
from pathlib import Path
import math
import re

from . import collect_extract as ce, history, species, yield_rules
from .ledger import Source


def _same(x,y):
    return (type(x) in (float,int) and type(y) in (float,int) and math.isfinite(x) and math.isfinite(y)
            and abs(x-y)<=1e-6)


def _formula(v):
    return re.sub(r"[\s'$]",'',v or '').lstrip('=').upper()


def _exact_siblings(case):
    """자동으로 고르는 자료는 같은 수집신청 폴더의 공문·기초자료 두 원본 이상 SHA-256 일치 시만."""
    from .evidence import Doc, sha256_file
    attachments={d.sha256:d for d in case.docs if d.in_scope and d.suffix=='.pdf' and d.group in ('permit','design')}
    if len(attachments)<2 or not case.parcel or not case.L.get('permitNo'):
        return
    if case.options.get('batch') not in ('','1차',None):
        return
    sizes={getattr(d,'size',None) for d in attachments.values()}
    found={}
    for root in history.roots():
        try:
            root=Path(root).resolve()
            if not root.is_dir(): continue
            groups=defaultdict(set)
            for f in root.rglob('*.pdf'):
                if f.is_file() and f.stat().st_size in sizes and f.resolve().is_relative_to(root):
                    sha=sha256_file(f)
                    if sha in attachments:
                        groups[f.parent].add(sha)
            for folder,digests in groups.items():
                if digests!=set(attachments):continue
                for f in folder.glob('*.xlsx'):
                    if not f.is_file() or f.name.startswith('~$') or not f.resolve().is_relative_to(root):continue
                    d=Doc(f,f.name)
                    if d.sheets and ce.quantity_sheets(d.sheets):
                        found[d.sha256]=d
        except (OSError,ValueError):
            continue
    yield from found.values()


def work_basis(case):
    if (case.manual or case.multi or not case.measure or not case.species_names or case._combined_books or
            case.options.get('mainRule') not in (None,'','auto') or case.options.get('collectKind','new')!='new'):
        return
    doc=getattr(case,'_source_book',None)
    choices=[doc] if doc else _exact_siblings(case)
    valid=[]
    for d in choices:
        try:
            item=_validate(case,d)
        except (TypeError,ValueError,IndexError,KeyError,ArithmeticError):
            item=None
        if item:
            valid.append(item)
    if not valid:return
    if len(valid)>1 and any((r['selected'],r['summary'])!=(valid[0]['selected'],valid[0]['summary']) for r in valid[1:]):
        msg='동일 현장 작성본들의 수종별 주산물·부산물 범위가 다릅니다. 원본을 선택하세요.'
        case.L.note(msg,'충돌')
        case.blocking.append(msg)
        return
    basis=valid[0]
    case.L.note(f'{basis["src"].label()} · 수량표 {len(case.measure)}행, 전체·표준지 면적, 집계표 및 조사서의 수종별 산입과 중량을 확인했습니다.', '검산')
    return basis


def _validate(case,doc):
    v=ce.read_collect_workbook(doc)
    def get(k):return (v.get(k) or (None,))[0]
    l=case.L.get
    if (not get('measurement') or not l('permitNo') or ce.compact(str(get('permitNo')))!=ce.compact(str(l('permitNo')))
            or not _same(get('collectAreaM2'),l('collectAreaM2')) or not _same(get('areaHa'),l('surveyAreaHa'))
            or not _same(get('plotAreaM2'),l('plotAreaM2')) or get('plotAreaM2')<=0):
        return
    if l('permitDate') and re.sub(r'\D','',str(get('permitDate')))!=re.sub(r'\D','',str(l('permitDate'))):
        return
    address=case.parcel.display() if case.parcel else ''
    def canon(s):return yield_rules.canonical(s,address)[0] or s
    def key(r):return canon(r['species']),r['dbh'],r['height'],r['count']
    if Counter(map(key,case.measure))!=Counter(map(key,get('measurement'))):
        return
    # 검증된 산식만 허용한다. 외부참조 및 조정 상수는 복사하지 않는다.
    sh=doc.sheets[v['measurement'][1]]['cells']
    sum_rows=defaultdict(lambda:[0.,0.,0.,0.])
    scale=get('areaHa')*10000/get('plotAreaM2')
    for r in get('measurement'):
        i=r['row']
        cells=[sh[k+str(i)] for k in 'TUVW']
        if [_formula(expr) for _,expr in cells] != [
            f'IF(F{i}>10,L{i}-R{i},0)', f'IF(F{i}>10,J{i}-S{i},0)',
            f'IF(F{i}<=10,L{i}+O{i},O{i}+R{i})', f'IF(F{i}<=10,J{i}+P{i},P{i}+S{i})']:
            return
        for j,(value,_) in enumerate(cells):
            sum_rows[canon(r['species'])][j]+=value*scale
    if set(sum_rows)!=set(case.species_names):return
    summary={}
    sheet=next(n for n in doc.sheets if ce.compact(n)=='집계표')
    cells=doc.sheets[sheet]['cells']
    for i in range(12, 12+len(sum_rows)):
        name=canon(cells[f'C{i}'][0])
        numbers=tuple(cells[f'{k}{i}'][0] for k in 'LMNO')
        if name not in sum_rows or name in summary or not all(_same(a,b) for a,b in zip(numbers,sum_rows[name])):
            return
        summary[name]=(*numbers,0,i)
    selected={}
    volume=con=broad=0.
    for row in get('surveySpecies'):
        if row.get('species') in (None,'',0,'0'):continue
        sp=canon(row['species'])
        if sp not in summary or sp in selected:return
        mkg,m3,bkg,b3,_,i=summary[sp]
        expr=_formula(row['formulas']['J'])
        if expr==f'집계표!M{i}+집계표!O{i}': main=True
        elif expr==f'집계표!O{i}': main=False
        else:return
        weight=(bkg+(mkg if main else 0))/1000
        vol=b3+(m3 if main else 0)
        is_con=species.conifer(sp)
        target,other=('coniferT','broadleafT') if is_con else ('broadleafT','coniferT')
        if not (_same(weight,row['totalT']) and _same(vol,row['volume']) and _same(weight,row[target])
                and row.get(other) in (None,0,0.0)):return
        selected[sp]=(main,True)
        volume+=vol
        if is_con:con+=weight
        else:broad+=weight
    if set(selected)!=set(sum_rows):return
    if not all(_same(get(key),amount) for key,amount in [('collectVolume',volume),('collectTotalT',con+broad),
                    ('collectConiferT',con),('collectBroadleafT',broad)]):
        return
    return dict(selected=selected,summary=summary,volume=volume,tons=con+broad,con=con,broad=broad,
                src=Source(doc.name,f"{v['measurement'][1]}!{v['measurement'][2]} · {sheet}!L12:O{11+len(summary)} · 조사서 · 허가신청서!E29:L29",sha256=doc.sha256))


def set_products(q,r):
    q.set(f'T{r}',None,formula=f'=IF(F{r}>10,L{r}-R{r},0)',exact=True)
    q.set(f'V{r}',None,formula=f'=IF(F{r}<=10,L{r}+O{r},O{r}+R{r})',exact=True)


def set_tons(s,r,i,main,con):
    col,other=('R','U') if con else ('U','R')
    expr=f'(집계표!L{i}+집계표!N{i})' if main else f'집계표!N{i}'
    s.set(f'{other}{r}',None,exact=True)
    s.set(f'{col}{r}',None,formula=f'={expr}/1000',exact=True)
    s.set(f'O{r}',None,formula=f'=R{r}+U{r}',exact=True)


def check(case,sheet,volume,tons,con,broad):
    prior=case._work_basis
    def diff(expected,actual):
        return [i for i,(x,y) in enumerate(zip(expected,actual)) if not _same(x,y)]
    bad=[]
    for i,sp in enumerate(case.species_names,12):
        values=prior['summary'][sp][:4]
        changed=diff(values,[sheet.read(f'{k}{i}')[0] for k in 'LMNO'])
        bad.extend(f'집계표!{"LMNO"[j]}{i}' for j in changed)
    changed=diff([prior[k] for k in ('volume','tons','con','broad')],[volume,tons,con,broad])
    bad.extend(f'허가신청서!{"EHJL"[j]}29' for j in changed)
    case.checks.append(('동일 원행 신청서',f'{prior["volume"]:,.6f}㎥ · {prior["tons"]:,.6f}t',prior['src'].label()))
    if bad:
        msg='기존 수량표의 수종별 원행과 새 계산이 다릅니다. '+', '.join(bad)
        case.L.note(msg,'충돌')
        case.blocking.append(msg)
    return bad

