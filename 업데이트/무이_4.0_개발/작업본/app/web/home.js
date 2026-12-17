// 홈 · 사업계획 요약 · 설정
// ================================================================ 홈
function evText(e){
  let d = e.detail;
  try { const o = JSON.parse(e.detail); d = Object.entries(o).map(([k,v])=>`${k} ${typeof v==='number' ? v.toLocaleString('ko-KR') : v}`).join(' · '); } catch(x){}
  return d || '';
}
// 4.0.14: 자동화 현황(무엇이 자동으로 돌고, 사람이 할 일은 무엇인지) · 누르면 그 화면으로
function autoCard414(rows, w){
  if (!rows || !rows.length) return '';
  const mark = {ok:['good','자동'], todo:['amb','할 일'], warn:['w','확인'], off:['','꺼짐']};
  const todo = rows.filter(r=>r.level==='todo'||r.level==='warn').length;
  return `<div class="card auto414"><div class="cardhead"><h2>자동화 현황</h2><span class="note" style="margin:0 0 0 10px">${todo ? '사람이 볼 일 '+todo+'가지' : '모두 자동으로 돌고 있습니다'}${w?.lastDay ? ' · 마지막 입고 '+esc(w.lastDay) : ''}</span></div>
    <div class="a414">${rows.map(r=>`<div class="a414r click lv-${esc(r.level)}" data-go="${esc(r.go)}"${r.tab?' data-tab="'+esc(r.tab)+'"':''} tabindex="0" role="button"><span class="dot"></span><div class="m"><b>${esc(r.title)}</b><span>${esc(r.note||'')}</span></div><span class="st">${esc(r.state||'')}</span><span class="tag ${mark[r.level]?.[0]||''}">${mark[r.level]?.[1]||''}</span></div>`).join('')}</div></div>`;
}
async function homeLoad(){
  const h = await api('/api/home'), el = $('#daily');
  if (h.ledger) setTopLedger(h.ledger);
  const name = (h.profile.name||'').trim(), d = new Date(), o = h.ledger?.demo ? null : h.ops, a = h.archive;
  const balance = permitBalanceCard(h.balance);
  const w = h.weigh && !h.weigh.error ? h.weigh : null;
  const q = (go_, arg, ic, t, s)=>`<button data-go="${go_}" data-arg="${arg||''}"><span class="ic">${icon(ic)}</span><span><b>${t}</b><span>${s}</span></span></button>`;
  const tl = (go_, lab, v, u, sub, cls, tab)=>`<div class="tile click ${cls||''}" data-go="${go_}"${tab?' data-tab="'+esc(tab)+'"':''} tabindex="0" role="button"><div class="lab">${esc(lab)}</div><div class="v">${esc(v)}<span class="u">${esc(u||'')}</span></div>${sub?`<div class="s">${esc(sub)}</div>`:''}</div>`;
  el.innerHTML = `<div class="hello"><div><h2>${name ? esc(name)+'님, 안녕하세요' : '안녕하세요'}</h2><p>${d.getFullYear()}년 ${d.getMonth()+1}월 ${d.getDate()}일 ${'일월화수목금토'[d.getDay()]}요일</p></div></div>
    <div class="quick">${q('forms','collect','doc','수집허가 신청서 만들기','공문·기초자료로 엑셀과 PDF 작성')}${q('forms','cert','cert','증명 발급신청서 만들기','계근 자료와 업체 양식으로 작성')}
      ${q('intake','','scale','원재료 입고 현황','계근 1분마다 자동 반영 · 단가·금액·보고서 엑셀')}${q('alloc','','link','증명 잔량','허가별 잔량과 입고 전표 배정 보기')}${q('prod','ship','truck','제품 출고 현황','출고 계근 자동 집계 · 판매대장 대조')}</div>
    ${h.ledgerError ? `<div class="alertbox warn">입고 원장을 열지 못했습니다: ${esc(h.ledgerError)}</div>` : ''}
    <div class="tiles" style="margin-bottom:16px">${tl('archive','보관함 작성본', nf(a.total), '건', `수집 ${a.collect} · 증명 ${a.cert}`)}
      ${w ? tl('intake','원재료 입고 · '+(+w.today.slice(5,7))+'월', ctTons(w.inMonth.grams), 't', '오늘 '+nf(w.inToday.count)+'대 '+ctTons(w.inToday.grams)+' t · 올해 '+ctTons(w.inYear.grams)+' t') : h.intake && !h.ledger?.demo ? tl('intake','확정 입고 전표', nf(h.intake.tickets), '건', '순중량 '+quantityText(h.intake.netG/1e6)+' t') : ''}
      ${tl('alloc','허가 잔량',balance.amount,'t',balance.line)}
      ${o?.alloc?.certCount || o?.alloc?.certG ? tl('alloc','전표 배정 잔량',ctTons(o.alloc.remainG),'t','미연결 입고 '+ctTons(o.alloc.unlinkedG)+' t','','manual') : ''}
      ${w?.outMonth ? tl('prod','제품 출고 · '+(+w.today.slice(5,7))+'월', ctTons(w.outMonth.grams), 't', '오늘 '+nf(w.outToday.count)+'대 '+ctTons(w.outToday.grams)+' t · 올해 '+ctTons(w.outYear.grams)+' t') : ''}
      ${o && (o.contract.active || o.contract.outstanding || o.contract.dueBalance) ? (w?.outMonth ? '' : tl('prod','제품 재고', ctTons(o.prod.productStockG), 't', '원재료 재고 '+ctTons(o.rawStockG)+' t')) + tl('contract','계약 미수', wonShort(o.contract.dueBalance??o.contract.outstanding), '', o.contract.overpaid?'초과 입금 '+wonShort(o.contract.overpaid)+' 별도':'진행 계약 '+o.contract.active+'건', (o.contract.dueBalance??o.contract.outstanding)>0?'warnish':'') : ''}</div>
    ${autoCard414(h.auto, w)}
    <div class="two"><div class="card" style="margin-bottom:0"><div class="cardhead"><h2>최근 작성한 서류</h2><span class="sp"><button class="btn ghost small" data-go="archive">보관함 전체</button></span></div>
        ${a.recent.length ? `<ul class="list">${a.recent.map(r=>`<li class="click" data-case="${esc(r.id)}">${icon(r.kindLabel&&r.kindLabel.includes('증명')?'cert':'doc')}<div class="m"><b>${esc(r.site||'소재지 미확인')}</b><span>${esc(r.kindLabel||'')} · ${esc(r.vendor||'업체 미지정')} · ${esc(r.savedAt||'')}</span></div>${r.needs ? `<span class="tag w">확인 ${r.needs}곳</span>` : '<span class="pill good">빈칸 없음</span>'}</li>`).join('')}</ul>`
          : '<div class="empty"><b>아직 작성한 서류가 없습니다</b>서류 작성에서 현장 폴더를 끌어다 놓으면 여기에 쌓입니다.</div>'}</div>
      <div class="card" style="margin-bottom:0"><div class="cardhead"><h2>${!(h.recent && h.recent.length) && w?.recent?.length ? '최근 계근 (입고·출고)' : '최근 공장 운영 기록'}</h2>${w?.recent?.length ? '<span class="sp"><button class="btn ghost small" data-go="intake">입고 전체</button></span>' : ''}</div>
        ${!(h.recent && h.recent.length) && w?.recent?.length ? `<ul class="list">${w.recent.map(r=>`<li class="click" data-go="${r.kind==='출고'?'prod':'intake'}" tabindex="0">${icon(r.kind==='출고'?'truck':'scale')}<div class="m"><b>${esc(r.kind)} · ${esc(r.who)} · ${ctTons(r.grams)} t</b><span>${esc([r.site, r.item, r.price ? nf(r.price)+'원/t' : ''].filter(Boolean).join(' · '))}</span></div><span class="note" style="margin:0;white-space:nowrap">${esc(String(r.at||'').slice(5,16))}</span></li>`).join('')}</ul>`
        : !h.ledger?.demo && h.recent && h.recent.length ? `<ul class="list">${h.recent.slice(0,6).map(e=>`<li>${icon({biomass_cert:'cert', cert_alloc:'link', prod_lot:'factory', shipment:'truck', quality_test:'flask', customer_contract:'contract', billing:'contract', receipt:'contract'}[e.kind]||'info')}<div class="m"><b>${esc(e.action)}</b><span>${esc(evText(e))}</span></div><span class="note" style="margin:0;white-space:nowrap">${esc((e.at||'').slice(5,16))}</span></li>`).join('')}</ul>`
          : '<div class="empty"><b>아직 운영 기록이 없습니다</b>증명서 배분, 생산, 출고, 계약을 등록하면 여기에 보입니다.</div>'}</div></div>
    <div id="homeChart" style="margin-top:16px"></div>
    <div class="sech"><h3>사업계획 요약</h3><span class="note">${esc(h.mgmt.asOf||'')} 기준자료${h.mgmt.custom?' (바꾼 자료)':''}</span><span class="sp"><button class="btn sub small" data-go="mgmt">${icon('trend')}자세히 보기</button></span></div>
    <div class="tiles">${h.mgmt.kpis.map(k=>otile(k.label, nf(k.value, /^(?:톤|t|kg|㎥|m³|ha)$/.test(k.unit)?2:k.unit==='원'?0:k.digits||0), k.unit, k.note)).join('')}</div>`;
  el.querySelectorAll('[data-go]').forEach(b=>{ const f = ()=>go(b.dataset.go, b.dataset.tab?{tab:b.dataset.tab}:b.dataset.arg||undefined); b.onclick = f; b.onkeydown = e=>{ if (e.key==='Enter') f(); }; });
  el.querySelectorAll('[data-case]').forEach(li=>li.onclick = ()=>go('archive', li.dataset.case));
  if (o && o.monthly && o.monthly.length >= 2){        // 한 달뿐이면 그래프로 볼 것이 없다
    const data = {cats:o.monthly.map(m=>m.month.slice(2).replace('-', '.')), series:[{name:'생산', values:o.monthly.map(m=>m.prodG/1e6)}, {name:'출고', values:o.monthly.map(m=>m.shipG/1e6)}], digits:2};
    chartCard($('#homeChart'), {title:'월별 생산·출고 (원장 기록)', unit:'단위: 제품톤 · '+(h.ledger?h.ledger.label:''), legend:data.series.map((s,i)=>({name:s.name, color:SERIES[i]})), table:tableOf(data, 2), draw:(e,w)=>drawCols(e, w, data)});
  }
}

