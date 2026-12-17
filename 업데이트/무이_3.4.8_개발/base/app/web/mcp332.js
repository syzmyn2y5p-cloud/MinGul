// 허용한 로컬 업무 자료 전용. 연결 설정과 MCP 테스트은 서로의 결과를 갱신하지 않는다.
(()=>{
'use strict';
const endpoint='/api/mcp332', get=()=>api(endpoint,{cache:'no-store'});
const tools={eco_receipts:'원재료 입고',eco_stock:'공장 원료 재고',eco_cash_plan:'회사 수금계획',eco_awards:'발전사 낙찰',eco_permit_balance:'허가별 증명 잔량'};
const help={eco_receipts:'일자별 입고량과 전표 건수',eco_stock:'마감 재고와 기준일',
 eco_cash_plan:'월별 예정액과 조건부 금액',eco_awards:'회차·순위별 업체, 수량과 단가',eco_permit_balance:'허가별 잔량과 미연결·초과'};
const list=s=>Object.keys(tools).filter(k=>s.allowed?.includes(k));
const act=(code,title)=>`<button class="btn sub small" type="button" data-act="${code}">${title}</button>`;
function settings(root){
 if(!root)return;
 root.innerHTML=`<section class="mc-prod">
  <div class="mc-head"><h3>업무 도구(MCP)</h3><strong role="status">상태 확인 중</strong></div>
  <p>이 PC의 자료를 읽기 전용으로 조회합니다. 입고와 재고는 계근대에서 내보낸 파일을 기준으로 합니다.</p>
  <fieldset disabled><legend>사용 허용 도구</legend><div class="mc-choice">${Object.entries(tools).map(([k,v])=>
   `<label><input type="checkbox" value="${k}"><span>${v}<small>${help[k]}</small></span></label>`).join('')}</div>
  <div class="mc-buttons"><button type="button" class="btn small" data-m="all">전체 읽기 연결</button>
   <button type="button" class="btn sub small" data-m="connect">선택한 도구 연결</button>
   <button type="button" class="btn sub small" data-m="disconnect">연결 해제</button>
   <button type="button" class="btn sub small" data-m="refresh">새로고침</button></div></fieldset>
  <p role="status" class="mc-message"></p><dl></dl>
  <p>찾기는 선택한 조건을 직접 조회합니다. AI 검색은 이 PC의 Gemma 4 12B와 조회 조건을 한 번 더 확인합니다. 합계는 원장으로 계산합니다. 설정은 다음 실행에도 유지됩니다.</p>
 </section>
 <section class="mc-demo"><div class="mc-head"><h3>연결 테스트</h3>
  <div class="mc-buttons"><button type="button" class="btn sub small" data-test="demo">테스트</button>
   <button type="button" class="btn sub small" data-test="modeltest">무루 12B 테스트</button></div></div>
  <p>테스트는 예시 전표와 재고로 연결을 확인합니다. 무루 12B 테스트는 이 PC의 모델 응답까지 확인합니다. 실제 입고량과 조회 권한은 바뀌지 않습니다.</p>
  <p role="status" class="mc-result"></p></section>`;
 const pick=s=>root.querySelector(s);
 const form=pick('fieldset'),state=pick('.mc-head strong'),msg=pick('.mc-message'),checks=[...form.querySelectorAll('input')];
 const selected=()=>checks.filter(c=>c.checked).map(c=>c.value);
 let enabled=false,ready=false;
 function status(text,ok=false){state.textContent=text;state.dataset.ok=String(ok)}
 function draw(s){
  ready=true;enabled=s.enabled===true;
  const granted=list(s);
  for(const c of checks)c.checked=granted.includes(c.value);
  status(enabled?'사용 허용 · '+granted.length+'개':'연결 해제',enabled);
  msg.textContent=s.message||'';
  const facts=enabled?[['마지막 연결·조회',s.lastSuccess]]:[];
  if(granted.includes('eco_receipts')||granted.includes('eco_stock'))facts.push(['계근 파일 검사',s.checked]);
  if(granted.includes('eco_receipts'))facts.push(['최근 계근 전표',s.lastTicket]);
  if(granted.includes('eco_stock'))facts.push(['재고 기준일',s.stockDay]);
  pick('dl').innerHTML=facts
   .map(([label,t])=>`<div><dt>${label}</dt><dd>${esc(t||'기록 없음')}</dd></div>`).join('');
 }
 async function request(action){
  const allowed=action==='all'?Object.keys(tools):selected();
  if(action==='all')action='connect';
  if(action==='connect'&&!allowed.length){msg.textContent='도구를 선택해 주세요. 모두 중지하려면 연결 해제를 누르세요.';return}
  form.disabled=true;
  status(action==='refresh'?'상태 확인 중':action==='disconnect'?'연결 해제 중':'연결 확인 중');
  msg.textContent='';
  try{draw(await (action==='refresh'?get():post(endpoint,action==='connect'?{action,allowed}:{action})))}
  catch(e){
   ready=false;status('상태 확인 필요');
   msg.textContent=e.message||'상태를 다시 확인해 주세요.';
   pick('dl').replaceChildren();
  }finally{
   form.disabled=false;
   pick('[data-m=all]').disabled=pick('[data-m=connect]').disabled=!ready;
   pick('[data-m=disconnect]').disabled=ready&&!enabled;
   for(const c of checks)c.disabled=!ready;
  }
 }
 form.onchange=()=>{msg.textContent='선택한 도구 연결을 누르면 적용됩니다.'};
 form.onclick=e=>{const a=e.target.closest('[data-m]')?.dataset.m;if(a&&!form.disabled)request(a)};
 const buttons=[...root.querySelectorAll('[data-test]')],result=pick('.mc-result');
 for(const demo of buttons)demo.onclick=async()=>{
  const action=demo.dataset.test,model=action==='modeltest',label=model?'무루 12B 테스트':'MCP 테스트';
  for(const b of buttons)b.disabled=true;
  result.textContent=model?'무루 12B 응답을 확인하고 있습니다. 약 1분 걸릴 수 있습니다.':'예시 전표와 재고를 조회하고 있습니다.';
  try{
   const x=await post(endpoint,{action});
   result.textContent=label+(x.ok?' 성공':' 확인 필요')+' · '+(x.message||'');
  }catch(e){result.textContent=label+' 실패 · '+e.message}
  finally{for(const b of buttons)b.disabled=false}
 };
 request('refresh');
}
const validDay=d=>typeof d==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(d)?d:'';
async function manual(box,d,submit){
 const form=box.querySelector('form');
 if(!form||form.dataset.loaded)return;
 form.dataset.loaded='1';
 form.textContent='허용 도구와 조회 조건 확인 중…';
 try{
  const config=await get();
  if(!form.isConnected)return;
  const allowed=list(config);
  if(!config.enabled||!allowed.length){
    form.innerHTML='먼저 설정에서 사용할 도구를 허용해 주세요. '+act('mcp-settings','AI 연결 설정');
    return;
  }
  form.innerHTML=`<fieldset><label>조회 항목<select name="tool" required><option value="">항목 선택</option>
   ${allowed.map(k=>`<option value="${k}">${tools[k]}</option>`).join('')}</select></label>
   <label>거래처<select name="company" required><option value="">업체 또는 전체 선택</option>
    <option value="all">전체 거래처</option></select></label>
   <label><span>시작일</span><input type="date" name="start" required></label>
   <label>종료일<input type="date" name="end" required></label>
   <label>수금 예정 월<input type="month" name="month" required min="2000-01" max="2099-12"></label>
   <label><span>거래처</span><input type="text" name="partner" maxlength="120" placeholder="비워 두면 전체"></label>
   <label>등록 연도<input type="number" name="year" required min="2000" max="2099"></label>
   <label>발전사<select name="buyer"><option value="">남동·남부발전</option><option>한국남동발전</option><option>한국남부발전</option></select></label>
   <label>차수<input type="text" name="cycle" maxlength="8" pattern="[Ss][Pp][0-9]{1,3}(-[0-9]{1,2})?" placeholder="전체 또는 SP17-2"></label>
   </fieldset>
   <div class="mc-buttons"><button type="submit" class="btn small">조건 확인 후 직접 조회</button>
   <small>한국 시각 · 재고는 해당일 공장 전체 기준</small></div><p role="status"></p>`;
  const x=form.elements,field=form.querySelector('fieldset'),hint=form.querySelector('p'),button=form.querySelector('button');
  const companies=Array.isArray(config.companies)?config.companies.filter(s=>typeof s==='string'&&s.trim()):[];
  companies.forEach((s,i)=>x.company.add(new Option(s,String(i))));
  const a=d.args||{},today=validDay(config.today);
  x.tool.value=allowed.includes(d.tool)?d.tool:'';
  if(d.tool==='eco_receipts'&&d.status!=='ambiguous'){
    if(a.company==='')x.company.value='all';
    else if(companies.includes(a.company))x.company.value=String(companies.indexOf(a.company));
  }
  x.partner.value=d.tool!=='eco_receipts'&&a.company||'';
  x.month.value=a.month||today.slice(0,7);
  x.year.value=a.year||today.slice(0,4);
  x.buyer.value=a.buyer||'';
  x.cycle.value=a.round||'';
  x.start.value=validDay(a.start)||validDay(a.day);
  x.end.value=validDay(a.end);
  x.start.max=x.end.max=today;
  const update=()=>{
   const tool=x.tool.value,stock=tool==='eco_stock',permits=tool==='eco_permit_balance';
   const active={eco_receipts:['start','end','company'],eco_stock:['start'],eco_cash_plan:['month','partner'],
     eco_awards:['year','buyer','cycle'],eco_permit_balance:['partner']}[tool]||[];
   for(const c of field.querySelectorAll('input,select:not([name=tool])')){
    c.disabled=!active.includes(c.name);c.closest('label').hidden=c.disabled;
   }
   x.partner.closest('label').querySelector('span').textContent=permits?'수집자':'거래처';
   form.querySelector('small').textContent=help[tool]||'조회할 항목을 선택하세요.';
   x.start.closest('label').querySelector('span').textContent=stock?'재고 기준일':'시작일';
   x.end.min=x.start.value;
   hint.textContent='';
  };
  update();
  x.tool.onchange=update;x.start.onchange=update;
  form.onsubmit=async e=>{
    e.preventDefault();
    if(button.disabled||!form.reportValidity())return;
    const tool=x.tool.value;
    const args=tool==='eco_stock'?{day:x.start.value}:
       tool==='eco_cash_plan'?{month:x.month.value,company:x.partner.value.trim()}:
       tool==='eco_permit_balance'?{company:x.partner.value.trim()}:
       tool==='eco_awards'?{year:x.year.value,buyer:x.buyer.value,round:x.cycle.value.trim().toUpperCase()}:
       {company:x.company.value==='all'?'':companies[Number(x.company.value)],start:x.start.value,end:x.end.value};
    field.disabled=button.disabled=true;hint.textContent='조건과 집계 근거를 확인하고 있습니다.';
    try{await submit({action:'manual',tool,args});hint.textContent=''}
    catch(err){hint.textContent=err.message||'조회 실패 · 조건과 연결 상태를 확인하세요.'}
    finally{field.disabled=button.disabled=false}
  };
 }catch(err){form.textContent=(err.message||'설정 읽기 실패')+' · 닫았다가 다시 열어 주세요.';delete form.dataset.loaded}
}
function answer(out,d,submit){
 const ids=Array.isArray(d.evidence)?d.evidence.filter(x=>typeof x==='string'&&x):[];
 const days=Array.isArray(d.days)?d.days:[];
 const table=days.length?`<section class="mc-daytable" tabindex="0" aria-label="일자별 입고 인정 집계">
   <table><thead><tr><th scope="col">입고일</th><th scope="col">인정 건수</th><th scope="col">인정 입고량 (t)</th></tr></thead>
   <tbody>${days.map(r=>`<tr><td>${esc(r.date)}</td><td>${esc(r.count)}</td><td>${esc(r.tons)}</td></tr>`).join('')}</tbody></table></section>
   <small>전체 입고량은 g 단위 원자료를 합산한 뒤 t로 표시합니다. 일자별 표시값의 합과 반올림 차이가 날 수 있습니다.</small>`:'';
 const cols=Array.isArray(d.columns)?d.columns:[],records=Array.isArray(d.records)?d.records:[];
 const detail=cols.length&&records.length?`<section class="mc-daytable mc-business" tabindex="0" aria-label="${esc(d.title)} 조회 내역">
   <table><thead><tr>${cols.map(c=>`<th scope="col">${esc(c)}</th>`).join('')}</tr></thead>
   <tbody>${records.map(r=>`<tr>${r.map((v,i)=>`<td class="${/\((?:원|원\/t|t)\)/.test(cols[i])?'mc-num':''}">${esc(v)}</td>`).join('')}</tr>`).join('')}</tbody></table></section>`:'';
 const target={eco_receipts:act('mcp-intake','원재료 입고 열기'),eco_stock:act('mcp-intake','원료 재고 열기'),
   eco_cash_plan:act('mcp-cash','수금계획 열기'),eco_awards:act('mcp-bids','낙찰 열기'),eco_permit_balance:act('mcp-alloc','증명 잔량 열기')}[d.tool]||'';
 const retry=['ambiguous','unavailable','confirm','invalid'].includes(d.status);
 const names={ok:'조회 결과',partial:'일부 집계',empty:'자료 없음',open:'미마감',stale:'기준 시각 확인',ambiguous:'조건 확인',confirm:'조건 확인',unavailable:'조회 실패',disabled:'사용 권한 확인',invalid:'조건 확인'};
 out.innerHTML=`<section class="mc-answer">
  <div class="mc-head"><h3>${esc(d.title||'업무 도구 조회')}</h3><strong data-ok="${d.status==='ok'}">${esc(names[d.status]||'확인 필요')}</strong></div>
  <p class="mc-scope">${esc(d.scope||'조회 범위를 확인해 주세요.')}</p>
  <div class="mc-metric">${esc(d.metric??'확인 필요')}</div>
  <p>${esc(d.detail||(!d.metric?d.report:'')||'')}</p>
  ${detail}
  ${ids.length||days.length?`<details class="mc-proof"><summary>집계 근거 보기${days.length?' · 일자별 '+days.length+'일':''}${ids.length?' · 근거 '+ids.length+'개':''}</summary>
    ${table}${ids.length?'<div>'+ids.map(s=>'<code>'+esc(s)+'</code>').join('')+'</div>':''}</details>`:''}
  <div class="mc-buttons">
   ${d.report?act('mcp-copy','요약 복사')+act('mcp-note','메모에 추가'):''}
   ${target}${act('mcp-settings','AI 연결 설정')}
  </div>
  ${d.status==='disabled'?'<p>설정 → AI 연결 → 업무 도구(MCP)에서 ‘전체 읽기 연결’을 누르거나 도구를 선택해서 연결하세요.</p>':
  '<details class="mc-conditions"><summary>조회 조건 다시 선택</summary><form></form></details>'}
 </section>`;
 const box=out.querySelector('.mc-conditions');
 if(box){
  box.ontoggle=()=>{if(box.open)manual(box,d,submit)};
  box.open=retry;
 }
}
window.Mcp332={settings,answer};
})();

