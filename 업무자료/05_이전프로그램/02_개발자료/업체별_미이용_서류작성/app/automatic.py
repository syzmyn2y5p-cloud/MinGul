"""Create editable originals straight from source evidence; no form input from the operator."""
from datetime import date
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
import re

from extract import (CERTAPP, COLLECT, CONTRACT, DESIGN, HARVEST, SURVEY,
                     TAX, WEIGH, batch_tags, doc_role, parcel_anchor)
from outputs import export
from project import ACTUAL_KEYS, FIELDS, TEMPLATE_DIR, TEMPLATES, normalized, val
import vendors
import forest_profile
import front13
from addresses13 import display_site
import attachment_pack


# This is the supplied, sanitized 8-sheet master. Its editable name/number/signature
# cells are empty. Its business-neutral layout is used without assigning a vendor.
NEUTRAL_CERT_ID = 'cert-3'
NEUTRAL_CERT_HASH = 'b7e322863ba2f9a398ad615a0080e103f3d7113e1d0d73f7d5e12ed1e4c23512'
FIELD_BY_KEY = {f['key']:f for f in FIELDS}


def file_batches(item):
    """None represents a listed range. An empty set is a file with no batch mark."""
    path=Path(str(item.get('localReference') or item.get('relativePath') or item['name']).replace('\\','/'))
    result=set()
    for part in (path.stem,*path.parts[:-1]):
        if re.search(r'(?:^|[^\d])\d+\s*[-~·,ㆍ]\s*\d+\s*차',part):
            return None
        result.update(batch_tags(part))
    return result


def infer_batch(job):
    """Use a unique explicit batch and keep unlabelled repeated weighings in scope."""
    batches=set()
    weight_marks=[]
    current=any(item.get('category')!='baseline' and doc_role(item['name'],'') in (WEIGH,CERTAPP)
                for item in job.files)
    for item in job.files:
        if current and item.get('category')=='baseline':continue
        if item.get('container') or re.search(r'샘플|견본|작성예시|작성예제',item['name']):
            continue
        kind=doc_role(item['name'],'')
        if kind not in (WEIGH,CERTAPP):
            continue
        marks=file_batches(item)
        if marks is None:return ''
        batches.update(marks)
        if kind==WEIGH:weight_marks.append(marks)
    if len(weight_marks)>1 and any(not marks for marks in weight_marks):
        return ''
    return str(next(iter(batches))) if len(batches)==1 else ''


def same_source_runs(names,rows):
    # Only verified duplicates from merge_runs can form the links. A shared day,
    # similar name or the same truck on a second trip is insufficient.
    connected={next(iter(names))}
    groups=[{entry['file'] for entry in row.get('sourceRows',[])} for row in rows]
    for _ in range(len(names)):
        before=len(connected)
        for group in groups:
            if connected & group:connected.update(group)
        if len(connected)==before:break
    return names<=connected


def verified_application(job,rows):
    if not rows:return False
    dates=[str(row['date']) for row in rows]
    total=sum(Decimal(str(row['netKg'])) for row in rows)/1000
    apps=[item for item in job.scopes if item['kind']==CERTAPP]
    sites={parcel_anchor(str(row.get('site') or '')) for row in rows}
    if len(sites)!=1 or '' in sites:return False
    periods={(a.get('from'),a.get('to'),a.get('tonnes')) for a in apps if a.get('tonnes') and set(a.get('sites',[]))==sites}
    if len(periods)!=1:return False
    start,end,weight=next(iter(periods))
    try:return start==min(dates) and end==max(dates) and Decimal(str(weight))==total
    except InvalidOperation:return False

def corroborated_batch(job):
    rows=job.detail.get('weighRows',[])
    if not verified_application(job,rows):return ''
    names={s['name'] for s in job.scopes if s['kind']==CERTAPP and s.get('from') and s.get('to') and s.get('tonnes')}
    numbers=set()
    for f in job.files:
        if f['name'] in names and not f.get('referenceReason') and not f.get('attachmentHold'):
            marks=file_batches(f)
            if marks is None:return ''
            numbers.update(marks)
    return str(next(iter(numbers))) if len(numbers)==1 else ''


def uncertain_batch(job):
    # A generic filename may only be identified as a scale sheet after the
    # reader opens it. Keep such a newly discovered, differently marked batch
    # in the ambiguity check even if the initial filename-based scan skipped it.
    relevant=[f for f in job.files if f['kind'] in (WEIGH,CERTAPP) and
              (not f.get('referenceReason') or (f.get('category')!='baseline' and f['referenceReason'].startswith('다른 차수의 ')))]
    marks=[file_batches(f) for f in relevant]
    if any(m is None for m in marks) or len(set().union(*marks))>1:return True
    weights=[f for f in relevant if f['kind']==WEIGH]
    if len(weights)<2:return False
    if all(file_batches(f) for f in weights):return False
    rows=job.detail.get('weighRows',[])
    return not (same_source_runs({f['name'] for f in weights},rows) or verified_application(job,rows))


