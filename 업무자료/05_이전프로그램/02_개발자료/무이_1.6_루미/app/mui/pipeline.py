"""From uploaded files to forms: scope, vendor, applicant, generation, review, ZIP and 보관함."""
import collections
import re
import shutil
import tempfile
import time
from pathlib import Path

from . import cert as certmod
from . import classify, companies, history, linked, pack, parcel
from .collect import CollectCase
from .evidence import Doc
from .ledger import Ledger, write_review
from .store import KIND_LABEL, Store

APP = Path(__file__).resolve().parent.parent
ROOT = APP.parent


def default_store():
    return Store(ROOT / '보관함')


# ---------------------------------------------------------------- analysis
def load_docs(files, requested=None):
    """files: [(path, original name, relative path)]"""
    requested = requested or {}
    return [Doc(p, n, rel, requested.get(n, 'auto')) for p, n, rel in files]


def text_parcels(doc):
    cached = getattr(doc, '_text_parcels', None)
    if cached is not None:
        return cached
    out = []
    try:
        text = doc.search_text()
        out = parcel.find_all(text)
        if not out and (district := parcel.area(text)):
            out.append(district)
    except Exception:
        out = []
    doc._text_parcels = out
    return out


def pick_target(docs, given=None):
    if given:
        p = parcel.parse(given)
        if p:
            return p, '직접 선택'
    count = collections.Counter()
    sample = {}
    for d in docs:
        permit = d.group == 'permit'
        for w, ps in ((8 if permit else 3, d.parcels), (3 if permit else 1, text_parcels(d)[:6])):
            used = set()
            for p in ps:
                key = (p.sigun, p.gu, p.eup, p.key)
                if key in used:
                    continue
                used.add(key)
                count[key] += w
                if key not in sample or len(p.display()) > len(sample[key].display()):
                    sample[key] = p      # the most complete spelling of the same parcel
    if not count:
        return None, '파일에서 소재지를 찾지 못했습니다'
    key, _ = count.most_common(1)[0]
    return sample[key], '파일명·본문에서 가장 많이 나온 필지'


def decide_scope(docs, target):
    for d in docs:
        if not target:
            d.in_scope, d.scope = True, '소재지 미확인'
            continue
        names = parcel.filename_parcels(d.name) or d.parcels
        if names:
            if any(parcel.same(p, target) for p in names):
                d.in_scope, d.scope = True, '파일명 필지 일치'
            else:
                d.in_scope, d.scope = False, '다른 필지: ' + ', '.join(sorted({p.display() for p in names}))
            continue
        tp = text_parcels(d)
        if tp:
            if any(parcel.same(p, target) for p in tp):
                d.in_scope, d.scope = True, '본문 필지 일치'
            elif d.group in ('permit', 'design', 'weigh', 'baseline', 'photo'):
                d.in_scope, d.scope = False, '본문에 다른 필지만 있음: ' + ', '.join(sorted({p.display() for p in tp})[:3])
            else:
                d.in_scope, d.scope = True, '필지 표시 없음(이번 건 자료로 봄)'
            continue
        d.in_scope, d.scope = True, '필지 표시 없음(이번 건 자료로 봄)'


def detect_vendor(docs):
    count = collections.Counter()
    for d in docs:
        if not getattr(d, 'in_scope', True):
            continue
        for k in companies.find(d.name + ' ' + (d.relative or '')):
            count[k] += 3
        for k in companies.find((d.text or '')[:20000]):
            count[k] += 1
    for k, _ in count.most_common():
        if k != companies.FOREST:
            return k
    return None


