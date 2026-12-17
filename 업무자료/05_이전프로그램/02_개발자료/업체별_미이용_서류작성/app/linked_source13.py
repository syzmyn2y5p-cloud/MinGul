"""Read a collection plan only when the newly uploaded evidence identifies its exact case."""
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
import re
import field_examples
from extract import parcel_anchor

OFFICIAL=re.compile('공문|신고수리|벌채허가|벌채신고')
SURVEY=re.compile('기초자료|수량조사|설계|실측')
SPREADSHEETS={'.xls','.xlsx','.xlsm'}

def _record(job, path, name, vendor, site, expected):
    path=Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>120*1024*1024:return None
    ident=uuid4().hex
    dest=job.path/(ident+path.suffix.lower())
    hasher=sha256()
    try:
        with path.open('rb') as src,dest.open('xb') as out:
            for chunk in iter(lambda:src.read(1024*1024),b''):
                out.write(chunk);hasher.update(chunk)
        actual=hasher.hexdigest()
        if expected and actual!=expected:
            dest.unlink(missing_ok=True);return None
        return dict(id=ident,name=name,path=str(dest),size=dest.stat().st_size,hash=actual,
                    relativePath=f'{vendor}/{site}/{name}',category='baseline',kind='수집 신청서',
                    warnings=[],linkedCalculation=True,linkedVendor=vendor,archive_path='근거자료/'+name)
    except OSError:
        dest.unlink(missing_ok=True)
        return None

def resolve(job):
    mode=job.options.get('mode') or getattr(job,'case_options',{}).get('mode','auto')
    if mode not in ('auto','collect') or getattr(job,'example_id',''):return []
    files=[f for f in job.files if not f.get('container')]
    if len(files)<2 or any(f.get('category') in ('baseline','weigh','tax') or
        Path(f['name']).suffix.lower() in SPREADSHEETS or re.search('계근|계량|증명|수집신청|수집신고|수집허가신청',f['name']) for f in files):return []
    anchors=[f for f in files if OFFICIAL.search(f['name']) or SURVEY.search(f['name'])]
    if not any(OFFICIAL.search(f['name']) for f in anchors) or not any(SURVEY.search(f['name']) for f in anchors):return []
    sites={parcel_anchor(f['name']) for f in anchors}
    if len(sites)!=1 or not all(sites):return []
    site_key=next(iter(sites))
    for f in files:
        hint=parcel_anchor(f.get('relativePath') or '') or parcel_anchor(f['name'])
        if hint and hint!=site_key:return []
    firm=getattr(job,'case_options',{}).get('vendor','auto')
    for case in field_examples.CASES:
        if case['mode']!='collect' or parcel_anchor(case['site'])!=site_key or firm not in ('','auto',case['vendorId']):continue
        matches={f['sha256'] for f in case['files'] if f['category'] in ('design','permit')}
        incoming={f['hash'] for f in anchors}
        verified_registers={r['sha256'] for r in case['files'] if '원목생산업' in r['name'] and '등록' in r['name']}
        if len(incoming)<2 or incoming!=matches or any(f['hash'] not in matches|verified_registers for f in files):continue
        books=[e for e in case['files'] if e['category']=='baseline' and Path(e['name']).suffix.lower() in SPREADSHEETS]
        source=field_examples._source(case)
        if len(books)==1 and source:
            b=books[0];folder,portable=source
            item=_record(job,folder/(b['name'] if portable else b['source']),b['name'],case['vendorId'],case['site'],b['sha256'])
            return [item] if item else []
    # A second unversioned plan for the same site makes the archive ambiguous.
    if len(anchors)!=len(files):return []
    import local_cases as local
    cases=local.catalog()
    candidates=[c for c in cases.values() if c.mode=='collect' and parcel_anchor(c.site)==site_key and firm in ('auto','',c.vendor)]
    ids=local.matching_cases(anchors,candidates)
    if len(ids)!=1:return []
    case=cases[ids[0]]
    books=[n for n in case.names if local.application(n,'collect') and Path(n).suffix.lower() in SPREADSHEETS and parcel_anchor(n)==site_key]
    if len(books)!=1:return []
    path=local.full_file(case,books[0])
    item=_record(job,path,path.name,case.vendor,case.site,None)
    return [item] if item else []
