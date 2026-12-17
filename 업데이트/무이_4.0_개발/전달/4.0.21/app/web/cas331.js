// 카스 원본 조회. 재고와 기간별 입고 조회는 서로 다른 집계이며 전표를 원장에 저장하지 않는다.
(()=>{
'use strict';
const panel=document.getElementById('cas331');
if(!panel)return;
const q=s=>panel.querySelector(s);
const safe=v=>esc(String(v??''));
const plain=v=>safe(v||'—');
const tons=v=>safe(quantityText(v));
const qty=v=>Number.isFinite(v)?nf(v):'—';
const shortDate=d=>d?String(d).slice(5,10).replace('-','.'):'';
const dateRE=/^\d{4}-\d{2}-\d{2}$/;
const asDay=s=>dateRE.test(s)?s:'';
const active=()=>CUR==='intake'&&!document.hidden&&!document.getElementById('pageIntake').classList.contains('hidden')
  &&LOCKINFO.unlocked&&document.getElementById('lock').classList.contains('hidden');
const state={data:null,range:'latest',from:'',to:'',query:'',tab:'amount',ready:false,writing:false,reading:false,seq:0,folderDirty:false};
const presets=[['latest','최근 자료일'],['today','오늘'],['yesterday','전일'],['month','이번 달'],['all','전체'],['custom','기간 지정']];
const action=(id,label,attrs='')=>'<button type="button" data-cas-action="'+id+'" '+attrs+'>'+label+'</button>';
const note=s=>'<p class="cas-empty">'+safe(s)+'</p>';
const show=(selector,yes)=>{q(selector).hidden=!yes};
function init(){
 if(state.ready)return;
 state.ready=true;
 panel.setAttribute('aria-labelledby','cas331-title');
 panel.innerHTML='<div class="cas-head"><h2 id="cas331-title">'+icon('scale')+'원재료 입고 집계</h2>'+
  '<span class="cas-badge" id="cas331-mode">자료 확인 중</span><span class="cas-check" id="cas331-checked"></span>'+
  '<div class="cas-commands">'+action('refresh','새로 읽기')+
  action('config',icon('folder')+'자료 연결','aria-expanded="false" aria-controls="cas331-link"')+
  '<a class="cas-excel" aria-disabled="true">'+icon('download')+'엑셀 받기</a></div></div>'+
  '<div id="cas331-error" role="alert" hidden></div>'+
  '<div id="cas331-link" hidden><form class="cas-connect">'+
  '<label>계근 자료 파일 또는 폴더<input type="text" name="path" autocomplete="off" spellcheck="false" placeholder="엑셀·CSV 또는 폴더 전체 경로" required></label>'+
  '<label>재고 파일 단위<select name="unit"><option value="auto">자동 인식</option><option value="kg">kg</option><option value="t">t</option></select></label>'+
  '<button type="submit" class="cas-primary">연결 저장</button>'+action('unlink','연결 해제')+
  '</form><p class="cas-context" id="cas331-schedule"></p>'+
  '<p class="cas-context">연결한 폴더에 엑셀을 자동 저장하면 변경된 마감 자료를 다시 읽습니다. 재고 파일에는 기준일과 원료재고(kg 또는 t) 열이 필요합니다. 입고 전표는 kg 기준입니다.</p>'+
  '<div class="cas-sources"></div></div>'+
  '<div id="cas331-warnings"></div><div class="cas-kpis"></div>'+
  '<form class="cas-filter"><div class="cas-ranges" role="group" aria-label="입고 조회 기간">'+
  presets.map(([id,text])=>'<button type="button" data-cas-range="'+id+'" aria-pressed="'+(id===state.range)+'">'+text+'</button>').join('')+
  '</div><div class="cas-dates" hidden><input name="from" type="date" aria-label="입고 시작일"><span>~</span>'+
  '<input name="to" type="date" aria-label="입고 종료일"></div>'+
  '<label class="cas-find">'+icon('search')+'<input type="search" name="company" autocomplete="off" placeholder="거래처 검색" aria-label="입고 거래처 검색" maxlength="120"></label>'+
  '<button type="submit" class="cas-primary">조회</button></form>'+
  '<div class="cas-result"><div class="cas-period" aria-live="polite"></div>'+
  action('open','입고 상세','aria-expanded="false" aria-controls="cas331-detail"')+'</div>'+
  '<div id="cas331-detail" hidden><div class="cas-tabs" role="group" aria-label="상세 내역">'+
   [['amount','거래처·추이'],['tickets','최근 전표'],['revisions','재고 수정 이력']].map(([t,title])=>'<button type="button" data-cas-tab="'+t+'" aria-pressed="'+(t===state.tab)+'">'+title+'</button>').join('')+
  '</div><div id="cas331-view"></div></div>';
 panel.addEventListener('click',clicked);
 // 4.0.12: 누적 입고 칸을 누르면 아래 입고 전표 목록을 그 기간으로 연다. 엑셀은 직접 받아 저장(앱 창에서 링크 이동이 막힘).
 panel.addEventListener('click',e=>{
  const m=e.target.closest('.cas-metric[data-from]');if(m&&window.inShow){window.inShow(m.dataset.from,m.dataset.to);return}
  const x=e.target.closest('.cas-excel');if(x){e.preventDefault();if(x.getAttribute('aria-disabled')!=='true'&&x.href&&window.xlsxGet)window.xlsxGet(x.getAttribute('href'),x,'원재료입고_보고.xlsx')}
 });
 panel.addEventListener('keydown',e=>{const m=e.target.closest('.cas-metric[data-from]');if(m&&(e.key==='Enter'||e.key===' ')&&window.inShow){e.preventDefault();window.inShow(m.dataset.from,m.dataset.to)}});
 q('.cas-filter').addEventListener('submit',e=>{e.preventDefault();applyFilter(true)});
 q('.cas-find input').addEventListener('search',e=>{if(!e.target.value&&state.query)applyFilter(false)});
 q('.cas-connect').addEventListener('input',()=>{state.folderDirty=true});
 q('.cas-connect').addEventListener('submit',e=>{
  e.preventDefault();const f=e.target.elements;
  if(!f.path.value.trim())return report('파일 또는 폴더의 전체 경로를 입력해 주세요.');
  update({action:'config',path:f.path.value.trim(),unit:f.unit.value});
 });
}
function report(message=''){
 q('#cas331-error').textContent=message;show('#cas331-error',!!message);
}
function rangeDates(){
 const d=state.data;
 if(state.range==='custom')return [state.from,state.to];
 if(state.range==='all')return ['all',''];
 const end=state.range==='yesterday'?d?.yesterday:d?.today;
 if(state.range==='month'&&asDay(end))return [end.slice(0,8)+'01',end];
 if((state.range==='today'||state.range==='yesterday')&&asDay(end))return [end,end];
 return ['',''];
}
function params(){
 const [start,end]=rangeDates();
 const p=new URLSearchParams();
 if(start)p.set('from',start);
 if(end)p.set('to',end);
 if(state.query)p.set('q',state.query);
 return p.size?'?'+p:'';
}
function showPreset(key){
 q('.cas-ranges').querySelectorAll('button').forEach(el=>el.setAttribute('aria-pressed',String(el.dataset.casRange===key)));
 show('.cas-dates',key==='custom');
}
function applyFilter(expand){
 const f=q('.cas-filter').elements;
 const key=q('.cas-ranges [aria-pressed="true"]').dataset.casRange;
 if(key==='custom'&&(!f.from.value||!f.to.value||f.from.value>f.to.value))
  return report('입고 시작일과 종료일을 순서대로 지정해 주세요.');
 state.range=key;
 state.from=f.from.value;state.to=f.to.value;state.query=f.company.value.trim();
 if(expand){setDetail(true);if(state.tab==='revisions')state.tab='amount'}
 read();
}
function setDetail(yes){
 show('#cas331-detail',yes);
 q('[data-cas-action=open]').setAttribute('aria-expanded',String(yes));
 q('[data-cas-action=open]').textContent=yes?'상세 접기':'입고 상세';
}
async function clicked(e){
 const b=e.target.closest('button');if(!b||b.disabled)return;
 const {casRange:key,casTab:tab,casAction:op,casCompany:name,casDay:day}=b.dataset;
 const f=q('.cas-filter').elements;
 if(key){
  showPreset(key);
  if(key==='custom'){
   if(!f.from.value)f.from.value=asDay(state.data?.from)||asDay(state.data?.today);
   if(!f.to.value)f.to.value=asDay(state.data?.to)||asDay(state.data?.today);
   f.from.focus();
  }else applyFilter(false);
 }else if(tab){state.tab=tab;detail()}
 else if((name!=null||day)&&!state.writing){
  if(name!=null)f.company.value=name;
  if(day){showPreset('custom');f.from.value=day;f.to.value=day}
  state.tab='tickets';applyFilter(true);
 }else if(op==='open'){setDetail(q('#cas331-detail').hidden);detail()}
 else if(op==='config'){
  const open=q('#cas331-link').hidden;
  show('#cas331-link',open);b.setAttribute('aria-expanded',String(open));
  if(open){sources();q('.cas-connect input').focus()}
 }else if(op==='refresh')update({action:'refresh'});
 else if(op==='unlink'){
  if(!await confirmBox('추가한 자료 경로의 연결을 해제할까요? 원본 파일은 유지됩니다.','연결 해제'))return;
  if(active())update({action:'config',path:'',unit:'auto'});
 }
}
function sources(){
 const d=state.data||{},f=q('.cas-connect').elements;
 if(!state.folderDirty){f.path.value=d.path||'';f.unit.value=['kg','t'].includes(d.unit)?d.unit:'auto'}
 q('[data-cas-action=unlink]').disabled=state.writing||!d.path;
 q('#cas331-schedule').textContent=(d.dailySync?'매분 변경 확인 · 자정 기준 · 오전 9시 재확인':'자동 마감 설정 확인 필요')+(d.folder?'  ·  기본 폴더 '+d.folder:'');
 const s=d.sources||[];
 q('.cas-sources').innerHTML=s.length?
  '<details><summary>연결 자료 '+nf(s.length)+'개</summary><div>'+s.map(x=>'<p><span>'+plain(String(x.name||'').replace(/카스\s*계근\s*DB\s*\(읽기 전용\)|카스\s*계근\s*DB/g,'계근 자료'))+'</span><b>'+qty(x.rows)+'행</b><time>'+plain(x.day)+'</time></p>').join('')+'</div></details>':'';
}
function metric(tone,glyph,label,day,value,foot,from,to){
 const go=from?' data-from="'+safe(from)+'" data-to="'+safe(to||from)+'" role="button" tabindex="0" title="눌러서 이 기간 입고 전표 보기"':'';
 return '<div class="cas-metric'+(from?' click':'')+'"'+go+' style="--tone:var(--c'+tone+')"><div>'+icon(glyph)+'<b>'+label+'</b><time>'+safe(shortDate(day))+'</time></div>'+
  '<strong>'+tons(value)+(Number.isFinite(value)?'<small> t</small>':'')+'</strong>'+
  '<span title="'+safe(foot)+'">'+safe(foot)+'</span></div>';
}
function render(d){
 const live=d.mode==='live',missing=!d.latest,stale=asDay(d.latest)&&asDay(d.yesterday)&&d.latest<d.yesterday;
 const status=q('#cas331-mode');
 status.dataset.status=d.busy?'wait':(missing||stale?'stale':'ok');
 status.textContent=d.busy?'갱신 중':(live?'직접 연결':d.mode==='db'?'계근 자료 기준(잠정)':'파일 기준')+(missing?' · 입고 자료 없음':stale?' · 이전 자료':'');
 q('#cas331-checked').textContent=(d.checked?'확인 '+d.checked:'확인 시각 없음')+(d.lastTicket?'  ·  최근 계근 '+d.lastTicket:'');
 const warnings=(d.warnings||[]).filter(Boolean);
 q('#cas331-warnings').innerHTML=warnings.length===1?'<p>'+safe(warnings[0])+'</p>':warnings.length?'<details><summary>자료 확인 '+nf(warnings.length)+'건 · 자세히 보기</summary>'+
  warnings.map(x=>'<p>'+safe(x)+'</p>').join('')+'</details>':'';
 // 4.0.11: 원료 재고·전일 마감 잔량 대신 원재료(나무) 누적 입고. 미이용 = 주간현황 '수급'과 같은 기준, 연료용은 따로.
 const split=(w,f)=>'미이용 '+tons(w)+' t'+(f?' · 연료용 '+tons(f)+' t':'');
 const ly=Number.isFinite(d.lastYearT)&&d.lastYearT>0?' · 작년 같은 기간 '+tons(d.lastYearT)+' t':' · 작년 같은 기간 입고 없음';
 q('.cas-kpis').innerHTML=metric(2,'archive','올해 누적 입고',d.year0,d.yearT,Number.isFinite(d.yearT)?split(d.yearWoodT,d.yearFuelT)+ly:'입고 자료 없음',d.year0,d.today)+
  metric(4,'calendar','이번 달 누적 입고',d.month0,d.monthT,Number.isFinite(d.monthT)?split(d.monthWoodT,d.monthFuelT):'입고 자료 없음',d.month0,d.today)+
  metric(1,'scale','오늘 입고',d.today,d.todayT,'전체 거래처 · 계근 끝난 전표',d.today)+
  metric(3,'truck','전일 입고',d.yesterday,d.yesterdayT,'전체 거래처',d.yesterday);
 const rev=q('[data-cas-tab=revisions]');if(rev)rev.hidden=d.mode==='db';
 if(d.mode==='db'&&state.tab==='revisions')state.tab='amount';
 const period=d.from&&d.to?(d.from===d.to?d.from:d.from+' ~ '+d.to):d.from||d.to||'해당 기간 없음';
 q('.cas-period').innerHTML='<span>'+safe(period)+'</span><span>'+safe(state.query||'전체 거래처')+'</span><span>입고 '+qty(d.count)+'건</span><b>'+tons(d.totalT)+(Number.isFinite(d.totalT)?' t':'')+'</b>';
 if(!q('#cas331-link').hidden)sources();
 detail();
}
function bars(rows,byDay){
 const limit=Math.max(0,...rows.map(x=>Number.isFinite(x.tons)?Math.abs(x.tons):0));
 return '<section><h3>'+icon(byDay?'trend':'bars')+(byDay?'일별 입고 추이':'거래처별 입고')+'<small>'+(byDay?'자료가 있는 날 · 최신순':'입고량순')+' · t</small></h3>'+
  (!rows.length?note('선택한 조건에 맞는 입고 자료가 없습니다.'):'<div class="cas-bars">'+rows.map((x,i)=>{
   const name=byDay?x.date:x.name;
   const amount=x.tons,ratio=limit>0&&Number.isFinite(amount)?Math.min(100,Math.abs(amount)*100/limit):0;
   const attr=byDay?'data-cas-day':'data-cas-company';
   const cls=!name?' disabled':' '+attr+'="'+safe(name)+'"';
   const tint=amount<0?5:byDay?2:[1,4,3,2,5,6][i%6];
   return '<button type="button"'+cls+' title="'+(name?safe(name)+' 전표 보기':'미기재')+'">'+
    '<span>'+plain(name)+'</span><small>'+qty(x.count)+'건</small><i aria-hidden="true"><i style="width:'+ratio+'%;background:var(--c'+tint+')"></i></i><b>'+tons(amount)+'</b></button>';
  }).join('')+'</div>')+'</section>';
}
function table(heading,columns,rows){
 if(!rows.length)return note(heading+' 내역이 없습니다.');
 return '<div class="cas-scroll" tabindex="0" role="region" aria-label="'+heading+'"><table><thead><tr>'+
  columns.map(([key,fn,num])=>'<th scope="col"'+(num?' class="n"':'')+'>'+key+'</th>').join('')+'</tr></thead><tbody>'+
  rows.map(x=>'<tr>'+columns.map(([key,fn,num])=>'<td'+(num?' class="n"':'')+'>'+fn(x)+'</td>').join('')+'</tr>').join('')+
  '</tbody></table></div>';
}
function detail(){
 if(q('#cas331-detail').hidden||!state.data)return;
 const d=state.data;
 q('.cas-tabs').querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.casTab===state.tab)));
 const target=q('#cas331-view');
 let html;
 if(state.tab==='amount'){
  const companies=[...(d.companies||[])].sort((a,b)=>(b.tons??-Infinity)-(a.tons??-Infinity));
  const days=[...(d.days||[])].reverse();
  html='<div class="cas-charts">'+bars(companies,false)+bars(days,true)+'</div>';
 }else if(state.tab==='tickets'){
  html=table('최근 입고 전표',[
   ['계근일',r=>plain(r.date)],['시간',r=>plain(r.time)],['거래처',r=>plain(r.company)],['품목',r=>plain(r.item)],['입고량 (t)',r=>tons(r.tons),true],
   ['자료',r=>plain(r.source)+(r.sheet?' · '+safe(r.sheet):'')+(r.row?' · '+safe(r.row)+'행':'')]
  ],d.tickets||[]);
 }else{
  html='<p class="cas-context">공장 전체 원료 재고의 수정 기록입니다.</p>'+table('재고 수정',[
   ['기준일',r=>plain(r.date)],['변경 확인 시각',r=>plain(r.at)],['수정 전 (t)',r=>tons(r.before),true],['수정 후 (t)',r=>tons(r.after),true],
   ['증감 (t)',r=>{
    if(!Number.isFinite(r.before)||!Number.isFinite(r.after))return '—';
    const v=r.after-r.before;
    return '<b class="'+(v>0?'cas-plus':v<0?'cas-minus':'')+'">'+(v>0?'+':'')+tons(v)+'</b>';
   },true]
  ],d.revisions||[]);
 }
 if(target.casMarkup!==html){target.innerHTML=html;target.casMarkup=html}
}
function excel(path){
 const a=q('.cas-excel');
 if(path){a.href=path;a.removeAttribute('aria-disabled')}
 else{a.removeAttribute('href');a.setAttribute('aria-disabled','true')}
}
async function read(auto=false){
 if(!active()||state.writing||(auto&&state.reading))return;
 const token=++state.seq;
 state.reading=true;
 if(!auto){report();excel('');q('.cas-period').textContent='입고 자료를 읽는 중…';}
 panel.setAttribute('aria-busy','true');
 try{
  let query=params();
  let data=await api('/api/cas331'+query,{cache:'no-store'});
  if(token!==state.seq||!active())return;
  // 자정 뒤 오늘·전일·이번 달의 조회 기간을 서버 기준일에 맞춘다.
  state.data=data;
  const rollover=params();
  if(rollover!==query){
   query=rollover;data=await api('/api/cas331'+query,{cache:'no-store'});
   if(token!==state.seq||!active())return;
   state.data=data;
  }
  report();render(data);
  excel('/api/intake/report.xlsx'+query);
 }catch(e){
  if(token!==state.seq||!active())return;
  excel('');
  q('.cas-period').textContent='조회 중단';
  q('#cas331-mode').textContent='확인 필요';
  q('#cas331-mode').dataset.status='stale';
  state.data=null;
  q('.cas-kpis').replaceChildren();q('#cas331-checked').textContent='';
  q('#cas331-view').replaceChildren();q('#cas331-view').casMarkup='';
  q('#cas331-warnings').replaceChildren();
  report(e.message||'계근 자료를 읽지 못했습니다.');
 }finally{
  if(token===state.seq){state.reading=false;panel.setAttribute('aria-busy','false')}
 }
}
async function update(payload){
 if(!active()||state.writing)return;
 ++state.seq;state.reading=false;state.writing=true;
 const ctl=[...panel.querySelectorAll('.cas-connect :is(input,select,button),[data-cas-action=refresh],.cas-filter :is(button,input)')];
 ctl.forEach(b=>b.disabled=true);
 const ref=q('[data-cas-action=refresh]');
 ref.textContent='확인 중…';report();excel('');
 try{
  await post('/api/cas331',payload);
  if(payload.action==='config')state.folderDirty=false;
 }catch(e){
  if(active()){report(e.message||'자료 연결을 확인해 주세요.');if(state.data)excel('/api/intake/report.xlsx'+params())}
  return;
 }finally{
  state.writing=false;
  ctl.forEach(b=>b.disabled=false);
  ref.textContent='새로 읽기';
  q('[data-cas-action=unlink]').disabled=!state.data?.path;
 }
 await read();
}
window.casLoad331=()=>{init();return read()};
setInterval(()=>{if(state.ready&&active())read(true)},60000);
document.addEventListener('visibilitychange',()=>{if(state.ready&&active())read(true)});
})();
