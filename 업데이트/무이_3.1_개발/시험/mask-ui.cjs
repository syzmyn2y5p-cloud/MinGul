// Node.js. 가짜 화면 요소만 쓴다. 실제 문서, 클립보드, 네트워크는 쓰지 않는다. 아래 연락처와 번호는 모두 꾸민 값이다.
// 사용: node mask-ui.cjs <app/lumiteam/web/desk.js>
const fs=require('node:fs'), vm=require('node:vm');
const code=fs.readFileSync(process.argv[2],'utf8');
function between(start,end){
  const a=code.indexOf(start),b=code.indexOf(end,a+1);
  if(a<0||b<0)throw Error(start);
  return code.slice(a,b);
}
let fail=0,n=0;
function check(label,ok,note=''){n++;console.log(ok?'PASS':'FAIL',label,note);if(!ok)fail++}
function setup(shared){
  const fields={}, opt={dataset:{share:'source'},checked:false};
  const id=k=>fields[k]??={dataset:{},value:'',textContent:'',className:''};
  const ctx=shared||{};
  Object.assign(ctx,{id,document:{querySelectorAll:()=>[opt]},window:{addEventListener(){}},
    confirm:()=>true,toast(){},esc:s=>s,ico:()=>'',copy:s=>ctx.copied=s,bind:(k,fn)=>id(k).onclick=fn});
  return {ctx,opt,id};
}
const src=between('const handoffPlan=','function crewCards(')+between('function handoffView(','function wireHandoff(')+
  between('function wireHandoff(',"await action('reply'").split(" bind('addReply'")[0]+'}\n';
const first=setup();
vm.createContext(first.ctx);
vm.runInContext(src,first.ctx);
const mask=first.ctx.maskSensitive;

// 1. 가리면 안 되는 업무 숫자
const keep=['작성 시각 20261213143600 기준','계근 전표 30101234567 확인','계약번호 제 02-2026-0012호','입고량 1,010,123,456 kg','문서 2026-031-1234-5678','사업자 123-45-67890'];
for(const t of keep)check('그대로 둠: '+t,mask(t)===t,mask(t)===t?'':'→ '+mask(t));
// 2. 가려야 하는 연락처
const hide=[['휴대전화 010-1234-5678','[전화]'],['휴대전화 01012345678','[전화]'],['사무실 02-123-4567','[전화]'],['사무실 (063) 123-4567','[전화]'],
  ['사무실 031-1234-5678','[전화]'],['개인번호 900101-1234567','[개인번호]'],['메일 sample@example.org','[메일]']];
for(const [t,mark] of hide)check('가림: '+t.split(' ')[0]+' '+mark,mask(t).includes(mark)&&!/\d{4}$/.test(mask(t))&&!mask(t).includes('@'),'→ '+mask(t));
check('가린 뒤 앞뒤 글자는 그대로',mask('담당 010-1234-5678 확인 요청')==='담당 [전화] 확인 요청');

// 3. 가리기를 켠 업무는 다음 단계로 넘어가도 유지된다
const job={id:'job-1',request:'확인 요청',source:'담당 010-1234-5678 · sample@example.org',steps:[]};
first.ctx.wireHandoff(job);
first.id('teamMask').onclick();
check('가리기 단추에 켜짐 표시',first.id('teamMask').className.includes('on'));
const next=setup(first.ctx);                       // 답변을 저장해 다음 단계 화면을 새로 그린 상황
const job2={...job,steps:[{label:'루미 팀장 · 분석 계획',text:'계획'}]};
next.ctx.wireHandoff(job2);
next.opt.checked=true;next.opt.onchange();          // 다음 단계에서 '검토 자료'를 포함
const prompt=next.id('teamPrompt').value;
check('다음 단계에서도 연락처가 가려짐',prompt.includes('[전화]')&&prompt.includes('[메일]')&&!prompt.includes('010-1234')&&!prompt.includes('@'));
const other=setup(first.ctx);
other.ctx.wireHandoff({...job,id:'job-2'});
other.opt.checked=true;other.opt.onchange();
check('다른 업무에는 옮겨 가지 않음',other.id('teamPrompt').value.includes('010-1234-5678'));
// 4. 다시 누르면 끌 수 있다
next.id('teamMask').onclick();
check('다시 누르면 꺼지고 원문으로 새로 만듦',next.id('teamPrompt').value.includes('010-1234-5678')&&!next.id('teamMask').className.includes('on'));
console.log('합계',n-fail,'/',n);process.exitCode=Number(fail>0);
