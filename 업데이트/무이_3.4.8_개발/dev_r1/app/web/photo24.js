/* 사진 종류를 직접 고르면 반출 시점도 함께 확정한다. 같은 신청의 같은 파일에만 적용한다. */
const PhotoDesk = (() => {
  let types = {}, stages = {}, files = [], session = '', onChange;
  const labels = {before:'반출 전', after:'반출 후', unknown:'시점 확인'};
  const kinds = {satellite:'위성사진', drone:'드론사진', general:'현장사진'};
  const pairs = {satellite:'before', drone:'after'};
  const validKey = key => /^[a-f0-9]{64}$/.test(key);
  function counts() {
    for (const [kind,id] of [['satellite','photoBeforeCount'],['drone','photoAfterCount']]) {
      const el=document.getElementById(id);
      const n=Object.values(types).filter(k=>k===kind).length;
      if(el) el.textContent=n?'직접 지정 '+n+'장':'';
    }
  }
  function reset() {
    types = {}; stages = {}; files = []; session = ''; onChange = null;
    counts();
  }
  function data(sid = session) {
    return sid===session ? {photoTypes: {...types}, photoStages: {...stages}} : {photoTypes:{}, photoStages:{}};
  }
  function select(key, choice, sid) {
    if(!validKey(key) || !sid) throw Error('사진을 확인하지 못했습니다. 자료 확인에서 사진 구분을 다시 선택하세요.');
    if(session !== sid) reset();
    session = sid;
    delete types[key]; delete stages[key];
    if(Object.hasOwn(pairs,choice)) {
      types[key] = choice;
      stages[key] = pairs[choice];
    } else if(Object.hasOwn(labels,choice)) {
      stages[key] = choice;
    }
    counts();
  }
  function state(f) {
    return {kind:types[f.sha256] || f.photo.type || 'general', stage:stages[f.sha256] || f.photo.stage || 'unknown'};
  }
  function url(f, large = false) {
    return '/api/photo-preview?' + new URLSearchParams({session, id:f.sha256, type:state(f).kind, large:large?'1':'0'});
  }
  function row(f) {
    const key = f.sha256, selected = types[key] || stages[key] || '';
    const auto = (labels[f.photo.stage] || labels.unknown)+' · '+(kinds[f.photo.type] || kinds.general);
    const options = {'':'자동 · '+auto, satellite:'반출 전 위성사진', drone:'반출 후 드론사진',
      before:'반출 전 (시점만 지정)', after:'반출 후 (시점만 지정)', unknown:'시점 확인'};
    const opts = Object.entries(options).map(([k,v]) =>
      '<option value="'+k+'"'+(k===selected?' selected':'')+'>'+esc(v)+'</option>').join('');
    return '<article class="ph-card" data-photo="'+key+'">'+
      '<button class="ph-zoom" type="button" aria-label="'+esc(f.name)+' 크게 보기"><img loading="lazy" src="'+esc(url(f))+'" alt="'+esc(f.name)+'"></button>'+
      '<b title="'+esc(f.relativePath||f.name)+'">'+esc(f.name)+'</b>'+
      '<small>'+esc(selected ? '직접 지정' : f.photo.reason||'자동 분류')+'</small>'+
      '<select aria-label="'+esc(f.name)+' 사진 종류와 반출 시점" data-ph="type">'+opts+'</select></article>';
  }
  function render() {
    const host = document.getElementById('photo-desk');
    if(!host) return;
    const missing = Object.keys(types).filter(key=>!files.some(f=>f.sha256===key)).length;
    host.hidden = !files.length && !missing;
    if(host.hidden) { host.innerHTML=''; return; }
    const groups = Object.keys(labels).map(stage => {
      const found = files.filter(f => state(f).stage === stage);
      if(stage === 'unknown' && !found.length) return '';
      return '<section class="ph-'+stage+'"><h4>'+labels[stage]+' <span>'+found.length+'장</span></h4>'+
        (found.length?'<div class="ph-pics">'+found.map(row).join('')+'</div>':'<p>첨부 없음</p>')+'</section>';
    });
    host.innerHTML='<h3>사진대지 <span>반출 전후 비교</span></h3>'+
      (missing?'<div class="alertbox warn">직접 지정한 사진 '+missing+'장을 확인하지 못했습니다. 첨부 자료의 파일 형식과 읽기 오류를 확인하세요.</div>':'')+
      '<p>사진 아래에서 반출 전 위성사진 또는 반출 후 드론사진을 선택하세요. 사진을 누르면 크게 볼 수 있습니다.</p>'+
      '<div class="ph-columns">'+groups.join('')+'</div>';
    host.onchange = e => {
      if(typeof BUSY!=='undefined' && BUSY) {render(); return;}
      if(e.target.dataset.ph!=='type') return;
      const key = e.target.closest('article').dataset.photo;
      select(key,e.target.value,session);
      render();
      if(onChange) onChange();
      host.querySelector('[data-photo="'+key+'"] [data-ph="type"]')?.focus({preventScroll:true});
    };
    host.onclick = e => {
      const button = e.target.closest('.ph-zoom');
      if(!button) return;
      const f = files.find(item=>item.sha256===button.closest('article').dataset.photo);
      if(!f) return;
      const dialog = document.createElement('dialog');
      dialog.className='ph-dialog';
      dialog.innerHTML='<div><b>'+esc(labels[state(f).stage])+' · '+esc(f.name)+'</b><button class="btn sub small" type="button">닫기</button></div><img alt="'+esc(f.name)+'" src="'+esc(url(f,true))+'">';
      dialog.onclick = ev => {if(ev.target === dialog || ev.target.closest('button')) dialog.close();};
      dialog.onclose = () => dialog.remove();
      document.body.appendChild(dialog); dialog.showModal();
    };
  }
  function show(p, sid, changed) {
    if(session !== sid || p.mode !== 'cert') reset();
    if(p.mode !== 'cert') {render();return;}
    session = sid;
    onChange = changed;
    const unique = new Map();
    for(const g of p.groups) for(const f of g.files)
      if(f.inScope && f.photo && validKey(f.sha256) && !unique.has(f.sha256)) unique.set(f.sha256,f);
    files = [...unique.values()].sort((a,b)=>a.name.localeCompare(b.name,'ko',{numeric:true}));
    render();
  }
  return {reset, data, select, show};
})();
