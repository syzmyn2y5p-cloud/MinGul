"""수집허가 신청서의 현장 공문과 실제 신청업체의 원목생산업 등록증."""
from collections import defaultdict
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json
import re
from PIL import Image

from certfill import _reduced_pil
from collect_original import digest
from vendors import normal
from reader import _PDF_LOCK

HERE=Path(__file__).resolve().parent
REGISTERS=json.loads((HERE/'collect_register_sources.json').read_text(encoding='utf8'))
IMAGE_TYPES={'.jpg','.jpeg','.png','.bmp','.tif','.tiff','.webp'}
REGISTER_LABEL=re.compile(r'(?:원목|목재)생산업.{0,10}(?:등록|허가)|원목생산업')
OFFICIAL=re.compile(r'신고수리|신고.?수리증|입목벌채.{0,6}허가|벌채허가|산림사업.{0,5}허가|산림경영계획.{0,12}(?:인가|수리)|허가통보|허가알림|허가증|허가공문|허가통지')
OFFICIAL_FILE=re.compile(r'공문|인가서|허가서|수리증|허가증|허가알림|허가통보|허가통지|신고수리|인가알림')
def compact(value):return re.sub(r'\s+','',str(value or ''))

def applicant_company(data):
    if data.get('_applicantBasis')=='forest':return '포레스트'
    if data.get('_applicantBasis')=='vendor' and data.get('_fieldVendor'):return normal(data['_fieldVendor'])
    person=normal(data.get('applicant'))
    for row in REGISTERS:
        if normal(row['company'])==person:return normal(row['company'])
    return person

def parcel_test(site):
    from extract import parcel_anchor
    parcel=parcel_anchor(str(site or ''))
    if not parcel:return None
    match=re.fullmatch(r'(.+?)\s+(산)?(\d+(?:-\d+)?)',parcel)
    if not match:return None
    locality,mountain,number=match.groups()
    return re.compile(re.escape(compact(locality))+('산' if mountain else '')+re.escape(number)+r'(?![0-9-])')

def pdf_texts(path):
    import pypdfium2 as pdf
    with _PDF_LOCK, pdf.PdfDocument(path) as doc:
        for page in doc:
            try:
                text=page.get_textpage()
                try:yield text.get_text_bounded()
                finally:text.close()
            finally:page.close()

def preview(path,page=1):
    if path.suffix.lower() in IMAGE_TYPES:
        with Image.open(path) as pic:return _reduced_pil(pic).getvalue()
    import pypdfium2 as pdf
    with _PDF_LOCK, pdf.PdfDocument(path) as doc:
        p=doc[page-1]
        try:
            width,height=p.get_size()
            bitmap=p.render(scale=min(2.2,1800/max(width,height)))
            try:return _reduced_pil(bitmap.to_pil()).getvalue()
            finally:bitmap.close()
        finally:p.close()

def ocr_text(path):
    from reader import read_file
    grouped=defaultdict(list)
    for item in read_file(path):
        if not item.get('text'):continue
        m=re.search(r'(\d+)\s*쪽',item.get('loc',''))
        grouped[int(m[1]) if m else 1].append(item['text'])
    return {n:'\n'.join(rows) for n,rows in grouped.items()}

