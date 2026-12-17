"""회사 수금계획 원본. 조회 시 월별 최신 파일의 스냅숏을 만들며 원본·원장은 변경하지 않는다."""
import datetime as dt
import io
import os
import re
import zipfile
from . import filecatalog as fc
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import lru_cache
from pathlib import Path

KST=dt.timezone(dt.timedelta(hours=9))
_DATE=re.compile(r'(?<!\d)(20\d{2})\s*[./년_-]?\s*(\d{1,2})\s*[./월_-]?\s*(\d{1,2})(?!\d)')
_DONE={'수금완료','입금완료','수금완','입금','완료'}
_OPEN={'수금예정','입금예정','미수금','미수','예정','계획','예상','수금계획'}
_CHIP=('목재칩','우드칩')
_ZERO=Decimal('0')
_NET='부가세 포함액이 없는 이전 서식입니다'
_MAX_ROWS=10000
_PLAN='=IF(ISNUMBER(선금률),IF(COUNT(계약수량(톤),계약단가(원/톤))=2,ROUND(계약수량(톤)*계약단가(원/톤)*선금률,0),""),IF(COUNT(계약단가(원/톤),정산물량(톤))=2,ROUND(계약단가(원/톤)*정산물량(톤),0),""))'
_GROSS='=IF(ISNUMBER(공급가액(원)),공급가액(원)+ROUND(공급가액(원)*10%,0),"")'


def _expr(v):
    return re.sub(r'\w+\[\[#ThisRow\],\[([^\]]+?)\]\]',r'\1',str(v or '').replace(' ',''))


def folders(store):
    parent=Path(store).resolve().parent
    if parent.name=='루미무이' and parent.parent.name=='LUMI_16':
        company=parent.parent.parent
        return (Path.home()/'OneDrive'/'Desktop'/'3.에코에너지원 보고',
                company/'업무자료'/'02_계약과수금'/'01_수금계획', company/'회사 수금계획')
    return (parent/'회사 수금계획',)


def _compact(value):
    return re.sub(r'[\s_·]','',str(value or ''))


def _date(v):
    if isinstance(v,dt.datetime):
        return v.date()
    if isinstance(v,dt.date):
        return v
    m=_DATE.search(str(v))
    if m:
        try:
            return dt.date(*map(int,m.groups()))
        except ValueError:
            pass
    return None


def _value(v):
    if v is None or v=='':
        return None
    try:
        n=Decimal(str(v).strip().replace(',',''))
        if not n.is_finite() or abs(n)>=10**15 or n.as_tuple().exponent < -16:
            raise ValueError
        return n
    except (InvalidOperation,ValueError):
        raise ValueError('숫자 확인 필요') from None


def _won(n):
    if not n.is_finite() or abs(n)>=10**15:
        raise ValueError('금액 범위 확인 필요')
    return int(n.quantize(Decimal('1'),rounding=ROUND_HALF_UP))


def _header(row):
    result={}
    for n,v in enumerate(row):
        h=re.sub(r'\([^)]*\)|\[[^\]]*\]','',_compact(v))
        for key,names in (
          ('due',('수금예정일','수금일','입금예정일','예정일')),
          ('company',('거래처','발전사','거래처명','발전사거래처')),
          ('state',('수금구분','상태','수금상태','수금여부')),
          ('contractQty',('계약수량','계약량','계약물량')),
          ('price',('계약단가','단가','정산단가')),
          ('qty',('정산물량','정산수량','대상물량','수금물량','수량')),
          ('rate',('선금률','선금비율','선급금률','선금율')),
          ('net',('공급가액','공급액','부가세별도액')),
          ('gross',('부가세포함액','부가세포함','부가세포함금액','합계금액')),
          ('note',('품목조건','품목','품목계약','조건')),
          ('legacy',('수금액',)),
          ('contract',('계약번호','계약차수'))):
            if h in names:
                result[key]=n
    if {'company','due','state'}.issubset(result) and ('legacy' in result or {'gross','net'}.issubset(result)):
        return result


