/* 5분마다 재검사한 상태만 조회하고, 상세 내역은 요청할 때 새로 읽는다. */
(()=>{
  const money=(v,u='t',detail=false)=>Number.isFinite(v)?esc(u==='원'?nf(v):quantityText(v))+' '+esc(u):'–';
  const cls={'미확인':'pending','차이':'bad','초과':'bad','일치':'ok','제외':'other'};
  const priority={'차이':0,'초과':1,'미확인':2,'일치':3,'제외':4};
  function fill(ctx,data,start){
    const p=ctx.el.querySelector('.da26'), b=data.balance;
    const groups=data.groups, selected=groups.find(g=>g.label===start)||groups[0];
    const summaries={
      '허가 잔량':'잔량 있음 '+b.positive+'건 · 전량 소진 '+b.zero+'건 · 초과 '+b.excess+'건 ('+money(b.excessTons)+') · 미확정 '+b.pending+'건',
      '증명 발급':'당사 '+b.own+'건 중 허가 미연결 '+b.unlinked+'건 · 타사 '+b.external+'건 별도',
      '증명 신청':'발급 수량 연결 '+(data.certLinked??'–')+'건 · '+money(data.certTons),
      '공급 계약':'원계약 기재 총액 '+money(data.contractAmount,'원')+' · 부가세 포함'
    };
    p.innerHTML='<div class="da-head"><span>2026년 이후 업무 자료 · 잔량과 발급은 원장 전체<br>최근 발급 '+esc(data.asOf)+' · 검사 '+esc(data.checked.replace('T',' ').slice(0,16))+'</span><div class="da-bar"><button type="button" class="btn small" data-audit-xlsx>'+icon('download')+'엑셀 받기</button><button type="button" class="btn small" data-audit-pdf>'+icon('download')+'허가·입고 PDF</button></div></div>'+
      '<div class="da-groups">'+groups.map((g,i)=>'<button type="button" data-gi="'+i+'"><span>'+esc(g.metric)+'</span><b>'+money(g.total)+'</b><small>집계 '+g.included+' / '+g.count+'건</small></button>').join('')+'</div>'+
      '<div class="da-note"></div><div class="da-bar"><div class="da-tabs"></div><input type="search" aria-label="검증 내역 검색" placeholder="업체·현장·번호 찾기"></div><div class="da-list"></div>'+
      '<details><summary>검사 범위와 원장 참고사항 · '+data.issues.length+'건</summary><p>일치는 표시한 수치와 연결 상태에 한정합니다. 원문 연결은 파일 접근 여부입니다. 업무별 합계 기준과 검사 결과는 별도로 표시합니다. 미확인 수량은 0으로 처리하지 않습니다.</p><p>'+esc(data.archive)+' '+esc(data.baseline)+' · 미처리 파일 '+data.pendingFiles+'건</p>'+data.issues.map(x=>'<p>'+esc(x)+'</p>').join('')+'</details>';
    const q=s=>p.querySelector(s), search=q('input'), list=q('.da-list');
    q('[data-audit-pdf]').onclick=q('[data-audit-xlsx]').onclick=async function(){
      const pdf=this.hasAttribute('data-audit-pdf');
      this.disabled=true;
      try{
        const resp=await fetch('/api/data-audit.'+(pdf?'pdf':'xlsx'),{headers:{'X-Mui':'1'},cache:'no-store'});
        if(!resp.ok||!resp.headers.get('content-type')?.includes(pdf?'application/pdf':'spreadsheetml')) throw Error('파일을 받을 수 없습니다. 잠금과 원장 연결을 확인하세요.');
        const a=document.createElement('a');a.href=URL.createObjectURL(await resp.blob());a.download=pdf?'수집허가와_원재료입고.pdf':'수량_원본_검증.xlsx';
        document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),60000);
      }catch(e){ctx.msg(e.message)}finally{this.disabled=false}
    };
    let g=selected, status='', count=30;
    function rows(){
      const f=search.value.toLowerCase().trim().split(/\s+/);
      const rs=data.rows.filter(r=>r.group===g.label&&(!status||r.status===status)&&f.every(t=>[r.ref,r.company,r.name,r.reason,r.source].join(' ').toLowerCase().includes(t))).sort((a,b)=>priority[a.status]-priority[b.status]||Math.abs(b.diff||0)-Math.abs(a.diff||0));
      list.innerHTML=rs.length?'<table><thead><tr><th>판정</th><th>내역 · 검사 기준</th><th>기재값</th><th>비교값</th><th>차이</th><th>원문</th></tr></thead><tbody>'+
        rs.slice(0,count).map((r,i)=>'<tr><td><span class="da-'+cls[r.status]+'">'+esc(r.status)+'</span></td><td class="da-name"><b>'+esc(r.name)+'</b><small>'+esc([r.ref,r.company].filter(Boolean).join(' · '))+'</small><small>'+esc(r.reason)+'</small></td>'+
        [r.qty,r.base,r.diff].map(v=>'<td class="n">'+money(v,r.unit,true)+'</td>').join('')+'<td>'+(!r.linked?'미연결':r.kind==='balance'?'<a class="btn sub small" href="/api/balance/source?id='+encodeURIComponent(r.key)+'">받기</a>':'<button class="btn sub small" data-open="'+i+'">열기</button>')+'</td></tr>').join('')+'</tbody></table>'+
        (rs.length>count?'<button class="btn sub small" data-more>더 보기 · '+count+' / '+rs.length+'</button>':''):'<p>조건에 맞는 내역이 없습니다.</p>';
      list.querySelectorAll('[data-open]').forEach(el=>el.onclick=async()=>{
        const r=rs[Number(el.dataset.open)];
        try{await post('/api/records/open',{kind:r.kind,key:r.key,folder:false})}catch(e){ctx.msg(e.message)}
      });
      const more=q('[data-more]');if(more)more.onclick=()=>{count+=30;rows()};
    }
    function reset(){
      list.scrollTop=0;count=30;
      p.querySelectorAll('[data-st]').forEach(el=>el.setAttribute('aria-pressed',el.dataset.st===status));
      rows();
    }
    function render(){
      status='';search.value='';
      p.querySelectorAll('[data-gi]').forEach(el=>el.setAttribute('aria-pressed',groups[Number(el.dataset.gi)]===g));
      q('.da-note').innerHTML='<b>'+esc(g.label)+' · 원문 연결 '+g.linked+' / '+g.count+'건</b> '+esc(summaries[g.label]||'')+'<div>'+esc(g.note)+'</div>';
      q('.da-tabs').innerHTML=['','차이','초과','미확인','일치','제외'].filter(k=>!k||g.states[k]).map(k=>'<button class="da-'+(cls[k]||'all')+'" data-st="'+k+'">'+(k||'전체')+' '+(k?g.states[k]:g.count)+'</button>').join('');
      p.querySelectorAll('[data-st]').forEach(el=>el.onclick=()=>{status=el.dataset.st;reset()});reset();
    }
    p.querySelectorAll('[data-gi]').forEach(el=>el.onclick=()=>{g=groups[Number(el.dataset.gi)];render()});
    search.oninput=reset;render();
  }
  window.openDataAudit=async(start='공급 계약')=>{
    const ctx=modal({title:'수량·원문 검증',wide:true,html:'<div class="da26" role="region" aria-label="원장 검증 결과"><span class="spin"></span> 수량과 근거 파일을 확인하고 있습니다.</div>'});
    ctx.el.classList.add('da-modal');
    try{const data=await api('/api/data-audit');if(ctx.el.isConnected){fill(ctx,data,start);updateBadge()}}
    catch(e){ctx.el.querySelector('.da26').textContent='검증 결과를 읽지 못했습니다. '+e.message}
  };
  function attach(){
    for(const [sel,initial] of [['#home .desk-title .desk-actions','공급 계약'],['#alloc .fd-top','허가 잔량']]){
      const host=document.querySelector(sel);if(!host||host.querySelector('.da-launch'))continue;
      const btn=document.createElement('button');btn.type='button';btn.className='btn sub da-launch';btn.innerHTML=icon('check')+'수량 검증';btn.onclick=()=>window.openDataAudit(initial);
      if(initial==='허가 잔량'){
        const docs=host.querySelector('[data-doc]');
        const box=document.createElement('div');box.className='da-launch-row';box.appendChild(btn);if(docs)box.appendChild(docs);host.appendChild(box);
      }else host.prepend(btn);
    }
  }
  async function updateBadge(){
    if(document.hidden||!document.querySelector('#lock.hidden')||!document.querySelector('.da-launch'))return;
    let result;
    try{result=await api('/api/data-audit/status',{cache:'no-store'})}catch(e){result={state:'error'}}
    const ready=result.state==='ready'||result.state==='partial';
    const label=ready?'차이 '+result.differences+'건'+(result.state==='partial'?' · 일부 누락':''):result.state==='error'?'검사 보류':'검사 중';
    document.querySelectorAll('.da-launch').forEach(btn=>{
      let badge=btn.querySelector('.da-count');
      if(!badge){badge=document.createElement('span');badge.className='da-count';btn.appendChild(badge)}
      badge.textContent=label;
      btn.title=ready?result.checked.slice(0,16).replace('T',' ')+' 검사 · 허가 초과 '+result.excess+'건 · 미확정 '+result.pending+'건 · 참고 '+result.issues+'건':'검증 내역을 다시 조회합니다.';
    });
  }
  function mount(){
    setTimeout(updateBadge,5500);setInterval(updateBadge,30000);document.addEventListener('visibilitychange',updateBadge);
    attach();for(const id of ['home','alloc']){const section=document.getElementById(id);if(section)new MutationObserver(attach).observe(section,{childList:true})}
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',mount);else mount()
})();

