// 4.0.15: 회사 연락망 화면 · 원재료 입고 그래프 · 단가 확인(확정 안 됨 / 수정 / 변동)

// ---------------------------------------------------------------- 회사 연락망
const CT415 = {data:null, q:''};
async function contactsLoad(){
  const box = $('#contacts415');
  box.innerHTML = '<p class="note">연락망을 읽는 중…</p>';
  CT415.data = await api('/api/contacts415');
  contactsDraw();
}
function contactsDraw(){
  const d = CT415.data || {groups:[]}, box = $('#contacts415');
  const q = CT415.q.trim().replace(/[-\s]/g,'');
  const hit = p => !q || [p.name,p.title,p.dept,p.note,(p.phone||'').replace(/[-\s]/g,'')].some(v=>String(v||'').replace(/\s/g,'').includes(q));
  const groups = (d.groups||[]).map(g=>({dept:g.dept, people:g.people.filter(hit)})).filter(g=>g.people.length);
  const shown = groups.reduce((a,g)=>a+g.people.length,0);
  const tel = p => p ? `<a href="tel:${esc(p.replace(/[^0-9+]/g,''))}">${esc(p)}</a>` : '<span class="t">-</span>';
  box.innerHTML = `<div class="c4-head"><h2>회사 연락망</h2>
      <input type="search" id="c4q" placeholder="이름·부서·번호 찾기" value="${esc(CT415.q)}">
      <button type="button" class="btn sub" id="c4open">연락망 엑셀 폴더 열기</button></div>
    ${d.file?`<p class="note" style="margin-top:0">${esc(d.asOf?d.asOf+' 기준':'')} · ${nf(d.count)}명${q?' 중 '+nf(shown)+'명':''} · 파일 ${esc(d.file)} · 새 연락망 엑셀을 같은 폴더에 넣으면 자동으로 바뀝니다.</p>`
      :`<p class="note">연락망 엑셀이 아직 없습니다. 바탕화면 ‘1.에코에너지원 자료\\연락망’ 폴더에 이름에 ‘연락망’이 들어간 엑셀(부서·성명·직책·휴대폰 열)을 넣어 주세요.</p>`}
    <div class="c4-groups">${groups.map(g=>`<div class="c4-group"><h3>${esc(g.dept||'기타')}<span>${g.people.length}명</span></h3>
      ${g.people.map(p=>`<div class="c4-p"><b>${esc(p.name)}</b><span class="t">${esc(p.title||'')}</span>${tel(p.phone)}${p.note?`<small style="grid-column:1/-1">${esc(p.note)}</small>`:''}</div>`).join('')}</div>`).join('')}</div>
    ${d.file&&!shown?'<p class="note">찾는 사람이 없습니다.</p>':''}`;
  const inp = $('#c4q');
  inp.oninput = () => { CT415.q = inp.value; const pos = inp.selectionStart; contactsDraw(); const n=$('#c4q'); n.focus(); n.setSelectionRange(pos,pos); };
  $('#c4open').onclick = async () => { try { const r = await api('/api/contacts415/open'); toast(r.folder ? '연락망 폴더를 열었습니다.' : '폴더를 찾지 못했습니다.', r.folder?'good':'bad'); } catch(x){ showErr(x.message); } };
}
page('contacts', {el:'pageContacts', title:'회사 연락망', sub:'부서별 직원 연락처 · 찾기 · 바로 전화', icon:'user', load:contactsLoad});

// ---------------------------------------------------------------- 원재료 입고 그래프 · 단가 확인
const IN415 = {year:'', month:'', tab:'est', chart:null, check:null, mix:'year'};
const C415 = {unused:'#2f7d5b', fuel:'#d9822b', grid:'var(--line,#e3e7ec)', text:'var(--c4-text,#4a5563)'};
const ITEMCOL418 = {'잡목칩':'#3d78b8','화재(잡목칩)':'#b5523b','가지목':'#d9922e','가지칩':'#8e6cc0','연료용잡목':'#c9707e','잡목':'#4f9a76','파쇄칩':'#2a9d9f','우드펠릿':'#e0a3ad','화재(가지칩)':'#cf7f5a'};
const MIX415 = ['#3d78b8','#4f9a76','#d99a4e','#9a7cc0','#c9707e','#6fa9b5','#b5a46f','#8c96a3','#aab2bb'];

