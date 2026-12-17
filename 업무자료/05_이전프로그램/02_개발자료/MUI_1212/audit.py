from pathlib import Path
import os,sys,shutil,re,json,collections,hashlib,zipfile,io,time
orig=Path.home()/'에코에너지원_통합관리_무이1.6'
desktop=Path.home()/'OneDrive'/'Desktop'
sources=desktop/'13.미이용 수집신청서'/'수집신청자료'
ocr=desktop/'22.Mui AI'/'mui17_ocr'
work=Path('MUI_1212').resolve()
root=work/'무이_1.6_루미'
app=root/'app'

sys.dont_write_bytecode=True
sys.path.insert(0,str(app))
sys.path.append(str(root/'runtime'/'packages'))
from mui import readers,parcel,companies,classify
from lxml import etree as ET
import pypdfium2 as pdf
staging=work/'stage'
staging.mkdir(exist_ok=True)
seen={}
data=[]
cache={}
for f in (ocr/'out').glob('*.json'):
 a=json.loads(f.read_text('utf-8-sig'))
 cache[a['sha256'].lower()]=a
def parse_book(path,item):
 sheets=readers.workbook_sheets(path)
 item['sheets']=[]
 item['qty']=[]
 item['type']='기초 엑셀'
 for n,d in sheets.items():
  cells=d['cells']
  def get(k):
   v=cells.get(k,(None,))[0]
   if v is None or isinstance(v,(str,int,float)):return v
   return str(v)[:10]
  item['sheets'].append([n,d['state'],len(cells),sum(bool(v[1]) for v in cells.values()) if path.suffix.lower()!='.xls' else None,sum(str(v[0]) in ('#DIV/0!','#N/A','#VALUE!','#REF!','#NUM!','#NAME?','#NULL!') for v in cells.values())])
  if n.strip()=='허가신청서':
   item.update(type='수집 작성본',site=get('D18'),authority=get('D11'),permit=bool(get('D13')),date=get('J13'),holder=bool(get('D17')),applicant=companies.find(str(get('D8') or '')),area=get('D24'),count=get('J24'),collection=get('D29'),vol=get('E29'),tons=get('H29'),con=get('J29'),broad=get('L29'),period=get('D30'),purpose=any(re.search(r'[✓✔■☑√∨●Vv]',str(get('D'+str(i)))) for i in range(19,23)))
  if '예정수량조사서' in n:
   item.update(surveyVol=get('V12'),surveyCount=get('T12'),surveyArea=get('H12'),surveyT=get('O31'))
  if get('E2')=='수종' and '본수' in str(get('H2')):
   rows=[]
   for i in range(4,1500):
    if '합계' in str(get(f'E{i}')).replace(' ','') or '수량 요약' in str(get(f'E{i}')):break
    if get(f'E{i}') and isinstance(get(f'H{i}'),(int,float)) and get(f'H{i}')>0 and isinstance(get(f'F{i}'),(int,float)) and isinstance(get(f'G{i}'),(int,float)):
     rows.append([i]+[get(k+str(i)) for k in 'EFGHIJLMNOQRSTUV'+'W'])
   item['qty'].append(dict(name=n,rows=rows))
 item['pages']=len(sheets)
 item['status']='시트 판독'
def inspect(path,rel,archive=None):
 raw=path.read_bytes()
 sha=hashlib.sha256(raw).hexdigest()
 ext=path.suffix.lower()
 it=dict(id=len(data)+1,rel=rel,folder=str(Path(rel.split(' → ')[0]).parent),sha=sha,ext=ext,archive=archive,size=len(raw),type=ext[1:].upper(),status='목록',pages=0)
 if sha in seen:
  it.update({k:v for k,v in seen[sha].items() if k not in it},duplicate=seen[sha]['id'])
  data.append(it)
  return
 data.append(it)
 seen[sha]=it
 try:
  if ext in ('.xls','.xlsx','.xlsm'):parse_book(path,it)
  elif ext=='.pdf':
   doc=pdf.PdfDocument(raw)
   texts=[]
   for p in doc:
    t=p.get_textpage()
    texts.append(t.get_text_range())
    t.close()
    p.close()
   doc.close()
   tc=sum(len(re.sub(r'\s','',s))>29 for s in texts)
   it.update(pages=len(texts),textpages=tc,status='문자층 전체' if tc==len(texts) else '문자층 일부' if tc else '스캔',ocr=sha in cache)
   it['type']=classify.GROUPS[classify.classify(Path(rel).name,' '.join(texts))[0]]
  elif ext=='.hwpx':
   with zipfile.ZipFile(path) as z:
    pages=[k for k in z.namelist() if re.fullmatch(r'Contents/section\d+.xml',k)]
    it['status']='본문 판독' if any(''.join(ET.fromstring(z.read(p)).itertext()).strip() for p in pages) else '본문 없음'
  elif ext=='.zip':
   with zipfile.ZipFile(path) as z:
    it['status']='목록·내용 판독'
    for k in z.infolist():
     if k.is_dir():continue
     name=k.filename
     if not k.flag_bits&0x800:
      try:name=name.encode('cp437').decode('cp949')
      except UnicodeError:pass
     dest=staging/(str(it['id'])+'_'+str(len(data)+1)+Path(name).suffix.lower())
     dest.write_bytes(z.read(k))
     inspect(dest,rel+' → '+name,it['id'])
  elif ext=='.hwp':it['status']='HWP 본문 별도'
  else:
   from PIL import Image
   with Image.open(path) as im:im.verify()
   it.update(status='이미지 검사',ocr=sha in cache)
 except Exception as e:
  it['status']='오류 '+str(type(e).__name__)
  print('fail',it['id'],str(e)[:80],flush=True)
for i,f in enumerate(sorted(sources.rglob('*'))):
 if f.is_file():inspect(f,str(f.relative_to(sources)))
 if i%100==0:print(i,flush=True)
(work/'audit.json').write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
print(len(data),len(seen),collections.Counter(d['status'] for d in data))
