// 에코에너지원 통합관리 · 루미 × 무이 — 공통: 요청, 알림, 대화상자, 잠금, 화면 이동
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
const dash = v => (v==null || v==='') ? '-' : esc(v);

const ICON = {
  menu:'M3 5h18M3 12h18M3 19h18',
  message:'M5 4h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2h-8l-5 3v-3H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zM7 9h10M7 13h6',
  calendar:'M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2zM8 3v4M16 3v4M3 10h18M7 14h3M14 14h3',
  files:'M8 3h8l4 4v11H8zM16 3v5h4M4 7v14h12',
  home:'M3 11l9-7 9 7M5 10v10h14V10M10 20v-6h4v6', doc:'M7 3h8l4 4v14H7zM15 3v4h4M10 12h6M10 16h6', archive:'M3 5h18v4H3zM5 9v11h14V9M10 13h4',
  bars:'M4 20V10M10 20V4M16 20v-8M21 20H3', folder:'M3 6h6l2 2h10v11H3z', scale:'M12 4v16M6 20h12M5 8h14M5 8l-2.5 6a3 3 0 0 0 5 0zM19 8l-2.5 6a3 3 0 0 0 5 0z',
  cert:'M12 3l2.5 2 3.2-.2.9 3 2.6 1.9-1.2 3 1.2 3-2.6 1.9-.9 3-3.2-.2L12 22l-2.5-2-3.2.2-.9-3-2.6-1.9 1.2-3-1.2-3 2.6-1.9.9-3 3.2.2zM9 12l2 2 4-4',
  factory:'M3 20V10l6 4v-4l6 4V6h6v14zM7 17h2M12 17h2M17 17h2', contract:'M9 4h6v3H9zM7 5H5v16h14V5h-2M9 13l2 2 4-4', trend:'M3 17l6-6 4 4 8-8M15 7h6v6',
  gear:'M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3h.1a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8v.1a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z',
  lock:'M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4', plus:'M12 5v14M5 12h14', x:'M6 6l12 12M18 6L6 18', check:'M5 12l5 5 9-10', download:'M12 4v11M7 11l5 5 5-5M5 20h14',
  table:'M3 5h18v14H3zM3 10h18M3 15h18M9 5v14', leaf:'M5 19c0-9 5-14 15-14 0 10-5 15-14 15M5 19c3-5 6-8 11-10', truck:'M3 6h11v10H3zM14 9h4l3 3v4h-7M7 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM17 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4z',
  flask:'M9 3h6M10 3v6l-5 9a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-9V3M7.5 15h9', search:'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM20 20l-4-4', edit:'M4 20h4L19 9l-4-4L4 16zM13 7l4 4',
  info:'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 11v6M12 7.5v.5', link:'M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1',
  user:'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0', screen:'M3 5h18v12H3zM8 21h8M12 17v4', sliders:'M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0M16 4v4M10 10v4M18 16v4',
  alert:'M12 4l9 16H3zM12 10v5M12 17.5v.5', undo:'M9 7L4 12l5 5M4 12h10a6 6 0 0 1 0 12h-2',
};
function icon(name){ return `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="${ICON[name]||ICON.info}"/></svg>`; }

// ---------------------------------------------------------------- 숫자 표기
const nf = (v,d=0) => (v==null||v==='') ? '-' : Number(v).toLocaleString('ko-KR',{minimumFractionDigits:d,maximumFractionDigits:d});
const fmt = (v,d=2) => v==null||v==='' ? '' : Number(v).toLocaleString('ko-KR',{minimumFractionDigits:d,maximumFractionDigits:d});
// 원장·수식을 그대로 계산한 후 화면 끝단에서만 표시 자릿수를 정한다.
const quantityText = (v,detail=false,empty='—') => {
  if(!Number.isFinite(v))return empty;
  const digits=2,unit=0.01;
  if(v!==0&&Math.abs(v)<unit/2)return (v<0?'−':'')+'<'+unit;
  return nf(v,digits);
};
// 단위 기준으로 분류한다. 수량·비율은 두 자리, 건수·원화 총액은 정수, 단가는 소수가 있을 때만 두 자리.
const unitPriceText = v=>Number.isFinite(v)?nf(v,Number.isInteger(v)?0:2):'—';
const ledgerNumberText = (v,heading='')=>{
  if(!Number.isFinite(v)) return '—';
  if(/단가|원\s*\/\s*(?:t|톤|kg)/i.test(heading))return unitPriceText(v);
  if(/억원|비율|%|함수율|수율|열량|품질/.test(heading))return nf(v,2);
  if(/금액|총액|계약액|청구액|물품대|공급가액|\(원[),]|건수|행수|차수|본수|\(건\)/.test(heading))return nf(v);
  if(/수량|물량|재적|면적|계근량|계측량|출하량|입고량|\((?:t|kg|ha|톤)\)|㎥|㎡|kg|m²|m³/i.test(heading))return quantityText(v);
  return nf(v,Number.isInteger(v)?0:2);
};
const T = (g,d=2) => g==null ? '-' : (g/1e6).toLocaleString('ko-KR',{minimumFractionDigits:d,maximumFractionDigits:d});     // g → 톤
const won = v => v==null ? '-' : Number(v).toLocaleString('ko-KR',{maximumFractionDigits:0});
const eok = v => v==null ? '-' : (v/1e8).toLocaleString('ko-KR',{minimumFractionDigits:2,maximumFractionDigits:2});          // 원 → 억원
const today = () => new Date(Date.now()-new Date().getTimezoneOffset()*60000).toISOString().slice(0,10);