function in415Mix(c){
  // 4.0.18: 품목별 가로 막대 목록(이름 · 막대 · 톤 · 비율 · 책정 단가). 올해/이번 달 바꿔 보기
  const rows=(IN415.mix==='month'?c.monthItems:c.items)||[];
  if(!rows.length) return '';
  const max=Math.max(...rows.map(r=>r.t),1);
  const col=n=>ITEMCOL418[n]||(/연료|펠릿/.test(n)?'#c9707e':/화재/.test(n)?'#b5523b':/잡목칩/.test(n)?'#3d78b8':/가지칩/.test(n)?'#8e6cc0':/가지목/.test(n)?'#d9922e':/잡목/.test(n)?'#4f9a76':/파쇄/.test(n)?'#2a9d9f':'#8c96a3');
  const tab=(k,t)=>`<button type="button" class="btn ${(IN415.mix||'year')===k?'':'sub'} small" data-i4mix="${k}">${t}</button>`;
  return `<div class="mix418h"><h2>품목별 입고 · 책정 단가</h2>${tab('year',esc(c.year)+'년 전체')}${tab('month',+c.month.slice(5)+'월')}</div>
    <div class="mix418">
      <div class="mh"><span>품목</span><span>입고량</span><span class="r">비율</span><span class="r">책정 단가(원/t)</span></div>
      ${rows.map(r=>`<div class="mr"><b class="nm"><span class="dot" style="background:${col(r.item)}"></span>${esc(r.item)}${r.fuel?' <span class="pill">연료용</span>':''}</b>
        <span class="bar"><span class="trk"><i style="width:${(r.t/max*100).toFixed(1)}%;background:${col(r.item)}"></i></span><em>${nf(r.t,1)} t</em></span>
        <span class="r pc">${nf(r.share,1)}%</span>
        <span class="r pr">${r.avgPrice?won(r.avgPrice):'<small>단가표에 넣어야 함</small>'}${r.lastPrice&&r.lastPrice!==r.avgPrice?`<small>최근 ${won(r.lastPrice)}</small>`:''}</span></div>`).join('')}
    </div>`;
}

function in415Bars(rows, opt){
  // rows: [{label, key, a(미이용 t), b(연료용 t), on}] → 쌓은 막대 SVG
  const W = opt.w||760, H = opt.h||250, L = 70, R = 10, T = 26, B = 36;
  const max = Math.max(1, ...rows.map(r=>r.a+r.b));
  const step = Math.pow(10, Math.floor(Math.log10(max))), nice = Math.ceil(max/step)*step;
  const ticks = [0,.25,.5,.75,1].map(f=>nice*f);
  const bw = (W-L-R)/Math.max(rows.length,1), y = v => T+(H-T-B)*(1-v/nice);
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(opt.label||'')}">`;
  for (const t of ticks) s += `<line x1="${L}" x2="${W-R}" y1="${y(t)}" y2="${y(t)}" stroke="${C415.grid}"/><text x="${L-6}" y="${y(t)+4}" text-anchor="end" font-size="15" fill="${C415.text}">${nf(t)}</text>`;
  rows.forEach((r,i)=>{
    const x = L+i*bw+bw*.15, w = bw*.7;
    const ya = y(r.a), yb = y(r.a+r.b);
    const tip = `${r.title||r.label} · 미이용 ${nf(r.a,2)} t · 연료용 ${nf(r.b,2)} t · 합계 ${nf(r.a+r.b,2)} t${r.n?' · '+nf(r.n)+'건':''}`;
    s += `<g class="${opt.click?'bar-hit':''}" data-k="${esc(r.key||'')}"><title>${esc(tip)}</title>`+
      `<rect x="${L+i*bw}" y="${T}" width="${bw}" height="${H-T-B}" fill="${r.on?'var(--c4-on,#eef4fb)':'transparent'}"/>`+
      `<rect x="${x}" y="${ya}" width="${w}" height="${Math.max(0,y(0)-ya)}" fill="${C415.unused}" rx="2"/>`+
      `<rect x="${x}" y="${yb}" width="${w}" height="${Math.max(0,ya-yb)}" fill="${C415.fuel}" rx="2"/>`+
      (opt.values&&r.a+r.b>0?`<text x="${x+w/2}" y="${yb-4}" text-anchor="middle" font-size="14" font-weight="700" fill="var(--c4-num,#24303d)">${nf(r.a+r.b)}</text>`:'')+
      (rows.length<=20||i%2===0?`<text x="${x+w/2}" y="${H-B+18}" text-anchor="middle" font-size="15" fill="${C415.text}">${esc(r.label)}</text>`:'')+'</g>';
  });
  return s + `<text x="${L-6}" y="12" text-anchor="end" font-size="15" fill="${C415.text}">(t)</text></svg>`;
}

