"""수집신청에서 공사계약서의 명시 값만 보충하고 다른 서식의 발주처와 계약상대자를 분리한다."""
from collections import defaultdict
import datetime
import re

from .ledger import Source
from .collect_sources34 import tight, area_fields

_TITLE = re.compile(r'(?:공사(?:도급|변경|표준|전자|변경도급)?계약서|건설공사(?:표준)?도급계약서|산림사업(?:변경|표준)?(?:도급)?계약서|공사도급표준계약서|도급(?:표준)?계약서)')
_NUM = re.compile(r'(?<!관리)(?:공사)?계약번호:?(?:제)?(R\d{2}TA\d{8}-\d{2}|20\d\d-\d{1,8}(?:-\d{1,4})?|[가-힣]{2,12}-\d{2,8}(?:-\d{1,4})?)(?=호|[^\d-]|$)')
_DATE = r'(20\d\d)[.\-/년](\d{1,2})[.\-/월](\d{1,2})(?!\d)'
_LINES = r'(?=공사금액|계약금액|총계약금액|금차계약금액|총공사금액|공사기간|착공일|사업기간|발주처|공사장소|계약일자|$)'


def _ymd(match, start=1):
    if not match:
        return
    try:
        return datetime.date(*(int(match[j]) for j in range(start, start+3))).isoformat()
    except (ValueError,TypeError):
        return


def _party(text):
    """발주처·감독관·수요기관 주소를 배제하고 계약상대자 블록에서만 읽는다."""
    from .collect_extract import person_address
    m = re.search(r'(?:계\s*약\s*상\s*대\s*자|수\s*급\s*인)\s*[〉>】\]:：]?\s*(.{2,420}?)'
                  r'(?=수\s*요\s*기\s*관|발\s*주\s*처|계\s*약\s*내\s*용|계\s*약\s*번\s*호|$)',text,re.S)
    if not m:
        return None,None
    block = m[1]
    name = re.search(r'(?:상\s*호|회\s*사\s*명|업\s*체\s*명|성\s*명)\s*[:：]?\s*([^\n\r:：]{2,50}?)'
                     r'(?=\s*(?:사\s*업\s*자|법\s*인\s*등|주\s*소|대\s*표|전\s*화|[\r\n]|$))',block)
    if not name:
        return None,None
    owner = re.sub(r'\s+',' ',name[1]).strip()
    if (not re.fullmatch(r'[가-힣㈜㈔㈑()A-Za-z0-9·.\s]{2,40}',owner) or not re.search('[가-힣]{2}',tight(owner))
            or re.search('계약일|등록번호|계약금|관리번호|주민번호|전화번호|공동도급|계약건명|대표자|기관명|주소',tight(owner))):
        return None,None
    addr = re.search(r'주\s*소\s*[:：]?\s*(?:\(\s*우[^)]*\)\s*)?([^\n\r]{6,90}?)'
                     r'(?=\s*(?:전\s*화|연\s*락|대\s*표|사\s*업\s*자|[\r\n]|$))',block)
    address = None
    if addr:
        raw = re.sub(r'\s+',' ',addr[1]).strip()
        address = person_address(raw)
        if not address and re.match(r'^(?:[가-힣]{2,10} )?[가-힣]{1,7}[시군구] ',raw) and re.search(
                r'(?:로|길|리|동) *\d+(?:-\d+)?(?: *\([^)]{1,30}\))?(?: [가-힣0-9, -]{1,22})?$',raw):
            address = raw
    return owner,address


