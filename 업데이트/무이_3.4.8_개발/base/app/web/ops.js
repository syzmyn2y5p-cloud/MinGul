// 남원공장 운영: 미이용 증명 잔량 / 제품 생산·출고 / 계약·수금
// 중량은 원장에 g(정수)로 있고 화면에는 톤으로 보여 준다. 기록은 지우지 않고 사유를 적어 취소한다.
const oget = (name, q) => api('/api/ops/' + name + (q ? '?' + new URLSearchParams(q) : ''));
const opost = async (name, body) => (await post('/api/ops/' + name, body)).result;
const tIn = g => g==null ? '' : String(+(g/1e6).toFixed(6));                       // g → 입력칸에 넣을 톤
const wonShort = v => v==null ? '-' : Math.abs(v) >= 1e8 ? eok(v)+'억원' : nf(v/1e4)+'만원';
const pct = (a, b) => b ? Math.max(0, Math.min(100, a/b*100)) : 0;
function otile(lab, v, u, sub, cls){ return `<div class="tile ${cls||''}"><div class="lab">${esc(lab)}</div><div class="v">${esc(v)}<span class="u">${esc(u||'')}</span></div>${sub?`<div class="s">${esc(sub)}</div>`:''}</div>`; }
function fld(label, k, o){
  o = o || {}; const v = o.v==null ? '' : o.v;
  const inner = o.options
    ? `<select data-k="${k}">${o.options.map(x=>{ const [a,b] = Array.isArray(x) ? x : [x,x]; return `<option value="${esc(a)}" ${String(a)===String(v)?'selected':''}>${esc(b)}</option>`; }).join('')}</select>`
    : `<input type="${o.type||'text'}" data-k="${k}" value="${esc(v)}" ${o.ph?`placeholder="${esc(o.ph)}"`:''} ${o.num?'inputmode="decimal"':''} ${o.ro?'readonly':''}>`;
  return `<label class="f ${o.wide?'wide':''}"><span>${esc(label)}${o.req?' <b style="color:var(--warn)">*</b>':''}</span>${inner}</label>`;
}
function opsHead(L, right){
  return `<div class="headbar"><span class="sp">${right||""}</span></div>`;
}
function mini(g, total){ const p = pct(g, total); return `<div class="meter ${g>total?'over':''}" title="${p.toFixed(1)}%"><i style="width:${p.toFixed(1)}%"></i></div>`; }
const CERT_PILL = {'배분 완료':'good', '일부 배분':'dup', '취소':'hold'};
const stPill = s => `<span class="pill ${CERT_PILL[s]||''}">${esc(s)}</span>`;
const voidTag = r => r.voidedAt ? ` <span class="pill hold" title="${esc(r.voidReason||'')}">취소</span>` : '';
function debounce(f, ms){ let t; return (...a)=>{ clearTimeout(t); t = setTimeout(()=>f(...a), ms||300); }; }
// ================================================================ 증명서 배분·잔량
const AL = {tab:'certs', openOnly:true, q:'', sel:null};
async function allocLoad(){
  const host=$('#accounting');
  const [c, t] = await Promise.all([oget('certs'), oget('alloc/tickets', AL.openOnly ? {open:1} : {})]);
  if(!host || host!==$('#accounting'))return;
  AL.certs = c; AL.tickets = t; setTopLedger(c.ledger); allocDraw();
  if (AL.sel && c.items.some(x=>x.id===AL.sel)) await allocOpen(AL.sel, true);
}
function allocDraw(){
  const c = AL.certs, s = c.summary, L = c.ledger, el = $('#accounting');
  el.innerHTML = opsHead(L, `<a class="btn sub" href="/api/ops/export.xlsx">${icon('download')}엑셀로 받기</a><button class="btn" id="alAdd">${icon('plus')}증명서 등록</button>`) +
    `<div class="tiles" style="margin-bottom:16px">${otile('등록한 증명서', nf(s.certCount), '건', '증명 수량 '+ctTons(s.certG)+' t')}${otile('입고 전표에 배분한 양', ctTons(s.allocatedG), 't')}${otile('증명 잔량', ctTons(s.remainG), 't', '아직 전표에 붙이지 않은 증명 수량')}
      ${otile('확정 입고 전표', nf(s.ticketCount), '건', s.basisLabel+' '+ctTons(s.ticketG)+' t')}${otile('증명이 안 붙은 입고', ctTons(s.unlinkedG), 't', '미이용 증명으로 설명되지 않는 원료', s.unlinkedG>0?'warnish':'')}</div>
    <div class="card"><div class="tabs" id="alTabs"><button data-v="certs">증명서별</button><button data-v="tickets">입고 전표별</button></div><div id="alBody"></div>
      <p class="note">배분 기준 중량은 <b>${esc(s.basisLabel)}</b>입니다(설정 → 공장 운영에서 바꿉니다). 한 증명서에서 증명 수량보다 많이, 한 전표에 전표 중량보다 많이 배분할 수 없습니다.</p></div>
    <div class="card hidden" id="alDetailCard"><div id="alDetail"></div></div>`;
  wireLedger(el, allocLoad);
  $('#alAdd').onclick = ()=>certModal();
  $$('#alTabs button').forEach(b=>{ b.classList.toggle('on', b.dataset.v===AL.tab); b.onclick = ()=>{ AL.tab = b.dataset.v; allocDraw(); }; });
  AL.tab==='certs' ? allocCerts() : allocTickets();
}
function allocCerts(){
  const items = AL.certs.items;
  $('#alBody').innerHTML = items.length ? `<div class="scroll tall"><table><tr><th>증명서 번호</th><th>발급일</th><th>소재지</th><th>수집자</th><th class="n">증명 수량(t)</th><th class="n">배분(t)</th><th class="n">잔량(t)</th><th style="width:120px">배분율</th><th>상태</th></tr>
    ${items.map(r=>`<tr class="click ${r.voidedAt?'void':''} ${AL.sel===r.id?'on':''}" data-id="${r.id}"><td><b>${esc(r.certNo)}</b></td><td class="nw">${dash(r.issueDate)}</td><td>${dash(r.site)}</td><td>${dash(r.collector)}</td>
      <td class="n">${ctTons(r.qtyG)}</td><td class="n">${ctTons(r.allocatedG)}</td><td class="n"><b>${ctTons(r.remainG)}</b></td><td>${mini(r.allocatedG, r.qtyG)}</td><td>${stPill(r.status)}</td></tr>`).join('')}</table></div>`
    : `<div class="empty"><b>등록한 증명서가 없습니다</b>발급받은 미이용 산림바이오매스 증명서를 등록하면, 공장에 들어온 계근 전표에 붙여 잔량을 관리합니다.</div>`;
  $$('#alBody tr[data-id]').forEach(tr=>tr.onclick = ()=>allocOpen(+tr.dataset.id));
}
function allocTickets(){
  const draw = ()=>{
    const q = AL.q.trim(), items = AL.tickets.items.filter(r=>!q || [r.ticketNo, r.plate, r.supplier, r.origin, r.date].some(x=>String(x||'').includes(q)));
    $('#alTk').innerHTML = items.length ? `<table><tr><th>영업일</th><th>전표번호</th><th>차량</th><th>납품업체</th><th>소재지</th><th class="n">전표 중량(t)</th><th class="n">배분(t)</th><th class="n">미연결(t)</th><th></th></tr>
      ${items.map(r=>`<tr><td class="nw">${esc(r.date)}</td><td>${esc(r.ticketNo)}</td><td>${dash(r.plate)}</td><td>${dash(r.supplier)}</td><td>${dash(r.origin)}</td><td class="n">${ctTons(r.baseG)}</td><td class="n">${ctTons(r.allocatedG)}</td>
        <td class="n">${r.openG>0?`<b>${ctTons(r.openG)}</b>`:ctTons(r.openG)}</td><td class="act">${r.openG>0?`<button class="btn sub small" data-tk="${r.id}">증명 붙이기</button>`:'<span class="pill good">전량 연결</span>'}</td></tr>`).join('')}</table>`
      : `<div class="empty"><b>${AL.openOnly ? '증명이 안 붙은 입고 전표가 없습니다' : '확정된 입고 전표가 없습니다'}</b>${AL.openOnly ? '모든 확정 전표가 증명서에 연결되어 있습니다.' : '원재료 입고 화면에서 계근 파일을 먼저 넣어 주세요.'}</div>`;
    $$('#alTk [data-tk]').forEach(b=>b.onclick = ()=>ticketAllocModal(AL.tickets.items.find(x=>x.id===+b.dataset.tk)));
  };
  $('#alBody').innerHTML = `<div class="bar" style="margin-top:0"><label class="chk"><input type="checkbox" id="alOpen" ${AL.openOnly?'checked':''}>증명이 안 붙은 전표만</label>
    <input type="text" id="alQ" placeholder="전표번호·차량·업체·소재지" style="width:240px" value="${esc(AL.q)}"></div><div class="scroll tall" id="alTk"></div>`;
  $('#alOpen').onchange = async e=>{ AL.openOnly = e.target.checked; AL.tickets = await oget('alloc/tickets', AL.openOnly ? {open:1} : {}); allocTickets(); };
  $('#alQ').oninput = e=>{ AL.q = e.target.value; draw(); };
  draw();
}
async function allocOpen(id, keep){
  AL.sel = id;
  const d = await oget('cert', {id}), c = d.cert, card = $('#alDetailCard');
  if(!card || AL.sel!==id)return;
  $$('#alBody tr[data-id]').forEach(tr=>tr.classList.toggle('on', +tr.dataset.id===id));
  const live = d.allocations.filter(a=>!a.reversedAt);
  $('#alDetail').innerHTML = `<div class="cardhead"><h2>${esc(c.certNo)} ${stPill(c.status)}</h2><span class="sp">
      ${c.voidedAt ? '' : `<button class="btn" id="adAlloc" ${c.remainG>0?'':'disabled'}>${icon('link')}입고 전표에 배분</button><button class="btn sub" id="adEdit">${icon('edit')}수정</button><button class="btn ghost" id="adVoid">증명서 취소</button>`}</span></div>
    <div class="meterrow" style="border:0;padding-top:0"><div class="nm"><b>배분 ${T(c.allocatedG)} t</b><span>증명 수량 ${T(c.qtyG)} t</span></div>${mini(c.allocatedG, c.qtyG)}<div class="fig">잔량 <b>${T(c.remainG)}</b> t</div></div>
    <dl class="kvw cols"><dt>발급일</dt><dd>${dash(c.issueDate)}</dd><dt>수집기간</dt><dd>${c.periodStart||c.periodEnd ? esc((c.periodStart||'')+' ~ '+(c.periodEnd||'')) : '-'}</dd>
      <dt>소재지</dt><dd>${dash(c.site)}</dd><dt>수집자</dt><dd>${dash(c.collector)}</dd><dt>신청인</dt><dd>${dash(c.applicant)}</dd><dt>등록</dt><dd>${esc(c.source||'')} · ${esc(c.createdBy||'')} · ${esc(c.createdAt||'')}</dd>
      ${c.note?`<dt>메모</dt><dd>${esc(c.note)}</dd>`:''}${c.voidedAt?`<dt>취소</dt><dd>${esc(c.voidedAt)} · ${esc(c.voidReason||'')}</dd>`:''}</dl>
    <h3 class="sub">배분 내역 <span class="note" style="font-weight:400">${live.length}건</span></h3>
    ${d.allocations.length ? `<div class="scroll"><table><tr><th>영업일</th><th>전표번호</th><th>차량</th><th>납품업체</th><th>소재지</th><th class="n">전표 중량(t)</th><th class="n">배분량(t)</th><th>배분한 때</th><th></th></tr>
      ${d.allocations.map(a=>`<tr class="${a.reversedAt?'void':''}"><td class="nw">${esc(a.date)}</td><td>${esc(a.ticketNo)}</td><td>${dash(a.plate)}</td><td>${dash(a.supplier)}</td><td>${dash(a.origin)}</td><td class="n">${T(a.ticketG)}</td><td class="n"><b>${T(a.qtyG)}</b></td>
        <td class="nw">${esc(a.allocatedAt)} · ${esc(a.actor||'')}</td><td class="act">${a.reversedAt ? `<span class="note" title="${esc(a.reverseReason||'')}">취소: ${esc(a.reverseReason||'')}</span>` : `<button class="btn ghost small" data-rev="${a.id}">배분 취소</button>`}</td></tr>`).join('')}</table></div>`
      : '<div class="empty">아직 배분한 전표가 없습니다.</div>'}
    <h3 class="sub">이 증명 원료가 들어간 생산·출고</h3>
    ${d.usage.length ? `<div class="trace">${d.usage.map(u=>`<div class="node"><div class="h">${icon('factory')}생산 로트 ${esc(u.lotCode)}<span class="q">${T(u.outputG)} t 생산</span></div><div class="d">생산일 ${esc(u.prodDate)}${u.shipments.length ? ' · 출고 ' + u.shipments.map(s=>`${esc(s.shipNo)} (${esc(s.date)}, ${esc(s.customer||'-')}, ${T(s.qtyG)} t)`).join(', ') : ' · 아직 출고 안 함'}</div></div>`).join('')}</div>`
      : '<div class="note">이 증명서에 붙인 전표의 원료는 아직 생산에 투입되지 않았습니다.</div>'}`;
  card.classList.remove('hidden');
  if ($('#adAlloc')) $('#adAlloc').onclick = ()=>allocModal(id);
  if ($('#adEdit')) $('#adEdit').onclick = ()=>certModal(c);
  if ($('#adVoid')) $('#adVoid').onclick = async ()=>{
    const reason = await askReason('증명서 취소', `${c.certNo} 증명서를 취소로 기록합니다. 배분이 남아 있으면 먼저 배분을 취소해야 합니다.`); if (!reason) return;
    try { await opost('cert/void', {id, reason}); toast('증명서를 취소로 기록했습니다.'); await allocLoad(); } catch(x){ toast(x.message, 'bad'); }
  };
  $$('#alDetail [data-rev]').forEach(b=>b.onclick = async ()=>{
    const reason = await askReason('배분 취소', '이 배분을 취소로 기록합니다. 증명 잔량과 전표의 미연결 수량이 그만큼 돌아옵니다.'); if (!reason) return;
    try { await opost('alloc/reverse', {id:+b.dataset.rev, reason}); toast('배분을 취소했습니다.'); await allocLoad(); } catch(x){ toast(x.message, 'bad'); }
  });
  if (!keep) card.scrollIntoView({behavior:'smooth', block:'nearest'});
}
function certFields(c){
  c = c || {};
  return `<div class="grid">${c.id ? '' : fld('증명서 번호', 'certNo', {req:1, ph:'증명서에 적힌 번호',v:c.certNo})}${fld('증명 수량(톤)', 'qtyT', {req:1, num:1, v:tIn(c.qtyG)})}${fld('발급일', 'issueDate', {type:'date', v:c.issueDate})}
    ${fld('수집기간 시작', 'periodStart', {type:'date', v:c.periodStart})}${fld('수집기간 끝', 'periodEnd', {type:'date', v:c.periodEnd})}${fld('수집자(업체)', 'collector', {v:c.collector})}
    ${fld('소재지', 'site', {wide:1, v:c.site})}${fld('신청인', 'applicant', {v:c.applicant})}${fld('메모', 'note', {wide:1, v:c.note})}</div>`;
}
async function certModal(c, original){
  let cases = [];
  if (!c && !original) try { cases = (await api('/api/cert-cases')).items; } catch(x){}
  modal({title: c ? `증명서 수정 · ${c.certNo}` : '증명서 등록', wide:true,
    html: (cases.length ? `<label class="f" style="margin-bottom:12px"><span>보관함의 증명 발급신청에서 가져오기</span><select id="cmCase"><option value="">직접 입력</option>${cases.map((k,i)=>`<option value="${i}">${esc([k.site, k.batch, k.applicant, k.weighTotalT!=null ? nf(k.weighTotalT,2)+'t' : ''].filter(Boolean).join(' · '))}</option>`).join('')}</select></label>` : '') + certFields(c || original) +
      `<p class="note">증명서 번호와 수량은 발급받은 증명서를 보고 확인해 주세요. 소재지와 수집기간을 적어 두면 배분할 때 맞는 전표를 먼저 골라 줍니다.</p>`,
    buttons:[{label:'닫기', cls:'sub'}, {label: c ? '저장' : '등록', run: async x=>{
      const v = formVals(x.el);
      if (c){ await opost('cert/update', Object.assign({id:c.id}, v)); toast('증명서를 고쳤습니다.'); }
      else { if(original) v.source=original.source; const sel = x.el.querySelector('#cmCase'); if (sel && sel.value!=='') v.source = '보관함 ' + cases[+sel.value].id; const r = await opost('cert/add', v); AL.sel = r.id; AL.tab = 'certs'; toast('증명서를 등록했습니다.'); }
      await allocLoad();
    }}],
    onOpen: x=>{ const sel = x.el.querySelector('#cmCase'); if (!sel) return;
      sel.onchange = ()=>{ const k = cases[+sel.value]; if (!k) return; const set = (key, val)=>{ const e = x.el.querySelector(`[data-k="${key}"]`); if (e && val!=null && val!=='') e.value = val; };
        set('site', k.site); set('applicant', k.applicant); set('collector', k.collector || k.vendor); set('periodStart', k.periodStart); set('periodEnd', k.periodEnd); set('qtyT', k.weighTotalT!=null ? k.weighTotalT : k.approvedTotalT); }; }});
}
async function allocModal(certId){
  const d = await oget('alloc/suggest', {cert:certId}), c = d.cert;
  const row = r=>`<tr data-id="${r.id}" class="${r.match?'':'nomatch hidden'}"><td class="c"><input type="checkbox" ${r.suggestG>0?'checked':''}></td><td class="nw">${esc(r.date)}</td><td>${esc(r.ticketNo)}</td><td>${dash(r.supplier)}</td><td>${dash(r.origin)}</td>
    <td class="n">${T(r.openG)}</td><td class="n"><input type="text" class="q" inputmode="decimal" value="${r.suggestG>0?tIn(r.suggestG):''}" data-max="${r.openG}"></td><td>${r.why.map(w=>`<span class="why ${/일치|안$/.test(w)?'y':/다름|밖$/.test(w)?'n':''}">${esc(w)}</span>`).join('')}</td></tr>`;
  const other = d.items.filter(r=>!r.match).length;
  modal({title:`입고 전표에 배분 · ${c.certNo}`, wide:true,
    html:`<div class="tracehead">증명 잔량 ${T(d.remainG)} t<span style="font-weight:400">${esc(c.site||'소재지 미기재')}${c.periodStart?' · '+esc(c.periodStart)+' ~ '+esc(c.periodEnd||''):''}</span></div>
      ${d.items.length ? `<p class="note">소재지·업체·수집기간이 맞는 전표를 먼저 골라 오래된 순서로 잔량만큼 채웠습니다. 수량은 고칠 수 있습니다.</p>
      <div class="scroll tall" style="max-height:44vh"><table><tr><th class="c">선택</th><th>영업일</th><th>전표번호</th><th>납품업체</th><th>소재지</th><th class="n">미연결(t)</th><th class="n">배분량(t)</th><th>맞는 점</th></tr>${d.items.map(row).join('')}</table></div>
      ${other ? `<label class="chk" style="margin-top:10px"><input type="checkbox" id="amAll">소재지나 수집기간이 맞지 않는 전표 ${other}건도 보기</label>` : ''}
      <div class="sumline"><span>선택 합계 <b id="amSum">0</b> t</span><span>배분 뒤 증명 잔량 <b id="amLeft"></b> t</span><span id="amWarn" class="over"></span></div>`
      : '<div class="empty"><b>배분할 수 있는 전표가 없습니다</b>확정된 입고 전표가 모두 다른 증명서에 연결되어 있거나, 아직 입고 전표가 없습니다.</div>'}`,
    buttons:[{label:'닫기', cls:'sub'}].concat(d.items.length ? [{label:'배분 확정', run: async x=>{
      const items = [...x.el.querySelectorAll('tr[data-id]')].filter(tr=>tr.querySelector('input[type=checkbox]').checked && tr.querySelector('.q').value.trim()).map(tr=>({ticketId:+tr.dataset.id, qtyT:tr.querySelector('.q').value.trim()}));
      if (!items.length){ x.msg('배분할 전표를 고르고 수량을 적어 주세요.'); return false; }
      const r = await opost('alloc/add', {certId, items}); toast(`${r.count}건을 배분했습니다. 증명 잔량 ${T(r.cert.remainG)} t`); await allocLoad();
    }}] : []),
    onOpen: x=>{
      const sum = ()=>{ let g = 0, over = false;
        x.el.querySelectorAll('tr[data-id]').forEach(tr=>{ const q = tr.querySelector('.q'), on = tr.querySelector('input[type=checkbox]').checked; const v = Math.round(parseFloat(q.value.replace(/,/g,''))*1e6) || 0; if (on){ g += v; if (v > +q.dataset.max) over = true; } });
        const sEl = x.el.querySelector('#amSum'); if (!sEl) return;
        sEl.textContent = T(g); x.el.querySelector('#amLeft').textContent = T(d.remainG - g);
        x.el.querySelector('#amWarn').textContent = g > d.remainG ? '증명 잔량보다 많습니다' : over ? '전표의 미연결 수량보다 많은 칸이 있습니다' : ''; };
      x.el.querySelectorAll('tr[data-id] input').forEach(i=>{ i.oninput = sum; i.onchange = sum; });
      x.el.querySelectorAll('tr[data-id] .q').forEach(q=>q.addEventListener('input', ()=>{ q.closest('tr').querySelector('input[type=checkbox]').checked = !!q.value.trim(); }));
      const all = x.el.querySelector('#amAll'); if (all) all.onchange = ()=>x.el.querySelectorAll('tr.nomatch').forEach(tr=>tr.classList.toggle('hidden', !all.checked));
      sum();
    }});
}
function ticketAllocModal(t){
  const certs = AL.certs.items.filter(c=>!c.voidedAt && c.remainG>0);
  if (!certs.length) return toast('잔량이 남은 증명서가 없습니다. 증명서를 먼저 등록해 주세요.', 'bad');
  const key = 'k'+Date.now()+Math.random().toString(36).slice(2);
  modal({title:`증명 붙이기 · 전표 ${t.ticketNo}`,
    html:`<dl class="kvw"><dt>영업일</dt><dd>${esc(t.date)}</dd><dt>납품업체</dt><dd>${dash(t.supplier)}</dd><dt>소재지</dt><dd>${dash(t.origin)}</dd><dt>미연결 수량</dt><dd><b>${T(t.openG)}</b> t</dd></dl>
      <div class="grid">${fld('증명서', 'certId', {options:certs.map(c=>[c.id, `${c.certNo} · 잔량 ${T(c.remainG)} t${c.site?' · '+c.site:''}`]), wide:1})}${fld('배분량(톤)', 'qtyT', {num:1, req:1, v:tIn(Math.min(t.openG, certs[0].remainG))})}</div>`,
    buttons:[{label:'닫기', cls:'sub'}, {label:'배분 확정', run: async x=>{ const v = formVals(x.el); const r = await opost('alloc/add', {certId:+v.certId, ticketId:t.id, qtyT:v.qtyT, requestKey:key}); toast(`전표 ${t.ticketNo}에 ${T(r.qtyG)} t을 배분했습니다.`); await allocLoad(); }}],
    onOpen: x=>{ const s = x.el.querySelector('[data-k=certId]'); s.onchange = ()=>{ const c = certs.find(k=>k.id===+s.value); x.el.querySelector('[data-k=qtyT]').value = tIn(Math.min(t.openG, c.remainG)); }; }});
}

