/* 남동발전 계약별 월 단가. 계약·기성 원장과 분리해 조회하고 원본 증빙으로 연결한다. */
(() => {
  'use strict';
  const endpoint='/api/koen-index';
  const number=value=>Number.isFinite(value)?value.toLocaleString('ko-KR',{maximumFractionDigits:0}):'—';
  const precise=value=>Number.isFinite(value)?value.toLocaleString('ko-KR',{minimumFractionDigits:2,maximumFractionDigits:2}):'—';
  const signed=value=>Number.isFinite(value)&&value>0?'+'+unitPriceText(value):unitPriceText(value);
  const vat=r=>r.vat==='포함'||r.vat==='별도'||r.vat==='제외'?'부가세 '+r.vat:'부가세 확인 필요';
  const label=r=>r.contract||r.id||'계약 미확인';
  const monthNum=s=>/^\d{4}-(0[1-9]|1[0-2])$/.test(s)?Number(s.slice(0,4))*12+Number(s.slice(5))-1:null;
  const monthKey=x=>Math.floor(x/12)+'-'+String(x%12+1).padStart(2,'0');
  const metaText=x=>x==null?'':typeof x==='string'?x:x.message||x.note||x.reason||'근거 확인 필요';
  const tone=i=>'var(--c'+([1,2,3,4,5,6][i%6])+')';
  const ok=r=>r.confirmed===true&&r.status==='날인 확정'&&Number.isFinite(r.index)&&monthNum(r.month)!=null;
  const escVal=x=>esc(x==null||x===''?'—':x);
  async function download(button,url) {
    if(button.disabled)return;
    const old=button.innerHTML;
    button.disabled=true; button.textContent='준비 중…';
    try {
      const res=await fetch(url,{headers:{'X-Mui':'1'}});
      if(res.status===401)showLock();
      if(!res.ok)throw Error((await res.json().catch(()=>({}))).error||'파일을 준비하지 못했습니다.');
      const fn=res.headers.get('Content-Disposition')?.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
      if(!fn)throw Error('원본 파일명을 확인할 수 없습니다.');
      const a=document.createElement('a');
      a.download=decodeURIComponent(fn); a.href=URL.createObjectURL(await res.blob());
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(()=>URL.revokeObjectURL(a.href),60000);
    } catch(e) {toast(e.message,'bad');}
    finally {button.innerHTML=old;button.disabled=false;}
  }

  // 한 계약의 연속된 월만 잇는다. 비어 있는 달과 검증 보류 건은 0으로 대체하지 않는다.
  function chart(rows,colors,showBase) {
    const verified=rows.filter(ok);
    if(!verified.length)return '<p class="ki-empty">선택한 조건에 그래프로 표시할 월 단가가 없습니다.</p>';
    if(new Set(verified.map(vat)).size!==1||vat(verified[0]).includes('확인'))
      return '<p class="ki-empty">부가세 기준이 달라 계약별로 조회하세요.</p>';
    const months=rows.map(r=>monthNum(r.month)).filter(x=>x!=null);
    const first=Math.min(...months),last=Math.max(...months),span=last-first;
    if(span>120)return '<p class="ki-empty">표시 기간이 길어 계약이나 적용월을 선택해 주세요.</p>';
    const values=verified.map(r=>r.index);
    const base=showBase&&verified.every(r=>Number.isFinite(r.base)&&r.base===verified[0].base)?verified[0].base:null;
    if(base!=null)values.push(base);
    const low=Math.min(...values),high=Math.max(...values);
    const step=Math.max(1000,Math.ceil((high-low)/4000)*1000);
    const min=Math.floor(low/step)*step-(high===low?step:0);
    const ticks=Math.max(2,Math.ceil((high-min)/step));
    const max=min+step*ticks;
    const x=m=>span===0?50:4+92*(m-first)/span;
    const y=v=>100*(max-v)/(max-min);
    const parts=[];
    const axis=Array.from({length:ticks+1},(_,i)=>`<span class="ki-tick" style="bottom:${100*i/ticks}%"><span>${number(min+i*step)}</span></span>`).join('');
    const labels=Array.from({length:span+1},(_,i)=>{
      const ym=monthKey(first+i);
      return `<span class="ki-month" style="left:${x(first+i)}%">${i===0||ym.endsWith('-01')?ym.replace('-','.'):+ym.slice(5)+'월'}</span>`;
    }).join('');
    if(base!=null)parts.push(`<line x1="0" x2="100" y1="${y(base)}" y2="${y(base)}" stroke="var(--mut)" stroke-dasharray="5 4" vector-effect="non-scaling-stroke"/>`);
    const keys=[...new Set(verified.map(label))].sort((a,b)=>a.localeCompare(b,'ko',{numeric:true}));
    const dots=[],legend=[];
    for(const k of keys){
      const series=verified.filter(r=>label(r)===k).sort((a,b)=>a.month.localeCompare(b.month));
      const c=colors.get(k);
      const fixed=series.every(r=>r.pricing?.includes('고정'));
      legend.push(`<button type="button" data-ki-pick="${esc(k)}" style="--ki-tone:${c}" title="${esc(k)} 단가만 보기"><i class="${fixed?'ki-square':''}"></i>${esc(k)}${fixed?' 고정':''}</button>`);
      let prev=null;
      for(const r of series){
        const mo=monthNum(r.month),px=x(mo),py=y(r.index);
        if(prev&&prev.mo+1===mo)parts.push(`<line x1="${prev.px}" y1="${prev.py}" x2="${px}" y2="${py}" stroke="${c}" stroke-width="2.5" vector-effect="non-scaling-stroke"/>`);
        const hint=`${k} · ${r.month} · ${unitPriceText(r.index)}원/t · ${r.pricing||'월 적용단가'}`;
        dots.push(`<i class="ki-dot ${fixed?'ki-square':''}" style="--ki-tone:${c};left:${px}%;top:${py}%" title="${esc(hint)}"></i>`);
        prev={mo,px,py};
      }
    }
    if(base!=null)legend.push(`<span class="ki-base">낙찰단가 ${unitPriceText(base)}원/t</span>`);
    return `<div class="ki-chart">
      <div class="ki-charthead"><h4>월 적용단가 <small>품질 조정 전 · 원/t · ${vat(verified[0])}</small></h4>
        <span>세로축 ${number(min)} ~ ${number(max)}원/t</span></div>
      <div class="ki-keys">${legend.join('')}</div>
      <div class="ki-graph" role="img" aria-label="월별 품질 조정 전 단가 추이. 계약별 수치는 아래 표에 있습니다.">
        <div class="ki-plot" style="min-width:${Math.max(9,(span+1)*3.35)}rem">
          ${axis}${labels}<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">${parts.join('')}</svg>${dots.join('')}
        </div>
      </div>
    </div>`;
  }

  function totals(rows) {
    const xs=rows.filter(ok);
    if(!xs.length)return '<p class="ki-empty">날인 확정된 인보이스가 없습니다. 아래 표의 근거에서 PDF를 확인하세요.</p>';
    const same=new Set(xs.map(vat)).size===1&&!vat(xs[0]).includes('확인');
    const sum=key=>xs.every(r=>Number.isFinite(r[key]))?xs.reduce((a,r)=>a+r[key],0):null;
    const tons=sum('tons'),amount=same?sum('amount'):null;
    const differences=xs.filter(r=>r.discrepancy).length;
    return `<div class="ki-totals">
      <span>날인 확정 <b>${number(xs.length)}건</b></span>
      <span title="${precise(tons)} t">청구량 <b>${precise(tons)} t</b></span>
      <span>물품대 <b>${amount==null?'합계 보류':number(amount)+'원'}</b> ${same?vat(xs[0]):'부가세 기준 확인'}</span>
      ${differences?`<span class="ki-caution">비교 자료와 차이 ${number(differences)}건 · 날인 PDF 금액 반영</span>`:''}
    </div>`;
  }

  async function inspect(btn,doc,contract,refresh){
    if(!doc?.id||!doc.canSeal||doc.kind!=='인보이스 PDF'||btn.disabled)return;
    const id=doc.id;
    btn.disabled=true;
    let url='';
    try{
      const response=await fetch(endpoint+'/source?'+new URLSearchParams({id}),{headers:{'X-Mui':'1'},cache:'no-store'});
      if(response.status===401)showLock();
      if(!response.ok)throw Error('해당 원본을 열지 못했습니다. 목록을 다시 열어 주세요.');
      const file=await response.blob();
      if(!btn.isConnected||!document.querySelector('#lock.hidden'))return;
      if(!file.size || !(await file.slice(0,1024).text()).includes('%PDF-'))throw Error('PDF 원본 확인이 필요합니다.');
      url=URL.createObjectURL(new Blob([file],{type:'application/pdf'}));
      const record=sealed=>async ctx=>{
        if(ctx.el.dataset.saving)return false;
        if(!ctx.el.querySelector('[data-read]').checked){
          ctx.msg('PDF를 열어 계약과 실제 날인을 확인한 뒤 체크해 주세요.');return false;
        }
        ctx.el.dataset.saving='1';
        try{
          const data=await post(endpoint+'/seal',{id,sealed});
          if(!document.querySelector('#lock.hidden'))return;
          await refresh(data);
          toast(sealed?'날인 확인을 기록하고 집계를 갱신했습니다.':'미날인으로 기록하고 집계를 갱신했습니다.');
        }finally{delete ctx.el.dataset.saving}
      };
      const buttons=[{label:'닫기',cls:'sub'}];
      if(doc.sealed!==false)buttons.push({label:doc.sealed===true?'날인 해제':'미날인',cls:'sub',run:record(false)});
      if(doc.sealed!==true)buttons.push({label:'날인 확인',run:record(true)});
      const ctx=modal({title:contract+' · 직인 확인',wide:true,
        html:`<div class="ki-inspect">
          <a class="btn small sub" download="${esc(doc.name)}" href="${url}">${icon('download')} PDF 원본 받기</a>
          <span>${escVal(doc.name)}</span>
          <p>${escVal(doc.preview)}</p>
          <iframe title="날인 PDF 원문" src="${url}"></iframe>
          <small>미리보기가 열리지 않으면 PDF 원본을 내려받아 확인하세요. 미날인 자료는 확정 합계에서 제외됩니다.</small>
          <label><input type="checkbox" data-read> 원본의 계약번호, 납품월, 물품대와 실제 직인 유무를 확인했습니다.</label>
        </div>`,buttons});
      const observer=new MutationObserver(()=>{
        if(!ctx.el.isConnected){observer.disconnect();URL.revokeObjectURL(url)}
      });
      observer.observe(document.body,{childList:true});
    }catch(e){if(url)URL.revokeObjectURL(url);toast(e.message,'bad')}
    finally{btn.disabled=false}
  }

  function table(rows,colors){
    if(!rows.length)return '';
    return `<div class="ki-table" role="region" aria-label="남동발전 월 단가표" tabindex="0">
      <table><thead><tr><th>적용월</th><th>계약 · 계약자</th><th>단가 구분</th><th class="n">낙찰단가</th><th class="n">월 적용단가</th>
      <th class="n">품질 등 조정</th><th class="n">인보이스</th><th>확정 기준</th><th>근거</th></tr></thead>
      <tbody>${rows.map((r,i)=>{
        const k=label(r),sources=Array.isArray(r.sources)?r.sources:[];
        const note=[metaText(r.note),metaText(r.contractNote)].filter(Boolean).join(' · ');
        const detail=[...sources].sort((a,b)=>Number(b.id===r.sealedId)-Number(a.id===r.sealedId)).map(d=>`<div class="ki-evidence">
           <button class="ki-file ${d.sealed?'ki-sealed':''}" type="button" data-ki-source="${esc(d.id)}" ${d.id?'':'disabled'}>
            ${icon('download')}<span><b>${escVal(d.kind)}${d.sealed?' · 날인':d.sealed===false&&d.kind==='인보이스 PDF'?' · 미날인':''}</b> ${escVal(d.name)}${d.ref?`<small>${esc(d.ref)}</small>`:''}</span></button>
           ${d.canSeal&&d.kind==='인보이스 PDF'?`<button type="button" class="btn sub small" data-ki-inspect="${esc(d.id)}">${d.sealed==null?'직인 확인하기':'날인 기록 변경'}</button>`:''}
           </div>`).join('');
        return `<tr class="ki-row" style="--ki-tone:${colors.get(k)}">
          <td>${r.month?esc(r.month.replace('-','.')):'미확인'}</td>
          <td><button type="button" class="ki-code" data-ki-pick="${esc(k)}" title="${escVal(r.code)}">${esc(k)}</button><small>${escVal(r.company)}</small></td>
          <td>${escVal(r.pricing)}<small>${vat(r)}</small></td>
          <td class="n">${unitPriceText(r.base)}${r.contractNote?`<small class="ki-flag" title="${esc(r.contractNote)}">계약 참고</small>`:''}</td><td class="n ki-applied">${unitPriceText(r.index)}</td>
          <td class="n">${signed(r.adjustment)}</td><td class="n">${unitPriceText(r.settled)}</td>
          <td><span class="ki-state ${ok(r)?'ki-ok':r.status==='자료 없음'?'ki-none':''}">${esc(r.status||'확인 필요')}</span>${r.discrepancy?'<small class="ki-flag">비교 자료 차이</small>':''}</td>
          <td>${ok(r)&&r.sealedId?`<button type="button" class="ki-doc ki-sealed" data-ki-source="${esc(r.sealedId)}" aria-label="${esc(k)} ${esc(r.month)} 날인 PDF 받기">PDF ↓</button>`:''}<button type="button" class="ki-doc" data-ki-doc="${i}" aria-expanded="false" aria-label="${esc(k)} ${esc(r.month||'월 미확인')} 근거 보기">${sources.length?sources.length+'건':'상세'}</button></td>
        </tr><tr class="ki-detail" data-ki-info="${i}" hidden><td colspan="9">
          <div><b>${escVal(r.code)}</b> · 계약일 ${escVal(r.date)} · 납품기간 ${escVal(r.delivery)} · 청구량 ${precise(r.tons)} t · 물품대 ${number(r.amount)}원</div>
          ${Number.isFinite(r.advance)||Number.isFinite(r.payable)?`<div>선금 정산액 ${number(r.advance)}원 · 지급 예정액 ${number(r.payable)}원</div>`:''}
          <div>낙찰단가 대비 ${signed(r.delta)}원/t${r.pricing==='지수 연동'?` · 계약 가산액 ${unitPriceText(r.fixed)}원/t · 역산 지수분 ${unitPriceText(r.indexComponent)}원/t (월 적용단가에서 가산액 차감)`:''}</div>
          ${note?`<div class="ki-info">${esc(note)}</div>`:''}
          <div class="ki-files">${detail||'연결된 원본이 없습니다.'}</div>
        </td></tr>`;
      }).join('')}</tbody></table></div>`;
  }

  function mount(before,arg={}){
    if(!before)return;
    const host=document.createElement('details');
    host.className='ki-block';
    host.innerHTML=`<summary>${icon('trend')}<strong>남동발전 월별 인덱스 단가</strong>
        <span class="ki-sub">계약별 단가 추이 · 품질 조정 · 인보이스</span>
        <span class="ki-more"></span></summary>
      <div class="ki-main" aria-live="polite"></div>`;
    before.before(host);
    const root=host.querySelector('.ki-main');
    const contract=String(arg?.contract||''),month=String(arg?.month||'');
    let serial=0, selected=contract, period=month;
    async function load(snapshot){
      const session=++serial;
      root.innerHTML='<div class="ki-empty" role="status">월별 단가를 불러오고 있습니다.</div>';
      try {
        const data=Array.isArray(snapshot?.rows)?snapshot:await api(endpoint);
        if(!host.isConnected||serial!==session)return;
        if(!Array.isArray(data.rows))throw Error('단가 자료를 읽지 못했습니다.');
        const rows=data.rows;
        const keys=[...new Set(rows.map(label))].sort((a,b)=>a.localeCompare(b,'ko',{numeric:true}));
        const colors=new Map(keys.map((k,i)=>[k,tone(i)]));
        const months=[...new Set(rows.map(r=>r.month).filter(m=>monthNum(m)!=null))].sort().reverse();
        const byId=rows.find(r=>r.id===selected||label(r)===selected);
        if(byId)selected=label(byId);
        const opts=(items,value)=>[...items,...(value&&!items.includes(value)?[value]:[])].map(k=>`<option value="${esc(k)}">${esc(k)}</option>`).join('');
        const issues=Array.isArray(data.issues)?data.issues.map(metaText).filter(Boolean):[];
        root.innerHTML=`<div class="ki-controls">
          <label>계약<select name="ki-contract"><option value="">전체 계약</option>${opts(keys,selected)}</select></label>
          <label>적용월<select name="ki-month"><option value="">전체 월</option>${opts(months,period)}</select></label>
          <button type="button" class="btn sub small" data-ki-reset>초기화</button>
          <span class="ki-date">${data.asOf?esc(data.asOf)+' 조회':''}</span>
          <button type="button" class="btn sub small file-xlsx" data-ki-download>${icon('download')} 엑셀 받기</button>
        </div><div class="ki-result"></div>
        ${issues.length?`<details class="ki-issues"><summary>원본 확인 ${issues.length}건</summary>${issues.map(x=>`<p>${esc(x)}</p>`).join('')}</details>`:''}`;
        const pick=root.querySelector('[name=ki-contract]'), time=root.querySelector('[name=ki-month]');
        const button=root.querySelector('[data-ki-download]');
        pick.value=selected;time.value=period;
        function draw(){
          selected=pick.value;period=time.value;
          const rs=rows.filter(r=>(selected?label(r)===selected:r.month||r.status!=='자료 없음')&&(!period||r.month===period))
            .sort((a,b)=>(b.month||'').localeCompare(a.month||'')||label(a).localeCompare(label(b),'ko',{numeric:true}));
          const valid=rs.filter(ok).length;
          const unresolved=rs.filter(r=>r.status==='자료 없음').length;
          const pending=rs.length-valid-unresolved;
          button.disabled=!rs.length;
          root.onclick=event=>handle(event,rs);
          root.querySelector('.ki-result').innerHTML=rs.length?`${totals(rs)}${chart(rs,colors,Boolean(selected))}
            <div class="ki-caption"><b>품질 조정 전후 단가 <small>원/t</small></b>
            <span>${rs.length}건 · 날인 확정 ${valid}건${pending?' · 확인 필요 '+pending+'건':''}${unresolved?' · 자료 없음 '+unresolved+'건':''}</span></div>
            ${table(rs,colors)}
            <p class="ki-note">월 적용단가는 품질 조정 전 금액입니다. 청구 합계와 그래프에는 직인이 확인된 PDF만 반영합니다. 엑셀은 참고 자료입니다. 근거에서 계약 참고사항과 낙찰단가 대비 차이를 볼 수 있습니다.</p>`:
            '<p class="ki-empty">해당 계약과 적용월에 맞는 단가 자료가 없습니다.</p>';
        }
        pick.onchange=draw;time.onchange=draw;
        root.querySelector('[data-ki-reset]').onclick=()=>{pick.value=time.value='';draw();};
        button.onclick=()=>{
          const p=new URLSearchParams();
          if(selected)p.set('contract',selected);
          if(period)p.set('month',period);
          download(button,endpoint+'.xlsx'+(p.size?'?'+p:''));
        };
        function handle(event,rs){
          const target=event.target.closest('button');
          if(!target)return;
          const {kiPick,kiSource,kiDoc,kiInspect}=target.dataset;
          if(kiInspect){
            const r=rs[Number(target.closest('[data-ki-info]')?.dataset.kiInfo)];
            const doc=r?.sources?.find(d=>d.id===kiInspect);
            if(doc)inspect(target,doc,label(r)+' · '+(r.month||'월 확인'),load);
          }else if(kiPick){
            pick.value=kiPick;draw();pick.focus({preventScroll:true});
          }else if(kiSource)download(target,endpoint+'/source?'+new URLSearchParams({id:kiSource}));
          else if(kiDoc!=null){
            const detail=root.querySelector('[data-ki-info="'+kiDoc+'"]');
            if(detail){
              detail.hidden=!detail.hidden;target.setAttribute('aria-expanded',String(!detail.hidden));
              if(!detail.hidden)detail.scrollIntoView({block:'nearest'});
            }
          }
        };
        draw();
      }catch(e){
        if(session!==serial)return;
        root.innerHTML=`<p class="ki-empty">${esc(e.message)} <button class="btn sub small" type="button">다시 읽기</button></p>`;
        root.querySelector('button').onclick=load;
      }
    }
    let timer;
    function schedule(){
      clearTimeout(timer);
      if(host.open && host.isConnected)timer=setTimeout(()=>{
        if(!host.open||!host.isConnected)return;
        if(!document.hidden&&!document.querySelector('.ki-inspect')&&!root.querySelector('[data-ki-info]:not([hidden])')&&!root.contains(document.activeElement))load();
        schedule();
      },65000);
    }
    host.ontoggle=()=>{if(host.open)load();schedule()};
    if(arg?.koen){
      host.open=true;
      host.querySelector('summary').focus({preventScroll:true});
      requestAnimationFrame(()=>host.scrollIntoView({block:'start'}));
    }
  }
  window.KoenIndex={mount};
  window.openKoenIndex=(opts={})=>go('contracts2',{koen:true,...(typeof opts==='string'?{contract:opts}:opts)});
})();

