(()=>{
'use strict';
const q=(s,el=document)=>el.querySelector(s);
if(q('#lumi-open'))return;
const assistant=q('#workAssistant');
const lock=q('#lock');
if(!assistant||!lock)return;
const dialog=document.createElement('dialog');
dialog.id='lumi-dock';dialog.setAttribute('aria-label','통합 업무실');document.body.append(dialog);
let frame=null, seed=null;
const clear=()=>{dialog.close();dialog.replaceChildren();frame=null;seed=null;};
dialog.addEventListener('cancel',ev=>{ev.preventDefault();frame?.contentWindow?.postMessage({type:'close-request'},location.origin)});
new MutationObserver(()=>{if(!lock.classList.contains('hidden'))clear()}).observe(lock,{attributes:true,attributeFilter:['class']});
function launch(data={}){
 if(!lock.classList.contains('hidden')||dialog.open)return;
 seed=data;frame=document.createElement('iframe');frame.title='에코에너지원 통합 업무실';
 frame.src='/team-assets/index.html?host=eco&theme='+(document.documentElement.dataset.theme==='light'?'light':'dark');
 dialog.append(frame);dialog.showModal();
}
window.openLumiWorkspace=launch;
window.addEventListener('message',ev=>{
 if(ev.origin!==location.origin||!frame||ev.source!==frame.contentWindow)return;
 if(ev.data?.type==='team-ready'){ev.source.postMessage({type:'eco-seed',seed},location.origin);seed=null}
 if(ev.data?.type==='team-close')clear();
 if(ev.data?.type==='team-lock'){clear();if(typeof showLock==='function')showLock();}
 if(ev.data?.type==='team-active'&&typeof lastActive==='number')lastActive=Date.now();
});
function button(label,fn,cls='btn sub small team-take'){
 const b=document.createElement('button');b.type='button';b.className=cls;b.textContent=label;b.onclick=ev=>{ev.preventDefault();ev.stopPropagation();fn()};return b;
}
const b=button('통합 업무실',()=>launch(),'desk-find');b.id='lumi-open';b.title='통합 업무실';b.setAttribute('aria-label','통합 업무실');
b.insertAdjacentHTML('afterbegin','<svg aria-hidden="true" class="i" viewBox="0 0 24 24"><path d="M2 7 12 2l10 5-10 5-10-5zM2 12l10 5 10-5M2 17l10 5 10-5"/></svg>');
assistant.after(b);
document.addEventListener('click',ev=>{
 const link=ev.target.closest('#assist-panel [data-act="team"]');
 if(!link)return;
 const panel=link.closest('#assist-panel');
 const request=q('input[type=search]',panel)?.value.trim()||'';
 const notes=q('.aw-editor:not([hidden]) textarea',panel)?.value.trim()||'';
 const summary=q('.aw-summary[data-ready=true]:not([hidden]) .aw-summary-body',panel)?.innerText.trim()||'';
 const preview=Array.from(panel.querySelectorAll('.aw-response h3,.aw-response .aw-criteria,.aw-answer,.aw-metrics > div,.aw-report-text,.aw-cite,.aw-name-line'))
   .filter(el=>el.getClientRects().length).map(el=>el.innerText.trim()).filter(Boolean).join('\n');
 const context=summary||preview;
 const source=[context&&!notes.includes(context)?context:'',notes].filter(Boolean).join('\n');
 const team=link.dataset.team==='true', depth=link.dataset.depth;
 if(link.dataset.formal==='true'){
   launch({team,depth,formal:true,request:'아래 집계의 기준과 주요 내역, 확인할 사항을 정식 업무보고서로 작성해 줘.',source:summary||preview,from:'업무 도우미 요약'});
 }else launch({team,depth,request,source,from:'업무 도우미'});
});
function wire(){
 for(const head of document.querySelectorAll('.report-head')){
  const box=q('.out-buttons',head);
  if(!box||q('.team-take',box))continue;
  box.append(button('정식 업무보고서',()=>{
    const host=head.parentElement;
    const metrics=Array.from(host.querySelectorAll('.report-kpi > div')).map(el=>[q('small',el)?.textContent,q('strong',el)?.textContent].join('  ')).join('\n');
    const source=[q('h2',head)?.textContent,q('small',head)?.textContent,metrics,q('.report-answer',host)?.textContent,q('.report-note',host)?.textContent].filter(Boolean).join('\n');
    launch({formal:true,request:'집계 지표와 기준을 검토하고, 주요 결과와 후속 조치를 정식 업무보고서로 작성해 줘.',source,from:'검색·보고서 집계'});
  }));
 }
}
wire();let pending=false;
new MutationObserver(changes=>{
 if(!pending&&changes.some(c=>Array.from(c.addedNodes).some(x=>x.nodeType===1&&(x.matches('.report-head')||x.querySelector('.report-head'))))){
 pending=true;requestAnimationFrame(()=>{pending=false;wire()})}
}).observe(document.body,{childList:true,subtree:true});
})();
