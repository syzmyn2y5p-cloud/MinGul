// 현장별 최신 양식과 별도 작업 폴더. 기존 선택·입력값을 덮어쓰지 않는다.
const Live333=(()=>{
  let known=null, fetching=false, printing=false, started=false, failure='', changed=false;
  function batch(strict){
    if(MODE!=='cert')return '';
    const val=$('#batch').value;
    if(val!=='custom')return val;
    const n=$('#batchNumber').value.trim();
    if(/^[1-9]\d{0,3}$/.test(n) && Number(n)>=7)return n+'차';
    if(strict)throw Error('7차 이상은 7부터 9999까지 숫자로 입력하세요. 1~6차는 목록에서 선택하세요.');
    return '';
  }
  function invalidate(){
    LAST=null; RESULT=null;
    for(const id of ['previewCard','editCard','resultCard'])$('#'+id).classList.add('hidden');
    if(FILES.length)setStep(2);
  }
  function mode(){
    const custom=MODE==='cert' && $('#batch').value==='custom';
    $('#batchCustom').classList.toggle('hidden', !custom);
    if(!custom)$('#batchNumber').value='';
    $('#draftIn333').textContent=(MODE==='cert'?'증명신청':'수집신고')+' 입력 폴더 열기';
    paint();
  }
  function picker(c){
    const list=c?.choices||[];
    if(!list.length)return '';
    const pick=c.pick||'';
    const opts=['<option value="">자동 · 12번 폴더 최신 양식</option>'].concat(list.map(x=>
      `<option value="${esc(x.name)}"${x.name===pick?' selected':''}${x.ok||x.name===pick?'':' disabled'}>${esc(x.label)} · ${esc(x.modified)}${x.ok?'':' (양식 확인 필요)'}</option>`));
    return `<label class="tpl403">수집 양식<select id="tpl403" aria-label="수집 양식 선택">${opts.join('')}</select></label>`+
      '<button type="button" class="btn sub" id="tplOpen403">양식 폴더 열기</button>';
  }
  async function choose(name){
    const sel=$('#tpl403');
    if(sel)sel.disabled=true;
    showErr('');
    try{
      await post('/api/forms333/template',{name});
      await read();
      toast(name?'수집 양식을 바꿨습니다. 다음 작성부터 이 양식을 씁니다.':'수집 양식을 자동(12번 폴더 최신본)으로 되돌렸습니다.');
    }catch(err){showErr(formText(err.message));await read();}
    finally{const s=$('#tpl403');if(s)s.disabled=false;}
  }
  function paint(){
    const panel=$('#formSource333');
    if(!panel)return;
    const c=known?.collect, cert=MODE==='cert';
    const active=known?.samples?.filter(x=>!x.id.startsWith('등록:'))||[];
    const text=cert?
      (active.length ? '거래처별 양식 '+active.length+'개' : '증명 원본 폴더를 확인하세요.'):
      c?.error || (c ? (c.live?'12번 폴더':'내장 양식')+' · '+c.label : '');
    const warn=(!cert && c?.skipped?.length)?'최신본 구조 확인 필요 · '+c.skipped.join(' / '):'';
    const notes=[failure,warn,changed?'양식 변경됨 · 다음 작성부터 적용':''].filter(Boolean);
    // 4.0.3 밍굴: 수집 양식을 화면에서 고를 수 있게(자동 = 12번 폴더 최신본). 고르는 중에 목록이 다시 그려지지 않도록 바뀔 때만 그린다.
    const html=!known?'':cert?`<b>양식 자동 갱신</b> ${esc(text)}`:
      `${picker(c)}<b>지금 쓰는 양식</b> ${esc(text)}${c&&!c.error?(c.chosen?' · 직접 고름':' · 최신본 자동'):''}`+
      (notes.length?`<span>${esc(notes.join(' · '))}</span>`:'');
    if(panel.dataset.sig!==html){panel.innerHTML=html;panel.dataset.sig=html;}
    const q=known?.drafts;
    if(!q)return;
    $('#draftState333').textContent=q.active?'작성 중 · '+q.active:q.warning?'폴더 확인':q.waiting?'변경 감지 '+q.waiting+'건':q.enabled?'변경 감지 중':'';
    const list=(q.items||[]).filter(x=>x.mode===MODE);
    const downloads=x=>{
      const retry = `<button type="button" class="btn sub" data-retry333="${esc(x.name)}" data-draft-mode="${esc(x.mode)}" aria-label="${esc(x.name)} 다시 작성">다시 작성</button>`;
      if(!x.id) return `<div class="bar">${retry}</div>`;
      const base='/api/forms333/file?id='+encodeURIComponent(x.id)+'&kind=';
      return `<div class="bar"><a class="btn sub" href="${base}xlsx" download>엑셀 받기</a>${x.pdf?`<a class="btn sub" href="${base}pdf" download>PDF 받기</a>`:`<button type="button" class="btn sub" data-print333="${esc(x.id)}">PDF 다시 만들기</button>`}${retry}</div>`;
    };
    $('#draftLog333').innerHTML=(q.warning?`<p>${esc(q.warning)}</p>`:'')+list.map(x=>`<div class="draftLine333"><b>${esc(x.name)} · ${x.count}개</b><span>${esc(x.at)}　${esc(formText(x.message))}</span>${downloads(x)}</div>`).join('');
  }
  async function refresh(){
    if(fetching)return fetching;
    if(printing || !META || document.hidden || $('#lock')?.classList.contains('locked') || document.body.classList.contains('locked'))return;
    fetching=read();
    return fetching;
  }
  async function read(){
    try{
      const data=await api('/api/forms333');
      if(printing || !META || (BUSY && known))return;
      failure='';
      if(known?.revision!==data.revision){
        const cur=$('#sample').value;
        const gone=cur&&!data.samples.some(x=>x.id===cur);
        changed=!!known;
        META.samples=data.samples;
        fillSamples();
        if(gone){
          toast('선택했던 원본이 바뀌어 최신 양식을 자동으로 찾습니다.');
        }
      }
      known=data;
      paint();
    } catch(e){failure='양식 폴더 연결을 확인하세요.';paint();}
    finally{fetching=false;}
  }
  async function folder(kind){
    try{
      await post('/api/forms333/open',{kind});
      await refresh();
    }catch(e){showErr(e.message);}
  }
  function start(){
    if(started)return;
    started=true;
    $('#draftIn333').onclick=()=>folder(MODE);
    $('#draftOut333').onclick=()=>folder('result');
    const source=$('#formSource333');
    if(source){
      source.addEventListener('change',e=>{if(e.target.id==='tpl403')choose(e.target.value);});
      source.addEventListener('click',e=>{if(e.target.closest('#tplOpen403'))folder('template');});
    }
    $('#draftLog333').onclick=async e=>{
      const button=e.target.closest('[data-print333],[data-retry333]');
      if(!button||printing)return;
      const {retry333:name,draftMode:mode,print333:id}=button.dataset;
      const previous=button.textContent;
      button.disabled=true;printing=true;button.textContent=name?'다시 작성 중…':'PDF 만드는 중…';
      showErr('');
      try{
        if(name){
          const reply=await post('/api/forms333/retry',{mode,name});
          if(!reply?.ok)throw Error('다시 작성한 결과를 확인할 수 없습니다.');
          if(reply.status && known) {known.drafts=reply.status;paint();}
          toast(name+' 폴더의 자료로 다시 작성했습니다.');
        }else{
          await post('/api/forms333/pdf',{id});
          toast('PDF를 준비했습니다.');
        }
      }catch(err){showErr(formText(err.message));}
      finally{printing=false;button.disabled=false;button.textContent=previous;await refresh();}
    };
    const visible=()=>{if($('#pageNew')?.getClientRects().length)refresh();};
    window.addEventListener('focus',visible);
    document.addEventListener('visibilitychange',visible);
    setInterval(visible,30000);
    setTimeout(refresh,450);
  }
  return {start,mode,refresh,paint,batch,invalidate};
})();

