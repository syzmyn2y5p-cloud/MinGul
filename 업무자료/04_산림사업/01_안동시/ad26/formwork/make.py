import zipfile,pathlib,lxml.etree as X
p=pathlib.Path('ad26'); z=zipfile.ZipFile(next(p.glob('*제안요청서.hwpx'))); root=X.fromstring(z.read('Contents/section0.xml'))
def tx(e):return ''.join(e.itertext()).strip()
def xml(e):return X.tostring(e,encoding='unicode').split('xmlns:')[0]+X.tostring(e,encoding='unicode').split('xmlns:')[-1].split('>',1)[-1]
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from collections import Counter
import re
from hashlib import sha256
out=p/'forms'; work=p/'formwork'
hp='{'+root.nsmap['hp']+'}'
companies=[
 dict(short='포레스트',name='포레스트 주식회사',rep='김보미',addr='전북특별자치도 남원시 쑥고개로 138-81, 1층(어현동)',corp='211111-0008748',biz='185-81-03796',tel='010-8634-2019',fax='070-7500-8484',office='남원세무서',trade='제조업, 도매 및 소매업',date='2025년 10월',capital='300,000,000원',
 hist=[('2025. 10. 01.','회사 설립','법인등기'),('2025. 10. 10.','사업 개시','사업자등록증'),('2025. 11. 10.','목재생산업 제재업 제4종 등록증 발급','군산시'),('2026. 02. 02.','남원시로 본점 이전','법인등기')]),
 dict(short='에코에너지원',name='에코에너지원 주식회사',rep='유성민',addr='서울특별시 강남구 언주로 514, 7층(역삼동, 힐헤븐빌딩)',corp='211111-0047268',biz='181-86-00472',tel='063-772-7001',fax='02-6956-7329',office='역삼세무서',trade='제조업(우드칩, 톱밥) 외',date='2016년 6월',capital='8,050,000,000원',
 hist=[('2016. 06. 08.','회사 설립','법인등기'),('2016. 10. 01.','본점 사업 개시','사업자등록증'),('2017. 04. 14.','에코에너지원 주식회사로 상호 변경','법인등기'),('2020. 11. 17.','목재생산업 제재업 제4종 등록증 발급','남원시'),('2024. 02. 01.','강남구 언주로 514, 7층으로 본점 변경','법인등기')])
]
page_starts=[334,337,342,363,387,399,408,423,428,437,447,452,455,485,510,515]
def encode(e):return X.tostring(e,encoding='UTF-8',xml_declaration=True,standalone=True)
def ratio(a,b):return '{:,.2f}%'.format((Decimal(a)*100/Decimal(b)).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP))
def run(comp,lo,hi,label,ident=False):
 h=X.fromstring(z.read('Contents/header.xml'))
 sec=deepcopy(root)
 refs={};log=[]
 def compact(run,points):
  src=run.get('charPrIDRef')
  k=(src,points)
  if k not in refs:
   arr=h.find('.//{*}charProperties')
   ch=deepcopy(arr.find('{*}charPr[@id="'+src+'"]'))
   new=str(max(int(x.get('id')) for x in arr)+1)
   ch.set('height',str(int(points*100)));ch.set('id',new)
   arr.append(ch);arr.set('itemCnt',str(len(arr)));refs[k]=new
  run.set('charPrIDRef',refs[k])
 def cell(n,r,c):
  for tc in sec[n].findall('.//{*}tc'):
   a=tc.find('{*}cellAddr')
   if int(a.get('rowAddr'))==r and int(a.get('colAddr'))==c:return tc
  raise ValueError((n,r,c))
 def para(pp,value,pt=None):
  runs=pp.findall(hp+'run');t=pp.findall('.//{*}t')
  if t:
   first=t[0];r=first.getparent()
   for x in t[1:]:x.text=None
  else:
   r=runs[0];first=X.SubElement(r,hp+'t')
  first.text=value
  if pt:compact(r,pt)
  for cache in pp.findall(hp+'linesegarray'):pp.remove(cache)
 def put(n,r,c,value,pt=None,pi=0):
  tc=cell(n,r,c);sub=tc.find(hp+'subList');pp=sub.findall(hp+'p')[pi]
  log.append([n,r,c,pi,tx(pp),value]);para(pp,value,pt)
 def putp(n,val,pt=None):
  log.append([n,'','','',tx(sec[n]),val]);para(sec[n],val,pt)
 if lo==334:
  a=comp;name=a['name'];rep=a['rep'];corp=a['corp'];addr=a['addr'];tel=a['tel']
  for nr,rd,cd,cc,ct in [(336,2,2,5,5),(449,1,2,4,4),(454,1,2,4,4)]:
   put(nr,rd,cd,name,11)
   put(nr,rd,cc,corp,10.5)
   put(nr,rd+1,cd,addr,9.5)
   put(nr,rd+1,ct,tel,10.5)
   put(nr,rd+2,cd,rep)
  put(336,9,0,'                     신청인(회사명)   '+name,12,4)
  put(336,9,0,'                     대 표 자          '+rep+'          (인)',12,5)
  put(340,0,2,rep);put(340,1,2,addr,11);put(340,2,2,name,10.5);put(340,2,4,tel,11)
  put(340,6,0,'                       대표자 :  '+rep+'       (인)',13,4)
  for idx,(t,pt) in enumerate([('  업 체 명 : '+name,13),('  주    소 : '+addr,11),('  대 표 자 : '+rep,13)]):put(346,1,1,t,pt,idx)
  putp(357,'대표자 :     '+rep+'       (인)(등록인감)')
  putp(382,name)
  for r,c,value,pt in [(0,1,name,11),(0,3,rep,12),(1,1,addr,9.5),(1,3,a['office'],11),(2,1,tel,11),(2,3,a['fax'],11),(3,1,a['biz'],11),(3,3,a['trade'],10.5),(4,1,'목재생산업 등록증(제재업 제4종)',12),(5,3,a['date'],11),(6,1,a['capital'],12)]:put(392,r,c,value,pt)
  for row,content in enumerate(a['hist'],1):
   for c,x in enumerate(content):put(396,row,c,x,11)
  put(402,0,0,'□ 회사명 : '+name)
  if a['short']=='포레스트':
   assets,equity,debt,current_debt,current_assets,sales=(336567346,304171083,32396263,21412470,326567346,24572000)
   assert assets==equity+debt
   put(402,1,1,'2025년도')
   for rr,num in enumerate([assets,equity,debt,current_debt,current_assets,sales],2):put(402,rr,1,f'{num:,}')
   put(402,9,1,ratio(equity,assets));put(402,10,1,ratio(current_assets,current_debt))
  for rr,cc,val,pt in [(0,2,name,11),(0,10,rep,12),(1,2,addr,9),(1,10,tel,10.5),(2,2,a['biz'],11),(2,10,'안동시 산림과',11)]:put(426,rr,cc,val,pt)
  for idx,(val,pt) in enumerate([(name,13),(rep+'             (인)',13),(addr,10.5),(corp,12),(tel,12)],1):put(444,idx,2,val,pt)
  put(449,4,0,'                   대표자성명     '+rep+'       인(사용인감)',13,7)
  put(454,4,0,'                   대표자 성명    '+rep+'       인(사용인감)',13,5)
  putp(480,'서 약 자 : '+name+'    대표자  '+rep+'   (인)',13)
 if lo<=485<hi:putp(504,comp['name'] if ident else '')
 first=sec[lo]
 for x in reversed(root[0].findall(hp+'run')):first.insert(0,deepcopy(x))
 for ind in page_starts:
  if lo<=ind<hi:sec[ind].set('pageBreak','0' if ind==lo else '1')
 for node in list(sec)[hi:]:sec.remove(node)
 for node in list(sec)[:lo]:sec.remove(node)
 meta=X.fromstring(z.read('Contents/content.hpf'))
 meta.find('.//{*}title').text='일반지역 산불피해목 벌채사업 벌채산물 처리'
 for item in meta.findall('.//{*}meta'):
  if item.get('name') in ['creator','lastsaveby','subject','description','keyword']:item.text=None
 settings=X.fromstring(z.read('settings.xml'));caret=settings.find('.//{*}CaretPosition');caret.set('paraIDRef','0');caret.set('pos','0')
 preview='\r\n'.join(tx(q) for q in sec if tx(q))[:1700]
 replace={'Contents/section0.xml':encode(sec),'Contents/header.xml':encode(h),'Contents/content.hpf':encode(meta),'settings.xml':encode(settings),'Preview/PrvText.txt':preview.encode('utf-8')}
 target=out/(label+'.hwpx')
 with zipfile.ZipFile(target,'w') as pack:
  for item in z.infolist():
   if item.filename=='Preview/PrvImage.png':continue
   data=replace.get(item.filename,z.read(item.filename));pack.writestr(deepcopy(item),data)
 with zipfile.ZipFile(target) as final:
  assert final.testzip() is None
  for nm in final.namelist():
   if nm.endswith(('.xml','.hpf','.rdf')):X.fromstring(final.read(nm))
  fsec=X.fromstring(final.read('Contents/section0.xml'))
  assert len(fsec)==hi-lo and len(fsec.findall('.//{*}secPr'))==1
  assert len(fsec.findall('.//{*}tbl'))==sum(len(c.findall('.//{*}tbl')) for c in list(root)[lo:hi])
  assert [tuple(e.attrib.items()) for s in fsec for e in s.findall('.//{*}cellAddr')]==[tuple(e.attrib.items()) for s in list(root)[lo:hi] for e in s.findall('.//{*}cellAddr')]
  if lo==334:
   assert comp['name'] in tx(fsec) and comp['corp'] in tx(fsec) and comp['biz'] in tx(fsec)
   assert '39,500' not in tx(fsec)
   if comp['short']=='포레스트':assert '90.37%' in tx(fsec) and '1,525.13%' in tx(fsec)
   for i in [412,433,440]:
    assert tx(fsec[i-lo])==tx(root[i])
   assert '신청 지구명' in tx(fsec[2])
  if lo==485 and not ident:
   assert all(k not in tx(fsec) for a in companies for k in [a['name'],a['rep'],a['biz'],a['corp']])
  print(label,len(log),len(fsec.findall('.//{*}tbl')),len(fsec.findall('.//{*}tc')),target.stat().st_size)
 (work/(label+'.tsv')).write_text('\n'.join('\t'.join(str(v) for v in row) for row in log),encoding='utf-8-sig')
for c in companies:
 run(c,334,510,'서식01~14_'+c['short']+'_기본정보입력')
 run(c,485,510,'서식14_'+c['short']+'_기명표지_발주처확인후사용',True)
run(None,485,510,'서식14_정성평가_무기명표지')
run(None,515,524,'서식16_산불피해목_생산재_매각대행계약서_원문예시')

