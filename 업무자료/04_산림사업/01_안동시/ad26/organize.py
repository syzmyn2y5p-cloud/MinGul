from hwpbase import *
import hashlib
from zipfile import ZipFile
import csv
def copy(src,folder,name=None):
 folder.mkdir(parents=True,exist_ok=True)
 target=folder/(name or src.name)
 shutil.copyfile(src,target)
 assert target.read_bytes()==src.read_bytes()
def split(path,section,hd0,lo,hi,title,addtoc=False):
 r=cleared()
 seq=[cp(n) for n in section[lo:hi]]
 for p in seq:r.append(p)
 if lo!=0:header(r[0])
 hdr=cp(hd0)
 if addtoc:
  titlepr=parastyle(hdr,'CENTER',170,1500);itempr=parastyle(hdr,'LEFT',180,720)
  bold=charstyle(hdr,1500,True);plain=charstyle(hdr,1300)
  toc=[para('목    차',titlepr,bold,'1')]
  for t in ['1. 회사의 일반현황 및 등록 증빙  (서식 5)','2. 경영상태 및 최근 확정 재무제표  (서식 6)','3. 사업수행실적과 건별 실적증명서  (서식 7·8)','4. 파쇄장비 소유 증빙','5. 본 사업 파쇄장비 투입계획서','6. 파쇄장과 집재장 확보 증빙','7. 신인도 및 근거서류  (서식 9)','8. 신용평가등급 확인서','9. 제안금액서와 산출내역 및 근거  (서식 10)','10. 제안서 제출 서약서  (서식 11)']:toc.append(para(t,itempr,plain))
  for i,p in enumerate(toc):r.insert(24+i,p)
 export(path,r,title,hdr)
 assert len(r.findall('.//{*}secPr'))==1 and len(r.findall('.//{*}pageNum'))==1
 assert len(r.findall('.//{*}tc'))==sum(len(n.findall('.//{*}tc')) for n in section[lo:hi])
cop=dest/'공고_원문'
for src in ROOT.glob('일반지역*hwpx'):
 key='01' if '모집 공고' in src.name else '02' if '제안요청서' in src.name else '03'
 copy(src,cop,key+'_'+src.name.split('사업자 ')[1])
for company,folder,code in [('포레스트','forest','A'),('에코에너지원','eco','B')]:
 name=code+'_'+company
 with ZipFile(next((ROOT/'forms').glob('서식01*'+company+'*'))) as source:
  sec=X.fromstring(source.read('Contents/section0.xml'));hdr=X.fromstring(source.read('Contents/header.xml'))
  base=dest/d2/name
  for n,lo,hi in [('01_서식1_사업참가신청서',0,3),('01-1_서식2_대리접수시_위임장',3,8),('05_서식3_사용인감_사용시',8,29),('07-01_서식4~8_표지_목차_현황_실적',29,94),('07-08_서식9_신인도',94,103),('07-10_서식10_제안금액서',103,113),('07-11_서식11_제안서제출서약서',113,118),('10_서식12_보안서약서',118,121),('11_서식13_청렴계약이행서약서',121,151)]:
   destfolder=base if lo<118 else dest/d5/name
   split(destfolder/(n+'_'+company),sec,hdr,lo,hi,n+'  '+company,lo==29)
 for src in (ROOT/folder).glob('*.pdf'):
  if src.name.startswith('03-2'):copy(src,dest/d6/'에코에너지원_남원지점')
  elif '인감증명서' in src.name:continue
  elif 'SGC' in src.name:copy(src,dest/d6/'포레스트_납품참고')
  elif src.name.startswith('02_'):copy(src,base,src.name.replace('.pdf','_주소확인.pdf'))
  else:copy(src,base)
 for src in (ROOT/'forms').glob('서식14_'+company+'*'):
  copy(src,dest/d6/'서식14_기명범위_회신후사용')
for f in (ROOT/'forms').glob('서식16*'):copy(f,dest/d5/'선정후_산주계약')
for f in (ROOT/'slides').glob('09_*'):copy(f,dest/d4)
for f in (ROOT/'money').glob('*.xlsx'): copy(f,dest/d1,'03_'+f.name)
for f in (ROOT/'ops').rglob('*'):
 if f.is_file():copy(f,dest/d6/f.relative_to(ROOT/'ops').parent)
copy(ROOT/'eco_internal.csv',dest/d6,'에코에너지원_증빙출처와_확인사항.csv')
orig_cert=next((Path.home()/'OneDrive/Desktop/15.미이용 인증서').rglob('*발급공문*2026-107*정정*pdf'))
copy(orig_cert,dest/d6/'02_포레스트_안동_수집증빙','03_정정증명서_발급공문.pdf')
for sub in [d1,d2,d3,d4,d5,d6]:
 print(sub,len(list((dest/sub).rglob('*.*'))))