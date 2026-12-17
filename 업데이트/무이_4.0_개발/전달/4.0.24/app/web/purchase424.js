// 4.0.24 공장·환경 › 거래처 정산: 원재료팀 구매현황(장부)과 계근 전표를 거래처·월·품목별로 맞춘다. 보기 전용.
(function(){
'use strict';
const css = document.createElement('style');
css.textContent = `#purchase424{font-size:18px}#purchase424 .tiles{margin-bottom:14px}
#purchase424 .p4bar{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:0 0 14px}
#purchase424 .p4bar select{font-size:18px;padding:8px 12px;width:auto!important}
#purchase424 .p4charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,520px),1fr));gap:14px;margin:0 0 14px}
#purchase424 .p4charts .chartcard{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:14px}
#purchase424 table{font-size:17px;width:100%}#purchase424 th{white-space:nowrap}#purchase424 tbody td:not(.n){text-align:left}
#purchase424 .p4grid{overflow:auto;max-height:66vh}#purchase424 td small{display:block;color:var(--mut);font-size:15px}
#purchase424 .p4warn{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:10px;margin:0 0 14px}
#purchase424 .p4warn button{all:unset;cursor:pointer;display:block;padding:12px 14px;border:1px solid var(--line);border-radius:10px;background:var(--surface)}
#purchase424 .p4warn button:hover,#purchase424 .p4warn button:focus-visible{background:var(--hover)}
#purchase424 .p4warn b{display:block;font-size:22px}#purchase424 .p4warn span{color:var(--mut);font-size:16px}
#purchase424 .p4warn .bad b{color:#a3221b}#purchase424 .p4warn .amb b{color:var(--amber)}
#purchase424 tr.sum td{font-weight:800;background:var(--surface2)}
html[data-theme=dark] #purchase424 .p4warn .bad b{color:#ffb3ad}`;
document.head.appendChild(css);
const E = v=>esc(String(v??''));
const T = v=>v==null?'–':Number(v).toLocaleString('ko-KR',{minimumFractionDigits:2,maximumFractionDigits:2});
const W = v=>v==null?'–':Math.round(v).toLocaleString('ko-KR');
const N = v=>(v||0).toLocaleString('ko-KR');
const S = {tab:'sup', firm:'', year:'', d:null};
const TABS = [['sup','거래처별'],['month','거래처·월별 계산서'],['item','거래처·품목별'],['check','확인할 점']];

function charts(box, d){
  box.textContent = '';
  const top = d.suppliers.filter(x=>x.t>0).slice(0,5).map(x=>x.supplier);
  const firms = S.firm ? [S.firm] : top;
  const rows = S.firm ? d.monthly.filter(x=>x.supplier===S.firm) : d.monthly;
  const cats = d.months.filter(m=>rows.some(x=>x.month===m));
  const at = (s,m,k)=>rows.filter(x=>(s==null||x.supplier===s)&&x.month===m).reduce((a,x)=>a+x[k],0);
  const series = firms.map(s=>({name:s, values:cats.map(m=>Math.round(at(s,m,'t')*100)/100)}));
  if (!S.firm) series.push({name:'기타', values:cats.map((m,i)=>Math.round((at(null,m,'t')-series.reduce((a,s)=>a+s.values[i],0))*100)/100)});
  const mm = cats.map(m=>m.slice(5)+'월');
  const d1 = {cats:mm, series, stacked:true, digits:2};
  chartCard(box, {title:(S.firm||'거래처')+' 월별 입고', unit:'단위: t · 구매현황 장부', legend:series.map((s,i)=>({name:s.name,color:SERIES[i%SERIES.length]})), table:tableOf(d1,2), draw:(e,w)=>drawCols(e,w,d1)});
  const d2 = {cats:mm, stacked:true, digits:0, series:[
    {name:'계산서(면세)', values:cats.map(m=>at(S.firm||null,m,'free'))},
    {name:'세금계산서 공급가', values:cats.map(m=>at(S.firm||null,m,'tax'))},
    {name:'부가세', values:cats.map(m=>at(S.firm||null,m,'vat'))}]};
  chartCard(box, {title:(S.firm||'전체')+' 월별 계산서 금액', unit:'단위: 원', legend:d2.series.map((s,i)=>({name:s.name,color:SERIES[i]})), table:tableOf(d2,0), draw:(e,w)=>drawCols(e,w,d2)});
  const its = S.firm ? d.items.filter(x=>x.supplier===S.firm) : d.itemTotals;
  const d3 = {cats:its.map(x=>x.item), series:[{name:'입고', values:its.map(x=>x.t)}], digits:2};
  chartCard(box, {title:(S.firm||'전체')+' 품목별 입고', unit:'단위: t', table:tableOf(d3,2), draw:(e,w)=>drawHBars(e,w,d3)});
}

function table(box){
  const d = S.d, f = x=>!S.firm || x.supplier===S.firm;
  let h = '', n = 0;
  if (S.tab==='sup'){
    const r = d.suppliers.filter(f); n = r.length; const t = d.total;
    h = `<table><thead><tr><th>거래처</th><th class="n">장부 입고(t)</th><th class="n">계근 입고(t)</th><th class="n">차이(t)</th><th class="n">연료용 계근(t)</th><th class="n">계산서(면세)</th><th class="n">세금계산서 합계</th><th class="n">총지급</th><th class="n">평균단가(원/t)</th></tr></thead><tbody>${r.map(x=>`<tr><td><b>${E(x.supplier)}</b><small>장부 ${N(x.rows)}줄${x.laterT?` · 마감 전 계근 ${T(x.laterT)}t`:''}</small></td><td class="n"><b>${T(x.t)}</b></td><td class="n">${T(x.weighT)}</td><td class="n">${Math.abs(x.diffT)>=0.01?`<b>${T(x.diffT)}</b>`:'0.00'}</td><td class="n">${T(x.fuelT)}</td><td class="n">${W(x.free)}</td><td class="n">${W(x.invoice)}<small>공급가 ${W(x.tax)} · 부가세 ${W(x.vat)}</small></td><td class="n"><b>${W(x.pay)}</b></td><td class="n">${W(x.unit)}</td></tr>`).join('')}
      ${S.firm?'':`<tr class="sum"><td>합계</td><td class="n">${T(t.t)}</td><td class="n">${T(t.weighT)}</td><td class="n">${T(t.weighT-t.t)}</td><td class="n">${T(t.fuelT)}</td><td class="n">${W(t.free)}</td><td class="n">${W(t.invoice)}</td><td class="n">${W(t.pay)}</td><td class="n">${W(t.unit)}</td></tr>`}</tbody></table>`;
  } else if (S.tab==='month'){
    const r = d.monthly.filter(f); n = r.length;
    h = `<table><thead><tr><th>거래처</th><th>월</th><th class="n">장부 입고(t)</th><th class="n">계근 입고(t)</th><th class="n">계산서(면세)</th><th class="n">세금계산서 공급가</th><th class="n">부가세</th><th class="n">세금계산서 합계</th><th class="n">총지급</th></tr></thead><tbody>${r.map(x=>`<tr><td>${E(x.supplier)}</td><td class="nw">${E(x.month)}</td><td class="n"><b>${T(x.t)}</b></td><td class="n">${T(x.weighT)}</td><td class="n">${W(x.free)}</td><td class="n">${W(x.tax)}</td><td class="n">${W(x.vat)}</td><td class="n">${W(x.invoice)}</td><td class="n"><b>${W(x.pay)}</b></td></tr>`).join('')}</tbody></table>`;
  } else if (S.tab==='item'){
    const r = d.items.filter(f); n = r.length;
    h = `<table><thead><tr><th>거래처</th><th>품목</th><th class="n">입고(t)</th><th class="n">공급가</th><th class="n">총지급</th><th class="n">평균단가(원/t)</th></tr></thead><tbody>${r.map(x=>`<tr><td>${E(x.supplier)}</td><td>${E(x.item)}</td><td class="n"><b>${T(x.t)}</b></td><td class="n">${W(x.supply)}</td><td class="n"><b>${W(x.pay)}</b></td><td class="n">${W(x.unit)}</td></tr>`).join('')}</tbody></table>`;
  } else {
    const all = [
      ...d.ledgerOnly.filter(f).map(x=>['장부에만 있음', x.date, x.supplier, x.item, x.kg, null, [x.site, x.note].filter(Boolean).join(' · '), x.row]),
      ...d.weighOnly.filter(f).map(x=>['계근에만 있음', x.date, x.supplier, x.item, null, x.kg, x.site, null]),
      ...d.weightDiff.filter(f).map(x=>[x.how, x.date, x.supplier, x.item, x.kg, x.ticketKg, [x.ticketDate?'계근 날짜 '+x.ticketDate:'', x.ticketSite && x.ticketSite!==x.site?'계근 현장 '+x.ticketSite:''].filter(Boolean).join(' · '), x.row]),
      ...d.checks.filter(f).map(x=>['장부 계산', x.date, x.supplier, x.item, x.t*1000, null, x.why, x.row])];
    n = all.length;
    h = `<table><thead><tr><th>구분</th><th>날짜</th><th>거래처</th><th>품목</th><th class="n">장부(kg)</th><th class="n">계근(kg)</th><th>내용</th><th class="n">장부 줄</th></tr></thead><tbody>${all.map(x=>`<tr><td><b>${E(x[0])}</b></td><td class="nw">${E(x[1])}</td><td>${E(x[2])}</td><td>${E(x[3])}</td><td class="n">${x[4]==null?'–':W(x[4])}</td><td class="n">${x[5]==null?'–':W(x[5])}</td><td>${E(x[6])}</td><td class="n">${x[7]??'–'}</td></tr>`).join('')}</tbody></table>`;
  }
  box.querySelector('.p4grid').innerHTML = n ? h : '<p class="note">해당하는 내용이 없습니다.</p>';
  box.querySelector('[data-n]').textContent = N(n)+'건';
  box.querySelectorAll('[data-p4]').forEach(b=>b.classList.toggle('on', b.dataset.p4===S.tab));
}

async function load(arg={}){
  const el = $('#purchase424');
  if (arg && arg.firm) S.firm = arg.firm;
  el.innerHTML = '<div class="card" role="status"><span class="spin"></span> 구매현황과 계근 전표를 맞춰 보고 있어요.</div>';
  let d;
  try { d = await api('/api/purchase424'+(S.year?'?year='+encodeURIComponent(S.year):''), {cache:'no-store'}); if (d.error) throw Error(d.error); }
  catch(e){ el.innerHTML = `<div class="card"><p>${E(e.message)}</p><button class="btn sub">다시 읽기</button></div>`; el.querySelector('button').onclick = ()=>load(); return; }
  S.d = d; S.year = d.year;
  const t = d.total, m = d.match, sumKg = a=>a.reduce((s,x)=>s+(x.kg||0),0)/1000;
  const moved = d.weightDiff.filter(x=>x.how==='날짜 다름'), twice = d.ledgerOnly.filter(x=>x.note);
  const tile = (l,v,u,s)=>`<div class="tile"><div class="lab">${l}</div><div class="v">${v}<span class="u">${u}</span></div><div class="s">${s}</div></div>`;
  const firms = d.suppliers.map(x=>x.supplier);
  if (S.firm && !firms.includes(S.firm)) S.firm = '';
  el.innerHTML = `<div class="card">
    <div class="tiles">${tile('장부 입고',T(t.t),'t',N(t.rows)+'줄 · '+E(d.first)+' ~ '+E(d.last))}${tile('계근 입고',T(t.weighT),'t','장부 기간 미이용 · 차이 '+T(t.weighT-t.t)+'t')}${tile('총지급',W(t.pay),'원','공급가 '+W(t.free+t.tax)+' · 부가세 '+W(t.vat))}${tile('계산서(면세)',W(t.free),'원','세금계산서 합계 '+W(t.invoice)+'원(공급가+부가세)')}</div>
    <div class="p4warn">
      <button data-go-check class="${d.ledgerOnly.length?'bad':''}"><b>${N(d.ledgerOnly.length)}줄 · ${T(sumKg(d.ledgerOnly))}t</b><span>장부에만 있음${twice.length?' · 삭제된 계근과 같은 날 '+N(twice.length)+'줄':''}</span></button>
      <button data-go-check class="${d.weighOnly.length?'bad':''}"><b>${N(d.weighOnly.length)}건 · ${T(sumKg(d.weighOnly))}t</b><span>계근에만 있음(장부 빠짐 의심)</span></button>
      <button data-go-check class="${moved.length?'amb':''}"><b>${N(moved.length)}줄 · ${T(sumKg(moved))}t</b><span>날짜가 다른 같은 전표</span></button>
      <button data-go-check class="${d.checks.length?'amb':''}"><b>${N(d.checks.length)}줄</b><span>장부 계산 확인(단가·부가세·총지급)</span></button>
      <button data-go-check><b>${N(d.laterCount)}건 · ${T(t.laterT)}t</b><span>장부 마감(${E(d.last)}) 뒤 계근</span></button>
    </div>
    <div class="p4bar"><select data-firm aria-label="거래처"><option value="">전체 거래처</option>${firms.map(s=>`<option ${s===S.firm?'selected':''}>${E(s)}</option>`).join('')}</select>
      <button class="btn sub small" data-fresh>새로 읽기</button><button class="btn small" data-x>엑셀 받기</button></div>
    <div class="p4charts"></div>
    <div class="p4bar"><div class="seg">${TABS.map(([k,l])=>`<button data-p4="${k}">${l}</button>`).join('')}</div><span data-n role="status"></span></div>
    <div class="p4grid" tabindex="0" role="region" aria-label="거래처 정산 목록"></div>
    <p class="note">장부: ${E(d.file)} (${E(d.modified)} 고침). 금액과 계산서는 장부 기준이고, 계근은 실중량(잠정)입니다. 계산서 발행 여부는 장부에 적혀 있지 않아 금액만 보여 줍니다. 맞춤 결과: 같음 ${N(m['같음'])} · 하루 차이 ${N(m['하루 차이'])} · 날짜 다름 ${N(m['날짜 다름'])} · 중량 다름 ${N(m['중량 다름'])} · 업체 이름 다름 ${N(m['업체 이름 다름'])} · 두 전표 합침 ${N(m['두 전표 합침'])}.</p></div>`;
  const box = el.querySelector('.card');
  charts(el.querySelector('.p4charts'), d);
  el.querySelector('[data-firm]').onchange = e=>{ S.firm = e.target.value; charts(el.querySelector('.p4charts'), d); table(box); };
  el.querySelectorAll('[data-p4]').forEach(b=>b.onclick = ()=>{ S.tab = b.dataset.p4; table(box); });
  el.querySelectorAll('[data-go-check]').forEach(b=>b.onclick = ()=>{ S.tab = 'check'; table(box); box.querySelector('.p4grid').scrollIntoView({block:'nearest'}); });
  el.querySelector('[data-fresh]').onclick = ()=>load();
  el.querySelector('[data-x]').onclick = e=>window.xlsxGet('/api/purchase424.xlsx?year='+encodeURIComponent(d.year), e.currentTarget, '원재료_거래처정산_'+d.year+'.xlsx');
  table(box);
}
page('purchase', {el:'pagePurchase', title:'거래처 정산', sub:'구매현황 × 계근 · 거래처·월·품목별 입고, 단가, 금액, 계산서', icon:'bars', load});
})();
