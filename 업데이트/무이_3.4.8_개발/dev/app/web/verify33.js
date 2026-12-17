/* 3.3. 원장의 근거별 확인 항목과 계약 진행 내역 */
window.verify33=(()=>{
  const btn=(id,label,ic='')=>`<button class="btn sub small" type="button" data-v33="${id}">${ic?icon(ic):''}${esc(label)}</button>`;
  const qty=x=>Number.isFinite(x)?nf(x,2):'—';
  const clean=x=>String(x??'').toLowerCase().replace(/\s/g,'');
  const nav=(key,opts)=>go(key,opts);
  const alertPage=(r)=>{
    const q=(r.title||'').split(' · ').pop();
    if(r.group==='허가 잔량')return nav('alloc',{tab:'permits',q});
    if(['수집신청','증명 신청','증명 기간'].includes(r.group))return nav('browse',{kind:r.group==='수집신청'?'collect':'cert',q,year:''});
    if(r.group.startsWith('계약'))return nav('contracts2',{q:q.split(' ')[0]});
    if(r.group==='품질')return nav('pellet29');
    if(r.group==='계근')return r.source==='입고원장'?nav('intake'):nav('browse',{kind:'inbound'});
    if(r.group==='출하')return nav('prod');
    if(r.group==='수금 예정')return nav('browse',{kind:'cash'});
    return nav('contract');
  };
  const tag=x=>`<span class="v33tag v33${x==='차이'?'diff':x==='의심'?'maybe':'check'}">${esc(x)}</span>`;
  const filters=(d,ct)=>ct?['전체','필요량 계산','진행량 미확인']:['전체',...new Set(d.alerts.map(r=>r.level))];
  function details(r,ct,i) {
    const source=ct?r.source:[r.source,r.ref].filter(Boolean).join(' · ');
    return `<details><summary>근거</summary><span>${esc(source||'원장 확인 필요')}</span></details>`;
  }
  function row(r,ct,i){
    if(!ct)return `<tr><td>${tag(r.level)}</td><td>${esc(r.group)}</td><td class="v33left"><b>${esc(r.title)}</b>${details(r,ct,i)}</td>
      <td class="v33left">${esc(r.reason)}</td><td>${btn('open-'+i,'보기','link')}</td></tr>`;
    const bar=Number.isFinite(r.progress)?`<b>${qty(r.progress)}%</b>
      <span class="v33track"><i style="width:${Math.max(0,Math.min(r.progress,100))}%"></i></span>`:'—';
    return `<tr><td class="v33left"><b>${esc(r.name||r.company)}</b><small>${esc([r.id,r.status].filter(Boolean).join(' · '))}</small>${details(r,ct,i)}</td>
      <td>${esc(r.end||'—')}</td>${[r.qtyT,r.deliveredT,r.remainingT].map(n=>`<td class="n">${qty(n)}</td>`).join('')}
      <td class="n">${bar}</td><td class="n v33daily">${qty(r.dailyT)}</td><td>${btn('open-'+i,'보기','link')}</td></tr>`;
  }
  function draw(el,d,ct,reload,keep){
    const q=s=>el.querySelector(s), list=ct?d.contracts:d.alerts;
    const groups=[...new Set(list.map(r=>ct?r.company:r.group).filter(Boolean))].sort((a,b)=>a.localeCompare(b,'ko'));
    const labels=ct?['계약 · 상태','납품 기한','계약량','진행량','잔여량','이행률','필요량/일','원장']:['구분','업무','대상','확인할 내용','원장'];
    const heading=ct?'계약별 이행률':'원장 확인 항목';
    const choices=filters(d,ct);
    let active=choices.includes(keep.active)?keep.active:'전체';
    const hint=ct?'단위 t · 진행량 기준은 근거에서 확인하세요. 일 필요량은 납품 가능 기간의 남은 달력일 기준입니다.':
      `계근 ${nf(d.metrics.tickets)}행 · 허가 잔량 비교 ${nf(d.metrics.balances)}행 · 성적서 ${d.metrics.quality==null?'판독 대기':nf(d.metrics.quality)+'항목'}`;
    el.innerHTML=`<div class="v33bar"><div><h3>${heading}</h3><small>${esc(d.updated)} 기준 · ${esc(hint)}</small></div>
      <div class="v33actions">${ct?btn('contracts2','계약 서류','files')+btn('contract','기성·수금','contract'):
      btn('alloc','허가 잔량','scale')+btn('pellet29','성적서','flask')}${btn('reload','다시 점검','undo')}</div></div>
      ${d.errors.length?`<div class="v33warn" role="alert">일부 검사 중단 · ${d.errors.map(esc).join(' / ')}</div>`:''}
      <div class="v33filters"><div class="v33picks">${choices.map((t,i)=>btn('pick-'+i,t)).join('')}</div>
      <select aria-label="${ct?'발주처':'업무'} 선택"><option value="">${ct?'전체 발주처':'전체 업무'}</option>
      ${groups.map(x=>`<option value="${esc(x)}">${esc(x)}</option>`).join('')}</select>
      <input type="search" aria-label="${heading} 검색" placeholder="${ct?'업체·계약번호':'업체·현장·원본 파일명'} 검색">
      <span class="v33count" aria-live="polite"></span></div>
      <div class="v33scroll" tabindex="0" role="region" aria-label="${heading} 목록"><table aria-label="${heading}">
      <thead><tr>${labels.map((l,i)=>`<th scope="col" class="${ct&&i>=2&&i<=6?'n':''}">${l}</th>`).join('')}</tr></thead>
      <tbody></tbody></table></div>
      <details class="v33notes"><summary>계산 기준과 확인 범위</summary><ul>${d.notes.map(t=>`<li>${esc(t)}</li>`).join('')}</ul></details>`;
    const input=q('input'), select=q('select');
    input.value=keep.query||'';
    if(groups.includes(keep.group))select.value=keep.group;
    function refresh(){
      const needle=clean(input.value), category=select.value;
      const rows=list.map((r,i)=>[r,i]).filter(([r])=>(!category||category===(ct?r.company:r.group))&&
        (!needle||Object.values(r).some(v=>clean(v).includes(needle))));
      const match=(r,t)=>t==='전체'||(ct?(t==='필요량 계산'?r.dailyT!=null:r.deliveredT==null):r.level===t);
      choices.forEach((t,i)=>{
        const b=q(`[data-v33="pick-${i}"]`);
        b.setAttribute('aria-pressed',String(active===t));
        b.textContent=t+' '+nf(rows.filter(([r])=>match(r,t)).length);
      });
      const visible=rows.filter(([r])=>match(r,active));
      q('.v33count').textContent=nf(visible.length)+'건';
      q('tbody').innerHTML=visible.map(([r,i])=>row(r,ct,i)).join('')||
        `<tr><td colspan="${labels.length}">${d.errors.length?'검사 중단 항목을 확인하세요.':'조건에 맞는 내역이 없습니다.'}</td></tr>`;
      q('.v33scroll').scrollTop=0;
    }
    input.oninput=select.onchange=refresh;
    el.onclick=e=>{
      const action=e.target.closest('button[data-v33]')?.dataset.v33;
      if(!action)return;
      const [k,n]=action.split('-');
      if(k==='pick'){active=choices[+n];refresh();return;}
      if(k==='reload')return reload({active,query:input.value,group:select.value});
      if(k==='open'){
        const r=list[+n];
        if(ct)return r.source.startsWith('운영 원장')?nav('contract'):nav('contracts2',{q:r.id||r.company});
        return alertPage(r);
      }
      nav(k);
    };
    refresh();
  }
  async function render(host,mode='checks',keep={}){
    host=typeof host==='string'?(document.getElementById(host)||document.querySelector(host)):host;
    if(!host)return;
    const el=document.createElement('section');
    el.className='v33 '+(mode==='contracts'?'v33contracts':'v33alerts');
    el.innerHTML='<p role="status">계량 전표와 연결 원장을 비교하고 있습니다.</p>';
    host.replaceChildren(el);
    try{
      const data=await api('/api/hub33');
      if(el.parentNode===host)draw(el,data,mode==='contracts',state=>render(host,mode,state),keep);
    }catch(err){
      if(el.parentNode!==host)return;
      el.innerHTML=`<div class="v33warn" role="alert">${esc(err.message)} ${btn('retry','다시 시도')}</div>`;
      el.querySelector('button').onclick=()=>render(host,mode,keep);
    }
  }
  return {render};
})();
