"""Evidence and exports for one local project. Source documents are never edited."""
from pathlib import Path
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from uuid import uuid4
from hashlib import sha256
from threading import RLock
from datetime import date
from zipfile import ZipFile, ZIP_DEFLATED
import json, re, shutil, os, unicodedata
from openpyxl import Workbook
from openpyxl.styles import Alignment,Font,PatternFill
from openpyxl.utils import get_column_letter
from reader import read_file
import extract, detailrows
import collectfill,certfill
from detailrows import structured
from merge_runs import merge_runs

HERE=Path(__file__).resolve().parent
TEMPLATE_DIR=HERE.parent/'양식원본'
FIELDS=json.loads((HERE/'fields.json').read_text('utf8'))
LABEL={x['key']:x['label'] for x in FIELDS}
TYPES={x['key']:x['type'] for x in FIELDS}
TEMPLATES=json.loads((HERE/'templates.json').read_text('utf8'))
MASTER_HASHES=set(json.loads((HERE/'template_hashes.json').read_text('utf8'))) if (HERE/'template_hashes.json').exists() else set()
KINDS=['수집 신청서','수집예정수량조사서','수집허가증','증명 발급신청서','발급 증명서','벌채·산림사업 증빙','설계·조사 자료','공급계약서','위임장','계근자료','세금계산서','원목생산업 등록증','제재업 등록증','반출 전 사진','반출 후 사진','현장 사진','기타 증빙']
ACTUAL_KEYS=('actualTotalSource','actualVolume','actualCon','actualBroad','actualFrom','actualTo','pelletT','chipT')
def val(x):return x is not None and str(x).strip()!=''
def safename(n):
    s=re.sub(r'[\x00-\x1f<>:"/\\|?*]','_',str(n)).strip(' .')
    if re.match(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)',s,re.I):s='_'+s
    return (s[:175] or '문서')
def normalized(k,v):
    s=unicodedata.normalize('NFKC',str(v)).strip()
    if k=='harvestAuthority':return re.sub(r'(시|군|구)청$',r'\1',office_print_name(s))
    if k=='authority':return office_print_name(s)
    if k in ('applicant','certApplicant','supplyCompany','collectorCompany','holder'):
        compacted=re.sub(r'\s+','',s)
        for legal,short in [('주식회사','(주)'),('유한회사','(유)')]:
            tagged=compacted.replace(short,legal)
            if tagged.startswith(legal):return legal+'|'+tagged[len(legal):]
            if tagged.endswith(legal):return legal+'|'+tagged[:-len(legal)]
        if k=='holder' and re.fullmatch(r'[가-힣 ]{2,10}',s):return re.sub(r'\s+','',s)
        return compacted
    if k in ('representative','certRepresentative','collectorRep','supplyRepresentative') and re.fullmatch(r'[가-힣\s]{2,10}',s):
        return re.sub(r'\s+','',s)
    if k in ('phone','certPhone','supplyPhone','collectorReg','supplyReg') and re.fullmatch(r'[0-9 ()-]+',s):
        return re.sub(r'\D','',s)
    if k in ('harvestNo','permitNo'):
        return re.sub(r'\s+','',s)
    if TYPES.get(k)=='number':
        try:
            d=Decimal(s.replace(',',''))
            if d.is_finite():return format(d.normalize(),'f')
        except InvalidOperation:pass
    return re.sub(r'\s+',' ',s)
def role_for(name,records):
    if re.search(r'원목생산업|제재업',name) and re.search(r'등록|증',name):return '원목생산업 등록증' if '원목생산업' in name else '제재업 등록증'
    if Path(name).suffix.lower() in {'.png','.jpg','.jpeg','.webp','.heic','.tif','.tiff'} and not re.search('계근|증명|등록|허가|공문|계약|계측',name):
        if re.search(r'(?:반출|작업|수집|벌채)[ _-]*전(?:경사진)?|^전[ _.(0-9]',name):return '반출 전 사진'
        if re.search(r'(?:반출|작업|수집|벌채)[ _-]*후|^후[ _.(0-9]',name):return '반출 후 사진'
    role=extract.classify(name,records)
    if role==extract.UNKNOWN and Path(name).suffix.lower() in {'.jpg','.jpeg','.png','.webp','.heic','.tif','.tiff'}:
        if re.search(r'드론|위성|현장사진|전경사진',name):return '현장 사진'
    return role

def evidence_role(kind,category):
    if kind!=extract.UNKNOWN:return kind
    return {'tax':'세금계산서','photo':'현장 사진','weigh':'계근자료','contract':'계약·위임'}.get(category,kind)

