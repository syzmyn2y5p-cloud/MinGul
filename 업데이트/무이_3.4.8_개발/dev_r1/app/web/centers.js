// 경영·환경 업무와 원본 파일, 각 업무의 후속 일정
const Centers = (() => {
  const color = i => `var(--slice${i%6+1})`;
  const buttons = (labels,selected,attr) => labels.map(([k,name,n])=>
    `<button type="button" data-${attr}="${esc(k)}" class="${k===selected?'on':''}">${esc(name)}${n==null?'':` <b>${nf(n)}</b>`}</button>`).join('');
  const options = (items,caption,selected='') => (caption?`<option value="">${esc(caption)}</option>`:'')+
    items.map(item=>{
      const value=typeof item==='string'?item:item.name;
      const text=typeof item==='string'?item:`${item.name} (${nf(item.count)})`;
      return `<option ${String(value)===String(selected)?'selected':''} value="${esc(value)}">${esc(text)}</option>`;
    }).join('');
  const words = (text,needle) => needle.toLowerCase().trim().split(/\s+/).every(w=>text.includes(w));
  const countBy = (rows,get) =>{
    const out=new Map();
    for(const r of rows){
      const key=get(r);
      if(key) out.set(key,(out.get(key)||0)+1);
    }
    return [...out].sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0],'ko')).map(([name,count])=>({name,count}));
  };
  const tone = value => value==='처리 완료'?'good':value==='보류'?'hold':value==='검토 중'?'check':'';
  const badge = value => `<span class="status-label ${tone(value)}">${esc(value)}</span>`;
  const sourceBtn = (id,label='원본 열기') => `<button class="plain-link" data-file="${esc(id)}">${label}</button>`;
  const isLate = a => a.due && a.due<today() && a.status!=='처리 완료';
  const isSoon = a => a.due===today() && a.status!=='처리 완료';
  const dueText = r => isLate(r)?`<strong class="is-late">${esc(r.due)} · 경과</strong>`:isSoon(r)?'<strong class="is-today">오늘</strong>':dash(r.due);
  let revision=0;
  let selectedFolder=4;
  let lastCheck='', filesReload=null;
  const waiting = id => {
    const host=$('#'+id);
    filesReload=null;
    host.innerHTML='<div class="desk-wait">자료를 불러오고 있습니다.</div>';
    return host;
  };
  const listen = (host,attr,fn) => host.querySelectorAll(`[data-${attr}]`).forEach(el=>{
    el.onclick=()=>Promise.resolve(fn(el.getAttribute('data-'+attr))).catch(e=>showErr(e.message));
  });
  function pager(host,total,page,size,load) {
    const pages=Math.ceil(total/size);
    host.innerHTML=`<span>${nf(total)}건</span>${pages>1?`
      <button class="btn sub small" data-num="0" ${page===0?'disabled':''}>처음</button>
      <button class="btn sub small" data-num="${page-1}" ${page===0?'disabled':''}>이전</button>
      <strong>${nf(page+1)} / ${nf(pages)}</strong>
      <button class="btn sub small" data-num="${page+1}" ${page>=pages-1?'disabled':''}>다음</button>
      <button class="btn sub small" data-num="${pages-1}" ${page>=pages-1?'disabled':''}>끝</button>`:''}`;
    listen(host,'num',n=>load(+n));
  }
  function uuid(){
    const bytes=crypto.getRandomValues(new Uint8Array(16));
    return Array.from(bytes,x=>x.toString(16).padStart(2,'0')).join('');
  }
  async function taskForm(row,onSave) {
    const data=await api('/api/agenda');
    const editing=!!row.id;
    const id=row.id||uuid();
    const origin=row.source||'';
    const old=editing?(await api('/api/agenda/history?id='+id)).items:[];
    if(editing && old[0]?.version!==row.version) throw Error('다른 창에서 수정했습니다. 목록을 다시 열어 주세요.');
    const stack=old.slice(1).map(r=>`<article><small>${esc(r.updated.replace('T',' '))} · ${esc(r.status)} · 확인일 ${dash(r.due)}</small>
      <b>${esc(r.area)} · ${esc(r.title)} · ${dash(r.owner)}</b><p>${dash(r.memo)}</p></article>`).join('');
    const html=`<div class="follow-form">
      <label class="f">업무명<input data-field="title" maxlength="180" value="${esc(row.title)}" placeholder="처리할 업무"></label>
      <div class="task-fields">
        <label class="f">분야<select data-field="area">${options(data.areas,'',row.area)}</select></label>
        <label class="f">담당<input data-field="owner" value="${esc(row.owner)}" maxlength="60"></label>
        <label class="f">진행 상태<select data-field="status">${options(data.states,'',row.status)}</select></label>
        <label class="f">마감·확인일<input type="date" data-field="due" value="${esc(row.due)}"></label>
      </div>
      <label class="f">진행 내용<textarea rows="4" maxlength="4000" data-field="memo">${esc(row.memo)}</textarea></label>
      ${origin?`<div class="ref-path">${esc(origin)} ${editing?sourceBtn(id):''}</div>`:''}
      ${stack?`<details class="past-actions"><summary>이전 기록 ${old.length-1}건</summary>${stack}</details>`:''}
    </div>`;
    modal({title:editing?'진행 내역 수정':'업무 등록',html,
      onOpen:ctx=>listen(ctx.el,'file',key=>Desk.openSource(key,false,'agenda')),
      buttons:[{label:'닫기',cls:'sub'},{label:'저장',run:async ctx=>{
        const body={id,version:row.version||0,source:origin};
        for(const el of ctx.el.querySelectorAll('[data-field]')) body[el.dataset.field]=el.value;
        const saved=await post('/api/agenda',body);
        toast('업무 일정을 저장했습니다.');
        if(onSave) Promise.resolve(onSave(saved)).catch(e=>showErr(e.message));
      }}]});
  }
  function actionLine(row){
    return `<button class="action-line" data-edit="${esc(row.id)}">${badge(row.status)}
      <span><b>${esc(row.title)}</b><small>${esc([row.area,row.owner,row.memo].filter(Boolean).join(' · '))}</small></span>
      <span>${dueText(row)}</span></button>`;
  }
  async function agenda(arg={}) {
    const seq=++revision, host=waiting('agenda');
    const [a,s]=await Promise.all([api('/api/agenda'),api('/api/records/summary')]);
    if(seq!==revision||CUR!=='agenda')return;
    let mode=arg.mode||'open';
    const items=a.items.map(r=>({...r,txt:JSON.stringify(r).toLowerCase()}));
    const open=items.filter(r=>r.status!=='처리 완료');
    const pending=s.pending.map(r=>({...r,txt:(JSON.stringify(r)+' '+Desk.captions[r.kind]).toLowerCase()}));
    const groups=[
      ['open','미완료',open],['late','기한 경과',open.filter(isLate)],
      ['today','오늘',open.filter(isSoon)],['done','처리 완료',items.filter(r=>r.status==='처리 완료')],
      ['check','자료 검토',pending]
    ];
    host.innerHTML=`<div class="desk-title"><div><h2>업무 일정</h2><p>마감·확인일 순 · ${nf(open.filter(r=>!r.due).length)}건 날짜 미정</p></div>
      <button class="btn" data-new="">${icon('plus')}업무 등록</button></div>
      <article class="panel case-list">
       <div class="manual33">직접 등록한 업무 <small>계약·수금 원장 기한은 위 달력에 표시됩니다.</small></div>
       <div class="center-tools"><div class="case-tabs"></div><input type="search" placeholder="업무·담당·진행 내용 검색" aria-label="일정 검색">
       <select aria-label="분야"></select></div>
       <div class="out-buttons center-export"></div><div class="case-body"></div><div class="case-pages"></div>
      </article>`;
    const select=host.querySelector('select'), query=host.querySelector('input');
    const reload=()=>CUR==='agenda'&&agenda({mode});
    listen(host,'new',()=>taskForm({area:a.areas.includes(select.value)?select.value:'공장 운영'},()=>agenda()));
    function change(value){
      mode=value;
      const tabs=host.querySelector('.case-tabs');
      tabs.innerHTML=buttons(groups.map(([id,label,list])=>[id,label,list.length]),mode,'mode');
      listen(tabs,'mode',change);
      const fields=mode==='check'?Object.keys(Desk.captions).filter(k=>pending.some(r=>r.kind===k)).map(k=>Desk.captions[k]):a.areas;
      select.innerHTML=options(fields,'모든 분야',arg.area);
      draw(0);
    }
    function draw(page){
      const group=groups.find(g=>g[0]===mode);
      const chosen=group[2].filter(r=>(!select.value||(r.area||Desk.captions[r.kind])===select.value)&&words(r.txt,query.value));
      const list=host.querySelector('.case-body');
      Reports.exportBar(host.querySelector('.center-export'),()=>({
        kind:mode==='check'?'mixed':'agenda',keys:chosen.map(r=>r.key||r.id),
        criteria:[group[1],select.value,query.value].filter(Boolean).join(' · ')}));
      list.innerHTML=chosen.slice(page*25,page*25+25).map(r=>mode==='check'?
        `<button class="action-line" data-ref="${r.key}">${badge(Desk.captions[r.kind])}
         <span><b>${esc(r.title)}</b><small>${esc(r.company)} · ${esc(r.status)}</small></span>
         <span>${dueText(r)}</span></button>`:actionLine(r)).join('')||'<p class="case-empty">해당하는 업무가 없습니다.</p>';
      listen(list,'ref',key=>go('browse',{kind:chosen.find(r=>r.key===key).kind,key,review:true}));
      listen(list,'edit',id=>taskForm(items.find(r=>r.id===id),reload));
      pager(host.querySelector('.case-pages'),chosen.length,page,25,draw);
    }
    query.oninput=select.onchange=()=>draw(0);
    change(mode);
    window.hub33.calendar(host,a.items,arg);
  }
  function factText(r) {
    const d=r.details;
    if(d['확인 내용'])return d['확인 내용'];
    return Object.entries(d).filter(([k,v])=>!['구분','분야','근거','시트','출처','비고'].includes(k)&&v!=null&&v!=='')
      .slice(0,4).map(([k,v])=>k+' '+(typeof v==='number'?ledgerNumberText(v,k):v)).join(' · ')||r.path;
  }
  async function center(kind,arg={}){
    const seq=++revision, host=waiting(kind);
    const env=kind==='environment', area=env?'환경 업무':'사업 경영';
    const [data,a,overview]=await Promise.all([api('/api/records/list?kind='+kind),api('/api/agenda'),api('/api/records/summary')]);
    if(seq!==revision||CUR!==kind)return;
    const rows=data.rows;
    const category=r=>r.details['분야']||r.details['구분']||'기타';
    const year=r=>String(r.date||'').match(/(?:19|20)\d{2}/)?.[0]||'연도 미상';
    const previous=r=>r.details['구분']==='이전 기록';
    const newFiles=rows.filter(r=>r.change!=null);
    const active=a.items.filter(r=>r.area===area&&r.status!=='처리 완료');
    const groups=countBy(rows,category);
    const years=countBy(rows,year).sort((a,b)=>b.name.localeCompare(a.name));
    const files=env?[4]:[1,3];
    let filter=arg.filter||'all', section=arg.category||'';
    function order(r){
      if(r.pending)return 0;
      if(r.change!=null)return 1;
      if(r.details['구분']==='현재 관리')return 1;
      return previous(r)?3:2;
    }
    rows.sort((a,b)=>order(a)-order(b)||String(b.date).localeCompare(String(a.date),'ko'));
    for(const r of rows)r.text=JSON.stringify(r).toLowerCase();
    const filters=()=>[
      ['all','전체',rows.length],...(newFiles.length?[['changed','추가·수정 파일',newFiles.length]]:[]),['open','검토할 자료',rows.filter(r=>r.pending).length],
      ...(env?[['now','현재 관리',rows.filter(r=>r.details['구분']==='현재 관리').length],
        ['old','이전 기록',rows.filter(previous).length]]:[]),
      ['done','처리 완료',rows.filter(r=>r.task.status==='처리 완료').length]
    ];
    const openSources=files.map(f=>`<button class="plain-link" data-folder="${f}">${icon('folder')}${esc(overview.folders[f])} <b>${nf(overview.sourceCounts[f])}</b></button>`).join('');
    host.innerHTML=`<div class="desk-title"><div><h2>${env?'환경 업무 현황':'에코에너지원 경영·운영 자료'}</h2>
      <p>기준일 ${esc(overview.asOf)} · 집계 자료 ${nf(rows.length-newFiles.length)}건${newFiles.length?' · 이후 추가·수정 파일 '+nf(newFiles.length)+'개':''}</p></div>
      <div class="desk-actions">
      ${env?'':`<button class="btn sub" data-present="">${icon('screen')}경영 발표</button>`}
      <a class="btn sub" href="/api/records/report?kind=${kind}">${icon('download')}전체 분석표</a>
      <button class="btn" data-add="">${icon('plus')}업무 등록</button></div></div>
      <div class="case-grid">
        <article class="panel work-part"><header><h3>분야별 내역</h3><span>단위 건</span></header>
          <div class="sector-bars"></div></article>
        <article class="panel work-part"><header><h3>${area} 일정</h3><button class="plain-link" data-work="">${nf(active.length)}건 전체 보기 ›</button></header>
          <div class="case-todos">${active.slice(0,3).map(actionLine).join('')||'<p class="case-empty">직접 등록한 미완료 일정이 없습니다.</p>'}</div>
          <div class="source-shortcuts">${openSources}
            ${env?'<a class="plain-link" href="/api/records/report?kind=env_base">주요 허가·납부 내역</a>':
            '<button class="plain-link" data-history="">원재료 구매 이력</button>'}</div>
        </article>
      </div>
      <article class="panel case-list">
        <div class="center-tools"><div class="case-tabs"></div>
          <input type="search" aria-label="내역 검색" placeholder="업무명·기관·내용·파일명">
          <select aria-label="분야" class="pick-section">${options(groups,'전체 분야',section)}</select>
          <select aria-label="기준 연도" class="pick-year">${options(years,'전체 연도')}</select>
        </div>
        <div class="out-buttons center-export"></div><div class="case-body"></div><div class="case-pages"></div>
      </article>`;
    const search=host.querySelector('input'), picked=host.querySelector('.pick-section'), yr=host.querySelector('.pick-year');
    const refresh=()=>CUR===kind&&center(kind,{category:section,filter});
    listen(host,'add',()=>taskForm({area},refresh));
    listen(host,'work',()=>go('agenda',{area}));
    listen(host,'present',()=>go('presentation'));
    listen(host,'edit',id=>taskForm(active.find(r=>r.id===id),refresh));
    listen(host,'folder',folder=>go('sources',{folder:+folder}));
    listen(host,'history',()=>go('browse','history'));
    function draw(page){
      const bars=host.querySelector('.sector-bars');
      bars.innerHTML=groups.map(({name,count},i)=>`<button data-sector="${esc(name)}" aria-pressed="${section===name}">
        <span>${esc(name)}</span><i><b style="width:${100*count/groups[0].count}%;background:${color(i)}"></b></i><strong>${nf(count)}</strong></button>`).join('');
      listen(bars,'sector',name=>{
        picked.value=section===name?'':name;section=picked.value;filter='all';draw(0);
      });
      const tabs=host.querySelector('.case-tabs');
      tabs.innerHTML=buttons(filters(),filter,'filter');
      listen(tabs,'filter',key=>{filter=key;draw(0);});
      const choices=rows.filter(r=>{
        if(section&&category(r)!==section||yr.value&&yr.value!==year(r))return false;
        if(filter==='changed'&&r.change==null)return false;
        if(filter==='open'&&!r.pending||filter==='done'&&r.task.status!=='처리 완료')return false;
        if(filter==='now'&&r.details['구분']!=='현재 관리'||filter==='old'&&!previous(r))return false;
        return words(r.text,search.value);
      });
      if(page>0&&page*25>=choices.length)return draw(page-1);
      const list=host.querySelector('.case-body');
      Reports.exportBar(host.querySelector('.center-export'),()=>({
        kind,keys:choices.map(r=>r.key),criteria:[filters().find(f=>f[0]===filter)?.[1],section,yr.value,search.value].filter(Boolean).join(' · ')}));
      list.innerHTML=choices.slice(page*25,page*25+25).map(r=>`<div class="case-row">
        <button data-item="${r.key}">
          <span class="case-when">${dash(r.date)}<small>${esc(category(r))}</small></span>
          <span class="case-fact"><b>${esc(r.title)}</b><small>${esc(factText(r))}</small></span>
          <span class="case-status">${badge(r.task.status||(r.pending?'검토 중':r.status))}<small>${r.task.due?dueText(r.task):dash(r.company)}</small></span>
        </button>
        <span class="out-buttons">${sourceBtn(r.key)}<button class="plain-link" data-original="${r.key}">받기</button></span></div>`).join('')||'<p class="case-empty">해당하는 내역이 없습니다.</p>';
      Reports.bindFiles(list,kind);
      listen(list,'item',key=>Desk.detail(key,{kind,row:rows.find(r=>r.key===key),saved:()=>draw(page)}));
      listen(list,'file',id=>Desk.openSource(id,false,kind));
      pager(host.querySelector('.case-pages'),choices.length,page,25,draw);
    }
    lastCheck=overview.sync.changed;
    filesReload=()=>center(kind,{category:section,filter,q:search.value,year:yr.value});
    search.value=arg.q||'';
    yr.value=arg.year||'';
    search.oninput=yr.onchange=()=>draw(0);
    picked.onchange=()=>{section=picked.value;draw(0);};
    draw(0);
  }

  async function sources(arg={}){
    const seq=++revision;
    const host=waiting('sources');
    selectedFolder=+(arg.folder||selectedFolder);
    const folder=selectedFolder;
    const branch=arg.branch||'';
    const [s,info]=await Promise.all([api('/api/records/sections?'+new URLSearchParams({folder,branch})),api('/api/records/summary')]);
    if(seq!==revision||CUR!=='sources')return;
    const area=folder===4?'환경 업무':folder===1?'사업 경영':folder===3?'공장 운영':folder>=13?'수집·증명':'계약·정산';
    const folders=Object.keys(info.folders).map(Number).sort((a,b)=>a-b);
    const pathParts=branch?branch.split('/'):[];
    const crumb=[s.title,...pathParts].map((part,i)=>`<button class="plain-link" data-path="${esc(pathParts.slice(0,i).join('/'))}">${esc(part)}</button>`).join(' / ');
    host.innerHTML=`<div class="desk-title"><div><h2>원본 자료</h2>
      <p>폴더 내 검색 ${nf(s.kept)}개 · 제외 ${nf(s.excluded)}개 · 전체 ${nf(s.scanned)}개</p></div>
      <div class="desk-actions"><button class="btn sub" data-sync="">목록 갱신</button>
        <button class="btn sub" data-global="">${icon('search')}전체 경로 검색</button>
      </div></div>
      <div class="folder-jump"><div class="case-tabs">${buttons([1,3,4].map(f=>[String(f),info.folders[f],info.sourceCounts[f]]),String(folder),'root')}</div>
        <select aria-label="업무 폴더">${folders.map(f=>`<option value="${f}" ${folder===f?'selected':''}>${esc(info.folders[f])}</option>`).join('')}</select></div>
      <div class="file-workspace"><article class="panel work-part file-tree">
        <header><h3>하위 폴더</h3><span>이름순 · ${nf(s.branches.length)}개</span></header>
        ${branch?`<button class="tree-parent" data-path="${esc(s.parent)}">↑ 상위 폴더</button>`:''}
        <div class="branch-list">${s.branches.map(row=>`<button data-path="${esc(row.branch)}">${icon('folder')}<span>${esc(row.name)}</span><b>${nf(row.count)}</b></button>`).join('')||'<p class="case-empty">마지막 폴더입니다.</p>'}</div>
        <details class="index-coverage"><summary>현재 경로의 검색 범위</summary>${s.levels.map(x=>`<div><span>${esc(x.name)}</span><b>${nf(x.count)}</b></div>`).join('')}</details>
        </article>
        <article class="panel case-list">
          <div class="folder-crumbs">${crumb}</div>
          <div class="center-tools">
            <input aria-label="폴더 안 검색" type="search" value="${esc(arg.q)}" placeholder="파일명·하위 경로·분류어">
            <select name="topic" aria-label="업무 분야">${options(s.topics,'모든 업무',arg.topic)}</select>
            <select name="year" aria-label="수정 연도">${options(s.years,'수정 연도',arg.year)}</select>
            <select name="extension" aria-label="파일 형식">${options(s.extensions,'파일 형식',arg.extension)}</select>
            ${[1,3,4].includes(folder)?`<label><input type="checkbox" name="unique" ${arg.unique?'checked':''}>동일 파일 묶기</label>`:''}
            <label><input type="checkbox" name="direct" ${arg.direct?'checked':''}>현재 폴더만</label>
          </div>
          <div class="results-info" role="status"></div>
          <div class="out-buttons center-export"></div><div class="case-body"></div><div class="case-pages"></div>
        </article></div>`;
    const state=()=>{
      const filters={folder,branch,q:host.querySelector('input[type=search]').value};
      for (const el of host.querySelectorAll('[name]')) filters[el.name]=el.type==='checkbox'?el.checked:el.value;
      return filters;
    };
    const choose=code=>sources({folder:+code});
    listen(host,'root',choose);
    host.querySelector('.folder-jump select').onchange=e=>choose(e.target.value).catch(e=>showErr(e.message));
    listen(host,'path',path=>sources({folder,branch:path,unique:state().unique}));
    listen(host,'global',()=>go('browse',{kind:'files',q:state().q,focus:true}));
    listen(host,'sync',async()=>{
      const status=await post('/api/records/refresh',{});
      toast(status.busy?'업무 파일 변경 확인 중':status.info||'목록 갱신 중');
      lastCheck='manual';
    });
    let req=0, timer, current=0;
    async function draw(page){
      const ticket=++req;
      const search=state();
      const output=host.querySelector('.results-info');
      output.textContent='목록 조회 중';
      const qs=new URLSearchParams({...search,page,unique:Number(!!search.unique),direct:+search.direct});
      const list=await api('/api/records/explore?'+qs);
      if(seq!==revision||CUR!=='sources'||req!==ticket)return;
      if(page>0&&page*list.size>=list.total)return draw(0);
      current=page;
      const criteria=[s.title,branch,search.topic,search.q,search.year,search.extension,search.direct?'현재 폴더만':'',search.unique?'동일 파일 묶음':''].filter(Boolean).join(' · ');
      Reports.exportBar(host.querySelector('.center-export'),()=>({kind:'files',scope:'explore',criteria,filters:search}));
      const duplicates=[1,3,4].includes(folder)?` · ${search.unique?'묶은 사본':'동일한 추가 사본'} ${nf(list.duplicates)}개`:'';
      output.textContent=`${nf(list.total)}개${duplicates} · 파일 이름순`;
      const container=host.querySelector('.case-body');
      container.innerHTML=list.rows.map(r=>`<div class="source-file">
        <button class="file-title" data-file="${r.id}"><strong>${esc(r.name)}</strong><small>${esc(r.path)}</small></button>
        <div><b>${esc(r.topic)}</b><small>${esc(r.edited.slice(0,10))}${r.copies>1?' · 동일 '+nf(r.copies)+'개':''}</small></div>
        <div><button class="plain-link" data-original="${r.id}">받기</button>
        <button class="plain-link" data-loc="${r.id}">위치</button>
        <button class="btn sub small" data-task="${r.id}">업무 등록</button></div></div>`).join('')||'<p class="case-empty">일치하는 파일이 없습니다.</p>';
      listen(container,'file',key=>Desk.openSource(key,false,'files'));
      Reports.bindFiles(container,'files');
      listen(container,'loc',key=>Desk.openSource(key,true,'files'));
      listen(container,'task',id=>{
        const r=list.rows.find(x=>x.id===id);
        return taskForm({area,title:r.name.slice(0,180),source:r.path});
      });
      pager(host.querySelector('.case-pages'),list.total,page,list.size,draw);
    }
    for(const el of host.querySelectorAll('.center-tools input,.center-tools select')){
      const queue=()=>{
        req++;
        host.querySelector('.center-export').innerHTML='';
        clearTimeout(timer);
        timer=setTimeout(()=>{ if(seq===revision&&CUR==='sources')draw(0).catch(e=>showErr(e.message)); },el.type==='search'?240:0);
      };
      if(el.type==='search')el.oninput=queue;
      else el.onchange=queue;
    }
    lastCheck=info.sync.changed;
    filesReload=()=>sources({...state(),page:current});
    await draw(arg.page||0);
  }
  setInterval(async()=>{
    if(!['sources','environment','eco'].includes(CUR)||!STARTED||!$('#lock').classList.contains('hidden')||$('.modalbg')||!filesReload)return;
    const seq=revision;
    try{
      const status=await api('/api/records/sync');
      if(seq!==revision||!['sources','environment','eco'].includes(CUR)||status.busy||!status.checked||status.changed===lastCheck)return;
      if(lastCheck==='manual'||status.added||status.updated||status.removed)await filesReload();
      lastCheck=status.changed;
    }catch(e){showErr(e.message);}
  },6500);
  return {agenda,center,sources,taskForm};
})();
page('agenda',{el:'pageAgenda',title:'업무 일정',sub:'담당자 · 확인일 · 처리 이력',icon:'contract',load:Centers.agenda});
page('environment',{el:'pageEnvironment',title:'환경 업무',sub:'인허가 · 배출시설 · 폐기물 · 측정 관리',icon:'leaf',load:arg=>Centers.center('environment',arg)});
page('eco',{el:'pageEco',title:'경영·운영 자료',sub:'생산 · 판매 · 보고 자료',icon:'trend',load:arg=>Centers.center('eco',arg)});
page('sources',{el:'pageSources',title:'원본 자료',sub:'업무 폴더 · 파일 검색',icon:'folder',load:Centers.sources});
