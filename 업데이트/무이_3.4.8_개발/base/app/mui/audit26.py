"""운영 원장의 숫자와 연결 근거를 재검사한다. 원장 수정·백필은 수행하지 않는다."""
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from threading import Lock
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from pathlib import Path
import re
from . import balance_source as bs, records, field_data


def num(x):
    if isinstance(x, (float, int, Decimal)) and not isinstance(x, bool):
        d = Decimal(str(x))
        if d.is_finite():
            return d


def scalar(x):
    if x is not None:
        return int(x) if x == int(x) else float(x)


def tons(x):
    if num(x) is not None:
        return num(x) / 1000000


def total(seq):
    values = [num(v) for v in seq if num(v) is not None]
    return scalar(sum(values)) if values else None


def fmt(n):
    if num(n) is None:
        return '-'
    if 0 < abs(n) < Decimal('0.005'):
        return '<0.01' if n>0 else '>-0.01'
    return format(num(n).quantize(Decimal('.01'),rounding=ROUND_HALF_UP), ',.2f')


def accessible(path):
    try:
        with path.open('rb') as stream:
            return bool(stream.read(1))
    except (OSError, ValueError, AttributeError):
        return False


# 산출내역서와 계약 표지가 모두 검증한 파일일 때만 차이 설명을 붙인다.
_RATE_EVIDENCE={'3.에코에너지원 보고/남동발전 계약서 및 인보이스/KOEN.YD-WOOD PELLET-2026-SP01-(알디엠산업개발)계약서.pdf': ('6adca9cac83903821b0c722b5bd6549231e967c992b6db0664508cdd2e657270', '6.알디엠산업개발/제출용/KOEN.YD-WOOD PELLET-2026-SP01-(알디엠산업개발)산출내역서.pdf', '57cda637774aff719ea584491b2254c01309cc75586da4d0db0a217b17ec7ac2', 366000, 5490000000, 5489995500, 'SP01 직인 산출내역서 1쪽 · 원 단위 366,000원/t 적용 시 총액 일치. 표지와 0.30원/t 차이.'), '3.에코에너지원 보고/남동발전 계약서 및 인보이스/KOEN.YD-WOOD PELLET-2026-SP17-2(이맥스파워)계약서.pdf': ('f52c35d1aec52e6a7e03024fb5758fe3a151f9c9c4667200b3e728788fa8435e', '5.이맥스시스템,이맥스파워/1.이맥스파워/KOEN.YD-WOOD PELLET-2026-SP17(이맥스파워)/[Attachments]_[Fwd_ [2026-SP17] 산출내역서_표준 미연동 계약서 양식 송부 및 낙찰관련 절차 안내]/제KOEN.YD-WOOD PELLET-2026-SP17-2호(이맥스파워)산출내역서.pdf', '0c531a3c0d7bafd1a12f620755ad6f07115de28b73084b7655cab20f95a11d97', 381068, 4572816000, 3221880000, 'SP17-2 미날인 산출내역서 1쪽 · 381,068원/t 적용 시 추정액 일치. 표지 단가와 상충. 실정산은 월별 날인 인보이스 기준.')}

def _price_context(r,qty,money,total):
    from hashlib import sha256
    rel=r.get('path','').replace(chr(92),'/')
    info=_RATE_EVIDENCE.get(rel)
    if not info or qty is None:
        return ''
    digest,details,other,rate,amount,expected,note=info
    if amount!=money or total!=expected or qty*rate!=money:
        return ''
    try:
        for where,key in [(rel,digest),(details,other)]:
            if sha256(records.original(where).read_bytes()).hexdigest()!=key:return ''
    except (ValueError, OSError):
        return ''
    return ' · '+note


def _check_file(r, balance):
    try:
        if balance:
            rel, members = bs._location(r['source'])
            p = bs._safe(bs._paths(None, None)[0], rel)
            if not p or not r.get('downloadable'):
                return False
            return bool(bs._read_source(p, members)[1]) if members else accessible(p)
        return accessible(records.original(r['path']))
    except Exception:
        return False