def _row(path,title,i,row,form,heads,prior,warnings):
    def cell(k,raw=False):
        index=heads.get(k)
        data=form if raw else row
        return data[index] if index is not None and index<len(data) else None
    co=' '.join(str(cell('company') or '').split())
    date=_date(cell('due'))
    if (not co and not date) or _compact(co) in ('합계','총계','소계','총합계'):
        return
    state=_compact(cell('state'))
    if not date or not co or state not in _OPEN|_DONE:
        raise ValueError('거래처·예정일·수금구분 확인 필요')
    if not {'net','gross'}.issubset(heads):
        raise ValueError(_NET)
    memo=str(cell('note') or '')
    if len(co)>128 or len(memo)>1500:
        raise ValueError('거래처·비고 길이 확인 필요')
    qty,price,cqty,net,gross=[_value(cell(k)) for k in ('qty','price','contractQty','net','gross')]
    rate=cell('rate')
    if isinstance(rate,str) and rate.strip().endswith('%'):
        rate=_value(rate.strip()[:-1])
        if rate is None:
            raise ValueError('선금률 확인 필요')
        rate=rate/100
    else:
        rate=_value(rate)
    if rate is not None and not 0<=rate<=1:
        raise ValueError('선금률 확인 필요')
    # 원본의 G9+G7 형식만 행 참조를 풀어 검산. 엑셀 수식이나 링크는 실행하지 않는다.
    qexpr=_compact(cell('qty',True)).upper().replace('$','')
    if qexpr.startswith('=') and 'qty' in heads and heads['qty']<26:
        letter=chr(65+heads['qty'])
        if re.fullmatch(fr'={letter}\d+(\+{letter}\d+)+',qexpr):
            refs=[prior.get(int(n)) for n in re.findall(r'\d+',qexpr)]
            if all(x is not None for x in refs):
                if qty is None:
                    qty=sum(refs)
                elif qty!=sum(refs):
                    warnings.append(f'{i}행 정산물량 수식과 저장값 차이')
    prior[i]=qty
    kind='선금' if rate is not None else '인센티브' if '인센티브' in memo else (
        '페널티' if re.search('페널티|패널티',memo) else '정산')
    basis=cqty if rate is not None else qty
    f,g=_expr(cell('net',True)),_expr(cell('gross',True))
    ratio=Decimal(1)
    # 자사 CollectionPlan의 조건부 선금·정산식. 별도 비율은 수식에 명시된 것만 사용한다.
    m=re.fullmatch(re.escape(_PLAN)+r'(?:\*(\d{1,3}(?:\.\d{1,6})?)%)?',f)
    if m:
        if m[1]:
            ratio=Decimal(m[1])/100
        if basis is not None and price is not None:
            check=Decimal(_won(basis*price*(rate if rate is not None else 1)))*ratio
            if net is None:
                net=check
            elif _won(net)!=_won(check):
                warnings.append(f'{i}행 공급가액 수식과 저장값 차이')
    if net is not None and g==_GROSS:
        check=net+_won(net/10)
        if gross is None:
            gross=check
        elif _won(gross)!=_won(check):
            warnings.append(f'{i}행 부가세 포함액 수식과 저장값 차이')
    if net is None or gross is None:
        raise ValueError('공급가액·부가세 포함액 없음')
    supply,expected=_won(net),_won(gross)
    if not supply and not expected and price is None and qty is None and rate is None:
        return
    if expected<supply and supply>=0:
        warnings.append(f'{i}행 부가세 기준 확인 필요')
    if supply<0 and kind=='정산':
        kind='차감'
    bonus=supply if kind=='인센티브' and supply>=0 else 0
    penalty=-supply if kind=='페널티' and supply<0 else 0
    if kind=='페널티' and supply>0:
        warnings.append(f'{i}행 양수 페널티 원문 부호 확인 필요')
    # 인센티브의 산정용 물량을 또 더하거나 계약수량으로 선금을 배송량에 넣지 않는다.
    counted=qty if kind=='정산' and qty is not None else _ZERO
    prepay=kind=='선금'
    contract=str(cell('contract') or '').strip() or next(iter(re.findall(r'(?i)\bSP\d+(?:-\d+)*\b',memo)),'')
    item=next((x for x in ('미이용 목재칩',*_CHIP,'목재펠릿','목재펠렛','펠릿','펠렛') if x in memo),kind)
    if prepay:
        contract=(contract+' · ' if contract else '')+'선금 '+format((rate*100).normalize(),'f')+'%'
    elif kind in ('인센티브','페널티') and item!=kind:
        contract=(contract+' · ' if contract else '')+kind
    src=f'{path.name} · {title}!{i}행'
    return dict(month=date.isoformat()[:7],due=date.isoformat(),company=co,item=item,contract=contract,
                qty=f'{counted:.2f}',sourceQty=format(qty,'f') if qty is not None else None,
                contractQty=format(cqty,'f') if cqty is not None else None,
                price=format(price,'f') if price is not None else '',ratio=format(ratio,'f'),
                advanceRate=format(rate,'f') if prepay else None,vat='net',adjustVat='net',
                bonus=bonus,penalty=penalty,supply=supply,tax=expected-supply,expected=expected,
                base=supply-bonus+penalty,adjustment=bonus-penalty,status='수금 완료' if state in _DONE else '수금 예정',
                source=src,note=memo,imported=True,kind=kind,sourceRow=i,sourceSheet=title,filename=path.name,
                conditional=bool(re.search(r'미확정|확정.{0,6}아님|낙찰\s*시|가정|잠정|예측',memo)))


