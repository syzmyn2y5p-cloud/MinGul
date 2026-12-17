/* 내 PC · 목록은 현재 PC에서만 읽고, 사용자가 고른 원문만 업무실로 보낸다. */
(()=>{
  'use strict';
  const button=(op,label,name,extra='')=>'<button type="button" class="btn sub pc-btn" data-pc="'+op+'" '+extra+'>'+(name?icon(name):'')+esc(label)+'</button>';
  const attr=(value)=>'data-path="'+esc(value)+'"';
  const fmtSize=n=>n>=1048576?(n/1048576).toFixed(1)+' MB':n>=1024?Math.ceil(n/1024)+' KB':n+' B';
  const teamFile=f=>f.id&&f.size>0&&f.size<=4194304&&/\.(pdf|xlsx?|docx|txt|csv|tsv|md)$/i.test(f.name);
  const req=d=>post('/api/pc-folders',d);
  const hasLock=()=>!document.querySelector('#lock')?.classList.contains('hidden')&&!!document.querySelector('#lock');
  const localFile=async file=>{
    const res=await fetch('/api/pc-original?id='+encodeURIComponent(file.id),{headers:{'X-Mui':'1'},cache:'no-store'});
    if(!res.ok){
      const error=await res.json().catch(()=>({}));
      if(res.status===401&&error.locked) showLock();
      throw Error(error.error||'원본을 다시 선택하세요.');
    }
    return res.blob();
  };
  const original=async file=>{
    const url=URL.createObjectURL(await localFile(file));
    if(!hasLock()){
      const link=document.createElement('a');
      link.href=url;link.download=file.name;document.body.append(link);link.click();link.remove();
    }
    setTimeout(()=>URL.revokeObjectURL(url),60000);
  };
  async function toTeam(file,dialog){
    if(!teamFile(file)||typeof window.openLumiWorkspace!=='function') throw Error('업무실 연결을 확인해 주세요.');
    const blob=await localFile(file);
    if(!dialog.open||hasLock())return;
    if(blob.size>4194304)throw Error('업무실 첨부는 파일당 4 MB까지 가능합니다.');
    const bytes=await new Promise((resolve,reject)=>{
      const reader=new FileReader();
      reader.onload=()=>resolve(String(reader.result).split(',')[1]);
      reader.onerror=()=>reject(Error('원본을 읽을 수 없습니다.'));
      reader.readAsDataURL(blob);
    });
    if(!dialog.open||hasLock())return;
    const result=await post('/api/lumi-team/extract',{name:file.name,data:bytes});
    if(!dialog.open||hasLock())return;
    if(!result.text?.trim())throw Error('원본에서 본문을 읽지 못했습니다.');
    dialog.close();
    window.openLumiWorkspace({request:'첨부 자료의 핵심 수치와 근거를 정리하고 확인이 필요한 항목을 구분해 줘.',source:result.text,from:file.name});
  }
  function openPcFolders(){
    if(hasLock()||document.querySelector('#pc26[open]'))return;
    const dialog=document.createElement('dialog');
    dialog.id='pc26'; dialog.setAttribute('aria-labelledby','pc26-title');
    dialog.innerHTML='<header><h2 id="pc26-title">'+icon('folder')+'내 PC 폴더</h2><span>보기만 가능</span>'+
      button('close','닫기','x')+'</header><div class="pc-body">'+
      '<div class="pc-row pc-drives"></div><div class="pc-row pc-saved" hidden></div>'+
      '<form class="pc-path">'+button('up','상위')+'<input type="text" aria-label="폴더 경로" placeholder="C 또는 D 드라이브의 폴더 경로" maxlength="3000" autocomplete="off">'+
      '<button class="btn sub" type="submit">이동</button>'+button('watch','자동 갱신 등록','plus')+'</form>'+
      '<form class="pc-query"><input type="search" aria-label="파일명과 폴더명" maxlength="150" placeholder="파일명이나 폴더명 검색" autocomplete="off">'+
      '<label><input type="checkbox">하위 폴더 포함</label><button class="btn" type="submit">'+icon('search')+'검색</button>'+button('reload','새로 읽기')+'</form>'+
      '<div class="pc-summary" role="status"></div><section class="pc-list" aria-label="폴더 및 업무 파일"></section>'+
      '<div class="pc-foot"><p>시스템·숨김·보안 자료는 제외합니다. 업무실에는 선택한 파일만 불러옵니다. 최대 4 MB</p>'+
      button('more','더 보기')+'</div></div>';
    document.body.append(dialog);
    const el=sel=>dialog.querySelector(sel);
    const pathEl=el('.pc-path input'), text=el('.pc-query [type=search]'), sub=el('[type=checkbox]'), list=el('.pc-list');
    const status=el('.pc-summary'),watch=el('[data-pc=watch]'),next=el('[data-pc=more]'),up=el('[data-pc=up]');
    let path='', parent='', cursor='', roots={}, current=[], query='', recursive=false, page=0, ticket=0, allow=false, action=false, loading=false;
    const notice=(value,bad=false)=>{status.textContent=value;status.classList.toggle('bad',bad)};
    const registered=()=>roots.saved?.some(v=>v.path.toLowerCase()===path.toLowerCase());
    const controls=()=>{
      watch.disabled=!allow||loading||action;
      watch.innerHTML=registered()?icon('check')+'갱신 해제':icon('plus')+'자동 갱신 등록';
      watch.classList.toggle('checked',!!registered());
      watch.title=registered()?'이 폴더를 갱신 목록에서 뺍니다. 원본은 그대로 유지됩니다.':'선택한 업무 폴더의 파일 개수와 변경 여부를 확인합니다.';
      up.disabled=!parent||loading;next.hidden=!cursor;next.disabled=loading;
    };
    const rootButtons=data=>{
      roots=data;
      el('.pc-drives').innerHTML=(data.drives||[]).map(d=>button('visit',d.name+' 드라이브','folder',attr(d.path)+(d.available?'':' disabled title="미연결"'))).join('')+
        (data.quick||[]).map(d=>button('visit',d.name,'',attr(d.path))).join('');
      const area=el('.pc-saved');
      area.hidden=!data.saved?.length;
      area.innerHTML='<strong>자동 갱신</strong>'+(data.saved||[]).map(d=>{
        const label=d.path.split('\\').pop();
        const count=d.unavailable?'위치 확인':d.checked?nf(d.count)+'개'+(d.partial?' 이상':'')+(d.changed?' · 변경':''):'확인 중';
        return '<span class="pc-bookmark"><button type="button" data-pc="visit" '+attr(d.path)+' title="'+esc(d.path)+(d.checked?' · '+esc(d.checked)+' 확인':'')+'">'+
          esc(label)+' <small>'+esc(count)+'</small></button><button type="button" data-pc="remove" '+attr(d.path)+' aria-label="'+esc(label)+' 자동 갱신 해제" title="자동 갱신 해제">'+icon('x')+'</button></span>';
      }).join('');
      controls();
    };
    const renderRow=(f,i)=>{
      const action=f.folder?button('visit','열기','',attr(f.path)):f.id?
        (teamFile(f)&&typeof window.openLumiWorkspace==='function'?button('team','업무실로','','data-index="'+i+'"'):'')+
        button('file','원본','download','data-index="'+i+'"'):'<small>온라인 전용</small>';
      const link=f.folder?'button':'span';
      const detail=query&&recursive?'<small>'+esc(f.path.slice(0,-f.name.length))+'</small>':'';
      return '<div class="pc-item'+(f.folder?' folder':'')+'"><'+link+' class="pc-name" '+(f.folder?'type="button" data-pc="visit" '+attr(f.path):'')+'>'+
        icon(f.folder?'folder':'doc')+'<span>'+esc(f.name)+detail+'</span></'+link+'>'+
        '<span class="pc-time">'+esc(f.modified)+'</span><span class="pc-size">'+(f.folder?'폴더':fmtSize(f.size))+'</span><div class="pc-options">'+action+'</div></div>';
    };
    async function load(target,term='',deep=false,more=false,quiet=false){
      if(!target){notice('먼저 드라이브나 폴더를 선택하세요.',true);return;}
      const seq=++ticket;
      loading=true;controls();
      if(!quiet)notice('폴더를 읽는 중…');
      try{
        const data=await req({op:term?'search':'browse',path:target,q:term,recursive:deep,cursor:more?cursor:''});
        if(seq!==ticket||!dialog.open)return;
        path=data.path; parent=data.parent; allow=data.canRegister; cursor=data.cursor;
        query=term;recursive=deep;
        const offset=more?current.length:0;
        const same=quiet&&current.length===data.rows.length&&current.every((f,i)=>{
          const n=data.rows[i];return f.path===n.path&&f.size===n.size&&f.modified===n.modified&&!!f.id===!!n.id;
        });
        if(!quiet){pathEl.value=path;text.value=term;if(!term&&target!==path)sub.checked=false;}
        current=more?[...current,...data.rows]:data.rows;
        page=more?page+1:1;
        if(!same){
          const content=data.rows.map((f,i)=>renderRow(f,offset+i)).join('');
          const pos=list.scrollTop;
          if(more)list.insertAdjacentHTML('beforeend',content);
          else {list.innerHTML=content;list.scrollTop=quiet?pos:0;}
        }
        const title=term?'검색 결과':'폴더 우선 · 이름순 · 폴더와 업무 파일';
        const suffix=(cursor?' · 더 보기로 계속 확인':'')+(data.limited?' · 일부 범위만 확인':'')+(data.skipped?' · 접근 불가 '+nf(data.skipped)+'건':'');
        notice(title+' '+nf(data.found)+'건'+suffix+(quiet?' · 자동 갱신':''));
      }catch(e){if(seq===ticket)notice(e.message,true);}
      finally{if(seq===ticket){loading=false;controls();}}
    }
    const search=()=>load(path,text.value.trim(),sub.checked);
    el('.pc-query').onsubmit=e=>{e.preventDefault();search();};
    text.onsearch=()=>{if(!text.value&&query)load(path)};
    el('.pc-path').onsubmit=e=>{e.preventDefault();load(pathEl.value.trim().replace(/^"|"$/g,''))};
    dialog.onclick=async e=>{
      const b=e.target.closest('button[data-pc]');
      if(!b||b.disabled)return;
      const op=b.dataset.pc;
      if(op==='close')return dialog.close();
      if(action)return;
      if(op==='visit')return load(b.dataset.path);
      if(op==='up')return load(parent);
      if(op==='reload')return load(path,query,recursive);
      if(op==='more')return load(path,query,recursive,true);
      action=true;b.disabled=true;
      try{
        if(op==='watch'||op==='remove'){
          const remove=op==='remove'||registered();
          rootButtons(await req({op:remove?'remove':'register',path:b.dataset.path||path}));
          notice(remove?'자동 갱신을 해제했습니다. 원본은 그대로 유지됩니다.':'이 폴더를 자동 갱신 목록에 등록했습니다.');
        }else {
          const file=current[Number(b.dataset.index)];
          if(!file)return;
          notice(op==='team'?'업무실에 불러오는 중…':'원본을 준비하는 중…');
          if(op==='team')await toTeam(file,dialog);else await original(file);
          if(dialog.open)notice('원본 다운로드를 요청했습니다.');
        }
      }catch(err){notice(err.message,true);}
      finally{action=false;b.disabled=false;controls();}
    };
    dialog.showModal();controls();notice('연결된 드라이브를 확인하는 중…');
    req({op:'roots'}).then(data=>{
      if(!dialog.open)return;
      rootButtons(data);
      const start=data.quick?.[0]?.path||data.drives?.find(d=>d.available)?.path;
      if(start)load(start);else notice('사용 가능한 고정 드라이브가 없습니다.',true);
    }).catch(e=>notice(e.message,true));
    const timer=setInterval(async()=>{
      if(!dialog.open||document.hidden||loading||action||hasLock())return;
      try{
        const snap=await req({op:'roots'});
        if(!dialog.open||loading||action)return;
        if(JSON.stringify(snap.saved)!==JSON.stringify(roots.saved)) rootButtons(snap);
        if(path&&page===1&&!query&&!list.contains(document.activeElement)&&pathEl.value===path&&!text.value)await load(path,'',false,false,true);
      }catch(e){notice(e.message,true);}
    },30000);
    dialog.addEventListener('close',()=>{clearInterval(timer);ticket++;dialog.remove()},{once:true});
  }
  window.openPcFolders=openPcFolders;
  function attach(){
    for(const host of [document.querySelector('#browse .source-tabs [data-tab="files"].on')&&document.querySelector('#browse .desk-actions'),document.querySelector('#reportCenter .query-examples')]){
      if(!host||host.querySelector('.pc26-launch'))continue;
      const btn=document.createElement('button');btn.type='button';btn.className='btn sub pc26-launch';
      btn.innerHTML=icon('folder')+'내 PC 폴더';btn.onclick=openPcFolders;host.prepend(btn);
    }
  }
  const observer=new MutationObserver(attach);
  for(const host of document.querySelectorAll('#browse,#reportCenter'))observer.observe(host,{childList:true,subtree:true});
  attach();
})();
