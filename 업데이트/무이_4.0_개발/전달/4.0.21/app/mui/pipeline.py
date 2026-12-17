"""수집허가 신청·증명신청의 작성, Excel·PDF 출력과 보관."""
import collections
from copy import copy
import datetime as dt
import re
import tempfile
from pathlib import Path

from . import cert as certmod
from . import classify, companies, pack, parcel
from .collect import CollectCase
from .evidence import Doc
from .ledger import Ledger
from .pack import ensure_pdf
from .store import KIND_LABEL, Store

APP = Path(__file__).resolve().parent.parent
ROOT = APP.parent


def default_store():
    return Store(ROOT / '보관함')


# ---------------------------------------------------------------- analysis
def load_docs(files, requested=None):
    """files: [(path, original name, relative path)]"""
    requested = requested or {}
    return [Doc(p, n, rel, requested.get(rel, requested.get(n, 'auto'))) for p, n, rel in files]


def _unique_docs(docs, notes):
    """목록은 원래 경로를 유지하고, 계산에는 읽을 수 있는 동일 내용 한 건만 넣는다."""
    by_hash = {}
    for doc in docs:
        by_hash.setdefault(doc.sha256, []).append(doc)
        doc.duplicate_of = ''
    primary = []
    names = collections.Counter(d.name.casefold() for d in docs)
    labels = {d.name.casefold() for d in docs}
    for copies in by_hash.values():
        chosen = min(copies, key=lambda d: (bool(d.error), d.requested not in classify.GROUPS,
                                             d.group == 'other'))
        # 여러 별지의 '1.xlsx'가 문서명으로 색인되는 판독기에서 서로 덮이지 않게 한다.
        # 접수 명세에는 실제 원본명과 경로, 근거에는 구별 가능한 사본 이름을 남긴다.
        if names[chosen.name.casefold()] > sum(d.name.casefold()==chosen.name.casefold() for d in copies):
            source = copy(chosen)
            number = len(primary) + 1
            while True:
                source.name = f'[{number}] {chosen.name}'
                if source.name.casefold() not in labels:
                    break
                number += 1
            labels.add(source.name.casefold())
            notes.append(f'동명 자료 구분 · {chosen.relative} → {source.name}')
            primary.append(source)
        else:
            primary.append(chosen)
        for doc in copies:
            if doc is not chosen:
                doc.duplicate_of = chosen.relative
                doc.scope = '동일 파일 · 1회 반영'
                notes.append(f'{doc.relative} · {chosen.relative}와 내용이 같아 한 번만 반영합니다.')
    return primary


def _attachment(d):
    return dict(name=d.name, relativePath=d.relative, sha256=d.sha256, size=d.size, group=d.group,
                duplicateOf=getattr(d, 'duplicate_of', ''), error=d.error)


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
        for w, ps in ((8 if permit else 3, text_parcels(d)), (1, d.parcels)):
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
    return sample[key], '공문과 본문의 필지 우선 · 파일명은 보조 근거'


def decide_scope(docs, target):
    """직접 넣은 한 묶음은 사용자가 이미 선별했다. 필지·차수는 제목의 단서로만 쓴다."""
    for d in docs:
        d.user_selected = True
        d.in_scope, d.scope = True, '직접 첨부'
        d.wrong_round = False


def _complete_upload_location(target, docs):
    """같은 첨부 안에서 읍면·리와 지번이 맞고 시군이 하나일 때만 시군을 보완한다.

    '산'의 생략은 행정구역을 읽을 때만 허용한다. 대표 지번·필지 수·시군이 적힌
    주소와 자동 원장 연결의 필지 식별자는 변경하지 않는다.
    """
    if target.sigun or not (target.ri and target.eup):
        return target
    def lots(site):
        return {v.removeprefix('산') for v in (site.lot, *site.extra_lots)}
    wanted = lots(target)
    possible = set()
    for doc in docs:
        if not getattr(doc, 'user_selected', False) or doc.group not in ('permit','baseline','design','weigh'):
            continue
        for site in [*doc.parcels, *text_parcels(doc)]:
            if (site.sigun and site.ri==target.ri and site.eup==target.eup and wanted.intersection(lots(site))
                    and not (site.province and target.province and parcel.full_address(site.province)!=parcel.full_address(target.province))):
                possible.add(site.sigun)
    if len(possible) == 1:
        target = copy(target)
        target.sigun = possible.pop()
    return target


