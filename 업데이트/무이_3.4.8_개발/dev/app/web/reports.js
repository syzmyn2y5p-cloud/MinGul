const Reports=(()=>{
  const endpoint='/api/report';
  const labels={xlsx:'엑셀',pdf:'PDF',brief:'협업용 요약',original:'원본 받기'};
  function reportCell(v,header,contract,index){
    if(Number.isFinite(v)){
      const displayed=ledgerNumberText(v,header);
      return `<td class="report-num" title="${esc(displayed)}">${esc(displayed)}</td>`;
    }
    if(contract&&index===1&&typeof v==='string'){
      const [buyer,...items]=v.split(/\s*·\s*/);
      if(items.length)return `<td><b>${esc(buyer)}</b><span class="rc-item">${esc(items.join(' · '))}</span></td>`;
    }
    return `<td>${esc(v??'—')}</td>`;
  }
  const controls=(host,attr,callback)=>{
    host.querySelectorAll('[data-'+attr+']').forEach(button=>button.onclick=async()=>{
      button.disabled=true;
      try{await callback(button.dataset[attr],button);}
      catch(e){toast(e.message,'bad');}
      finally{button.disabled=false;}
    });
  };
  async function download(job,action,button){
    const old=button?.textContent;
    if(button)button.textContent='준비 중…';
    try{
      const res=await fetch(endpoint,{method:'POST',headers:{'X-Mui':'1','Content-Type':'application/json'},
        body:JSON.stringify({...job,action})});
      if(!res.ok){
        const err=await res.json().catch(()=>({}));
        if(res.status===401)showLock();
        throw Error(err.error||'보고서를 다시 조회해 주세요.');
      }
      const type=res.headers.get('Content-Disposition')||'';
      const name=type.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
      if(!name)throw Error('내려받을 파일명을 확인할 수 없습니다.');
      const file=await res.blob();
      const a=document.createElement('a');
      a.download=decodeURIComponent(name);
      a.href=URL.createObjectURL(file);
      document.body.appendChild(a);a.click();a.remove();
      setTimeout(()=>URL.revokeObjectURL(a.href),60000);
    }finally{if(button)button.textContent=old;}
  }
  function exportBar(host,getJob){
    if(!host)return;
    host.innerHTML=`<button class="btn sub small" data-format="preview">${icon('screen')}보고서 보기</button>
       <button class="btn sub small file-xlsx" data-format="xlsx">엑셀</button>
       <button class="btn sub small file-pdf" data-format="pdf">PDF</button>`;
    controls(host,'format',async(mode,b)=>{
      const job=getJob();
      if(job.keys&&!job.keys.length)throw Error('조건에 맞는 자료가 없습니다.');
      if(mode==='preview')open(job);
      else await download(job,mode,b);
    });
  }
  function bindFiles(host,kind){
    controls(host,'original',(key,b)=>download({kind,key},'original',b));
  }
  const modelKey='eco.localDepth29';
  const localModel='gemma4:12b';
  const selectedDepth=value=>value==='general'?value:'analysis';
  window.addEventListener('storage',e=>{
    if(e.key===modelKey)document.querySelectorAll('.report-ai [data-model]').forEach(select=>{
      if(!select.disabled)select.value=selectedDepth(e.newValue);
    });
  });
  function localPanel(host,job){
    const status=host.querySelector('.model-info');
    const result=host.querySelector('.model-result');
    const actions=host.querySelector('.model-actions');
    const panel=host.querySelector('.report-ai');
    actions.innerHTML=`<label>담당 AI <select data-model aria-label="보고서 담당 AI">
        <option value="analysis">전체 지표 · Gemma 4 12B</option>
        <option value="general">핵심 요약 · Gemma 4 12B</option>
      </select></label><button class="btn sub small" data-ai="1">집계 요약</button>`;
    const selector=actions.querySelector('[data-model]');
    let timer=null,checking=false;
    function sync(){
      try{selector.value=selectedDepth(localStorage.getItem(modelKey))}catch{}
    }
    sync();
    selector.onchange=()=>{
      try{
        localStorage.setItem(modelKey,selector.value);
        window.dispatchEvent(new StorageEvent('storage',{key:modelKey,newValue:selector.value}));
      }catch{}
      check();
    };
    async function check(){
      clearTimeout(timer);
      if(checking||!panel.isConnected)return;
      checking=true;
      let connected=false;
      try{
        const res=await post('/api/local-models',{});
        if(!panel.isConnected)return;
        const models=Array.isArray(res.models)?res.models:[];
        connected=models.includes(localModel);
        status.textContent=!connected?(res.message||'Ollama 자동 연결 중'):
            '집계 지표와 행 수만 이 PC에서 요약합니다. 핵심 요약은 주요 지표 두 개를 표시합니다. 전체 지표를 선택하면 모든 집계값을 볼 수 있습니다.';
      }catch{
        status.textContent='Ollama 연결을 기다리고 있습니다.';
      }finally{
        checking=false;
        if(!connected&&panel.open&&panel.isConnected)timer=setTimeout(check,5000);
      }
    }
    controls(actions,'ai',async()=>{
      result.textContent='집계값으로 요약 중…';
      selector.disabled=true;
      try{
        const response=await post(endpoint,{...job,action:'summarize',model:localModel,depth:selectedDepth(selector.value)});
        result.textContent='담당 AI · '+(response.modelLabel||response.model||'이 PC')+'\n'+response.text;
      }catch(e){
        result.textContent=e.message;
      }finally{
        selector.disabled=false;
        sync();
        check();
      }
    });
    panel.ontoggle=()=>{clearTimeout(timer);if(panel.open){sync();check()}};
    check();
  }
  function display(host,result,job,next){
    const r=result.report;
    if(!result.total){
      host.innerHTML=`<p class="case-empty">${esc(result.summary||'검색 결과가 없습니다.')}</p>`;
      return;
    }
    const fixed={...job,signature:result.signature};
    const contract=result.kind==='contracts' && r.headers.includes('계약번호');
    const metrics=contract?r.metrics.filter(([k])=>k!=='합계 제외'):r.metrics;
    const first=result.page*result.size+1;
    const end=first+r.rows.length-1;
    const body=r.rows.map((row,i)=>{
      const ref=result.refs[i];
      return `<tr>${row.map((v,j)=>reportCell(v,r.headers[j],contract,j)).join('')}
        <td>${ref?.linked?`<div class="report-ref"><button class="plain-link" data-show="${i}">열기</button>
          <button class="plain-link" data-get="${i}">받기</button></div>`:'—'}</td></tr>`;
    }).join('');
    host.innerHTML=`<div class="report-head"><div><h2>${esc(r.title)}</h2><small>${esc(r.criteria)} · ${nf(result.total)}건</small></div>
      <div class="out-buttons">${result.kind==='contracts'&&job.scope==='query'?'<button class="btn sub" data-contract-files="open">당초·기성·준공 서류</button>':''}${['xlsx','pdf','brief'].map(k=>`<button class="btn sub file-${k}" data-format="${k}">${labels[k]}</button>`).join('')}</div></div>
      ${result.summary?`<p class="report-answer">${esc(result.summary)}</p>`:''}
      <section class="report-kpi">${metrics.map(([k,v],i)=>`<div style="--tone:var(--slice${i%6+1})"><small>${esc(k)}</small><strong>${esc(v)}</strong></div>`).join('')}</section>
      <div class="report-window${contract?' rc-contracts':''}" tabindex="0" aria-label="${esc(r.title)}"><table><thead><tr>${r.headers.map((h,i)=>`<th${contract&&i>=4&&i<=6?' class="n"':''}>${esc(h)}</th>`).join('')}<th>원본</th></tr></thead>
      <tbody>${body}</tbody></table></div>
      <div class="case-pages"><span>${nf(first)}–${nf(end)} / ${nf(result.total)}건</span>
        ${result.total>result.size?`<button class="btn sub small" data-step="${result.page-1}" ${first<=1?'disabled':''}>이전</button>
        <button class="btn sub small" data-step="${result.page+1}" ${end>=result.total?'disabled':''}>다음</button>`:''}</div>
      <p class="report-note">${esc(r.note)}</p>
      <details class="report-ai"><summary>이 PC에서 집계 요약</summary>
        <div class="out-buttons">
          <span class="model-info">이 PC의 Gemma 4 12B에 집계 지표와 행 수만 전달합니다.</span>
          <span class="model-actions"></span></div><p class="model-result"></p></details>`;
    controls(host,'format',(mode,b)=>download(fixed,mode,b));
    controls(host,'step',n=>next(fixed,+n));
    controls(host,'show',i=>{const ref=result.refs[i];return Desk.openSource(ref.key,false,ref.kind);});
    controls(host,'get',(i,b)=>download(result.refs[i],'original',b));
    controls(host,'contract-files',async()=>{
      const text=job.query || '계약 현황';
      const res=await post('/api/assistant',{text:/계약|기성|준공/.test(text)?text:text+' 계약'});
      go('contracts2',res.page==='contracts2'?res.params:{q:job.query||''});
    });
    localPanel(host,fixed);
  }
  function renderer(host){
    let seq=0;
    const load=async(job,page=0)=>{
      const turn=++seq;
      host.innerHTML='<p class="case-empty">선택한 자료를 집계하고 있습니다.</p>';
      try{
        const result=await post(endpoint,{...job,page});
        if(seq===turn)display(host,result,job,load);
      }catch(e){
        if(seq===turn)host.innerHTML=`<p class="case-empty">${esc(e.message)}</p>`;
      }
    };
    return load;
  }
  function open(job){
    modal({wide:true,title:'선택한 자료',html:'<div class="report-view"></div>',
      onOpen:ctx=>{ctx.el.classList.add('report-dialog');renderer(ctx.el.querySelector('.report-view'))(job);},
      buttons:[{label:'닫기',cls:'sub'}]});
  }
  function load(arg={}){
    const host=$('#reportCenter');
    const examples=['남동발전 알디엠산업개발 최종 납품 서류','이맥스시스템 계약 현황','이맥스파워 계약 현황','한화에너지 출하','환경 업무','전주원목 수집허가'];
    host.innerHTML=`<section class="panel question-box"><form>
        <select aria-label="조회 분야"><option value="">전체 업무</option>
        ${Object.entries(Desk.captions).map(([k,v])=>`<option value="${k}">${esc(v)}</option>`).join('')}</select>
        <input type="search" maxlength="200" autocomplete="off" aria-label="검색어" placeholder="거래처, 계약번호, 현장명 또는 업무를 입력하세요">
        <button class="btn" type="submit">${icon('search')}조회</button></form>
        <div class="query-examples">${examples.map(x=>`<button data-ask="${esc(x)}">${esc(x)}</button>`).join('')}</div>
      </section><section class="panel report-view"></section>`;
    const form=host.querySelector('form'), input=form.querySelector('input'), select=form.querySelector('select');
    const render=renderer(host.querySelector('.report-view'));
    let searchId=0;
    const search=async()=>{
      const key=++searchId;
      const query=input.value.trim();
      const kind=select.value;
      if ((!kind||kind==='contracts') && /기성|준공|당초|원계약|첫\s*계약|최초\s*계약|변경\s*계약|(?:최종|마지막|최근)\s*(?:납품|서류|계약)/.test(query)) {
        try {
          const res=await post('/api/assistant',{text:query});
          if (key!==searchId || input.value.trim()!==query || !host.contains(form)) return;
          if (res.page==='contracts2') return go('contracts2',res.params);
        } catch (error) {
          if (key===searchId) toast(error.message,'bad');
          return;
        }
      }
      return render({scope:'query',kind,query});
    };
    form.onsubmit=e=>{e.preventDefault();search();};
    controls(host,'ask',q=>{select.value='';input.value=q;return search();});
    select.onchange=search;
    input.value=arg.query||'';
    select.value=arg.kind||'';
    if(input.value||select.value)search();
    else {
      host.querySelector('.report-view').innerHTML=`<div class="report-choices">${Object.entries(Desk.captions).map(([k,v],i)=>
        `<button data-kind="${k}" style="--tone:var(--slice${i%6+1})">${icon(['doc','cert','contract','leaf','scale','truck','trend','archive','bars','folder'][i])}${esc(v)}</button>`).join('')}</div>`;
      controls(host,'kind',k=>{select.value=k;return search();});
    }
    input.focus();
  }
  return {load,exportBar,bindFiles,download};
})();
page('reports',{el:'pageReports',title:'검색·보고서',sub:'조회 결과와 원본 자료',icon:'search',load:Reports.load});