// ================================================================ 생산·출고·품질
const PR = {tab:'prod', sel:null};
async function prodLoad(arg){
  if (arg==='prod' || arg==='ship' || arg==='quality') PR.tab = arg;
  const [ov, p, s, q, c] = await Promise.all([oget('overview'), oget('prod'), oget('ship'), oget('quality'), oget('contracts')]);
  Object.assign(PR, {ov, prod:p, ship:s, qual:q, contracts:c.items}); setTopLedger(ov.ledger); prodDraw();
}
function prodDraw(){
  const ov = PR.ov, L = ov.ledger, el = $('#prod');
  const add = {prod:['제품 생산 등록', prodModal], ship:['제품 출고 등록', shipModal], quality:['품질 검사 등록', qualityModal]}[PR.tab];
  const nothing = !PR.prod.items.length && !PR.ship.items.length && !ov.alloc.ticketCount;
  el.innerHTML = opsHead(L, `<a class="btn sub" href="/api/ops/export.xlsx">${icon('download')}엑셀로 받기</a><button class="btn" id="prAdd">${icon('plus')}${add[0]}</button>`) +
    `<div class="tiles" style="margin-bottom:16px">${otile('원재료 재고', ctTons(ov.rawStockG), 't', '입고했지만 아직 투입하지 않은 원재료')}${otile('생산', ctTons(ov.prod.outputG), 't', nf(ov.prod.count)+'개 로트')}
      ${otile('수율', ov.prod.yieldPct==null ? '-' : nf(ov.prod.yieldPct,1), '%', '원료 투입 '+ctTons(ov.prod.inputG)+' t')}${otile('제품 재고', ctTons(ov.prod.productStockG), 't', '생산했지만 아직 출고하지 않은 양')}
      ${otile('공장 출고', ctTons(ov.ship.netG), 't', nf(ov.ship.count)+'건')}${otile('발전소 도착 계량', ctTons(ov.ship.arrivedG), 't')}</div>
    <div class="card"><div class="tabs" id="prTabs"><button data-v="prod">제품 생산</button><button data-v="ship">제품 출고</button><button data-v="quality">품질 검사</button></div><div id="prBody"></div></div>
    <div class="card hidden" id="prDetailCard"><div id="prDetail"></div></div>`;
  wireLedger(el, prodLoad);
  $('#prAdd').onclick = ()=>add[1]();
  $$('#prTabs button').forEach(b=>{ b.classList.toggle('on', b.dataset.v===PR.tab); b.onclick = ()=>{ PR.tab = b.dataset.v; PR.sel = null; prodDraw(); }; });
  ({prod:prodTable, ship:shipTable, quality:qualityTable})[PR.tab]();
}
function prodTable(){
  const items = PR.prod.items;
  $('#prBody').innerHTML = items.length ? `<div class="scroll tall"><table><tr><th>로트 번호</th><th>생산일</th><th>라인</th><th>제품</th><th class="n">생산량(t)</th><th class="n">원료 투입(t)</th><th class="n">수율(%)</th><th class="n">출고(t)</th><th class="n">재고(t)</th><th>원료 연결</th></tr>
    ${items.map(r=>`<tr class="click ${r.voidedAt?'void':''}" data-id="${r.id}"><td><b>${esc(r.lotCode)}</b>${voidTag(r)}</td><td class="nw">${esc(r.prodDate)}</td><td>${dash(r.line)}</td><td>${dash(r.product)}</td><td class="n">${ctTons(r.outputG)}</td><td class="n">${r.inputG?ctTons(r.inputG):'-'}</td>
      <td class="n">${r.yieldPct==null?'-':nf(r.yieldPct,1)}</td><td class="n">${ctTons(r.shippedG)}</td><td class="n"><b>${ctTons(r.remainG)}</b></td>
      <td>${!r.inputG ? '<span class="pill">투입량 없음</span>' : r.linkedInputG>=r.inputG ? '<span class="pill good">전표 연결</span>' : `<span class="pill dup">${ctTons(r.inputG-r.linkedInputG)} t 미연결</span>`}</td></tr>`).join('')}</table></div>
    <p class="note">원료는 먼저 들어온 전표부터 쓴 것으로 연결합니다(선입선출). 로트 한 줄을 누르면 어느 전표의 원료가 들어갔는지 보입니다.</p>`
    : '<div class="empty"><b>생산 실적이 없습니다</b>생산일·생산량·원료 투입량을 등록하면 입고 전표와 이어서 제품 로트를 만듭니다.</div>';
  $$('#prBody tr[data-id]').forEach(tr=>tr.onclick = ()=>prodOpen(+tr.dataset.id));
}
async function prodOpen(id){
  const d = await oget('prod/detail', {id}), l = d.lot;
  $$('#prBody tr[data-id]').forEach(tr=>tr.classList.toggle('on', +tr.dataset.id===id));
  $('#prDetail').innerHTML = `<div class="cardhead"><h2>생산 로트 ${esc(l.lotCode)}${voidTag(l)}</h2><span class="sp">${l.voidedAt ? '' : '<button class="btn ghost" id="pdVoid">생산 실적 취소</button>'}</span></div>
    <div class="numrow">${otile('생산량', T(l.outputG), 't', l.prodDate+(l.line?' · '+l.line:''))}${otile('원료 투입', l.inputG?T(l.inputG):'-', 't', l.inputG ? '전표 연결 '+T(l.linkedInputG)+' t' : '')}${otile('수율', l.yieldPct==null?'-':nf(l.yieldPct,1), '%')}${otile('출고', T(l.shippedG), 't')}${otile('재고', T(l.remainG), 't')}</div>
    <h3 class="sub">투입한 원료 (입고 전표)</h3>
    ${d.inputs.length ? `<div class="scroll"><table><tr><th>원료 로트</th><th>영업일</th><th>전표번호</th><th>납품업체</th><th>소재지</th><th class="n">투입량(t)</th></tr>${d.inputs.map(i=>`<tr><td>${esc(i.rawLot)}</td><td class="nw">${esc(i.date)}</td><td>${esc(i.ticketNo)}</td><td>${dash(i.supplier)}</td><td>${dash(i.origin)}</td><td class="n">${T(i.qtyG)}</td></tr>`).join('')}</table></div>` : '<div class="note">연결된 입고 전표가 없습니다.</div>'}
    <h3 class="sub">이 로트의 출고</h3>
    ${d.shipments.length ? `<div class="scroll"><table><tr><th>출고 번호</th><th>출고일</th><th>거래처</th><th class="n">이 로트에서 나간 양(t)</th></tr>${d.shipments.map(s=>`<tr class="${s.voided?'void':''}"><td>${esc(s.shipNo)}</td><td class="nw">${esc(s.date)}</td><td>${dash(s.customer)}</td><td class="n">${T(s.qtyG)}</td></tr>`).join('')}</table></div>` : '<div class="note">아직 출고하지 않았습니다.</div>'}
    <h3 class="sub">품질 시험</h3>${d.quality.length ? qualityRows(d.quality, false) : '<div class="note">이 로트의 시험 기록이 없습니다.</div>'}
    ${l.note?`<p class="note">메모: ${esc(l.note)}</p>`:''}`;
  $('#prDetailCard').classList.remove('hidden'); $('#prDetailCard').scrollIntoView({behavior:'smooth', block:'nearest'});
  if ($('#pdVoid')) $('#pdVoid').onclick = async ()=>{
    const reason = await askReason('생산 실적 취소', `${l.lotCode} 로트를 취소로 기록합니다. 투입한 원료는 재고로 돌아갑니다. 이미 출고에 연결된 로트는 출고를 먼저 취소해야 합니다.`); if (!reason) return;
    try { await opost('prod/void', {id, reason}); toast('생산 실적을 취소로 기록했습니다.'); $('#prDetailCard').classList.add('hidden'); await prodLoad(); } catch(x){ toast(x.message, 'bad'); }
  };
}
function planBox(p, kind){
  if (!p) return '';
  const head = kind==='raw' ? ['원료 로트','영업일','전표번호','납품업체','소재지'] : ['생산 로트','생산일','라인'];
  const cells = r => kind==='raw' ? `<td>${esc(r.lotCode)}</td><td class="nw">${esc(r.date)}</td><td>${esc(r.ticketNo)}</td><td>${dash(r.supplier)}</td><td>${dash(r.origin)}</td>` : `<td>${esc(r.lotCode)}</td><td class="nw">${esc(r.prodDate)}</td><td>${dash(r.line)}</td>`;
  return `<b>${kind==='raw' ? '이 원료가 쓰입니다 (먼저 들어온 순서)' : '이 로트에서 나갑니다 (먼저 생산한 순서)'}</b>
    ${p.items.length ? `<table><tr>${head.map(h=>`<th>${h}</th>`).join('')}<th class="n">남은 양(t)</th><th class="n">이번에 쓰는 양(t)</th></tr>${p.items.map(r=>`<tr>${cells(r)}<td class="n">${T(r.remainG)}</td><td class="n"><b>${T(r.useG)}</b></td></tr>`).join('')}</table>` : ''}
    ${p.shortG>0 ? `<div class="alertbox warn" style="margin-bottom:0">${kind==='raw' ? '그날까지 입고된 원재료 재고' : `그날까지 생산된 ${esc(p.product||'제품')} 재고`}가 ${T(p.shortG)} t 모자랍니다.${kind!=='raw' && p.product && p.otherProductG>0 ? ` 다른 제품 재고 ${T(p.otherProductG)} t은 쓰지 않습니다.` : ''} 날짜와 수량을 확인하거나, 아래에 표시하고 등록하면 모자란 양은 연결 없이 남습니다.</div>
      <label class="chk" style="margin-top:8px"><input type="checkbox" data-k="allowShort">모자란 양은 연결 없이 등록</label>` : ''}`;
}
function prodModal(){
  modal({title:'제품 생산 등록', wide:true,
    html:`<div class="grid">${fld('생산일', 'prodDate', {type:'date', req:1, v:today()})}${fld('생산량(제품 톤)', 'outputT', {num:1, req:1})}${fld('원료 투입량(원료 톤)', 'inputT', {num:1, ph:'적으면 입고 전표와 연결'})}
      ${fld('제품', 'product', {options:[['','제품을 고르세요']].concat(PRODUCTS.map(p=>[p,p])), req:1})}${fld('라인', 'line', {ph:'예: 1라인'})}${fld('로트 번호', 'lotCode', {ph:'비우면 자동 (P-날짜-순번)'})}${fld('메모', 'note', {wide:1})}</div>
      <div class="planbox" id="pmPlan"><span class="note" style="margin:0">원료 투입량을 적으면 어느 입고 전표의 원료가 쓰이는지 미리 보여 줍니다.</span></div>`,
    buttons:[{label:'닫기', cls:'sub'}, {label:'등록', run: async x=>{ const v = formVals(x.el); if (!v.product) throw new Error('제품(목재칩·목재펠릿)을 고르세요.'); const r = await opost('prod/add', v); toast(`${r.lot.product} 생산 로트 ${r.lot.lotCode}를 등록했습니다.`); PR.tab = 'prod'; await prodLoad(); }}],
    onOpen: x=>{ const q = k=>x.el.querySelector(`[data-k=${k}]`);
      const plan = debounce(async ()=>{ const t = q('inputT').value.trim(), box = x.el.querySelector('#pmPlan');
        if (!t){ box.innerHTML = '<span class="note" style="margin:0">원료 투입량을 적으면 어느 입고 전표의 원료가 쓰이는지 미리 보여 줍니다.</span>'; return; }
        try { box.innerHTML = planBox(await oget('prod/plan', {t, until:q('prodDate').value}), 'raw'); } catch(e){ box.innerHTML = `<span class="note" style="margin:0;color:var(--warn)">${esc(e.message)}</span>`; } }, 350);
      q('inputT').oninput = plan; q('prodDate').onchange = plan; }});
}
function shipTable(){
  const items = PR.ship.items;
  $('#prBody').innerHTML = items.length ? `<div class="scroll tall"><table><tr><th>출고 번호</th><th>출고일</th><th>제품</th><th>구분</th><th>계약</th><th>거래처 · 도착지</th><th>차량</th><th class="n">출고량(t)</th><th class="n">도착 계량(t)</th><th class="n">차이(t)</th><th>로트 연결</th><th></th></tr>
    ${items.map(r=>`<tr class="click ${r.voidedAt?'void':''}" data-id="${r.id}"><td><b>${esc(r.shipNo)}</b>${voidTag(r)}</td><td class="nw">${esc(r.shipDate)}</td><td>${dash(r.product)}</td><td>${esc(r.kind)}</td><td>${dash(r.contractCode)}</td><td>${dash([r.customer, r.destination].filter(Boolean).join(' · '))}</td><td>${dash(r.plateNo)}</td>
      <td class="n">${ctTons(r.netG)}</td><td class="n">${r.arriveG==null?'-':ctTons(r.arriveG)}</td><td class="n">${r.diffG==null?'-':(r.diffG>0?'+':'')+ctDetailTons(r.diffG)}</td>
      <td>${r.unlinkedG>0 ? `<span class="pill dup">${ctTons(r.unlinkedG)} t 미연결</span>` : '<span class="pill good">전량 연결</span>'}</td>
      <td class="act">${!r.voidedAt && r.arriveG==null ? `<button class="btn sub small" data-arr="${r.id}">도착 계량</button>` : ''}</td></tr>`).join('')}</table></div>
    <p class="note">출고 한 줄을 누르면 이 출고가 어느 생산 로트, 어느 입고 전표, 어느 증명서에서 왔는지 거꾸로 따라갑니다.</p>`
    : '<div class="empty"><b>출고 기록이 없습니다</b>출고를 등록하면 먼저 생산한 로트부터 연결하고, 계약 실적에 반영합니다.</div>';
  $$('#prBody tr[data-id]').forEach(tr=>tr.onclick = e=>{ if (e.target.closest('[data-arr]')) return; shipOpen(+tr.dataset.id); });
  $$('#prBody [data-arr]').forEach(b=>b.onclick = ()=>arriveModal(PR.ship.items.find(x=>x.id===+b.dataset.arr)));
}
function arriveModal(s){
  modal({title:`도착 계량 · ${s.shipNo}`, html:`<p class="note" style="margin-top:0">공장 출고 ${T(s.netG)} t · ${esc(s.customer||'')} ${esc(s.destination||'')}</p><div class="grid">${fld('발전소 도착 계량(톤)', 'arriveT', {num:1, req:1})}${fld('도착일', 'arriveDate', {type:'date', v:s.shipDate})}</div>`,
    buttons:[{label:'닫기', cls:'sub'}, {label:'저장', run: async x=>{ await opost('ship/arrive', Object.assign({id:s.id}, formVals(x.el))); toast('도착 계량을 기록했습니다.'); await prodLoad(); }}]});
}
function shipModal(){
  const cs = PR.contracts.filter(c=>c.status==='진행');
  modal({title:'제품 출고 등록', wide:true,
    html:`<div class="grid">${fld('출고일', 'shipDate', {type:'date', req:1, v:today()})}${fld('제품', 'product', {options:[['','제품을 고르세요']].concat(PRODUCTS.map(p=>[p,p])), req:1})}${fld('출고량(제품 톤)', 'netT', {num:1, req:1})}${fld('구분', 'kind', {options:[['차량','차량 한 대'],['월합계','월 합계로 한 줄']]})}
      ${fld('계약', 'contractId', {options:[['','계약 없음']].concat(cs.map(c=>[c.id, `${c.code} · ${c.customer}`]))})}${fld('거래처', 'customer', {ph:'계약을 고르면 자동'})}${fld('도착지', 'destination', {ph:'계약을 고르면 자동'})}
      ${fld('차량번호', 'plateNo')}${fld('운송사', 'carrier')}${fld('출고 번호', 'shipNo', {ph:'비우면 자동 (S-날짜-순번)'})}
      ${fld('발전소 도착 계량(톤)', 'arriveT', {num:1, ph:'나중에 넣어도 됩니다'})}${fld('도착일', 'arriveDate', {type:'date'})}${fld('메모', 'note')}</div>
      <label class="chk" style="margin:8px 0 0"><input type="checkbox" data-k="allowOverlap">같은 계약·같은 달에 차량별 출고와 월 합계가 함께 있어도 등록 (따로 나간 물량임을 확인함)</label>
      <div class="planbox" id="smPlan"><span class="note" style="margin:0">제품과 출고량을 적으면 같은 제품의 어느 생산 로트에서 나가는지 미리 보여 줍니다.</span></div>`,
    buttons:[{label:'닫기', cls:'sub'}, {label:'등록', run: async x=>{ const v = formVals(x.el); if (!v.product) throw new Error('제품(목재칩·목재펠릿)을 고르세요.'); const r = await opost('ship/add', v); toast(`${r.shipment.product||'제품'} 출고 ${r.shipment.shipNo}를 등록했습니다.`); PR.tab = 'ship'; await prodLoad(); }}],
    onOpen: x=>{ const q = k=>x.el.querySelector(`[data-k=${k}]`);
      const plan = debounce(async ()=>{ const t = q('netT').value.trim(), box = x.el.querySelector('#smPlan');
        if (!t){ box.innerHTML = '<span class="note" style="margin:0">제품과 출고량을 적으면 같은 제품의 어느 생산 로트에서 나가는지 미리 보여 줍니다.</span>'; return; }
        try { box.innerHTML = planBox(await oget('ship/plan', {t, until:q('shipDate').value, product:q('product').value}), 'lot'); } catch(e){ box.innerHTML = `<span class="note" style="margin:0;color:var(--warn)">${esc(e.message)}</span>`; } }, 350);
      q('netT').oninput = plan; q('shipDate').onchange = plan; q('product').onchange = plan;
      q('contractId').onchange = ()=>{ const c = PR.contracts.find(c=>String(c.id)===q('contractId').value); if (c && PRODUCTS.includes(c.item) && !q('product').value){ q('product').value = c.item; plan(); } }; }});
}
async function shipOpen(id){
  const d = await oget('ship/detail', {id}), s = d.shipment;
  $$('#prBody tr[data-id]').forEach(tr=>tr.classList.toggle('on', +tr.dataset.id===id));
  const tk = t=>`<div class="node"><div class="h">${icon('scale')}입고 전표 ${esc(t.ticketNo)}<span class="q">${T(t.usedG)} t</span></div>
    <div class="d">${esc(t.date)} · ${esc(t.supplier||'-')} · ${esc(t.origin||'소재지 미기재')}<br>${t.certs.length ? '증명서 ' + t.certs.map(c=>`${esc(c.certNo)} (${T(c.qtyG)} t)`).join(', ') + ` · 증명 연결 ${nf(t.certPct,1)}%` : '<span style="color:var(--warn)">증명서가 붙지 않은 전표</span>'}</div></div>`;
  $('#prDetail').innerHTML = `<div class="cardhead"><h2>출고 ${esc(s.shipNo)}${voidTag(s)}</h2><span class="sp">${s.voidedAt ? '' : '<button class="btn ghost" id="sdVoid">출고 취소</button>'}</span></div>
    <div class="tracehead">${icon('truck')}${esc(s.shipDate)} · ${esc([s.customer, s.destination].filter(Boolean).join(' ')||'거래처 미기재')} · 공장 출고 ${T(s.netG)} t${s.arriveG!=null?` · 도착 계량 ${T(s.arriveG)} t`:''}
      <span style="margin-left:auto">미이용 증명 연결 ${d.certPct==null?'-':nf(d.certPct,1)+'%'}</span></div>
    ${d.gaps.length ? `<div class="alertbox warn">${d.gaps.map(esc).join('<br>')}</div>` : ''}
    <div class="trace">${d.lots.map(l=>`<div class="node"><div class="h">${icon('factory')}생산 로트 ${esc(l.lotCode)}<span class="q">${T(l.qtyG)} t</span></div>
      <div class="d">생산일 ${esc(l.prodDate)} · 로트 생산량 ${T(l.outputG)} t 가운데 ${nf(l.sharePct,1)}% · 원료 투입 ${l.inputG?T(l.inputG)+' t':'기록 없음'}${l.quality.length ? ' · 품질 시험 '+l.quality.map(q=>`${esc(q.testDate)} ${esc(q.verdict)}`).join(', ') : ''}</div>
      ${l.tickets.length ? `<div class="trace">${l.tickets.map(tk).join('')}</div>` : ''}</div>`).join('') || '<div class="note">연결된 생산 로트가 없습니다.</div>'}</div>
    <p class="note">원료 환산 ${T(d.rawG)} t 가운데 전표로 이어진 양 ${T(d.rawLinkedG)} t, 증명서까지 이어진 양 ${T(d.rawCertG)} t입니다. 전표의 사용량은 로트 생산량 가운데 이 출고가 차지하는 비율로 나눈 값입니다.</p>`;
  $('#prDetailCard').classList.remove('hidden'); $('#prDetailCard').scrollIntoView({behavior:'smooth', block:'nearest'});
  if ($('#sdVoid')) $('#sdVoid').onclick = async ()=>{
    const reason = await askReason('출고 취소', `${s.shipNo} 출고를 취소로 기록합니다. 나간 양은 제품 재고로 돌아갑니다.`); if (!reason) return;
    try { await opost('ship/void', {id, reason}); toast('출고를 취소로 기록했습니다.'); $('#prDetailCard').classList.add('hidden'); await prodLoad(); } catch(x){ toast(x.message, 'bad'); }
  };
}
const VERDICT = {'적합':'good', '부적합':'hold', '일부 항목 없음':'dup'};
const KINDLABEL = {'생산로트':'제품 생산 로트', '출하':'제품 출고', '원료':'원재료'};   // 저장값 → 화면 이름
const PRODUCTS = ['목재칩', '목재펠릿'];
function qualityRows(items, act){
  const defs = PR.qual ? PR.qual.items_def : [];
  return `<div class="scroll"><table><tr><th>시험일</th><th>대상</th><th>시험기관</th>${defs.map(d=>`<th class="n">${esc(d.name)}<br><span style="font-weight:400">${esc(d.unit)}</span></th>`).join('')}<th>판정</th>${act?'<th></th>':''}</tr>
    ${items.map(r=>`<tr class="${r.voidedAt?'void':''}"><td class="nw">${esc(r.testDate)}</td><td>${esc(KINDLABEL[r.targetKind]||r.targetKind)} ${esc(r.targetLabel||'')}</td><td>${dash(r.lab)}${r.reportNo?`<br><span class="note">${esc(r.reportNo)}</span>`:''}</td>
      ${defs.map(d=>`<td class="n">${r[d.key]==null?'-':nf(r[d.key], 2)}</td>`).join('')}
      <td><span class="pill ${VERDICT[r.verdict]||''}" title="${esc((r.fails||[]).concat((r.missing||[]).map(m=>m+' 값 없음')).join(', '))}">${esc(r.verdict)}</span>${(r.fails||[]).length?`<div class="note" style="color:var(--warn)">${r.fails.map(esc).join('<br>')}</div>`:''}</td>
      ${act?`<td class="act">${r.voidedAt?'':`<button class="btn ghost small" data-qv="${r.id}">취소</button>`}</td>`:''}</tr>`).join('')}</table></div>`;
}
function qualityTable(){
  const q = PR.qual;
  $('#prBody').innerHTML = '<div class="row" style="margin:14px 0"><button class="btn sub" id="qCompare">펠릿 성적서 비교</button></div>' +
    (q.items.length ? qualityRows(q.items, true) : '<div class="empty"><b>품질 시험 기록이 없습니다</b>생산 로트나 출고의 시험성적서 값을 넣어 두면 역추적 화면과 청구 서류 확인에 같이 보입니다.</div>');
  $('#qCompare').onclick = ()=>go('pellet29');
  $$('#prBody [data-qv]').forEach(b=>b.onclick = async ()=>{
    const reason = await askReason('품질 시험 취소', '이 시험 기록을 취소로 남깁니다.'); if (!reason) return;
    try { await opost('quality/void', {id:+b.dataset.qv, reason}); toast('시험 기록을 취소했습니다.'); await prodLoad(); } catch(x){ toast(x.message, 'bad'); }
  });
}
function qualityModal(){
  const q = PR.qual, lots = PR.prod.items.filter(l=>!l.voidedAt), ships = PR.ship.items.filter(s=>!s.voidedAt);
  modal({title:'품질 시험 등록', wide:true,
    html:`<div class="grid">${fld('시험일', 'testDate', {type:'date', req:1, v:today()})}${fld('대상 구분', 'targetKind', {options:q.kinds.map(k=>[k, KINDLABEL[k]||k])})}
      <label class="f"><span>대상</span><select data-k="targetId" id="qmT"></select></label>${fld('대상 이름(직접 적을 때)', 'targetLabel', {ph:'예: 11월 월 성적서'})}${fld('시험기관', 'lab')}${fld('성적서 번호', 'reportNo')}</div>
      <h3 class="sub">시험값 <span class="note" style="font-weight:400">성적서에 있는 항목만 적습니다</span></h3>
      <div class="grid">${q.items_def.map(d=>fld(`${d.name} (${d.unit})${q.limits[d.limitKey]!=null ? ` · ${d.dir==='max'?'상한':'하한'} ${q.limits[d.limitKey]}` : ''}`, d.key, {num:1})).join('')}${fld('메모', 'note', {wide:1})}</div>`,
    buttons:[{label:'닫기', cls:'sub'}, {label:'등록', run: async x=>{ await opost('quality/add', formVals(x.el)); toast('품질 시험을 등록했습니다.'); PR.tab = 'quality'; await prodLoad(); }}],
    onOpen: x=>{ const k = x.el.querySelector('[data-k=targetKind]'), t = x.el.querySelector('#qmT');
      const fill = ()=>{ const list = k.value==='생산로트' ? lots.map(l=>[l.id, `${l.lotCode} · ${l.prodDate}`]) : k.value==='출하' ? ships.map(s=>[s.id, `${s.shipNo} · ${s.shipDate}`]) : [];
        t.innerHTML = '<option value="">고르지 않음</option>' + list.map(([a,b])=>`<option value="${a}">${esc(b)}</option>`).join(''); t.disabled = !list.length; };
      k.onchange = fill; fill(); }});
}