// ================================================================ 사업계획 요약 (2027년 사업계획 기준자료)
let MG = null;
async function mgmtLoad(){
  const m = MG = await api('/api/mgmt'), el = $('#mgmt'), C = m.charts || {};
  el.textContent = '';
  const add = html=>{ const d = document.createElement('div'); d.innerHTML = html; el.appendChild(d); return d; };
  const sec = (title, note)=>{ add(`<div class="sech"><h3>${esc(title)}</h3>${note?`<span class="note">${esc(note)}</span>`:''}</div>`); const g = document.createElement('div'); g.className = 'chartgrid'; el.appendChild(g); return g; };
  const lg = (d, line)=>d.series.map((s,i)=>({name:s.name, color:SERIES[i], line}));
  const line = (g, d, o)=>d && chartCard(g, Object.assign({title:d.title, unit:d.unit, legend:lg(d, true), table:tableOf(d, o&&o.digits), draw:(e,w)=>drawLine(e, w, Object.assign({}, d, o))}, o&&o.card));
  add(`<div class="mhead"><div><h2>${esc(m.title||'사업계획 요약')}</h2><p>기준일 ${esc(m.asOf||'-')} · ${esc(m.roles||'')}</p></div><span class="sp"><button class="btn" id="mgEdit">${icon('edit')}요약 수정</button><button class="btn sub" id="mgSwap">내보내기 · 불러오기</button>${m.custom?'<button class="btn ghost" id="mgReset">처음 자료로</button>':''}</span></div>
    ${m.loadWarning?`<div class="alertbox">${esc(m.loadWarning)}</div>`:''}
    <p class="note">사업계획 기준일에 맞춰 입력한 자료입니다. 생산·입고·계약 실적은 각 관리 화면에서 확인하세요.</p>
    <div class="tiles">${(m.kpis||[]).map(k=>otile(k.label, nf(k.value, /^(?:톤|t|kg|㎥|m³|ha)$/.test(k.unit)?2:k.unit==='원'?0:k.digits||0), k.unit, k.note)).join('')}</div>`);
  if ((m.decisions||[]).length){
    add(`<div class="sech"><h3>주요 안건</h3></div><div class="decide">${m.decisions.map(d=>`<div class="d"><h4>${esc(d.title)}</h4><div class="big">${esc(d.value)}</div><ul>${(d.points||[]).map(p=>`<li>${esc(p)}</li>`).join('')}</ul><div class="dc"><b>결정</b> ${esc(d.decide||'')}</div></div>`).join('')}</div>`);
  }
  // 생산
  let g = sec('생산', C.c9?.target!=null ? `월 목표 ${cnum(C.c9.target,2)}톤` : '');
  line(g, C.c3, {digits:2});
  line(g, C.c4, {digits:2});
  if (C.c9){
    const target = C.c9.target==null ? null : {value:C.c9.target, label:`월 목표 ${cnum(C.c9.target,2)}`, name:'월 목표'};
    const unit = C.c9.avg==null ? C.c9.unit : `${C.c9.unit} · 기준 평균 ${cnum(C.c9.avg,2)}톤`;
    line(g, C.c9, {digits:2, target, card:{unit}});
  }
  // 원료
  g = sec('원료', '톤당 얼마까지 살 수 있는가');
  if (C.c6) chartCard(g, {title:C.c6.title, unit:C.c6.unit, table:tableOf(C.c6, 2), draw:(e,w)=>drawHBars(e, w, Object.assign({digits:2}, C.c6))});
  if (C.c10){ const col = (C.c10.kind||[]).map(k=>k==='assume' ? 'var(--c2)' : 'var(--c1)');
    chartCard(g, {title:C.c10.title, unit:C.c10.unit, legend:[{name:'매입 단가 가정', color:'var(--c2)'}, {name:'매입 상한', color:'var(--c1)'}], table:tableOf(C.c10, 0),
      draw:(e,w)=>drawHBars(e, w, Object.assign({digits:0, diverging:true, colors:col, rowNote:(C.c10.kind||[]).map(k=>k==='assume'?'매입 단가 가정':'매입 상한')}, C.c10))}); }
  if (m.cap) capCalc(add('<div class="card" style="margin-top:16px"></div>').firstChild, m.cap);
  // 판매
  g = sec('판매·계약', '발전사별로 얼마나 배정할 것인가');
  if (C.c7){ const s = C.c7.series, rows = C.c7.cats.map((c,i)=>({name:c, sub:`${s[1].name} ${nf(s[1].values[i],2)}톤`, value:s[2].values[i], limit:s[0].values[i], unit:'톤', digits:2}));
    chartCard(g, {title:C.c7.title, unit:C.c7.unit, table:tableOf(C.c7, 2), html:meterRows(rows)}); }
  if (C.c11) chartCard(g, {title:C.c11.title, unit:C.c11.unit, legend:lg(C.c11), table:tableOf(C.c11, 0), draw:(e,w)=>drawHBars(e, w, Object.assign({stacked:true, digits:0, totalName:'공급가(운임 포함)'}, C.c11))});
  if (C.c12) chartCard(g, {title:C.c12.title, unit:C.c12.unit, table:tableOf(C.c12, 2), draw:(e,w)=>drawCols(e, w, Object.assign({digits:2}, C.c12))});
  if (C.c13) chartCard(g, {title:C.c13.title, unit:C.c13.unit, legend:[{name:'남는 톤수', color:'var(--c1)'}, {name:'부족한 톤수', color:'var(--c-neg)'}], table:tableOf(C.c13, 2),
    draw:(e,w)=>drawHBars(e, w, Object.assign({diverging:true, sign:true, digits:2, rowNote:C.c13.series[0].values.map(v=>v==null?'자료 없음':v<0?'부족':'여유')}, C.c13))});
  // 매출·정산
  g = sec('매출·정산');
  if (C.c5) chartCard(g, {title:C.c5.title, unit:C.c5.unit, legend:lg(C.c5), table:tableOf(C.c5, 2), draw:(e,w)=>drawCols(e, w, Object.assign({stacked:true, digits:2}, C.c5))});
  if (m.settle){ const st = m.settle.steps;
    chartCard(g, {title:m.settle.title, unit:'단위: '+m.settle.unit,
      html:`<div class="eqrows">${st.map((s,i)=>`<div class="eqrow ${s.total?'total':''} ${i===st.length-1?'last':''}"><span class="op">${s.total ? '=' : esc(s.sign||'')}</span><span class="lab">${esc(s.label)}</span><span class="v">${nf(s.value, 2)}</span></div>`).join('')}</div>`}); }
  add(`<div class="two" style="margin-top:22px"><div class="card" style="margin:0"><h2>읽을 때 주의</h2><ul class="plain">${(m.notes||[]).map(n=>`<li>${esc(n)}</li>`).join('')}</ul></div>
    <div class="card" style="margin:0"><h2>아직 확인하지 못한 자료</h2><div class="miss">${(m.missing||[]).map(n=>`<span>${esc(n)}</span>`).join('')}</div><p class="note">${esc(m.source||'')}</p></div></div>`);
  $('#mgEdit').onclick = editPlan;
  $('#mgSwap').onclick = mgmtSwap;
  if ($('#mgReset')) $('#mgReset').onclick = async ()=>{ if (!await confirmBox('현재 요약을 이전본으로 보관하고 처음 자료로 돌아갑니다.', '처음 자료로')) return;
    try { await post('/api/mgmt/reset'); toast('처음 자료로 돌렸습니다.'); await mgmtLoad(); } catch(x){ showErr(x.message); } };
}
function capCalc(card, cap){
  card.innerHTML = `<h2>매입상한 계산기 <span class="note" style="font-weight:400;margin:0">값을 바꾸면 바로 다시 계산합니다</span></h2>
    <div class="calc"><div><div class="grid">${fld('펠릿 판매 단가 (원/제품톤)', 'sale', {num:1, v:cap.sale})}${fld('출고 운임 (원/제품톤)', 'freight', {num:1, v:cap.freight})}${fld('임가공비 (원/제품톤)', 'tolling', {num:1, v:cap.tolling})}${fld('수율 (%)', 'yieldPct', {num:1, v:cap.yieldPct})}</div>
      <p class="note">남원 도착 상한 = (판매 단가 − 출고 운임 − 임가공비) × 수율. 현장 상한은 여기서 현장에서 남원까지의 원료 운임을 뺀 값입니다. 부가세 별도.</p>
      <button class="btn small" id="capSave">매입상한 저장</button> <button class="btn ghost small" id="capReset">수정 취소</button></div>
      <div class="res"><div class="lab">남원 도착 기준 매입상한</div><div class="hero"><span id="capHero"></span><small>원/원료톤</small></div><div class="note" id="capEq"></div>
        <table style="margin-top:10px;background:transparent"><tbody id="capSites"></tbody></table></div></div>`;
  const inputs = [...card.querySelectorAll('input[data-k]')];
  function readCap(){
    const changed = {...cap};
    for (const input of inputs) changed[input.dataset.k] = planNumber(input.value, input.closest('label').querySelector('span').textContent);
    return changed;
  }
  const save = card.querySelector('#capSave');
  function calc(){
    const hero = card.querySelector('#capHero'), eq = card.querySelector('#capEq'), sites = card.querySelector('#capSites');
    try {
      const next = readCap(), results = capResults(next);
      hero.textContent = nf(results.arrival);
      eq.textContent = `(${nf(next.sale)} − ${nf(next.freight)} − ${nf(next.tolling)}) × ${next.yieldPct}%`;
      sites.innerHTML = (next.siteFreight||[]).map((x,i)=>`<tr><td>${esc(x.label)} <span class="note">운임 ${nf(x.won)}</span></td><td class="n"><b>${nf(results.sites[i])}</b> 원</td></tr>`).join('');
      save.disabled = inputs.every(i=>next[i.dataset.k]===cap[i.dataset.k]);
    } catch(e){
      hero.textContent = '—';
      eq.textContent = e.message;
      sites.textContent = '';
      save.disabled = true;
    }
  }
  save.onclick = async ()=>{
    save.disabled = true;
    try {
      const draft = JSON.parse(JSON.stringify(MG));
      draft.cap = readCap();
      await savePlan(draft, MG);
    } catch(e){ showErr(e.message); calc(); }
  };
  inputs.forEach(i=>i.oninput = calc);
  card.querySelector('#capReset').onclick = ()=>{
    inputs.forEach(i=>i.value = cap[i.dataset.k]);
    calc();
  };
  calc();
}