// ---------------------------------------------------------------- 요청
let LOCKINFO = {enabled:false, unlocked:true, hint:'', autoLockMin:0};
async function api(path, opt){
  opt = opt || {}; opt.headers = Object.assign({'X-Mui':'1'}, opt.headers||{});
  let r;
  try { r = await fetch(path, opt); } catch(e){ throw new Error('프로그램과 연결이 끊겼습니다. 실행 파일을 다시 켜 주세요.'); }
  const j = await r.json().catch(()=>({error:'응답을 읽지 못했습니다'}));
  if (r.status===401 && j.locked){ showLock(); throw new Error('잠겨 있습니다. 비밀번호를 넣어 주세요.'); }
  if(!r.ok || j.error) throw new Error(j.error || ('오류 '+r.status));
  return j;
}
const post = (path, body) => api(path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body||{})});
function showErr(m){ const e=$('#err'); if(!m){e.classList.add('hidden');return;} e.textContent=m; e.classList.remove('hidden'); window.scrollTo(0,0); }

// ---------------------------------------------------------------- 알림·대화상자
function toast(msg, kind){
  const t = document.createElement('div'); t.className = 'toast '+(kind||'good');
  t.innerHTML = icon(kind==='bad'?'alert':'check'); const s = document.createElement('span'); s.textContent = msg; t.appendChild(s);
  $('#toasts').appendChild(t); setTimeout(()=>t.remove(), kind==='bad'?6500:3200);
}
function modal(o){
  // o: {title, html, wide, buttons:[{label, cls, run(ctx)}], onOpen(ctx)}  → ctx {el, close, msg(text)}
  const bg = document.createElement('div'); bg.className = 'modalbg';
  bg.innerHTML = `<div class="modal ${o.wide?'wide':''}" role="dialog" aria-modal="true"><header><h3></h3><button class="iconbtn x" title="닫기">${icon('x')}</button></header><div class="body"></div><footer><span class="msg"></span></footer></div>`;
  bg.querySelector('h3').textContent = o.title||'';
  bg.querySelector('.body').innerHTML = o.html||'';
  const ctx = {el:bg.querySelector('.modal'), close:()=>{ bg.remove(); document.removeEventListener('keydown', onKey); }, msg:t=>{ bg.querySelector('.msg').textContent = t||''; }};
  const foot = bg.querySelector('footer');
  for (const b of (o.buttons||[{label:'닫기', cls:'sub'}])){
    const el = document.createElement('button'); el.className = 'btn '+(b.cls||''); el.textContent = b.label;
    el.onclick = async ()=>{ if(!b.run) return ctx.close(); el.disabled = true; ctx.msg('');
      try { const keep = await b.run(ctx); if (keep!==false) ctx.close(); } catch(x){ ctx.msg(x.message); } finally { el.disabled = false; } };
    foot.appendChild(el);
  }
  const onKey = e=>{ if(e.key==='Escape' && [...document.querySelectorAll('.modalbg')].at(-1)===bg)ctx.close(); };
  document.addEventListener('keydown', onKey);
  bg.querySelector('.x').onclick = ctx.close;
  bg.addEventListener('mousedown', e=>{ if(e.target===bg) ctx.close(); });
  document.body.appendChild(bg);
  const first = bg.querySelector('.body input, .body select, .body textarea'); if (first) first.focus();
  if (o.onOpen) o.onOpen(ctx);
  return ctx;
}
function confirmBox(text, okLabel, danger){
  return new Promise(res=>{
    let done = false;
    const c = modal({title:'확인', html:`<p style="margin:4px 0;line-height:1.6">${esc(text)}</p>`,
      buttons:[{label:'취소', cls:'sub', run:()=>{done=true; res(false);}}, {label:okLabel||'확인', cls:danger?'danger':'', run:()=>{done=true; res(true);}}]});
    const close = c.close; c.close = ()=>{ close(); if(!done) res(false); };
    c.el.querySelector('.x').onclick = c.close;
  });
}
function askReason(title, text){
  // 취소 사유를 받는다 → 사유 문자열 또는 null
  return new Promise(res=>{
    let done = false;
    const c = modal({title, html:`<p style="margin:0 0 10px;line-height:1.6">${esc(text)}</p><label class="f">사유<input type="text" id="mReason" placeholder="예: 전표를 잘못 골랐음" maxlength="200"></label>`,
      buttons:[{label:'그만두기', cls:'sub', run:()=>{done=true; res(null);}},
               {label:'취소로 기록', cls:'danger', run:x=>{ const v = x.el.querySelector('#mReason').value.trim(); if(!v){ x.msg('사유를 적어 주세요.'); return false; } done=true; res(v); }}]});
    const close = c.close; c.close = ()=>{ close(); if(!done) res(null); };
    c.el.querySelector('.x').onclick = c.close;
  });
}
function formVals(root){
  const o = {};
  root.querySelectorAll('[data-k]').forEach(el=>{ o[el.dataset.k] = el.type==='checkbox' ? el.checked : el.value.trim(); });
  return o;
}