def other_archive_site(job,file,meta,candidates):
    case=getattr(job,'archive_cert_case',None)
    if not case:return ''
    if file.get('evidenceRole') in (extract.TAX,'반출 전 사진','반출 후 사진','현장 사진'):
        original=Path(str(file.get('relativePath') or file['name']).replace('\\','/'))
        marks=extract.batch_tags(original.stem) or next((tags for p in reversed(original.parts[:-1])
                                                         if (tags:=extract.batch_tags(p))),())
        batch=extract.batch_tags(case.site)
        if len(batch)==1 and marks and set(marks)!={batch[0]}:
            return '다른 차수의 첨부 · 보관 현장 '+str(batch[0])+'차 / 첨부 '+', '.join(str(n)+'차' for n in marks)
    if file.get('archiveCaseId')==case.id:return ''
    target=extract.parcel_anchor(case.site)
    if not target:return ''
    # Reconcile an external record against a uniquely identified original case.
    # A verified file from within that case still goes through normal conflict checks.
    sites=set(meta['sites'])
    if not sites:
        anchor=extract.parcel_anchor(Path(file['relativePath']).name)
        if anchor:sites.add(anchor)
    if sites and target not in sites:
        return '다른 현장 참고 · 보관 현장 '+target+' / 첨부 소재지 '+', '.join(sorted(sites))
    def municipality(s):
        return {m for m in re.findall(r'(?<![가-힣])([가-힣]{1,12}(?:시|군))(?=\s)',str(s))
                if not m.endswith(('특별시','광역시'))}
    printed=[c['value'] for c in candidates if c['key']=='site' and not c.get('ocr') and extract.parcel_anchor(c['value'])]
    towns=set().union(*(municipality(v) for v in (printed or [file['name']])))
    home=municipality(case.site)
    if sites and home and towns and home.isdisjoint(towns):
        return '다른 현장 참고 · 보관 시·군 '+', '.join(sorted(home))+' / 첨부 시·군 '+', '.join(sorted(towns))
    return ''
def plain_warning(exc):return (str(exc) or exc.__class__.__name__)[:500]
def get_public(f):return {k:f[k] for k in ('id','name','kind','category','evidenceRole','warnings','size','hash','relativePath','referenceReason','attachmentHold','localReference','archiveCaseId','archiveSite','archiveMode','archiveBaseline','readIssue') if k in f}
def unique_name(files,name):
    taken={x['name'].casefold() for x in files};p=Path(safename(name));n=p.name;i=2
    while n.casefold() in taken:n=f'{p.stem} ({i}){p.suffix}';i+=1
    return n
def source_path(relative, filename):
    parts=str(relative or filename).replace('\\','/').split('/')
    return '/'.join(safename(t) for t in parts if t not in ('','.','..'))[-1000:] or safename(filename)

def batch_id(value):
    value=str(value or '').strip()
    if not value:return ''
    if not re.fullmatch(r'[1-9][0-9]{0,3}',value):raise ValueError('차수는 1~9999 사이 숫자로 입력하세요.')
    return value

def office_print_name(value):
    words=str(value).split()
    if len(words)>1 and (all(len(w)==1 for w in words) or
                         (len(words)==2 and words[-1] in ('군','시','구','군수','시장','구청장'))):
        joined=''.join(words)
        if re.fullmatch(r'[가-힣]{1,24}(?:시|군|구|도|청|장|수|청장)',joined):return joined
    return ' '.join(words)

def printed_parcel(value):
    text=' '.join(str(value or '').split())
    if extract.parcel_anchor(text):
        text=re.sub(r'(?<=\d)\s*임(?=(?:\s*외\s*\d+\s*필지)?\s*$)','',text).strip()
    return text

def superseded_baselines(files,scopes):
    """Retain a chosen base only for an established current case, never as a second delivery."""
    basenames={f['name'] for f in files if f.get('category')=='baseline'}
    existing=[m for m in scopes if m['name'] in basenames and m['kind'] in (extract.CERTAPP,extract.COLLECT)]
    current=[m for m in scopes if m['name'] not in basenames]
    placed=[m for m in current if m.get('sites')]
    deliveries=[m for m in current if m['kind'] in (extract.WEIGH,extract.CERTAPP)]
    inactive={}
    for base in existing:
        sites=set(base.get('sites',[]))
        if placed and (not sites or any(set(m['sites']).isdisjoint(sites) for m in placed)):
            inactive[base['name']]='소재지가 현재 첨부와 일치하는지 확인할 수 없는 기존 작성자료'
            continue
        if base['kind']!=extract.CERTAPP or not deliveries:continue
        if not placed or not sites:
            inactive[base['name']]='현재 계근과 동일 현장인지 확인할 수 없는 기존 증명 신청서'
            continue
        if any(m['batches'] and base['batches'] and set(m['batches']).isdisjoint(base['batches'])
               for m in deliveries):
            inactive[base['name']]='기존 차수의 증명 신청서'
            continue
        starts=[m['from'] for m in deliveries if m['from']]
        ends=[m['to'] for m in deliveries if m['to']]
        if len(starts)!=len(deliveries) or len(ends)!=len(deliveries) or not base['from'] or not base['to']:
            inactive[base['name']]='이번 계근기간과 대조할 수 없는 기존 증명 신청서'
        elif (base['from'],base['to'])!=(min(starts),max(ends)):
            inactive[base['name']]='다른 수집기간의 기존 증명 신청서'
    return inactive

