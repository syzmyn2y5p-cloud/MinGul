// 서류 작성 · 보관함 · 현장 통계 · 자료 폴더
let SESSION = null, FILES = [], MODE = 'collect', BUSY = false, LAST = null, RESULT = null;
let OVR = {}, MANUAL = null, MAINRULE = '';          // 화면에서 고친 값(다시 만들 때 계속 적용)

function busy(t){
  $('#busy').textContent = t || '';
  BUSY = !!t;
  $('#analyze').disabled = BUSY || !FILES.length;
  $('#generate').disabled = BUSY || !FILES.length;
  for (const b of $$('#reset,#mode button,#files,#dir')) b.disabled = BUSY;
}
function setStep(n){
  const names = ['업무와 업체', '현장 파일', '자료 확인', '작성 결과'];
  $('#steps').innerHTML = names.map((t,i)=>`<span class="st ${i+1<n?'done':i+1===n?'now':''}"><i>${i+1<n?'✓':i+1}</i>${t}</span>`).join('');
}
async function initForms(){
  $('#receipt').value = today();
  $('#term').innerHTML = META.terms.map(t=>`<option value="${esc(t.id)}">${esc(t.label)}</option>`).join('');
  $('#term').value = META.settings.forms.collectTerm;
  loadLib(false).catch(()=>{});
  $('#vendor').innerHTML = '<option value="auto">파일에서 자동 판단</option>'; $('#aVendor').innerHTML = '<option value="">전체</option>';
  for (const v of META.vendors){
    $('#vendor').insertAdjacentHTML('beforeend', `<option value="${esc(v.id)}">${esc(v.label)}</option>`);
    $('#aVendor').insertAdjacentHTML('beforeend', `<option value="${esc(v.short)}">${esc(v.label)}</option>`);
  }
  $('#aVendor').insertAdjacentHTML('beforeend', `<option value="업체 미지정">업체 미지정</option>`);
  fillApplicants(); fillSamples();
  await newSession();
}
function defaultApplicantLabel(){
  const pref = META.settings.forms[MODE==='collect'?'collectApplicant':'certApplicant'];
  const v = pref && pref!=='auto' && (META.vendors.find(x=>x.id===pref) || (META.forest.id===pref && META.forest));
  return v ? v.label : (MODE==='collect'?'유한회사 전주원목':'포레스트 주식회사');
}
function fillApplicants(){
  if(!META) return;
  const sel = $('#applicant'); const cur = sel.value;
  sel.innerHTML = `<option value="auto">기본값 (${esc(defaultApplicantLabel())})</option>`;
  sel.insertAdjacentHTML('beforeend', `<option value="${esc(META.forest.id)}">${esc(META.forest.label)}</option>`);
  const v = $('#vendor').value;
  const list = [...META.vendors].sort((a,b)=>(b.id===v)-(a.id===v));
  for (const o of list) sel.insertAdjacentHTML('beforeend', `<option value="${esc(o.id)}">${esc(o.label)}${o.registered?'':' (과거 작성본에서 찾기)'}</option>`);
  if ([...sel.options].some(o=>o.value===cur)) sel.value = cur;
}
function fillSamples(){
  const sel = $('#sample'); const cur = sel.value;
  sel.innerHTML = '<option value="">업체 샘플 자동</option>' + META.samples.map(s=>`<option value="${esc(s.id)}">${esc(s.label)}</option>`).join('');
  if ([...sel.options].some(o=>o.value===cur)) sel.value = cur;
}
async function newSession(){
  busy('새 신청을 여는 중…');
  const j = await post('/api/session');
  SESSION = j.session; FILES = []; LAST = null; RESULT = null; OVR = {}; MANUAL = null; MAINRULE = ''; summary();
  $('#fileList').innerHTML=''; $('#previewCard').classList.add('hidden'); $('#resultCard').classList.add('hidden'); $('#editCard').classList.add('hidden');
  busy(''); setStep(1);
}
function setMode(m){
  if (m !== MODE && BUSY) return;
  if (m !== MODE && SESSION) {
    $('#batch').value = '';
    $('#target').value = '';
    $('#sample').value = '';
    busy('새 신청을 여는 중…');
    newSession().catch(x=>showErr(x.message));
  }
  MODE = m;
  $('#drop b').textContent = m === 'collect'
    ? '지자체 공문과 재적·소반 자료를 넣으세요. 폴더와 ZIP도 가능합니다.'
    : '이번 현장의 허가증·계근표·계약서·현장 사진을 넣으세요.';
  $$('.collectOnly').forEach(e=>e.classList.toggle('hidden', m!=='collect'));
  $$('.certOnly').forEach(e=>e.classList.toggle('hidden', m!=='cert'));
  summary();
  $$('#mode button').forEach(b=>b.classList.toggle('on', b.dataset.v===m));
  $('#certRow').style.display = m==='cert' ? '' : 'none';
  fillApplicants();
  $('#previewCard').classList.add('hidden'); $('#resultCard').classList.add('hidden'); $('#editCard').classList.add('hidden');
}
function showFiles(){
  $('#fileList').innerHTML = FILES.length ? `<b>${FILES.length}개 파일</b>: ` + FILES.map(f=>esc(f.name)).join(' · ') : '';
  LAST = null; RESULT = null; OVR = {}; MANUAL = null; MAINRULE = ''; summary();
  $('#previewCard').classList.add('hidden'); $('#resultCard').classList.add('hidden'); $('#editCard').classList.add('hidden');
  setStep(2);
  if (FILES.length && META.settings.forms.autoAnalyze !== false) $('#analyze').click();      // 넣으면 바로 읽어서 확인 화면을 보여 준다
}
async function addFiles(list){
  showErr('');
  if (BUSY) return;
  if (RESULT) {
    $('#target').value = '';
    $('#batch').value = '';
    await newSession();
  }
  const items = [...list].filter(x=>!(x.file||x).name.startsWith('~$'));
  if(!items.length) return;
  busy(`파일 올리는 중… (0/${items.length})`);
  let n = 0;
  for (const it of items){
    const f = it.file || it; const rel = it.rel || f.webkitRelativePath || f.name;
    let reply;
    try { reply = await api(`/api/upload?session=${SESSION}&name=${encodeURIComponent(f.name)}&rel=${encodeURIComponent(rel)}`, {method:'PUT', body:f}); }
    catch (err) {
      busy('');
      showFiles();
      throw err;
    }
    FILES.push(...reply.added); n++;
    busy(`파일 올리는 중… (${n}/${items.length})`);
  }
  busy(''); showFiles();
}
function params(){
  return {session:SESSION, mode:MODE, vendor:$('#vendor').value, applicant:$('#applicant').value,
          batch:$('#batch').value, target:$('#target').value, sample: MODE==='cert' ? $('#sample').value : '',
          receiptDate:$('#receipt').value, collectTerm: MODE==='collect' ? $('#term').value : ''};
}
function renderPreview(p){
  const groups = p.groups.filter(g=>g.files.length).map(g=>`<div class="grp"><h3>${esc(g.label)} (${g.files.length})</h3><ul>`+
    g.files.map(f=>`<li class="${f.inScope?'':'out'}">${esc(f.name)}${f.pages?` <span class="tag">${f.pages}쪽</span>`:''}${f.sheets&&f.sheets.length?` <span class="tag">${f.sheets.length}시트</span>`:''}`+
      ` <span class="tag ${f.inScope?'':'w'}">${esc(f.scope)}</span>${f.error?` <span class="tag w">읽기 오류</span>`:''}</li>`).join('')+'</ul></div>').join('');
  $('#preview').innerHTML = `
    <div>업무 <b>${esc(p.kindLabel)}</b> · 소재지 <b>${esc(p.site||'소재지 선택 필요')}</b> <span class="tag">${esc(p.targetWhy)}</span>${p.batch?` · 차수 <b>${esc(p.batch)}</b>`:''}</div>
    <div>현장 업체 <b>${esc(p.vendorLabel||'미지정')}</b>${p.vendorFound&&p.vendorFound!==p.vendor?' <span class="tag w">파일 판단과 다름</span>':''}${p.mode==='cert'?` · 증명 양식 <b>${esc(p.sample||'선택 필요')}</b>`:''}</div>
    <div class="applicant">최종 신청인: <b>${esc(p.applicantLabel)}</b> <span class="note">(${esc(p.applicantName||'원본 칸 없음')}${p.applicant===p.applicantDefault?', 기본값':', 직접 선택'})</span><br>
      <span class="note">신청인란·${p.mode==='collect'?'위임장 수임인란':'계측증명서 확인란'}에는 이 회사 원본에서 확인한 직인만 원래 자리·크기로 넣습니다.</span></div>
    ${p.notes.map(n=>`<div class="note">※ ${esc(n)}</div>`).join('')}
    <div class="note">이번 건 자료 ${p.inScope}개 / 전체 ${p.fileCount}개 (빨간 글씨는 다른 필지라 제외)</div>${groups}`;
  $('#previewCard').classList.remove('hidden');
  LAST = p; summary();
}
function summary(){
  const p = LAST || {};
  const rows = [['업무', MODE==='collect'?'수집허가 신청':'증명신청'], ['소재지', p.site||'—'], ['현장 업체', p.vendorLabel || ($('#vendor').selectedOptions[0]||{}).text || '—'],
    ['신청인', p.applicantLabel||'—'], ['접수일', $('#receipt').value||'—']];
  if (MODE==='collect') rows.push(['수집기간', ($('#term').selectedOptions[0]||{}).text||'—']);
  rows.push(['파일', FILES.length+'개']);
  $('#summary').innerHTML = rows.map(([k,v])=>`<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('');
}
async function openLocal(id, kind){
  showErr('');
  try { await post('/api/open', {id,kind}); }
  catch(x){ showErr(x.message); }
}
function openButtons(id){
  if(!META || !META.canOpen) return '';
  const a = esc(JSON.stringify(id));
  return `<div class="dl open"><button class="btn" onclick='openLocal(${a},"xlsx")'>작성 엑셀 열기</button>
    <button class="btn" onclick='openLocal(${a},"zip")'>현장 ZIP 열기</button>
    <button class="btn sub" onclick='openLocal(${a},"folder")'>저장 폴더 열기</button>
    <button class="btn sub" onclick='openLocal(${a},"review")'>검토표 열기</button></div>`;
}
function dlButtons(id){
  return openButtons(id) + `<div class="dl"><a class="btn" href="/api/download?id=${encodeURIComponent(id)}&kind=xlsx">엑셀 받기</a>
    <a class="btn" href="/api/download?id=${encodeURIComponent(id)}&kind=zip">ZIP 받기</a>
    <a class="btn sub" href="/api/download?id=${encodeURIComponent(id)}&kind=review">검토표 받기</a></div>`.replace(/class="btn"/g, META&&META.canOpen?'class="btn sub"':'class="btn"');
}
function renderNeeds(r){
  const needs = r.needs||[];
  return (needs.length?`<p><b>근거가 부족해 비운 칸 ${needs.length}곳</b>. 아래 자료를 찾아 넣고 다시 작성하거나, ‘값 고쳐서 다시 만들기’에서 직접 넣으세요.</p>`:'<p class="ok"><b>비운 칸 없음</b></p>')+
    needs.map(n=>`<div class="need"><b>${esc(n.label)}</b> <span class="tag w">${esc(n.status)}</span><br>${esc(n.need)}${n.cells&&n.cells.length?`<br><span class="note">칸: ${esc(n.cells.join(', '))}</span>`:''}</div>`).join('');
}
function sourceBadge(r){
  const s = r.source; if(!s) return '';
  return `<div class="src ${s.kind==='linked'?'linked':'auto'}"><b>${esc(s.label)}</b> · ${esc(s.detail)}</div>`;
}
function statTiles(r){
  const s = r.stats||{}; const t = (lab,v,u,sub)=>`<div class="tile"><div class="lab">${lab}</div><div class="v">${v}<span class="u">${u}</span></div>${sub?`<div class="s">${sub}</div>`:''}</div>`;
  if (r.kind==='collect'){
    if (s.collectTotalT==null && s.fellingAreaM2==null) return '';
    return `<div class="numrow">${t('벌채·수집 면적', nf(s.fellingAreaM2), '㎡')}${t('수집 재적', nf(s.collectVolume,2), '㎥')}${t('수집 중량', nf(s.collectTotalT,2), 't')}${t('침엽수', nf(s.collectConiferT,2), 't', '재적 × 0.85')}${t('활엽수', nf(s.collectBroadleafT,2), 't', '재적 × 1.00')}</div>`;
  }
  if (s.approvedTotalT==null && s.weighTotalT==null) return '';
  return `<div class="numrow">${t('허가(승인) 수량', nf(s.approvedTotalT,2), 't')}${t('계근 합계', nf(s.weighTotalT,3), 't', s.weighCount?nf(s.weighCount)+'건':'')}</div>`;
}
function renderNotes(r){
  const ns = (r.notes||[]).filter(n=>['판독','보정','충돌','확인','검산','직접입력','수종','행수'].includes(n.level));
  if (!ns.length) return '';
  const cls = l => (l==='충돌'||l==='판독') ? 'w' : '';
  return `<details ${ns.some(n=>n.level==='충돌'||n.level==='판독')?'open':''} style="margin:10px 0"><summary style="cursor:pointer"><b>작성하며 판단한 내용 ${ns.length}건</b> <span class="note">(판독·원계산·검산)</span></summary>`+
    ns.map(n=>`<div class="note" style="margin-top:5px"><span class="tag ${cls(n.level)}" style="margin-left:0">${esc(n.level)}</span> ${esc(n.text)}</div>`).join('')+'</details>';
}
function blockBox(r){
  // 이대로 내면 안 되는 문제(수량 미계산·수종 빠짐·재적 큰 차이): 맨 위에 붉게 알린다
  const b = r.blocking||[]; if (!b.length) return '';
  const fix = r.kind==='collect';
  return `<div class="alertbox bad"><b>이대로는 제출할 수 없습니다 (${b.length}건).</b> ${fix?'아래를 고친 뒤 ‘값 고쳐서 다시 만들기’로 다시 만드세요.':'아래 내용을 해결한 뒤 다시 만드세요.'}<ul style="margin:6px 0 0 18px">${b.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>
    ${fix?`<button class="btn sub small" style="margin-top:8px" onclick="document.querySelector('#editCard').scrollIntoView({behavior:'smooth'})">고치러 가기</button>`:''}</div>`;
}
function noQty(r){
  // 수량표를 못 읽은 건(손글씨·흐린 스캔): 0으로 끝내지 않고 직접 넣는 곳을 알려 준다
  const s = r.stats||{};
  if (r.kind!=='collect' || s.collectTotalT || (r.blocking||[]).length) return '';
  return `<div class="alertbox warn"><b>수량표를 자동으로 읽지 못했습니다.</b> 기초자료가 손글씨이거나 흐린 스캔이면 측정값을 읽을 수 없습니다. 아래 5번 ‘값 고쳐서 다시 만들기’의 수량표에 수종·흉고직경·수고·본수를 넣고 다시 만들면 재적과 중량이 계산됩니다. <button class="btn sub small" onclick="document.querySelector('#editCard').scrollIntoView({behavior:'smooth'})">수량표 넣으러 가기</button></div>`;
}
function renderResult(r){
  RESULT = r;
  const v = r.verify||{};
  $('#result').innerHTML = `<div><b style="font-size:1.05rem">${esc(r.xlsxName)}</b></div><div class="note">신청인 <b>${esc(r.applicant)}</b> · 차수 ${esc(r.batch)} · ${esc(r.zipName)}${r.seconds!=null?` · 작성 ${r.seconds}초`:''}</div>
    ${blockBox(r)}${sourceBadge(r)}${noQty(r)}${statTiles(r)}${dlButtons(r.id)}
    <div class="note">보관함: ${esc(r.id)} · ZIP 안 엑셀과 바로 받은 엑셀 ${v.xlsxIdentical?'같음':'다름'} · 첨부원본 ${v.attachCount}/${v.attachExpected}개, 해시 ${v.attachHashesMatch?'일치':'불일치'}</div>
    <div class="note">항목 상태: ${Object.entries(r.counts||{}).map(([k,n])=>esc(k)+' '+n).join(' · ')}</div>${renderNotes(r)}${renderNeeds(r)}`;
  $('#resultCard').classList.remove('hidden');
  renderEdit(r);
  setStep(4);
  $('#resultCard').scrollIntoView({behavior:'smooth'});
}

// ---------------------------------------------------------------- 값 고쳐서 다시 만들기
function compHtml(c, i, e){
  const rows = (c.rows&&c.rows.length ? c.rows : [{species:'',dbh:'',height:'',count:''}]);
  const v = x => x==null ? '' : esc(x);
  return `<div class="compbox" data-comp="${i}">
    <h4>수량표 ${e.comps.length>1||c.label ? '· 소반 '+esc(c.label||String(i+1)) : ''} <span class="note" style="font-weight:400;margin:0">${rows.length}행</span>
      <span style="margin-left:auto">${e.comps.length>1?`<button class="btn ghost small" data-delcomp="${i}">이 소반 빼기</button>`:''}</span></h4>
    <div class="grid">
      <label class="f">임·소반<input type="text" data-c="label" value="${v(c.label)}" placeholder="예: 1-0-1"></label>
      <label class="f">면적(ha)<input type="text" data-c="areaHa" value="${v(c.areaHa)}"></label>
      <label class="f">표준지 면적(㎡)<input type="text" data-c="plotM2" value="${v(c.plotM2)}"></label>
      <label class="f">수리(허가) 재적(㎥)<input type="text" data-c="volume" value="${v(c.volume)}"></label>
      <label class="f">수리(허가) 본수<input type="text" data-c="count" value="${v(c.count)}"></label>
      <label class="f">임령<input type="text" data-c="age" value="${v(c.age)}"></label>
      <label class="f">평균 흉고(㎝)<input type="text" data-c="dbh" value="${v(c.dbh)}"></label>
      <label class="f">평균 수고(m)<input type="text" data-c="height" value="${v(c.height)}"></label>
      <label class="f">벌채종<input type="text" data-c="workType" list="wtList" value="${v(c.workType)}" placeholder="모두베기 / 솎아베기"></label>
      <label class="f" title="솎아베기 소반만: 벌채 뒤에 남는 본수(신고수리증의 잔존본수)">잔존 본수 <span class="note" style="margin:0">(솎아베기만)</span><input type="text" data-c="remainCount" value="${v(c.remainCount)}"></label>
      <label class="f" title="솎아베기 소반만: 벌채 전 소반 전체 재적(기초자료 재적조서의 총재적)">소반 전체 재적(㎥) <span class="note" style="margin:0">(솎아베기만)</span><input type="text" data-c="standVolume" value="${v(c.standVolume)}"></label>
    </div>
    <table class="qty"><thead><tr><th class="c">행</th><th>수종</th><th>흉고직경(㎝)</th><th>수고(m)</th><th>본수(표준지)</th><th></th></tr></thead><tbody>
    ${rows.map((r,k)=>qtyRow(r,k)).join('')}</tbody></table>
    <div class="bar" style="margin:8px 0 0"><button class="btn sub small" data-addrow="${i}">${icon('plus')}행 추가</button>
      <span class="note" style="margin:0">표준지 안에서 센 값을 그대로 넣습니다. 단재적·재적·중량은 양식 수식이 계산합니다. 입력 행이 많으면 수량표가 자동으로 늘어납니다.</span></div></div>`;
}
function qtyRow(r, k){
  const v = x => x==null ? '' : esc(x);
  return `<tr><td class="rn">${k+1}</td><td><input type="text" list="spList" data-r="species" value="${v(r.species)}"></td><td><input type="text" inputmode="decimal" data-r="dbh" value="${v(r.dbh)}"></td>
    <td><input type="text" inputmode="decimal" data-r="height" value="${v(r.height)}"></td><td><input type="text" inputmode="decimal" data-r="count" value="${v(r.count)}"></td><td class="x"><button title="행 지우기" data-delrow>✕</button></td></tr>`;
}
function readComps(){
  return $$('#editCard .compbox').map(box=>{
    const c = {}; box.querySelectorAll('[data-c]').forEach(el=>{ c[el.dataset.c] = el.value.trim(); });
    c.rows = [...box.querySelectorAll('tbody tr')].map(tr=>{ const r = {}; tr.querySelectorAll('[data-r]').forEach(el=>{ r[el.dataset.r] = el.value.trim(); }); return r; })
      .filter(r=>r.species||r.dbh||r.height||r.count);
    return c;
  });
}
function renderEdit(r){
  const e = r.edit, card = $('#editCard');
  if (!e){ card.classList.add('hidden'); return; }
  const tagOf = f => f.status==='직접입력' ? '<span class="tag st" style="background:var(--amber-soft);color:var(--amber)">직접 입력</span>' : (f.status==='미확인'||f.status==='충돌') ? `<span class="tag w st">${esc(f.status)}</span>` : f.need ? '<span class="tag w st">대조 필요</span>' : '';
  $('#edit').innerHTML = `
    ${e.linked?'<div class="alertbox">이 건은 같은 현장의 기존 작성본을 그대로 이어 쓴 결과입니다. 수량표를 고치면 기존 작성본 대신 넣은 값으로 새로 계산합니다.</div>':''}
    <h3 class="sub" style="margin-top:0">서류에 적힌 값</h3>
    <div class="editgrid">${e.fields.map(f=>`<label class="f ${f.key==='site'||f.key==='speciesText'||f.key==='delegatorAddress'?'wide':''}" title="${esc(f.need||'')}"><span>${esc(f.label)}${tagOf(f)}</span>
      ${f.options ? `<select data-ov="${f.key}" data-orig="${esc(f.value)}">${f.value&&!f.options.includes(f.value)?`<option>${esc(f.value)}</option>`:''}${f.value?'':'<option value=""></option>'}${f.options.map(o=>`<option ${o===f.value?'selected':''}>${esc(o)}</option>`).join('')}</select>`
                  : `<input type="text" data-ov="${f.key}" data-orig="${esc(f.value)}" value="${esc(f.value)}">`}
      ${f.choices&&f.choices.length>1 ? `<span class="picks"><span class="note" style="margin:0">원본과 같은 이름:</span>${f.choices.map(c=>`<button type="button" class="btn sub small" data-pick="${f.key}" data-val="${esc(c)}">${esc(c)}</button>`).join('')}</span>` : ''}</label>`).join('')}</div>
    <h3 class="sub">주산물 합산 <span class="note" style="font-weight:400">재선충·산불 피해목만 주산물까지 수집 예정량에 넣습니다</span></h3>
    <div class="editgrid"><label class="f wide"><span>수집 예정량 기준${e.mainRuleUsed?` <span class="note" style="margin:0">(이번에 쓴 기준: ${esc(({none:'부산물만',pine:'재선충',conifer:'침엽수 전부',all:'산불 피해목'})[e.mainRuleUsed]||e.mainRuleUsed)})</span>`:''}</span>
      <select id="mainRule" data-orig="${esc(e.mainRule||'auto')}">
        ${[['auto','자동 (벌채목적·공문 조건으로 판단)'],['none','부산물만 (수확·수종갱신·숲가꾸기 등)'],['pine','재선충: 소나무·잣나무·곰솔(해송)만 주산물 + 부산물'],['all','산불 피해목: 모든 수종 주산물 + 부산물'],['conifer','침엽수 전부 주산물 + 부산물']].map(([k,t])=>`<option value="${k}" ${k===(e.mainRule||'auto')?'selected':''}>${t}</option>`).join('')}
      </select></label></div>
    <h3 class="sub">수량표 (소반별 측정행) <span class="note" style="font-weight:400">손글씨 기초자료처럼 자동으로 못 읽은 표는 여기에 넣습니다. 소반마다 수량표 시트가 따로 만들어지고 집계표에 합쳐집니다</span></h3>
    <div id="comps">${e.comps.map((c,i)=>compHtml(c,i,e)).join('')}</div>
    <datalist id="spList">${(e.species||[]).map(s=>`<option value="${esc(s)}">`).join('')}</datalist>
    <datalist id="wtList"><option value="모두베기"><option value="솎아베기"><option value="골라베기"><option value="모수작업"><option value="수종갱신"></datalist>
    <div class="bar" style="margin-top:14px"><button class="btn" id="regen">${icon('edit')}고친 값으로 다시 만들기</button><button class="btn sub" id="addComp">${icon('plus')}소반 추가</button>
      <button class="btn ghost" id="editReset">자동으로 읽은 값으로 되돌리기</button><span class="busy" id="editBusy"></span></div>
    <p class="note">고친 칸은 검토표에 ‘직접입력’으로 남습니다. 다시 만들면 보관함에 새 건으로 저장되고, 앞서 만든 건은 그대로 있습니다.</p>`;
  let dirty = !!MANUAL;
  const touch = ()=>{ dirty = true; };
  $('#comps').addEventListener('input', touch);
  $$('#edit [data-ov]').forEach(el=>{ const f = ()=>el.closest('label').classList.toggle('changed', el.value.trim()!==el.dataset.orig || !!el.dataset.confirm); el.oninput = f; el.onchange = f; });
  $('#edit').onclick = ev=>{
    const b = ev.target.closest('button'); if(!b) return;
    if (b.dataset.pick!=null){   // 판독이 갈린 이름: 사람이 원본과 대조해 고른 값(같은 값이어도 ‘직접 입력’으로 보낸다)
      ev.preventDefault(); const el = $(`#edit [data-ov="${b.dataset.pick}"]`); el.value = b.dataset.val; el.dataset.confirm = '1';
      el.closest('label').classList.add('changed'); b.parentElement.querySelectorAll('button').forEach(x=>x.classList.toggle('on', x===b)); return; }
    if (b.dataset.addrow!=null){ const tb = b.closest('.compbox').querySelector('tbody');
      tb.insertAdjacentHTML('beforeend', qtyRow({}, tb.rows.length)); tb.lastElementChild.querySelector('input').focus(); touch(); }
    else if (b.dataset.delrow!=null){ const tb = b.closest('tbody'); b.closest('tr').remove(); [...tb.rows].forEach((tr,i)=>tr.cells[0].textContent = i+1); touch(); }
    else if (b.dataset.delcomp!=null){ b.closest('.compbox').remove(); touch(); }
  };
  $('#addComp').onclick = ()=>{ const n = $$('#editCard .compbox').length; $('#comps').insertAdjacentHTML('beforeend', compHtml({label:'', rows:[]}, n, {comps:[0,0], maxRows:e.maxRows})); touch(); };
  $('#editReset').onclick = ()=>{ OVR = {}; MANUAL = null; MAINRULE = ''; regenerate(true); };
  $('#mainRule').onchange = ev=>{ ev.target.closest('label').classList.toggle('changed', ev.target.value!==ev.target.dataset.orig); };
  $('#regen').onclick = ()=>{
    MAINRULE = $('#mainRule').value==='auto' ? '' : $('#mainRule').value;
    $$('#edit [data-ov]').forEach(el=>{ const v = el.value.trim(); if (v && (v!==el.dataset.orig || el.dataset.confirm)) OVR[el.dataset.ov] = v; });
    if (dirty) MANUAL = {comps: readComps()};
    regenerate(false);
  };
  card.classList.toggle('hidden', MODE!=='collect');
}
async function regenerate(){ await runGenerate('고친 값으로 다시 만드는 중'); }

