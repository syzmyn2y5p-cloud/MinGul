"""업무 자료의 검색 조건을 해석하고 원본 행과 같은 범위에서 수량을 합산한다."""
from contextlib import closing
import datetime as dt
from decimal import Decimal, ROUND_HALF_UP
import re
import sqlite3
import unicodedata

from . import records

LABELS = {'contracts':'계약', 'collect':'수집허가', 'cert':'미이용 증명', 'environment':'환경 업무',
          'inbound':'공장원료 입고', 'shipments':'제품 출하', 'cash':'수금', 'history':'과거 구매',
          'eco':'경영·운영', 'files':'원본 파일'}
TOPICS = {
    'contracts': r'계약(?:서|자|건|량|금액|단가|기간|별)?',
    'collect': r'수집(?:허가|신고|신청|량)?(?:신청서|신청|서)?',
    'cert': r'(?:증명|인증)(?:서|량)?(?:발급)?(?:신청서|신청)?',
    'inbound': r'(?:공장)?(?:원재료|원료|입고원료)?입고(?:량|분|내역)?|원재료수급',
    'shipments': r'(?:제품)?(?:출하|출고|납품)(?:량|분|실적)?',
    'cash': r'수금(?:액|계획|일|분)?',
    'history': r'과거(?:원재료)?(?:구매|매입)|원재료구매',
    'environment': r'환경(?:업무|관련|자료|관리)?',
    'eco': r'경영(?:운영|보고|자료)?|사업경영|운영자료',
}
ALIASES = {
    '에스지씨에너지':('에스지씨에너지','에스지씨','sgc에너지','sgc'),
    '한국남동발전':('한국남동발전','남동발전','남동','koen'),
    '한국남부발전':('한국남부발전','남부발전','남부'),
    'cgn대산전력':('cgn대산전력','cgn','대산전력'),
    '한화에너지':('한화에너지','한화'),
    '알디엠산업개발':('알디엠산업개발','알디엠','rdm'),
}
NOISE = re.compile(
    r'다운(?:로드|받아|받기|받거나|받을수있게)?|보여(?:주세요|줘|줄래)?|알려(?:주세요|줘)?|만들어(?:주세요|줘)?|'
    r'정리(?:해서|한|해줘)?|받아줘|내보내줘|뽑아줘|해줘|해주세요|엑셀(?:로)?|xlsx|pdf|보고서(?:로)?|출력|저장|'
    r'현황(?:표)?|통계(?:표)?|조회|검색|목록|리스트|내역|자료|실적|업체별|거래처별|월별|연도별|회사별|'
    r'얼마(?:나)?|몇(?:건|톤)?|합계|총량|합산|전체|관련|내려받기|다운|주세요|총몇건|찾아줘')
PUNCT = re.compile(r'[^0-9a-z가-힣]')
CORP = re.compile(r'주식회사|유한회사|\(\s*[주유]\s*\)')


def _plain(text):
    return CORP.sub('', unicodedata.normalize('NFKC',str(text or '')).lower())


def _norm(text):
    return PUNCT.sub('',_plain(text))


def _company(text):
    name=_norm(text)
    for canonical,variants in ALIASES.items():
        if name in variants:
            return canonical
    return name


