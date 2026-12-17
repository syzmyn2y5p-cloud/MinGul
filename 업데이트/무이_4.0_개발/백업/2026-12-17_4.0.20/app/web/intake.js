// 원재료 입고 (카스 계근 파일 → 입고 원장)
const IN = {state:null, up:null, sheet:null, pre:null, filter:'all', sel:new Set(), tab:'cats', open:new Set(), exact:{}};
const iapi = api, ipost = post;
function inBusy(t){ $('#inBusy').textContent = t||''; }
const PILL = {new:'good', dup:'dup', hold:'hold', skip:'', unselected:''};
function pill(verdict, label){ return `<span class="pill ${PILL[verdict]||''}">${esc(label)}</span>`; }
function tile(lab, v, u, sub, go){ return `<div class="tile${go?' click':''}"${go?` data-go="${esc(go)}" role="button" tabindex="0" title="눌러서 관련 내용 보기"`:''}><div class="lab">${esc(lab)}</div><div class="v">${esc(v)}<span class="u">${esc(u||'')}</span></div>${sub?`<div class="s">${esc(sub)}</div>`:''}</div>`; }

async function inLoad(arg){
  if (arg && typeof arg === 'object' && arg.tab) IN.tab = arg.tab;   // 4.0.14: 홈 자동화 현황에서 바로 그 탭으로
  window.casLoad331?.();
  IN.state = await api('/api/intake/state');
  if (IN.state.ledger?.demo) throw new Error('실제 입고 원장을 불러올 수 없습니다. 프로그램을 다시 열어 주세요.');
  inHead(); await inList();
}
function inHead(){
  const st = IN.state, L = st.ledger, s = st.summary; setTopLedger(L);
  $('#inLedgerNote').textContent = '저장한 전표는 지울 수 없습니다. 미리보기에서 수량을 확인하세요.';
  $('#inTiles').innerHTML = tile('확정 전표', s.tickets.toLocaleString('ko-KR'), '건') + tile('입고 순중량', Number.isFinite(s.netG)?quantityText(s.netG/1000):s.netKg, 'kg', (Number.isFinite(s.netG)?quantityText(s.netG/1e6):s.netT)+' t' + (s.acceptG!==s.netG ? ' · 감량 후 실중량 '+(Number.isFinite(s.acceptG)?quantityText(s.acceptG/1000):s.acceptKg)+' kg' : '')) +
    tile('보류', s.openHolds.toLocaleString('ko-KR'), '건', '사유 확인 필요') + tile('가져오기', s.batches.toLocaleString('ko-KR'), '회', '기록 행 '+s.loggedRows.toLocaleString('ko-KR')+'개');
  $('#inXlsx').textContent = '엑셀 받기';
  const d = st.db;
  if (d){   // 4.0.8: 카스 계근 DB에서 1분마다 읽은 전표로 채운다(파일을 넣지 않아도 됨)
    const price = '단가는 원재료팀 엑셀(구매현황·마감자료·입고계획)과 단가표 탭에서 붙입니다(카스 DB에는 단가 열 없음).';
    $('#inLedgerNote').textContent = '카스 계근 DB에서 1분마다 자동으로 읽습니다(읽기 전용, 카스 일보와 대조 전이라 잠정). '+(d.status&&d.status.state?'상태: '+d.status.state+' · ':'')+price;
    inYears(d.years||[]);
    $('#inTiles').innerHTML = tile('원재료 입고 전표', d.tickets.toLocaleString('ko-KR'), '건', '카스 계근 · '+(d.first||'-')+' ~ '+(d.last||'-'), 'tickets') +
      tile('입고 실중량', quantityText(d.acceptG/1e6), 't', '순중량 '+quantityText(d.netG/1e6)+' t · 감량 뺀 값 · 연도·월별 보기', 'years') +
      tile('보류(확인 필요)', (d.holds + s.openHolds).toLocaleString('ko-KR'), '건', '계근 중 '+(d.holdsWeighing||0).toLocaleString('ko-KR')+'건 · 1년 지난 미정리 '+(d.holdsOld||0).toLocaleString('ko-KR')+'건은 따로 · 입고량에 안 넣음', 'holds') +
      tile('자동 읽기', d.reads.toLocaleString('ko-KR'), '회', '마지막 '+(d.lastAt||'-')+' · 출고 전표 '+d.outRows.toLocaleString('ko-KR')+'건', 'batches') +
      (d.acceptG ? tile('매입 금액(공급가)', Math.round(d.amount||0).toLocaleString('ko-KR'), '원', '단가 있는 중량 '+(d.pricedG/d.acceptG*100).toFixed(1)+'% · 확정 '+(d.sureG/d.acceptG*100).toFixed(1)+'%'+(d.avgPrice?' · 평균 '+d.avgPrice.toLocaleString('ko-KR')+'원/t':''), 'money') : '');
  }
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
  $('#inResHead').innerHTML = `<div class="note" style="margin:0 0 8px">${esc(p.file.name)} · ${esc(p.sheet)} · 머리글 ${p.headerRow}행 · 입고 원장 비교</div>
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
  $('#inFilters').classList.toggle('hidden', !['tickets','stats','cats'].includes(tab));      // 단가표·연도별 탭은 거르기 없음
  $('#inBy')?.classList.toggle('hidden', tab!=='stats');
  let html = '', note = '';
  if (tab==='tickets'){
    const [from, to] = inRange(), filtered = !!(q || $('#inFrom').value || $('#inTo').value);
    const ex = Object.entries(IN.exact).filter(([,v])=>v).map(([k,v])=>'&'+k+'='+encodeURIComponent(v)).join('');
    const j = await api('/api/intake/tickets?q='+encodeURIComponent(q)+'&from='+encodeURIComponent(from)+'&to='+encodeURIComponent(to)+ex);
    const sumG = j.items.reduce((a,t)=>a+t.netG, 0), kg = g=>quantityText(g/1000), tt = g=>quantityText(g/1e6);
    const ded = j.items.some(t=>t.deductKg!=null), sumA = j.items.reduce((a,t)=>a+t.acceptG, 0), hasDb = j.items.some(t=>t.db);
    const won = n=>n==null?'-':Math.round(n).toLocaleString('ko-KR'), sumM = j.items.reduce((a,t)=>a+(t.amount||0), 0);
    const pr = t=>!t.db?'<td></td><td></td>':(t.price?`<td class="n" title="${esc(t.priceBasis+' · '+(t.priceSrc||''))}">${won(t.price)}${t.priceSure?'':t.pricePending?' <span class="tag" title="구매현황에 아직 없는 날의 전표 · 원재료팀 마감 뒤 자동으로 확정 단가로 바뀜">반영 전</span>':' <span class="tag">추정</span>'}</td><td class="n">${won(t.amount)}</td>`:`<td class="c note" title="${esc(t.priceBasis||'')}">${t.priceBasis&&t.priceBasis.startsWith('구매현황 대상 아님')?'연료용 · 단가표에 넣기':'단가 없음'}</td><td></td>`);
    html = `<table><tr><th class="c">영업일</th><th>사업장</th><th class="c">계근대</th><th>전표번호</th><th>차량</th><th class="n">총중량 kg</th><th class="n">공차 kg</th><th class="n">순중량 kg</th>${ded?'<th class="n">감량 kg</th><th class="n">실중량 kg</th>':''}<th class="c">원 단위</th>${hasDb?'<th class="n">단가 원/t</th><th class="n">금액 원</th>':''}<th>납품업체 · 소재지</th><th>원본 위치</th></tr>` +
      (j.items.map(t=>`<tr class="click" data-ticket="${t.id}"><td class="c nw">${esc(t.date)}</td><td class="site">${esc(t.site)}</td><td class="c">${esc(t.scale)}</td><td class="nw">${esc(t.ticketNo)}${t.keyKind==='대체키'?' <span class="tag">대체키</span>':''}</td><td class="nw">${dash(t.plate)}${t.trip?` <span class="note">${esc(t.trip)}회차</span>`:''}</td>
        <td class="n">${esc(t.grossKg)}</td><td class="n">${esc(t.tareKg)}</td><td class="n"><b>${esc(t.netKg)}</b></td>${ded?`<td class="n">${dash(t.deductKg)}</td><td class="n">${esc(t.acceptKg)}</td>`:''}<td class="c">${esc(t.unit)}</td>${hasDb?pr(t):''}<td>${[t.supplier,t.origin].filter(Boolean).map(esc).join(' · ')||'-'}</td><td class="nw">${t.db?'계근 DB · 전표 '+esc(t.ticketNo)+(t.status==='잠정'?' <span class="tag">잠정</span>':''):`${t.batchNo}회차 · ${esc(t.file)} · ${t.row}행`}</td></tr>`).join('') || '<tr><td colspan="15" class="c">확정된 전표가 없습니다.</td></tr>') +
      (j.items.length ? `<tr><td colspan="7" class="n"><b>${filtered?'찾은 전표 ':'합계 '}${j.items.length.toLocaleString('ko-KR')}건</b></td><td class="n"><b>${kg(sumG)}</b></td>${ded?`<td></td><td class="n"><b>${kg(sumA)}</b></td>`:''}${hasDb?`<td></td><td class="n"><b>${won(sumM)}</b></td>`:''}<td colspan="3">kg = ${tt(sumG)} t${filtered?` <span class="note">(전체 ${j.summary.tickets}건 ${esc(j.summary.netKg)} kg)</span>`:''}</td></tr>` : '') + '</table>';
    if (j.db) html = `<p class="note" style="margin:0 0 6px">계근 DB 전표 ${j.db.count.toLocaleString('ko-KR')}건 · 실중량 ${esc(j.db.acceptKg)} kg${j.db.shown<j.db.count?` · 최근 ${j.db.shown.toLocaleString('ko-KR')}건만 표시(영업일로 좁히거나 엑셀 받기)`:''}</p>` + html;
    { const chips = Object.entries(IN.exact).filter(([,v])=>v);
      if (chips.length) html = `<div class="alertbox" style="margin:0 0 8px">보는 범위: <b>${chips.map(([,v])=>esc(v)).join(' · ')}</b> · ${$('#inYear')?.value?esc($('#inYear').value)+'년':'전체 연도'} <button class="btn sub small" id="inExactClear">전체 전표로</button></div>` + html; }
    note = '줄을 누르면 원본 파일·행(계근 DB 전표는 카스 원자료)을 볼 수 있습니다. 순중량 = 총중량 − 공차중량' + (ded ? ', 실중량 = 순중량 − 감량. 입고량(재고)은 순중량으로 셉니다.' : '.') + (j.items.length>=2000 ? ' 한 번에 2,000건까지 보입니다. 영업일로 좁혀 주세요.' : '');
  } else if (tab==='holds'){
    const j = await api('/api/intake/holds');
    html = `<table><tr><th class="c">번호</th><th class="c">상태</th><th class="c">영업일</th><th class="c">계근대</th><th>전표번호</th><th>보류 사유</th><th class="n">총중량 kg</th><th class="n">공차 kg</th><th class="n">차이 kg</th><th class="c">들어온 횟수</th><th>처음 들어온 위치</th></tr>` +
      (j.items.map(h=>`<tr class="click ${h.status==='보류'?'rowhold':''}" data-hold="${h.id}"><td class="c">${h.id}</td><td class="c">${h.status==='보류'?'<span class="pill hold">보류</span>':'<span class="pill good">해소</span>'}</td><td class="c nw">${dash(h.date)}</td><td class="c">${dash(h.scale)}</td><td class="nw">${dash(h.ticketNo)}</td><td>${esc(h.reason)}${h.resolvedNote?`<br><span class="note">${esc(h.resolvedNote)}</span>`:''}</td>
        <td class="n">${dash(h.grossKg)}</td><td class="n">${dash(h.tareKg)}</td><td class="n">${dash(h.diffKg)}</td><td class="c">${h.seen}</td><td class="nw">${h.batchNo}회차 · ${esc(h.file)} · ${h.row}행</td></tr>`).join('') || '<tr><td colspan="11" class="c">보류된 행이 없습니다.</td></tr>') + '</table>';
    if (j.db){   // 4.0.11: 계근 중 · 확인 필요 · 1년 지난 미정리로 나눠 최근 것부터
      const row = h=>`<tr class="click ${h.kind==='weighing'?'':'rowhold'}" data-ticket="${h.id}"><td class="c nw">${dash(h.date)}</td><td class="nw">${esc(h.ticketNo)}</td><td>${esc(h.reason)}</td><td class="n">${dash(h.grossKg)}</td><td class="n">${dash(h.tareKg)}</td><td class="n">${dash(h.acceptKg)}</td><td>${[h.supplier,h.origin].filter(Boolean).map(esc).join(' · ')||'-'}</td><td>${dash(h.item)}</td></tr>`;
      const head = `<tr><th class="c">영업일</th><th>전표번호</th><th>보류 사유</th><th class="n">1차 kg</th><th class="n">2차 kg</th><th class="n">실중량 kg</th><th>납품업체 · 소재지</th><th>품목</th></tr>`;
      const part = k=>j.db.filter(h=>h.kind===k);
      const now = part('check'), wt = part('weighing'), old = part('old');
      html += `<h3 class="sub">계근 DB · 확인 필요 (${now.length.toLocaleString('ko-KR')}건, 최근 1년)</h3><table>${head}${now.map(row).join('') || '<tr><td colspan="8" class="c">확인할 보류가 없습니다.</td></tr>'}</table>`;
      html += `<h3 class="sub">계근 DB · 계근 중 (${wt.length.toLocaleString('ko-KR')}건, 오늘·어제 1차만 단 차량)</h3><table>${head}${wt.map(row).join('') || '<tr><td colspan="8" class="c">계근 중인 차량이 없습니다.</td></tr>'}</table>`;
      if (old.length){
        const by = {}; old.forEach(h=>{ const y=(h.date||'').slice(0,4)||'날짜 없음'; by[y]=(by[y]||0)+1; });
        html += `<details style="margin-top:10px"><summary class="note" style="cursor:pointer">1년 지난 미정리 보류 ${old.length.toLocaleString('ko-KR')}건 (${Object.entries(by).sort().reverse().map(([y,n])=>y+'년 '+n+'건').join(' · ')}) · 입고량에 안 넣음, 카스에서 정리하면 자동으로 빠짐</summary><table>${head}${old.slice(0,500).map(row).join('')}</table></details>`;
      }
    }
    note = '보류된 행은 입고량에 들어가지 않습니다. 1분마다 카스를 다시 읽어 최신 상태로 나눕니다. 계근 DB 보류는 2차 계근 전이거나 1차 − 2차 − 감량이 실중량과 맞지 않는 전표이며, 카스에서 고치면 1분 안에 자동으로 다시 판정합니다. 카스에서 삭제한 전표와 원재료가 아닌 구분(부산물·유류·내부용 등)은 보류가 아니라 제외입니다.';
  } else if (tab==='batches'){
    const j = await api('/api/intake/batches');
    html = `<table><tr><th class="c">회차</th><th class="c">저장 시각</th><th>파일</th><th class="n">입력 행</th><th class="n">반영</th><th class="n">중복</th><th class="n">보류</th><th class="n">제외</th><th class="n">반영 순중량 kg</th><th>파일 지문</th></tr>` +
      (j.items.map(b=>`<tr class="click" data-batch="${b.id}"><td class="c">${b.batchNo}</td><td class="c nw">${esc(b.at)}</td><td>${esc(b.file)}${b.sheet&&b.sheet!=='(CSV)'?' · '+esc(b.sheet):''}</td><td class="n">${b.rows}</td><td class="n">${b.new}</td><td class="n">${b.dup}</td><td class="n">${b.hold}</td><td class="n">${b.skip+b.unselected}</td><td class="n">${esc(b.newNetKg)}</td><td class="mono">${esc(b.sha256.slice(0,16))}…</td></tr>`).join('') || '<tr><td colspan="10" class="c">가져온 기록이 없습니다.</td></tr>') + '</table>';
    if (j.dbRuns) html += `<h3 class="sub">계근 DB 자동 읽기 기록 (최근 ${j.dbRuns.length}회)</h3><table><tr><th class="c">시각</th><th class="c">표</th><th class="c">결과</th><th class="n">새로 들어오거나 바뀐 전표</th><th>메모</th></tr>` +
      j.dbRuns.map(r=>`<tr${r.ok?'':' class="rowhold"'}><td class="c nw">${esc(r.at)}</td><td class="c">${esc(r.kind)}</td><td class="c">${r.ok?'<span class="pill good">성공</span>':'<span class="pill hold">실패</span>'}</td><td class="n">${r.got.toLocaleString('ko-KR')}</td><td>${esc(r.note||'')}</td></tr>`).join('') + '</table>';
    note = '회차 기록의 행 수는 파일을 넣을 때마다 늘지만, 입고량은 확정 전표에서만 계산합니다. 계근 DB는 1분마다 새 전표와 최근 500건을 다시 읽습니다.';
  } else if (tab==='stats'){
    const by = $('#inBy').value || 'supplier', [from, to] = inRange();
    const j = await api('/api/intake/stats?by='+encodeURIComponent(by)+'&q='+encodeURIComponent(q)+'&from='+encodeURIComponent(from)+'&to='+encodeURIComponent(to));
    const cols = [...new Set(j.rows.flatMap(r=>Object.keys(r.money||{})))], won = n=>n==null?'-':Math.round(n).toLocaleString('ko-KR');
    const pcell = r=>`<td class="n">${r.pricedPct!=null?r.pricedPct.toFixed(1)+'%':'-'}</td><td class="n"><b>${r.amount?won(r.amount):'-'}</b></td><td class="n">${won(r.avgPrice)}</td><td class="n nw">${r.minPrice!=null?(r.minPrice===r.maxPrice?won(r.minPrice):won(r.minPrice)+' ~ '+won(r.maxPrice)):'-'}</td>`;
    html = `<table><tr><th>${esc(j.label)}</th><th class="n">건수</th><th class="n">실중량 t</th><th class="n">비중</th>${by==='supplier'?'':'<th class="n">업체 수</th>'}<th class="n">단가 있는 중량</th><th class="n">금액 원(공급가)</th><th class="n">평균 단가 원/t</th><th class="n">단가 범위</th><th class="c">처음</th><th class="c">마지막</th>${cols.map(c=>`<th class="n">${esc(c)} 합계</th><th class="n">${esc(c)} 중량가중 평균</th>`).join('')}</tr>` +
      (j.rows.map(r=>`<tr><td>${esc(r.key)}</td><td class="n">${r.count.toLocaleString('ko-KR')}</td><td class="n"><b>${quantityText(r.acceptG/1e6)}</b></td><td class="n">${j.total.acceptG?(r.acceptG/j.total.acceptG*100).toFixed(1)+'%':'-'}</td>${by==='supplier'?'':`<td class="n">${r.suppliers}</td>`}${pcell(r)}<td class="c nw">${esc(r.first)}</td><td class="c nw">${esc(r.last)}</td>${cols.map(c=>{const m=(r.money||{})[c];return `<td class="n">${m?m.sum.toLocaleString('ko-KR'):'-'}</td><td class="n">${m&&m.weighted!=null?m.weighted.toLocaleString('ko-KR'):'-'}</td>`}).join('')}</tr>`).join('') || '<tr><td colspan="12" class="c">조건에 맞는 전표가 없습니다.</td></tr>') +
      (j.rows.length?`<tr><td><b>합계</b></td><td class="n"><b>${j.total.count.toLocaleString('ko-KR')}</b></td><td class="n"><b>${quantityText(j.total.acceptG/1e6)}</b></td><td></td>${by==='supplier'?'':'<td></td>'}<td class="n">${j.total.acceptG?(j.total.pricedG/j.total.acceptG*100).toFixed(1)+'%':'-'}</td><td class="n"><b>${won(j.total.amount)}</b></td><td class="n">${won(j.total.avgPrice)}</td><td colspan="${3+cols.length*2}"></td></tr>`:'') + '</table>';
    note = !j.db ? '계근 DB 연결 후 통계가 나옵니다.' : '금액 = 실중량 t × 단가(부가세 제외 공급가). 단가는 단가표 탭 → 원재료팀 구매현황 같은 전표 → 같은 현장 마감 단가 → 메모의 단가 조정 → 지난 단가 순서로 붙입니다. 구매현황 마지막 날 뒤의 전표는 "반영 전"(마감되면 자동 확정), 연료용 잡목·수입 펠릿은 구매현황에 없어 단가표 탭에서 넣어야 합니다. "단가 있는 중량"이 100%가 아니면 금액 합계는 그만큼 작게 나옵니다. 실중량 = 감량을 뺀 카스 실중량. 잠정 자료.';
  } else if (tab==='cats'){
    html = await inCats(); note = '구분은 카스 계근의 구분(미이용·연료용 등), 분류는 카스 분류(수확·산불피해목·산림병해충 …), 품목은 원재료팀 갑지 묶음(가지목·잡목·가지칩·잡목칩·파쇄칩, 산불은 따로)입니다. 줄을 누르면 그 전표만 모아 봅니다. 금액 = 공급가(부가세 제외), 단가 있는 중량만.';
  } else if (tab==='years'){
    html = await inYearTable(); note = '입고 = 카스 계근 정상 전표 실중량(감량 뺀 값, 잠정). 미이용 합계는 주간현황의 "수급"과 같은 기준이고(12/08~12/14 7일 모두 일치), 연료용(잡목·수입 펠릿)은 따로 셉니다. 제품 출고는 카스 출고 계근(P_list) 합계입니다. 생산량은 카스에 없어 넣지 않았습니다.';
  } else if (tab==='prices'){
    html = await inPrices(); note = '';
  }
  $('#inList').innerHTML = html; $('#inListNote').textContent = note;
  document.querySelectorAll('#inList [data-ticket]').forEach(tr=>tr.onclick=()=>inTicket(tr.dataset.ticket).catch(x=>showErr(x.message)));
  document.querySelectorAll('#inList [data-hold]').forEach(tr=>tr.onclick=()=>inHold(tr.dataset.hold).catch(x=>showErr(x.message)));
  document.querySelectorAll('#inList [data-batch]').forEach(tr=>tr.onclick=()=>inBatch(tr.dataset.batch).catch(x=>showErr(x.message)));
  if (tab==='prices') inPricesBind();
  document.querySelectorAll('#inList [data-exact]').forEach(tr=>tr.onclick=()=>{ IN.exact = JSON.parse(tr.dataset.exact); IN.tab = 'tickets'; $('#inQ').value=''; inList().catch(x=>showErr(x.message)); $('#inList').scrollIntoView({behavior:'smooth'}); });
  const clr = $('#inExactClear'); if (clr) clr.onclick = ()=>{ IN.exact = {}; inList().catch(x=>showErr(x.message)); };
}
// 4.0.12: 분류별 입고 — 구분 → 분류 · 품목 · 업체, 누르면 그 전표만
async function inCats(){
  const [from, to] = inRange();
  const j = await api('/api/intake/categories?from='+encodeURIComponent(from)+'&to='+encodeURIComponent(to));
  if (!j.groups.length) return '<p class="note">계근 DB를 아직 읽지 않았거나 이 기간에 입고가 없습니다.</p>';
  const t = g=>quantityText(g/1e6), won = n=>n?Math.round(n).toLocaleString('ko-KR'):'-', pct = (g,all)=>all?(g/all*100).toFixed(1)+'%':'-';
  const ex = o=>esc(JSON.stringify(o));
  const rows = (list, key, c1, all, limit)=>list.slice(0, limit||99).map(r=>`<tr class="click" data-exact="${ex({cat1:c1,[key]:r[key]})}" title="눌러서 전표 보기"><td>${esc(r[key])}</td><td class="n">${r.count.toLocaleString('ko-KR')}</td><td class="n"><b>${t(r.acceptG)}</b></td><td class="n">${pct(r.acceptG,all)}</td><td class="n">${won(r.amount)}</td><td class="n">${r.avgPrice?r.avgPrice.toLocaleString('ko-KR'):'-'}</td></tr>`).join('');
  const head = lab=>`<tr><th>${lab}</th><th class="n">전표</th><th class="n">실중량 t</th><th class="n">비중</th><th class="n">금액 원</th><th class="n">평균 원/t</th></tr>`;
  const T = j.total;
  let h = `<div class="tiles">${j.groups.map(g=>`<div class="tile click" data-exact="${ex({cat1:g.cat1})}" role="button" tabindex="0" title="눌러서 전표 보기"><div class="lab">${esc(g.cat1)}</div><div class="v">${t(g.acceptG)}<span class="u">t</span></div><div class="s">${pct(g.acceptG,T.acceptG)} · 전표 ${g.count.toLocaleString('ko-KR')}건 · 업체 ${g.suppliers}곳${g.amount?'<br>금액 '+won(g.amount)+'원 · 평균 '+(g.avgPrice||0).toLocaleString('ko-KR')+'원/t':'<br>단가 근거 없음(구매현황 밖)'}</div></div>`).join('')}
    <div class="tile"><div class="lab">합계</div><div class="v">${t(T.acceptG)}<span class="u">t</span></div><div class="s">전표 ${T.count.toLocaleString('ko-KR')}건 · 금액 ${won(T.amount)}원</div></div></div>`;
  for (const g of j.groups){
    h += `<h3 class="sub">${esc(g.cat1)} · ${t(g.acceptG)} t</h3><div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,600px),1fr));gap:14px;align-items:start">
      <div style="overflow-x:auto"><table style="width:100%">${head('분류')}${rows(g.cat2,'cat2',g.cat1,g.acceptG)}</table></div>
      <div style="overflow-x:auto"><table style="width:100%">${head('품목')}${rows(g.items,'itemGroup',g.cat1,g.acceptG)}</table></div>
      <div style="overflow-x:auto"><table style="width:100%">${head('업체')}${rows(g.suppliers_,'supplier',g.cat1,g.acceptG,12)}</table>${g.suppliers_.length>12?`<p class="note">업체 ${g.suppliers_.length}곳 중 큰 순서 12곳 · 나머지는 통계 탭</p>`:''}</div></div>`;
  }
  return h;
}
function inGo(go){
  if (go==='money'){ IN.tab='stats'; $('#inBy').value='priceBasis'; }
  else IN.tab = go;
  if (go==='tickets') IN.exact = {};
  $('#inDetailCard').classList.add('hidden');
  inList().then(()=>$('#inList').scrollIntoView({behavior:'smooth'})).catch(x=>showErr(x.message));
}
// 위 '원재료 입고 집계' 칸에서 부른다: 기간을 넣고 전표 목록을 연다
window.inShow = function(from, to){
  $('#inYear').value = ''; $('#inFrom').value = from||''; $('#inTo').value = to||''; IN.exact = {}; inGo('tickets');
};
// 엑셀 받기: 앱 창에서는 링크로 옮겨 가는 내려받기가 막혀 직접 받아 저장한다
async function xlsxGet(url, btn, fallback){
  const old = btn ? btn.innerHTML : '';
  try{
    if (btn){ btn.setAttribute('aria-busy','true'); btn.textContent = '엑셀 만드는 중…'; }
    const r = await fetch(url, {headers:{'X-Mui':'1'}, cache:'no-store'});
    if (!r.ok){ let m = '엑셀을 만들지 못했습니다.'; try{ m = (await r.json()).error || m; }catch(_){} throw new Error(m); }
    const cd = r.headers.get('Content-Disposition')||'', m = /filename\*=UTF-8''([^;]+)/.exec(cd);
    const a = document.createElement('a'); a.href = URL.createObjectURL(await r.blob()); a.download = m ? decodeURIComponent(m[1]) : (fallback||'자료.xlsx');
    document.body.appendChild(a); a.click(); setTimeout(()=>{ URL.revokeObjectURL(a.href); a.remove(); }, 4000);
    toast?.('엑셀을 받았습니다: '+a.download);
  } catch(x){ showErr(x.message); }
  finally { if (btn){ btn.innerHTML = old; btn.removeAttribute('aria-busy'); } }
}
window.xlsxGet = xlsxGet;
// 4.0.11: 연도별로 끊어 보기 · 연도·월별 입고 표
function inYears(list){
  const sel = $('#inYear'); if (!sel || sel.dataset.ready===list.join(',')) return;
  const keep = sel.dataset.ready ? sel.value : (list.includes(String(new Date().getFullYear())) ? String(new Date().getFullYear()) : '');
  sel.innerHTML = '<option value="">전체 연도</option>' + list.map(y=>`<option value="${esc(y)}">${esc(y)}년</option>`).join('');
  sel.value = keep; sel.dataset.ready = list.join(',');
}
function inRange(){
  const y = $('#inYear')?.value || '';
  return [$('#inFrom').value || (y ? y+'-01-01' : ''), $('#inTo').value || (y ? y+'-12-31' : '')];
}
async function inYearTable(){
  const j = await api('/api/intake/years'), t = g=>g?quantityText(g/1e6):'-', won = n=>n?Math.round(n).toLocaleString('ko-KR'):'-';
  if (!j.rows.length) return '<p class="note">계근 DB를 아직 읽지 않았습니다.</p>';
  let h = `<table><tr><th class="c">연도</th><th class="n">전표</th><th class="n">입고 t</th><th class="n">미이용 t</th><th class="n">연료용 t</th><th class="n">금액 원(공급가)</th><th class="n">평균 단가 원/t</th><th class="n">업체 수</th><th class="n">제품 출고 t</th></tr>` +
    j.rows.map(r=>`<tr><td class="c"><b>${esc(r.year)}</b></td><td class="n">${r.count.toLocaleString('ko-KR')}</td><td class="n"><b>${t(r.acceptG)}</b></td><td class="n">${t(r.woodG)}</td><td class="n">${t(r.fuelG)}</td><td class="n">${won(r.amount)}</td><td class="n">${r.avgPrice?r.avgPrice.toLocaleString('ko-KR'):'-'}</td><td class="n">${r.suppliers}</td><td class="n">${t(r.outG)}</td></tr>`).join('') + '</table>';
  for (const r of j.rows){
    h += `<h3 class="sub">${esc(r.year)}년 월별</h3><table><tr><th>구분</th>${[...Array(12)].map((_,i)=>`<th class="n">${i+1}월</th>`).join('')}<th class="n">합계</th></tr>` +
      [['입고 t', m=>t(m.acceptG), t(r.acceptG), true], ['· 미이용 t', m=>t(m.woodG), t(r.woodG)], ['· 연료용 t', m=>t(m.fuelG), t(r.fuelG)], ['전표', m=>m.count?m.count.toLocaleString('ko-KR'):'-', r.count.toLocaleString('ko-KR')],
       ['금액 원(공급가)', m=>won(m.amount), won(r.amount)], ['평균 단가 원/t', m=>m.avgPrice?m.avgPrice.toLocaleString('ko-KR'):'-', r.avgPrice?r.avgPrice.toLocaleString('ko-KR'):'-']]
      .map(([lab,f,tot,bold])=>`<tr><td class="nw">${bold?'<b>'+lab+'</b>':lab}</td>${r.months.map(m=>`<td class="n">${bold?'<b>'+f(m)+'</b>':f(m)}</td>`).join('')}<td class="n"><b>${tot}</b></td></tr>`).join('') +
      `<tr><td class="nw">제품 출고 t</td>${r.outMonths.map(g=>`<td class="n">${t(g)}</td>`).join('')}<td class="n"><b>${t(r.outG)}</b></td></tr></table>`;
  }
  if (j.odd) h += `<p class="note">카스에 날짜가 잘못 찍힌 전표 ${j.odd}건(예: 1209년)은 연도 표에서 뺐습니다.</p>`;
  return h;
}
// 4.0.9: 단가표 — 사람이 넣는 단가, 단가 없는 업체·품목, 단가를 읽은 엑셀
async function inPrices(){
  const y0 = new Date().getFullYear()+'-01-01';
  const j = await api('/api/intake/prices?from='+y0), won = n=>n==null?'-':Math.round(n).toLocaleString('ko-KR'), s = j.summary, src = j.sources;
  const yb = s ? await api('/api/intake/stats?by=priceBasis&from='+y0) : null;
  IN.miss = j.missing;
  let h = s ? `<p class="note" style="margin:0 0 8px">전체 기간 계근 DB 정상 전표 실중량 ${quantityText(s.acceptG/1e6)} t 가운데 단가 있는 중량 <b>${(s.pricedG/s.acceptG*100).toFixed(1)}%</b> (확정 ${(s.sureG/s.acceptG*100).toFixed(1)}%) · 금액 ${won(s.amount)}원(공급가) · 단가 없는 전표 ${s.unpriced.toLocaleString('ko-KR')}건</p>` : '<p class="note">계근 DB를 아직 읽지 않았습니다.</p>';
  if (yb && yb.rows.length) h += `<h3 class="sub">올해(${y0.slice(0,4)}년) 단가 근거별</h3><table><tr><th>단가 근거</th><th class="n">전표</th><th class="n">실중량 t</th><th class="n">비중</th><th class="n">금액 원(공급가)</th><th class="n">평균 단가 원/t</th></tr>` +
    yb.rows.map(r=>`<tr><td>${esc(r.key)}</td><td class="n">${r.count.toLocaleString('ko-KR')}</td><td class="n"><b>${quantityText(r.acceptG/1e6)}</b></td><td class="n">${(r.acceptG/yb.total.acceptG*100).toFixed(1)}%</td><td class="n">${r.amount?won(r.amount):'-'}</td><td class="n">${won(r.avgPrice)}</td></tr>`).join('') + '</table>';
  h += `<h3 class="sub">단가 넣기 (가장 먼저 쓰는 단가)</h3>
    <div class="row" id="pfForm" style="flex-wrap:wrap;gap:6px;align-items:center">
      <input id="pfSup" placeholder="업체(카스 이름 그대로)" style="width:180px"><input id="pfItem" placeholder="품목(비우면 전체)" style="width:120px">
      <input id="pfOrigin" placeholder="소재지·지번(비우면 전체)" style="width:220px"><label class="note">시작 <input id="pfFrom" type="date" style="width:150px" title="적용 시작일(비우면 처음부터)"></label><label class="note">끝 <input id="pfTo" type="date" style="width:150px" title="적용 끝일(비우면 계속)"></label>
      <input id="pfPrice" placeholder="단가 원/톤(공급가)" style="width:140px"><input id="pfNote" placeholder="메모(근거 계약서 등)" style="width:180px">
      <button class="btn primary" id="pfAdd">단가 저장</button></div>
    <p class="note">원재료팀 엑셀을 고치지 않고 이 컴퓨터 보관함에만 저장합니다. 같은 업체에 여러 줄이 맞으면 소재지·품목이 적힌 줄, 그다음 시작일이 늦은 줄을 씁니다.</p>`;
  h += `<table><tr><th>업체</th><th>품목</th><th>소재지</th><th class="c">적용 기간</th><th class="n">단가 원/t</th><th>메모</th><th class="c">넣은 시각</th><th></th></tr>` +
    (j.manual.map(r=>`<tr><td>${esc(r.supplier)}</td><td>${dash(r.item)}</td><td>${dash(r.origin)}</td><td class="c nw">${esc(r.start||'처음')} ~ ${esc(r.end||'계속')}</td><td class="n"><b>${won(r.price)}</b></td><td>${dash(r.note)}</td><td class="c nw">${esc(r.at)}</td><td><button class="btn" data-pdel="${esc(r.id)}">지우기</button></td></tr>`).join('') || '<tr><td colspan="8" class="c note">아직 넣은 단가가 없습니다. 엑셀에서 찾은 단가만 씁니다.</td></tr>') + '</table>';
  h += `<h3 class="sub">올해 단가가 없는 업체·품목 (실중량 큰 순서, 줄을 누르면 위 칸에 채워짐)</h3><table><tr><th>업체</th><th>품목</th><th class="n">전표</th><th class="n">실중량 t</th><th class="n">현장 수</th><th class="c">기간</th></tr>` +
    (j.missing.map((r,i)=>`<tr class="click" data-pmiss="${i}"><td>${esc(r.supplier)}</td><td>${esc(r.item)}</td><td class="n">${r.count.toLocaleString('ko-KR')}</td><td class="n"><b>${quantityText(r.acceptG/1e6)}</b></td><td class="n">${r.origins}</td><td class="c nw">${esc(r.first)} ~ ${esc(r.last)}</td></tr>`).join('') || '<tr><td colspan="6" class="c">모든 전표에 단가가 붙었습니다.</td></tr>') + '</table>';
  h += `<h3 class="sub">단가를 읽은 엑셀 (${src.withPrices}개 / 살펴본 엑셀 ${src.files}개${src.pending?` · 아직 읽는 중 ${src.pending}개`:''})</h3>
    <p class="note">읽는 폴더: ${src.folders.map(esc).join(' · ')||'없음'}. 1분마다 바뀐 파일만 다시 읽습니다. 차량번호·기사 열은 읽지 않습니다. 매출·부산물·미지급·계산서·운송비 파일은 건너뜁니다.</p>
    <table><tr><th>파일</th><th>폴더</th><th class="n">단가 줄</th><th class="c">기간</th><th>읽기 오류</th></tr>` +
    (src.list.slice(0,80).map(r=>`<tr><td>${esc(r.file)}</td><td>${esc(r.folder)}</td><td class="n">${r.rows}</td><td class="c nw">${esc(r.first)} ~ ${esc(r.last)}</td><td>${dash(r.err)}</td></tr>`).join('') || '<tr><td colspan="5" class="c note">아직 읽은 단가 파일이 없습니다.</td></tr>') + '</table>';
  return h;
}
function inPricesBind(){
  const add = $('#pfAdd'); if (!add) return;
  add.onclick = async ()=>{
    try{
      await post('/api/intake/prices/add', {supplier:$('#pfSup').value, item:$('#pfItem').value, origin:$('#pfOrigin').value, from:$('#pfFrom').value, to:$('#pfTo').value, price:$('#pfPrice').value, note:$('#pfNote').value});
      toast('단가를 저장했습니다. 전표 금액에 바로 반영됩니다.'); await inLoad();
    }catch(x){ showErr(x.message); }
  };
  document.querySelectorAll('#inList [data-pdel]').forEach(b=>b.onclick=async ()=>{ try{ await post('/api/intake/prices/delete', {id:b.dataset.pdel}); await inLoad(); }catch(x){ showErr(x.message); } });
  document.querySelectorAll('#inList [data-pmiss]').forEach(tr=>tr.onclick=()=>{ const r = IN.miss[+tr.dataset.pmiss]; $('#pfSup').value = r.supplier; $('#pfItem').value = r.item; $('#pfPrice').focus(); });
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
  if (d.db){   // 4.0.8: 계근 DB 전표
    const raw = Object.entries(d.raw||{});
    return showDetail(`<h2>계근 DB 전표 ${esc(t.ticketNo)} <span class="pill ${t.status==='잠정'?'good':'hold'}">${esc(t.status)}</span></h2>
      ${t.reason?`<div class="alertbox warn"><b>사유</b> · ${esc(t.reason)}</div>`:''}
      <div class="tiles">${tile('총중량', t.grossKg||'-', 'kg', t.grossAt)}${tile('공차중량', t.tareKg||'-', 'kg', t.tareAt)}${tile('순중량', t.netKg||'-', 'kg', '총중량 − 공차중량')}${tile('실중량', t.acceptKg||'-', 'kg', '감량 '+(t.deductKg||'0')+' kg')}</div>
      <dl class="kvw"><dt>영업일</dt><dd>${dash(t.date)}</dd><dt>납품업체</dt><dd>${dash(t.supplier)}</dd><dt>소재지</dt><dd>${dash(t.origin)}</dd><dt>품목</dt><dd>${[t.cat1,t.cat2,t.item].filter(Boolean).map(esc).join(' · ')||'-'}</dd>
        <dt>단가 · 금액</dt><dd>${t.price?`<b>${Math.round(t.price).toLocaleString('ko-KR')}원/t</b> × ${quantityText(t.acceptG/1e6)} t = <b>${Math.round(t.amount).toLocaleString('ko-KR')}원</b> (공급가) · ${esc(t.priceBasis)} ${t.priceSure?'<span class="pill good">확정</span>':'<span class="pill hold">추정</span>'}<br><span class="note">${esc(t.priceSrc||'')}</span>`:'단가 없음 · 단가표 탭에서 이 업체·품목 단가를 넣으면 바로 붙습니다'}</dd><dt>읽은 시각</dt><dd>${esc(d.seen)} (카스 계근 DB, 읽기 전용)</dd></dl>
      <h3 class="sub">카스 원자료 (차량·기사 열은 읽지 않음)</h3><div class="scroll"><table class="raw"><tr class="hd">${raw.map(([k])=>`<td>${esc(k)}</td>`).join('')}</tr><tr>${raw.map(([,v])=>`<td>${esc(v==null?'':String(v))}</td>`).join('')}</tr></table></div>`);
  }
  showDetail(`<h2>확정 전표 · ${esc(t.scale)} ${esc(t.ticketNo)} <span class="pill good">${esc(t.status)}</span></h2>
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
  showDetail(`<h2>보류 ${h.id}번 · ${dash(h.scale)} ${dash(h.ticketNo)} ${h.status==='보류'?'<span class="pill hold">보류</span>':'<span class="pill good">해소</span>'}</h2>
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
$('#inBy').onchange = ()=>inList().catch(x=>showErr(x.message));
$('#inYear').onchange = ()=>inList().catch(x=>showErr(x.message));
$('#inTiles').addEventListener('click', e=>{ const t = e.target.closest('[data-go]'); if (t) inGo(t.dataset.go); });
$('#inTiles').addEventListener('keydown', e=>{ const t = e.target.closest('[data-go]'); if (t && (e.key==='Enter'||e.key===' ')){ e.preventDefault(); inGo(t.dataset.go); } });
$('#inXlsx').addEventListener('click', e=>{ e.preventDefault(); const [f, t] = inRange(); xlsxGet('/api/intake/report.xlsx?from=' + encodeURIComponent(f) + '&to=' + encodeURIComponent(t), e.currentTarget, '원재료입고_보고.xlsx'); });  // 4.0.13: 보고서 엑셀
$('#inFrom').onchange = ()=>inList().catch(x=>showErr(x.message)); $('#inTo').onchange = ()=>inList().catch(x=>showErr(x.message));
page('intake', {el:'pageIntake', title:'원재료 입고', sub:'카스 계근 · 업체별 입고 · 단가 · 연도·월별', icon:'scale', load:inLoad});
