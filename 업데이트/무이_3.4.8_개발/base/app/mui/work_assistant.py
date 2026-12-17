"""업무 도우미에서 화면, 근거 문서와 보고서 편집을 같은 검색에 연결한다."""
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from collections import defaultdict

from . import reporting, site_archive


def contract_request(text):
    first = re.search('최초|당초|처음|원계약|첫', text)
    last = re.search(r'최종|마지막|준공|최신|최근|납품\s*(서류|관련|자료)', text)
    stage = 'all'
    if first and last:
        stage = 'bookends'
    elif re.search(r'준공\s*(?:정산)?(?:합의서|계약서|계약)?만|준공정산합의서', text):
        stage = 'closed'
    elif last:
        stage = 'latest'
    elif first:
        stage = 'first'
    elif re.search('변경|추가계약', text):
        stage = 'changes'
    elif '기성' in text:
        stage = 'progress'
    scope = 'active'
    if re.search('그린숲|씨엠바이오|매입|운송', text):
        scope = 'others'
    if re.search(r'과거|이전|참고|(?<!\d)20(?:[01]\d|2[0-5])(?:년|\b)', text):
        scope = 'reference'
    if re.search('(?:과거|이전|매입|운송).*포함', text):
        scope = 'all'
    terms = re.sub(
        r'최종|마지막|준공|정산|합의서|최신|최근|납품|관련|기성|최초|당초|처음|첫|변경|추가계약|원계약|계약서?|서류|종료|'
        r'내역|현황표?|목록|자료|파일|알려줘|만들어줘|정리해줘|뽑아줘|찾아줘|보여줘|다운로드|'
        r'엑셀로?|pdf|zip|xlsx|압축|받기|전체|과거|이전|참고|포함|조회|열기|보고서|및|부터|까지|매입|운송|'
        r'(?<=\d)년|(?<!\S)(?:과|와|하고|랑|만|도|이랑|을|를)(?!\S)',
        ' ', text, flags=re.I)
    ignored = {'과', '와', '하고', '그리고', '그다음', '이후', '그', '처리', '같이', '다', '보여', '줘', '랑', '이랑', '만', '도', '을', '를', '으로', '로', '부탁해'}
    words = [word for word in terms.split() if word not in ignored]
    if scope == 'others' and ('운송' in text) != ('매입' in text):
        words.append('운송' if '운송' in text else '매입')
    return dict(q=' '.join(words), scope=scope, stage=stage)