// ---------------------------------------------------------------- 화면(테마)
let UI = {theme:'light', fontScale:100, compact:false, startPage:'home'};
function applyUi(ui){
  UI = Object.assign(UI, ui||{});
  const dark = UI.theme==='dark' || (UI.theme==='auto' && window.matchMedia('(prefers-color-scheme: dark)').matches);
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  document.documentElement.style.setProperty('--fs', (18*UI.fontScale/100)+'px');   // 4.0.18: 기본 글자 15 → 18px
  document.body.classList.toggle('compact', !!UI.compact);
  document.dispatchEvent(new Event('themechange'));
}
window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', ()=>applyUi());

// ---------------------------------------------------------------- 잠금
let lastActive = Date.now(), lastTouch = 0, STARTED = false;
function showLock(msg){
  LOCKINFO.unlocked = false;
  // 잠금 시 열린 대화상자가 잠금 화면 위에 남지 않도록 한다.
  document.querySelectorAll('dialog[open]').forEach(dialog=>dialog.close());
  for(const el of document.querySelectorAll('body > aside,body > .wrap')) el.inert=true;
  $('#lock').classList.remove('hidden');
  $('#lockHint').textContent = LOCKINFO.hint ? '힌트: '+LOCKINFO.hint : '';
  $('#lockMsg').textContent = msg||'';
  const i = $('#lockPw'); i.value = ''; setTimeout(()=>i.focus(), 30);
}
async function tryUnlock(){
  const pw = $('#lockPw').value; if(!pw) return;
  $('#lockBtn').disabled = true; $('#lockMsg').textContent = '';
  try {
    const r = await fetch('/api/auth/unlock', {method:'POST', headers:{'Content-Type':'application/json','X-Mui':'1'}, body:JSON.stringify({password:pw})});
    const j = await r.json().catch(()=>({}));
    if(!r.ok) throw new Error(j.error||'비밀번호가 맞지 않습니다.');
    LOCKINFO = Object.assign(LOCKINFO, j.lock||{}, {unlocked:true}); lastActive = Date.now();
    for(const el of document.querySelectorAll('body > aside,body > .wrap')) el.inert=false;
    $('#lock').classList.add('hidden'); $('#lockPw').value = '';
    if (!STARTED) await start(); else go(CUR||'home');
  } catch(x){ $('#lockMsg').textContent = x.message; $('#lockPw').select(); }
  finally { $('#lockBtn').disabled = false; }
}
async function lockNow(){
  if (!LOCKINFO.enabled) return toast('설정 → 잠금에서 비밀번호를 먼저 정해 주세요.', 'bad');
  try { await post('/api/auth/lock'); } catch(x){}
  $$('.modalbg').forEach(m=>m.remove());
  showLock();
}
['mousemove','keydown','mousedown','wheel','touchstart'].forEach(ev=>document.addEventListener(ev, ()=>{ lastActive = Date.now(); }, {passive:true}));
setInterval(()=>{
  fetch('/api/ping').catch(()=>{});                       // 창이 열려 있다는 신호 (창을 닫으면 프로그램도 끝남)
  if (!LOCKINFO.enabled || !LOCKINFO.unlocked) return;
  const idle = Date.now() - lastActive;
  if (idle > LOCKINFO.autoLockMin*60000) return lockNow();
  if (idle < 60000 && Date.now() - lastTouch > 55000){ lastTouch = Date.now(); post('/api/auth/touch').catch(()=>{}); }
}, 20000);