// ---------------------------------------------------------------- 작성 실행(진행 표시)
async function runGenerate(label){
  showErr(''); busy(label||'서류를 작성하는 중…'); $('#generate').disabled = true;
  const box = $('#progress'), t0 = Date.now(); box.classList.remove('hidden');
  const tick = ()=>{ $('#progSec').textContent = ((Date.now()-t0)/1000).toFixed(0)+'초'; };
  $('#progText').textContent = label||'서류를 작성하는 중'; tick();
  const timer = setInterval(async ()=>{ tick(); try { const p = await api('/api/progress?session='+SESSION); if (p.stage) $('#progText').textContent = p.stage; } catch(x){} }, 600);
  box.scrollIntoView({behavior:'smooth', block:'nearest'});
  try {
    const body = Object.assign(params(), {overrides:OVR}); if (MANUAL) body.manual = MANUAL; if (MAINRULE) body.mainRule = MAINRULE;
    const r = await post('/api/generate', body);
    renderPreview(r.preview); renderResult(r);
    toast(`서류를 만들었습니다 (${r.seconds}초). 보관함에 넣었습니다.`);
  } catch(x){ showErr(x.message); }
  finally { clearInterval(timer); box.classList.add('hidden'); busy(''); $('#generate').disabled = false; }
}

