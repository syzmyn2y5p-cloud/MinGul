// 원본 파일의 계획과 직접 입력을 구분한다. 실제 입금 원장은 변경하지 않는다.
(()=>{
'use strict';
const el=document.getElementById('cash332');
if(!el)return;
const $=s=>el.querySelector(s);
const endpoint='/api/cash332';
const taxName={net:'별도',gross:'포함',zero:'미적용'};
const showQty=n=>nf(n,2);
const money=n=>won(n)+'원';
const label=m=>m.slice(0,4)+'년 '+Number(m.slice(5))+'월';
const shift=(m,n)=>{
 const k=Number(m.slice(0,4))*12+Number(m.slice(5))-1+n;
 return String(Math.floor(k/12)).padStart(4,'0')+'-'+String(k%12+1).padStart(2,'0');
};
let data=null, dirty=false, busy=false, editing=null, ticket=0;
const btn=(op,title,cls='',extra='')=>`<button type="button" data-cash="${op}" class="${cls}" ${extra}>${title}</button>`;
const tag=(op,label,id,cls='')=>btn(op,label,cls,`data-entry="${id}"`);
const taxOptions='<option value="net">별도 (10%)</option><option value="gross">포함 (10%)</option><option value="zero">미적용 (0%)</option>';
const val=(name,title,attrs='')=>`<label>${title}<input type="text" name="${name}" ${attrs}></label>`;
const num=(name,title,required=false)=>val(name,title,'class="cf-num" maxlength="24" '+(required?'required inputmode="decimal"':'inputmode="numeric"'));
const fieldLabels={month:'계획월',due:'수금 예정일',company:'발전사·거래처',item:'품목',contract:'계약·차수',qty:'예상 수량',price:'단가',vat:'단가 부가세',bonus:'인센티브',penalty:'페널티',adjustVat:'조정액 부가세',source:'예측 근거',note:'메모',expected:'예상 수금액'};
function init(){
 el.innerHTML=`
 <div class="cf-heading"><div><h1>회사 수금계획</h1><p>월별 예측 · 입금 실적과 별도 관리</p></div>
  <div class="cf-tools">${btn('refresh','새로 읽기')}
   <a class="cf-export" data-scope="month">${icon('download')}월간 엑셀</a>
   <a class="cf-export" data-scope="year">${icon('download')}연간 엑셀</a>
   ${btn('new',icon('plus')+'계획 추가','cf-primary')}
  </div>
 </div>
 <div class="cf-message" role="alert" hidden></div>
 <div class="cf-main" hidden>
 <div class="cf-controls">
  <div class="cf-tools">${btn('prev','‹','','aria-label="이전 달"')}<input type="month" aria-label="계획월 조회" class="cf-month">${btn('next','›','','aria-label="다음 달"')}</div>
  <div class="cf-tools">${btn('current','이번 달')}${btn('next1','다음 달')}${btn('next2','다다음 달')}</div>
  ${btn('copy',icon('files')+'다음 달로 복사','cf-copy')}
 </div>
 <div class="cf-sources"></div>
 <div class="cf-kpis"></div>
 <form class="cf-form" hidden autocomplete="off">
  <div class="cf-section"><h2>${icon('edit')}<span></span></h2>${btn('close',icon('x'),'','aria-label="입력 닫기"')}</div>
  <div class="cf-fields">
   <label>계획월<input name="month" type="month" required></label>
   <label>수금 예정일 · 선택<input name="due" type="date"></label>
   ${val('company','발전사·거래처','list="cash332-companies" maxlength="80" required')}
   ${val('item','품목','list="cash332-items" maxlength="60" required')}
   ${val('contract','계약·차수 · 선택','maxlength="90"')}
  </div>
  <datalist id="cash332-companies"></datalist>
  <datalist id="cash332-items"><option>목재펠릿</option><option>목재칩</option></datalist>
  <div class="cf-fields cf-price">
   ${num('qty','예상 수량 (t)',true)}${num('price','단가 (원/t)',true)}
   <label>단가 부가세<select name="vat">${taxOptions}</select></label>
   ${num('bonus','+ 인센티브 (원)')}${num('penalty','− 페널티 (원)')}
   <label>조정액 부가세<select name="adjustVat"><option value="same">단가와 동일</option>${taxOptions}</select></label>
  </div>
  <p>수량과 단가는 소수 둘째 자리까지, 인센티브와 페널티는 건별 총액을 양수로 입력하세요.</p>
  <details class="cf-notes"><summary>예측 근거와 메모</summary><div>
   ${val('source','예측 근거','maxlength="180"')}${val('note','메모','maxlength="320"')}</div></details>
  <div class="cf-preview" aria-live="polite"></div>
  <div class="cf-save"><p>물품대 원 단위 반올림 · 부가세 원 미만 절사</p>
   ${btn('close','취소')}<button class="cf-primary" type="submit">계획 저장</button></div>
  <div class="cf-form-error" role="alert" hidden></div>
 </form>
 <div class="cf-records">
  <div class="cf-section"><h2>${icon('calendar')}<span></span></h2><p></p></div>
  <div class="cf-tools cf-modes" role="group" aria-label="수금계획 보기">${btn('calendar',icon('calendar')+'달력')}${btn('table','표')}</div>
  <div class="cf-calendar"></div><div class="cf-table"></div>
 </div>
 <details class="cf-history cf-done" hidden><summary></summary><div></div></details>
 <details class="cf-history cf-duplicates" hidden><summary></summary><div></div></details>
 <div class="cf-trend">
  <div class="cf-section"><h2>${icon('bars')}<span></span></h2><p></p></div>
  <div class="cf-graph"></div><p class="cf-selected" aria-live="polite"></p>
 </div>
 <details class="cf-history"><summary>변경 이력 · 제외한 계획 복원</summary><div class="cf-log"></div></details>
 </div>`;
 const form=$('.cf-form');
 form.addEventListener('submit',save);
 form.addEventListener('input',()=>{dirty=true;showError('');preview()});
 form.addEventListener('change',e=>{
   if(e.target.name==='month')limitDate();
   if(e.target.classList.contains('cf-num'))normalize(e.target);
   preview();
 });
 $('.cf-month').addEventListener('change',e=>{
  const m=e.target.value;e.target.value=data.month;
  if(/^\d{4}-\d{2}$/.test(m))go(m);
 });
 el.addEventListener('click',e=>{const b=e.target.closest('[data-cash]');if(b&&!busy)clicked(b).catch(err=>showError(err.message))});
 const hint=e=>{const b=e.target.closest('button[data-month]');if(b)yearHint(b.dataset.month)};
 $('.cf-graph').addEventListener('focusin',hint);
 $('.cf-graph').addEventListener('mouseover',hint);
 $('.cf-graph').addEventListener('mouseleave',()=>{if(data)yearHint(data.month)});
}
function yearHint(month){
 const r=data.series.find(t=>t.month===month);
 if(r)$('.cf-selected').textContent=label(r.month)+'  ·  '+(r.count?nf(r.count)+'건  ·  '+showQty(r.qty)+' t  ·  '+money(r.expected):'등록한 계획 없음');
}
function showError(s){
 const node=$('.cf-form').hidden?$('.cf-message'):$('.cf-form-error');
 for(const p of [$('.cf-message'),$('.cf-form-error')]){p.textContent=p===node?s:'';p.hidden=p!==node||!s}
 if(s)node.scrollIntoView({block:'nearest'});
}
function lock(v){
 busy=v;
 el.setAttribute('aria-busy',String(v));
 el.inert=v;
}
// 수금 계획 원본·직접 입력을 합친 월별 조회 결과를 표와 달력이 공유한다.
let calendarView=true,selectedDue=null;
function calendarPanel(){
 const cal=$('.cf-calendar'), table=$('.cf-table');
 const rows=data.rows;
 cal.hidden=!calendarView;
 table.hidden=calendarView;
 $('[data-cash=calendar]').setAttribute('aria-pressed',String(calendarView));
 $('[data-cash=table]').setAttribute('aria-pressed',String(!calendarView));
 $('.cf-records .cf-section p').textContent=calendarView?'예상 수금액 · 부가세 포함 · 날짜를 누르면 상세 내역을 볼 수 있어요.':
  (data.sync?.imported?'정산물량은 선금·별도 품질조정 물량 제외 · ':'')+'금액 원 · 수량 t · 단가 원/t';
 if(!calendarView)return;
 const [year,month]=data.month.split('-').map(Number),first=new Date(year,month-1,1).getDay(),last=new Date(year,month,0).getDate();
 const days=new Map();
 for(const r of rows){
  const key=r.due||'';
  if(!days.has(key))days.set(key,[]);
  days.get(key).push(r);
 }
 if(selectedDue&&!selectedDue.startsWith(data.month+'-'))selectedDue=null;
 if(selectedDue===''&&!days.has(''))selectedDue=null;
 const title=key=>key?Number(key.slice(-2))+'일':'예정일 미정';
 function dateButton(key,content,c,info){
  return btn('day',content,c,`data-due="${key}" aria-pressed="${key===selectedDue}" aria-label="${esc(info)}" title="${esc(info)}"`);
 }
 let grid=[...'일월화수목금토'].map(day=>'<b>'+day+'</b>').join('')+'<i></i>'.repeat(first),mobile='';
 for(let day=1;day<=last;day++){
  const key=data.month+'-'+String(day).padStart(2,'0'),due=days.get(key)||[],{html,title:hint}=hub33.receipts(due);
  const dateInfo=[key,key===data.today?'오늘':'',hint||'예정 없음'].filter(Boolean).join(' · ');
  grid+=dateButton(key,`<b>${day}</b>${due.length?`<em>${due.length}건</em>`:''}${html}`,
   'cf-date'+(due.length?' with-plan':'')+(key===data.today?' today':''),dateInfo);
  if(due.length)mobile+=dateButton(key,`<b>${day}일</b><span>${html}</span>`,'cf-due-line',dateInfo);
 }
 const unknown=days.get('')||[],detail=days.get(selectedDue)||[];
 const total=items=>money(items.reduce((sum,r)=>sum+r.expected,0));
 const aside=unknown.length?dateButton('',`예정일 미정 · ${nf(unknown.length)}건 · ${total(unknown)}`,'cf-undated','예정일 미정 내역'):'';
 const lines=detail.map(r=>`<div class="cf-detail-row"><div><b>${esc(r.company)}</b>${r.conditional?' <span class="cf-flag">조건부</span>':''}
   <small>${esc([r.item,r.contract,r.note].filter(Boolean).join(' · '))}</small>
   ${r.imported?'<small>'+esc(r.source)+'</small>':''}</div>
   <strong>${money(r.expected)}</strong>${r.imported?'':tag('edit','수정',r.id)}</div>`).join('');
 cal.innerHTML=`<div class="cf-grid">${grid}</div>${aside}
  ${selectedDue===null?`<div class="cf-mobile-list">${mobile}</div>${rows.length?'':'<p class="cf-empty">이 달에 등록한 수금계획이 없습니다.</p>'}`:
  `<div class="cf-daily"><div class="cf-section"><h3>${title(selectedDue)} · ${detail.length?nf(detail.length)+'건 · '+total(detail):'예정 없음'}</h3>
    <div class="cf-tools">${selectedDue?btn('newDay','이 날짜에 추가'):''}${btn('allDays','월 전체')}</div></div>${lines}</div>`}`;
}

function render(){
 const d=data, t=d.totals, count=t.count;
 $('.cf-main').hidden=false;
 $('.cf-month').value=d.month;
 const cur=d.today.slice(0,7);
 for(const [i,op] of ['current','next1','next2'].entries()){
  $('[data-cash='+op+']').setAttribute('aria-pressed',String(d.month===shift(cur,i)));
 }
 const manual=d.manualCount??count;
 $('.cf-copy').hidden=!manual;
 $('.cf-copy').disabled=!manual;
 const source=d.sync||{}, done=d.completed||[],dups=d.conflicts||[];
 const flags=d.rows.filter(r=>r.conditional);
 const notes=(source.sources||[]).map(r=>esc(r.name)+(r.headerDates.length?' · 표제 기준일 '+r.headerDates.map(esc).join(', '):''));
 const sourceLine=notes.length?notes.join(' · '):'이 달의 원본 계획 없음';
 $('.cf-sources').innerHTML=`<div><strong>${icon('files')}${sourceLine}</strong>
 <span>원본 예정 ${nf(source.imported||0)}건 · 직접 입력 ${nf(manual)}건 · 자동 확인 <time>${esc((source.checked||'').slice(-8))}</time></span></div>
 ${flags.length?'<p>조건부·미확정 '+nf(flags.length)+'건 '+money(flags.reduce((a,r)=>a+r.expected,0))+' 포함</p>':''}
 ${source.warning?'<p class="cf-warning">'+esc(source.warning)+'</p>':''}`;
 $('.cf-done').hidden=!done.length;
 $('.cf-done summary').textContent='원본의 수금 완료 '+nf(done.length)+'건 · '+money(done.reduce((a,r)=>a+r.expected,0))+' · 계획과 별도';
 $('.cf-done div').innerHTML=done.map(r=>`<p>${esc(r.due)} 예정 · ${esc(r.company)} · ${money(r.expected)} · ${esc(r.source)}</p>`).join('');
 $('.cf-duplicates').hidden=!dups.length;
 $('.cf-duplicates summary').textContent='원본과 겹치는 직접 입력 '+nf(dups.length)+'건 · 원본만 합산';
 $('.cf-duplicates div').innerHTML=dups.map(r=>`<p>${esc(r.due)} · ${esc(r.company)} · ${esc(r.item)} ${esc(r.contract)} · ${money(r.expected)} ${tag('edit','수정',r.id)} ${tag('delete','제외',r.id)}</p>`).join('');
 for(const link of el.querySelectorAll('.cf-export')){
  const scope=link.dataset.scope, enabled=scope==='year'?(d.year.count||d.completedYear):(count||done.length);
  if(enabled)link.href=endpoint+'.xlsx?month='+d.month+'&scope='+scope;else link.removeAttribute('href');
  link.setAttribute('aria-disabled',String(!enabled));
 }
 const metric=(tone,glyph,name,value,desc)=>`<section style="--tone:var(--c${tone})"><h3>${icon(glyph)}${name}</h3><strong>${count?value:'—'}</strong><small>${desc}</small></section>`;
 $('.cf-kpis').innerHTML=metric(2,'trend','예상 수금액',money(t.expected),'부가세 포함')+
  metric(1,'scale','예상 정산물량',showQty(t.qty)+' t',nf(t.companies)+'개 거래처 · '+nf(count)+'건')+
  metric(4,'contract','예상 공급가액',money(t.supply),'부가세 '+(count?money(t.tax):'—'))+
  metric(3,'sliders','인센티브 합계',money(t.bonus),'페널티 '+(count?money(t.penalty):'—'));
 const options=[...new Set([...d.partners,'한국남동발전','한국남부발전','에스지씨에너지','한화에너지','CGN대산전력','한국서부발전'])];
 $('#cash332-companies').innerHTML=options.map(v=>'<option value="'+esc(v)+'"></option>').join('');
 $('.cf-records h2 span').textContent=label(d.month)+' 수금계획';
 calendarPanel();
 $('.cf-table').innerHTML=count?`<table><thead><tr>
   <th>예정일</th><th>발전사·거래처</th><th>품목·계약</th><th>수량</th><th>단가</th><th>인센티브<br>페널티</th><th>예상 수금액<br>부가세 포함</th><th>관리</th>
  </tr></thead><tbody>${d.rows.map(rowHTML).join('')}</tbody><tfoot><tr>
   <td colspan="3">합계</td><td>${showQty(t.qty)}</td><td></td><td><em>+${nf(t.bonus)}</em><small>−${nf(t.penalty)}</small></td>
   <td>${nf(t.expected)}</td><td></td></tr></tfoot></table>`:
  '<div class="cf-empty">이 달에 등록한 수금계획이 없습니다.</div>';
 $('.cf-trend h2 span').textContent=d.month.slice(0,4)+'년 월별 예상 수금액';
 $('.cf-trend .cf-section p').textContent='연간 합계  '+(d.year.count?money(d.year.expected):'—')+'  ·  부가세 포함';
 const max=Math.max(1,...d.series.map(t=>t.expected));
 $('.cf-graph').innerHTML=d.series.map((r,i)=>{
  const v=r.count?money(r.expected):'계획 없음';
  return btn('period',`<span><i style="height:${(100*r.expected/max).toFixed(3)}%"></i></span>${i+1}월`,'',
   `data-month="${r.month}" title="${v}" aria-label="${i+1}월 ${v}" aria-pressed="${d.month===r.month}"`);
 }).join('');
 yearHint(d.month);
 $('.cf-log').innerHTML=d.history.length?'<p>이 달의 최근 변경 80건까지 표시합니다.</p>'+d.history.map(historyHTML).join(''):'<p>변경 이력이 없습니다.</p>';
}
function rowHTML(r){
 const source=r.imported===true, q=source&&(r.kind!=='정산'||r.sourceQty==null)?'—':showQty(r.qty);
 const raw=r.sourceQty!=null&&r.kind!=='정산'?'산정 기준 '+showQty(r.sourceQty)+' t':r.contractQty!=null?'계약 '+showQty(r.contractQty)+' t':'';
 const name=source&&r.contract&&r.item===r.kind?r.contract:r.item;
 const sub=r.contract&&r.contract!==name?r.contract:'';
 const manage=source?
  `<details><summary>원본 ${nf(r.sourceRow)}행</summary><p>${esc(r.source)}<br>${esc(r.note)}<br>${raw}</p></details>`:
  `<div>${tag('edit','수정',r.id)}${tag('delete','제외',r.id,'cf-delete')}</div>`;
 return `<tr><td>${r.due?r.due.slice(5).replace('-','.'):'미정'}</td>
  <td>${esc(r.company)}${r.conditional?'<small class="cf-flag">조건부·미확정</small>':''}</td>
  <td>${esc(name)}${sub?'<small>'+esc(sub)+'</small>':''}${source&&r.ratio&&r.ratio!=='1'?'<small>정산 '+nf(Number(r.ratio)*100,2)+'%</small>':''}</td>
  <td>${q}</td><td>${r.price?unitPriceText(Number(r.price)):'—'}<small>${r.vat==='zero'?'부가세 미적용':'부가세 '+(r.vat==='net'?'별도':'포함')}</small></td>
  <td>${r.bonus?'<em>+'+nf(r.bonus)+'</em>':''}${r.penalty?'<small>−'+nf(r.penalty)+'</small>':''}${!r.bonus&&!r.penalty?'—':''}</td>
  <td><strong>${nf(r.expected)}</strong></td><td>${manage}</td></tr>`;
}
function historyHTML(h){
 const item=h.after||h.before;
 const t=(r,k)=>!r?'—':k==='qty'?showQty(r[k])+' t':k==='price'?unitPriceText(Number(r[k]))+'원/t':
   ['bonus','penalty','expected'].includes(k)?money(r[k]):k==='vat'||k==='adjustVat'?taxName[r[k]]:esc(r[k]||'—');
 const details=Object.keys(fieldLabels).filter(k=>h.before?.[k]!==h.after?.[k]&&!!(h.before?.[k]||h.after?.[k]))
   .map(k=>`<li>${fieldLabels[k]}  ${t(h.before,k)} → ${t(h.after,k)}</li>`).join('');
 return `<div><details><summary>${esc(h.changed)} · ${esc(h.action)} · ${esc(item.company)} · ${money(item.expected)}</summary>
  <ul>${details}</ul></details>${h.restorable?tag('restore','복원',h.id):''}</div>`;
}


function parse(v,d=false){
 const s=v.trim();
 if(!s&&!d)return 0n;
 if(!/^(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?$/.test(s)||(!d&&s.includes('.')))return null;
 const [a,b='']=s.replace(/,/g,'').split('.');
 return BigInt(a+(d?b.padEnd(2,'0'):''));
}
function normalize(inp){
 const d=['qty','price'].includes(inp.name);
 const n=parse(inp.value,d);
 if(n!==null&&n<=100000000000000n)inp.value=d?nf(Number(n)/100,2):nf(Number(n));
}
function preview(){
 const f=$('.cf-form').elements,p=$('.cf-preview');
 const q=parse(f.qty.value,true),u=parse(f.price.value,true),b=parse(f.bonus.value),c=parse(f.penalty.value);
 if([q,u,b,c].includes(null)||!q||!u){
  p.textContent='예상 수량과 단가를 입력하면 공급가액과 수금액을 계산합니다.';return;
 }
 const base=(q*u+5000n)/10000n;
 if(!base||base>=100000000000000n||b>=100000000000000n||c>=100000000000000n){
  p.textContent='수량과 단가, 조정액 범위를 확인하세요.';return;
 }
 const a={gross:0n,net:0n,zero:0n};
 a[f.vat.value]+=base;
 a[f.adjustVat.value==='same'?f.vat.value:f.adjustVat.value]+=b-c;
 const tax=a.net/10n+a.gross/11n,supply=base+b-c-a.gross/11n;
 if(supply<0n||tax<0n){p.textContent='공급가액 또는 세액이 음수입니다. 페널티와 부가세 기준을 확인하세요.';return}
 p.innerHTML=['물품대','공급가액','부가세','예상 수금액'].map((title,i)=>
  `<span>${title}<strong>${money(Number([base,supply,tax,supply+tax][i]))}</strong></span>`).join('');
}
function limitDate(){
 const {month,due}=$('.cf-form').elements;
 if(month.value){
   const [y,m]=month.value.split('-').map(Number);
   due.min=month.value+'-01';
   due.max=month.value+'-'+new Date(y,m,0).getDate();
   if(due.value&&(due.value<due.min||due.value>due.max))due.value='';
 }
}
function editor(row,focus=true){
 const form=$('.cf-form'),f=form.elements;
 editing=row?{id:row.id,revision:row.revision}:null;
 form.reset();
 form.hidden=false;
 form.querySelector('h2 span').textContent=row?'계획 수정':'새 수금계획';
 form.querySelector('button[type=submit]').textContent=row?'수정 저장':'계획 저장';
 const values=row||{month:data.month,item:'목재펠릿',bonus:0,penalty:0};
 for(const k of Object.keys(fieldLabels))if(f.namedItem(k)&&values[k]!=null)f.namedItem(k).value=values[k];
 if(row?.vat===row?.adjustVat)f.adjustVat.value='same';
 for(const input of form.querySelectorAll('.cf-num'))normalize(input);
 $('.cf-notes').open=!!(row?.note||row?.source);
 dirty=false;limitDate();preview();showError('');
 if(focus){form.scrollIntoView({block:'nearest'});f.company.focus()}
}
function closeEditor(){
 editing=null;dirty=false;
 $('.cf-form').reset();$('.cf-form').hidden=true;
}
async function discard(){
 return !dirty||confirmBox('저장하지 않은 계획 입력을 지우시겠어요?','입력 지우기',true);
}
async function read(month,reset=false){
 const seq=++ticket;
 lock(true);
 try {
  const result=await api(endpoint+(month?'?month='+encodeURIComponent(month):''),{cache:'no-store'});
  if(seq!==ticket)return;
  if(reset)closeEditor();
  showError('');data=result;render();
  if(!data.totals.count&&!data.completed?.length&&!data.conflicts?.length&&!dirty&&!editing)editor(null,false);
 }catch(e){showError(e.message);throw e}
 finally{if(seq===ticket)lock(false)}
}
async function go(m){
 if(!busy&&await discard())await read(m,true);
}
async function write(payload,message){
 lock(true);
 let saved=false;
 try{
  const r=await post(endpoint,payload);
  saved=true;
  closeEditor();
  await read(r.month,true);
  toast(typeof message==='function'?message(r):message);
 }catch(e){
  showError(saved?'변경사항은 저장됐지만 목록을 읽지 못했습니다. 새로 읽어 주세요.':e.message);
 }finally{lock(false)}
}
async function save(e){
 e.preventDefault();
 if(busy)return;
 const obj=Object.fromEntries(new FormData(e.target).entries());
 if(obj.adjustVat==='same')obj.adjustVat=obj.vat;
 await write({...obj,action:'save',...editing},label(obj.month)+' 수금계획을 저장했어요.');
}
async function clicked(button){
 const op=button.dataset.cash;
 if(op==='refresh')return go(data?.month);
 if(!data)return;
 const id=Number(button.dataset.entry),r=[...data.rows,...(data.conflicts||[])].find(x=>x.id===id);
 const m=data.month,cur=data.today.slice(0,7);
 if(op==='calendar'||op==='table'){
  calendarView=op==='calendar';calendarPanel();return;
 }
 if(op==='day'||op==='allDays'){
  selectedDue=op==='day'&&button.dataset.due!==selectedDue?button.dataset.due:null;
  calendarPanel();
  if(button.dataset.due!=null)el.querySelector('[data-due="'+button.dataset.due+'"]')?.focus({preventScroll:true});
  const panel=$('.cf-daily');
  if(panel&&panel.getBoundingClientRect().top>window.innerHeight-150)panel.scrollIntoView({block:'center'});
  return;
 }
 if(op==='current')return go(cur);
 if(op==='next1'||op==='next2')return go(shift(cur,op==='next1'?1:2));
 if(op==='prev'||op==='next')return go(shift(m,op==='prev'?-1:1));
 if(op==='period')return go(button.dataset.month);
 if(!await discard())return;
 if(op==='close'){closeEditor();showError('');return}
 if(op==='newDay'&&selectedDue){
   editor(null);
   $('.cf-form').elements.due.value=selectedDue;
   dirty=true;return;
 }
 if(op==='new'||op==='edit')return editor(r);
 if(op==='copy'){
   const text=`${label(m)} 직접 입력 계획 ${data.manualCount??data.rows.length}건을 ${label(shift(m,1))}로 복사할까요? 같은 날짜·거래처·품목·계약은 건너뛰고 다음 달에 없는 날짜는 말일로 맞춥니다. 금액과 근거도 함께 복사합니다.`;
   if(await confirmBox(text,'다음 달로 복사'))await write({action:'copy',month:m,stamp:data.stamp},
       x=>`복사 ${x.copied}건 · 기존 일정 유지 ${x.skipped}건 · 말일 조정 ${x.shifted}건`);
 }else if(op==='delete'&&r){
   if(await confirmBox(r.company+' '+money(r.expected)+' 계획을 제외할까요? 변경 이력에서 복원할 수 있습니다.','계획 제외',true))
      await write({action:'delete',id,revision:r.revision},'계획에서 제외했어요.');
 }else if(op==='restore'){
   const h=data.history.find(x=>x.id===id&&x.restorable);
   if(h&&await confirmBox(h.before.company+' '+money(h.before.expected)+' 계획을 복원할까요?','복원'))
      await write({action:'restore',id,revision:h.revision},'제외한 계획을 복원했어요.');
 }
}
let updating=false;
async function updateFromSources(){
 if(!data||updating||busy||dirty||editing||document.hidden||!el.getClientRects().length)return;
 const seq=ticket, before=data;
 updating=true;
 try{
  const r=await api(endpoint+'?month='+encodeURIComponent(before.month),{cache:'no-store'});
  if(seq!==ticket||before!==data||busy||dirty||editing)return;
  const fingerprint=v=>JSON.stringify({...v,sync:{...v.sync,checked:null}});
  if(fingerprint(before)!==fingerprint(r)){
    const open=[...el.querySelectorAll('tbody details[open]')].map(e=>e.querySelector('summary').textContent);
    data=r;render();
    for(const e of el.querySelectorAll('tbody details'))if(open.includes(e.querySelector('summary').textContent))e.open=true;
    toast('회사 수금계획을 갱신했어요.');
  }else{
   const now=$('.cf-sources time');
   if(now)now.textContent=(r.sync?.checked||'').slice(-8);
  }
 }catch(e){
  if(seq===ticket&&!dirty&&!editing&&$('.cf-sources time'))$('.cf-sources time').textContent='재확인 중 · 이전 값 표시';
 }finally{updating=false}
}
init();
setInterval(updateFromSources,60000);
document.addEventListener('visibilitychange',updateFromSources);
window.addEventListener('focus',updateFromSources);
window.loadCash332=async function(arg){
 if(busy||dirty||editing)return;
 const m=typeof arg==="string"?arg:arg?.month;
 if(typeof arg?.due==='string'&&/^\d{4}-\d\d-\d\d$/.test(arg.due)&&arg.due.startsWith(m+'-')){
   calendarView=true;selectedDue=arg.due;
 }
 try{await read(/^\d{4}-(0[1-9]|1[0-2])$/.test(m)?m:data?.month,true);if(arg?.due)$('.cf-daily')?.scrollIntoView({block:'center'})}catch(e){/* 오류는 화면 안에서 안내 */}
};
})();
