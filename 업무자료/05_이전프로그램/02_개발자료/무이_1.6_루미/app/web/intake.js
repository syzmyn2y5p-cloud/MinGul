// 원재료 입고 (카스 계근 파일 → 입고 원장)
const IN = {state:null, up:null, sheet:null, pre:null, filter:'all', sel:new Set(), tab:'tickets', open:new Set()};
const iapi = api, ipost = post;
function inBusy(t){ $('#inBusy').textContent = t||''; }
const PILL = {new:'good', dup:'dup', hold:'hold', skip:'', unselected:''};
function pill(verdict, label){ return `<span class="pill ${PILL[verdict]||''}">${esc(label)}</span>`; }
function tile(lab, v, u, sub){ return `<div class="tile"><div class="lab">${esc(lab)}</div><div class="v">${esc(v)}<span class="u">${esc(u||'')}</span></div>${sub?`<div class="s">${esc(sub)}</div>`:''}</div>`; }

async function inLoad(){
  IN.state = await api('/api/intake/state');
  inHead(); await inList();
}
function inHead(){
  const st = IN.state, L = st.ledger, s = st.summary; setTopLedger(L);
  $('#inBadge').innerHTML = L.demo ? '<span class="pill demo">연습용 자료</span>' : '<span class="pill live">실제 자료</span>';
  document.querySelectorAll('#inLedger button').forEach(b=>b.classList.toggle('on', b.dataset.v===L.name));
  $('#inReset').classList.toggle('hidden', !L.demo);
  $('#inLedgerNote').textContent = L.demo ? '연습용 전표는 실제 실적과 별도로 집계합니다.' : '실제 자료입니다. 저장한 전표는 지울 수 없으니 미리보기에서 확인한 뒤 저장하세요.';
  $('#inTiles').innerHTML = tile('확정 전표', s.tickets.toLocaleString('ko-KR'), '건') + tile('입고 순중량', s.netKg, 'kg', s.netT+' t' + (s.acceptG!==s.netG ? ' · 감량 후 실중량 '+s.acceptKg+' kg' : '')) +
    tile('보류', s.openHolds.toLocaleString('ko-KR'), '건', '사유 확인 필요') + tile('가져오기', s.batches.toLocaleString('ko-KR'), '회', '기록 행 '+s.loggedRows.toLocaleString('ko-KR')+'개');
  $('#inXlsx').textContent = L.demo ? '엑셀로 받기 (연습용)' : '엑셀로 받기';
}
async function inSetLedger(name){
  if (IN.state && IN.state.ledger.name===name) return;
  showErr('');
  try { IN.state = await ipost('/api/intake/ledger', {name}); inHead(); inClearWork(); await inList(); $('#inDetailCard').classList.add('hidden'); }
  catch(x){ showErr(x.message); }
}
function inClearWork(){
  IN.up = null; IN.pre = null; IN.sel = new Set(); IN.open = new Set();
  $('#inFileInfo').innerHTML = ''; ['inMapCard','inResCard','inDoneCard'].forEach(id=>$('#'+id).classList.add('hidden'));
}
async function inPickFile(f){
  if(!f) return;
  showErr(''); inClearWork(); inBusy('파일을 읽는 중…');
  try {
    IN.up = await iapi('/api/intake/upload?name='+encodeURIComponent(f.name), {method:'PUT', body:f});
    const fi = IN.up.file, kind = {csv:'CSV', xlsx:'엑셀(.xlsx)', xls:'엑셀(.xls)', xlsm:'엑셀(.xlsm)'}[fi.kind] || fi.kind;
    $('#inFileInfo').innerHTML = `<div class="applicant" style="font-size:14px"><b>${esc(fi.name)}</b> <span class="tag">${esc(kind)}</span>${fi.encoding?` <span class="tag">${esc(fi.encoding)}</span>`:''}${fi.delimiter?` <span class="tag">구분: ${esc(fi.delimiter)}</span>`:''}
      <br><span class="note">파일 지문(SHA-256) <span class="mono">${esc(fi.sha256)}</span> · ${fi.size.toLocaleString('ko-KR')} 바이트</span></div>` +
      (IN.up.seenBefore.length ? `<div class="alertbox warn">내용이 똑같은 파일을 이미 가져온 적이 있습니다 (${IN.up.seenBefore.map(b=>esc(b.batchNo+'회차 '+b.at)).join(', ')}). 다시 저장해도 이미 확정된 전표는 중복으로만 기록되고 입고량은 늘지 않습니다.</div>` : '');
    const sel = $('#inSheet');
    sel.innerHTML = IN.up.inspect.sheets.map(sh=>`<option value="${esc(sh.name)}">${esc(sh.name)}${sh.state!=='visible'?' (숨은 시트)':''} · ${sh.rowCount}행${sh.headerFound?'':' · 계근 머리글 없음'}</option>`).join('');
    sel.value = IN.up.inspect.sheet;
    inShowSheet(IN.up.inspect.sheets.find(sh=>sh.name===IN.up.inspect.sheet));
    $('#inMapCard').classList.remove('hidden');
  } catch(x){ showErr(x.message); } finally { inBusy(''); }
}
function inShowSheet(sh){
  IN.sheet = sh; IN.pre = null; $('#inResCard').classList.add('hidden'); $('#inDoneCard').classList.add('hidden');
  $('#inHeaderRow').value = sh.headerRow;
  const notes = [...sh.notes];
  if (!sh.headerFound) notes.push('이 시트에서 계근 머리글(영업일·전표번호·총중량 등)을 찾지 못했습니다. 머리글 행 번호를 고치거나 아래에서 열을 직접 골라 주세요.');
  $('#inMapNotes').innerHTML = notes.map(n=>`<div class="alertbox">${esc(n)}</div>`).join('');
  const REQ = ['site','scale','date','ticket','gross','tare','unit'], MAIN = ['site','scale','date','ticket','plate','trip','gross','tare','deduct','net','unit'];
  const cols = sh.columns.map(c=>`<option value="c${c.index}">${esc(c.letter)} · ${esc(String(c.header).trim()||'(머리글 없음)')}</option>`).join('');
  const one = f => {
    const m = sh.mapping[f.key] || {};
    const fix = IN.state.fixable.includes(f.key);
    const val = ('col' in m) ? 'c'+m.col : m.surrogate ? 'surrogate' : ('fixed' in m) ? 'fixed' : '';
    return `<label class="f ${REQ.includes(f.key)?'req':''}"><span>${esc(f.label)}</span><select data-map="${f.key}">
      <option value="">(없음)</option>${fix?'<option value="fixed">고정값 직접 입력</option>':''}${f.key==='ticket'?'<option value="surrogate">전표번호 열 없음 (영업일+차량+첫 계근시각)</option>':''}${cols}</select>
      ${fix?`<input type="text" data-fixed="${f.key}" value="${esc(m.fixed||'')}" placeholder="${f.key==='unit'?'kg 또는 t':f.key==='date'?'2026-01-12':'고정값'}" class="${val==='fixed'?'':'hidden'}">`:''}</label>`;
  };
  $('#inMapMain').innerHTML = IN.state.fields.filter(f=>MAIN.includes(f.key)).map(one).join('');
  $('#inMapMore').innerHTML = IN.state.fields.filter(f=>!MAIN.includes(f.key)).map(one).join('');
  document.querySelectorAll('#pageIntake [data-map]').forEach(el=>{
    const m = sh.mapping[el.dataset.map] || {};
    el.value = ('col' in m) ? 'c'+m.col : m.surrogate ? 'surrogate' : ('fixed' in m) ? 'fixed' : '';
    el.onchange = ()=>{ const fx = document.querySelector(`#pageIntake [data-fixed="${el.dataset.map}"]`); if (fx) fx.classList.toggle('hidden', el.value!=='fixed'); $('#inResCard').classList.add('hidden'); };
  });
  $('#inRaw').innerHTML = `<table class="raw"><tr><th class="rn">행</th>${sh.columns.map(c=>`<th class="c">${esc(c.letter)}</th>`).join('')}</tr>` +
    sh.head.map(r=>`<tr class="${r.row===sh.headerRow?'hd':''}"><td class="rn">${r.row}</td>${r.cells.map(c=>`<td>${esc(c)}</td>`).join('')}</tr>`).join('') + '</table>' +
    (sh.rowCount > sh.head.length ? `<p class="note">… 전체 ${sh.rowCount}행 중 앞 ${sh.head.length}행</p>` : '');
}
function inSpec(){
  const mapping = {};
  document.querySelectorAll('#pageIntake [data-map]').forEach(el=>{
    const k = el.dataset.map, v = el.value;
    if (v==='fixed') mapping[k] = {fixed: (document.querySelector(`#pageIntake [data-fixed="${k}"]`)||{}).value || ''};
    else if (v==='surrogate') mapping[k] = {surrogate:true};
    else if (v) mapping[k] = {col: Number(v.slice(1))};
  });
  return {upload: IN.up.upload, sheet: IN.sheet.name, headerRow: Number($('#inHeaderRow').value)||1, mapping};
}
async function inReinspect(){
  if (!IN.up) return;
  showErr('');
  try { inShowSheet(await ipost('/api/intake/inspect', {upload:IN.up.upload, sheet:$('#inSheet').value, headerRow:Number($('#inHeaderRow').value)||1})); }
  catch(x){ showErr(x.message); }
}
async function inPreview(){
  showErr(''); inBusy('전표를 판별하는 중…');
  try {
    IN.pre = await ipost('/api/intake/preview', inSpec());
    IN.sel = new Set(IN.pre.rows.filter(r=>r.verdict==='new').map(r=>r.row)); IN.filter = 'all'; IN.open = new Set(); $('#inAcks').innerHTML = '';
    inRenderPre(); $('#inDoneCard').classList.add('hidden');
    $('#inResCard').classList.remove('hidden'); $('#inResCard').scrollIntoView({behavior:'smooth'});
  } catch(x){ showErr(x.message); } finally { inBusy(''); }
}
function inRows(rows, header, opt){
  // 판별 표: 판정·날짜는 가운데, 수량은 오른쪽, 사유는 왼쪽
  const LIMIT = 1000, shown = rows.slice(0, LIMIT), ded = (opt.all||rows).some(r=>r.deductKg!=null), span = (opt.check?13:12) + (ded?2:0);
  const head = `<tr>${opt.check?'<th class="c" style="width:34px"><input type="checkbox" id="inAll" title="정상 전표 모두 선택"></th>':''}<th class="c">원본 행</th><th class="c">판정</th><th>사업장</th><th class="c">계근대</th><th class="c">영업일</th><th>전표번호</th><th>차량</th><th class="n">총중량 kg</th><th class="n">공차 kg</th><th class="n">순중량 kg</th>${ded?'<th class="n">감량 kg</th><th class="n">실중량 kg</th>':''}<th class="c">원 단위</th><th>사유와 대조 위치</th></tr>`;
  const body = shown.map(r=>{
    const k = r.key || [];
    const ref = r.ref ? (r.ref.sameFile ? `같은 파일 ${r.ref.row}행` : `${r.ref.batchNo}회차 ${r.ref.file} ${r.ref.row}행`) : '';
    const why = [r.reason, r.known, ref && (r.verdict==='dup'||r.verdict==='hold') ? '대조: '+ref : ''].filter(Boolean).join(' · ');
    const cls = r.verdict==='hold'?'rowhold':r.verdict==='dup'?'rowdup':r.verdict==='skip'||r.verdict==='unselected'?'rowskip':'';
    let h = `<tr class="${cls}" data-row="${r.row}">${opt.check?`<td class="c">${r.verdict==='new'?`<input type="checkbox" class="inChk" value="${r.row}" ${IN.sel.has(r.row)?'checked':''}>`:''}</td>`:''}
      <td class="c"><button class="btn sub small" data-raw="${r.row}" title="원본 행 보기" style="padding:2px 9px">${r.row}</button></td><td class="c">${pill(r.verdict, r.verdictLabel)}</td>
      <td class="site">${dash(k[0])}</td><td class="c">${dash(k[1])}</td><td class="c nw">${dash(k[2])}</td><td class="nw">${dash(k[3])}</td><td class="nw">${dash(r.plate)}${r.trip?` <span class="note">${esc(r.trip)}회차</span>`:''}</td>
      <td class="n">${dash(r.grossKg)}</td><td class="n">${dash(r.tareKg)}</td><td class="n">${dash(r.netKg)}</td>${ded?`<td class="n">${dash(r.deductKg)}</td><td class="n">${dash(r.acceptKg)}</td>`:''}<td class="c">${dash(r.unit)}</td><td>${esc(why)}</td></tr>`;
    if (IN.open.has(r.row)) h += `<tr><td colspan="${span}" style="background:var(--th)"><div class="scroll"><table class="raw"><tr class="hd">${header.map(x=>`<td>${esc(String(x).trim()||'-')}</td>`).join('')}</tr><tr>${r.cells.map(c=>`<td>${esc(c)}</td>`).join('')}</tr></table></div></td></tr>`;
    return h;
  }).join('');
  return `<table>${head}${body || `<tr><td colspan="${span}" class="c">해당하는 행이 없습니다.</td></tr>`}</table>` + (rows.length>LIMIT?`<p class="note">화면에는 앞 ${LIMIT}행만 보입니다. 저장할 때는 ${rows.length}행을 모두 처리합니다.</p>`:'');
}
function inRenderPre(){
  const p = IN.pre, c = p.counts;
  const selRows = p.rows.filter(r=>r.verdict==='new' && IN.sel.has(r.row));
  $('#inResHead').innerHTML = `<div class="note" style="margin:0 0 8px">${esc(p.file.name)} · ${esc(p.sheet)} · 머리글 ${p.headerRow}행 · ${p.ledger.demo?'<span class="pill demo">연습용 자료</span>':'<span class="pill live">실제 자료</span>'}과 대조</div>
    <div class="tiles">${tile('입력 행', c.rows, '행')}${tile('정상', c.new, '건', '새로 저장할 수 있는 전표')}${tile('중복', c.dup, '건', '이미 확정된 전표와 같음')}${tile('보류', c.hold, '건', '사유 확인 필요')}${tile('제외', c.skip, '건', '합계 행·내용 없는 행')}${tile('정상 순중량', p.totals.newNetKg, 'kg', p.totals.newNetT+' t')}</div>`;
  const F = [['all','전체',c.rows],['new','정상',c.new],['dup','중복',c.dup],['hold','보류',c.hold],['skip','제외',c.skip]];
  $('#inChips').innerHTML = F.map(([k,l,n])=>`<button data-f="${k}" class="${IN.filter===k?'on':''}">${l} ${n}</button>`).join('');
  document.querySelectorAll('#inChips button').forEach(b=>b.onclick=()=>{IN.filter=b.dataset.f; inRenderPre();});
  const rows = p.rows.filter(r=>IN.filter==='all'||r.verdict===IN.filter);
  $('#inResTable').innerHTML = inRows(rows, p.header, {check:true, all:p.rows});
  inBindRows('#inResTable', inRenderPre);
  document.querySelectorAll('#inResTable .inChk').forEach(ch=>ch.onchange=()=>{ const n=Number(ch.value); ch.checked?IN.sel.add(n):IN.sel.delete(n); inRenderPre(); });
  const all = $('#inAll');
  if (all){ const news = p.rows.filter(r=>r.verdict==='new'); all.checked = news.length>0 && news.every(r=>IN.sel.has(r.row)); all.disabled = !news.length;
    all.onchange = ()=>{ news.forEach(r=>all.checked?IN.sel.add(r.row):IN.sel.delete(r.row)); inRenderPre(); }; }
  const prev = new Set([...document.querySelectorAll('#inAcks input:checked')].map(i=>i.value));
  $('#inAcks').innerHTML = p.confirmations.length ? '<h3 class="sub">저장 전에 확인할 열 맞춤</h3>' + p.confirmations.map(a=>`<label class="ackline"><input type="checkbox" value="${esc(a.id)}" ${prev.has(a.id)?'checked':''}><span>${esc(a.text)}${p.ackBefore.includes(a.id)?' <span class="tag">지난번에도 확인함</span>':''}</span></label>`).join('') : '';
  document.querySelectorAll('#inAcks input').forEach(i=>i.onchange=inCommitState);
  inCommitState();
}
function inCommitState(){
  const p = IN.pre; if(!p) return;
  const sel = p.rows.filter(r=>r.verdict==='new' && IN.sel.has(r.row));
  const acks = [...document.querySelectorAll('#inAcks input')];
  const okAck = acks.every(i=>i.checked);
  const btn = $('#inCommitBtn');
  btn.textContent = `선택한 정상 전표 ${sel.length}건 저장`;
  btn.disabled = !okAck || (!sel.length && !p.counts.hold && !p.counts.dup);
  if (!sel.length && (p.counts.hold || p.counts.dup)) btn.textContent = '새 전표 없이 이번 회차 기록만 저장';
  $('#inCommitNote').textContent = !okAck ? '위 확인란에 표시해야 저장할 수 있습니다.' :
    `저장하면 정상 ${sel.length}건만 입고로 반영하고, 보류 ${p.counts.hold}건은 사유와 함께 보류 목록에 남깁니다. 중복 ${p.counts.dup}건은 입고량에 더하지 않습니다.`;
}
function inBindRows(root, redraw){
  document.querySelectorAll(root+' [data-raw]').forEach(b=>b.onclick=e=>{ e.stopPropagation(); const n=Number(b.dataset.raw); IN.open.has(n)?IN.open.delete(n):IN.open.add(n); redraw(); });
}
async function inCommit(){
  const p = IN.pre; if(!p) return;
  showErr(''); inBusy('저장하는 중…'); $('#inCommitBtn').disabled = true;
  try {
    const body = Object.assign(inSpec(), {selected:[...IN.sel], ack:[...document.querySelectorAll('#inAcks input:checked')].map(i=>i.value), commitToken:p.commitToken, ledger:p.ledger.name});
    const r = await ipost('/api/intake/commit', body);
    inShowDone(r);
    IN.state = await api('/api/intake/state'); inHead(); await inList();
    $('#inMapCard').classList.add('hidden'); $('#inResCard').classList.add('hidden'); IN.pre = null;
    $('#inFileInfo').innerHTML += '<div class="note">저장을 마쳤습니다. 다음 파일을 선택할 수 있습니다.</div>';
    $('#inDoneCard').scrollIntoView({behavior:'smooth'});
  } catch(x){ showErr(x.message); $('#inCommitBtn').disabled = false; } finally { inBusy(''); }
}
function inShowDone(r){
  const b = r.batch, s = r.summary;
  IN.done = r; IN.open = new Set();
  const draw = ()=>{
    $('#inDone').innerHTML = `<div class="alertbox"><b>${b.batchNo}회차 저장 완료</b>${r.already?' (같은 저장 요청이 이미 처리되어 처음 결과를 보여 드립니다)':''} · ${esc(b.file)} · ${esc(b.at)}</div>
      <div class="tiles">${tile('입력 행', b.rows, '행')}${tile('반영', b.new, '건', '+'+b.newNetKg+' kg')}${tile('중복', b.dup, '건', '입고량 변화 없음')}${tile('보류', b.hold, '건', '보류 목록에서 확인')}${tile('제외·선택 안 함', b.skip+b.unselected, '건')}${tile('확정 누계', s.tickets, '건', s.netKg+' kg = '+s.netT+' t')}</div>
      <h3 class="sub">이번 회차 전표별 결과</h3><div class="scroll" id="inDoneTable">${inRows(r.rows, r.header, {check:false})}</div>`;
    inBindRows('#inDoneTable', draw);
  };
  draw(); $('#inDoneCard').classList.remove('hidden');
}
async function inList(){
  const tab = IN.tab, q = $('#inQ').value.trim();
  document.querySelectorAll('#inTabs button').forEach(b=>b.classList.toggle('on', b.dataset.v===tab));
  $('#inFilters').classList.toggle('hidden', tab!=='tickets');
  let html = '', note = '';
  if (tab==='tickets'){
    const from = $('#inFrom').value, to = $('#inTo').value, filtered = !!(q || from || to);
    const j = await api('/api/intake/tickets?q='+encodeURIComponent(q)+'&from='+encodeURIComponent(from)+'&to='+encodeURIComponent(to));
    const sumG = j.items.reduce((a,t)=>a+t.netG, 0), kg = g=>(g/1000).toLocaleString('ko-KR',{maximumFractionDigits:3}), tt = g=>(g/1e6).toLocaleString('ko-KR',{minimumFractionDigits:3,maximumFractionDigits:3});
    const ded = j.items.some(t=>t.deductKg!=null), sumA = j.items.reduce((a,t)=>a+t.acceptG, 0);
    html = `<table><tr><th class="c">영업일</th><th>사업장</th><th class="c">계근대</th><th>전표번호</th><th>차량</th><th class="n">총중량 kg</th><th class="n">공차 kg</th><th class="n">순중량 kg</th>${ded?'<th class="n">감량 kg</th><th class="n">실중량 kg</th>':''}<th class="c">원 단위</th><th>납품업체 · 소재지</th><th>원본 위치</th></tr>` +
      (j.items.map(t=>`<tr class="click" data-ticket="${t.id}"><td class="c nw">${esc(t.date)}</td><td class="site">${esc(t.site)}</td><td class="c">${esc(t.scale)}</td><td class="nw">${esc(t.ticketNo)}${t.keyKind==='대체키'?' <span class="tag">대체키</span>':''}</td><td class="nw">${dash(t.plate)}${t.trip?` <span class="note">${esc(t.trip)}회차</span>`:''}</td>
        <td class="n">${esc(t.grossKg)}</td><td class="n">${esc(t.tareKg)}</td><td class="n"><b>${esc(t.netKg)}</b></td>${ded?`<td class="n">${dash(t.deductKg)}</td><td class="n">${esc(t.acceptKg)}</td>`:''}<td class="c">${esc(t.unit)}</td><td>${[t.supplier,t.origin].filter(Boolean).map(esc).join(' · ')||'-'}</td><td class="nw">${t.batchNo}회차 · ${esc(t.file)} · ${t.row}행</td></tr>`).join('') || '<tr><td colspan="13" class="c">확정된 전표가 없습니다.</td></tr>') +
      (j.items.length ? `<tr><td colspan="7" class="n"><b>${filtered?'찾은 전표 ':'합계 '}${j.items.length.toLocaleString('ko-KR')}건</b></td><td class="n"><b>${kg(sumG)}</b></td>${ded?`<td></td><td class="n"><b>${kg(sumA)}</b></td>`:''}<td colspan="3">kg = ${tt(sumG)} t${filtered?` <span class="note">(전체 ${j.summary.tickets}건 ${esc(j.summary.netKg)} kg)</span>`:''}</td></tr>` : '') + '</table>';
    note = '줄을 누르면 원본 파일·행과 이후에 다시 들어온 기록을 볼 수 있습니다. 순중량 = 총중량 − 공차중량' + (ded ? ', 실중량 = 순중량 − 감량. 입고량(재고)은 순중량으로 셉니다.' : '.') + (j.items.length>=2000 ? ' 한 번에 2,000건까지 보입니다. 영업일로 좁혀 주세요.' : '');
  } else if (tab==='holds'){
    const j = await api('/api/intake/holds');
    html = `<table><tr><th class="c">번호</th><th class="c">상태</th><th class="c">영업일</th><th class="c">계근대</th><th>전표번호</th><th>보류 사유</th><th class="n">총중량 kg</th><th class="n">공차 kg</th><th class="n">차이 kg</th><th class="c">들어온 횟수</th><th>처음 들어온 위치</th></tr>` +
      (j.items.map(h=>`<tr class="click ${h.status==='보류'?'rowhold':''}" data-hold="${h.id}"><td class="c">${h.id}</td><td class="c">${h.status==='보류'?'<span class="pill hold">보류</span>':'<span class="pill good">해소</span>'}</td><td class="c nw">${dash(h.date)}</td><td class="c">${dash(h.scale)}</td><td class="nw">${dash(h.ticketNo)}</td><td>${esc(h.reason)}${h.resolvedNote?`<br><span class="note">${esc(h.resolvedNote)}</span>`:''}</td>
        <td class="n">${dash(h.grossKg)}</td><td class="n">${dash(h.tareKg)}</td><td class="n">${dash(h.diffKg)}</td><td class="c">${h.seen}</td><td class="nw">${h.batchNo}회차 · ${esc(h.file)} · ${h.row}행</td></tr>`).join('') || '<tr><td colspan="11" class="c">보류된 행이 없습니다.</td></tr>') + '</table>';
    note = '보류된 행은 입고량에 들어가지 않습니다. 같은 행이 다시 들어오면 새로 만들지 않고 들어온 횟수만 늘립니다. 차이 = 새 값 − 기존 확정값.';
  } else {
    const j = await api('/api/intake/batches');
    html = `<table><tr><th class="c">회차</th><th class="c">저장 시각</th><th>파일</th><th class="n">입력 행</th><th class="n">반영</th><th class="n">중복</th><th class="n">보류</th><th class="n">제외</th><th class="n">반영 순중량 kg</th><th>파일 지문</th></tr>` +
      (j.items.map(b=>`<tr class="click" data-batch="${b.id}"><td class="c">${b.batchNo}</td><td class="c nw">${esc(b.at)}</td><td>${esc(b.file)}${b.sheet&&b.sheet!=='(CSV)'?' · '+esc(b.sheet):''}</td><td class="n">${b.rows}</td><td class="n">${b.new}</td><td class="n">${b.dup}</td><td class="n">${b.hold}</td><td class="n">${b.skip+b.unselected}</td><td class="n">${esc(b.newNetKg)}</td><td class="mono">${esc(b.sha256.slice(0,16))}…</td></tr>`).join('') || '<tr><td colspan="10" class="c">가져온 기록이 없습니다.</td></tr>') + '</table>';
    note = '회차 기록의 행 수는 파일을 넣을 때마다 늘지만, 입고량은 확정 전표에서만 계산합니다.';
  }
  $('#inList').innerHTML = html; $('#inListNote').textContent = note;
  document.querySelectorAll('#inList [data-ticket]').forEach(tr=>tr.onclick=()=>inTicket(tr.dataset.ticket).catch(x=>showErr(x.message)));
  document.querySelectorAll('#inList [data-hold]').forEach(tr=>tr.onclick=()=>inHold(tr.dataset.hold).catch(x=>showErr(x.message)));
  document.querySelectorAll('#inList [data-batch]').forEach(tr=>tr.onclick=()=>inBatch(tr.dataset.batch).catch(x=>showErr(x.message)));
}
function rawBlock(src, title){
  if(!src) return '';
  return `<h3 class="sub">${esc(title)}</h3><dl class="kvw"><dt>원본 위치</dt><dd><b>${src.batchNo}회차 · ${esc(src.file)}${src.sheet&&src.sheet!=='(CSV)'?' · 시트 '+esc(src.sheet):''} · ${src.row}행</b> <span class="note">(${esc(src.at)} 저장)</span></dd>
    <dt>파일 지문</dt><dd class="mono">${esc(src.sha256)}</dd><dt>보관 사본</dt><dd class="mono">${esc(src.stored)}</dd></dl>
    <div class="scroll"><table class="raw"><tr class="hd">${src.header.map(h=>`<td>${esc(String(h).trim()||'-')}</td>`).join('')}</tr><tr>${src.cells.map(c=>`<td>${esc(c)}</td>`).join('')}</tr></table></div>`;
}
function seenTable(list){
  return `<table><tr><th class="c">회차</th><th>파일</th><th class="c">원본 행</th><th class="c">판정</th><th class="n">총중량 kg</th><th class="n">공차 kg</th><th>사유</th></tr>` +
    list.map(x=>`<tr><td class="c">${x.batchNo}</td><td>${esc(x.file)}</td><td class="c">${x.row}</td><td class="c">${pill(x.verdict, x.verdictLabel)}</td><td class="n">${dash(x.grossKg)}</td><td class="n">${dash(x.tareKg)}</td><td>${esc(x.reason)}</td></tr>`).join('') + '</table>';
}
function showDetail(html){ $('#inDetail').innerHTML = html; $('#inDetailCard').classList.remove('hidden'); $('#inDetailCard').scrollIntoView({behavior:'smooth'}); }
async function inTicket(id){
  const d = await api('/api/intake/ticket?id='+encodeURIComponent(id)), t = d.ticket;
  showDetail(`<h2>확정 전표 · ${esc(t.scale)} ${esc(t.ticketNo)} <span class="pill good">${esc(t.status)}</span>${IN.state.ledger.demo?' <span class="pill demo">연습용 자료</span>':''}</h2>
    <div class="tiles">${tile('총중량', t.grossKg, 'kg', '원전표 '+(t.srcGross||'-')+' '+t.unit)}${tile('공차중량', t.tareKg, 'kg', '원전표 '+(t.srcTare||'-')+' '+t.unit)}${tile('순중량', t.netKg, 'kg', '총중량 − 공차중량')}${t.deductKg!=null?tile('감량 후 실중량', t.acceptKg, 'kg', '감량 '+t.deductKg+' kg'):''}</div>
    <dl class="kvw"><dt>사업장 · 계근대</dt><dd>${esc(t.site)} · ${esc(t.scale)}</dd><dt>영업일</dt><dd>${esc(t.date)}</dd><dt>전표번호</dt><dd>${esc(t.ticketNo)}${t.keyKind==='대체키'?' <span class="tag">대체키 (영업일+차량+첫 계근시각)</span>':''}</dd>
      <dt>차량 · 회차</dt><dd>${dash(t.plate)} · ${dash(t.trip)}</dd><dt>계근시각</dt><dd>총중량 ${dash(t.grossAt)} · 공차 ${dash(t.tareAt)}</dd>
      <dt>납품업체</dt><dd>${dash(t.supplier)}</dd><dt>소재지</dt><dd>${dash(t.origin)}</dd><dt>품목</dt><dd>${[t.cat1,t.cat2,t.item].filter(Boolean).map(esc).join(' · ')||'-'}</dd>
      <dt>확정</dt><dd>${esc(t.confirmedAt)} · ${esc(t.confirmedBy)} · ${esc(t.method)}</dd>
      <dt>재고 전기</dt><dd>${d.moves.map(m=>`${esc(m.kind)} +${esc(m.deltaKg)} kg (${esc(d.lot.code)}, ${esc(m.at)})`).join('<br>')||'-'}</dd></dl>
    ${rawBlock(d.source, '처음 확정한 원본 행')}
    <h3 class="sub">이 전표가 들어온 모든 기록 (${d.seen.length}번)</h3>${seenTable(d.seen)}
    ${d.holds.length?`<h3 class="sub">이 전표와 연결된 보류</h3>`+d.holds.map(h=>`<div class="need"><b>보류 ${h.id}번</b> <span class="tag w">${esc(h.status)}</span><br>${esc(h.reason)} <button class="btn sub small" data-goto-hold="${h.id}" style="margin-left:6px">보류 열기</button></div>`).join(''):''}`);
  document.querySelectorAll('[data-goto-hold]').forEach(b=>b.onclick=()=>inHold(b.dataset.gotoHold).catch(x=>showErr(x.message)));
}
async function inHold(id){
  const h = await api('/api/intake/hold?id='+encodeURIComponent(id));
  const first = h.rows[0];
  let cmp = '';
  if (h.existing){
    const t = h.existing.ticket;
    cmp = `<h3 class="sub">기존 확정값과 새로 들어온 값</h3><table><tr><th>구분</th><th class="n">총중량 kg</th><th class="n">공차 kg</th><th class="n">순중량 kg</th><th>원본 위치</th></tr>
      <tr><td>기존 확정 전표 (유지)</td><td class="n">${esc(t.grossKg)}</td><td class="n">${esc(t.tareKg)}</td><td class="n">${esc(t.netKg)}</td><td>${h.existing.source.batchNo}회차 · ${esc(h.existing.source.file)} · ${h.existing.source.row}행</td></tr>
      <tr class="rowhold"><td>새로 들어온 값 (보류)</td><td class="n">${dash(h.grossKg)}</td><td class="n">${dash(h.tareKg)}</td><td class="n">${dash(h.netKg)}</td><td>${first.batchNo}회차 · ${esc(first.file)} · ${first.row}행</td></tr>
      ${h.diffKg!=null?`<tr><td>차이 (새 값 − 기존 값)</td><td></td><td></td><td class="n"><b>${esc(h.diffKg)}</b></td><td></td></tr>`:''}</table>`;
  }
  showDetail(`<h2>보류 ${h.id}번 · ${dash(h.scale)} ${dash(h.ticketNo)} ${h.status==='보류'?'<span class="pill hold">보류</span>':'<span class="pill good">해소</span>'}${IN.state.ledger.demo?' <span class="pill demo">연습용 자료</span>':''}</h2>
    <div class="alertbox warn"><b>보류 사유</b> · ${esc(h.reason)}</div>
    ${h.resolvedNote?`<div class="alertbox">${esc(h.resolvedAt)} · ${esc(h.resolvedNote)}</div>`:''}
    <dl class="kvw"><dt>사업장 · 계근대</dt><dd>${dash(h.site)} · ${dash(h.scale)}</dd><dt>영업일</dt><dd>${dash(h.date)}</dd><dt>전표번호</dt><dd>${dash(h.ticketNo)}</dd>
      <dt>읽은 중량</dt><dd>총중량 ${dash(h.grossKg)} kg · 공차 ${dash(h.tareKg)} kg · 순중량 ${dash(h.netKg)} kg</dd><dt>들어온 횟수</dt><dd>${h.seen}번 (처음 ${esc(h.firstSeen)}, 마지막 ${esc(h.lastSeen)})</dd></dl>
    ${cmp}${rawBlock(first, '보류된 원본 행')}${h.existing?rawBlock(h.existing.source, '기존 확정 전표의 원본 행'):''}
    <h3 class="sub">이 보류에 연결된 모든 행 (${h.rows.length}번)</h3>${seenTable(h.rows)}
    <p class="note">보류를 정정·취소로 처리하는 기능은 승인 담당과 사유 기록 방식이 정해진 뒤 추가합니다. 지금은 보류된 값이 입고량에 들어가지 않고 원래 확정값이 유지됩니다.</p>`);
}
async function inBatch(id){
  const r = await api('/api/intake/batch?id='+encodeURIComponent(id)), b = r.batch;
  IN.open = new Set();
  const draw = ()=>{ showDetailQuiet(`<h2>가져오기 ${b.batchNo}회차 · ${esc(b.file)}</h2>
    <dl class="kvw"><dt>저장</dt><dd>${esc(b.at)} · ${esc(b.actor)}</dd><dt>파일 지문</dt><dd class="mono">${esc(b.sha256)}</dd><dt>읽은 방식</dt><dd>${b.sheet&&b.sheet!=='(CSV)'?'시트 '+esc(b.sheet)+' · ':''}머리글 ${b.headerRow}행${b.encoding?' · '+esc(b.encoding):''}</dd>
      <dt>건수</dt><dd>입력 ${b.rows}행 = 반영 ${b.new} + 중복 ${b.dup} + 보류 ${b.hold} + 제외 ${b.skip} + 선택 안 함 ${b.unselected} · 반영 순중량 ${esc(b.newNetKg)} kg</dd></dl>
    <div class="scroll" id="inBatchTable">${inRows(r.rows, r.header, {check:false})}</div>`); inBindRows('#inBatchTable', draw); };
  draw(); $('#inDetailCard').scrollIntoView({behavior:'smooth'});
}
function showDetailQuiet(html){ $('#inDetail').innerHTML = html; $('#inDetailCard').classList.remove('hidden'); }