// ================================================================ 계약·수금
const ctInitial = () => ({query:'', status:'', cash:'', sort:'', mode:'ship'});
const CT = {sel:null, seq:0, detailSeq:0, filter:ctInitial()};
const ctTons = g => Number.isFinite(g) ? quantityText(g/1e6) : '—';
const ctDetailTons = g => Number.isFinite(g) ? esc(quantityText(g/1e6,true)) : '—';
const ctDate = row => row.startDate || row.endDate ? dash(row.startDate)+' ~ '+dash(row.endDate) : '—';
const ctAmount = n => Number.isFinite(n) ? won(n) : '—';
const ctDebt = n => n<0 ? '<span class="ct-over">초과 입금 '+ctAmount(-n)+'</span>' :
    n>0 ? '<strong class="ct-due">'+ctAmount(n)+'</strong>' : ctAmount(n);

async function contractLoad(input){
  const seq = ++CT.seq;
  ++CT.detailSeq;
  const c = await oget('contracts');
  if (seq !== CT.seq || CUR !== 'contract') return;
  if (CT.list?.ledger.demo !== c.ledger.demo || input?.source) {
    CT.sel = null;
    CT.filter = ctInitial();
  }
  CT.list = c;
  setTopLedger(c.ledger);
  contractDraw();
  if (input?.source) {
    const draft=input.source;
    const exists=c.items.find(x=>draft.code && x.code===draft.code);
    if(exists){
      toast('같은 계약 번호로 등록한 계약을 열었습니다.');
      return contractOpen(exists.id);
    }
    return contractModal({...draft,ledgerName:'실제 자료'});
  }
  if (CT.sel) await contractOpen(CT.sel, true);
}

