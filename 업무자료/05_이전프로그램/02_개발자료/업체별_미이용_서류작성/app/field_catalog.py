"""Discover filing-company names from actual site documents. Never load them into a new application."""
import os
import re
import unicodedata
from collections import defaultdict
from pathlib import Path, PurePosixPath

ROOTS={'13.미이용 수집신청서':'수집 현장자료','15.미이용 인증서':'증명 현장자료'}
DOCS={'.xls','.xlsx','.xlsm','.csv','.pdf','.hwp','.hwpx','.docx','.doc'}
# Names common to corporate registration, guidance, templates and directories are not field records.
REFERENCE=re.compile(r'샘플|견본|예시|명부|매뉴얼|메뉴얼|업무지침|등록증|사업자등록|사업자사본|등록업체|거래처목록|사용안내|참고자료|서식모음|양식모음|서류작성양식|현장목록|업체목록')
PARCEL=re.compile(r'(?:[가-힣]{1,12}(?:리|동)|[가-힣]{1,10}(?:읍|면))\s*(?:산\s*)?\d+(?:-\d+)?|(?:^|[\s_(])산\s*\d+(?:-\d+)?')
LOCATION=re.compile(r'[가-힣]{1,12}(?:시|군|구)[\]\s,_-]+[가-힣]{1,12}(?:읍|면|동|리)|[가-힣]{1,12}(?:읍|면)\s+[가-힣]{1,12}(?:리|동)')
FILING=re.compile(r'수집(?:허가|신고|신청|예정|변경|허락)|입목(?:벌채|처분)|벌채|설계서|산림사업|수리증|허가증|허가공문|작업계획|기초자료|증명(?:서)?(?:발급|신청)|계근|계량|계측|공급계약|방제사업|현장조사|산림경영')
AGGREGATE=re.compile(r'^(?:\d+[._\s-]*)?(?:(?:수집신청|수집신고|증명신청|인증서)\s*전체자료|(?:업체별|전체)\s*현장자료)')
PLACEHOLDER=re.compile(r'(?i)^(?:auto|미확인|업체(?:\s*미확인)?|업체\s*미지정|업체\s*미확정|신규\s*업체|미분류|업체명|자동\s*분류|기타|서류|현장|기타\s*자료|현장\s*미확인|기존\s*작성자료|공문|허가|계근|사진|증빙|첨부|양식|계약|세금|증명|작성서류|입력근거|첨부원본|첨부자료|근거자료|[0-9]+월|[0-9]+|[0-9]{2,4}년[도]?)$')
LEGAL=re.compile(r'주식회사|유한회사|\([주유]\)|[㈜㈲]')
TRADE=re.compile(r'(?:원목|목재|우드|산업|개발|임업|산림조합|협동조합|산림|임산|바이오|에너지|영농조합|유통|컴퍼니|특장|산림법인|산업사|자원|목업|상사|조경|나무|포레스트|주식회사|유한회사|[㈜㈲]|\([주유]\))',re.I)

def clean_company(name):
    if not isinstance(name,str):return ''
    label=' '.join(unicodedata.normalize('NFKC',name).split()).strip()
    if not 2<=len(label)<=48 or PLACEHOLDER.fullmatch(label) or REFERENCE.search(label):return ''
    if PurePosixPath(label).suffix.lower() in DOCS|{'.zip','.7z','.rar','.png','.jpg','.jpeg'}:return ''
    if re.search(r'[\\/:*?"<>|@=\n\t\[\]]|(?:자료|신청|공문|허가|기초|현장|사본|부속|수집신고|첨부|완료|계량|계근|지침|서류|작성|분류별|증명서|위임장|정산|세금계산서|거래처|인증서|무제목|보관함|문서양식|계약서|샘플|계약위임|드론사진|촬영사진|사업년도)',label):return ''
    if not re.fullmatch(r'[가-힣A-Za-z0-9 &·()._-]+',label) or not re.search('[가-힣A-Za-z]',label):return ''
    if label.startswith(('.', '~', '-')) or re.match(r'^\d+\s*[._-]',label) or PARCEL.search(label) or LOCATION.search(label):return ''
    return label

def _non_reference(parts):
    return all(p and not p.startswith(('.','~$')) and not REFERENCE.search(re.sub(r'\s','',p)) for p in parts)

def _location(s):
    return bool(PARCEL.search(s) or LOCATION.search(s))

