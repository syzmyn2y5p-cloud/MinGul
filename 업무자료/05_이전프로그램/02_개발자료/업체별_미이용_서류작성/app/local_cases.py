"""Find original case directories on this PC and match an attachment to its archived workbook."""
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from threading import RLock
import os
import re
import time
from vendors import vendor_for, normal
from extract import parcel_anchor, batch_tags

_ALLOWED={'.xlsx','.xlsm','.xls','.pdf','.hwp','.hwpx','.docx','.png','.jpg','.jpeg','.tif','.tiff','.webp','.heic','.csv'}
_ARCHIVES={'collect':'13.미이용 수집신청서','cert':'15.미이용 인증서'}
_CHARACTERS=re.compile(r'(?:[가-힣]+(?:읍|면|리|동|군|시|구)|산\s*\d)') 
_IGNORE=re.compile(r'샘플|견본|작성예시|서식모음')
_lock=RLock()
_last=0.
_index={}
_MAX_BYTES=700*1024*1024

@dataclass
class Original:
    id:str
    vendor:str
    label:str
    site:str
    mode:str
    folder:Path
    library_root:Path
    names:tuple

    def public(self):
        return dict(id=self.id,vendor=self.label,vendorId=self.vendor,site=self.site,mode=self.mode,count=len(self.names))

def desktop_roots():
    candidates=[Path.home()/'OneDrive/Desktop',Path.home()/'Desktop']
    if 'OneDrive' in os.environ:candidates.append(Path(os.environ['OneDrive'])/'Desktop')
    if os.name=='nt':
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders') as k:
                desktop=Path(os.path.expandvars(winreg.QueryValueEx(k,'Desktop')[0]))
            if desktop.is_absolute():candidates.append(desktop)
        except OSError:pass
    return tuple(dict.fromkeys(d.resolve() for d in candidates if d.is_dir()))

def usable_source(p):
    return (p.suffix.lower() in _ALLOWED and not p.name.startswith(('~$','.'))
            and not _IGNORE.search(p.name) and not p.is_symlink()
            and not (hasattr(p,'is_junction') and p.is_junction()))

def full_file(case,name):
    path=case.folder/name
    if name not in case.names or not usable_source(path) or not path.is_file():
        raise FileNotFoundError('기존 현장 근거 파일을 찾을 수 없습니다.')
    if not path.resolve().is_relative_to(case.library_root.resolve()):
        raise ValueError('원본 폴더 밖의 파일은 불러올 수 없습니다.')
    return path

def key(s):return re.sub(r'[\s()㈜_-]','',str(s)).casefold()

_ATTACHMENT_FOLDER=re.compile(r'사진|현장전경|위성|드론|붙임|첨부|증빙|세금계산서|계근|계량|등록증|공문')

def case_names(folder,items):
    names=[n for n in items if usable_source(folder/n)]
    for child in folder.iterdir():
        if not child.is_dir() or not _ATTACHMENT_FOLDER.search(child.name):continue
        if child.is_symlink() or not child.resolve().is_relative_to(folder.resolve()):continue
        if parcel_anchor(child.name) or batch_tags(child.name):continue
        for directory,dirs,files in os.walk(child,followlinks=False):
            parent=Path(directory)
            dirs[:]=[d for d in dirs if not _IGNORE.search(d) and not parcel_anchor(d) and not batch_tags(d)
                     and not (parent/d).is_symlink() and (parent/d).resolve().is_relative_to(child.resolve())]
            names.extend((parent/n).relative_to(folder).as_posix() for n in files if usable_source(parent/n))
    return tuple(sorted(set(names)))

def catalog():
    global _index,_last
    with _lock:
        if _last and time.monotonic()-_last<60:return _index
        found={}
        for desk in desktop_roots():
            for mode,dirname in _ARCHIVES.items():
                base=desk/dirname
                if not base.is_dir():continue
                for parent in base.iterdir():
                    if not parent.is_dir() or parent.is_symlink() or not parent.resolve().is_relative_to(base.resolve()):continue
                    firm=vendor_for(parent.name)
                    if not firm:continue
                    for folderstr,dirs,items in os.walk(parent,followlinks=False):
                        folder=Path(folderstr)
                        dirs[:]=sorted(x for x in dirs if not x.startswith('.') and not _IGNORE.search(x)
                                       and not (folder/x).is_symlink() and (folder/x).resolve().is_relative_to(parent.resolve()))
                        if folder==parent or not _CHARACTERS.search(folder.name):continue
                        names=case_names(folder,items)
                        if not names:continue
                        ident=sha256(str(folder.resolve()).casefold().encode('utf8')).hexdigest()[:24]
                        found[ident]=Original(ident,firm['id'],firm['label'],folder.name,mode,folder,base,names)
        _index=found;_last=time.monotonic()
        return _index