// ---------------------------------------------------------------- 화면 이동
const PAGES = {};      // key → {el, title, sub, icon, group, load}

const NAV_GROUPS = [
  ['', ['home','automation','reports','agenda','hub33']],
  ['미이용 산림바이오매스', ['collect','cert','alloc','permits','archive','stats']],
  ['계약·정산', ['contracts2','contract','cashplan','bids332','awards332']],
  ['공장·환경', ['intake','purchase','prod','pellet29','environment','daily']],
  ['사업 경영', ['mgmt','presentation','eco']],
  ['자료 관리', ['contacts','browse','sources','library']]
];
const NAV_ITEMS = {
  collect:{page:'forms', title:'수집허가 신청', icon:'doc', terms:'수집신고 소반 재적'},
  cert:{page:'forms', title:'증명서 신청', icon:'cert', terms:'인증서 발급 계측'},
  alloc:{title:'증명 잔량', icon:'scale', terms:'미이용 증명잔량 인증서 허가량 잔여량 입고 배정 전표'},
  permits:{title:'허가증·원본', icon:'files', terms:'허가증 발급 증명서 신고수리 원본 다운로드'},
  archive:{title:'작성 보관함', terms:'과거 작성본'},
  agenda:{icon:'calendar'},
  cashplan:{title:'회사 수금계획',icon:'trend',terms:'수금 예측 월별 계획 예상 인센티브 페널티 단가'},
  bids332:{title:'발전사 입찰',icon:'contract',terms:'공고 남부 남동 입찰 목재펠릿 구매 수량'},
  awards332:{title:'발전사 낙찰',icon:'contract',terms:'낙찰자 순위 낙찰 단가 개찰 수량 한전 아이건설넷 결과 확인'},
  contracts2:{icon:'bars', terms:'계약통계 계약그래프 계약현황 계약별서류 원계약 당초 기성 준공 납품'},
  stats:{terms:'통계 그래프 신청현황 업체별 월별 연도별 계근량 재적'},
  contract:{title:'계약·기성·수금', terms:'청구 납품 정산'},
  prod:{terms:'출하 생산'},
  pellet29:{title:'펠릿 성적서 비교',icon:'flask',terms:'펠렛 대덕분석 인터텍 한국SGS 한국에스지에스 에스지에스 SGS 성분검사 사후검사 품질 규격 발열량 중금속 월별 비교'},
  purchase:{title:'거래처 정산',icon:'bars',terms:'구매현황 계산서 세금계산서 면세 과세 부가세 매입 거래처별 월별 품목별 단가 금액 총지급 원재료 정산 그래프'},
  intake:{terms:'계근 입차 카스 원료재고 잔량 마감 실시간 입고 전주원목 거래처'},
  environment:{terms:'인허가 측정 폐기물'},
  library:{title:'서식·등록증', terms:'도장 양식 샘플'},
  reports:{terms:'파일 다운로드 엑셀 PDF'},
  contacts:{title:'회사 연락망', icon:'user', terms:'연락망 연락처 전화 휴대폰 직원 임직원 부서 직책'}
};
let CUR = null;
function page(key, def){ PAGES[key] = def; }

function menuItem(id) {
  const item = NAV_ITEMS[id] || {};
  const target = item.page || id;
  const def = PAGES[target];
  if (!def) return '';
  const mode = target==='forms' ? ' data-form="'+id+'"' : '';
  return '<button type="button" class="nav" data-go="'+target+'"'+mode+' data-item="'+id+'">'+
    icon(item.icon||def.icon)+'<span>'+esc(item.title||def.title)+'</span></button>';
}