def analyze(files, mode, vendor=None, applicant=None, target=None, batch='', sample=None, requested=None, store_root=None, docs=None):
    """docs: 같은 파일을 이미 읽어 둔 Doc 목록(다시 읽지 않게). 없으면 새로 읽는다."""
    docs = docs if docs is not None else load_docs(files, requested)
    notes = []
    selected = parcel.parse(target) if target else None
    if target and not selected:
        raise ValueError('입력한 주소에서 필지 또는 사업 일원을 찾지 못했습니다.')
    matched = None
    for d in docs:
        d.group, d.subtype = classify.classify(d.name, d.search_text(), d.requested)
        if mode == 'collect':
            if d.group == 'other' and d.suffix == '.pdf' and d.pages and d.needs_ocr(0):
                d.run_ocr([0])
            if d.group == 'photo' and not re.search(r'사진|반출|현장',d.name) and not d.ocr:
                d.run_ocr([0])
            d.group = classify.for_collection(d)
    if mode == 'collect':
        evidence = [d for d in docs if d.group in ('permit','design')]
        matched = history.resolve(evidence, vendor, selected, batch)
        if matched:
            for d in evidence:
                if d.requested not in classify.GROUPS:
                    d.group = 'design' if matched['roles'][d.sha256] == 'design' else 'permit'
    if matched:
        tgt, why = parcel.parse(matched['site']), '같은 근거 파일로 작성한 신청서의 소재지'
        notes.append('수집신청자료에서 일치한 작성본 · ' + matched['workbookName'])
    else:
        tgt, why = pick_target(docs, target)
        if not tgt:
            for d in docs:
                if d.group == 'permit' and d.suffix == '.pdf':
                    d.run_ocr()
            tgt, why = pick_target(docs, target)
    decide_scope(docs, tgt)
    for d in docs:
        if matched and d.sha256 in matched['roles'] and not d.in_scope and not parcel.filename_parcels(d.name):
            d.in_scope, d.scope = True, '같은 신청서의 근거 원본'
        if d.in_scope and mode == 'collect' and d.group in ('permit','design'):
            d.scope_target = tgt
    found = matched['vendor'] if matched else detect_vendor(docs)
    if not found and mode == 'collect' and tgt:
        ev = [d for d in docs if d.in_scope and d.group in ('permit', 'design')]
        rec, _why = linked.find(str(default_store().root if store_root is None else store_root), ev, tgt.key, None, batch=batch or '')
        if rec and rec.get('vendor'):
            found = rec['vendor']
            notes.append(f'파일명에 업체가 없어, 같은 허가 공문·기초자료(내용 해시 일치)로 작성된 보관 작성본의 업체 {companies.label(found)}로 판단했습니다.')
    v = vendor if vendor and vendor != 'auto' else found
    if vendor and vendor != 'auto' and found and found != vendor:
        notes.append(f'파일에서는 {companies.label(found)} 자료로 보이지만 선택한 업체 {companies.label(vendor)}로 작성합니다.')
    if mode == 'collect':
        app_default = '전주원목'      # 밍굴(2026-12-07): 수집신청 기본 신청인은 항상 전주원목, 현장 업체는 화면에서 고를 수 있음
    else:
        app_default = companies.FOREST
    ak = applicant if applicant and applicant != 'auto' else app_default
    smp = None
    if mode == 'cert':
        if sample:
            smp = next((s for s in certmod.sample_list() if s['id'] == sample or s['path'] == sample), None)
            if not smp and Path(str(sample)).is_file():
                smp = dict(id=Path(sample).stem, label='등록 원본 · ' + Path(sample).stem, path=str(sample))
        if not smp and v:
            smp = certmod.find_sample(v)
        if smp and not v:
            candidates = [k for k in companies.find(smp.get('label', '') + ' ' + Path(smp['path']).stem) if k != companies.FOREST]
            if len(candidates) == 1:
                v = candidates[0]
    return dict(docs=docs, target=tgt, targetWhy=why, vendor=v, vendorFound=found, applicant=ak, applicantDefault=app_default,
                mode=mode, batch=batch or '', sample=smp, notes=notes)


def preview(a):
    """JSON-friendly view of an analysis for the screen."""
    ak = a['applicant']
    c = companies.get(ak) or {}
    section = 'collect' if a['mode'] == 'collect' else 'cert'
    name = companies.value(ak, section, 'applicant' if section == 'collect' else 'certApplicant') or companies.value(ak, 'collect', 'applicant')
    groups = collections.OrderedDict((k, []) for k in classify.GROUPS)
    for d in a['docs']:
        groups[d.group].append(dict(d.info(), scope=d.scope, inScope=d.in_scope))
    return dict(
        mode=a['mode'], kindLabel=KIND_LABEL[a['mode']], site=a['target'].display() if a['target'] else None, targetWhy=a['targetWhy'],
        vendor=a['vendor'], vendorLabel=(companies.get(a['vendor']) or {}).get('label') if a['vendor'] else None,
        vendorFound=a['vendorFound'], applicant=ak, applicantLabel=c.get('label', ak), applicantName=name,
        applicantDefault=a['applicantDefault'], batch=a['batch'],
        sample=a['sample']['label'] if a['sample'] else None, notes=a['notes'],
        groups=[dict(id=k, label=classify.GROUPS[k], files=v) for k, v in groups.items()],
        fileCount=len(a['docs']), inScope=sum(1 for d in a['docs'] if d.in_scope))


