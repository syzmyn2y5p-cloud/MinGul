"""Portable links and archives use identical relative paths on disk and in a ZIP."""
import re
from addresses13 import display_site
from pathlib import Path, PurePosixPath
from zipfile import ZipFile, ZIP_DEFLATED

def source_path(item):
    name = Path(item['name'])
    stem = re.sub(r'[^\w가-힣-]', '_', name.stem).strip('_')[:18] or '자료'
    ext = re.sub(r'[^a-z0-9.]', '', name.suffix.lower())[:12]
    role = item.get('kind','')
    group = next((label for pattern,label in [('계량|계근|계측','계근'), ('세금','세금'), ('사진','사진'), ('계약|위임','계약'), ('등록증','등록'), ('허가|신고|공문|벌채|산림사업','허가'), ('설계|조사','조사'), ('신청|발급|증명','신청')] if re.search(pattern,role)), '기타')
    return f'첨부원본/{group}/{stem}_{item["hash"][:14]}{ext}'

def build(path, entries):
    seen=set()
    with ZipFile(path,'w',ZIP_DEFLATED,compresslevel=2,allowZip64=True) as archive:
        for disk, arc in entries:
            parts=PurePosixPath(arc)
            if parts.is_absolute() or '..' in parts.parts or '\\' in arc or ':' in arc:
                raise ValueError('묶음 파일 내부 경로를 확인해 주세요.')
            if arc not in seen:
                archive.write(disk,arc)
                seen.add(arc)
    return path

def saved_entries(record, kind=None):
    from case_store import guarded
    for item in record['items']:
        if (item['kind'] in ('cert','collect') and (kind is None or item['kind']==kind)) or item['kind']=='evidence' or item.get('bundleSource') or (item['kind']=='templateEvidence' and kind in (None,item.get('form'))):
            yield guarded(record['folder'],item['storedAt'],True),item['storedAt']

def job_entries(job, kind=None):
    for form,(path,name) in job.auto_files.items():
        if kind is None or kind==form:yield path,'작성서류/'+name
    if kind in (None,'collect') and getattr(job,'registry_evidence',None):yield job.registry_evidence[:2]
    if getattr(job,'audit_path',None):
        yield job.audit_path,'입력근거/입력근거_검토표.xlsx'
    for item in job.files:
        rel=job.bundle_paths.get(item['id'])
        if rel:
            yield item['path'],rel


TITLES={'collect':'수집신청','cert':'증명신청','both':'수집신청·증명신청'}
PARCEL=re.compile(
    r'(?:(?P<province>전남|전북|경남|경북|강원|충남|충북|경기|전북특별자치도|전라남도|전라북도|경상남도|경상북도|충청남도|충청북도|경기도|강원특별자치도)\s+)?'
    r'(?:(?P<town>[가-힣]{1,10}?(?:시|군|구))\s+)?'
    r'(?:(?P<district>[가-힣]{1,10}?(?:읍|면))\s+)?'
    r'(?P<village>[가-힣]{1,12}?(?:동|리))\s+(?P<lot>산\s*\d+(?:-\d+)?|\d+(?:-\d+)?)'
    r'(?:\s*번지)?(?:\s*외\s*(?P<extra>\d+)\s*필지)?')

def upload_site(items):
    """Address printed in the selected file/folder names is a filename hint only."""
    found={}
    for item in items:
        if item.get('referenceReason') or item.get('attachmentHold') or item.get('container'):continue
        for part in PurePosixPath(str(item.get('relativePath') or item.get('name','')).replace('\\','/')).parts:
            for match in PARCEL.finditer(part.replace('_',' ')):
                m=match.groupdict()
                k=(m['village'],re.sub(r'\s','',m['lot']))
                found.setdefault(k,[]).append(m)
    if len(found)!=1:return ''
    candidates=next(iter(found.values()))
    for key in ('province','town','district','extra'):
        if len({m[key] for m in candidates if m[key]})>1:return ''
    selected=max(candidates,key=lambda m:sum(bool(v) for v in m.values()))
    return ' '.join(str(selected[k]) for k in ('province','town','district','village','lot') if selected[k])+(' 외 '+selected['extra']+'필지' if selected['extra'] else '')

def city_county(address):
    text=' '.join(str(address or '').strip().split())
    parts=re.findall(r'(?<![가-힣])([가-힣]{1,12}?(?:특별자치시|특별시|광역시|시|군))(?=[수장]?(?:\s|$|[,()/]))',text)
    if not parts:return ''
    if len(parts)>1 and parts[0].endswith(('광역시','특별시')) and parts[1].endswith('군'):
        return parts[1]
    return parts[0] if len(set(parts))==1 else ''

def application_title(form, request_kind=''):
    if form=='cert':return '증명신청'
    label={'변경신고':'수집 변경신고','변경허가':'수집 변경허가 신청'}.get(request_kind,'수집허가 신청')
    return label+'·증명신청' if form=='both' else label

def bundle_name(mode,site,batch='',request_kind='',authority=''):
    title=application_title(mode,request_kind)
    city=display_site(site) or city_county(authority) or '현장 미확인'
    city=re.sub(r'[<>:"/\\|?*\x00-\x1f]',' ',city).strip(' .')[:120]
    num=str(batch or '')
    suffix=f' - {num}차' if mode in ('cert','both') and re.fullmatch(r'[1-9]\d{0,3}',num) else ''
    return f'미이용 산림바이오매스 {title} - {city}{suffix}.zip'

def site_title(site,hint):
    if not site:return hint or ''
    if hint and re.search(r'외\s*\d+\s*필$',site.strip()) and re.search(r'외\s*\d+\s*필지$',hint.strip()):
        a=PARCEL.search(site.strip()+'지');b=PARCEL.search(hint)
        if a and b and all((a[k] or '').replace(' ','')==(b[k] or '').replace(' ','') for k in ('village','lot','extra')) and all(not a[k] or not b[k] or a[k]==b[k] for k in ('town','district','province')):
            return site.rstrip()+'지'
    return site

def job_name(job,kind=None):
    return bundle_name(kind or job.resolved_mode,site_title(job.resolved_site,upload_site(job.files)),job.resolved_batch,getattr(job,'application_type',''),getattr(job,'jurisdiction','') or city_county(upload_site(job.files)))

def record_name(record,kind=None):
    return bundle_name(kind or record['mode'],site_title(record.get('site'),record.get('fileSite')),record.get('batch'),record.get('applicationType',''),record.get('jurisdiction','') or city_county(record.get('fileSite')))

def requested_kind(query,mode):
    kind=query.get('kind',[None])[0]
    if kind is not None and (kind not in ('collect','cert') or mode not in ('both',kind)):
        raise ValueError('해당 작업에서 작성한 서류 종류를 선택하세요.')
    return kind