def detect_vendor(docs):
    count = collections.Counter()
    for d in docs:
        if not getattr(d, 'in_scope', True):
            continue
        for k in companies.find(d.name + ' ' + (d.relative or '')):
            count[k] += 1
        for k in companies.find(d.search_text()):
            count[k] += 3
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
    decide_scope(docs, selected)
    from . import registration343
    for d in docs:
        d.group, d.subtype = classify.prepare(d, mode)
        if d.requested not in classify.GROUPS:
            d.group,d.subtype=registration343.classify(d,d.group,d.subtype)
        if getattr(d, 'error', ''):
            notes.append(f'{d.relative} · {d.error}')
        if (mode == 'collect' and d.requested not in classify.GROUPS and d.sheets
                and ('신청서' in d.sheets or '수집허가신청서_앞' in d.sheets)
                and ('집계표' in d.sheets or '벌채예정수량조사서' in d.sheets)):
            d.group, d.subtype = 'baseline', ''

    inputs = docs
    docs = _unique_docs(inputs, notes)
    from . import field_search341
    from . import independent343
    docs,review=independent343.partition(docs,mode)
    if review:
        notes.append(f'기존 작성본 {len(review)}개는 계산에서 제외했습니다. 새 서류가 완성된 뒤 같은 현장의 엑셀과 비교합니다.')
    field_search341.assist(docs,mode,notes)
    for d in docs:
        if d.group=='other' and not d.error and not d.subtype and not any(d.name in n for n in notes):
            notes.append(f'{d.relative} · 문서 종류 확인 필요. 기타자료에 남겼습니다.')
    classified={d.sha256:(d.group,d.subtype) for d in docs+review}
    excluded={d.sha256:d.scope for d in review}
    for orig in inputs:
        orig.group,orig.subtype=classified[orig.sha256]
        if orig.sha256 in excluded:
            orig.in_scope=False
            orig.scope=excluded[orig.sha256]
    primary_sites = {}
    if mode == 'collect':
        from . import forest_tables
        batch = ''
        for d in docs:
            if d.group=='design' and d.sheets and hasattr(forest_tables,'thinning_site'):
                site=parcel.parse(forest_tables.thinning_site(d.sheets) or '')
                if site:
                    primary_sites[d.sha256]=site
    from . import field343
    agreed = field343.forest_site(docs,text_parcels,notes) if mode=='collect' and not selected else None
    body_target = None
    if mode=='collect' and not selected:
        from .recover346 import body_site
        body_target = body_site(docs)
    if body_target:
        tgt,why = body_target,'산림 소재지와 신고내역 본문 대조'
    elif selected:
        tgt, why = selected, '직접 선택'
    elif agreed:
        tgt, why = agreed, '현장 본문과 파일명의 필지 일치'
    elif primary_sites and len({p.display() for p in primary_sites.values()})==1 and not selected:
        tgt, why=next(iter(primary_sites.values())), '기초 시트의 군·면·리와 지번'
    else:
        tgt, why = pick_target(docs, target)
        if not tgt:
            for d in docs:
                if d.group == 'permit' and d.suffix == '.pdf':
                    d.run_ocr()
            tgt, why = pick_target(docs, target)
    if mode == 'cert':
        batch = certmod.cert_scope(docs, batch, tgt)
    # 우선순위는 직접 지정한 필지 수, 공문 본문, 같은 현장 첨부파일, 기존 신청서다.
    if tgt:
        permits = [d for d in docs if d.in_scope and d.group == 'permit']
        evidence = [p for d in permits for p in text_parcels(d)]
        evidence += [p for d in docs if d.in_scope and d.group in ('permit', 'design', 'baseline', 'weigh')
                     for p in parcel.filename_parcels(d.name)]
        evidence.extend(primary_sites[d.sha256] for d in docs if d.in_scope and d.sha256 in primary_sites)
        # 숫자 파일명만 있는 경우에도 첨부 경로의 해당 현장 폴더명을 활용한다.
        for d in docs:
            if d.in_scope:
                parent = Path(str(getattr(d, 'relative', '')).replace('\\', '/')).parent.name
                if parent:
                    evidence.extend(parcel.filename_parcels(parent))
        # 동일 주소의 과거 작성본을 자동으로 찾은 경우에도 새 공문의 명시 값을 먼저 쓴다.
        if selected and selected.key == tgt.key and parcel.same(selected, tgt):
            tgt = parcel.with_evidence(selected, *evidence, tgt)
        else:
            source = next((p for p in evidence if p and p.key == tgt.key and parcel.same(p, tgt)
                           and p.other_count and p.extra_lots == tgt.extra_lots), None)
            tgt = parcel.with_evidence(source or tgt, tgt, *evidence)
        tgt = _complete_upload_location(tgt, docs)
        for d in docs:
            if d.in_scope and mode == 'collect' and d.group in ('permit', 'design'):
                d.scope_target = tgt
        if any(p and p.other_count and p.other_count != tgt.other_count and p.key == tgt.key and parcel.same(p, tgt)
               for p in evidence):
            notes.append('같은 지번의 추가 필지 수가 다릅니다. 원본과 대조하세요. 현재 소재지 ' + parcel.site_address(tgt))
    found = detect_vendor(docs)
    v = vendor if vendor and vendor != 'auto' else found
    if vendor and vendor != 'auto' and found and found != vendor:
        notes.append(f'파일에서는 {companies.label(found)} 자료로 보이지만 선택한 업체 {companies.label(vendor)}로 작성합니다.')
    if mode == 'collect':
        app_default = v if v and companies.value(v,'collect','applicant') else '전주원목'
    else:
        app_default = companies.FOREST
    ak = applicant if applicant and applicant != 'auto' else app_default
    if mode == 'collect':
        v = ak
    smp = None
    if mode == 'cert':
        if sample:
            smp = next((s for s in certmod.sample_list() if s['id'] == sample or s['path'] == sample), None)
            if not smp and Path(str(sample)).is_file():
                smp = dict(id=Path(sample).stem, label='등록 원본 · ' + Path(sample).stem, path=str(sample))
        if not smp and v:
            smp = certmod.find_sample(v)
        if not smp and not sample:
            # 4.0.21: 업체 양식이 없으면 공통 양식으로 만든다. 계약 당사자·직인은 허가증의 수집자로만 채운다(contract344).
            smp = certmod.find_sample('전주원목') or next(iter(certmod.sample_list()), None)
            if smp:
                notes.append('이 업체의 증명 양식이 없어 공통 양식으로 작성했습니다. 계약서의 수집자 이름·사업자번호·주소와 도장을 확인하세요.')
        if smp:
            registered = smp['label'].startswith('등록 원본 · ')
            if registered:
                # 사용자 파일명은 업체명이 아니다. 기존 양식의 지문과 계약서 명의 순으로 확인한다.
                from .cert_templates import CONVERTED, digest
                from .xlsxbook import Book
                src = Path(smp['path'])
                token = digest(src)
                based_on = next((certmod.sample_vendor(Path(name).stem)
                                 for h, (name, hx) in CONVERTED.items() if token in (h, hx)), None)
                if not based_on:
                    template = Book(src)
                    if template.has_sheet('2.공급계약서'):
                        contract = template['2.공급계약서']
                        parties = [x for cell in ('F35','F43') for x in
                                   companies.find(str(contract.read(cell)[0] or '')) if x!=companies.FOREST]
                        if len(set(parties)) == 1:
                            based_on = parties[0]
                if not v and not based_on:
                    matches = [key for key in companies.find(src.stem) if key != companies.FOREST]
                    if len(matches)==1:
                        based_on=matches[0]
                        notes.append('등록 양식 파일명에서 현장 업체를 찾았습니다. 계약서의 업체명과 직인을 확인하세요.')
                    else:
                        notes.append('업체를 특정하지 못한 등록 양식입니다. 계약서의 당사자와 직인을 확인하세요.')
            else:
                based_on = certmod.sample_vendor(smp['label'])
            # 직접 고른 양식의 계약 주체를 우선한다. 파일명에 나온 업체는 참고 자료다.
            if based_on:
                v = based_on
    return dict(sourceMatched=False, docs=docs, comparisonDocs=review, inputs=inputs, target=tgt, targetWhy=why, vendor=v, vendorFound=found, applicant=ak, applicantDefault=app_default,
                mode=mode, batch=batch or '', sample=smp, notes=notes, prior=None)