PROVINCES={'전라북도':'전북','전북특별자치도':'전북','전북':'전북','전라남도':'전남','전남':'전남',
           '충청북도':'충북','충북':'충북','충청남도':'충남','충남':'충남','경상북도':'경북','경북':'경북',
           '경상남도':'경남','경남':'경남','경기도':'경기','경기':'경기','강원특별자치도':'강원','강원도':'강원',
           '강원':'강원','제주특별자치도':'제주','제주도':'제주'}

def same_municipal_site(choices):
    """An omitted province is compatible only with one explicit province and the full same parcel list."""
    provinces=set();tails=set();qualified=[]
    for c in choices:
        address=' '.join(str(c['value']).split())
        province=next((p for p in PROVINCES if address.startswith(p+' ')),None)
        body=address[len(province):].strip() if province else address
        if not re.match(r'^[가-힣]{1,12}(?:시|군)\s+',body) or not extract.parcel_anchor(body):return None
        if province:
            provinces.add(PROVINCES[province])
            if not c.get('ocr') and not c.get('review'):
                loc=c.get('loc','')
                direct=bool(re.search(r'(?:허가신청서|수집신청서|수집신고서|발급신청서)!D[0-9]+$',loc))
                qualified.append((not direct,printed_parcel(c['value'])))
        compact=re.sub(r'\s+','',body)
        tails.add(re.sub(r'(?<=\d)임(?=외\d+필지|$)','',compact))
    if len(provinces)==1 and len(tails)==1 and qualified:return min(qualified,key=lambda t:t[0])[1]
    return None

def common_local_address(choices):
    if any(c.get('review') for c in choices):return None
    data=[c for c in choices if not c.get('ocr')]
    if len({c['id'] for c in data})<2:return None
    names={'전남광주','전남광주통합특별시',*PROVINCES}
    variants=set();lower=set()
    for c in data:
        address=printed_parcel(c['value']);parts=address.split(maxsplit=1)
        if len(parts)!=2 or parts[0] not in names:return None
        rest=parts[1]
        if not re.match(r'^[가-힣]{1,14}(?:시|군|구)\s',rest) or not extract.parcel_anchor(rest):return None
        variants.add(parts[0]);lower.add(rest)
    # The same lower-level name can exist in distinct provinces. Only reconcile this
    # abbreviated/full upper-region combination when the lower jurisdiction is identical.
    allowed={'전라남도','전남','전남광주','전남광주통합특별시'}
    if len(variants)>1 and variants<=allowed and len(lower)==1:return next(iter(lower))
    return None

def permit_site_as_printed(choices,scopes):
    """Use the authority's own complete municipality + lot spelling when all parcel lists agree."""
    permits={m['name'] for m in scopes if m['kind']==extract.PERMIT}
    values=[printed_parcel(c['value']) for c in choices if c['file'] in permits
            and not c.get('ocr') and not c.get('review')]
    if not values:return None
    pattern=(r'^(?:(?:전남|전북|경남|경북|충남|충북|경기|강원|제주|[가-힣]{2,12}(?:도|광역시|특별시))\s+)?'
             r'(?:([가-힣]{1,10}(?:시|군))\s+)?([가-힣]{1,10}(?:읍|면)\s+.+)$')
    towns=set();parcels=set()
    for c in choices:
        address=printed_parcel(c['value'])
        m=re.fullmatch(pattern,address)
        if not m or not extract.parcel_anchor(m[2]):return None
        if m[1]:towns.add(m[1])
        body=re.sub(r'\s+','',m[2])
        body=re.sub(r'(?<=\d)번지(?=외|$)','',body)
        # Some original D11 cells end in '외28필'. Compare the count only, and
        # copy the intact wording from the authority's actual PDF, never a repair.
        body=re.sub(r'(외\d+)필$',r'\1필지',body)
        parcels.add(body)
    if len(towns)>1 or len(parcels)!=1:return None
    return max(values,key=len)