def choose_mode(job, requested):
    if requested in ('collect','cert','both'):
        return requested
    if requested!='auto':
        raise ValueError('지원하지 않는 출력 유형입니다.')
    kinds={f['kind'] for f in job.files if not f.get('container') and not f.get('referenceReason')}
    explicit_collect=bool(kinds & {COLLECT,SURVEY,DESIGN}) or bool(job.detail.get('plots') or job.detail.get('surveySpeciesRows'))
    explicit_cert=bool(kinds & {WEIGH,CERTAPP,TAX,'반출 전 사진','반출 후 사진'})
    if explicit_collect and explicit_cert:return 'both'
    if explicit_cert:return 'cert'
    if explicit_collect or kinds & {HARVEST,DESIGN}:return 'collect'
    # A permit or supply contract alone can support either job. A signed old
    # certificate is reference evidence only. No template selection is mandatory.
    return 'both'


def usable(key, value):
    if not val(value):
        return False
    if isinstance(value,bool) or not isinstance(value,(int,float,str)):
        return False
    definition=FIELD_BY_KEY[key]
    if definition['type']=='select':
        return value in definition.get('options',[])
    if definition['type']=='date':
        try:date.fromisoformat(str(value))
        except ValueError:return False
    if definition['type']=='number':
        try:
            number=Decimal(str(value).replace(',',''))
            return (number.is_finite() and 0<=number<=Decimal('1E15')
                    and (key!='treeCount' or number==number.to_integral_value()))
        except InvalidOperation:
            return False
    return True


def confirmed_value(key,info):
    if info.get('conflict'):
        return None
    if not info.get('needsReview'):
        return info.get('value')
    # A weaker source is acceptable corroboration only if one checked original
    # independently establishes the exact same value and every candidate agrees.
    candidates=info.get('choices',[])
    numbers={normalized(key,c['value']) for c in candidates}
    if len(numbers)!=1:
        return None
    return next((c['value'] for c in candidates if not c.get('review') and not c.get('ocr')),None)

def stored_sum_agrees(job,keys):
    """Compare the three underlying Excel values from the same item, sheet and row."""
    sources={}
    for key in keys:
        for c in job.fields.get(key,{}).get('choices',[]):
            if c.get('ocr') or c.get('review') or not c.get('sourceNumeric'):continue
            src=(c['id'],*c['rowRef'])
            try:raw=Decimal(c['sourceNumeric'].replace(',',''))
            except InvalidOperation:continue
            sources.setdefault(src,{})[key]=raw
    complete=[row for row in sources.values() if all(k in row for k in keys)]
    return bool(complete) and all(abs(row[keys[0]]+row[keys[1]]-row[keys[2]])<=Decimal('0.000000001') for row in complete)


def contract_values(job,values):
    active={f['id']:f for f in job.files if not f.get('referenceReason') and not f.get('attachmentHold')}
    result={}
    for key,value in values.items():
        for choice in job.fields.get(key,{}).get('choices',[]):
            source=active.get(choice.get('id'))
            if not source or choice.get('ocr') or choice.get('review'):
                continue
            contract=source.get('kind')==CONTRACT
            embedded=source.get('kind')==CERTAPP and '공급계약서' in str(choice.get('loc','')).split('!')[0]
            if (contract or embedded) and normalized(key,value)==normalized(key,choice['value']):
                result[key]=value
                break
    return result


def single_weigh_site(job):
    """CAS 소재지 is the raw-material site, whereas 납품업체 is not the certificate applicant."""
    rows=job.detail.get('weighRows',[])
    if not rows or any(not str(r.get('site') or '').strip() for r in rows):
        return ''
    sites={' '.join(str(r['site']).split()) for r in rows}
    if len(sites)!=1:
        return ''
    site=next(iter(sites))
    if parcel_anchor(site) or re.search(r'[가-힣]+(?:시|군|구)\s+.+(?:읍|면|리|동)(?:\s|$)',site):
        return site
    return ''