def list_originals(vendor='',query='',mode='auto'):
    firm=vendor_for(vendor) if vendor not in ('','auto') else None
    if vendor not in ('','auto') and not firm:return dict(cases=[],total=0)
    words=[key(x) for x in str(query).split() if x]
    cases=[c for c in catalog().values() if (not firm or c.vendor==firm['id'])
           and (mode not in ('collect','cert') or mode==c.mode)
           and all(w in key(c.site+' '+c.label) for w in words)]
    cases.sort(key=lambda c:(c.label,c.site,c.mode,c.id))
    return dict(cases=[c.public() for c in cases[:80]],total=len(cases))

def application(name,mode):
    stem=key(Path(name).stem)
    if _IGNORE.search(name):return False
    if mode=='cert':return '증명' in stem and ('발급신청' in stem or '증명신청' in stem)
    return ('수집신고' in stem or '수집신청' in stem or '미이용신청' in stem
            or ('미이용' in stem and '변경신고' in stem))

def add_path(job,case,path,category,verified=False):
    size=path.stat().st_size
    if not 0<size<=_MAX_BYTES:return False
    relative=path.relative_to(case.library_root.parent).as_posix()
    target_hash=digest(str(path),size,path.stat().st_mtime_ns)
    def mark(item):
        item['localReference']=relative
        if verified:
            item.update(archiveCaseId=case.id,archiveSite=case.site,archiveMode=case.mode)
            item['archiveBaseline']=bool(application(path.name,case.mode))
    same=next((f for f in job.files if f['hash']==target_hash),None)
    if same:
        mark(same)
        if relative!=same.get('relativePath') and relative not in same.setdefault('alsoAt',[]):same['alsoAt'].append(relative)
        if same.get('category','auto')=='auto' and category!='auto':same['category']=category
        return False
    with path.open('rb') as stream:
        job.add(path.name,stream,size,relative_path=relative,category=category)
    for f in job.files:
        if f['hash']==target_hash:
            mark(f)
            if verified:f['archiveAdded']=True
            return True
    return False

def add_source(job,case,name,category,verified=False):
    return add_path(job,case,full_file(case,name),category,verified)

def cert_category(name):
    if application(name,'cert'):return 'baseline'
    if weight_name(name):return 'weigh'
    if re.search(r'(?:세금|전자)계산서',name):return 'tax'
    if re.search(r'드론|위성|현장사진|반출[ _-]*(?:전|후)',name):return 'photo'
    return 'auto'

def add_cert_case(job,case):
    for name in case.names:
        try:add_source(job,case,name,cert_category(name),True)
        except (ValueError,OSError) as exc:job.warnings.append(name+' · '+str(exc))
    # A registration in the vendor's own directory must name that company.
    # Permit numbers, prices, weights and photos are never inherited from sister cases.
    parent=case.library_root/case.folder.relative_to(case.library_root).parts[0]
    firm=vendor_for(case.vendor)
    aliases={normal(a) for a in (firm['id'],firm['label'],*firm['aliases'])} if firm else set()
    def registration_owner(stem):
        words=re.sub(r'사업자등록증|목재생산업|원목생산업|제재업|등록증|등록번호|사본', '',normal(stem))
        return re.sub(r'[^가-힣a-z0-9]', '', words)
    for segment in ('원목생산업','제재업','사업자등록증'):
        regs=[p for p in parent.iterdir() if p.is_file() and usable_source(p)
              and p.resolve().is_relative_to(parent.resolve()) and segment in key(p.stem)
              and '등록' in p.stem and registration_owner(p.stem) in aliases]
        if len(regs)==1:
            try:add_path(job,case,regs[0],'auto',True)
            except (OSError,ValueError) as exc:job.warnings.append(regs[0].name+' · '+str(exc))
    job.archive_cert_case=case