def _read_file(path,content):
    from openpyxl import load_workbook
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        if sum(i.file_size for i in z.infolist())>100*1024**2:
            raise ValueError('엑셀 크기 확인 필요')
    values=load_workbook(io.BytesIO(content),read_only=True,data_only=True,keep_links=False)
    formulas=load_workbook(io.BytesIO(content),read_only=True,keep_links=False)
    try:
        result=[]
        notes=[]
        stamps=set()
        selected=[s for s in values if s.sheet_state=='visible' and _compact(s.title)=='수금계획']
        if not selected:
            selected=[s for s in values if s.sheet_state=='visible']
        for sheet in selected:
            title=sheet.title
            heads=None
            prior={}
            page=[]
            pre=[]
            for i,(r,f) in enumerate(zip(*(s.iter_rows(values_only=True,max_col=40,max_row=_MAX_ROWS+1)
                                         for s in (sheet,formulas[title]))),1):
                if i>_MAX_ROWS:
                    raise ValueError('수금계획 시트 행 수 초과')
                if not heads:
                    if i>50:
                        break
                    heads=_header(r)
                    pre.append(r)
                    stamp=_date(r[0])
                    if stamp and '기준' in str(r[0]):
                        stamps.add(stamp.isoformat())
                    continue
                try:
                    entry=_row(path,title,i,r,f,heads,prior,notes)
                    if entry:
                        page.append(entry)
                except ValueError as exc:
                    notes.append(f'{title} {i}행 {exc}')
            if not page:
                continue
            if (len(pre)>=4 and _compact(pre[1][2])=='수금예정' and _compact(pre[1][5])=='수금완료'
                    and '공급가액' in str(pre[2][0]) and '부가세포함' in _compact(pre[3][0])):
                for j,state in ((2,'수금 예정'),(5,'수금 완료'),(8,'전체')):
                    group=[a for a in page if state=='전체' or a['status']==state]
                    for k,field in ((2,'supply'),(3,'expected')):
                        v=_value(pre[k][j])
                        if v is not None and _won(v)!=sum(a[field] for a in group):
                            notes.append(f'{title} {chr(j+65)}{k+1} 합계와 행 합계 차이')
            result.extend(page)
        if not result and not notes:
            notes.append('예정일·거래처·수금구분·금액 머리글과 행을 확인해 주세요')
        return result,notes,sorted(stamps)
    finally:
        values.close()
        formulas.close()



