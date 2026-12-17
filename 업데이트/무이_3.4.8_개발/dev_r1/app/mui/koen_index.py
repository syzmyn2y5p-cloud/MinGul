"""남동발전 월별 단가. 원문 · 낙찰단가 · 품질조정 전후 · 지수 역산 구분."""
import datetime as dt
import hashlib
import json
import tempfile
from .koen_seals import REVIEWED
from .report_numbers import amount as display_amount
import io
import os
from pathlib import Path
import re
import threading
import time
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from . import contract_chain, filecatalog, hangul

_LOCK = threading.RLock()
_CACHE = {}
_KEYS = ('tons', 'index', 'adjustment', 'settled', 'amount')
_DIGITS = r'([0-9][0-9,]*(?:\.[0-9]+)?)'
_SP = re.compile(r'SP(\d{2,3})(?:-0*(\d+))?', re.I)
_PERIOD = re.compile(r'(20\d\d)년(\d{1,2})월')


def _compact(value):
    return re.sub(r'\s+', '', str(value or ''))


def _num(value):
    if isinstance(value, bool):
        return None
    try:
        n = Decimal(str(value).replace(',', '').strip())
        if not n.is_finite() or abs(n) > 10**15:
            return None
        return int(n) if n == int(n) else float(n)
    except (ValueError, InvalidOperation):
        return None


def _period(year, month):
    return '%04d-%02d' % (int(year), int(month)) if 1 <= int(month) <= 12 else ''


def _code(value):
    m = _SP.search(str(value))
    if not m:
        return ''
    return 'SP' + m[1] + ('-' + str(int(m[2])) if m[2] else '')


def _rates(*nums):
    return dict(zip(_KEYS, map(_num, nums)))


def _verify(row):
    if not all(row.get(k) is not None for k in _KEYS):
        return '원문 수치 누락'
    t, index, adj, rate, amount = (Decimal(str(row[k])) for k in _KEYS)
    if t <= 0 or index <= 0 or rate <= 0:
        return '수량 또는 단가 확인'
    if index + adj != rate:
        return '품질 전 단가와 조정액 합계 불일치'
    if rate * t != amount:
        return '납품량과 최종 단가 곱 불일치'
    return ''


def _pdf_invoice(path, companies=()):
    from pypdf import PdfReader
    pdf = PdfReader(path, strict=False)
    if not len(pdf.pages):
        return None
    s = _compact(pdf.pages[0].extract_text())
    date = re.search(r'(20\d\d)년(\d{1,2})월\d{1,2}(?:일|월)~(20\d\d)년(\d{1,2})월\d{1,2}일'+_DIGITS+r'₩'+_DIGITS+r'₩', s)
    settled = re.search(r'합계'+_DIGITS+r'₩'+_DIGITS+r'₩', s)
    tons = re.search(r'for'+_DIGITS+r'MT', s, re.I)
    if not (date and settled and tons and '남동발전' in s and 'INVOICE' in s.upper()):
        return None
    key = _period(date[1], date[2])
    if not key or key != _period(date[3], date[4]):
        raise ValueError('납품월 범위 확인')
    index, gross = _num(date[5]), _num(settled[1])
    r = _rates(tons[1], index, gross-index, gross, settled[2])
    r.update(month=key,contract=_code(re.sub(r'20\d\d년', ' ', s)),vat='포함' if re.search(r'VAT(?:10%)?포함',s,re.I) else '미확인',
             ref='1쪽 납품기간·품목·합계',errors=[])
    advance=re.search(r'선금정산액\([^)]{0,18}\)'+_DIGITS+r'₩',s)
    payable=re.search(r'실지급액\([^)]{0,50}\)'+_DIGITS+r'₩',s)
    r.update(advance=_num(advance[1]) if advance else None,payable=_num(payable[1]) if payable else None)
    if companies:
        suppliers={name for name in companies if name and _compact(name) in s}
        if len(suppliers)==1:
            r['company']=next(iter(suppliers))
        else:
            r['errors'].append('PDF 공급사 판독 확인')
    if Decimal(str(r['tons'])) * Decimal(str(index)) != _num(date[6]):
        r['errors'].append('PDF 품질 전 물품대 불일치')
    return r


