// 원본은 읽기 전용으로 조회한다. 입고 전표 연결은 사용자가 등록한 건에서만 처리한다.
const FieldDesk = (() => {
  const g = (v,detail=false) => Number.isFinite(v) ? quantityText(v/1e6,detail) : '–';
  const txt = x => esc(x==null || x==='' ? '–' : x);
  const price = (n,detail=false) => `<td class="n" title="${esc(g(n,true))} t">${esc(g(n,detail))}</td>`;
  const keys = r => ['site','vendor','company','collector','applicant','permitNo','certNo','authority','name','round','kind','issueDate','permitDate','date'].map(k=>r[k]||'').join('').toLowerCase().replace(/\s/g,'');
  const match = (r,q) => q.toLowerCase().trim().split(/\s+/).every(t=>{
    if (!keys(r).includes(t)) return false;
    if (/^20\d\d(?:-\d\d(?:-\d\d)?)?$/.test(t)) {
      if ('qtyG' in r || 'issueDate' in r) return String(r.issueDate||'').startsWith(t);
      if ('remainingG' in r) return String(r.permitDate||'').startsWith(t);
    }
    return (t.match(/산\d+(?:-\d+)?/g)||[]).every(lot=>
      ['site','name','permitNo','certNo'].some(key=>new RegExp(lot+'(?![0-9-])').test(String(r[key]||'').replace(/\s/g,''))));
  });
  const quantity = (rs,k) => {
    const found=rs.filter(r=>Number.isFinite(r[k]));
    return found.length ? found.reduce((s,r)=>s+r[k],0) : null;
  };
  const unique = a=>[...new Set(a.filter(Boolean))].sort((a,b)=>a.localeCompare(b,'ko'));
  const opts = a=>a.map(x=>`<option value="${esc(x)}">${esc(x)}</option>`).join('');
  const tags={permits:'허가별 잔량',tally:'허가별 입고(자동)',issued:'증명 발급',external:'타사 발급',manual:'입고 전표 배정'};
  let seq=0, docsSeq=0;
  function navigatorFor(root,count,current,move) {
    const pages=Math.ceil(count/30);
    const host=root.querySelector('.fd-pages');
    host.innerHTML=pages<2?'':`<button class="btn sub small" data-p="-1" ${current===0?'disabled':''}>이전</button><span>${current+1} / ${pages}</span><button class="btn sub small" data-p="1" ${current+1>=pages?'disabled':''}>다음</button>`;
    host.querySelectorAll('button').forEach(b=>b.onclick=()=>{move(current+Number(b.dataset.p));root.querySelector('.fd-grid').scrollTo?.(0,0)});
  }
  function link(r,doc=false) {
    if (!doc && !r.downloadable) return '<span class="fd-low">–</span>';
    const desc=[r.source||r.name,r.location].filter(Boolean).join(' · ');
    return `<a class="btn sub small" title="${esc(desc)}" href="/api/${doc?'permits/download':'balance/source'}?id=${encodeURIComponent(r.id)}">${icon('download')}${doc?'받기':'근거'}</a>`;
  }
  function loading(el,label) {
    el.innerHTML=`<div class="card fd-loading" role="status"><span class="spin"></span> ${label}</div>`;
  }
  function fail(el,e,retry) {
    el.innerHTML=`<div class="card"><p>${esc(e.message)}</p><button class="btn sub">다시 읽기</button></div>`;
    el.querySelector('button').onclick=retry;
  }
  async function load(arg={}) {
    arg=arg||{};
    const el=$('#alloc'), token=++seq;
    const tab=Object.hasOwn(tags,arg.tab)?arg.tab:'permits';
    const q=String(arg.q||'').slice(0,200);
    el.innerHTML=`<div class="fd-top"><div class="seg" aria-label="증명 업무">${Object.entries(tags).map(([k,v])=>`<button data-tab="${k}" class="${tab===k?'on':''}" aria-pressed="${tab===k}">${v}</button>`).join('')}</div>
       <button class="btn sub small" data-doc>${icon('folder')}허가증 찾기</button></div><div id="accounting"></div>`;
    const body=el.querySelector('#accounting');
    el.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>load({tab:b.dataset.tab,q:body.querySelector('input[type=search]')?.value??q}));
    el.querySelector('[data-doc]').onclick=()=>go('permits',{q:body.querySelector('input[type=search]')?.value??q});
    if(tab==='manual') return allocLoad();
    if(tab==='tally') return window.tally422(body,q);
    loading(body,'허가서와 증명 발급 내역을 읽고 있어요.');
    try{
      const data=await api('/api/balance'+(arg.refresh?'?refresh=1':''));
      if(token!==seq)return;
      const permit=tab==='permits';
      const items=permit?data.permits:data.rows.filter(r=>Boolean(r.external)===(tab==='external'));
      const companies=unique(items.map(r=>r.company||r.collector));
      const refs=new Map(data.rows.map(r=>[String(r.id),r]));
      body.innerHTML=`<div class="fd-stats" data-view="${tab}" role="group" aria-label="${tags[tab]} 집계"></div><div class="card fd-card">
        <div class="fd-bar ${permit?'':'fd-issued'}"><input type="search" aria-label="업체·현장·번호 검색" placeholder="업체, 현장, 번호로 찾기" maxlength="200" value="${esc(q)}">
        <select aria-label="업체별" data-firm><option value="">전체 업체</option>${opts(companies)}</select>
        ${permit?'<select data-scope aria-label="잔량 필터"><option value="">전체 허가</option><option value="approval">2026년 이후 승인</option><option value="open">잔량 있음</option><option value="matched">계산 가능</option><option value="excess">허가량 초과</option><option value="pending">연결 확인 필요</option></select>':''}
        <div class="fd-tools"><button class="btn sub small" data-fresh>새로 읽기</button><a class="btn small" data-excel>${icon('download')}엑셀 받기</a><a class="btn sub small" data-pdf>${icon('doc')}PDF 받기</a></div></div>
        <div class="fd-line"><span data-size role="status"></span><span data-latest></span></div>
        <div class="fd-grid" role="region" aria-label="${tags[tab]} 목록" tabindex="0"></div><div class="fd-pages"></div>
        <p class="note" data-explain>${permit?'허가 잔량은 허가량에서 연결된 발급량을 뺀 값입니다. 초과 및 연결 미확인 건은 합계에서 제외합니다.':tab==='issued'?'입고 전표에 배정할 증명서는 번호를 눌러 원문과 수량을 확인하세요.':'다른 신청인에게 발급된 자료로, 당사 발급량 합계에 포함되지 않습니다.'}</p>
        <details class="fd-more"><summary>자료 기준${data.issues?.length?' · 확인할 내용 '+nf(data.issues.length)+'건':''}</summary><p>${txt(data.source)} ${esc(data.baselineDate||'')}</p>${(data.issues||[]).map(m=>`<p>${esc(m)}</p>`).join('')}</details>
      </div>`;
      const search=body.querySelector('input'),sel=body.querySelector('[data-firm]'),scope=body.querySelector('[data-scope]');
      const explain=body.querySelector('[data-explain]'), originalNote=explain.textContent;
      const direct=r=>r.approvalScope==='direct' && RecordYears.fromDate(r.permitDate)>=2026;
      if(scope && arg.scope)scope.value=arg.scope;
      if(arg.company && companies.includes(arg.company))sel.value=arg.company;
      const args=()=>({tab,q:search.value,scope:scope?.value||'',company:sel.value});
      body.querySelector('[data-fresh]').onclick=()=>load({...args(),refresh:true});
      function detail(r) {
        const related=(r.certIds||[]).map(id=>refs.get(String(id))).filter(Boolean);
        const number=permit?r.permitNo:r.certNo;
        const precise=v=>g(v,true);
        const record=`<div class="fd-detail">${[['소재지',r.site],['수집자',r.collector||r.company],['허가번호',r.permitNo],['허가일',r.permitDate],['허가량 (t)',precise(r.permitG)],['발급량 (t)',precise(permit?r.issuedG:r.qtyG)],[r.remainingG<0?'초과량 (t)':'허가 잔량 (t)',precise(r.remainingG<0?-r.remainingG:r.remainingG)],['차수',r.round],['비고',r.note],['자료',r.source],['위치',r.location]].filter(([,v])=>v).map(([a,b])=>`<span>${a}</span><strong>${txt(b)}</strong>`).join('')}</div>${link(r)}`;
        const rows=related.length?`<h3 class="sub">연결된 증명서</h3><div class="fd-grid"><table><tr><th>번호</th><th>발급일</th><th class="n">발급량 (t)</th><th>원문</th></tr>${related.map(x=>`<tr><td>${txt(x.certNo)}</td><td>${txt(x.issueDate)}</td>${price(x.qtyG,true)}<td>${link(x)}</td></tr>`).join('')}</table></div>`:'';
        const buttons=[{label:'닫기',cls:'sub'}];
        if(!permit && !r.external && r.certNo && r.qtyG>0)buttons.push({label:'전표 배정용으로 등록',run:async()=>{
          const copy={...r,id:null,source:[r.source,r.location].filter(Boolean).join(' · ').slice(-198)};
          await load({tab:'manual'});
          setTimeout(()=>certModal(null,copy),0);
        }});
        modal({title:number||r.site||'상세 내역',html:record+rows,wide:true,buttons});
      }
      function draw(n=0){
        const a=args(), approval=permit && a.scope==='approval';
        const shown=items.filter(r=>match(r,a.q)&&(!a.company||(r.company||r.collector)===a.company)&&
          (!a.scope||(approval?direct(r):a.scope==='open'?r.remainingG>0:a.scope==='matched'?r.remainingG!=null&&r.remainingG>=0:a.scope==='excess'?r.remainingG<0:r.remainingG==null)));
        const paired=shown.filter(r=>r.remainingG!=null&&r.remainingG>=0);
        const records=shown.slice(n*30,n*30+30);
        const counted=approval?shown.filter(r=>Number.isFinite(r.permitG)):[];
        explain.textContent=approval?'2026년 이후 허가원장의 승인 공문·허가증 근거입니다. 승인량은 발급 전 허가 수량이며 공장 실입고량과 집계 기준이 다릅니다.':originalNote;
        body.querySelector('.fd-stats').innerHTML=approval?
          otile('수집 승인량',g(quantity(counted,'permitG')),'t','수량 확인 '+nf(counted.length)+'건 합계')+
          otile('승인 내역',nf(shown.length),'건','2026년 이후 허가일 기준')+
          otile('수량 확인',nf(counted.length),'건','승인량에 포함')+
          otile('수량 미확인',nf(shown.length-counted.length),'건','승인량 합계에서 제외') : permit?
          otile('허가 건수',nf(shown.length),'건','수량 미확인 포함')+
          otile('허가량',g(quantity(paired,'permitG')),'t','잔량 계산 대상')+
          otile('연결 발급량',g(quantity(paired,'issuedG')),'t','동일 허가 기준')+
          otile('허가 잔량',g(quantity(paired,'remainingG')),'t',nf(paired.length)+'건 집계 · 초과 '+nf(shown.filter(r=>r.remainingG<0).length)+'건 제외') :
          otile('발급 건수',nf(shown.length),'건',tags[tab])+
          otile('발급량',g(quantity(shown,'qtyG')),'t','발급 확인분')+
          otile('허가 연결',nf(shown.filter(r=>r.matched).length),'건','연결된 증명서');
        body.querySelector('[data-excel]').href='/api/balance.xlsx?'+new URLSearchParams(a);
        body.querySelector('[data-pdf]').href='/api/balance.pdf?'+new URLSearchParams(a);
        body.querySelector('[data-size]').textContent=(approval?'허가원장 · 수집 승인':tags[tab])+'  '+nf(shown.length)+'건';
        const latest=shown.map(r=>permit?r.permitDate:r.issueDate).filter(d=>/^\d{4}-\d{2}-\d{2}$/.test(d)).sort().at(-1);
        body.querySelector('[data-latest]').textContent=latest?(permit?'최근 허가 ':'최근 발급 ')+latest:'';
        const cols=approval?['허가번호','허가일','수집자','소재지','승인량 (t)','원문']:permit?['허가번호','수집자','소재지','허가량 (t)','발급량 (t)','잔량 (t)','원문']:['증명서 번호','발급일','업체','소재지','발급량 (t)','허가번호','원문'];
        const grid=body.querySelector('.fd-grid');
        grid.innerHTML=records.length?`<table><thead><tr>${cols.map(c=>`<th class="${c.endsWith('(t)')?'n':''}">${c}</th>`).join('')}</tr></thead><tbody>`+records.map((r,i)=>`<tr><td><button class="fd-ref" data-index="${i}">${txt((permit?r.permitNo:r.certNo)||'상세 보기')}</button></td>`+
          (approval?`<td>${txt(r.permitDate)}</td><td>${txt(r.collector||r.company)}</td><td class="fd-site">${txt(r.site)}</td>${Number.isFinite(r.permitG)?price(r.permitG):'<td class="n"><small class="fd-low">수량 미확인</small></td>'}`:
          permit?`<td>${txt(r.collector)}</td><td class="fd-site">${txt(r.site)}</td>${price(r.permitG)}${price(r.issuedG)}<td class="n">${r.remainingG==null?'<small class="fd-low fd-pending">연결 확인</small>':`<strong class="${r.remainingG<0?'fd-alert':'fd-good'}">${r.remainingG<0?"초과 "+g(-r.remainingG):g(r.remainingG)}</strong>`}</td>`:
          `<td>${txt(r.issueDate)}</td><td>${txt(r.company||r.collector)}</td><td class="fd-site">${txt(r.site)}</td>${price(r.qtyG)}<td>${txt(r.permitNo)}</td>`)+`<td>${link(r)}</td></tr>`).join('')+'</tbody></table>':'<div class="empty">조건에 맞는 내역이 없습니다.</div>';
        grid.querySelectorAll('[data-index]').forEach(b=>b.onclick=()=>detail(records[+b.dataset.index]));
        navigatorFor(body,shown.length,n,draw);
      }
      search.oninput=()=>draw();sel.onchange=()=>draw();if(scope)scope.onchange=()=>draw();draw();
    }catch(e){fail(body,e,()=>load(arg))}
  }
  async function permits(arg={}){
    arg=arg||{};
    const root=$('#permitDesk'),serial=++docsSeq;
    loading(root,'허가증과 증명서 원문을 찾고 있어요. 처음 한 번은 시간이 걸릴 수 있습니다.');
    try{
      const data=await api('/api/permits'+(arg.refresh?'?refresh=1':''));
      if(serial!==docsSeq)return;
      root.innerHTML=`<div class="card fd-card"><div class="fd-bar">
        <input type="search" placeholder="소재지, 업체 또는 파일명" aria-label="원문 찾기" value="${esc(arg.q||'')}" maxlength="200">
        <select aria-label="서류 구분" data-kind><option value="">전체 서류</option>${opts(unique(data.rows.map(r=>r.kind)))}</select>
        <select aria-label="업체" data-vendor><option value="">전체 업체</option>${opts(unique(data.rows.map(r=>r.vendor)))}</select>
        <button class="btn sub small" data-reload>폴더 다시 읽기</button></div>
        <div class="fd-line"><strong role="status"></strong><span>동일 파일 ${nf(data.duplicates)}개 제외${data.skipped?' · 읽지 못한 파일 '+nf(data.skipped)+'개':''}</span></div>
        <div class="fd-grid" role="region" aria-label="원문 목록" tabindex="0"></div><div class="fd-pages"></div><p class="note">파일명으로 구분했습니다. 제출 전 원문에서 허가번호와 기간을 확인하세요.</p></div>`;
      const search=root.querySelector('input'),kind=root.querySelector('[data-kind]'),firm=root.querySelector('[data-vendor]');
      if(arg.kind)kind.value=arg.kind;
      if(arg.matchKind){const op=new Option(arg.matchKind+' 전체','~'+arg.matchKind);kind.add(op);kind.value=op.value}
      if(arg.vendor)firm.value=arg.vendor;
      function draw(n=0){
        const shown=data.rows.filter(r=>(!kind.value||r.kind===kind.value||(kind.value.startsWith('~')&&r.kind.includes(kind.value.slice(1))))&&(!firm.value||r.vendor===firm.value)&&match(r,search.value));
        root.querySelector('.fd-line strong').textContent='원문 '+nf(shown.length)+'개';
        root.querySelector('.fd-grid').innerHTML=shown.length?`<table><thead><tr><th>서류</th><th>업체</th><th>현장 · 파일명</th><th>파일 수정일</th><th>원문</th></tr></thead><tbody>${shown.slice(n*30,n*30+30).map(r=>`<tr><td><span class="fd-kind">${txt(r.kind)}</span></td><td>${txt(r.vendor)}</td><td class="fd-site"><b>${txt(r.site||r.name)}</b>${r.site&&r.name!==r.site?`<small>${txt(r.name)}</small>`:''}</td><td>${txt(r.date)}</td><td>${link(r,true)}</td></tr>`).join('')}</tbody></table>`:'<div class="empty">조건에 맞는 원문이 없습니다.</div>';
        navigatorFor(root,shown.length,n,draw);
      }
      search.oninput=()=>draw();kind.onchange=()=>draw();firm.onchange=()=>draw();
      root.querySelector('[data-reload]').onclick=()=>permits({refresh:true,q:search.value,vendor:firm.value,kind:kind.value,matchKind:kind.value.startsWith('~')?kind.value.slice(1):''});draw();
    }catch(e){fail(root,e,()=>permits(arg))}
  }
  return {load,permits};
})();
page('permits',{el:'pagePermits',title:'허가증 · 증명서 원문',sub:'업체와 현장별 원본 서류',icon:'doc',load:FieldDesk.permits});