function planNumber(text, label, nullable = false){
  const s = String(text).trim().replace('−','-');
  if (!s && nullable) return null;
  if (!/^[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$/.test(s)) throw Error(`${label} 숫자를 확인해 주세요.`);
  const value = Number(s.replaceAll(',', ''));
  if (Math.abs(value) > Number.MAX_SAFE_INTEGER) throw Error(`${label} 숫자가 너무 큽니다.`);
  return value;
}

function capResults(cap){
  if (cap.sale < 0 || cap.freight < 0 || cap.tolling < 0 || (cap.siteFreight||[]).some(x=>x.won<0))
    throw Error('단가와 운임은 0 이상으로 입력해 주세요.');
  if (!(cap.yieldPct > 0 && cap.yieldPct <= 100)) throw Error('수율은 0% 초과 100% 이하로 입력해 주세요.');
  const before = Math.round((cap.sale - cap.tolling) * cap.yieldPct / 100);
  const arrival = Math.round((cap.sale - cap.tolling - cap.freight) * cap.yieldPct / 100);
  const sites = (cap.siteFreight||[]).map(site=>arrival - site.won);
  return {before, arrival, sites};
}

// 기준자료와 이미 연결된 칸만 갱신한다. 사용자가 직접 쓴 문구와 별도 시나리오는 보존한다.
function syncCap(plan, previous){
  const cap = plan.cap;
  if (!cap || JSON.stringify(cap)===JSON.stringify(previous)) return;
  const old = capResults(previous), now = capResults(cap);
  const chart = plan.charts.c10;
  if (chart && chart.kind){
    const values = chart.series[0].values;
    const indices = chart.kind.flatMap((kind, i)=>kind==='cap' ? [i] : []);
    const before = [old.before, old.arrival, ...old.sites];
    const after = [now.before, now.arrival, ...now.sites];
    if (indices.length===after.length) indices.forEach((row,i)=>{
      if (values[row]===before[i]) values[row] = after[i];
      if (i>=2 && chart.cats[row]===previous.siteFreight[i-2].label.replace(/^현장 /,'현장 상한 · '))
        chart.cats[row] = cap.siteFreight[i-2].label.replace(/^현장 /,'현장 상한 · ');
    });
  }
  const item = (plan.decisions||[]).find(d=>d.title==='원료 매입상한');
  if (!item) return;
  if (item.value===`${nf(old.arrival)}원/원료톤`) item.value = `${nf(now.arrival)}원/원료톤`;
  const basis = c=>`남원 도착 기준, 군산 판매 ${nf(c.sale)}원에서 운임 ${nf(c.freight)}원·임가공 ${nf(c.tolling)}원을 빼고 수율 ${c.yieldPct}%를 곱한 값`;
  const range = v=>`현장 상차도는 거리별 ${nf(Math.min(...v))}~${nf(Math.max(...v))}원`;
  item.points = (item.points||[]).map(p=>{
    if (p===basis(previous)) return basis(cap);
    if (now.sites.length && p===range(old.sites)) return range(now.sites);
    // 기존 수송·수량 가정의 세부 내역 없이 초과액을 새 단가에 비례해 바꾸지 않는다.
    if (now.arrival!==old.arrival && p==='도착가 가정대로 3만톤을 사면 14.88억원 초과')
      return '기존 계획 기준 · 도착가 가정대로 3만톤 매입 시 14.88억원 초과 (변경 상한 반영 전)';
    return p;
  });
}

async function savePlan(draft, previous){
  if (previous.cap) syncCap(draft, previous.cap);
  await api('/api/mgmt',{method:'PUT', body:JSON.stringify(draft)});
  await mgmtLoad();
  toast('사업계획 요약을 저장했습니다.');
}

function editPlan(){
  const original = MG;
  const draft = JSON.parse(JSON.stringify(original));
  const bindings = [], sections = [];
  function input(record, key, label, type='text', choices=null){
    const current = record[key];
    if (choices && !choices.some(([v])=>v===current)) choices = [[current,current||'선택'], ...choices];
    const id = bindings.push({record,key,label,type}) - 1;
    const attrs = `data-plan="${id}" aria-label="${esc(label)}"`;
    if (choices) return `<select ${attrs}>${choices.map(([v,s])=>`<option value="${esc(v)}" ${v===current?'selected':''}>${esc(s)}</option>`).join('')}</select>`;
    if (type==='lines'||type==='memo'){
      const value = type==='lines' ? (current||[]).join('\n') : current;
      return `<textarea ${attrs} rows="${type==='lines'?Math.min(9, Math.max(3,(current||[]).length)):2}">${esc(value)}</textarea>`;
    }
    const num = ['number','nullable','digits'].includes(type);
    return `<input ${attrs} type="${type==='date'?'date':'text'}" value="${esc(current)}" ${num?'inputmode="decimal" style="min-width:82px;text-align:right"':''}>`;
  }
  const field = (record, key, label, type)=>`<label class="f">${esc(label)}${input(record,key,label,type)}</label>`;
  const table = (headers, rows)=>`<div class="scroll"><table class="qty"><thead><tr>${headers.map(h=>`<th>${h}</th>`).join('')}</tr></thead><tbody>${rows.map(cells=>`<tr>${cells.map(c=>`<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
  const section = (title,html)=>sections.push({title,html});
  section('기본 정보 · 핵심 지표', `<div class="grid">${field(draft,'title','제목')}${field(draft,'asOf','기준일','date')}</div>
    ${field(draft,'roles','업무 분담','memo')}${field(draft,'source','근거 자료','memo')}
    <h3>핵심 지표</h3>`+table(['항목','값','단위','소수 자릿수','비고'], (draft.kpis||[]).map(k=>[
      input(k,'label','지표명'),input(k,'value',k.label,'number'),input(k,'unit','단위'),
      input(k,'digits','소수 자릿수','digits'),input(k,'note','비고')])));
  if (draft.decisions?.length) section('주요 안건', draft.decisions.map(d=>`<div class="grid">
      ${field(d,'title','안건명')}${field(d,'value','표시값 · 단위 포함')}</div>
      ${field(d,'points','근거 · 한 줄에 한 항목','lines')}${field(d,'decide','결정 사항','memo')}`).join('<hr>'));
  if (draft.cap){
    const c = draft.cap;
    section('매입상한 · 현장 운임', `<div class="grid">${field(c,'sale','판매 단가 (원/제품톤)','number')}
      ${field(c,'freight','출고 운임 (원/제품톤)','number')}${field(c,'tolling','임가공비 (원/제품톤)','number')}
      ${field(c,'yieldPct','수율 (%)','number')}</div><h3>현장 운임</h3>`+
      table(['현장','운임 (원/원료톤)'],(c.siteFreight||[]).map(row=>[input(row,'label','현장'),input(row,'won',row.label,'number')]))+
      '<p class="note">저장하면 기존 계산값과 일치하는 매입상한과 그래프가 갱신됩니다. 별도 가정과 안건 문구도 함께 검토해 주세요.</p>');
  }
  if (draft.settle){
    const st = draft.settle;
    section('기성 · 정산', `${field(st,'title','제목')}${field(st,'unit','단위 및 기준')}`+
      table(['항목','연산','금액'],st.steps.map((row,i)=>[
        input(row,'label','정산 항목'), row.total?'=':i===0?'':input(row,'sign','연산','text',[['+','+'],['−','−']]),
        input(row,'value',row.label,'number')]))+
      '<p class="note">상계 금액은 양수로 적고 연산 부호를 선택하세요. 합계는 저장할 때 검산합니다.</p>');
  }
  for (const [key,c] of Object.entries(draft.charts)){
    const kinds = key==='c10' ? [['assume','가정'],['cap','상한']] : [['contract','계약'],['be','손익분기']];
    const hasKind = c.kind && ['c10','c11'].includes(key);
    const head = ['항목', ...c.series.map(s=>input(s,'name','계열명'))];
    if (hasKind) head.push('구분');
    const rows = c.cats.map((label,i)=>{
      const cells = [input(c.cats,i,'항목명'), ...c.series.map(s=>input(s.values,i,`${label} · ${s.name}`,'nullable'))];
      if (hasKind) cells.push(input(c.kind,i,'구분','text',kinds));
      return cells;
    });
    section(`그래프 · ${c.title}`, `${field(c,'title','그래프 제목')}${field(c,'unit','단위 및 기준')}
      <div class="grid">${'target' in c?field(c,'target','월 목표','nullable'):''}${'avg' in c?field(c,'avg','기준 평균','nullable'):''}</div>
      <p class="note">빈칸은 값 없음으로 저장합니다. 실제 수량이 0인 경우 0을 입력하세요.</p>`+table(head,rows));
  }
  section('참고사항 · 확인할 자료',field(draft,'notes','참고사항 · 한 줄에 한 항목','lines')+field(draft,'missing','확인할 자료 · 한 줄에 한 항목','lines'));
  function show(el, idx){
    el.querySelector('#planPart').value = String(idx);
    el.querySelectorAll('[data-section]').forEach((s,i)=>s.hidden = i!==idx);
    el.querySelector('.body').scrollTop = 0;
  }
  function readFields(el){
    for (const control of el.querySelectorAll('[data-plan]')){
      const {record,key,type,label} = bindings[Number(control.dataset.plan)];
      const text = control.value.trim();
      try {
        if (type==='lines') record[key] = text.split(/\r?\n/).map(s=>s.trim()).filter(Boolean);
        else if (type==='digits'){
          if (!/^(?:[0-9]|10)$/.test(text || '0')) throw Error('소수 자릿수는 0~10 사이 정수로 입력해 주세요.');
          record[key] = Number(text);
        } else if (type==='number'||type==='nullable') record[key] = planNumber(text,label,type==='nullable');
        else {
          if (!text && (type==='date'||key==='title')) throw Error(`${label}을 입력해 주세요.`);
          record[key] = text;
        }
      } catch(e){
        show(el,Number(control.closest('[data-section]').dataset.section));
        control.focus();
        throw e;
      }
    }
    let subtotal = 0;
    for (const row of draft.settle?.steps||[]){
      if (row.total){
        if (Math.abs(subtotal-row.value)>0.000001){
          show(el,sections.findIndex(s=>s.title==='기성 · 정산'));
          throw Error(`정산 · ${row.label} 합계를 확인해 주세요. 계산값 ${nf(subtotal, 2)}`);
        }
        subtotal = row.value;
      } else subtotal += ['−','-'].includes(row.sign) ? -row.value : row.value;
    }
  }
  modal({title:'사업계획 요약 수정',wide:true,
    html:`<label class="f" style="margin-bottom:14px">수정할 항목<select id="planPart">${sections.map((s,i)=>`<option value="${i}">${esc(s.title)}</option>`).join('')}</select></label>
      ${sections.map((s,i)=>`<section data-section="${i}" ${i?'hidden':''}>${s.html}</section>`).join('')}`,
    onOpen:x=>{ x.el.querySelector('#planPart').onchange=e=>show(x.el,Number(e.target.value)); },
    buttons:[{label:'취소',cls:'sub'}, {label:'변경 내용 저장',run:async x=>{
      readFields(x.el);
      await savePlan(draft, original);
    }}]});
}

function mgmtSwap(){
  modal({title:'사업계획 요약 내보내기 · 불러오기',
    html:`<p style="margin-top:0;line-height:1.6">현재 요약을 JSON 파일로 보관하거나 이전에 저장한 파일을 불러올 수 있습니다.</p>
      <div class="bar"><button class="btn sub" id="msDown">${icon('download')}지금 자료 받기</button></div>
      <label class="f">고친 자료 파일 (.json)<input type="file" id="msFile" accept=".json,application/json"></label>`,
    buttons:[{label:'닫기', cls:'sub'}, {label:'올려서 바꾸기', run: async x=>{ const f = x.el.querySelector('#msFile').files[0]; if (!f){ x.msg('고친 자료 파일을 골라 주세요.'); return false; }
      const imported = JSON.parse(await f.text()); imported.revision = MG.revision;
      await api('/api/mgmt', {method:'PUT', body:JSON.stringify(imported)}); toast('기준자료를 바꿨습니다.'); await mgmtLoad(); }}],
    onOpen: x=>{ x.el.querySelector('#msDown').onclick = ()=>{ const o = Object.assign({}, MG); delete o.custom; delete o.revision; delete o.loadWarning;
      const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([JSON.stringify(o, null, 1)], {type:'application/json'})); a.download = `경영현황_기준자료_${MG.asOf||''}.json`; a.click(); setTimeout(()=>URL.revokeObjectURL(a.href), 2000); }; }});
}

// ================================================================ 설정
let SET = null;
const SET_SECS = [['profile','user','내 정보'], ['forms','doc','서류 작성 설정'], ['ui','screen','화면·자동 갱신'], ['lock','lock','화면 잠금'], ['ai','link','AI 연결'], ['ops','factory','공장 운영'], ['about','info','정보']];
function srow(k, sub, v){ return `<div class="setrow"><div class="k"><b>${k}</b>${sub?`<span>${sub}</span>`:''}</div><div class="v">${v}</div></div>`; }
function sin(path, v, o){ o = o||{}; return `<input type="${o.type||'text'}" data-set="${path}" value="${esc(v==null?'':v)}" ${o.ph?`placeholder="${esc(o.ph)}"`:''} ${o.num?'inputmode="decimal" data-num="1"':''} ${o.max?`maxlength="${o.max}"`:''}>`; }
function ssel(path, v, opts, num){ return `<select data-set="${path}" ${num?'data-num="1"':''}>${opts.map(([a,b])=>`<option value="${esc(a)}" ${String(a)===String(v)?'selected':''}>${esc(b)}</option>`).join('')}</select>`; }
function schk(path, v, text){ return `<label class="chk"><input type="checkbox" data-set="${path}" ${v?'checked':''}>${text}</label>`; }
async function settingsLoad(arg){
  SET = await api('/api/settings'); settingsDraw();
  if (arg && $('#set-'+arg)) $('#set-'+arg).scrollIntoView({block:'start'});
}
async function checkVersion344() {
  const button=$('#v344Refresh'),out=$('#v344');
  if (!button || !out) return;
  button.disabled=true;
  try {
    const data=await api('/api/version-status');
    const bits=['설치본 '+(data.installed||'확인 필요')];
    if(data.installed && data.running!==data.installed)bits.push('실행 중인 버전이 다릅니다. 작업을 저장하고 앱을 다시 여세요.');
    if(data.package) bits.push('설치 파일 '+data.package+' · '+[...new Set(data.where)].join(' / '));
    else bits.push(data.unread?'확인된 설치 파일 없음':'저장된 설치 파일 없음');
    if(data.pending)bits.push(data.package+' 업데이트가 아직 설치되지 않았습니다.');
    if(data.unread)bits.push('일부 폴더나 파일을 확인하지 못했습니다.');
    out.replaceChildren(...bits.map((v,i)=>{
        const line=document.createElement('div');line.textContent=v;
        if (!i || (data.pending && v.startsWith(data.package+' ')))line.style.fontWeight='700';
        return line;
    }));
  }catch(e){out.textContent='버전 정보를 읽지 못했습니다.';}
  finally{button.disabled=false;}
}
function settingsDraw(){
  const v = SET, s = v.settings, L = v.lock, el = $('#settings');
  const apps = [['auto','자동 선택']].concat((META.vendors||[]).map(x=>[x.id, x.label])).concat([[META.forest.id, META.forest.label]]);
  const appsOf = dflt => apps.map(([a,b])=>a==='auto' ? [a, `자동 선택 (${dflt})`] : [a,b]).filter((x,i,arr)=>arr.findIndex(y=>y[0]===x[0])===i);
  const pv = (a,b,c)=>`<div class="pv" style="background:${b}"><i style="background:${a}"></i><b style="background:${b};border-left:6px solid ${c}"></b></div>`;
  el.innerHTML = `<div class="setwrap"><div class="setnav">${SET_SECS.map(([k,ic,t])=>`<button data-sec="${k}">${icon(ic)}${t}</button>`).join('')}</div><div>
    <div class="card setsec" id="set-profile"><h2>${icon('user')}내 정보</h2>
      ${srow('이름', '오른쪽 위와 운영 기록의 작성자에 표시됩니다.', sin('profile.name', s.profile.name, {ph:'예: 밍굴', max:40}))}
      ${srow('회사', '', sin('profile.company', s.profile.company, {max:60}))}${srow('전화', '', sin('profile.phone', s.profile.phone, {max:40}))}${srow('이메일', '', sin('profile.email', s.profile.email, {max:80}))}</div>
    <div class="card setsec" id="set-forms"><h2>${icon('doc')}서류 작성 설정</h2>
      ${srow('수집허가 신청인', '서류 작성 화면에서 건마다 바꿀 수 있습니다.', ssel('forms.collectApplicant', s.forms.collectApplicant, appsOf('유한회사 전주원목')))}
      ${srow('증명 발급 신청인', '', ssel('forms.certApplicant', s.forms.certApplicant, appsOf('포레스트 주식회사')))}
      ${srow('수집기간', '이번 서류에 적힌 기간을 우선합니다. 기간이 없으면 벌채 종료일과 선택한 기간으로 계산합니다.', ssel('forms.collectTerm', s.forms.collectTerm, v.terms.map(t=>[t.id, t.label])))}
      ${srow('작성일의 일(日)', '실제 제출본은 ‘2026년 12월   일’처럼 일을 비워 둡니다.', ssel('forms.writtenDay', s.forms.writtenDay||'blank', [['blank','비워 두기 (제출본 방식)'], ['full','접수일 날짜까지 채우기']]))}
      ${srow('소재지 표기', '수집허가 신청서와 증명서의 소재지에 적용합니다.', ssel('forms.siteStyle', s.forms.siteStyle||'province', [['province','시·도 줄임 (전북 임실군 …)'], ['full','줄이지 않기 (3.1 방식)']]))}
      ${srow('표준지 여러 곳', '기초자료에 표준지가 여러 곳이면 수량표에 쓸 표준지를 정합니다.', ssel('forms.plotUse', s.forms.plotUse||'all', [['all','전체 표준지 반영'],['one','한 곳만 반영']]))}
      ${srow('증명서 사진 크기', '인쇄용은 긴 변 3,200픽셀까지 줄여 넣어 파일이 가볍습니다.', ssel('forms.photoSize', s.forms.photoSize||'print', [['print','인쇄용으로 줄이기 (권장)'], ['original','원본 크기 그대로']]))}
      ${srow('별도 수집·변경사유 칸', '사유가 없을 때 적는 문구입니다.', sin('forms.collectReason', s.forms.collectReason, {max:60}))}
      ${srow('조사서 작성자', '자격증 사본과 도장은 기존 자료의 것을 그대로 씁니다.', ssel('forms.author', s.forms.author, [['', `자동 선택 (${v.authorDefault})`]].concat(v.authors.map(a=>[a,a]))))}
      ${srow('수량표 단재적', '양식의 재적표 수식으로 계산하거나, 기초자료에 적힌 단재적을 그대로 씁니다.', ssel('forms.unitVolume', s.forms.unitVolume, [['template','양식 재적표 수식으로 계산'], ['source','기초자료에 적힌 값 그대로']]))}
      ${srow('자료 확인', '', schk('forms.autoAnalyze', s.forms.autoAnalyze, '파일을 넣으면 바로 읽어서 확인 화면을 보여 주기'))}</div>
    <div class="card setsec" id="set-ui"><h2>${icon('screen')}화면·자동 갱신</h2>
      ${srow('화면 색', '', `<div class="themepick">${[['dark','블랙', pv('#090909','#191919','#f4f4f4')], ['light','라이트', pv('#ffffff','#f1f4f9','#cddbea')], ['auto','PC 설정 따름', `<div class="pv" style="background:linear-gradient(90deg,#191919 50%,#f6f6f6 50%)"></div>`]].map(([k,t,p])=>`<button data-theme-pick="${k}" class="${s.ui.theme===k?'on':''}">${p}${t}</button>`).join('')}</div>`)}
      ${srow('글자 크기', '', ssel('ui.fontScale', s.ui.fontScale, [[90,'작게 (90%)'], [100,'보통 (100%)'], [110,'조금 크게 (110%)'], [120,'크게 (120%)'], [130,'아주 크게 (130%)']], true))}
      ${srow('자료 자동 갱신', '실행 중에는 1분마다 확인합니다. PC를 다시 켜면 통합관리를 한 번 열어 주세요.', schk('ui.dailySync', s.ui.dailySync, '창을 닫아도 매일 오전 9시에 폴더 확인'))}
      ${srow('시작 화면', '프로그램을 켰을 때 처음 보이는 화면입니다.', ssel('ui.startPage', s.ui.startPage, Object.keys(PAGES).filter(k=>k!=='settings').map(k=>[k, PAGES[k].title])))}
      ${srow('표 간격', '', schk('ui.compact', s.ui.compact, '표와 카드를 촘촘하게 보기'))}</div>
    <div class="card setsec" id="set-lock"><h2>${icon('lock')}화면 잠금</h2><div id="lockBox"></div></div>
    <div class="card setsec" id="set-ai"><h2>${icon('link')}AI 연결</h2><div id="mcp332"></div></div>
    <div class="card setsec" id="set-ops"><h2>${icon('factory')}공장 운영</h2>
      ${srow('증명 배분 기준 중량', '증명서를 전표에 붙일 때 전표의 어느 중량을 한도로 볼지 정합니다.', ssel('ops.allocBasis', s.ops.allocBasis, [['accept','감량 후 실중량'], ['net','순중량 (총중량 − 공차)']]))}
    </div>
    <div class="card setsec" id="set-about"><h2>${icon('info')}정보</h2>
      ${srow('실행 중', '', esc(META.version))}
      ${srow('설치 및 업데이트', '이 PC에 저장한 설치 파일의 버전을 확인합니다.', `<div><div id="v344" aria-live="polite">버전 확인 중…</div><button class="btn ghost small" id="v344Refresh" style="margin-top:8px">다시 확인</button></div>`)}
      ${srow('보관함 위치', '작성한 서류, 입고 원장, 설정이 모두 이 폴더에 있습니다. 새 버전으로 옮길 때 이 폴더를 통째로 복사합니다.', `<span class="mono">${esc(v.store)}</span>${META.canOpen?` <button class="btn ghost small" id="setOpenStore">폴더 열기</button>`:''}`)}
      ${srow('글자 판독(OCR)', '', META.ocr ? 'Windows 글자 판독을 씁니다. 스캔한 공문도 읽습니다.' : '이 PC에는 글자 판독이 없습니다. 스캔본은 확인 필요로 표시합니다.')}
      ${srow('자료 처리', '', '서류 인식, 작성, 보관은 모두 이 PC 안에서 처리합니다. 회사 자료를 인터넷으로 보내지 않습니다.')}</div>
  </div></div>`;
  lockDraw();
  window.Mcp332?.settings($('#mcp332'));
  el.querySelectorAll('.setnav button').forEach(b=>b.onclick = ()=>$('#set-'+b.dataset.sec).scrollIntoView({behavior:'smooth', block:'start'}));
  el.querySelectorAll('[data-set]').forEach(i=>i.onchange = ()=>{
    let val = i.type==='checkbox' ? i.checked : i.value.trim();
    if (i.dataset.num){ val = val==='' ? null : Number(String(val).replace(/,/g,'')); if (val!==null && !isFinite(val)){ toast('숫자로 적어 주세요.', 'bad'); return; } }
    const keys = i.dataset.set.split('.'), patch = {}; let o = patch; keys.forEach((k,n)=>{ o[k] = n===keys.length-1 ? val : {}; o = o[k]; });
    saveSet(patch);
  });
  el.querySelectorAll('[data-theme-pick]').forEach(b=>b.onclick = ()=>{ el.querySelectorAll('[data-theme-pick]').forEach(x=>x.classList.toggle('on', x===b)); saveSet({ui:{theme:b.dataset.themePick}}); });
  $('#v344Refresh').onclick=checkVersion344;
  checkVersion344();
  if ($('#setOpenStore')) $('#setOpenStore').onclick = ()=>post('/api/open', {kind:'store'}).catch(x=>toast(x.message, 'bad'));
}
async function saveSet(patch){
  try {
    const r = await post('/api/settings', patch); SET = r; META.settings = r.settings;
    applyUi(r.settings.ui); setWho(r.settings.profile);
    if (patch.forms){ fillApplicants(); if (patch.forms.collectTerm) $('#term').value = r.settings.forms.collectTerm; summary(); }
    toast('저장했습니다.');
  } catch(x){ toast(x.message, 'bad'); }
}
function lockDraw(){
  const L = SET.lock, box = $('#lockBox'), mins = [[3,'3분'], [5,'5분'], [10,'10분'], [15,'15분'], [30,'30분'], [60,'1시간'], [120,'2시간']];
  const pw = (id, ph)=>`<input type="password" id="${id}" autocomplete="new-password" placeholder="${ph}">`;
  const help = `<p class="note">화면 잠금은 프로그램 화면을 가리는 기능입니다. 보관함 폴더의 엑셀·PDF 파일을 암호로 묶지는 않으니, PC 자체의 로그인 암호도 함께 써 주세요. 비밀번호를 잊으면 프로그램을 끄고 아래 파일을 지우면 잠금만 풀리고 자료는 그대로 남습니다.<br><span class="mono">${esc(SET.lockFile)}</span></p>`;
  if (!L.enabled){
    box.innerHTML = `<div class="lockstate">${icon('info')}<span>잠금을 쓰지 않고 있습니다. 비밀번호를 정하면 프로그램을 켤 때와 자리를 비운 뒤에 비밀번호를 묻습니다.</span></div>
      ${srow('새 비밀번호', `${SET.minLength}자 이상`, pw('lkNew', '새 비밀번호'))}${srow('한 번 더', '', pw('lkNew2', '같은 비밀번호'))}
      ${srow('힌트', '잠금 화면에 보입니다. 비밀번호 자체는 적지 마세요.', '<input type="text" id="lkHint" maxlength="40">')}
      ${srow('자동 잠금', '이 시간 동안 손대지 않으면 잠급니다.', `<select id="lkMin">${mins.map(([a,b])=>`<option value="${a}" ${a===10?'selected':''}>${b}</option>`).join('')}</select>`)}
      <div class="bar"><button class="btn" id="lkOn">${icon('lock')}잠금 켜기</button></div>${help}`;
    $('#lkOn').onclick = async ()=>{ const a = $('#lkNew').value, b = $('#lkNew2').value;
      if (a!==b) return toast('두 칸의 비밀번호가 서로 다릅니다.', 'bad');
      try { const r = await post('/api/auth/password', {new:a, hint:$('#lkHint').value, autoLockMin:+$('#lkMin').value}); lockApply(r.lock); toast('화면 잠금을 켰습니다.'); } catch(x){ toast(x.message, 'bad'); } };
    return;
  }
  box.innerHTML = `<div class="lockstate on">${icon('check')}<span><b>잠금을 쓰고 있습니다.</b> ${L.setAt ? esc(L.setAt.slice(0,10))+'에 정함 · ' : ''}${L.autoLockMin}분 동안 손대지 않으면 잠깁니다.</span><button class="btn sub small" id="lkNow" style="margin-left:auto">지금 잠그기</button></div>
    ${srow('힌트', '잠금 화면에 보입니다.', `<input type="text" id="lkHint" maxlength="40" value="${esc(L.hint)}">`)}
    ${srow('자동 잠금', '', `<select id="lkMin">${mins.concat(mins.some(([a])=>a===L.autoLockMin)?[]:[[L.autoLockMin, L.autoLockMin+'분']]).map(([a,b])=>`<option value="${a}" ${a===L.autoLockMin?'selected':''}>${b}</option>`).join('')}</select>`)}
    ${srow('비밀번호 바꾸기', '', `<div style="display:grid;gap:8px;max-width:340px">${pw('lkCur', '지금 비밀번호')}${pw('lkNew', '새 비밀번호')}${pw('lkNew2', '새 비밀번호 한 번 더')}<button class="btn sub" id="lkChange" style="justify-self:start">비밀번호 바꾸기</button></div>`)}
    ${srow('잠금 끄기', '지금 비밀번호를 넣어야 끌 수 있습니다.', `<div style="display:flex;gap:8px;max-width:340px">${pw('lkOffPw', '지금 비밀번호')}<button class="btn ghost" id="lkOff">끄기</button></div>`)}${help}`;
  const opt = async ()=>{ try { const r = await post('/api/auth/options', {hint:$('#lkHint').value, autoLockMin:+$('#lkMin').value}); lockApply(r.lock, true); toast('저장했습니다.'); } catch(x){ toast(x.message, 'bad'); } };
  $('#lkHint').onchange = opt; $('#lkMin').onchange = opt; $('#lkNow').onclick = lockNow;
  $('#lkChange').onclick = async ()=>{ const a = $('#lkNew').value;
    if (a!==$('#lkNew2').value) return toast('새 비밀번호 두 칸이 서로 다릅니다.', 'bad');
    try { const r = await post('/api/auth/password', {current:$('#lkCur').value, new:a, hint:$('#lkHint').value, autoLockMin:+$('#lkMin').value}); lockApply(r.lock); toast('비밀번호를 바꿨습니다.'); } catch(x){ toast(x.message, 'bad'); } };
  $('#lkOff').onclick = async ()=>{ try { const r = await post('/api/auth/disable', {current:$('#lkOffPw').value}); lockApply(r.lock); toast('화면 잠금을 껐습니다.'); } catch(x){ toast(x.message, 'bad'); } };
}
function lockApply(lock, keep){
  SET.lock = lock; LOCKINFO = Object.assign(LOCKINFO, lock, {unlocked:true});
  $('#navLock').classList.toggle('hidden', !lock.enabled);
  if (!keep) lockDraw();
}

page('mgmt', {el:'pageMgmt', title:'사업계획 요약', sub:'생산 · 원재료 · 계약 · 정산', icon:'trend', load:mgmtLoad});
page('settings', {el:'pageSettings', title:'설정', sub:'내 정보 · 서류 작성 설정 · 화면 · 잠금 · AI 연결 · 공장 운영', icon:'gear', load:settingsLoad});
