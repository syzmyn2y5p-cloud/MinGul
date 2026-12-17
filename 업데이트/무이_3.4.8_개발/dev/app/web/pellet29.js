/* 발주처별 펠릿 성적서. 평균은 수치·단위·시료 기준을 분리하고 동일 시료의 중복 항목을 제외한다. */
(() => {
  'use strict';
  const endpoint = '/api/pellet29';
  const metrics = ['저위발열량','수분','회분','내구성','미세분','겉보기밀도','고위발열량','염소','황','질소','길이','지름'];
  const fields = {year:'연도',month:'월',company:'회사',lab:'시험기관',kind:'검사 종류',origin:'원산지'};
  function origin(r){
    if(r.originGroup)return r.originGroup;
    const name=String(r.origin||'').trim().toUpperCase();
    if(['대한민국','한국','KOREA','국내산'].includes(name))return '국내산';
    return ['VIETNAM','베트남','태국','말레이시아','MALAYSIA','인도네시아','수입산'].includes(name)?'수입산':'미확인';
  }
  const items = xs => [...new Set(xs.filter(Boolean))];
  const whole = new Intl.NumberFormat('ko-KR',{maximumFractionDigits:0});
  const fixed = n => whole.format(Math.abs(n)<0.5?0:n);
  const amount = n => Number.isFinite(n) ? fixed(n) : esc(n ?? '—');
  const roundNote='정수로 반올림해 작은 값은 0으로 보일 수 있습니다. 계산과 판정은 원래 수치 기준입니다.';
  const count = xs => new Set(xs.map(r=>JSON.stringify([r.lab,r.no||r.id||r.filename]))).size;
  const cell = s => esc(s || '—');
  const sep = xs => xs.filter(Boolean).join(' · ');
  const makeOpt = (key,title,selected) => `<option value="${esc(key)}" ${key===selected?'selected':''}>${esc(title)}</option>`;
  const src = id => endpoint+'/source?'+new URLSearchParams({id});
  const status = row => row.status==='확인'?'':`<span class="pu-flag">${esc(row.status||'보류')}</span>`;
  const purpose = row => row.purpose && row.purpose!==row.kind ? `<span class="pu-type">${esc(row.purpose)}</span>` : '';
  const srcBtn = (r,id) => r.id?`<button class="btn sub small" type="button" data-pu-src="${id}" title="원본 받기 · Ctrl+클릭으로 PDF 열기">${icon('download')}원본</button>`:'—';
  let token=0, poll;

  async function getFile(url,btn,filename,open=false){
    if(btn?.disabled)return;
    const win = open ? window.open('about:blank','_blank') : null;
    if(win) win.opener=null;
    if(btn)btn.disabled=true;
    try{
      const response=await fetch(url,{headers:{'X-Mui':'1'},cache:'no-store'});
      if(response.status===401)showLock();
      if(!response.ok)throw Error((await response.json().catch(()=>({}))).error||'파일을 읽지 못했습니다.');
      const name=response.headers.get('content-disposition')?.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
      const blob=await response.blob();
      const objectUrl=URL.createObjectURL(blob);
      if(win&&!win.closed&&blob.type.split(';')[0]==='application/pdf')win.location.replace(objectUrl);
      else{
        win?.close();
        const anchor=document.createElement('a');
        anchor.download=name?decodeURIComponent(name):filename;
        anchor.href=objectUrl;document.body.appendChild(anchor);anchor.click();anchor.remove();
      }
      setTimeout(()=>URL.revokeObjectURL(objectUrl),120000);
    }catch(e){win?.close();toast(e.message,'bad')}
    finally{if(btn)btn.disabled=false}
  }

  function details(r){
    const meta=[['비교 회사',r.company],['거래처 분류','계약·보관 경로 및 원문 참조'],['의뢰·공급사',r.supplier],['시험기관',r.lab],
      ['검사 종류',sep(items([r.kind,r.purpose]))],['기준월',sep([r.month,r.basis])],['발급일',r.date],['계약',r.contract],['시료',r.sample],['원산지',origin(r)==='수입산'?sep(items([origin(r),r.origin])):origin(r)]];
    const info=meta.map(([k,v])=>v?`<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`:'').join('');
    const contents=Object.entries(r.values||{}).map(([name,v])=>
      `<tr><td>${esc(name)}</td><td class="n"><strong>${amount(v)}</strong></td><td>${cell(r.units?.[name])}</td><td>${cell(r.bases?.[name])}</td>
      <td>${r.status!=='확인'?cell(r.status):r.omitAvg?.includes(name)?'동일 시료 중복':!Number.isFinite(v)?'수치 미확정':'포함'}</td></tr>`).join('');
    const buttons=[{label:'닫기',cls:'sub'}];
    if(r.id)buttons.push({label:'원본 받기',run:async()=>{await getFile(src(r.id),null,r.filename);return false}});
    const m=modal({title:sep([r.no||'시험성적서',r.status]),wide:true,buttons,html:
      `<div class="pu-detail"><dl>${info}</dl><p>${roundNote}</p>${r.note?`<p>${esc(r.note)}</p>`:''}
      <div class="pu-scroll"><table><thead><tr><th>항목</th><th class="n">측정값</th><th>단위</th><th>측정 기준</th><th>평균 반영</th></tr></thead>
      <tbody>${contents||'<tr><td colspan="5">수치를 판독하지 못했습니다.</td></tr>'}</tbody></table></div>
      <p>${esc(sep([r.filename,r.page?r.page+'쪽':'']))}</p></div>`});
    m.el.querySelector('.x').focus({preventScroll:true});
  }

  // 숫자가 아닌 검출한계·부등호와 중복 성분은 원자료에만 보인다.
  function groupMetrics(rows){
    const result=new Map();
    for(const r of rows){
      if(r.status!=='확인')continue;
      for(const [key,value] of Object.entries(r.values||{})){
        if(!Number.isFinite(value)||r.omitAvg?.includes(key))continue;
        const unit=r.units?.[key]||'',base=r.bases?.[key]||'';
        const id=JSON.stringify([key,unit,base]);
        if(!result.has(id))result.set(id,{id,key,unit,base,observations:[]});
        result.get(id).observations.push({company:r.company,month:r.month,value,row:r});
      }
    }
    const rank=key=>metrics.includes(key)?metrics.indexOf(key):metrics.length;
    return [...result.values()].sort((a,b)=>rank(a.key)-rank(b.key)||b.observations.length-a.observations.length||a.key.localeCompare(b.key,'ko'));
  }
  function partitions(entries){
    const buckets=new Map();
    for(const o of entries){
      const r=o.row;
      const key=JSON.stringify([o.company,r.lab,r.basis,origin(r),r.kind,r.purpose||r.kind]);
      if(!buckets.has(key))buckets.set(key,[]);
      buckets.get(key).push(o);
    }
    return [...buckets.values()].sort((a,b)=>Number(b[0].row.kind==='사후검사')-Number(a[0].row.kind==='사후검사'));
  }
  const avg=entries=>entries.reduce((n,r)=>n+r.value,0)/entries.length;
  const color=(companies,company)=>company==='미지정'?'var(--mut)':`var(--c${1+Math.max(companies.indexOf(company),0)%6})`;
  function compare(rows,g,companies,all){
    if(!g)return '<p class="pu-empty">'+(rows.length?'선택한 항목의 평균을 낼 수 없습니다. 개별 측정값은 성적서 목록에서 확인하세요.':'선택한 조건의 성적서가 없습니다.')+'</p>';
    const obs=g.observations;
    const months=items(obs.map(o=>o.month)).sort().reverse();
    if(obs.some(o=>!o.month))months.push('');
    const yearSpan=new Set(months.filter(Boolean).map(m=>m.slice(0,4))).size>1;
    const fmt=fixed;
    const grouped=companies.flatMap(company=>{
      const separate=partitions(obs.filter(o=>o.company===company));
      if(!separate.length)return [{company,entries:[],mean:null}];
      return separate.map(entries=>({company,entries,mean:avg(entries)}));
    });
    const max=Math.max(0,...grouped.map(x=>x.mean)),min=Math.min(0,...grouped.map(x=>x.mean));
    const scale=max-min||1;
    const header=months.map(m=>`<th scope="col" class="n">${!m?'월 미확인':esc((yearSpan?m.slice(0,4)+'.':'')+Number(m.slice(-2))+'월')}</th>`).join('');
    const body=grouped.map(({company,entries,mean})=>{
      const nums=entries.map(o=>o.value);
      const info=entries[0]?.row;
      const reasons=info?[
        sep([info.lab?.replace('대덕분석기술연구원','대덕'),...items([info.kind,info.purpose])]),
        sep([info.basis,origin(info)==='미확인'?'산지 미확인':origin(info)])
      ]:[];
      const note=rows.some(r=>r.company===company)?'측정값 없음':'원문 미확인';
      const limits=entries.length>1?fmt(Math.min(...nums))+' ~ '+fmt(Math.max(...nums)):entries.length?fmt(mean):'—';
      const width=100*Math.abs(mean)/scale;
      const start=100*(Math.min(0,mean)-min)/scale;
      return `<tr style="--pu-color:${color(all,company)}">
        <th scope="row"><button type="button" data-pu-company="${esc(company)}" title="${esc(company)} 성적서 조회"><i></i>${esc(company)}</button>${reasons.length?reasons.map(line=>'<small>'+esc(line)+'</small>').join(''):''}</th>
        <td class="n">${entries.length||'—'}</td>
        <td class="n" title="최소 ~ 최대 · ${limits}">${entries.length?`<div class="pu-bar"><span><i style="width:${width}%;left:${start}%"></i></span><strong>${fmt(mean)}</strong></div>${entries.length>1?'<small class="pu-mini-range">'+limits+'</small>':''}`:`<small>${note}</small>`}</td>
        <td class="n pu-range">${limits}</td>
        ${months.map(m=>{
          const part=entries.filter(o=>o.month===m);
          if(!part.length)return '<td class="n pu-gap">—</td>';
          return `<td class="n"><button type="button" class="pu-month" data-pu-period="${esc(m)}" data-pu-who="${esc(company)}" data-pu-lab="${esc(info.lab)}" data-pu-kind="${esc(info.kind)}" data-pu-origin="${esc(origin(info))}"
            title="${esc(sep([company,m,part.length+'건','성적서 보기']))}">${fmt(avg(part))}</button></td>`;
        }).join('')}</tr>`;
    }).join('');
    const basis=items(obs.map(o=>o.row.basis));
    const uses=items(obs.map(o=>o.row.purpose)).filter(p=>/시험|입찰/.test(p));
    const origins=items(obs.map(o=>origin(o.row)));
    const note=sep([basis.join('·'),origins.length===1?'원산지 '+origins[0]:origins.join('·')+' 포함',uses.length?uses.join('·')+' 포함':'','측정값 단순평균','중복 항목과 검출한계 표기는 제외']);
    return `<div class="pu-scroll" role="region" aria-label="회사별·월별 측정값" tabindex="0"><table class="pu-chart${months.length>4?' pu-tight':''}"><thead><tr><th scope="col">비교 회사</th>
      <th scope="col" class="n">측정 수</th><th scope="col" class="n">기간 평균${g.unit?' ('+esc(g.unit)+')':''}</th><th scope="col" class="n pu-range">최소 ~ 최대</th>${header}</tr></thead>
      <tbody>${body}</tbody></table></div><div class="pu-note">${esc(note)}</div>`;
  }

  function ledger(rows,all,metric){
    if(!rows.length)return '<p class="pu-empty">해당 조건의 성적서가 없습니다.</p>';
    const keys=items([metric?.key,'저위발열량','수분','회분','고위발열량','미세분','내구성',...rows.flatMap(r=>Object.keys(r.values||{}))])
      .filter(k=>rows.some(r=>r.values?.[k]!=null)).slice(0,3);
    const fallback=r=>Object.entries(r.values||{}).slice(0,2).map(([k,v])=>esc(k)+' <b>'+amount(v)+'</b> '+esc(r.units?.[k])).join(' · ');
    const columns=keys.map(k=>`<th class="n">${esc(k)}</th>`).join('');
    return `<div class="pu-scroll pu-records" tabindex="0" role="region" aria-label="성적서별 측정 결과"><table>
      <thead><tr><th>기준월</th><th>회사 · 의뢰사</th><th>시험기관 · 번호</th><th>검사 구분</th>${columns}<th>상세 · 원본</th></tr></thead>
      <tbody>${rows.map((r,i)=>`<tr>
        <td>${cell(r.month)}<small>${cell(r.basis)}</small></td>
        <td><b style="color:${color(all,r.company)}">${cell(r.company)}</b><small>${esc(r.supplier)}</small></td>
        <td>${cell(r.lab)}<small>${cell(r.no)}</small></td>
        <td>${cell(r.kind)}${purpose(r)}${status(r)}<small>${esc(sep([r.contract||r.date,origin(r)]))}</small></td>
        ${keys.length&&!keys.some(k=>r.values?.[k]!=null)&&fallback(r)?'<td colspan="'+keys.length+'">'+fallback(r)+'</td>':keys.map(k=>{
          const val=r.values?.[k];
          if(val==null)return '<td class="n pu-gap">—</td>';
          const sub=sep([r.units?.[k],r.bases?.[k],r.omitAvg?.includes(k)?'중복':'']);
          return `<td class="n"><b>${amount(val)}</b><small>${esc(sub)}</small></td>`;
        }).join('')}
        <td><div class="pu-links"><button type="button" class="btn sub small" data-pu-detail="${i}" title="전체 검사 항목 보기">상세</button>${srcBtn(r,i)}</div></td>
        </tr>`).join('')}</tbody></table></div>`;
  }


  function brief(g,params,updated){
    const rows=g.observations;
    const label=sep([g.key,g.unit||'단위 미기재',g.base||'기준 미기재']);
    const lines=[sep(['펠릿 시험성적서',label,updated]),
      sep(Object.keys(fields).map(k=>params[k]?fields[k]+' '+params[k]:'전체 '+fields[k])),
      roundNote,
      '측정값 단순평균. 동일 시료 중복 항목, 부등호, 초안과 보류 건은 반영하지 않음.',
      '입찰용과 기준시험은 납품 실적이 아님. 계약 기준이 없으면 합격 여부를 판정할 수 없음.'];
    const describe=arr=>{
      const v=arr.map(o=>o.value);
      return sep([arr.length+'건','평균 '+fixed(avg(arr))+' '+g.unit,arr.length>1?'범위 '+fixed(Math.min(...v))+' ~ '+fixed(Math.max(...v))+' '+g.unit:'']);
    };
    for(const c of items(rows.map(o=>o.company))){
      for(const entries of partitions(rows.filter(o=>o.company===c))){
        const rec=entries[0].row;
        for(const m of [...new Set(entries.map(o=>o.month))].sort()){
          const sample=entries.filter(o=>o.month===m);
          const ids=items(sample.map(o=>o.row.no)).join(', ');
          lines.push(sep([c,m||'월 미확인',rec.basis||'월 기준 미상',rec.lab||'기관 미상',origin(rec),...items([rec.kind||'검사 미상',rec.purpose]),describe(sample),ids]));
        }
      }
    }
    return lines.join('\n');
  }

  function display(root,data,params){
    const byIssued=params.by==='issued';
    const base=(data.rows||[]).map(r=>byIssued?{...r,month:(r.date||'').slice(0,7),basis:'발급월',note:sep(['원래 기준 '+r.month+' '+r.basis,r.note])}:r);
    const rows=base.map(r=>({...r,company:r.company||'미지정',month:/^\d{4}-(0[1-9]|1[0-2])$/.test(r.month)?r.month:''}))
      .sort((a,b)=>b.month.localeCompare(a.month)||(b.date||'').localeCompare(a.date||'')||a.company.localeCompare(b.company,'ko'));
    const all=items([...(data.companies||[]),...rows.map(r=>r.company)]);
    const options={
      year:items(rows.map(r=>r.month.slice(0,4))).sort().reverse(),
      month:Array.from({length:12},(_,i)=>String(i+1).padStart(2,'0')),
      company:all,lab:items(rows.map(r=>r.lab)),kind:items(rows.map(r=>r.kind)),origin:['국내산','수입산','미확인']
    };
    if(params.year===undefined&&options.year.length)params.year=options.year[0];
    for(const k of Object.keys(fields)){
      const value=params[k];
      if(value==null)continue;
      const v=k==='month'&&value?String(value).padStart(2,'0'):String(value);
      if(v&&!options[k].includes(v))options[k].push(v);
      params[k]=v;
    }
    const captions={year:v=>v+'년',month:v=>Number(v)+'월'};
    const selects=Object.entries(fields).map(([k,label])=>
      `<label>${label}<select data-filter="${k}">${makeOpt('','전체 '+label,params[k])}
        ${options[k].map(v=>makeOpt(v,captions[k]?captions[k](v):v,params[k])).join('')}</select></label>`).join('');
    const pending=data.pending||[];
    const checks=pending.length?`<details class="pu-box pu-pending"><summary>${icon('alert')}원문 확인 필요 · 전체 ${pending.length}건</summary>
      <div class="pu-scroll"><table><thead><tr><th>자료명</th><th>확인할 내용</th><th>원본</th></tr></thead>
      <tbody>${pending.map((r,i)=>`<tr><td>${cell(r.filename)}</td><td>${cell(r.reason)}</td><td>${srcBtn(r,'p'+i)}</td></tr>`).join('')}</tbody></table></div></details>`:'';
    root.innerHTML=`<div class="pu-header">
      <div><h2>${icon('flask')}펠릿 시험성적서</h2>
        <div class="pu-meta" role="status">${data.scanning?'<span class="spin"></span> 원본 확인 중':esc(sep([data.updated?'자료 확인 '+data.updated:'',data.skipped?'판독 오류 '+data.skipped+'건':'']))}</div></div>
      <div class="pu-actions"><button type="button" class="btn sub" data-pu-formal>${icon('contract')}업무보고서</button><button type="button" class="btn sub" data-pu-refresh ${data.scanning?'disabled':''}>새로 읽기</button>
        <button type="button" class="btn sub" data-pu-save="xlsx">${icon('table')}엑셀 받기</button><button type="button" class="btn sub" data-pu-save="pdf">${icon('doc')}PDF 받기</button></div></div>
      <div class="pu-meta">${roundNote}</div>
      <div class="pu-by" role="group" aria-label="조회할 날짜">
        <button type="button" class="btn sub small" data-pu-by="base" aria-pressed="${!byIssued}">검사 기준월</button>
        <button type="button" class="btn sub small" data-pu-by="issued" aria-pressed="${byIssued}">성적서 발급월</button>
        <span>${byIssued?'발급일 기준 · 상세에서 원래 기준월 확인':'시료채취·입고·청구 등 원래 기준월로 구분'}</span></div>
      <div class="pu-filters pu-box">${selects}<button type="button" class="btn sub" data-pu-reset>${icon('undo')}초기화</button></div>
      <section class="pu-box" aria-label="품질 비교">
        <div class="pu-head"><h3>${icon('bars')}회사별 월평균</h3><select data-pu-metric aria-label="측정 항목 · 단위 · 기준"></select>
          <div class="pu-totals" aria-live="polite"></div></div>
        <div data-pu-graph></div>
      </section>
      <section class="pu-box" data-pu-ledger>
        <div class="pu-head"><h3>${icon('files')}성적서 목록</h3><span class="pu-record-count"></span>
        <span class="pu-hint">상세에서 전체 성분과 측정 기준을 볼 수 있습니다.</span></div>
        <div data-pu-list></div>
      </section>${checks}`;
    const q=selector=>root.querySelector(selector);
    let view=[],groups=[];
    function filter(){
      view=rows.filter(r=>(!params.year||r.month.startsWith(params.year+'-'))&&(!params.month||r.month.endsWith('-'+params.month))
        &&(!params.origin||origin(r)===params.origin)&&['company','lab','kind'].every(k=>!params[k]||r[k]===params[k]));
      const approved=view.filter(r=>r.status==='확인');
      groups=groupMetrics(view);
      let g=groups.find(x=>x.id===params.metric)||groups[0];
      if(params.metric && !groups.some(x=>x.id===params.metric)){
        try{
          const exact=JSON.parse(params.metric);
          if(Array.isArray(exact)&&exact.length===3&&exact.every(t=>typeof t==='string')){
            const [key,unit,base]=exact;
            g=undefined;
            groups.unshift({key,unit,base,id:params.metric,observations:[]});
          }
        }catch{}
      }
      if(g)params.metric=g.id;
      const selector=q('[data-pu-metric]');
      selector.disabled=!groups.length;
      selector.innerHTML=groups.length?groups.map(x=>makeOpt(x.id,sep([x.key+(x.unit?' ('+x.unit+')':''),x.base||'기준 미기재']),params.metric)).join(''):
        makeOpt('','측정값 없음','');
      q('.pu-totals').innerHTML=`<span>확인 <b>${count(approved)}</b>건</span>
        <span>측정값 <b>${g?.observations.length||0}</b>개</span>`;
      q('[data-pu-graph]').innerHTML=compare(view,g,params.company?[params.company]:all.filter(c=>all.indexOf(c)<7||view.some(r=>r.company===c)),all);
      const hold=view.filter(r=>r.status!=='확인').length;
      q('.pu-record-count').textContent=sep([view.length+'행',hold?'초안·보류 '+hold+'행':'']);
      q('[data-pu-list]').innerHTML=ledger(view,all,g||groups[0]);
      q('[data-pu-formal]').disabled=!g||!!data.scanning;
      root.querySelectorAll('[data-pu-save]').forEach(btn=>btn.disabled=!view.length||data.scanning===true);
    }
    function select(changes){
      Object.assign(params,changes);
      root.querySelectorAll('[data-filter]').forEach(el=>el.value=params[el.dataset.filter]||'');
      filter();
    }
    filter();
    root.onchange=e=>{
      const target=e.target;
      if(target.dataset.filter)params[target.dataset.filter]=target.value;
      else if(target.matches('[data-pu-metric]'))params.metric=target.value;
      else return;
      filter();
    };
    root.onclick=e=>{
      const btn=e.target.closest('button');if(!btn||btn.disabled)return;
      const d=btn.dataset;
      if('puBy' in d){
        params.by=d.puBy;
        return display(root,data,params);
      }
      if('puRefresh' in d)return load(params,true);
      if('puFormal' in d){
        if(typeof window.openLumiWorkspace!=='function')return toast('통합 업무실 연결을 확인하세요.','bad');
        const g=groups.find(x=>x.id===params.metric);
        if(!g?.observations.length)return;
        const source=brief(g,params,data.updated);
        if(source.length>12000)return toast('연도 또는 회사를 좁혀 다시 작성해 주세요.','bad');
        return window.openLumiWorkspace({formal:true,request:'펠릿 시험성적서를 바탕으로 회사별·월별 차이와 확인할 사항을 구분한 정식 업무보고서를 작성해 줘.',source,from:'펠릿 성적서 비교'});
      }
      if('puReset' in d)return select({year:options.year[0]||'',month:'',company:'',lab:'',kind:'',origin:'',metric:''});
      if('puCompany' in d)return select({company:params.company===d.puCompany?'':d.puCompany});
      if('puPeriod' in d){
        const period=d.puPeriod;
        if(!period){
          const records=view.filter(r=>!r.month&&r.company===d.puWho);
          const ctx=modal({title:'월 미확인 · '+d.puWho,wide:true,html:'<div class="pu-detail">'+ledger(records,all,groups.find(x=>x.id===params.metric))+'</div>'});
          ctx.el.querySelector('.body').onclick=ev=>{
            const b=ev.target.closest('button');
            if(!b)return;
            if(b.dataset.puDetail!=null)details(records[Number(b.dataset.puDetail)]);
            if(b.dataset.puSrc!=null){
              const r=records[Number(b.dataset.puSrc)];
              getFile(src(r.id),b,r.filename,ev.ctrlKey||ev.metaKey);
            }
          };
          return;
        }
        select({company:d.puWho,year:period.slice(0,4),month:period.slice(-2),lab:d.puLab,kind:d.puKind,origin:d.puOrigin});
        q('[data-pu-ledger]').scrollIntoView({block:'nearest'});
      } else if('puDetail' in d)details(view[Number(d.puDetail)]);
      else if('puSrc' in d){
        const key=d.puSrc;
        const r=key.startsWith('p')?pending[Number(key.slice(1))]:view[Number(key)];
        if(r?.id)getFile(src(r.id),btn,r.filename,e.ctrlKey||e.metaKey);
      } else if(d.puSave){
        const p=new URLSearchParams();
        if(byIssued)p.set('by','issued');
        for(const k of Object.keys(fields))if(params[k])p.set(k,params[k]);
        const ext=d.puSave;
        getFile(endpoint+'.'+ext+(p.size?'?'+p:''),btn,'펠릿 성적서 비교.'+ext);
      }
    };
  }

  async function load(arg={},force=false){
    clearTimeout(poll);
    const root=document.getElementById('pellet29');
    const serial=++token, params={...arg};
    root.onclick=null;root.onchange=null;
    root.innerHTML='<p class="pu-empty" role="status"><span class="spin"></span> 시험성적서를 읽고 있습니다.</p>';
    async function read(refresh){
      try{
        const data=await api(endpoint+(refresh?'?refresh=1':''),{cache:'no-store'});
        if(token!==serial||!root.isConnected)return;
        if(data.scanning&&!data.rows?.length){
          root.innerHTML='<div class="pu-box pu-empty" role="status"><span class="spin"></span> 대덕분석·인터텍·한국SGS 성적서를 확인하고 있습니다.<br>검사가 끝나면 회사별·월별 측정값이 표시됩니다.</div>';
        }else if(!data.scanning||!root.querySelector('.pu-header'))display(root,data,params);
        if(data.scanning)poll=setTimeout(check,2900);
      }catch(e){
        if(token!==serial)return;
        root.innerHTML=`<p class="pu-empty" role="alert">${esc(e.message)} <button type="button" class="btn sub small">다시 읽기</button></p>`;
        root.onclick=null;root.onchange=null;root.querySelector('button').onclick=()=>load(params);
      }
    }
    function check(){
      if(token!==serial||root.closest('main.hidden')||!root.isConnected)return;
      if(document.hidden||document.querySelector('#lock:not(.hidden)'))poll=setTimeout(check,2900);
      else read(false);
    }
    await read(force===true);
  }
  page('pellet29',{el:'pagePellet29',title:'펠릿 성적서 비교',sub:'회사별·월별 검사 결과',icon:'flask',load});
})();

