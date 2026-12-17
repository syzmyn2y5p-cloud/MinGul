"""보고서는 화면의 키·검색 조건을 재조회한다. 금액과 수량은 서버의 원자료만 사용한다."""
from datetime import date, datetime, timezone, timedelta
import hashlib
import re
import json
from . import agenda, records, filecatalog

TITLES = {
    'collect':'수집허가 신청 현황', 'cert':'미이용 증명 현황', 'contracts':'계약 현황',
    'environment':'환경 업무 현황', 'eco':'경영·운영 내역', 'inbound':'공장원료 입고 현황',
    'shipments':'제품 출하 현황', 'cash':'수금 계획', 'history':'과거 구매 현황',
    'files':'원본 자료 목록', 'mixed':'업무 검색 결과', 'agenda':'업무 일정'
}


def source(store, job):
    if job.get('kind')=='agenda':
        return agenda.linked_source(store, job['key'])
    return records.file_for({'kind':job['kind'],'key':job['key']})


def _key(row):
    return row.get('key') or row.get('id')


def _by_key(store, kind, keys):
    if not isinstance(keys, list) or not keys:
        return []
    if kind=='agenda':
        source_rows=agenda.entries(store)
    elif kind=='mixed':
        pending=records.overview(store)['pending']
        wanted=set(keys)
        selected={r['kind'] for r in pending if r['key'] in wanted}
        notes=records.current(store)
        source_rows=[dict(r,kind=k) for k in selected for r in records.rows(k,notes) if r['pending']]
    else:
        source_rows=records.rows(kind,records.current(store))
    saved={_key(row):row for row in source_rows}
    wanted=list(dict.fromkeys(keys))
    if any(k not in saved for k in wanted):
        raise ValueError('자료가 변경되었습니다. 목록을 다시 열어 주세요.')
    return [saved[k] for k in wanted]


def _files(job):
    filters=job.get('filters') or {}
    if job.get('scope')=='explore':
        options={k:filters[k] for k in ('folder','branch','q','year','topic','extension','unique','direct') if k in filters}
        return filecatalog.explore(**options,all_rows=True)['rows']
    return records.search(filters,all_rows=True)['rows']


_OPERATIONS = ('cash', 'inbound', 'shipments')


def _operation_period(text, lookup):
    """장부 일자/월 기준. 상대 기간은 사용자 현지시각으로 고정하고 월 단위 원장을 일별로 풀지 않는다."""
    now = datetime.now(timezone(timedelta(hours=9))).date()
    for y, words in [(0, '올해|금년'), (-1, '작년|지난해'), (1, '내년')]:
        text = re.sub(words, f' {now.year + y}년 ', text)
    for steps, words in [(0, r'이번\s*(?:달|월)|이달|금월|당월'), (-1, r'지난\s*(?:달|월)|전월|저번\s*달'), (1, r'다음\s*달|익월')]:
        year, month = divmod(now.year * 12 + now.month - 1 + steps, 12)
        text = re.sub(words, f' {year}년 {month+1}월 ', text)
    for shift, word in [(0,'오늘'),(-1,'어제'),(1,'내일')]:
        text = text.replace(word, (now + timedelta(days=shift)).strftime(' %Y년 %m월 %d일 '))
    text = re.sub(r'(?<!\d)(20\d\d)[./-]\s*(\d{1,2})\s*월', r'\1년 \2월', text)
    text = re.sub(r'(?<!\d)(20\d\d)\s*(?=\d{1,2}\s*월)', r'\1년 ', text)
    text = re.sub(r'(?<=\d)\s+(?=년|월|일|분기)', '', text)
    text = re.sub(r'(?<=\d)월분', '월', text)
    text = re.sub(r'(?<=\d)(?:월)?\s*[~∼–-]\s*(?=\d{1,2}월)', '월~', text)
    text = re.sub(r'(?<!\d)(20\d\d)(?![\d년./-])', r'\1년', text)
    text = re.sub(r'(?<=월)\s*말\s*(?=까지)', '', text)
    # 한쪽 경계만 적은 달은 해당 연도 범위 안에서 확장한다.
    if text.count('월') == 1 and not re.search(r'\d일|분기|반기|[~∼–]', text):
        text = re.sub(r'(?<!\d)(\d{1,2})월\s*까지', r'1월~\1월', text)
        text = re.sub(r'(?<!\d)(\d{1,2})월\s*부터', r'\1월~12월', text)
    if re.search('부터|까지', text):
        # 시작·종료 중 하나가 생략된 일자 등은 임의로 하루로 축소하지 않는다.
        if not re.search(r'(?:년|월|일)\s*(?:부터|[~∼–-])\s*\d',text):
            raise ValueError('시작일과 종료일을 확인하세요.')
    text, period, in_range = lookup._period(' '.join(text.split()))
    if period and not re.search(r'20\d{2}년', period):
        year = str(now.year)
        check = in_range
        in_range = lambda value: str(value).startswith(year) and check(value)
        period = year + '년 ' + period
    return text, period, in_range