async function in415Load(){
  let box = $('#in415');
  if (!box){
    box = document.createElement('section'); box.className = 'card'; box.id = 'in415';
    $('#cas331').insertAdjacentElement('afterend', box);
  }
  const q = new URLSearchParams(); if (IN415.year) q.set('year', IN415.year); if (IN415.month) q.set('month', IN415.month);
  const [c, p] = await Promise.all([api('/api/intake/chart415?'+q), api('/api/intake/price-check?year='+(IN415.year||''))]);
  IN415.chart = c; IN415.check = p; IN415.year = c.year; IN415.month = c.month;
  in415Draw();
}
function in415Draw(){
  const c = IN415.chart, p = IN415.check, box = $('#in415');
  if (!c) return;
  const months = c.months.map(m=>({label:+m.month.slice(5)+'월', key:m.month, title:m.month.replace('-','년 ')+'월', a:m.unusedT, b:m.fuelT, n:m.count, on:m.month===c.month}));
  const daily = c.daily.map(d=>({label:String(+d.date.slice(8)), key:d.date, title:d.date, a:d.unusedT, b:d.fuelT, n:d.count}));
  const tot = c.months.reduce((a,m)=>({u:a.u+m.unusedT, f:a.f+m.fuelT, n:a.n+m.count, amt:a.amt+m.amount, sure:a.sure+m.sureAmount}), {u:0,f:0,n:0,amt:0,sure:0});
  const mon = c.months.find(m=>m.month===c.month) || {unusedT:0,fuelT:0,count:0,amount:0};
  const yearOpt = (c.years||[c.year]).map(y=>`<option ${y===c.year?'selected':''}>${esc(y)}</option>`).join('');
  const monOpt = c.months.filter(m=>m.count).map(m=>`<option value="${m.month}" ${m.month===c.month?'selected':''}>${+m.month.slice(5)}월</option>`).join('');
  const est = p?.estimateList||[], ch = p?.changes||[], sh = p?.shifts||[];
  const tabs = [['est','확정 안 된 단가',est.length],['chg','단가 수정',ch.length],['shift','단가 변동',sh.length]];
  box.innerHTML = `<div class="i4-head"><h2>원재료 입고 그래프</h2>
      <label>연도 <select id="i4y">${yearOpt}</select></label><label>월 <select id="i4m">${monOpt}</select></label></div>
    <p class="note" style="margin:4px 0 0">${esc(c.year)}년 누적 ${nf(tot.u+tot.f,2)} t (미이용 ${nf(tot.u,2)} t · 연료용 ${nf(tot.f,2)} t, ${nf(tot.n)}건) · 매입 금액 ${won(tot.amt)}원 중 확정 단가 ${won(tot.sure)}원.
      막대를 누르면 그 달 일별 입고가 오른쪽에 나옵니다.</p>
    <div class="i4-legend"><span><i style="background:${C415.unused}"></i>미이용</span><span><i style="background:${C415.fuel}"></i>연료용</span></div>
    <div class="i4-charts">
      <div><h3 style="margin:4px 0">${esc(c.year)}년 월별 입고량(t)</h3>${in415Bars(months,{label:'월별 입고량',click:true,values:true,w:700,h:300})}</div>
      <div><h3 style="margin:4px 0">${esc(c.month.replace('-','년 '))}월 일별 입고량(t) · ${nf(mon.unusedT+mon.fuelT,2)} t, ${nf(mon.count)}건</h3>
        ${daily.length?in415Bars(daily,{label:'일별 입고량',w:700,h:300,values:daily.length<=16}):'<p class="note">이 달 입고가 없습니다.</p>'}</div>
    </div>
    ${in415Mix(c)}
    <h2 style="margin-top:18px">단가 확인</h2>
    <p class="note" style="margin:0">확정 ${nf(p?.sure||0)}건 · 확정 안 됨 ${nf(p?.estimate||0)}건. 확정 안 된 전표는 원재료팀 구매현황에 아직 없는 전표라 비슷한 전표 단가로 임시 계산한 것입니다. 구매현황에 들어오면 1분 안에 확정으로 바뀝니다.</p>
    <div class="i4-tabs">${tabs.map(([k,t,n])=>`<button type="button" class="btn ${IN415.tab===k?'':'sub'} small" data-i4tab="${k}">${t} ${nf(n)}</button>`).join(' ')}</div>
    <div class="scroll">${in415Table(est,ch,sh)}</div>`;
  $('#i4y').onchange = e => { IN415.year = e.target.value; IN415.month = ''; IN415.mix = 'year'; in415Load().catch(x=>showErr(x.message)); };
  $('#i4m').onchange = e => { IN415.month = e.target.value; IN415.mix = 'month'; in415Load().catch(x=>showErr(x.message)); };
  box.querySelectorAll('.bar-hit').forEach(g=>g.onclick = () => { IN415.month = g.dataset.k; IN415.mix = 'month'; in415Load().catch(x=>showErr(x.message)); });
  box.querySelectorAll('[data-i4mix]').forEach(b=>b.onclick = () => { IN415.mix = b.dataset.i4mix; in415Draw(); });
  box.querySelectorAll('[data-i4tab]').forEach(b=>b.onclick = () => { IN415.tab = b.dataset.i4tab; in415Draw(); });
}
function in415Table(est, ch, sh){
  const t = IN415.tab;
  const arrow = (o,n) => `<span class="${n>o?'up':'down'}">${n>o?'▲':'▼'} ${won(Math.abs(n-o))}</span>`;
  if (t==='est'){
    if (!est.length) return '<p class="note">확정 안 된 단가가 없습니다.</p>';
    return `<table><thead><tr><th>날짜</th><th>업체</th><th>품목</th><th>현장</th><th class="n">실중량(t)</th><th class="n">임시 단가(원/t)</th><th>확정하려면</th></tr></thead><tbody>${est.map(x=>
      `<tr><td>${esc(x.date)}</td><td>${esc(x.supplier||'')}</td><td>${esc(x.item||'')}</td><td class="wrap">${esc(x.origin||'')}</td><td class="n">${nf(x.t,2)}</td><td class="n">${won(x.price)}</td><td>${x.pending?'단가 적용일 전':'구매현황에 이 전표 추가'}</td></tr>`).join('')}</tbody></table>`;
  }
  if (t==='chg'){
    if (!ch.length) return '<p class="note">지난 읽기 이후 원재료팀 자료에서 고쳐진 확정 단가가 없습니다. 고쳐지면 여기에 처음 본 시각과 이전·새 단가가 남습니다.</p>';
    return `<table><thead><tr><th>알게 된 시각</th><th>전표 날짜</th><th>업체</th><th>품목</th><th>현장</th><th class="n">이전 단가</th><th class="n">새 단가</th><th class="n">차이</th></tr></thead><tbody>${ch.map(x=>
      `<tr><td>${esc(String(x.at||'').replace('T',' ').slice(0,16))}</td><td>${esc(x.date)}</td><td>${esc(x.supplier||'')}</td><td>${esc(x.item||'')}</td><td class="wrap">${esc(x.origin||'')}</td><td class="n">${won(x.old)}</td><td class="n">${won(x.new)}</td><td class="n">${arrow(x.old,x.new)}</td></tr>`).join('')}</tbody></table>`;
  }
  if (!sh.length) return '<p class="note">같은 업체·현장에서 단가가 바뀐 적이 없습니다.</p>';
  return `<table><thead><tr><th>바뀐 날</th><th>업체</th><th>품목</th><th>현장</th><th class="n">이전 단가</th><th class="n">새 단가</th><th class="n">차이</th><th>이전 단가 마지막 날</th></tr></thead><tbody>${sh.map(x=>
    `<tr><td>${esc(x.date)}</td><td>${esc(x.supplier||'')}</td><td>${esc(x.item||'')}</td><td class="wrap">${esc(x.origin||'')}</td><td class="n">${won(x.old)}</td><td class="n">${won(x.new)}</td><td class="n">${arrow(x.old,x.new)}</td><td>${esc(x.since||'')}</td></tr>`).join('')}</tbody></table>`;
}
(function(){
  const base = PAGES.intake && PAGES.intake.load;
  if (!base) return;
  PAGES.intake.load = async arg => { await base(arg); in415Load().catch(x=>showErr(x.message)); };
})();

