// 4.0.23 증명 잔량 › 허가별 입고: 계근 입고를 허가와 지번으로 자동 연결한 집계(보기용, 원래 장부는 바꾸지 않음)
(function(){
'use strict';
const css = document.createElement('style');
css.textContent = `.t422{font-size:18px}.t422 .tiles{margin-bottom:14px}.t422 .b422{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:0 0 12px}
.t422 .b422 input[type=search]{font-size:18px;padding:9px 12px;flex:1 1 260px;width:auto!important;min-width:0}.t422 .b422 input[type=date]{font-size:18px;padding:9px 12px;flex:0 0 175px;width:175px!important}.t422 table{font-size:17px;width:100%}.t422 th{white-space:nowrap}.t422 tbody td:not(.n){text-align:left}
.t422 td small{display:block;color:var(--mut);font-size:15px;line-height:1.45}.t422 .g422{overflow:auto;max-height:70vh}
.t422 .s422{display:inline-block;padding:3px 10px;border-radius:999px;font-weight:700;font-size:16px;white-space:nowrap;background:var(--ok-soft);color:var(--ok)}
.t422 .s422.over{background:#fdeceb;color:#a3221b}.t422 .s422.past,.t422 .s422.low{background:var(--amber-soft);color:var(--amber)}.t422 .s422.none{background:var(--surface2);color:var(--mut)}
html[data-theme=dark] .t422 .s422.over{background:#4a1d1b;color:#ffb3ad}`;
document.head.appendChild(css);
const E = v=>esc(String(v??'')), T = g=>g==null?'–':(g/1e6).toLocaleString('ko-KR',{minimumFractionDigits:2,maximumFractionDigits:2}), N = n=>(n||0).toLocaleString('ko-KR');
const ST = {over:'1.3배 넘음', past:'허가량 넘음', low:'10% 밑', none:'허가량 없음', ok:'여유'};
const S = {tab:'', from:'', to:'', q:'', d:null};
const hit = (text,q)=>q.toLowerCase().split(/\s+/).filter(Boolean).every(w=>text.toLowerCase().includes(w));
function table(box){
  const d = S.d, q = S.q; let h = '', n = 0;
  if (S.tab==='loose'){
    const r = d.loose.filter(x=>hit([x.supplier,x.site,x.why].join(' '),q)); n = r.length;
    h = `<table><thead><tr><th>업체</th><th>계근 현장</th><th>이유</th><th class="n">전표</th><th class="n">입고(t)</th><th>마지막 입고</th></tr></thead><tbody>${r.map(x=>`<tr><td>${E(x.supplier)}</td><td>${E(x.site)}</td><td>${E(x.why)}</td><td class="n">${N(x.count)}</td><td class="n"><b>${T(x.g)}</b></td><td class="nw">${E(x.last)}</td></tr>`).join('')}</tbody></table>`;
  } else if (S.tab==='month'){
    const r = d.months.filter(x=>hit([x.month,x.supplier,x.site,x.permitNo].join(' '),q)).reverse(); n = r.length;
    h = `<table><thead><tr><th>월</th><th>업체</th><th>계근 현장</th><th>허가번호</th><th class="n">전표</th><th class="n">입고(t)</th></tr></thead><tbody>${r.map(x=>`<tr><td class="nw">${E(x.month)}</td><td>${E(x.supplier)}</td><td>${E(x.site)}</td><td>${E(x.permitNo||'–')}</td><td class="n">${N(x.count)}</td><td class="n"><b>${T(x.g)}</b></td></tr>`).join('')}</tbody></table>`;
  } else {
    const want = {alert:['over','past','low'], none:['none']}[S.tab];
    const r = d.rows.filter(x=>(!want||want.includes(x.state)) && (S.tab!=='check'||x.notes) && hit([x.permitNo,x.site,x.company,...x.places.map(p=>p.site)].join(' '),q)); n = r.length;
    h = `<table><thead><tr><th>상태</th><th>허가 현장</th><th>업체</th><th class="n">허가량(t)</th><th class="n">누적 입고(t)</th><th class="n" title="허가일보다 먼저 들어온 입고. 확정하지 않고 남은 양에 넣지 않습니다.">허가일 전 입고(t)</th><th class="n">입고율</th><th class="n">남은 양(t)</th><th class="n">1.3배까지(t)</th><th class="n">증명 발급(t)</th><th>마지막 입고</th></tr></thead><tbody>${r.map(x=>`<tr><td><span class="s422 ${x.state}">${ST[x.state]}</span></td><td><b>${E(x.site)}</b><small>${E([x.permitNo||'허가번호 자료 없음',x.permitDate].filter(Boolean).join(' · '))}</small>${x.notes?`<small>확인: ${E(x.notes)}</small>`:''}</td><td>${E(x.company)}</td><td class="n">${T(x.permitG)}</td><td class="n"><b>${T(x.inG)}</b><small>${N(x.count)}건</small></td><td class="n">${x.preG?`${T(x.preG)}<small>${N(x.preCount)}건 · 확인</small>`:'–'}</td><td class="n">${x.rate==null?'–':x.rate.toFixed(1)+'%'}</td><td class="n"><b>${T(x.leftG)}</b></td><td class="n">${T(x.maxLeftG)}</td><td class="n">${T(x.issuedG)}</td><td class="nw">${E(x.last)}</td></tr>`).join('')}</tbody></table>`;
  }
  box.querySelector('.g422').innerHTML = n ? h : '<p class="note">해당하는 내용이 없습니다.</p>';
  box.querySelector('[data-n]').textContent = N(n)+'건';
  box.querySelectorAll('[data-t4]').forEach(b=>b.classList.toggle('on', b.dataset.t4===S.tab));
}
window.tally422 = async function(body, q){
  if (q) S.q = q;
  body.innerHTML = '<div class="card" role="status"><span class="spin"></span> 계근 입고와 허가를 맞춰 보고 있어요.</div>';
  const qs = ()=>new URLSearchParams(Object.entries({from:S.from,to:S.to}).filter(x=>x[1])).toString();
  let d;
  try { d = await api('/api/tally422?'+qs(), {cache:'no-store'}); if (d.error) throw Error(d.error); }
  catch(e){ body.innerHTML = `<div class="card"><p>${E(e.message)}</p><button class="btn sub">다시 읽기</button></div>`; body.querySelector('button').onclick = ()=>window.tally422(body); return; }
  if (!body.isConnected) return;
  S.d = d; const t = d.total, tile = (l,v,u,s)=>`<div class="tile"><div class="lab">${l}</div><div class="v">${v}<span class="u">${u}</span></div><div class="s">${s}</div></div>`;
  body.innerHTML = `<div class="card t422"><div class="tiles">${tile('미이용 입고',T(t.g),'t',N(t.count)+'건 · '+E(d.since)+' ~ '+E(d.until))}${tile('허가와 연결됨',T(t.linkedG),'t',(t.g?(t.linkedG*100/t.g).toFixed(1):'0')+'% · 허가 '+N(t.permits)+'건')}${tile('연결 안 됨',T(t.looseG),'t',N(t.looseCount)+'건 · 사람이 확인'+(t.preG?' · 그중 허가일 전 '+T(t.preG)+'t':''))}${tile('알림',N(t.over+t.past+t.low),'건','1.3배 넘음 '+N(t.over)+' · 허가량 넘음 '+N(t.past)+' · 10% 밑 '+N(t.low))}</div>
   <div class="b422"><div class="seg">${[['','전체 허가'],['alert','알림만'],['none','허가량 없음'],['check','확인할 점'],['loose','연결 안 됨'],['month','현장·월별']].map(([k,l])=>`<button data-t4="${k}">${l}</button>`).join('')}</div></div>
   <div class="b422"><input type="search" aria-label="찾기" placeholder="업체, 현장, 허가번호로 찾기" maxlength="200" value="${E(S.q)}"><input type="date" aria-label="시작일" value="${E(S.from||d.since)}"><span>~</span><input type="date" aria-label="끝일" value="${E(S.to||d.until)}"><button class="btn sub small" data-go>기간 조회</button><button class="btn small" data-x>엑셀 받기</button><span data-n role="status"></span></div>
   <div class="g422" tabindex="0" role="region" aria-label="허가별 입고 목록"></div>
   <p class="note">입고는 계근 실중량(감량 뺀 값, 잠정)입니다. 기간을 바꾸면 그 기간의 입고만 더하므로 남은 양은 전체 기간으로 보세요. 허가 기간 만료일은 장부에 없어 표시하지 않습니다.</p></div>`;
  const dates = body.querySelectorAll('input[type=date]');
  body.querySelectorAll('[data-t4]').forEach(b=>b.onclick = ()=>{ S.tab = b.dataset.t4; table(body); });
  body.querySelector('input[type=search]').oninput = e=>{ S.q = e.target.value; table(body); };
  body.querySelector('[data-go]').onclick = ()=>{ S.from = dates[0].value; S.to = dates[1].value; window.tally422(body); };
  body.querySelector('[data-x]').onclick = e=>window.xlsxGet('/api/tally422.xlsx?'+qs(), e.currentTarget, '미이용_허가별입고.xlsx');
  table(body);
};
})();