function ctRows(items, f){
  const norm = x=>String(x??'').toLowerCase().replace(/\s+/g,'');
  const term = norm(f.query);
  const rows = items.filter(r=>
    (!f.status || r.status===f.status) &&
    (!f.cash || (f.cash==='due' ? r.outstanding>0 : f.cash==='over' ? r.outstanding<0 :
       f.cash==='paid' ? r.outstanding===0 && r.billCount>0 : r.billCount===0 && r.outstanding===0)) &&
    (!term || [r.code,r.customer,r.contractor,r.destination,r.item,r.startDate,r.endDate].some(x=>norm(x).includes(term))));
  if (f.sort==='end') rows.sort((a,b)=>(a.endDate||'9999').localeCompare(b.endDate||'9999'));
  else if (f.sort) rows.sort((a,b)=>(b[f.sort]??-Infinity)-(a[f.sort]??-Infinity));
  return rows;
}

function ctOverview(rows){
  // 계약별 미수와 초과 입금은 다른 계약에서 서로 상계하지 않는다.
  const sum = (key, test=()=>true) => {
    const values = rows.filter(test).map(r=>r[key]).filter(Number.isFinite);
    return values.length ? values.reduce((a,b)=>a+b,0) : null;
  };
  const active = rows.filter(r=>r.status==='진행');
  const unreported = rows.filter(r=>r.qtyG==null).length;
  const due = sum('outstanding',r=>r.outstanding>0);
  const over = sum('outstanding',r=>r.outstanding<0);
  const advance = sum('advanceReceived');
  const remain = active.filter(r=>r.remainG!=null);
  const balance = remain.length ? remain.reduce((n,r)=>n+Math.max(0,r.remainG),0) : null;
  const extra = sum('remainG',r=>r.remainG<0);
  return `<div class="ct-metrics">
    ${otile('계약 수량',ctTons(sum('qtyG')),'t',unreported?'수량 미입력 '+nf(unreported)+'건 제외':'조회한 계약 '+nf(rows.length)+'건')}
    ${otile('납품 수량',ctTons(sum('deliveredG')),'t','미계량분은 출고 기준'+(extra?' · 초과 '+ctTons(-extra)+' t 포함':''))}
    ${otile('남은 물량',ctTons(balance),'t',active.length?'진행 '+nf(active.length)+'건 중 '+nf(remain.length)+'건 집계':'진행 중인 계약 없음')}
    ${otile('청구액',ctAmount(sum('billedDue')),'원','부가세 포함 · 선금 상계 후')}
    ${otile('입금액',ctAmount(sum('received')),'원',advance?'선금 '+ctAmount(advance)+'원 별도':'선금 제외')}
    ${otile('미수금',ctAmount(due??(rows.some(r=>Number.isFinite(r.outstanding))?0:null)),'원',
      over?'초과 입금 '+ctAmount(-over)+'원 별도':'미수 계약 '+nf(rows.filter(r=>r.outstanding>0).length)+'건',due?'warnish':'')}
    </div>`;
}

