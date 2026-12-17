import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import fs from 'node:fs/promises';
import assert from 'node:assert/strict';
const require = createRequire(import.meta.url);
const {Workbook,SpreadsheetFile,FileBlob}=await import(pathToFileURL(require.resolve('@oai/artifact-tool')).href);
const wb=Workbook.create();
const zones=['길안지구','임하임동남선지구','일직남후지구'];
const names=['지구비교','손익산정','파쇄계획','입출고','산주정산','환원단가','배점검토','원가내역','정산기한'];
const tabs=names.map(n=>wb.worksheets.add(n));
const [ov,pr,op,log,pay,rate,score,costs,due]=tabs;
const col='ABCDEFGHIJKLMNOPQRSTUVWXYZ';
const get=(sh,adr)=>sh.getRange(adr);
const val=(sh,adr,t)=>get(sh,adr).values=[[t]];
const fx=(sh,adr,t)=>get(sh,adr).formulas=[['='+t]];
const row=(sh,num,data)=>get(sh,'B'+num+':'+col[data.length]+num).values=[data];
const fmt=(sh,adr,f)=>get(sh,adr).setNumberFormat(f);
const navy='#233B50',light='#E4ECF1',grey='#F1F0ED',blue='#184D94';
const int='#,##0;[Red](#,##0);0',dec='#,##0.00;[Red](#,##0.00);0.00',pct='0.0%;[Red](0.0%);0.0%';
const font=(bold=false,color='#283646',size=10)=>({name:'맑은 고딕',size,color,bold});
const warning={fill:'#FCE9E6',font:{bold:true,color:'#9A2823'}};
function layout(sh,title,widths,last){
  const end=col[widths.length];
  sh.showGridLines=false;
  get(sh,'A1:'+end+last).format={font:font(),verticalAlignment:'center',rowHeight:14};
  get(sh,'A1').format.columnWidth=2.83203125;
  widths.forEach((w,i)=>get(sh,col[i+1]+'2').format.columnWidth=w);
  val(sh,'B2',title);val(sh,'B3',sh.name);
  get(sh,'B2:'+end+'2').format={font:font(true,navy,14),rowHeight:26,borders:{bottom:{style:'thin',color:'#9FB2C0'}}};
  get(sh,'B3').format.font=font(false,'#536474');get(sh,'B4').format.rowHeight=7;
  sh.tabColor=sh===ov?navy:'#66889D';
}
function head(sh,n,arr){
  row(sh,n,arr);
  get(sh,'B'+n+':'+col[arr.length]+n).format={fill:grey,font:font(true,navy),horizontalAlignment:'center',verticalAlignment:'center',wrapText:true,rowHeight:arr.some(t=>t.includes('\n'))?33:18};
}
function band(sh,r,end,t){
  val(sh,'A'+r,'x');get(sh,'A'+r).format.font=font(false,'#DCE5E8');
  val(sh,'B'+r,t);get(sh,'B'+r+':'+end+r).format={fill:navy,font:font(true,'#FFFFFF'),rowHeight:19};
  get(sh,'B'+(r+1)).format.rowHeight=5;
}
function highlight(sh,r,end){
  get(sh,'B'+r+':'+end+r).format={fill:light,font:font(true,navy),borders:{top:{style:'thin',color:'#B7C8D3'}}};
}
function input(sh,adr,form=int){
  const rg=get(sh,adr);rg.format.fill='#FFF3D9';rg.format.font=font(false,blue);
  rg.format.borders={insideHorizontal:{style:'thin',color:'#E6DDC5'},insideVertical:{style:'thin',color:'#E6DDC5'}};
  if(form){rg.setNumberFormat(form);rg.format.horizontalAlignment='right'}
}
function note(sh,r,t){
  val(sh,'B'+r,t);get(sh,'B'+r).format.font=font(false,'#455362');
}
function valid(sh,adr,rule){sh.dataValidations.add({range:adr,rule})}
const positive={type:'decimal',operator:'greaterThan',formula1:0};
const nonneg={type:'decimal',operator:'greaterThanOrEqual',formula1:0};
const whole={type:'whole',operator:'greaterThan',formula1:0};
const extent=[28,37,30,18,18];
layout(ov,'안동시 산불피해목 벌채산물 처리 사업성 비교',[23,18,15,26,18,18,19],28);
band(ov,5,'H','지구별 예정수집량과 처리 여건');
head(ov,7,['지구','예정수집량\n(㎥)','구성비','대상 읍면','일 처리능력\n(㎥/일)','예상 가동일\n(일)','처리 일정']);
const volumes=[20170,18819,4487];
const areas=['길안면','임하면, 임동면, 남선면','일직면, 남후면'];
for(let i=0;i<3;i++){
  const r=8+i,c='CDE'[i];
  row(ov,r,[zones[i],volumes[i],null,areas[i]]);
  fx(ov,'D'+r,'IFERROR(C'+r+'/$C$11,"n.a.")');
  for(const [x,t] of [['F',20],['G',21],['H',24]])fx(ov,x+r,"'파쇄계획'!"+c+t);
}
val(ov,'B11','공고 합계');fx(ov,'C11','SUM(C8:C10)');fx(ov,'D11','SUM(D8:D10)');highlight(ov,11,'H');
fmt(ov,'C8:C11',int);fmt(ov,'D8:D11',pct);fmt(ov,'F8:F10',dec);fmt(ov,'G8:G10',int);
get(ov,'F8:H10').format.horizontalAlignment='right';
note(ov,12,'안동시 공고 제2026-3000호 제1항 사~자, 제4항 가 (2026. 12. 8.)');
note(ov,13,'공고 수량은 실시설계 원목 예정량이다. 한 사업자는 한 지구에 신청할 수 있으며 안동시는 사업비를 지급하지 않는다.');
band(ov,15,'H','지구별 손익 전망   (원, 부가세 별도 기준)');
head(ov,17,['지구','예상 매출','처리 원가','산주환원 한도','검토 환원액','예상 이익','목표 달성']);
for(let i=0;i<3;i++){
 const r=18+i,c='CDE'[i];
 fx(ov,'B'+r,'B'+(8+i));
 for(const [x,t] of [['C',23],['D',28],['E',30],['F',31],['G',32],['H',34]])fx(ov,x+r,"'손익산정'!"+c+t);
}
fmt(ov,'C18:G20',int);get(ov,'C18:H20').format.horizontalAlignment='right';
get(ov,'H18:H20').conditionalFormats.addCustom('OR(H18="목표 미달",H18="적자")',warning);
get(ov,'H8:H10').conditionalFormats.addCustom('H8="일정 부족"',warning);
note(ov,22,'최저 제안액은 39,500원/t이다. 3개 선정사의 평균 단가가 자사 제안보다 높아도 감액할 수 없다. 환원단가 시트에서 추가 부담을 확인한다.');
note(ov,23,'검토 환원액은 자사 제안 기준이다. 공통단가가 더 낮을 때 지급 기준은 공고 제4항 가와 제안요청서 제4장에 관해 서면으로 확인한다.');
const chart=ov.charts.add('bar',get(ov,'B7:C10'));
chart.setPosition('B25','H36');chart.title='지구별 원목 예정수집량 (㎥)';chart.hasLegend=false;
chart.titleTextStyle.typeface='맑은 고딕';chart.titleTextStyle.fontSize=15;
chart.xAxis={axisType:'textAxis',textStyle:{typeface:'맑은 고딕',fontSize:11}};
chart.yAxis={min:0,numberFormatCode:'#,##0',numberFormatSourceLinked:false,textStyle:{typeface:'맑은 고딕',fontSize:11}};
chart.series.items[0].fill='#315B78';
function compare(sh,title,height){
 layout(sh,title,[30,21,22,21,53],height);
 head(sh,5,['검토 항목',...zones,'산정 기준과 증빙']);
 get(sh,'C6:E'+height).format.horizontalAlignment='right';
 get(sh,'C6:E'+height).format.font=font(false,'#000000');
 fmt(sh,'C6:E'+height,int);
 sh.freezePanes.freezeRows(5);
}
function lines(sh,defs){
 for(const [r,label,desc] of defs){val(sh,'B'+r,label);val(sh,'F'+r,desc);get(sh,'F'+r).format.font=font(false,'#465B68')}
}
compare(pr,'지구별 처리 원가와 산주환원 가능액',37);
lines(pr,[
[6,'원목 예정수집량 (㎥)','공고 제1항 아. 지구별 설계 수량'],
[7,'검토 수집량 (㎥) 입력','실제 검토 물량이 달라질 때만 기재'],
[8,'산정 대상 수집량 (㎥)','별도 입력이 없으면 원목 예정수집량 적용'],
[9,'실측 원목 재적 (㎥) 입력','대표 표본의 원목 재적 기록'],
[10,'실측 판매 가능량 (t) 입력','같은 표본에서 나온 판매 가능 물량의 계근표'],
[11,'실측 판매 수율 (t/㎥)','표본 판매 가능량을 표본 원목 재적으로 나눈 값'],
[12,'판매 예상량 (t)','산정 대상 수집량에 실측 수율 적용'],
[13,'판매단가 (원/t) 입력','매입처 인수 조건과 품목별 가중평균 단가'],
[14,'제품 운반비 (원/t)','원가내역에서 입력한 300km 기준 운송 견적'],
[15,'현장 운반비 (원/㎥)','원목 반입 구간 운반비 중 신청자 부담액'],
[16,'선별 및 파쇄비 (원/㎥)','원가내역의 원목 선별비와 파쇄비 합계'],
[17,'기타 변동비 (원/㎥)','상하차, 잔재 처리 등 기타 변동비'],
[18,'고정비 합계 (원)','부지, 설비 반입, 허가, 보험, 복구 및 관리비'],
[19,'예비비 (원) 입력','가격 변동 및 가동 중단에 대비한 사업 총액'],
[20,'목표이익 (원) 입력','법인세 차감 전 목표이익 총액'],
[21,'자사 제안 기준 환원액 (원)','환원단가 시트의 정산 대상량 × 유효 제안단가'],
[22,'원가 자료 확인','수집량, 실측치, 매출단가 및 비용 확인'],
[23,'예상 매출 (원)','판매 예상량 × 판매단가'],
[24,'제품 운반비 (원)','판매 예상량 × 제품 운반단가'],
[25,'현장 운반비 (원)','수집량 × 현장 운반단가'],
[26,'선별 및 파쇄비 (원)','수집량 × 선별 및 파쇄단가'],
[27,'기타 변동비 (원)','수집량 × 기타 변동단가'],
[28,'처리 원가 (원)','변동비와 고정비 합계. 예비비는 아래에서 차감'],
[29,'환원 전 잔액 (원)','예상 매출에서 처리 원가와 예비비 차감'],
[30,'산주환원 한도 (원)','목표이익 차감 후 잔액. 음수는 목표 대비 부족액'],
[31,'검토 환원액 (원)','자사 제안 기준. 공통단가 적용 결과는 환원단가 참조'],
[32,'환원 후 예상 이익 (원)','환원 전 잔액에서 검토 환원액 차감'],
[33,'목표 대비 차이 (원)','환원 후 예상 이익에서 목표이익 차감'],
[34,'목표 달성 여부','비용에 산주환원금과 예비비 중복 포함 금지']]);
for(const ar of ['C7:E7','C9:E10','C13:E13','C19:E20']){input(pr,ar);valid(pr,ar,nonneg)}
fmt(pr,'C7:E10',dec);fmt(pr,'C11:E11','0.0000');fmt(pr,'C12:E12',dec);
for(const [i,c] of [...'CDE'].entries()){
 const f=(r,s)=>fx(pr,c+r,s.replaceAll('@',c));
 f(6,"'지구비교'!C"+(8+i));get(pr,c+6).format.font=font(false,'#11643D');
 for(const [r,k] of [[14,18],[15,19],[16,20],[17,21],[18,22]])f(r,"'원가내역'!@"+k);
 get(pr,c+'14:'+c+'18').format.font=font(false,'#11643D');
 f(21,"'환원단가'!@11");get(pr,c+21).format.font=font(false,'#11643D');
 f(8,'IF(@7="",@6,IF(AND(COUNT(@7)=1,@7>=0),@7,""))');
 f(11,'IF(AND(COUNT(@9:@10)=2,@9>0,@10>=0),@10/@9,"")');
 f(12,'IF(COUNT(@8,@11)=2,@8*@11,"")');
 f(22,'IF(COUNT(@12,@13:@19)<8,"자료 필요",IF(OR(@8<=0,MIN(@13:@19)<0),"수치 확인","산정 가능"))');
 for(const [r,s] of [[23,'@12*@13'],[24,'@12*@14'],[25,'@8*@15'],[26,'@8*@16'],[27,'@8*@17'],[28,'SUM(@24:@27,@18)'],[29,'@23-@28-@19']])f(r,'IF(@22="산정 가능",'+s+',"")');
 f(30,'IF(AND(COUNT(@29,@20)=2,@20>=0),ROUNDDOWN(@29-@20,0),"")');
 f(31,'@21');
 f(32,'IF(COUNT(@29,@31)=2,@29-@31,"")');
 f(33,'IF(COUNT(@30,@32)=2,@32-@20,"")');
 f(34,'IF(@22<>"산정 가능",@22,IF(COUNT(@33)=0,"목표액 확인",IF(@32<0,"적자",IF(@33<0,"목표 미달","목표 충족"))))');
}
for(const r of [8,12,23,28,30,32,34])highlight(pr,r,'E');
for(const r of [29,30,32,33])get(pr,'C'+r+':E'+r).conditionalFormats.add('cellIs',{operator:'lessThan',formula:0,format:warning});
note(pr,36,'산정 금액은 부가세 별도 기준이다. 해당 비용이 실제로 없을 때만 0을 입력한다. 산주환원 한도는 원 단위로 절사한다.');
note(pr,37,'계산 순서  ① 원가내역에 견적 입력   ② 실측 수율과 판매단가 입력   ③ 환원단가에 정산 대상량 및 제안액 입력   ④ 공통단가 적용 손익 확인');
compare(op,'파쇄장 확보 및 일정별 처리능력',30);
lines(op,[
[6,'사업장 소재지 입력','신청 지구 안에 있는 후보지의 지번'],
[7,'부지 확보 상태 입력','임차 시 임대차계약서 필요'],
[8,'부지 증빙번호 입력','등기부등본 또는 임대차계약서 관리번호'],
[9,'장비 모델 입력','파쇄기 명판과 소유 증빙 일치 확인'],
[10,'소유 증빙번호 입력','신청 법인 명의 재산대장, 매입 증빙 등'],
[11,'필요 인허가와 일정 입력','최종 선정 후 7일 내 관련 인허가 신청'],
[12,'검토 수집량 (㎥)','손익 산정에 적용한 원목 재적'],
[13,'가동 가능일 (일) 입력','휴일, 정비 및 작업 중지일을 차감한 일수'],
[14,'필요 일 처리량 (㎥/일)','산정 대상 수집량 ÷ 가동 가능일'],
[15,'시간당 파쇄량 (㎥/시간) 입력','투입 장비 전체의 원목 투입 재적 기준'],
[16,'작업시간 (시간/일) 입력','실가동률을 반영하기 전의 작업시간'],
[17,'실가동률 (%) 입력','가동 가능일의 일중 작업률만 적용'],
[18,'파쇄능력 (㎥/일)','시간당 파쇄량 × 작업시간 × 실가동률'],
[19,'반입 및 반출 한도 (㎥/일) 입력','원목 재적 기준으로 환산한 물류 병목 한도'],
[20,'일 처리능력 (㎥/일)','파쇄능력과 물류 한도 중 작은 값'],
[21,'필요 가동일 (일)','처리 소요일을 일 단위로 올림'],
[22,'가동 여유일 (일)','가동 가능일에서 필요 가동일 차감'],
[23,'처리 여유량 (㎥)','가동 가능일 동안의 처리 가능량과 수집량의 차이'],
[24,'일정 충족 여부','장비와 물류 조건으로 본 일정 산정 결과'],
[25,'서류 기재 여부','부지, 장비, 인허가 관련 기재 여부만 확인']]);
input(op,'C6:E11',null);get(op,'C6:E11').format.horizontalAlignment='left';get(op,'C6:E11').format.wrapText=true;
get(op,'B6:F11').format.rowHeight=30;
valid(op,'C7:E7',{type:'list',values:['자가','임대차 체결','확보 예정','확보 필요']});
for(const [ar,rule] of [['C13:E13',whole],['C15:E15',positive],['C16:E16',{type:'decimal',operator:'between',formula1:0,formula2:24}],['C17:E17',{type:'decimal',operator:'between',formula1:0,formula2:1}],['C19:E19',positive]]){input(op,ar);valid(op,ar,rule)}
fmt(op,'C14:E16',dec);fmt(op,'C17:E17',pct);fmt(op,'C18:E20',dec);fmt(op,'C23:E23',dec);
for(const c of 'CDE'){
 const f=(r,s)=>fx(op,c+r,s.replaceAll('@',c));
 f(12,"'손익산정'!@8");get(op,c+12).format.font=font(false,'#11643D');
 f(14,'IF(AND(COUNT(@12:@13)=2,@12>0,@13>0,INT(@13)=@13),@12/@13,"")');
 f(18,'IF(AND(COUNT(@15:@17)=3,MIN(@15:@17)>=0,@17<=1,@16<=24),PRODUCT(@15:@17),"")');
 f(20,'IF(AND(COUNT(@18:@19)=2,@19>=0),MIN(@18:@19),"")');
 f(21,'IF(AND(COUNT(@12,@20)=2,@12>0,@20>0),ROUNDUP(@12/@20,0),"")');
 f(22,'IF(COUNT(@14,@21)=2,@13-@21,"")');
 f(23,'IF(COUNT(@14,@20)=2,@13*@20-@12,"")');
 f(24,'IF(COUNT(@14,@20)<2,"자료 필요",IF(@20=0,"가동 불가",IF(@22<0,"일정 부족","일정 충족")))');
 f(25,'IF(COUNTA(@6:@11)<6,"추가 기재",IF(OR(@7="자가",@7="임대차 체결"),"원본 검토","부지 확인"))');
}
for(const r of [14,20,21,24])highlight(op,r,'E');
note(op,27,'공고 제2항 가, 제4항 다. 신청일에 부지를 확보했거나 착수 전 확보가 가능해야 한다. 현장 확인과 인허가 일정을 별도 관리한다.');
note(op,28,'장비 자료가 t/시간으로만 제시되면 원목 투입 재적과 가동시간을 함께 측정한 뒤 기재한다. 제품 판매 수율은 설비능력 환산에 쓰지 않는다.');
for(const s of [log,pay]){
 const islog=s===log;
 layout(s,islog?'산주별 원목 인수 및 제품 출고 대장':'산주별 계약대금과 지급 내역',islog?[12,17,17,13,15,18,12,12,13,17,16]:[17,17,15,17,16,16,16,16,14,16,16],107);
 note(s,5,islog?'정산번호는 차수, 산주, 필지별로 부여한다. 원목은 인수 재적, 파쇄산물은 파쇄장 반출 실계근량을 가감 없이 기록한다. 증빙번호는 거래별로 구분한다.':'정산기한 시트에 확정 공통단가를 입력하면 반출 계근량에 따라 기준액이 계산된다. 약정액과 지급 누계는 같은 세금 기준으로 입력한다.');
 head(s,7,islog?['거래일','정산번호','지구','거래 구분','산주 코드','필지','인수량\n(㎥)','출고량\n(t)','차량번호','거래 증빙번호','입력 점검']:['정산번호','지구','산주 코드','인수 합계\n(㎥)','출고 합계\n(t)','제안 기준액\n(원)','약정액\n(원)','지급 누계\n(원)','최근 지급일','약정 잔액\n(원)','정산 점검']);
 s.freezePanes.freezeRows(7);
 valid(s,islog?'D8:D107':'C8:C107',{type:'list',values:zones});
 if(islog){
  input(s,'B8:K107',null);fmt(s,'B8:B107','yyyy-mm-dd');fmt(s,'H8:I107','#,##0.000');fmt(s,'C8:C107','@');fmt(s,'F8:F107','@');fmt(s,'K8:K107','@');
  valid(s,'E8:E107',{type:'list',values:['원목 인수','제품 출고']});valid(s,'H8:I107',positive);
 } else{
  val(s,'G7','공통 기준액\n(원)');input(s,'B8:D107',null);fmt(s,'B8:B107','@');fmt(s,'D8:D107','@');input(s,'H8:I107');input(s,'J8:J107','yyyy-mm-dd');fmt(s,'E8:F107','#,##0.000');fmt(s,'G8:G107',dec);fmt(s,'K8:K107',int);
  valid(s,'H8:I107',nonneg);
 }
 get(s,'L8:L107').format.horizontalAlignment='center';
 get(s,'L8:L107').conditionalFormats.addCustom('AND(L8<>"",L8<>"기재 완료",L8<>"지급 완료")',warning);
}
for(let r=8;r<=107;r++){
 const rr=(s)=>s.replaceAll('@',String(r));
 fx(log,'L'+r,rr('IF(COUNTA(B@:K@)=0,"",IF(OR(COUNTA(B@:G@)<6,K@=""),"기본값 누락",IF(COUNTIFS($K$8:$K$107,K@,$E$8:$E$107,E@)>1,"증빙 중복",IF(OR(AND(E@="원목 인수",COUNT(H@)=1,H@>0,I@=""),AND(E@="제품 출고",COUNT(I@)=1,I@>0,H@="")),"기재 완료","단위 확인"))))'));
 const crit=rr("'입출고'!$C$8:$C$107,$B@,'입출고'!$D$8:$D$107,$C@,'입출고'!$F$8:$F$107,$D@,'입출고'!$L$8:$L$107,\"기재 완료\"");
 for(const [c,d,s] of [['E','H','원목 인수'],['F','I','제품 출고']]){
  const filter=crit+",'입출고'!$E$8:$E$107,\""+s+"\"";
  fx(pay,c+r,'IF(OR(B'+r+'="",COUNTIFS('+filter+')=0),"",SUMIFS(\'입출고\'!$'+d+'$8:$'+d+'$107,'+filter+'))');
 }
 fx(pay,'K'+r,rr('IF(COUNT(H@:I@)=2,H@-I@,"")'));
 fx(pay,'G'+r,rr('IF(AND(COUNT(F@,\'정산기한\'!$C$5)=2,\'정산기한\'!$C$5>=\'환원단가\'!$C$6),F@*\'정산기한\'!$C$5,"")'));
 fx(pay,'L'+r,rr('IF(COUNTA(B@:D@,H@:J@)=0,"",IF(OR(COUNTA(B@:D@)<3,COUNT(G@:I@)<3),"기본값 누락",IF(COUNTIFS($B$8:$B$107,B@)>1,"번호 중복",IF(OR(MIN(G@:I@)<0,H@<G@),"약정 확인",IF(OR(COUNT(E@:F@)<2,COUNTIFS(\'입출고\'!$C$8:$C$107,B@,\'입출고\'!$L$8:$L$107,"<>기재 완료")>0),"입출고 확인",IF(K@<0,"초과 지급",IF(K@>0,"미지급",IF(OR(J@="",I@=0),"지급 확인","지급 완료"))))))))'));
}
compare(costs,'서식 10 산출내역서 기초자료',37);
lines(costs,[
[6,'파쇄비 (원/㎥) 입력','파쇄 장비비, 연료비 등 원목 투입 재적 기준'],
[7,'상하차비 (원/㎥) 입력','상하차 단가를 원목 투입 재적으로 통일'],
[8,'선별비 (원/㎥) 입력','원목 및 가지 구분 비용'],
[9,'납품 운반비 (원/t) 입력','제안요청서 서식 10의 300km 기준 운송 견적'],
[10,'부지 조성비 및 임차료 (원) 입력','파쇄장, 중토장 조성 및 부지 확보 비용 합계'],
[11,'현장 운반비 (원/㎥) 입력','현장에서 파쇄장까지 사업자 부담액'],
[12,'기타 변동비 (원/㎥) 입력','변동성 경비 중 앞 항목에 포함하지 않은 금액'],
[13,'인건비 및 장비 고정비 (원) 입력','기재한 파쇄비, 선별비, 상하차비 등과 중복 제외'],
[14,'안전 및 환경 비용 (원) 입력','안전시설, 보험, 방진, 배수, 환경관리비'],
[15,'기타 고정비 (원) 입력','인허가, 원상복구, 일반관리비 등 사업 총액'],
[16,'비용 자료 상태','누락 항목은 별도 견적 필요'],
[18,'납품 운반비 (원/t)','300km 기준, 판매 물량 적용'],
[19,'현장 운반비 (원/㎥)','인수 원목 재적 기준'],
[20,'선별 및 파쇄비 (원/㎥)','파쇄비와 선별비 합계'],
[21,'기타 변동비 (원/㎥)','상하차비와 기타 변동비 합계'],
[22,'고정비 (원)','부지, 인건비, 안전 환경, 기타 고정비 합계'],
[24,'파쇄비 총액 (원)','산정 대상 수집량 기준'],
[25,'상하차비 총액 (원)','산정 대상 수집량 기준'],
[26,'선별비 총액 (원)','산정 대상 수집량 기준'],
[27,'납품처 운반비 총액 (원)','300km 기준 판매 예상량 적용'],
[28,'부지 조성 및 임차 총액 (원)','파쇄장, 중토장'],
[29,'기타 운영관리비 (원)','현장 운반, 기타 변동비, 인건비, 안전, 예비비 등'],
[30,'처리업체 이윤 (원)','손익산정의 목표이익'],
[31,'총비용과 이윤 (원)','서식 10의 7개 항목 합계'],
[32,'산출 잔액 (원)','예상 매출에서 총비용과 이윤을 차감한 금액'],
[33,'비용 검산 차액 (원)','총비용과 이윤에서 손익산정의 대응 금액 차감']]);
input(costs,'C6:E15');valid(costs,'C6:E15',nonneg);
for(const c of 'CDE'){
 const f=(r,s)=>fx(costs,c+r,s.replaceAll('@',c));
 f(16,'IF(COUNT(@6:@15)<10,"자료 필요",IF(MIN(@6:@15)<0,"비용 확인","산정 가능"))');
 for(const [r,s] of [[18,'@9'],[19,'@11'],[20,'@6+@8'],[21,'@7+@12'],[22,'SUM(@10,@13:@15)']])f(r,'IF(@16="산정 가능",'+s+',"")');
 for(const [r,s] of [[24,"@6*'손익산정'!@8"],[25,"@7*'손익산정'!@8"],[26,"@8*'손익산정'!@8"],[27,"'손익산정'!@24"],[28,'@10'],[29,"(@11+@12)*'손익산정'!@8+SUM(@13:@15)+'손익산정'!@19"],[30,"'손익산정'!@20"]])f(r,'IF(COUNT(\'손익산정\'!@30)=1,'+s+',"")');
 f(31,'IF(COUNT(@24:@30)=7,SUM(@24:@30),"")');
 f(32,'IF(COUNT(@31)=1,\'손익산정\'!@23-@31,"")');
 f(33,'IF(COUNT(@31)=1,ROUND(@31-\'손익산정\'!@28-\'손익산정\'!@19-\'손익산정\'!@20,2),"")');
}
for(const n of [16,22,31,32])highlight(costs,n,'E');
note(costs,35,'제안요청서 제4장 제4항 나 및 서식 10. 견적서, 거래 근거, 세부 경비 계산표를 확보한 뒤 선택한 한 지구의 내역만 제출한다.');
note(costs,36,'내부 비용은 부가세 별도 기준이다. 실제 환원금과 세금 처리 기준을 확인한 뒤 같은 금액 기준으로 비교한다.');
compare(rate,'산주환원 제안단가와 3사 공통단가',33);
lines(rate,[
[6,'최저 제안단가 (원/t)','제안요청서 제4장 제4항 나. 미달 시 무효'],
[7,'예상 반출 계근량 (t) 입력','파쇄장 반출 파쇄산물 기준. 실정산은 계근값 그대로'],
[8,'자사 제안단가 (원/t) 입력','서식 10에 기재할 금액. 제안 후 변경 불가'],
[9,'최저가 조건','제안액 기준 하한만 점검'],
[10,'목표이익 확보 한도 (원/t)','환원 전 잔액에서 이윤을 뺀 금액 ÷ 정산 대상량'],
[11,'자사 제안 기준 환원 총액 (원)','자사 제안단가 × 정산 대상량'],
[12,'최고 유효 제안단가 (원/t) 입력','유효업체 중 최고 제안액. 미공개 시 공란'],
[13,'가격평점 (20점)','자사 제안단가 ÷ 최고 유효 제안단가 × 20'],
[14,'최고 제안단가 확인','자사 단가 이상인지 확인'],
[16,'타 지구 선정사 1 (원/t) 입력','해당 지구에 자사가 선정된 경우의 타사 제안단가'],
[17,'타 지구 선정사 2 (원/t) 입력','타사 제안단가 미확인 시 공란 유지'],
[18,'3사 공통단가 (원/t)','최종 선정 3개 업체 제안단가 산술평균'],
[19,'공통단가 적용 환원 총액 (원)','공통단가 × 산주 정산 대상량'],
[20,'자사 제안 대비 증감액 (원)','공통단가 적용 총액에서 자사 제안 총액 차감'],
[21,'공통단가 적용 예상이익 (원)','환원 전 잔액에서 공통단가 적용 총액 차감'],
[22,'보수적 적용단가 (원/t)','내부 검토상 자사와 공통단가 중 큰 값'],
[23,'보수적 적용 예상이익 (원)','환원 전 잔액에서 보수적 환원금 차감'],
[24,'보수적 목표이익 차이 (원)','보수적 예상이익에서 목표이익 차감'],
[25,'공통단가 위험','자사보다 낮은 공통단가는 적용 방법 질의'],
[26,'최저단가 적용 필요액 (원)','정산 대상량 × 최저 제안단가'],
[27,'최저단가 지급 여력 (원)','목표이익 확보 후 한도에서 최저 지급액 차감']]);
for(const ar of ['C7:E8','C12:E12','C16:E17']){input(rate,ar);valid(rate,ar,positive)}
val(rate,'C6',39500);fx(rate,'D6','$C$6');fx(rate,'E6','$C$6');
for(const c of 'CDE'){
 const f=(r,s)=>fx(rate,c+r,s.replaceAll('@',c));
 f(9,'IF(COUNT(@8)=0,"단가 필요",IF(@8<@6,"무효","하한 충족"))');
 f(10,'IF(AND(COUNT(@7,\'손익산정\'!@30)=2,@7>0),INT(\'손익산정\'!@30/@7),"")');
 f(11,'IF(AND(@9="하한 충족",COUNT(@7)=1,@7>0),@7*@8,"")');
 f(13,'IF(@14="산정 가능",ROUND(@8/@12*20,2),"")');
 f(14,'IF(OR(COUNT(@12)=0,@9<>"하한 충족"),"자료 필요",IF(@12<@8,"최고가 확인","산정 가능"))');
 f(18,'IF(AND(COUNT(@16:@17)=2,MIN(@16:@17)>=@6,@9="하한 충족"),AVERAGE(@8,@16:@17),"")');
 f(19,'IF(COUNT(@18,@11)=2,@18*@7,"")');
 f(20,'IF(COUNT(@19)=1,@19-@11,"")');
 f(21,'IF(COUNT(@19,\'손익산정\'!@29)=2,\'손익산정\'!@29-@19,"")');
 f(22,'IF(COUNT(@18)=1,MAX(@18,@8),"")');
 f(23,'IF(COUNT(@21)=1,\'손익산정\'!@29-@22*@7,"")');
 f(24,'IF(COUNT(@23,\'손익산정\'!@30)=2,@23-\'손익산정\'!@20,"")');
 f(25,'IF(COUNT(@18)=0,"자료 필요",IF(@18<@8,"하향 적용 질의",IF(@18>@8,"추가 부담","동일 단가")))');
 f(26,'IF(AND(COUNT(@7)=1,@7>0),@7*@6,"")');
 f(27,'IF(COUNT(@26,\'손익산정\'!@30)=2,\'손익산정\'!@30-@26,"")');
}
for(const n of [9,10,13,18,21,24,27])highlight(rate,n,'E');
for(const n of [7,13,18,22])fmt(rate,'C'+n+':E'+n,n===7?'#,##0.000':dec);
get(rate,'C9:E9').conditionalFormats.addCustom('C9="무효"',warning);
for(const n of [21,23,24,27])get(rate,'C'+n+':E'+n).conditionalFormats.add('cellIs',{operator:'lessThan',formula:0,format:warning});
note(rate,29,'제안요청서 제4장 제4항 나. 공통단가 수용 거부 시 협상 결렬 및 차순위 협상이 가능하며 공통단가는 다시 산정하지 않는다.');
note(rate,30,'3사 평균은 계산 원값을 유지한다. 최종 지급 단가의 절사 기준과 세금 처리는 안동시 확인 후 적용한다.');
note(rate,31,'공고 제4항 가는 제안금액 이상 지급을 요구한다. 공통단가가 더 낮은 경우의 보수적 적용단가는 내부 검토용이다.');
compare(score,'평가항목별 예상점수와 협상 기준',38);
lines(score,[
[6,'3년간 인정 파쇄량 (t) 입력','공고일 기준 3년 이내 증빙 인정 물량 합계'],
[7,'연평균 실적 (t)','최근 3년 인정 합계 ÷ 3'],
[8,'보유 파쇄기 (대) 입력','250마력 이상 또는 동등 성능의 현장용 소유 장비'],
[9,'투입 장비 (대) 입력','실제 배치 가능한 인정 장비. 임차 시 증빙 필요'],
[10,'권역 내 파쇄장 입력','등기 또는 사업기간을 포함한 임대차 증빙'],
[11,'본사 소재지 입력','공고일 전일 기준 본사 주소지'],
[12,'입찰참가 제한 입력','최근 3년 제한 이력 기준'],
[13,'신용등급 구간 입력','유효한 최신 등급. 여러 건이면 최저 평점 적용'],
[14,'사업수행실적 (6점)','연평균 2만 미만 1점, 2만 이상 3~6점'],
[15,'소유 장비 (3점)','1대 이하 1점, 2대 2점, 3대 이상 3점'],
[16,'장비 투입 (3점)','1대 이하 1점, 2대 이상 3점'],
[17,'파쇄장 확보 (5점)','권역 내 확보 5점, 미확보 0점'],
[18,'지역업체 (5점)','안동 관내 5점, 관외 1점'],
[19,'신인도 (3점)','없음 3점, 3개월 미만 2점, 6개월 미만 1점'],
[20,'경영능력 (5점)','회사채 환산 구간 순서대로 5점부터 0점'],
[21,'정량점수 (30점)','보유 또는 투입이 0대일 때 자격 확인 우선'],
[22,'가격점수 (20점)','유효업체 최고 제안단가 필요'],
[23,'정성평점 (50점) 입력','위원별 최고 및 최저 한 명씩 제외한 평균, 2자리'],
[24,'사전접촉 여부 입력','평가위원 사전접촉 확인 시 20점 감점'],
[25,'부실 항목 수 입력','항목당 0.2점, 최대 1점'],
[26,'표지 포함 쪽수 입력','50쪽 초과분 쪽당 0.2점, 최대 1점'],
[27,'단면 위반 쪽수 입력','쪽당 0.2점, 최대 1점'],
[28,'A4 규격 준수 입력','규격 미준수 시 1점'],
[29,'감점 합계','제안요청서 제4장 제4항 마'],
[30,'기술능력 점수 (80점)','동점 시 정량과 정성 합계 우선'],
[31,'예상 합계 (100점)','정량, 가격, 정성 합계에서 감점 차감'],
[32,'협상 기준','70점 이상 중 지구별 1위. 기술점수까지 동점 시 추첨'],
[33,'70점 도달 필요 정성점수','정량과 가격점수 및 감점을 반영한 최소 필요점수']]);
for(const ar of ['C6:E6','C8:E13','C23:E28'])input(score,ar,null);
valid(score,'C6:E6',nonneg);valid(score,'C8:E9',{type:'whole',operator:'greaterThanOrEqual',formula1:0});
valid(score,'C23:E23',{type:'decimal',operator:'between',formula1:0,formula2:50});
valid(score,'C25:E27',{type:'whole',operator:'greaterThanOrEqual',formula1:0});
for(const [n,options] of [[10,['확보','미확보']],[11,['안동 관내','안동 관외']],[12,['없음','3개월 미만','3~6개월 미만','6개월 이상']],[13,['AAA~BBB-','BB+ 또는 BB0','BB-','B+~B-','CCC+ 이하','미제출']],[24,['있음','없음']],[28,['준수','미준수']]]) valid(score,'C'+n+':E'+n,{type:'list',values:options});
for(const c of 'CDE'){
 const f=(r,s)=>fx(score,c+r,s.replaceAll('@',c));
 f(7,'IF(AND(COUNT(@6)=1,@6>=0),@6/3,"")');
 f(14,'IF(COUNT(@7)=0,"",IF(@7>=50000,6,IF(@7>=40000,5,IF(@7>=30000,4,IF(@7>=20000,3,1)))))');
 f(15,'IF(COUNT(@8)=0,"",IF(@8>=3,3,IF(@8=2,2,1)))');
 f(16,'IF(COUNT(@9)=0,"",IF(@9>=2,3,1))');
 f(17,'IF(@10="확보",5,IF(@10="미확보",0,""))');
 f(18,'IF(@11="안동 관내",5,IF(@11="안동 관외",1,""))');
 f(19,'IF(@12="없음",3,IF(@12="3개월 미만",2,IF(@12="3~6개월 미만",1,IF(@12="6개월 이상",0,""))))');
 f(20,'IF(@13="AAA~BBB-",5,IF(@13="BB+ 또는 BB0",4,IF(@13="BB-",3,IF(@13="B+~B-",2,IF(@13="CCC+ 이하",1,IF(@13="미제출",0,""))))))');
 f(21,'IF(COUNT(@14:@20)=7,SUM(@14:@20),"")');f(22,"'환원단가'!@13");
 f(29,'IF(AND(COUNT(@25:@27)=3,MIN(@25:@27)>=0,@26>0,OR(@24="있음",@24="없음"),OR(@28="준수",@28="미준수")),IF(@24="있음",20,0)+MIN(1,@25*0.2)+MIN(1,MAX(0,@26-50)*0.2)+MIN(1,@27*0.2)+IF(@28="미준수",1,0),"")');
 f(30,'IF(AND(COUNT(@21,@23)=2,@23>=0,@23<=50),@21+ROUND(@23,2),"")');
 f(31,'IF(COUNT(@30,@22,@29)=3,ROUND(@30+@22-@29,2),"")');
 f(32,'IF(\'환원단가\'!@9="무효","가격 무효",IF(AND(COUNT(@8:@9)=2,MIN(@8:@9)<=0),"장비 자격 확인",IF(COUNT(@31)=0,"자료 필요",IF(@31<70,"70점 미달","순위 확인"))))');
 f(33,'IF(COUNT(@21,@22,@29)=3,MAX(0,70-@21-@22+@29),"")');
}
fmt(score,'C6:E7',dec);fmt(score,'C22:E23',dec);fmt(score,'C29:E33',dec);
for(const r of [21,29,31,32])highlight(score,r,'E');
note(score,35,'제안요청서 제4장 제3~4항. 정성평가 50점은 사업 6점, 안전 5점, 환경 5점, 정산 이해 8점, 사후관리 10점, 계약 8점, 민원 4점, 기타 4점이다.');
note(score,36,'신용등급은 회사채 등가 기준이다. 보유 대수 점수와 참가 자격은 별도 검토하며, 등록과 장비 보유, 권역 내 부지를 증빙해야 한다.');
note(score,37,'세 지구는 같은 법인의 대안 비교용이다. 법인이 달라질 경우 파일을 복사하여 해당 법인의 증빙만 반영한다.');
layout(due,'차수별 정산과 결과보고 기한',[19,20,19,19,18,21,24],35);
val(due,'B5','확정 공통단가 (원/t)');input(due,'C5',dec);valid(due,'C5',positive);val(due,'D5','안동시 확정 통보 금액만 기재한다. 검토 중인 예상단가는 제외한다.');
note(due,6,'정산 전용 계좌로 지급하고, 미등기 토지 및 소유주 불명 대금은 안동시 세입으로 처리한다. 정산 지연이 예상되면 발주처와 사전 협의한다.');
head(due,8,['차수','차수별 완료일','정산 기한','정산 완료일','정산 상태','세입 처리액 (원)','세입 증빙번호']);
input(due,'B9:B24',null);input(due,'C9:C24','yyyy-mm-dd');input(due,'E9:E24','yyyy-mm-dd');input(due,'G9:G24');input(due,'H9:H24',null);
fmt(due,'D9:D24','yyyy-mm-dd');
for(let n=9;n<=24;n++){
 fx(due,'D'+n,'IF(COUNT(C'+n+')=1,EDATE(C'+n+',1),"")');
 fx(due,'F'+n,'IF(C'+n+'="","",IF(E'+n+'="","정산 대기",IF(E'+n+'<C'+n+',"날짜 확인",IF(E'+n+'>D'+n+',"기한 경과","기한 내 완료"))))');
}
val(due,'B26','전체 사업 완료일');input(due,'C26','yyyy-mm-dd');val(due,'D26','결과보고 기한');fx(due,'E26','IF(COUNT(C26)=1,EDATE(C26,2),"")');fmt(due,'E26','yyyy-mm-dd');
note(due,28,'과업지시서 제4항 다, 제5항 다 및 제7항. 차수별 사업완료 후 1개월 이내 정산하며, 사업완료 후 2개월 이내 결과보고서를 제출한다.');
note(due,29,'산주정산 대장은 파쇄장 반출 계근량에 확정 공통단가를 곱한다. 약정액이 이보다 낮으면 소수점 처리와 계약 기준을 확인한다.');
note(due,30,'정산 별도 계좌의 거래내역, 계근표, 이체증, 세입 납부증을 차수별로 보관한다. 계산한 날짜는 발주처와 일정을 확정할 때 다시 확인한다.');
wb.recalculate();
console.log((await wb.inspect({kind:'table',range:'지구비교!B8:H11',include:'values,formulas',tableMaxRows:4,tableMaxCols:7})).ndjson);
console.log((await wb.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!',options:{useRegex:true,maxResults:5}})).ndjson);
const file='ad26/money/지구별_사업성및산주환원금_검토.xlsx';
await (await SpreadsheetFile.exportXlsx(wb)).save(file);
for(const [i,range] of ['A1:H36','A1:F37','A1:F28','A1:L14','A1:L14','A1:F31','A1:F37','A1:F36','A1:H30'].entries()){
 const blob=await wb.render({sheetName:names[i],range,scale:1,format:'png'});
 await fs.writeFile('ad26/moneywork/preview'+i+'.png',new Uint8Array(await blob.arrayBuffer()));
}
const b=await SpreadsheetFile.importXlsx(await FileBlob.load(file));
const [view,profit,capacity,store,settle,rates,scores,expenses]=names.map(n=>b.worksheets.getItem(n));
const v=(s,x)=>get(s,x).values[0][0];
get(profit,'C9:C10').values=[[100],[50]];
val(profit,'C13',90000);val(profit,'C19',1000000);val(profit,'C20',3000000);
get(expenses,'C6:C15').values=[[8000],[400],[2000],[22000],[8000000],[2000],[600],[500000],[500000],[1000000]];
val(rates,'C7',5000);val(rates,'C8',40000);val(rates,'C12',48000);val(rates,'C16',47000);val(rates,'C17',45000);
val(scores,'C6',150000);get(scores,'C8:C13').values=[[3],[2],['확보'],['안동 관외'],['없음'],['AAA~BBB-']];
get(scores,'C23:C28').values=[[45],['없음'],[0],[49],[0],['준수']];
val(capacity,'C13',200);get(capacity,'C15:C17').values=[[20],[8],[0.8]];val(capacity,'C19',120);
row(store,8,[45214,'AA',zones[0],'원목 인수','A1','산1',25,null,'A','R1']);
row(store,9,[45214,'AA',zones[0],'제품 출고','A1','산1',null,12.5,'A','R2']);
row(settle,8,['AA',zones[0],'A1']);val(b.worksheets.getItem('정산기한'),'C5',44000);get(settle,'H8:J8').values=[[550000,550000,45214]];
b.recalculate();
console.log('Test',get(view,'B18:H18').values,get(view,'B8:H8').values,get(settle,'B8:L8').values);
assert.equal(v(view,'E18'),20170*(0.5*(90000-22000)-13000)-14000000);
assert.equal(v(view,'G8'),169);assert.equal(v(settle,'E8'),25);assert.equal(v(settle,'L8'),'지급 완료');
assert.equal(v(rates,'C18'),44000);assert.equal(v(rates,'C13'),16.67);assert.equal(v(scores,'C21'),26);assert.equal(v(scores,'C31'),87.67);assert.equal(v(expenses,'C33'),0);
val(expenses,'C9',0);b.recalculate();assert.equal(v(view,'E18'),20170*(45000-13000)-14000000);
get(expenses,'C9').clear({applyTo:'contents'});b.recalculate();assert.ok(!v(view,'E18'));assert.equal(v(view,'C11'),43476);
val(rates,'C8',39499);b.recalculate();assert.equal(v(rates,'C9'),'무효');assert.ok(!v(rates,'C13'));
console.log('All tests done');
