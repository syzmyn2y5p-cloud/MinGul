// 경영 발표와 인쇄는 같은 기간, 같은 원본 행을 사용한다.
(() => {
  const kinds = ['inbound','shipments','collect','cert','contracts','eco','environment'];
  const names = {inbound:'원료 입고',shipments:'제품 출하',collect:'수집허가',cert:'증명 신청',contracts:'계약',eco:'사업자료',environment:'환경 업무'};
  const validDate = r => /^\d{4}-(0[1-9]|1[0-2])(?:-|$)/.test(r.date);
  const counted = r => r.counted === true;
  const field = name => row => row.details[name];
  const tonnes = row => row.tons;
  const company = row => row.company || '거래처 공란';
  const number = (n,d=2) => Number.isFinite(n) ? nf(n,d) : '—';
  const palette = ['blue','teal','orange','lilac','rose','gold'];
  let data, flow, year, month='', current='', request=0;

  function sum(rows, value=tonnes) {
    if (!rows.length || rows.some(r=>!Number.isFinite(value(r)))) return null;
    return rows.reduce((total,r)=>total+value(r),0);
  }
  function period() {
    return month ? year+'년 '+Number(month)+'월' : year+'년';
  }
  function span(first,last) {
    if (!first || !last) return '';
    let lo=first, hi=last;
    if (month) {
      const end=new Date(Number(year),Number(month),0).getDate();
      lo=[first,year+'-'+month+'-01'].sort()[1];
      hi=[last,year+'-'+month+'-'+end].sort()[0];
    }
    return lo>hi ? '' : lo.slice(5).replace('-','.')+' – '+hi.slice(5).replace('-','.');
  }
  function metric(title,value,unit,sub,color,digits=2) {
    return `<div class="pr-metric" style="--tone:var(--pr-${color})">
      <div>${esc(title)}</div><strong>${number(value,unit==='t'?2:digits)}</strong> <small>${esc(unit)}</small>
      <p>${esc(sub)}</p></div>`;
  }
  function block(title,inner) {
    return `<div class="pr-block"><h3>${esc(title)}</h3>${inner}</div>`;
  }
  function slide(id,label,title,metrics,content,source,buttons) {
    const actions=buttons.map(k=>`<button type="button" data-pr-source="${k}">${names[k]} 전체 ↗</button>`).join('');
    return {id,label,html:`<section class="pr-slide" data-pr-id="${id}" aria-label="${esc(title)}">
      <header><h2>${esc(title)}</h2><span>에코에너지원　${period()}</span></header>
      <div class="pr-metrics">${metrics.join('')}</div>
      <div class="pr-main">${content}</div>
      <footer><span>${esc(source)}</span><div>${actions}</div></footer>
    </section>`};
  }
  function ranking(rows, by, getValue=tonnes, cap=6, digits=2, unit='곳') {
    const groups=new Map();
    for (const row of rows) {
      const key=by(row)||'미기재';
      if (!groups.has(key)) groups.set(key,[]);
      groups.get(key).push(row);
    }
    const sorted=[...groups].sort((a,b)=>sum(b[1],getValue)-sum(a[1],getValue));
    if (sorted.length>cap) {
      const tail=sorted.splice(cap-1);
      sorted.push(['기타 '+tail.length+unit,tail.flatMap(([,items])=>items)]);
    }
    const total=sum(rows,getValue);
    if (total===null) return '<p class="pr-missing">집계할 수량이 없습니다.</p>';
    const bars=sorted.map(([name,items],i)=>{
      const value=sum(items,getValue);
      const percent=total>0 ? 100*value/total : 0;
      return `<div class="pr-rank">
        <span>${esc(name)}</span><b>${number(value,digits)}</b><span>${number(percent,1)}%</span>
        <div><i style="width:${percent}%;background:var(--pr-${palette[i]})"></i></div></div>`;
    });
    return `<div class="pr-ranks">${bars.join('')}</div>`;
  }
  function seriesChart(labels,sets,sales) {
    const max=Math.max(1,...sets.flatMap(s=>s.values.filter(Number.isFinite)));
    let legend=sets.map(s=>`<span style="--tone:var(--pr-${s.color})">${esc(s.title)} (t)</span>`).join('');
    if (sales) legend+='<span style="--tone:var(--pr-lilac)">월 매출 (억원)</span>';
    const bars=labels.map((label,i)=>{
      const values=sets.map(s=>{
        const n=s.values[i];
        const h=Number.isFinite(n)?Math.max(0,n/max*100):0;
        return `<i style="height:${h}%;background:var(--pr-${s.color})" title="${label} ${esc(s.title)} ${number(n,2)} t"></i>`;
      });
      const numbers=sets.map(s=>`<span style="color:var(--pr-${s.color})">${number(s.values[i],2)}</span>`).join('');
      const amount=sales ? `<span class="pr-sales">${number(sales[i])}</span>` : '';
      return `<div class="pr-col"><div>${values.join('')}</div><b>${label}</b>${numbers}${amount}</div>`;
    });
    return `<div class="pr-legend">${legend}</div><div class="pr-chart">${bars.join('')}</div>`;
  }
  function table(headers,rows) {
    return `<table><thead><tr>${headers.map(h=>`<th>${esc(h)}</th>`).join('')}</tr></thead>
      <tbody>${rows.map(row=>`<tr>${row.map(v=>`<td>${esc(v)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
  }
  function factory(input,output) {
    const months=[...new Set([...input,...output].map(r=>r.date.slice(0,7)))].sort();
    if (!months.length) return [];
    const series=(title,rows,color)=>({title,color,values:months.map(m=>sum(rows.filter(r=>r.date.startsWith(m))))});
    const chart=seriesChart(months.map(m=>Number(m.slice(5))+'월'),[
      series('원료 입고',input,'blue'),series('제품 출하',output,'teal')
    ]);
    const missing=sum(output,field('발전소 중량 공란(건)'));
    const note=missing ? ' · 발전소 중량 공란 '+nf(missing)+'건 포함' : '';
    const metrics=[
      metric('공장원료 입고',sum(input),'t',span(flow.inputFrom,flow.inputTo),'blue'),
      metric('입고 전표',sum(input,field('전표(건)')),'건','원재료 입고 기준','lilac',0),
      metric('제품 출하',sum(output),'t',span(flow.outputFrom,flow.outputTo),'teal'),
      metric('출하 호차',sum(output,field('호차(건)')),'건','공장 계량 기준','orange',0)
    ];
    const source='원재료 입고대장 Sheet1 · 제품 계량 관리시스템 판매분, 공장 실중량 기준'+note;
    const buyer=row=>({'남동발전':'한국남동발전','SGC에너지':'에스지씨에너지'})[row.company]||company(row);
    const mix=block('원료 공급업체별 입고량 (t)',ranking(input,company))+
      block('납품처별 제품 출하량 (t)',ranking(output,buyer));
    const split=(rows,label)=>rows.filter(r=>r.title.split(' · ')[0]===label);
    const chip=split(output,'목재칩(미이용)');
    return [
      slide('factory','공장 운영','월별 원료 입고와 제품 출하',metrics,chart,source,['inbound','shipments']),
      slide('partners','공급·납품처','공급업체와 납품처 구성',[
        metric('공급업체',input.length?new Set(input.map(company)).size:null,'곳','원료 입고대장 업체명 기준','blue',0),
        metric('미이용 원료',sum(split(input,'미이용')),'t','입고대장 미이용 분류','teal'),
        metric('우드펠릿 출하',sum(split(output,'우드펠릿(미이용)')),'t','미이용 펠릿','lilac'),
        metric('목재칩 출하',sum(chip),'t','미이용 칩','orange')
      ],mix,source,['inbound','shipments'])
    ];
  }
  function forestry(collection,cert) {
    const approval=field('승인 수량(t)');
    const matched=field('발급 근거 수량 (t)');
    const approved=collection.filter(r=>Number.isFinite(approval(r)));
    const issued=cert.filter(r=>Number.isFinite(matched(r)));
    const counts=rows=>nf(rows.length)+'건';
    const metrics=[
      metric('신청서 기재 승인량',sum(approved,approval),'t',counts(approved)+' · 수집 자료 '+counts(collection)+' 중','blue'),
      metric('증명 신청 계측량',sum(cert),'t',counts(cert)+' · 차수별 집계','teal',3),
      metric('발급 근거 수량',sum(issued,matched),'t',counts(issued)+' · 증명서·대장 연결','orange',3),
      metric('계측 전표',sum(cert,field('계측 전표 수')),'건','증명 신청 계측증명서','lilac',0)
    ];
    const groups=block('신청서 기재 승인량 · 계산 구분별 (t)',ranking(approved,field('계산 구분'),approval))+
      block('증명 신청 계측량 · 업체별 (t)',ranking(cert,company));
    const note='수집신청서 기재값과 증명 발급신청서·계측증명서 기준입니다. 허가원장 승인량은 통합 현황에서 확인하세요.';
    return slide('forest','수집·증명','미이용 산림바이오매스',metrics,groups,note,['collect','cert']);
  }
  function contracts(rows) {
    const client=field('발주처'), amount=field('VAT 포함 계약액(원)');
    const clients=[...new Set(rows.map(client))];
    const metrics=[
      metric('계약 수량',sum(rows),'t','계약 원문 수량','teal',0),
      metric('계약 금액',sum(rows,amount),'원','부가세 포함','blue',0),
      metric('계약',rows.length,'건','계약 자료 기준','lilac',0)
    ];
    const values=clients.map(name=>{
      const subset=rows.filter(r=>client(r)===name);
      return [name,nf(subset.length),number(sum(subset),2),number(sum(subset,amount),0)];
    });
    const content=block('계약 수량 구성 (t)',ranking(rows,client))+
      block('발주처별 계약액 · 부가세 포함',table(['발주처','건수','수량 (t)','금액 (원)'],values));
    const nextYear=String(Number(year)+1)+'년';
    const future=rows.some(r=>r.title.includes(nextYear)) ? ' · '+nextYear+' 공급분 포함' : '';
    return slide('contracts','계약','발전사별 계약 현황',metrics,content,
      '계약서·발주서 · 계약 자료 일자 기준'+future+' · 계획·견적 및 중복 공급본 제외',['contracts']);
  }

  function performance(records) {
    const grouped=name=>records.filter(r=>r.details['분야']===name);
    const details=grouped('월별실적').filter(r=>!month || r.date.endsWith('-'+month)).sort((a,b)=>a.date.localeCompare(b.date));
    const totals=month ? details[0] : grouped('연간보고')[0];
    const monthly=details.map(r=>r.details);
    const selected=totals?.details||{};
    const weekly=selected['주간보고 생산량(톤)'];
    const hasWeekly=monthly.some(d=>Number.isFinite(d['주간보고 생산량(톤)']));
    const captions=year==='2026';
    const metrics=[
      metric('사업계획서 생산량',selected['생산량(톤)'],'t',Number.isFinite(weekly)?'주간보고 '+number(weekly,2)+' t':'국내산 펠릿','blue'),
      metric('공장 출고',selected['공장출고(톤)'],'t','국내산 펠릿','lilac'),
      metric(captions?'발전소 도착':'판매량',selected['판매·도착(톤)'],'t','국내산 펠릿','teal'),
      metric('매출',selected['매출(억원)'],'억원',captions?'납품월 귀속 공급가액':'매출관리표 · 부가세 표기 없음','orange')
    ];
    const series=[
      {title:'사업계획서 생산량',color:'blue',values:monthly.map(d=>d['생산량(톤)'])},
      {title:captions?'발전소 도착':'판매량',color:'teal',values:monthly.map(d=>d['판매·도착(톤)'])}
    ];
    if (hasWeekly) series.push({title:'주간보고 생산량',color:'orange',values:monthly.map(d=>d['주간보고 생산량(톤)'])});
    const chart=seriesChart(details.map(r=>Number(r.date.slice(5))+'월'),series,monthly.map(d=>d['매출(억원)']));
    const difference=selected['월별 매출 표시액 합계와 원본 합계 차이(억원)'];
    const info=['2027년 사업계획서(2026.12.08) 15~18쪽',selected['기간'],
      hasWeekly?'주간보고 12.07 기준':null,selected['비고'],
      difference?'매출은 원본 합계 적용, 월별 표시액 합계와 '+number(Math.abs(difference))+'억원 차이':null].filter(Boolean).join(' · ');
    const content=details.length ? chart : '<p class="pr-missing">'+esc(selected['기간']||totals?.status)+'</p>';
    return slide('performance','생산·매출','국내산 펠릿 생산과 판매',details.length?metrics:[],content,info,['eco']);
  }
  function environment(currentRows, permits){
    const pending=currentRows.filter(r=>r.pending);
    const area=field('분야');
    const metrics=[
      metric('현재 관리',currentRows.length,'건','문서 기준일로 분류','blue',0),
      metric('검토할 자료',pending.length,'건','처리 완료 건 제외','orange',0),
      metric('허가·신고 기준',permits.length,'항목','허가 문서별 관리 항목','teal',0)
    ];
    const values=[...new Set(currentRows.map(area))].map(key=>{
      const subset=currentRows.filter(r=>area(r)===key);
      const todo=subset.filter(r=>r.pending);
      const first=todo.map(r=>r.task.due).filter(Boolean).sort()[0];
      return [key,nf(subset.length),nf(todo.length),first||'—'];
    });
    const content=block('관리 업무 구성 (건)',ranking(currentRows,area,()=>1,6,0,'분야'))+
      block('분야별 진행 현황',table(['분야','관리','검토','다음 확인일'],values));
    return slide('environment','환경 관리','환경 인허가와 후속 관리',metrics,content,
      '환경업무 상세현황 · 문서 기준일로 조회 · 다음 확인일은 등록한 일정 중 가장 빠른 날짜',['environment']);
  }
  function render() {
    const panel=$('#presentation');
    const prefix=year+(month?'-'+month:'');
    const entries=k=>data[k].filter(r=>validDate(r)&&r.date.startsWith(prefix));
    const filtered=k=>entries(k).filter(counted);
    const pages=factory(filtered('inbound'),filtered('shipments'));
    const collect=entries('collect'), cert=filtered('cert'), orders=filtered('contracts');
    if (collect.length || cert.length) pages.push(forestry(collect,cert));
    if (orders.length) pages.push(contracts(orders));
    const years=data.eco.filter(r=>r.date.startsWith(year));
    const summaries=years.filter(r=>['월별실적','연간보고'].includes(r.details['분야']));
    if (summaries.some(r=>r.date.startsWith(prefix))) pages.push(performance(summaries));

    const env=entries('environment');
    const managed=env.filter(r=>r.details['구분']==='현재 관리');
    if(managed.length)pages.push(environment(managed,env.filter(r=>r.details['구분']==='허가 내역')));
    const options=(items,active,suffix)=>items.map(v=>`<option value="${v}" ${v===active?'selected':''}>${Number(v)}${suffix}</option>`).join('');
    const periods=kinds.flatMap(k=>k==='eco'
      ? data[k].filter(r=>['월별실적','연간보고'].includes(r.details['분야']))
      : data[k].filter(r=>validDate(r)&&(k!=='environment'||r.details['구분']==='현재 관리')));
    const allYears=[...new Set(periods.map(r=>r.date.slice(0,4)).filter(v=>/^\d{4}$/.test(v)))].sort().reverse();
    const tabs=pages.map(p=>`<button type="button" data-pr-tab="${p.id}">${p.label}</button>`).join('');
    const controls=`<div class="pr-tools">
      <select aria-label="발표 연도" data-pr-year>${options(allYears,year,'년')}</select>
      <select aria-label="발표 월" data-pr-month><option value="">연간</option>${options(Array.from({length:12},(_,i)=>String(i+1).padStart(2,'0')),month,'월')}</select>
      <div class="pr-tabs">${tabs}</div>
      <button type="button" data-pr-print ${pages.length?'':'disabled'}>${icon('doc')} 전체 인쇄</button>
      <button type="button" data-pr-show>${icon('screen')} <span></span></button></div>`;
    const slides=pages.map(p=>p.html).join('')||'<p class="pr-missing">해당 기간에 집계된 자료가 없습니다.</p>';
    panel.innerHTML=controls+slides+`<div class="pr-footer"><button type="button" data-pr-back>← 이전</button>
      <span aria-live="polite"></span><button type="button" data-pr-next>다음 →</button></div>`;
    const find=s=>panel.querySelector(s);
    const all=s=>[...panel.querySelectorAll(s)];
    const launch=find('[data-pr-show]');
    const back=find('[data-pr-back]'), next=find('[data-pr-next]');
    function select(i) {
      current=pages[i]?.id||'';
      all('.pr-slide').forEach(el=>el.classList.toggle('pr-active',el.dataset.prId===current));
      all('[data-pr-tab]').forEach(el=>el.setAttribute('aria-pressed',String(el.dataset.prTab===current)));
      back.disabled=i<=0;
      next.disabled=i>=pages.length-1;
      find('.pr-footer span').textContent=pages.length ? (i+1)+' / '+pages.length : '';
    }
    const index=()=>pages.findIndex(p=>p.id===current);
    function expand(show) {
      panel.classList.toggle('pr-stage',show);
      launch.setAttribute('aria-pressed',String(show));
      launch.querySelector('span').textContent=show?'발표 종료':'발표 시작';
      if(show) panel.scrollTop=0;
    }
    launch.onclick=()=>{expand(!panel.classList.contains('pr-stage'));launch.focus();};
    find('[data-pr-print]').onclick=()=>window.print();
    find('[data-pr-year]').onchange=e=>{year=e.target.value;month='';render();};
    find('[data-pr-month]').onchange=e=>{month=e.target.value;render();};
    back.onclick=()=>select(index()-1);
    next.onclick=()=>select(index()+1);
    all('[data-pr-tab]').forEach((b,i)=>b.onclick=()=>select(i));
    all('[data-pr-source]').forEach(b=>b.onclick=()=>{expand(false);if(b.dataset.prSource==='environment')go('environment');else go('browse',{kind:b.dataset.prSource});});
    panel.onkeydown=e=>{
      if (e.key==='Escape') {expand(false);launch.focus();return;}
      if (e.target.tagName==='SELECT' || !pages.length) return;
      const move={'ArrowLeft':-1,'ArrowRight':1}[e.key];
      if (!move) return;
      e.preventDefault();
      select(Math.min(pages.length-1,Math.max(0,index()+move)));
    };
    expand(panel.classList.contains('pr-stage'));
    select(Math.max(0,index()));
  }
  async function load() {
    const turn=++request;
    const panel=$('#presentation');
    panel.classList.remove('pr-stage');
    panel.innerHTML='<p class="pr-missing">발표 자료를 집계하고 있습니다.</p>';
    try {
      const [summary,...sets]=await Promise.all([
        api('/api/records/summary'),...kinds.map(k=>api('/api/records/list?kind='+k))
      ]);
      if (turn!==request || CUR!=='presentation') return;
      data=Object.fromEntries(kinds.map((kind,i)=>[kind,sets[i].rows]));
      flow=summary.flow;
      const periods=[...data.inbound,...data.shipments].filter(validDate).map(r=>r.date.slice(0,4)).sort();
      if (!year) year=periods.at(-1)||String(new Date().getFullYear());
      render();
    } catch(error) {
      if (turn!==request || CUR!=='presentation') return;
      panel.innerHTML='<p class="pr-missing">'+esc(error.message)+'</p>';
    }
  }
  page('presentation',{el:'pagePresentation',title:'경영 발표',sub:'에코에너지원',icon:'screen',load});
})();