def _comparison(grants,items,gaps):
    out=[]
    def append(section,label,count,known,qty,basis):
        out.append(dict(section=section,label=label,count=count,known=known,tons=qty,basis=basis))
    def permits(label,group,why):
        values=[tons(p['permitG']) for p in group if p.get('permitG') is not None]
        append('수집 허가',label,len(group),len(values),total(values),why)
    codes={bs._PERMIT:'13. 수집신청서',bs._CERT:'15. 인증서'}
    for code in sorted({Path(p['source']).parts[0] for p in grants}):
        permits(codes.get(code,code),[p for p in grants if Path(p['source']).parts[0]==code],
                '해당 폴더의 공문·허가증에 근거한 수량')
    permits('허가량 합계',grants,'2026년 이후 허가원장 기준 · 수량 미확인 행은 합산하지 않음')
    rs=items.get('collect',[])
    linked=[r['details']['승인 수량(t)'] for r in rs if r['details'].get('승인 수량(t)') is not None]
    append('신청서','신청서 기재 승인량',len(rs),len(linked),total(linked),'기존 신청서에 연결된 일부 수량 · 허가량에 더하지 않음')
    incoming=[r for r in items.get('inbound',[]) if r.get('counted')]
    labels=defaultdict(list)
    for r in incoming:
        labels[r['title'].split('·')[0].strip()].append(r)
    for label,rs in [*labels.items(),('입고량 합계',incoming)]:
        count=sum(r['details'].get('전표(건)',0) for r in rs)
        known=sum(r['details'].get('전표(건)',0) for r in rs if num(r.get('tons')) is not None)
        when=sorted(r['date'] for r in rs if r.get('date'))
        term=(when[0]+'~'+when[-1]+' · ') if when else ''
        append('원재료 입고',label,count,known,total(r.get('tons') for r in rs),term+('공장 계량 전표 실중량 · 허가별 잔량과 별도' if label.endswith('합계') else '대분류별 실중량'))
    for label,count,quantity,src in gaps:
        append('입고 별도',label,count,count,quantity,src)
    for p in grants:
        if p.get('registrySource'):
            append('변경 근거',p['site'],1,1,scalar(tons(p['permitG'])),p['permitNo']+' · 변경허가증 1쪽 기재량만 허가 합계에 1회 반영')
    return out