function ctTable(rows, cash){
  const fields = cash ? [['billedDue','청구액'],['received','입금액'],['outstanding','미수금'],['advanceReceived','수령 선금']]
                      : [['qtyG','계약 수량'],['deliveredG','납품 수량'],['remainG','잔량'],['progressPct','진행률 (%)']];
  const display = (key,val) => {
    if (!Number.isFinite(val)) return '—';
    if (key==='outstanding') return ctDebt(val);
    if (key==='progressPct') return nf(val,1)+'%';
    if (key==='remainG' && val<0) return '<span class="ct-over">초과 '+ctTons(-val)+'</span>';
    return cash ? ctAmount(val) : ctTons(val);
  };
  return `<div class="scroll tall" tabindex="0" role="region" aria-label="계약 목록"><table class="ct-grid">
    <thead><tr><th scope="col">계약 번호 · 거래처</th><th scope="col">계약자 · 기간</th>
      ${fields.map(([,name])=>`<th scope="col" class="n">${name}</th>`).join('')}
      <th scope="col" class="c">상태 · 청구</th></tr></thead><tbody>
    ${rows.map(r=>`<tr class="click ${CT.sel===r.id?'on':''}" data-id="${r.id}">
      <td><button class="ct-code" type="button" aria-controls="ctDetailCard">${esc(r.code)}</button><small>${dash(r.customer)}</small></td>
      <td>${dash(r.contractor)}<small>${ctDate(r)}</small></td>
      ${fields.map(([key])=>`<td class="n">${display(key,r[key])}</td>`).join('')}
      <td class="c"><span class="pill ${r.status==='진행'?'good':''}">${esc(r.status)}</span><small>${esc(r.billingMode)}</small></td>
    </tr>`).join('')}</tbody></table></div>`;
}