def _field_file(path,extra_site=''):
    if path.suffix.lower() not in DOCS or not _non_reference(path.parts):return False
    site=' '.join([*path.parts,extra_site])
    name=path.stem
    field_title=bool(FILING.search(re.sub(r'\s','',name)))
    municipality=re.search(r'(?<![가-힣])(?:[가-힣]{2,7}시|[가-힣]{1,7}군|[가-힣]{1,7}구)(?=[\s\]_,-]|$)',site)
    if not (_location(site) or municipality and field_title):return False
    # A site-labelled administrative PDF can have just a parcel address for its filename.
    return field_title or _location(name)

def _safe_dir(p):
    return p.is_dir() and not p.is_symlink() and not (hasattr(p,'is_junction') and p.is_junction())

def _has_site(company_folder):
    for directory,dirs,files in os.walk(company_folder,followlinks=False):
        folder=Path(directory)
        dirs[:]=[n for n in dirs if _non_reference((n,)) and _safe_dir(folder/n)]
        for name in files:
            candidate=folder/name
            if not _field_file(PurePosixPath(candidate.relative_to(company_folder).as_posix())):continue
            if candidate.is_symlink():continue
            try:
                if candidate.is_file() and candidate.stat().st_size>0:return True
            except OSError:continue
    return False

def desktop_companies(desktops):
    found=defaultdict(set)
    for desktop in desktops:
        for dirname,usage in ROOTS.items():
            root=desktop/dirname
            if not _safe_dir(root):continue
            try:folders=list(root.iterdir())
            except OSError:continue
            for folder in folders:
                if not _safe_dir(folder):continue
                try:parents=list(folder.iterdir()) if AGGREGATE.match(folder.name) else [folder]
                except OSError:continue
                for parent in parents:
                    label=clean_company(parent.name)
                    if label and usage not in found.get(label,()) and _safe_dir(parent) and _has_site(parent):
                        found[label].add(usage)
    return found

def archive_companies(output_dir):
    if output_dir is None:return {}
    from case_store import _cases,guarded
    found=set()
    for rec in _cases(output_dir):
        label=clean_company(rec.get('vendorId') or rec.get('vendor'))
        if not label or label in found:continue
        site=rec.get('site') or rec.get('fileSite','')
        for item in rec.get('items',[]):
            if item.get('kind')!='source' or item.get('container') or (rec.get('bundleVersion') and not item.get('bundleSource')):continue
            name=PurePosixPath(str(item.get('relativePath') or item.get('name','')).replace('\\','/'))
            if not _field_file(name,site):continue
            try:
                disk=guarded(rec['folder'],item['storedAt'],True)
                if disk.stat().st_size<=0:continue
            except (KeyError,OSError,ValueError):continue
            found.add(label);break
    return found

def current_companies(files,known_names):
    """Accept filing-folder ownership, current scale suppliers or an explicitly labelled field company."""
    found=set()
    for f in files:
        if not isinstance(f,dict) or f.get('container') or f.get('referenceReason') or f.get('attachmentHold'):continue
        raw=f.get('relativePath') or f.get('name')
        if not isinstance(raw,str) or len(raw)>1500:continue
        path=PurePosixPath(raw.replace('\\','/'))
        if path.is_absolute() or '..' in path.parts or not _non_reference(path.parts):continue
        # Browser previews send names only. The scan adds sites after reading the actual scale rows.
        sites=f.get('weighSites',()) if f.get('kind')=='계근자료' else ()
        located_rows=any(isinstance(site,str) and _location(site) for site in sites)
        if not _field_file(path) and not (path.suffix.lower() in DOCS and located_rows):continue
        parts=path.parts[:-1]
        for i,part in enumerate(parts):
            if clean_company(part) and ((i and parts[i-1] in ROOTS)
                   or (i<=1 and (part in known_names or TRADE.search(part)))):
                found.add(part)
                break
        tagged=re.search(r'(?:현장업체|수집업체|원재료업체)\s*[-_:：=]\s*([가-힣A-Za-z0-9(㈜㈲)·& ]{2,40})(?=[,\[\]_-]|$)',path.stem)
        if tagged and (label:=clean_company(tagged[1])):found.add(label)
        # Existing originals use e.g. "수집신청(전주원목 - 전북 임실군 ...)".
        filed=re.search(r'(?:수집(?:허가)?신청(?:서)?|수집신고(?:서)?|증명(?:서)?(?:발급)?신청(?:서)?)\s*\(\s*([^()]{2,44}?)\s+[-–]\s+',path.stem)
        if filed and (label:=clean_company(filed[1])) and (label in known_names or TRADE.search(label)):
            found.add(label)
        if f.get('kind')=='계근자료':
            for name in f.get('weighSuppliers') or ():
                label=clean_company(name)
                if label:found.add(label)
    return found