def choose_permit(item,path,data,notes):
    label=item.get('name',path.name);name=compact(label)
    if path.suffix.lower()!='.pdf' and path.suffix.lower() not in IMAGE_TYPES:return
    if REGISTER_LABEL.search(name):return
    if not OFFICIAL_FILE.search(name) and not item.get('category')=='permit':return
    if re.search(r'기초자료|설계서|조사서|수량표|신청서|위임장|세금계산서|기발급',name) and not OFFICIAL_FILE.search(name):return
    # A previous biomass collection permit belongs to the completed case, rather
    # than the forest harvesting permission supporting a fresh collection filing.
    if re.search(r'미이용.{0,12}수집(?:변경)?허가',name):return
    matcher=parcel_test(data.get('site'))
    full=compact(data.get('site'))
    if not full:return
    current_no=re.sub(r'[-–—\s]','',str(data.get('harvestNo') or ''))
    def choose(pages):
        ranks=[]
        acts=any(OFFICIAL.search(compact(s)) for s in pages.values())
        if matcher and not any(matcher.search(compact(s)) for s in pages.values()):return 0
        for n,page in pages.items():
            body=compact(page)
            same_parcel=(matcher.search(body) if matcher else full in body)
            same_doc=bool(current_no and len(current_no)>=5 and current_no in re.sub(r'[-–—]','',body))
            if not (acts and (same_parcel or same_doc)):continue
            if not matcher and not same_doc and not any(word in body for word in ('주소','소재지','위치','인가','허가')):continue
            # A detailed permit with the target parcel is more suitable than its transmittal.
            score=8*bool(same_parcel)+3*bool(OFFICIAL.search(body))+2*bool(same_doc)+bool(re.search(r'산림소재지|벌채면적|허가번호|수리증',body))
            ranks.append((score,-n))
        return -max(ranks)[1] if ranks else 0
    if path.suffix.lower()=='.pdf':
        pages=dict(enumerate(pdf_texts(path),1))
    else:pages={1:''}
    chosen=choose(pages)
    if not chosen and not any(len(compact(t))>100 for t in pages.values()):chosen=choose(ocr_text(path))
    if not chosen:
        notes.append(label+' · 허가 공문의 현장 소재지·허가번호를 대조하지 못해 첨부원본에 보관했습니다.')
        return
    total=len(pages)
    item['_collectionPreview']={'sheet':'기타첨부','page':chosen,'pages':total}
    if total>1:
        notes.append(f'{label} · 기타첨부에는 해당 현장의 허가·신고수리 내용이 있는 {chosen}쪽을 넣었습니다. 전체 {total}쪽은 첨부원본에 있습니다.')
    return chosen,total

def registration_claim(text,company):
    """Require a checked business class (or exclusive title) plus the printed firm."""
    raw=compact(text)
    if not re.search(r'등록증|등록을증명',raw):return False
    selected=re.search(r'(?:[√✓✔☑]|[\[(](?:v|V|∨|O|○)[\])])[\])]?원목생산업',raw)
    unique='원목생산업' in raw and '제재업' not in raw and '목재수입유통업' not in raw
    if not (selected or unique):return False
    s=normal(raw)
    # Require the legal name at the business-name line. An address, reference
    # or a recipient's name elsewhere in the scan does not prove the holder.
    m=re.search(r'(?:법인명.{0,7}?상호|상호|업체명)[)）:：]*(.{1,85})',s)
    if not m:return False
    candidate=re.split(r'대표|사업자번호|생년월일|[1-9][.．]',m[1],maxsplit=1)[0]
    return candidate.strip('㈜() :')==normal(company)

def registered_page(path,company,record):
    if record and normal(record['company'])==company and not record.get('sheet'):
        return 1
    if record:return None
    pages=dict(enumerate(pdf_texts(path),1)) if path.suffix.lower()=='.pdf' else {1:''}
    result=[num for num,txt in pages.items() if registration_claim(txt,company)]
    if not result:result=[num for num,txt in ocr_text(path).items() if registration_claim(txt,company)]
    return result[0] if len(result)==1 else None

def sample_image(path,rec):
    from cert_documents import pictures
    for sheet,raw in pictures(path,[]):
        if sheet==rec['sheet'] and sha256(raw).hexdigest()==rec['imageHash']:
            with Image.open(BytesIO(raw)) as pic:
                suffix={'JPEG':'.jpg','PNG':'.png','BMP':'.bmp','TIFF':'.tif'}.get(pic.format)
                if suffix:return raw,suffix
    return None

def register_evidence(path,rec,label):
    if rec.get('sheet'):
        got=sample_image(path,rec)
        if not got:return None
        raw,suffix=got
        with Image.open(BytesIO(raw)) as img:jpeg=_reduced_pil(img).getvalue()
        source=label+' · '+rec['sheet']
    else:
        suffix=path.suffix.lower();raw=path.read_bytes()
        jpeg=preview(path);source=label+' · 1쪽'
    name=rec['company']+' 원목생산업 등록증'+suffix
    return (jpeg,{'name':name,'bytes':raw,'sha256':sha256(raw).hexdigest(),'source':source})