def can_reuse(a):
    return False


def preview(a):
    """JSON-friendly view of an analysis for the screen."""
    from . import contract344
    ak = a['applicant']
    c = companies.get(ak) or {}
    section = 'collect' if a['mode'] == 'collect' else 'cert'
    name = companies.value(ak, section, 'applicant' if section == 'collect' else 'certApplicant') or companies.value(ak, 'collect', 'applicant')
    groups = collections.OrderedDict((k, []) for k in classify.GROUPS)
    inputs = a.get('inputs', a['docs'])
    for d in inputs:
        entry = dict(d.info(), scope=d.scope, inScope=d.in_scope, duplicateOf=getattr(d, 'duplicate_of', ''))
        if a['mode'] == 'cert' and d.group == 'photo' and d.in_scope and not entry['duplicateOf']:
            from .photo_preview import describe
            entry['photo'] = describe(d)
        groups[d.group].append(entry)
    return dict(
        mode=a['mode'], kindLabel=KIND_LABEL[a['mode']], site=parcel.site_address(a['target']) if a['target'] else None, targetWhy=a['targetWhy'],
        vendor=a['vendor'], vendorLabel=(companies.get(a['vendor']) or {}).get('label') if a['vendor'] else None,
        vendorFound=a['vendorFound'], applicant=ak, applicantLabel=c.get('label', ak), applicantName=name,
        applicantDefault=a['applicantDefault'], batch=a['batch'],
        sample=a['sample']['label'] if a['sample'] else None, notes=a['notes'],
        groups=[dict(id=k, label=classify.GROUPS[k], files=v) for k, v in groups.items()],
        prior=None,
        collectorLabel=contract344.preview(a['docs']) if a['mode']=='cert' else '',
        comparisonCount=len(a.get('comparisonDocs') or []),
        fileCount=len(inputs), uniqueCount=len(a['docs']), inScope=sum(1 for d in inputs if d.in_scope))