def _invoice_rows(path):
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    try:
        for ws in wb.worksheets:
            if ws.sheet_state != 'visible':
                continue
            cells = {cell.coordinate: cell.value for row in ws.iter_rows(max_row=110,max_col=8)
                     for cell in row if cell.value is not None}
            get = cells.get
            if '남동발전' not in _compact(get('A11')) or 'INVOICE' not in _compact(get('C1')).upper():
                continue
            dates = {_period(*ym) for ym in _PERIOD.findall(_compact(get('A20')))}
            if len(dates) != 1 or '' in dates:
                raise ValueError('납품월 범위 확인')
            key = next(iter(dates))
            adjline = next((i for i in range(55,101) if _compact(get('A'+str(i)))=='소계'),None)
            if not adjline:
                raise ValueError('품질 조정 소계 확인')
            row = _rates(get('D17'),get('E20'),get('E'+str(adjline)),get('E17'),get('G17'))
            row.update(month=key,contract=_code(get('A15')),company=_compact(get('A6')),
                       vat='포함' if re.search('VAT10%포함',_compact(get('E16')),re.I) else '미확인',
                       ref=f'{ws.title}!A15·A20·D17·E20·E{adjline}·E17·G17', errors=[])
            if not _verify(row):
                t = Decimal(str(row['tons']))
                for col,num in [('D20',t),('D51',t),('E51',row['index']),
                                ('G20',t*Decimal(str(row['index']))),
                                ('G'+str(adjline),t*Decimal(str(row['adjustment']))),
                                ('G'+str(adjline+4),row['amount'])]:
                    if _num(get(col)) != num:
                        row['errors'].append(f'엑셀 {col} 불일치')
                changes = [_num(get(f'E{i}')) for i in range(55,adjline)]
                if sum(Decimal(str(v)) for v in changes if v is not None) != row['adjustment']:
                    row['errors'].append('품질 항목 합계 불일치')
            yield row
    finally:
        wb.close()


def _reference(path):
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    try:
        ws = wb['인보이스 원문']
        for n, row in enumerate(ws.iter_rows(min_row=7,max_row=2000,max_col=13,values_only=True),7):
            contract = _code(row[2])
            if not contract or not isinstance(row[4], dt.date):
                continue
            entry = _rates(row[6],row[7],row[9],row[11],row[12])
            entry.update(month=row[4].strftime('%Y-%m'),contract=contract,ref=f'{ws.title}!C{n}:M{n}',errors=[])
            yield entry
    finally:
        wb.close()


def _terms(path):
    s = _compact(' '.join(hangul.sections(path)))
    if '남동발전' not in s:
        return None
    if '산출내역' in path.name:
        bid = re.search('낙찰단가'+_DIGITS+r'원/톤\(부가세포함\)', s)
        total = re.search('낙찰금액'+_DIGITS+r'원\(부가세포함\)', s)
        quantity = re.search('수량'+_DIGITS+r'톤', s)
        net = re.search(_DIGITS+r'원/톤\(부가세제외\)'+_DIGITS+r'원\(부가세제외\)',s)
        if not (bid and total and quantity):
            return None
        return dict(base=_num(bid[1]),award=_num(total[1]),quantity=_num(quantity[1]),
                    net=_num(net[1]) if net else None,netTotal=_num(net[2]) if net else None,
                    ref='낙찰단가·최종 낙찰금액·수량')
    adder = re.search(r'GwangyangIndex\(KRW\)\+KRW'+_DIGITS+r'/톤',s,re.I)
    flat = re.search(r'계약단가:KRW'+_DIGITS+r'/톤',s)
    if adder:
        return dict(pricing='지수 연동',fixed=_num(adder[1]),ref='계약 단가 · 광양 CFR 월평균 + 가산액')
    if flat:
        return dict(pricing='고정',fixed=None,flat=_num(flat[1]),ref='계약 단가 · 고정액')
    return None


def _digest(path):
    with path.open('rb') as fp:
        return hashlib.file_digest(fp,'sha256').hexdigest()


def _roots():
    desktop = filecatalog.DESKTOP
    return [desktop / filecatalog.FOLDERS[k] for k in (3,5,6,11)]


def _safe_file(path, roots):
    try:
        if not filecatalog.allowed(path) or path.suffix.lower() not in ('.hwp','.hwpx','.pdf','.xlsx') or path.is_symlink():
            return False
        resolved = path.resolve(strict=True)
        if resolved != path.absolute() or not resolved.is_file() or resolved.stat().st_size > 55*1024**2:
            return False
        return any(resolved.is_relative_to(root.resolve()) and root.resolve()==root.absolute() for root in roots)
    except (OSError,ValueError):
        return False