function ctBars(rows, cash){
  const [basis,actual,a,b,unit,display] = cash ? ['billedDue','received','청구','입금','원',ctAmount]
      : ['qtyG','deliveredG','계약','납품','t',ctTons];
  // 비교 금액/수량은 각각 같은 0 축에서 시작한다. 초과분도 실제 길이로 그린다.
  const max = rows.reduce((n,r)=>Math.max(n,r[basis]??0,r[actual]??0),0);
  const value = (row,key,name) => {
    const v = row[key], width = Number.isFinite(v)&&max>0 ? 100*v/max : 0;
    return `<span class="ct-series"><span>${name}</span><span class="ct-track" aria-hidden="true"><i style="width:${width}%"></i></span>
      <b>${display(v)}</b></span>`;
  };
  return `<div class="ct-plot" role="group" aria-label="${a} 대비 ${b} 비교">
    ${rows.map(r=>`<button type="button" data-open="${r.id}" aria-controls="ctDetailCard" class="ct-pair ${CT.sel===r.id?'on':''}">
      <span class="ct-label"><strong>${esc(r.code)}</strong><small>${esc(r.customer)}</small></span>
      ${value(r,basis,a)}${value(r,actual,b)}
    </button>`).join('')}</div>
    <p class="note">${max?'막대 기준 0 ~ '+display(max)+' '+unit+' · ':''}${cash?'청구액은 부가세 포함, 선금 상계 후 금액입니다. 입금액에서 선금은 제외합니다.':'도착 계량이 없는 건은 출고량을 납품 수량에 반영합니다.'}</p>`;
}

function ctUpdate(){
  const rows = ctRows(CT.list.items, CT.filter);
  const cash = CT.filter.mode==='cash';
  if (CT.sel && !rows.some(r=>r.id===CT.sel)){
    CT.sel = null;
    ++CT.detailSeq;
    $('#ctDetailCard').classList.add('hidden');
    $('#ctDetail').replaceChildren();
  }
  $('#ctN').textContent = nf(rows.length)+' / '+nf(CT.list.items.length)+'건';
  $$('#ctMode button').forEach(b=>{
    const on = b.dataset.mode===CT.filter.mode;
    b.classList.toggle('on',on);
    b.setAttribute('aria-pressed',String(on));
  });
  const view = $('#ctResults');
  if (!rows.length){
    view.innerHTML = '<div class="empty"><b>조건에 맞는 계약이 없습니다.</b>검색어나 조회 조건을 바꿔 주세요.</div>';
    return;
  }
  view.innerHTML = ctOverview(rows) +
    `<section class="ct-section"><h3>${cash?'청구액과 입금액 (원)':'계약 수량과 납품 수량 (t)'}</h3>
    ${ctBars(rows,cash)}</section>
    <section class="ct-section"><h3>계약 목록 ${cash?'(원)':'(t)'}</h3>${ctTable(rows,cash)}</section>`;
  view.querySelectorAll('tr[data-id],button[data-open]').forEach(el=>{
    el.onclick = ()=>contractOpen(+(el.dataset.id||el.dataset.open)).catch(e=>showErr(e.message));
  });
}

function contractDraw(){
  const {items, ledger:L} = CT.list, el = $('#contract');
  el.innerHTML = opsHead(L, `
    <a class="btn sub" href="/api/ops/export.xlsx">${icon('download')}원장 전체 엑셀</a>
    <button class="btn sub" id="ctBrowse">원계약 찾기</button><button class="btn sub" id="ctReport">계약 현황 보고서</button>
    <button class="btn sub" id="ctStats">${icon('bars')}계약 통계·서류</button><button class="btn" id="ctAdd">${icon('plus')}계약 등록</button>`) +
    `<div class="card ct-book">${items.length ? `
      <div class="cardhead"><h2>계약 원장 <span id="ctN" aria-live="polite"></span></h2>
        <div class="seg" id="ctMode" role="group" aria-label="비교 지표">
          <button data-mode="ship">계약·납품</button><button data-mode="cash">청구·수금</button>
        </div></div>
      <div class="ct-filter">
        <label class="f">계약 검색<input type="search" id="ctSearch" placeholder="계약 번호, 거래처, 계약자, 품목"></label>
        <label class="f">계약 상태<select id="ctStatus"><option value="">전체</option><option>진행</option><option>완료</option><option>중지</option></select></label>
        <label class="f">수금 구분<select id="ctCash"><option value="">전체</option><option value="due">미수 있음</option><option value="paid">잔액 없음</option><option value="over">초과 입금</option><option value="none">청구 없음</option></select></label>
        <label class="f">정렬<select id="ctSort"><option value="">기본 순서</option><option value="end">종료일 빠른 순</option><option value="qtyG">계약 수량 큰 순</option><option value="deliveredG">납품 수량 큰 순</option><option value="outstanding">미수금 큰 순</option></select></label>
        <button class="btn sub" id="ctReset" type="button">초기화</button>
      </div>
      <div id="ctResults"></div>` :
      '<div class="empty"><b>등록한 계약이 없습니다</b>원계약 찾기에서 기존 계약을 선택하거나 계약 등록으로 추가해 주세요.</div>'}</div>
      <div class="card hidden" id="ctDetailCard"><div id="ctDetail"></div></div>`;
  wireLedger(el, contractLoad);
  $('#ctReport').onclick=()=>go('reports',{kind:'contracts'});
  $('#ctStats').onclick=()=>go('contracts2');
  $('#ctAdd').onclick = ()=>contractModal();
  $('#ctBrowse').onclick = ()=>go('browse','contracts');
  if (!items.length){CT.sel=null; return;}
  const fields = {query:$('#ctSearch'),status:$('#ctStatus'),cash:$('#ctCash'),sort:$('#ctSort')};
  const sync = ()=>Object.entries(fields).forEach(([key,field])=>field.value=CT.filter[key]);
  sync();
  Object.entries(fields).forEach(([key,field])=>{
    field.addEventListener(key==='query'?'input':'change',()=>{
      CT.filter[key] = field.value;
      ctUpdate();
    });
  });
  $('#ctReset').onclick = ()=>{CT.filter = ctInitial(); sync(); ctUpdate();};
  $$('#ctMode button').forEach(b=>b.onclick=()=>{CT.filter.mode=b.dataset.mode; ctUpdate();});
  ctUpdate();
}
const BILL_DOCS = [
  ['docProgress','기성청구서'], ['docInvoice','세금계산서'], ['docReport','시험성적서'],
  ['docCert','미이용 증명서'], ['docStatement','거래명세서·인보이스']
];