def _parse(text):
    t=tight(text).replace('–','-').replace('—','-').replace('‐','-')
    if not (_TITLE.search(t[:550]) or ('계약번호' in t and '착공일' in t and '준공' in t and '계약건명' in t)):
        return
    if '관리업무대행' in t or re.search(r'공급계약서|매매계약서|물품계약서', t[:120]):
        return
    number = _NUM.search(t)
    start = _ymd(re.search(r'(?<!변경전)착(?:공|수)(?:년월일|일자|일)[:.]?' + _DATE,t))
    end = _ymd(re.search(r'(?<!변경전)(?<!변경전금차)준공(?:년월일|일자|일|기한|예정일)[:.]?' + _DATE,t))
    for attr,tag in (('start',r'변경후착(?:공|수)(?:년월일|일자|일)'),('end',r'변경후(?:금차)?준공(?:일자|기한|예정일|일)')):
        date=_ymd(re.search(tag+r':?'+_DATE,t))
        if date:
            if attr=='start': start=date
            else: end=date
    term=re.search(r'(?:공사|사업|계약)기간:?'+_DATE+r'[.일]?(?:부터|[~～∼-])'+_DATE,t)
    if term:
        start=start or _ymd(term)
        end=end or _ymd(term,4)
    date=_ymd(re.search(r'변경계약(?:체결)?일(?:자)?:?'+_DATE,t)) or _ymd(re.search(r'계약(?:체결)?일(?:자)?:?'+_DATE,t))
    title=re.search(r'(?:계약건명|공사명|사업명):?(.{1,125}?)'+_LINES,t)
    if not title:
        title=re.search(r'(?:계약건명|공사명|사업명)\s*[:：]?\s*([^\r\n]{1,110})',text)
    subject=tight(title[1]) if title else ''
    owner,address=_party(text)
    if not number:
        # 4.0.25: 사진 판독에서 ‘계약번호’ 칸 이름이 깨져도 나라장터 번호(R26TA02355854-01)는 모양이 뚜렷하다
        bare={m[1]+'-'+m[2] for m in re.finditer(r'(R\d{2}TA\d{8})[-•·.]?(\d{2})(?!\d)',t)}
        number=re.match('(.+)',bare.pop()) if len(bare)==1 else None
    if not owner:
        firms={m[1]+' '+m[2] for m in re.finditer(r'(유한회사|주식회사|농업회사법인|영농조합법인)\s*([가-힣]{2,14})(?=[^가-힣]|$)',text)}
        owner=firms.pop() if len(firms)==1 else None
    area={v for k,v in area_fields(t) if k=='fellingAreaHa'}
    return dict(number=number[1] if number else None,date=date,start=start,end=end,subject=subject,
                owner=owner,address=address,area=next(iter(area)) if len(area)==1 else None,
                change='변경계약' in t[:180])


def _variants(doc, i):
    seen=set()
    for text in (doc.page_variants(i) if hasattr(doc,'page_variants') else [doc.all_page_texts()[i]]):
        if text and text not in seen:
            yield text
            seen.add(text)
    if getattr(doc,'pages',None) and i<len(doc.pages):
        lines=doc.pages[i].get('lines',[])
        rows='\n'.join(' '.join(str(r[4]) for r in line.get('runs',())) or line.get('text','') for line in lines)
        if rows and rows not in seen:
            yield rows


def _scan_contract(doc, i):
    """글자층이 열 순서로 읽힌 스캔에서 같은 높이의 제목과 값을 먼저 묶는다."""
    from . import readers, forest_tables
    from . import classify
    image=getattr(doc,'suffix','') in classify.IMAGE          # 4.0.25: 사진 계약서는 이미 판독한 글자 위치를 쓴다
    if getattr(doc,'suffix','')!='.pdf' and not image:
        return []
    if not hasattr(doc,'ocr_layout'):doc.ocr_layout={}
    cache=doc.ocr_layout.setdefault(str(i),{})
    if not image and not any(k in cache for k in ('220','240')):
        images=[]
        try:
            images=[readers.render_page(doc.path,i,dpi) for dpi in (220,240)]
            for dpi,row in zip(('220','240'),readers.read_layout(images)):
                if row.get('words'):cache[dpi]=row
        except (OSError,ValueError,RuntimeError,AttributeError,IndexError):
            pass
        finally:
            for im in images:im.close()
    out=[]
    for page in forest_tables.ocr_pages(doc,i):
        text='\n'.join(' '.join(str(x[4]) for x in line['runs']) for line in page['lines'])
        item=_parse(text)
        if item:
            out.append(item)
    return out