// ---------------------------------------------------------------- 4.0.19: 계약·기성(판매대장 계약별)
const SL419 = {data:null, open:new Set()};
async function sales419Load(){
  let box = $('#sales419');
  if (!box){
    box = document.createElement('section'); box.className = 'card'; box.id = 'sales419';
    $('#contract').insertAdjacentElement('beforebegin', box);
  }
  try { SL419.data = await api('/api/sales419'); } catch(x){ box.innerHTML = '<p class="note">판매대장을 읽지 못했습니다: '+esc(x.message)+'</p>'; return; }
  sales419Draw();
}
function sales419Draw(){
  const d = SL419.data, box = $('#sales419'), t = d.total || {};
  if (!d.contracts?.length){
    box.innerHTML = `<h2>계약별 기성 (판매대장)</h2><p class="note">판매대장 엑셀이 없습니다. 바탕화면 ‘1.에코에너지원 자료\\제품 출하판매대장’에 납품처별 출하판매대장을 넣으면 여기에 계약별 기성이 바로 나옵니다.</p>`;
    return;
  }
  const used = d.used?.[0];
  box.innerHTML = `<div class="s419h"><h2>계약별 기성 · 청구</h2><span class="note">${used?esc(used.file)+' · '+esc(used.at):''}</span></div>
    <div class="s419t">
      <div><span>계약</span><b>${nf(t.contracts)}</b><small>건</small></div>
      <div><span>기성 청구</span><b>${nf(t.bills)}</b><small>회</small></div>
      <div><span>납품 수량</span><b>${nf(t.tons,2)}</b><small>t</small></div>
      <div><span>공급가액</span><b>${won(t.amount)}</b><small>원</small></div>
      <div><span>청구 합계(부가세 포함)</span><b>${won(t.total)}</b><small>원</small></div>
    </div>
    <table class="s419"><thead><tr><th>계약 번호</th><th>납품처</th><th>공급자(명의)</th><th>기간</th><th class="n">기성</th><th class="n">납품(t)</th><th class="n">평균 단가</th><th class="n">공급가액(원)</th><th class="n">청구 합계(원)</th></tr></thead>
    <tbody>${d.contracts.map(g=>{
      const open = SL419.open.has(g.key);
      return `<tr class="click" data-s419="${esc(g.key)}"><td><b>${open?'▾':'▸'} ${esc(g.code)}</b></td><td>${esc(g.customer)}</td><td>${esc(g.supplier)}</td><td>${esc((g.first||'').slice(5))}월 ~ ${esc((g.last||'').slice(5))}월</td>
        <td class="n">${nf(g.count)}회</td><td class="n"><b>${nf(g.tons,2)}</b></td><td class="n">${g.avgPrice?won(g.avgPrice):'-'}</td><td class="n">${won(g.amount)}</td><td class="n"><b class="big">${won(g.total)}</b></td></tr>`+
        (open?g.bills.map((b,i)=>`<tr class="sub"><td colspan="3">${i+1}회 · ${esc(b.doc||'')}${b.note?' · <b>'+esc(b.note)+'</b>':''}</td><td>${esc(b.period||b.month||'')}<small> 발행 ${esc(b.issued||'')}</small></td><td></td><td class="n">${b.tons==null?'-':nf(b.tons,2)}</td><td class="n">${b.price?won(b.price):'-'}</td><td class="n">${won(b.amount)}</td><td class="n">${won(b.total)}</td></tr>`).join(''):'');
    }).join('')}</tbody></table>
    <p class="note">판매대장 ‘판매내역’ 시트를 계약 번호(SP01-02 등)별로 묶었습니다. 줄을 누르면 회차별 기성이 펼쳐집니다. 입금(수금) 내역은 판매대장에 없어 아래 계약 원장의 입금 기록과 함께 봅니다.</p>`;
  box.querySelectorAll('[data-s419]').forEach(r=>r.onclick=()=>{ const k=r.dataset.s419; SL419.open.has(k)?SL419.open.delete(k):SL419.open.add(k); sales419Draw(); });
}
(function(){
  const base = PAGES.contract && PAGES.contract.load;
  if (!base) return;
  PAGES.contract.load = async arg => { sales419Load().catch(x=>showErr(x.message)); return base(arg); };
})();
// 4.0.19: 증명 잔량의 '근거' 단추는 '원본'으로
new MutationObserver(()=>{ document.querySelectorAll('#pageAlloc a.btn').forEach(a=>{ if(a.lastChild&&a.lastChild.nodeType===3&&a.lastChild.textContent==='근거')a.lastChild.textContent='원본'; }); })
  .observe(document.body,{subtree:true,childList:true});