def _calculate(data, read, probe=_check_file):
    output, groups, errors = [], [], []
    checked = {}
    def file(r, bal=False):
        key = (bal,r.get('source' if bal else 'path'))
        if key not in checked:
            checked[key] = probe(r,bal)
        return checked[key]

    def put(group,r,status,why,qty,base=None,unit='t',spot='',kind='',amount=None):
        balance = kind == 'balance'
        ok = file(r,balance)
        if not ok:
            if status == '일치':
                status = '미확인'
            why = '원문 연결 확인 필요 · '+why
        diff = scalar(qty-base) if num(qty) is not None and num(base) is not None else None
        output.append(dict(group=group, kind=kind, key=r.get('id' if balance else 'key',''),
            name=r.get('title') or r.get('site') or '-',company=r.get('company') or r.get('collector') or '',
            ref=r.get('certNo') or r.get('permitNo') or r.get('permitDate') or r.get('date') or '',
            status=status,reason=why,qty=scalar(qty),base=scalar(base),diff=diff,unit=unit,
            amount=scalar(amount),source=r.get('source' if balance else 'path',''),location=spot or r.get('location',''),linked=ok))

    def group(label, metric, selected, note, unit='t'):
        rs=[row for row in output if row['group']==label]
        groups.append(dict(label=label,metric=metric,note=note,count=len(rs),included=len(selected),
            total=total(selected),unit=unit,linked=sum(row['linked'] for row in rs),
            states=dict(Counter(row['status'] for row in rs))))

    permits=data.get('permits',[])
    certs=data.get('rows',[])
    own=[x for x in certs if not x.get('external')]
    grant_ids=Counter(r['id'] for r in permits)
    cert_ids=Counter(r['id'] for r in certs)
    refs=defaultdict(list)
    owners=defaultdict(list)
    for c in own:
        if c.get('permitId'):
            refs[c['permitId']].append(c)
    for p in permits:
        for k in p.get('certIds',[]):
            owners[k].append(p['id'])
    selected,excess,arith,zero,pending=[],[],[],0,0
    for p in permits:
        k=p['id']
        matched=refs[k]
        qty,issued,left=(tons(p.get(x)) for x in ('permitG','issuedG','remainingG'))
        vals=[tons(x.get('qtyG')) for x in matched]
        expected=None if not vals or None in vals or qty is None else qty-sum(vals)
        reason=p.get('note') or ''
        if left is None:
            pending+=1
        elif left < 0:
            excess.append(-left)
        else:
            selected.append(left)
            zero+=left==0
        if (grant_ids[k]!=1 or Counter(p.get('certIds',[]))!=Counter(x['id'] for x in matched)
                or any(cert_ids[x['id']]!=1 or owners[x['id']]!=[k] or not x.get('matched') for x in matched)):
            state,why='차이','허가와 증명서의 양방향 연결 또는 중복 확인'
        elif qty is None or not matched or None in vals:
            state='차이' if left is not None else '미확인'
            why='허가량 공란' if qty is None else '발급 연결 없음' if not matched else '발급량 공란'
        elif issued != sum(vals) or (left is not None and left!=expected):
            state,why='차이','연결 발급 합계 또는 차감 결과가 원장과 다름'
        elif left is None:
            state,why='미확인','연결은 있으나 잔량 미확정'
        elif left < 0:
            state,why='초과','발급량이 허가량보다 큼 · 잔량 합계 제외'
        else:
            state,why='일치','전량 소진' if left==0 else '허가량 − 연결 발급량 일치'
            if not all(file(x,True) for x in matched):
                state,why='미확인','연결 증명서 원문 확인 필요'
            if file(p,True) and state=='일치':
                arith.append(left)
        detail=f'허가 {fmt(qty)}t · 연결 {fmt(issued)}t'
        put('허가 잔량',p,state,' · '.join(filter(None,[why,detail,reason])),left,expected,kind='balance')
    group('허가 잔량','잔량 합계',selected,'허가량에서 연결된 당사 발급량을 차감합니다. 초과와 잔량 미확정 건은 합계에서 제외합니다.')
    from . import quantity_evidence as qe
    grant_qty=[]
    grants=bs.approval_rows(permits,year='2026+')
    scope_items={}
    gaps=[]
    for p in grants:
        q=tons(p.get('permitG'))
        base,why=qe.grant(p)
        state='미확인'
        if q is not None:
            grant_qty.append(q)
            if file(p,True) and base is not None:
                state='일치' if q==base else '차이'
        spot=p.get('location','')
        if p.get('registrySource'):
            spot+=' · '+Path(p['registrySource']).name
        put('수집 허가',p,state,' · '.join(filter(None,[why,p.get('note')])),q,base,spot=spot,kind='balance')
    group('수집 허가','수집 허가량',grant_qty,'2026년 이후 공문·허가증 원장 수량입니다. 일치는 원문 수치 표기·수종별 합 또는 스캔 확인값에 한정합니다. 증명서 허가란·신청서 수량을 더하지 않습니다.')
    for x in certs:
        qty=tons(x.get('qtyG'))
        k=x.get('permitId')
        if x.get('external'):
            state,why='제외','다른 신청인 발급'
        elif cert_ids[x['id']]!=1 or (k and (grant_ids[k]!=1 or owners[x['id']]!=[k])) or bool(x.get('matched'))!=bool(k):
            state,why='차이','연결 키 불일치 또는 중복'
        elif qty is None or not k:
            state,why='미확인','발급량 공란' if qty is None else '허가 미연결'
        elif x.get('remainingG') is None:
            state,why='미확인','연결 허가의 잔량 미확정'
        elif x['remainingG']<0:
            state,why='초과','연결 허가량 초과'
        else:
            state,why='일치','허가와 양방향 연결'
        put('증명 발급',x,state,' · '.join(filter(None,[why,x.get('note')])),qty,kind='balance')
    group('증명 발급','당사 발급량',[tons(x.get('qtyG')) for x in own],'당사 발급분 전체입니다. 허가 미연결 건도 발급량에는 포함되며 타사 발급은 제외합니다.')
    computed={'remainingG':total([n*1000000 for n in selected]),'permitCount':len(permits),
              'excess':len(excess),'excessG':total([n*1000000 for n in excess]) or 0,
              'matched':sum(bool(c.get('matched')) for c in certs),'count':len(certs),
              'qtyG':total([x.get('qtyG') for x in certs]) if certs else 0}
    for key,n in computed.items():
        if key in data.get('totals',{}) and data['totals'][key]!=n:
            errors.append('원장 합계와 행별 계산 차이 · '+key)
    if not permits or not certs:
        errors.append('허가 또는 발급 내역을 불러오지 못했거나 비어 있습니다.')
    labels={'contracts':('공급 계약','원계약 수량','계획·참고 자료 제외. 부가세 포함 단가 × 원계약 수량과 기재 총액을 원 단위로 비교합니다.'),
            'collect':('신청서 연결','신청서 기재 승인량','신청서에 승인값이 연결된 일부 자료입니다. 신청 재산출량을 소수 둘째 자리로 반올림해 비교합니다. 수집 허가량에 더하지 않습니다.'),
            'cert':('증명 신청','신청 계측량','신청량·계근량·연결 발급량을 비교합니다. 발급 연결이 없는 건은 발급 확인으로 보지 않습니다.'),
            'inbound':('원재료 입고','공장 입고량','실중량(kg) ÷ 1,000과 입고량을 비교합니다.'),
            'shipments':('제품 출하','공장 출하량','동일 전표의 발전소량 − 공장량과 기재 중량차를 비교합니다. 계량 지점별 차이는 별도로 표시합니다.')}
    extra={}
    for kind,(label,metric,note) in labels.items():
        try:
            items=[r for r in read(kind) if (r.get('sourceYear') or 0)>=2026]
        except Exception:
            errors.append(label+' 원장 읽기 실패')
            continue
        chosen=[]
        if kind in ('collect','inbound'):
            scope_items[kind]=items
        if kind=='inbound':
            receipts,gaps=qe.receipt_rows(items) if probe is _check_file else ({},[])
        for r in items:
            d=r.get('details') or {}
            q=num(r.get('tons'))
            b=money=None
            include=bool(r.get('counted'))
            unit='t'
            spot=d.get('문서') or d.get('근거 셀') or d.get('근거') or d.get('승인 공문') or ''
            if kind=='collect':
                b=q
                q=num(d.get('승인 수량(t)'))
                include=q is not None
                if b is not None:
                    b=b.quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
            if include:
                chosen.append(q)
            if not include:
                if kind=='collect':
                    b=None
                state='미확인' if kind=='collect' and r.get('review') else '제외'
                why=('승인 수량 미연결 · ' if kind=='collect' else '')+(d.get('확인 항목') or r.get('status') or '집계 제외')
            else:
                state='일치'
                if kind=='contracts':
                    unit='원'
                    rate=num(d.get('VAT 포함 단가(원/t)'))
                    money=num(d.get('VAT 포함 계약액(원)'))
                    b=(rate*q).quantize(Decimal(1),rounding=ROUND_HALF_UP) if q is not None and rate is not None else None
                    why=f'계약액과 {fmt(q)}t × {fmt(rate)}원/t · 부가세 포함'
                    why+=_price_context(r,q,money,b)
                    q=money
                elif kind=='cert':
                    b=num(d.get('발급 근거 수량 (t)'))
                    weights=[num(d.get(k)) for k in ['계근 합계(t)','계측 합계 (t)','신청량 (t)']]
                    why='신청·계근·발급량'
                    if any(w is not None and w!=q for w in weights):
                        b=next(w for w in weights if w is not None and w!=q)
                        why='신청과 계근 수량'
                    elif b is None:
                        state='미확인'
                        why='발급 근거 수량 미연결'
                    elif weights[0] is None and weights[1] is None:
                        state='미확인'
                        why='계근량 미연결'
                elif kind=='collect':
                    why='승인 공문과 신청 재산출량'
                elif kind=='inbound':
                    kg=num(d.get('실중량(kg)'))
                    b=kg/1000 if kg is not None else None
                    why='실중량 단위 환산'
                    if r.get('key') in receipts:
                        raw,correct,why=receipts[r['key']]
                        if b!=q:
                            why='실중량 단위 환산'
                        else:
                            b=raw
                            if raw is not None and not correct:
                                state='차이'
                elif kind=='shipments':
                    client,plant,diff=(num(d.get(k)) for k in ['발전소 기재량(t)','동일 전표 공장량(t)','동일 전표 중량차(kg)'])
                    b=client-diff/1000 if client is not None and diff is not None else None
                    q=plant
                    why=f'발전소 {fmt(client)}t · 동일 전표 차이 {fmt(diff)}kg'
                    if d.get('발전소 중량 공란(건)'):
                        state='미확인'
                        why+=' · 발전소량 일부 공란'
                if q is None or b is None:
                    state='미확인'
                elif q!=b:
                    state='차이'
                elif r.get('review') and state=='일치':
                    state='미확인'
                    why+=' · 수치 일치, 원장 검토 대상'
            if state=='차이' and kind=='cert' and d.get('검산 내용'):
                why+=' · '+str(d['검산 내용'])
            put(label,r,state,why,q,b,unit,str(spot),kind,money)
        group(label,metric,chosen,note)
        if not items:
            errors.append(label+' 2026년 이후 자료 없음')
        if kind=='cert':
            evidence=[r['details'].get('발급 근거 수량 (t)') for r in items if r.get('counted')]
            extra.update(certLinked=sum(num(v) is not None for v in evidence),certTons=total(evidence))
        if kind=='contracts':
            extra.update(contractAmount=total(row['amount'] for row in output if row['group']==label))
    return dict(asOf=data.get('asOf') or '-',checked=datetime.now(timezone(timedelta(hours=9))).isoformat(timespec='seconds'),
        archive=data.get('source',''),baseline=data.get('baselineDate',''),issues=errors+list(data.get('issues') or []),
        pendingFiles=len(data.get('pending') or []),balance=dict(positive=len(selected)-zero,zero=zero,
        excess=len(excess),excessTons=total(excess),pending=pending,unlinked=sum(not x.get('matched') for x in own),
        checkedCount=len(arith),checkedTons=total(arith),own=len(own),external=len(certs)-len(own)),
        rows=output,groups=groups,comparison=_comparison(grants,scope_items,gaps),**extra)