def register(attachments,data,company,notes):
    from vendors import desktops
    by_hash={r['sha256']:r for r in REGISTERS}
    direct=[];embedded=[];unconfirmed=[]
    for item in attachments:
        file=Path(item['path']);name=str(item.get('name',file.name))
        ext=file.suffix.lower()
        if not file.is_file():continue
        if ext in {'.xlsx','.xls','.xlsm'}:
            rec=by_hash.get(item.get('sha256') or digest(file))
            if rec and rec.get('sheet') and normal(rec['company'])==company:
                embedded.append((file,rec,name))
            elif re.search(r'신청|수집신고|등록증',compact(name)) and any(r.get('imageHash') and normal(r['company'])==company for r in REGISTERS):
                from cert_documents import pictures
                known={r['imageHash']:r for r in REGISTERS if r.get('imageHash') and normal(r['company'])==company}
                for loc,raw in pictures(file,[]):
                    if '원목생산업' not in compact(loc.split(' · ')[0]):continue
                    match=known.get(sha256(raw).hexdigest())
                    if match:embedded.append((file,{**match,'sheet':loc},name))
            continue
        if ext!='.pdf' and ext not in IMAGE_TYPES:continue
        if not REGISTER_LABEL.search(compact(name+' '+str(item.get('kind','')))):continue
        rec=by_hash.get(item.get('sha256') or digest(file))
        if rec and normal(rec['company'])!=company:
            notes.append(name+' · 등록증의 업체가 신청인과 달라 첨부원본에 보관했습니다.')
            continue
        n=registered_page(file,company,rec)
        if n:
            marker=(rec.get('edition') if rec else None) or item.get('sha256') or digest(file)
            if marker not in [x[0] for x in direct]:direct.append((marker,item,file,name,n))
        else:unconfirmed.append(name)
    if len(direct)==1:
        _,item,file,name,n=direct[0]
        item['_collectionPreview']={'sheet':'원목생산업','page':n}
        return name,n,preview(file,n)
    if len(direct)>1:
        notes.append('동일 신청업체 등록증이 서로 다른 파일로 첨부되었습니다. 사용할 등록증을 한 건 선택하세요.')
        return
    if unconfirmed:
        notes.append('첨부 등록증의 신청업체·원목생산업 구분을 확인하세요. ' + ', '.join(unconfirmed))
        return
    matched=[r for r in REGISTERS if normal(r['company'])==company]
    for rec in matched:
        if rec.get('portable'):
            candidates=[HERE.parent/rec['portable']]
        else:candidates=[root/rec['path'] for root in desktops()]
        for file in candidates:
            if file.is_file() and digest(file)==rec['sha256']:
                embedded.append((file,rec,file.name));break
    for file,rec,label in embedded:
        evidence=register_evidence(file,rec,label)
        if evidence:
            jpeg,proof=evidence
            data['_collectionRegistryEvidence']=proof
            notes.append('원목생산업 등록증 · '+proof['source']+' · 신청업체 일치 확인. SHA-256 '+proof['sha256'])
            return rec['company']+' 원목생산업 등록증',1,jpeg
    notes.append('신청업체의 원목생산업 등록증을 원문에서 대조할 수 없어 해당 칸을 비웠습니다.')

def load_previews(parts,attachments,data,notes):
    result=defaultdict(list);num=0
    active=[a for a in attachments if isinstance(a,dict) and a.get('path') and not any(a.get(k) for k in ('attachmentHold','referenceReason','container','mixedBatch'))]
    def add(tab,label,page,raw):
        nonlocal num
        num+=1;target=f'xl/media/case{num}.jpeg'
        with Image.open(BytesIO(raw)) as img:size=img.size
        parts[target]=raw;result[tab].append(('',label,page,size,target))
    seen=set()
    for item in active:
        file=Path(item['path'])
        if not file.is_file():continue
        try:
            selected=choose_permit(item,file,data,notes)
            if not selected:continue
            n,count=selected;source=(digest(file),n)
            if source in seen:continue
            seen.add(source)
            label=str(item.get('name') or file.name)
            if count>1:label+=f' (전체 {count}쪽은 첨부원본)'
            add('기타첨부',label,n,preview(file,n))
        except (ValueError,OSError,RuntimeError) as exc:
            notes.append(file.name+' · 허가공문은 첨부원본을 확인하세요 ('+type(exc).__name__+').')
    company=applicant_company(data)
    if company:
        try:
            selected=register(active,data,company,notes)
            if selected:add('원목생산업',*selected)
        except (ValueError,OSError,RuntimeError) as exc:
            notes.append('원목생산업 등록증을 읽을 수 없어 첨부원본을 확인해야 합니다 ('+type(exc).__name__+').')
    return result