// ---------------------------------------------------------------- 4.0.20 작성 보관함 통계 · 그래프
const ARC420 = {items:null, at:0};
const ARCCOL420 = {collect:'#3d78b8', cert:'#2f9a6b'};
function arc420Stack(rows, opt){
  // rows: [{label, a, b, title}] a=수집, b=증명 → 쌓은 막대 SVG
  const W=opt.w||700, H=opt.h||260, L=46, R=8, T=24, B=34;
  const max=Math.max(1,...rows.map(r=>r.a+r.b)), nice=Math.max(4,Math.ceil(max/4)*4);
  const bw=(W-L-R)/Math.max(rows.length,1), y=v=>T+(H-T-B)*(1-v/nice);
  let s=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(opt.label||'')}">`;
  for (const f of [0,.25,.5,.75,1]){ const t=Math.round(nice*f); s+=`<line x1="${L}" x2="${W-R}" y1="${y(t)}" y2="${y(t)}" stroke="#e3e7ec"/><text x="${L-6}" y="${y(t)+5}" text-anchor="end" font-size="14" fill="#4a5563">${t}</text>`; }
  rows.forEach((r,i)=>{
    const x=L+i*bw+bw*.18, w=bw*.64, ya=y(r.a), yb=y(r.a+r.b);
    s+=`<g><title>${esc(r.title||r.label)} · 수집허가 ${r.a}건 · 증명 ${r.b}건</title>`+
      `<rect x="${x}" y="${ya}" width="${w}" height="${Math.max(0,y(0)-ya)}" fill="${ARCCOL420.collect}" rx="2"/>`+
      `<rect x="${x}" y="${yb}" width="${w}" height="${Math.max(0,ya-yb)}" fill="${ARCCOL420.cert}" rx="2"/>`+
      (r.a+r.b?`<text x="${x+w/2}" y="${yb-5}" text-anchor="middle" font-size="14" font-weight="700" fill="var(--c4-num,#24303d)">${r.a+r.b}</text>`:'')+
      `<text x="${x+w/2}" y="${H-B+20}" text-anchor="middle" font-size="14" fill="#4a5563">${esc(r.label)}</text></g>`;
  });
  return s+'</svg>';
}
async function arc420Load(){
  const main=$('#pageArc'); if(!main) return;
  let box=$('#arc420');
  if(!box){ box=document.createElement('section'); box.className='card'; box.id='arc420'; main.insertAdjacentElement('afterbegin',box); }
  if(!ARC420.items || Date.now()-ARC420.at>20000){
    try{ ARC420.items=(await api('/api/archive')).items||[]; ARC420.at=Date.now(); }
    catch(x){ box.innerHTML='<p class="note">보관함 통계를 읽지 못했습니다: '+esc(x.message)+'</p>'; return; }
  }
  const items=ARC420.items, yr=String(new Date().getFullYear()), ym=new Date().toISOString().slice(0,7);
  const ton=i=>{const s=i.stats||{}; const t=i.kind==='collect'?s.collectTotalT:s.approvedTotalT; return +t||0;};
  const col=items.filter(i=>i.kind==='collect'), cer=items.filter(i=>i.kind!=='collect');
  const sum=a=>a.reduce((x,i)=>x+ton(i),0);
  const vendors={}; items.forEach(i=>{ const v=i.vendor||'기타'; (vendors[v]=vendors[v]||{a:0,b:0,t:0}); i.kind==='collect'?vendors[v].a++:vendors[v].b++; vendors[v].t+=ton(i); });
  const vlist=Object.entries(vendors).sort((p,q)=>(q[1].a+q[1].b)-(p[1].a+p[1].b));
  const vmax=Math.max(1,...vlist.map(([,v])=>v.a+v.b));
  const months=[...Array(12)].map((_,n)=>{ const k=yr+'-'+String(n+1).padStart(2,'0');
    const m=items.filter(i=>String(i.savedAt||'').slice(0,7)===k);
    return {label:(n+1)+'월', title:k, a:m.filter(i=>i.kind==='collect').length, b:m.filter(i=>i.kind!=='collect').length}; });
  const sites=new Set(items.map(i=>(i.vendor||'')+'|'+(i.site||''))).size;
  const tile=(lab,v,sub,c)=>`<div class="a4-tile" style="--c:${c}"><span>${lab}</span><b>${v}</b><small>${sub||''}</small></div>`;
  box.innerHTML=`<div class="a4-head"><h2>작성 보관함 현황</h2><span class="a4-leg"><i style="background:${ARCCOL420.collect}"></i>수집허가 신청 <i style="background:${ARCCOL420.cert}"></i>증명신청</span></div>
    <div class="a4-tiles">
      ${tile('전체 작성',nf(items.length)+'건',`현장 ${nf(sites)}곳 · 업체 ${nf(vlist.length)}곳`,'#24303d')}
      ${tile('수집허가 신청',nf(col.length)+'건',`예정량 ${nf(sum(col),2)} t`,ARCCOL420.collect)}
      ${tile('증명신청',nf(cer.length)+'건',`증명량 ${nf(sum(cer),2)} t`,ARCCOL420.cert)}
      ${tile('이번 달 작성',nf(items.filter(i=>String(i.savedAt||'').slice(0,7)===ym).length)+'건',ym.replace('-','년 ')+'월','#d9822b')}
    </div>
    <div class="a4-charts">
      <div><h3>${yr}년 월별 작성 건수</h3>${arc420Stack(months,{label:'월별 작성 건수'})}</div>
      <div><h3>업체별 작성 <small>누르면 그 업체만 봅니다</small></h3><div class="a4-vendors">${vlist.map(([n,v])=>`<button type="button" class="a4-v" data-v="${esc(n)}"><b>${esc(n)}</b>
        <span class="trk"><i style="width:${(v.a/vmax*100).toFixed(1)}%;background:${ARCCOL420.collect}"></i><i style="width:${(v.b/vmax*100).toFixed(1)}%;background:${ARCCOL420.cert}"></i></span>
        <em>${v.a+v.b}건</em><small>${nf(v.t,2)} t</small></button>`).join('')||'<p class="note">아직 작성본이 없습니다.</p>'}</div></div>
    </div>`;
  box.querySelectorAll('.a4-v').forEach(b=>b.onclick=()=>{ const sel=$('#aVendor'); if(!sel) return;
    if(![...sel.options].some(o=>o.value===b.dataset.v)) sel.insertAdjacentHTML('beforeend',`<option>${esc(b.dataset.v)}</option>`);
    sel.value=b.dataset.v; const s=$('#aSearch'); s?s.click():null; });
}
(function(){
  const base = PAGES.archive && PAGES.archive.load;
  if (!base) return;
  PAGES.archive.load = async arg => { arc420Load().catch(()=>{}); return base(arg); };
})();