function billLabel(b){
  const name = b.stageNo ? `기성 ${b.stageNo}차` : b.mode;
  return `${name} · ${b.month} · #${b.id}`;
}

function billingTable(bills){
  if (!bills.length) return '<div class="note">청구 기록이 없습니다.</div>';
  const rows = bills.map(b=>{
    const docs = BILL_DOCS.filter(([k])=>b[k]).map(([,label])=>label);
    const open = !b.voidedAt && b.outstanding > 0;
    const state = b.voidedAt ? 'hold' : open ? 'dup' : 'good';
    const period = b.periodStart ? `${esc(b.periodStart)} ~ ${esc(b.periodEnd)}` : '';
    return `<tr class="${b.voidedAt?'void':''}">
      <td class="nw"><b>${esc(billLabel(b))}</b><br>${period}
        <details><summary>청구 정보 · 서류 ${docs.length}건</summary>
          <div>계산서·청구 번호　${dash(b.invoiceNo)}</div>
          <div>제출 서류　${docs.join(' · ')||'-'}</div>
          <div>메모　${dash(b.note)}</div>
          ${b.voidedAt?`<div>취소 사유　${dash(b.voidReason)}</div>`:''}
        </details></td>
      <td class="nw">${dash(b.date)}<br>${dash(b.dueDate)}</td>
      <td class="n">${ctDetailTons(b.qtyG)}<br>${unitPriceText(b.unitPrice)}</td>
      <td class="n">${won(b.supply)}<br>${won(b.vat)}</td>
      <td class="n">${won(b.offset)}</td><td class="n"><b>${won(b.due)}</b></td>
      <td class="n">${won(b.received)}<br><b>${b.voidedAt?'-':ctDebt(b.outstanding)}</b></td>
      <td><span class="pill ${state}">${esc(b.status)}</span></td>
      <td class="act">${open?`<button class="btn sub small" data-pay="${b.id}">입금</button>`:''}
        ${b.voidedAt?'':`<button class="btn ghost small" data-bv="${b.id}">취소</button>`}</td>
    </tr>`;
  });
  return `<div class="scroll"><table><tr><th>청구분 · 대상 기간</th><th>청구일<br>입금 예정일</th>
    <th class="n">수량(t)<br>단가(원/t)</th><th class="n">공급가액<br>부가세</th><th class="n">선금 상계</th>
    <th class="n">청구액(원)</th><th class="n">연결 입금<br>잔액</th><th>상태</th><th></th></tr>${rows.join('')}</table></div>`;
}

async function contractOpen(id, keep){
  const seq = ++CT.detailSeq;
  const card = $('#ctDetailCard');
  if (!card || !CT.list.items.some(r=>r.id===id)) return;
  const d = await oget('contract', {id}), c = d.contract;
  if (seq!==CT.detailSeq || !card.isConnected || CUR!=='contract' ||
      !ctRows(CT.list.items,CT.filter).some(r=>r.id===id)) return;
  if (d.ledger.demo!==CT.list.ledger.demo) {
    toast('원장이 바뀌어 목록을 새로 불러옵니다.', 'bad');
    return contractLoad();
  }
  CT.sel = id;
  $$('#contract tr[data-id],#contract button[data-open]').forEach(row=>{
    row.classList.toggle('on', +(row.dataset.id||row.dataset.open)===id);
  });
  const billById = new Map(d.billing.map(b=>[b.id, b]));
  const openBills = d.billing.filter(b=>!b.voidedAt && b.outstanding>0);
  $('#ctDetail').innerHTML = `<div class="cardhead"><h2>${esc(c.code)} <span class="pill ${c.status==='진행'?'good':''}">${esc(c.status)}</span>${ledgerPill(d.ledger)}</h2><span class="sp">
      <button class="btn" id="cdBill">${icon('plus')}${esc(c.billingMode)} 청구 등록</button><button class="btn" id="cdRec">${icon('plus')}수금 등록</button><button class="btn sub" id="cdEdit">${icon('edit')}수정</button></span></div>
    <dl class="kvw cols"><dt>거래처</dt><dd>${esc(c.customer)}</dd><dt>계약자</dt><dd>${dash(c.contractor)}</dd><dt>품목</dt><dd>${dash(c.item)}</dd><dt>도착지</dt><dd>${dash(c.destination)}</dd>
      <dt>기간</dt><dd>${ctDate(c)}</dd><dt>계약 수량</dt><dd>${c.qtyG!=null?ctDetailTons(c.qtyG)+' t':'—'}</dd>
      <dt>단가</dt><dd>${c.unitPrice!=null?unitPriceText(c.unitPrice)+' 원/t (부가세 별도)':'—'}</dd><dt>계약금액</dt><dd>${c.amount!=null?won(c.amount)+' 원 (부가세 별도)':'—'}</dd>${c.note?`<dt>메모</dt><dd>${esc(c.note)}</dd>`:''}</dl>
    <div class="numrow">${otile('공장 출고', ctDetailTons(c.shippedG), 't', nf(c.shipCount)+'건')}${otile('발전소 도착 계량', d.monthly.some(m=>m.arrivedCount)?ctDetailTons(c.arrivedG):'—', 't',c.deliveredG>c.arrivedG?'미계량 출고 '+ctDetailTons(c.deliveredG-c.arrivedG)+' t 별도':'')}${otile(c.remainG<0?'초과 납품':'남은 물량', ctDetailTons(c.remainG<0?-c.remainG:c.remainG), 't', c.progressPct==null?'':'진행률 '+nf(c.progressPct,1)+'%')}
      ${otile('청구(상계 후)', won(c.billedDue), '원', c.offset?'선금 상계 '+won(c.offset)+'원':'')}${otile('입금', won(c.received), '원', c.advanceReceived?'선금 수령 '+won(c.advanceReceived)+'원 별도':'')}${otile(c.outstanding<0?'초과 입금':'미수금', ctAmount(c.outstanding<0?-c.outstanding:c.outstanding), '원', '', c.outstanding>0?'warnish':'')}
      ${c.advanceReceived||c.offset ? otile('선금 잔액', won(c.advanceBalance), '원', '선금 수령 − 상계', c.advanceBalance<0?'warnish':'') + otile('현금 유입 합계', won(c.cashIn), '원', '선금 + 입금') : ''}</div>
    ${c.advanceBalance<0 ? `<div class="alertbox warn">선금 상계 ${won(c.offset)}원이 선금 수령 기록 ${won(c.advanceReceived)}원보다 많습니다. 받은 선금을 ‘수금 등록 → 선금 수령’으로 넣어 주세요.</div>` : ''}
    <div id="cdChart"></div>
    <h3 class="sub">청구 내역 · ${nf(c.billCount)}건 · ${ctDetailTons(c.billedQtyG)} t</h3>
    ${c.unlinkedReceived?`<div class="alertbox warn">청구에 연결하지 않은 입금 ${won(c.unlinkedReceived)}원은 계약 미수금에만 반영됩니다.</div>`:''}
    ${billingTable(d.billing)}
    <h3 class="sub">수금</h3>
    ${d.receipts.length ? `<div class="scroll"><table><tr><th>입금일</th><th>구분</th><th class="n">입금액</th><th>연결 청구</th><th>메모</th><th></th></tr>
      ${d.receipts.map(r=>{ const b = billById.get(r.billingId); return `<tr class="${r.voidedAt?'void':''}"><td class="nw">${esc(r.date)}</td><td>${r.kind==='선금'?'<span class="pill dup">선금 수령</span>':'청구 대금'}</td><td class="n"><b>${won(r.amount)}</b></td><td>${b?esc(billLabel(b)):'-'}</td><td>${dash(r.note)}</td><td class="act">${r.voidedAt?'':`<button class="btn ghost small" data-rv="${r.id}">취소</button>`}</td></tr>`; }).join('')}</table></div>` : '<div class="note">수금 기록이 없습니다.</div>'}
    <h3 class="sub">이 계약의 출고 <span class="note" style="font-weight:400">${d.shipments.length}건</span></h3>
    ${d.shipments.length ? `<div class="scroll tall" style="max-height:300px"><table><tr><th>출고 번호</th><th>출고일</th><th>제품</th><th>차량</th><th class="n">출고량(t)</th><th class="n">도착 계량(t)</th><th class="n">차이(t)</th></tr>
      ${d.shipments.map(s=>`<tr class="${s.voidedAt?'void':''}"><td>${esc(s.shipNo)}</td><td class="nw">${esc(s.shipDate)}</td><td>${dash(s.product)}</td><td>${dash(s.plateNo)}</td><td class="n">${ctDetailTons(s.netG)}</td><td class="n">${ctDetailTons(s.arriveG)}</td><td class="n">${s.diffG==null?'—':(s.diffG>0?'+':'')+ctDetailTons(s.diffG)}</td></tr>`).join('')}</table></div>` : '<div class="note">출고 등록에서 이 계약을 고르면 여기에 모입니다.</div>'}`;
  if (d.monthly.length >= 2){
    const data = {cats:d.monthly.map(m=>m.month.replace('-', '.')), series:[{name:'공장 출고', values:d.monthly.map(m=>m.count?m.shippedG/1e6:null)}, {name:'발전소 도착', values:d.monthly.map(m=>m.arrivedCount?m.arrivedG/1e6:null)}], digits:2};
    chartCard($('#cdChart'), {title:'월별 출고·도착', unit:'단위 t · 출고월과 도착월 각각 집계', legend:data.series.map((s,i)=>({name:s.name, color:SERIES[i]})), table:tableOf(data, 2), draw:(el,w)=>drawCols(el, w, data)});
    $('#cdChart').style.margin = '6px 0 4px';
  }
  card.classList.remove('hidden');
  $('#cdEdit').onclick = ()=>contractModal(c);
  $('#cdBill').onclick = ()=>billingModal(c, d.billing);
  $('#cdRec').onclick = ()=>receiptModal(c, openBills);
  $$('#ctDetail [data-pay]').forEach(btn=>btn.onclick = ()=>receiptModal(c, openBills, +btn.dataset.pay));
  const voidMoney = (sel, name, label)=>$$(sel).forEach(b=>b.onclick = async ()=>{
    const reason = await askReason(label+' 취소', `이 ${label} 기록을 취소로 남깁니다.`); if (!reason) return;
    try { await opost(name, {id:+(b.dataset.bv||b.dataset.rv), reason}); toast(label+' 기록을 취소했습니다.'); await contractLoad(); } catch(x){ toast(x.message, 'bad'); }
  });
  voidMoney('#ctDetail [data-bv]', 'billing/void', '청구'); voidMoney('#ctDetail [data-rv]', 'receipt/void', '수금');
  if (!keep) card.scrollIntoView({behavior:'smooth', block:'start'});
}
function contractModal(c){
  c = c || {};
  const source=c.sourceAmount!=null ? `<div class="ref-path">
    <b>${esc(c.ledgerName)} · 원계약 금액 ${nf(c.sourceAmount)}원 (부가세 포함)</b>
    <p>${c.discrepancy?'원문 단가 × 수량과 계약 총액이 다릅니다. ':''}${c.amount==null?'원문 공급가액을 확인해 계약금액에 입력하세요. ':''}등록하면 납품·수금 내역은 이 계약에 별도로 기록합니다.</p></div>` : '';
  modal({title: c.id ? `계약 수정 · ${c.code}` : '계약 등록', wide:true,
    html:`${source}<div class="grid">${fld('계약 번호', 'code', {req:1, v:c.code, ph:'예: SP17'})}${fld('발전사(거래처)', 'customer', {req:1, v:c.customer})}${fld('계약자', 'contractor', {v:c.contractor, ph:'계약서의 공급자'})}
      ${fld('품목(제품)', 'item', {options:[['','제품을 고르세요']].concat(PRODUCTS.map(p=>[p,p])).concat(c.item && !PRODUCTS.includes(c.item) ? [[c.item, c.item]] : []), v:c.item||''})}${fld('도착지', 'destination', {v:c.destination})}${fld('상태', 'status', {options:['진행','완료','중지'], v:c.status||'진행'})}
      ${fld('계약 수량(톤)', 'qtyT', {num:1, v:c.qtyG==null?'':String(c.qtyG/1e6)})}${fld('단가(원/톤, 부가세 별도)', 'unitPrice', {num:1, v:c.unitPrice})}${fld('계약금액(원, 부가세 별도)', 'amount', {num:1, v:c.amount, ph:'비우면 수량 × 단가'})}
      ${fld('계약 시작일', 'startDate', {type:'date', v:c.startDate})}${fld('계약 종료일', 'endDate', {type:'date', v:c.endDate})}
      ${fld('청구 방식', 'billingMode', {options:[['자동','자동 · 남동발전 기성 / 그 외 일반'],'기성','일반'],v:c.billingPreference||'자동'})}
      ${fld('메모', 'note', {v:c.note, wide:1})}</div>`,
    buttons:[{label:'닫기', cls:'sub'}, {label: c.id ? '저장' : '등록', run: async x=>{ const v = formVals(x.el);
      if (c.sourceAmount!=null && !v.amount) throw Error('부가세 별도 계약금액을 확인해 주세요.');
      if (c.id) v.id = c.id;
      const r = await opost('contract/save', v); CT.sel = (r && r.id) || c.id || CT.sel;
      if (r && !ctRows([r], CT.filter).length) CT.filter=ctInitial();
      toast(c.id ? '계약을 고쳤습니다.' : '계약을 등록했습니다.'); await contractLoad(); }}]});
}
function previewBill(form, c){
  const value = k => form[k].replace(/[,원]/g,'').trim();
  const qty = value('qtyT'), price = value('unitPrice');
  let calculated;
  if (/^(?:\d+|\d*\.\d{1,6})$/.test(qty) && /^\d+$/.test(price)){
    const [whole, fraction=''] = qty.split('.');
    const grams = BigInt(whole + fraction.padEnd(6,'0'));
    calculated = grams * BigInt(price) / 1000000n;
  }
  if (['supply','vat','offset'].some(k=>!/^\d*$/.test(value(k)))) return '금액은 원 단위 정수로 입력하세요.';
  const supply = value('supply') ? BigInt(value('supply')) : calculated;
  if (supply == null) return '수량과 단가를 적으면 공급가액을 계산합니다. 확정 금액을 직접 입력할 수 있습니다.';
  const vat = value('vat') ? BigInt(value('vat')) : supply / 10n;
  const offset = BigInt(value('offset') || '0');
  const due = supply + vat - offset;
  const money = n => n.toLocaleString('ko-KR') + '원';
  const parts = [`공급가액 ${money(supply)}`, `부가세 ${money(vat)}`, `선금 상계 ${money(offset)}`, `청구액 ${money(due)}`];
  if (calculated != null && calculated !== supply) parts.push(`수량 × 단가와의 차액 ${money(supply-calculated)}`);
  if (due < 0n) parts.push('상계액이 청구액보다 큽니다.');
  else if (offset > 0n && offset > BigInt(c.advanceBalance)) parts.push('기록한 선금 잔액을 초과합니다.');
  return parts.join(' · ');
}

