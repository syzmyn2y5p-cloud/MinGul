from book import *
from zipfile import ZipFile,ZIP_DEFLATED,is_zipfile
from lxml import etree as X
import hashlib, csv, re, io
import pypdfium2 as pdf
import openpyxl, pptx
from collections import Counter
from docx import Document
base=ROOT/'prepare'
p=ROOT.parent
name='안동시_산불피해목_벌채산물처리_참가준비_20261209'
for comp,sname in [('포레스트','A_포레스트'),('에코에너지원','B_에코에너지원')]:
 bdir=base/d2/sname
 src=next((ROOT/'forms').glob('서식01*'+comp+'*'))
 # The original bulk form provides a working copy for linked formatting.
 cdir=base/d6/'서식_합본_편집용';cdir.mkdir(exist_ok=True)
 shutil.copyfile(src,cdir/src.name)
first="""안동시 공고 제2026-3000호     |     2026. 12. 9. 기준

가장 먼저 할 일
1. 00 폴더의 ‘01 참여판단과 제출순서’ 1쪽과 5쪽을 확인한다. 포레스트가 우선 검토 대상이다.
2. 한 법인의 서식 15를 선택한다. 업무전화·팩스, 발송일시, 담당자와 날인을 갖추고 질의 기간 안에 제출한다.
   2026. 12. 11. 18:00 마감 / 이메일 chollipo@korea.kr / 팩스 054-840-6319
   발송 직후 안동시 산림과 054-840-6462로 도달 여부를 반드시 확인한다.
3. 자사 현장용 파쇄장비 증빙과 지구 내 부지 계약을 먼저 확인한다. 공고 요건과 현장 이행이 가능한 한 법인·한 지구를 확정한다.

서류를 꺼내는 순서
01~07 폴더에서 A 또는 B 중 신청 법인 하나를 선택한다. 공동참여 불가.
01 신청서와 대리 접수 시 위임장 → 02 최신 제재업 등록증 → 03 사업자등록증 → 04 등기부등본 → 05 인감증명서·필요시 사용인감계 → 06 국세와 지방세 납세증명 순이다.
05 인감증명서 원본과 06 완납증명은 별도로 발급한다. 포레스트 보관 사본은 바탕화면의 10.한화에너지 폴더에 있다.
07 정량·가격 평가서는 목차 순서대로 증빙을 끼운다. 서식 8은 발주처에 발급을 요청한다. 서식 9의 무처분 여부를 확인한다.
07 공통 부속자료 1쪽은 장비계획, 2쪽은 부지 명세, 3쪽은 제안금액 산출내역이다. 지구·계약·장비·인원·가격·사진·보험은 근거 확보 후 반영한다.
08 정성평가서는 서식 14 무기명 표지와 목차를 포함했다. 본문에서 더 필요한 내용은 선택 지구, 인원·장비 수, 보험 가입 내역, 안전비·예상 수익과 처리비·환원액이다. 식별 정보는 제거하고 목차와 쪽번호를 다시 맞춘다.
09 PPT는 13장이다. 08과 같은 계획과 확정 수치를 넣는다. 100톤은 산식 설명용이다. 39,500원은 최저단가이며 제안금액은 미정이다.
10~12 폴더의 같은 법인 서식 12와 13을 각각 1부 준비한다. 12번 점검문서에는 거래처 실적 발급 요청문과 준비사항이 있다.
서식 16은 선정 후 산주 계약에 쓰는 예시다. 00과 ‘내부근거_제출제외’는 검토용이다. 양사 서식 합본은 수정 편의를 위한 보관 사본이다.
인쇄 시 한글 원본의 표와 페이지 구분을 확인한다. 제안요청서 제3장과 제4장에 따라 기술심사 자료의 익명·기명 범위는 서면회신을 반영한다.

신청 기간  2027. 1. 5.~1. 6.  09:00~18:00   안동시청 보민관 4층 산림과 방문
원본  https://www.andong.go.kr/portal/saeol/gosi/view.do?isLinkage=Y&mId=0401010000&notAncmtMgtNo=65902
"""
(base/'00_먼저읽기.txt').write_text(first,encoding='utf-8-sig')
proofs={hashlib.sha256(f.read_bytes()).hexdigest():f for f in (base/d2).rglob('*.pdf') if '투입계획서' not in f.name}
proofs.update({hashlib.sha256(f.read_bytes()).hexdigest():f for f in (base/d6).rglob('*.pdf')})
sourcepaths={}
for root in [Path.home()/'OneDrive/Desktop',Path.home()/'OneDrive/문서/카카오톡 받은 파일',Path('D:/사업장,단발성/129.에코에너지원')]:
 sizes={f.stat().st_size for f in proofs.values()}
 for src in root.rglob('*.pdf'):
  try:
   if src.stat().st_size in sizes:
    sh=hashlib.sha256(src.read_bytes()).hexdigest()
    if sh in proofs:sourcepaths.setdefault(sh,src)
  except OSError:pass
