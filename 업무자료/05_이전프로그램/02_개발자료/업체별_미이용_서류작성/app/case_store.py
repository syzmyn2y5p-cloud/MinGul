"""Local, immutable case revisions. Source documents can be reused after a restart."""
import hashlib
import json
import os
import re
import shutil
import tempfile
from datetime import datetime
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from threading import RLock
from uuid import uuid4

from project import safename
from outputs import audit_book
import attachment_pack

MODE_LABEL = {'collect':'수집허가 신청', 'cert':'증명신청', 'both':'수집허가 신청·증명신청'}
MANIFEST = '작업기록.json'
SCHEMA = 'eco-workspace-case/1'
SAVE_LOCK = RLock()
NEW_ID = re.compile(r'[0-9a-f]{32}')
LEGACY_DIR = re.compile(r'\d{8}_\d{6}_[0-9a-f]{8}')


def io_path(value):
    """Use extended-length paths for Windows disk I/O, including redirected UNC Downloads."""
    absolute=os.path.abspath(os.fspath(value))
    if os.name!='nt' or absolute.startswith('\\\\?\\'):
        return Path(absolute)
    if absolute.startswith('\\\\'):
        return Path('\\\\?\\UNC\\'+absolute[2:])
    return Path('\\\\?\\'+absolute)


def display_path(value):
    """Return a normal, copyable Explorer path for the UI and the manifest."""
    text=str(value)
    if os.name=='nt' and text.startswith('\\\\?\\UNC\\'):
        return '\\\\'+text[8:]
    if os.name=='nt' and text.startswith('\\\\?\\'):
        return text[4:]
    return text


@contextmanager
def revision_lock(root):
    """Serialize the final revision allocation across simultaneous Windows launches."""
    with SAVE_LOCK, (root/'.개정번호.lock').open('a+b') as lock_file:
        if lock_file.tell()==0:
            lock_file.write(b'0')
            lock_file.flush()
        lock_file.seek(0)
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(lock_file.fileno(),msvcrt.LK_LOCK,1)
        else:
            import fcntl
            fcntl.flock(lock_file.fileno(),fcntl.LOCK_EX)
        try:
            yield
        finally:
            lock_file.seek(0)
            if os.name=='nt':
                msvcrt.locking(lock_file.fileno(),msvcrt.LK_UNLCK,1)
            else:
                fcntl.flock(lock_file.fileno(),fcntl.LOCK_UN)


def segment(value, fallback, limit):
    return safename(str(value or fallback))[:limit].rstrip(' .') or fallback


def file_segment(name, limit):
    """Truncate the stem only, keeping the file type usable on older Windows."""
    path = Path(safename(name))
    return segment(path.stem,'자료',limit) + path.suffix[:10]


def short_segment(text,limit):
    if len(text)<=limit:return text
    tag=hashlib.sha256(text.encode('utf8')).hexdigest()[:5]
    return text[:max(1,limit-6)].rstrip(' .')+'_'+tag


def physical_name(directory, subfolder, name, tag_length):
    """Keep files usable in older Excel/Explorer; preserve the full title in the index."""
    parent=display_path(directory)
    budget=245-len(parent)-tag_length-len(subfolder)-3
    if len(name)<=budget:return name
    suffix=Path(name).suffix
    return short_segment(Path(name).stem,max(12,budget-len(suffix)))+suffix


def guarded(base, parts, must_exist=False):
    base = io_path(base).resolve()
    p = PurePosixPath(str(parts))
    if (p.is_absolute() or not p.parts or '\\' in str(parts) or ':' in str(parts)
            or any(q in ('..','.') or q.startswith('.') for q in p.parts)):
        raise ValueError('보관 위치를 확인할 수 없습니다.')
    path = base.joinpath(*p.parts)
    if not path.resolve().is_relative_to(base):
        raise ValueError('보관 폴더 범위 밖의 파일입니다.')
    if must_exist and not path.is_file():
        raise ValueError('보관 파일을 찾을 수 없습니다.')
    return path


def read_manifest(directory, root):
    """Use only regular, locally published manifests under the configured root."""
    try:
        directory=io_path(directory)
        directory.resolve().relative_to(io_path(root).resolve())
        p = guarded(directory, MANIFEST, True)
        if p.stat().st_size > 16*1024*1024:
            return None
        record = json.loads(p.read_text('utf-8'))
        case_id = record.get('id','')
        if (record.get('schema') != SCHEMA or not NEW_ID.fullmatch(case_id)
                or not directory.name.endswith('_'+case_id[:10]) or not isinstance(record.get('items'),list)):
            return None
        record['folder'] = display_path(directory)
        return record
    except (OSError, ValueError, KeyError, TypeError):
        return None