def _period(text):
    """원문 기준일로 필터한다. 월 단위 자료에서 일자를 추측하지 않는다."""
    text=re.sub(r'(?<!\d)(\d{2})\s*년도?',r'20\1년 ',text)
    text=re.sub(r'(?<=\d)년도','년 ',text)
    text=text.replace('부터','~').replace('까지','')
    current=dt.date.today()
    for term,year in [('올해',current.year),('작년',current.year-1),('내년',current.year+1)]:
        text=text.replace(term,str(year)+'년')
    dates=r'(?<!\d)(20\d{2})[./-](\d{1,2})(?:[./-](\d{1,2}))?(?!\d)'
    text=re.sub(dates,lambda m:m[1]+'년'+m[2]+'월'+(m[3]+'일' if m[3] else ''),text)
    text=re.sub(r'(?<!\d)(\d{1,2})\s*[~∼\-]\s*(\d{1,2})월',r'\1월~\2월',text)
    pattern=r'(?<!\d)(?:(20\d{2})년\s*)?(?:(\d{1,2})월\s*)?(?:(\d{1,2})일)?'
    matches=[m for m in re.finditer(pattern,text) if m[0] and (m[1] or m[2])]
    quarter=re.search(r'(?<!\d)([1-4])분기|상반기|하반기',text)
    if not matches and not quarter:
        return text, '', lambda date:True
    if len(matches)>2 or len(matches)==2 and not re.search('[~∼–-]',text[matches[0].end():matches[1].start()]):
        raise ValueError('검색 기간은 하나의 범위로 입력하세요. 예) 2026년 3월~6월')
    year=matches[0][1] if matches else None
    def key(m):
        y=m[1] or year
        month=int(m[2]) if m[2] else None
        day=int(m[3]) if m[3] else None
        if month is not None:
            dt.date(int(y or 2000),month,day if day is not None else 1)
        if day is not None and month is None:
            raise ValueError('월과 일자를 함께 입력하세요.')
        return (y or '')+(f'{month:02}' if month else '')+(f'{day:02}' if day else '')
    bounds=[key(m) for m in matches]
    label='~'.join(m[0].strip() for m in matches)
    if quarter:
        if matches and (len(matches)>1 or matches[0][2]):
            raise ValueError('분기와 월은 한 가지만 선택하세요.')
        if quarter[1]:
            end=int(quarter[1])*3
            start=end-2
        else:
            start,end=(1,6) if quarter[0]=='상반기' else (7,12)
        bounds=[(year or '')+f'{i:02}' for i in (start,end)]
        label+=quarter[0]
        text=text.replace(quarter[0],'')
    for m in matches:
        text=text.replace(m[0],' ',1)
    lo,hi=bounds[0],bounds[-1]
    if len(lo)!=len(hi) or lo>hi:
        raise ValueError('시작일과 종료일의 범위를 확인하세요.')
    def in_range(value):
        m=re.match(r'(20\d\d)(?:[년./-]\s*(\d{1,2})(?:[월./-]\s*(\d{1,2}))?)?',str(value))
        if not m:
            return False
        date=(m[1] if year else '')+''.join(n.zfill(2) for n in m.groups()[1:] if n)
        return len(date)>=len(lo) and lo<=date[:len(lo)]<=hi
    return text,label,in_range


def _interpret(text,kind):
    # 공백을 제거한 문장으로 분류하되, 사용자가 쓴 지역명·문서번호 등은 별도 검색어로 남긴다.
    flat=_norm(text)
    if kind=='files' or not kind and re.search('원본|파일찾기|파일검색',flat):
        text=re.sub(r'이맥스\s*(시스템|파워)',r'이맥스\1',text)
        return ['files'],re.sub(r'원본|파일|찾기|검색',' ',text)
    # 자주 쓰는 복합어 사이의 띄어쓰기만 합친다. 업체와 지번 사이의 검색어 경계는 유지한다.
    for word in ('환경업무','환경관리','경영운영','사업계획서','원재료입고','원료입고',
                 '공장원료입고','원재료수급','원재료구매','제품출하','제품출고','수집신고',
                 '수집허가신청','수집신청','수집허가','증명서','증명신청','발급신청','수금계획',
                 '납품계약','단가','이맥스시스템','이맥스파워'):
        if word in flat:
            text=re.sub(r'\s*'.join(word),word,text)
    selected=[kind] if kind else [k for k,pattern in TOPICS.items() if re.search(pattern,flat)]
    if 'contracts' in selected and 'shipments' in selected and '납품계약' in flat:
        selected.remove('shipments')
    if not selected:
        if re.search('폐기물|배출|sems|분진|대기인허가|온실가스|화학물질|소음|수질|환경',flat):
            selected=['environment']
        elif re.search('사업계획|매출|생산|운영|설비|품질|부산물판매|수리비',flat):
            selected=['eco']
        elif re.search('벌채|재선충|산불피해|산불|소반',flat):
            selected=['collect']
        elif re.search('미이용',flat):
            selected=['collect','cert']
    if not selected:
        return list(records.KINDS),text
    if 'collect' in selected or 'cert' in selected:
        text=re.sub(r'미이용\s*(?:산림\s*바이오매스)?',' ',text)
    if 'contracts' in selected:
        text=text.replace('납품계약','공급본').replace('원계약','계약')
        text=re.sub(r'공급\s*본','공급본',text)
    if 'collect' in selected or 'cert' in selected:
        text=re.sub(r'발급\s*신청서?|신청량|신청서?|허가신청|승인량|계측량',' ',text)
    if 'environment' in selected:
        text=text.replace('현안','현재 관리')
    if 'cash' in selected:
        text=text.replace('금액','')

    for k in selected:
        text=re.sub(TOPICS[k],' ',text)
    if 'eco' in selected:
        text=text.replace('사업계획서','사업계획').replace('생산 실적','생산량')
    return selected,text


