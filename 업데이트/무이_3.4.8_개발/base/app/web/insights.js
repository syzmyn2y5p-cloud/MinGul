// 기준이 다른 신청 중량·계근·계약을 별도로 표시한다. 표와 같은 필터 결과 전체를 넘겨받는다.
const Insights = (() => {
  const vendor = row => row.vendor || row.applicant || '업체 미지정';
  const year = r => RecordYears.year(r) ? String(RecordYears.year(r))+'년' : '연도 미상';
  const month = r => {
    const hit=String(r.date || '').trim().match(/^((?:19|20)\d\d)[.\-\/년\s]*\s*(1[0-2]|0?[1-9])(?=\D|$|\d\d$)/);
    return hit ? hit[1]+'.'+hit[2].padStart(2,'0') : '월 미상';
  };
  function buckets(rows, key, read, byDate=false) {
    const groups=new Map();
    for (const row of rows) {
      const name=key(row) || '미기재';
      const value=read(row);
      if (!Number.isFinite(value)) continue;
      const current=groups.get(name) || {label:name, count:0, total:0};
      current.count++;
      current.total+=value;
      groups.set(name,current);
    }
    return Array.from(groups.values()).sort((a,b) =>
      (byDate ? 0 : b.total-a.total) || a.label.localeCompare(b.label,'ko',{numeric:true}));
  }
  function series(title,unit,digits,items,color,action='') {
    const max=Math.max(0,...items.map(x=>x.total)), min=Math.min(0,...items.map(x=>x.total));
    const span=max-min || 1;
    const tag=action==='filter'?'button':'div';
    const sum=items.reduce((a,b)=>a+b.total,0);
    // 같은 지표의 수치 열 너비를 통일해 모든 막대가 한 축을 사용하도록 한다.
    const chars=items.reduce((n,x)=>Math.max(n,nf(x.total,digits).length),5);
    const lines=items.map((x,index)=>{
      const link=tag==='button'?' type="button" data-pick="'+esc(x.label)+'" title="'+esc(x.label+' 내역 보기')+'"':'';
      const left=(Math.min(0,x.total)-min)/span*100;
      const width=Math.min(100-left,Math.abs(x.total)/span*100);
      const tone=x.total<0?'var(--c-neg)':(action==='contract'?'var(--c'+(index%6+1)+')':'var(--ix-color)');
      return '<'+tag+' class="ix-line"'+link+'><span>'+esc(x.label)+'</span>'+
        '<svg class="ix-rail" width="100%" height="10" aria-hidden="true" focusable="false">'+
        '<rect width="100%" height="100%" rx="4" fill="var(--c-track)"/>'+
        '<rect x="'+left+'%" width="'+width+'%" height="100%" rx="4" fill="'+tone+'"/></svg>'+
        '<strong>'+nf(x.total,digits)+'</strong></'+tag+'>';
    }).join('');
    return '<article class="ix-series" style="--ix-color:var(--slice'+color+');--ix-width:'+(chars+1)+'ch">'+
      '<header><h3>'+esc(title)+' <small>('+esc(unit)+')</small></h3><b>'+(items.length?nf(sum,digits):'—')+'</b></header>'+
      '<div class="ix-lines"'+(items.length>5?' tabindex="0"':'')+' aria-label="'+esc(title)+'">'+
      (lines||'<p class="note">집계할 값이 없습니다.</p>')+'</div></article>';
  }
  function choices(parent,group,labels,selected,pick) {
    parent.innerHTML=labels.map(([key,label])=>'<button type="button" data-ix="'+key+'" aria-pressed="'+(key===selected)+'">'+label+'</button>').join('');
    parent.setAttribute('role','group');
    parent.setAttribute('aria-label',group);
    parent.querySelectorAll('button').forEach(btn=>btn.onclick=()=>{
      pick(btn.dataset.ix);
      parent.querySelector('[data-ix="'+btn.dataset.ix+'"]')?.focus({preventScroll:true});
    });
  }
  let statGroup='vendor', statMode='weight', ctGroup='buyer', ctMeasure='quantity';
  function stats(rs) {
    const panel=$('#stGraph');
    panel.hidden=!rs.length;
    if (!rs.length) { panel.replaceChildren(); return; }
    const rows=rs.filter(r=>!r.excludedReason);
    const group={vendor,month,year}[statGroup];
    const byDate=statGroup!=='vendor';
    const toggle=statGroup!=='month';
    const data=statMode==='weight' ?
      [['수집 신청 중량','t',2,r=>r.totalT,1,'수집허가 신청'],['증명 계근 합계','t',2,r=>r.weighT,2,'증명신청']] :
      statMode==='count' ?
      [['수집허가 신청','건',0,()=>1,1,'수집허가 신청'],['증명 신청','건',0,()=>1,2,'증명신청']] :
      [['벌채 면적','㎡',2,r=>r.areaM2,3,'수집허가 신청'],['수집 재적','㎥',2,r=>r.volume,4,'수집허가 신청']];
    const kind=$('#stKind').value;
    const plots=data.filter(d=>!kind||kind===d[5]).map(([label,unit,digits,read,color,k])=>{
      const values=buckets(rows.filter(r=>r.kind===k),group,read,byDate);
      return series(label,unit,digits,values,color,toggle?'filter':'');
    }).join('');
    panel.innerHTML='<div class="ix-head"><div class="ix-opts" id="stGroups"></div><div class="ix-opts" id="stMeasures"></div></div>'+
      '<div class="ix-charts">'+plots+'</div><footer>집계 대상 '+nf(rows.length)+'건 · 값이 없는 항목은 합산에서 제외합니다.'+
      (toggle?' 막대나 이름을 누르면 해당 내역을 볼 수 있습니다.':' 접수일·작성일 기준이며 저장일로 분류한 자료도 포함합니다.')+'</footer>';
    choices($('#stGroups'),'통계 구분',[['vendor','업체별'],['month','월별'],['year','연도별']],statGroup,k=>{statGroup=k; stats(rs);});
    const modes=[['weight','중량'],['count','건수']];
    if(kind!=='증명신청') modes.push(['land','면적·재적']);
    choices($('#stMeasures'),'통계 지표',modes,statMode,k=>{statMode=k; stats(rs);});
    panel.querySelectorAll('button[data-pick]').forEach(b=>b.onclick=()=>{
      if(statGroup==='vendor') $('#stVendor').value=b.dataset.pick;
      else $('#stYear').value=b.dataset.pick==='연도 미상'?'unknown':b.dataset.pick.slice(0,4);
      drawStats();
      $('#stCaption').scrollIntoView({block:'center'});
    });
  }
  function drawSites(rs){
    if($('#stKind').value==='증명신청' && statMode==='land') statMode='weight';
    stats(rs);
  }
  function contracts(rows) {
    const panel=$('#deskVisual');
    if(!panel)return;
    const active=rows.filter(r=>r.counted===true);
    panel.hidden=!active.length;
    if(!active.length){ panel.replaceChildren();return; }
    const read=ctMeasure==='quantity'?r=>r.tons:r=>r.details?.['VAT 포함 계약액(원)'];
    const key=ctGroup==='buyer' ? r=>r.details?.['발주처'] : r=>r.details?.['계약자']||r.company;
    const money=ctMeasure==='amount';
    const values=buckets(active,key,read);
    const known=active.filter(r=>Number.isFinite(read(r))).length;
    panel.innerHTML='<div class="ix-head"><div class="ix-opts" id="ctGroups"></div><div class="ix-opts" id="ctMeasures"></div></div>'+
       series(money?'계약금액 · 부가세 포함':'계약 수량',money?'원':'t',money?0:2,values,money?2:1,'contract')+
       '<footer>공급 원계약 '+nf(active.length)+'건 중 '+nf(known)+'건 집계 · 계획·견적과 참고 자료는 제외합니다.</footer>';
    choices($('#ctGroups'),'계약 구분',[['buyer','발주처별'],['contractor','계약자별']],ctGroup,k=>{ctGroup=k;contracts(rows);});
    choices($('#ctMeasures'),'계약 기준',[['quantity','수량'],['amount','계약금액']],ctMeasure,k=>{ctMeasure=k;contracts(rows);});
  }
  function media(result){
    const c=result.verify?.mediaCounts;
    if(!c)return '';
    const entry=(label,value,unit)=>'<span>'+label+' <b>'+ (Number.isInteger(value) ? nf(value)+unit : '—')+'</b></span>';
    const parts = result.verify.photoStages;
    const photos = parts ? entry('반출 전',parts.before||0,'장')+entry('반출 후',parts.after||0,'장')+
      (parts.unknown?entry('시점 확인',parts.unknown,'장'):'') : entry('현장 사진',c.photo,'장');
    return '<div class="ix-media">'+entry('세금계산서',c.taxInvoice,'장')+photos+
       entry('양식 내 직인·그림',c.seals,'개')+'</div>';
  }
  return {drawSites,contracts,media};
})();
