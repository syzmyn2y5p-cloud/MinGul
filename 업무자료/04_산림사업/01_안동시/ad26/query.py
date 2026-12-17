from hwpbase import *
questions=[
['1. 공고 2.가 및 제안요청서 제4장 장비 기준','250마력 이상 자가 장비가 필수인지, 임차 장비만으로 참가할 수 있는지와 소유·투입 대수별 인정 조건 및 기준일을 알려 주시기 바랍니다.',
'2. 공고 2.가 및 제안요청서 제4장 부지 기준','착수 전 부지를 확보하는 경우 접수 때 필요한 증빙과 확보 점수의 판단일은 언제입니까? 조건부 임대차계약 인정 여부도 질의드립니다.',
'3. 제안요청서 제4장 수행실적','직영공장 자가 파쇄와 산불피해목 수집 후 직접 파쇄한 실적의 인정 범위, 발주자가 없는 경우의 증빙, 최근 3년 기산일을 알려 주시기 바랍니다.',
'4. 제안요청서 제4장 및 서식 14','기명 1부는 표지에만 업체명을 쓰고 나머지 9부와 발표자료·USB는 모두 익명으로 제출하면 됩니까? 2026년 인쇄 서식은 실제 제출 연도로 수정해도 됩니까?'],
['5. 공고 4.가 및 제안요청서 제4장 가격평가','선정 3사 평균이 당사 제안액보다 낮을 때에도 공통단가만 적용합니까? 평균의 원 미만 처리 방식과 부가가치세 포함 여부도 질의드립니다.',
'6. 과업지시서 4.다 및 5.다','파쇄하지 않고 판매한 원목의 수입과 산주 귀속액은 어떻게 정산합니까? 여러 필지 혼합 파쇄 시 반출 중량의 필지별 배분 기준을 알려 주시기 바랍니다.',
'7. 서식 10 및 과업지시서 4.다','운반비 300㎞의 편도·왕복 기준과 실제 납품 거리가 다를 때의 산출 방법 및 차수별 정산 기산일을 확인해 주시기 바랍니다.',
'8. 과업지시서 5.라 제5항','종료 시 무상 인계하는 권리·자산에 기존 자가 파쇄기, 임차 장비와 사업자가 설치한 축중계·영상설비가 포함되는지 구분해 주시기 바랍니다.']]
contacts=(ROOT/'formwork/phone.txt').read_text(encoding='utf-8-sig')
for company,rep,tel,fax in [(F,'김보미',re.search(r'010-\d{4}-\d{4}',contacts)[0],re.search(r'070-\d{4}-\d{4}',contacts)[0]),(E,'유성민','063-772-7001','02-6956-7329')]:
 r=cleared();h=cp(hd)
 cp11=charstyle(h,1100);cpb=charstyle(h,1100,True);p11=parastyle(h,'LEFT',142,0)
 for j,qs in enumerate(questions):
  clone=[cp(x) for x in orig[510:515]]
  if j==0:header(clone[0])
  else:
   clone[0].set('pageBreak','1')
   for tab in clone[-1].findall('.//{*}tbl'): tab.set('id',str(int(tab.get('id'))+487))
  cells=clone[-1].findall('.//{*}tc')
  put(cells[3].find('.//{*}p'),company+'     대표자 : '+rep+'  (인)')
  put(cells[7].find('.//{*}p'),'전 화 : '+tel+'     FAX : '+fax)
  target=cells[9].find('{*}subList');foot=cp(target[-2])
  for v in list(target):target.remove(v)
  target.append(para('안동시 제2026-3000호    ('+str(j+1)+' / 2)',p11,cpb))
  for k,q in enumerate(qs):target.append(para(q,p11,cpb if k%2==0 else cp11))
  target.append(foot)
  for p in clone:r.append(p)
  print(company,j,[(len(wrap(s,350,'R',11))) for s in qs])
 out=dest/d1/('서식15_질의서_'+company.split(' ')[0]);export(out,r,'벌채산물 처리 사업자 모집 질의서',h)
 assert len(r.findall('.//{*}tbl'))==2
b=Book(d1+'/02_질의내용과_수신확인','안동시 산림과 질의 준비',gosi,'질의 사항과 회신 기록   ·   내부 보관')
for j,qs in enumerate(questions):
 b.page(['참가 요건 및 제출 기준','환원금과 정산·인계 기준'][j],'서식 15 제'+str(j+1)+'쪽   /   안동시 산림경영팀 054-840-6462')
 for k in range(0,8,2):b.h(qs[k]);b.p(qs[k+1])
 b.h('회신 기록')
 b.tab(['항목','기록'],[['접수 확인','발송일시                                 수신 확인자                       '],['답변 요지','\n\n'],['후속 조치','담당                                      완료기한                       ']], [23,77])
 b.note('선택한 법인 질의서 2쪽에 발송일시·담당자·회신처를 확인하고 날인한다. 이메일 chollipo@korea.kr 또는 팩스 054-840-6319로 제출 후 접수 여부를 전화로 확인한다.')
b.save()