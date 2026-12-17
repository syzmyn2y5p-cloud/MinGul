"""허가일 기준 공문과 입고일 기준 계근 내역을 분리한 한 쪽 요약."""
from .export_pdf import _Report,_embed,M,W,INNER,INK,MUTED,PAPER
from .report_numbers import amount
from pathlib import Path
from decimal import Decimal

BLUE='0.13 0.33 0.51'
TEAL='0.02 0.40 0.36'
SOFT='0.93 0.95 0.97'
NAVY='0.10 0.18 0.29'

def summary(path,data):
    compare=data.get('comparison') or []
    def section(name):
        return [r for r in compare if r['section']==name]
    def tot(name):
        return next((r for r in section(name) if r['label'].endswith('합계')),{})
    permit,received=tot('수집 허가'),tot('원재료 입고')
    req=next(iter(section('신청서')),{})
    biomass=next((r for r in section('원재료 입고') if r['label']=='미이용'),{})
    def t(r):
        return amount(r['tons']) if r.get('tons') is not None else '미확인'
    def n(r,key='known'):
        return '{:,}'.format(r[key]) if r.get(key) is not None else '—'
    title='수집 허가·신고량과 원재료 입고량'
    doc=_Report(dict(title=title,criteria='',headers=[],metrics=[],widths=[1],rows=[],note=''))
    txt,box=doc.text,doc.rect
    end=W-M
    txt(M,31,'에코에너지원',11,TEAL,True)
    txt(end,31,'2026년 이후   /   조회일 '+data['checked'][:10].replace('-','.')+'   /   1쪽',10,MUTED,align='right')
    txt(M,65,title,21,INK,True)
    txt(end,65,'단위   t',11,MUTED,align='right')
    txt(M,89,'수집량은 허가·신고 서류에 기재된 물량이고, 입고량은 공장 계근대에서 실제로 잰 중량입니다.',11.6)
    bars=[('수집 허가·신고량',permit,TEAL),('전체 원재료 입고량',received,BLUE),('입고 중 미이용 원료',biomass,'0.26 0.46 0.64'),('신청서 기재 승인량',req,'0.64 0.38 0.17')]
    maxv=max([1]+[float(r.get('tons') or 0) for _,r,_ in bars])
    for i,(label,r,color) in enumerate(bars):
        y=117+26*i
        txt(M,y+9,label,11.5,INK,True)
        box(M+144,y,483,10,SOFT)
        if r.get('tons') is not None:
            box(M+144,y,max(0,483*float(r['tons'])/maxv),10,color)
        txt(end,y+10,t(r),13,color,True,'right')
    txt(M,247,'원본 보관 폴더별 허가·신고량',14,INK,True)
    txt(M+401,247,'품목별 공장 입고',14,INK,True)
    a=[(r['label'],n(r)+' / '+n(r,'count'),t(r)) for r in section('수집 허가') if not r['label'].endswith('합계')]
    a.append(('허가·신고 합계',n(permit)+' / '+n(permit,'count'),t(permit)))
    b=[(r['label'],n(r,'count'),t(r)) for r in section('원재료 입고') if not r['label'].endswith('합계')]
    if len(b)>3:
        first=[r for r in b if r[0]=='미이용']
        rest=[r for r in section('원재료 입고') if r['label']!='미이용' and not r['label'].endswith('합계')]
        b=first+[('기타 품목',format(sum(x['count'] for x in rest),','),amount(sum(Decimal(str(x['tons'])) for x in rest)) if all(x.get('tons') is not None for x in rest) else '미확인')]
    b.append(('전체 입고',n(received,'count'),t(received)))
    def table(x,heads,rows):
        width=INNER-401
        for i,row in enumerate([heads]+rows):
            y=261+27*i
            last=i==len(rows)
            box(x,y,width,27,NAVY if not i else '0.87 0.93 0.94' if last else SOFT if i%2 else PAPER)
            color=PAPER if not i else INK
            for j,(delta,how) in enumerate(((11,'left'),(245,'right'),(width-11,'right'))):
                txt(x+delta,y+18,row[j],11.2,color,last or not i,how)
    table(M,('보관 폴더','수량 확인 / 전체','수량'),a)
    table(M+401,('품목','전표 수','입고량'),b)
    missing=permit.get('count',0)-permit.get('known',0)
    if missing:txt(M,388,f'수량·단위 등 미확인 {missing:,}건은 합계에서 제외했습니다.',10.5,MUTED)
    txt(M,431,'숫자를 읽는 기준',14,INK,True)
    txt(M,455,'신청서',11.5,TEAL,True)
    txt(M+76,455,f'수집신청서 {n(req,"count")}건 중 승인량을 적은 {n(req)}건의 합계는 {t(req)}t입니다. 허가·신고 합계에 다시 더하지 않습니다.' if req.get('tons') is not None else '신청서에 기재된 승인량을 확인할 수 없습니다.',11.2)
    txt(M,478,'입고',11.5,TEAL,True)
    other=[r['tons'] for r in section('원재료 입고') if r['label']!='미이용' and not r['label'].endswith('합계')]
    note='품목별 실중량과 집계 대상은 엑셀의 원재료 입고 시트에서 확인할 수 있습니다.'
    if other and all(x is not None for x in other) and {r['label'] for r in section('원재료 입고') if not r['label'].endswith('합계')}=={'미이용','연료용','연료용펠릿'}:
        note='전체 입고량에는 미이용 원료 외에 연료용 원료와 펠릿 '+amount(sum(Decimal(str(x)) for x in other))+'t이 포함됩니다.'
    txt(M+76,478,note,11.2)
    txt(M,501,'잔량',11.5,TEAL,True)
    txt(M+76,501,'허가일과 입고일, 대상 현장이 달라 두 합계의 차이로 잔량을 구할 수 없습니다. 허가별 발급 내역을 확인하세요.',11.2)
    doc.bottom=521
    doc.notes=['근거    미이용 수집신청서·인증서 폴더의 공문 및 허가·신고 원장  /  수집신청서 승인 수량란  /  공장 입고 원장 실중량',
               '범위    허가일과 입고일을 각각 적용했습니다. 개별 내역과 수량 미확인 사유는 수량 검증 엑셀에서 확인할 수 있습니다.']
    if data.get('issues'):
        msg=data['issues'][0] if len(data['issues'])==1 else ''
        if msg and (len(msg)>75 or any(ch not in doc.widths for ch in msg)):msg=''
        doc.notes.append('참고    '+(msg or '원문 연결 등에 관한 안내는 수량 검증 화면에서 확인할 수 있습니다.'))
    doc.finish()
    _embed(doc.writer,doc.font,doc.chars,doc.face)
    with Path(path).open('wb') as f:doc.writer.write(f)
    doc.writer.close()

