// 4.0.22 계근 자료 연결 상태: 문제가 있을 때만 화면 위에 알리고, 원재료 입고·제품 출고 화면에는 마지막 기록 시각을 보여 준다.
(function(){
'use strict';
const E = v=>esc(String(v??''));
const css = document.createElement('style');
css.textContent = `#link421{margin:0 0 12px;padding:12px 16px;border-radius:12px;font-size:18px;line-height:1.5;border:1px solid #e6b450;background:#fff6df;color:#5c3d00}
#link421[data-s=down]{border-color:#e08a84;background:#fdeceb;color:#7a1712}#link421.hidden{display:none}
.link421row{display:flex;flex-wrap:wrap;gap:6px 18px;margin:0 0 10px;font-size:18px}.link421row b{font-weight:700}`;
document.head.appendChild(css);
let last = null, busy = false;
const dot = s=>s==='ok'?'정상':s==='down'?'연결 끊김':'기록 없음';
function row(d){
  return d.scales.map(x=>`<span>${E(x.name)} <b>${dot(x.state)}</b> · 마지막 계근 ${E(x.lastAt||'-')}</span>`).join('');
}
function paint(){
  if (!last) return;
  const main = [...document.querySelectorAll('main')].find(m=>!m.classList.contains('hidden'));
  let el = document.querySelector('#link421');
  if (!el){ el = document.createElement('div'); el.id = 'link421'; el.setAttribute('role','status'); }
  if (main && el.parentElement!==main) main.prepend(el);
  el.dataset.s = last.state; el.classList.toggle('hidden', last.state==='ok');
  if (last.state==='down') el.innerHTML = `<b>계근 자료 연결이 끊겼습니다.</b> ${E(last.down.since)}부터 새 전표가 들어오지 않습니다. 메인 컴퓨터가 켜져 있는지 확인하세요. 자동으로 다시 연결합니다.`;
  else if (last.state==='quiet') el.innerHTML = last.scales.filter(x=>x.state==='quiet').map(x=>`<b>${E(x.name)}</b> 계근 기록이 ${Math.floor(x.quietMinutes/60)}시간 넘게 없습니다(마지막 ${E(x.lastAt||'-')}).`).join('<br>')+' 계근을 안 한 것이 맞으면 그대로 두세요.';
  for (const id of ['#inTiles','#p4Tiles']){
    const t = document.querySelector(id); if (!t) continue;
    let r = t.previousElementSibling; if (!r || !r.classList.contains('link421row')){ r = document.createElement('div'); r.className = 'link421row'; t.before(r); }
    const h = row(last); if (r.innerHTML!==h) r.innerHTML = h;
  }
}
async function load(){
  if (busy || document.hidden) return; busy = true;
  try{ const d = await api('/api/link421', {cache:'no-store'}); last = d && d.scales ? d : null; paint(); }
  catch(_){ } finally{ busy = false; }
}
setInterval(load, 60000); setInterval(paint, 3000); setTimeout(load, 4000);
document.addEventListener('visibilitychange', load);
window.link421 = load;
})();
