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

from mui import history,classify
def role(d):
 name=Path(d['rel']).name
 if d['type']=='기초 엑셀':
  return 'design'
 if d['type']=='수집 작성본' or d['ext']=='.zip':
  return
 if re.search('공문|신고수리|허가증|허가위임장|인가서|사업시행|매각통지',name):
  return 'both' if re.search('기초|재적|야장|조사서|설계',name) else 'permit'
 if re.search('수집신고|수집허가 신청|위임장|계약서|등록증|사진|증명서',name):
  return
 if re.search('설계|재적|기초|조사|소반|야장|수량|사업계획|수종|산림조사',name):return 'design'
 if d['type']=='허가·승인 공문':return 'permit'
 if d['type']=='설계·조사서':return 'design'
db=[]
for d in data:
 if d['type']!='수집 작성본' or d.get('archive') or not d.get('site'):continue
 site=parcel.parse(d['site'])
 if not site:continue
 firms=companies.find(d['folder'].split('\\')[0]) or d['applicant']
 if len(firms)!=1:continue
 entries={x['sha']:role(x) for x in data if x['folder']==d['folder'] and role(x) and not x['archive']}
 if not entries:continue
 db.append(dict(path=history.relative_key(d['rel']),sha=d['sha'],vendor=firms[0],site=site.display(),sources=entries))
(app/'data/source_index.json').write_text(json.dumps(db,ensure_ascii=False),encoding='utf8')
print('index',len(db),len(set(x['sha'] for x in db)),collections.Counter(tuple(sorted(set(x['sources'].values()))) for x in db))
for r in db:
 if any(name in r['site'] for name in ['마포리','신창동','문흥동','진서리','이인리','수홍리','노촌리']):print(r['site'],list(r['sources'].values()))
