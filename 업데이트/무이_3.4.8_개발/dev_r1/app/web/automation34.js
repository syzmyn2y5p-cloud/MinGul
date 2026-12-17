// 자동화 센터 | 값과 외부 검토 결과는 모두 문자로만 표시한다.
const Center34=(()=>{
  const endpoint='/api/automation', root=()=>$('#auto34');
  const labels={local:'프로그램',muru:'프로그램 + 무루',mui:'프로그램 → 무이',lumi:'프로그램 → 루미'};
  const days=['월','화','수','목','금','토','일'];
  let tab='jobs',s,timer,revision=0;
  const btn=(op,title,id='',main=false)=>`<button type="button" class="btn ${main?'':'sub'}" data-ac="${op}" data-id="${esc(id)}">${esc(title)}</button>`;
  const opts=(pairs,val)=>Object.entries(pairs).map(([k,v])=>`<option value="${esc(k)}" ${k===val?'selected':''}>${esc(v)}</option>`).join('');
  const tag=st=>`<span class="ac-tag" data-warn="${['확인 필요','실패','기한 지남'].includes(st)}">${esc(st)}</span>`;
  const everyday=['tickets','morning','forms','agenda','settle','journal'];
  const busy=j=>['대기','실행 중'].includes(j.status);
  const when=j=>(j.days.length===7?'매일':j.days.join()==='0,1,2,3,4'?'평일':j.days.map(i=>days[i]).join('·'))+' '+(j.at==='변경'?'결과 변경 시':j.at==='매시간'?'매시간 정각':j.at);
  const titleStatus=x=>x==='시험 일치'?'테스트 통과':x;
  const clean=x=>String(x??'').replaceAll('카스 신규 전표','계근 신규 전표').replaceAll('카스 내보내기','계근 파일').replaceAll('카스 전표','계근 전표').replaceAll('가상 시험','테스트');
  let login=null,loginChecked=0,scanning=false,opening=false;
  let forms=null,weigh=null;const opened=new Set();
  const kinds={collect:'수집신고',cert:'증명신청'};
  const stateWarn=st=>['check','error','empty','sync'].includes(st);
  const boardRows=()=>forms?.board?.rows||[];
  function fileRows(r){
    if(!r.files?.length)return '<p>파일이 없습니다.</p>';
    return `<table class="ac-files"><thead><tr><th>파일</th><th>읽은 종류</th><th>이번 서류</th></tr></thead><tbody>${r.files.map(f=>
      `<tr><td>${esc(f.name)}</td><td>${esc(f.role||(r.read?'':'아직 읽기 전'))}</td><td>${f.used===true?'사용':f.used===false?'<b>제외</b>':''}${f.note?' · '+esc(f.note):''}</td></tr>`).join('')}</tbody></table>`;
  }
  function boardRow(r){
    const link=(kind,title)=>`<a class="btn sub" href="/api/forms333/file?id=${encodeURIComponent(r.id)}&kind=${kind}" download>${title}</a>`;
    const retry=r.at&&!['working','empty','sync'].includes(r.state)?`<button type="button" class="btn sub" data-ac="redo" data-id="${esc(r.key)}">다시 작성</button>`:'';
    return `<details class="ac-site" data-key="${esc(r.key)}" ${opened.has(r.key)?'open':''}><summary>
      <span class="ac-tag" data-warn="${stateWarn(r.state)}">${esc(r.label)}</span><b>${esc(r.name)}${['error','empty','sync','queued'].includes(r.state)&&r.message?'<small>'+esc(clean(r.message))+'</small>':''}</b>
      <span>${esc(kinds[r.mode])} · 파일 ${r.count}개${r.at?' · '+esc(r.at.slice(5,16)):''}</span></summary>
      <div><p>${esc(clean(r.message))}${r.retryAt?' · '+esc(r.retryAt)+' 이후 자동으로 다시 시도':''}</p>
      ${r.site?'<p>읽은 현장 · '+esc(r.site)+'</p>':''}${fileRows(r)}
      <div class="ac-actions">${r.id?link('xlsx','엑셀 받기')+(r.pdf?link('pdf','PDF 받기'):''):''}${retry}</div></div></details>`;
  }
  function board(){
    const b=forms?.board;
    if(!b)return '<p class="ac-hint">자동 폴더 상태를 읽지 못했습니다. 새로고침을 눌러 주세요.</p>';
    const c=b.counts||{},n=k=>c[k]||0;
    const order={working:0,error:1,sync:2,empty:3,queued:4,check:5,ready:6};
    const rows=[...b.rows].sort((x,y)=>order[x.state]-order[y.state]||x.name.localeCompare(y.name,'ko'));
    const src=weigh?.sources||[];
    return `<div class="ac-top"><div><h3>자동 폴더에 넣은 자료</h3>
      <p>현장 폴더 ${b.rows.length}개 · 작성 완료 ${n('ready')} · 확인 필요 ${n('check')} · 대기·작성 중 ${n('queued')+n('working')} · 실패 ${n('error')} · 자료 없음 ${n('empty')+n('sync')}${b.checked?' · 마지막 확인 '+esc(b.checked.slice(5,16)):' · 아직 확인 전'}</p></div>
      <div class="ac-actions">${btn('inbox','수집신고 폴더','collect')}${btn('inbox','증명신청 폴더','cert')}${btn('inbox','작성 결과 폴더','result')}</div></div>
      ${b.warning?'<p class="ac-hint">'+esc(b.warning)+'</p>':''}
      ${b.loose?.length?'<p class="ac-hint">현장 폴더 밖에 있어 처리하지 않는 파일 '+b.loose.length+'개 · '+esc(b.loose.slice(0,5).join(', '))+' · 현장 이름으로 폴더를 만들어 그 안에 넣어 주세요.</p>':''}
      <p>넣는 방법 · 수집신고 또는 증명신청 폴더 안에 현장별 폴더를 넣습니다. 업체 이름 폴더(예: 전주원목) 안에 현장 폴더를 모아 넣어도 현장마다 따로 작성합니다. 30초마다 폴더를 확인합니다.</p>
      <section class="ac-list">${rows.length?rows.map(boardRow).join(''):'<p class="ac-hint">자동 폴더가 비어 있습니다.</p>'}</section>
      <h3>계근 파일</h3>
      ${weigh?`<p>${weigh.checked?'마지막 확인 '+esc(weigh.checked.slice(5,16))+' · ':''}읽은 파일 ${src.length}개${weigh.lastTicket?' · 최근 전표 '+esc(weigh.lastTicket):''} · 계근대 DB 직접 연결은 아직 확인 전이며 지금은 내보낸 엑셀·CSV 파일만 읽습니다.</p>
        <section class="ac-list">${src.length?`<table class="ac-files"><thead><tr><th>파일</th><th>종류</th><th>읽은 행</th><th>제외</th><th>최근 일자</th></tr></thead><tbody>${src.map(x=>
          `<tr><td>${esc(x.name)}</td><td>${esc(x.kind||'')}</td><td>${esc(x.rows??'')}</td><td>${esc(x.excluded??'')}</td><td>${esc(x.day||'')}</td></tr>`).join('')}</tbody></table>`:'<p class="ac-hint">읽은 계근 파일이 없습니다. 계근 자료 폴더에 엑셀이나 CSV를 넣어 주세요.</p>'}</section>
        ${(weigh.warnings||[]).length?'<p class="ac-hint">'+esc(weigh.warnings.join(' · '))+'</p>':''}`
        :'<p>입고 읽기 설정이 꺼져 있거나 계근 파일 상태를 읽지 못했습니다.</p>'}`;
  }
  function card(j){
    const r=s.runs.find(x=>x.id===j.last);
    const access=j.accessNeeded?.length?j.accessNeeded.join('·')+' 읽기 미허용':'';
    const running=busy(j);
    const note=[j.note,access].filter(Boolean).join(' · ');
    return `<article class="ac-row">
      <div><h3>${esc(clean(j.name))}</h3><small>${esc(s.scopes[j.kind]?.[j.scope])}</small></div>
      <div>${esc(when(j))}<small>${esc(labels[j.owner])} · ${j.enabled?'예약 켜짐':'예약 꺼짐'}</small>${j.next&&j.enabled?'<small>다음 · '+esc(j.next)+'</small>':''}</div>
      <div>${tag(j.status)}<small>${esc(clean(note))}</small></div>
      <div>${r?btn('result',r.at.slice(5,16)+' 결과',r.id):'<small>실행 이력 없음</small>'}
        <small>${j.checked?'최근 확인 '+esc(j.checked.slice(5,16)):''}${j.missed?' · 놓친 예약 '+j.missed+'회':''}</small></div>
      <div class="ac-actions">${btn('edit','설정',j.id)}
        ${running||s.stopped?'':btn('run','지금 실행',j.id)}
        ${j.enabled||running?btn('pause','일시정지',j.id):btn('resume',j.status==='일시정지'?'이어하기':'예약 켜기',j.id,true)}
        ${!s.stopped&&!running&&(j.status==='실패'||j.status==='확인 필요')?btn('retry','다시 시도',j.id):''}
        ${!running&&!s.stopped&&r?.aiPending&&j.owner==='muru'?btn('summary','요약만 재시도',j.id):''}
      </div></article>`;
  }
  function agents(){
    return `<div class="ac-hint">담당 앱이 작업 폴더의 요청을 읽고 결과를 돌려줘야 연결을 확인할 수 있습니다. 담당 앱의 예약은 별도로 설정하세요. 외부 앱에서 구독 사용량이 발생할 수 있습니다.</div>
      <div class="ac-pair">${Object.entries(s.agents).map(([w,a])=>{
        const waiting=s.sent.some(x=>x.actor===w&&x.job==='test'&&['예약 대기','인계 대기'].includes(x.status));
        return `<article class="card"><h2>${esc(a.name)} · ${w==='mui'?'개발 점검':'검산·검토'}</h2>
        ${tag(!a.enabled?'연결 꺼짐':waiting?'테스트 답변 대기':a.proof?'테스트 통과':'테스트 필요')}
        <p>${esc(a.at)} · 하루 ${a.limit}건 이내 ${a.proof?' · 최근 통과 '+esc(a.proof):''}</p>
        <div class="ac-actions">${btn('config',a.enabled?'연결 설정':'처음 연결하기',w,true)}${btn('folder','작업 폴더',w)}${btn('copy','지시문 복사',w)}
        ${a.enabled?(!waiting?btn('test','연결 테스트',w):'')+btn('off','연결 해제',w):''}</div></article>`;}).join('')}</div>
      <h2>인계 이력</h2>${s.sent.length?s.sent.map(x=>`<article class="card"><div class="ac-actions"><b>${esc(s.agents[x.actor].name)} · ${esc(x.job==='test'?'연결 테스트':clean(s.jobs.find(j=>j.id===x.job)?.name))}</b>
        ${tag(titleStatus(x.status))} ${esc(x.sent||x.at)}</div><small>작업 ${esc(x.id)} · ${esc(clean(x.reason))}</small>${x.review?'<pre>'+esc(x.review)+'</pre>':''}</article>`).join(''):'<p>아직 인계한 업무가 없습니다.</p>'}`;
  }
  function quick(){
    const m=s.overview||{},granted=m.allowed||[];
    const allowed=granted.includes('eco_receipts');
    const j=s.jobs.find(x=>x.id==='tickets');
    const last=m.lastTicket||'자료 없음';
    const hasLogin=login?.available===true;
    const access=[['eco_receipts','입고'],['eco_stock','재고'],['eco_cash_plan','수금계획']].map(([k,v])=>v+' '+(granted.includes(k)?'허용':'꺼짐')).join(' · ');
    return `<section class="ac-dock">
      <div><h3>계근대</h3><p>${hasLogin?'일반 로그인 후 계근 자료를 엑셀이나 CSV로 내보내세요.':esc(login?.message||'계근대 프로그램 설치 위치를 확인하세요.')}</p>
        <div class="ac-actions">${hasLogin&&!opening?btn('login','계근대 일반 로그인 열기','',true):opening?tag('실행 요청 중'):btn('refresh','설치 위치 다시 확인')}${btn('jump','원재료 입고','intake')}</div></div>
      <div><h3>계근 파일</h3><p>${allowed?'최근 전표 · '+esc(last):'입고 읽기 권한이 꺼져 있습니다.'}
        ${m.checked?'<br>파일 검사 · '+esc(m.checked):''}${m.stockDay?'<br>최근 재고 · '+esc(m.stockDay):''}
        ${m.warning?'<br>'+esc(m.warning):''}</p>
        <div class="ac-actions">${scanning?tag('검사 중'):btn('scan','계근 파일 검사')}
          ${j&&j.owner==='local'&&allowed&&!s.stopped&&!busy(j)&&!scanning?btn('run','계근 신규 전표',j.id,true):''}</div></div>
      <div><h3>서류 자동작성</h3><p>${forms?.board?(c=>'현장 폴더 '+forms.board.rows.length+'개 · 완료 '+(c.ready||0)+' · 확인 필요 '+(c.check||0)+' · 대기 '+((c.queued||0)+(c.working||0))+' · 실패 '+(c.error||0))(forms.board.counts||{}):'현장별 폴더를 넣으면 서류를 작성합니다.'}</p><div class="ac-actions">${btn('tab','넣은 자료 현황','files',true)}${btn('inbox','수집신고','collect')}${btn('inbox','증명신청','cert')}${btn('inbox','작성 결과','result')}</div></div>
      </section>
      <div class="ac-actions ac-access"><span>${esc(access)}</span>${btn('jump','읽기 설정','settings')}<span>Windows 로그인 시 통합 OS · ${s.startup===null?'상태 확인 필요':s.startup?'자동 시작 켜짐':'자동 시작 꺼짐'}</span>${s.startup===null?'':btn('startup',s.startup?'자동 시작 끄기':'자동 시작 켜기')}</div>`;
  }
  function bundle(mode){
    const schedule=mode==='schedule';
    const rows=everyday.map(k=>s.jobs.find(j=>j.id===k)).filter(Boolean);
    const html=`<p>${schedule?'현재 요일과 시각으로 반복합니다. Windows 자동 시작은 따로 선택하세요.':'선택한 업무를 지금 한 번 처리합니다. 예약은 바뀌지 않습니다.'} 원장 입력과 외부 인계는 하지 않습니다.</p>
      <div class="ac-pick">${rows.map(j=>{
        const why=!j.daily?'개별 설정 업무':busy(j)?'실행 중':schedule&&j.enabled?'예약 중':
          j.accessNeeded?.length?j.accessNeeded.join('·')+' 읽기 필요':'';
        return `<label><input type="checkbox" value="${esc(j.id)}" ${why?'disabled':'checked'}><span>${esc(clean(j.name))}<small>${esc(s.scopes[j.kind][j.scope])}</small></span><b>${esc(why||(schedule?when(j):'지금 실행'))}</b></label>`;
      }).join('')}</div>`;
    modal({title:schedule?'일상 업무 예약':'일상 업무 실행',html,wide:true,buttons:[{label:'취소',cls:'sub'},{label:schedule?'선택한 예약 켜기':'선택한 업무 실행',run:async c=>{
      const ids=[...c.el.querySelectorAll('.ac-pick input:checked')].filter(x=>!x.disabled).map(x=>x.value);
      if(!ids.length)throw Error('실행할 업무를 선택하세요.');
      await act({op:'daily',mode,ids});
      toast(ids.length+'개 업무를 '+(schedule?'예약했습니다.':'실행 대기 목록에 넣었습니다.'));
    }}]});
  }
  function render(){
    const next=s.jobs.map(j=>j.next).filter(t=>t&&/^\d/.test(t)).sort()[0];
    const review=s.jobs.filter(j=>['확인 필요','실패'].includes(j.status)||j.enabled&&j.accessNeeded?.length);
    const enabled=s.jobs.filter(j=>j.enabled).length;
    const metrics=[['예약 중',enabled+'개'],['대기·실행 중',s.jobs.filter(busy).length],['오늘 완료',s.counts['완료']],
      ['점검할 업무',review.length],['다음 예약',next?next.slice(5):(s.jobs.some(j=>j.enabled&&j.at==='변경')?'변경 시':'없음')]];
    const daily=s.jobs.filter(j=>everyday.includes(j.kind)).sort((a,b)=>everyday.indexOf(a.kind)-everyday.indexOf(b.kind));
    const extra=s.jobs.filter(j=>!everyday.includes(j.kind));
    const group=(name,jobs)=>jobs.length?`<h3>${name}</h3><section class="ac-list">${jobs.map(card).join('')}</section>`:'';
    root().innerHTML=`<header class="ac-top"><div><h2>자동화 센터</h2><p>${esc(s.today)} · 한국 시간 · ${s.stopped?'전체 중지 상태':enabled?'예약 사용 중':'예약 꺼짐'}</p></div>
      <div class="ac-actions">${btn('sample','전표 계산 테스트')}${btn('new','업무 추가')}${btn('stop','전체 중지')}</div></header>
      ${s.warning?'<p class="ac-hint">'+esc(s.warning)+'</p>':''}
      <section class="ac-metrics">${metrics.map(([k,v])=>`<div><small>${k}</small><strong>${esc(v)}</strong></div>`).join('')}</section>
      <nav class="ac-tabs">${[['jobs','업무 목록'],['files','자동 폴더 '+boardRows().length+(boardRows().some(r=>['error','empty','sync'].includes(r.state))?' !':'')],['attention','확인 필요 '+review.length],['runs','실행 결과'],['agents','무이·루미 연결']].map(([k,v])=>`<button type="button" data-ac="tab" data-id="${k}" aria-pressed="${tab===k}">${v}</button>`).join('')}<span></span>${btn('refresh','새로고침')}${btn('folder','결과 폴더')}</nav>
      ${tab==='files'?board():tab==='agents'?agents():tab==='runs'?(s.runs.length?s.runs.map(r=>`<div class="ac-run"><b>${esc(clean(r.name))}</b>${tag(r.status)}<span>${esc(r.at)}</span>${btn('result','결과 열기',r.id)}</div>`).join(''):'<p class="ac-hint">실행한 업무가 없습니다. 테스트 전표는 실적에 포함되지 않습니다.</p>'):
       tab==='attention'?`<div class="ac-actions">${btn('jump','읽기 설정','settings')}${btn('jump','입찰·낙찰','bids332')}${btn('jump','원재료 입고','intake')}</div>${group('최근 결과와 권한 확인',review)||'<p class="ac-hint">현재 표시할 경고가 없습니다. 실행 전인 업무는 업무 목록에서 확인하세요.</p>'}`:
        `${quick()}
        <div class="ac-top"><p>${s.stopped?'전체 중지 상태입니다. 필요한 업무만 이어하기로 켜세요.':'예약은 이 PC가 켜져 있고 Windows에 로그인한 동안 실행됩니다.'}</p>
        <div class="ac-actions">${s.stopped?'':btn('bundle','선택 실행','once')}${btn('bundle','일상 업무 예약','schedule',true)}</div></div>
        ${group('일상 업무',daily)}${group('프로그램·백업',extra)}
        <p>PC가 꺼졌거나 절전 중이면 다시 시작한 뒤 최근 회차만 처리하고 놓친 횟수를 표시합니다. 계근대 로그인과 파일 내보내기는 별개입니다.</p>`}`;
  }

  async function load(){
    clearTimeout(timer);
    const gen=++revision;
    try{
      const poll=Date.now()-loginChecked>=60000;
      const [state,found,drafts,scale]=await Promise.all([api(endpoint),poll?api('/api/weigh/login').catch(()=>null):login,
        api('/api/forms333/board').catch(()=>null),poll||!weigh?api('/api/cas331').catch(()=>null):weigh]);
      if(gen===revision&&poll){login=found;loginChecked=Date.now();}
      if(gen===revision){forms=drafts||forms;weigh=scale||weigh;}
      if(gen!==revision||CUR!=='automation')return;
      s=state;
      if(!root().contains(document.activeElement)||!root().innerHTML||document.activeElement?.tagName==='BUTTON')render();
      root().onclick=click;
      if(!root().dataset.board){root().dataset.board='1';root().addEventListener('toggle',e=>{
        const k=e.target.dataset?.key;if(k)e.target.open?opened.add(k):opened.delete(k);},true);}
    }finally{
      if(gen===revision&&CUR==='automation')timer=setTimeout(function poll(){
        if(CUR!=='automation'||gen!==revision)return;
        if(document.hidden||!$('#lock').classList.contains('hidden')){
          timer=setTimeout(poll,8000);return;
        }
        load().catch(x=>showErr(x.message));
      },8000);
    }
  }
  async function act(body){await post(endpoint,body);await load();}
  function edit(j){
    const k=j?.kind||'morning', at=j?.at||'07:00';
    const select=(title,key,pairs,v)=>`<label class="f">${title}<select name="${key}">${opts(pairs,v)}</select></label>`;
    const html=`<div class="ac-form">
      ${j?'':select('업무 종류','kind',s.kinds,k)}
      <label class="f">업무명<input name="name" maxlength="48" value="${esc(clean(j?.name||s.kinds[k]))}"></label>
      ${select('입력 범위','scope',s.scopes[k],j?.scope||'')}
      ${select('실행 조건','when',{'day':'지정 시각','매시간':'매시간 정각','변경':'자동작성 결과 변경'},at.includes(':')?'day':at)}
      <label class="f">시각<input name="time" type="time" value="${at.includes(':')?esc(at):'07:00'}"></label>
      <div class="ac-week">${days.map((d,i)=>`<label><input type="checkbox" value="${i}" ${!j||j.days.includes(i)?'checked':''}>${d}</label>`).join('')}</div>
      ${select('실행 담당','owner',labels,j?.owner||'local')}
      ${select('결과 폴더','folder',{'업무별':'업무별','날짜별':'날짜별','보고용':'보고용'},j?.folder||'업무별')}
      <label><input type="checkbox" name="notify" ${j?.notify===false?'':'checked'}> 확인 필요·실패 시 Windows 알림</label>
      <label><input type="checkbox" name="enabled" ${j?.enabled?'checked':''}> 예약 실행 켜기</label></div>
      <p>원장 확정·발송·결제는 자동으로 처리하지 않습니다. 무루는 로컬 Gemma 4 12B로 주요 항목을 골라 줍니다. 무이·루미는 별도 연결 시 업무 종류·날짜·건수와 변경 코드 파일명만 인계합니다.</p>`;
    const field=(c,n)=>c.el.querySelector('[name="'+n+'"]');
    modal({title:j?'업무 설정':'업무 추가',html,wide:true,onOpen:c=>{
      const kind=field(c,'kind'),when=field(c,'when');
      const sync=()=>{const k=kind?.value||j.kind;when.options[2].disabled=k!=='forms';
        if(k!=='forms'&&when.value==='변경')when.value='day';field(c,'time').disabled=when.value!=='day';};
      if(kind)kind.onchange=()=>{field(c,'name').value=s.kinds[kind.value];field(c,'scope').innerHTML=opts(s.scopes[kind.value],'');sync();};
      when.onchange=sync;sync();
    },buttons:[{label:'취소',cls:'sub'},{label:'저장',run:c=>{
      const val=n=>field(c,n)?.value;
      return act({op:'save',id:j?.id,kind:val('kind')||j?.kind,name:val('name'),at:val('when')==='day'?val('time'):val('when'),
        owner:val('owner'),folder:val('folder'),scope:val('scope'),notify:field(c,'notify').checked,enabled:field(c,'enabled').checked,
        days:[...c.el.querySelectorAll('.ac-week input:checked')].map(x=>Number(x.value))});
    }}]});
  }
  function connect(w){
    const a=s.agents[w];
    modal({title:a.name+' 연결 설정',html:`<p>① 작업 폴더를 열고 지시문을 복사하세요. ② 해당 앱이 로컬 예약을 지원하면 아래 시각 이후로 등록하세요. ③ 인계를 허용한 뒤 ‘연결 테스트’을 누르세요.</p>
      <p>기존 설정을 저장하면 이전 대기가 취소됩니다. 업무 종류·일자·건수와 변경 코드 파일명만 전달합니다. 원문·계정 정보·금액은 보내지 않습니다. 외부 앱의 사용 권한과 구독 한도를 확인하세요.</p>
      <div class="ac-form"><label class="f">인계 시작 시각<input type="time" value="${esc(a.at)}"></label><label class="f">하루 허용 건수<input type="number" value="${a.limit}" min="1" max="12"></label></div>
      <p><label><input type="checkbox" ${a.enabled?'checked':''}> 위 범위의 인계를 허용합니다</label></p><pre>${esc(a.folder)}</pre>`,buttons:[
        {label:'취소',cls:'sub'},{label:'저장',run:c=>act({op:'agent',actor:w,at:c.el.querySelector('input[type=time]').value,limit:Number(c.el.querySelector('input[type=number]').value),enabled:c.el.querySelector('input[type=checkbox]').checked})}]});
  }
  async function click(e){
    const b=e.target.closest('[data-ac]');if(!b||b.disabled)return;
    const {ac:op,id}=b.dataset;
    b.disabled=true;
    try{
      if(op==='tab'){tab=id;render();return;}
      if(op==='refresh'){loginChecked=0;return await act({op:'refresh'});}
      if(op==='bundle')return bundle(id);
      if(op==='jump'&&['intake','bids332','settings'].includes(id))return go(id,id==='settings'?'ai':undefined);
      if(op==='login'&&opening||op==='scan'&&scanning)return;
      if(op==='login'){
        opening=true;
        try{
          const result=await post('/api/weigh/login',{});
          toast(result.message||'계근대에서 일반 로그인 상태를 확인하세요.',result.ok?'':'bad');
        }finally{opening=false;if(CUR==='automation')render();}
        return;
      }
      if(op==='scan'){
        scanning=true;render();
        try{
          const result=await post('/api/cas331',{action:'refresh'});
          if(!result.ok)throw Error('계근 파일을 검사하고 있습니다. 잠시 뒤 새로고침하세요.');
          await act({op:'refresh'});
          toast('계근 파일을 검사했습니다. 원재료 입고에서 반영 내역을 확인하세요.');
        }finally{scanning=false;if(CUR==='automation')render();}
        return;
      }
      if(op==='inbox')return await post('/api/forms333/open',{kind:id});
      if(op==='redo'){
        const r=boardRows().find(x=>x.key===id);if(!r)return;
        if(!await confirmBox('이 현장 서류를 지금 다시 작성합니다. 이전 작성본은 작성 결과 폴더에 그대로 남습니다.','다시 작성'))return;
        toast('다시 작성하고 있습니다. 끝나면 상태가 바뀝니다.');
        const out=await post('/api/forms333/retry',{mode:r.mode,name:r.name});
        if(out.status)forms=out.status;
        render();return;
      }
      if(op==='startup'){
        const enable=!s.startup;
        const label=enable?'자동 시작 켜기':'자동 시작 끄기';
        if(!await confirmBox(enable?'Windows에 로그인하면 통합 OS가 열립니다. 계근대 로그인과 업무 예약은 각각 선택하세요.':'다음 Windows 로그인부터 통합 OS를 직접 열어야 합니다. 기존 업무 예약은 유지됩니다.',label))return;
        await act({op,enabled:enable});
        toast('통합 OS 자동 시작을 '+(enable?'켰습니다.':'껐습니다.'));
        return;
      }
      if(op==='new'||op==='edit')return edit(s.jobs.find(j=>j.id===id));
      if(op==='config')return connect(id);
      if(op==='copy'){
        try{await navigator.clipboard.writeText(s.agents[id].prompt);toast('예약 지시문을 복사했습니다.');}
        catch(_){modal({title:'예약 지시문',html:'<textarea rows="10" readonly>'+esc(s.agents[id].prompt)+'</textarea>'});}
        return;
      }
      if(op==='off'){const a=s.agents[id];return await act({op:'agent',actor:id,at:a.at,limit:a.limit,enabled:false});}
      if(op==='sample'||op==='result'){
        const trial=op==='sample',r=trial?null:s.runs.find(x=>x.id===id);
        const d=trial?await post(endpoint,{op}):r?.data;
        const lines=d?[d.title,d.asof,...d.lines,...d.issues,...d.sources,r?.ai,r?.aiPending?'AI 요약 대기':'']:[r?.note];
        return modal({title:trial?'전표 계산 테스트 · 가상 자료':clean(r.name),wide:true,html:'<pre class="ac-result">'+esc(lines.filter(Boolean).map(clean).join('\n'))+'</pre>',buttons:[
          {label:'닫기',cls:'sub'},...(r?.path?[{label:'결과 파일 열기',run:()=>post(endpoint,{op:'open',id})}]:[])]});
      }
      if(op==='stop'&&!await confirmBox('센터 예약과 인계를 모두 끕니다. 기존 폴더 자동작성과 자료 갱신 설정은 유지됩니다.','전체 중지',true))return;
      await act({op,id,actor:id});
      if(op==='test')toast('테스트 진행 상태를 인계 이력에서 확인하세요.');
    }catch(x){toast(x.message,'bad');}finally{b.disabled=false;}
  }
  return {load};
})();
page('automation',{el:'pageAutomation',title:'자동화 센터',sub:'예약 업무와 실행 결과',icon:'calendar',load:Center34.load});