def _operation_query(store, query, kind, lookup):
    """입고·출하·수금은 해당 장부의 업체, 일자, 품목으로만 좁힌다. 미확인 조건을 버리지 않는다."""
    plain = lookup._plain(query)
    if kind and (not plain or re.search('검토|확인대상|미완료',lookup._norm(plain))):
        return None
    plain = re.sub(r'(입고|출하|출고|납품)\s*(?:한|된|했던|되는)\s*(?:양|량)?',r'\1 ',plain)
    selected, text = lookup._interpret(plain, kind)
    if len(selected) != 1 or selected[0] not in _OPERATIONS:
        return None
    kind = selected[0]
    data = records.rows(kind, records.current(store))
    criteria = [lookup.LABELS[kind], query]
    def result(items, reason=''):
        return dict(kind=kind, rows=items, criteria=' · '.join(criteria),
                    summary=reason or lookup._summary(kind, items))

    try:
        text, period, in_range = _operation_period(text, lookup)
    except ValueError:
        return result([], '조회 기간을 확인하세요. 연도와 월 또는 시작월과 종료월을 함께 입력하세요.')
    criteria.append(period or '전 기간')
    if kind != 'cash' and re.search(r'\d일',period):
        return result([], '입고·출하 장부는 월 단위입니다. 일별 수량은 확인할 수 없습니다.')
    # 거래처명은 해당 장부의 명칭 및 확인된 약칭으로만 일치시킨다.
    parties = {lookup._company(row['company']) for row in data if row.get('company')}
    aliases = {v: entity for entity in parties for v in lookup.ALIASES.get(entity, (entity,))}
    selected_names = set()
    for name in sorted(aliases,key=lambda x: (-len(x), x)):
        if len(name) < 2:
            continue
        pattern = r'\s*'.join(map(re.escape, name))
        if re.search(pattern,text):
            selected_names.add(aliases[name])
            text = re.sub(pattern, ' ', text)
    if len(selected_names)>1:
        criteria.append(' · '.join(sorted(selected_names)))

    status = ''
    if kind == 'cash':
        if '미수금' in lookup._norm(plain):
            return result([], '수금계획에는 예정과 완료만 기록돼 있어 미수금 잔액은 확인할 수 없습니다.')
        if '예정' in text and '완료' in text:
            return result([], '수금 예정과 완료는 각각 조회하거나 수금 계획 전체를 선택하세요.')
        for label in ('예정','완료'):
            if label in text:
                status = '수금 ' + label
                text = text.replace(label, ' ')
        text = re.sub(r'계획(?:표)?|예정액|금액|액|일정|총액', ' ', text)
    text = re.sub(r'(?:얼마|어느\s*정도|몇\s*(?:톤|건|원|t))(?:나|야|인가요|예요|인가|인지|지|인데|일까|이야)?'
                  r'(?:\s*(?:됐어|됐나요|되나요|돼요?|되는지|나왔어|나와))?', ' ', text)
    text = re.sub(r'(?:알려|보여|정리해|확인해|조회해|찾아)(?:\s*(?:줘요?|주세요|줄래|줄\s*수\s*있어))?', ' ', text)
    text = re.sub(r'품목별|품목|제품별|원재료|원료|공장|총합|물량|수량|금액|합산|합계|전표|실중량|톤수|총\s*량|총|량', ' ', text)
    text = re.sub(r'미이용(?:\s*산림\s*바이오매스|\s*원목)', '미이용', text)
    text = re.sub(r'우드\s*펠[릿렛]|목재\s*펠[릿렛]|펠렛', '펠릿', text)
    text = re.sub(r'(?:우드|목재)\s*칩', '목재칩', text)
    text = re.sub(r'연료용\s*펠릿','연료용펠릿',text)
    terms = [re.sub(r'(?:에서|으로|까지|의|은|는|을|를|에|만|도)$','',t) for t in lookup._terms(text)]
    terms = [t for t in terms if t and t not in ('은','는','중','기준','각','고','요','이야','원','좀','전체')]
    def matches(row):
        if not in_range(row['date']):
            return False
        if selected_names and lookup._company(row['company']) not in selected_names:
            return False
        if status and row.get('status') != status:
            return False
        title = lookup._norm(row['title']).replace('펠렛','펠릿')
        product = lookup._norm(row['title'].split('·')[0])
        code = lookup._norm(row['details'].get('계약코드'))
        for term in terms:
            if term in ('연료용','연료용펠릿') and kind=='inbound':
                if product != term:
                    return False
            elif re.search(r'\d', term):
                if term != code and term != product:
                    return False
            elif term not in title:
                return False
        return True

    items = [dict(row,kind=kind) for row in data if matches(row)]
    if not items:
        return result([], f'“{query}” 조건과 일치하는 {lookup.LABELS[kind]} 자료가 없습니다.')
    summary = lookup._summary(kind, items)
    if kind in ('inbound','shipments'):
        weight, unit, count = (('입고량','전표','전표(건)') if kind=='inbound' else ('공장 출하량','운송','호차(건)'))
        counted = [r for r in items if r.get('counted')]
        if counted:
            tons = lookup._sum(counted, lambda row: row.get('tons'))
            tickets = lookup._sum(counted, lambda row: row['details'].get(count), 0)
            summary = f'{weight} {tons} t · {unit} {tickets}건'
    if kind == 'cash':
        uncertain = sum(bool(re.search('확정.*아님|낙찰시',lookup._norm(r['title']))) for r in items)
        if uncertain:
            summary += f' · 조건부·수량 미확정 {uncertain}건 포함'
    return result(items,summary)