def _terms(text):
    clean=NOISE.sub(' ',text)
    chunks=[_norm(v) for v in clean.split()]
    return [v for v in chunks if v and v not in {'을','를','이','가','의','으로','로','에','에서','줘','만','해','도','하고','및','다','좀','건','씩','별','대해','등','와','과','이랑','랑'}]


def _files(text,in_range):
    search=NOISE.sub(' ',text)
    terms=[_norm(v) for v in search.split() if _norm(v)]
    requested={party for party in ('이맥스시스템','이맥스파워') if any(party in t for t in terms)}
    terms=[ALIASES.get(_company(term),(term,)) for term in terms]
    with closing(sqlite3.connect(records._index().as_uri()+'?mode=ro',uri=True)) as c:
        c.row_factory=sqlite3.Row
        sql='SELECT id,folder,path,name,extension,edited,size,topic,tags,units,level FROM docs ORDER BY edited DESC,path'
        out=[]
        for item in c.execute(sql):
            if not in_range(item['edited']):
                continue
            if terms:
                path=item['path'].replace('5.이맥스시스템,이맥스파워/','')
                if requested:
                    named={name for name in ('이맥스시스템','이맥스파워') if name in _norm(item['name'])}
                    if named and requested.isdisjoint(named):
                        continue
                    if not all(name in _norm(path) for name in requested):
                        continue
                target=_norm(path+' '+item['topic']+' '+item['tags'])
                if not all(any(t in target for t in variants) for variants in terms):
                    continue
            out.append(dict(item,key=item['id']))
    return out


def _sum(rows,fn,places=2):
    values=[fn(r) for r in rows]
    if not values or not all(type(v) in (float,int) for v in values):
        return '—'
    amount=sum(Decimal(str(v)) for v in values)
    shown=amount.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    return f'{shown or 0:,.{places}f}'


def _summary(kind,rows):
    if not rows:
        return '검색 조건에 맞는 자료가 없습니다.'
    total=f'{len(rows):,}건'
    included=[r for r in rows if r.get('counted')]
    if kind=='contracts' and included:
        tons=_sum(included,lambda r:r.get('tons'))
        amount=_sum(included,lambda r:r['details'].get('VAT 포함 계약액(원)'),0)
        return f'원계약 {len(included)}건 · {tons} t · 부가세 포함 {amount}원'
    if kind in ('inbound','shipments','cert') and included:
        name={'inbound':'입고','shipments':'출하','cert':'신청 계측'}[kind]
        result=f'{name} {len(included)}건 · '+_sum(included,lambda r:r.get('tons'))+' t'
        if kind=='cert':
            evidence=[r for r in included if r['details'].get('발급 근거 수량 (t)') is not None]
            if evidence:
                result+=f' · 발급 연결 {len(evidence)}건 '+_sum(evidence,lambda r:r['details']['발급 근거 수량 (t)'])+' t'
        return result
    if kind=='collect':
        assumed=sum('가정' in str(r['details'].get('계산 구분')) for r in rows)
        extra=f' · 재선충 가정 {assumed}건 포함' if assumed else ''
        name='승인 수량(t)'
        approved=[r for r in rows if r['details'].get(name) is not None]
        if approved:
            return f'작성본 {total} · 신청서 기재 승인량 {len(approved)}건 · '+_sum(approved,lambda r:r['details'][name])+' t'+extra
        return total+extra
    if kind=='cash':
        groups=[]
        for status in ('수금 예정','수금 완료'):
            items=[r for r in rows if r['status']==status]
            if items:
                groups.append(status+' '+_sum(items,lambda r:r['details'].get('부가세 포함(원)'),0)+'원')
        if groups:
            return '부가세 포함 · '+' · '.join(groups)
    if kind in ('eco','environment'):
        return total+' · 검토 '+str(sum(r['pending'] for r in rows))+'건'
    return total