# ---------------------------------------------------------------- generation
def case_stats(a, case, L):
    """통계표용 숫자: 수집은 면적·재적·톤, 증명은 허가톤·계근톤·공급처."""
    if a['mode'] == 'collect':
        st = dict(getattr(case, 'stats', {}) or {})
        st.setdefault('delegateCompany', L.get('delegateCompany'))
    else:
        g = L.get
        total = g('approvedTotal')
        confirmed = total is not None and L.facts['approvedTotal'].status == '확인'
        st = dict(approvalNo=g('approvalNo'), approvalDate=g('approvalDate'), permitNo=g('permitNo'), permitDate=g('permitDate'), approvedTotalT=total if confirmed else None,
                  referenceTotalT=total if not confirmed else None,
                  referenceTotalSource=L.facts['approvedTotal'].label if total is not None and not confirmed else None,
                  weighTotalT=round(g('weighTotalKg') / 1000, 3) if g('weighTotalKg') is not None else None, weighCount=g('weighCount'),
                  periodStart=g('periodStart'), periodEnd=g('periodEnd'), collector=g('collector'), supplier=g('supply.supplyCompany'),
                  applicantName=g('applicantName'), plannedConiferT=g('plannedConifer'),
                  plannedBroadleafT=g('plannedBroadleaf'), plannedSplitTotalT=g('plannedSplitTotal'),
                  permitSplitDeltaT=g('permitSplitDelta'), speciesText=g('speciesText'), workType=g('workType'), purpose=g('purpose'))
    for k in ('fellingCount','fellingVolume','logVolume','certDistributor','latestPermitNo','latestPermitDate','collectorName'):
        st.setdefault(k,L.get(k))
    st.setdefault('collectAreaM2', L.get('collectAreaM2'))
    st.setdefault('permitNo', L.get('permitNo'))
    st.setdefault('permitDate', L.get('permitDate'))
    if L.get('fellingAreaHa') is not None:
        st.setdefault('fellingAreaM2',round(L.get('fellingAreaHa')*10000,4))
    return {k: (v if isinstance(v, (int, float, str)) or v is None else str(v)) for k, v in st.items()}