def select(store, job):
    from . import export_report, lookup
    kind=job.get('kind') or ''
    criteria=' '.join(str(job.get('criteria') or '').split())[:260]
    summary=''
    if job.get('scope')=='query':
        query=str(job.get('query') or '').strip()[:200]
        if not query and not kind:
            raise ValueError('검색어를 입력하거나 분야를 선택하세요.')
        if kind and kind not in records.KINDS+('files',):
            raise ValueError('검색 분야를 확인하세요.')
        found=_operation_query(store, query, kind, lookup) or lookup.find(store, query, kind)
        kind=found['kind']
        rows=found['rows']
        summary=found['summary']
        criteria=found['criteria']
    elif kind=='files':
        rows=_files(job)
    elif kind in records.KINDS+('agenda','mixed'):
        rows=_by_key(store,kind,job.get('keys'))
    else:
        raise ValueError('보고서 구분을 선택하세요.')
    base=TITLES[kind]
    if kind=='contracts':
        # 보고서의 표, 원본 링크, 엑셀, PDF는 항상 같은 원계약 행을 사용한다.
        # 보조 문서는 원장의 문서 목록과 계약 상세에서 계속 열 수 있다.
        rows=[r for r in rows if r.get('counted') is True]
        if not rows:
            summary='조건에 맞는 원계약이 없습니다. 공급본과 참고 문서는 계약 상세에서 열어 보세요.'
        elif summary:
            summary=lookup._summary(kind,rows)
        names={r.get('company') for r in rows if r.get('company')}
        if len(names)==1:
            base=next(iter(names))+' '+base
    if not rows:
        if job.get('signature'):
            raise ValueError('자료가 바뀌었습니다. 다시 조회하세요.')
        return {'kind':kind,'total':0,'summary':summary or '조회 조건에 맞는 자료가 없습니다.',
                'report':{'title':base,'criteria':criteria,'rows':[],'headers':[],'metrics':[],'note':''},
                'data':[],'signature':''}
    if job.get('scope')=='query' and criteria:
        pieces = [part.strip() for part in str(criteria).split(' · ')]
        if pieces and pieces[0] in ('계약','통합 검색') and len(pieces)>1:
            pieces = pieces[1:]
        criteria=' · '.join(part for part in pieces if part!=base)
    if kind in ('contracts','history','inbound','shipments','cash'):
        criteria='자료 기준 2026.12.12 · '+(criteria or '전체')
    else:
        criteria='조회일 '+date.today().strftime('%Y.%m.%d')+' · '+(criteria or '전체')
    report=export_report.build(kind,rows,base,criteria)
    raw=json.dumps([kind,report,rows],ensure_ascii=False,sort_keys=True,default=str).encode()
    signature=hashlib.sha256(raw).hexdigest()
    if job.get('signature') and job['signature']!=signature:
        raise ValueError('보고서를 연 뒤 자료가 바뀌었습니다. 새로 조회해 주세요.')
    return {'kind':kind,'total':len(rows),'report':report,'data':rows,
            'summary':summary,'signature':signature}


