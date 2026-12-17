const ContractFiles = (() => {
  const scopes = {active:'발전사 공급', others:'매입·운송', reference:'과거 참고', all:'전체'};
  const stages = {all:'전체 서류', first:'당초계약', changes:'변경·요청', progress:'기성·계량', latest:'최근 납품·준공', closed:'준공정산', bookends:'당초 + 최근'};
  const number = n => typeof n === 'number' ? n.toLocaleString('ko-KR', {maximumFractionDigits:0}) : '—';
  const options = (items, selected) => Object.entries(items).map(([id,label]) =>
    `<option value="${id}" ${id===selected?'selected':''}>${label}</option>`).join('');
  let serial = 0;
  async function save(endpoint, query, button){
    const saved = button.textContent;
    button.disabled = true;
    button.textContent = '준비 중…';
    try {
      const res = await fetch(endpoint+'?'+new URLSearchParams(query), {headers:{'X-Mui':'1'}});
      if (res.status===401) showLock();
      if (!res.ok) throw Error((await res.json().catch(()=>({}))).error||'내려받지 못했습니다.');
      const raw = (res.headers.get('Content-Disposition')||'').match(/filename\*=UTF-8''([^;]+)/i)?.[1];
      if (!raw) throw Error('연결된 문서를 확인하세요.');
      const a = document.createElement('a');
      a.download = decodeURIComponent(raw);
      a.href = URL.createObjectURL(await res.blob());
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(()=>URL.revokeObjectURL(a.href),60000);
    } catch(e) {
      toast(e.message,'bad');
    } finally {
      button.disabled = false;
      button.textContent = saved;
    }
  }

  const measureNames={tons:'계약량',amount:'계약액',count:'계약 건수'};
  const format = (v, suffix='') => Number.isFinite(v) ? (suffix===' t'?esc(quantityText(v)):number(v))+suffix : '—';
  const detailValue = (v,suffix='')=>Number.isFinite(v)?esc(suffix==='원/t'?unitPriceText(v):quantityText(v))+suffix:'—';
  const primary = row => row.scope==='active';
  const supplyBuyer = row => row.buyer || (row.title.includes('·') ? row.title.split('·')[0].trim() : '발주처 확인 필요');
  const rate = row => Number.isFinite(row.progress) && Number.isFinite(row.tons) && row.tons>0 ?
    row.progress/row.tons*100 : null;
  const rateText = value => value==null ? '—' : value.toLocaleString('ko-KR',{maximumFractionDigits:1})+'%';
  const weight = (items,key) => {
    if(key==='count')return items.length;
    const known=items.filter(r=>Number.isFinite(r[key]));
    return known.length ? known.reduce((sum,r)=>sum+r[key],0) : null;
  };
  const docsCount = rows => new Set(rows.flatMap(r=>r.docs.map(d=>d.hash||d.id))).size;
  const stageGroup = name => {
    if (['당초','공급계약'].includes(name)) return '당초·공급계약';
    if (['변경','변경요청','추가계약 확인'].includes(name)) return '변경·요청';
    if (['기성','계량','품질','정산자료'].includes(name)) return '기성·계량 등';
    return name || '기타';
  };
  function monthOf(row) {
    const parts=/^(\d{4})[-.](0[1-9]|1[0-2])(?:[.-]|$)/.exec(row.date||'');
    return parts?parts[1]+'.'+parts[2]:'문서월 미상';
  }
  function productOf(row) {
    const pellet=/펠릿|펠렛/.test(row.title), chip=/목재칩|우드칩/.test(row.title);
    if(pellet&&chip)return '복합';
    return pellet?'목재펠릿':chip?'목재칩':'기타';
  }
  const groupers={
    buyer: ['발전사별',supplyBuyer],supplier:['공급사별',r=>r.supplier],
    product:['품목별',productOf],month:['당초 문서월별',monthOf],
    status:['진행 상태별',r=>r.status],contract:['계약별',r=>r.id],
    company:['거래처별',r=>r.company],
    type:['구분별',r=>r.scope==='others' ? (/매입/.test(r.title)?'매입':/운송/.test(r.title)?'운송':'기타') : scopes[r.scope]]
  };
  // 단계별로 같은 계약의 증빙 여러 건을 한 번만 센다.
  function groupsOf(rows,key,metric) {
    const map = new Map();
    for(const r of rows) {
      const labels=key==='docs' ? new Set(r.docs.map(d=>stageGroup(d.stage))) : [groupers[key][1](r)||'구분 미상'];
      for(const label of labels) {
        if(!map.has(label))map.set(label,[]);
        map.get(label).push(r);
      }
    }
    const list=Array.from(map,([label,items])=>({label,items,value:weight(items,metric)}));
    if(key==='month')return list.sort((a,b)=>a.label.localeCompare(b.label,'ko'));
    if(key==='docs') {
      const order=['당초·공급계약','변경·요청','기성·계량 등','준공정산','보증','과거 참고'];
      const rank=name=>order.includes(name)?order.indexOf(name):order.length;
      return list.sort((a,b)=>rank(a.label)-rank(b.label));
    }
    return list.sort((a,b)=>(b.value??-Infinity)-(a.value??-Infinity)||a.label.localeCompare(b.label,'ko'));
  }
  function bars(groups,metric,pane) {
    const maximum=Math.max(0,...groups.map(group=>group.value??0));
    return groups.map(({label,items,value},i)=>{
      const width=maximum>0 ? 100*Math.max(value,0)/maximum : 0;
      const missing=metric==='count'?0:items.filter(r=>!Number.isFinite(r[metric])).length;
      const suffix={tons:' t',amount:'원',count:'건'}[metric];
      const display=format(value,suffix);
      const colors=pane==='left'?['c1','c2','c4','c3','c5','c6']:['c1','c3','c2','c4','c6','c5'];
      return `<button class="cc-bar" type="button" data-pane="${pane}" data-group="${i}" aria-expanded="false"
              aria-label="${esc(label)} ${display}${missing?' 미입력 '+missing+'건':''} · 세부 내역 보기">
          <span>${esc(label)} <i aria-hidden="true">›</i></span><b>${display}${missing?` <small>미입력 ${missing}건</small>`:''}</b>
          <svg aria-hidden="true" width="100%" height="8" class="cc-track">
            <rect width="100%" height="8" rx="4" fill="var(--c-track)"/>
            <rect width="${width}%" height="8" rx="4" fill="var(--${colors[i%colors.length]})"/>
          </svg></button>`;
    }).join('');
  }
  function groupDetail(group,rows,docGroup) {
    const filtered=docGroup ? group.items.map(r=>({...r,docs:r.docs.filter(d=>stageGroup(d.stage)===group.label)})) : group.items;
    return `<div class="cc-line"><strong>${esc(group.label)} · ${number(group.items.length)}건</strong>
        <button class="btn sub small" data-dismiss>접기</button></div>
      ${filtered.map(r=>`<button class="cc-jump" data-jump="${rows.findIndex(row=>row.id===r.id)}">
         <span>${esc(r.title)}<small>${esc(r.company)} · ${esc(r.code||r.date)}</small></span>
         <span>${docGroup||!primary(r)?number(docsCount([r]))+'개 문서':detailValue(r.tons,' t')}
         ${!docGroup&&primary(r)?`<small>${format(r.amount,'원')}</small>`:''}</span><span aria-hidden="true">›</span></button>`).join('')}`;
  }
  function kpi(label,value,sub) {
    return `<div><span>${label}</span><b>${value}</b><small>${sub}</small></div>`;
  }
  function dashboard(rows,data,view) {
    const active=rows.filter(primary);
    const separate=active.length!==rows.length;
    const buy=rows.filter(r=>r.scope==='others');
    const reference=rows.filter(r=>r.scope==='reference');
    const supply=active.length>0;
    const scope=supply?active:rows;
    const missing=key=>active.filter(r=>!Number.isFinite(r[key])).length;
    const tick=key=>missing(key)?`미입력 ${missing(key)}건 제외`:key==='tons'?'계약 기준 수량':'발주서·산출액 기준';
    const sameTotal=(value,key)=>Number.isFinite(data[key])&&Math.abs(data[key]-value)<1e-6;
    const inconsistent=supply&&(!sameTotal(weight(active,'tons'),'tons')||!sameTotal(weight(active,'amount'),'amount')||active.length!==data.count);
    const grouped=supply?['buyer','supplier','product','month','status','contract']:['company','type'];
    const key=grouped.includes(view.key)?view.key:grouped[0];
    const metric=supply?view.metric:'count';
    const left=groupsOf(scope,key,metric);
    const right=groupsOf(rows,'docs','count');
    const pills=Object.entries(measureNames).map(([id,label])=>`<button type="button" data-measure="${id}" aria-pressed="${id===metric}">${label}</button>`).join('');
    const paneNote=key==='month'?'당초 문서일 기준 · 해당 월의 계약만 표시':supply?metric==='amount'?'부가세 포함 · 발주서 금액과 수량 × 단가 기준':metric==='tons'?'계약 기준 수량 · 납품 실적은 계약별로 표시':'원장 계약별 1건':'매입·운송 및 과거 자료는 건수만 집계';
    const kind=grouped.map(id=>`<option value="${id}" ${key===id?'selected':''}>${groupers[id][0]}</option>`).join('');
    const fileCount=docsCount(rows);
    const leftHeading=supply?'발전사 공급':buy.length&&!reference.length?'매입·운송':'조회 내역';
    const pending=active.filter(r=>!Number.isFinite(r.progress)).length;
    const stats=supply?
      kpi('발전사 공급',number(active.length)+'건',`진행량 수치 ${active.length-pending}건${pending?' · 예정 등 '+pending+'건':''}`)
      +kpi('계약량 (t)',esc(quantityText(weight(active,'tons'))),tick('tons'))
      +kpi('계약액 (원 · 부가세 포함)',format(weight(active,'amount')),tick('amount')):
      kpi('조회 내역',number(rows.length)+'건','발전사 공급 합계 제외')
      +kpi('매입·운송',number(buy.length)+'건','계약 단가·조건은 각 원문 기준')
      +kpi('과거 참고',number(reference.length)+'건','참고자료만 집계');
    const display=`<div class="cc-summary">${stats}${kpi('연결 원본',number(fileCount)+'개','조회 내역 전체 · 같은 파일 1회')}</div>
      ${inconsistent?'<p class="cc-check">조회 합계와 계약별 합계가 다릅니다. 원장에서 중복 또는 누락을 확인하세요.</p>':''}
      ${separate&&supply?`<div class="cc-excluded">공급계약 합계에서 매입·운송 ${buy.length}건과 과거 참고 ${reference.length}건을 제외했습니다.</div>`:''}
      <div class="cc-charts">
        <section aria-label="${leftHeading} 통계">
          <div class="cc-charthead"><h3>${leftHeading} ${supply?measureNames[metric]:'건수'}</h3>
            <select aria-label="통계 묶음" class="cc-group">${kind}</select></div>
          ${supply?`<div class="cc-segment" role="group" aria-label="비교 지표">${pills}</div>`:''}
          <div class="cc-bars">${bars(left,metric,'left')}</div>
          <p>${paneNote}</p>
          <div class="cc-selection" hidden></div>
        </section>
        <section aria-label="서류 단계별 통계">
          <div class="cc-charthead"><h3>서류 단계별 내역</h3><span>조회 ${number(rows.length)}건</span></div>
          <p>막대를 누르면 해당 단계의 계약을 볼 수 있습니다.</p>
          <div class="cc-bars">${bars(right,'count','right')}</div>
          <p>단계별로 계약당 1건 · 준공정산은 서류 보유 기준</p>
          <div class="cc-selection" hidden></div>
        </section>
      </div>`;
    return {display,left,right};
  }
  function connectDashboard(target,rows,data,view) {
    let series;
    const paint=()=>{
      series=dashboard(rows,data,view);
      target.innerHTML=series.display;
    };
    paint();
    target.onchange=event=>{
      if(!event.target.matches('.cc-group'))return;
      view.key=event.target.value;
      paint();
      target.querySelector('.cc-group').focus({preventScroll:true});
    };
    target.onclick=event=>{
      const btn=event.target.closest('button');
      if(!btn)return;
      if(btn.dataset.measure) {
        view.metric=btn.dataset.measure;
        paint();
        target.querySelector('[aria-pressed="true"]').focus({preventScroll:true});
        return;
      }
      if(btn.dataset.jump!==undefined){
        const card=target.closest('.cc-list').querySelector(`.cc-card[data-pos="${btn.dataset.jump}"]`);
        if(card) {
          card.open=true;
          card.querySelector('summary').focus({preventScroll:true});
          card.scrollIntoView({block:'start'});
        }
        return;
      }
      const box=btn.closest('section');
      if(!box)return;
      const panel=box.querySelector('.cc-selection');
      const current=box.querySelector('[aria-expanded="true"]');
      current?.setAttribute('aria-expanded','false');
      if(btn.hasAttribute('data-dismiss')||btn===current) {
        panel.hidden=true;
        panel.innerHTML='';
        current?.focus({preventScroll:true});
        return;
      }
      const {pane,group}=btn.dataset;
      if(!pane)return;
      btn.setAttribute('aria-expanded','true');
      panel.innerHTML=groupDetail(series[pane][group],rows,pane==='right');
      panel.hidden=false;
      panel.scrollIntoView({block:'nearest'});
    };
  }
  function invoiceDetails(row) {
    const sealed=row.invoiceBasis==='날인 PDF';
    const linked=Object.keys(row.invoices||{}).filter(month=>sealed||row.docs.some(d=>d.stage==='기성'&&d.period===month));
    const periods=[...new Set([...linked,...(sealed?row.pendingInvoices||[]:[])])].sort();
    if(!periods.length)return sealed?'<p class="cc-basis">월별 인보이스 · 날인 확인된 청구 내역이 없습니다.</p>':'';
    const total=i=>linked.length&&linked.every(k=>Number.isFinite(row.invoices[k][i]))?
      linked.reduce((sum,k)=>sum+row.invoices[k][i],0):null;
    return `<details class="cc-invoices"><summary>월별 인보이스 · ${sealed?'날인 확정 '+linked.length+'개월'+(periods.length>linked.length?' · 확인 필요 '+(periods.length-linked.length)+'개월':''):periods.length+'개월'}</summary>
      <div class="scroll"><table><thead><tr><th>기성월</th><th class="n">청구량 (t)</th><th class="n">${sealed?'물품대':'청구액'} (원)</th><th class="n">수량확인증 (t)</th>${sealed?'<th>확정 원본</th>':''}</tr></thead>
      <tbody>${periods.map(month=>{
        const amounts=row.invoices?.[month],source=row.invoiceSources?.[month];
        return `<tr><td>${esc(month)}</td>
        <td class="n">${detailValue(amounts?.[0])}</td><td class="n">${format(amounts?.[1])}${sealed&&Number.isFinite(source?.payable)&&source.payable!==amounts?.[1]?`<small>지급 예정 ${format(source.payable,'원')}</small>`:''}</td>
        <td class="n">${detailValue(row.weights?.[month])}</td>
        ${sealed?`<td>${amounts&&source?.sealedId?`<button type="button" class="btn sub small" data-sealed="${esc(source.sealedId)}">날인 PDF ↓</button>${source.discrepancy?'<small>비교 자료 차이</small>':''}`:'확인 필요'}</td>`:''}</tr>`;
      }).join('')}${sealed&&linked.length?`<tr><th>날인 합계</th><td class="n"><b>${detailValue(total(0))}</b></td><td class="n"><b>${format(total(1))}</b></td><td colspan="2"></td></tr>`:''}</tbody></table></div>
      <small>${sealed?'직인이 확인된 PDF의 수량과 물품대만 합산합니다. 엑셀은 비교용입니다.':'기성이 연결된 월의 인보이스 D17·G17 기준입니다.'} ‘—’는 수치 미확인입니다.</small></details>`;
  }
  function supplyFacts(row) {
    const percent=rate(row);
    const progress=Number.isFinite(row.progress)?detailValue(row.progress,' t'):esc(row.progress||'미입력');
    const fact=(name,v,sub='')=>`<div><dt>${name}</dt><dd>${v}${sub?`<small>${esc(sub)}</small>`:''}</dd></div>`;
    const ratio=percent==null?'':` · ${rateText(percent)}`;
    const quantityComparison=percent==null?'':`<div class="cc-pair">
      ${[['계약량',row.tons,'c1'],['진행량',row.progress,'c2']].map(([title,v,color])=>
        `<span>${title}</span><svg height="8" width="100%" aria-hidden="true">
        <rect width="100%" height="8" rx="4" fill="var(--c-track)"/>
        <rect width="${100*Math.max(v,0)/Math.max(row.tons,row.progress)}%" height="8" rx="4" fill="var(--${color})"/></svg>
        <b>${detailValue(v,' t')}</b>`).join('')}</div>`;
    return `<dl class="cc-facts">
        ${fact('공급사',esc(row.supplier||'—'))}
        ${fact('당초 문서일',esc(row.date))}
        ${fact('납품기간',esc(row.delivery||'—'))}
        ${fact('준공정산',row.closed?'서류 있음':'연결 서류 없음')}
        ${fact('계약량',detailValue(row.tons,' t'))}
        ${fact('진행량 · 계약량 대비',progress+ratio,row.proof)}
        ${fact('원장 단가 · 부가세 포함',detailValue(row.unit,'원/t'))}
        ${fact('계약액 · 부가세 포함',format(row.amount,'원'),row.basis)}
      </dl>${quantityComparison}${invoiceDetails(row)}`;
  }
  function card(row,index,open) {
    const badge=row.status||'상태 미입력';
    const percent=rate(row);
    const active=primary(row);
    const count=docsCount([row]);
    const subTitle=active?row.supplier:row.company;
    const value=active?format(row.tons,' t'):esc(row.date);
    return `<details class="cc-card" data-pos="${index}" data-contract="${esc(row.id)}" ${open?'open':''}>
      <summary>
        <span class="cc-title"><strong>${esc(row.title)}</strong><small>${esc(subTitle)} · ${esc(row.code||row.date)}</small></span>
        <span class="cc-value">${value}<small>${active?format(row.amount,'원'):esc(scopes[row.scope])}</small></span>
        <span class="cc-state ${row.closed?'closed':''}">${esc(badge)}<small>${percent!=null?`진행 ${format(row.progress,' t')} · ${rateText(percent)}`:row.latest?'최근 자료 '+esc(row.latest):esc(row.progress||row.date)}</small></span>
        <span class="cc-more">${count}개</span>
      </summary>
      <div class="cc-body">
        <div class="cc-tools">
          ${active?'<button class="btn small" data-stage="bookends">당초·최근 서류 ZIP</button>':''}
          <button class="btn sub small" data-stage="all">계약 전체 ZIP</button>
          <button class="btn sub small" data-format="xlsx">엑셀</button>
          <button class="btn sub small" data-format="pdf">PDF</button>
        </div>
        ${active?supplyFacts(row):''}
        ${row.note?`<p class="cc-note">${esc(row.note)}</p>`:''}
        <div class="cc-files">${row.docs.map(doc=>`<div class="cc-doc">
          <span class="cc-tag" data-group="${esc(doc.stage)}">${esc(doc.stage)}</span>
          <span class="cc-date">${esc(doc.period||'—')}</span>
          <span class="cc-filename" title="${esc(doc.path)}">${esc(doc.name)}${doc.note?`<small>${esc(doc.note)}</small>`:''}</span>
          <button class="btn sub small" data-doc="${esc(doc.id)}">원본 받기</button></div>`).join('')}</div>
      </div>
    </details>`;
  }

  let refreshVisible;
  let lastScan;
  async function synced(status) {
    if (!refreshVisible || !status.changed || status.changed===lastScan || CUR!=='contracts2') return;
    const host=$('#contracts2');
    if (host.contains(document.activeElement) || host.querySelector('.cc-new [data-new].editing')) return;
    await refreshVisible();
    lastScan=status.changed;
  }

  const stageNames=['기성','계량','품질','정산자료'];
  function pendingDocument(doc,i) {
    const labels=stageNames.includes(doc.stage)?stageNames:[doc.stage];
    const link=doc.choices.length?`
        <select class="cc-key" aria-label="연결할 계약">${doc.choices.map(c=>
          `<option value="${esc(c.id)}">${esc(c.label)}</option>`).join('')}</select>
        <select class="cc-kind" aria-label="문서 단계">${options(Object.fromEntries(labels.map(s=>[s,s])),doc.stage)}</select>
        <label>증빙 월 <input type="month" min="2026-02" aria-label="증빙 월" value="${esc(doc.period)}"></label>
        <button data-attach class="btn small">계약에 보관</button>`:'';
    return `<article data-new="${i}"><div class="cc-inbox-path">${esc(doc.path)}</div>
      <div class="cc-tools"><span>${esc(doc.yearBasis)} · ${esc(doc.year)}년</span>
        <button data-open class="btn small sub">원문 열기</button>
        <button data-file class="btn small sub">원본 받기</button>
        ${link}
      </div></article>`;
  }

  async function inbox(host, query, key, onAdded) {
    const status=host.querySelector('.cc-new');
    const {items,years}=await api('/api/contract-inbox?'+new URLSearchParams(query));
    if (key!==serial) return;
    const byYear=years?Object.keys(years).sort().reverse().map(year=>
      `<button class="btn sub small" data-year="${year}">${year}년 · ${number(years[year])}개</button>`).join(''):'';
    const title=years?'해당 연도 계약 관련 원본':'계약 연결 전 · 통계 제외';
    status.innerHTML=`${byYear?`<div class="cc-tools">${byYear}</div>`:''}
      ${items.length?`<details ${years?'open':''}>
        <summary>${title} ${number(items.length)}개</summary>
        <div ${items.length>4?'class="scroll tall"':''}>${items.map(pendingDocument).join('')}</div>
      </details>`:''}`;
    status.oninput=event=>event.target.closest('[data-new]')?.classList.add('editing');
    status.onclick=async event=>{
      const button=event.target.closest('button');
      if (!button||button.disabled) return;
      if (button.dataset.year) {
        const input=host.querySelector('input[type=search]');
        input.value=(input.value.replace(/\b20\d\d년?/g,'').trim()+' '+button.dataset.year).trim();
        input.oninput();
        return;
      }
      const entry=button.closest('[data-new]');
      const doc=items[entry.dataset.new];
      button.disabled=true;
      try {
        if (button.hasAttribute('data-open')) return await Desk.openSource(doc.id,false,'files');
        if (button.hasAttribute('data-file')) return await Reports.download({kind:'files',key:doc.id},'original',button);
        const period=entry.querySelector('input').value;
        if (!period) throw Error('자료에 적힌 증빙 월을 선택하세요.');
        const request={source:doc.id,stamp:doc.stamp,contract:entry.querySelector('.cc-key').value,
          stage:entry.querySelector('.cc-kind').value,period};
        await post('/api/contract-attach',request);
        toast('계약에 증빙을 보관했습니다.');
        await onAdded(request.contract);
      } catch(error) {toast(error.message,'bad');}
      finally {button.disabled=false;}
    };
  }

  async function load(arg={}) {
    const host = $('#contracts2');
    const scope = arg?.scope||'active';
    const stage = arg?.stage||'all';
    const view={key:'buyer',metric:'tons'};
    host.innerHTML = `<div class="cc-filter">
      <input type="search" aria-label="계약 검색" placeholder="발주처·업체·계약번호 검색" value="${esc(arg?.q||'')}">
      <select aria-label="계약 구분" class="cc-scope">${options(scopes, scope)}</select>
      <select aria-label="서류 단계" class="cc-stage">${options(stages,stage)}</select>
      <button type="button" class="btn" data-search>검색</button>
      <button type="button" class="btn sub" data-inbox>새 서류 확인</button>
    </div><div class="cc-new"></div><div class="cc-list" aria-live="polite"></div>`;
    const list = host.querySelector('.cc-list');
    const input = host.querySelector('input');
    let timer;
    const activeView=()=>list.isConnected&&host.querySelector('.cc-list')===list;
    async function render() {
      clearTimeout(timer);
      if(!activeView())return;
      const key = ++serial;
      const query = {scope:host.querySelector('.cc-scope').value, stage:host.querySelector('.cc-stage').value, q:input.value.trim()};
      if (/(?:^|\D)20(?:[01]\d|2[0-5])(?:\D|$)/.test(query.q)) query.scope='reference';
      const opened=[...host.querySelectorAll('.cc-card[open]')].map(el=>el.dataset.contract);
      list.innerHTML = '<p>계약 서류를 찾고 있습니다.</p>';
      host.querySelector('.cc-new').innerHTML='';
      try {
        const [data]=await Promise.all([
          api('/api/contract-chain?'+new URLSearchParams(query)),
          inbox(host,query,key,async id=>{
            input.value=id;
            host.querySelector('.cc-scope').value='all';
            host.querySelector('.cc-stage').value='all';
            await render();
          }).catch(e=>{if (key===serial) host.querySelector('.cc-new').textContent=e.message;})
        ]);
        if (key!==serial) return;
        const rows=data.rows;
        if (!rows.length) {
          list.innerHTML = '<p class="cc-empty">계약 원장에 조건과 일치하는 서류가 없습니다.</p>';
          return;
        }
        const duplicates=new Set(rows.map(r=>r.id)).size!==rows.length;
        const remarks=rows.map((r,i)=>{
          if(r.id==='SP17'&&r.note?.includes('상이'))return `<button data-review="${i}">SP17 발주 단가와 총액 환산 단가 차이 ›</button>`;
          if(r.id==='HAN11'&&r.note?.includes('확인 필요'))return `<button data-review="${i}">한화 11월 전자계약 별도 합산 보류 ›</button>`;
          return '';
        }).join('');
        list.innerHTML = `<div class="cc-criteria">
          <strong>${esc(scopes[data.scope]||scopes[query.scope])} · ${esc(stages[query.stage])}</strong>
          <span>계약 원장 2026.12.12 기준${rows.some(r=>r.updated)?' · 추가 증빙 포함':''}</span>
        </div>
        <div class="cc-dashboard"></div>
        ${remarks?`<div class="cc-remarks"><strong>확인 필요</strong>${remarks}</div>`:''}
        <div class="cc-line"><h3>계약 내역 ${number(rows.length)}건</h3>
          <div class="cc-tools"><button class="btn sub small" data-format="xlsx">엑셀</button>
          <button class="btn sub small" data-format="pdf">PDF</button>
          <button class="btn small" data-format="zip">조회 서류 ZIP</button></div></div>
          ${rows.some(primary)?'<p class="cc-basis">계약량과 계약액은 발주·계약 기준입니다. 진행량은 계약별 입고·청구 등 근거와 집계일이 다릅니다.</p>':''}
          ${rows.map((r,i)=>card(r,i,rows.length===1 || opened.includes(r.id))).join('')}`;
        const target=list.querySelector('.cc-dashboard');
        if(duplicates)target.innerHTML='<p class="cc-check">중복된 계약번호가 있어 통계 계산을 보류했습니다. 원장을 확인하세요.</p>';
        else connectDashboard(target,rows,data,view);
        list.onclick = event => {
          const button=event.target.closest('button');
          if (!button||button.disabled||button.closest('.cc-dashboard')) return;
          if (button.dataset.review!==undefined) {
            const row=list.querySelector(`.cc-card[data-pos="${button.dataset.review}"]`);
            row.open=true;
            row.querySelector('summary').focus({preventScroll:true});
            row.scrollIntoView({block:'start'});
            return;
          }
          if (button.dataset.sealed) return save('/api/koen-index/source',{id:button.dataset.sealed},button);
          if (button.dataset.doc) return save('/api/contract-document',{id:button.dataset.doc},button);
          if (!button.dataset.stage&&!button.dataset.format) return;
          const pos=button.closest('.cc-card')?.dataset.pos;
          const job={...query,format:button.dataset.format||'zip'};
          if (pos!==undefined) job.id=rows[pos].id;
          if (button.dataset.stage) job.stage=button.dataset.stage;
          save('/api/contract-export',job,button);
        };
      } catch (e) {
        if(key===serial) list.innerHTML=`<p class="cc-empty">${esc(e.message)}</p>`;
      }
    }
    host.querySelector('[data-search]').onclick=render;
    host.querySelectorAll('select').forEach(el=>el.onchange=render);
    input.oninput=()=>{clearTimeout(timer);timer=setTimeout(render,240);};
    input.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)render();};
    const reload=host.querySelector('[data-inbox]');
    reload.onclick=async()=>{
      reload.disabled=true;
      try {
        let state=await post('/api/records/refresh',{});
        for (let attempt=0; state.busy && attempt<12; attempt++) {
          await new Promise(done=>setTimeout(done,700));
          state=await api('/api/records/sync');
        }
        if (!reload.isConnected) return;
        await render();
        if (state.busy) toast('새 서류를 확인하고 있습니다.');
      } catch(error) {toast(error.message,'bad');}
      finally {reload.disabled=false;}
    };
    window.KoenIndex?.mount(host.querySelector('.cc-filter'),arg);
    refreshVisible=render;
    await render();
  }
  return {load,synced};
})();
page('contracts2',{el:'pageContracts2',title:'계약 통계·서류',sub:'발전사별 계약량·계약액 · 당초계약부터 준공정산까지',icon:'contract',load:ContractFiles.load});