def read(case, docs):
    case.project_documents=set()
    case.project_pages={}
    records=[]
    for doc in docs:
        if not getattr(doc,'pages',None):
            continue
        for i in range(len(doc.pages)):
            if not any(re.search(r'계약서|계약번호',tight(t)) for t in (doc.page_variants(i) if hasattr(doc,'page_variants') else [doc.all_page_texts()[i]])):
                continue
            rows=[v for t in _variants(doc,i) if (v:=_parse(t))]
            if ((rows and not any(v['number'] and v['start'] and v['end'] for v in rows)) or (i==0 and getattr(doc,'subtype','')=='construction' and not rows)):
                scans=_scan_contract(doc,i)
                numbers={row['number'] for row in scans if row['number']}
                if len(numbers)==1:
                    rows.extend(scans)
                    case.L.note(f'{doc.name} {i+1}쪽 공사계약서의 계약번호와 항목을 인쇄 행 위치로 다시 읽었습니다.', '판독')
                elif len(numbers)>1:
                    case.L.note(f'{doc.name} {i+1}쪽 공사계약서의 계약번호 판독 결과가 다릅니다. 원본을 확인하세요.', '충돌')
                elif not rows and scans:
                    rows.extend(scans[-1:])           # 번호는 못 읽었어도 같은 줄로 묶은 기간·상호는 쓴다(가장 선명한 판독 한 건)
            if not rows:continue
            case.project_documents.add(doc.sha256)
            case.project_pages.setdefault(doc.sha256,[]).append(i)
            row=max(rows,key=lambda q:(bool(q['number']),sum(bool(v) for v in q.values())))
            until=i
            # 긴 계약서의 착공·준공일과 변경 후 기간은 다음 쪽에 이어지는 경우가 있다.
            if i+1<len(doc.pages) and row['number']:
                nxt=doc.page_text(i+1)
                if not _TITLE.search(tight(nxt)[:350]) and re.search(r'착공일|준공일|준공기한|기간변경정보',tight(nxt)):
                    combined=_parse(doc.page_text(i)+'\n'+nxt)
                    if combined and combined['number']==row['number']:
                        for field in ('start','end'):
                            row[field]=combined[field] or row[field]
                        until=i+1
            where=f'{i+1}쪽' if until==i else f'{i+1}~{until+1}쪽'
            row['source']=Source(doc.name,where+' 공사계약서',sha256=doc.sha256)
            records.append(row)
    return records