def _discover(roots, issues):
    for root in roots:
        if not root.is_dir():
            issues.append(root.name+' 접근 불가')
            continue
        def unreadable(err):
            issues.append(root.name+' 일부 폴더 접근 불가')
        for base, dirs, files in os.walk(root, onerror=unreadable):
            folder = Path(base)
            dirs[:] = sorted(d for d in dirs if not d.startswith(('.', '~')) and
                             not (folder/d).is_symlink() and not getattr(folder/d,'is_junction',lambda:False)())
            for name in sorted(files):
                path = folder/name
                lower = name.lower()
                if lower.startswith(('~$','._')):
                    continue
                kind = ''
                if re.fullmatch(r'20\d\d년\s*남동발전\s*계약단가\s*현황표\.xlsx', name):
                    kind='현황표'
                elif re.search(r'인보이스|invoice',lower) and lower.endswith(('.xlsx','.pdf')) and _SP.search(str(path)):
                    kind='인보이스 엑셀' if lower.endswith('.xlsx') else '인보이스 PDF'
                elif 'koen' in lower and _SP.search(name) and lower.endswith(('.hwp','.hwpx')):
                    if '산출내역' in name:
                        kind='산출내역서'
                    elif re.search(r'구매계약서|계약초안|\)\.hwpx?$',lower) and not re.search(r'안전|신청|약정|표준미연동|위임',name):
                        kind='계약 조건' if '초안' not in name else '계약 초안'
                if kind and _safe_file(path, roots):
                    yield path,kind



# 파일의 전체 SHA-256이 같을 때만 기존 날인 판정을 적용한다.
# 파일명, 폴더, PNG 포함 여부, 엑셀 숫자 일치는 날인 증거가 아니다.
_STORE = None


def configure(store):
    global _STORE
    with _LOCK:
        _STORE = Path(store).resolve() if store else None
        _CACHE.clear()


def _journal():
    if not _STORE or not _STORE.is_dir():
        raise ValueError('날인 확인 기록을 보관할 폴더가 없습니다.')
    p=_STORE/'남동발전_인보이스_날인.json'
    if p.is_symlink() or p.resolve()!=p.absolute():
        raise ValueError('날인 확인 기록의 저장 위치를 확인하세요.')
    return p


def _read_journal():
    p=_journal()
    if not p.exists():
        return {}
    if not p.is_file() or p.stat().st_size>4*1024**2:
        raise ValueError('날인 확인 기록 파일을 확인하세요.')
    reviews=json.loads(p.read_text(encoding='utf-8-sig'))
    if not isinstance(reviews,dict) or any(
        not re.fullmatch('[0-9a-f]{64}', key) or not isinstance(v,dict)
        or type(v.get('sealed')) is not bool or not isinstance(v.get('at'),str)
        for key,v in reviews.items()
    ):
        raise ValueError('날인 확인 기록을 읽을 수 없습니다.')
    return reviews


def set_seal(payload):
    """로그인한 사용자가 원문을 확인한 새 PDF만 등록하거나 해제한다."""
    if not isinstance(payload,dict):
        raise ValueError('날인 확인 요청이 올바르지 않습니다.')
    digest=payload.get('id')
    sealed=payload.get('sealed')
    if not isinstance(digest,str) or not re.fullmatch(r'[0-9a-f]{64}',digest) or type(sealed) is not bool:
        raise ValueError('PDF와 날인 여부를 확인하세요.')
    with _LOCK:
        snap=snapshot(refresh=True)
        candidates=[s for row in snap['rows'] for s in row['sources']
                    if s['id']==digest and s.get('canSeal') is True and s['kind']=='인보이스 PDF']
        if digest in REVIEWED or len(candidates)!=1 or not source(digest):
            raise ValueError('판독한 새 PDF가 아니거나 파일이 변경됐습니다. 새로 열어 확인하세요.')
        current=_read_journal()
        current[digest]={'sealed':sealed,'at':dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec='seconds')}
        raw=json.dumps(current,ensure_ascii=False,sort_keys=True).encode('utf-8')
        if len(raw)>4*1024**2:
            raise ValueError('날인 확인 기록의 크기를 확인하세요.')
        # 동일 디렉터리에서 임시 파일을 원자적으로 교체한다.
        dest=_journal()
        tmp=None
        try:
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False, suffix='.tmp',prefix='koen-') as fh:
                tmp=Path(fh.name)
                fh.write(raw)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp,dest)
        finally:
            if tmp is not None and tmp.exists():
                tmp.unlink(missing_ok=True)
        _CACHE.clear()
        return snapshot(refresh=True)


def _read_pdf(path,digest,manual,companies):
    # 원문이 스캔 이미지인 경우에도 그 파일 화면에서 판독한 값만 적용한다.
    verified=REVIEWED.get(digest)
    if verified and 'scan' in verified:
        contract,month,tons,index,adj,settled,amount,advance,payable=verified['scan']
        return dict(**_rates(tons,index,adj,settled,amount),advance=advance,payable=payable,
                    contract=contract,month=month,vat='포함',sealed=True,errors=[],reviewed=True,
                    ref='스캔 1쪽 · 표의 수치와 하단 직인 확인')
    row=_pdf_invoice(path,companies)
    if row and verified:
        row.update(reviewed=True,sealed=True,ref='1쪽 · 납품기간과 금액, 하단 직인 확인')
        fingerprint=repr(tuple(row.get(k) for k in ('contract','month',*_KEYS,'vat','advance','payable')))
        if hashlib.sha256(fingerprint.encode()).hexdigest()!=verified['fields']:
            row['errors'].append('날인 원문에서 읽은 수치가 기존 판독값과 다릅니다.')
    elif row:
        mark=manual.get(digest)
        row.update(reviewed=False,sealed=mark['sealed'] if mark else None)
        if mark:
            row['ref']+=' · 사용자 확인 '+mark['at'][:10]
    return row