def legacy_case(directory):
    if not LEGACY_DIR.fullmatch(directory.name):
        return None
    try:
        files = sorted(p for p in directory.glob('*.xlsx') if p.is_file() and not p.name.startswith('~$')
                       and p.resolve().is_relative_to(directory.resolve()))
    except OSError:
        return None
    if not files:
        return None
    items=[]
    for i,p in enumerate(files,1):
        kind = 'collect' if '수집신고' in p.stem else 'cert' if '발급신청' in p.stem else 'result'
        items.append(dict(id=f'out-{i}', kind=kind, name=p.name, storedAt=p.name, category='작성서류',role='',
                          relativePath=p.name,usage='이전 작성본'))
    kinds={x['kind'] for x in items}
    when=datetime.strptime(directory.name[:15],'%Y%m%d_%H%M%S').isoformat(timespec='seconds')
    return dict(id='legacy-'+directory.name, vendor='', vendorId='', site='', mode=next(iter(kinds)) if len(kinds)==1 else 'both',
                batch='', created=when, revision=1, parentId='', legacy=True, folder=display_path(directory), options={}, items=items,
                templates={}, notes=['이전 버전 엑셀입니다. 이 저장 폴더에는 원본 첨부 기록이 없습니다.'])


def _cases(root):
    root=io_path(root)
    if not root.is_dir():
        return
    for f in root.glob('*/*/*/*/'+MANIFEST):
        if any(x.startswith('.') for x in f.relative_to(root).parts):
            continue
        record=read_manifest(f.parent,root)
        if record:yield record
    for directory in root.glob('????????_??????_????????'):
        if LEGACY_DIR.fullmatch(directory.name) and directory.is_dir() and directory.resolve().is_relative_to(root.resolve()):
            try:r=legacy_case(directory)
            except ValueError:continue
            if r:yield r


def list_cases(root):
    keys=('id','vendor','vendorId','site','mode','batch','created','revision','parentId','legacy','folder','options','templates','exampleId')
    results=[]
    for record in _cases(root):
        row={k:record.get(k) for k in keys}
        row['resultCount']=sum(x['kind'] in ('cert','collect','result') for x in record['items'])
        row['sourceCount']=sum(x['kind']=='source' for x in record['items'])
        row['canResume']=not record.get('legacy',False)
        row['title']=record.get('site') or next((i['name'] for i in record['items'] if i['kind'] in ('collect','cert','result')),'현장 미확인')
        results.append(row)
    return sorted(results,key=lambda r:(r['created'],r['id']),reverse=True)


def case_detail(root, case_id):
    if not isinstance(case_id,str) or not (NEW_ID.fullmatch(case_id) or
           (case_id.startswith('legacy-') and LEGACY_DIR.fullmatch(case_id[7:]))):
        raise ValueError('작성 이력을 찾을 수 없습니다.')
    for r in _cases(root):
        if r['id']==case_id:
            r['canResume']=not r.get('legacy',False)
            return r
    raise ValueError('작성 이력을 찾을 수 없습니다.')


def item_path(root, case_id, item_id):
    record=case_detail(root,case_id)
    for i in record['items']:
        if i['id']==item_id:
            return guarded(record['folder'], i['storedAt'], True),safename(i['name'])
    raise ValueError('선택한 자료가 보관함에 없습니다.')