def preview(result,page):
    size=25
    total=result['total']
    page=max(0,min(int(page),max(0,(total-1)//size)))
    pos=page*size
    report=result['report']
    refs=[]
    for row in result['data'][pos:pos+size]:
        kind=row.get('kind') if result['kind']=='mixed' else result['kind']
        refs.append(dict(kind=kind,key=_key(row),linked=bool(row.get('path') or row.get('source'))))
    return dict(kind=result['kind'],summary=result['summary'],total=total,page=page,size=size,
                signature=result['signature'],refs=refs,
                report={**report,'rows':report['rows'][pos:pos+size]})


def generate(result, folder, action):
    if action not in ('pdf','xlsx','brief') or not result['total']:
        raise ValueError('다운로드할 데이터가 없습니다.')
    report=result['report']
    stem=re.sub(r'[\s\\/:*?"<>|\x00-\x1f]+','_',report['title']).strip('._')[:68]
    filename=stem+'_'+date.today().strftime('%Y%m%d')
    if action=='xlsx':
        from .export_report import xlsx
        file=folder/'report.xlsx'
        xlsx(file,report,result['data'])
        return file, filename+'.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    if action=='pdf':
        from .export_pdf import pdf
        file=folder/'report.pdf'
        pdf(file,report)
        return file, filename+'.pdf','application/pdf'
    file=folder/'brief.txt'
    lines=['무이 협업용 집계 요약',report['title'],'조회일 '+date.today().isoformat(),
           '선택 '+str(result['total'])+'건']
    lines.extend(str(key)+'  '+str(value) for key,value in report['metrics'])
    lines.extend([report['note'],'','아래 사항을 검토해 주세요.',
                  '금액·톤수·기간·부가세 기준은 첨부한 보고서와 확인하고 집계에서 제외한 자료를 따로 표시하세요.',
                  '검토 의견과 프로그램 수정 제안은 구분하세요. 수치가 다르면 원문 근거와 해당 항목을 적어 주세요.'])
    file.write_text('\n'.join(lines),encoding='utf-8-sig')
    return file,filename+'_무이_협업요약.txt','text/plain; charset=utf-8'
