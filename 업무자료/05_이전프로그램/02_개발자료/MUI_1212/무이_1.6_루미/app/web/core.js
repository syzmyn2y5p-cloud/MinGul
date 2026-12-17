// 에코에너지원 통합관리 · 무이 — 공통: 요청, 알림, 대화상자, 잠금, 화면 이동
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
const dash = v => (v==null || v==='') ? '-' : esc(v);

const ICON = {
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
const T = (g,d=3) => g==null ? '-' : (g/1e6).toLocaleString('ko-KR',{minimumFractionDigits:d,maximumFractionDigits:d});     // g → 톤
const won = v => v==null ? '-' : Number(v).toLocaleString('ko-KR');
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
  const onKey = e=>{ if(e.key==='Escape') ctx.close(); };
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
  document.documentElement.style.setProperty('--fs', (14*UI.fontScale/100)+'px');
  document.body.classList.toggle('compact', !!UI.compact);
  document.dispatchEvent(new Event('themechange'));
}
window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', ()=>applyUi());

// ---------------------------------------------------------------- 잠금
let lastActive = Date.now(), lastTouch = 0, STARTED = false;
function showLock(msg){
  LOCKINFO.unlocked = false;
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
const NAV_GROUPS = [['', ['home']], ['미이용 산림바이오매스', ['forms','archive','stats','library']], ['남원공장', ['intake','alloc','prod','contract']], ['사업계획', ['mgmt']]];
let CUR = null;
function page(key, def){ PAGES[key] = def; }
function buildNav(){
  let h = '';
  for (const [name, keys] of NAV_GROUPS){
    if (name) h += `<div class="sec">${esc(name)}</div>`;
    for (const k of keys){ const p = PAGES[k]; if (p) h += `<button class="nav" data-go="${k}">${icon(p.icon)}<span>${esc(p.title)}</span></button>`; }
  }
  $('#nav').innerHTML = h;
  $('#navFoot').innerHTML = `<button class="nav" data-go="settings">${icon('gear')}<span>설정</span></button><button class="nav" id="navLock">${icon('lock')}<span>화면 잠그기</span></button><div class="info" id="ocrInfo"></div>`;
  $$('aside [data-go]').forEach(b=>b.onclick=()=>go(b.dataset.go));
  $('#navLock').onclick = lockNow;
  fillIcons();
}
function go(key, arg){
  const p = PAGES[key]; if(!p) return;
  CUR = key;
  $$('aside button.nav[data-go]').forEach(b=>b.classList.toggle('on', b.dataset.go===key));
  for (const k in PAGES) $('#'+PAGES[k].el).classList.toggle('hidden', k!==key);
  $('#pageTitle').textContent = p.title; $('#pageSub').textContent = p.sub||'';
  showErr(''); window.scrollTo(0,0); $('#topLedger').innerHTML = '';
  if (p.load) Promise.resolve(p.load(arg)).catch(x=>showErr(x.message));
}
function fillIcons(root){ (root||document).querySelectorAll('[data-icon]').forEach(e=>{ if(!e.querySelector(':scope > svg.i')) e.insertAdjacentHTML('afterbegin', icon(e.dataset.icon)); }); }
function ledgerSeg(L){ return `<div class="seg" style="margin:0"><button data-led="demo" class="${L.demo?'on':''}">연습용 자료</button><button data-led="live" class="${L.demo?'':'on'}">실제 자료</button></div>`; }
function wireLedger(root, reload){
  root.querySelectorAll('[data-led]').forEach(b=>b.onclick = async ()=>{
    if (b.classList.contains('on')) return;
    try { await post('/api/intake/ledger', {name:b.dataset.led}); await reload(); toast(b.dataset.led==='demo' ? '연습용 자료로 바꿨습니다.' : '실제 자료로 바꿨습니다.'); }
    catch(x){ showErr(x.message); }
  });
}
function ledgerPill(L){ return !L ? '' : (L.demo ? '<span class="pill demo">연습용 자료</span>' : '<span class="pill live">실제 자료</span>'); }
function setTopLedger(L){ $('#topLedger').innerHTML = ledgerPill(L); }

let META = null;
async function start(){
  STARTED = true;
  META = await api('/api/meta');
  LOCKINFO = Object.assign(LOCKINFO, META.lock||{}, {unlocked:true});
  applyUi(META.settings.ui);
  $('#ver').textContent = META.version;
  $('#ocrInfo').textContent = (META.ocr ? 'Windows 글자 판독 사용 · 스캔 공문도 읽습니다' : '글자 판독(OCR) 없음 · 스캔본은 확인 필요로 표시');
  setWho(META.settings.profile);
  $('#navLock').classList.toggle('hidden', !LOCKINFO.enabled);
  if (window.initForms) await initForms();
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
    applyUi(b.ui); LOCKINFO = Object.assign(LOCKINFO, b.lock||{});
    $('#lockVer').textContent = b.version;
    if (b.lock && b.lock.enabled && !b.lock.unlocked) return showLock();
    await start();
  } catch(x){ showErr('시작 오류: '+x.message); }
}