def _preview(item):
    def show(key,unit):
        n=item.get(key)
        if n is None:
            return '미확인'
        return display_amount(n,2 if unit=='t' or (unit=='원/t' and n!=int(n)) else 0)+unit
    details=(f"{show('tons','t')} · 품질 전 {show('index','원/t')} · "
             f"최종 {show('settled','원/t')} · {show('amount','원')}")
    if item.get('advance') is not None or item.get('payable') is not None:
        details+=f" · 선금 정산 {show('advance','원')} · 실지급액 {show('payable','원')}"
    return details


def _item(contract, month, items, docs, summary):
    pdfs=[x for x in items if x['kind']=='인보이스 PDF']
    signed=[x for x in pdfs if x.get('sealed') is True]
    unknown=[x for x in pdfs if x.get('sealed') is None]
    other=[x for x in items if x['kind']!='인보이스 PDF' or x.get('sealed') is not True]
    doc_issues=[x for x in docs if x['kind']=='인보이스 PDF']
    blocks,detail=[],[]
    chosen=signed[0] if signed else None

    def signature(item):
        return tuple(item.get(k) for k in _KEYS)

    def pdf_signature(item):
        # 총 물품대가 같아도 선금 공제나 실지급액이 바뀐 재발행본은 별개다.
        return (*signature(item),item.get('advance'),item.get('payable'),item.get('contract'),item.get('vat'))

    def code_matches(item):
        code=item.get('contract') or ''
        return (code.split('-')[0]==summary['id']
                and ('-' not in summary['contract'] or code==summary['contract']))

    def validation(item):
        problems=[*item.get('errors',[]), _verify(item)]
        if item['kind']!='현황표' and item.get('vat')!='포함':
            problems.append('부가세 표기 확인')
        if not code_matches(item):
            problems.append('계약번호 또는 차수 확인')
        if item.get('month',month)!=month:
            problems.append('납품월 확인')
        return [s for s in problems if s]

    # 서로 다른 기재값이 있는 날인본, 미판정 PDF는 정본을 정하기 전 보류한다.
    if doc_issues:
        blocks.append('수치 미판독 PDF 확인 필요')
    if not signed:
        blocks.append('날인 확인 필요' if unknown else '날인 확인된 PDF 없음')
    if len({pdf_signature(row) for row in signed})>1:
        blocks.append('날인 PDF 간 수치 또는 계약 차수 충돌')
    if chosen and any(pdf_signature(row)!=pdf_signature(chosen) or validation(row) for row in unknown):
        blocks.append('수치가 다른 PDF의 날인 확인 필요')
    for row in signed:
        blocks.extend(validation(row))
    if chosen and chosen.get('advance') is not None and chosen.get('payable') is not None and chosen.get('amount') is not None:
        if chosen['amount']-chosen['advance']!=chosen['payable']:
            detail.append('선금 외 추가 공제 금액 확인')
    if chosen and summary['pricing']=='고정' and summary.get('base') is not None and chosen.get('index')!=summary['base']:
        detail.append('계약 고정 단가와 날인 PDF의 단가 차이')
    discrepancy=len({signature(row) for row in items})>1 or len({pdf_signature(row) for row in pdfs})>1
    confirmed=chosen is not None and not blocks
    has_any=bool(doc_issues or items)
    if not has_any:
        blocks=['인보이스 자료 없음']
    elif confirmed:
        detail.insert(0,'날인 PDF 기준')
    if discrepancy:
        detail.append('참고 자료 차이' if confirmed else '문서별 수치 차이')
    for item in [*signed,*other]:
        kind=item['kind']
        if kind=='인보이스 PDF':
            kind={True:'날인 PDF',False:'미날인 PDF',None:'날인 미확인 PDF'}[item.get('sealed')]
        if discrepancy or not confirmed:
            detail.append(kind+' '+_preview(item))
        if item in other:
            detail.extend(kind+' '+reason for reason in validation(item))
            if confirmed and item['kind']=='인보이스 엑셀' and item.get('amount') is not None:
                diff=Decimal(str(chosen['amount']))-Decimal(str(item['amount']))
                if diff:
                    detail.append(f'날인 PDF − 엑셀 {diff:+,.0f}원')
    selected=chosen if confirmed else {}
    result={**summary,'month':month,**{k:selected.get(k) for k in (*_KEYS,'advance','payable')}}
    if signed and '-' not in summary['contract'] and len({i['contract'] for i in signed})==1:
        result['contract']=signed[0]['contract']
    sources=[]
    for item in [*signed,*other]:
        src=dict(item['src'])
        if item['kind']=='인보이스 PDF':
            src.update(sealed=item.get('sealed'),preview=_preview(item),
                       canSeal=bool(_STORE and not item.get('reviewed') and not validation(item)))
        sources.append(src)
    result.update(status='날인 확정' if confirmed else ('확인 필요' if has_any else '자료 없음'),
                  confirmed=confirmed,discrepancy=discrepancy,
                  sealedId=chosen['src']['id'] if confirmed else None,
                  note=' · '.join(dict.fromkeys(blocks+detail)),vat=selected.get('vat','미확인'),
                  indexComponent=None,delta=None,
                  sources=list({src['id']:src for src in [*sources,*docs,*summary['sources']]}.values()))
    if confirmed:
        if result['base'] is not None:
            result['delta']=result['index']-result['base']
        if result['fixed'] is not None:
            result['indexComponent']=result['index']-result['fixed']
    return result


