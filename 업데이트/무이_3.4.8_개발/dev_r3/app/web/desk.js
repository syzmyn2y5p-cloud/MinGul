// 기존 업무 원장과 원본에서 별도 집계한 자료를 함께 탐색한다.
// 저장일, 접수·작성일, 업무 기준일, 파일 수정일을 화면별로 구분한다.
const RecordYears = (() => {
  const cutover = 2026;
  function fromDate(value) {
    const match = String(value || '').trim().match(/^((?:19|20)\d{2})(?:\d{4}$|(?=\D|$))/);
    return match ? Number(match[1]) : null;
  }
  function year(row) {
    return row.sourceYear === undefined ? fromDate(row.date) : row.sourceYear;
  }
  function matches(value, filter) {
    if (!filter) return true;
    if (filter === 'current') return value != null && value >= cutover;
    if (filter === 'past') return value != null && value < cutover;
    return filter === (value ? String(value) : 'unknown');
  }
  function fill(control, values, selected = 'current', allowSummary = true) {
    const years = [...new Set([cutover, ...values.map(Number).filter(y => Number.isInteger(y) && y >= 1900 && y < 2100)])];
    if (/^(19|20)\d{2}$/.test(selected) && !years.includes(Number(selected))) years.push(Number(selected));
    const options = [['current', '2026년 이후']];
    if (allowSummary && (selected === 'past' || years.some(y => y < cutover))) options.push(['past', '2025년까지 · 연도별 통계']);
    for (const value of years.sort((a,b)=>b-a)) options.push([String(value), value+'년']);
    options.push(['unknown', '연도 미상'], ['', '전체 연도']);
    control.innerHTML = options.map(([v,label])=>`<option value="${v}">${label}</option>`).join('');
    control.value = options.some(([v])=>v===String(selected)) ? String(selected) : 'current';
  }
  function summary(rows, metrics, getYear = year) {
    const groups = new Map();
    for (const row of rows) {
      const key = getYear(row);
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(row);
    }
    const header = metrics.map(([label])=>`<th class="n">${esc(label)}</th>`).join('');
    const body = [...groups.entries()].sort(([a],[b])=>b-a).map(([y,items])=>{
      const cells = metrics.map(([,value,digits])=>{
        const nums = items.map(value).filter(Number.isFinite);
        const total = nums.length ? nf(nums.reduce((a,b)=>a+b,0),digits) : '—';
        return `<td class="n">${total}</td>`;
      }).join('');
      return `<tr><td>${y}년</td><td class="n">${nf(items.length)}</td>${cells}
        <td><button class="plain-link" type="button" data-show-year="${y}">내역 보기</button></td></tr>`;
    }).join('');
    return `<thead><tr><th>연도</th><th class="n">건수</th>${header}<th></th></tr></thead><tbody>${body}</tbody>`;
  }
  function bind(container, control) {
    container.querySelectorAll('[data-show-year]').forEach(button=>button.onclick=()=>{
      control.value = button.dataset.showYear;
      control.dispatchEvent(new Event('change'));
    });
  }
  return {fromDate, year, matches, fill, summary, bind};
})();

