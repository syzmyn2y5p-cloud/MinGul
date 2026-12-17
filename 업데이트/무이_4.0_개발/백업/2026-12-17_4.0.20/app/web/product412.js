// 4.0.12 제품 출고 — 카스 출고 계근(P_list, 읽기 전용 사본) + 납품처별 출하·판매대장(공급가). 명의와 상관없이 에코에너지원 실적.
(()=>{
'use strict';
const box = document.getElementById('prod412');
if (!box) return;
const st = document.createElement('style');
st.textContent = `.tile.click,.cas-metric.click{cursor:pointer}.tile.click:hover,.cas-metric.click:hover{outline:2px solid var(--c1,#3a7);outline-offset:-2px}
#prod412 .p4-head{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px}#prod412 .p4-head h2{margin:0 auto 0 0;font-size:1.15rem}
#prod412 .seg{margin:10px 0}#prod412 .scroll{max-height:640px;overflow:auto}#prod412 td.n,#prod412 th.n{text-align:right}`;
document.head.appendChild(st);
const S = {year:String(new Date().getFullYear()), tab:'cust', data:null, month:'', filter:{}, at:0, busy:false};
const t = g=>g?quantityText(g/1e6):'-', won = n=>n?Math.round(n).toLocaleString('ko-KR'):'-', n0 = n=>(n||0).toLocaleString('ko-KR');
const E = v=>esc(String(v??''));
const tileX = (lab,v,u,sub,go)=>`<div class="tile${go?' click':''}"${go?` data-p4go='${E(JSON.stringify(go))}' role="button" tabindex="0" title="눌러서 관련 내용 보기"`:''}><div class="lab">${E(lab)}</div><div class="v">${E(v)}<span class="u">${E(u||'')}</span></div>${sub?`<div class="s">${E(sub)}</div>`:''}</div>`;
const TABS = [['cust','납품처별'],['month','월별 대조'],['daily','일별(발전소·대수)'],['tickets','출고 전표'],['ledger','판매대장'],['checks','확인 필요']];

function shell(){
  box.innerHTML = `<div class="p4-head"><h2>제품 출고 <span class="note" style="font-size:.85rem">카스 출고 계근(1분마다, 잠정) · 판매대장 공급가</span></h2>
    <select id="p4Year" style="width:110px" title="연도"></select><button class="btn sub small" id="p4Reload">새로 읽기</button><button class="btn sub small" id="p4Xlsx">엑셀 받기</button></div>
    <div id="p4Msg"></div><div class="tiles" id="p4Tiles"></div>
    <div class="seg" id="p4Tabs">${TABS.map(([k,l])=>`<button data-v="${k}">${l}</button>`).join('')}</div>
    <div id="p4Body" class="scroll"></div><p class="note" id="p4Note"></p>`;
  box.querySelector('#p4Reload').onclick = ()=>load(true);
  box.querySelector('#p4Xlsx').onclick = e=>window.xlsxGet?.('/api/product412.xlsx?year='+encodeURIComponent(S.year), e.currentTarget, '제품출고.xlsx');
  box.querySelector('#p4Year').onchange = e=>{ S.year = e.target.value; S.filter = {}; load(true); };
  box.querySelector('#p4Tabs').onclick = e=>{ const b = e.target.closest('button'); if (b){ S.tab = b.dataset.v; if (S.tab!=='tickets') S.filter = {}; body(); } };
  box.addEventListener('click', e=>{
    const g = e.target.closest('[data-p4go]'); if (!g) return;
    const o = JSON.parse(g.dataset.p4go); S.tab = o.tab; S.filter = o.filter||{}; if (o.month) S.month = o.month; body();
    box.querySelector('#p4Tabs').scrollIntoView({behavior:'smooth', block:'start'});
  });
  box.addEventListener('keydown', e=>{ const g = e.target.closest('[data-p4go]'); if (g && (e.key==='Enter'||e.key===' ')){ e.preventDefault(); g.click(); } });
}
async function load(force){
  if (S.busy) return; S.busy = true;
  try{
    if (!box.querySelector('#p4Tiles')) shell();
    const d = await api('/api/product412?year='+encodeURIComponent(S.year), {cache:'no-store'});
    S.data = d; S.at = Date.now();
    if (d.missing){ box.querySelector('#p4Msg').innerHTML = '<div class="alertbox warn">카스 계근 DB를 아직 읽지 않았습니다. 원재료 입고 화면이 계근 DB를 읽으면 출고도 같이 나옵니다.</div>'; return; }
    box.querySelector('#p4Msg').innerHTML = '';
    const sel = box.querySelector('#p4Year');
    sel.innerHTML = d.years.map(y=>`<option value="${E(y)}">${E(y)}년</option>`).join(''); sel.value = S.year;
    const k = d.tiles, today = k.todayDate, yday = k.yesterdayDate;
    box.querySelector('#p4Tiles').innerHTML =
      tileX(S.year+'년 출고', t(k.yearT.grams), 't', '대수 '+n0(k.yearT.count)+' · 최근 출고 '+(k.lastTicket||'-'), {tab:'tickets', filter:{from:S.year+'-01-01', to:S.year+'-12-31'}}) +
      tileX('이번 달 출고', t(k.month.grams), 't', '대수 '+n0(k.month.count)+' · '+k.month0.slice(5)+'부터', {tab:'daily', month:today.slice(0,7)}) +
      tileX('오늘 출고', t(k.today.grams), 't', '대수 '+n0(k.today.count)+' · 2차 계근 끝난 차량', {tab:'tickets', filter:{from:today, to:today}}) +
      tileX('전일 출고', t(k.yesterday.grams), 't', '대수 '+n0(k.yesterday.count), {tab:'tickets', filter:{from:yday, to:yday}}) +
      tileX('판매 공급가(판매대장)', won(k.saleAmount), '원', '수량 '+quantityText(k.saleT)+' t · 부가세 제외', {tab:'ledger'}) +
      tileX('판매대장 반영 전', won(k.estimate), '원', '계산서 전 출고량 × 그 납품처 최근 단가(추정)', {tab:'month'}) +
      tileX('확인 필요', n0(k.checks), '건', '미등록 차량·시험 입력·제품 아닌 계근 · 출고 중 '+n0(k.weighing)+'대', {tab:'checks'});
    if (!S.month) S.month = (today.slice(0,4)===S.year ? today : S.year+'-12-31').slice(0,7);
    await body();
  } catch(x){ box.querySelector('#p4Msg').innerHTML = `<div class="alertbox warn">${E(x.message||'제품 출고를 읽지 못했습니다.')}</div>`; }
  finally { S.busy = false; }
}
async function body(){
  const d = S.data; if (!d || d.missing) return;
  box.querySelectorAll('#p4Tabs button').forEach(b=>b.classList.toggle('on', b.dataset.v===S.tab));
  const el = box.querySelector('#p4Body'); let h = '', note = '';
  if (S.tab==='cust'){
    h = `<table><tr><th>납품처</th><th class="n">대수</th><th class="n">계근 출고 t</th><th class="n">판매대장 t</th><th class="n">판매 공급가 원</th><th class="n">평균 판매단가 원/t</th><th class="n">반영 전 추정 원</th><th>명의(공급자)</th><th>하차지</th><th class="c">기간</th></tr>` +
      d.customers.map(r=>`<tr class="click" data-p4go='${E(JSON.stringify({tab:'tickets', filter:{customer:r.customer, from:S.year+'-01-01', to:S.year+'-12-31'}}))}'><td><b>${E(r.customer)}</b>${r.unregistered?` <span class="tag">미등록 ${r.unregistered}대 포함</span>`:''}</td><td class="n">${n0(r.count)}</td><td class="n"><b>${t(r.grams)}</b></td><td class="n">${r.saleT?quantityText(r.saleT):'-'}</td><td class="n">${won(r.amount)}</td><td class="n">${won(r.avgPrice)}</td><td class="n">${won(r.estimate)}</td><td>${r.suppliers.map(E).join(', ')||'-'}</td><td>${r.areas.map(E).join(', ')||'-'}</td><td class="c nw">${E(r.first)} ~ ${E(r.last)}</td></tr>`).join('') +
      `<tr><td><b>합계</b></td><td class="n"><b>${n0(d.tiles.yearT.count)}</b></td><td class="n"><b>${t(d.tiles.yearT.grams)}</b></td><td class="n"><b>${quantityText(d.tiles.saleT)}</b></td><td class="n"><b>${won(d.tiles.saleAmount)}</b></td><td></td><td class="n"><b>${won(d.tiles.estimate)}</b></td><td colspan="3"></td></tr></table>`;
    const cs = d.customers.flatMap(r=>r.contracts.map(c=>({...c, customer:r.customer})));
    if (cs.length) h += `<h3 class="sub">계약·증빙번호별 (판매대장 기준)</h3><table><tr><th>납품처</th><th>계약</th><th>명의</th><th class="n">수량 t</th><th class="n">공급가 원</th><th class="c">달</th></tr>` +
      cs.map(c=>`<tr><td>${E(c.customer)}</td><td><b>${E(c.contract)}</b></td><td>${E(c.supplier)}</td><td class="n">${quantityText(c.tons)}</td><td class="n">${won(c.amount)}</td><td class="c">${c.months.map(m=>E(m.slice(5))+'월').join(' · ')}</td></tr>`).join('') + '</table>';
    note = '출고량은 공장 계근 실중량(카스 출고 표)이고, 명의(포레스트·알디엠·이맥스 등)와 상관없이 모두 에코에너지원 제품 실적으로 셉니다. 판매대장 수량은 발전소 도착·인보이스 기준이라 공장 계근과 조금 다릅니다. 줄을 누르면 그 납품처 출고 전표를 봅니다.';
  } else if (S.tab==='month'){
    h = `<table><tr><th>납품처</th><th class="c">월</th><th class="n">대수</th><th class="n">계근 출고 t</th><th class="n">판매대장 t</th><th class="n">차이 t</th><th class="n">판매 공급가 원</th><th class="n">반영 전 추정 원</th><th>증빙</th></tr>` +
      d.customers.flatMap(r=>r.months.filter(m=>m.grams||m.saleT||m.amount).map(m=>{
        const diff = m.saleT!=null ? m.grams/1e6 - m.saleT : null;
        return `<tr class="click" data-p4go='${E(JSON.stringify({tab:'tickets', filter:{customer:r.customer, from:m.month+'-01', to:m.month+'-31'}}))}'><td>${E(r.customer)}</td><td class="c">${E(m.month)}</td><td class="n">${n0(m.count)}</td><td class="n"><b>${t(m.grams)}</b></td><td class="n">${m.saleT!=null?quantityText(m.saleT):'<span class="tag">판매대장 없음</span>'}</td><td class="n">${diff!=null?quantityText(Math.round(diff*100)/100):'-'}</td><td class="n">${won(m.amount)}</td><td class="n">${m.estimate?won(m.estimate)+' <span class="tag">반영 전</span>':'-'}</td><td>${m.docs.map(E).join(', ')}</td></tr>`;
      })).join('') + '</table>';
    note = '판매대장 월은 납품기간 끝 달입니다. 판매대장이 없는 달은 그 납품처의 마지막 기재단가로 금액을 추정해 "반영 전"으로 둡니다. 줄을 누르면 그 달 출고 전표를 봅니다.';
  } else if (S.tab==='daily'){
    const j = await api('/api/product412/daily?month='+encodeURIComponent(S.month));
    const months = [...Array(12)].map((_,i)=>S.year+'-'+String(i+1).padStart(2,'0'));
    h = `<div class="row" style="gap:6px;margin-bottom:8px">${months.map(m=>`<button class="btn ${m===S.month?'primary':'sub'} small" data-p4go='${E(JSON.stringify({tab:'daily', month:m}))}'>${Number(m.slice(5))}월</button>`).join('')}</div>`;
    const tot = {}; j.customers.forEach(c=>tot[c]={g:0,n:0});
    h += `<table><tr><th class="c">출고일</th>${j.customers.map(c=>`<th class="n">${E(c)} t</th><th class="n">대수</th>`).join('')}<th class="n">합계 t</th><th class="n">대수</th></tr>` +
      j.days.map(r=>{ let g=0,n=0; const cells = j.customers.map(c=>{ const x = r.cells[c]; if (x){ g+=x.grams; n+=x.count; tot[c].g+=x.grams; tot[c].n+=x.count; } return `<td class="n">${x?t(x.grams):''}</td><td class="n">${x?x.count+'대':''}</td>`; }).join('');
        return `<tr class="click" data-p4go='${E(JSON.stringify({tab:'tickets', filter:{from:r.date, to:r.date}}))}'><td class="c nw">${E(r.date)}</td>${cells}<td class="n"><b>${t(g)}</b></td><td class="n"><b>${n}대</b></td></tr>`; }).join('') +
      `<tr><td class="c"><b>${E(S.month)} 계</b></td>${j.customers.map(c=>`<td class="n"><b>${t(tot[c].g)}</b></td><td class="n"><b>${tot[c].n}대</b></td>`).join('')}<td class="n"><b>${t(Object.values(tot).reduce((a,x)=>a+x.g,0))}</b></td><td class="n"><b>${Object.values(tot).reduce((a,x)=>a+x.n,0)}대</b></td></tr></table>`;
    note = '공장에서 2차 계근을 마친 날(출고일) 기준입니다. 발전소 입고일·도착 계량 기준 집계(발전소 입고대수 표)와는 하루 이틀, 몇 톤씩 차이가 날 수 있습니다. 날짜를 누르면 그날 출고 전표를 봅니다.';
  } else if (S.tab==='tickets'){
    const f = S.filter, qs = ['from','to','customer'].filter(k=>f[k]).map(k=>k+'='+encodeURIComponent(f[k])).join('&');
    const j = await api('/api/product412/tickets?'+(qs || 'from='+S.year+'-01-01&to='+S.year+'-12-31'));
    const scope = [f.customer, f.from&&f.to&&f.from!==f.to ? f.from+' ~ '+f.to : f.from].filter(Boolean).join(' · ') || S.year+'년 전체';
    h = `<div class="alertbox" style="margin:0 0 8px">보는 범위: <b>${E(scope)}</b> · ${n0(j.total.count)}대 · ${t(j.total.grams)} t ${Object.keys(f).length?'<button class="btn sub small" data-p4go=\'{"tab":"tickets"}\'>올해 전체로</button>':''}</div>` +
      `<table><tr><th class="c">출고일</th><th>전표</th><th class="c">1차</th><th class="c">2차</th><th>납품처</th><th>하차지</th><th>품목</th><th class="n">공차 kg</th><th class="n">적재 kg</th><th class="n">실중량 kg</th><th>비고</th></tr>` +
      j.items.map(x=>`<tr><td class="c nw">${E(x.date)}</td><td>${E(x.ticketNo)}</td><td class="c">${E(x.inAt.slice(0,5))}</td><td class="c">${E(x.outAt.slice(0,5))}</td><td>${E(x.customer)}</td><td>${E(x.area)}</td><td>${E(x.item)}</td><td class="n">${E(x.emptyKg||'-')}</td><td class="n">${E(x.loadedKg||'-')}</td><td class="n"><b>${E(x.netKg)}</b></td><td>${E(x.customerNote||'')}</td></tr>`).join('') + '</table>';
    note = j.items.length < j.total.count ? '최근 2,000대만 보입니다. 기간을 좁히거나 엑셀 받기를 쓰세요.' : '실중량 = 카스 출고 표 FinalWeight. 차량·기사 열은 읽지 않습니다.';
  } else if (S.tab==='ledger'){
    const L = d.ledger;
    h = (L.used.length ? `<p class="note">읽은 판매대장: ${L.used.map(u=>E(u.folder+' \\ '+u.file)+' ('+E(u.at)+' 저장, '+u.rows+'줄)').join(' · ')}</p>` : `<div class="alertbox warn">판매대장을 찾지 못했습니다. 바탕화면 '1.에코에너지원 자료\\제품 출하판매대장' 폴더에 '판매내역' 시트가 있는 엑셀을 넣어 주세요.</div>`) +
      `<table><tr><th>납품처</th><th>명의(공급자)</th><th class="c">납품기간</th><th class="c">발행일</th><th>계약·증빙번호</th><th>1차 → 2차 유통</th><th class="n">수량 t</th><th class="n">기재단가 원/t</th><th class="n">공급가 원</th><th class="n">부가세 원</th><th class="n">합계 원</th><th>비고</th></tr>` +
      L.rows.map(r=>`<tr class="click" data-p4go='${E(JSON.stringify({tab:'tickets', filter:{customer:r.customer, from:r.month+'-01', to:r.month+'-31'}}))}'><td>${E(r.rawCustomer)}</td><td>${E(r.supplier)}</td><td class="c nw">${E(r.period)}</td><td class="c nw">${E(r.issued)}</td><td>${E(r.doc)}</td><td>${E([r.d1,r.d2].filter(x=>x&&x!=='-').join(' → '))}</td><td class="n">${r.tons!=null?quantityText(r.tons):'<span class="tag">품질 정산</span>'}</td><td class="n">${won(r.price)}</td><td class="n"><b>${won(r.amount)}</b></td><td class="n">${won(r.vat)}</td><td class="n">${won(r.total)}</td><td>${E(r.note)}</td></tr>`).join('') + '</table>';
    note = '판매대장은 가장 최근에 고친 파일 하나만 읽고 원본은 고치지 않습니다. 금액은 공급가(부가세 제외)로 합칩니다.';
  } else if (S.tab==='checks'){
    const j = await api('/api/product412/checks?year='+encodeURIComponent(S.year));
    h = `<table><tr><th class="c">구분</th><th class="c">날짜</th><th>전표</th><th>사유</th><th>카스 납품처</th><th>품목</th><th>하차지</th></tr>` +
      (j.items.slice(0,500).map(x=>`<tr${x.kind==='확인'?' class="rowhold"':''}><td class="c">${E(x.kind)}</td><td class="c nw">${E(x.date)}</td><td>${E(x.ticketNo)}</td><td>${E(x.reason)}</td><td>${E(x.customer)}</td><td>${E(x.item)}</td><td>${E(x.area)}</td></tr>`).join('') || '<tr><td colspan="7" class="c">확인할 출고 전표가 없습니다.</td></tr>') + '</table>';
    note = `'확인'(미등록 차량)은 출고량에 넣고 하차지로 납품처를 정했습니다. '제외'(시험 입력·고철 등)와 '미완료'(2차 계근 없음)는 출고량에 넣지 않습니다. 카스에서 삭제한 ${n0(j.cancelled)}건은 목록에서 뺐습니다.`;
  }
  el.innerHTML = h; box.querySelector('#p4Note').textContent = note;
}
const visible = ()=>typeof CUR!=='undefined' && CUR==='prod' && !document.hidden && !document.getElementById('pageProd').classList.contains('hidden');
setInterval(()=>{ if (visible() && (!S.at || Date.now()-S.at > 60000)) load(); }, 1000);
window.prodLoad412 = load;
})();