def source_of(a, linked_info, counts, manual=False):
    """결과가 어디서 왔는지: 같은 현장의 검증된 기존 작성본 연결(재현)인지, 이번 서류에서 자동으로 읽었는지, 화면에서 직접 넣었는지."""
    if a['mode'] == 'collect' and manual:
        return dict(kind='auto', label='수량표 직접 입력',
                    detail='수량표와 수량은 화면에서 직접 넣은 값으로 계산했습니다. 나머지 칸은 이번에 넣은 공문·기초자료에서 읽었습니다.')
    if a['mode'] == 'collect' and linked_info:
        how = '이번에 넣은 작성본' if linked_info.get('uploaded') else '보관된 같은 현장 작성본(허가·기초자료 해시 일치)'
        return dict(kind='linked', label='새 신청 · 기존 수량 자료 연결', detail=f"{how}: {linked_info.get('name', '')}")
    return dict(kind='auto', label='이번 서류에서 자동 읽기',
                detail='수량·조사 내용은 이번에 넣은 공문·기초자료에서 직접 읽었습니다. 기존 작성본은 쓰지 않았습니다.'
                if a['mode'] == 'collect' else '이번 수집서류와 계량 원본을 사용했습니다. 이전 증명신청서의 값과 전표는 제외했습니다.')


def base_name(mode, site, batch):
    kind = '수집허가 신청' if mode == 'collect' else '증명신청'
    # 접수일과 차수는 보관 기록에서 관리한다. 사용자에게 내려가는 파일명은 주소로 끝낸다.
    if mode == 'cert' and batch:
        kind += ' ' + batch
    raw = f'미이용 산림바이오매스 {kind} - {site or "소재지 미확인"}'
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]+', ' ', raw).rstrip(' .')


