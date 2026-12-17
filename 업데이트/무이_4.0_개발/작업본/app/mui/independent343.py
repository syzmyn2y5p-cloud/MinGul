"""신규 작성에 쓰는 현장 원자료와 작성 후 비교할 완성본을 분리한다."""
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from . import parcel, weigh
from .numeric_history import find_sheet

def _compact(x):
    return re.sub(r'\s+','',str(x or ''))

def output_kind(d):
    """증명신청의 전 단계 수집서류는 증명신청의 정당한 입력이다."""
    sheets=getattr(d,'sheets',None) or {}
    if sheets:
        if find_sheet(sheets,'1.발급신청서') or any(re.fullmatch(r'(?:1[.·-]?)?(?:미이용산림바이오매스)?증명서?(?:발급)?신청서',_compact(s)) for s in sheets):
            return 'cert'
        if (find_sheet(sheets,'허가신청서') or ('수집허가신청서_앞' in sheets)
                or (find_sheet(sheets,'신청서') and ('집계표' in sheets or '임산물소재지' in _compact(getattr(d,'text',''))))):
            return 'collect'
        if any('계측증명서' in _compact(t) for t in sheets) and any('사진대지' in _compact(t) or '공급계약서' in _compact(t) for t in sheets):
            return 'cert'
        if any(_compact(t).endswith(('수집신고서','수집신청서')) for t in sheets) and any('수량조사서' in _compact(t) or '집계표' in _compact(t) for t in sheets):
            return 'collect'
        # 독립된 계량 원장, 재적조서, 야장은 파일명이 완성본과 비슷해도 제외하지 않는다.
        return None
    if getattr(d,'subtype','')=='issued_cert':
        return 'cert'
    if getattr(d,'pages',None):
        t=_compact(d.page_text(0))[:750]
    else:
        t=_compact(getattr(d,'text',''))[:750]
    if (re.search(r'(?:미이용산림바이오매스)?증명서?(?:발급)?신청서',t[:200])
            and ('접수번호' in t or '수허가자' in t or '신청인' in t or '발급신청서' in t)
            and not re.search(r'수신|붙임|제목.*승인',t[:120])):
        return 'cert'
    if not re.search(r'수신|붙임|제목.*승인',t[:120]) and (re.search(r'제42호의2서식|미이용산림바이오매스수집.{0,15}(?:허가신청서|신고서)|수집(?:허가신청서|신고서)',t[:350])
            and ('수허가자' in t or '변경신고서' in t or '접수번호' in t)):
        return 'collect'
    # 제목으로 기존 제출본을 단정하지 않는다. 표지 뒤에 숨은 실제 조서·허가 본문 우선.
    if getattr(d,'group','')=='baseline':
        raw=_compact(d.search_text()) if hasattr(d,'search_text') else t
        if re.search('표준지재적조서|매목조사야장|산림사업신고내역|경급.{0,40}수고.{0,40}본수',raw) and not re.search('접수번호.{0,800}신청인|제42호의2서식',raw[:1000]):
            return None
        if re.search(r'증명.*신청|발급신청|증명서발급',_compact(d.name)):
            return 'cert'
        if re.search('수집|변경신고서|허가신청서',t+_compact(d.name)):
            return 'collect'
    return None

def for_review(d, mode):
    kind=output_kind(d)
    return kind=='cert' or mode=='collect' and kind=='collect'

def partition(docs, mode):
    raw,review=[],[]
    for d in docs:
        if for_review(d,mode):
            d.in_scope=False
            d.scope='비교용 · 새 작성에서 제외'
            review.append(d)
        else:
            raw.append(d)
    return raw,review