def vendor_context(job, options, values):
    available=vendors.list_vendors(getattr(job,'output_root',None),job.files)
    def lookup(name):
        return next((v for v in available if vendors.normal(name) in {vendors.normal(label) for label in [v['id'],v['label'],*v.get('aliases',[])]}),None)
    requested=options.get('vendor','')
    explicit=lookup(requested) if requested and requested!='auto' else None
    if requested and requested!='auto' and explicit is None:
        raise ValueError('선택한 업체를 목록에서 찾지 못했습니다.')
    evidenced=set()
    from_folder=set()
    for source in job.files:
        if source.get('referenceReason') or source.get('attachmentHold') or source.get('container'):continue
        for name in source.get('weighSuppliers',[]):
            vendor=lookup(name)
            if vendor:evidenced.add(vendor['id'])
        for part in Path(source.get('relativePath') or source['name']).parts[:-1]:
            vendor=lookup(part)
            if vendor:from_folder.add(vendor['id'])
    for key in ('collectorCompany',):
        vendor=lookup(str(values.get(key) or ''))
        if vendor:evidenced.add(vendor['id'])
    linked={f['linkedVendor'] for f in getattr(job,'calculation_sources',[]) if f.get('linkedVendor') and not f.get('referenceReason')}
    possible=evidenced or from_folder or linked
    if not possible and job.suggested:
        possible={v['id'] for v in available
                  if v.get('certDedicated') and v.get('certTemplate')==job.suggested}
    if explicit:
        return explicit,bool(possible and possible!={explicit['id']}),True
    return (lookup(next(iter(possible))) if len(possible)==1 else None),len(possible)>1,False

def selected_template(kind,options,vendor):
    override=options.get(kind+'Template') or 'auto'
    default='sample2' if kind=='collect' else ((vendor or {}).get('certTemplate') or 'cert-common')
    key=default if override=='auto' else override
    generic=kind=='cert' and key=='cert-common'
    master_key=NEUTRAL_CERT_ID if generic else key
    master=next((r for r in TEMPLATES[kind] if r['id']==master_key),None)
    if not master:raise ValueError('선택한 샘플과 출력 업무가 일치하지 않습니다.')
    if generic and sha256((TEMPLATE_DIR/'증명'/master['file']).read_bytes()).hexdigest()!=NEUTRAL_CERT_HASH:
        raise ValueError('공통 증명 신청 양식이 변경되었습니다. 프로그램의 샘플 원본을 확인하세요.')
    return key,master,generic


def apply_sample_defaults(job, profiles, values, held, supplemental, basis, vendor_id, explicit_held):
    """The selected filing identity belongs to the new form. Historic evidence stays in its own record."""
    principal={'collect':('applicant','representative','phone','address'),
               'cert':('certApplicant','certRepresentative','certPhone','certAddress')}
    for kind,profile in profiles.items():
        keys=principal[kind]
        previous=str(values.get(keys[0]) or '')
        selected_party=profile.get(keys[0],{}).get('value','')
        def simple(s):
            return re.sub(r'[\s㈜㈲()]|주식회사|유한회사','',str(s))
        matches=bool(previous and selected_party and simple(previous)==simple(selected_party))
        if basis=='vendor' and vendor_id and simple(vendor_id) in simple(previous):
            matches=True
        for k in keys:
            if k not in profile and not matches:
                values.pop(k,None)
        for key,entry in profile.items():
            if key not in FIELD_BY_KEY or key in explicit_held:continue
            raw=entry.get('value')
            if not usable(key,raw):continue
            old=values.get(key)
            values[key]=raw;held.discard(key)
            src=dict(entry)
            note=src.get('excerpt') or str(raw)
            if src.get('sha256'):note+=' · SHA-256 '+src['sha256']
            if old is not None and normalized(key,old)!=normalized(key,raw):
                note+=' · 기존 자료 표기 '+str(old)
            src['excerpt']=note
            supplemental[key]=src
    if 'collect' in profiles and not values.get('mode') and 'mode' not in explicit_held:
        candidates={c['value'] for c in job.fields.get('mode',{}).get('choices',[])}
        if not (candidates & {'변경허가','변경신고'}):
            values['mode']='신규허가';held.discard('mode')
            supplemental['mode']=dict(value='신규허가',file='이번 신청의 기본 설정',loc='허가신청서 상단',
                origin='사용자 지정 기본값',excerpt='변경허가·변경신고 근거가 없는 수집신청은 허가신청서에 체크')


