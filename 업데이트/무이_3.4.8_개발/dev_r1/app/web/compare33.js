/* 두 문서를 PC에서만 비교. 금액은 명시조건으로만 계산하고 원장에 쓰지 않는다. */
(() => {
'use strict';
const text=v=>String(v??'').replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';');
const input=(name,label,number=false)=>'<label>'+label+'<input name="'+name+'" maxlength="'+(number?24:180)+'" required '+(number?'inputmode="decimal"':'')+'></label>';
const select=(name,label,list)=>'<label>'+label+'<select required name="'+name+'"><option value="">선택</option>'+list.map(v=>'<option>'+v+'</option>').join('')+'</select></label>';
const table=(head,rows)=>'<div class="cmp-scroll"><table><thead><tr>'+head.map(h=>'<th>'+h+'</th>').join('')+'</tr></thead><tbody>'+rows.join('')+'</tbody></table></div>';
function lines(raw){
  let loc='',i=0,out=[];
  for(const s of raw.split(/\r?\n/)){
    const val=s.trim();
    if(/^\[(시트|페이지)\]/.test(val)){loc=val;i=0;continue}
    if(!val||/^\[(파일|일부만 표시|입력 일부)\]|^표시 시트의 셀 원값입니다\.|^저장된 셀값 기준 ·/.test(val))continue;
    out.push({val,label:loc+' · 추출 '+(++i)+'행',key:(loc.startsWith('[시트]')?loc+'\n':'')+val});
  }
  return out;
}
function changes(a,b){
  if(!a.length||!b.length)throw Error('두 자료 모두 비교할 본문이 필요합니다.');
  if(a.length>1600||b.length>1600)throw Error('각 자료의 비교 범위를 1,600행 이내로 줄여 주세요.');
  const d=Array.from({length:a.length+1},()=>new Uint16Array(b.length+1));
  for(let i=a.length-1;i>=0;i--)for(let j=b.length-1;j>=0;j--)
    d[i][j]=a[i].key===b[j].key?1+d[i+1][j+1]:Math.max(d[i+1][j],d[i][j+1]);
  let i=0,j=0,rows=[];
  while(i<a.length||j<b.length){
    if(a[i]&&b[j]&&a[i].key===b[j].key){rows.push(['동일',a[i++],b[j++]]);continue}
    const del=[],add=[];
    while((i<a.length||j<b.length)&&a[i]?.key!==b[j]?.key){
      if(j===b.length||(i<a.length&&d[i+1][j]>=d[i][j+1]))del.push(a[i++]);else add.push(b[j++]);
    }
    for(let k=0;k<Math.max(del.length,add.length);k++)rows.push([!del[k]?'추가':!add[k]?'삭제':'변경',del[k],add[k]]);
  }
  return rows;
}
function diff(root){
  root.innerHTML='<h3>원본과 변경본 비교</h3><p>엑셀 · 텍스트 PDF · DOCX · CSV · TXT 등 각 4 MB까지 선택하거나 본문을 붙여 넣으세요. 이 PC에서만 처리합니다.</p><div class="cmp-cols">'+['원본','변경본'].map(t=>'<section><label>'+t+'<input type="file" accept=".xlsx,.xls,.pdf,.docx,.csv,.tsv,.txt,.md"></label><small></small><textarea maxlength="100000" rows="6" aria-label="'+t+' 본문" placeholder="본문 붙여넣기"></textarea></section>').join('')+'</div><div class="cmp-bar"><button class="btn">차이 비교</button><label><input type="checkbox" checked> 변경된 행만</label></div><div role="status"></div>';
  const status=root.querySelector('[role=status]'),btn=root.querySelector('button'),check=root.querySelector('[type=checkbox]');
  const parts=Array.from(root.querySelectorAll('section'));
  for(const part of parts){
    const area=part.querySelector('textarea'),file=part.querySelector('input'),note=part.querySelector('small');
    area.oninput=()=>{file.value='';note.textContent='직접 편집한 본문';status.replaceChildren()};
    file.onchange=async()=>{
      const f=file.files[0];if(!f)return;
      status.replaceChildren();area.value='';file.disabled=area.disabled=true;note.textContent='읽는 중';
      try{
        if(f.size>4194304)throw Error('4 MB 이하 파일을 선택하세요.');
        const data=await new Promise((ok,no)=>{const r=new FileReader();r.onload=()=>ok(r.result.split(',')[1]);r.onerror=()=>no(Error('파일 읽기 실패'));r.readAsDataURL(f)});
        const out=await post('/api/lumi-team/extract',{name:f.name,data});
        area.value=out.text||'';note.textContent=area.value?'본문 추출 완료':'텍스트를 읽을 수 없습니다.';
      }catch(e){note.textContent=e.message;file.value=''}
      finally{file.disabled=area.disabled=false}
    };
  }
  check.onchange=()=>{if(status.childNodes.length)btn.click()};
  btn.onclick=()=>{
    try{
      const raw=parts.map(p=>p.querySelector('textarea').value),rows=changes(...raw.map(lines));
      const cell=x=>x?'<small>'+text(x.label.replace(/^ · /,''))+'</small>'+text(x.val):'—';
      const counts=['변경','추가','삭제','동일'].map(k=>k+' '+rows.filter(r=>r[0]===k).length+'행').join('　');
      const shown=rows.filter(r=>!check.checked||r[0]!=='동일');
      status.innerHTML=(raw.some(v=>/\[(일부만 표시|입력 일부)\]/.test(v))?'<p class="cmp-warn">일부만 추출된 자료입니다. 누락된 페이지를 원본에서 확인하세요.</p>':'')+'<strong>'+counts+'</strong><p>빈 행과 양끝 공백을 제외하고 일치하는 행 사이의 내용을 순서대로 짝지었습니다. 이동·줄바꿈도 차이로 표시될 수 있습니다. 서식·날인·이미지는 원본으로 대조하세요.</p>'+
        (shown.length?table(['구분',...parts.map((p,i)=>text(p.querySelector('input').files[0]?.name||['원본','변경본'][i]))],shown.map(([type,a,b])=>'<tr><td>'+type+'</td><td>'+cell(a)+'</td><td>'+cell(b)+'</td></tr>')):'표시할 본문 차이가 없습니다.');
    }catch(e){status.textContent=e.message}
  };
}
// 6자리 고정소수점 정수로 계산. 계약 반올림은 임의로 적용하지 않음.
const scale=1000000n;
function amount(val){
  if(!/^(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,6})?$/.test(val))throw Error('음수가 없는 숫자를 소수 여섯 자리 이내로 입력해 주세요. 천 단위 쉼표를 확인하세요.');
  const [whole,part='']=val.replaceAll(',','').split('.');
  return BigInt(whole)*scale+BigInt(part.padEnd(6,'0'));
}
function fmt(v,places=6){
  let s=(v<0n?-v:v).toString().padStart(places+1,'0');
  return (v<0n?'−':'')+s.slice(0,-places).replace(/\B(?=(\d{3})+(?!\d))/g,',')+'.'+s.slice(-places).replace(/0+$/,'').padEnd(2,'0');
}
function calculate(f,quality){
  const n=k=>amount(f[k]),t=n('tons');
  if(!t)throw Error('대상 물량은 0보다 커야 합니다.');
  const basis='<small>'+text(f.vat)+' · '+fmt(t)+' t · 원 단위 처리 전</small>';
  if(!quality){
    const a=n('rate0'),b=n('rate1');
    return basis+table(['구분','운송사 · 구간 / 근거','원/t','총 운송비(원)'],[a,b,b-a].map((r,i)=>'<tr><td>'+['A','B','B − A'][i]+'</td><td>'+(i<2?text(f['source'+i]):'차액')+'</td><td>'+fmt(r)+'</td><td>'+fmt(r*t,12)+'</td></tr>'));
  }
  if(!f.confirmed)throw Error('계약서의 적용 구간과 조건을 확인하세요.');
  const test=n('test'),limit=n('limit'),rate=n('rate');
  const ok={'초과':test>limit,'이상':test>=limit,'미만':test<limit,'이하':test<=limit}[f.condition];
  if(typeof ok!=='boolean'||!['인센티브','페널티'].includes(f.kind))throw Error('조건을 확인하세요.');
  const delta=ok?(f.kind==='인센티브'?rate:-rate):0n;
  return basis+'<strong>'+text(f.metric)+' · '+fmt(test)+' / 기준 '+fmt(limit)+' '+text(f.condition)+' → '+(ok?text(f.kind)+' 적용':'해당 조건 미충족')+'</strong><p>조정 단가 '+fmt(delta)+' 원/t × '+fmt(t)+' t</p><strong>조정액 '+fmt(delta*t,12)+' 원</strong><small>'+text(f.source)+' · '+text(f.certificate)+'</small>';
}
function costs(root){
  root.innerHTML='<div class="cmp-cols">'+[false,true].map(quality=>'<form class="'+(quality?'cmp-quality':'cmp-fees')+'" autocomplete="off"><h3>'+(quality?'품질 인센티브 · 페널티':'운송비 비교')+'</h3><p>'+(quality?'계약서에 명시된 단일 구간의 고정 조정 단가만 적용합니다. 복수 구간·누진·상한·비율 방식은 계산 대상에서 제외합니다.':'같은 구간·물량·세금 기준의 두 견적을 비교합니다. 부대 비용은 두 단가에 같은 기준으로 반영하세요.')+'</p>'+
    '<div class="cmp-grid">'+input('tons','대상 물량(t)',true)+select('vat','단가 기준',['부가세 별도','부가세 포함','면세'])+
    (quality?input('source','계약서 · 조항')+input('certificate','성적서 번호 · 쪽')+input('metric','항목 · 단위 · 시험 기준')+input('test','측정값',true)+input('limit','계약 기준값',true)+select('condition','측정값이 기준값',['초과','이상','미만','이하'])+select('kind','정산 구분',['인센티브','페널티'])+input('rate','조정 단가 절댓값(원/t)',true):['A','B'].map((v,i)=>input('source'+i,v+' 운송사 · 구간 / 근거')+input('rate'+i,v+' 단가(원/t)',true)).join(''))+'</div>'+
    (quality?'<label><input name="confirmed" type="checkbox" required> 동일 단위와 적용 구간을 계약서에서 확인했습니다.</label>':'')+
    '<button class="btn">'+(quality?'조정액 계산':'운송비 비교')+'</button><div role="status"></div></form>').join('')+'</div><p>직접 입력한 근거와 조건에 따른 참고 계산입니다. 확정 원장에 저장되지 않습니다.</p>';
  for(const form of root.querySelectorAll('form')){
    const result=form.querySelector('[role=status]');
    form.oninput=()=>result.replaceChildren();
    form.onsubmit=e=>{
      e.preventDefault();
      try{
        const fields=Object.fromEntries([...new FormData(form)].map(([k,v])=>[k,v.trim()]));
        if(Object.values(fields).some(v=>!v))throw Error('빈칸 없이 입력하세요.');
        result.innerHTML=calculate(fields,form.classList.contains('cmp-quality'));
      }catch(ex){result.textContent=ex.message}
    };
  }
}
function locked(){
  return (typeof LOCKINFO!=='undefined'&&LOCKINFO.enabled&&!LOCKINFO.unlocked)||document.getElementById('lock')?.classList.contains('hidden')===false;
}
const identity=()=>typeof META!=='undefined'?String(META?.settings?.profile?.name||''):'';
const owners=new WeakMap();
function render(host,mode='diff'){
  if(typeof host==='string')host=document.getElementById(host)||document.querySelector(host);
  if(!host||locked())return;
  const root=document.createElement('div');
  root.className='cmp33';
  root.dataset.mode=mode;
  owners.set(root,identity());
  host.replaceChildren(root);
  if(mode==='cost')costs(root);else diff(root);
}
const obs=new MutationObserver(()=>{
  for(const el of document.querySelectorAll('.cmp33')){
    if(locked()){
      el.replaceChildren();owners.delete(el);
    }else if(owners.get(el)!==identity()){
      render(el.parentElement,el.dataset.mode);
    }
  }
});
const who=document.getElementById('who');
if(who)obs.observe(who,{childList:true,subtree:true});
const lock=document.getElementById('lock');
if(lock)obs.observe(lock,{attributes:true,attributeFilter:['class']});
window.compare33=Object.freeze({render});
})();