def _read(doc,mode):
    from . import cert,collect_extract as ce,site_reader
    if mode=='cert':
        tab=find_sheet(doc.sheets,'1.발급신청서')
        if not tab:
            return {}
        fields=cert.read_baseline(doc)
        cells=doc.sheets[tab]['cells']
        if fields.get('purposeMarks'):
            marks,loc=fields['purposeMarks']
            checked=re.findall(r'\[\s*[√✓✔Vv∨]\s*\]\s*([^\[]+)', marks)
            if checked:
                fields['purpose']=(' · '.join(_compact(x) for x in checked),loc)
        # 처음 1행이 없는 구형 양식을 고정 좌표로 읽으면 벌채 목적을 소재지로 오인한다.
        row=next((r for r in (11,10) if '소재지' in _compact(cells.get(f'B{r}',('',None))[0])),None)
        if row is None:
            row=next((r for r in (11,10) if parcel.parse(str(cells.get(f'D{r}',('',None))[0] or ''))),None)
        if row is not None:
            for addr,key in [(f'D{row}','site'),(f'F{row+12}','weighTotalT'),
                             (f'H{row+7}','approvedTotalT'),(f'D{row+7}','logVolume')]:
                val=cells.get(addr,(None,None))[0]
                if val is not None and (key=='site' or isinstance(val,(int,float))):
                    fields[key]=(val,f'{tab}!{addr}')
        return fields
    item=site_reader.parse_sheets(doc.sheets,doc.name,doc.sha256,direct=True)
    old={k:(v,s+'!'+addr) for k,(v,s,addr,_) in ce.read_collect_workbook(doc).items()}
    if item:
        for key,value in item['fields'].items():
            if key in item['refs'] and value is not None:
                old[key]=(value,item['refs'][key])
    return old

def _value(k,x):
    if x in ('',None,'-', 'ㅡ','미확인') or str(x).startswith('#'):
        return ''
    if k in ('permitDate','approvalDate'):
        return weigh._date(int(x) if isinstance(x,float) and x.is_integer() else x) or ''
    if k in ('speciesText','workType','purpose'):
        return ' '.join(str(x).split())[:160]
    if k in ('permitNo','approvalNo'):
        return _compact(x)
    try:
        f=Decimal(str(x).strip().replace(',',''))
        if not f.is_finite():
            return ''
        digits=0 if k=='fellingCount' else 3 if k.endswith('T') else 4
        # 기존 작성본의 미확인 수량은 비교할 때도 0으로 만들지 않는다.
        return f"{f.quantize(Decimal(1).scaleb(-digits),rounding=ROUND_HALF_UP):,.{digits}f}"
    except (ValueError, InvalidOperation):
        return ''

def _review_notes(doc,prior):
    # 이전 변경사유는 새로 작성한 결과의 차이를 해석할 때만 쓴다.
    notes=[]
    for name in ('collectReason','changeContent'):
        text,ref=prior.get(name,('',None))
        text=_compact(text)
        if ref and re.search('고사목|피해목|재선충|산불|주산물',text):
            terms=list(dict.fromkeys(re.findall('고사목|피해목|재선충|산불|주산물',text)))
            notes.append(f"{ref}에 {'·'.join(terms)} 표기 · 변경 공문과 산입 범위 확인")
    for tab,data in doc.sheets.items():
        # 기존 작성본의 수동 집계와 상수 가산을 셀 주소로 설명한다. 생성 입력에는 합치지 않는다.
        grid=data.get('cells',{})
        value=lambda ref:grid.get(ref,(None,))[0]
        if _compact(value('H2'))=='본수' and _compact(value('E2'))=='수종':
            counts=[]
            for i in range(4,1004):
                count=value(f'H{i}')
                if not isinstance(count,(int,float)) or count<0:break
                if value(f'F{i}') and value(f'G{i}'):
                    counts.append(count)
                    continue
                if (counts and value(f'F{i}') is None and value(f'G{i}') is None and
                        not grid[f'H{i}'][1] and abs(sum(counts)-count)>.0001):
                    notes.append(f"{tab}!H4:H{i-1} 측정행 합계 {sum(counts):,}본 · H{i} 직접 입력 {count:,}본. 측정행 누락 여부 확인")
                break
            for ref,entry in grid.items():
                cell=re.fullmatch(r'([A-Z]+)(\d+)',ref)
                if not cell or not entry[1]:continue
                expr=_compact(entry[1]).replace('$','').upper()
                inc=re.search(r'/[A-Z]+\d+([+-]\d+(?:\.\d+)?)$',expr)
                if not inc or '*10000' not in expr or float(inc[1])==0:continue
                col,pos=cell[1],int(cell[2])
                unit=next((str(value(f'{col}{n}')) for n in range(pos-1,max(0,pos-10),-1)
                           if value(f'{col}{n}') in ('kg','㎏','㎥','m³','톤','t')),None)
                if unit:
                    notes.append(f'{tab}!{ref} · 기존 환산 수식에 {float(inc[1]):+,.10g}{unit} 직접 가감. 근거 확인 필요')
        if not re.search(r'예정수량조사|수량요약',_compact(tab)):continue
        sums=[]; mixed=[]
        for cell,entry in data['cells'].items():
            f=_compact(entry[1]).replace('$','').replace("'",'').upper()
            if not f:continue
            if re.search(r'SUM\([A-Z]+\d+:[A-Z]+\d+\)[+-]\d+(?:[.]\d+)?$',f):
                sums.append(cell)
            if re.search(r'집계표!L\d+\+집계표!N\d+',f):
                mixed.append(cell)
        if mixed:
            notes.append(f"{tab}!{', '.join(mixed[:4])} · 기존 수식에 주산물과 부산물 합산")
        if sums:
            notes.append(f"{tab}!{', '.join(sums[:4])} · 기존 합계에 직접 가감한 수식 확인")
    return notes


