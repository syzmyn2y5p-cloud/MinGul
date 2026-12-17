/* 3.3 빠른 작업. 사용자 선택으로만 저장하며, 클립보드를 읽거나 원본을 수정하지 않는다. */
(()=>{
'use strict';
const el=s=>document.getElementById(s), tabs={recent:'최근 작업',favorites:'즐겨찾기',preview:'파일 비교',clips:'문구 보관함'};
const formsKeys=['applicant','receipt','term','batch','batchNumber','target','sample','certCollector','certDistributor','certCollectorName','certDistributorName'];
const labels={collect:'수집허가 신청',cert:'증명서 신청'};
const safeText=v=>String(v??'').slice(0,2000);
const active=()=>!!(META&&LOCKINFO?.unlocked&&el('lock')?.classList.contains('hidden'));
const profile=()=>String(META?.settings?.profile?.name||'');
const stamp=t=>new Intl.DateTimeFormat('ko-KR',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}).format(new Date(t));
const displayName=path=>String(path).split('\\').filter(Boolean).pop()||path;
const normalize=path=>String(path).replace(/\\+$/,'').toLowerCase();
const secret=t=>/(?:\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{16,}|(?:api[_ -]?key|password|비밀번호|인증번호)\s*[:=]\s*\S+|-----BEGIN [^\n]*PRIVATE KEY|\d{6}[- ]?[1-8]\d{6}\b)/i.test(t);
let tab='recent', state=null, seq=0, owner='', pending=Promise.resolve(), pageTimer,searchTimer;
const dialog=document.createElement('dialog');
dialog.id='quick33';dialog.setAttribute('aria-label','빠른 작업');
document.body.append(dialog);
const q=s=>dialog.querySelector(s);
const valid=(ticket)=>dialog.open&&active()&&profile()===owner&&ticket===seq;
const msg=(s,bad=false)=>{const n=q('.q-msg');if(n){n.textContent=s;n.classList.toggle('q-error',bad)}};
function btn(op,title,props='',iconName=''){
  return '<button type="button" class="btn sub small" data-q="'+op+'" '+props+'>'+(iconName?icon(iconName):'')+esc(title)+'</button>';
}
const local=async (name,body)=>{
  if(!active()||profile()!==name)throw Error('잠금과 현재 사용자를 확인하세요.');
  const res=await fetch('/api/quick33',{method:'POST',headers:{'Content-Type':'application/json','X-Mui':'1'},body:JSON.stringify({...body,profile:name}),cache:'no-store'});
  const r=await res.json().catch(()=>({}));
  if(res.status===401&&r.locked)showLock();
  if(!active()||profile()!==name)throw Error('사용자가 바뀌었습니다.');
  if(!res.ok||r.error||!r.ok)throw Object.assign(Error(r.error||'빠른 작업을 저장할 수 없습니다.'),{status:res.status});
  return r;
};
function clean(data){
  const array=k=>Array.isArray(data?.[k])?data[k].filter(x=>x&&typeof x==='object'):[];
  return {...data,recent:array('recent').slice(0,12),favorites:array('favorites').slice(0,40),clips:array('clips').slice(0,40),drafts:array('drafts').slice(0,6)};
}
// 두 창이 동시에 편집하면 최신 데이터를 다시 받아 해당 작업만 반영한다.
function update(edit){
  const name=profile();
  const job=async()=>{
    for(let attempt=0;attempt<2;attempt++){
      const r=await local(name,{action:'get'});
      const data=clean(r.data);
      if(!edit)return data;
      edit(data);
      try{
        const next=await local(name,{action:'set',rev:r.rev,data});
        return clean(next.data||data);
      }catch(err){if(err.status!==409||attempt)throw err}
    }
  };
  const result=pending.then(job);
  pending=result.catch(()=>{});
  return result;
}
const note=(text,bad=false)=>{
  const n=el('q33DraftNote');
  if(n){n.textContent=text;n.classList.toggle('q-error',bad)}
};
const draftKey=()=>MODE+'-'+SESSION;
let draftTimer, buffered, lastInput='';
function flush(){
  clearTimeout(draftTimer);
  const v=buffered;buffered=null;
  if(!v||v.name!==profile()||!active())return;
  const {row}=v;
  update(s=>{s.drafts=[row,...s.drafts.filter(x=>x.key!==row.key)].slice(0,6)})
    .then(()=>{if(row.key===draftKey()&&!buffered)note('입력값 임시저장 · '+stamp(row.time))})
    .catch(()=>{if(active())note('임시저장 실패 · 다시 입력하세요.',true)});
}
function draft(){
  if(!active()||CUR!=='forms'||!SESSION||BUSY)return;
  const fields={};
  for(const k of formsKeys){
    if(MODE==='collect'&&['batch','batchNumber','sample','certCollector','certDistributor','certCollectorName','certDistributorName'].includes(k))continue;
    if(MODE==='cert'&&k==='term')continue;
    if(['certCollectorName','certDistributorName'].includes(k)&&el(k.slice(0,-4)).value!=='__custom__')continue;
    fields[k]=el(k).value;
  }
  if(secret(JSON.stringify(fields))){note('민감정보가 있어 임시저장을 건너뛰었습니다.',true);return}
  const row={key:draftKey(),mode:MODE,time:Date.now(),fields,count:FILES.length};
  if(buffered&&buffered.row.key!==row.key)flush();
  buffered={name:profile(),row};
  note('저장 중…');clearTimeout(draftTimer);draftTimer=setTimeout(flush,400);
}
function remember(entry){
  if(!active()||!entry.page||entry.page==='home'||entry.page==='settings'||secret(entry.query||''))return;
  const id=JSON.stringify([entry.page,entry.mode,entry.kind,entry.query,entry.id]);
  update(s=>{s.recent=[{...entry,time:Date.now(),key:id},...s.recent.filter(x=>x.key!==id)].slice(0,12)}).catch(()=>{});
}
function recordPage(){
  clearTimeout(pageTimer);
  const page=CUR;
  if(!active()||!page)return;
  const mode=page==='forms'?MODE:'';
  if(page==='forms'&&lastInput!==draftKey()){note(MODE==='cert'?'신청인·접수일·차수·소재지·계약 명의 자동 저장':'신청인·접수일·기간·소재지 자동 저장');lastInput=draftKey()}
  pageTimer=setTimeout(()=>{
    if(CUR===page&&active())remember({page,mode,title:el('pageTitle').textContent});
  },700);
}
async function restore(row){
  if(!row||!labels[row.mode]||BUSY)throw Error('진행 중인 작업을 마친 뒤 다시 열어 주세요.');
  if((FILES.length||el('target').value||el('batch').value||el('certCollector').value||el('certDistributor').value)&&!confirm('현재 입력과 첨부 목록을 비우고 임시저장한 입력값을 열까요? 원본은 그대로 둡니다.'))return;
  const name=profile();
  flush();dialog.close();
  await newSession();
  if(!active()||name!==profile())return;
  MODE=row.mode;setMode(row.mode);go('forms');
  let missing=false;
  for(const k of formsKeys){
    const f=el(k);
    if(MODE==='collect'&&['batch','batchNumber','sample','certCollector','certDistributor','certCollectorName','certDistributorName'].includes(k)){f.value='';continue;}
    if(MODE==='cert'&&k==='term')continue;
    const v=String(row.fields?.[k]||'');
    // 종전 7~30차 선택값도 직접 입력란에 보존한다.
    if(k==='batch'&&/^[1-9]\d{0,3}차$/.test(v)&&parseInt(v)>6){f.value='custom';continue;}
    if(k==='batch'&&v==='custom'&&/^[1-6]$/.test(row.fields?.batchNumber||'')){f.value=row.fields.batchNumber+'차';continue;}
    if(k==='batchNumber'&&el('batch').value!=='custom'){f.value='';continue;}
    if(k==='batchNumber'&&!v&&el('batch').value==='custom'&&/^[1-9]\d{0,3}차$/.test(row.fields?.batch||'')){f.value=row.fields.batch.slice(0,-1);continue;}
    if(k==='applicant')fillApplicants();
    if(f.tagName==='SELECT'&&![...f.options].some(o=>o.value===v)){
      f.selectedIndex=0;missing=true;continue;
    }
    f.value=v;
  }
  if(el('certCollector').value && el('certCollector').value!=='__custom__' && el('certCollector').value===el('certDistributor').value){
    el('certDistributor').value='';missing=true;
  }
  paintContract344();
  manualReceipt=!!el('receipt').value;
  el('pathIn').value='';Live333.mode();summary();
  note(missing?'일부 선택지가 바뀌었습니다. 신청인·계약 명의·양식을 확인하세요.':'입력값 복구 완료 · 현장 파일을 다시 선택하세요.',missing);
  toast('접수일을 확인하고 현장 파일을 다시 선택하세요.');
}
function revisit(r){
  if(!r||!Object.hasOwn(PAGES,r.page))throw Error('메뉴를 확인하세요.');
  dialog.close();
  if(r.id&&r.page==='archive'){go('archive',r.id);return}
  if(r.page==='forms'){go('forms',r.mode!==MODE?r.mode:undefined);return}
  if(r.page==='reports'){go('reports',{query:r.query||''});return}
  if(r.page==='browse'){go('browse',{kind:r.kind||'collect',q:r.query||''});return}
  if(r.page==='contracts2'||r.page==='permits'){go(r.page,{q:r.query||''});return}
  go(r.page);
  if(!r.query)return;
  let left=30;
  const t=setInterval(()=>{
    if(--left<=0||!active()||CUR!==r.page){clearInterval(t);return}
    const field=el(PAGES[r.page].el)?.querySelector('input[type=search],#stQ,#aSite,#ctSearch');
    if(!field)return;
    clearInterval(t);field.value=r.query;field.dispatchEvent(new Event('input',{bubbles:true}));
    if(r.page==='archive')el('aSearch').click();
  },100);
}
function row(title,detail,actions){
  return '<div class="q-row"><div><b>'+esc(title)+'</b><small>'+esc(detail)+'</small></div><div class="q-actions">'+actions+'</div></div>';
}
const empty=t=>'<p class="q-empty">'+esc(t)+'</p>';
function recent(){
  const d=state.drafts.map((v,i)=>row((labels[v.mode]||'신청서')+' · '+(v.fields?.target||'소재지 입력 전'),stamp(v.time)+' · 접수일 '+(v.fields?.receipt||'미지정')+(v.count?' · 첨부 '+v.count+'건 다시 선택':''),btn('restore','복구','data-i="'+i+'"')+btn('deleteDraft','삭제','data-i="'+i+'"'))).join('');
  const r=state.recent.map((v,i)=>row(v.title+(v.query?' · '+v.query:''),stamp(v.time),btn('resume','열기','data-i="'+i+'"'))).join('');
  return '<h3>신청서 입력값</h3><p class="q-help">신청인과 접수일, 소재지, 수집기간 또는 증명 차수·양식 선택을 최근 6건까지 보관합니다. 첨부파일과 작성 후 수량표 편집은 저장하지 않습니다.</p>'+(d||empty('임시저장한 신청서가 없습니다.'))+
    '<div class="q-sub"><h3>최근 화면과 검색</h3>'+btn('clearRecent','기록 비우기')+'</div>'+(r||empty('다른 메뉴를 열거나 검색하면 여기에 표시됩니다.'));
}
function clips(){
  return '<h3>자주 쓰는 문구</h3><p class="q-help">직접 입력해 저장한 문구만 이 PC에 남깁니다. 비밀번호와 인증번호는 저장하지 마세요.</p>'+
    '<form class="q-clip"><input placeholder="이름 · 예) 공장 주소" maxlength="50" required aria-label="문구 이름"><textarea placeholder="복사할 내용" rows="3" maxlength="1000" required aria-label="문구 내용"></textarea><button type="submit" class="btn">문구 저장</button></form>'+
    (state.clips.map((x,i)=>row(x.name,x.text,btn('copy','복사','data-i="'+i+'"')+btn('deleteClip','삭제','data-i="'+i+'"'))).join('')||empty('저장한 문구가 없습니다.'));
}

let listing=[],path='',parent='',cursor='',ticket=0,folderQ='';
const supported=name=>/\.(?:xls[xm]?|pdf|png|jpe?g|webp|gif|bmp)$/i.test(name);
function favRows(){
  return state.favorites.map((x,i)=>row(displayName(x.path),x.path,
    btn('favOpen',x.folder?'열기':supported(x.path)?'미리보기':'폴더 보기','data-i="'+i+'"')+
    btn('unpin','해제','data-i="'+i+'"'))).join('')||empty('아래에서 파일 또는 폴더를 찾아 고정하세요.');
}
function favorites(){
  return '<h3>고정한 파일과 폴더</h3><div class="q-pins">'+favRows()+'</div><h3>내 PC에서 찾기</h3><div class="q-roots"></div>'+
    '<form class="q-path"><input placeholder="폴더 경로" aria-label="폴더 경로" required maxlength="3000"><button class="btn sub" type="submit">이동</button></form>'+
    '<form class="q-search"><input placeholder="폴더 안에서 파일명 검색" type="search" aria-label="파일명" maxlength="150"><button type="submit" class="btn">검색</button></form><div class="q-files"></div>';
}
const browse=d=>post('/api/pc-folders',d);
async function roots(){
  const n=seq;
  const r=await browse({op:'roots'});
  if(!valid(n))return;
  q('.q-roots').innerHTML=[...(r.quick||[]),...(r.drives||[]).filter(x=>x.available)].map(x=>btn('visit',x.name,'data-path="'+esc(x.path)+'"','folder')).join('');
}
function fileList(){
  const selected=f=>state.favorites.some(x=>normalize(x.path)===normalize(f));
  const nav=btn('parent','상위',parent?'':'disabled')+btn('reload','새로고침')+btn('pin',selected(path)?'고정됨':'이 폴더 고정','data-i="-1" '+(selected(path)?'disabled':''));
  q('.q-files').innerHTML='<div class="q-sub">'+nav+'</div>'+listing.map((f,i)=>{
    const arg='data-i="'+i+'"';
    return row(f.name,(f.folder?'폴더':(f.id?'파일':'온라인 전용'))+' · '+f.modified,
      (f.folder?btn('visit','열기','data-path="'+esc(f.path)+'"'):f.id&&supported(f.name)?btn('view','미리보기',arg):'')+
      (selected(f.path)?btn('pin','고정됨','disabled'):btn('pin','고정',arg)));
  }).join('')+(cursor?btn('more','더 보기'):'');
}
async function visit(target,term='',more=false){
  const n=seq,req=++ticket;
  msg('폴더를 읽고 있습니다.');
  const r=await browse({op:term?'search':'browse',path:target,q:term,recursive:false,cursor:more?cursor:''});
  if(!valid(n)||ticket!==req)return;
  path=r.path;parent=r.parent;cursor=r.cursor;folderQ=term;
  listing=more?listing.concat(r.rows):r.rows;
  q('.q-path input').value=path;q('.q-search input').value=term;
  fileList();msg(listing.length+'건'+(cursor?' · 더 보기로 계속 확인':'')+(r.skipped?' · 열 수 없는 자료 '+r.skipped+'건':''));
}
function folderOf(f){
  const dir=f.slice(0,f.lastIndexOf('\\'));
  return /^[A-Za-z]:?$/.test(dir)?dir+'\\':dir;
}
async function favOpen(x){
  if(x.folder)return visit(x.path);
  const n=seq,name=displayName(x.path);
  if(!supported(name))return visit(folderOf(x.path),name.slice(0,150));
  let c='';
  do{
    const r=await browse({op:'search',path:folderOf(x.path),q:name.slice(0,150),recursive:false,cursor:c});
    if(!valid(n))return;
    const found=r.rows.find(f=>normalize(f.path)===normalize(x.path));
    if(found)return pcFile(found);
    c=r.cursor;
  }while(c);
  throw Error('파일 위치가 바뀌었습니다. 새 위치에서 다시 고정하세요.');
}
async function pcFile(f){
  if(!f?.id)throw Error('PC에서 원본을 사용할 수 없습니다.');
  if(f.size>MAXSIZE)throw Error('미리보기는 파일당 80 MB까지 지원합니다.');
  const n=seq;
  const blob=await getBlob('/api/pc-original?id='+encodeURIComponent(f.id));
  if(!valid(n))return;
  draw('preview');await preview(blob,f.name,0);
}
const MAXSIZE=80*1024*1024;
async function getBlob(url){
  const res=await fetch(url,{headers:{'X-Mui':'1'},cache:'no-store'});
  if(!res.ok){
    const err=await res.json().catch(()=>({}));
    if(res.status===401&&err.locked)showLock();
    throw Error(err.error||'파일을 다시 선택하세요.');
  }
  if(Number(res.headers.get('Content-Length'))>MAXSIZE)throw Error('80 MB를 넘는 파일입니다.');
  return res.blob();
}
// Excel 원본에 매크로나 외부 링크가 있어도 시트의 캐시된 셀 값만 읽는다.
// ZIP 중앙 디렉터리와 필요한 XML만 해제한다. 압축 해제량에 상한을 둔다.
async function workbook(blob){
  const fail=()=>{throw Error('통합문서가 손상됐거나 미리보기 크기 제한을 넘었습니다.')};
  const b=new Uint8Array(await blob.arrayBuffer()),v=new DataView(b.buffer);
  const u16=p=>v.getUint16(p,true),u32=p=>v.getUint32(p,true);
  let e=b.length-22;
  while(e>=0&&e>b.length-65560&&u32(e)!==0x06054b50)e--;
  if(e<0||e<=b.length-65560||u16(e+10)>8000)fail();
  const files=new Map(),dec=new TextDecoder('utf8',{fatal:true});
  let pos=u32(e+16);
  for(let i=0;i<u16(e+10);i++){
    if(pos+46>e||u32(pos)!==0x02014b50)fail();
    const n=u16(pos+28),key=dec.decode(b.subarray(pos+46,pos+46+n));
    if(files.has(key))fail();
    files.set(key,{offset:u32(pos+42),size:u32(pos+20),plain:u32(pos+24),method:u16(pos+10)});
    pos+=46+n+u16(pos+30)+u16(pos+32);
  }
  async function xml(path){
    const f=files.get(path);
    if(!f||f.plain>9*1024*1024||f.offset+30>e||u32(f.offset)!==0x04034b50)fail();
    const i=f.offset+30+u16(f.offset+26)+u16(f.offset+28);
    if(i+f.size>e)fail();
    let raw=b.subarray(i,i+f.size);
    if(f.method===8){
      const stream=new Blob([raw]).stream().pipeThrough(new DecompressionStream('deflate-raw')).getReader();
      const dest=new Uint8Array(f.plain);let count=0;
      while(true){
        const x=await stream.read();if(x.done)break;
        if(count+x.value.length>dest.length){await stream.cancel();fail()}
        dest.set(x.value,count);count+=x.value.length;
      }
      if(count!==dest.length)fail();
      raw=dest;
    }else if(f.method!==0||raw.length!==f.plain)fail();
    const str=dec.decode(raw);
    if(/<!DOCTYPE|<!ENTITY/i.test(str))fail();
    const dom=new DOMParser().parseFromString(str,'application/xml');
    if(dom.getElementsByTagName('parsererror').length)fail();
    return dom;
  }
  const children=(o,t)=>o.getElementsByTagNameNS('*',t);
  const wb=await xml('xl/workbook.xml'),rel=await xml('xl/_rels/workbook.xml.rels');
  const links=new Map([...children(rel,'Relationship')].filter(x=>x.getAttribute('TargetMode')!=='External').map(x=>[x.getAttribute('Id'),x.getAttribute('Target')||'']));
  const sheets=[...children(wb,'sheet')].filter(x=>!x.hasAttribute('state')||x.getAttribute('state')==='visible').map(x=>{
    const t=links.get(x.getAttribute('r:id')||x.getAttributeNS('http://schemas.openxmlformats.org/officeDocument/2006/relationships','id'))||'';
    return {name:x.getAttribute('name'),path:t.startsWith('/')?t.slice(1):'xl/'+t};
  }).filter(x=>/^xl\/worksheets\/[^/]+\.xml$/.test(x.path));
  if(!sheets.length)fail();
  let stringTable=[];
  if(files.has('xl/sharedStrings.xml'))stringTable=[...children(await xml('xl/sharedStrings.xml'),'si')].map(t=>t.textContent);
  async function sheet(index){
    const doc=await xml(sheets[index].path);
    const rows=children(doc,'row'),out=[];
    let max=0;
    for(let i=0;i<rows.length&&out.length<220;i++){
      if(rows[i].getAttribute('hidden')==='1')continue;
      const a=[];
      for(const cell of children(rows[i],'c')){
        const column=(cell.getAttribute('r')||'').match(/^[A-Z]+/)?.[0]||'';
        const j=[...column].reduce((s,k)=>s*26+k.charCodeAt(0)-64,0);
        if(!j||j>32)continue;
        const t=cell.getAttribute('t'),value=children(cell,'v')[0]?.textContent;
        const s=t==='s'?stringTable[Number(value)]:
          t==='inlineStr'?children(cell,'is')[0]?.textContent:
          value!=null&&value!==''?value:children(cell,'f').length?'수식 · 저장값 없음':'';
        if(s!=null&&s!==''){a[j-1]=String(s).slice(0,500);max=Math.max(max,j)}
      }
      if(a.length)out.push([rows[i].getAttribute('r')||i+1,a]);
    }
    const column=i=>i<26?String.fromCharCode(i+65):'A'+String.fromCharCode(i+39);
    const indexes=Array.from({length:max},(_,i)=>i);
    return !out.length?empty('표시할 셀 값이 없습니다.'):'<table><thead><tr><th></th>'+indexes.map(k=>'<th>'+column(k)+'</th>').join('')+'</tr></thead><tbody>'+
      out.map(([r,a])=>'<tr><th>'+esc(r)+'</th>'+indexes.map(k=>'<td>'+esc(a[k]||'')+'</td>').join('')+'</tr>').join('')+'</tbody></table>';
  }
  return {sheets,sheet};
}

const paneUrl=['',''],paneId=[0,0];
function free(i){if(paneUrl[i])URL.revokeObjectURL(paneUrl[i]);paneUrl[i]='';paneId[i]++}
function previewPanel(){
  const pane=(i,label)=>'<section class="q-pane" data-pane="'+i+'"><div class="q-panel-top"><b>'+label+
    '</b><label class="btn sub small"><input type="file" accept=".xls,.xlsx,.xlsm,.pdf,.png,.jpg,.jpeg,.webp,.gif,.bmp" hidden>파일 선택</label>'+
    btn('removePane','비우기')+'</div><div class="q-caption">파일을 선택하거나 이곳에 놓으세요.</div><div class="q-sheet" hidden></div><div class="q-canvas">'+empty('엑셀 · PDF · 사진')+'</div></section>';
  const current=RESULT?.id&&CUR==='forms'&&!el('resultCard').classList.contains('hidden');
  return '<div class="q-sub q-actions"><p class="q-help">이 PC에서만 열며 원본을 변경하지 않습니다.</p>'+
     (current?btn('resultX','작성 엑셀 열기')+btn('resultP','작성 PDF 열기'):'')+
     btn('split','한쪽만 크게')+'</div><div class="q-panes">'+pane(0,'원본')+pane(1,'작성본')+'</div>';
}
async function preview(blob,name,i){
  if(!active()||!dialog.open||tab!=='preview')return;
  const section=q('[data-pane="'+i+'"]');
  if(!section)return;
  if(i===1)q('.q-panes').classList.remove('q-single');
  const box=section.querySelector('.q-canvas'),list=section.querySelector('.q-sheet');
  free(i);
  const k=paneId[i],ok=()=>k===paneId[i]&&section.isConnected&&active()&&dialog.open;
  list.hidden=true;list.replaceChildren();
  section.querySelector('.q-caption').textContent=name;
  box.textContent='파일 읽는 중…';
  try{
    if(blob.size>MAXSIZE||!supported(name))throw Error('지원하는 파일을 고르세요. 최대 80 MB입니다.');
    if(/\.xlsx$|\.xlsm$/i.test(name)){
      const book=await workbook(blob);
      if(!ok())return;
      list.innerHTML='<select aria-label="표시 시트">'+book.sheets.map((s,n)=>'<option value="'+n+'">'+esc(s.name)+'</option>').join('')+'</select><small>저장된 셀 값만 · 최대 220행 × 32열 · 수식 재계산 제외</small>';
      list.hidden=false;
      let page=0;
      const change=async()=>{
        const current=++page;
        box.textContent='시트 읽는 중…';
        try {const html=await book.sheet(Number(list.querySelector('select').value));if(ok()&&current===page)box.innerHTML=html}
        catch{if(ok()&&current===page)box.textContent='해당 시트를 표시할 수 없습니다. 원본을 확인하세요.'}
      };
      list.querySelector('select').onchange=change;await change();return;
    }
    if(/\.xls$/i.test(name)){
      if(blob.size>4194304)throw Error('이전 엑셀 형식은 4 MB까지 읽을 수 있습니다.');
      const data=await new Promise((resolve,reject)=>{
        const r=new FileReader();
        r.onload=()=>resolve(r.result.split(',')[1]);r.onerror=()=>reject(Error('읽기 실패'));r.readAsDataURL(blob);
      });
      if(!ok())return;
      const out=await post('/api/lumi-team/extract',{name,data});
      if(ok())box.textContent='이전 엑셀 형식 · 추출한 일부 내용\n\n'+(out.text||'본문을 읽을 수 없습니다.');
      return;
    }
    const pdf=/\.pdf$/i.test(name);
    if(pdf&&!(await blob.slice(0,1024).text()).includes('%PDF-'))throw Error('PDF 형식을 확인하세요.');
    if(!ok())return;
    const ext=name.split('.').pop().toLowerCase();
    const element=document.createElement(pdf?'iframe':'img');
    element.title=name;
    if(!pdf)element.alt=name;
    const type=pdf?'application/pdf':'image/'+(ext==='jpg'?'jpeg':ext);
    paneUrl[i]=URL.createObjectURL(blob.slice(0,blob.size,type));
    element.onerror=()=>{if(ok())box.textContent='파일을 표시할 수 없습니다.'};
    element.src=paneUrl[i];box.replaceChildren(element);
  }catch(e){if(ok())box.textContent=e.message||'형식을 읽지 못했습니다.'}
}
async function archiveFile(id,kind,i=1){
  const n=seq;
  const blob=await getBlob('/api/download?'+new URLSearchParams({id,kind}));
  if(valid(n)&&tab==='preview')await preview(blob,'작성 서류.'+kind,i);
}
function draw(next){
  seq++;tab=next;free(0);free(1);
  listing=[];path=folderQ=parent=cursor='';
  dialog.dataset.view=next;
  dialog.innerHTML='<header><h2>'+icon('files')+'빠른 작업</h2>'+btn('close','닫기','','x')+'</header>'+
    '<div class="q-tabs">'+Object.entries(tabs).map(([k,title])=>'<button type="button" data-q="tab" data-tab="'+k+'" aria-pressed="'+(next===k)+'">'+esc(title)+'</button>').join('')+
    '</div><div class="q-msg" role="status"></div><div class="q-content">'+
    ({recent,favorites,preview:previewPanel,clips})[tab]()+'</div>';
  if(tab==='favorites')roots().catch(e=>{if(tab==='favorites')msg(e.message,true)});
}
async function open(next='recent'){
  if(!active()||!Object.hasOwn(tabs,next))return false;
  flush();owner=profile();
  const n=++seq;
  if(!dialog.open){
    dialog.innerHTML='<div class="q-content">불러오는 중… '+btn('close','닫기')+'</div>';
    dialog.showModal();
  }
  try{
    const data=await update();
    if(!valid(n))return false;
    state=data;draw(next);return true;
  }catch(e){
    if(valid(n)){
      state=clean({});
      draw(next);msg('최근 기록을 읽지 못했습니다. '+e.message,true);
    }
    return false;
  }
}
function purge(){
  seq++;free(0);free(1);state=null;listing=[];path=parent=cursor=folderQ='';owner='';
  dialog.replaceChildren();
}
dialog.onclose=()=>{if(!dialog.open)purge()};
function guard(fn){
  return async ev=>{
    const n=seq;
    try{await fn(ev)}catch(e){if(valid(n))msg(e.message||'요청을 처리하지 못했습니다.',true)}
  };
}
async function save(change,t){
  const n=seq;
  const data=await update(change);
  if(!valid(n))return;
  state=data;
  if(tab==='favorites'){
    q('.q-pins').innerHTML=favRows();
    if(path)fileList();
  }else draw(tab);
  if(t)msg(t);
}
dialog.addEventListener('submit',guard(async e=>{
  e.preventDefault();
  const f=e.target;
  if(f.matches('.q-path'))return visit(f.querySelector('input').value.trim().replace(/^"|"$/g,''));
  if(f.matches('.q-search'))return visit(q('.q-path input').value.trim(),f.querySelector('input').value.trim());
  if(f.matches('.q-clip')){
    const name=f.querySelector('input').value.trim(),text=f.querySelector('textarea').value.trim();
    if(!name||!text||secret(name+' '+text))throw Error('이름과 문구를 확인하세요. 민감한 번호나 키는 저장할 수 없습니다.');
    const clip={name,text,key:crypto.randomUUID()};
    await save(s=>{
      if(s.clips.length>=40)throw Error('저장한 문구가 40개입니다. 쓰지 않는 문구를 먼저 지우세요.');
      if(s.clips.some(x=>x.text===text&&x.name===name))throw Error('이미 저장한 문구입니다.');
      s.clips.unshift(clip);
    },'문구를 저장했습니다.');
  }
}));
dialog.addEventListener('click',guard(async e=>{
  const b=e.target.closest('button[data-q]');
  if(!b||b.disabled)return;
  const i=Number(b.dataset.i),op=b.dataset.q;
  if(op==='close'){dialog.close();return}
  if(!active()||owner!==profile()){dialog.close();return}
  if(op==='tab')return open(b.dataset.tab);
  if(op==='resume')return revisit(state.recent[i]);
  if(op==='restore')return restore(state.drafts[i]);
  if(op==='clearRecent'){
    if(confirm('최근 화면과 검색 기록만 지울까요?'))return save(s=>{s.recent=[]});
    return;
  }
  if(op==='deleteDraft'||op==='deleteClip'){
    const key=op==='deleteDraft'?'drafts':'clips',rec=state[key][i];
    if(confirm('선택한 '+(key==='clips'?'문구':'임시 입력값')+'를 지울까요?'))return save(s=>{
      s[key]=s[key].filter(a=>a.key!==rec.key||a.time!==rec.time);
    });
    return;
  }
  if(op==='copy'){
    try{await navigator.clipboard.writeText(state.clips[i].text);msg('문구를 복사했습니다.')}
    catch{throw Error('복사 권한이 없습니다. 문구를 직접 선택해 주세요.')}
    return;
  }
  if(op==='visit')return visit(b.dataset.path);
  if(op==='parent')return visit(parent);
  if(op==='reload'||op==='more')return visit(path,folderQ,op==='more');
  if(op==='favOpen')return favOpen(state.favorites[i]);
  if(op==='view')return pcFile(listing[i]);
  if(op==='pin'){
    const f=i===-1?{path,folder:true}:listing[i],item={path:f.path,folder:!!f.folder};
    return save(s=>{
      if(s.favorites.length>=40)throw Error('최대 40개까지 고정할 수 있습니다.');
      if(!s.favorites.some(x=>normalize(x.path)===normalize(item.path)))s.favorites.unshift(item);
    },'즐겨찾기에 고정했습니다.');
  }
  if(op==='unpin'){
    const x=state.favorites[i];
    return save(s=>{s.favorites=s.favorites.filter(v=>v.path!==x.path)},'고정을 해제했습니다. 원본은 보존됩니다.');
  }
  if(op==='resultX'||op==='resultP')return archiveFile(RESULT.id,op==='resultX'?'xlsx':'pdf');
  if(op==='split'){
    const single=q('.q-panes').classList.toggle('q-single');
    b.textContent=single?'좌우 비교':'한쪽만 크게';return;
  }
  if(op==='removePane'){
    const section=b.closest('.q-pane');
    free(Number(section.dataset.pane));
    section.querySelector('.q-caption').textContent='파일을 선택하거나 이곳에 놓으세요.';
    section.querySelector('.q-canvas').replaceChildren();
    section.querySelector('.q-sheet').replaceChildren();section.querySelector('.q-sheet').hidden=true;
  }
}));
dialog.addEventListener('change',guard(async e=>{
  const f=e.target.files?.[0];
  if(!f)return;
  e.target.value='';
  await preview(f,f.name,Number(e.target.closest('.q-pane').dataset.pane));
}));
for(const ev of ['dragover','drop'])dialog.addEventListener(ev,e=>{
  e.preventDefault();e.stopPropagation();
  const pane=e.target.closest('.q-pane');
  if(ev==='drop'&&pane){
    const f=e.dataTransfer?.files?.[0];if(f)preview(f,f.name,Number(pane.dataset.pane));
  }
});

const tools=document.createElement('div');tools.id='q33Draft';
tools.innerHTML='<span id="q33DraftNote" role="status">신청서 입력값 자동 저장</span>'+
  btn('resume','최근 작업','','undo')+btn('compare','원본 비교','','files');
el('pageNew').querySelector('[data-step="1"].card')?.append(tools);
tools.onclick=e=>{
  const op=e.target.closest('[data-q]')?.dataset.q;
  if(op)open(op==='resume'?'recent':'preview');
};
const compare=async (id,kind)=>{
  if(!await open('preview'))return;
  try{await archiveFile(id,kind)}catch(e){if(dialog.open)msg(e.message,true)}
};
const addCompare=(container)=>{
  const file=container.querySelector('a.case-download[data-format="xlsx"]');
  if(!file||container.querySelector('.q33Compare'))return;
  const id=new URL(file.href).searchParams.get('id');
  if(!id)return;
  const b=document.createElement('button');b.type='button';b.className='btn sub small q33Compare';
  b.innerHTML=icon('files')+'원본과 비교';
  b.onclick=()=>compare(id,'xlsx');
  file.closest('.case-actions').after(b);
};
for(const k of ['result','arcDetail']){
  const block=el(k);
  if(!block)continue;
  new MutationObserver(()=>{
    if(!active())return;
    addCompare(block);
    if(k==='result'&&RESULT?.id){
      remember({page:'archive',id:RESULT.id,title:RESULT.xlsxName||'작성한 서류'});
      note('작성 결과는 보관함에 저장했습니다.');
    }
  }).observe(block,{childList:true});
}
document.addEventListener('click',e=>{
  if(!active())return;
  const b=e.target.closest('#arcList [data-open]');
  if(b)remember({page:'archive',id:b.dataset.open,title:'작성 서류 · '+(b.closest('tr')?.cells[2]?.textContent||'보관함')});
  if(e.target.closest('#topLock,#navLock,#reset,#mode button'))flush();
},true);
function recordSearch(field){
  if(!active()||!field.closest('main:not(.hidden)')||!field.matches('input[type=search],#stQ,#aSite,#ctSearch'))return;
  if(!['reports','contracts2','permits','browse','stats','archive','contract','alloc','pellet29','agenda','environment','eco'].includes(CUR))return;
  clearTimeout(searchTimer);
  const page=CUR,query=field.value.trim().slice(0,200),name=profile();
  if(!query||secret(query))return;
  const row={page,query,title:el('pageTitle').textContent};
  if(page==='browse')row.kind=document.querySelector('#browse .source-tabs .on')?.dataset.tab||'collect';
  searchTimer=setTimeout(()=>{if(active()&&name===profile())remember(row)},850);
}
document.addEventListener('input',e=>{
  if(formsKeys.includes(e.target.id))draft();
  else if(e.isTrusted&&e.target.tagName==='INPUT')recordSearch(e.target);
});
document.addEventListener('change',e=>{if(formsKeys.includes(e.target.id))draft()});
document.addEventListener('visibilitychange',()=>{if(document.hidden)flush()});
window.addEventListener('pagehide',flush);
new MutationObserver(recordPage).observe(el('pageTitle'),{childList:true});
new MutationObserver(()=>{
  if(!active()||dialog.open&&profile()!==owner){
    clearTimeout(pageTimer);clearTimeout(searchTimer);clearTimeout(draftTimer);buffered=null;
    if(dialog.open)dialog.close();
    purge();
  }
}).observe(el('lock'),{attributes:true,attributeFilter:['class']});
new MutationObserver(()=>{
  if(dialog.open&&profile()!==owner){dialog.close();purge()}
}).observe(el('who'),{childList:true});
window.quick33=Object.freeze({open});
})();