@lru_cache(maxsize=64)
def _read_checked(path,stamp):
    if stamp[1]>30*1024**2:
        raise ValueError('30 MB를 초과한 원본')
    content=path.read_bytes()
    st=path.stat()
    if stamp!=(st.st_mtime_ns,st.st_size,st.st_ino) or len(content)!=st.st_size:
        raise ValueError('저장 중')
    return _read_file(path,content)


def _relative(path,store):
    for root in folders(store):
        if path.is_relative_to(root):
            return root.name+'/'+path.relative_to(root).as_posix()
    raise ValueError('원본 이름을 확인해 주세요.')


def _sources(store,issues):
    for folder in folders(store):
        try:
            if not folder.is_dir() or folder.resolve()!=folder.absolute():
                continue
            report=_compact(folder.name).endswith('에코에너지원보고')
            def unavailable(_error):
                issues.append(folder.name+' 하위 폴더 접근 확인 필요')
            for root,dirs,files in os.walk(folder,followlinks=False,onerror=unavailable):
                d=Path(root)
                dirs[:]=[n for n in dirs if not n.startswith(('~','.','$')) and
                         (d/n).resolve()==(d/n).absolute() and
                         not any(k in n.lower() for k in ('backup','백업','휴지통','작업임시'))]
                for name in files:
                    path=d/name
                    if path.suffix.lower() not in ('.xlsx','.xlsm') or name.startswith(('~','.','$')):
                        continue
                    compact=_compact(path.stem)
                    if not fc.allowed(path) or report and '수금계획' not in compact:
                        continue
                    if re.match(r'^회사수금계획\d{4}(-\d\d)?$',compact) or path.resolve()!=path.absolute():
                        continue
                    st=path.stat()
                    key=_date(path.stem) or dt.datetime.fromtimestamp(st.st_mtime,KST).date()
                    yield (key,st.st_mtime_ns),path,(st.st_mtime_ns,st.st_size,st.st_ino)
        except OSError:
            issues.append(folder.name+' 폴더 다시 확인 필요')


def _alias(value):
    key=re.sub(r'주식회사|\(주\)|㈜|[\s._-]','',value.casefold())
    return key.replace('sgc','에스지씨').replace('한국남동발전','남동발전').replace('한국남부발전','남부발전')


def _overlap(row,ref):
    if not row.get('due') or row['due']!=ref['due'] or _alias(row['company'])!=_alias(ref['company']):
        return False
    item=_alias(row['item']).replace('펠렛','펠릿')
    other=_alias(ref['item']).replace('펠렛','펠릿')
    contract=_alias(row.get('contract',''))
    cref=_alias(ref.get('contract',''))
    if contract and cref and contract!=cref:
        return False
    if contract==cref and item==other and (contract or ref['kind']=='정산'):
        return True
    same_price=ref['price'] and Decimal(ref['price'])==Decimal(row['price'])
    same_qty=ref.get('sourceQty') is not None and Decimal(ref['sourceQty'])==Decimal(row['qty'])
    same_money=(row['expected']==ref['expected'] or row['supply']==ref['supply'])
    if item!=other and not any(k in item and k in other for k in ('칩','펠릿')):
        return bool(same_money and (same_price or same_qty))
    return bool(same_money or (same_price and same_qty))