// ---------------------------------------------------------------- 보관함
let SEL = new Set();
function selInfo(){
  $('#aDelete').disabled = !SEL.size;
  $('#aSelInfo').textContent = SEL.size ? `${SEL.size}건 선택` : '';
  $$('#arcList tr[data-id]').forEach(tr=>tr.classList.toggle('sel', SEL.has(tr.dataset.id)));
}
async function loadArchive(openId){
  const q = new URLSearchParams({vendor:$('#aVendor').value, site:$('#aSite').value, kind:$('#aKind').value});
  const j = await api('/api/archive?'+q);
  SEL = new Set(); $('#aConfirm').classList.add('hidden');
  $('#arcList').innerHTML = j.items.length ? `<div class="scroll tall"><table><tr><th style="width:34px"><input type="checkbox" id="aAll" title="모두 선택"></th><th>업체</th><th>소재지</th><th>업무</th><th>차수</th><th>신청인</th><th class="n">수량(t)</th><th>작성</th><th></th></tr>`+
    j.items.map(i=>{ const s = i.stats||{}; const t = i.kind==='collect' ? s.collectTotalT : s.approvedTotalT;
      return `<tr data-id="${esc(i.id)}"><td><input type="checkbox" class="aChk" value="${esc(i.id)}"></td><td>${esc(i.vendor)}</td><td>${esc(i.site)}</td><td>${esc(i.kindLabel)}</td><td>${esc(i.batch)}</td><td>${esc(i.applicant)}</td><td class="n">${t!=null?nf(t,2):'-'}</td><td class="nw">${esc(i.savedAt)}</td>
      <td class="act"><button class="btn sub small" data-open="${esc(i.id)}">열기</button></td></tr>`; }).join('')+'</table></div>' : '<div class="empty"><b>보관된 건이 없습니다</b>서류 작성에서 만든 건이 여기에 쌓입니다.</div>';
  $$('[data-open]').forEach(b=>b.onclick=()=>openCase(b.dataset.open));
  $$('.aChk').forEach(c=>c.onchange=()=>{c.checked?SEL.add(c.value):SEL.delete(c.value); selInfo();});
  const all = $('#aAll'); if (all) all.onchange = ()=>{$$('.aChk').forEach(c=>{c.checked=all.checked; all.checked?SEL.add(c.value):SEL.delete(c.value);}); selInfo();};
  selInfo();
  if (typeof openId==='string') openCase(openId).catch(x=>showErr(x.message));
}
function askDelete(){
  if(!SEL.size) return;
  const c = $('#aConfirm');
  c.innerHTML = `선택한 <b>${SEL.size}건</b>을 보관함에서 지울까요? (보관함/_휴지통 폴더로 옮겨 두니 필요하면 되살릴 수 있습니다) &nbsp; <button class="btn danger small" id="aYes">삭제</button> <button class="btn sub small" id="aNo">취소</button>`;
  c.classList.remove('hidden');
  $('#aNo').onclick = ()=>c.classList.add('hidden');
  $('#aYes').onclick = async ()=>{
    try { const r = await post('/api/archive/delete', {ids:[...SEL]});
      $('#arcDetailCard').classList.add('hidden'); await loadArchive(); toast(`${r.deleted.length}건을 휴지통으로 옮겼습니다.`); }
    catch(x){ showErr(x.message); }
  };
}
async function openCase(id){
  const r = await api('/api/case?id='+encodeURIComponent(id));
  $('#arcDetail').innerHTML = `<h2>${esc(r.kindLabel)} · ${esc(r.site)} · ${esc(r.batch)}</h2>
    <div>업체 <b>${esc(r.vendor)}</b> · 신청인 <b>${esc(r.applicant)}</b> · 작성 ${esc(r.savedAt)}</div>${sourceBadge(r)}${statTiles(r)}${dlButtons(r.id)}
    <p><b>첨부원본 ${r.attachments.length}개</b></p><ul>${r.attachments.map(a=>`<li>${esc(a.name)} <span class="note">${esc(a.sha256.slice(0,12))}</span></li>`).join('')}</ul>
    ${r.excluded&&r.excluded.length?`<p class="note">제외한 파일: ${r.excluded.map(x=>esc(x.name)+' ('+esc(x.scope)+')').join(', ')}</p>`:''}
    ${renderNeeds(r)}<p class="note">보관된 건을 열어도 이전 첨부가 새 신청에 자동으로 붙지 않습니다.</p>`;
  $('#arcDetailCard').classList.remove('hidden'); $('#arcDetailCard').scrollIntoView({behavior:'smooth'});
}