function billingModal(c, bills){
  const progress = c.billingMode==='기성';
  const stage = bills.reduce((n,b)=>b.voidedAt?n:Math.max(n,b.stageNo||0),0)+1;
  const label = c.billingMode + ' 청구';
  modal({title:`${label} 등록 · ${c.code}`, wide:true,
    html:`<div class="grid">
      ${progress?fld('기성 차수', 'stageNo', {num:1, req:1, v:stage}):''}
      ${fld('납품 월', 'month', {type:'month', req:1, v:today().slice(0,7)})}
      ${fld('청구일', 'date', {type:'date', v:today()})}
      ${progress?`${fld('대상 시작일', 'periodStart', {type:'date',req:1})}
        ${fld('대상 종료일', 'periodEnd', {type:'date',req:1})}
        <div class="bar"><button class="btn sub small" type="button" data-period>납품 월 전체 적용</button></div>`:''}
      ${fld('입금 예정일', 'dueDate', {type:'date'})}
      ${fld('청구 수량(톤)', 'qtyT', {num:1,req:progress})}
      ${fld('청구 단가(원/톤)', 'unitPrice', {num:1, v:c.unitPrice})}
      ${fld('공급가액(원)', 'supply', {num:1, ph:'비우면 수량 × 단가'})}
      ${fld('부가세(원)', 'vat', {num:1, ph:'비우면 공급가액의 10%'})}
      ${fld('선금 상계(원)', 'offset', {num:1, ph:'잔액 '+won(c.advanceBalance)+'원'})}
      ${fld('세금계산서·청구 번호', 'invoiceNo')}${fld('메모', 'note', {wide:1})}
    </div>
    <p class="note">자동 계산 시 공급가액과 부가세는 각각 원 미만을 버립니다.</p>
    <div class="alertbox" data-totals aria-live="polite"></div>
    <h3 class="sub">같이 낸 서류</h3>
    <div class="bar" style="gap:14px;flex-wrap:wrap">${BILL_DOCS.map(([k,name])=>`<label class="chk"><input type="checkbox" data-k="${k}">${name}</label>`).join('')}</div>`,
    onOpen:({el})=>{
      const input = key=>el.querySelector(`[data-k="${key}"]`);
      if (progress){
        el.querySelector('[data-period]').onclick = ()=>{
          const month = input('month').value;
          if (!month) return;
          const [year, number] = month.split('-').map(Number);
          input('periodStart').value = month+'-01';
          input('periodEnd').value = month+'-'+new Date(year,number,0).getDate();
        };
      }
      const update = ()=>{ el.querySelector('[data-totals]').textContent = previewBill(formVals(el), c); };
      el.addEventListener('input',update);
      update();
    },
    buttons:[{label:'닫기', cls:'sub'}, {label:'등록', run: async x=>{
      await opost('billing/add', {contractId:c.id, billingMode:c.billingMode, ...formVals(x.el)});
      toast(label+'를 등록했습니다.');
      await contractLoad();
    }}]});
}

function receiptModal(c, bills, selectedId){
  const options = bills.map(b=>[b.id,`${billLabel(b)} · 잔액 ${won(b.outstanding)}원`]);
  modal({title:`수금 등록 · ${c.code}`,
    html:`<div class="grid">
      ${fld('구분', 'kind', {options:[['입금','청구 대금 입금'],['선금','선금 수령']]})}
      ${fld('입금일', 'date', {type:'date', req:1, v:today()})}
      ${fld('연결 청구', 'billingId', {options:[['','계약에만 입금 기록'], ...options], v:selectedId, wide:1})}
      ${fld('입금액(원)', 'amount', {num:1, req:1})}
      ${fld('메모', 'note', {wide:1})}
    </div>`,
    onOpen:({el})=>{
      const kind = el.querySelector('[data-k="kind"]');
      const bill = el.querySelector('[data-k="billingId"]');
      const amount = el.querySelector('[data-k="amount"]');
      bill.onchange = ()=>{
        const chosen = bills.find(b=>b.id===Number(bill.value));
        amount.value = chosen ? chosen.outstanding : '';
      };
      kind.onchange = ()=>{
        bill.disabled = kind.value==='선금';
        bill.value = '';
        amount.value = '';
      };
      if (selectedId) bill.onchange();
    },
    buttons:[{label:'닫기', cls:'sub'}, {label:'등록', run: async x=>{
      const v = formVals(x.el);
      await opost('receipt/add', {contractId:c.id, ...v});
      toast(v.kind==='선금' ? '선금 수령을 등록했습니다.' : '수금을 등록했습니다.');
      await contractLoad();
    }}]});
}

page('alloc', {el:'pageAlloc', title:'미이용 증명 잔량', sub:'허가량과 증명 발급량, 입고 전표 배정 현황', icon:'cert', load:arg=>FieldDesk.load(arg)});
page('prod', {el:'pageProd', title:'제품 생산·출고', sub:'목재칩·목재펠릿 생산 · 제품 출고와 도착 계량 · 품질 검사 · 납품 역추적', icon:'factory', load:prodLoad});
page('contract', {el:'pageContract', title:'계약·기성·수금', sub:'발전사 계약별 납품 · 기성 청구 · 선금 · 수금', icon:'contract', load:contractLoad});
