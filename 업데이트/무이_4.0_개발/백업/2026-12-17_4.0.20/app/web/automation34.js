// 자동화 센터 | 값과 외부 검토 결과는 모두 문자로만 표시한다.
const Center34=(()=>{
  const endpoint='/api/automation', root=()=>$('#auto34');
  const labels={local:'프로그램',muru:'프로그램 + 무루 요약'};
  const days=['월','화','수','목','금','토','일'];
  let tab='forms',s,timer,revision=0,force=false;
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
  // 4.0.4 (밍굴 12-16 07:39): 현장마다 실제로 어디까지 됐는지 · 남은 일은 무엇을 어디에 넣으면 되는지까지 보여 준다.
  // 4.0.5 (밍굴 12-16 13:41): 도장·첨부·PDF만 남은 현장은 '제출 준비 완료'(초록) + '도장 파일 N개 남음'(주황)만 쓴다. 단계마다 색을 나눈다.
  const stageWarn=st=>!['done','ready','seal','file','pdf','working','queued','old'].includes(st);
  const stageOrder={error:0,read:1,qty:2,check:3,blank:4,old:5,sync:6,empty:7,queued:8,working:9,pdf:10,file:11,seal:12,done:13,ready:13};
  const tone=st=>({done:'ok',ready:'ok',seal:'ok',file:'ok',pdf:'ok',blank:'blank',qty:'qty',check:'check',read:'bad',error:'bad',
    old:'wait',queued:'wait',working:'wait',sync:'wait',empty:'wait'}[st]||'wait');
  const stageTag=r=>`<span class="ac-tag" data-tone="${tone(r.stage||r.state)}" data-stage="${esc(r.stage||r.state)}">${esc(r.label)}</span>${r.note?`<span class="ac-tag" data-tone="note">${esc(r.note)}</span>`:''}`;
  function stepChips(r){
    const p=r.progress;
    if(!p)return '';
    const soft=x=>['도장','PDF'].includes(x.name);
    return `<span class="ac-steps">${(p.steps||[]).map(x=>`<i data-tone="${x.ok?'ok':soft(x)?'note':'bad'}" title="${esc(x.name)} · ${esc(x.text)}">${x.ok?'✓ ':''}${esc(x.name)}${x.ok?'':' · '+esc(x.text)}</i>`).join('')}</span>`;
  }
  function formPanel(){
    const list=forms?.board?.forms||[];
    if(!list.length)return '';
    const names={done:'완료',ready:'완료',seal:'도장만',file:'첨부만',pdf:'PDF만',blank:'빈칸',qty:'수량표',check:'수량 대조',read:'판독',old:'다시 작성 대기',queued:'대기',working:'작성 중',error:'실패',empty:'자료 없음',sync:'저장 중'};
    const sum=f=>Object.entries(f.stages||{}).sort((a,b)=>(stageOrder[a[0]]??9)-(stageOrder[b[0]]??9)).map(([k,v])=>`<i data-tone="${tone(k)}">${esc(names[k]||k)} ${v}</i>`).join('');
    return `<h3>업체별 자동화 양식 폴더</h3>
      <div class="ac-sheet ac-forms"><table><thead><tr><th>구분</th><th>양식 폴더</th><th>작성하는 양식</th><th>쓰는 양식 파일</th><th>현장</th><th>단계</th><th></th></tr></thead><tbody>
      ${list.map(f=>`<tr data-mode="${esc(f.mode)}"><td class="c"><span class="ac-kind" data-mode="${esc(f.mode)}">${esc(f.kind)}</span></td>
        <td><b>${esc(f.name)}</b>${f.exists?'':'<small>아직 없음</small>'}</td><td>${esc(f.label)}</td><td>${esc(f.template)}</td>
        <td class="n">${f.sites?f.sites+'곳':''}</td><td><span class="ac-steps">${sum(f)}</span></td>
        <td class="c">${btn('formdir',f.exists?'폴더 열기':'만들고 열기',f.mode+'/'+f.name)}</td></tr>`).join('')}
      </tbody></table></div>
      <p>업체 이름 폴더 안에 현장 폴더를 넣으면 그 업체가 신청인인 양식으로 작성합니다. 업체만의 수집 양식(XLSX)이 있으면 그 업체 폴더에 파일을 바로 넣으세요. 그 업체 현장은 그 양식으로 작성하고, 없으면 12번 폴더(설정에서 고른) 공통 양식을 씁니다.</p>`;
  }
  function todoBox(r){
    const p=r.progress;
    if(!p)return '';
    const todo=(p.todo||[]).map(t=>`<li data-k="${esc(t.kind)}"><b>${esc(t.item)}</b> ${esc(t.why)}${t.fix?`<small>→ ${esc(t.fix)}</small>`:''}</li>`).join('');
    const auto=(p.auto||[]).map(x=>`<li>${esc(x)}</li>`).join('');
    return `<div class="ac-todo">${todo?`<h4>남은 일</h4><ol>${todo}</ol>`:'<h4>남은 일 없음 · 제출 준비 완료</h4>'}
      ${auto?`<h4>묻지 않고 자동으로 정한 것</h4><ul>${auto}</ul>`:''}</div>`;
  }
  const boardRows=()=>forms?.board?.rows||[];
  // 4.0.15: 현장 이름 한 줄(지번 굵게 + 시군 꼬리표), 파일은 종류 + 확장자만 보이고 전체 이름은 마우스를 올리면 보임
  function siteName415(t){
    t=String(t||'').replace(/^.*?(수집신고|증명신청|수집신청|증명서)\s*[-·_]\s*/,'').trim();
    const m=t.match(/^\[([^\]]+)\]\s*(.*)$/);
    const where=m?m[1]:'', rest=(m?m[2]:t).trim();
    const parts=rest.split(/\s+/);
    const main=parts.length>2?parts.slice(-2).join(' '):rest;
    const pre=parts.length>2?parts.slice(0,-2).join(' '):'';
    return `<b>${esc(main||t)}</b>${(where||pre)?`<span class="where">${esc([where,pre].filter(Boolean).join(' '))}</span>`:''}`;
  }
  function fileName415(n){
    n=String(n||''); const dot=n.lastIndexOf('.'), ext=dot>0?n.slice(dot+1).toLowerCase():'', base=dot>0?n.slice(0,dot):n;
    const kind=base.includes(' - ')?base.split(' - ')[0].trim():base.replace(/^\d+[._\s-]*/,'').slice(0,28);
    return `<span class="kind">${esc(kind||base)}</span>${ext?`<span class="ext">${esc(ext)}</span>`:''}`;
  }
  function fileRows(r){
    if(!r.files?.length)return '<p>파일이 없습니다.</p>';
    return `<table class="ac-files"><thead><tr><th>파일</th><th>읽은 종류</th><th>이번 서류</th></tr></thead><tbody>${r.files.map(f=>
      `<tr><td class="ac-file" title="${esc(f.name)}">${fileName415(f.name)}</td><td>${esc(f.role||(r.read?'':'아직 읽기 전'))}</td><td>${f.used===true?'사용':f.used===false?'<b>제외</b>':''}${f.note?' · '+esc(f.note):''}</td></tr>`).join('')}</tbody></table>`;
  }
  const num=(v,d=0)=>typeof v==='number'?v.toLocaleString('ko-KR',{minimumFractionDigits:d,maximumFractionDigits:d}):'';
  function sheetRow(r){
    const link=(kind,title)=>`<a class="btn sub" href="/api/forms333/file?id=${encodeURIComponent(r.id)}&kind=${kind}" download>${title}</a>`;
    const retry=r.at&&!['working','empty','sync'].includes(r.state)?`<button type="button" class="btn sub" data-ac="redo" data-id="${esc(r.key)}">다시 작성</button>`:'';
    const st=r.stats||{},files=r.files||[];
    const used=r.read?files.filter(f=>f.used===true).length+' / '+r.count:String(r.count);
    const out=files.filter(f=>f.used===false).length;
    const qty=r.mode==='collect'?num(st.collectTotalT,2):num(st.weighTotalT,2);
    const open=opened.has(r.key);
    return `<tr class="ac-srow" data-ac="more" data-id="${esc(r.key)}" aria-expanded="${open}">
      <td class="c">${esc(kinds[r.mode])}</td><td>${esc(r.form||'')}</td>
      <td class="ac-site" title="${esc([r.title||r.name,r.site].filter((v,i,a)=>v&&a.indexOf(v)===i).join('\n'))}">${siteName415(r.site||r.title||r.name)}</td>
      <td class="c ac-stagecell">${stageTag(r)}${stepChips(r)}</td>
      <td class="c">${esc(used)}${out?'<small>제외 '+out+'</small>':''}</td>
      <td class="n">${r.mode==='collect'?num(st.fellingCount):''}</td><td class="n">${qty}</td>
      <td>${r.progress?esc(((r.progress.todo||[]).map(t=>t.item)).slice(0,4).join(', ')||'없음')+((r.progress.todo||[]).length>4?' 외 '+((r.progress.todo||[]).length-4)+'건':''):esc((r.needs||[]).slice(0,4).join(', '))}</td>
      <td class="c">${r.at?esc(r.at.slice(5,16)):''}</td></tr>
      ${open?`<tr class="ac-sdetail"><td colspan="9"><p>${esc(clean(r.message))}${r.retryAt?' · '+esc(r.retryAt)+' 이후 자동으로 다시 시도':''}</p>
        ${todoBox(r)}${fileRows(r)}<div class="ac-actions">${r.id?link('xlsx','엑셀 받기')+(r.pdf?link('pdf','PDF 받기'):`<button type="button" class="btn sub" data-ac="repdf" data-id="${esc(r.id)}">PDF 다시 만들기</button>`):''}${retry}</div></td></tr>`:''}`;
  }
  function board(){
    const b=forms?.board;
    if(!b)return '<p class="ac-hint">자동 폴더 상태를 읽지 못했습니다. 새로고침을 눌러 주세요.</p>';
    const c=b.counts||{},n=k=>c[k]||0,bt=b.batch||{};
    const rank=r=>stageOrder[r.stage||r.state]??9;
    const rows=[...b.rows].sort((x,y)=>x.mode.localeCompare(y.mode)||String(x.form).localeCompare(String(y.form),'ko')||rank(x)-rank(y)||x.name.localeCompare(y.name,'ko'));
    const sg=b.stages||{},m=b.modes||{},g=k=>sg[k]||0;
    const ready=g('done')+g('ready')+g('seal')+g('file')+g('pdf');
    const stageLine=[['ok','제출 준비 완료',ready],['note','그중 도장 파일 남음',g('seal')],['note','그중 첨부 파일 남음',g('file')],['blank','빈칸 남음',g('blank')],
      ['qty','수량표 미완성',g('qty')],['check','수량 대조',g('check')],['bad','읽지 못한 파일',g('read')],['wait','새 버전으로 다시 작성 대기',g('old')],['wait','작성 대기',g('queued')+g('working')],['bad','실패',g('error')],['wait','자료 없음',g('empty')+g('sync')]]
      .filter(([,,v])=>v).map(([t,k,v])=>`<i data-tone="${t}">${esc(k)} ${v}</i>`).join('');
    const todo=n('queued')+n('error');
    const run=bt.running?`<span class="ac-tag">자동실행 중 · ${bt.done||0} / ${bt.total||0}곳</span>`:
      btn('runall','자동실행','',true)+btn('runall','수집신고만','collect')+btn('runall','증명신청만','cert');
    return `<section class="ac-runbox"><div><h3>서류 자동작성</h3>
        <p>자동 폴더에 넣어 둔 현장을 한꺼번에 작성합니다. 수집신고 ${m.collect||0}곳 · 증명신청 ${m.cert||0}곳${(m.cert||0)===0?' (증명신청 폴더는 비어 있음)':''}</p>
        <p class="ac-stageline ac-steps">${stageLine||'현장 없음'}</p>
        <p>${bt.running?esc(bt.note||'작성 중'):bt.ended?'최근 자동실행 '+esc(bt.ended.slice(5,16))+' · '+esc(bt.note||''):'[자동실행]은 새로 넣었거나 자료가 바뀐 현장만 작성합니다.'}</p></div>
      <div class="ac-actions">${run}${bt.running?'':`<label class="ac-check"><input type="checkbox" data-force ${force?'checked':''}> 이미 작성한 현장도 다시 작성</label>`}</div></section>
      <div class="ac-actions ac-folders">${btn('inbox','수집신고 폴더','collect')}${btn('inbox','증명신청 폴더','cert')}${btn('inbox','작성 결과 폴더','result')}${btn('skeleton','기본 폴더 만들기')}<span></span>
        <a class="btn sub" href="/api/forms333/sheet" download>현황표 받기(엑셀)</a></div>
      ${b.warning?'<p class="ac-hint">'+esc(b.warning)+'</p>':''}
      ${b.loose?.length?'<p class="ac-hint">현장 폴더 밖에 있어 처리하지 않는 파일 '+b.loose.length+'개 · '+esc(b.loose.slice(0,5).join(', '))+' · 현장 이름으로 폴더를 만들어 그 안에 넣어 주세요.</p>':''}
      ${formPanel()}
      <h3>현황표</h3>
      ${rows.length?`<div class="ac-sheet"><table><thead><tr><th>구분</th><th>양식</th><th>현장</th><th>진행 단계</th><th>쓴 파일</th><th>본수</th><th>수량(t)</th><th>남은 일</th><th>작성</th></tr></thead>
        <tbody>${rows.map(sheetRow).join('')}</tbody></table></div>`:'<p class="ac-hint">자동 폴더가 비어 있습니다. [기본 폴더 만들기]를 누른 뒤 양식 폴더 안에 현장 폴더를 넣어 주세요.</p>'}
      <p>넣는 방법 · 수집신고 또는 증명신청 폴더 안의 양식 폴더(기본 또는 업체 이름)에 현장 이름으로 폴더를 만들고 그 현장 파일을 모두 넣습니다. 기본은 수집신고 전주원목 양식, 증명신청 포레스트 신청입니다. 파일 이름은 자유이고 내용으로 종류를 읽습니다. 수량은 수집신고는 수집 예정량, 증명신청은 계근량입니다. 줄을 누르면 남은 일(무엇을 어디에 넣으면 되는지), 자동으로 정한 것, 파일별 사용 내역이 열립니다. 도장 파일이나 자료를 넣으면 묻지 않고 그 현장을 자동으로 다시 작성합니다.</p>`;
  }
  function weighBox(){
    const src=weigh?.sources||[];
    const db=weigh?.db||{};
    // 4.0.5: 계근 DB 직접 읽기 상태. 실제로 읽은 기록이 있어도 일보 대조 전이라 '잠정'으로만 표시한다.
    const dbLine=db.configured
      ?`<p class="ac-db" data-tone="${db.state==='읽기 실패'?'bad':db.lastAt?'ok':'wait'}">계근 DB · ${esc(db.state||'')}${db.lastAt?' · 마지막 읽기 '+esc(db.lastAt.slice(5,16)):''}${db.counts&&db.counts.R!=null?' · 입고 '+Number(db.counts.R).toLocaleString()+'건 · 출고 '+Number(db.counts.P||0).toLocaleString()+'건':''}${db.message?' · '+esc(db.message):''}</p>`
      :`<p class="ac-db" data-tone="wait">계근 DB 직접 읽기 전 · ${esc(db.message||'카스DB_연결 폴더의 안내대로 메인 컴퓨터와 이 컴퓨터에서 한 번씩 실행하면 DB를 직접 읽습니다.')}</p>`;
    return `<h3>계근 DB·파일</h3>
      ${weigh?`${dbLine}<p>${weigh.checked?'마지막 확인 '+esc(weigh.checked.slice(5,16))+' · ':''}읽은 원본 ${src.length}개${weigh.lastTicket?' · 최근 전표 '+esc(weigh.lastTicket):''}${weigh.mode==='db'?' · 전표는 계근 DB 기준, 내보낸 파일은 재고만 사용':' · 지금은 내보낸 엑셀·CSV 파일을 읽습니다.'}</p>
        <section class="ac-list">${src.length?`<table class="ac-files"><thead><tr><th>파일</th><th>종류</th><th>읽은 행</th><th>제외</th><th>최근 일자</th></tr></thead><tbody>${src.map(x=>
          `<tr><td>${esc(x.name)}</td><td>${esc(({ticket:'전표','ticket-db':'전표(DB 기준이라 제외)',stock:'재고'})[x.kind]||x.kind||'')}</td><td>${esc(x.rows??'')}</td><td>${esc(x.excluded??'')}</td><td>${esc(x.day||'')}</td></tr>`).join('')}</tbody></table>`:'<p class="ac-hint">읽은 계근 파일이 없습니다. 계근 자료 폴더에 엑셀이나 CSV를 넣어 주세요.</p>'}</section>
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
    const c=forms?.board?.counts||{},n=k=>c[k]||0;
    const sg=forms?.board?.stages||{},q=k=>sg[k]||0;
    // 4.0.5: 카드마다 색을 나눈다(초록 완료 · 주황 빈칸 · 보라 수량표 · 빨강 판독/실패 · 회색 대기).
    const ready=q('done')+q('ready')+q('seal')+q('file')+q('pdf'),sealLeft=q('seal')+q('file')+q('pdf');
    const metrics=[['all','현장 폴더',boardRows().length+'곳',''],['ok','제출 준비 완료',ready+'곳',sealLeft?'그중 도장·첨부 파일 남음 '+sealLeft:''],
      ['blank','빈칸 남음',q('blank')+'곳','공문·기초자료로 못 채운 칸'],['qty','수량표·수량 대조',(q('qty')+q('check'))+'곳','스캔 매목조사 표 등'],
      ['bad','읽지 못함·실패',(q('read')+n('error'))+'곳',''],['wait','대기',(n('queued')+n('working')+q('old'))+'곳',''],
      ['job','예약 업무',enabled?enabled+'개 켜짐':'꺼짐',enabled&&next?'다음 '+next.slice(5):'']];
    const daily=s.jobs.filter(j=>everyday.includes(j.kind)).sort((a,b)=>everyday.indexOf(a.kind)-everyday.indexOf(b.kind));
    const extra=s.jobs.filter(j=>!everyday.includes(j.kind));
    const group=(name,jobs)=>jobs.length?`<h3>${name}</h3><section class="ac-list">${jobs.map(card).join('')}</section>`:'';
    root().innerHTML=`<header class="ac-top"><div><h2>자동화 센터</h2><p>${esc(s.today)} · 한국 시간 · 서류 자동작성과 예약 업무</p></div>
      <div class="ac-actions">${btn('refresh','새로고침')}</div></header>
      ${s.warning?'<p class="ac-hint">'+esc(s.warning)+'</p>':''}
      <section class="ac-metrics">${metrics.map(([t,k,v,sub])=>`<div data-tone="${t}"><small>${esc(k)}</small><strong>${esc(v)}</strong>${sub?`<em>${esc(sub)}</em>`:''}</div>`).join('')}</section>
      <nav class="ac-tabs">${[['forms','서류 자동작성'],['jobs','예약 업무'+(review.length?' · 확인 '+review.length:'')],['runs','실행 결과']].map(([k,v])=>`<button type="button" data-ac="tab" data-id="${k}" aria-pressed="${tab===k}">${v}</button>`).join('')}<span></span>${tab==='forms'?'':btn('folder','결과 폴더')}</nav>
      ${tab==='forms'?board():tab==='runs'?(s.runs.length?s.runs.map(r=>`<div class="ac-run"><b>${esc(clean(r.name))}</b>${tag(r.status)}<span>${esc(r.at)}</span>${btn('result','결과 열기',r.id)}</div>`).join(''):'<p class="ac-hint">실행한 예약 업무가 없습니다.</p>'):
        `${quick()}
        <div class="ac-top"><p>${s.stopped?'전체 중지 상태입니다. 필요한 업무만 이어하기로 켜세요.':'예약은 이 PC가 켜져 있고 Windows에 로그인한 동안 실행됩니다. 모두 기본은 꺼짐이며 필요한 것만 켭니다.'}</p>
        <div class="ac-actions">${s.stopped?'':btn('bundle','선택 실행','once')}${btn('bundle','일상 업무 예약','schedule',true)}${enabled?btn('stop','전체 중지'):''}</div></div>
        ${group('일상 업무',daily)}${group('백업',extra)}
        ${weighBox()}
        <p>PC가 꺼졌거나 절전 중이면 다시 시작한 뒤 최근 회차만 처리하고 놓친 횟수를 표시합니다. 계근대 로그인과 파일 내보내기는 별개입니다.</p>`}`;
    const f=root().querySelector('[data-force]');if(f)f.onchange=()=>{force=f.checked;};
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
      },forms?.board?.batch?.running?3000:8000);
    }
  }
  async function act(body){await post(endpoint,body);await load();}
  function edit(j){
    if(!j)return;
    const k=j.kind, at=j.at||'07:00';
    const select=(title,key,pairs,v)=>`<label class="f">${title}<select name="${key}">${opts(pairs,v)}</select></label>`;
    const html=`<div class="ac-form">
      ${j?'':select('업무 종류','kind',s.kinds,k)}
      <label class="f">업무명<input name="name" maxlength="48" value="${esc(clean(j?.name||s.kinds[k]))}"></label>
      ${select('입력 범위','scope',s.scopes[k],j?.scope||'')}
      ${select('실행 조건','when',{'day':'지정 시각','매시간':'매시간 정각','변경':'자동작성 결과 변경'},at.includes(':')?'day':at)}
      <label class="f">시각<input name="time" type="time" value="${at.includes(':')?esc(at):'07:00'}"></label>
      <div class="ac-week">${days.map((d,i)=>`<label><input type="checkbox" value="${i}" ${!j||j.days.includes(i)?'checked':''}>${d}</label>`).join('')}</div>
      ${select('실행 담당','owner',labels,labels[j?.owner]?j.owner:'local')}
      ${select('결과 폴더','folder',{'업무별':'업무별','날짜별':'날짜별','보고용':'보고용'},j?.folder||'업무별')}
      <label><input type="checkbox" name="notify" ${j?.notify===false?'':'checked'}> 확인 필요·실패 시 Windows 알림</label>
      <label><input type="checkbox" name="enabled" ${j?.enabled?'checked':''}> 예약 실행 켜기</label></div>
      <p>원장 확정·발송·결제는 자동으로 처리하지 않습니다. 무루 요약은 로컬 Gemma 4 12B로 주요 항목을 골라 줍니다.</p>`;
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
  async function click(e){
    const b=e.target.closest('[data-ac]');if(!b||b.disabled)return;
    const {ac:op,id}=b.dataset;
    b.disabled=true;
    try{
      if(op==='tab'){tab=id;render();return;}
      if(op==='more'){if(e.target.closest('a,button:not([data-ac=more])'))return;opened.has(id)?opened.delete(id):opened.add(id);render();return;}
      if(op==='runall'){
        const what=id?kinds[id]:'수집신고와 증명신청';
        if(!await confirmBox(what+' 자동 폴더의 현장을 지금 작성합니다. '+(force?'이미 작성한 현장도 모두 다시 작성합니다. ':'새로 넣었거나 자료가 바뀐 현장만 작성합니다. ')+'이전 작성본은 작성 결과 폴더에 그대로 남습니다.','자동실행'))return;
        const out=await post('/api/forms333/run',{mode:id||'',force});
        if(out.status)forms=out.status;
        toast('자동실행을 시작했습니다. 현황표에서 진행 상태를 볼 수 있습니다.');
        render();setTimeout(()=>load().catch(()=>{}),2500);return;
      }
      if(op==='skeleton'){
        const out=await post('/api/forms333/skeleton',{});
        if(out.status)forms=out.status;
        toast(out.made?.length?'기본 폴더 '+out.made.length+'개를 만들었습니다.':'기본 폴더가 이미 있습니다.');
        render();return;
      }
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
      if(op==='formdir'){
        const [mode,...rest]=String(id).split('/');
        await post('/api/forms333/open',{kind:'form',mode,name:rest.join('/')});
        forms=await api('/api/forms333/board').catch(()=>forms);
        render();return;
      }
      if(op==='repdf'){
        toast('PDF를 다시 만들고 있습니다.');
        await post('/api/forms333/pdf',{id});
        forms=await api('/api/forms333/board').catch(()=>forms);
        toast('PDF를 만들었습니다.');
        render();return;
      }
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
      if(op==='edit')return edit(s.jobs.find(j=>j.id===id));
      if(op==='result'){
        const r=s.runs.find(x=>x.id===id);
        const d=r?.data;
        const lines=d?[d.title,d.asof,...d.lines,...d.issues,...d.sources,r?.ai,r?.aiPending?'AI 요약 대기':'']:[r?.note];
        return modal({title:clean(r.name),wide:true,html:'<pre class="ac-result">'+esc(lines.filter(Boolean).map(clean).join('\n'))+'</pre>',buttons:[
          {label:'닫기',cls:'sub'},...(r?.path?[{label:'결과 파일 열기',run:()=>post(endpoint,{op:'open',id})}]:[])]});
      }
      if(op==='stop'&&!await confirmBox('예약 업무를 모두 끕니다. 서류 자동작성과 자료 갱신 설정은 유지됩니다.','전체 중지',true))return;
      await act({op,id,actor:id});
    }catch(x){toast(x.message,'bad');}finally{b.disabled=false;}
  }
  return {load};
})();
page('automation',{el:'pageAutomation',title:'자동화 센터',sub:'서류 자동작성 · 현황표 · 예약 업무',icon:'calendar',load:Center34.load});