function buildNav(){
  const nav = $('#nav');
  nav.innerHTML = '<label class="menu-filter">'+icon('search')+
    '<input type="search" id="menuQuery" placeholder="메뉴 찾기" aria-label="메뉴 찾기"></label>'+
    NAV_GROUPS.map(([name,keys])=>{
      const id = 'group-'+keys[0];
      const header = name ? '<button type="button" class="sec" aria-controls="'+id+'" aria-expanded="true">'+esc(name)+'</button>' : '';
      return header+'<div class="navlinks" id="'+id+'">'+keys.map(menuItem).join('')+'</div>';
    }).join('')+'<p id="menuEmpty" class="hidden" role="status">일치하는 메뉴가 없습니다.</p>';
  const groups = $$('#nav .navlinks');
  const input = $('#menuQuery');
  const menu = $('#menuButton');
  const normalize = value=>value.toLowerCase().replace(/[\s·]/g,'');
  function filter(){
    const term = normalize(input.value);
    let any = false;
    for(const group of groups){
      const header = group.previousElementSibling.matches('.sec') ? group.previousElementSibling : null;
      let matches = false;
      for(const button of group.children){
        const meta = NAV_ITEMS[button.dataset.item];
        const label = (header?.textContent||'')+button.textContent+(meta?.terms||'');
        const found = normalize(label).includes(term);
        button.classList.toggle('hidden',!found);
        if(found) matches = true;
      }
      if(matches) any = true;
      const collapsed = !term && group.dataset.folded==='1';
      if(header){
        header.classList.toggle('hidden', !matches);
        header.setAttribute('aria-expanded',String(!collapsed));
        header.disabled = !!term;
      }
      group.classList.toggle('hidden',!matches || collapsed);
    }
    $('#menuEmpty').classList.toggle('hidden',any);
  }
  $$('#nav .sec').forEach(btn=>{
    const group = btn.nextElementSibling;
    const key = 'fold-'+group.id;
    try { group.dataset.folded = localStorage.getItem(key)||'0'; } catch {}
    btn.onclick=()=>{
      group.dataset.folded = group.dataset.folded==='1'?'0':'1';
      try { localStorage.setItem(key,group.dataset.folded); } catch {}
      filter();
    };
  });
  filter();
  input.oninput = filter;
  input.onkeydown = e=>{
    if(e.isComposing) return;
    if(e.key==='Escape'){
      e.preventDefault();
      input.value='';
      filter();
    }
    if(e.key==='Enter' && input.value.trim()){
      const found=nav.querySelectorAll('.navlinks:not(.hidden) .nav:not(.hidden)');
      if(found.length===1)found[0].click();
      else found[0]?.focus();
    }
  };
  menu.onclick=()=>{
    const open = menu.getAttribute('aria-expanded')!=='true';
    menu.setAttribute('aria-expanded',String(open));
    if(open)input.focus({preventScroll:true});
  };
  $('#navFoot').innerHTML = '<button class="nav" data-go="settings" aria-label="설정" title="설정">'+icon('gear')+'<span>설정</span></button>'+
    '<button class="nav" id="navLock" aria-label="화면 잠그기" title="화면 잠그기">'+icon('lock')+'</button><div class="info" id="ocrInfo"></div>';
  $$('aside [data-go]').forEach(b=>b.onclick=()=>{
    const key = b.dataset.go;
    // 같은 업무로 돌아오면 작성 중인 첨부와 입력값을 유지한다.
    const form = b.dataset.form;
    go(key,form && form!==MODE ? form : undefined);
  });
  $('#navLock').onclick = lockNow;
  // 서류 작성 화면 안에서도 수집허가와 증명서 사이를 전환할 수 있다.
  const modeChanged = new MutationObserver(()=>{
    if(CUR==='forms') markPage('forms');
  });
  modeChanged.observe($('#mode'),{subtree:true,attributes:true,attributeFilter:['class']});
  fillIcons();
}