# ---------------------------------------------------------------- generation
def case_stats(a, case, L):
    """통계표용 숫자: 수집은 면적·재적·톤, 증명은 허가톤·계근톤·공급처."""
    if a['mode'] == 'collect':
        st = dict(getattr(case, 'stats', {}) or {})
        st.setdefault('delegateCompany', L.get('delegateCompany'))
    else:
        g = L.get
        st = dict(approvalNo=g('approvalNo'), approvedTotalT=g('approvedTotal'),
                  weighTotalT=round(g('weighTotalKg') / 1000, 3) if g('weighTotalKg') else None, weighCount=g('weighCount'),
                  periodStart=g('periodStart'), periodEnd=g('periodEnd'), collector=g('collector'), supplier=g('supply.supplyCompany'),
                  applicantName=g('applicantName'))
    return {k: (v if isinstance(v, (int, float, str)) or v is None else str(v)) for k, v in st.items()}


def source_of(a, linked_info, counts, manual=False):
    """결과가 어디서 왔는지: 같은 현장의 검증된 기존 작성본 연결(재현)인지, 이번 서류에서 자동으로 읽었는지, 화면에서 직접 넣었는지."""
    if a['mode'] == 'collect' and manual:
        return dict(kind='auto', label='수량표 직접 입력',
                    detail='수량표와 수량은 화면에서 직접 넣은 값으로 계산했습니다. 나머지 칸은 이번에 넣은 공문·기초자료에서 읽었습니다.')
    if a['mode'] == 'collect' and linked_info:
        how = '이번에 넣은 작성본' if linked_info.get('uploaded') else '보관된 같은 현장 작성본(허가·기초자료 해시 일치)'
        return dict(kind='linked', label='기존 작성본 연결(재현)', detail=f"{how}: {linked_info.get('name', '')}")
    return dict(kind='auto', label='이번 서류에서 자동 읽기',
                detail='수량·조사 내용은 이번에 넣은 공문·기초자료에서 직접 읽었습니다. 기존 작성본은 쓰지 않았습니다.'
                if a['mode'] == 'collect' else '증명은 이번 차수에 넣은 원본만 읽습니다. 과거 신청자료는 쓰지 않습니다.')


def base_name(mode, site, batch):
    kind = '수집허가 신청' if mode == 'collect' else '증명신청'
    return f'미이용 산림바이오매스 {kind} - {site or "소재지 미확인"}' + (f' - {batch}' if batch else '')