def find(store, query, kind=''):
    if kind in (None,'all','mixed'):
        kind=''
    if not isinstance(kind,str) or (kind and kind not in LABELS):
        raise ValueError('업무 구분을 확인하세요.')
    if not isinstance(query,str) or len(query)>300:
        raise ValueError('검색어는 300자 이내로 입력하세요.')
    text=_plain(query).strip()
    text,period,in_range=_period(text)
    flat=_norm(text)
    selected,text=_interpret(text,kind)
    if selected==['files']:
        rows=_files(text,in_range)
        scope='파일 수정일' if period else '경로·분류어'
    else:
        notes=records.current(store)
        groups={k:records.rows(k,notes) for k in selected}
        parties={_company(r['company']) for rows in groups.values() for r in rows if r['company']}
        companies=set()
        for entity in sorted(parties|set(ALIASES),key=len,reverse=True):
            for variant in ALIASES.get(entity,(entity,)):
                if len(variant)<2:
                    continue
                pattern=r'\s*'.join(map(re.escape,variant))
                if re.search(pattern,text):
                    companies.add(entity)
                    text=re.sub(pattern,' ',text)
                    break
        pending=bool(re.search('검토대상|검토필요|확인대상|미완료',flat)) or flat.endswith('검토')
        if pending:
            text=re.sub(r'검토(?:\s*(?:대상|필요))?|확인\s*대상|미완료',' ',text)
        rule=None
        if selected==['collect'] and '산불' in flat and '재선충' not in flat:
            rule='산불피해목'
        elif selected==['collect'] and '재선충' in flat and '산불' not in flat:
            rule='재선충'
        if selected==['contracts']:
            text=re.sub(r'계약자|기간|물량|금액|단가|합계|수량',' ',text)
        matched=selected==['cert'] and ('발급' in flat and '발급신청' not in flat)
        approved=selected==['collect'] and '승인' in flat
        if matched:
            text=re.sub('발급(?:량|분|완료)?',' ',text)
        if approved:
            text=re.sub('승인(?:량|분|완료)?',' ',text)
        batch=re.search(r'(?<!\d)(\d+)차',flat) if selected==['cert'] else None
        if batch:
            text=re.sub(r'(?<!\d)'+batch[1]+r'\s*차',' ',text)

        main_only=selected==['contracts'] and (
            '원계약' in flat or not re.search('공급본|납품계약|계획|견적|과거|참고',flat))
        text=text.replace('포함',' ')

        terms=_terms(text)
        rows=[]
        for k,group in groups.items():
            for r in group:
                if not in_range(r['date']) or pending and not r['pending'] or main_only and not r.get('counted'):
                    continue
                fields=r['details']
                if k=='eco' and '사업계획' in flat and fields.get('분야')!='사업계획':
                    continue
                if rule and rule not in str(fields.get('계산 구분')):
                    continue
                if matched and fields.get('발급 근거 수량 (t)') is None:
                    continue
                if approved and fields.get('승인 수량(t)') is None:
                    continue
                if batch and fields.get('차수')!=batch[0]:
                    continue
                roles=[r['company']]+[fields.get(a,'') for a in ('발주처','계약자','공급자','구매자')]
                if companies and not companies.issubset({_company(v) for v in roles}):
                    continue
                if terms:
                    values=[r['title'],r['company'],r['status'],r.get('batch'),*fields.values(),*r['task'].values()]
                    if k=='eco':
                        values.extend(label for label,val in fields.items() if val is not None)
                    haystack=' '.join(_norm(v) for v in values if v)
                    if not all(term in haystack for term in terms):
                        continue
                rows.append(dict(r,kind=k))
        labels={r['kind'] for r in rows}
        selected=list(labels) if len(labels)==1 else selected
        scope='자료 기준일' if period else '전 기간'
        if main_only:
            scope+=' · 원계약만'
        if matched:
            scope+=' · 발급 근거 연결'
        if approved:
            scope+=' · 신청서에 승인 수량 기재'
        if batch:
            scope+=' · 차수 일치'
        if pending:
            scope+=' · 검토 대상'
    result=selected[0] if len(selected)==1 else 'mixed'
    criteria=' · '.join(v for v in [LABELS.get(result,'통합 검색'),query.strip(),scope,period] if v)
    return dict(kind=result,rows=rows,summary=_summary(result,rows),criteria=criteria)