def hexdigest(path):
    with io_path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def restore_case(root, case_id, job):
    """Fill an empty Job from the exact source bytes of one saved revision."""
    rec=case_detail(root,case_id)
    if rec.get('legacy'):
        raise ValueError('이전 버전 결과에는 원본 첨부 기록이 없습니다. 엑셀을 받아 기존 작성자료로 넣어 주세요.')
    if job.files:
        raise ValueError('새 작업에서 작성 이력을 불러오세요.')
    originals=[]
    for item in rec['items']:
        if item['kind']!='source':continue
        path=guarded(rec['folder'],item['storedAt'],True)
        if path.stat().st_size!=item['size'] or hexdigest(path)!=item['sha256']:
            raise ValueError(item['name']+' 원본이 보관 당시와 다릅니다. 저장된 이력을 확인하세요.')
        originals.append((item,path))
    try:
        for item,path in originals:
            with path.open('rb') as src:
                job.add(item['name'],src,path.stat().st_size,internal=True,relative_path=item['relativePath'],category=item.get('category','auto'))
            matched=next((f for f in job.files if f['hash']==item['sha256']),None)
            if matched:
                matched['restoredFromCase']=case_id
                if item.get('localReference'):matched['localReference']=item['localReference']
                if item.get('container'):
                    matched['container']=True
                if item.get('alsoAt'):
                    matched['alsoAt']=item['alsoAt']
                for key in SLOT_KEYS:
                    if item.get(key):
                        matched[key]=item[key]
        job.attachment_count=len(originals) or 1
    except Exception:
        job.files=[]
        job.attachment_count=0
        raise
    job.parent_case=case_id
    job.parent_vendor_id=str(rec.get('vendorId',''))
    opts={**rec.get('options',{})}
    job.case_options=opts
    return opts


SLOT_KEYS=('category',)
GROUP_LABEL={'auto':'자동 분류','baseline':'기존 작성자료','permit':'허가·승인 공문','design':'설계·조사서','weigh':'계근자료',
             'contract':'계약·위임','tax':'세금계산서','photo':'현장 사진','other':'기타 자료'}


def copy_verified(file, target, expected=''):
    target=io_path(target)
    target.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(io_path(file),target)
    actual=hexdigest(target)
    if expected and actual!=expected:
        raise OSError('첨부를 보관하는 동안 원본이 변경되었습니다.')
    return actual


def option_copy(opts):
    if not isinstance(opts,dict):return {}
    return {k:v for k,v in opts.items() if isinstance(k,str) and isinstance(v,(str,int,bool)) and len(str(v))<=300}


class CaseCancelled(Exception):
    pass