function markPage(key){
  const form = key==='forms' ? MODE : null;
  const item = form || key;
  const navButton = document.querySelector('#nav [data-item="'+item+'"]');
  const group = navButton?.closest('.navlinks');
  if(group?.classList.contains('hidden'))group.previousElementSibling.click();
  $$('aside button.nav[data-go]').forEach(button=>{
    const current = button.dataset.go===key && (!form || button.dataset.form===form);
    button.classList.toggle('on',current);
    if(current)button.setAttribute('aria-current','page');
    else button.removeAttribute('aria-current');
  });
  $('.wrap').dataset.item = item;
  $('#pageTitle').textContent = NAV_ITEMS[item]?.title || PAGES[key].title;
  $('#pageSub').textContent = form ? '' : PAGES[key].sub || '';
  navButton?.scrollIntoView({block:'nearest',inline:'nearest'});
}

function go(key, arg){
  const p = PAGES[key]; if(!p) return;
  CUR = key;
  const input = $('#menuQuery');
  if(input.value){ input.value=''; input.oninput(); }
  $('#menuButton').setAttribute('aria-expanded','false');
  markPage(key);
  for (const k in PAGES) $('#'+PAGES[k].el).classList.toggle('hidden', k!==key);
  showErr(''); window.scrollTo(0,0); $('#topLedger').innerHTML = '';
  if (p.load) Promise.resolve(p.load(arg)).catch(x=>showErr(x.message));
}
function fillIcons(root){ (root||document).querySelectorAll('[data-icon]').forEach(e=>{ if(!e.querySelector(':scope > svg.i')) e.insertAdjacentHTML('afterbegin', icon(e.dataset.icon)); }); }
function ledgerSeg(){ return ''; }
function wireLedger(){}
function ledgerPill(L){ return L && !L.demo ? '<span class="pill live">실제 자료</span>' : ''; }
// 허가 잔량은 허가·발급 문서가 연결된 건에 한한다. 전표 배정 잔량과 합치지 않는다.
function permitBalanceCard(balance){
  const b = balance || {};
  const n = Number.isFinite(b.matchedCount) ? b.matchedCount : null;
  const amount = n!==0 && Number.isFinite(b.remainingG) ?
      quantityText(b.remainingG/1e6) : '-';
  const date = String(b.asOf || '').slice(0,10);
  const line = (n==null ? '원본 연결 확인' : '확인된 허가 '+nf(n)+'건') + (date?' · 최근 발급 '+date:'');
  return {amount,line};
}
function setTopLedger(L){ $('#topLedger').innerHTML = ledgerPill(L); }

let META = null;
async function start(){
  STARTED = true;
  META = await api('/api/meta');
  LOCKINFO = Object.assign(LOCKINFO, META.lock||{}, {unlocked:true});
  applyUi(META.settings.ui);
  $('#ver').textContent = META.version;
  $('#ocrInfo').textContent = META.ocr ? '' : '스캔 문서 인식 꺼짐';
  setWho(META.settings.profile);
  $('#navLock').classList.toggle('hidden', !LOCKINFO.enabled);
  try { if (window.initForms && !window.formInitFailed) await initForms(); }
  catch(e){ window.formInitFailed=true; console.error('서류 준비 실패',e); }
  if(window.formInitFailed)toast('서류 화면을 준비하지 못했습니다. 통합관리를 다시 열어 주세요.','bad');
  go(PAGES[UI.startPage] ? UI.startPage : 'home');
}
function setWho(p){
  const name = (p&&p.name) || '사용자';
  $('#who').innerHTML = `<span class="av">${esc(name.slice(0,1))}</span><span>${esc(name)}</span>`;
}
async function boot(){
  buildNav();
  $('#lockBtn').onclick = tryUnlock;
  $('#lockPw').addEventListener('keydown', e=>{ if(e.key==='Enter') tryUnlock(); });
  $('#topLock').onclick = lockNow; $('#who').onclick = ()=>go('settings');
  try {
    const b = await (await fetch('/api/boot')).json();
    if (b.version && b.version.trim() !== $('#ver').textContent.trim()) {
      const banner = document.createElement('div');
      banner.className = 'err';
      banner.setAttribute('role','alert');
      banner.textContent = '이 창은 '+b.version+'입니다. 작업을 저장하고 창을 닫은 뒤 통합관리 바로가기로 최신 버전을 열어 주세요.';
      $('#err').before(banner);
    }
    applyUi(b.ui); LOCKINFO = Object.assign(LOCKINFO, b.lock||{});
    $('#lockVer').textContent = b.version;
    if (b.lock && b.lock.enabled && !b.lock.unlocked) return showLock();
    await start();
  } catch(x){ showErr('시작 오류: '+x.message); }
}