with (base/d6/'증빙원본_위치.csv').open('w',encoding='utf-8-sig',newline='') as f:
 w=csv.writer(f);w.writerow(['자료','원본 위치','파일 일치 확인 SHA-256'])
 for sh,path in proofs.items():
  w.writerow([str(path.relative_to(base)),str(sourcepaths.get(sh,'내부 근거의 출처목록 참조')),sh])
print('proofs',len(proofs),len(sourcepaths))
for src in (Path.home()/'OneDrive/Desktop/새 폴더').glob('*벌채산물*hwpx'):
 assert (ROOT/src.name).read_bytes()==src.read_bytes()
for comp in ['포레스트','에코에너지원']:
 src=next((ROOT/'forms').glob('서식01*'+comp+'*'))
 orig=X.fromstring(ZipFile(src).read('Contents/section0.xml'))
 partfiles=sorted([f for f in base.rglob('*.hwpx') if f.parent.name[2:]==comp])
 cells=[tuple(c.attrib.items()) for i in orig[:151] for c in i.findall('.//{*}cellAddr')]
 splitcells=[]
 for f in partfiles:
  content=X.fromstring(ZipFile(f).read('Contents/section0.xml'))
  splitcells.extend(tuple(c.attrib.items()) for c in content.findall('.//{*}cellAddr'))
 print(comp,len(partfiles),len(splitcells),len(cells))
 assert len(partfiles)==9 and Counter(cells)==Counter(splitcells)
for f in base.rglob('*'):
 if not f.is_file():continue
 if f.suffix=='.pdf':
  doc=pdf.PdfDocument(str(f));assert len(doc)
  for page in doc:assert page.get_width()>100 and page.get_height()>100
  doc.close()
 if f.suffix=='.docx': d=Document(f);assert len(d.paragraphs)
 if f.suffix=='.pptx':assert len(pptx.Presentation(f).slides)==13
 if f.suffix=='.xlsx':
  wb=openpyxl.load_workbook(f);assert len(wb.sheetnames)==9
  assert all(c.data_type!='e' for ws in wb for row in ws for c in row)
  wb.close()
 if f.suffix=='.hwpx' and not is_zipfile(f):
  assert '정정원본' in f.name and f.read_bytes()[:4]==bytes.fromhex('d0cf11e0')
 if f.suffix in ('.hwpx','.xlsx','.docx','.pptx') and is_zipfile(f):
  with ZipFile(f) as z:
   assert not z.testzip()
   for part in z.namelist():
    if part.endswith(('.xml','.hpf','.rels','.rdf')): X.fromstring(z.read(part))
   if f.suffix=='.hwpx':
    r=X.fromstring(z.read('Contents/section0.xml'));assert len(r.findall('.//{*}secPr'))==1
   if f.name.startswith(('08_','09_')):
    for part in z.namelist():
     if part.endswith(('.xml','.hpf','.txt')):
      s=z.read(part).decode('utf-8',errors='ignore')
      assert not any(x in s for x in ('포레스트','에코에너지원','김보미','유성민','gksal','adolph13','010-8634')), (f,part)
for f in (base/'공고_원문').glob('*'):
 assert any(t.read_bytes()==f.read_bytes() for t in ROOT.glob('*벌채산물*hwpx'))
with ZipFile(p/(name+'.zip'),'w',ZIP_DEFLATED,compresslevel=4) as pack:
 for f in sorted(base.rglob('*')):
  if f.is_file():pack.write(f,f.relative_to(base).as_posix())
with ZipFile(p/(name+'.zip')) as f:
 assert f.testzip() is None
 print('count',len(f.namelist()),'size', (p/(name+'.zip')).stat().st_size,Counter(Path(s).suffix for s in f.namelist()))
for src,target in [(base/d1/'01_참여판단과_제출순서.pdf','안동시_참여판단과_제출순서.pdf'),(base/d1/'서식15_질의서_포레스트.hwpx','안동시_서식15_질의서_포레스트.hwpx'),(base/d1/'03_지구별_사업성및산주환원금_검토.xlsx','안동시_사업성_환원금_배점검토.xlsx'),(base/d4/'09_제안요약서_익명.pptx','안동시_제안요약서_익명.pptx')]:
 shutil.copyfile(src,p/target)
 assert src.read_bytes()==(p/target).read_bytes()