def archived_source_names(archive):
    """Recover display names for exact enclosed bytes. Never reuse a prior field value."""
    from io import BytesIO
    from openpyxl import load_workbook
    from reader import _safe_zip
    from zipfile import BadZipFile
    report='입력근거/입력근거_검토표.xlsx'
    if report not in archive.namelist() or archive.getinfo(report).file_size>16*1024*1024:return {}
    try:
        binary=BytesIO(archive.read(report))
        with ZipFile(binary) as check:_safe_zip(check)
        binary.seek(0);wb=load_workbook(binary,read_only=True,data_only=True,keep_links=False)
        try:
            if '첨부 원본' not in wb.sheetnames:return {}
            rows=wb['첨부 원본'].iter_rows(values_only=True,max_row=2000,max_col=7)
            header=next(rows,())
            if len(header)<7 or header[0]!='파일명' or header[6]!='SHA-256':return {}
            return {str(row[6]):str(row[0]) for row in rows if row[0] and
                    re.fullmatch(r'[0-9a-f]{64}',str(row[6])) and str(row[0])==safename(row[0])}
        finally:wb.close()
    except (BadZipFile, OSError, ValueError, KeyError, TypeError):
        return {}

class Job:
    def __init__(self,path):
        self.path=path;path.mkdir();self.lock=RLock();self.files=[];self.fields={};self.state='new';self.message='자료를 추가하세요.';self.done=0;self.warnings=[];self.suggested='';self.restored={};self.detail={};self.traces=[];self.detail_rows=0;self.analysis_batch='';self.options={};self.scopes=[]
    def add(self,filename,stream,size,internal=False,relative_path='',category='auto'):
        if category not in ('auto','baseline','permit','design','weigh','contract','tax','photo','other'):
            raise ValueError('첨부 자료 구분을 확인하세요.')
        if size<=0:raise ValueError('빈 파일입니다.')
        if size>700*1024*1024:raise ValueError('700MB를 넘는 파일은 나누어 넣어 주세요.')
        ident=uuid4().hex;name=unique_name(self.files,filename);tmp=self.path/(ident+Path(name).suffix.lower());hs=sha256();written=0
        with tmp.open('xb') as out:
            while written<size:
                buf=stream.read(min(1024*1024,size-written))
                if not buf:raise ValueError('원본 전송이 중단됐습니다.')
                hs.update(buf);out.write(buf);written+=len(buf)
        digest=hs.hexdigest()
        if digest in MASTER_HASHES:
            tmp.unlink();return [name+'은 등록된 샘플 양식입니다. 이전 현장의 값은 증빙으로 읽지 않았습니다.']
        same=next((f for f in self.files if f['hash']==digest),None)
        if same is not None:
            same.pop('archiveAdded',None)
            alias=source_path(relative_path,filename)
            if alias!=same['relativePath'] and alias not in same.setdefault('alsoAt',[]):same['alsoAt'].append(alias)
            if same.get('category','auto')=='auto' and category!='auto':
                same['category']=category
            tmp.unlink();return [f'{name}은 이미 올린 파일과 내용이 같아 한 번만 반영했습니다.']
        f=dict(id=ident,name=name,relativePath=source_path(relative_path,filename),path=str(tmp),size=size,hash=digest,kind='기타 증빙',category=category,warnings=[],archive_path='근거자료/'+name)
        self.files.append(f);self.state='new'
        if tmp.suffix.lower()!='.zip' or internal:return []
        messages=[]
        with ZipFile(tmp) as z:
            members=[i for i in z.infolist() if not i.is_dir() and not any(s.startswith('.') or s=='__MACOSX' for s in Path(i.filename).parts)]
            archived_paths={}
            ours='작업기록.json' in z.namelist() and any(i.filename.startswith('근거자료/') for i in members)
            if ours:
                meta=z.getinfo('작업기록.json')
                if meta.file_size>8*1024*1024:raise ValueError('작업기록 크기를 확인하세요.')
                obj=json.loads(z.read(meta))
                ours=isinstance(obj,dict) and obj.get('format')=='eco-forms-v2'
                if ours and isinstance(obj.get('paths'),dict):archived_paths=obj['paths']
            output_bundle=any(i.filename.startswith('작성서류/') for i in members) and any(
                i.filename.startswith('입력근거/') for i in members)
            source_names=archived_source_names(z) if output_bundle else {}
            if ours or output_bundle:
                prefix='근거자료/' if ours else '첨부원본/'
                members=[i for i in members if i.filename.startswith(prefix)]
                # Only the evidence explicitly provided inside this bundle belongs to this new job.
                # Never restore the earlier site's inputs, confirmed values, sample, or selections.
                self.files.remove(f)
                messages.append('작성 묶음 안의 첨부 원본 '+str(len(members))+'개를 이번 건의 자료로 읽었습니다.')
            else:
                f['container']=True
            if len(members)>600 or sum(x.file_size for x in members)>1200*1024*1024:raise ValueError('압축 안의 자료가 너무 많습니다. 현장별로 나누어 넣어 주세요.')
            for i in members:
                if i.flag_bits&1:messages.append(i.filename+' — 암호화되어 개별 분석에서 제외했습니다.');continue
                try:
                    member=i.filename.replace('\\','/')
                    filename=member.rsplit('/',1)[-1]
                    member_rel=archived_paths.get(member,filename) if ours else member
                    before=len(self.files)
                    with z.open(i) as src:messages.extend(self.add(filename,src,i.file_size,True,member_rel,category))
                    if output_bundle and len(self.files)>before:
                        added=self.files[-1]
                        label=source_names.get(added['hash'])
                        if label and Path(label).suffix.lower()==Path(filename).suffix.lower():
                            added['name']=unique_name(self.files[:-1],label)
                            added['relativePath']=source_path('',added['name'])
                            added['archive_path']='근거자료/'+added['name']
                except (OSError,ValueError,RuntimeError) as e:messages.append(i.filename+' — '+plain_warning(e))
        if ours or output_bundle:tmp.unlink()
        return messages
    def status(self):
        with self.lock:return dict(state=self.state,message=self.message,done=self.done,total=len(self.files),files=[get_public(f) for f in self.files],fields=self.fields,suggestedCert=self.suggested,warnings=list(self.warnings),restored=self.restored,detailRows=self.detail_rows,analysisBatch=self.analysis_batch)
    def scan(self):
        import linked_source13
        current=self.files
        self.calculation_sources=linked_source13.resolve(self)
        if self.calculation_sources:self.files=[*current,*self.calculation_sources]
        try:self._scan_inputs()
        finally:
            self.files=current
            self.done=min(self.done,len(current))

    def _scan_inputs(self):
        try:
            scopes=[];review_weigh=False;baseline_candidates={}
            selected_batch=batch_id(self.options.get('batch') if 'batch' in self.options else self.restored.get('batch'))
            self.analysis_batch=selected_batch
            choices=defaultdict(list);rich=defaultdict(list);tr=[];weighfiles=[];warnings=[]
            for i,f in enumerate(self.files):
                with self.lock:self.message=f['name']+' 읽는 중'
                local=[]
                f.pop('weighSites',None);f.pop('referenceReason',None);f.pop('attachmentHold',None);f.pop('weighSuppliers',None)
                f.pop('readIssue',None)
                if f.get('container') or Path(f['path']).suffix.lower()=='.zip':
                    f['warnings']=['원본 압축파일 보관. 펼친 근거자료에서 값을 확인하세요.']
                else:
                    try:
                        records=read_file(Path(f['path']))
                        for r in records:
                            if r.get('warning'):local.append(str(r['warning']))
                        if local and not any(str(r.get('text') or '').strip() for r in records):
                            f['readIssue']=' · '.join(dict.fromkeys(local))
                        f['kind']=role_for(f['name'],records);cs=extract.extract(f['name'],records,'both')
                        role=f['kind']
                        if role in (extract.HARVEST,extract.PERMIT):
                            from collect_source11 import reviewed_scan
                            cs.extend(reviewed_scan(f['hash'],records))
                        f['evidenceRole']=evidence_role(role,f.get('category'))
                        if f.get('category')=='baseline' and role==extract.CERTAPP and not re.search(r'샘플|견본|작성예시|작성예제',f['name']):
                            ocr_locations={r.get('loc') for r in records if r.get('ocr')}
                            baseline_candidates[f['id']]=[dict(c,role=c.get('role') or role,ocr=bool(c.get('ocr') or c.get('location') in ocr_locations)) for c in cs]
                        meta=extract.scope_evidence(f['name'],records,role,cs,relative_path=f.get('localReference') or f.get('relativePath',''))
                        foreign=other_archive_site(self,f,meta,cs)
                        if re.search(r'샘플|견본|작성예시|작성예제',f['name']):
                            f['referenceReason']='견본 서류 · 다른 현장 사례의 값은 자동입력에서 제외'
                        elif foreign:
                            f['referenceReason']=foreign
                        elif role=='발급 증명서':
                            for c in extract.issued_references(f['name'],records):
                                tr.append(dict(type='발급문서 참고 · '+{'issuedPelletT':'펠릿 인정량 (톤)','issuedChipT':'칩 인정량 (톤)'}.get(c['key'],LABEL.get(c['key'],c['key'])),file=f['name'],loc=c.get('location',''),excerpt=str(c['value'])+' · '+str(c.get('excerpt',''))))
                            f['referenceReason']='기관 발급문서 · 이번 신청값 자동입력 제외'
                        elif extract.other_batch(meta,selected_batch):
                            f['referenceReason']='다른 차수의 서류 · 이번 신청값 자동입력 제외'
                        if f.get('referenceReason'):
                            f['warnings']=local+[f['referenceReason']]
                            tr.append(dict(type='원본 참고',file=f['name'],loc='첨부 대조',excerpt=f['referenceReason']))
                            with self.lock:self.done=i+1
                            continue
                        scopes.append(meta)
                        if role in ('수집 신청서','수집예정수량조사서','벌채·산림사업 증빙','설계·조사 자료','기타 증빙'):
                            cs.extend(detailrows.collect_candidates(records))
                        ocr_locs={r.get('loc') for r in records if r.get('ocr')}
                        quantity_keys={'plannedCon','plannedBroad','plannedTotalSource','actualCon','actualBroad','actualTotalSource'}
                        number_rows={(r.get('sheet'),r.get('row')):r for r in records if r.get('cells')}
                        for c in cs:
                            k=c.get('key');value=c.get('value')
                            k={'plannedTotal':'plannedTotalSource','actualTotal':'actualTotalSource'}.get(k,k)
                            if k not in LABEL or not val(value):continue
                            l=str(c.get('location') or c.get('loc') or '')
                            choices[k].append(dict(value=value,sourceRank=c.get('sourceRank',0),review=bool(c.get('review')),file=f['name'],id=f['id'],loc=l,excerpt=str(c.get('excerpt',''))[:300],ocr=bool(c.get('ocr') or 'OCR' in l or l in ocr_locs)))
                            if k in quantity_keys and (cell:=re.fullmatch(r'(.+)!([A-Z]+)([0-9]+)',l)):
                                sheet,col,row=cell.groups()
                                r=number_rows.get((sheet,int(row)),{})
                                addr=col+row;raw=r.get('raw_numbers',{}).get(addr,r.get('cells',{}).get(addr))
                                fmt=r.get('number_formats',{}).get(addr)
                                if fmt and raw is not None:
                                    shown,_=detailrows.printed_number(raw,fmt)
                                    if shown is not None and normalized(k,shown)==normalized(k,value):
                                        choices[k][-1].update(sourceNumeric=str(raw),sourceFormat=fmt,rowRef=(sheet,row))
                        local+=extract.diagnostics(f['name'],records)
                        det,dt,warn=structured(records) if role in ('수집 신청서','수집예정수량조사서','벌채·산림사업 증빙','설계·조사 자료','기타 증빙') else ({},[],[])
                        local+=warn

                        if role in (extract.COLLECT,extract.SURVEY):
                            from front13 import survey_snapshot
                            from pdf_survey13 import details as survey_pdf_details
                            original_survey=survey_snapshot(records)
                            if original_survey:det['originalSurveyNumbers']=original_survey
                            if Path(f['name']).suffix.lower()=='.pdf':
                                extras,extra_traces=survey_pdf_details(records)
                                for key,rows in extras.items():det.setdefault(key,rows)
                                dt.extend(extra_traces)
                        if any(det.values()):
                            for dk,ls in det.items():
                                if ls:rich[dk].append((f['name'],ls))
                            for t in dt:tr.append({**t,'file':f['name']})
                        if f['kind']=='계근자료':
                            fn=getattr(extract,'details',None);wr=(fn(f['name'],records) if fn else {}) or {}
                            f['weighSuppliers']=sorted({str(r['supplier']) for r in wr.get('weighRows',[]) if r.get('supplier')})
                            f['weighSites']=sorted({str(r['site']) for r in wr.get('weighRows',[]) if r.get('site')})
                            weighfiles.append((f,wr.get('weighRows',[])))
                            if not wr.get('weighRows'):review_weigh=True
                    except Exception as exc:
                        local.append('내용 판독 보류 · '+plain_warning(exc))
                        if f.get('kind')=='계근자료' or re.search('계량|계근',f['name']):review_weigh=True
                    f['warnings']=list(dict.fromkeys(local))
                with self.lock:self.done=i+1
            self.detail={}
            previous=superseded_baselines(self.files,scopes)
            if previous:
                scopes=[m for m in scopes if m['name'] not in previous]
                for key in choices:
                    choices[key]=[c for c in choices[key] if c['file'] not in previous]
                tr=[t for t in tr if t['file'] not in previous]
                for key in rich:
                    rich[key]=[(f,rows) for f,rows in rich[key] if f not in previous]
                for source in self.files:
                    if source['name'] in previous:
                        source['referenceReason']=previous[source['name']]
            for key,entries in rich.items():
                if not entries:continue
                from pdf_survey13 import comparable_sources
                fingerprints={json.dumps(v,ensure_ascii=False,sort_keys=True,default=str) for _,v in entries}
                if len(fingerprints)==1:self.detail[key]=entries[0][1]
                elif (same_table:=comparable_sources(key,entries)):
                    self.detail[key]=same_table
                elif key=='plots' and (reconciled:=detailrows.merge_plots([rows for _,rows in entries])):
                    self.detail[key]=reconciled
                else:warnings.append({'speciesRows':'수종별 조사표','surveySpeciesRows':'수집예정 수종별 조사표','plots':'표준지 조사표'}.get(key,'상세 조사표')+'가 여러 파일에서 다릅니다. 해당 표의 상세행과 원자료를 확인해 주세요.')
            historical=extract.matched_history(scopes,selected_batch)
            if historical:
                for k in choices:choices[k]=[c for c in choices[k] if c['file'] not in historical]
                for source in self.files:
                    if source['name'] in historical:source['referenceReason']='다른 기간의 증명 신청서 · 현재 계근·신청서의 소재지·기간·중량으로 대조'
                scopes=[m for m in scopes if m['name'] not in historical]
                tr=[t for t in tr if t['file'] not in historical]
            self.traces=tr
            self.combine_weigh(weighfiles,choices,warnings)
            for k in list(choices):
                dedup={}
                for c in choices[k]:
                    sig=(c['id'],normalized(k,c['value']),c['loc'])
                    if sig not in dedup:dedup[sig]=c
                    elif c.get('review'):dedup[sig]['review']=True
                choices[k]=list(dedup.values())
            hold_names,scope_notes=extract.scope_conflicts(scopes,selected_batch)
            self.scopes=scopes
            warnings.extend(scope_notes)
            if hold_names:
                for source in self.files:
                    if source['name'] in hold_names:source['attachmentHold']='현장·기간 범위 대조 필요'
                for ls in choices.values():
                    for cand in ls:
                        if cand['file'] in hold_names or not cand['id']:cand['review']=True
                self.detail={}
            if review_weigh:
                warnings.append('계근 원행에 미해결 항목이 있습니다. 다른 서류에 적힌 실제 중량·기간·제품량도 근거와 대조한 뒤 선택하세요.')
                for key in ACTUAL_KEYS:
                    for cand in choices.get(key,[]):cand['review']=True
                self.detail.pop('weighRows',None)
            if baseline_candidates and not hold_names:
                from historymap import permit_carryover
                for extra in permit_carryover(self.files,choices,baseline_candidates):
                    cand=dict(extra)
                    key=cand.pop('key')
                    if key in LABEL:choices[key].append(cand)
            fields={}
            for k,ls in choices.items():
                if not ls:continue
                keys={normalized(k,c['value']) for c in ls};ocr=all(c['ocr'] for c in ls);uncertain=len(keys)>1 or ocr or any(c.get('review') for c in ls)
                full_site=(same_municipal_site(ls) or permit_site_as_printed(ls,scopes) or common_local_address(ls)) if k=='site' and len(keys)>1 else None
                from collect_source11 import choose_priority
                priority=choose_priority(k,ls,normalized)
                if priority is not None:
                    fields[k]=dict(value=priority,conflict=False,needsReview=False,choices=ls)
                elif full_site:
                    fields[k]=dict(value=full_site,conflict=False,needsReview=False,choices=ls)
                    if all(normalized(k,c['value'])!=normalized(k,full_site) for c in ls):
                        fields[k]['reconciliation']=dict(value=full_site,origin='첨부 원문 지번 대조',
                            file=' · '.join(dict.fromkeys(c['file'] for c in ls)),
                            loc=' · '.join(dict.fromkeys(c['loc'] for c in ls)),
                            excerpt='시·도 등 표기 차이는 원문별로 보존하고 일치하는 소재지를 사용했습니다.')
                else:fields[k]=dict(value='' if uncertain else ls[0]['value'],conflict=len(keys)>1,needsReview=uncertain,choices=ls)
                if fields[k]['value'] and k in ('site','authority','harvestAuthority'):
                    fields[k]['value']=(printed_parcel if k=='site' else office_print_name)(fields[k]['value'])
            cat=[(x['id'],re.sub(r'주식회사|유한회사|\(주\)|㈜|\s+','',x['label'])) for x in TEMPLATES['cert']]
            guess=set()
            for f in self.files:
                if f.get('referenceReason'):continue
                name=re.sub(r'[()㈜\s]','',f.get('relativePath') or f['name'])
                for key,brand in cat:
                    if len(brand)>1 and brand in name:guess.add(key)
            for f in self.files:
                for brand in f.get('weighSuppliers',[]):
                    for key,label in cat:
                        if label and label==re.sub(r'주식회사|유한회사|\(주\)|㈜|\s+','',brand):guess.add(key)
            for k in ['collectorCompany','applicant']:
                value=str(fields.get(k,{}).get('value',''))
                for key,brand in cat:
                    if brand and brand in re.sub(r'[()㈜\s]','',value):guess.add(key)
            with self.lock:
                if self.restored:
                    saved=self.restored.get('kinds',{})
                    if saved and set(saved)!={f['hash'] for f in self.files}:
                        previous=self.restored.get('values',{})
                        self.restored['values']={k:v for k,v in previous.items() if k in fields and not fields[k]['needsReview'] and normalized(k,v)==normalized(k,fields[k]['value'])}
                        self.restored['held']=[];warnings.append('첨부 구성이 바뀌었습니다. 새로 상충한 항목은 다시 확인하세요.')
                if self.restored:
                    # Restored user choices are only reusable within the originally reviewed batch.
                    if self.restored.get('batch') and selected_batch!=str(self.restored['batch']):
                        self.restored.pop('values',None);self.restored.pop('held',None);self.restored.pop('batch',None)
                self.fields=fields;self.warnings=list(dict.fromkeys(self.warnings+warnings));self.suggested=next(iter(guess)) if len(guess)==1 else ''
                self.detail_rows=sum(len(v) for v in self.detail.values());self.state='ready';self.message='자료 대조 완료'
        except Exception as e:
            with self.lock:self.state='error';self.message='자료 분석 중단 · '+plain_warning(e)
    def combine_weigh(self,files,choices,warnings):
        if not files:return
        if any(not ls for f,ls in files):
            if len(files)>1:
                warnings.append('일부 계근자료는 개별 운행을 식별할 수 없어 파일 간 합계를 보류했습니다. 같은 현장·차수의 계근 원본을 확인하세요.')
                for key in ['actualTotalSource','actualCon','actualBroad','actualFrom','actualTo']:
                    for c in choices.get(key,[]):
                        c['review']=True
            return
        allrows,issue=merge_runs(files)
        if issue:
            warnings.append(issue)
            for key in ACTUAL_KEYS:
                for candidate in choices.get(key,[]):candidate['review']=True
            return
        if any(r.get('ocr') for r in allrows):
            warnings.append('사진·스캔에서 판독한 계근 상세행은 원본으로 첨부했습니다. 개별 운행 수치는 원문에서 확인한 뒤 계측증명서에 옮기세요.')
        else:
            self.detail['weighRows']=allrows
            for source,rows in files:
                places={str(r.get('site') or '').strip() for r in rows}
                if len(places)==1 and (place:=next(iter(places))) and extract.parcel_anchor(place):
                    first=rows[0].get('location','');last=rows[-1].get('location','')
                    choices['site'].append(dict(value=place,review=False,ocr=False,file=source['name'],id=source['id'],
                                                loc=str(first)+' ~ '+str(last),excerpt=f'계량 상세 {len(rows)}건의 소재지 일치 · {place}'))
        if len(files)<2 or not allrows:return

        days=[str(r['date']) for r in allrows];agg={'actualFrom':min(days),'actualTo':max(days),'actualTotalSource':float(sum(Decimal(str(r['netKg'])) for r in allrows)/1000)}
        for target,col in [('actualCon','coniferT'),('actualBroad','broadleafT')]:
            if all(val(r.get(col)) for r in allrows):agg[target]=float(sum(Decimal(str(r[col])) for r in allrows))
        fileids={f['id'] for f,_ in files}
        for k in ['actualCon','actualBroad','actualFrom','actualTo','actualTotalSource']:
            sourceocr=any(c.get('ocr') for c in choices.get(k,[]) if c['id'] in fileids)
            choices[k]=[c for c in choices.get(k,[]) if c['id'] not in fileids]
            if k in agg:choices[k].append(dict(value=agg[k],file=' · '.join(f['name'] for f,_ in files),id='',loc=f'계근자료 {len(files)}개, 운행 {len(allrows)}행',excerpt='개별 전표 실중량 기준. 같은 일자·번호·차량 전표 중복 제외.',ocr=sourceocr))