def compare(mode,site,stats,refs,path=None):
    # 생성 파일을 다시 연 뒤 실제 셀을 비교한다. 전 단계나 기존 서류 값은 작성 함수에 돌려주지 않는다.
    current={}
    if path:
        try:
            from . import readers
            from types import SimpleNamespace
            current=_read(SimpleNamespace(name=path.name,sha256='',sheets=readers.workbook_sheets(path)),mode)
        except Exception:
            current={}
    labels=[('permitNo','허가번호'),('permitDate','허가일자'),('fellingCount','벌채본수(본)'),('collectAreaM2','수집면적(㎡)')]
    if mode=='cert':
        labels += [('speciesText','수종'),('purpose','벌채목적'),('workType','작업종'),('approvalNo','수집 승인번호'),('approvalDate','승인일자'),('logVolume','원목 재적(㎥)'),('approvedTotalT','허가수량(t)'),('weighTotalT','계량 합계(t)')]
    else:
        labels += [('fellingAreaM2','벌채면적(㎡)'),('fellingVolumeGeneral','일반현황 재적(㎥)'),('collectVolume','수집예정 재적(㎥)'),('collectConiferT','침엽수(t)'),('collectBroadleafT','활엽수(t)'),('collectTotalT','수집 중량(t)')]
    result=[]
    for doc in refs:
        item={'file':doc.name,'fields':[]}
        result.append(item)
        try:
            if output_kind(doc)!=mode or not doc.sheets:
                item['notice']='별도 보관 · 같은 종류의 엑셀 작성본만 수치를 비교합니다.'
                continue
            if path and not current:
                item['notice']='신규 작성본의 수식 결과를 읽지 못했습니다. 직접 확인하세요.'
                continue
            prior=_read(doc,mode)
            if not prior:
                item['notice']='비교용 엑셀의 신청서 시트를 읽을 수 없습니다.'
                continue
            if mode=='collect':
                item['hints']=_review_notes(doc,prior)
            target=parcel.parse(site)
            previous=parcel.parse(str(prior.get('site',('',))[0] or ''))
            if not (target and previous and parcel.same(target,previous)):
                # 사용자가 함께 넣은 자료다. 다른 표기까지 비교는 하되, 값·주소 모두 새 신청으로 역전파하지 않는다.
                item['fields'].append(dict(label='소재지 표기', now=site, old=str(prior.get('site',('—',))[0] or '—')[:160],
                    state='확인 필요',ref=prior.get('site',('',''))[1],nowRef=current.get('site',('',''))[1]))
            for key,label in labels:
                x,ref=prior.get(key,(None,''))
                y,loc=current.get(key,(None,'')) if path else (stats.get(key),'')
                a,b=_value(key,y),_value(key,x)
                state='확인 필요' if not a or not b else '같음' if _compact(a)==_compact(b) else '차이'
                item['fields'].append(dict(label=label,now=a,old=b,state=state,ref=ref,nowRef=loc))
        except Exception:
            item['notice']='비교용 파일의 형식을 확인하세요. 새 신청서는 그대로 유지됩니다.'
    return result

