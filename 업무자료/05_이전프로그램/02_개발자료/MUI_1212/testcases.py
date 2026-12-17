from pathlib import Path
import os,sys,shutil,re,json,collections,hashlib,zipfile,io,time
orig=Path.home()/'에코에너지원_통합관리_무이1.6'
desktop=Path.home()/'OneDrive'/'Desktop'
sources=desktop/'13.미이용 수집신청서'/'수집신청자료'
ocr=desktop/'22.Mui AI'/'mui17_ocr'
work=Path('MUI_1212').resolve()
root=work/'무이_1.6_루미'
app=root/'app'

sys.path.insert(0,str(app));sys.path.append(str(root/'runtime/packages'));sys.dont_write_bytecode=True
from mui import readers, parcel,companies
data=json.loads((work/'audit.json').read_text('utf8'))
def file(d):return sources/d['rel'] if not d['archive'] else work/'stage'/(str(d['archive'])+'_'+str(d['id'])+d['ext'])
def book(i):return readers.workbook_sheets(file(data[i-1]))

import tempfile,traceback
from mui import pipeline,history,library
os.environ['MUI_LIBRARY']=str(sources)
tmp=Path(tempfile.mkdtemp(prefix='mui-test-'))
store=pipeline.Store(tmp/'보관함')
os.environ['MUI_STORE']=str(store.root)
print('test',tmp.name,flush=True)
donor=orig/'보관함'/'_색인'/'index.json'
if donor.exists():
 (store.root/'_색인').mkdir(exist_ok=True,parents=True)
 shutil.copy2(donor,store.root/'_색인'/'index.json')
log=[]
def test(i,ids):
 desc=dict(id=i,ids=ids)
 try:
  files=[file(data[x-1]) for x in ids]
  a=pipeline.analyze([(p,p.name,p.name) for p in files],'collect',store_root=store.root)
  desc.update(group=[(d.group,d.in_scope) for d in a['docs']],vendor=a['vendor'],site=a['target'].display() if a['target'] else '',source=a['targetWhy'])
  result=pipeline.generate(a,store=store,out_dir=tmp/str(i),options={'receiptDate':'2026-12-12'})
  c=result['case']
  b=readers.workbook_sheets(result['xlsxPath'])
  cells=b['허가신청서']['cells']
  def get(n):return cells.get(n,(None,))[0]
  wanted=['D8','D11','D13','J13','D16','D17','D18','D24','J24','D29','E29','H29','J29','L29','D30','D31']
  desc.update(blank=[n for n in wanted if get(n) in ('',None,'미확인')],linked=bool(c.linked),num=[get(n) for n in ('D24','J24','D29','E29','H29','J29','L29')],nrows=len(c.measure),comps=len(c.comps),blocking=getattr(c,'blocking',[]),errorCells=sum(1 for sh in b.values() for val,_ in sh['cells'].values() if str(val) in ('#REF!','#VALUE!','#N/A','#DIV/0!','#NAME?','#NUM!')),archive=result.get('verify',{}))
  if data[i-1].get('site'):
   ref=book(i)['허가신청서']['cells']
   k='D15' if i in [99,106] else 'D17'
   h=ref.get(k,(None,))[0]
   desc['holderSame']=bool(h and get('D17') and re.sub(r'\s+','',str(h))==re.sub(r'\s+','',str(get('D17'))))
  print(i,desc['site'],desc['blank'],desc['linked'],desc['nrows'],desc['comps'],desc['errorCells'],flush=True)
 except Exception as e:
  desc['err']=traceback.format_exc()[-1400:];print(i,'err',str(e)[:80],flush=True)
 log.append(desc)
 (work/'testresult.json').write_text(json.dumps(log,ensure_ascii=False,default=str),encoding='utf-8')
groups={99:[101,102],106:[108,109],111:[113,114],180:[177,178],207:[204,205],230:[228],149:[147,150,151]}
if len(sys.argv)>1:groups={k:groups[k] for k in map(int,sys.argv[1:])}
for i,ids in groups.items():test(i,ids)