def _contract(row, parts, docs):
    notes = []
    bids=[d for d in parts if 'base' in d]
    terms=sorted((d for d in parts if 'pricing' in d), key=lambda d:'초안' in d['src']['kind'])
    base = bids[0]['base'] if bids else None
    contract = _code(row['title']) or row['id']
    if contract.split('-')[0]=='SP17' and (row.get('date') or '').startswith('2026') and base is not None and base!=380168:
        notes.append(f'이전 사용자 전달값 380,168원/t과 산출내역서 {base:,}원/t 차이 · 계약 기준 확인 필요')
    if not bids:
        notes.append('낙찰 근거 없음')
    else:
        if len({b['base'] for b in bids})>1:
            notes.append('산출내역서 낙찰단가 불일치')
            base = None
        b=bids[0]
        if b['award']!=b['base']*b['quantity'] or b['quantity']!=row.get('tons') or b['award']!=row.get('amount'):
            notes.append('낙찰 수량·금액 확인')
        if b.get('net') and b.get('netTotal') and b['net']*b['quantity']!=b['netTotal']:
            notes.append(f"산출내역서 하단 세전 {b['netTotal']:,}원 · 재계산 {b['net']*b['quantity']:,}원")
        if row.get('unit') is not None and row['unit']!=base:
            notes.append(f"기존 계약 원장 {row['unit']:,}원/t · 낙찰단가 {b['base']:,}원/t")
        if b.get('byAmount'):
            notes.append('산출내역서 파일명 번호 상이 · 업체와 수량·금액 일치')
    termspec=terms[0] if terms else {}
    if not terms:
        notes.append('지수 연동 조건 미확인')
    elif len({(t['pricing'],t['fixed'],t.get('flat')) for t in terms})>1:
        notes.append('계약 조건 상이')
        termspec={}
    else:
        if '초안' in termspec['src']['kind']:
            notes.append('가격 조건은 계약 초안 참고')
        if '-' not in contract and termspec.get('contract'):
            contract=termspec['contract']
    return dict(id=row['id'],contract=contract,code=row.get('code',''),company=row['company'],
                delivery=row.get('delivery',''),date=row.get('date',''),base=base,
                pricing=termspec.get('pricing','미확인'),fixed=termspec.get('fixed'),
                contractNote=' · '.join(dict.fromkeys(notes)),sources=[d['src'] for d in bids[:1]+terms[:1]]+docs)