document.querySelectorAll('#inLedger button').forEach(b=>b.onclick=()=>inSetLedger(b.dataset.v));
$('#inPick').onclick = ()=>$('#inFile').click();
$('#inFile').onchange = e=>{ inPickFile(e.target.files[0]); e.target.value=''; };
const inDrop = $('#inDrop');
inDrop.ondragover = e=>{e.preventDefault(); inDrop.classList.add('over')};
inDrop.ondragleave = ()=>inDrop.classList.remove('over');
inDrop.ondrop = e=>{ e.preventDefault(); inDrop.classList.remove('over'); inPickFile((e.dataTransfer.files||[])[0]); };
$('#inSheet').onchange = ()=>{ const sh = IN.up.inspect.sheets.find(x=>x.name===$('#inSheet').value); if (sh) inShowSheet(sh); };
$('#inHeaderRow').onchange = inReinspect;
$('#inPreviewBtn').onclick = inPreview;
$('#inCommitBtn').onclick = inCommit;
document.querySelectorAll('#inTabs button').forEach(b=>b.onclick=()=>{ IN.tab=b.dataset.v; $('#inDetailCard').classList.add('hidden'); inList().catch(x=>showErr(x.message)); });
let inQTimer = null;
$('#inQ').oninput = ()=>{ clearTimeout(inQTimer); inQTimer = setTimeout(()=>inList().catch(x=>showErr(x.message)), 250); };
$('#inFrom').onchange = ()=>inList().catch(x=>showErr(x.message)); $('#inTo').onchange = ()=>inList().catch(x=>showErr(x.message));
$('#inReset').onclick = ()=>{
  const c = $('#inResetConfirm');
  c.innerHTML = `연습용 자료를 비울까요? 지금까지 넣은 연습용 전표·보류·가져오기 기록이 모두 빈 상태로 돌아갑니다 (파일은 보관함/_휴지통으로 옮겨 둡니다). 실제 자료는 바뀌지 않습니다. &nbsp; <button class="btn danger small" id="inResetYes">비우기</button> <button class="btn sub small" id="inResetNo">취소</button>`;
  c.classList.remove('hidden');
  $('#inResetNo').onclick = ()=>c.classList.add('hidden');
  $('#inResetYes').onclick = async ()=>{ try { const r = await ipost('/api/intake/demo/reset', {}); IN.state = r.state; c.classList.add('hidden'); inHead(); inClearWork(); $('#inDetailCard').classList.add('hidden'); await inList(); } catch(x){ showErr(x.message); } };
};
page('intake', {el:'pageIntake', title:'원재료 입고', sub:'카스 계근 파일 미리보기 · 정상 전표만 저장 · 중복과 충돌은 사유 표시', icon:'scale', load:inLoad});
