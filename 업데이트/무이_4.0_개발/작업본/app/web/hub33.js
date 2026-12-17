/* 오늘 일정과 원장 검사를 분리한다. 계획·청구·확정값을 합산하지 않는다. */
window.hub33=(()=>{
const $1=(node,s)=>node.querySelector(s),money=n=>n==null?'—':nf(n)+'원',
qty=n=>n==null?'—':Number(n).toLocaleString('ko-KR',{minimumFractionDigits:2,maximumFractionDigits:2})+' t',
pad=n=>('0'+n).slice(-2),iso=d=>d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate()),
strday=s=>s.slice(5).replace('-','.')+' ('+'일월화수목금토'[new Date(s+'T12:00').getDay()]+')',
days=s=>Math.round((Date.parse(s)-Date.parse(today()))/86400000),
dd=x=>x.closed?'완료':x.days<0?'D+'+(-x.days):x.days===0?'오늘':'D−'+x.days,
group=x=>x.closed?'done':x.days<0?'late':x.days===0?'now':x.days<=7?'soon':'plan',
on=(h,s,fn)=>h.querySelectorAll(s).forEach(el=>el.onclick=async()=>{try{await fn(el)}catch(e){toast(e.message,'bad')}}),
gone=h=>!h.isConnected||!LOCKINFO.unlocked, open=x=>!x.closed,within=x=>open(x)&&x.days>=0&&x.days<=7,
btn=(key,title,ico='')=>`<button type="button" data-h33="${key}">${ico?icon(ico):''}${title}</button>`;
const labels={checks:'원장 검증',contracts:'계약 이행률',forms:'신청서·증명서 검사',journal:'업무일지',diff:'문서 비교',cost:'운송비·품질',health:'알림·진단'};
function list(items,care){
 return [...items.filter(x=>x.due).map(x=>({row:x,title:x.title,kind:x.area,due:x.due,source:x.owner||'직접 등록',closed:x.status==='처리 완료'})),...(care.schedule||[])].map(x=>({...x,days:days(x.due)})).sort((a,b)=>a.due.localeCompare(b.due)||Number(a.closed)-Number(b.closed)||a.title.localeCompare(b.title));
}
function saveTask(row,day){
 return Centers.taskForm(row||{due:day,area:'공장 운영'},()=>go('agenda',{day}));
}
function wire(h){
 on(h,'[data-h33]',b=>{
  const k=b.dataset.h33;
  if(k==='add')return saveTask(null,today());
  if(k==='refresh')return home();
  if(k in labels)return go('hub33',k);
  if(['recent','favorites','preview','clips'].includes(k))return quick33.open(k);
  if(['today','late','soon','all'].includes(k))return go('agenda',{focus:k,mode:k==='today'||k==='late'?k:'open'});
  if(k==='cash')return go('browse',{kind:'cash'});
  if(k==='contract')return go('contract');
  if(PAGES[k])go(k);
 });
}
async function home(){
 const h=document.getElementById('today33');if(!h)return;
 h.className='hh33';
 h.innerHTML=`<div class="bar33"><b>${strday(today())} · 오늘의 업무</b>${btn('add','일정 추가','plus')}${btn('all','월간 일정','calendar')}${btn('recent','최근 작업','undo')}${btn('favorites','즐겨찾기','folder')}${btn('preview','분할 보기','files')}${btn('clips','자주 쓰는 문구')}${btn('journal','업무일지')}${btn('forms','서식 검사')}${btn('health','알림 설정')}${btn('refresh','새로고침')}</div>
 <div id="due33" aria-live="polite">마감일을 불러오고 있어요.</div>
 <div id="flow33">원장을 읽고 있어요.</div>
 <form class="ask33"><label for="ask33">${icon('message')}업무 도우미</label><input id="ask33" maxlength="500" placeholder="업체명이나 궁금한 업무를 입력하세요" autocomplete="off"><button>질문하기</button></form>`;
 wire(h);
 $1(h,'form').onsubmit=e=>{e.preventDefault();window.ask33($1(h,'input').value.trim())};
 const a=$1(h,'#due33'),k=$1(h,'#flow33');
 const btnForms=$1(h,'[data-h33=forms]');
 async function updateForms(){
  if(gone(h)||CUR!=='home')return;
  try{
   let data=await api('/api/forms33');
   if(!data.running&&!data.stamp&&!gone(h)&&!data.error)data=await post('/api/forms33',{});
   btnForms.textContent=data.running?'서식 검사 중':data.stamp?'서식 확인 '+data.results.length+'건':'서식 검사';
   if(data.running)setTimeout(updateForms,2400);
  }catch{btnForms.textContent='서식 검사'}
 }
 setTimeout(updateForms,1600);
 const card=(key,name,value,cls='')=>`<button data-h33="${key}" class="${cls}"><span>${name}</span><strong>${esc(value)}</strong></button>`;
 Promise.all([api('/api/agenda'),api('/api/calendar33')]).then(([m,c])=>{
  if(gone(a))return;
  const tasks=list(m.items,c).filter(open),now=tasks.filter(x=>x.days===0),late=tasks.filter(x=>x.days<0),next=tasks.filter(x=>x.days>0&&x.days<=7);
  const lead=now[0]||next[0]||late[late.length-1]||tasks[0];
  a.innerHTML=card('today','오늘 마감',now.length+'건','now')+card('soon','내일 ~ 7일 뒤',next.length+'건','soon')+card('late','기한 경과',late.length+'건','late')+
  `<button class="lead33"><span>${lead?esc(strday(lead.due)+' · '+lead.kind+' · '+dd(lead)):'월간 일정'}</span><b>${esc(lead?.title||'예정된 업무가 없습니다.')}</b></button>`+
  (c.scheduleWarnings?.length?'<small>일부 기한은 원본 확인이 필요합니다.</small>':'');
  wire(a);$1(a,'.lead33').onclick=()=>go('agenda',{day:lead?.due});
 }).catch(e=>a.textContent='일정 확인 필요 · '+e.message);
 try{
  const x=await api('/api/hub33');if(gone(k))return;const s=x.summary;
  const planned=(x.cashPlan||[]).filter(r=>r.days>=0&&r.days<=7);
  const amount=planned.length&&planned.every(r=>r.amount!=null)?planned.reduce((v,r)=>v+Number(r.amount),0):null;
  k.innerHTML=card('checks','점검 항목',nf(s.alerts)+'건','late')+card('intake','오늘 입고',qty(s.inboundT))+card('prod','오늘 생산',qty(s.productionT))+card('prod','오늘 출하',qty(s.shippedT))+card('contracts','계약 이행률',nf(s.contracts)+'건 보기','soon')+
  card('cash','수금 계획 · D−7 이내',money(amount))+card('contract','청구 미수금',money(s.receivable))+card('alloc','허가 잔량 · 연결분',qty(s.remainingT),'now');
  const inbound=$1(k,'[data-h33=intake]');
  async function casUpdate(){
   if(gone(k)||CUR!=='home')return;
   if(!document.hidden)try{
    const source=await api('/api/cas331',{cache:'no-store'});
    if(gone(k)||CUR!=='home')return;
    const current=Number.isFinite(source.todayT);
    const val=current?source.todayT:(source.today===x.asOf?s.inboundT:null);
    $1(inbound,'strong').textContent=qty(val);
    $1(inbound,'span').textContent=current?'오늘 입고 · 계근대':Number.isFinite(val)?'오늘 입고 · 원장':'오늘 입고';
    inbound.title='계근 전표 조회 · '+(source.lastTicket?'최근 전표 '+source.lastTicket:'자료 연결 필요');
   }catch{}
   if(!gone(k)&&CUR==='home')setTimeout(casUpdate,60000);
  }
  casUpdate();
  const rates=(x.contracts||[]).filter(t=>Number.isFinite(t.progress)&&t.end&&t.end>=x.asOf&&(!t.start||t.start<=x.asOf)&&!['중지','완료','납품완료','취소'].includes(t.status));
  if(rates.length)k.insertAdjacentHTML('beforeend',`<div class="rates33">${rates.map(t=>`<button data-h33="contracts">${esc(t.name||t.company)} <b>${Number(t.progress).toFixed(2)}%</b></button>`).join('')}</div>`);
  k.insertAdjacentHTML('beforeend',`<small>${esc(x.asOf)} · — 자료 미확인 · 이행률은 계약별 진행량 기준 · 수금 계획은 조건부 포함${x.errors?.length?' 일부 원장 확인 필요.':''}</small>`);wire(k);
 }catch(e){k.textContent='원장 확인 필요 · '+e.message}
}
// 같은 날짜·입금처의 계획만 묶는다. 운영 원장 청구 잔액은 별도 줄이다.
function receipts(rows){
 const byPayer=new Map();
 for(const r of rows){
  const ledger=r.kind==='수금 예정'&&r.source==='운영 원장',payer=r.payer||r.company||'입금처 확인',amount=r.amount!==undefined?r.amount:r.expected;
  const key=JSON.stringify([ledger,payer]);
  if(!byPayer.has(key))byPayer.set(key,{payer,ledger,total:0,conditional:false,count:0});
  const g=byPayer.get(key);
  g.count++;
  g.conditional ||= !!r.conditional;
  g.total=Number.isSafeInteger(g.total)&&Number.isSafeInteger(amount)&&Number.isSafeInteger(g.total+amount)?g.total+amount:null;
 }
 const groups=[...byPayer.values()];
 const value=g=>g.total===null?'금액 확인':money(g.total);
 const title=groups.map(g=>[g.payer,g.count+'건',value(g),g.conditional?'조건부 포함':'',g.ledger?'청구 잔액':'수금 예정'].filter(Boolean).join(' ')).join(' · ');
 const html=groups.map(g=>`<span class="pay345${g.ledger?' bill345':''}"><span>${esc(g.payer)}</span><strong>${value(g)}</strong>${g.ledger||g.conditional?'<small>'+(g.ledger?'청구 잔액':'조건부')+'</small>':''}</span>`).join('');
 return {title,html};
}

async function calendar(host,items,arg={}){
 const h=document.createElement('section');h.className='hh33';h.id='cal33';
 $1(host,'.case-list').before(h);
 let focus=arg.focus||'day',day=arg.day||today(),month=day.slice(0,7),kind='전체';
 let c={};h.textContent='계약·수금 기한을 읽고 있어요.';
 try{c=await api('/api/calendar33')}catch(e){c.scheduleWarnings=[e.message]}
 if(gone(h))return;
 let data=list(items,c);
 function drawSource(){return ['전체',...new Set(data.map(x=>x.kind))]}
 function draw(){
  const scrollLeft=$1(h,'.days33')?.scrollLeft||0;
  const kinds=drawSource();
  if(!kinds.includes(kind))kind='전체';
  const rows=kind==='전체'?data:data.filter(x=>x.kind===kind);
  const monthHasCash=rows.some(x=>x.kind==='수금 예정'&&!x.closed&&x.due.startsWith(month+'-'));
  const [y,m]=month.split('-').map(Number),first=new Date(y,m-1,1),last=new Date(y,m,0).getDate();
  let grid=[...'일월화수목금토'].map(d=>' <b>'+d+'</b>').join('')+'<i></i>'.repeat(first.getDay());
  for(let i=1;i<=last;i++){
   const key=month+'-'+pad(i),hits=rows.filter(x=>x.due===key),active=hits.filter(open),item=active[0]||hits[0];
   const payments=active.filter(x=>x.kind==='수금 예정'),cash=receipts(payments);
   const other=active.find(x=>x.kind!=='수금 예정');
   const desc=payments.length?`<span class="pay-label345">수금 예정</span>${cash.html}${other?'<span>+ '+esc(other.kind)+'</span>':''}`:
       item?'<span>'+esc(item.closed?'완료':item.kind)+'</span>':'';
   const summary=esc([key,hits.length+'건',cash.title].filter(Boolean).join(' · '));
   grid+=`<button data-date="${key}" class="${key===today()?'today ':''}${item?group(item):''}${payments.length?' with-plan':''}" aria-pressed="${key===day&&focus==='day'}" aria-label="${summary}" title="${summary}">
    <b>${i}</b>${hits.length?`<em>${hits.length}</em>${desc}`:''}</button>`;
  }
  const tabs=[['day',strday(day),rows.filter(x=>x.due===day)],['today','오늘',rows.filter(x=>x.days===0&&open(x))],['soon','D−1 ~ 7',rows.filter(x=>x.days>0&&within(x))],['late','경과',rows.filter(x=>x.days<0&&open(x)).reverse()],['all',m+'월 전체',rows.filter(x=>x.due.startsWith(month))]];
  const shown=(tabs.find(t=>t[0]===focus)||tabs[0])[2];
  function eventText(r){
   if(r.kind!=='수금 예정'||r.row)return `<b>${esc(r.title)}</b>${r.amount!=null?`<span>${money(r.amount)}</span>`:''}`;
   const payer=r.payer||'입금처 확인';
   const note=r.title.startsWith(payer+' · ')?r.title.slice(payer.length+3):r.title;
   return `<b>${esc(payer)}${r.conditional?' · 조건부':''}</b><span class="pay-value345">${r.source==='운영 원장'?'청구 잔액':'예상 입금'} ${r.amount==null?'금액 확인':money(r.amount)}</span><small>${esc(note)}</small>`;
  }
  h.innerHTML=`<div class="bar33"><b>${y}년 ${m}월</b><button data-month="-1" aria-label="이전 달">‹</button><button data-month="0">오늘</button><button data-month="1" aria-label="다음 달">›</button>
  <select aria-label="마감 분류">${kinds.map(n=>`<option ${n===kind?'selected':''}>${esc(n)}</option>`).join('')}</select>
  <button class="add33">＋ ${strday(day)} 일정</button>${btn('health','알림 설정')}</div>
  <div class="calendar33${monthHasCash?' has-plan':''}"><div class="days33">${grid}</div>
  <div><div class="tabs33">${tabs.map(([id,title,set])=>`<button data-focus="${id}" aria-pressed="${id===focus}">${esc(title)} · ${set.length}</button>`).join('')}</div>
  <div class="deadlines33">${shown.map((r,i)=>`<button class="${group(r)}" data-row="${i}">
  <strong>${dd(r)}</strong><div><small>${esc(strday(r.due)+' · '+r.kind+' · '+(r.manualPlan?'직접 입력 계획':r.source))}</small>${eventText(r)}</div><span>${r.row?'편집':'내역'} ›</span></button>`).join('')||'<p>해당하는 일정이 없습니다.</p>'}</div></div></div>
  <small>직접 등록한 일정은 눌러서 수정하거나 완료할 수 있어요. 수금 예정은 부가세 포함 계획 금액입니다. 운영 원장의 청구 잔액은 별도로 표시합니다.</small>
  ${c.scheduleWarnings?.length?`<p>기한 확인 필요 · ${esc([...new Set(c.scheduleWarnings)].join(' · '))}</p>`:''}`;
  if(scrollLeft)$1(h,'.days33').scrollLeft=scrollLeft;
  wire(h);on(h,'.add33',()=>saveTask(null,day));
  on(h,'[data-date]',b=>{
   day=b.dataset.date;focus='day';draw();
   const panel=$1(h,'.tabs33');
   if(panel.getBoundingClientRect().top>window.innerHeight-150)panel.scrollIntoView({block:'center'});
  });
  on(h,'[data-month]',b=>{const n=Number(b.dataset.month);day=n?iso(new Date(y,m-1+n,1)):today();month=day.slice(0,7);focus=n?'all':'day';draw()});
  on(h,'[data-focus]',b=>{focus=b.dataset.focus;draw()});
  $1(h,'select').onchange=e=>{kind=e.target.value;draw()};
  on(h,'[data-row]',b=>{const r=shown[b.dataset.row];
   if(r.row)return saveTask(r.row,r.due);
   if(r.source==='수금 계획')return r.planSource?go('cashplan',{month:r.due.slice(0,7),due:r.due}):go('browse',{kind:'cash'});
   if(r.source==='운영 원장')return go('contract');
   if(r.source==='업무 기록')return go('browse');
   go('contracts2');
  });
 }
 draw();
 async function refresh(){
  if(gone(h)||CUR!=='agenda')return;
  if(!document.hidden)try{
   const n=await api('/api/calendar33',{cache:'no-store'});
   if(!gone(h)&&CUR==='agenda'&&(JSON.stringify(c)!==JSON.stringify(n)||h.querySelector('.retry345'))){
    c=n;data=list(items,c);draw();
   }
  }catch{if(!gone(h)&&!h.querySelector('.retry345'))h.insertAdjacentHTML('beforeend','<small class="retry345">일정 갱신 대기 중 · 이전 자료 표시</small>')}
  if(!gone(h)&&CUR==='agenda')setTimeout(refresh,60000);
 }
 setTimeout(refresh,60000);
}
async function forms(h,reload=false){
 h.innerHTML='<p>검사 현황을 읽고 있어요.</p>';
 const render=async start=>{
  let x;
  try{x=await(start?post('/api/forms33',{}):api('/api/forms33'))}catch(e){if(!gone(h))h.textContent=e.message;return}
  if(gone(h)||CUR!=='hub33')return;
  if(x.running){
   h.innerHTML=`<h3>신청서와 증명서를 읽고 있어요</h3><p>${nf(x.checked)} / ${nf(x.found||0)}개 · 다른 메뉴에서 계속 작업할 수 있어요.</p>
    <progress max="${x.found||1}" value="${x.checked}"></progress>`;
   setTimeout(()=>render(false),1100);return;
  }
  const rows=x.results||[],bad=x.unread||[];
  h.innerHTML=`<div class="bar33"><b>13번 수집신청 · 15번 미이용 인증서</b><button id="start33">${x.stamp?'변경분 다시 검사':'서식 검사 시작'}</button>${x.stamp?'<button data-book33>엑셀 받기</button>':''}</div>
  <p>저장된 엑셀의 셀 참조와 증명서 수집량·환산량·계근 합계·기간을 확인합니다. 원본 수식은 다시 계산하지 않습니다.</p>
  ${x.stamp?`<div class="fig33">${[['13번 양식',x.counts[13]||0],['15번 양식',x.counts[15]||0],['확인할 서류',rows.length],['읽기 보류',bad.length]].map(([s,n])=>`<div>${s}<strong>${nf(n)}건</strong></div>`).join('')}</div>
  <small>${esc(x.stamp.replace('T',' '))} · 엑셀 ${nf(x.checked)}개 · 양식 외 ${nf(x.other)}개 · 증명서 빈칸 ${nf(x.blanks)}개 · 변경 없음 ${nf(x.reused)}개</small>
  <details><summary>검사를 통과한 항목별 건수</summary><p>${Object.entries(x.passed||{}).map(([k,n])=>esc(k)+' '+nf(n)+'건').join(' · ')}</p></details>
  ${bad.length?`<details><summary>읽지 못한 자료</summary>${bad.map(r=>'<p>'+esc(r)+'</p>').join('')}</details>`:''}
  <div class="bar33"><select aria-label="양식 필터"><option value="">전체 양식</option><option>13번</option><option>15번</option></select>
  <input type="search" placeholder="파일명·확인할 항목" aria-label="서식 검색"><span></span></div><div class="items33"></div>`:''}`;
  on(h,'#start33',()=>render(true));
  if(!x.stamp)return;
  on(h,'[data-book33]',async()=>{
   const res=await fetch('/api/forms33.xlsx',{headers:{'X-Mui':'1'}});
   if(!res.ok)throw Error((await res.json()).error||'검사 내용을 확인하세요.');
   const url=URL.createObjectURL(await res.blob()),a=document.createElement('a');
   a.download='미이용_서식점검_'+x.stamp.slice(0,10)+'.xlsx';a.href=url;a.click();setTimeout(()=>URL.revokeObjectURL(url),60000);
  });
  function filter(){
   const v=$1(h,'select').value,q=$1(h,'input').value.toLowerCase(),r=rows.filter(t=>(!v||v===t.group)&&(t.name+' '+t.issues.join(' ')).toLowerCase().includes(q));
   $1(h,'.bar33 span').textContent=r.length+'건';
   $1(h,'.items33').innerHTML=r.map((t,i)=>`<div><b>${esc(t.group)} · ${esc(t.name)}</b><button data-src33="${i}">원본 받기</button><span>${esc(t.issues.join(' · '))}</span></div>`).join('')||'<p>해당하는 자료가 없습니다.</p>';
   on(h,'[data-src33]',async b=>{
    const t=r[b.dataset.src33],res=await fetch('/api/form-source33?id='+encodeURIComponent(t.ref),{headers:{'X-Mui':'1'}});
    if(!res.ok)throw Error((await res.json()).error||'원본 확인 필요');
    const url=URL.createObjectURL(await res.blob()),a=document.createElement('a');
    a.download=t.name.split(/[\\/]/).pop();a.href=url;a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
   });
  }
  $1(h,'select').onchange=filter;$1(h,'input').oninput=filter;filter();
 };
 return render(reload);
}
async function journal(h){
 h.innerHTML=`<div class="bar33"><b>업무일지</b><input type="date" aria-label="작성일" value="${today()}">
 <select aria-label="문구 형식"><option>오전·오후</option><option>대표 보고</option><option>카카오톡</option><option>공문 본문</option></select>
 <button data-copy33>문구 복사</button><button data-save33>파일 저장</button></div>
 <p>업무 일정에서 처리 완료로 바꾼 시각 기준입니다. 마감 예정과 같은 날 다시 연 업무는 빠집니다.</p>
 <textarea rows="13" aria-label="업무일지 본문"></textarea><div class="journal33"></div>`;
 const ta=$1(h,'textarea'),inp=$1(h,'input'),format=$1(h,'select'),out=$1(h,'.journal33');
 let seq=0,prev=inp.value,style=format.value,original='';
 async function load(){
  if(ta.value!==original&&!confirm('편집한 내용을 바꾸고 다시 불러올까요?')){inp.value=prev;format.value=style;return}
  prev=inp.value||today();inp.value=prev;style=format.value;
  const token=++seq;
  const {rows}=await api('/api/journal33?day='+encodeURIComponent(prev));
  if(gone(h)||seq!==token)return;
  const parts=['오전','오후'].map((s,i)=>{
   const a=rows.filter(x=>(+x.updated.slice(11,13)<12?0:1)===i);
   return s+'\n'+(a.map(r=>'• '+r.title+(style!=='카카오톡'&&r.memo?' — '+r.memo:'')).join('\n')||'완료 기록 없음');
  });
  const intro={'오전·오후':prev+' 업무일지','대표 보고':prev+' 주요 업무 '+rows.length+'건을 보고드립니다.','카카오톡':prev+' 업무 공유','공문 본문':'제목  '+prev+' 업무 처리 내역 안내\n\n1. 귀사의 발전을 기원합니다.\n2. 당일 업무 처리 내역을 다음과 같이 안내드립니다.'};
  ta.value=original=intro[style]+'\n\n'+parts.join('\n\n')+(style==='공문 본문'?'\n\n끝.':'');
  out.innerHTML=`<h3>일정 기록 · ${rows.length}건</h3>`+rows.map(r=>`<p>${esc(r.updated.slice(11,16)+' · '+r.area+' · '+r.title+' · 변경 '+r.version+'회')}</p>`).join('');
 }
 inp.onchange=format.onchange=()=>load().catch(e=>toast(e.message,'bad'));
 on(h,'[data-copy33]',async()=>{await navigator.clipboard.writeText(ta.value);toast('복사했습니다.')});
 on(h,'[data-save33]',()=>{const a=document.createElement('a');a.download=prev+'_업무일지.txt';a.href=URL.createObjectURL(new Blob(['\ufeff',ta.value],{type:'text/plain;charset=utf-8'}));a.click();setTimeout(()=>URL.revokeObjectURL(a.href),60000)});
 await load();
}
function load(arg){
 const h=document.getElementById('hub33'),mode=Object.hasOwn(labels,arg)?arg:'checks';
 h.className='hh33';
 h.innerHTML=`<div class="desk-title"><div><h2>업무 점검</h2><p>원장·신청서 검증과 업무 도구</p></div>${btn('all','월간 일정','calendar')}</div>
 <nav class="tabs33">${Object.entries(labels).map(([key,title])=>`<button data-h33="${key}" aria-pressed="${key===mode}">${title}</button>`).join('')}</nav><div class="content33"></div>`;
 wire(h);
 const c=$1(h,'.content33');
 if(mode==='health')return health33.render(c);
 if(mode==='forms')return forms(c);
 if(mode==='journal')return journal(c);
 if(['diff','cost'].includes(mode))return compare33.render(c,mode);
 return verify33.render(c,mode);
}
function hotkey(){
 if(location.hash!=='#care-search')return;
 if(!META||!LOCKINFO.unlocked||!CUR||!document.querySelector('#lock')?.classList.contains('hidden'))return setTimeout(hotkey,450);
 history.replaceState(null,'',location.pathname);window.ask33('');
}
window.addEventListener('hashchange',hotkey);hotkey();
return {calendar,home,load,receipts};
})();
page('hub33',{el:'pageHub33',title:'업무 점검',sub:'검증 · 일지 · 문서 비교 · 알림',icon:'scale',load:hub33.load});