def _build():
    roots=_roots()
    issues,rows=[],[]
    catalog={}
    manual={}
    if _STORE:
        try:
            manual=_read_journal()
        except (OSError,ValueError):
            issues.append('사용자 날인 확인 기록을 읽지 못했습니다. 새로 등록한 PDF는 보류합니다.')
    contracts = {c['id']:c for c in contract_chain._rows()
                 if '남동발전' in c['title'] and _code(c['title']) and c.get('scope')=='active'}
    def match(code,year):
        key=code.split('-')[0]
        item=contracts.get(key)
        return key if item and item.get('date','')[:4]==year else None
    invoices=defaultdict(list)
    conditions=defaultdict(list)
    originals=defaultdict(list)
    def register(path,digest,kind,ref):
        catalog[digest]=path
        return dict(name=path.name,id=digest,kind=kind,ref=ref)
    seen=set()
    for path,kind in _discover(roots,issues):
        try:
            digest=_digest(path)
            if digest in seen:
                continue
            seen.add(digest)
            if kind in ('계약 조건','산출내역서','계약 초안'):
                parsed=_terms(path)
                y=re.search(r'20\d\d',path.name)
                code=_code(path.name)
                if not parsed or not y:
                    continue
                key=match(code,y[0])
                if not key and kind=='산출내역서':
                    # 양식의 번호가 남은 파일은 업체·수량·금액이 단 하나에 맞을 때만 연결한다.
                    linked=[c['id'] for c in contracts.values() if c['company'] in path.name and
                            c['amount']==parsed['award'] and c['tons']==parsed['quantity'] and c['date'][:4]==y[0]]
                    if len(linked)==1:
                        key=linked[0]
                        parsed['byAmount']=True
                if key and contracts[key]['company'] in path.name:
                    parsed.update(contract=code,src=register(path,digest,kind,parsed['ref']))
                    conditions[key].append(parsed)
                continue
            if kind=='인보이스 PDF':
                parsed=_read_pdf(path,digest,manual,{c.get('company') for c in contracts.values()})
                if _digest(path)!=digest:
                    issues.append(path.name+' 판독 중 파일이 변경됐습니다. 다시 조회하세요.')
                    continue
                if not parsed:
                    # 파일명은 미판독 첨부를 표시할 때만 사용한다. 기성 금액의 근거로 쓰지 않는다.
                    y=re.search(r'20\d\d',path.name)
                    m=re.search(r'(?<!\d)(1[0-2]|0?[1-9])월',path.name)
                    code=_code(path.name)
                    key=match(code,y[0]) if y and m else None
                    if key:
                        originals[key,_period(y[0],m[1])].append(register(path,digest,kind,'수치 미판독 · 원문 확인'))
                    else:
                        issues.append(path.name+' PDF 수치 판독 및 연결 확인')
                    continue
                entries=[parsed]
            else:
                entries=_reference(path) if kind=='현황표' else _invoice_rows(path)
            count=0
            for obj in entries:
                count+=1
                key=match(obj['contract'],obj['month'][:4])
                if not key:
                    issues.append(path.name+' 계약 연결 확인')
                    continue
                if obj.get('company') and contracts[key]['company'] not in obj['company']:
                    obj['errors'].append('공급사 불일치')
                obj.update(kind=kind,src=register(path,digest,kind,obj['ref']))
                invoices[(key,obj['month'])].append(obj)
            if not count:
                issues.append(path.name+' 인보이스 양식 확인')
        except Exception as exc:
            issues.append(f'{path.name} 판독 오류 ({type(exc).__name__})')
    for key,contract in contracts.items():
        for doc in contract.get('docs',[]):
            name=doc['name']
            if not (name.lower().endswith('.pdf') and ('인보이스' in name or doc['stage']=='당초')):
                continue
            try:
                physical=contract_chain._resolve(doc)
                path=Path(str(physical).removeprefix('\\\\?\\'))
                if not _safe_file(path,roots):
                    continue
                digest=_digest(path)
                if digest!=doc.get('hash'):
                    issues.append(name+' 원장 등록 이후 변경')
                    continue
                if '인보이스' in name:
                    if digest not in catalog:
                        originals[key,doc['period']].append(register(path,digest,'인보이스 PDF','1쪽 · 수치 판독 불가'))
                else:
                    originals[key,None].append(register(path,digest,'원계약 자료','1쪽 · 계약 원문'))
            except (OSError,ValueError):
                issues.append(name+' 원본 위치 확인')
        summary=_contract(contract,conditions[key],originals[key,None])
        periods={m for code,m in invoices if code==key}
        periods.update(m for code,m in originals if code==key and m)
        periods.update((contract.get('invoices') or {}).keys())
        for month in sorted(periods) or [None]:
            rows.append(_item(contract,month,invoices[key,month],originals[key,month] if month else [],summary))
    rows.sort(key=lambda r:(r['month'] or '9999',r['contract']))
    connected={s['id'] for row in rows for s in row['sources']}
    catalog={k:v for k,v in catalog.items() if k in connected}
    now=dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))
    return dict(rows=rows,issues=sorted(set(issues)),asOf=now.date().isoformat(),
                latestMonth=max((r['month'] for r in rows if r['index'] is not None),default=None),
                count=sum(r['index'] is not None for r in rows),
                verified=sum(r['confirmed'] for r in rows),
                discrepancies=sum(r['discrepancy'] for r in rows)), catalog


def snapshot(refresh=False):
    """수치와 근거 파일 목록을 같은 시점에 갱신한다."""
    with _LOCK:
        if refresh or 'data' not in _CACHE or time.monotonic()-_CACHE['at']>=60:
            data,files=_build()
            _CACHE.update(data=data,files=files,at=time.monotonic())
        return _CACHE['data']


def source(id):
    """현재 화면의 해시와 같은 파일만 반환한다. 사용자 경로 입력은 받지 않는다."""
    if not isinstance(id,str) or not re.fullmatch('[0-9a-f]{64}',id):
        return None
    with _LOCK:
        if 'files' not in _CACHE:
            snapshot()
        path=_CACHE['files'].get(id)
        try:
            return path if path and _safe_file(path,_roots()) and _digest(path)==id else None
        except OSError:
            return None



