(() => {
'use strict';
const url='/api/bids332', titles={bid:'입찰',award:'낙찰',pending:'결과 확인'};
const blank={year:'2026',buyer:'',status:'',q:'',rank:'',site:''};
let state={...blank,view:'bid'},serial=0,data,root;
const E=v=>esc(v??'');
const num=v=>v==null||v===''?'—':Number(v).toLocaleString('ko-KR',{maximumFractionDigits:6});
const amount=(v,u='')=>v==null?'':num(v)+(u?' '+u:'');
const rank=r=>r.rank?r.rank+'순위':r.status==='유찰'?'—':'순위 미확인';
const op=(v,label,sel)=>'<option value="'+E(v)+'"'+(String(v)===String(sel)?' selected':'')+'>'+E(label)+'</option>';
const opts=(a,s)=>a.map(x=>op(x,x,s)).join('');
const ranks=s=>[1,2,3].map(i=>op(i,i+'순위',s)).join('');
const label=r=>[r.round,r.notice].filter(Boolean).join(' · ');
const siteLinks=()=>'<div class="bid-lookup"><a class="btn sub small" href="https://srm.kepco.net/" target="_blank" rel="noopener noreferrer">한전 전자조달 ↗</a><a class="btn sub small" href="https://www.igunsul.net/nbbs-pur" target="_blank" rel="noopener noreferrer">아이건설넷 물품 낙찰 ↗</a></div>';
const srcButton=id=>'<a class="btn sub small" href="'+url+'-source?id='+encodeURIComponent(id)+'">'+icon('download')+'원본 받기</a>';
const pageId=view=>view==='bid'?'bids332':'awards332';
const switchTo=(view,query={})=>go(pageId(view),{view,...query});
function resultSeed(r){
 const blankResult={year:r.year,buyer:r.buyer,notice:r.notice,item:r.item,round:r.round,origin:r.origin,
   qtyUnit:r.qtyUnit,bidDate:r.bidDate,bidDeadline:r.bidDeadline,bidId:r.bidId||r.id,vat:'미확인'};
 return blankResult;
}
function details(r){
 if(r.virtual)return edit(null,false,{...resultSeed(r),status:'결과 미확인'});
 const bid=state.view==='bid',u=r.qtyUnit,ev=r.original||r;
 const fact=(k,v)=>v==null||v===''?'':'<div><dt>'+E(k)+'</dt><dd>'+E(v)+'</dd></div>';
 const facts=[fact('공고번호',r.notice),fact('품목',[r.item,r.origin].filter(Boolean).join(' · ')),
   fact('마감일',r.bidDeadline),fact('입찰일',r.bidDate),fact('공고 수량',amount(r.noticeQty,u)),
   fact('입찰 수량',amount(ev.bidQty,u)),fact('구분',r.status)];
 if(!bid)facts.push(fact('연결 공고',r.linkedNotice),fact('순위',rank(r)),fact('업체',r.winner),fact('낙찰일',r.awardDate),
   fact('수량',amount(r.qty,u)),fact('단가',amount(r.price,'원/'+u)),fact('금액',amount(r.amount,'원')),fact('부가세',r.vat),
   fact('한전 전자조달',r.kepco),fact('아이건설넷',r.igunsul),fact('계약번호',ev.contractNo),fact('계약일',ev.contractDate),
   fact('표준계약서 단가',amount(ev.contractPrice,'원/'+u)),fact('계약서 금액',amount(ev.contractAmount,'원')));
 const other=(ev.evidence||[]).map((v,i)=>'<div class="bid-ref"><span>'+E(v.source)+'<small>'+E(v.ref)+'</small></span>'+(v.download?srcButton(r.id+'~'+i):'')+'</div>').join('');
 const buttons=[{label:'닫기',cls:'sub'},{label:'수정',run:()=>edit(r,bid)}];
 if(bid&&r.status==='공고')buttons.push({label:'낙찰 등록',run:()=>edit(null,false,resultSeed(r))});
 modal({title:r.buyer+' · '+label(r),buttons,html:'<div class="bid-info"><dl class="bid-facts">'+facts.join('')+'</dl>'+
  (ev.priceFormula?'<p class="bid-formula">정산 단가 산식　'+E(ev.priceFormula)+'</p>':'')+
  (r.note?'<p>'+E(r.note)+'</p>':'')+
  (r.stale?'<p class="bd-warn">원본 위치 또는 내용이 바뀌었습니다. 낙찰 합계에서 제외했습니다.</p>':'')+
  (r.original?'<p>수정 전 원본　'+E([label(ev),ev.winner||ev.status,amount(ev.qty,ev.qtyUnit),amount(ev.price,'원/'+ev.qtyUnit)].filter(Boolean).join(' · '))+'</p>':'')+
  '<h4>근거 자료</h4><div class="bid-ref"><span>'+E(r.source||'미확인')+'<small>'+E([r.sourceDate,r.ref].filter(Boolean).join(' · '))+'</small></span>'+
  (r.download?srcButton(r.id):'')+(ev.url?'<a class="btn sub small" href="'+E(ev.url)+'" target="_blank" rel="noopener noreferrer">공고 보기 ↗</a>':'')+'</div>'+
  (r.original?'<p>기존 근거　'+E([ev.source,ev.ref].filter(Boolean).join(' · '))+'</p>':'')+other+'</div>'});
}
// 원 단위 반올림을 서버의 Decimal 연산과 일치시킨다.
function calc(q,p){
 const fixed=x=>{x=String(x).replaceAll(',','').trim();if(!/^\d{1,11}(?:\.\d{1,6})?$/.test(x))return null;
  const [a,b='']=x.split('.');return BigInt(a+b.padEnd(6,'0'))};
 const a=fixed(q),b=fixed(p);
 return a&&b?String((a*b+500000000000n)/1000000000000n):'';
}
function edit(r=null,bid=false,seed={}){
 const def={year:state.year,buyer:state.buyer||data.buyers[0],item:'목재펠릿',qtyUnit:'t',vat:'미확인',
   kepco:'미조회',igunsul:'미조회',status:bid?'공고':'낙찰',...seed,...(r||{})};
 const input=(k,text,type='text',max=90)=>'<label>'+text+'<input name="'+k+'" type="'+(type==='num'?'text':type)+'"'+
   (type==='num'?' inputmode="decimal"':'')+' maxlength="'+max+'" value="'+E(def[k])+'"></label>';
 const select=(k,text,a)=>'<label>'+text+'<select name="'+k+'">'+opts(a,def[k])+'</select></label>';
 const buttons=[{label:'취소',cls:'sub'}];
 if(r?.manual){
  const job=r.original?'restore':'delete',word=r.original?'원본 복원':'삭제';
  buttons.push({label:word,cls:'danger',run:async()=>{
   if(!await confirmBox(label(r)+' 기록을 '+word+'할까요?',word,true))return false;
   await post(url,{action:job,id:r.id,rev:r.rev});toast(word+' 완료');await load();
  }});
 }
 const save=next=>async ctx=>{
  const form=ctx.el.querySelector('.bid-fields');
  if(!form.reportValidity())return false;
  const row=Object.fromEntries(new FormData(form));
  if(!bid&&def.noticeQty!=null)row.noticeQty=def.noticeQty;
  if(next&&(!row.rank||Number(row.rank)>=3||row.status!=='낙찰')){ctx.msg('1·2순위 낙찰을 입력한 뒤 다음 순위를 추가하세요.');return false}
  if(row.status==='낙찰')delete row.amount;
  await post(url,{action:'save',id:r?.id,rev:r?.rev,row});
  toast((bid?'입찰 공고':row.status)+' 저장 완료');
  if(next){
    const copy={...row,rank:Number(row.rank)+1,winner:'',price:'',qty:'',amount:'',note:'',ref:'',kepco:'미조회',igunsul:'미조회'};
    await load();edit(null,false,copy);return;
  }
  switchTo(bid?'bid':row.status==='낙찰'?'award':'pending',{year:row.year});
 };
 if(!bid)buttons.push({label:'저장 후 다음 순위',cls:'sub',run:save(true)});
 buttons.push({label:'저장',run:save(false)});
 const link=bid?'':'<label class="bid-span">입찰 공고 연결<select name="bidId">'+op('','직접 입력',def.bidId)+
   data.notices.map(v=>op(v.id,v.buyer+' · '+label(v)+' · '+v.item,def.bidId)).join('')+'</select></label><p class="bid-span" data-connected></p>';
 const row=bid?input('noticeQty','공고 수량','num'):(
  '<label>순위<select name="rank">'+op('','순위 미확인',def.rank)+ranks(def.rank)+'</select></label>'+
  input('winner','업체명','text',150)+input('awardDate','낙찰일','date')+
  input('qty','수량','num')+input('price','단가 <span data-unit></span>','num')+input('amount','금액 (원)','num')+
  select('kepco','한전 전자조달',data.checks)+select('igunsul','아이건설넷',data.checks)+input('sourceDate','근거 일자','date')+
  '<div class="bid-span">'+siteLinks()+'<p>각 사이트에서 직접 확인한 결과를 선택하세요. 개찰 순위만 확인된 업체는 ‘개찰 참고’로 저장하세요.</p></div>');
 modal({wide:true,title:(bid?'입찰 공고':'낙찰 · 개찰 결과')+(r?' 수정':' 등록'),buttons,
  html:'<form class="bid-fields">'+link+select('buyer','발전사',data.buyers)+input('year','기준 연도','text',4)+
    select('status','구분',bid?['공고','공고안','취소']:data.resultStates)+input('round','회차')+input('notice','공고번호','text',100)+
    input('item','품목')+input('origin','품목 구분','text',80)+input('bidDeadline','마감일','date')+input('bidDate','입찰일','date')+
    select('qtyUnit','수량 단위',data.units)+select('vat','부가세',['미확인','포함','별도'])+row+
    input('source','근거 자료명','text',240)+input('ref','페이지·시트·셀 또는 주소','text',280)+(bid?input('sourceDate','근거 일자','date'):'')+
    '<label class="bid-span">비고<textarea rows="2" name="note" maxlength="950">'+E(def.note)+'</textarea></label>'+
    (bid?'':'<p class="bid-span">낙찰은 업체명·수량·단가·근거 자료명이 필요합니다. 수량 × 단가를 원 단위로 반올림합니다.</p>')+'</form>',
   onOpen:ctx=>{
    const f=ctx.el.querySelector('form'),e=f.elements;
    f.onsubmit=event=>event.preventDefault();
    if(bid)return;
    function showLink(copy){
     const p=data.notices.find(o=>o.id===e.bidId.value);
     const msg=f.querySelector('[data-connected]');
     msg.textContent=p?(p.results.length?'기등록　'+p.results.map(x=>rank(x)+' '+(x.winner||'')+' · '+x.status).join(' / '):'연결된 낙찰 결과가 없습니다.'):'';
     msg.hidden=!p;
     if(copy&&p&&!r)for(const name of ['year','buyer','notice','round','item','origin','bidDate','bidDeadline','qtyUnit'])e.namedItem(name).value=p[name]??'';
    }
    function update(){
     const win=e.status.value==='낙찰',failed=e.status.value==='유찰',pending=e.status.value==='결과 미확인';
     for(const k of ['rank','qty','price','winner','amount','awardDate']){
      const hidden=failed||(pending&&!['rank','winner'].includes(k));
      e[k].disabled=hidden;e[k].closest('label').hidden=hidden;
     }
     e.amount.readOnly=win;
     if(win)e.amount.value=calc(e.qty.value,e.price.value);
     f.querySelector('[data-unit]').textContent='(원/'+e.qtyUnit.value+')';
     ctx.el.querySelectorAll('footer button').forEach(b=>{if(b.textContent==='저장 후 다음 순위')b.hidden=!(win&&['1','2'].includes(e.rank.value))});
    }
    e.bidId.onchange=()=>{showLink(true);update()};
    f.addEventListener('input',update);f.addEventListener('change',update);showLink(false);update();
   }
 });
}


function bars(rows){
 const lines=data.units.map(unit=>{
  const a=rows.filter(r=>r.included&&r.qtyUnit===unit).sort((a,b)=>b.qty-a.qty);
  if(!a.length)return '';
  const max=Math.max(...a.map(r=>r.qty));
  return '<div class="bid-chart"><header><h3>업체별 낙찰 수량</h3><span>단위 '+E(unit)+'</span></header><div class="bid-bars">'+
   a.map(r=>'<button type="button" data-row="'+E(r.id)+'"><span>'+E([r.round||r.notice,rank(r),r.winner].join(' · '))+'</span><i><i style="width:'+100*r.qty/max+'%"></i></i><b>'+num(r.qty)+'</b></button>').join('')+'</div></div>';
 });return lines.join('');
}
function draw(d){
 const rows=d.rows,view=state.view,bid=view==='bid',award=view==='award';
 const filters=new URLSearchParams(state).toString();
 const summary=(title,note,value)=>'<div class="bd-summary"><strong>'+E(title)+'</strong><span>'+E(note)+'</span><b>'+E(value)+'</b></div>';
 const metric=g=>summary(g.name,'낙찰 '+g.count+'건',Object.entries(g.totals).map(([k,v])=>num(v)+' '+k).join(' · ')||'—');
 const totals=award?d.groups.filter(g=>!state.buyer||state.buyer===g.name).map(metric).join('')+summary('순위 미확인','낙찰 기록 중',rows.filter(r=>!r.rank).length+'건'):
  bid?summary('공고','조회 내역',rows.filter(r=>r.status==='공고').length+'건')+summary('공고안','검토 중',rows.filter(r=>r.status==='공고안').length+'건')+
    summary('결과 연결 전','공고 기준',rows.filter(r=>r.status==='공고'&&!r.results.length).length+'건'):
    summary('결과 미확인','공고 또는 등록 기록',rows.filter(r=>r.status==='결과 미확인'||r.stale).length+'건')+
    summary('조회 제한·결과 없음','한전 또는 아이건설넷',rows.filter(r=>[r.kepco,r.igunsul].some(v=>!['확인','미조회'].includes(v))).length+'건')+
    summary('유찰·미낙찰','별도 보관',rows.filter(r=>['유찰','미낙찰'].includes(r.status)).length+'건');
 const badge=(text,css)=>'<span class="bid-badge '+css+'">'+E(text)+'</span>';
 const item=r=>{
   const id=E(r.id),btn='<button type="button" class="btn sub small" data-row="'+id+'">'+(r.virtual?'결과 기록':r.conflict?'근거 확인':'상세')+'</button>';
   const head='<tr><td><button type="button" data-row="'+id+'" class="bd-detail">'+E(r.round||r.notice)+'</button><small>'+E(r.buyer)+'</small>'+
     (r.notice?'<button class="bd-copy" type="button" data-copy="'+E(r.notice)+'" title="공고번호 복사">'+E(r.notice)+' · 복사</button>':'')+'</td>';
   if(bid)return head+'<td>'+badge(r.status,'bd-blue')+'</td><td>'+E(r.item)+'<small>'+E(r.origin)+'</small></td><td>'+E(r.bidDeadline||'—')+
     '</td><td>'+E(r.bidDate||'—')+'</td><td class="bn">'+E(amount(r.noticeQty,r.qtyUnit)||'—')+'</td><td>'+btn+
     (r.status==='공고'?'<button type="button" class="btn sub small" data-result="'+id+'">결과 등록</button><small>연결 '+r.results.length+'건</small>':'')+'</td></tr>';
   const status=r.stale?'원본 확인':r.status;
   return head+'<td>'+badge(status,r.included?'bd-blue':'bd-warn')+'<small>'+E(rank(r))+'</small></td>'+
      '<td>'+E(r.winner||'—')+'<small>'+E(r.item)+'</small></td><td class="bn">'+E(amount(r.qty,r.qtyUnit)||'—')+'</td>'+
      '<td class="bn">'+E(amount(r.price,'원/'+r.qtyUnit)||'—')+'<small>'+(r.price?'VAT '+E(r.vat):'')+'</small></td>'+
      '<td>'+E(r.kepco)+'<small>'+E(r.igunsul)+'</small></td><td>'+E(r.reason)+'<small>'+E(r.awardDate)+'</small></td><td>'+btn+'</td></tr>';
 };
 const sub=bid?'공고 수량은 재공고와 분할 낙찰이 있어 합산하지 않습니다.':award?'확인된 낙찰 수량만 단위별로 집계합니다. 순위를 모르면 미확인으로 남깁니다.':'미연결 공고와 개찰 참고·유찰·근거 보완 건입니다. 낙찰 수량에는 포함하지 않습니다.';
 root.innerHTML='<div class="bid-head"><div><h2>'+d.year+'년 발전사 '+titles[view]+'</h2><p>'+sub+'</p></div>'+
  '<div class="bid-acts"><a class="btn sub" href="'+url+'.xlsx?'+E(filters)+'">'+icon('download')+titles[view]+' 엑셀</a>'+
  '<button type="button" class="btn" data-new>'+icon('plus')+(bid?'입찰 등록':award?'낙찰 등록':'결과 기록')+'</button></div></div>'+
  '<div class="bid-switch"><div role="group" aria-label="발전사 자료 분류">'+Object.keys(titles).map(v=>'<button type="button" data-view="'+v+'" aria-pressed="'+(v===view)+'">'+titles[v]+' <b>'+d.counts[v]+'</b></button>').join('')+'</div>'+siteLinks()+'</div>'+
  '<form class="bid-filter"><select aria-label="기준 연도" name="year">'+d.years.map(y=>op(y,y+'년',state.year)).join('')+'</select>'+
  '<select aria-label="발전사" name="buyer">'+op('','전체 발전사',state.buyer)+opts(d.buyers,state.buyer)+'</select>'+
  (view==='award'?'<select aria-label="순위" name="rank">'+op('','전체 순위',state.rank)+ranks(state.rank)+op('unknown','순위 미확인',state.rank)+'</select>':
   '<select aria-label="구분" name="status">'+op('','전체 구분',state.status)+opts(d.status,state.status)+'</select>')+
  '<input type="search" name="q" maxlength="100" aria-label="입찰 검색" placeholder="회차·공고번호·업체 검색" value="'+E(state.q)+'"><button class="btn sub" type="submit">'+icon('search')+'조회</button>'+
  (bid?'':'<label class="bd-site">사이트별 기록 <select name="site" aria-label="조회 기록">'+op('','전체',state.site)+opts(d.checks,state.site)+'</select> 한전·아이건설넷에서 조회한 뒤 이곳에 직접 입력한 결과입니다.</label>')+
  '</form><div class="bid-totals">'+totals+'</div>'+
  '<div class="bid-table"><table><thead><tr><th>회차 · 발전사</th>'+(bid?'<th>구분</th><th>품목</th><th>마감일</th><th>입찰일</th><th>공고 수량</th><th>관리</th>':
   '<th>구분 · 순위</th><th>업체 · 품목</th><th>수량</th><th>단가</th><th>한전<br>아이건설넷</th><th>근거</th><th>관리</th>')+'</tr></thead><tbody>'+
  (rows.map(item).join('')||'<tr><td colspan="'+(bid?7:8)+'">조회 조건에 맞는 자료가 없습니다.</td></tr>')+'</tbody></table></div>'+
  '<p class="bd-note">공고번호를 눌러 복사한 뒤 해당 사이트에서 조회하세요. ‘미조회’는 조회 이력이 없다는 뜻입니다. ‘—’는 미확인 또는 해당 없음입니다.</p>'+
  (award?bars(rows):'');
 const form=root.querySelector('form');
 form.onsubmit=e=>{e.preventDefault();state={...blank,view,...Object.fromEntries(new FormData(form))};load().catch(e=>showErr(e.message))};
 form.querySelectorAll('select').forEach(x=>x.onchange=()=>form.requestSubmit());
 form.elements.q.onsearch=()=>form.requestSubmit();
 root.querySelector('[data-new]').onclick=()=>edit(null,bid,view==='pending'?{status:'결과 미확인'}:{});
 root.querySelectorAll('[data-row]').forEach(b=>b.onclick=()=>details(rows.find(r=>r.id===b.dataset.row)));
 root.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>switchTo(b.dataset.view,{year:state.year,buyer:state.buyer}));
 root.querySelectorAll('[data-result]').forEach(b=>b.onclick=()=>edit(null,false,resultSeed(rows.find(r=>r.id===b.dataset.result))));
 root.querySelectorAll('[data-copy]').forEach(b=>b.onclick=async()=>{try{await navigator.clipboard.writeText(b.dataset.copy);toast('공고번호 복사 완료')}
   catch{modal({title:'공고번호 복사',html:'<input readonly value="'+E(b.dataset.copy)+'">',onOpen:ctx=>ctx.el.querySelector('input').select()})}});
}
async function load(){
 const id=++serial,target=pageId(state.view);
 const d=await api(url+'?'+new URLSearchParams(state),{cache:'no-store'});
 if(id!==serial||CUR!==target)return;
 data=d;root=document.getElementById(target);draw(d);
}
function openPage(view,arg={}){
 if(view==='bid'&&!arg?.view&&/^20\d{2}$/.test(arg?.year))return switchTo('award',arg);
 state={...blank,view:arg?.view==='pending'&&view==='award'?'pending':view,year:/^20\d{2}$/.test(arg?.year)?arg.year:state.year,
   buyer:arg?.buyer||'',q:/^SP\d{1,3}(?:-\d{1,2})?$/.test(arg?.round)?arg.round:''};
 return load();
}
page('bids332',{el:'pageBids332',title:'발전사 입찰',sub:'입찰 공고 · 품목 · 마감일',icon:'contract',load:arg=>openPage('bid',arg)});
page('awards332',{el:'pageAwards332',title:'발전사 낙찰',sub:'순위별 업체 · 수량 · 단가 · 조회 결과',icon:'contract',load:arg=>openPage('award',arg)});
})();

