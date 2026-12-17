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

import tempfile,threading,urllib.request,urllib.parse,traceback
tmp=Path(tempfile.mkdtemp(prefix="mui-http-"))
os.environ["MUI_STORE"]=str(tmp/'store')
os.environ["MUI_LIBRARY"]=str(tmp/'samples')
(tmp/'samples').mkdir()
import server
server.WORK=tmp/'work'
server.WORK.mkdir()
server.Handler.log_message=lambda *args:None
http=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
threading.Thread(target=http.serve_forever,daemon=True).start()
base='http://127.0.0.1:'+str(http.server_port)
def request(path,data=None,method=None):
 h={'X-Mui':'1'}
 if data is not None and not isinstance(data,bytes):
  h['Content-Type']='application/json'
  data=json.dumps(data).encode('utf-8')
 from http.client import HTTPConnection
 conn=HTTPConnection('127.0.0.1',http.server_port,timeout=100)
 conn.request(method or ('POST' if data is not None else 'GET'),path,body=data,headers=h)
 r=conn.getresponse()
 body=r.read()
 if r.status!=200:raise ValueError(str(r.status)+' '+body.decode()[:90])
 return json.loads(body) if 'json' in r.headers.get('Content-Type','') else body
if 'preview' in sys.argv:
 print(base,flush=True)
 (work/'preview_port.txt').write_text(base)
 for _ in range(300):
  if (work/'endpreview').exists():break
  time.sleep(1)
 http.shutdown()
 sys.exit()
for url in ('/api/boot','/api/meta','/api/home','/api/mgmt','/api/intake/state','/api/ping'):
 j=request(url)
 print(url,j.get('version') or list(j)[:3],flush=True)
new=lambda:request('/api/session',{})['session']
sid=new()
def put(sid,filename,data):
 return request('/api/upload?'+urllib.parse.urlencode(dict(session=sid,name=filename)),data,'PUT')
f=file(data[227])
print('selected',f.name[:20],flush=True)
buf=io.BytesIO()
with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:z.write(f,'현장자료/'+f.name)
assert len(put(sid,'현장.zip',buf.getvalue())['added'])==1
assert len(put(sid,f.name,f.read_bytes())['added'])==0
case=dict(session=sid,mode='collect',receiptDate='2026-12-12')
p=request('/api/analyze',case)
print('permit',p['site'],p['inScope'],flush=True)
out=request('/api/generate',case)
print('generated',out['xlsxName'],out.get('verify'),len(out.get('blocking',[])),flush=True)
wb=readers.workbook_sheets(out['xlsxPath'])
g=lambda ref:wb['허가신청서']['cells'][ref][0]
assert g('D17') and g('J24')==735 and abs(g('H29')-111.06088525)<0.001
s2=new()
from openpyxl import Workbook
b=Workbook()
site='임실군 삼계면 세심리 산79'
for row in [['계량일자','차량번호','실중량','소재지'],['2026-12-01','가상01',1000,site],['2026-12-02','가상02',2000,site],['합계',None,3000,None]]:b.active.append(row)
by=io.BytesIO();b.save(by)
put(s2,'계근표.xlsx',by.getvalue())
c2=dict(session=s2,mode='cert',vendor='전주원목',target=site,receiptDate='2026-12-12')
out2=request('/api/generate',c2)
print('cert',out2['xlsxName'],[(k,v) for k,v in out2['stats'].items() if 'weigh' in k.lower()],len(out2['attachments']),flush=True)
assert len(out2['attachments'])==1 and out2['stats']['weighTotalT']==3
print('API OK',flush=True)
http.shutdown()
