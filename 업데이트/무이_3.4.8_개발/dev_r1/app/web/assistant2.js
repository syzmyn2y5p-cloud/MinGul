// 원장 검색·집계와 PC 모델 문안 생성을 구분한다.
(() => {
  const trigger = document.querySelector('#workAssistant');
  if (!trigger) return;
  const panel = document.createElement('dialog');
  panel.id = 'assist-panel';
  panel.setAttribute('aria-labelledby','aw-heading');
  panel.className='aw-panel';
  const examples = [
    ['scale','오늘 전주원목만 몇 톤 들어왔어?'], ['factory','어제 마감 원료 재고는 얼마야?'],
    ['calendar','이번 달 회사 수금계획'], ['trend','다음 달 남동발전 수금계획'], ['contract','2026년 남동발전 낙찰 단가'],
    ['scale','전주원목 증명 잔량'], ['doc','전주원목 허가증 찾아줘'], ['flask','한국SGS 2026년 11월 발급 성적서'],
    ['contract','남동발전 계약금액'], ['calendar','이번 달 남동발전 미정산 내역 보여줘'], ['scale','허가량과 입고량 비교']
  ];
  panel.innerHTML = `
    <div class="aw-title">
      <h2 id="aw-heading"><span>${icon('message')}</span>업무 도우미</h2>
      <div class="aw-tools">
        <button class="btn sub small" data-act="new-query">${icon('plus')}새 질문</button>
        <button class="btn sub small" data-act="open-notes">${icon('files')}내 보고 메모</button>
        <button class="btn sub small" type="button" data-act="team">${icon('screen')}통합 업무실</button>
      </div>
      <button aria-label="닫기" data-act="close">${icon('x')}</button>
    </div>
    <form class="aw-query">
      <input type="search" required autocomplete="off" maxlength="200" aria-label="업무 요청"
        placeholder="예) 전주원목에서 더 발급받을 수 있는 양은?">
      <div class="aw-options">
        <button class="btn" type="submit">${icon('search')}찾기</button>
        <button class="btn sub" type="button" data-act="ai-search" title="선택한 AI로 질문을 해석합니다.">${icon('message')}AI 검색</button>
        <button class="btn sub" type="button" data-act="ai" title="선택한 AI에 집계값과 행 수만 전달합니다.">${icon('doc')}AI 요약</button>
      </div>
    </form>
    <div class="aw-routing">
      <label><span>담당 AI</span>
        <select class="aw-provider" aria-label="담당 AI와 분석 방식" title="일반 업무와 정밀 분석은 이 PC에서 실행합니다. 외부 검토는 수동으로만 진행합니다.">
          <option value="general">일반 업무 · Gemma 4 12B</option>
          <option value="analysis">정밀 분석 · Gemma 4 12B</option>
          <option value="team">외부 AI 팀 · 수동 협업</option>
        </select>
      </label>
      <span class="aw-connection" role="status" data-mode="pending">이 PC에서 연결 확인 중</span>
    </div>
    <div class="aw-crew" hidden>
      <ol class="aw-crew-flow" aria-label="외부 AI 팀 검토 순서">
        <li data-tone="lumi"><i>1</i><b>루미 팀장</b><em>GPT</em><span>분석 계획</span></li>
        <li data-tone="mui"><i>2</i><b>무이 책임</b><em>Claude</em><span>실무 검토</span></li>
        <li data-tone="muru"><i>3</i><b>무루 선임</b><em>Muse</em><span>원문 검산</span></li>
        <li data-tone="lumi"><i>4</i><b>루미 팀장</b><em>GPT</em><span>종합 보고</span></li>
      </ol>
      <div class="aw-crew-foot">
        <p><b>Gemma 4 12B</b> 로컬 보조가 이 PC에서 자료 정리를 돕습니다. 외부 AI에는 검토한 내용만 직접 복사하고 받은 답변을 붙여넣으세요.</p>
        <button class="btn sub small" type="button" data-act="team" data-team="true">팀 분석 시작</button>
      </div>
    </div>
    <details class="aw-quick" open>
      <summary>빠른 질문</summary>
      <div class="aw-examples">${examples.map(([glyph,q])=>`<button type="button">${icon(glyph)}<span>${esc(q)}</span></button>`).join('')}</div>
    </details>
    <div class="aw-direct">
      <button class="btn sub small" data-act="pellet" hidden>${icon('flask')}펠릿 성적서 비교</button>
      <button class="btn sub small" data-act="koen" hidden>${icon('trend')}남동발전 월별 인덱스</button>
      <button class="btn sub small" data-act="folders" hidden>${icon('folder')}PC 원본자료 찾기</button>
      <button class="btn sub small" data-act="ollama-start" hidden>${icon('link')}Ollama 연결 복구</button>
    </div>
    <div class="aw-trail" hidden></div>
    <div class="aw-notice" role="status" hidden></div>
    <section class="aw-summary" aria-live="polite" hidden>
      <h3 class="aw-summary-label"></h3>
      <div class="aw-summary-body"></div>
      <div class="aw-summary-note"></div>
      <div class="aw-row" hidden>
        <button class="btn sub small" data-act="team" data-formal="true">정식 업무보고서</button>
        <button class="btn sub small" data-act="summary-copy">요약 복사</button>
        <button class="btn sub small" data-act="summary-note">메모에 추가</button>
      </div>
    </section>
    <div class="aw-error" role="alert"></div>
    <div class="aw-response" aria-live="polite"></div>
    <div class="aw-editor" hidden>
      <h3>보고 메모</h3>
      <input class="aw-name" aria-label="메모 제목" maxlength="180" placeholder="제목">
      <textarea aria-label="보고 메모 본문" rows="6" maxlength="20000" placeholder="보고 내용"></textarea>
      <div class="aw-row"><button class="btn" data-act="save">메모 저장</button>
        <button class="btn sub" data-act="copy">문구 복사</button><span class="aw-status" role="status"></span></div>
    </div>
    <details class="aw-config">
      <summary><span>${icon('gear')}이 PC의 AI 설정</span></summary>
      <p>앱을 열면 이 PC의 Gemma 4 12B에 자동으로 연결합니다. AI 검색은 질문을 해석하고 원장을 조회합니다. AI 요약에는 집계 지표와 행 수만 전달합니다. 일반 업무와 정밀 분석은 12B를 사용하며 조회 조건은 같습니다. 정밀 분석에서는 요약과 통합 업무실의 분석을 더 자세히 진행합니다. 외부 AI 팀은 루미·무이·무루에게 자료를 직접 복사하는 방식입니다. 유료 API를 호출하지 않습니다.</p>
      <div class="aw-row"><button class="btn sub small" data-act="mcp-settings">업무 도구(MCP) 설정</button><button class="btn sub small" data-act="check">Ollama 상태 확인</button>
        <span class="aw-model"></span></div>
      <p class="aw-how" hidden>‘Ollama 연결 복구’를 누르면 이 PC에서 설치된 Ollama를 실행하고 모델을 다시 확인합니다.</p>
      <p class="aw-repair" role="status" hidden></p>
    </details>`;
  document.body.append(panel);
  const pick = s => panel.querySelector(s);
  const out = pick('.aw-response'), text = pick('[type=search]'), editor = pick('.aw-editor');
  const subject = pick('.aw-name'), body = pick('textarea'), error = pick('.aw-error');
  const call = data => post('/api/assistant', data);
  let follow = null, stateQuery = '', activeQuery = null, summarySeq = 0, modelCheck = null;
  const summary = pick('.aw-summary'), summaryBody = pick('.aw-summary-body');
  const notice = pick('.aw-notice'), connection = pick('.aw-connection');
  const selector=pick('.aw-provider');
  const prefKey='eco.assistantMode30';
  const localModel='gemma4:12b';
  const localNames={[localModel]:'Gemma 4 12B'};
  const localChoice=v=>v==='team'||v==='general'?v:'analysis';
  const level=()=>selector.value==='analysis'?'analysis':'general';
  function restoreModel(){
    try{selector.value=localChoice(localStorage.getItem(prefKey))}
    catch{selector.value=localChoice(selector.value)}
    syncCrew();
  }
  function syncCrew(){
    const team=selector.value==='team';
    selector.dataset.depth=localChoice(selector.value);
    pick('.aw-crew').hidden=!team;
    for(const b of panel.querySelectorAll('[data-act="team"]')){b.dataset.team=String(team);b.dataset.depth=level()}
    const search=pick('[data-act="ai-search"]'),sum=pick('[data-act="ai"]');
    search.hidden=team;sum.hidden=team;
    if(team)connection.textContent='수동 협업 · 자동 전송 없음';
    for(const b of panel.querySelectorAll('[data-act="team"][data-formal]'))b.textContent=team?'수동 인계 준비':'정식 업무보고서';
  }
  restoreModel();
  const quick=pick('.aw-quick');
  const emphasize = value => esc(value).replace(/([+\-−]?\d[\d,]*(?:\.\d+)?[ \t]*(?:건|개|톤|원|%|㎥|㎡|kg|t\b))/gi,'<strong>$1</strong>');
  const displayValue=value=>value==null || /^(?:—|–|-|\s*)$/.test(String(value).trim()) ? '미확인' : value;
  function metrics(data) {
    if (!data.total || !data.metrics?.length) return '';
    return '<dl class="aw-metrics">'+data.metrics.map(([key,value])=>{
      const tone=/제외|확인 필요|미확정|참고|보류/.test(key) ? 'warn' : /계약액|금액|잔량|수금|매출/.test(key) ? 'amount' : /수량|계근|물량|입고|출하/.test(key) ? 'weight' : 'count';
      return `<div data-tone="${tone}"><dt>${esc(key)}</dt><dd>${esc(displayValue(value))}</dd></div>`;
    }).join('')+'</dl>';
  }
  const question = () => text.value.trim();
  const shortcuts = () => {
    pick('[data-act=pellet]').hidden=typeof go!=='function';
    pick('[data-act=koen]').hidden=typeof window.openKoenIndex!=='function';
    pick('[data-act=folders]').hidden=typeof window.openPcFolders!=='function';
  };
  function shortcutFor(q) {
    const s=q.replace(/\s+/g,'');
    if(typeof go==='function'&&/펠[릿렛].*(?:검사|성적|분석|품질|발열량|성분|수분|내구성)|성적서|사후검사|성분검사|대덕분석|인터텍|intertek|한국에스지에스|에스지에스|sgs|저위발열량|고위발열량/i.test(s)
      && !/대기|폐수|환경측정|안전검사|검사신청|검사의뢰|정산단가|인보이스/.test(s))return 'pellet';
    if (/(?:수금|입금)(?:계획|예정|예상|예측)|낙찰/.test(s)&&!/인덱스|인보이스|가격연동|적용단가/.test(s))return '';
    if (typeof window.openKoenIndex==='function' && /남동발전|남동|KOEN|SP\d{1,3}|인보이스|invoice/i.test(s)
        && /인덱스|index|가격연동|인보이스|invoice|날인|기성|정산단가|품질조정|품질반영|월별단가|적용단가|실지급|청구액|청구금|월.*단가|단가.*월/i.test(s)) return 'koen';
    if (typeof window.openPcFolders==='function' &&
        /(?:내)?(?:컴퓨터|PC|피씨)(?:전체|내|의|에서|에)?(?:폴더|파일|원본)|^(?:원본자료찾기|전체폴더|폴더찾기|내컴퓨터)$/i.test(s)) return 'folders';
    return '';
  }
  // 회사 또는 월을 여러 개 지정하면 선택한 범위만 집계하고 화면에서는 전체 비교를 연다.
  function pelletScope(q){
    const s=q.replace(/\s+/g,'');
    const matches=pairs=>pairs.filter(([pat])=>pat.test(s)).map(([,name])=>name);
    const companies=matches([[/남동(?:발전)?|KOEN/i,'한국남동발전'],[/SGC|에스지씨/i,'SGC에너지'],[/한화(?:에너지)?/,'한화에너지'],[/남부(?:발전)?|KOSPO/i,'한국남부발전'],[/CGN|씨지[앤엔]|대산전력/i,'CGN대산전력'],[/서부(?:발전)?|KOWEPO/i,'한국서부발전'],[/중부(?:발전)?|KOMIPO/i,'한국중부발전'],[/OCISE|오씨아이/i,'OCI SE'],[/GSEPS/i,'GS EPS']]);
    const labs=matches([[/대덕/,'대덕분석기술연구원'],[/인터텍|intertek/i,'인터텍'],[/sgs|에스지에스/i,'한국SGS']]);
    const kinds=matches([[/사후검사/,'사후검사'],[/성분검사/,'성분검사'],[/규격검사/,'규격검사'],[/사전검사/,'사전검사']]);
    const years=[...new Set(Array.from(s.matchAll(/(20\d\d)(?=년|[./-])/g),m=>m[1]))];
    const months=[...new Set(Array.from(s.matchAll(/(?:20\d\d[./-]|(?<!\d)(?=\d{1,2}월))(1[0-2]|0?[1-9])(?!\d)/g),m=>m[1].padStart(2,'0')))];
    const between=s.match(/(?<!\d)(1[0-2]|0?[1-9])월?(?:~|∼|-|부터)(1[0-2]|0?[1-9])월/);
    if(between&&Number(between[2])>=Number(between[1]))for(let i=Number(between[1]);i<=Number(between[2]);i++){
      const m=String(i).padStart(2,'0');if(!months.includes(m))months.push(m);
    }
    const issued=/발행|발급|나온|접수|받은|수신/.test(s);
    const selectedMonth=r=>issued?r.date?.slice(0,7):r.month;
    const now=new Date();
    const localYm=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Seoul',year:'numeric',month:'2-digit'}).format(now).slice(0,7);
    let since='';
    if(!months.length&&/지난달|저번달|이번달/.test(s)){
      const prev=/지난달|저번달/.test(s);
      const idx=Number(localYm.slice(0,4))*12+Number(localYm.slice(5,7))-1-(prev?1:0);
      const yy=String(Math.floor(idx/12)),mm=String(idx%12+1).padStart(2,'0');
      if(/부터|이후/.test(s)){since=yy+'-'+mm}
      else {if(!years.length)years.push(yy);months.push(mm)}
    }
    const one=a=>a.length===1?a[0]:'';
    const has=(a,k)=>!a.length||a.includes(k);
    const keys=matches([[/저위발열량|순발열량/,'저위발열량'],[/고위발열량|총발열량/,'고위발열량'],[/수분|함수율/,'수분'],[/회분/,'회분'],[/내구/,'내구성'],[/미세분/,'미세분'],[/밀도/,'겉보기밀도'],[/염소/,'염소'],[/질소/,'질소'],[/황(?:함량|성분|농도|$)/,'황'],[/길이/,'길이'],[/지름|직경/,'지름']]);
    if(!keys.length&&/발열량/.test(s))keys.push('저위발열량','고위발열량');
    const opts={by:issued?"issued":"base",year:one(years),month:one(months),company:one(companies),lab:one(labs),kind:one(kinds)};
    const title=[issued?'발급월':'검사 기준월',since?since+'부터':'',years.map(y=>y+'년').join('·')||(since?'':'전체 연도'),months.sort().map(m=>Number(m)+'월').join('·'),companies.join('·')||'전체 회사',labs.join('·'),kinds.join('·')].filter(Boolean).join(' / ');
    return {opts,keys,title,wide:!!since||[companies,labs,kinds,years,months].some(a=>a.length>1),
      match:r=>has(companies,r.company)&&has(labs,r.lab)&&has(kinds,r.kind)&&(!since||selectedMonth(r)>=since&&selectedMonth(r)<=localYm)&&has(years,selectedMonth(r)?.slice(0,4))&&has(months,selectedMonth(r)?.slice(-2))};
  }
  function pelletText(scope,data){
    if(!Array.isArray(data.rows))throw Error('성적서를 불러오지 못했습니다.');
    const all=data.rows.filter(scope.match),held=all.filter(r=>r.status!=='확인').length;
    const rows=all.filter(r=>r.status==='확인').sort((a,b)=>(b.month||'').localeCompare(a.month||'')||a.company.localeCompare(b.company));
    const count=new Set(rows.map(r=>JSON.stringify([r.lab,r.no||r.id||r.filename]))).size;
    const head=['펠릿 성적서 · '+scope.title,'확인된 성적서 '+count+'건'+(held?' · 판독 보류 등 '+held+'행':'')];
    if(rows.length&&rows.every(r=>r.lab==='한국SGS'&&r.sampleGroup)){
      const n=new Set(rows.map(r=>r.sampleGroup)).size;
      head.push('한국SGS 시험 의뢰 '+n+'건 · 동일 시료의 보완 성적서는 별도 발급 문서입니다.');
    }
    if(data.scanning)head.push('원본 확인 중입니다. 완료 후 다시 검색하세요.');
    if(!rows.length)return head.concat(['현재 조건에 해당하는 확인 자료가 없습니다.']).join('\n');
    const keys=scope.keys.length?scope.keys:['저위발열량','수분','회분','내구성'];
    const fmt=n=>Number.isFinite(n)?n.toLocaleString('ko-KR',{minimumFractionDigits:2,maximumFractionDigits:10}):String(n);
    const details=[];
    for(const r of rows){
      const values=r.values||{},show=keys.filter(k=>values[k]!=null&&values[k]!=='');
      if(!show.length&&scope.keys.length)continue;
      if(!show.length)show.push(...Object.keys(values).filter(k=>values[k]!=null&&values[k]!=='').slice(0,3));
      const label=[r.month||'월 미확인',r.basis,r.date&&'발급 '+r.date,r.company,r.lab,r.no||r.filename,r.contract?.match(/SP[0-9-]+/)?.[0],r.sample].filter(Boolean).join(' · ');
      details.push(label+' · '+(show.map(k=>{
        const base=r.bases?.[k],unit=r.units?.[k];
        if(!scope.opts.metric&&Number.isFinite(values[k])&&!r.omitAvg?.includes(k))scope.opts.metric=JSON.stringify([k,unit||'',base||'']);
        return k+' '+fmt(values[k])+(unit?' '+unit:'')+(base?' ('+base+')':'')+(r.omitAvg?.includes(k)?' [평균 제외]':'');
      }).join(' · ')||'원문에서 측정값 확인'));
    }
    if(!details.length)return head.concat(['요청한 측정항목을 확인할 수 없습니다.']).join('\n');
    const n=8;
    scope.ready=!data.scanning;
    if(details.length>n)head.push('[일부만 표시] 측정 내역 '+details.length+'행 중 최근 '+n+'행만 표시합니다.');
    if(scope.wide)head.push('전체 비교 화면에서 회사와 월을 나란히 볼 수 있습니다.');
    return [...head,...details.slice(0,n)].join('\n');
  }
  function indexOptions(q) {
    const options={};
    const contracts=Array.from(q.matchAll(/\bSP\s*0?(\d{1,2})(-\d+)?(?![\d-])/gi));
    const months=Array.from(q.matchAll(/(20\d{2})\s*(?:년|[./-])\s*(1[0-2]|0?[1-9])(?:\s*월|(?!\d))/g));
    if (contracts.length===1) options.contract='SP'+contracts[0][1].padStart(2,'0')+(contracts[0][2]||'');
    if (months.length===1 && !/(?:부터|까지|~|∼|상반기|하반기)/.test(q)) {
      options.month=months[0][1]+'-'+months[0][2].padStart(2,'0');
    }
    if(!months.length && !/(?:부터|까지|~|∼|상반기|하반기|20\d\d)/.test(q)){
      const m=Array.from(q.matchAll(/(?:^|[^\d])(1[0-2]|0?[1-9])\s*월/g));
      if(m.length===1)options.month=new Date().getFullYear()+'-'+m[0][1].padStart(2,'0');
    }
    return options;
  }
  async function priceSummary(q){
    const result=await call({text:q});
    if(result?.target!=='koen'||!result.priceText)throw Error('인보이스 목록 확인 필요');
    return result.priceText;
  }
  function showSummary(title='',value='',noteText='',ready=false) {
    pick('.aw-summary [data-formal]').hidden=state?.page==='mcp332';
    summary.hidden = !title;
    summary.dataset.ready=String(ready);
    pick('.aw-summary-label').textContent = title;
    summaryBody.innerHTML = emphasize(value);
    pick('.aw-summary-note').textContent = noteText;
    pick('.aw-summary .aw-row').hidden = !ready;
  }
  function resetSummary() {
    summarySeq++;
    showSummary();
    pick('[data-act=ai]').disabled = false;
  }
  text.addEventListener('input', () => {
    resetSummary();
    if (state && stateQuery!==question()) {
      // 새 질문을 입력하면 직전 집계나 내려받기 버튼이 따라가지 않게 한다. 작성 중 메모는 유지한다.
      state = null;
      stateQuery = '';
      out.dataset.page = '';
      notice.hidden = true;
      notice.textContent = '';
      out.replaceChildren();
    }
    if (activeQuery) {
      generation++;
      activeQuery=null;
      pick('form button').disabled=false;
      pick('[data-act=ai-search]').disabled=false;
      out.replaceChildren();
    }
  });
  let note = {}, dirty = false, state = null, generation = 0;
  const btn = (id, name) => `<button type="button" class="btn sub small" data-act="${id}">${esc(name)}</button>`;
  const row = html => `<div class="aw-row">${html}</div>`;
  const move = (page,arg) => { panel.close(); go(page,arg); };
  const clear = () => {
    generation++;
    state = null;
    activeQuery = null;
    stateQuery = '';
    resetSummary();
    out.dataset.page='';
    notice.hidden = true;
    notice.textContent = '';
    note = {};
    editor.hidden = true;
    dirty = false;
    subject.value = body.value = error.textContent = pick('.aw-status').textContent = '';
    out.replaceChildren();
  };
  const consent = () => !dirty || window.confirm('저장하지 않은 보고 메모를 닫을까요?');
  function edit(title, contents, saved = {}) {
    note = saved;
    dirty = false;
    subject.value = title;
    body.value = contents;
    pick('.aw-status').textContent = saved.updated ? saved.updated.replace('T',' ') + ' 저장' : '';
    quick.open=false;
    editor.hidden = false;
  }
  editor.addEventListener('input', () => { dirty = true; pick('.aw-status').textContent = '수정 중'; });
  const begin = () => {
    if (!consent()) return;
    clear();
    quick.open=false;
    out.textContent = '조회 중…';
    return generation;
  };
  async function run(useAI=false) {
    const q=question();
    if (q.length>200){error.textContent='질문을 200자 이내로 줄여 주세요.';text.focus();return;}
    if (!q) { error.textContent='검색할 내용을 입력하세요.'; text.focus(); return; }
    if (activeQuery?.q===q && activeQuery.useAI===useAI) return activeQuery.promise;
    const serial = begin();
    if (!serial) return;
    const current = {q,useAI};
    activeQuery=current;
    current.promise=lookup(q,useAI,serial);
    try { return await current.promise; }
    finally { if (activeQuery===current) activeQuery=null; }
  }
  // 출고·청구와 정산 확정은 구분한다. 모호한 조건은 전체 회사로 확장하지 않는다.
  function settlementScope(q){
    const s=q.toLowerCase().replace(/\s+|\(주\)|주식회사|㈜|[?!.,。]/g,'');
    if(!/미정산|정산(?:안된|누락|미완료)|미청구/.test(s))return null;
    const fail={reason:'거래처 한 곳과 납품 연월을 지정해 주세요. 추가 조건은 계약 원장에서 확인하세요.'};
    const match=s.match(/이번달|지난달|저번달|20\d\d(?:년|-)(?:1[0-2]|0?[1-9])월?/g);
    if(match?.length!==1)return fail;
    const when=match[0];
    let month;
    if(when.endsWith('달')){
      const local=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Seoul',year:'numeric',month:'2-digit'}).format(new Date());
      const n=Number(local.slice(0,4))*12+Number(local.slice(5,7))-1-(when==='이번달'?0:1);
      month=Math.floor(n/12)+'-'+String(n%12+1).padStart(2,'0');
    }else month=when.slice(0,4)+'-'+when.slice(5).replace('월','').padStart(2,'0');
    const raw=s.replace(when,'').replace(/(?:의)?(?:납품)?(?:미정산|정산(?:안된|누락|미완료)|미청구)(?:내역|건|목록|현황|자료|물량|내역을|금액)?(?:만|을|를)?(?:보여줘|알려줘|조회해줘|조회|확인해줘|정리해줘|찾아줘|보여주세요)?$/,'');
    const names=[
      ['남동발전',/^(?:한국)?남동발전$|^koen$/],['남부발전',/^(?:한국)?남부발전$|^kospo$/],
      ['서부발전',/^(?:한국)?서부발전$|^kowepo$/],['한화에너지',/^한화에너지$/],
      ['에너지',/^(?:sgc|에스지씨)에너지$/],['대산전력',/^(?:cgn|씨지앤|씨지엔|시지앤)대산전력$/]
    ];
    const pair=names.find(([,re])=>re.test(raw));
    if(!pair)return fail;
    return {month,customer:raw,term:pair[0],matches:v=>pair[1].test(String(v).toLowerCase().replace(/\s+|\(주\)|주식회사|㈜/g,''))};
  }
  async function settlementFacts(scope,valid){
    if(scope.reason)return '미확정 · '+scope.reason;
    const head=scope.customer+' · '+scope.month+' · 정산 여부 미확정';
    const list=await oget('contracts',{q:scope.term});
    if(!valid())return '';
    if(list?.ledger?.demo!==false || !Array.isArray(list.items))return head+'\n실제 계약 원장을 선택하고 다시 조회하세요.';
    const items=list.items.filter(c=>scope.matches(c.customer));
    if(!items.length)return head+'\n거래처가 일치하는 실제 계약을 찾지 못했습니다. 미정산 0건으로 볼 수 없습니다.';
    if(items.length>40)return head+'\n대상 계약이 40건을 넘습니다. 계약 원장에서 계약별 내역을 확인하세요.';
    const lines=[];
    const fmt=g=>(g/1e6).toLocaleString('ko-KR',{minimumFractionDigits:2,maximumFractionDigits:2})+' t';
    for(const c of items){
      if(!valid())return '';
      const d=await oget('contract',{id:c.id});
      if(d.ledger?.demo!==false || d.ledger.name!==list.ledger.name || d.contract?.id!==c.id || !scope.matches(d.contract.customer))
        return head+'\n조회 중 원장이 바뀌었습니다. 다시 조회하세요.';
      const a=d.monthly.find(r=>r.month===scope.month);
      const bills=d.billing.filter(b=>!b.voidedAt&&b.month===scope.month);
      if(!a?.arrivedCount&&!bills.length&&!a?.count)continue;
      const arrival=a?.arrivedCount && Number.isSafeInteger(a.arrivedG)?fmt(a.arrivedG):'미확인';
      const ids=bills.map(b=>'#'+b.id).join(', ');
      lines.push([c.code||('계약 #'+c.id),'도착 계량 '+arrival,ids?'청구 '+ids:'청구 기록 미확인'].join(' · '));
    }
    return [head,lines.length?'계약 원장 · 도착 월과 청구 대상 월 기준':'이 달에 연결할 원장 내역이 없습니다. 미정산 0건으로 볼 수 없습니다.',
      ...lines,'청구 기록과 입금만으로 정산 여부를 확정할 수 없습니다. 납품 내역과 최종 날인 정산서를 대조하세요.'].join('\n');
  }
  async function lookup(q,useAI,serial) {
    const valid=()=>generation===serial && q===question();
    const settlement=settlementScope(q);
    if(settlement){
      pick('.aw-trail').hidden=true;follow=null;
      let report;
      try{report=await settlementFacts(settlement,valid);}
      catch{report='정산 여부 미확정 · 계약 원장 조회에 실패했습니다. 원장 연결을 확인하세요.';}
      if(!valid())return;
      out.innerHTML='<div class="aw-answer">'+emphasize(report)+'</div>'+row(btn('nav','계약·기성·수금 원장 열기'));
      state={page:'contract',target:'settlement',report,q,title:'정산 확인',expires:Date.now()+30000};
      stateQuery=q;
      return state;
    }
    const target=shortcutFor(q);
    if (target==='pellet'){
      const scope=pelletScope(q);
      pick('.aw-trail').hidden=true;follow=null;
      out.textContent='펠릿 성적서 확인 중…';
      let report='';
      try{
        let info=await api('/api/pellet29');
        for(let attempt=0;info.scanning&&attempt<55;attempt++){
          if(!valid())return;
          await new Promise(done=>setTimeout(done,1400));
          if(!valid())return;
          info=await api('/api/pellet29');
        }
        report=info.scanning?'성적서 원본을 계속 확인하고 있습니다. 잠시 뒤 다시 조회해 주세요.':pelletText(scope,info);
      }
      catch(e){report=e.message||'성적서 원본을 확인해 주세요.'}
      if(!valid())return;
      out.innerHTML='<div class="aw-answer">'+emphasize(report)+'</div>'+row(btn('open-pellet',scope.wide?'펠릿 성적서 전체 비교':'펠릿 성적서 비교'));
      state={page:'shortcut',target,q,pellet:scope.opts,ready:!!scope.ready,report,title:'펠릿 성적서',expires:Date.now()+60000};
      stateQuery=q;return state;
    }
    if (target) {
      pick('.aw-trail').hidden=true;
      follow=null;
      const caption=target==='koen' ? '남동발전 월별 인덱스 열기' : 'PC 원본자료 찾기';
      const hint=target==='koen' ? '계약별 적용 월과 인덱스 단가를 월별 표에서 확인하세요.' : '검색할 폴더를 선택하고 원본을 찾으세요.';
      out.innerHTML='<p>'+hint+'</p>'+row(btn('open-'+target,caption));
      let priceText='';
      if(target==='koen' && typeof api==='function'){
        try{priceText=await priceSummary(q)}
        catch(e){priceText='월별 단가를 읽지 못했습니다. 원본 연결을 확인하세요.'}
        if(!valid())return;
        out.innerHTML='<div class="aw-answer">'+emphasize(priceText)+'</div>'+row(btn('open-koen',caption));
      }
      state={page:'shortcut',target,q,priceText,title:target==='koen'?'남동발전 인보이스':'내 PC 자료',expires:Date.now()+60000};
      stateQuery=q;
      return state;
    }
    const model=useAI ? localModel : '';
    if(model)out.textContent='이 PC의 AI로 검색 중…';
    if (!valid()) return;
    let fallback='';
    let data;
    try { data = await call({text:q,context:follow,model:model || undefined,depth:level()}); }
    catch (e) {
      if (!model || !valid()) throw e;
      fallback='AI 검색을 완료하지 못해 일반 검색 결과를 표시합니다.';
      data = await call({text:q,context:follow});
    }
    if (!valid()) return;
    state = data;
    if (data.summaryTtl) data.expires=Date.now()+Math.max(0,data.summaryTtl-5)*1000;
    out.dataset.page=data.page;
    stateQuery = q;
    if(data.respondedModel) recordAnswer(data.respondedModel,model);
    notice.textContent=[fallback,data.aiNotice].filter(Boolean).join(' ');
    notice.hidden=!notice.textContent;
    const title = `<h3>${esc(data.title)}</h3>`;
    follow=data.context||null;
    pick('.aw-trail').hidden=!follow?.q || follow.q===q;
    pick('.aw-trail').textContent=follow?.q ? '이어서 질문 · '+follow.q : '';
    if (data.page==='mcp332') return mcpAnswer(data,q);
    if (data.field) {
      const docs=data.page==='permits', approval=data.arg?.scope==='approval';
      const file=docs?'/api/permits/download':'/api/balance/source';
      const lines=(data.hits||[]).map(h=>'<div class="aw-item"><div><b>'+esc(h.label)+'</b><small>'+esc(h.detail)+'</small></div>'+
        (h.download?'<a class="btn sub small" href="'+file+'?id='+encodeURIComponent(h.id)+'">'+(docs?'원문 받기':'근거 받기')+'</a>':'')+'</div>').join('');
      const excel=(!docs && data.count)?'<a class="btn sub small" href="/api/balance.xlsx?'+esc(String(new URLSearchParams(data.arg)))+'">'+(approval?'허가 원장 엑셀':'엑셀 받기')+'</a>':'';
      out.innerHTML=title+'<div class="aw-answer">'+emphasize(data.message)+'</div>'+lines+
        '<div class="aw-actions">'+btn('nav',docs?'원문 목록 열기':approval?'허가 원장 열기':'전체 내역 열기')+excel+
        (docs?'':btn('related-doc','관련 허가증'))+(docs||approval||data.arg?.tab==='issued'?btn('related-remain','허가 잔량'):btn('related-issued','발급 내역'))+
        (data.count?btn('make-note','보고 문구'):'')+'</div><p class="aw-cite">'+esc(data.cite)+'</p>';
    } else if (data.page === 'contracts2') {
      const sources = data.sourceCount == null ? '' : ` · 보관 원본 ${data.sourceCount}개`;
      out.innerHTML = title + (data.amountInfo?'<div class="aw-answer">'+emphasize(data.amountInfo)+'</div>':'') + `<p>${esc(data.params.q || '전체 거래처')} · 계약 ${data.count}건${sources}</p>`
        + data.names.map(n=>`<div class="aw-name-line">${esc(n)}</div>`).join('')
        + row(btn('nav', data.sourceCount ? '계약과 보관 원본 보기' : '계약별 서류 보기') + (data.count ? btn('xlsx','엑셀 받기')+btn('pdf','PDF 받기') : ''));
    } else if (data.page === 'stats') {
      const params = new URLSearchParams({year:data.arg.year});
      out.innerHTML = title + row(btn('nav','통계 보기') +
        `<a class="btn sub small" href="/api/stats.xlsx?${params}">엑셀 받기</a>`);
    } else if (data.page === 'reports') {
      const facts=metrics(data);
      const summaryText=data.summary || '';
      const warnings=/미확정|조건부|확인 필요|확정 전|미기재|제외|초과|보류|미결|누락|미확인/.test(summaryText);
      const description=!facts || warnings ? `<p class="aw-report-text">${emphasize(summaryText)}</p>` :
        `<details class="aw-report-details"><summary>집계 설명</summary><p>${emphasize(summaryText)}</p></details>`;
      out.innerHTML=title+(data.amountInfo?'<div class="aw-answer">'+emphasize(data.amountInfo)+'</div>':'')+
        (facts && data.criteria?`<p class="aw-criteria">${esc(data.criteria)}</p>`:'')+
        facts+description+row(btn('nav','상세 보기')+
        (data.total ? btn('xlsx','엑셀 받기')+btn('pdf','PDF 받기')+btn('make-note','보고 문구') : ''));
    } else {
      out.innerHTML = title + (data.sites || []).map((s,i)=>row(btn('site-'+i,[s.company, s.site, s.batch].filter(Boolean).join(' · ')))).join('')
        + row(btn('nav',data.page==='forms'?'새 신청서 열기':'편집 화면 열기'));
    }
    return data;
  }
  function mcpAnswer(data,q){
    if(data?.page!=='mcp332'||!window.Mcp332)throw Error('업무 도구 응답을 확인할 수 없습니다.');
    state=data;stateQuery=q;follow=null;data.expires=Date.now()+30000;
    pick('.aw-trail').hidden=true;
    out.dataset.page='mcp332';
    Mcp332.answer(out,data,async payload=>{
      if(state!==data||question()!==q||!panel.open||!consent())return;
      const memo=[subject.value,body.value],serial=++generation;
      const response=await post('/api/mcp332',payload);
      if(serial!==generation||state!==data||question()!==q||!panel.open)return;
      if((memo[0]!==subject.value||memo[1]!==body.value)&&!consent())return;
      clear();
      notice.textContent='다시 선택한 조건으로 직접 조회했습니다. 아래 업체와 기준일을 확인하세요.';
      notice.hidden=false;
      return mcpAnswer(response,q);
    });
    return state;
  }
  function mcpSummary(data){
    if(!data?.report)return;
    const basis={eco_receipts:'계근대 내보내기 자료',eco_stock:'계근대 내보내기 자료',eco_cash_plan:'수금계획 원장 · 실제 입금과 구분',eco_awards:'등록된 낙찰자료',eco_permit_balance:'허가·발급 원장'}[data.tool]||'조회 조건 확인';
    showSummary(data.title,data.report,'통합관리 · '+basis,true);
    summary.scrollIntoView({block:'nearest'});
  }
  async function summarize() {
    const q=question();
    if (!q) {
      showSummary('요약할 질문을 입력하세요.','허가 잔량, 발급량, 계약금액 등 조회할 내용을 적어 주세요.');
      text.focus();return;
    }
    let data = state;
    if (activeQuery || !data || stateQuery!==q || (data.expires && Date.now()>=data.expires)) {
      data=activeQuery?.q===q ? await activeQuery.promise : await run();
    }
    if (!data || data!==state || stateQuery!==question() || !panel.open) return;
    if(data.page==='mcp332')return mcpSummary(data);
    if (data.target==='settlement'){
      showSummary('정산 확인',data.report,'원장 조회 · 모델 미사용 · 정산 여부 미확정');
      out.querySelector('.aw-answer')?.remove();
      return;
    }
    if (data.page==='shortcut'){
      if(data.target==='pellet'){
        showSummary('펠릿 성적서 조회',data.report,'검사 기준과 단위를 분리한 성적서별 기재값입니다.',data.ready);
        out.querySelector('.aw-answer')?.remove();
      }
      else if(data.priceText)showSummary('인보이스 집계 요약',data.priceText,'원본 수치로 집계하며 실제 입금액과 구분합니다.',true);
      else showSummary('조회 범위 선택','원본이나 폴더를 지정한 뒤 통합 업무실에서 요약하세요.');
      return;
    }
    if (typeof data.summaryKey!=='string' || !data.summaryKey.trim()) {
      showSummary('요약할 집계가 없습니다.',data.total===0 || data.count===0 ?
        '조회 결과가 없습니다. 업체명이나 기간을 확인해 주세요.' : '수량이나 금액이 있는 조회 결과를 선택해 주세요.');
      return;
    }
    const token=++summarySeq, serial=generation;
    const valid=()=>token===summarySeq && generation===serial && panel.open && q===question() && data===state;
    showSummary('요약 중…','조회한 수치와 건수를 정리하고 있습니다.');
    try {
      const model=localModel;
      const result=await call({op:'summarize',key:data.summaryKey,model,depth:level()});
      if (!valid()) return;
      const local=result.mode==='local' && Object.hasOwn(localNames,result.model);
      if(local)recordAnswer(result.model,model);
      if (!result.text?.trim()) { showSummary('요약할 집계가 없습니다.'); return; }
      showSummary(local?'AI 요약':'집계 요약',result.text,result.notice || '조회한 원장으로 정리했습니다.',true);
    } catch(e) {
      if (valid()) showSummary('요약을 불러오지 못했습니다.',e.message || '다시 조회해 주세요.');
    }
  }
  const actionOwner = new WeakMap();
  const guard = async (button, fn) => {
    if (button?.disabled) return;
    error.textContent = '';
    const owner={};
    if (button) { actionOwner.set(button,owner); button.disabled=true; }
    let serial = generation;
    try {
      const pending=fn();
      serial=generation;
      if (button) button.disabled=true;
      await pending;
    }
    catch (e) {
      if (serial!==generation) return;
      if (['조회 중…','이 PC의 AI로 검색 중…'].includes(out.textContent)) out.replaceChildren();
      if (panel.open) error.textContent = e.message;
    } finally {
      if (button && actionOwner.get(button)===owner) {
        actionOwner.delete(button);
        button.disabled=false;
      }
    }
  };
  // 설치 목록과 실제 응답을 구분한다. 다른 모델이 응답한 기록을 선택한 모델에 붙이지 않는다.
  let lastStatus=null, answered='', answerTime=0, nextCheck;
  function recordAnswer(actual,wanted){
    if(wanted!==localModel||!Object.hasOwn(localNames,actual))return;
    answered=actual;
    answerTime=Date.now();
    if(lastStatus?.models?.includes(actual))paintLink(lastStatus);
    else checkModel(false,true);
  }
  function paintLink(status){
    const wanted=localModel;
    const installed=Array.isArray(status.models)?Object.keys(localNames).filter(m=>status.models.includes(m)):[];
    const actual=installed.includes(wanted)?wanted:null;
    const busy=status.state==='pending',available=!!actual && status.ok!==false;
    if(!available||!installed.includes(answered))answered='';
    const replied=available&&(status.responded===true&&status.model===actual || answered===actual&&Date.now()-answerTime<60000);
    selector.dataset.depth=localChoice(selector.value);
    const detail=!available ? (busy?'Ollama 자동 연결 중':'AI 응답 대기 · 원장 조회 가능') :
      replied?'이 PC · 응답 확인':busy?'이 PC · 연결 확인 중':'연결됨 · 요청 시 실행';
    connection.dataset.mode=!available ? (busy?'pending':'off') : replied?'on':'ready';
    connection.textContent=selector.value==='team'?'수동 협업 · 자동 전송 없음':detail;
    pick('.aw-model').textContent=installed.length?'설치 모델  '+installed.map(m=>localNames[m]).join(' · ')+' · 응답 후 30초 대기':status.message||'설치된 모델을 아직 확인하지 못했습니다.';
    pick('.aw-how').hidden=available||busy;
    pick('[data-act=ollama-start]').hidden=available||busy;
  }
  async function checkModel(repair=false,quiet=false) {
    if (modelCheck) {
      if (!repair) return modelCheck;
      await modelCheck;
      if (!panel.open) return;
    }
    const message=pick('.aw-repair');
    if(!quiet){
      message.hidden=true;
      connection.dataset.mode='pending';
      connection.textContent=repair?'Ollama 실행 및 연결 중…':'이 PC에서 연결 확인 중';
    }
    if(repair)pick('.aw-config').open=true;
    const wanted=localModel;
    modelCheck=post(repair?'/api/ollama-start':'/api/local-models',{model:wanted})
      .catch(e=>({ok:false,models:[],message:e.message || '연결을 확인할 수 없습니다.'}))
      .then(status=>{
        if(!panel.open)return;
        lastStatus=status;
        paintLink(status);
        if(repair&&wanted===localModel){
          message.textContent=status.message || connection.textContent;
          message.hidden=false;
        }
      }).finally(()=>{modelCheck=null;});
    return modelCheck;
  }
  function chooseAI(){
    syncCrew();
    if(!summary.hidden && pick('.aw-summary .aw-row').hidden)resetSummary();
    if(activeQuery?.useAI){
      generation++; activeQuery=null; out.replaceChildren();
      pick('[data-act=ai-search]').disabled=false;
    }
    pick('.aw-repair').hidden=true;
    if(lastStatus)paintLink(lastStatus);
    if(panel.open)checkModel(false,true);
  }
  selector.addEventListener('change',()=>{
    try{localStorage.setItem(prefKey,localChoice(selector.value))}catch{}
    chooseAI();
    window.dispatchEvent(new StorageEvent('storage',{key:prefKey,newValue:selector.value}));
  });
  window.addEventListener('storage',ev=>{
    if(ev.key!==prefKey||localChoice(ev.newValue)===selector.value)return;
    selector.value=localChoice(ev.newValue);
    chooseAI();
  });
  async function refreshLink(){
    clearTimeout(nextCheck);
    if(!panel.open)return;
    if(!document.hidden&&!modelCheck){
      try{await checkModel(false,true)}catch{}
    }
    if(panel.open)nextCheck=setTimeout(refreshLink,['off','pending'].includes(connection.dataset.mode)?3000:15000);
  }
  async function downloadContract(action) {
    const params = new URLSearchParams({...state.params,format:action==='package'?'zip':action});
    const res = await fetch('/api/contract-export?'+params,{headers:{'X-Mui':'1'}});
    if (res.status===401) showLock();
    if (!res.ok) throw Error((await res.json().catch(()=>({}))).error || '계약 서류를 다시 조회하세요.');
    const name = res.headers.get('Content-Disposition')?.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
    if (!name) throw Error('다운로드할 서류가 없습니다.');
    const link = document.createElement('a');
    link.href = URL.createObjectURL(await res.blob());
    link.download = decodeURIComponent(name);
    panel.appendChild(link); link.click(); link.remove();
    setTimeout(()=>URL.revokeObjectURL(link.href),30000);
  }
  async function act(action, button) {
    if(action==='new-query'){
      if(!consent())return;
      clear();follow=null;text.value='';quick.open=true;pick('.aw-trail').hidden=true;text.focus();return;
    }
    if(action==='ai-search') return run(true);
    if(action==='ai') return summarize();
    if(action==='mcp-settings'&&consent())return move('settings','ai');
    if(action==='mcp-intake'&&consent())return move('intake');
    if(action==='mcp-cash'&&consent())return move('cashplan',{month:state?.args?.month});
    if(action==='mcp-bids'&&consent())return move('awards332',state?.args);
    if(action==='mcp-alloc'&&consent())return move('alloc',{tab:'permits',company:state?.args?.company,refresh:true});
    if(['mcp-copy','mcp-note','summary-copy','summary-note'].includes(action)) {
      const mcp=action.startsWith('mcp-');
      if (mcp ? state?.page!=='mcp332'||!state.report :
          summary.hidden || !summaryBody.textContent || pick('.aw-summary .aw-row').hidden) return;
      const value=mcp?state.report:summaryBody.textContent;
      if (action.endsWith('-copy')) {
        await navigator.clipboard.writeText(value);
        return toast('요약을 복사했습니다.');
      }
      if (editor.hidden) edit(state.title,'');
      if (!body.value.endsWith(value)) {
        const next=body.value ? body.value+'\n\n'+value : value;
        if (next.length>20000) throw Error('메모가 20,000자를 넘습니다. 요약 복사를 사용하세요.');
        body.value=next;
        dirty=true;
        pick('.aw-status').textContent='수정 중';
      }
      return body.focus();
    }
    if(action==='make-note' && consent()){
      const contents=state.page==='reports' ? [state.criteria,...(state.metrics || []).map(([a,b])=>a+'  '+displayValue(b)),
        ...(state.summaryNotes || []).filter(line=>!line.endsWith(' 미확인'))] : [state.message,state.cite];
      edit(state.title,contents.join('\n'));return body.focus();
    }
    if(action.startsWith('related-')){
      text.value=({'related-doc':'허가증 찾아줘','related-remain':'허가 잔량','related-issued':'증명 발급량'})[action];
      return run();
    }
    const serial = generation;
    if (action==='close') return panel.close();
    if (action==='check') return checkModel();
    if (action==='ollama-start') return checkModel(true);
    if(action==='pellet'||action==='open-pellet'){
      if(!consent())return;
      return move('pellet29',action==='open-pellet'?state?.pellet:undefined);
    }
    if (['koen','folders','open-koen','open-folders'].includes(action)) {
      const index=action.endsWith('koen');
      const open=index ? window.openKoenIndex : window.openPcFolders;
      if (typeof open!=='function') throw Error('화면을 새로 열고 다시 시도하세요.');
      if (!consent()) return;
      const q=action.startsWith('open-') ? state.q : question();
      panel.close();
      return index ? open(indexOptions(q)) : open();
    }
    if (action==='nav' && !consent()) return;
    if (action==='nav') return move(state.page, state.arg || state.params || state.job);
    if (action.startsWith('site-') && consent()) return move('forms', {siteKey:state.sites[Number(action.slice(5))].key});
    if (['xlsx','pdf','package'].includes(action)) {
      if (state.page==='contracts2') return downloadContract(action);
      return Reports.download(state.job, action, button);
    }
    if (action==='copy') {
      await navigator.clipboard.writeText(subject.value+'\n'+body.value);
      return toast('보고 문구를 복사했습니다.');
    }
    if (action==='save') {
      const title = subject.value, contents = body.value;
      const saved = await call({op:'save',id:note.id,revision:note.revision,title,body:contents});
      if (generation!==serial) return;
      note=saved;
      if (subject.value===title && contents===body.value) edit(saved.title,saved.body,saved);
      return;
    }
    if (action==='open-notes') {
      const stamp = begin();
      if (!stamp) return;
      pick('.aw-trail').hidden=true;
      const data = await call({op:'list'});
      if (stamp!==generation) return;
      out.innerHTML = '<h3>내 보고 메모</h3>'+row(btn('create','새 메모')) + data.items.map(s=>row(btn('read-'+s.id,s.title)+`<time>${esc(s.updated.slice(0,10))}</time>`)).join('');
      return;
    }
    if (action==='create' && consent()) { clear(); edit('',''); return subject.focus(); }
    if (action.startsWith('read-') && consent()) {
      const saved = await call({op:'open',id:action.slice(5)});
      if (generation!==serial) return;
      clear(); edit(saved.title,saved.body,saved);
    }
  }
  window.ask33 = q => {
    if (!document.querySelector('#lock')?.classList.contains('hidden'))return false;
    const input=typeof q==='string'?q.trim():'';
    if(input && !consent())return false;
    if(input){
      clear();follow=null;pick('.aw-trail').hidden=true;
      text.value=input;
      if(input.length>200)error.textContent='질문을 200자 이내로 줄여 주세요. 조건을 임의로 자르지 않습니다.';
    }
    if(!panel.open){
      restoreModel();shortcuts();pick('.aw-config').open=false;panel.showModal();refreshLink();
    }
    text.focus();text.select();
    return true;
  };
  trigger.onclick = () => window.ask33();
  panel.addEventListener('close',()=>{
    clearTimeout(nextCheck);
    if (activeQuery) { generation++; activeQuery=null; out.replaceChildren(); }
    if (!summary.hidden && pick('.aw-summary .aw-row').hidden) resetSummary();
  });
  document.addEventListener('keydown',event=>{
    if ((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='k'&&!event.altKey&&!event.shiftKey&&STARTED&&!$('.modalbg')&&$('#lock')?.classList.contains('hidden')) {
      event.preventDefault();if(!panel.open)trigger.click();else{text.focus();text.select()}
    }
  });
  pick('form').onsubmit = e => { e.preventDefault(); guard(pick('form button'),run); };
  panel.onclick = e => {
    const button = e.target.closest('button');
    if (!button || button.dataset.act==='team') return;
    if (button.closest('.aw-examples')) {
      if(!consent())return; dirty=false; follow=null; text.value=button.textContent; guard(button,run);
    } else if (button.dataset.act) guard(button,()=>act(button.dataset.act,button));
  };
  const lock = document.querySelector('#lock');
  new MutationObserver(()=>{
    if (!lock.classList.contains('hidden')) {
      panel.close(); lastStatus=null; answered=''; restoreModel(); clear(); quick.open=true; pick('.aw-config').open=false; follow=null; pick('.aw-trail').hidden=true; pick('.aw-trail').textContent=''; text.value=''; pick('.aw-model').replaceChildren(); connection.dataset.mode='pending'; connection.textContent='이 PC에서 연결 확인 중';
    }
  }).observe(lock,{attributes:true, attributeFilter:['class']});
})();