// ---------------------------------------------------------------- 현장 통계 · 자료 폴더
let STATS = null;
async function loadStats(){
  STATS = await api('/api/stats');
  const sel = $('#stVendor'), cur = sel.value;
  const names = [...new Set(STATS.rows.map(r=>r.vendor||r.applicant||'업체 미지정'))].sort();
  sel.innerHTML = '<option value="">전체</option>' + names.map(n=>`<option>${esc(n)}</option>`).join('');
  if (names.includes(cur)) sel.value = cur;
  drawStats();
}
function drawStats(){
  if(!STATS) return;
  const vf = $('#stVendor').value, kf = $('#stKind').value, q = $('#stQ').value.replace(/\s/g,'');
  const rs = STATS.rows.filter(r=>(!vf || (r.vendor||r.applicant||'업체 미지정')===vf) && (!kf || r.kind===kf) &&
      (!q || ((r.site||'')+(r.permitNo||'')+(r.holder||'')).replace(/\s/g,'').includes(q)));
  const sum = f => {
    const values = rs.map(r=>r[f]).filter(x=>x!=null && x!=='' && Number.isFinite(Number(x)));
    return values.length ? values.reduce((a,x)=>a+Number(x),0) : null;
  };
  const t = (lab,v,u)=>`<div class="tile"><div class="lab">${lab}</div><div class="v">${v}<span class="u">${u}</span></div></div>`;
  $('#stTot').innerHTML = t('작성·제출본', nf(rs.length), '건') + t('벌채면적', fmt(sum('areaM2'),0), '㎡') + t('수집재적', fmt(sum('volume')), '㎥') + t('수집 신청 중량', fmt(sum('totalT')), 't') +
    t('침엽수', fmt(sum('coniferT')), 't') + t('활엽수', fmt(sum('broadleafT')), 't') + t('계근', fmt(sum('weighT'),3), 't');
  $('#stList').innerHTML = rs.length ? `<table><tr><th>출처</th><th>업무</th><th>차수</th><th>현장</th><th>신청인</th><th>현장 업체</th><th>수임인</th><th>유통/공급처</th><th>수허가자</th><th>허가번호</th><th class="n">면적㎡</th><th class="n">재적㎥</th><th class="n">수집 신청(t)</th><th class="n">증명 허가(t)</th><th class="n">침엽t</th><th class="n">활엽t</th><th>기간</th><th class="n">계근t</th><th>작성일</th></tr>` +
    rs.map(r=>`<tr><td>${esc(r.source)}</td><td>${esc(r.kind)}</td><td>${esc(r.batch||'')}</td><td>${esc(r.site)}</td><td>${esc(r.applicant)}</td><td>${esc(r.vendor)}</td><td>${esc(r.delegate)}</td><td>${esc(r.supplier)}</td><td>${esc(r.holder)}</td><td>${esc(r.permitNo)}</td><td class="n">${fmt(r.areaM2,0)}</td><td class="n">${fmt(r.volume)}</td><td class="n">${fmt(r.totalT)}</td><td class="n">${fmt(r.approvedT)}</td><td class="n">${fmt(r.coniferT)}</td><td class="n">${fmt(r.broadleafT)}</td><td>${esc(r.period)}</td><td class="n">${fmt(r.weighT,3)}</td><td>${esc(r.date)}</td></tr>`).join('') + '</table>'
    : '<div class="empty"><b>아직 통계에 넣을 작성본이 없습니다</b></div>';
}
async function loadLib(refresh, folders){
  const j = refresh ? await post('/api/library/refresh', folders?{folders}:{}) : await api('/api/library');
  const t = (lab,v,u)=>`<div class="tile"><div class="lab">${lab}</div><div class="v">${v}<span class="u">${u}</span></div></div>`;
  $('#libStat').innerHTML = j.busy ? '<div class="alertbox">자료 폴더를 처음 읽는 중입니다. 폴더가 크면 1~2분 걸립니다. 그동안에도 다른 화면은 쓸 수 있습니다.</div>'
    : `<div class="tiles">${t('과거 작성본', nf(j.collect), '건')}${t('원목생산업 등록증', nf(j.register), '건')}${t('읽은 폴더', nf((j.roots||[]).length), '곳')}</div>`;
  $('#libRoots').innerHTML = '읽은 폴더: ' + ((j.roots||[]).map(esc).join('<br>') || '없음') + `<br>마지막 읽은 시각: ${esc(j.built||'-')}`;
  if (!refresh || folders) $('#libFolders').value = (j.folders||[]).join('\n');
  $('#libTop').textContent = j.busy ? '자료 폴더 읽는 중…' : `자료 폴더: 작성본 ${j.collect} · 등록증 ${j.register}`;
  if (j.busy) setTimeout(()=>loadLib(false).catch(()=>{}), 8000);
}