def _notes(store):
    base = Path(store) / '_업무관리'
    base.mkdir(exist_ok=True)
    db = sqlite3.connect(base / '보고메모.sqlite', timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS drafts(
        id INTEGER PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL,
        updated TEXT NOT NULL, revision INTEGER NOT NULL)""")
    return db


def _draft(store, req):
    with closing(_notes(store)) as db, db:
        if req['op'] == 'list':
            rows = db.execute("SELECT id,title,updated FROM drafts ORDER BY updated DESC,id DESC")
            return {'items': [dict(row) for row in rows]}
        key = int(req.get('id') or 0)
        if req['op'] == 'save':
            title = str(req.get('title') or '').strip()
            body = str(req.get('body') or '').strip()
            if not title or not body or len(title) > 180 or len(body) > 20000:
                raise ValueError('제목은 180자, 본문은 20,000자 이내로 입력하세요.')
            now = datetime.now().isoformat(timespec='seconds')
            if key:
                edit = db.execute(
                    'UPDATE drafts SET title=?,body=?,updated=?,revision=revision+1 WHERE id=? AND revision=?',
                    (title, body, now, key, int(req.get('revision') or 0)))
                if edit.rowcount != 1:
                    raise ValueError('다른 창에서 수정한 메모입니다. 보관된 메모를 다시 여세요.')
            else:
                key = db.execute('INSERT INTO drafts(title,body,updated,revision) VALUES(?,?,?,1)',
                                 (title, body, now)).lastrowid
        row = db.execute('SELECT * FROM drafts WHERE id=?', (key,)).fetchone()
        if not row:
            raise ValueError('메모를 다시 선택해 주세요.')
        return dict(row)


def query(store, req):
    from . import assistant_search, assistant_summary
    if req.get('op')=='summarize':
        return assistant_summary.summarize(store,req)
    if req.get('op') in ('list','open','save'):
        return _draft(store,req)
    raw=' '.join(str(req.get('text') or '').split())
    if not 0<len(raw)<=200:
        raise ValueError('검색할 내용을 200자 이내로 입력하세요.')
    if req.get('model') and req['model'] not in assistant_search._LOCAL:
        raise ValueError('이 PC에서 사용할 담당 AI를 다시 선택하세요.')
    koen=_koen_answer(raw)
    if koen is not None:
        return assistant_summary.attach(store,koen)
    context = req.get('context')
    if not isinstance(context,dict):
        context = {}
    response={}
    question, notice=assistant_search.prepare(raw,req.get('model'),context,response)
    clean,group=assistant_search.breakdown(question)
    effective=dict(text=clean if 0<len(clean)<=200 else raw,context=context,group=group)
    result=_search(store,effective)
    if result.get('context') and result['context'].get('type') in ('contracts','operations'):
        result['context']['last']=effective['text']
    if response.get('respondedModel'):
        result['respondedModel']=response['respondedModel']
    if response.get('modelNotice'):
        from .local_assist import model_label
        name=model_label(response['respondedModel'])
        detail=notice.removeprefix(name).lstrip(' ·')
        notice=' · '.join(x for x in (name+' '+response['modelNotice'],detail) if x)
    if notice:
        result['aiNotice']=notice
    return assistant_summary.attach(store,result)


def _search(store, req):
    text = ' '.join(str(req.get('text') or '').split())
    if not 0 < len(text) <= 200:
        raise ValueError('검색할 내용을 200자 이내로 입력하세요.')
    text = re.sub(r'(?<!\d)(\d{2})\s*년도?', r'20\1년 ', text)
    text = re.sub(r'(?<=\d)년도', '년 ', text)
    compact = re.sub(r'\s+', '', text)
    from . import field_assist
    result=field_assist.ask(store,text,req)
    if result is not None:return result
    if '통계' in compact:
        match = re.fullmatch(
            r'(?:(20\d{2})년)?(이전|과거|예전|전체)?(?:미이용)?(?:현장)?통계(?:자료|표)?'
            r'(?:엑셀로?|다운로드|보여줘|조회|뽑아줘|열어줘|알려줘|정리해줘)*', compact)
        if match:
            year, scope = match.groups()
            if scope == '전체' and not year:
                key, label = '', '전체'
            elif scope in ('과거', '예전', '이전') and year in (None, '2026'):
                key, label = 'past', '2025년까지'
            elif not scope or scope == '전체':
                key, label = year or 'current', (year + '년') if year else '2026년 이후'
            else:
                key = None
            if key is not None:
                from . import stats
                from .store import Store
                rows=stats.filtered(stats.rows(Store(store),str(store)),dict(year=key))
                used=[x for x in rows if not x.get('excludedReason')]
                metrics={'건수':len(rows),'합계 제외(건)':len(rows)-len(used)}
                for field,display in (('totalT','수집 신청량(t)'),('weighT','증명 신청 계근량(t)')):
                    values=[x[field] for x in used if type(x.get(field)) in (int,float)]
                    if values:
                        metrics[display]=_show(_total(values))
                return dict(page='stats', title=label+' 현장 통계', arg={'year':key},
                            numericMetrics=metrics,count=len(rows))
    if re.search(r'사업계획|경영\s*요약', text):
        return dict(page='mgmt', title='사업계획 요약 수정')
    if re.search(r'계약|기성|준공|(?:최종|마지막|최근)\s*(?:납품|서류)|당초|그린숲|씨엠바이오|운송서류', text) and not re.search('수금|입금', text):
        from . import contract_chain
        from .assistant_search import contract_terms
        params=contract_request(contract_terms(text))
        grouped=contract_chain.view(params)
        rows=grouped['rows']
        answer = dict(page='contracts2', title=contract_chain.STAGE[params['stage']], params=params,
                      count=len(rows), names=[r['title'] for r in rows[:8]])
        if re.search(r'(?<!\d)20\d\d(?:-\d\d)?(?!\d)',params['q']) and params['scope']=='active':
            answer['title'] += ' · 계약일 기준'
        answer['context']=dict(type='contracts',q=params['q'])
        answer['numericMetrics']={'계약 건수(건)':len(rows),'연결 원본(개)':grouped['files']}
        if grouped['count'] and params['scope']=='active':
            answer['numericMetrics']['계약액 · 부가세 포함(원)']=_show(grouped['amount'],0)
            answer['amountInfo']=f"계약량 {_show(grouped['tons'])} t  ·  계약액 {_show(grouped['amount'],0)}원 (부가세 포함)"
            answer['numericMetrics']['계약 수량(t)']=_show(grouped['tons'])
            extra=_contract_lines(rows,text)
            _attach_details(answer,rows,'contracts',req.get('group'),extra)
        elif not rows:
            answer['amountInfo']='조건에 맞는 계약을 찾지 못했습니다. 계약일·거래처·계약번호를 확인하세요.'
        if params['scope'] == 'reference':
            answer['sourceCount'] = len(contract_chain.inbox(params)['items'])
            if answer['sourceCount']:
                answer['numericMetrics']['보관 원본(개)']=answer['sourceCount']
        return answer
    historical = bool(re.search(r'과거|이전|예전|원본|통계|현황|보고서|(?<!\d)20(?:[01]\d|2[0-5])년', text))
    if re.search('증명|인증', text) and re.search('작성|신규|새로|만들|만들어', text) and '보고' not in text and not historical:
        return dict(page='forms', arg='cert', title='증명서 작성')
    if '수집' in text and re.search('작성|신규|새로|만들|불러|열어|열기', text) and '보고' not in text and not historical:
        term = re.sub(r'수집\s*(허가|신고|신청)?|신청서?|자료|신고|작성|신규|새로|만들어줘|불러와|열어줘|열기|다시|미이용|산림바이오매스',' ',text)
        terms = term.split()
        sites = []
        if terms:
            for row in site_archive.choices():
                details = ' '.join(str(row.get(k) or '') for k in ('company','site','name','permit','batch'))
                if all(word in details for word in terms):
                    sites.append({k:row[k] for k in ('company','site','key','batch')})
        return dict(page='forms', arg='collect', title='수집허가 작성', sites=sites[:20], total=len(sites))
    job = dict(scope='query', query=text)
    result = reporting.select(store, job)
    report = result['report']
    job['signature'] = result['signature']
    follow=None
    if result['kind'] in ('inbound','shipments','cash'):
        base=re.sub(r'\d{1,2}\s*월?\s*(?:부터|~|∼|–|-)\s*(?=\d{1,2}월)|오늘|어제|내일|올해|금년|지난해|작년|내년|(?:이번|지난|저번|다음)\s*달|금월|이달|전월|당월|익월|20\d\d[./-]\d{1,2}(?:[./-]\d{1,2})?|(?<!\d)(?:20)?\d\d\s*년|\d{1,2}\s*(?:월|일|분기)(?:분)?(?:부터|까지|에는|에|만|은|도)?|[~∼?？]',' ',text)
        base=re.sub(r'얼마[가-힣]*|몇\s*(?:건|톤|원|t)[가-힣]*|알려줘|보여줘|정리해줘|요약해줘',' ',base)
        follow={'type':'operations','q':' '.join(base.split())}
    answer=dict(page='reports', title=report['title'], job=job, total=result['total'],context=follow,
                summary=result['summary'], criteria=report['criteria'], metrics=report['metrics'])
    kind=result['kind']
    rows=result.get('data') or []
    if kind=='inbound' and not rows and re.search(r'(?<![가-힣])원목(?:[이가은는을를])?(?=\s|[?？]|$)',text):
        # ‘원목’ 단독 조건을 지워 품목을 임의 확정하지 않는다. 별도 참고 범위만 보여준다.
        broader=re.sub(r'(?<![가-힣])원목(?:[이가은는을를])?(?=\s|[?？]|$)',' ',text)
        alt=reporting.select(store,dict(scope='query',query=' '.join(broader.split())))
        found=alt.get('data') or []
        if found and alt.get('kind')=='inbound':
            items=sorted(set(str(r.get('title','')).split('·')[0].strip() for r in found))
            answer['summary']='원목 단독 수량을 구분할 수 없습니다. 이 조건의 원료 장부에 적힌 품목은 '+', '.join(items)+'입니다. 품목을 지정하거나 입고량 전체를 조회해 주세요.'
    if kind=='cash' and not rows and '완료' in text and '일치하는' in answer['summary']:
        answer['summary']='조회 조건에 맞는 수금 완료 기록이 없습니다. 수금계획 기재 상태만 확인하며 실제 입금 여부는 알 수 없습니다.'
    if kind=='contracts' and rows:
        answer['metrics']=[pair for pair in answer['metrics'] if pair[0]!='합계 제외']
        answer['summary']=re.sub(r'\s*·\s*(?:참고 자료|합계 제외)\s*[\d,]+건','',answer['summary'])
    if rows:
        answer['summary']=re.sub(r'(?<![\d.,])([\d,]+\.\d{3,})\s*(?=t\b|톤)',lambda m:_show(m[1].replace(',',''))+' ',answer['summary'])
        extra=[]
        if kind in ('inbound','shipments'):
            counted=[r for r in rows if r.get('counted')]
            label='입고량' if kind=='inbound' else '공장 출하'
            total=_total(r.get('tons') for r in counted)
            if total is not None:
                answer['metrics']=[(k,_show(total)+' t' if k==label else v) for k,v in answer['metrics']]
            if kind=='shipments':
                absent=_total(r['details'].get('발전소 중량 공란(건)') for r in counted)
                if absent:extra.append(f'공장 계량 기준입니다. 발전소 계량값이 없는 전표가 {absent:,}건입니다.')
        if kind=='cash':
            status=[r.get('status') for r in rows]
            answer['metrics']=[(k,v) for k,v in answer['metrics'] if not k.startswith('수금 ') or k.split(' · ')[0] in status]
            extra.extend(_cash_lines(rows))
        _attach_details(answer,rows,kind,req.get('group'),extra)
    return answer



def _decimal(value):
    if value is None or isinstance(value,bool):
        return None
    try:
        d=Decimal(str(value))
        return d if d.is_finite() else None
    except (InvalidOperation,ValueError):
        return None


def _total(seq):
    values=[n for x in seq if (n:=_decimal(x)) is not None]
    return sum(values) if values else None


def _show(n,places=2):
    x=_decimal(n)
    if x is None:return '미확인'
    unit=Decimal(1).scaleb(-places)
    shown=x.quantize(unit,rounding=ROUND_HALF_UP)
    if not shown and x:return ('<' if x>0 else '>−')+str(unit)
    return f'{shown:,.{places}f}'


def _rate(x):
    return _show(x,0 if x==x.to_integral_value() else 2)


def _contract_lines(rows,text):
    lines=[]
    show_rate='단가' in text or len(rows)==1
    for r in rows:
        quantity,rate,amount=(_decimal(r.get(k)) for k in ('tons','unit','amount'))
        code=r.get('id') or r.get('title') or '계약'
        if any(x is None for x in (rate,amount,quantity)):
            if show_rate:lines.append(f'{code} · 기재 단가 또는 계약금액 미확인')
            continue
        if abs(quantity*rate-amount)>=Decimal('0.5'):
            implied=f" · 기재 총액 환산 {_rate(amount/quantity)}원/t" if quantity else ''
            lines.append(f"{code} · 원장 단가 {_rate(rate)}원/t{implied}. 계산액과 기재 총액의 차이 {_show(abs(quantity*rate-amount),0)}원. 계약액은 기재 총액을 집계했습니다.")
        elif show_rate:
            lines.append(f'{code} · 계약 단가 {_rate(rate)}원/t (부가세 포함)')
    return lines


def _cash_lines(rows):
    lines=[]
    uncertain=[r for r in rows if re.search('확정.*아님|낙찰시',re.sub(r'\s+','',str(r.get('title') or '')))]
    for state in ('수금 예정','수금 완료'):
        chosen=[r for r in rows if r.get('status')==state]
        if not chosen:continue
        parts=[r for r in chosen if r in uncertain]
        missing=sum(_decimal(r['details'].get('부가세 포함(원)')) is None for r in chosen)
        if missing:lines.append(f'{state} 중 금액 미기재 {missing}건')
        if parts and not missing:
            amount=_total(r['details'].get('부가세 포함(원)') for r in parts)
            rest=_total(r['details'].get('부가세 포함(원)') for r in chosen if r not in parts)
            lines.append(f'{state} 중 조건부·수량 미확정 {len(parts)}건 {_show(amount,0)}원'+
                         (f' · 해당 건 제외 시 {_show(rest,0)}원' if rest is not None else ''))
    lines.append('수금계획 기재 상태 기준입니다. 실제 계좌 입금은 별도 확인이 필요합니다.')
    known_dates=sorted(set(r['date'] for r in rows if r.get('date')))
    if len(known_dates)>1 and len(known_dates)<=10:
        schedule=[]
        for when in known_dates:
            dated=[r for r in rows if r.get('date')==when]
            for state in ('수금 예정','수금 완료'):
                terms=[r for r in dated if r['status']==state]
                if not terms:continue
                amount=_total(r['details'].get('부가세 포함(원)') for r in terms)
                company=', '.join(sorted({r['company'] for r in terms if r.get('company')}))
                what=(_show(amount,0)+'원') if amount is not None and all(r['details'].get('부가세 포함(원)') is not None for r in terms) else '금액 미확인'
                if any(r in uncertain for r in terms):what+=' (조건부·미확정 포함)'
                schedule.append(f'{when} · {company} · {state[3:]} {what}')
        if schedule:lines.extend(['수금일별 내역 · 부가세 포함',*schedule])
    return lines


def _breakdown(rows,kind,group):
    dims=group.get('dims',[])
    if not dims:return []
    dates={'issued':'issueDate','permits':'permitDate','approval':'permitDate'}
    buckets=defaultdict(list)
    for r in rows:
        if kind in ('shipments','inbound') and not r.get('counted'):continue
        if kind=='contracts' and 'counted' in r and not r.get('counted'):continue
        company=(r.get('collector') if kind in ('permits','approval') else r.get('company'))
        if kind=='contracts':
            company=(r.get('details') or {}).get('발주처') or str(r.get('title') or '').split('·')[0].strip()
        date=str(r.get(dates.get(kind,'date')) or '')[:7]
        if re.match(r'20\d{2}',date) and not re.fullmatch(r'20\d\d-(?:0[1-9]|1[0-2])',date):
            date=date[:4]+'년 월 미확인'
        dimensions={'month':date,'site':r.get('site'),'company':company,'supplier':r.get('supplier') or r.get('company'),
                    'item':str(r.get('title') or '').split('·')[0].strip()}
        key=tuple(str(dimensions[k] or '미기재') for k in dims)
        buckets[key].append(r)
    labels={'month':'월별','site':'현장별','company':'발주처별' if kind=='contracts' else '수집자별' if kind in ('permits','approval') else '거래처별',
            'supplier':'계약자별' if kind=='contracts' else '공급사별','item':'품목별'}
    title=' · '.join(labels[x] for x in dims)
    if 'month' in dims:
        title+=dict(contracts=' · 계약일 기준',issued=' · 발급일 기준',permits=' · 허가일 기준',approval=' · 허가일 기준').get(kind,'')
    if kind in ('cash','contracts'):title+=' · 부가세 포함'
    groups=[]
    for key,items in buckets.items():
        amount=qty=None
        if kind=='cash':
            values=[]
            for status in ('수금 예정','수금 완료'):
                subset=[r for r in items if r.get('status')==status]
                if not subset:continue
                val=_total(r['details'].get('부가세 포함(원)') for r in subset)
                values.append(status[3:]+' '+(_show(val,0)+'원' if val is not None else '미확인'))
                if amount is None:amount=val
            parts=' · '.join(values)
        else:
            suffix=''
            if kind in dates:
                col={'permits':'remainingG','issued':'qtyG','approval':'permitG'}[kind]
                values=[r[col] for r in items if r.get(col) is not None and (kind!='permits' or r[col]>=0)]
                qty=_total(values)
                qty=qty/1000000 if qty is not None else None
                suffix=f" · 집계 {len(values)}/{len(items)}건"
            else:qty=_total(r.get('tons') for r in items)
            parts=(_show(qty)+' t' if qty is not None else '수량 미확인')+suffix
            if kind=='contracts':
                amount=_total(r.get('amount',(r.get('details') or {}).get('VAT 포함 계약액(원)')) for r in items)
                parts+=f" · {_show(amount,0)}원" if amount is not None else ' · 계약액 미확인'
            if kind=='inbound' and group.get('byMoney'):
                amount=_total(r['details'].get('금액(원)') for r in items)
                parts+=f" · {_show(amount,0)}원" if amount is not None else ' · 금액 미확인'
        score=amount if group.get('byMoney') and amount is not None else qty
        groups.append((key,score,' · '.join(key)+'   '+parts))
    if not groups:return []
    top=group.get('top',0)
    if top:
        if kind=='cash' and len({r.get('status') for r in rows})>1:
            return ['수금 순위는 예정 또는 완료를 각각 지정해 주세요.']
        if all(g[1] is None for g in groups):return ['순위를 계산할 수량이나 금액을 확인하지 못했습니다.']
        groups=sorted((g for g in groups if g[1] is not None),key=lambda g:(-g[1],g[0]))
        if top<len(groups):groups=[g for g in groups if g[1]>=groups[top-1][1]]
        title+=' · 금액순' if group.get('byMoney') else ' · 수량순'
    else:groups.sort(key=lambda g:g[0])
    lines=[title]+[g[2] for g in groups[:36]]
    if len(groups)>36:lines.append(f'전체 {len(groups)}개 중 36개 표시 · 전체 내역은 엑셀에서 확인하세요.')
    if dims==['month'] and len(groups)==2 and not top:
        a,b=groups
        if a[1] is not None and b[1] is not None and kind!='cash':
            delta=b[1]-a[1]
            unit='원' if group.get('byMoney') and kind in ('contracts','inbound') else ' t'
            change=('+' if delta>0 else '')+_show(delta,0 if unit=='원' else 2)+unit
            lines.append(f'{b[0][0]} 기준 증감 {change}')
    return lines


def _attach_details(answer,rows,kind,group,extra):
    lines=list(extra)
    if group and kind in ('inbound','shipments','cash','contracts','issued','permits','approval'):
        lines=_breakdown(rows,kind,group)+lines
    elif kind in ('inbound','shipments') and len(rows)>1:
        names={r.get('company') for r in rows if r.get('counted') and r.get('company')}
        if len(names)>1:
            top=_breakdown(rows,kind,dict(dims=['company'],top=1))
            if len(top)>1:lines=['수량 1위 · '+s for s in top[1:]]+lines
    if lines:
        answer['summaryLines']=lines
        field='message' if kind in ('issued','permits','approval') else 'amountInfo'
        answer[field]='\n'.join([v for v in [answer.get(field),*lines] if v])
    return answer


def _koen_answer(text):
    # 월별 인보이스는 키워드가 비슷한 일반 파일 검색으로 보내지 않는다.
    from . import koen_index
    # 'SP16 9월'과 'SP16 2026년'의 숫자를 합치지 않는다.
    q=re.sub(r'\s+','',re.sub(r'(?<=\d)\s+(?=\d)','·',text)).upper()
    armed=bool(re.search(r'남동|KOEN|SP\d{1,3}',q))
    invoice=bool(re.search(r'인보이스|INVOICE',q))
    if not invoice and not (armed and re.search(r'인덱스|INDEX|가격연동|날인|기성|정산단가|품질조정|품질반영|월별단가|적용단가|실지급|청구액|청구금|월.*단가|단가.*월',q)):
        return None
    def reply(label,body,rows=(),metrics=None,notes=None,arg=None):
        shown=label+'\n'+body
        return dict(page='shortcut',target='koen',title=label,priceText=shown,message=shown,summary=shown,
                    count=len(rows),q=text,arg=arg or {},numericMetrics=metrics or {},
                    summaryLines=notes or [],confirmed=sum(bool(r.get('confirmed')) for r in rows))
    if re.search(r'남부발전|한화|SGC|에스지씨|CGN|대산전력|OCI|동서발전|중부발전',q):
        return reply('인보이스 조회','현재 날인 인보이스 조회 범위는 한국남동발전입니다. 다른 업체의 인보이스는 원문을 확인하세요.')
    codes=set('SP'+m[1].zfill(2)+(m[2] or '') for m in re.finditer(r'SP0?(\d{1,2})(-\d+)?(?![\d-])',q))
    from datetime import timezone,timedelta
    today=datetime.now(timezone(timedelta(hours=9))).date()
    for k,shift in [('올해',0),('금년',0),('작년',-1),('지난해',-1),('내년',1)]:
        q=q.replace(k,str(today.year+shift)+'년')
    for k,shift in [('이번달',0),('이달',0),('지난달',-1),('저번달',-1)]:
        yr,mo=divmod(today.year*12+today.month-1+shift,12)
        q=q.replace(k,f'{yr}년{mo+1}월')
    q=re.sub(r'(?<!\d)(20\d\d)[./-](\d{1,2})(?!\d)월?',r'\1년\2월',q)
    q=q.replace('년·','년')
    ys=set('20'+m[1] if len(m[1])==2 else m[1] for m in re.finditer(r'(?<!\d)(20\d\d|\d{2})년',q))
    ms=set(int(m[1]) for m in re.finditer(r'(?<!\d)(\d{1,2})월',q))
    span=re.search(r'(?<!\d)(\d{1,2})월?(?:부터|[∼~–-])(\d{1,2})월',q)
    if span:ms=set(range(int(span[1]),int(span[2])+1))
    if '상반기' in q:ms=set(range(1,7))
    if '하반기' in q:ms=set(range(7,13))
    if len(ys)>1 or (span and not ms) or any(n<1 or n>12 for n in ms) or re.search(r'월\d+일|\d+분기|SP\d{3,}',q):
        return reply('한국남동발전 인보이스','계약번호와 납품 연도·월을 확인하세요. 한 해 안에서 월별로 조회할 수 있습니다.')
    year=next(iter(ys),str(today.year) if ms else '')
    snap=koen_index.snapshot()
    arg={}
    if len(codes)==1:arg['contract']=next(iter(codes))
    if len(ms)==1:arg['month']=f'{year}-{next(iter(ms)):02d}'
    firms=[v for v in ('이맥스파워','이맥스시스템','알디엠산업개발') if v in q]
    label=' · '.join(p for p in ['한국남동발전 인보이스',', '.join(sorted(codes)),', '.join(firms),year+'년' if year else '', '·'.join(str(n) for n in sorted(ms))+'월' if ms else ''] if p)
    rows=[]
    for r in snap['rows']:
        date=r.get('month') or ''
        if codes and not codes.intersection((r.get('id'),r.get('contract'))):continue
        if firms and not any(k in str(r.get('company')) for k in firms):continue
        if year and not date.startswith(year+'-'):continue
        if ms and int(date[5:7]) not in ms:continue
        if not date and not codes and r.get('status')=='자료 없음':continue
        rows.append(r)
    if not rows:
        return reply(label,'해당 조건의 날인 확정 내역이 없습니다. 인보이스 원문과 납품월을 확인하세요.',arg=arg)
    results=[r for r in rows if r.get('confirmed') is True and r.get('sealedId') and
             all(_decimal(r.get(k)) is not None for k in ('tons','amount','index','settled'))]
    metrics={'날인 확정(건)':len(results)}
    notes=[]
    lines=[]
    if results:
        amount=_show(_total(r['amount'] for r in results),0)
        tons=_show(_total(r['tons'] for r in results))
        vat=' (부가세 포함)' if all(r.get('vat')=='포함' for r in results) else ''
        metrics.update({'납품량(t)':tons,'물품대(원)':amount})
        lines.append(f'날인 확정 {len(results):,}건 · 납품량 {tons} t · 물품대 {amount}원'+vat)
        if all(_decimal(r.get(k)) is not None for r in results for k in ('advance','payable')):
            advance=_show(_total(r['advance'] for r in results),0)
            payable=_show(_total(r['payable'] for r in results),0)
            metrics.update({'선금 정산(원)':advance,'차감 후 금액(원)':payable})
            lines.append(f'선금 정산 {advance}원 · 차감 후 {payable}원')
        notes.append('직인이 확인된 PDF 기준'+vat+'입니다. 차감 후 금액과 실제 입금액은 구분합니다.')
        if len(results)<=6 or re.search('비교|계약별|단가|인덱스|INDEX|월별',q):
            for r in results:
                detail=f"{r['month']} {r['contract']} · 품질 전 {_rate(_decimal(r['index']))}원/t → 최종 {_rate(_decimal(r['settled']))}원/t"
                if len(results)<=6:
                    detail+=f" · {_show(r['tons'])} t · {_show(r['amount'],0)}원"
                notes.append(detail)
        for r in results:
            if r.get('discrepancy'):
                delta=re.search(r'날인 PDF\s*[−-]\s*엑셀\s*[+\-−]?[\d,]+원',r.get('note') or '')
                notes.append(f"{r['month']} {r['contract']} · "+(delta[0] if delta else '참고 자료와 차이 있음')+' · 날인 PDF 적용')
        if re.search('낙찰|계약단가',q):
            notes.extend(dict.fromkeys(r['contract']+' · '+r['contractNote'] for r in results if r.get('contractNote')))
    else:
        lines.append('해당 납품월의 확정 자료가 없습니다. 계약별 원문을 확인하세요.')
    for r in rows:
        if r not in results:
            notes.append(f"{r.get('month') or '납품월 미확인'} {r['contract']} · {r.get('status') or '확인 필요'} · 합산 보류")
    return reply(label,'\n'.join(lines+notes),rows,metrics,notes,arg)
