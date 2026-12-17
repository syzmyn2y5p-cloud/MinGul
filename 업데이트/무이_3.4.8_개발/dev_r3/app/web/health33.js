// 3.3 · PC별 설정과 진단. 사용자 문서, 파일 경로, 모델 입력은 보고서에 담지 않는다.
(() => {
  'use strict';
  const endpoint='/api/care33';
  const areaNames={server:'앱',backup:'백업',alerts:'일정 알림',database:'데이터베이스',
                   hotkey:'단축키',settings:'설정',folder:'보관함',worker:'자동 작업'};
  function action(key,label,symbol='',primary=false){
    return '<button type="button" data-care="'+key+'" class="hc33-action'+(primary?' hc33-primary':'')+'">'+
      (symbol?icon(symbol):'')+esc(label)+'</button>';
  }

  function setting(name,art,label,note,value){
    return '<div class="hc33-row"><div class="hc33-label">'+icon(art)+'<div><b>'+esc(label)+
      '</b><p>'+esc(note)+'</p></div></div><button type="button" role="switch" data-care="'+name+
      '" aria-checked="'+Boolean(value)+'" aria-label="'+esc(label)+'"><i aria-hidden="true"></i>'+
      (value?'켬':'끔')+'</button></div>';
  }

  function metric(label,value,art,kind=''){
    return '<div class="hc33-stat '+kind+'"><span>'+icon(art)+esc(label)+'</span><strong>'+
      esc(value==null?'확인 필요':value)+'</strong></div>';
  }

  function report(s){
    const blob=new Blob(['\ufeff',String(s.reportText||'').replace(/\r?\n/g,'\r\n')+'\r\n'],
      {type:'text/plain;charset=utf-8'});
    const url=URL.createObjectURL(blob),a=document.createElement('a');
    a.href=url;
    a.download='에코에너지원_진단_'+String(s.checked||'').replace(/\D/g,'').slice(0,14)+'.txt';
    document.body.append(a);a.click();a.remove();
    setTimeout(()=>URL.revokeObjectURL(url),15000);
  }

  function detail(s){
    const list=(s.errors||[]).slice(0,20);
    const lines=list.map(row=>'<li><time>'+esc(row.time)+'</time><span>'+esc(areaNames[row.area]||'앱')+
      '</span><strong>'+esc(row.code)+'</strong></li>').join('');
    return '<div class="hc33-block"><div class="hc33-head"><div><h3>최근 오류 '+list.length+'건</h3>'+
      '<p>오류 발생 시각과 종류만 기록합니다. 진단 파일은 이 PC에 저장됩니다.</p></div>'+
      action('download','진단 보고서 저장','download')+'</div>'+
      (list.length?'<ol class="hc33-log">'+lines+'</ol>':'<p class="hc33-empty">최근 기록된 오류가 없습니다.</p>')+
      '<details><summary>저장할 내용 미리보기</summary><pre>'+esc(s.reportText)+'</pre></details></div>';
  }

  function recovery(s){
    return '<div class="hc33-block"><div class="hc33-head"><div><h3>안전한 복구 순서</h3>'+
      '<p>이 PC의 같은 Windows 사용자로 복구하세요. 백업은 사용자 계정으로 암호화됩니다.</p></div></div>'+
      '<ol class="hc33-steps"><li><b>현재 상태 보존</b>작성 중인 업무를 먼저 저장하고 복구할 날짜의 백업 폴더를 별도로 보관합니다.</li>'+
      '<li><b>새 폴더에 복원</b>담당자가 복구 함수로 암호를 풀고 각 파일의 지문과 DB 무결성을 검사합니다. 원본 보관함은 덮어쓰지 않습니다.</li>'+
      '<li><b>확인 후 반영</b>날짜와 건수, 변경 이력, 금액을 비교한 뒤 승인된 항목만 반영합니다. 프로그램 버전 복구는 별도입니다.</li></ol>'+
      '<details><summary>저장 위치와 백업 범위</summary><p>설정, 입고·운영 원장, 업무 기록, 보고 메모, 통합 업무실 DB 등 현재 있는 핵심 파일을 보관합니다. 원본 문서, 출력물, 첨부 사진, 잠금 정보와 모델은 포함되지 않습니다.</p>'+
      '<p>백업한 날짜 기준 최근 14일분을 보관합니다. 각 폴더의 암호화 파일과 목록을 함께 보관하세요.</p>'+
      '<div class="hc33-path">'+esc(s.backupPath)+'</div><p>관리자 복구 함수</p>'+
      '<code>care33.restore_to(STORE.root, 백업폴더이름, 새폴더경로)</code></details></div>';
  }

  function paint(s,tab){
    const active=s.hotkey?' · '+(s.hotkeyMessage||'등록 확인 중'):'';
    const waiting=s.backupState==='백업 중';
    const choices=[['basic','자동화 설정'],['details','오류 보고'],['restore','복구 안내']];
    const menu=choices.map(([key,label])=>'<button type="button" data-care="'+key+
      '" aria-pressed="'+(tab===key)+'">'+label+'</button>').join('');
    const issue=v=>/필요|오류|부족/.test(v||'')?'hc33-issue':'';
    const prefs='<div class="hc33-block">'+
      setting('notifications','calendar','Windows 마감 알림','오전 9시부터 오후 8시 전까지 D-7·3·1과 당일에 건수만 알립니다. Windows 알림 설정에 따라 표시 여부가 달라집니다.',s.notifications)+
      setting('hotkey','search','전역 검색 단축키','통합관리 실행 중 다른 프로그램에서도 Ctrl + Alt + F8로 검색을 열 수 있습니다.'+active,s.hotkey)+
      setting('backup','archive','하루 한 번 자동 백업','하루 첫 실행 시 핵심 데이터와 설정을 이 PC에 암호화해 저장합니다.',s.backup)+
      '<p class="hc33-note">'+icon('info')+'<span>'+(s.background?
        '창을 닫아도 자료 자동 갱신이 켜져 있으면 이 로그인 세션에서 알림과 백업을 확인합니다. PC를 다시 시작하면 통합관리를 한 번 열어 주세요.':
        '자료 자동 갱신이 꺼져 있어 창을 닫으면 알림과 백업도 멈춥니다.')+'</span></p></div>';
    return '<div class="hc33-head"><div><h2>시스템 점검</h2><p>'+esc(s.checked)+' 기준</p></div>'+
      action('reload','다시 검사','undo')+'</div>'+
      '<div class="hc33-grid">'+metric('보관함',s.storeState,'folder',issue(s.storeState))+
      metric('데이터베이스',s.dbState,'table',issue(s.dbState))+
      metric('Gemma 4',s.modelState,'message',issue(s.modelState))+
      metric('남은 저장 공간',s.freeGB==null?'확인 필요':Number(s.freeGB).toLocaleString('ko-KR')+' GiB','screen',
             s.freeGB==null||Number(s.freeGB)<1?'hc33-issue':'')+'</div>'+
      '<div class="hc33-head hc33-copy '+issue(s.backupState)+'"><div><strong>'+icon('lock')+esc(s.backupState)+'</strong><p>'+
      (s.lastBackup?'최근 저장 '+esc(s.lastBackup)+' · '+esc(s.backupFiles)+'개 파일':'저장된 백업이 없습니다.')+'</p></div>'+
      (waiting?'<span role="status">저장 확인 중…</span>':action('runBackup','지금 백업','archive',true))+'</div>'+
      '<div class="hc33-menu" role="group" aria-label="시스템 관리 항목">'+menu+'</div>'+
      (tab==='restore'?recovery(s):tab==='details'?detail(s):prefs)+
      '<div class="hc33-notice" aria-live="polite"></div>';
  }

  async function render(host){
    if(!host||typeof host.replaceChildren!=='function')return;
    const node=document.createElement('section');
    node.className='hc33';
    node.setAttribute('aria-label','에코에너지원 PC 관리');
    node.textContent='현재 PC 상태 확인 중…';
    host.replaceChildren(node);
    let state=null, tab='basic', busy=false,timer;
    const current=()=>node.parentNode===host;
    const rerender=(focus)=>{
      if(!current())return;
      node.innerHTML=paint(state,tab);
      if(focus)node.querySelector('[data-care="'+focus+'"]')?.focus({preventScroll:true});
    };
    async function update(changes={},focus='',attempts=0){
      if(busy||!current())return;
      clearTimeout(timer);
      busy=true;
      node.setAttribute('aria-busy','true');
      const writing=Object.keys(changes).length>0;
      try{
        const s=writing?await post(endpoint,changes):await api(endpoint);
        if(!current())return;
        state=s;
        rerender(focus);
        const again=changes.hotkey===true||changes.runBackup||s.backupState==='백업 중'||s.hotkeyMessage==='등록 중';
        if(again&&attempts<12){
          timer=setTimeout(()=>{
            if(current()&&node.isConnected&&!node.closest('[inert]'))update({},'',attempts+1);
          },attempts?1600:650);
        }
        if(writing)node.querySelector('.hc33-notice').textContent=changes.runBackup?'백업을 요청했습니다.':'이 PC에 설정을 저장했습니다.';
      }catch(e){
        if(!current())return;
        if(!state)node.innerHTML='<div class="hc33-head"><div class="hc33-notice" role="alert"></div>'+action('reload','다시 검사','undo')+'</div>';
        node.querySelector('.hc33-notice').textContent=writing?'저장 여부를 확인할 수 없습니다. 다시 검사해 주세요.':'PC 상태를 확인할 수 없습니다. 잠금과 앱 연결을 확인하세요.';
      }finally{
        busy=false;
        node.removeAttribute('aria-busy');
      }
    }
    node.addEventListener('click',event=>{
      const button=event.target.closest('button[data-care]');
      if(!button||!node.contains(button)||busy||node.closest('[inert]'))return;
      const key=button.dataset.care;
      if(key==='reload'){update({},key);return}
      if(!state)return;
      if(['basic','details','restore'].includes(key)){tab=key;rerender(key);return}
      if(key==='download'){report(state);return}
      if(key==='runBackup'){update({runBackup:true},'');return}
      if(['notifications','hotkey','backup'].includes(key))update({[key]:!state[key]},key);
    });
    await update();
  }

  window.health33={render};
})();
