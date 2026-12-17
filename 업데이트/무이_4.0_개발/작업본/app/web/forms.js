// 서류 작성 · 보관함 · 현장 통계 · 자료 폴더
let SESSION = null, FILES = [], MODE = 'collect', BUSY = false, LAST = null, RESULT = null;
let OVR = {}, MANUAL = null, MAINRULE = '';          // 화면에서 고친 값(다시 만들 때 계속 적용)

function busy(t){
  $('#busy').textContent = t || '';
  BUSY = !!t;
  $('#analyze').disabled = BUSY || !FILES.length;
  $('#generate').disabled = BUSY || !FILES.length;
  for (const b of $$('#reset,#mode button,#files,#dir,#pickFiles,#pickDir,#pathAdd,#pickSatellite,#pickDrone,#photoSatellite,#photoDrone,#photo-desk select,#sample,#sampleFile,#applicant,#certCollector,#certDistributor,#certCollectorName,#certDistributorName,#receipt,#batch,#batchNumber,#target,#term')) b.disabled = BUSY;
}
function setStep(n){
  const names = ['업무와 신청인', '현장 파일', '자료 확인', '작성 결과'];
  $('#steps').innerHTML = names.map((t,i)=>`<span data-step="${i+1}"${i+1===n?' aria-current="step"':''} class="st ${i+1<n?'done':i+1===n?'now':''}"><i>${i+1<n?'✓':i+1}</i>${t}</span>`).join('');
}
// 기존 내역에서 넘어오는 현장명은 원본 폴더 검색에만 사용한다.
let manualReceipt = false;
const koreanCalendar = new Intl.DateTimeFormat('sv-SE', {
  timeZone:'Asia/Seoul', year:'numeric', month:'2-digit', day:'2-digit'
});
function syncReceiptDate(reset=false){
  const input = $('#receipt');
  if(reset || !input.value) manualReceipt = false;
  if(!manualReceipt) input.value = koreanCalendar.format(new Date());
}
async function chooseSite(key){
  if(BUSY || !key)return;
  if(FILES.length && !RESULT && !await confirmBox('현재 첨부 목록을 비우고 원자료로 새 신청을 열까요?', '현장 변경'))return;
  if(BUSY)return;
  const keepReceipt=!FILES.length && MODE==='collect';
  $('#applicant').value='auto';
  $('#target').value='';$('#batch').value='';$('#sample').value='';
  await newSession({keepReceipt});
  clearSearch341();
  MODE='collect';setMode('collect');
  const session=SESSION;
  try {
    const row=(await api('/api/sites')).items?.find(x=>x.key===key);
    if(SESSION!==session || BUSY || FILES.length || $('#fieldQuery341').value)return;
    if(row?.site){
      $('#fieldQuery341').value=row.site;
      await searchField341();
    }else toast('원자료가 있는 현장 폴더를 선택하세요.');
    $('#fieldQuery341').focus();
  }catch(e){toast('현장 폴더를 직접 선택하세요.');}
}