def xlsx(contract='', month=''):
    """조회 조건에 맞춘 검산 자료. 원본을 쓰거나 외부 연결을 갱신하지 않는다."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.properties import PageSetupProperties
    from unicodedata import east_asian_width
    from math import ceil
    snap = snapshot(refresh=True)
    contract = str(contract or '').strip()
    code = _code(contract) or contract
    rows = [r for r in snap['rows'] if (not contract or code in (r['id'], r['contract'], r['code']))
            and (contract or r.get('month') or r.get('status') != '자료 없음')
            and (not month or r['month'] == month)]
    checked = [r for r in rows if r['confirmed']]
    lines = [f"자료 확인일 {snap['asOf']}", f"조회 {len(rows)}행", f"날인 확정 {len(checked)}건"]
    if checked:
        lines.extend([f"확정 수량 {display_amount(sum(Decimal(str(r['tons'])) for r in checked))} t",
                      f"물품대 {sum(r['amount'] for r in checked):,}원"])
    if snap['issues']:
        lines.append(f"자료 판독 유의 {len(snap['issues'])}건")
    workbook = Workbook()
    workbook.remove(workbook.active)

    def sheet(name, title, desc, heads, widths, table, left=(), numeric=(), strong=()):
        ws = workbook.create_sheet(name)
        ws.sheet_view.showGridLines = False
        ws.freeze_panes = 'C5'
        ws.sheet_properties.tabColor = ['245A81','007667','635292','8F5321'][len(workbook.worksheets)-1]
        ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
        ws.page_setup.orientation = 'landscape'
        ws.page_setup.paperSize = ws.PAPERSIZE_A3
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.print_title_rows = '1:4'
        ws.oddFooter.center.text = '&P / &N'
        last = get_column_letter(len(widths))
        for i, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = width

        def paint(cell, bg, color, bold=False, size=12, align='center', wrap=False):
            if isinstance(cell.value, str):
                cell.data_type = 's'
            cell.font = Font(name='맑은 고딕', size=size, bold=bold, color=color)
            cell.fill = PatternFill('solid', fgColor=bg)
            cell.alignment = Alignment(horizontal=align, vertical='center', wrap_text=wrap, indent=int(align!='center'))
            cell.border = Border(bottom=Side(style='thin',color='D2DFEA'))

        for i, txt in enumerate((title, '   ·   '.join(lines), desc), 1):
            ws.merge_cells(f'A{i}:{last}{i}')
            paint(ws.cell(i,1,txt),'1A3955' if i==1 else 'EAF3F8','FFFFFF' if i==1 else '1A3955',
                  i!=3, 17 if i==1 else 12, 'left', True)
            ws.row_dimensions[i].height = 35 if i==1 else 34
        for j, label in enumerate(heads,1):
            paint(ws.cell(4,j,label),'245A81' if j not in strong else '006659','FFFFFF',True,wrap=True)
        ws.row_dimensions[4].height = 37
        for i, values in enumerate(table,5):
            height = 26
            for j, value in enumerate(values,1):
                cell = ws.cell(i,j,value)
                bg = 'F2F7FA' if i % 2==0 else 'FFFFFF'
                color = {'날인 확정':'006659','확인 필요':'A52A2A','자료 없음':'66542A'}.get(
                    value,'005F52' if j in strong else '182F46')
                paint(cell,bg,color,j in strong or value=='확인 필요',12,
                      'right' if j in numeric else 'left' if j in left else 'center', j in left)
                if isinstance(value,(int,float)):
                    weight=(name,j) in {('월별 단가',10),('근거 원문',7)}
                    rate=name in ('월별 추이','검증 내역') or (name=='월별 단가' and 5<=j<=9)
                    cell.number_format = '#,##0.00' if weight or (rate and value!=int(value)) else '#,##0;[Red](#,##0);0'
                    cell.alignment=Alignment(horizontal='right',vertical='center',shrink_to_fit=True)
                if j in left and value:
                    length=sum(2 if east_asian_width(c) in ('W','F') else 1 for c in str(value))
                    height=max(height, min(400, 21*ceil(1.28*length/(widths[j-1]-3))+7))
            ws.row_dimensions[i].height = height
        ws.auto_filter.ref = f'A4:{last}{ws.max_row}'
        ws.print_area = f'A1:{last}{ws.max_row}'

    sheet('월별 단가','남동발전  |  계약별 월 적용단가 및 물품대',
          '단가 단위는 원/t입니다. 월 적용단가에 품질 조정액을 더해 최종 단가를 산출합니다. 물품대는 입금액과 구분하며 직인 날인 PDF 수치만 합산했습니다. 원본 지표는 근거 원문에서 확인하세요.',
          ['납품월','계약','공급사','가격 조건','낙찰단가','월 적용단가','낙찰 대비','품질 조정','최종 단가','납품량(t)','물품대(원)','부가세','날인 상태'],
          [14,13,22,14,15,17,14,14,16,15,23,12,15],
          [[r[k] for k in ('month','contract','company','pricing','base','index','delta','adjustment','settled','tons','amount','vat','status')] for r in rows],
          numeric=(5,6,7,8,9,10,11),strong=(6,9))
    checks = [[r[k] for k in ('month','contract','status','fixed','indexComponent','note','contractNote')] for r in rows]
    checks.extend([None,None,'판독 유의',None,None,issue,None] for issue in snap['issues'])
    sheet('검증 내역','남동발전  |  월별 지수분 역산과 원문 확인',
          '지수분은 월 적용단가에서 계약 가산액을 뺀 역산값입니다. 외부 지수 및 환율은 별도 확인 대상입니다. 엑셀과 차이가 있어도 날인된 인보이스가 우선합니다.',
          ['납품월','계약','날인 상태','가산액(원/t)','지수분(원/t)','인보이스 근거와 차이','계약 자료 확인 사항'],
          [14,13,15,17,17,66,60],checks,left=(6,7),numeric=(4,5),strong=(5,))
    refs = [[r['month'], r['contract'], '날인 인보이스' if src['id']==r['sealedId'] else src['kind'], src['name'], src['ref'],src['id'],
             *([r['tons'],r['amount'],r['advance'],r['payable']] if src['id']==r['sealedId'] else [None]*4)]
             for r in rows for src in r['sources']]
    sheet('근거 원문','남동발전  |  원본 파일과 근거 위치',
          '동일한 SHA-256의 파일은 한 번만 계산합니다. 실지급액은 인보이스 기재값이며 입금 확인 내역과 구분됩니다.',
          ['납품월','계약','문서 구분','원본 파일명','시트·셀 또는 문서 위치','SHA-256','수량(t)','물품대(원)','선금 정산(원)','실지급액(원)'],
          [14,13,20,48,38,35,14,20,20,20], refs, left=(4,5,6),numeric=(7,8,9,10))
    # 계약마다 적용 월이 다르다. 청구 내역이 없거나 단가가 충돌하면 선을 연결하지 않는다.
    months=sorted({r['month'] for r in rows if r.get('month')})
    keys=sorted({r['contract'] for r in checked})
    if len(months)>1 and keys:
        from openpyxl.chart import LineChart, Reference
        from openpyxl.chart.axis import ChartLines
        start,stop=[int(m[:4])*12+int(m[-2:])-1 for m in (months[0],months[-1])]
        if stop-start<=60:
            months=[f'{n//12:04}-{n%12+1:02}' for n in range(start,stop+1)]
        values={(r['month'],r['contract']):r['index'] for r in checked}
        labels=['납품월', *keys]
        widths=[16]+[max(16,round(110/len(keys)))]*len(keys)
        sheet('월별 추이','남동발전  |  품질 조정 전 계약별 적용 단가 (원/t)',
              '날인된 인보이스의 확정 단가만 표시합니다. 빈칸은 자료가 없거나 확인이 필요한 월입니다. 계약별 낙찰가 확인 사항은 검증 내역에 있습니다.',
              labels,widths,[[m]+[values.get((m,k)) for k in keys] for m in months],numeric=range(2,len(keys)+2))
        ws=workbook['월별 추이']
        graph=LineChart()
        graph.title='월 적용단가 (원/t) · 날인 인보이스 기준'
        graph.legend.position='b'
        graph.display_blanks='gap'
        graph.height=10.2
        graph.width=22.0
        graph.y_axis.numFmt='#,##0'
        graph.x_axis.tickLblPos='low'
        graph.y_axis.majorGridlines=ChartLines()
        last=len(months)+4
        graph.add_data(Reference(ws,min_col=2,max_col=len(labels),min_row=4,max_row=last),titles_from_data=True)
        graph.set_categories(Reference(ws,min_col=1,min_row=5,max_row=last))
        colors=['245A81','006C60','A34C2B','6C5097','AB3652','3673A9','577026']
        symbols=['circle','diamond','square','triangle','star','plus','x']
        for i, series in enumerate(graph.series):
            c=colors[i%len(colors)]
            series.graphicalProperties.line.solidFill=c
            series.graphicalProperties.line.width=23500
            series.smooth=False
            series.marker.symbol=symbols[i%len(symbols)]
            series.marker.size=7
            series.marker.graphicalProperties.solidFill=c
            series.marker.graphicalProperties.line.solidFill=c
        ws.add_chart(graph,f'A{last+2}')
        ws.print_area=f'A1:{get_column_letter(len(labels))}{last+23}'
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()