// ---------------------------------------------------------------- 4.0.20 회사 수금계획 월별 칸: 거래처별 색 · 금액 표시
const CASH420 = {year:'', data:null, at:0, busy:false};
const CASHCOL420 = ['#2563a8','#2f9a6b','#d9822b','#8e6cc0','#c24f5d','#2a9d9f','#b5a46f','#6b7a8c'];
function cash420Short(v){ return nf(Math.round(v))+'원'; }
async function cash420Decorate(){
  const g=document.querySelector('#cash332 .cf-graph'); if(!g || CASH420.busy) return;
  const btns=[...g.querySelectorAll('button[data-month]')]; if(btns.length!==12) return;
  const y=btns[0].dataset.month.slice(0,4);
  if(btns.every(b=>b.dataset.d420)) return;
  if(!CASH420.data || CASH420.year!==y || Date.now()-CASH420.at>15000){
    CASH420.busy=true;
    try{ CASH420.data=await api('/api/cash419?year='+y); CASH420.year=y; CASH420.at=Date.now(); }
    catch(x){ CASH420.busy=false; return; }
    CASH420.busy=false;
  }
  const d=CASH420.data, names=d.companies.map(c=>c.name);
  const color=n=>{ const i=names.indexOf(n); return i<0||i>=CASHCOL420.length-1?CASHCOL420[CASHCOL420.length-1]:CASHCOL420[i]; };
  const max=Math.max(1,...d.months.map(m=>m.expected));
  btns.forEach((b,i)=>{
    const m=d.months[i]; if(!m) return;
    const segs=Object.entries(m.companies).sort((p,q)=>names.indexOf(p[0])-names.indexOf(q[0]));
    const h=(m.expected/max*100);
    b.classList.toggle('e420-empty',!m.count); b.dataset.d420='1';
    b.innerHTML=`<span class="e420-col">${m.count?`<em>${cash420Short(m.expected)}</em>`:'<em class="none">계획 없음</em>'}
      <span class="e420-stack" style="height:${h.toFixed(2)}%">${segs.map(([n,v])=>`<i style="flex:${v};background:${color(n)}" title="${esc(n)} ${nf(v)}원"></i>`).join('')}</span></span>
      <b>${i+1}월</b><small>${m.count?nf(m.count)+'건':''}</small>`;
  });
  let leg=g.parentElement.querySelector('.e420-leg');
  if(!leg){ leg=document.createElement('div'); leg.className='e420-leg'; g.insertAdjacentElement('afterend',leg); }
  const top=d.companies.slice(0,CASHCOL420.length-1), rest=d.companies.slice(CASHCOL420.length-1).reduce((a,c)=>a+c.expected,0);
  leg.innerHTML=(top.map(c=>`<span><i style="background:${color(c.name)}"></i>${esc(c.name)} <b>${nf(c.expected)}원</b></span>`).join('')
    +(rest?`<span><i style="background:${CASHCOL420[CASHCOL420.length-1]}"></i>기타 <b>${nf(rest)}원</b></span>`:''))
    ||'<span class="note">올해 등록한 수금계획이 없습니다. ‘계획 추가’로 넣으면 거래처별 색으로 나옵니다.</span>';
}
new MutationObserver(()=>{ if(document.querySelector('#cash332 .cf-graph button[data-month]')) cash420Decorate(); })
  .observe(document.documentElement,{childList:true,subtree:true});