// 증명 신청인 및 양식 선택과 별개의 계약 명의. 유통자 지정만 3자 계약으로 취급한다.
function fillContract344(){
  const options=META.vendors.filter(x=>x.registered && x.id!==META.forest.id)
    .map(x=>`<option value="${esc(x.id)}">${esc(x.label)}</option>`).join('');
  for(const sel of [$('#certCollector'),$('#certDistributor')]){
    const selected=sel.value;
    sel.innerHTML=sel.options[0].outerHTML+options+'<option value="__custom__">직접 입력</option>';
    if([...sel.options].some(o=>o.value===selected))sel.value=selected;
  }
  paintContract344();
}
function paintContract344(){
  const collector=$('#certCollector'), via=$('#certDistributor');
  for(const sel of [collector,via]){
    const name=$('#'+sel.id+'Name'), other=sel===collector?via:collector;
    const direct=sel.value==='__custom__';
    name.classList.toggle('hidden',!direct);
    if(!direct)name.value='';
    for(const opt of sel.options)opt.disabled=!!opt.value&&opt.value!=='__custom__'&&opt.value===other.value;
  }
  const badge=$('#contractKind344');
  badge.textContent=via.value?'3자 계약':'2자 계약';
  badge.dataset.third=String(!!via.value);
  $('#certLicenses345').textContent=via.value
    ? '위임받은 유통자의 원목생산업 등록증과 공급처의 제재업 등록증을 첨부합니다.'
    : '수집자의 원목생산업 등록증과 공급처의 제재업 등록증을 첨부합니다. 위임받은 유통자가 있으면 선택하세요.';
}
function contractName344(selector,display=false){
  const sel=$(selector);
  if(sel.value==='__custom__')return $(selector+'Name').value.trim();
  return display&&sel.value?sel.selectedOptions[0].textContent:sel.value;
}
function contractArgs344(){
  const certCollector=contractName344('#certCollector'), certDistributor=contractName344('#certDistributor');
  for(const [sel,title] of [['#certCollector','수집자'],['#certDistributor','유통자']]){
    if($(sel).value!=='__custom__')continue;
    const text=contractName344(sel);
    if(!text||text==='auto'||/^[=+@#-]|[\x00-\x1f]/.test(text))throw Error(title+' 성명 또는 상호를 입력하세요.');
  }
  const key=s=>s.normalize('NFKC').replace(/\s+|주식회사|유한회사|\((?:주|유)\)/g,'').toLowerCase();
  if(certCollector && key(certCollector)===key(certDistributor))throw Error('수집자와 유통자는 다른 업체를 선택하세요.');
  if([certCollector,certDistributor].some(x=>key(x)===key(META.forest.id)))throw Error('매수자인 포레스트를 수집자나 유통자로 선택할 수 없습니다.');
  return {certCollector,certDistributor};
}
function contractSummary344(p){
  const via=contractName344('#certDistributor',true);
  const who=contractName344('#certCollector',true)||p.collectorLabel||'수집자 확인 필요';
  return `<div class="role344"><strong>${via?'3자 계약':'2자 계약'}</strong>
    <span>수집자<b>${esc(who)}</b></span><span>공급처<b>포레스트</b></span>
    <span>유통자<b>${esc(via||'—')}</b></span></div>`;
}
async function initForms(){
  syncReceiptDate(true);
  $('#term').innerHTML = META.terms.map(t=>`<option value="${esc(t.id)}">${esc(t.label)}</option>`).join('');
  $('#term').value = META.settings.forms.collectTerm;
  loadLib(false).catch(()=>{});
  $('#aVendor').innerHTML = '<option value="">전체</option>';
  for (const v of META.vendors){
    $('#aVendor').insertAdjacentHTML('beforeend', `<option value="${esc(v.short)}">${esc(v.label)}</option>`);
  }
  $('#aVendor').insertAdjacentHTML('beforeend', `<option value="업체 미지정">업체 미지정</option>`);
  fillApplicants(); fillSamples(); fillContract344();
  Live333.start();
  await newSession();
}
function defaultApplicantLabel(){
  if (!META) return '신청인 확인 중';
  const pref = META.settings.forms[MODE==='collect'?'collectApplicant':'certApplicant'];
  const v = pref && pref!=='auto' && (META.vendors.find(x=>x.id===pref) || (META.forest.id===pref && META.forest));
  return v ? v.label : (MODE==='collect'?'유한회사 전주원목':'포레스트 주식회사');
}
function fillApplicants(){
  if(!META) return;
  const sel = $('#applicant'); const cur = sel.value;
  sel.innerHTML = `<option value="auto">${esc(defaultApplicantLabel())} (자동)</option>`;
  sel.insertAdjacentHTML('beforeend', `<option value="${esc(META.forest.id)}">${esc(META.forest.label)}</option>`);
  // 4.0.3 밍굴: 수집허가 신청인 목록에서 ‘업체 등록 확인’(업체 원장에 없는 이름)은 빼고 등록 업체만 보인다.
  const list = META.vendors.filter(o=>o.registered || MODE!=='collect');
  for (const o of list) sel.insertAdjacentHTML('beforeend', `<option value="${esc(o.id)}">${esc(o.label)}${o.registered?'':' (업체 등록 확인)'}</option>`);
  if ([...sel.options].some(o=>o.value===cur)) sel.value = cur;
}
function fillSamples(){
  if(!META) return;
  const sel = $('#sample'); const cur = sel.value;
  sel.innerHTML = '<option value="">거래처별 양식</option>' + META.samples.map(s=>`<option value="${esc(s.id)}">${esc(s.label)}${s.file&&META.samples.filter(x=>x.label===s.label).length>1?esc(' · '+s.file+(s.newest?' (최신)':'')):''}</option>`).join('');
  if ([...sel.options].some(o=>o.value===cur)) sel.value = cur;
}
async function newSession({keepReceipt=false}={}){
  busy('새 신청을 여는 중…');
  let j;
  try { j = await post('/api/session'); }
  catch (error) { busy(''); throw error; }
  syncReceiptDate(!keepReceipt);
  PhotoDesk.reset();
  $('#certCollector').value='';$('#certDistributor').value='';paintContract344();
  SESSION = j.session; FILES = []; LAST = null; RESULT = null; OVR = {}; MANUAL = null; MAINRULE = ''; summary();
  $('#pathIn').value='';
  Live333.mode();
  $('#fileList').innerHTML=''; $('#previewCard').classList.add('hidden'); $('#resultCard').classList.add('hidden'); $('#editCard').classList.add('hidden');
  busy(''); setStep(1);
}
function setMode(m){
  if (m !== MODE && BUSY) return;
  if (m !== MODE && SESSION) {
    $('#batch').value = '';
    $('#target').value = '';
    $('#sample').value = '';
    $('#applicant').value = 'auto';
    busy('새 신청을 여는 중…');
    newSession().catch(x=>showErr(x.message));
  }
  if(m!==MODE) clearSearch341();
  MODE = m;
  $('#drop b').textContent = m === 'collect'
    ? '공문과 재적·소반 기초자료를 넣으세요. 산지개발·숲가꾸기는 공사계약서도 읽습니다.'
    : '수집허가증과 계량데이터가 담긴 현장 폴더를 넣으세요. 계약서·세금계산서·사진도 함께 읽습니다.';
  $$('.collectOnly').forEach(e=>e.classList.toggle('hidden', m!=='collect'));
  $$('.certOnly').forEach(e=>e.classList.toggle('hidden', m!=='cert'));
  fillApplicants();
  summary();
  $$('#mode button').forEach(b=>{
    const selected = b.dataset.v === m;
    b.classList.toggle('on', selected);
    b.setAttribute('aria-pressed', String(selected));
  });
  Live333.mode();
  Live333.refresh();
  $('#certRow').style.display = m==='cert' ? '' : 'none';
  $('#previewCard').classList.add('hidden'); $('#resultCard').classList.add('hidden'); $('#editCard').classList.add('hidden');
}
function showFiles(analyze=true){
  const names=FILES.map(f=>esc(f.rel||f.name)).join(' · ');
  Live333.mode();
  $('#fileList').innerHTML = FILES.length>3 ? `<details class="case-meta"><summary>선택한 파일 ${FILES.length}개</summary>${names}</details>` : names;
  LAST = null; RESULT = null; OVR = {}; MANUAL = null; MAINRULE = ''; summary();
  $('#previewCard').classList.add('hidden'); $('#resultCard').classList.add('hidden'); $('#editCard').classList.add('hidden');
  setStep(2);
  if (analyze && FILES.length && META.settings.forms.autoAnalyze !== false) $('#analyze').click();      // 넣으면 바로 읽어서 확인 화면을 보여 준다
}
async function addFiles(list, photoKind=''){
  showErr('');
  if (BUSY) return;
  const items = [...list].filter(x=>!(x.file||x).name.startsWith('~$'));
  if(!items.length) return;
  if(photoKind && (MODE!=='cert' || !['satellite','drone'].includes(photoKind))) return;
  if(photoKind && items.some(x=>!/[.](jpe?g|png|tiff?|bmp|webp)$/i.test((x.file||x).name)))
    throw Error('사진대지는 JPG, PNG, TIFF, BMP, WebP 파일을 선택하세요. PDF는 파일 선택으로 첨부하세요.');
  // 사진대지에서 추가한 사진은 작성 후에도 현재 신청에 이어 붙인다.
  if (RESULT && !photoKind) {
    $('#target').value = '';
    $('#batch').value = '';
    await newSession();
  }
  busy(`파일 올리는 중… (0/${items.length})`);
  let n = 0;
  try {
    for (const it of items){
      const f = it.file || it; const rel = it.rel || f.webkitRelativePath || f.name;
      const reply = await api(`/api/upload?session=${SESSION}&name=${encodeURIComponent(f.name)}&rel=${encodeURIComponent(rel)}`, {method:'PUT', body:f});
      FILES.push(...reply.added);
      // 폴더로 넣은 동일 파일을 다시 골라도 경로나 파일명으로 추측하지 않는다.
      if(photoKind) PhotoDesk.select(reply.added[0]?.sha256 || reply.sha256, photoKind, SESSION);
      busy(`파일 올리는 중… (${++n}/${items.length})`);
    }
  } catch (err) {
    busy('');
    showFiles(false);
    throw err;
  }
  busy(''); showFiles();
}
function params(){
  syncReceiptDate();
  return {useOriginal:false, preserveOriginalDates:false, ...(MODE==='cert'?{...PhotoDesk.data(SESSION),...contractArgs344()}:{}), session:SESSION, mode:MODE, applicant:$('#applicant').value,
          ...(MODE==='cert'?{batch:Live333.batch(true)}:{}), target:$('#target').value, sample: MODE==='cert' ? $('#sample').value : '',
          receiptDate:$('#receipt').value, collectTerm: MODE==='collect' ? $('#term').value : ''};
}
function renderPreview(p){
  const groups = p.groups.filter(g=>g.files.length).map(g=>`<div class="grp" data-evidence="${esc(g.id)}"><h3>${esc(g.label)} (${g.files.length})</h3><ul>`+
    g.files.map(f=>`<li class="${f.inScope?'':'out'}">${esc(f.relativePath||f.name)}${f.pages?` <span class="tag">${f.pages}쪽</span>`:''}${f.sheets&&f.sheets.length?` <span class="tag">${f.sheets.length}시트</span>`:''}`+
      ` <span class="tag ${f.inScope?'':'w'}">${esc(f.scope)}</span>${f.duplicateOf?` <span class="note">동일 원본 · ${esc(f.duplicateOf)}</span>`:''}${f.error?` <span class="tag w">읽기 오류 · ${esc(f.error)}</span>`:''}</li>`).join('')+'</ul></div>').join('');
  const readErrors=p.groups.reduce((n,g)=>n+g.files.filter(f=>f.error).length,0);
  const inspect = p.inScope!==p.fileCount || readErrors>0;
  $('#preview').innerHTML = `
    <div>업무 <b>${esc(p.kindLabel)}</b> · 소재지 <b>${esc(p.site||'소재지 선택 필요')}</b> <span class="tag">${esc(p.targetWhy)}</span>${p.mode==='cert'?` · 차수 <b>${esc(p.batch||'없음')}</b>`:''}</div>
    ${p.mode==='cert'?`<div>증명 양식 <b>${esc(p.sample||'선택 필요')}</b></div>`:''}
    <div class="applicant">신청인 <b>${esc(p.applicantLabel)}</b> <span class="note">(${esc(p.applicantName||'원본 칸 없음')}${$('#applicant').value==='auto'?'':', 직접 선택'})</span><br>
      <span class="note">위임인·업체명과 일치하는 도장을 찾습니다. 작성 결과에서 날인 여부를 확인하세요.</span></div>
    ${p.mode==='cert'?contractSummary344(p):''}
    <div id="photo-desk" hidden></div>
    ${p.notes.map(n=>`<div class="note">※ ${esc(formText(n))}</div>`).join('')}
    <details class="case-meta" ${inspect?'open':''}><summary>첨부 자료 ${p.fileCount}개 · ${p.inScope}개 읽기 대상${readErrors?' · 판독 확인 '+readErrors+'개':''}</summary>${groups}</details>`;
  PhotoDesk.show(p, SESSION, ()=>{
    if(!RESULT || BUSY) return;
    $('#resultCard').classList.add('hidden');
    $('#editCard').classList.add('hidden');
    RESULT=null;
    setStep(3);
    toast('사진 구분을 변경했습니다. 다시 작성하면 새 분류가 적용됩니다.');
  });
  $('#previewCard').classList.remove('hidden');
  LAST = p;
  summary();
}
function summary(){
  const p = LAST || {};
  const rows = [
    ['mode', '업무', MODE==='collect'?'수집허가 신청':'증명신청'],
    ['site', '소재지', p.site||'—'],
    ['applicant', '신청인', p.applicantLabel||($('#applicant').value==='auto'?defaultApplicantLabel():$('#applicant').selectedOptions[0]?.text)||'—'],
    ['receipt', '접수일', $('#receipt').value||'—']
  ];
  if (MODE==='collect') rows.push(['term', '수집기간', ($('#term').selectedOptions[0]||{}).text||'—']);
  if(MODE==='cert') rows.push(['batch','증명 차수',Live333.batch(false)||($('#batch').value==='custom'?'숫자 입력 필요':'없음')],['sample','증명 양식',p.sample || $('#sample').selectedOptions[0]?.text || '거래처별 양식']);
  if(MODE==='cert'){
    const via=$('#certDistributor');
    rows.push(['contract','공급계약',via.value?'3자 · '+(contractName344('#certDistributor',true)||'유통자 입력'):'2자 계약']);
  }
  rows.push(['files', '파일', FILES.length+'개']);
  Live333.paint();
  $('#summary').innerHTML = rows.map(([info,label,value])=>
    `<dt data-info="${info}">${esc(label)}</dt><dd>${esc(value)}</dd>`).join('');
}
const CASE_FILES = [
  {kind:'xlsx', label:'엑셀 받기', suffix:/\.xls[xm]?$/i},
  {kind:'pdf', label:'PDF 받기', suffix:/\.pdf$/i}
];

// 보관함의 이전 작성본도 같은 두 가지 버튼을 사용한다. PDF가 없으면 다운로드 요청 시 생성한다.
function dlButtons(id, r={}, compact=false) {
  if (!id) return '';
  const actions=CASE_FILES.map(({kind,label})=>{
    const tip = kind==='pdf' && !r.pdfName && !r.files?.pdf ? '엑셀에서 PDF를 만들어 받습니다.' : label;
    const href='/api/download?'+new URLSearchParams({id,kind});
    return `<a class="${compact?'plain-link':'btn'} case-download" href="${esc(href)}" data-format="${kind}" title="${tip}" download>${compact?'':icon('download')}<span>${label}</span></a>`;
  }).join('');
  const error = !compact && r.pdfError && !r.files?.pdf ? `<p role="status" class="case-pdf-note">PDF를 만들지 못했습니다. ${esc(r.pdfError)} ‘PDF 받기’를 누르면 다시 시도합니다.</p>` : '';
  return `<div class="case-actions${compact?' short':''}">${actions}${error}</div>`;
}
async function receiveCaseFile(link) {
  if (link.getAttribute('aria-busy')==='true') return;
  const spec=CASE_FILES.find(f=>f.kind===link.dataset.format);
  if (!spec) return;
  const label=link.querySelector('span');
  const group=link.closest('.case-actions');
  const pdf=spec.kind==='pdf';
  link.setAttribute('aria-busy','true');
  label.textContent=pdf?'PDF 준비 중…':'엑셀 준비 중…';
  try {
    const res=await fetch(link.href, {headers:{'X-Mui':'1'},cache:'no-store'});
    if(res.status===401)showLock();
    if(!res.ok){
      const body=await res.json().catch(()=>({}));
      throw Error(body.error || '파일을 받지 못했습니다.');
    }
    const name=(res.headers.get('Content-Disposition')||'').match(/filename\*=UTF-8''([^;]+)/i)?.[1];
    const fileName=decodeURIComponent(name||'');
    if(!spec.suffix.test(fileName))throw Error('파일 형식을 확인할 수 없습니다.');
    const file=await res.blob();
    if(!file.size)throw Error('내용이 없는 파일입니다.');
    const save=document.createElement('a');
    save.download=fileName;
    save.href=URL.createObjectURL(file);
    document.body.appendChild(save);
    try{ save.click(); }
    finally{ save.remove(); setTimeout(()=>URL.revokeObjectURL(save.href),60000); }
    if(pdf){
      group.querySelector('.case-pdf-note')?.remove();
      link.title=spec.label;
    }
  } catch(e) {
    const message=e instanceof TypeError ? '프로그램 연결을 확인하고 다시 눌러 주세요.' : e.message;
    if(pdf && !group.classList.contains('short')){
      let note=group.querySelector('.case-pdf-note');
      if (!note){
        note=document.createElement('p');
        note.setAttribute('role','status');
        note.className='case-pdf-note';
        group.appendChild(note);
      }
      note.textContent=message+' ‘PDF 받기’를 누르면 다시 시도합니다.';
    }else toast(message,'bad');
  } finally {
    link.removeAttribute('aria-busy');
    label.textContent=spec.label;
  }
}
function bindCaseFiles(panel) {
  for(const link of panel.querySelectorAll('a.case-download')){
    link.onclick=event=>{ event.preventDefault(); return receiveCaseFile(link); };
  }
}
// 이전 작성본의 내부 항목명도 화면에서는 한글로만 표시한다.
function formText(value){
  return String(value??'').replaceAll('delegatorAddress','위임인 주소');
}
function formBlocks(r){
  return [...new Set((r.blocking||[]).map(x=>formText(x).trim()).filter(Boolean))];
}
function renderNeeds(r){
  const blocks = new Set(formBlocks(r));
  const needs = (r.needs||[]).filter(n=>!blocks.has(formText(n.need).trim()) || n.cells?.length);
  if (!needs.length) return '';
  return `<p><b>확인할 항목 ${needs.length}곳</b></p>`+
    needs.map(n=>`<div class="need"><b>${esc(formText(n.label||n.key))}</b> <span class="tag w">${esc(n.status)}</span>${blocks.has(formText(n.need).trim())?'':`<br>${esc(formText(n.need))}`}${n.cells&&n.cells.length?`<br><span class="note">칸: ${esc(n.cells.join(', '))}</span>`:''}</div>`).join('');
}
function sourceBadge(r){
  const s = r.source; if(!s) return '';
  return `<div class="src ${s.kind==='linked'?'linked':'auto'}"><b>${esc(s.label)}</b> · ${esc(s.detail)}</div>`;
}
function statTiles(r){
  const s = r.stats||{}; const t = (lab,v,u,sub)=>`<div class="tile"><div class="lab">${lab}</div><div class="v">${v}<span class="u">${u}</span></div>${sub?`<div class="s">${sub}</div>`:''}</div>`;
  if (r.kind==='collect'){
    const marks=[];
    const number=(label,no,day)=>{
      if(no||day)marks.push('<span><b>'+label+'</b> '+esc(no||'번호 확인 필요')+' · '+esc(day||'일자 확인 필요')+'</span>');
    };
    number('벌채·매각 최초',s.permitNo,s.permitDate);
    number('최근 시행 공문',s.latestPermitNo,s.latestPermitDate);
    if(s.purpose)marks.push('<span><b>벌채 목적</b> '+esc(s.purpose)+'</span>');
    if(s.fellingAreaM2!=null)marks.push('<span><b>벌채 면적</b> '+esc(nf(s.fellingAreaM2,2))+' ㎡</span>');
    if(s.fellingCount!=null)marks.push('<span><b>본수</b> '+esc(nf(s.fellingCount,0))+' 본</span>');
    if(s.fellingVolume!=null)marks.push('<span><b>벌채 재적</b> '+esc(nf(s.fellingVolume,2))+' ㎥</span>');
    if(s.logVolume!=null)marks.push('<span><b>원목 재적</b> '+esc(nf(s.logVolume,2))+' ㎥</span>');
    const refs=marks.length?'<div class="ref341">'+marks.join('')+'</div>':'';
    if (s.collectTotalT==null && s.fellingAreaM2==null) return refs;
    return refs+`<div class="numrow">${t('수집 면적', nf(s.collectAreaM2??s.fellingAreaM2,2), '㎡')}${t('수집 재적', nf(s.collectVolume,2), '㎥')}${t(r.source?.kind==='original'?'기존 신청량':'산출 중량', nf(s.collectTotalT,2), 't')}${t('침엽수', nf(s.collectConiferT,2), 't')}${t('활엽수', nf(s.collectBroadleafT,2), 't')}</div>`;
  }
  const w = r.verify?.weighSummary;
  const weight = Number.isFinite(w?.kg) ? w.kg.toLocaleString('ko-KR',{maximumFractionDigits:15})+' kg' : '중량 미확인';
  const balance = w?.seen==null ? '' : `<div class="note split333">계측 ${nf(w.seen)}건 중 반영 ${nf(w.included)}건 · 중복 ${nf(w.duplicate)}건 · 보류 ${nf(w.held)}건 · ${weight}${w.priorCount?' · 기존 발급신청서 '+nf(w.priorCount)+'건 포함':''}${w.review?' · 검토 필요':''}</div>`;
  const stamp=(label,no,day)=>'<span><b>'+label+'</b> '+esc(no||'확인 필요')+(day?' · '+esc(day):'')+'</span>';
  const logVolume='<span><b>원목 재적</b> '+(s.logVolume==null?'확인 필요':esc(nf(s.logVolume,2))+' ㎥')+'</span>';
  const detail=(name,val)=>'<span><b>'+name+'</b> '+esc(val||'확인 필요')+'</span>';
  const area=x=>Number.isFinite(x)?x.toLocaleString('ko-KR',{maximumFractionDigits:4})+' ㎡':'';
  const ids='<div class="ref341">'+stamp('수집 승인번호',s.approvalNo,s.approvalDate)+stamp('벌채·산림사업 번호',s.permitNo,s.permitDate)+logVolume+'</div>'+
    '<div class="ref341 permit345">'+detail('수종',s.speciesText)+detail('벌채목적',s.purpose)+detail('작업종',s.workType)+
    detail('벌채면적',area(s.fellingAreaM2))+detail('수집면적',area(s.collectAreaM2))+'</div>';
  const history=w?.historyCount?'<div class="note split333">이전 신청서 전표 '+nf(w.historyCount)+'건 · '+nf(w.historyKg/1000,2)+' t는 이번 신청량에서 제외했습니다.</div>':'';
  if (s.approvedTotalT==null && s.weighTotalT==null && s.referenceTotalT==null && s.plannedSplitTotalT==null) return ids+balance+history;
  const extra=s.approvedTotalT!=null&&s.weighTotalT!=null&&s.weighTotalT>s.approvedTotalT?`<div class="note split333">계근 실중량이 허가량보다 <b>${nf(s.weighTotalT-s.approvedTotalT,2)} t 많습니다.</b></div>`:'';
  const ref=s.referenceTotalT!=null ? `<div class="note split333">${esc(s.referenceTotalSource||'참고 수량')} ${nf(s.referenceTotalT,2)} t · 승인 자료 미확인</div>`:'';
  const split = s.plannedSplitTotalT==null?'':`<div class="note split333">수집예정량　침엽수 ${nf(s.plannedConiferT,2)} t · 활엽수 ${nf(s.plannedBroadleafT,2)} t · 합계 ${nf(s.plannedSplitTotalT,2)} t${s.permitSplitDeltaT?` <b>허가증과 ${nf(Math.abs(s.permitSplitDeltaT),2)} t 차이</b>`:''}</div>`;
  return `${ids}<div class="numrow cert-amounts">${t('허가(승인) 수량', nf(s.approvedTotalT,2), 't')}${t('이번 신청 계근량', nf(s.weighTotalT,2), 't', !balance && s.weighCount?nf(s.weighCount)+'건':'')}</div>${balance}${history}${split}${extra}${ref}`;
}
function renderNotes(r){
  const shown = new Set([...formBlocks(r),...(r.needs||[]).map(n=>formText(n.need).trim())]);
  const ns = (r.notes||[]).filter(n=>{
    const text = formText(n.text).trim();
    if(!['판독','보정','충돌','확인','검산','직접입력','수종','행수','계근','수량','근거'].includes(n.level) || shown.has(text))return false;
    shown.add(text);
    return true;
  });
  if (!ns.length) return '';
  const cls = l => (l==='충돌'||l==='판독') ? 'w' : '';
  return `<details ${ns.some(n=>n.level==='충돌'||n.level==='판독')?'open':''} style="margin:10px 0"><summary style="cursor:pointer"><b>작성 근거 ${ns.length}건</b></summary>`+
    ns.map(n=>`<div class="note" style="margin-top:5px"><span class="tag ${cls(n.level)}" style="margin-left:0">${esc(n.level)}</span> ${esc(formText(n.text))}</div>`).join('')+'</details>';
}
function showEditCard(){
  if ($('#edit').hidden) $('#editToggle')?.click();
  $('#editCard').scrollIntoView({behavior:'smooth'});
}
function blockBox(r, editable=true){
  // 이대로 내면 안 되는 문제(수량 미계산·수종 빠짐·재적 큰 차이): 맨 위에 붉게 알린다
  const b = formBlocks(r); if (!b.length) return '';
  const fix = editable && r.kind==='collect' && r.edit;
  const review = r.kind==='collect' && Number.isFinite(r.stats?.collectTotalT);
  const title=review?'수량 계산 완료 · 제출 전 확인 필요':'이대로는 제출할 수 없습니다';
  const help=review?'원문과 계산을 확인하세요.':(fix?'확인할 값은 ‘입력값 수정’에서 보완할 수 있어요.':'아래 내용을 해결한 뒤 다시 만드세요.');
  return `<div class="alertbox bad"><b>${title} (${b.length}건)</b> ${help}<ul style="margin:6px 0 0 18px">${b.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>
    ${fix?`<button class="btn sub small" style="margin-top:8px" onclick="showEditCard()">고치러 가기</button>`:''}</div>`;
}
function noQty(r){
  // 수량표를 못 읽은 건(손글씨·흐린 스캔): 0으로 끝내지 않고 직접 넣는 곳을 알려 준다
  const s = r.stats||{};
  if (r.kind!=='collect' || Number.isFinite(s.collectTotalT) || (r.blocking||[]).length) return '';
  if (!r.edit) return '<div class="alertbox warn">수량표를 확인할 수 없습니다. 수량 자료를 첨부해 다시 작성해 주세요.</div>';
  return `<div class="alertbox warn"><b>수량표를 자동으로 읽지 못했습니다.</b> 기초자료가 손글씨이거나 흐린 스캔이면 측정값을 읽을 수 없습니다. ‘입력값 수정’의 수량표에 수종·흉고직경·수고·본수를 넣고 다시 만들면 재적과 중량이 계산됩니다. <button class="btn sub small" onclick="showEditCard()">수량표 넣으러 가기</button></div>`;
}
function includedCells(info){
  if(!info)return '';
  const marks=[['main','전체주산물'],['by','전체부산물'],['totals','합계']].map(([key,label])=>{
    const cells=info[key]||[];
    if(!cells.length)return '';
    return `<span class="sum-${key}">${label} ${cells.length}칸</span>`;
  }).join('');
  if(!marks && !info.note)return '';
  return `<div class="sum-colors"><strong>${esc(info.sheet||'산입 범위')}</strong>${marks}
    ${info.note?`<small>${esc(info.note)}</small>`:''}</div>`;
}
function stampReview341(r){
  const checks=r.verify?.stampChecks||[];
  const missing=(r.notes||[]).filter(n=>n.level==='도장');
  if(!checks.length&&!missing.length)return '';
  const marks=checks.map(x=>'<span><b>'+esc(x.label)+'</b> '+esc(({서식근거:'기존 양식',기존작성본:'같은 명의의 작성본',회사원장:'업체 자료',미확인:'도장 없음'})[x.status]||x.status)+'</span>').join('');
  return '<section><h3 class="sub">날인 확인</h3><div class="ref341">'+marks+'</div>'+
    missing.map(n=>'<p class="note">'+esc(formText(n.text))+'</p>').join('')+'</section>';
}
function compare343(r){
  const docs=r.verify?.comparison||[];
  if(!docs.length) return '';
  const cell=(value,ref)=>'<td style="text-align:right">'+esc(value==null||value===''?'—':String(value))+
    (ref?'<div class="note" style="overflow-wrap:anywhere">'+esc(ref)+'</div>':'')+'</td>';
  const changes=docs.reduce((n,d)=>n+(d.fields||[]).filter(f=>f.state==='차이').length,0);
  const missing=docs.reduce((n,d)=>n+(d.fields||[]).filter(f=>f.state==='확인 필요').length,0);
  const summary=['기존 작성본과 비교', '파일 '+docs.length+'개', '차이 '+changes+'곳'];
  if(missing) summary.push('확인 필요 '+missing+'곳');
  const compared=docs.filter(d=>d.fields?.length).length;
  if(!compared) summary.splice(2,1,'비교할 수 있는 엑셀 없음');
  const fixed=r.verify?.prior416||[], kept=r.verify?.kept421||[];
  if(fixed.length) summary.push('기존 값으로 고침 '+fixed.length+'칸');
  return `<details class="case-meta" open><summary>${summary.join(' · ')}</summary>
    ${fixed.length?`<div class="fix416"><b>기존 작성본과 달라서 고친 칸</b><table><thead><tr><th>칸</th><th>자동으로 읽은 값</th><th>고친 값(기존 작성본)</th></tr></thead><tbody>${fixed.map(x=>`<tr><td>${esc(x.label)}</td><td>${esc(x.old||'빈칸')}</td><td><b>${esc(x.new)}</b></td></tr>`).join('')}</tbody></table></div>`:''}
    ${kept.length?`<div class="fix416"><b>이번 공문 값을 그대로 둔 칸</b><table><thead><tr><th>칸</th><th>이번 값</th><th>기존 작성본</th><th>이유</th></tr></thead><tbody>${kept.map(x=>`<tr><td>${esc(x.label)}</td><td><b>${esc(x.now||'빈칸')}</b></td><td>${esc(x.old)}</td><td>${esc(x.why)}</td></tr>`).join('')}</tbody></table></div>`:''}
    <div class="note">${r.kind==='cert'?'기존 증명 작성본을 함께 넣으면 허가·승인 정보, 본수, 면적, 원목 재적이 다를 때 기존 값으로 고칩니다. 계측 수량은 이번 계량 자료 그대로 쓰고, 수집 승인번호는 가장 최근 공문을 씁니다.':'기존 작성본을 함께 넣으면 허가번호·일자·기간·수허가자·작업종·수종·수집기간이 다를 때 기존 값으로 고칩니다. 수량(재적·톤)은 수량표에서 계산하므로 차이만 표시합니다.'}</div>
    ${docs.map(d=>`<div style="margin:14px 0 6px;overflow-wrap:anywhere"><b>${esc(d.file)}</b></div>
      ${(d.hints||[]).map(x=>`<div class="note">${esc(x)}</div>`).join('')}
      ${d.notice?`<div class="note">${esc(d.notice)}</div>`:`<div style="overflow:auto"><table style="width:100%;min-width:390px"><thead><tr><th>항목</th><th>이번 작성</th><th>기존 작성</th><th>결과</th></tr></thead>
        <tbody>${(d.fields||[]).map(f=>`<tr><td>${esc(f.label)}</td>${cell(f.now,f.nowRef)}${cell(f.old,f.ref)}<td style="text-align:center"><span class="tag ${f.state==='같음'?'':'w'}">${esc(f.state)}</span></td></tr>`).join('')}</tbody></table></div>`}`).join('')}
    </details>`;
}
function plotSources346(r){
  const surveys=r.verify?.surveys346||[];
  if(r.kind!=='collect'||!surveys.length) return '';
  const show=(v,p=0)=>Number.isFinite(v)?nf(v,p):'—';
  const details=surveys.map((c,i)=>{
    const items=[...new Set(c.species||[])].filter(Boolean);
    const id=c.label||String(i+1);
    const name=items.join(', ')||'수종 확인 필요';
    return '<div style="padding:10px 0;border-top:1px solid var(--line);line-height:1.65;word-break:keep-all;overflow-wrap:anywhere"><strong>소반 '+esc(id)+'　'+esc(name)+'</strong>'+
      '<div>측정 '+show(c.rows)+'행 · '+show(c.count,Number.isInteger(c.count)?0:2)+'본'+(c.plot==null?'':' · 표준지 '+show(c.plot,2)+'㎡')+'</div>'+
      '<div>벌채 '+show(c.area,2)+'ha · '+show(c.trees)+'본 · '+show(c.volume,2)+'㎥</div>'+
      '<div class="note">'+esc(c.ref||'입력값')+' → '+esc(c.sheet)+'</div></div>';
  }).join('');
  const rule={none:'일반 벌채 · 부산물',pine:'재선충 · 대상 소나무류 주산물과 전 수종 부산물',all:'산불피해목 · 주산물과 부산물'}[r.edit?.mainRuleUsed];
  return '<details class="case-meta"><summary>소반별 산출 근거 · '+surveys.length+'개 소반 · '+surveys.reduce((s,c)=>s+c.rows,0)+'행'+(rule?' · '+rule:'')+'</summary>'+details+'</details>';
}
function renderResult(r){
  RESULT = r;
  const details=[r.applicant,r.kind==='cert'?r.batch:'', r.verify?.pdfPages ? 'PDF '+nf(r.verify.pdfPages)+'쪽' : ''].filter(Boolean);
  $('#result').innerHTML = `<b class="case-name">${esc(r.xlsxName)}</b><div class="note">${esc(details.join(' · '))}</div>
    ${blockBox(r)}${noQty(r)}${dlButtons(r.id,r)}
    ${statTiles(r)}${renderNeeds(r)}${stampReview341(r)}${Insights.media(r)}${sourceBadge(r)}
    ${compare343(r)}${includedCells(r.verify?.summaryHighlights)}`;   // 4.0.16: 작성 근거·소반별 산출 근거 목록은 화면에서 뺌
  bindCaseFiles($('#result'));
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
      <label class="f">임·소반<input type="text" data-c="label" value="${v(c.label)}"></label>
      <label class="f">면적(ha)<input type="text" data-c="areaHa" value="${v(c.areaHa)}"></label>
      <label class="f">표준지 면적(㎡)<input type="text" data-c="plotM2" value="${v(c.plotM2)}"></label>
      <label class="f">수리(허가) 재적(㎥)<input type="text" data-c="volume" value="${v(c.volume)}"></label>
      <label class="f">수리(허가) 본수<input type="text" data-c="count" value="${v(c.count)}"></label>
      <label class="f">임령<input type="text" data-c="age" value="${v(c.age)}"></label>
      <label class="f">평균 흉고(㎝)<input type="text" data-c="dbh" value="${v(c.dbh)}"></label>
      <label class="f">평균 수고(m)<input type="text" data-c="height" value="${v(c.height)}"></label>
      <label class="f">벌채종<input type="text" data-c="workType" list="wtList" value="${v(c.workType)}"></label>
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
    <h3 class="sub" style="margin-top:0">서류에 적힌 값</h3>
    <div class="editgrid">${e.fields.map(f=>`<label class="f ${f.key==='site'||f.key==='speciesText'||f.key==='delegatorAddress'?'wide':''}" title="${esc(formText(f.need))}"><span>${esc(formText(f.label||f.key))}${tagOf(f)}</span>
      ${f.options ? `<select data-ov="${f.key}" data-orig="${esc(f.value)}">${f.value&&!f.options.includes(f.value)?`<option>${esc(f.value)}</option>`:''}${f.value?'':'<option value=""></option>'}${f.options.map(o=>`<option ${o===f.value?'selected':''}>${esc(o)}</option>`).join('')}</select>`
                  : `<input type="text" data-ov="${f.key}" data-orig="${esc(f.value)}" value="${esc(f.value)}">`}
      ${f.choices&&f.choices.length>1 ? `<span class="picks"><span class="note" style="margin:0">원본과 같은 이름:</span>${f.choices.map(c=>`<button type="button" class="btn sub small" data-pick="${f.key}" data-val="${esc(c)}">${esc(c)}</button>`).join('')}</span>` : ''}</label>`).join('')}</div>
    <h3 class="sub">주산물 합산 <span class="note" style="font-weight:400">첨부 원본의 수종별 계산과 이번 수집 범위를 확인하세요.</span></h3>
    <div class="editgrid"><label class="f wide"><span>수집 예정량 기준${e.mainRuleUsed?` <span class="note" style="margin:0">(이번에 쓴 기준: ${esc(({none:'부산물만',pine:'재선충',all:'산불 피해목',source:'첨부 원본 기준'})[e.mainRuleUsed]||e.mainRuleUsed)})</span>`:''}</span>
      <select id="mainRule" data-orig="${esc(e.mainRule||'auto')}">
        ${[['auto','자동 (첨부 원본·벌채목적·공문 확인)'],['none','부산물만 (수확·수종갱신·숲가꾸기 등)'],['pine','재선충 · 소나무·잣나무·곰솔(해송)만 주산물과 부산물 합산'],['all','산불피해목 · 모든 수종 주산물과 부산물 합산']].map(([k,t])=>`<option value="${k}" ${k===(e.mainRule||'auto')?'selected':''}>${t}</option>`).join('')}
      </select></label></div>
    <h3 class="sub">수량표 (소반별 측정행) <span class="note" style="font-weight:400">손글씨 기초자료처럼 자동으로 못 읽은 표는 여기에 넣습니다. 소반마다 수량표 시트가 따로 만들어지고 집계표에 합쳐집니다</span></h3>
    <div id="comps">${e.comps.map((c,i)=>compHtml(c,i,e)).join('')}</div>
    <datalist id="spList">${(e.species||[]).map(s=>`<option value="${esc(s)}">`).join('')}</datalist>
    <datalist id="wtList"><option value="모두베기"><option value="솎아베기"><option value="골라베기"><option value="모수작업"><option value="수종갱신"></datalist>
    <div class="bar" style="margin-top:14px"><button class="btn" id="regen">${icon('edit')}고친 값으로 다시 만들기</button><button class="btn sub" id="addComp">${icon('plus')}소반 추가</button>
      <button class="btn ghost" id="editReset">자동으로 읽은 값으로 되돌리기</button><span class="busy" id="editBusy"></span></div>
    <p class="note">수정본은 보관함에 새로 저장됩니다.</p>`;
  const edit = $('#edit');
  let toggle=$('#editToggle');
  if (!toggle){
    toggle=document.createElement('button');
    toggle.id='editToggle';
    toggle.type='button';
    toggle.className='btn sub small';
    toggle.setAttribute('aria-controls','edit');
    card.querySelector('h2').appendChild(toggle);
  }
  const expand=state=>{
    edit.hidden=!state;
    toggle.setAttribute('aria-expanded',String(state));
    toggle.textContent=state?'접기':'입력값·수량표 펼치기';
  };
  toggle.onclick=()=>expand(edit.hidden);
  expand(!!r.needs?.length || !!r.blocking?.length || !r.stats?.collectTotalT);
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
    renderPreview(r.preview);
    renderResult(r);
    toast(r.pdfName || r.files?.pdf ? '엑셀과 PDF를 보관함에 저장했습니다.' : '엑셀을 저장했습니다. PDF는 작성 결과에서 다시 받을 수 있습니다.');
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
let archiveRequest = 0, detailRequest = 0;
async function loadArchive(openId){
  const seq = ++archiveRequest;
  ++detailRequest;
  const q = new URLSearchParams({vendor:$('#aVendor').value, site:$('#aSite').value, kind:$('#aKind').value});
  const j = await api('/api/archive?'+q);
  if (seq !== archiveRequest || CUR !== 'archive') return;
  const year = $('#aYear');
  const savedYear = item => RecordYears.fromDate(item.savedAt);
  const requested = typeof openId === 'string' && j.items.find(item=>item.id===openId);
  const preferred = requested ? savedYear(requested)||'unknown' : year.options.length ? year.value : 'current';
  RecordYears.fill(year,j.items.map(savedYear),preferred);
  const items = j.items.filter(item=>RecordYears.matches(savedYear(item),year.value));
  SEL = new Set();
  $('#aConfirm').classList.add('hidden');
  $('#arcDetailCard').classList.add('hidden');
  if (year.value === 'past' && items.length){
    $('#arcList').innerHTML = '<table>'+RecordYears.summary(items,[],savedYear)+'</table>';
    RecordYears.bind($('#arcList'), year);
    selInfo();
    return;
  }
  $('#arcList').innerHTML = items.length ? `<div class="scroll tall"><table><tr><th style="width:34px"><input type="checkbox" id="aAll" title="모두 선택"></th><th>업체</th><th>소재지</th><th>업무</th><th>차수</th><th>신청인</th><th class="n">수량(t)</th><th>저장일</th><th></th></tr>`+
    items.map(i=>{ const s = i.stats||{}; const t = i.kind==='collect' ? s.collectTotalT : s.approvedTotalT;
      return `<tr data-id="${esc(i.id)}"><td><input type="checkbox" class="aChk" value="${esc(i.id)}"></td><td>${esc(i.vendor)}</td><td>${esc(i.site)}</td><td>${esc(i.kindLabel)}</td><td>${esc(i.batch)}</td><td>${esc(i.applicant)}</td><td class="n">${t!=null?nf(t,2):'-'}</td><td class="nw">${esc(i.savedAt)}</td>
      <td class="act"><div class="case-tools">${dlButtons(i.id,i,true)}<button class="btn sub small" data-open="${esc(i.id)}">상세</button></div></td></tr>`; }).join('')+'</table></div>' : '<div class="empty"><b>조건에 맞는 보관 자료가 없습니다.</b></div>';
  bindCaseFiles($('#arcList'));
  $$('#arcList [data-open]').forEach(b=>b.onclick=()=>openCase(b.dataset.open).catch(x=>showErr(x.message)));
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
  const seq=++detailRequest;
  const r = await api('/api/case?id='+encodeURIComponent(id));
  if (seq!==detailRequest || CUR!=='archive') return;
  const attachments = r.attachments || [];
  $('#arcDetail').innerHTML = `<h2>${esc([r.kindLabel,r.site,r.batch].filter(Boolean).join(' · '))}</h2>
    <div>업체 <b>${esc(r.vendor)}</b> · 신청인 <b>${esc(r.applicant)}</b> · ${esc(r.savedAt)}</div>
    ${blockBox(r,false)}${dlButtons(id,r)}${renderNeeds(r)}
    ${statTiles(r)}${Insights.media(r)}${sourceBadge(r)}${compare343(r)}${includedCells(r.verify?.summaryHighlights)}
    ${attachments.length?`<details class="case-meta"><summary>첨부 자료 ${attachments.length}개</summary><ul>${attachments.map(a=>`<li>${esc(a.name)}</li>`).join('')}</ul></details>`:''}
    ${r.excluded?.length?`<p class="note">제외한 파일 ${r.excluded.map(x=>esc(x.name)+' ('+esc(x.scope)+')').join(', ')}</p>`:''}
    `;
  bindCaseFiles($('#arcDetail'));
  $('#arcDetailCard').classList.remove('hidden'); $('#arcDetailCard').scrollIntoView({behavior:'smooth'});
}

// ---------------------------------------------------------------- 현장 통계 · 자료 폴더
let STATS = null;
let statsRequest = 0;
async function loadStats(arg = {}){
  const seq = ++statsRequest;
  const data = await api('/api/stats');
  if (seq !== statsRequest || CUR !== 'stats') return;
  STATS = data;
  const year = $('#stYear');
  const savedYear = year.options.length ? year.value : 'current';
  RecordYears.fill(year, data.rows.map(RecordYears.year), arg.year ?? savedYear);
  const sel = $('#stVendor'), cur = arg.year == null ? sel.value : '';
  if (arg.year != null) {
    $('#stKind').value = '';
    $('#stQ').value = '';
  }
  const names = [...new Set(STATS.rows.map(r=>r.vendor||r.applicant||'업체 미지정'))].sort();
  sel.innerHTML = '<option value="">전체</option>' + names.map(n=>`<option>${esc(n)}</option>`).join('');
  if (names.includes(cur)) sel.value = cur;
  drawStats();
}
function drawStats(){
  if (!STATS) return;
  const year = $('#stYear').value, vf = $('#stVendor').value, kf = $('#stKind').value;
  const q = $('#stQ').value.replace(/\s/g,'').toLowerCase();
  const rs = STATS.rows.filter(r=>RecordYears.matches(RecordYears.year(r),year) &&
      (!vf || (r.vendor||r.applicant||'업체 미지정')===vf) && (!kf || r.kind===kf) &&
      (!q || ((r.site||'')+(r.permitNo||'')+(r.holder||'')).replace(/\s/g,'').toLowerCase().includes(q)));
  $('#stXlsx').href = '/api/stats.xlsx?'+new URLSearchParams({year,vendor:vf,kind:kf,q});
  const included = rs.filter(r=>!r.excludedReason);
  const hidden = rs.length - included.length;
  $('#stExcluded').classList.toggle('hidden', !hidden);
  $('#stExcluded').textContent = hidden ? '합계 제외 '+nf(hidden)+'건 · 동일 현장과 차수에 수량 또는 기간이 다른 원본이 있습니다.' : '';
  const sum = field => {
    const values = included.map(r=>r[field]).filter(Number.isFinite);
    return values.length ? values.reduce((a,x)=>a+x,0) : null;
  };
  const metrics = [
    ['벌채면적','areaM2','㎡',2], ['수집재적','volume','㎥',2], ['수집 신청 중량','totalT','t',2],
    ['침엽수','coniferT','t',2], ['활엽수','broadleafT','t',2], ['계근','weighT','t',2]
  ];
  const tile = (lab,v,u)=>`<div class="tile"><div class="lab">${lab}</div><div class="v">${v}<span class="u">${u}</span></div></div>`;
  $('#stTot').innerHTML = tile('작성·제출본', nf(rs.length), '건') +
    metrics.filter(([,key])=>!kf || (kf==='증명신청')===(key==='weighT')).map(([name,key,unit,digits])=>tile(name,nf(sum(key),digits),unit)).join('');
  Insights.drawSites(rs);
  $('#stColumns').classList.toggle('hidden', year==='past'||!rs.length);
  $('#stCaption').textContent=year==='past'?'연도별 통계':'상세 내역 · '+nf(rs.length)+'건';
  const host = $('#stList');
  host.classList.toggle('past',year==='past');
  if (!rs.length){
    host.innerHTML = '<div class="empty"><b>조건에 맞는 자료가 없습니다.</b></div>';
    return;
  }
  if (year === 'past'){
    const columns = metrics.filter(([,key])=>!kf || (kf==='증명신청')===(key==='weighT')).map(([label,key,unit,digits])=>[label+' ('+unit+')',r=>r.excludedReason ? null : r[key],digits]);
    columns.push(['합계 제외(건)',r=>r.excludedReason?1:0,0]);
    host.innerHTML = '<table>'+RecordYears.summary(rs,columns)+'</table>';
    RecordYears.bind(host,$('#stYear'));
    return;
  }
  const original = r => {
    if (r.id) return dlButtons(r.id,r,true);
    if (r.fileKey) return `<button class="plain-link" data-original="${esc(r.fileKey)}">원본 받기</button>`;
    return '—';
  };
  host.innerHTML = `<table><tr><th>출처</th><th>업무</th><th>차수</th><th>현장</th><th>신청인</th><th>현장 업체</th><th>수임인</th><th>유통/공급처</th><th>수허가자</th><th>허가번호</th><th class="n">면적㎡</th><th class="n">재적㎥</th><th class="n">수집 신청(t)</th><th class="n">증명 허가(t)</th><th class="n">침엽t</th><th class="n">활엽t</th><th>기간</th><th class="n">계근t</th><th>기준일</th></tr>` +
    rs.map(r=>`<tr><td>${esc(r.source)}<br>${original(r)}${r.excludedReason?`<br><span class="tag w" title="${esc(r.excludedReason)}">합계 제외</span>`:''}</td><td>${esc(r.kind)}</td><td>${esc(r.batch||'')}</td><td>${esc(r.site)}</td><td>${esc(r.applicant)}</td><td>${esc(r.vendor)}</td><td>${esc(r.delegate)}</td><td>${esc(r.supplier)}</td><td>${esc(r.holder)}</td><td>${esc(r.permitNo)}</td><td class="n">${fmt(r.areaM2,2)}</td><td class="n">${fmt(r.volume)}</td><td class="n">${fmt(r.totalT)}</td><td class="n">${fmt(r.approvedT)}</td><td class="n">${fmt(r.coniferT)}</td><td class="n">${fmt(r.broadleafT)}</td><td>${esc(r.period)}</td><td class="n">${fmt(r.weighT,2)}</td><td>${esc(r.date||'—')}<br><small>${esc(r.dateBasis)}</small></td></tr>`).join('') + '</table>';
  bindCaseFiles(host);
  Reports.bindFiles(host,'files');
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

// ---------------------------------------------------------------- 4.0.4 원본 허가증·등록증 (밍굴 12-16 07:38)
let PERM404=null;
function permSize404(b){ if(b==null) return ''; return b>=1048576 ? (b/1048576).toFixed(1)+'MB' : Math.max(1,Math.round(b/1024))+'KB'; }
function drawPermits404(){
  const host=$('#permList404'); if(!host) return;
  const j=PERM404; if(!j){ host.innerHTML=''; return; }
  const q=($('#permQ404').value||'').replace(/\s+/g,'').toLowerCase();
  const hit=it=>!q || (it.name+it.kind+(it.sub||'')+(it.vendor||'')).replace(/\s+/g,'').toLowerCase().includes(q);
  const groups=(j.groups||[]).map(g=>({...g, shown:g.items.filter(hit)})).filter(g=>g.shown.length);
  const missing=(j.missingFolders||[]).length ? `<div class="alertbox">허가증 폴더를 찾지 못했습니다: ${(j.missingFolders||[]).map(esc).join(', ')}</div>` : '';
  if(!(j.groups||[]).length){
    host.innerHTML = missing + `<div class="alertbox">허가증 폴더를 찾지 못했습니다. 아래 ‘허가증 폴더 바꾸기’에서 폴더를 넣어 주세요.</div>`;
    return;
  }
  const row=it=>`<tr><td><span class="perm404-kind" data-k="${esc(it.kind)}">${esc(it.kind)}</span></td>`+
    `<td class="perm404-name">${it.vendor?`<b>${esc(it.vendor)}</b> · `:''}${esc(it.name)}${it.sub&&!it.vendor?`<small>${esc(it.sub)}</small>`:''}</td>`+
    `<td class="perm404-date">${esc(it.date||'')}<small>${esc(it.ext.toUpperCase())} · ${permSize404(it.size)}</small></td>`+
    `<td class="perm404-act">${it.view?`<a class="btn sub" href="/api/permits404/view?id=${encodeURIComponent(it.id)}" target="_blank" rel="noopener">보기</a>`:''}`+
    `<button class="btn sub" data-perm-open="${esc(it.id)}">열기</button><button class="plain-link" data-perm-dir="${esc(it.id)}">폴더</button></td></tr>`;
  host.innerHTML = missing + permStats420(j) + groups.map(g=>`<div class="perm404-group"><div class="perm404-gh"><h3>${esc(g.name)}</h3><span>${nf(g.shown.length)}개${g.shown.length!==g.items.length?` / ${nf(g.items.length)}개`:''}</span>`+
      `${g.folder?`<button class="plain-link" data-perm-dir="${esc(g.items[0].id)}">폴더 열기</button>`:''}</div>`+
      `<table class="perm404-table"><tbody>${g.shown.map(row).join('')}</tbody></table></div>`).join('')
    + (groups.length ? '' : '<div class="note">찾는 이름의 파일이 없습니다.</div>')
    + ((j.vendorMissing||[]).length ? `<p class="note">원목생산업 등록증 파일을 자료 폴더에서 찾지 못한 업체: ${(j.vendorMissing||[]).map(esc).join(', ')}</p>` : '')
    + (j.libraryBusy ? '<p class="note">자료 폴더를 처음 읽는 중이라 업체 등록증은 잠시 뒤 “새로 읽기”를 누르면 나옵니다.</p>' : '');
}
function permStats420(j){
  // 4.0.20: 허가증 원본 통계(종류별 · 묶음별 · 최근 30일)
  const all=(j.groups||[]).flatMap(g=>g.items.map(it=>({...it,group:g.name})));
  if(!all.length) return '';
  const cnt=key=>{ const m={}; all.forEach(it=>{ const k=it[key]||'기타'; m[k]=(m[k]||0)+1; }); return Object.entries(m).sort((a,b)=>b[1]-a[1]); };
  const kinds=cnt('kind'), groups=cnt('group');
  const cut=new Date(Date.now()-30*864e5).toISOString().slice(0,10);
  const recent=all.filter(it=>(it.date||'')>=cut).length, pdf=all.filter(it=>it.view).length;
  const pal=['#2563a8','#2f9a6b','#d9822b','#8e6cc0','#c24f5d','#2a9d9f','#b5a46f','#6b7a8c'];
  const bars=(rows)=>{ const mx=Math.max(1,...rows.map(r=>r[1])); return rows.slice(0,8).map(([n,v],i)=>`<div class="p420-r"><b>${esc(n)}</b><span class="trk"><i style="width:${(v/mx*100).toFixed(1)}%;background:${pal[i%pal.length]}"></i></span><em>${nf(v)}개</em></div>`).join(''); };
  const tile=(l,v,c)=>`<div class="a4-tile" style="--c:${c}"><span>${l}</span><b>${v}</b></div>`;
  return `<div class="p420"><div class="a4-tiles">${tile('원본 파일',nf(all.length)+'개','#24303d')}${tile('바로 보기 가능(PDF·그림)',nf(pdf)+'개','#2563a8')}${tile('묶음',nf(groups.length)+'개','#2f9a6b')}${tile('최근 30일 추가',nf(recent)+'개','#d9822b')}</div>
    <div class="p420-c"><div><h3>종류별</h3>${bars(kinds)}</div><div><h3>묶음별</h3>${bars(groups)}</div></div></div>`;
}
async function loadPermits404(refresh){
  const j = await api('/api/permits404'+(refresh?'?refresh=1':''));
  PERM404=j;
  $('#permStat404').textContent = `파일 ${nf(j.count)}개 · ${j.auto?'바탕화면 허가증 폴더':'지정한 허가증 폴더'} · ${j.built||''}`;
  if(document.activeElement!==$('#permDirs404')) $('#permDirs404').value = j.auto ? '' : (j.folders||[]).join('\n');
  drawPermits404();
  return j;
}
function wirePermits404(){
  const host=$('#permList404'); if(!host || host.dataset.wired) return;
  host.dataset.wired='1';
  $('#permQ404').oninput = drawPermits404;
  $('#permRefresh404').onclick = async ()=>{ try{ await loadPermits404(true); toast('허가증 폴더를 다시 읽었습니다.'); }catch(x){ showErr(x.message); } };
  $('#permSave404').onclick = async ()=>{
    try{
      const folders=$('#permDirs404').value.split('\n').map(x=>x.trim()).filter(Boolean);
      PERM404 = await post('/api/permits404/folders',{folders});
      $('#permDirs404').value = PERM404.auto ? '' : (PERM404.folders||[]).join('\n');
      $('#permStat404').textContent = `파일 ${nf(PERM404.count)}개 · ${PERM404.auto?'바탕화면 허가증 폴더':'지정한 허가증 폴더'} · ${PERM404.built||''}`;
      drawPermits404(); toast('허가증 폴더를 저장했습니다.');
    }catch(x){ showErr(x.message); }
  };
  host.addEventListener('click', async e=>{
    const b=e.target.closest('[data-perm-open],[data-perm-dir]'); if(!b) return;
    const id=b.dataset.permOpen||b.dataset.permDir;
    b.disabled=true;
    try{ await post('/api/permits404/open',{id, folder:!!b.dataset.permDir}); toast(b.dataset.permDir?'탐색기에서 폴더를 열었습니다.':'PC 프로그램으로 열었습니다.'); }
    catch(x){ showErr(x.message); }
    finally{ b.disabled=false; }
  });
}

// ---------------------------------------------------------------- 연결
let fieldSeq341=0;
function clearSearch341(){
  ++fieldSeq341;
  const box=$('#fieldMatches341');
  if(box) box.replaceChildren();
  if($('#fieldQuery341'))$('#fieldQuery341').value='';
}
async function searchField341(){
  if(BUSY)return;
  const out=$('#fieldMatches341'),mode=MODE,seq=++fieldSeq341;
  const q=$('#fieldQuery341').value.trim();
  if(q.length<2){out.textContent='리·동 이름이나 지번, 업체명을 입력하세요.';return;}
  out.textContent='현장 폴더를 찾는 중입니다.';
  try{
    const data=await post('/api/field-search',{mode,q});
    if(seq!==fieldSeq341||mode!==MODE)return;
    out.innerHTML='<p class="note">'+(data.total?'현장 '+data.total+'곳'+(data.total>data.items.length?' · '+data.items.length+'곳 표시':'')+(mode==='cert'?' · 차수를 확인하고 폴더를 선택하세요.':' · 현장 폴더를 선택하세요.'):'일치하는 폴더가 없습니다. 지번만 입력하거나 폴더 선택을 이용하세요.')+(data.denied?' · 접근하지 못한 경로 '+data.denied+'곳':'')+'</p>';
    for(const item of data.items){
      const b=document.createElement('button');
      b.type='button'; b.className='match341';
      b.innerHTML='<b>'+esc(item.label)+'</b><span>'+esc(item.status)+' · 파일 '+item.count+'개'+(item.files?' · '+esc(item.files):'')+'</span>';
      b.onclick=async()=>{
        if(BUSY||mode!==MODE||seq!==fieldSeq341)return;
        if(FILES.length&&!RESULT&&!await confirmBox('현재 첨부 목록을 비우고 선택한 폴더로 새로 작성할까요?', '현장 변경'))return;
        if(BUSY||mode!==MODE||seq!==fieldSeq341)return;
        try{
          if(FILES.length || RESULT){
            await newSession({keepReceipt:true});
            $('#target').value='';$('#batch').value='';$('#batchNumber').value='';
          }
          clearSearch341();
          $('#pathIn').value=item.path;
          await $('#pathAdd').onclick();
        }catch(err){busy('');showErr(err.message);}
      };
      out.appendChild(b);
    }
  }catch(err){if(seq===fieldSeq341)out.textContent=err.message;}
}
function wireForms(){
  if($('#fieldFind341')){
    $('#fieldFind341').onclick=searchField341;
    $('#fieldQuery341').onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();searchField341();}};
  }
  $$('#mode button').forEach(b=>b.onclick=()=>setMode(b.dataset.v));
  for(const id of ['#batch','#batchNumber','#target','#applicant','#term','#certCollector','#certDistributor','#certCollectorName','#certDistributorName']){
    $(id).addEventListener('change',()=>{
      if(id==='#certCollector'||id==='#certDistributor')paintContract344();
      if(id==='#batch') $('#batchNumber').value='';
      Live333.mode();
      if(id!=='#term') Live333.invalidate();
      summary();
    });
  }
  for(const id of ['#certCollectorName','#certDistributorName']){
    $(id).addEventListener('input',()=>{Live333.invalidate();summary();});
  }
  $('#pickFiles').onclick = ()=>$('#files').click();
  $('#pickDir').onclick = ()=>$('#dir').click();
  for(const [kind,part] of [['satellite','Satellite'],['drone','Drone']]){
    const input=$('#photo'+part);
    $('#pick'+part).onclick=()=>input.click();
    input.onchange=()=>{
      const selected=Array.from(input.files);
      input.value='';
      addFiles(selected,kind).catch(x=>showErr(x.message));
    };
  }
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
  $('#reset').onclick = ()=>{
    clearSearch341(); showErr('');
    for(const field of ['batch','target','sample','pathIn']) $('#'+field).value='';
    $('#applicant').value='auto';
    fillApplicants();
    newSession().catch(x=>showErr(x.message));
  };
  $('#sample').onchange=()=>{
    Live333.invalidate();
    summary();
    if(FILES.length) setStep(2);
  };
  $('#sampleFile').onchange = async e=>{
    const f = e.target.files[0]; if(!f) return;
    showErr(''); busy('양식을 등록하는 중…');
    try { const j = await api(`/api/sample?name=${encodeURIComponent(f.name)}`,{method:'PUT',body:f}); if(!META.samples.some(s=>s.id===j.id)) META.samples.push({id:j.id,label:j.label}); fillSamples(); $('#sample').value=j.id; $('#sample').onchange(); toast(j.reused?'같은 양식이 있어 기존 등록본을 선택했습니다.':'증명 양식을 등록했습니다.'); }
    catch(x){ showErr(x.message); } finally { busy(''); e.target.value=''; }
  };
  $('#stColumns').onclick=()=>{
    const expanded=$('#stList').classList.toggle('wide');
    $('#stList').scrollLeft=0;
    $('#stColumns').setAttribute('aria-pressed', String(expanded));
    $('#stColumns').textContent=expanded?'핵심 항목만 보기':'전체 항목 보기';
  };
  $('#stReset').onclick=()=>{
    $('#stYear').value='current';
    for(const id of ['stVendor','stKind','stQ']) $('#'+id).value='';
    drawStats();
  };
  $('#stYear').onchange = drawStats;
  $('#stPastCollect').onclick = ()=>go('browse',{kind:'collect',year:'past'});
  $('#stPastCert').onclick = ()=>go('browse',{kind:'cert',year:'past'});
  $('#stVendor').onchange = drawStats; $('#stKind').onchange = drawStats; $('#stQ').oninput = drawStats;
  $('#aDelete').onclick = askDelete;
  $('#libSave').onclick = async ()=>{ $('#libBusy').textContent='폴더를 읽는 중… (처음엔 1~2분 걸릴 수 있습니다)';
    try { await loadLib(true, $('#libFolders').value.split('\n')); toast('자료 폴더를 다시 읽었습니다.'); } catch(x){ showErr(x.message); } finally { $('#libBusy').textContent=''; } };
  $('#receipt').onchange = ()=>{
    manualReceipt=!!$('#receipt').value;
    syncReceiptDate();
    summary();
  };
  $('#term').onchange = summary;
  $('#aSearch').onclick = ()=>loadArchive().catch(x=>showErr(x.message));
  $('#aYear').onchange = $('#aSearch').onclick;
  setMode('collect');
}
page('forms', {el:'pageNew', title:'서류 작성', sub:'수집허가 신청서 · 증명 발급신청서', icon:'doc', load:async arg=>{
  Live333.refresh();
  if(arg?.siteKey)return chooseSite(arg.siteKey);
  if(arg!=='collect' && arg!=='cert')return;
  if(BUSY) return toast('현재 자료 처리가 끝나면 새 신청을 열 수 있습니다.');
  if(FILES.length && !RESULT && !await confirmBox('현재 작성 중인 첨부 목록을 비우고 새 신청을 열까요?', '새 신청'))return;
  $('#target').value='';
  $('#batch').value='';
  $('#sample').value='';
  $('#applicant').value='auto';
  syncReceiptDate(true);
  if(arg===MODE) await newSession();
  setMode(arg);
}});
page('archive', {el:'pageArc', title:'보관함', sub:'업체 / 소재지 / 업무 / 차수별 작성 기록', icon:'archive', load:loadArchive});
page('stats', {el:'pageStat', title:'현장 통계', sub:'현장별 톤수·재적·신청업체·유통자', icon:'bars', load:loadStats});
page('library', {el:'pageLib', title:'서식·등록증 찾기', sub:'원본 허가증·등록증 바로 보기 · 과거 작성본·도장 찾기', icon:'folder', load:()=>{ wirePermits404(); loadPermits404(false).catch(x=>showErr(x.message)); return loadLib(false); }});