def apply(case, records):
    if not records:return
    L=case.L
    by_no=defaultdict(list)
    for r in records:
        if r['number']: by_no[r['number']].append(r)
    def warning(reason):
        msg='공사계약서 · '+reason
        L.note(msg,'확인')
        if not L.get('permitNo') and not case.lv('permitNo') and msg not in case.blocking:
            case.blocking.append(msg)
    if len(by_no)>1:
        keys=[re.fullmatch(r'(R\d{2}TA\d{8})-(\d\d)',k) for k in by_no]
        if all(keys) and len({x[1] for x in keys})==1:
            k=max(keys,key=lambda m:int(m[2]))[0]
            if not any(row['change'] for row in by_no[k]):
                warning('계약 차수와 변경계약 여부를 확인하세요.')
                return
            records=by_no[k]
            L.note('같은 공사의 변경계약서에서 최신 계약 차수를 적용했습니다.','연결')
        else:
            warning('서로 다른 계약번호가 있어 번호와 기간을 임의로 합치지 않았습니다. 현장 계약서를 선택하세요.')
            return
    elif len(by_no)==1:
        records=next(iter(by_no.values()))
    elif len(records)>1:
        warning('여러 계약서의 계약번호를 읽지 못했습니다. 공사별로 확인하세요.')
        return
    if len(records)>1 and any(len({r[k] for r in records if r[k]})>1 for k in ('date','start','end','owner','address')):
        warning('같은 번호에 서로 다른 명의·주소 또는 기간이 있습니다. 적용할 변경 계약을 확인하세요.')
        return
    row=max(records,key=lambda q:sum(bool(v) for v in q.values()))
    number,src=row['number'],row['source']
    if not number:
        warning('계약번호를 확인하세요. 확인한 다른 항목과 공사계약서 원본은 유지했습니다.')
    else:
        L.put('projectContract',number,'산림사업 공사계약번호',src,override=True)
        case.checks.append(('공사계약번호',number,src.label()))
    if row['subject']:
        from .collect import purpose_from
        purpose=purpose_from(row['subject'])
        if purpose:
            L.put('contractPurpose',purpose,'계약 사업명에 따른 벌채목적',src,note='계약건명·공사명')
    if row['area'] and not L.get('fellingAreaHa'):
        L.put('fellingAreaHa',row['area'],'벌채면적(ha)',src,note='공사계약서에 명시한 벌채면적')
    # 공문·허가증 및 명시적인 기존 신청 자료가 있으면 번호를 바꾸지 않는다.
    prior=L.get('permitNo') or case.lv('permitNo')
    same=number and tight(prior)==number
    if prior and not same:
        L.note('공문·기존 신청서의 허가번호를 유지하고 별도 계약번호는 작성 근거에 표시했습니다.','연결')
        if number and re.fullmatch(r'R\d{2}TA\d{8}-\d{2}',tight(prior)) and not L.get('permitNo'):
            msg='공사계약서와 기존 신청서의 계약번호 또는 변경 차수가 다릅니다. 변경계약서를 확인하세요.'
            L.note(msg,'충돌')
            case.blocking.append(msg)
    if not prior and number and not getattr(L.facts.get('permitNo'),'need',''):
        L.put('permitNo',number,'계약·허가 번호',src,note='공사계약서로 갈음한 계약번호')
        L.note('허가번호 대신 공사계약서의 계약번호를 기재했습니다. 계약서는 기타첨부에 포함합니다.','연결')
    if number and (not prior or same) and row['date'] and not L.get('permitDate') and not case.lv('permitDate'):
        L.put('permitDate',row['date'],'계약·허가 일자',src,note='변경계약일자 또는 계약일자')
    if row['start'] and row['end']:
        if row['start']<=row['end']:
            period=(row['start']+' ~ '+row['end']).replace('-','.')
            L.put('contractPeriod',period,'공사기간',src)
            if not L.get('permitPeriod') and not case.lv('permitPeriod') and not L.has_conflict('permitPeriod'):
                L.put('permitPeriod',period,'허가·공사 기간',src,note='공사계약서 착공일과 준공일')
        else:
            warning('준공일이 착공일보다 빠릅니다. 기간을 확인하세요.')
    # 4.0.25: 재선충병 방제사업은 시공사(계약상대자)가 수허가자다(상반기 순창 안정리: 전인백(하늘조경)).
    pest=L.get('pineWilt')=='대상' or '병해충' in str(L.get('purpose') or '')
    if pest and row['owner'] and not L.get('holder') and not case.lv('holder') and not L.has_conflict('holder'):
        L.put('holder',row['owner'],'수허가자 또는 매수자',src,status='판단',note='방제사업 시공사(공사계약서 계약상대자)')
        L.note(f'방제사업이라 공사계약서의 계약상대자 ‘{row["owner"]}’를 수허가자로 적었습니다. 대표자 이름을 붙여 쓰는 경우 입력값 수정에서 고치세요.','연결')
    # 계약상대자는 계약으로 갈음하는 건에만 사용한다. 발주처는 위임인이 아니다.
    if number and (not prior or same):
        current=L.get('holder') or case.lv('holder')
        if row['owner'] and not current and not case.name_doubt and not L.has_conflict('holder'):
            L.put('holder',row['owner'],'수허가자 또는 매수자',src,note='공사계약서의 계약상대자 상호')
            current=row['owner']
        if (row['owner'] and tight(current)==tight(row['owner']) and row['address'] and not L.get('holderAddress')
                and not L.get('reportAddress') and not case.lv('delegatorAddress')):
            L.put('holderAddress',row['address'],'수허가자 주소',src,note='계약상대자 주소')