_scan = Lock()
_last = {'state':'pending'}

def status():
    return _last.copy()

def snapshot():
    global _last
    with _scan:
        try:
            try:
                data=field_data.snapshot()
            except Exception:
                data={'issues':['허가·증명서 원장 조회 실패']}
            result=_calculate(data,records.records)
            groups=result['groups']
            _last=dict(state='ready' if groups and all(g['count'] for g in groups) else 'partial',
                       checked=result['checked'], issues=len(result['issues']),
                       differences=sum(g['states'].get('차이',0) for g in groups),
                       excess=result['balance']['excess'], pending=result['balance']['pending'])
            return result
        except Exception:
            _last={'state':'error'}
            raise

def watch(delay=300):
    import time
    while True:
        try:
            snapshot()
        except Exception as exc:
            print('자동 수량 검사 보류',type(exc).__name__,flush=True)
        time.sleep(delay)


def xlsx(data=None):
    from openpyxl import Workbook
    from openpyxl.styles import PatternFill, Alignment, Font
    from openpyxl.utils import get_column_letter
    wb=Workbook()
    wb.remove(wb.active)
    data=data if data is not None else snapshot()
    def sheet(name,titles,widths,rows):
        ws=wb.create_sheet(name)
        ws.freeze_panes='B2';ws.print_title_rows='1:1';ws.sheet_view.showGridLines=False
        ws.page_setup.orientation='landscape';ws.page_setup.paperSize=ws.PAPERSIZE_A3
        ws.sheet_properties.pageSetUpPr.fitToPage=True
        ws.page_setup.fitToWidth=1;ws.page_setup.fitToHeight=0
        for c,width in enumerate(widths,1):
            ws.column_dimensions[get_column_letter(c)].width=width
        for i,row in enumerate([titles,*rows],1):
            height=1
            for j,value in enumerate(row,1):
                cell=ws.cell(i,j)
                number=isinstance(value,(int,float))
                if number:
                    cell.value=value
                    is_tons='t)' in titles[j-1] or (titles[j-1] in ('기재값','비교값','차이값') and row[7]=='t')
                    cell.number_format='#,##0.00;[Red]-#,##0.00;0.00' if is_tons else '#,##0;[Red]-#,##0;0'
                    if is_tons and titles[j-1]=='차이값' and 0<abs(value)<0.005:
                        # 미세 차이는 0으로 오인되지 않도록 부등호로 표시한다.
                        cell.number_format='"<0.01";[Red]">-0.01";0.00'
                else:
                    cell.value=re.sub(r'[\x00-\x08\x0b-\x1f]','',str(value if value is not None else '–'))
                    cell.data_type='s'
                    height=max(height,1+sum(2 if ord(ch)>255 else 1 for ch in cell.value)//max(6,widths[j-1]-4))
                color={'초과':'922342','차이':'922342','미확인':'864400','일치':'006B60'}.get(value,'193855')
                cell.font=Font(name='맑은 고딕',size=10,bold=i==1 or j==1,color='FFFFFF' if i==1 else color)
                cell.fill=PatternFill('solid',fgColor='1D4063' if i==1 else 'EFF5FB' if i%2==0 else 'FFFFFF')
                cell.alignment=Alignment(horizontal='right' if number else 'left' if i>1 and widths[j-1]>26 else 'center',vertical='center',wrap_text=not number,shrink_to_fit=number)
            ws.row_dimensions[i].height=max(28,min(390,height*17+6))
        ws.auto_filter.ref=ws.dimensions
        ws.print_area=ws.dimensions
        ws.sheet_properties.tabColor={'집계 기준':'21466C','차이 목록':'A43D3C','조회 범위':'614C8A','허가 잔량':'007568','증명 발급':'007568','공급 계약':'99612E'}.get(name,'245A81')
        ws.oddFooter.center.text='조회 '+data['checked']+'  |  &P / &N'
    if data.get('comparison'):
        sheet('허가와 입고',['구분','항목','전체 행·전표','수량 있는 행·전표','수량(t)','집계 범위와 근거'],
              [19,36,17,21,19,67],
              [[x[k] for k in ('section','label','count','known','tons','basis')] for x in data['comparison']])
        ws=wb['허가와 입고']
        ws.freeze_panes='C2'
        ws.page_setup.paperSize=ws.PAPERSIZE_A4
        ws.sheet_properties.pageSetUpPr.fitToPage=True
        ws.page_setup.fitToHeight=1
        ws.sheet_properties.tabColor='006659'
        for i,x in enumerate(data['comparison'],2):
            key=x['label'].endswith('합계')
            color={'수집 허가':'20486B','원재료 입고':'076657','변경 근거':'534887'}.get(x['section'],'75471D')
            for c in ws[i]:
                if key or c.column==1:
                    c.fill=PatternFill('solid',fgColor=color)
                    c.font=Font(name='맑은 고딕',size=11,bold=True,color='FFFFFF')
            ws.row_dimensions[i].height=max(33,ws.row_dimensions[i].height)
    sheet('집계 기준',['항목','전체','합계 대상','수량(t)','원문 연결','일치','차이','초과','미확인','제외','기준'],[22,10,12,19,13,10,10,10,10,10,65],
          [[g['metric'],g['count'],g['included'],g['total'],g['linked'],*[g['states'].get(k,0) for k in ['일치','차이','초과','미확인','제외']],g['note']] for g in data['groups']])
    sheet('차이 목록',['업무','번호·일자','업체','현장·계약','기재값','비교값','차이값','단위','검사 항목','근거 파일','위치'],[16,20,18,35,20,20,19,8,49,48,24],
          [[r['group'],r['ref'],r['company'],r['name'],r['qty'],r['base'],r['diff'],r['unit'],r['reason'],r['source'],r['location']] for r in data['rows'] if r['status']=='차이'])
    sheet('조회 범위',['구분','내용'],[24,100],[['업무 자료','2026년 이후 · 허가와 발급은 연결 원장 전체'],['발급 최종일',data['asOf']],['상세내역',data['archive']],['읽지 못한 후보',data['pendingFiles']],['판정','일치는 표시한 수치·연결 검사 범위에 한정합니다. 원문 연결은 파일 접근 여부입니다. 차이값은 기재값 − 비교값입니다.'],*[['원장 참고',s]for s in data['issues']]])
    for g in data['groups']:
        sheet(g['label'],['판정','번호·일자','업체','현장·내역','기재값','비교값','차이값','단위','검사 항목','원문 연결','근거 파일','위치'],[12,23,19,35,20,20,19,8,51,12,56,25],
              [[r['status'],r['ref'],r['company'],r['name'],r['qty'],r['base'],r['diff'],r['unit'],r['reason'],'가능' if r['linked'] else '미확인',r['source'],r['location']] for r in data['rows'] if r['group']==g['label']])
    out=BytesIO()
    wb.save(out)
    return out.getvalue()

