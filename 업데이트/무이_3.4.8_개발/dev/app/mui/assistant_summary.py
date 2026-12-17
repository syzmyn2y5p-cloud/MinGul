"""조회한 화면의 수치만 짧게 보관하고 같은 조건의 요약에 사용한다."""
from collections import OrderedDict
from pathlib import Path
import re
import secrets
import threading
import time

from . import local_assist

_CACHE = OrderedDict()
_LOCK = threading.Lock()
_TTL = 900


def _purge(now):
    while _CACHE:
        first = next(iter(_CACHE.values()))
        if first[0] > now - _TTL:
            break
        _CACHE.popitem(last=False)


_MISSING={'—','-','–','', 'None','미확인','미기재','미확정'}
_CONDITIONAL=re.compile(r'미확정|조건부|확인 필요|확정 전|미기재|미확인|가정|제외했|확정할 수 없|알 수 없|수량을 확인한 내역이 없')


def _label(result):
    title=str(result.get('title') or '조회 결과').strip()
    page=result.get('page')
    parts=[title]
    if page=='contracts2':
        params=result.get('params') or {}
        scope={'active':'발전사 공급','others':'매입·운송','reference':'과거 참고','all':'전체'}.get(params.get('scope'))
        parts=[params.get('q') or '전체 거래처',scope,title.replace('전체 서류','계약 현황')]
    elif page=='reports':
        # 자료 기준일과 조회 기간은 서로 다르다. 질의의 첫 단어와 마지막 단어만 남기지 않는다.
        criteria=[s.strip() for s in str(result.get('criteria') or '').split(' · ')]
        if len(criteria)>2 and result.get('context'):
            # 기간과 업무 분야를 이미 표시한 경우 불필요한 문장만 줄인다.
            if criteria[1] in ('공장원료 입고','제품 출하','수금') and criteria[1] in title:
                criteria.pop(1)
        parts.extend(criteria)
    elif result.get('field'):
        arg=result.get('arg') or {}
        parts.append({'pending':'미연결','open':'잔량 있는 허가','excess':'허가량 초과'}.get(arg.get('scope')))
        source=str(result.get('cite') or '')
        parts.extend(v.strip() for v in source.split('  /  ') if v.strip() and v.strip() not in title)
    return ' · '.join(dict.fromkeys(str(v) for v in parts if v))


def _notes(result, metrics):
    notes=list(result.get('summaryLines') or [])
    if result.get('page')=='contracts2':
        notes.append('계약 원장 기준입니다. 월별 인보이스와 실제 입금액은 별도로 확인하세요.')
        if not result.get('summaryLines') and re.search('남동발전|KOEN|SP17',_label(result),re.I):
            notes.append('남동발전 낙찰가·월별 적용 단가·품질 반영 단가는 계약 현황의 월별 인덱스에서 구분합니다.')
    if result.get('page')=='alloc' and any('잔량' in str(k) for k,_ in metrics):
        notes.append('발급 내역과 연결된 허가만 집계합니다. 미연결 내역에 따라 추가 발급 가능량은 달라질 수 있습니다.')
    for what, value in metrics:
        if str(value).strip() in _MISSING:
            notes.append(f'{what} 미확인'.replace(' · 부가세 포함 ', ' (부가세 포함) '))
    if result.get('page')=='reports':
        for part in re.split(r'\n|\s+·\s+', str(result.get('summary') or '')):
            if _CONDITIONAL.search(part):
                if part.endswith(' 포함') and any(part[:-3].strip() in s for s in notes):
                    continue
                notes.append(part.strip())
    if result.get('field') and not result.get('compared'):
        for line in str(result.get('message','')).splitlines():
            if _CONDITIONAL.search(line):
                notes.append(line)
    return list(dict.fromkeys(notes))


def attach(store, result):
    count = result.get('total', result.get('count'))
    if type(count) is not int or count <= 0:
        return result
    metrics = result.get('numericMetrics') or result.get('metrics') or {}
    if isinstance(metrics,dict):
        metrics = [(str(k)+('(건)' if str(k).endswith('건수') and str(v).isdigit() else ''),v) for k,v in metrics.items()]
    if not metrics:
        return result
    if result['page']=='permits':
        metrics=[('원문 수', f'{count:,}개')]
    elif result.get('field'):
        metrics=[(name.replace('건수(건)','(건)').replace(' (건)','(건)') if name!='건수(건)' else '조회(건)', value) for name,value in metrics]
        if any(k=='수량 확인(건)' and v==count for k,v in metrics):
            metrics=[(k,v) for k,v in metrics if k!='수량 확인(건)']
    report = {'metrics':metrics,'rowCount':count}
    try:
        _, display=local_assist._aggregates(report)
    except ValueError:
        return result
    label = _label(result)
    caveat = _notes(result, metrics)
    scope = str(Path(store).resolve())
    key=secrets.token_urlsafe(24)
    with _LOCK:
        now=time.monotonic()
        _purge(now)
        while len(_CACHE)>=96:
            _CACHE.popitem(last=False)
        _CACHE[key]=(now, scope, report, label, display, caveat)
    result['summaryKey']=key
    result['summaryTtl']=int(_TTL)
    result['summaryBasis']=label
    result['summaryNotes']=caveat
    return result


def summarize(store, req):
    level=local_assist.depth(req.get('depth','analysis'))
    with _LOCK:
        _purge(time.monotonic())
        record=_CACHE.get(str(req.get('key') or '')[:64])
    if not record or record[1]!=str(Path(store).resolve()):
        raise ValueError('조회한 결과가 만료되었습니다. 같은 질문을 다시 검색해 주세요.')
    _,_,report,label,fields,notes=record
    from .assistant_search import model_for_request
    model,status=model_for_request(req.get('model'))
    notice='Ollama 미연결 · 조회한 집계값으로 정리했습니다.'
    chosen=[]
    if model and isinstance(model,str):
        try:
            # 지표 ID로만 정렬한다. '2건'이 '12건'에 포함되는 등의 부분 일치는 허용하지 않는다.
            order,display=local_assist._summary_order(report,model)
            if not order or display!=fields or any(k not in fields for k in order):
                raise ValueError('지표 불일치')
            chosen=order
            notice=local_assist.model_label(model)+(' '+status if status else '')+' · 조회한 원장 집계 기준'
        except (ValueError, TypeError, KeyError, OSError, RuntimeError, AttributeError):
            notice='모델 응답을 확인하지 못해 조회한 집계값으로 정리했습니다.'
    mode='local' if chosen else 'calculated'
    if not chosen:
        priority=('수집 허가량','연결 기준 잔량','발급량','입고량','공장 출하','수금 예정','수금 완료','계약 수량','계약액','승인 수량')
        chosen=sorted(fields,key=lambda k:0 if fields[k].startswith(priority) else 1)
    ordered=chosen+[k for k in fields if k not in chosen]
    # 일반 업무에서도 금액이나 잔량을 해석할 때 필요한 조건과 미확정 표시는 유지한다.
    if level=='general' and len(ordered)>2:
        ordered=ordered[:2]
        notice+=' · 핵심 지표 2개'
    selected=[fields[k] for k in ordered]
    selected=[s.replace(' · 부가세 포함 ', ' (부가세 포함) ') for s in selected]
    lines=[label]+[' · '.join(selected[i:i+2]) for i in range(0,len(selected),2)]
    lines.extend(notes)
    return dict(mode=mode, depth=level, text='\n'.join(lines), notice=notice, model=model if mode=='local' else '')