def generate(a, store=None, out_dir=None, options=None, progress=None, lookup_root=None):
    store = store or default_store()
    say = progress or (lambda _t: None)
    options = dict(options or {}, batch=a['batch'])
    if not a['docs'] and a.get('comparisonDocs'):
        raise ValueError('기존 작성본만 있습니다. 수집신청은 공문·기초자료, 증명신청은 수집서류·계량 원본을 함께 넣어 주세요.')
    if not a['target']:
        raise ValueError('소재지(필지)를 정하지 못했습니다. 화면에서 소재지를 직접 입력하세요.')
    site = parcel.site_address(a['target'], options.get('siteStyle', 'province'))
    out = Path(out_dir or tempfile.mkdtemp(prefix='mui-out-'))
    out.mkdir(parents=True, exist_ok=True)
    try:
        receipt = (dt.date.fromisoformat(options['receiptDate']) if options.get('receiptDate')
                   else dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date())
    except (ValueError, TypeError) as exc:
        raise ValueError('접수일을 연·월·일 형식으로 선택하세요.') from exc
    options['receiptDate'] = receipt.isoformat()
    options.update(useOriginal=False, preserveOriginalDates=False,allowSeed=False,reusePrior344=False)
    L = Ledger()
    docs = a['docs']
    scoped = [d for d in docs if d.in_scope]
    linked_info = None
    checks = []
    if a['mode'] == 'collect':
        case = CollectCase(docs, options, str(lookup_root or store.root), a['target'], a['vendor'], a['applicant'], L)
        case.review40 = list(a.get('comparisonDocs') or [])      # 4.0: 함께 넣은 작성자료는 빈칸 채움에만 쓴다
        say('공문·기초자료 읽는 중')
        case.read()
        say('값 판단하는 중')
        case.decide()
        say('엑셀 양식에 쓰는 중')
        site = case.site_cell() or site
        xlsx = out / (base_name(a['mode'], site, a['batch']) + '.xlsx')
        from .templates333 import collect_template
        chosen = collect_template()
        vendor_form = options.get('template405')
        if vendor_form:
            # 4.0.5: 자동 폴더의 업체 양식 폴더에 넣은 XLSX(업체별 자동화 양식). 표준 양식 검사를 통과할 때만 쓴다.
            from . import templates333
            path = Path(vendor_form)
            problem = templates333._check(path, templates333.revision(path)) if path.is_file() else '파일 없음'
            if problem:
                L.note(f'업체 양식 {path.name}은 표준 수집 양식과 달라({problem}) 공통 양식으로 작성했습니다.', '양식')
            else:
                chosen = path
                L.note(f'업체 양식 폴더의 {path.name}로 작성했습니다.', '양식')
        case.write(xlsx, template=chosen)
        checks = getattr(case, 'checks', [])
        linked_info = case.linked
        if case.linked:
            linked_info = dict(case.linked, reason=case.linked.get('reason', ''))
        template = Path(chosen).name
    else:
        if not a['sample']:
            raise ValueError('증명 양식(업체 샘플)을 고르거나 원본 파일을 등록하세요.')
        case = certmod.CertCase(docs, options, a['target'], a['vendor'], a['applicant'], a['sample']['path'], L)
        case.explicit_site = a.get('targetWhy')=='직접 선택'
        case.review40 = list(a.get('comparisonDocs') or [])      # 4.0.21: 기존 증명 작성본은 원본 비교로만 쓴다
        case.store_root = Path(lookup_root or store.root)
        say('계근 자료·증빙 읽는 중')
        case.read()
        say('값 판단하는 중')
        case.decide()
        say('엑셀 양식에 쓰는 중')
        site = case.site_text() or site
        xlsx = out / (base_name(a['mode'], site, a['batch']) + '.xlsx')
        case.write(xlsx)
        checks = case.checks
        template = Path(a['sample']['path']).name
    counts = collections.Counter(f.status for f in L.facts.values())
    blocking = list(getattr(case, 'blocking', []) or [])
    for n in a['notes']:
        L.note(n, '선택')
    verify = {'template': template,'independent':True}
    if getattr(case, 'prior416', None):
        verify['prior416'] = case.prior416          # 4.0.16: 원본 비교로 고친 칸
    if getattr(case, 'kept421', None):
        verify['kept421'] = case.kept421            # 4.0.21: 기존 값과 다르지만 이번 공문 값을 둔 칸
    if a.get('comparisonDocs'):
        from . import independent343
        say('작성 완료 · 기존 엑셀과 별도 비교 중')
        verify['comparison']=independent343.compare(a['mode'],site,case_stats(a,case,L),a['comparisonDocs'],xlsx)
    verify['stampChecks']=[dict(label=f.label, status=('확인 필요' if f.value is None
        or f.status in ('충돌','미확인') else '업체 도장 폴더' if any(str(s.loc or '').startswith('업체 도장 폴더') for s in f.sources)
        else f.status)) for k,f in L.facts.items()
        if (k.startswith('seal.') or '직인' in f.label or '도장' in f.label)
        and not (k=='seal.contract' and any(name.startswith('seal.contract.') for name in L.facts))]
    if a['mode'] == 'cert':
        verify['weighSummary'] = getattr(case, 'weigh_summary', {})
    if hasattr(case, 'media_counts'):
        verify['mediaCounts'] = case.media_counts
        if getattr(case,'photo_stages',None):
            verify['photoStages'] = case.photo_stages
    if a['mode'] == 'collect':
        verify['supportingSheetsStyled'] = True
        verify['summaryHighlights'] = case.summary_highlights
        from . import recover346
        verify['surveys346']=recover346.evidence_rows(case)
    needs = [dict(label=f.label, status=f.status, need=f.need or f.note, cells=f.targets) for f in L.facts.values()
             if f.status in ('충돌', '미확인')]
    record = dict(vendor=(companies.get(a['vendor']) or {}).get('short', a['vendor']) if a['vendor'] else '업체 미지정',
                  vendorId=a['vendor'], site=site, kind=a['mode'], kindLabel=KIND_LABEL[a['mode']], batch=a['batch'],
                  applicant=(companies.get(a['applicant']) or {}).get('label', a['applicant']),
                  counts=dict(counts), needs=needs, verify=verify,
                  attachments=[_attachment(d) for d in a.get('inputs', docs) if d.in_scope],
                  excluded=[dict(name=d.name, scope=d.scope) for d in docs+a.get('comparisonDocs',[]) if not d.in_scope],
                  stats=dict(case_stats(a, case, L), receiptDate=receipt.isoformat()),
                   receiptDate=receipt.isoformat(), blocking=blocking,
                  source=source_of(a, linked_info, counts, manual=bool(getattr(case, 'manual', False))))
    if getattr(case, 'pending_quantity', None):
        reason=next(iter(case.pending_quantity.values()))[1]
        record['source'] = dict(kind='auto', label='수량 확인 필요', detail=reason)
    elif a['mode']=='cert':
        record['source']['detail']='이번 수집서류와 계량 원본을 사용했습니다. 기존 증명신청서의 값과 전표는 포함하지 않았습니다.'
    rec = pack.save(store, record, xlsx, L, checks, say)
    edit = case.review_data() if a['mode'] == 'collect' and hasattr(case, 'review_data') else None
    return dict(rec, ledger=L, case=case, edit=edit)