def generate(a, store=None, out_dir=None, options=None, progress=None):
    store = store or default_store()
    say = progress or (lambda _t: None)
    options = dict(options or {}, batch=a['batch'])
    if not a['target']:
        raise ValueError('소재지(필지)를 정하지 못했습니다. 화면에서 소재지를 직접 입력하세요.')
    site = a['target'].display()
    out = Path(out_dir or tempfile.mkdtemp(prefix='mui-out-'))
    out.mkdir(parents=True, exist_ok=True)
    base = base_name(a['mode'], site, a['batch'])
    xlsx = out / (base + '.xlsx')
    review = out / (f'입력근거 검토표 - {site}' + ('' if not a['batch'] else f' - {a["batch"]}') + '.xlsx')
    zpath = out / (base + '.zip')
    L = Ledger()
    docs = a['docs']
    scoped = [d for d in docs if d.in_scope]
    basis = []
    linked_info = None
    checks = []
    if a['mode'] == 'collect':
        case = CollectCase(docs, options, str(store.root), a['target'], a['vendor'], a['applicant'], L)
        say('공문·기초자료 읽는 중')
        case.read()
        say('값 판단하는 중')
        case.decide()
        say('엑셀 양식에 쓰는 중')
        case.write(xlsx)
        rb = getattr(case, 'register_basis', None)
        if rb and rb[2] != '이번 첨부':
            basis.append((rb[0], rb[1]))
        checks = getattr(case, 'checks', [])
        linked_info = case.linked
        if case.linked:
            linked_info = dict(case.linked, reason=case.linked.get('reason', ''))
        template = Path(certmod.ROOT / '양식원본' / '수집' / '미이용산림바이오매스 수집신고 - AI 샘플2.xlsx').name
    else:
        if not a['sample']:
            raise ValueError('증명 양식(업체 샘플)을 고르거나 원본 파일을 등록하세요.')
        case = certmod.CertCase(docs, options, a['target'], a['vendor'], a['applicant'], a['sample']['path'], L)
        say('계근 자료·증빙 읽는 중')
        case.read()
        say('값 판단하는 중')
        case.decide()
        say('엑셀 양식에 쓰는 중')
        case.write(xlsx)
        for kind in ('register_log', 'register_saw'):
            b = getattr(case, 'basis_' + kind, None)
            if b and b[2] == '서식근거':
                basis.append((b[0], b[1]))
        checks = case.checks
        template = Path(a['sample']['path']).name
    counts = collections.Counter(f.status for f in L.facts.values())
    summary = collections.OrderedDict([
        ('업무', KIND_LABEL[a['mode']]), ('업체(현장)', (companies.get(a['vendor']) or {}).get('label', '미지정') if a['vendor'] else '미지정'),
        ('최종 신청인', (companies.get(a['applicant']) or {}).get('label', a['applicant'])),
        ('임산물 소재지', site), ('필지 판정', a['targetWhy']), ('차수', a['batch'] or '1차'), ('사용 양식', template),
        ('작성 시각', time.strftime('%Y-%m-%d %H:%M:%S')),
        ('연결 작성본', (linked_info or {}).get('name', '없음') if a['mode'] == 'collect' else '증명은 연결 작성본을 쓰지 않음'),
        ('항목 상태', ', '.join(f'{k} {v}' for k, v in sorted(counts.items()))),
        ('주의', '검토표는 제출용이 아닙니다. 빈 칸은 ‘확인 필요’ 시트에 적힌 원본을 보고 채우세요.'),
    ])
    blocking = list(getattr(case, 'blocking', []) or [])
    if blocking:
        summary['제출 전 꼭 고칠 것'] = ' / '.join(blocking)
    for n in a['notes']:
        L.note(n, '선택')
    files_info = [dict(d.info(), scope=d.scope) for d in docs]
    say('검토표·ZIP 만드는 중')
    write_review(review, summary, L, files_info, linked=linked_info if a['mode'] == 'collect' else None, checks=checks)
    pack.build(zpath, xlsx, review, scoped, basis)
    verify = pack.verify(zpath, xlsx, scoped)
    needs = [dict(label=f.label, status=f.status, need=f.need or f.note, cells=f.targets) for f in L.facts.values()
             if f.status in ('충돌', '미확인')]
    record = dict(vendor=(companies.get(a['vendor']) or {}).get('short', a['vendor']) if a['vendor'] else '업체 미지정',
                  vendorId=a['vendor'], site=site, kind=a['mode'], kindLabel=KIND_LABEL[a['mode']], batch=a['batch'] or '1차',
                  applicant=(companies.get(a['applicant']) or {}).get('label', a['applicant']), zipName=zpath.name, xlsxName=xlsx.name,
                  reviewName=review.name, counts=dict(counts), needs=needs, verify=verify,
                  attachments=[dict(name=d.name, sha256=d.sha256, size=d.size, group=d.group) for d in scoped],
                  excluded=[dict(name=d.name, scope=d.scope) for d in docs if not d.in_scope],
                  stats=case_stats(a, case, L), blocking=blocking,
                  source=source_of(a, linked_info, counts, manual=bool(getattr(case, 'manual', False))))
    say('보관함에 넣는 중')
    rec = store.save(record, dict(xlsx=xlsx, zip=zpath, review=review))
    # a collect case written from an uploaded workbook becomes linkable evidence for this exact case
    if a['mode'] == 'collect' and linked_info and linked_info.get('uploaded'):
        ev = [d for d in scoped if d.group in ('permit', 'design')]
        wbdoc = next((d for d in scoped if d.sha256 == linked_info['sha256']), None)
        if ev and wbdoc:
            dst = store.path_of(rec['id']) / '연결근거'
            dst.mkdir(exist_ok=True)
            wb_copy = dst / wbdoc.name
            shutil.copy2(wbdoc.path, wb_copy)
            linked.register(str(store.root), dict(
                site=site, parcelKey=list(a['target'].key), vendor=a['vendor'], mode='collect', batch=a['batch'] or '',
                evidenceHashes=sorted(d.sha256 for d in ev), evidenceNames=[d.name for d in ev],
                workbookPath=str(wb_copy), workbookName=wbdoc.name, workbookSha256=wbdoc.sha256, caseId=rec['id']))
    edit = case.review_data() if a['mode'] == 'collect' and hasattr(case, 'review_data') else None
    return dict(rec, xlsxPath=str(xlsx), zipPath=str(zpath), reviewPath=str(review), ledger=L, case=case, edit=edit)