// ---------------------------------------------------------------- 연결
function wireForms(){
  $$('#mode button').forEach(b=>b.onclick=()=>setMode(b.dataset.v));
  $('#vendor').onchange = ()=>{fillApplicants(); $('#previewCard').classList.add('hidden'); summary();};
  $('#pickFiles').onclick = ()=>$('#files').click();
  $('#pickDir').onclick = ()=>$('#dir').click();
  $('#files').onchange = e=>{addFiles(e.target.files).catch(x=>{busy('');showErr(x.message)}); e.target.value='';};
  $('#dir').onchange = e=>{addFiles(e.target.files).catch(x=>{busy('');showErr(x.message)}); e.target.value='';};
  const drop = $('#drop');
  drop.ondragover = e=>{e.preventDefault(); drop.classList.add('over')};
  drop.ondragleave = ()=>drop.classList.remove('over');
  drop.ondrop = async e=>{
    e.preventDefault(); drop.classList.remove('over');
    const out = [];
    async function walk(entry, path){
      if (entry.isFile){ const f = await new Promise((res,rej)=>entry.file(res,rej)); out.push({file:f, rel:path+f.name}); }
      else if (entry.isDirectory){
        const rd = entry.createReader();
        let batch; do { batch = await new Promise((res,rej)=>rd.readEntries(res,rej)); for (const c of batch) await walk(c, path+entry.name+'/'); } while(batch.length);
      }
    }
    const items = [...(e.dataTransfer.items||[])].map(i=>i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean);
    if (items.length){ for (const it of items) await walk(it, ''); } else out.push(...[...e.dataTransfer.files]);
    addFiles(out).catch(x=>{busy('');showErr(x.message)});
  };
  $('#pathAdd').onclick = async ()=>{
    const path = $('#pathIn').value.trim(); if(!path) return;
    if (BUSY) return;
    if (RESULT) {
      $('#target').value = '';
      $('#batch').value = '';
      await newSession();
    }
    showErr(''); busy('폴더의 파일을 넣는 중…');
    try {
      const j = await post('/api/add-folder', {session:SESSION, path});
      for (const f of j.added) FILES.push(f);
      busy(''); $('#pathIn').value=''; showFiles();
    } catch(x){ busy(''); showErr(x.message); }
  };
  $('#analyze').onclick = async ()=>{
    showErr(''); busy('자료를 읽는 중… (PDF 모든 쪽, 엑셀 모든 시트)');
    try { renderPreview(await post('/api/analyze', params())); setStep(3); }
    catch(x){ showErr(x.message); } finally { busy(''); }
  };
  $('#generate').onclick = ()=>{ OVR = {}; MANUAL = null; MAINRULE = ''; runGenerate('서류를 작성하는 중'); };
  $('#reset').onclick = ()=>{ showErr(''); $('#batch').value=''; $('#target').value=''; newSession(); };
  $('#sampleFile').onchange = async e=>{
    const f = e.target.files[0]; if(!f) return;
    showErr(''); busy('양식을 등록하는 중…');
    try { const j = await api(`/api/sample?name=${encodeURIComponent(f.name)}`,{method:'PUT',body:f}); META.samples.push({id:j.id,label:j.label}); fillSamples(); $('#sample').value=j.id; toast('증명 양식을 등록했습니다.'); }
    catch(x){ showErr(x.message); } finally { busy(''); e.target.value=''; }
  };
  $('#stVendor').onchange = drawStats; $('#stKind').onchange = drawStats; $('#stQ').oninput = drawStats;
  $('#aDelete').onclick = askDelete;
  $('#libSave').onclick = async ()=>{ $('#libBusy').textContent='폴더를 읽는 중… (처음엔 1~2분 걸릴 수 있습니다)';
    try { await loadLib(true, $('#libFolders').value.split('\n')); toast('자료 폴더를 다시 읽었습니다.'); } catch(x){ showErr(x.message); } finally { $('#libBusy').textContent=''; } };
  $('#receipt').onchange = summary; $('#term').onchange = summary;
  $('#aSearch').onclick = ()=>loadArchive().catch(x=>showErr(x.message));
  setMode('collect');
}
page('forms', {el:'pageNew', title:'서류 작성', sub:'수집허가 신청서 · 증명 발급신청서', icon:'doc', load:arg=>{ if (arg==='collect'||arg==='cert'){ setMode(arg); } }});
page('archive', {el:'pageArc', title:'보관함', sub:'업체 / 소재지 / 업무 / 차수별 작성 기록', icon:'archive', load:loadArchive});
page('stats', {el:'pageStat', title:'현장 통계', sub:'현장별 톤수·재적·신청업체·유통자', icon:'bars', load:loadStats});
page('library', {el:'pageLib', title:'자료 폴더', sub:'이 PC에서 과거 작성본·등록증·도장 찾기', icon:'folder', load:()=>loadLib(false)});