def merge(store,manual,month,yearly=True):
    """Latest whole plan per due month. Completed rows also supersede older forecasts."""
    choices={}
    warnings=[]
    rejected=[]
    latest=(dt.date.min,0)
    for rank,path,stamp in sorted(_sources(store,warnings),key=lambda item:(item[0],str(item[1]))):
        try:
            rows,notes,stamps=_read_checked(path,stamp)
            if not rows:
                rejected.append((rank,path.name,notes[0]))
                continue
        except Exception:
            rejected.append((rank,path.name,'읽기 실패 · 저장 후 다시 확인'))
            continue
        latest=max(latest,rank)
        groups={}
        for row in rows:
            if not month or row['month']==month or yearly and row['month'][:4]==month[:4]:
                groups.setdefault(row['month'],[]).append(dict(row,relative=_relative(path,store)))
        for key,group in groups.items():
            if key in choices and rank==choices[key][0] and [r['expected'] for r in choices[key][2]]!=[r['expected'] for r in group]:
                warnings.append(key+' 기준일·수정 시각이 같은 원본의 금액 차이 확인 필요')
            if key not in choices or rank>choices[key][0]:
                choices[key]=(rank,path.name,group,notes,stamps)
    for rank,name,note in rejected:
        if _NET in note and rank<latest:
            continue
        warnings.append(f'{name} · {note}')
    refs=[]
    sources=[]
    for key,(rank,name,group,notes,stamps) in sorted(choices.items()):
        refs.extend(group)
        if key==month:
            sources.append(dict(name=name,headerDates=stamps))
        if notes:
            warnings.append(name+' · '+' / '.join(notes[:3]))
    conflicts=[]
    accepted=[]
    by_day={}
    for r in refs:
        by_day.setdefault(r['due'],[]).append(r)
    for row in manual:
        if any(_overlap(row,ref) for ref in by_day.get(row['due'],())):
            conflicts.append(row)
        else:
            accepted.append(row)
    plans=[r for r in refs if r['status']=='수금 예정']
    done=[r for r in refs if r['status']=='수금 완료']
    sync=dict(filenames=[s['name'] for s in sources],sources=sources,
              warning=' · '.join(dict.fromkeys(warnings))[:700],
              checked=dt.datetime.now(KST).strftime('%Y-%m-%d %H:%M:%S'),
              imported=sum(r['month']==month for r in plans),months=sorted(choices))
    return sorted(accepted+plans,key=lambda r:(r['month'],r['due'] or '99',r['company'],r.get('sourceRow',0))),done,conflicts,sync


def _store():
    return Path(os.environ.get('MUI_STORE') or fc.ROOT/'보관함')


def original_plan(relative):
    """Only permit the exact workbook already selected from a designated plan folder."""
    store=_store()
    for rank,path,stamp in _sources(store,[]):
        if _relative(path,store)==relative and _read_checked(path,stamp)[0]:
            return path
    raise ValueError('수금계획 원본이 변경됐습니다. 다시 읽어 주세요.')


def calendar_rows(store=None,invalid=None,*,forecasts=()):
    """일정에서만 직접 입력한 계획을 병합한다. 보고서·통합 검색에는 원본만 전달한다."""
    store=store or _store()
    if not forecasts and len(folders(store))==1 and not folders(store)[0].exists():
        # Store-only developer/test workspaces may only have the historical archived index.
        return None
    plans,done,_,sync=merge(store,forecasts,None)
    if invalid is not None and (sync['warning'] or not plans and not done):
        invalid.append('수금 계획')
    rows=[]
    def number(n):
        return float(n) if n is not None and n!='' else None
    for r in sorted(plans+done,key=lambda q:(q['due'],q.get('sourceRow',0))):
        if not r.get('imported'):
            rows.append(dict(title=' · '.join(filter(None,(r['item'],r['contract']))),
                              company=r['company'],date=r['due'],status='수금 예정',
                              forecastId=r['id'],details={'부가세 포함(원)':r['expected']}))
            continue
        rate=r.get('advanceRate')
        stamp=_date(r['filename'])
        basis=(stamp.strftime('%Y.%m.%d')+' ' if stamp else '')+'수금계획 기재 상태'
        rows.append(dict(title=r['note'] or r['contract'] or r['item'],
                         company=r['company'],date=r['due'],status=r['status'],
                         path=r['relative'],cashOriginal=True,conditional=bool(r.get('conditional')),
                         tons=None,review=r['status']=='수금 예정',counted=False,
                         details={'계약 수량(t)':number(r['contractQty']),'계약 단가(원/t)':number(r['price']),
                                  '정산 물량(t)':number(r['sourceQty']),
                                  '선금률(%)':float(Decimal(rate)*100) if rate is not None else None,
                                  '공급가액(원)':r['supply'],'부가세 포함(원)':r['expected'],
                                  '근거':f"{r['sourceSheet']} {r['sourceRow']}행",
                                  '기준':basis}))
    return rows