def create_automatic(job, mode='auto', overrides=None):
    """Return [(form type, temporary finished xlsx path, output filename), ...]."""
    selected=choose_mode(job,mode)
    values={}
    held=set()
    for key,info in job.fields.items():
        if key not in FIELD_BY_KEY:continue
        value=confirmed_value(key,info)
        if usable(key,value):values[key]=value
        else:held.add(key)
    overrides=overrides or {}
    explicit_held=set(overrides.get('held') or []) & set(FIELD_BY_KEY)
    for key,v in (overrides.get('values') or {}).items():
        if key in FIELD_BY_KEY and key not in explicit_held and usable(key,v):
            values[key]=v
            held.discard(key)
    held.update(explicit_held)
    for start,end in [('harvestFrom','harvestTo'),('planFrom','planTo'),('actualFrom','actualTo')]:
        if start in values and end in values and str(values[start])>str(values[end]):
            held.update((start,end))
    rounded=[];printed_rounding=[]
    for prefix in ('planned','actual'):
        keys=[prefix+'Con',prefix+'Broad',prefix+'TotalSource']
        if all(k in values for k in keys):
            con,broad,stated=[Decimal(str(values[k]).replace(',','')) for k in keys]
            if abs(con+broad-stated)>Decimal('0.000001'):
                if stored_sum_agrees(job,keys):rounded.append(prefix)
                elif prefix=='planned' and front13.same_printed_plan(job,keys):printed_rounding.append(prefix)
                else:held.update(keys)
    mixed=uncertain_batch(job)
    if mixed:held.update(ACTUAL_KEYS)
    for key in held:values.pop(key,None)

    contract_evidence=contract_values(job,values)
    supplemental={k:item['reconciliation'] for k,item in job.fields.items() if k in values and item.get('reconciliation')}
    if 'site' not in values and 'site' not in held and (site:=single_weigh_site(job)):
        values['site']=site
        rows=job.detail['weighRows']
        supplemental['site']={'file':' · '.join(dict.fromkeys(str(row.get('sourceFile','')) for row in rows)),
                              'loc':str(rows[0].get('location','')),'excerpt':'계근자료 전체 운행의 소재지 일치','value':site,'origin':'계근 원문'}
    options={**(getattr(job,'case_options',{}) or {}),**{k:v for k,v in overrides.items() if k in ('vendor','collectTemplate','certTemplate','applicantBasis') and v}}
    vendor,conflicting_vendor,was_selected=vendor_context(job,options,values)
    settings={'mode':selected,'batch':'' if mixed else (job.analysis_batch or corroborated_batch(job)),
              'values':values,'held':sorted(held),'contractEvidenceValues':contract_evidence,'mixedBatch':mixed,'roundedTotals':rounded,'printedRounding':printed_rounding}
    if overrides.get('kinds'):settings['kinds']=overrides['kinds']
    job.auto_notes=[]
    job.resolved_vendor=vendor['id'] if vendor else ''
    job.resolved_vendor_label=vendor['label'] if vendor else ''
    job.resolved_mode=selected
    job.resolved_batch=settings['batch']
    job.resolved_site=display_site(values.get('site',''))
    job.resolved_templates={}
    if getattr(job,'example_note','') and job.example_note not in job.auto_notes:job.auto_notes.append(job.example_note)
    if getattr(job,'calculation_sources',[]):job.auto_notes.append('첨부한 허가 공문·기초자료의 파일 내용과 필지가 일치하는 현장 수집 작성본을 대조했습니다. 검토표에서 파일명·근거 셀을 확인하세요.')
    if conflicting_vendor:
        job.auto_notes.append('선택한 현장업체와 첨부의 수집업체 표기가 다릅니다. 계약 당사자를 확인하세요.')
    if mixed:job.auto_notes.append('같은 차수로 확인되지 않은 자료가 함께 있어 수집기간·실수집량·제품량을 비워 두었습니다.')
    basis=options.get('applicantBasis','auto')
    if basis not in ('auto','forest','vendor'):raise ValueError('신청인 기준을 확인하세요.')
    if basis=='vendor' and not vendor:raise ValueError('신청인으로 기재할 현장업체를 선택하세요.')
    profiles={};bases={}
    for kind in (('collect','cert') if selected=='both' else (selected,)):
        key,master,generic=selected_template(kind,options,vendor)
        settings[kind+'Template']=master['id']
        bases[kind]=('vendor' if kind=='collect' and vendor else 'forest') if basis=='auto' else basis
        profiles[kind]=forest_profile.defaults(kind,vendor=job.resolved_vendor or None,sample_id=key,basis=bases[kind])
        if generic:settings['genericLayout']=True
        job.resolved_templates[kind]={'id':key,'name':'공통 증명 발급신청서' if generic else master['name'],'sourceName':master['sourceName']}
    for kind,profile in profiles.items():
        apply_sample_defaults(job,{kind:profile},values,held,supplemental,bases[kind],job.resolved_vendor,explicit_held)
    job.application_type=values.get('mode','')
    job.jurisdiction=next((town for f in ('authority','harvestAuthority') if (town:=attachment_pack.city_county(values.get(f)))), '')
    settings.update(held=sorted(held),applicantBasis=basis,applicantBases=bases,sampleProfiles=profiles,fieldVendor=job.resolved_vendor)
    if held:job.auto_notes.append(f'근거가 불확실한 항목 {len(held)}개는 비워 두었습니다.')
    job.supplemental=supplemental
    return export(job,settings,workbooks_only=True)