// ---------------------------------------------------------------- 4.0.20 허가증·원본 통계
// field.js가 이 파일 뒤에 읽히므로 화면 준비가 끝난 뒤 감싼다.
window.addEventListener('DOMContentLoaded',function(){
  const base = PAGES.permits && PAGES.permits.load;
  if (!base) return;
  PAGES.permits.load = async arg => {
    await base(arg);
    try{
      const root=$('#permitDesk'); if(!root || root.querySelector('.p420')) return;
      const data=await api('/api/permits');
      const rows=data.rows||[]; if(!rows.length) return;
      const cnt=k=>{ const m={}; rows.forEach(r=>{ const v=r[k]||'기타'; m[v]=(m[v]||0)+1; }); return Object.entries(m).sort((a,b)=>b[1]-a[1]); };
      const kinds=cnt('kind'), vendors=cnt('vendor');
      const cut=new Date(Date.now()-30*864e5).toISOString().slice(0,10);
      const recent=rows.filter(r=>String(r.date||'')>=cut).length;
      const pal=['#2563a8','#2f9a6b','#d9822b','#8e6cc0','#c24f5d','#2a9d9f','#b5a46f','#6b7a8c'];
      const bars=(list,sel)=>{ const mx=Math.max(1,...list.map(r=>r[1])); return list.slice(0,10).map(([n,v],i)=>`<button type="button" class="p420-r" data-sel="${sel}" data-v="${esc(n)}"><b>${esc(n)}</b><span class="trk"><i style="width:${(v/mx*100).toFixed(1)}%;background:${pal[i%pal.length]}"></i></span><em>${nf(v)}개</em></button>`).join(''); };
      const tile=(l,v,c)=>`<div class="a4-tile" style="--c:${c}"><span>${l}</span><b>${v}</b></div>`;
      const box=document.createElement('div'); box.className='card p420';
      box.innerHTML=`<h2 style="margin:0 0 4px">원문 현황 <small class="note" style="font-weight:400">막대를 누르면 그것만 봅니다</small></h2>
        <div class="a4-tiles">${tile('원문 파일',nf(rows.length)+'개','#24303d')}${tile('업체',nf(vendors.length)+'곳','#2563a8')}${tile('서류 종류',nf(kinds.length)+'가지','#2f9a6b')}${tile('최근 30일 추가',nf(recent)+'개','#d9822b')}</div>
        <div class="p420-c"><div><h3>서류별</h3>${bars(kinds,'kind')}</div><div><h3>업체별</h3>${bars(vendors,'vendor')}</div></div>`;
      root.insertAdjacentElement('afterbegin',box);
      box.querySelectorAll('.p420-r').forEach(b=>b.onclick=()=>{ const s=root.querySelector(`[data-${b.dataset.sel}]`); if(!s) return; s.value=b.dataset.v; s.dispatchEvent(new Event('change')); });
    }catch(x){}
  };
});