const Desk = (() => {
  const captions = {
    collect:'수집허가', cert:'미이용 증명', contracts:'계약 현황', environment:'환경업무',
    inbound:'공장원료 입고', shipments:'제품 출하', cash:'수금계획', history:'과거 구매', eco:'경영·운영 자료', files:'파일 찾기'
  };
  const units = {
    collect:'승인·산출 수량', cert:'계측 합계', contracts:'계약 수량', inbound:'입고량', shipments:'출하량'
  };
  const tone = ['var(--slice1)','var(--slice2)','var(--slice3)','var(--slice4)','var(--slice5)','var(--slice6)'];
  const number = (v,precision=0) => v==null || v==='' ? '—' : Number(v).toLocaleString('ko-KR',
    {minimumFractionDigits:precision,maximumFractionDigits:precision});
  const buttons = (name,kind,cls='btn sub',ico='') =>
    `<button class="${cls}" data-view="${kind}">${ico?icon(ico):''}${esc(name)}</button>`;
  const option = (value,label) => `<option value="${esc(value)}">${esc(label)}</option>`;
  let context, active, rows, filtered, pageNo, summaryData, fetchSeq=0, refreshTimer, searchTimer;
  const pageSize=50;

  function homeMetric(kind,label,value,unit,note,ico,style) {
    return `<button class="kpi ${style}" data-view="${kind}"${kind==='collect'?' data-approval="1"':''}>
      <span class="k-label"><i>${icon(ico)}</i>${esc(label)}<span class="k-go">↗</span></span>
      <strong>${value}<small>${unit}</small></strong><span class="k-sub">${esc(note)}</span></button>`;
  }
  function flowChart(data) {
    const top=Math.max(5000,Math.ceil(Math.max(...data.map(x=>Math.max(x[2],x[5]||0)))/5000)*5000);
    const lines=Array.from({length:6},(_,i)=>`<div style="top:${i*20}%"><span>${number(top*(5-i)/5)}</span></div>`).join('');
    const bars=data.map(m=>{
      const items=[['inbound',m[2]],['shipments',m[5]]].map(([key,v])=>v==null?'<span class="no-bar"></span>':
        `<button class="col-bar ${key}" style="height:${v/top*100}%" data-month="${m[0]}" data-view="${key}"
         aria-label="${m[0]} ${captions[key]} ${quantityText(v)}톤" title="${m[0]}  ${captions[key]}  ${quantityText(v)} t"></button>`).join('');
      return `<div class="col-pair">${items}<span class="xlabel">${Number(m[0].slice(5))}월</span></div>`;
    }).join('');
    return `<div class="graph"><div class="scale-lines">${lines}</div><div class="columns">${bars}</div></div>`;
  }
  function flowNumbers(months) {
    const value = (kind,month,tons)=>tons==null ? '—' :
      `<button class="plain-link" data-view="${kind}" data-month="${esc(month)}">${quantityText(tons)}</button>`;
    return `<div id="flowNumbers" class="scroll hidden"><table aria-label="월별 입고와 출하">
      <thead><tr><th>기준월</th><th class="n">입고 (t)</th><th class="n">출하 (t)</th></tr></thead>
      <tbody>${months.map(row=>`<tr><td>${esc(row[0])}</td>
        <td class="n">${value('inbound',row[0],row[2])}</td><td class="n">${value('shipments',row[0],row[5])}</td></tr>`).join('')}</tbody>
    </table></div>`;
  }
  function mixChart(kind) {
    const metric=summaryData.metrics[kind];
    const items=metric.groups.slice(0,5);
    if (!items.length || !metric.tons) return '<div class="empty">집계할 수량이 없습니다.</div>';
    if(metric.groups.length>5)items.push(['기타',metric.groups.slice(5).reduce((s,x)=>s+x[1],0)]);
    let at=0;
    const arcs=items.map(([,v],i)=>{
      const start=at;
      at+=100*v/metric.tons;
      return `${tone[i]} ${start}% ${at}%`;
    });
    const detail=items.map(([lab,v],i)=>`<button data-view="${kind}" data-company="${esc(i===5?'__others':lab)}">
      <i style="background:${tone[i]}"></i><span>${esc(lab)}</span><b>${quantityText(v)}</b><em>${number(v*100/metric.tons,1)}%</em></button>`).join('');
    return `<div class="mix-body"><button class="donut" data-view="${kind}" style="background:conic-gradient(${arcs.join(',')})">
      <span><b>${metric.groups.length}</b>거래처</span></button><div class="mix-list">${detail}</div></div>`;
  }
  function linkViews(container) {
    container.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>{
      const d=b.dataset;
      if(d.approval==='1')return go('alloc',{tab:'permits',scope:'approval'});
      go('browse',{kind:d.view,subset:d.subset||'',month:d.month||'',company:d.company||'',key:d.key,matched:d.matched==='1',review:d.review==='1'});
    });
    container.querySelectorAll('[data-open-page]').forEach(b=>b.onclick=()=>go(b.dataset.openPage,b.dataset.arg));
  }
  function workQueue(summary) {
    const box=$('#priority-list');
    const pending=summary.pending;
    const tabs=['environment','contracts','collect','cert','cash'];
    for (const k of ['eco','inbound','shipments','history']) {
      if (pending.some(item=>item.kind===k)) tabs.push(k);
    }
    box.innerHTML=tabs.map(k=>{
      const list=pending.filter(p=>p.kind===k);
      return `<button class="progress-row" data-view="${k}" data-review="1">
        <span>${captions[k]}</span><strong>${number(list.length)}건</strong><span>${esc(list[0]?.title||'확인할 항목 없음')}</span>
        <span>${esc(list[0]?.due||list[0]?.status||'')}</span><span>›</span></button>`;
    }).join('');
  }
  async function home(refresh=false) {
    clearTimeout(refreshTimer);
    clearTimeout(searchTimer);
    const main=$('#home');
    if (!refresh) main.innerHTML='<div class="desk-wait">집계 자료를 불러오고 있습니다.</div>';
    const [s,h]=await Promise.all([api('/api/records/summary'),api('/api/home')]);
    if(CUR!=='home')return;
    const draft33=main.querySelector('#ask33')?.value;
    const showTable=refresh && $('#showFlowTable')?.getAttribute('aria-expanded')==='true';
    const showShipments=refresh && main.querySelector('[data-mix=shipments].on');
    summaryData=s;
    const m=s.metrics,flow=s.flow;
    const synced=s.sync?.checked;
    const freshness=s.sync?.unavailable?.length ? '연결 대기 '+s.sync.unavailable.join('·')+'번 폴더' :
      (synced ? '파일 자동 확인 · '+synced.slice(0,16).replace('T',' ') : '파일 자동 확인 중');
    const period=(a,b)=>a.slice(5).replace('-','.')+' – '+b.slice(5).replace('-','.');
    const ops=h.ledger?.demo?null:h.ops, balance=permitBalanceCard(h.balance);
    main.innerHTML=`
      <section class="desk-title"><div><h2>경영·공장 현황</h2><p>2026년 이후 · ${esc(freshness)}</p></div>
        <div class="desk-actions"><button class="btn sub" data-open-page="automation">${icon('calendar')}자동화 센터</button><button class="btn sub" data-open-page="stats">${icon('bars')}현장 통계</button><button class="btn sub" data-open-page="presentation">${icon('screen')}경영 발표</button>
          <button class="btn sub" data-open-page="forms" data-arg="cert">${icon('cert')}증명서 작성</button>
        <button class="btn" data-open-page="forms" data-arg="collect">${icon('plus')}수집허가 신청</button></div></section>
      <div id="today33"></div>
      <section class="desk-kpis">
        ${homeMetric('collect','수집 승인량',quantityText(m.collect.approvedTons),'t','허가원장 '+number(m.collect.approved)+'건'+(m.collect.permitUnknown?' · 수량 미확인 '+number(m.collect.permitUnknown)+'건':''),'doc','jade')}
        ${homeMetric('cert','증명 신청 계측량',quantityText(m.cert.tons),'t','신청 '+number(m.cert.count)+'건 · 발급 연결 '+number(m.cert.matched)+'건','cert','blue')}
        ${homeMetric('inbound','원재료 전체 입고량',quantityText(m.inbound.tons),'t',period(flow.inputFrom,flow.inputTo)+' · '+number(flow.months.reduce((a,b)=>a+b[1],0))+'건','scale','ochre')}
        ${homeMetric('shipments','제품 출하량',quantityText(m.shipments.tons),'t',period(flow.outputFrom,flow.outputTo)+' · 공장 계량 기준','truck','violet')}
      </section>
      <section class="basis-links" aria-label="수집과 입고 집계 기준">
        <button type="button" data-view="collect" data-subset="linked" title="신청서에 승인 수량이 기재된 건만 조회합니다. 허가원장 수량과 중복 합산하지 않습니다.">
          ${icon('link')}<span>신청서 기재 승인량 <small>${number(m.collect.applicationLinked)}건</small></span><b>${esc(quantityText(m.collect.applicationLinkedTons))} t</b> ›
        </button>
        <button type="button" data-view="inbound" data-subset="biomass" title="공장 입고대장에서 미이용으로 분류한 물량만 조회합니다.">
          ${icon('scale')}<span>전체 입고 중 미이용</span><b>${esc(quantityText(m.inbound.biomassTons))} t</b> ›
        </button>
      </section>
      <section class="desk-main"><article class="panel">
        <header><h3>${esc(flow.inputFrom.slice(0,4))}년 월별 입고·출하</h3><div class="flow-controls">
          <div class="keys"><i></i>입고<i></i>출하 <span>단위 t</span></div>
          <button type="button" class="plain-link" id="showFlowTable" aria-controls="flowNumbers" aria-expanded="false">표로 보기</button>
        </div></header>
        ${flowChart(flow.months)}${flowNumbers(flow.months)}
        <footer>입고는 ${flow.inputTo.slice(5).replace('-','.')}까지, 출하는 ${flow.outputTo.slice(5).replace('-','.')}까지 집계</footer>
      </article><article class="panel mix">
        <header><h3>거래처별 물량</h3><div class="mini-tabs"><button data-mix="inbound" class="on">입고</button><button data-mix="shipments">출하</button></div></header>
        <div id="mixContent">${mixChart('inbound')}</div><footer>공장 계량 기준 · 단위 t</footer></article></section>
      <section class="work-ribbon">
        <button style="--tone:var(--slice2)" data-open-page="environment">${icon('leaf')}<span>환경 업무<small>관리·이력 ${number(m.environment.total)}건</small></span><b>검토 ${number(m.environment.review)}건</b></button>
        <button style="--tone:var(--slice4)" data-open-page="eco">${icon('trend')}<span>에코에너지원 자료<small>경영·운영 ${number(m.eco.total)}건</small></span><b>검토 ${number(m.eco.review)}건</b></button>
        <button style="--tone:var(--slice3)" data-open-page="agenda">${icon('contract')}<span>직접 등록한 업무<small>미완료 ${number(s.actionCount)}건</small></span><b>오늘까지 ${number(s.dueCount)}건</b></button>
      </section>
      <section class="desk-bottom"><article class="panel">
        <header><h3>확인할 업무</h3><button class="plain-link" data-open-page="agenda">업무 일정 ›</button></header>
        <div id="priority-list"></div>
      </article><article class="panel links"><header><h3>발급·계약·기성</h3>${buttons('계약 현황 ›','contracts','plain-link')}</header>
        <button class="ledger-link" data-view="contracts"><span>원계약 ${number(m.contracts.count)}건</span><b>${esc(quantityText(m.contracts.tons))} t</b></button>
        <button class="ledger-link" data-view="cert" data-matched="1"><span>발급 공문·대장 연결 ${number(m.cert.matched)}건</span><b>${quantityText(m.cert.matchedTons)} t</b></button>
        <button class="ledger-link" data-open-page="alloc"><span>허가 잔량 <small>${esc(balance.line)}</small></span><b>${esc(balance.amount)} t</b></button>
        <button class="ledger-link" data-view="cash"><span>수금 원본 자료</span><b>${number(m.cash.total)}건</b></button>
        <button class="ledger-link" data-open-page="contract"><span>계약 미수</span>
          <b>${ops?number(ops.contract.dueBalance??ops.contract.outstanding)+'원'+(ops.contract.overpaid?' · 초과 입금 '+number(ops.contract.overpaid)+'원 별도':''):'원장 확인'}</b></button>
        <div class="desk-actions"><button class="btn sub" data-open-page="contracts2">${icon('files')}계약 통계·서류</button>
          <button class="btn sub" data-open-page="contract">${icon('contract')}기성·수금 관리</button></div></article></section>
      <button class="source-link" data-view="files">${icon('folder')} 바탕화면 업무자료  ·  ${number(s.fileCount)}개 파일 검색 <span>→</span></button>`;
    window.hub33.home();
    if(draft33)main.querySelector('#ask33').value=draft33;
    workQueue(s);
    linkViews(main);
    $('#showFlowTable').onclick=event=>{
      const showGraph=$('#flowNumbers').classList.toggle('hidden');
      main.querySelector('.graph').classList.toggle('hidden',!showGraph);
      event.currentTarget.textContent=showGraph?'표로 보기':'그래프로 보기';
      event.currentTarget.setAttribute('aria-expanded',String(!showGraph));
    };
    main.querySelectorAll('[data-mix]').forEach(b=>b.onclick=()=>{
      main.querySelectorAll('[data-mix]').forEach(el=>el.classList.toggle('on',el===b));
      $('#mixContent').innerHTML=mixChart(b.dataset.mix);
      linkViews($('#mixContent'));
    });
    if (showTable) $('#showFlowTable').click();
    if (showShipments) main.querySelector('[data-mix=shipments]')?.click();
  }
  function tabKeys(){
    return Object.keys(captions).map(k=>`<button class="${k===active?'on':''}" data-tab="${k}">${captions[k]}</button>`).join('');
  }
  function yearScope(arg){
    const single = arg.key && rows.find(r=>r.key===arg.key);
    if (single) return RecordYears.year(single) || 'unknown';
    if (arg.year != null) return arg.year;
    if (arg.month) return RecordYears.fromDate(arg.month) || 'unknown';
    if (active === 'history') return 'past';
    if (active === 'files' && arg.q) return '';
    return 'current';
  }
  function yearOptions(selection){
    const years = active==='files' ? (summaryData.years || []) : rows.map(RecordYears.year);
    RecordYears.fill($('#deskYear'),years,selection,active!=='files');
  }
  function monthOptions(selected){
    const month = $('#deskMonth');
    if (!month) return;
    const scoped = rows.filter(row=>RecordYears.matches(RecordYears.year(row),$('#deskYear').value));
    const dates = [...new Set(scoped.map(row=>row.date).filter(Boolean))].sort();
    month.innerHTML = option('','전체 월') + dates.map(value=>option(value,value)).join('');
    if (dates.includes(selected)) month.value = selected;
  }
  function drawTools(arg) {
    const file=active==='files';
    const report=['inbound','shipments','cash','history'].includes(active)?'operations':active;
    const opts=(field,all)=>option('',all)+[...new Set(rows.map(r=>r[field]).filter(Boolean))].sort((a,b)=>String(a).localeCompare(String(b),'ko')).map(v=>option(v,v)).join('');
    const byMonth=['inbound','shipments','history'].includes(active);
    const basis = {collect:'벌채 허가연도',cert:'계측 종료연도',files:'파일 수정연도'}[active] || '기준 연도';
    const hasOther=summaryData.metrics[active]?.groups?.length>5 && ['inbound','shipments'].includes(active);
    const bar=file?
      `<select id="deskFolder" aria-label="업무 폴더">${option('','전체 폴더')+Object.entries(summaryData.folders).map(([n,f])=>option(n,f)).join('')}</select>
       <select id="deskTopic" aria-label="업무 유형">${option('','전체 유형')+summaryData.topics.map(x=>option(x,x)).join('')}</select>`:
      `${byMonth?`<select id="deskMonth" aria-label="대상 월"></select>`:''}
       <select id="deskCompany" aria-label="업체와 기관">${opts('company','전체 업체·기관')}${hasOther?option('__others','기타 (상위 5개사 외)'):''}</select>
       ${active==='cert'?`<select id="deskAudit" aria-label="계근 검산">
         <option value="">계근 검산 전체</option><option>일치</option><option>확인 필요</option><option>검산 제외</option><option>재검산 필요</option>
       </select>`:''}
       ${active==='contracts'?`<select id="deskScope" aria-label="계약 자료 구분">
         <option value="current">가동 이후 공급 원계약</option><option value="">전체 자료</option>
         <option value="계획·견적">계획·견적</option><option value="과거 근거">과거 근거</option>
         <option value="공급본 대조">공급계약 연계본</option></select>`:''}
       <select id="deskStatus" aria-label="원본 상태">${opts('status','전체 상태')}</select>`;
    const checks=file?'':`<div class="desk-checks">
        ${active==='collect'?`<label class="desk-check"><input type="checkbox" id="deskLinked" ${arg.subset==='linked'?'checked':''}>승인 수량 기재</label>`:''}
        ${active==='inbound'?`<label class="desk-check"><input type="checkbox" id="deskBiomass" ${arg.subset==='biomass'?'checked':''}>미이용 원료만</label>`:''}
        ${active==='cert'?`<label class="desk-check"><input type="checkbox" id="deskMatched" ${arg.matched?'checked':''}>발급 근거 일치</label>`:''}
        <label class="desk-check"><input type="checkbox" id="deskReview" ${arg.review?'checked':''}>확인 대상</label>
      </div>`;
    const exports=file?'<button class="btn sub" id="refreshFiles">목록 갱신</button>':`
        ${active==='cert'?'<a class="btn sub" href="/api/cert-review">계근 검산표</a>':''}
        ${active==='collect'?'<a class="btn sub" href="/api/records/report?kind=marked">주·부산물 산입표</a>':''}
        ${['collect','cert'].includes(active)?'<a class="btn sub" href="/api/records/report?kind=revision">역산·차수표</a>':''}
        <a class="btn sub" href="/api/records/report?kind=${report}">${icon('doc')}전체 분석표</a>`;
    context.innerHTML=`<div class="source-tabs">${tabKeys()}</div><div class="desk-title"><div><h2>${captions[active]}</h2>
      <p id="deskCount"></p></div><div class="desk-actions"><span class="out-buttons" id="deskReport"></span>${active==='cash'?'<button class="btn" data-open-page="cashplan">회사 수금계획 작성</button>':''}${active==='contracts'?'<button class="btn sub" data-open-page="bids332">발전사 입찰</button><button class="btn sub" data-open-page="awards332">발전사 낙찰</button><button class="btn sub" data-open-page="contracts2">계약 통계·서류</button><button class="btn" data-open-page="contract">계약·기성 관리</button>':''}
      ${['collect','cert'].includes(active)?`<button class="btn" data-open-page="forms" data-arg="${active}">${icon('plus')}새 신청</button>`:''}</div></div>
      <div class="panel data-panel"><div class="desk-tools"><div class="desk-fields">
        <label class="desk-check">${basis}<select id="deskYear"></select></label>
        <input id="deskSearch" type="search" aria-label="자료 검색" value="${esc(arg.q||'')}"
      placeholder="${file?'파일명, 경로, 업무 분류어':'현장, 업체, 기간, 계약번호 검색'}">${bar}</div>
        <div class="desk-aux">${checks}<div class="desk-downloads">${exports}</div></div>
      </div>
      ${active==='contracts'?'<section class="ix-panel" id="deskVisual" aria-label="원계약 통계" hidden></section>':''}
      <div id="deskTable"></div><div class="pages" id="deskPagination"></div></div>`;
    linkViews(context);
    context.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>go('browse',{kind:b.dataset.tab}));
    if(!file)$('#deskCompany').value=arg.company||'';
    yearOptions(yearScope(arg));
    if (byMonth) monthOptions(arg.month);
    if(active==='contracts'){
      $('#deskScope').value = arg.review || $('#deskYear').value!=='current' ? '' : 'current';
      const refreshStatus=()=>{
        const scope=$('#deskScope').value;
        const scoped=rows.filter(row=>inContractScope(row,scope));
        $('#deskStatus').innerHTML = option('','전체 상태')+
          [...new Set(scoped.map(r=>r.status).filter(Boolean))].map(name=>option(name,name)).join('');
        $('#deskStatus').classList.toggle('hidden',!!scope && scope!=='current');
      };
      refreshStatus();
      $('#deskScope').addEventListener('change',refreshStatus);
    }
    $('#deskSearch').oninput=()=>{
      $('#deskReport').innerHTML='';
      clearTimeout(searchTimer);
      searchTimer=setTimeout(()=>draw(0),180);
    };
    context.querySelectorAll('select,input[type="checkbox"]').forEach(x=>x.onchange=()=>draw(0));
    $('#deskYear').onchange=()=>{
      if (byMonth) monthOptions('');
      if (active==='contracts'){
        $('#deskScope').value = $('#deskYear').value==='current' ? 'current' : '';
        $('#deskScope').dispatchEvent(new Event('change'));
      } else draw(0);
    };
    if(active==='contracts') window.KoenIndex?.mount(context.querySelector('.data-panel'),arg);
    if(file)$('#refreshFiles').onclick=async()=>{
      try{ await post('/api/records/refresh',{}); await draw(0); }
      catch(e){showErr(e.message);}
    };
  }
  function paginate(total){
    const last=Math.ceil(total/pageSize);
    $('#deskPagination').innerHTML=last<2?'':`<button class="btn sub small" id="deskPrev" ${pageNo===0?'disabled':''}>이전</button><span>${pageNo+1} / ${last}</span><button class="btn sub small" id="deskNext" ${pageNo>=last-1?'disabled':''}>다음</button>`;
    if(last>1){
      $('#deskPrev').onclick=()=>draw(pageNo-1);
      $('#deskNext').onclick=()=>draw(pageNo+1);
    }
  }
  function fileList(res){
    $('#deskCount').textContent=number(res.total)+'개 파일 · '+(res.state.info||'60초 간격으로 폴더 변경 확인');
    $('#refreshFiles').disabled=res.state.busy;
    clearTimeout(refreshTimer);
    clearTimeout(searchTimer);
    if(res.state.busy)refreshTimer=setTimeout(()=>draw(pageNo),1400);
    return `<thead><tr><th>파일명과 경로</th><th>분류</th><th>형식</th><th>판독 범위</th><th>수정일</th><th>원본</th></tr></thead><tbody>`+
      res.rows.map(r=>`<tr><td class="source-title"><b>${esc(r.name)}</b><small title="${esc(r.path)}">${esc(r.path)}</small></td>
      <td>${esc(r.topic)}</td><td>${esc(r.extension)}</td><td>${esc(r.level)} ${r.units??''}</td><td>${esc(r.edited)}</td>
      <td><button class="plain-link" data-file="${r.id}">열기</button> <button class="plain-link" data-folder="${r.id}">위치</button> <button class="plain-link" data-original="${r.id}">받기</button></td></tr>`).join('')+'</tbody>';
  }
  function inContractScope(row,scope){
    if(!scope)return true;
    if(scope==='current')return row.counted===true;
    return !row.counted && row.status===scope;
  }
  function rowList(){
    const q=$('#deskSearch').value.toLowerCase().trim().split(/\s+/);
    const c=$('#deskCompany').value, s=$('#deskStatus').value, review=$('#deskReview').checked;
    const year=$('#deskYear').value;
    const month=$('#deskMonth')?.value;
    const matched=$('#deskMatched')?.checked;
    const linked=active==='collect' && $('#deskLinked')?.checked;
    const biomass=active==='inbound' && $('#deskBiomass')?.checked;
    const audit=active==='cert' ? $('#deskAudit')?.value : '';
    const scope=active==='contracts' ? $('#deskScope').value : '';
    const leaders=(summaryData.metrics[active]?.groups||[]).slice(0,5).map(x=>x[0]);
    const byCompany=r=>c==='__others' ? !leaders.includes(r.company) : !c || r.company===c;
    const match=r=>{
      if(active!=='contracts')return q.every(w=>r.text.includes(w));
      // 상위 폴더명에 두 회사가 함께 기재되어 있다.
      const value=[r.company,r.date,r.title,r.status,...Object.values(r.details),r.task.memo,r.task.status,r.task.due].join(' ').toLowerCase();
      return q.every(w=>value.includes(w));
    };
    filtered=rows.filter(r=>RecordYears.matches(RecordYears.year(r),year) && (!audit || r.auditStatus===audit) && inContractScope(r,scope) && byCompany(r) && (!month || r.date===month) &&
      (!linked || Number.isFinite(r.details['승인 수량(t)'])) &&
      (!biomass || (r.counted && String(r.title).split('·')[0].trim()==='미이용' && Number.isFinite(r.details['실중량(kg)']))) &&
      (!matched || (r.counted && r.details['발급 근거 수량 (t)']!=null)) &&
      (!s||r.status===s) && (!review||r.pending) && match(r));
    if (active==='contracts') Insights.contracts(filtered);
    const counted=filtered.filter(x=>x.counted&&Number.isFinite(x.tons));
    const label=units[active];
    const totalLabel=active==='collect'?'산식 일치':active==='contracts'?'원계약 수량':label;
    const total=label && counted.length && !linked?' · '+totalLabel+' '+quantityText(counted.reduce((t,x)=>t+x.tons,0))+' t ('+counted.length+'건)':'';
    $('#deskCount').textContent=number(filtered.length)+'건'+total;
    if (active==='contracts' && scope==='current') $('#deskCount').textContent+=' · 가동 이후 원계약';
    const amountNote=r=>{
      if(active==='collect' && r.details['승인 수량(t)']!=null)return '신청서 기재';
      if(r.counted)return '';
      if(active==='collect' && r.dynamic) return '신청서 · 합계 제외';
      if(active==='collect' && r.details['허가 수량(t)']!=null) return '허가량 · 합계 제외';
      if(active==='collect' && r.tons!=null) return '재계산 · 합계 제외';
      return '합계 제외';
    };
    const qtyValue=r=>active==='collect'&&r.details['승인 수량(t)']!=null?r.details['승인 수량(t)']:r.tons;
    const labelQty=r=>quantityText(qtyValue(r));
    const hint=r=>active==='collect' && r.details['승인 수량(t)']!=null ? (r.details['승인 공문']||'승인 수량 기재') : active==='collect' && r.details['확인 항목'] ? r.details['확인 항목'] : r.path.split(/[\\/]/).pop();
    if(active==='collect'){
      const approved=filtered.filter(r=>r.details['승인 수량(t)']!=null);
      const totalApproved=approved.reduce((a,r)=>a+r.details['승인 수량(t)'],0);
      if(approved.length)$('#deskCount').textContent+=' · 신청서 기재 승인량 '+quantityText(totalApproved)+' t'+(linked?'':' ('+approved.length+'건)');
    }
    if (year === 'past') {
      const metrics = [];
      if (label && !linked) metrics.push([totalLabel+' (t)', r=>r.counted ? r.tons : null, 2]);
      if (active === 'collect') metrics.push(['신청서 기재 승인량 (t)', r=>r.details['승인 수량(t)'], 2]);
      if (active === 'history') metrics.push(['공급가 (원)', r=>r.details['공급가(원)'], 0]);
      return RecordYears.summary(filtered, metrics);
    }
    const statusTone=r=>{
      if (r.review && r.task.status!=='처리 완료') return 'check';
      if (r.task.status==='처리 완료'||['일치','납품완료','발급완료','승인'].includes(r.status)) return 'good';
      return '';
    };
    const qty=label?`<th class="n" title="합계는 반올림 전 수량으로 계산합니다. 수량은 소수 둘째 자리까지 표시합니다.">${linked?'신청서 기재 승인량':label} (t)</th>`:'';
    return `<thead><tr><th>기준일·기간</th><th>내역</th><th>업체·기관</th>${qty}<th>원본 상태</th><th>업무 처리</th><th>상세</th></tr></thead><tbody>`+
      filtered.slice(pageNo*pageSize,(pageNo+1)*pageSize).map(r=>`<tr data-key="${r.key}">
        <td>${dash(r.date)}</td><td class="source-title"><b>${dash(r.title)}${r.batch?' · '+esc(r.batch):''}</b><small title="${esc(hint(r))}">${esc(hint(r))}</small></td>
        <td>${dash(r.company)}</td>${label?`<td class="n" title="${esc(quantityText(qtyValue(r),true))} t">${labelQty(r)}${amountNote(r)?`<small>${amountNote(r)}</small>`:''}</td>`:''}
        <td><span class="status-label ${statusTone(r)}">${esc(r.status)}</span>${r.auditStatus?`<small>계근 검산 · ${esc(r.auditStatus)}</small>`:''}</td>
        <td class="desk-progress">${dash(r.task.status|| (r.pending?'검토 대기':''))}<small>${esc(r.task.due||'')}</small></td>
        <td><button class="plain-link" aria-label="${esc(r.title||r.company||'자료')} 상세 보기" data-detail="${r.key}">상세 ›</button></td></tr>`).join('')+'</tbody>';
  }
  function fileFilters(){
    return {q:$('#deskSearch').value,folder:$('#deskFolder').value,topic:$('#deskTopic').value,year:$('#deskYear').value};
  }
  async function draw(n) {
    if (CUR!=='browse'||!$('#deskSearch')) return;
    pageNo=n;
    const seq=++fetchSeq;
    let html,total;
    $('#deskReport').innerHTML='';
    try{
      if(active==='files'){
        const params=new URLSearchParams({page:n, ...fileFilters()});
        const res=await api('/api/records/files?'+params);
        if(seq!==fetchSeq||CUR!=='browse')return;
        html=fileList(res);total=res.total;
      }else{
        html=rowList();
        total=$('#deskYear').value==='past' ? new Set(filtered.map(RecordYears.year)).size : filtered.length;
      }
      if (n>0 && n*pageSize>=total) return draw(Math.max(0,Math.ceil(total/pageSize)-1));
      $('#deskTable').innerHTML=total?`<div class="desk-scroll" tabindex="0" role="region" aria-label="${captions[active]} 목록"><table aria-label="${captions[active]}">${html}</table></div>`:'<div class="empty">조건에 맞는 자료가 없습니다.</div>';
      context.querySelectorAll('[data-file],[data-folder]').forEach(b=>b.onclick=()=>openSource(b.dataset.file||b.dataset.folder,!!b.dataset.folder));
      RecordYears.bind($('#deskTable'),$('#deskYear'));
      context.querySelectorAll('tr[data-key]').forEach(tr=>tr.onclick=()=>detail(tr.dataset.key));
      const criteria=[$('#deskSearch').value,...[...context.querySelectorAll('.desk-tools select')]
        .filter(el=>el.value||el.id==='deskYear').map(el=>el.selectedOptions[0]?.textContent),
        ...[...context.querySelectorAll('.desk-tools input:checked')].map(el=>el.parentElement.textContent.trim())].filter(Boolean).join(' · ');
      const reportJob=active==='files'?{kind:'files',filters:fileFilters(),criteria}:
        {kind:active,keys:filtered.map(r=>r.key),criteria};
      Reports.exportBar($('#deskReport'),()=>reportJob);
      Reports.bindFiles(context,'files');
      paginate(total);
    }catch(e){showErr(e.message);}
  }
  async function openSource(key,folder,kind=active) {
    try{await post('/api/records/open',{key,folder,kind});}
    catch(e){toast(e.message,'bad');}
  }
  function contractFields(row){
    const d=row.details;
    const period=/^(\d{4})\.(\d{2})\.(\d{2})~(?:(\d{4})\.)?(\d{2})\.(\d{2})$/.exec(d['계약·공급기간']||'');
    const price=d['공급단가(원/t)'];
    const gross=d['VAT 포함 계약액(원)'];
    const discrepancy=[d['VAT 포함 단가(원/t)'],row.tons,gross].every(Number.isFinite) && Math.round(d['VAT 포함 단가(원/t)']*row.tons)!==gross;
    const info=[row.title,'부가세 포함 '+number(gross)+'원',row.status,d['문서'],d['참고']].filter(Boolean);
    return {
      code:d['번호']==='번호 확인 필요'?'':d['번호'],
      customer:d['발주처'],contractor:d['계약자'],
      item:PRODUCTS.find(p=>row.title.includes(p)),qtyG:Math.round(row.tons*1e6),
      status:row.status==='납품완료'?'완료':'진행',
      startDate:period?period.slice(1,4).join('-'):'',
      endDate:period?[period[4]||period[1],period[5],period[6]].join('-'):'',
      billingPreference:d['발주처']==='한국남동발전'?'기성':'일반',
      unitPrice:price,amount:price*row.tons*11===gross*10 ? price*row.tons : null,
      sourceAmount:gross, discrepancy, note:info.join(' · ').slice(0,300)
    };
  }
  function detail(key, external=null){
    const r=external?.row||rows.find(x=>x.key===key);
    const kind=external?.kind||active;
    if(!r)return;
    const task=r.task;
    const reuse=kind==='collect' && r.sourceKey?
      '<button class="btn small" id="reuseSite">원자료로 새 신청</button>':'';
    const transfer=kind==='contracts' && r.counted ?
      '<button class="btn small" id="fromContract">계약·수금으로 불러오기</button>' : '';
    const showField=(k,v)=>{
      if(!Number.isFinite(v))return dash(v);
      if(/단가|금액|총액|계약액|청구액|물품대|\(원\)|건수|차수|본수|수량|물량|재적|면적|계근량|계측량|출하량|입고량|\((?:톤|t|건|ha)\)|㎥|㎡|kg|원\/t|억원/.test(k))return esc(ledgerNumberText(v,k));
      return dash(v);
    };
    const fields={'업체·기관':r.company,'원본 상태':r.status,'기준일·기간':r.date,...(Number.isFinite(r.tons)&&units[kind]?{[units[kind]+' (t)']:r.tons}:{}),...r.details};
    const html=`${includedCells(r.summaryHighlights)}<div class="field-pairs">${Object.entries(fields).map(([k,v])=>`<div><dt>${esc(k)}</dt><dd>${showField(k,v)}</dd></div>`).join('')}</div>
      <div class="ref-path">${esc(r.path)}</div><div class="desk-actions"><button class="btn sub small" id="showRef">원본 열기</button>
      <button class="btn sub small" id="showLoc">폴더에서 보기</button>
      <button class="btn sub small" data-original="${esc(key)}">원본 받기</button>
      <span class="out-buttons" id="oneReport"></span>${transfer}${reuse}</div><div class="task-fields">
        <label class="f">업무 상태<select id="taskState">${['','검토 중','진행 중','회신 대기','처리 완료','보류'].map(x=>option(x,x||'미지정')).join('')}</select></label>
        <label class="f">다음 확인일<input id="taskDate" type="date" value="${esc(task.due||'')}"></label></div>
        <label class="f">처리 메모<textarea id="taskNote" maxlength="2000" rows="3">${esc(task.memo||'')}</textarea></label>`;
    modal({title:r.title,html,wide:true,onOpen:ctx=>{
      if(reuse)$('#reuseSite').onclick=()=>{
        if($('#taskNote').value!==(task.memo||'') || $('#taskDate').value!==(task.due||'') ||
            $('#taskState').value!==(task.status||'')){
          ctx.msg('수정한 업무 기록을 먼저 저장해 주세요.');
          return;
        }
        ctx.close();
        go('forms',{siteKey:r.sourceKey});
      };
      if(transfer)$('#fromContract').onclick=()=>{
        if($('#taskNote').value!==(task.memo||'') || $('#taskDate').value!==(task.due||'') ||
            $('#taskState').value!==(task.status||'')){
          ctx.msg('수정한 업무 기록을 먼저 저장해 주세요.');
          return;
        }
        ctx.close();
        go('contract',{source:contractFields(r)});
      };
      Reports.bindFiles(ctx.el,kind);
      Reports.exportBar($('#oneReport'),()=>({kind,keys:[key],criteria:r.title}));
      $('#taskState').value=task.status||'';
      $('#showRef').onclick=()=>openSource(key,false,kind);
      $('#showLoc').onclick=()=>openSource(key,true,kind);
    },buttons:[{label:'닫기',cls:'sub'},{label:'저장',run:async()=>{
      const record={status:$('#taskState').value,due:$('#taskDate').value,memo:$('#taskNote').value};
      const saved=await post('/api/records/notes',{key,kind,...record,version:task.version||0});
      r.task={...record,version:saved.version};
      r.pending=record.status!=='처리 완료' && !!(r.review||record.status||record.due);
      r.text=JSON.stringify({...r,text:undefined}).toLowerCase();
      if(external) external.saved(r);
      else if(CUR==='browse' && active===kind){
        await draw(pageNo);
        if(pageNo>0 && pageNo*pageSize>=filtered.length)await draw(pageNo-1);
      }
      toast('처리 기록을 저장했습니다.');
    }}]});
  }
  async function list(input){
    const arg=typeof input==='string'?{kind:input}:input||{};
    clearTimeout(refreshTimer);
    clearTimeout(searchTimer);
    const seq=++fetchSeq;
    active=arg.kind||'collect';
    context=$('#browse');
    context.innerHTML='<div class="desk-wait">자료를 불러오고 있습니다.</div>';
    summaryData=await api('/api/records/summary');
    if(seq!==fetchSeq)return;
    const data=active==='files'?[]:(await api('/api/records/list?kind='+active)).rows;
    if(seq!==fetchSeq || CUR!=='browse')return;
    rows=data;
    for(const r of rows)r.text=JSON.stringify(r).toLowerCase();
    drawTools(arg);
    await draw(0);
    if(arg.key)detail(arg.key);
    if(arg.focus)$('#deskSearch').focus();
  }
  // 변경 시각은 검색 중인 화면에서만 소비한다. 수정 중인 입력과 선택은 보존한다.
  let polling=false;
  const seen = new Map();
  async function syncList(){
    const kind = active;
    const revision = fetchSeq;
    const request = kind==='files' ? {rows:[]} : api('/api/records/list?kind='+kind);
    const [summary, data] = await Promise.all([api('/api/records/summary'),request]);
    if (revision!==fetchSeq || CUR!=='browse' || kind!==active || $('.modalbg') || !$('#deskSearch')) return false;
    if (context.querySelector('select:focus')) return false;
    const scroll = context.querySelector('.desk-scroll');
    const top = scroll?.scrollTop || 0, left = scroll?.scrollLeft || 0;
    rows = data.rows;
    for (const row of rows) row.text = JSON.stringify(row).toLowerCase();
    summaryData = summary;
    yearOptions($('#deskYear').value);
    monthOptions($('#deskMonth')?.value);
    // 기존 선택이 현재 결과에서 사라져도 검색 범위를 자동으로 넓히지 않는다.
    for (const [selector,field] of [['#deskCompany','company'],['#deskStatus','status']]){
      const control = $(selector);
      if (!control) continue;
      const known = new Set([...control.options].map(o=>o.value));
      for (const row of rows) {
        const value=row[field];
        if (!value || known.has(value)) continue;
        control.add(new Option(value,value));
        known.add(value);
      }
    }
    await draw(pageNo);
    const table = context.querySelector('.desk-scroll');
    if (table && CUR==='browse' && kind===active) {
      table.scrollTop=top;
      table.scrollLeft=left;
    }
    return true;
  }
  setInterval(async()=>{
    const view=CUR;
    if (polling || !STARTED || !$('#lock').classList.contains('hidden') || $('.modalbg')) return;
    if (!['home','forms','browse','stats','contracts2'].includes(view)) return;
    polling=true;
    try {
      const status=await api('/api/records/sync');
      if (view!==CUR || status.busy || !status.checked || $('.modalbg')) return;
      if (view==='contracts2') {
        if (seen.get(view)!==status.checked) await ContractFiles.synced(status);
        seen.set(view,status.checked);
        return;
      }
      const stamp = [status.changed,status.pendingCount,status.unavailable?.join(',')].join('|');
      if (seen.get(view)===stamp) return;
      if (view==='home') {
        if (summaryData?.sync?.changed!==status.changed || status.unavailable?.length || !seen.has(view)) await home(true);
      } else if (view==='forms') {
        if (BUSY || $('#pageNew select:focus')) return;
        const meta=await api('/api/meta');
        if (CUR!==view || BUSY) return;
        META.samples=meta.samples;
        fillSamples();
      } else if (view==='stats') {
        if ($('#pageStat select:focus')) return;
        const grid=$('#stList');
        const top=grid.scrollTop, left=grid.scrollLeft;
        await loadStats();
        grid.scrollTop=top;
        grid.scrollLeft=left;
      } else if (!$('#deskSearch') || !await syncList()) return;
      seen.set(view,stamp);
    } catch(e) { console.warn('자동 갱신',e.message); }
    finally { polling=false; }
  },15000);
  return {home,list,detail,captions,openSource};
})();
page('home',{el:'pageHome',title:'통합 현황',sub:'',icon:'home',load:Desk.home});
page('browse',{el:'pageBrowse',title:'실적·업무 내역',sub:'현장별 실적과 진행 관리',icon:'folder',load:Desk.list});
page('daily',{el:'pageDaily',title:'운영 원장',sub:'최근 작성본과 공장 운영 기록',icon:'bars',load:homeLoad});
$('#deskFind').onclick=()=>go('reports');