def load_original(job,ident):
    c=catalog().get(ident)
    if not c:raise ValueError('현재 PC에서 기존 현장 폴더를 찾을 수 없습니다.')
    count=0;skipped=[]
    if c.mode=='cert':
        before=len(job.files)
        add_cert_case(job,c)
        count=len(job.files)-before
    else:
        for name in c.names:
            try:count+=int(add_source(job,c,name,'baseline' if application(name,c.mode) else 'auto'))
            except (ValueError,OSError) as exc:skipped.append(name+' · '+str(exc))
    if not job.files:raise ValueError('불러올 수 있는 현장 원본이 없습니다.')
    job.attachment_count+=count;job.warnings.extend(skipped);job.original_case=c.id
    return {'mode':c.mode,'vendor':c.vendor,'collectTemplate':'auto','certTemplate':'auto'}

def weight_name(name):
    return bool(re.search(r'계량|계근',name)) and Path(name).suffix.lower() in ('.xls','.xlsx','.xlsm','.csv')

@lru_cache(maxsize=800)
def digest(path,size,stamp):
    with Path(path).open('rb') as f:
        h=sha256()
        for buf in iter(lambda:f.read(1024*1024),b''):h.update(buf)
        return h.hexdigest()

def anchored_document(file,mode):
    filename=file['name']
    if not parcel_anchor(filename):return False
    if mode=='collect':
        return bool(re.search(r'공문|수리증|벌채|설계|기초자료|수량조사',filename))
    return bool(re.search(r'사진|위성|드론|계산서',filename)) and not weight_name(filename)

def matching_cases(files,cases):
    # Every identifying source must be a byte match in the same case. Browser file
    # selection can omit the directory, so do not use filenames as proof.
    result=None
    for f in files:
        orig=Path(str(f.get('relativePath') or f['name'])).name
        matches=set()
        for c in cases:
            for n in c.names:
                if Path(n).name.casefold()!=orig.casefold():continue
                try:
                    path=full_file(c,n);stat=path.stat()
                    if stat.st_size==f['size'] and digest(str(path),stat.st_size,stat.st_mtime_ns)==f['hash']:
                        matches.add(c.id)
                except OSError:continue
        result=matches if result is None else result & matches
        if not result:break
    return sorted(result or ())

def auto_enrich(job):
    opts=getattr(job,'case_options',{})
    firm=vendor_for(opts.get('vendor',''))
    found=catalog()
    explicit=found.get(getattr(job,'original_case',''))
    if explicit:
        if explicit.mode=='cert':add_cert_case(job,explicit)
        return
    # This Job can be rerun after attachments or the vendor have changed.
    # Recompute matches from user input, never from the preceding automatic match.
    if getattr(job,'archive_cert_case',None):
        job.files=[f for f in job.files if not f.get('archiveAdded')]
        job.archive_cert_case=None
        for f in job.files:
            for k in ('archiveCaseId','archiveSite','archiveMode','archiveBaseline'):
                f.pop(k,None)
    current=[f for f in job.files if not f.get('container')]
    if opts.get('mode') in (None,'','auto','both','cert'):
        eligible=[c for c in found.values() if c.mode=='cert' and (not firm or c.vendor==firm['id'])]
        primary=[f for f in current if weight_name(f['name']) or application(f['name'],'cert')]
        anchors=primary or [f for f in current if anchored_document(f,'cert')]
        if primary or len(anchors)>=2:
            ids=matching_cases(anchors,eligible)
            if len(ids)==1:
                add_cert_case(job,found[ids[0]])
                return
    if any(f.get('category')=='baseline' for f in current):return
    if opts.get('mode') not in (None,'','auto','both','collect'):return
    if any(application(f['name'],'collect') for f in current):return
    anchors=[f for f in current if anchored_document(f,'collect')]
    if not anchors or (not firm and len(anchors)<2):return
    eligible=[c for c in found.values() if c.mode=='collect' and (not firm or c.vendor==firm['id'])]
    ids=matching_cases(anchors,eligible)
    if len(ids)>1:
        signatures={(found[i].vendor,parcel_anchor(found[i].site)) for i in ids}
        if len(ids)>4 or len(signatures)!=1 or not next(iter(signatures))[1]:return
    for ident in ids:
        c=found[ident]
        names=[n for n in c.names if application(n,'collect') and Path(n).suffix.lower() in ('.xls','.xlsx','.xlsm')]
        if len(names)>4:continue
        for n in names:
            try:add_source(job,c,n,'baseline')
            except (OSError,ValueError):continue