def save_case(job, files, output_dir, requested_mode):
    """Publish files + exact inputs + evidence report together or leave no partial case."""
    root=io_path(output_dir)
    root.mkdir(parents=True,exist_ok=True)
    opts=option_copy(getattr(job,'case_options',{}))
    vendor_id=str(getattr(job,'resolved_vendor','') or opts.get('vendor',''))
    vendor=str(getattr(job,'resolved_vendor_label','') or opts.get('vendorLabel','') or vendor_id or '업체 미확인')
    site=str(getattr(job,'resolved_site','') or '')
    batch=getattr(job,'resolved_batch',getattr(job,'analysis_batch',''))
    mode='both' if len(files)==2 else files[0][0]
    parent_id=getattr(job,'parent_case','')
    deep=len(display_path(root))>105
    vendor_dir=segment(vendor,'업체 미확인',28)
    site_dir=segment(site,'현장 미확인',42)
    if deep:
        vendor_dir=short_segment(vendor_dir,18)
        site_dir=short_segment(site_dir,16)
    if not site and (named:=attachment_pack.upload_site(job.files)):
        site_dir=segment(named,'현장 미확인',16 if deep else 42)
    slots='/'.join((vendor_dir,site_dir,MODE_LABEL[mode]))
    area=guarded(root,slots)
    area.mkdir(parents=True,exist_ok=True)
    # The staging path is a private sibling on the same volume for an atomic publish.
    stage=Path(tempfile.mkdtemp(prefix='.작성중_',dir=area))
    published=False
    try:
        items=[]
        saved_names={}
        tag_length=19 if deep else 35
        for kind,path,name in files:
            if kind not in ('collect','cert') or name!=safename(name) or not name.lower().endswith('.xlsx'):
                raise ValueError('작성한 엑셀 이름을 확인할 수 없습니다.')
            saved_names[kind]=physical_name(area,'작성서류',name,tag_length)
            disk='작성서류/'+saved_names[kind]
            copy_verified(path,guarded(stage,disk))
            items.append(dict(id='out-'+kind,kind=kind,name=name,storedAt=disk,relativePath=disk,
                              role=MODE_LABEL[kind],category='작성서류',usage='작성된 엑셀'))
        if getattr(job,'registry_evidence',None):
            ref,rel,origin,digest=job.registry_evidence
            copy_verified(ref,guarded(stage,rel),digest)
            items.append(dict(id='collect-register',kind='templateEvidence',name=ref.name,storedAt=rel,relativePath=rel,
                              role='원목생산업 등록증',category='서식근거',usage=origin,sha256=digest,form='collect'))
        report=getattr(job,'audit_path',None)
        audit='입력근거/입력근거_검토표.xlsx'
        if report and Path(report).is_file():
            copy_verified(report,stage/audit)
        else:
            (stage/audit).parent.mkdir(parents=True,exist_ok=True)
            rows=[(str(k),str(v.get('value','')),'확인 필요' if v.get('needsReview') else '판독값',
                   str(c.get('file','')),str(c.get('loc',''))) for k,v in job.fields.items() for c in v.get('choices',[])]
            audit_book(stage/audit,{'판독 근거':(['항목','판독값','구분','원본 파일','원문 위치'],rows,[28,28,15,60,45])})
        items.append(dict(id='audit',kind='evidence',name='입력근거_검토표.xlsx',storedAt=audit,
                          relativePath=audit,role='원문 대조',category='입력근거',usage='자동 입력 근거'))
        for ix,f in enumerate(job.files,1):
            if job.auto_cancel:raise CaseCancelled()
            role=str(f.get('kind') or '기타 증빙')
            group=f.get('category','auto')
            group_label=GROUP_LABEL.get(group,'기타 자료')
            disk_label=role if group=='auto' else group_label
            subfolder='첨부자료/'+segment(disk_label,'기타 증빙',22)
            disk=subfolder+'/'+physical_name(area,subfolder,f'{ix:03d}_{file_segment(f["name"],64)}',tag_length)
            bundle_disk=getattr(job,'bundle_paths',{}).get(f['id'])
            if bundle_disk:disk=bundle_disk
            dg=copy_verified(f['path'],guarded(stage,disk),f['hash'])
            reason=f.get('referenceReason') or f.get('attachmentHold') or ('묶음 원본' if f.get('container') else '첨부 원본')
            item=dict(id=f'src-{ix:03d}',kind='source',name=f['name'],storedAt=disk,relativePath=f.get('relativePath') or f['name'],
                      category=group,categoryLabel=group_label,role=role,usage=reason,sha256=dg,size=f['size'],container=bool(f.get('container')),
                      alsoAt=f.get('alsoAt',[]))
            if bundle_disk:item['bundleSource']=True
            for k in ('localReference','exampleEvidence'):
                if f.get(k):item[k]=f[k]
            items.append(item)
        # Concurrent saves of the same open case receive distinct revision numbers.
        with revision_lock(root):
            case_id=uuid4().hex
            lineage=case_id
            revision=1
            if parent_id:
                previous=case_detail(root,parent_id)
                lineage=previous.get('lineage') or parent_id
                revision=1+max((r.get('revision',1) for r in _cases(root) if (r.get('lineage') or r['id'])==lineage),default=0)
            now=datetime.now().astimezone()
            name=(f'v{revision:02d}_{case_id[:10]}' if deep else f'{now:%Y%m%d_%H%M%S}_v{revision:02d}_{case_id[:10]}')
            target=area/name
            record=dict(schema=SCHEMA,id=case_id,vendor=vendor,vendorId=vendor_id,site=site,mode=mode,batch=batch or '',
                        created=now.isoformat(timespec='seconds'),revision=revision,parentId=parent_id,lineage=lineage,legacy=False,
                        requestedMode=requested_mode,options=opts,templates=getattr(job,'resolved_templates',{}),
                        fileSite=attachment_pack.upload_site(job.files),jurisdiction=getattr(job,'jurisdiction',''),applicationType=getattr(job,'application_type',''),exampleId=getattr(job,'example_id',''),items=items,notes=job.auto_notes,bundleVersion=3,placements=getattr(job,'placements',[]))
            (stage/MANIFEST).write_text(json.dumps(record,ensure_ascii=False,indent=1,default=str),'utf-8')
            with job.lock:
                if job.auto_cancel:raise CaseCancelled()
                stage.rename(target)
                published=True
            job.saved_names=saved_names
            return case_id,Path(display_path(target))
    finally:
        if not published and stage.exists():
            # Remove only files created in this run's private staging directory.
            if stage.parent.resolve()!=area.resolve() or not stage.name.startswith('.작성중_'):
                raise RuntimeError('작성 중인 보관 위치를 확인할 수 없습니다.')
            shutil.rmtree(stage)
