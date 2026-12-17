// Node.js. mock DOM only, no real documents, clipboard or network.
const fs=require('node:fs'), vm=require('node:vm');
const code=fs.readFileSync(process.argv[2],'utf8');
function between(start,end) {
  const a=code.indexOf(start),b=code.indexOf(end,a+1);
  if (a<0 || b<0) throw Error(start);
  return code.slice(a,b);
}
let fail=0,n=0;
function check(label,ok){n++; if(!ok){console.log('FAIL',label);fail++}}
function setup(){
  const fields={}, opt={dataset:{share:'source'},checked:false};
  const id=k=>fields[k]??={dataset:{},value:'',textContent:'',className:''};
  const ctx={id, document:{querySelectorAll:()=>[opt]},window:{addEventListener:(_,fn)=>ctx.msg=fn},
    confirm:()=>true,choose(){},count(){},toast(){},send(){},reportRequested:()=>false,
    setFormal(){},esc:s=>s,ico:()=>'',copy:s=>ctx.copied=s,bind:(k,fn)=>id(k).onclick=fn,
    hosted:true,seeded:false,parent:{},location:{origin:'http://127.0.0.1'},job:{final:''}};
  const src=between('const handoffPlan=', 'function crewCards(')+
    between('function handoffView(', 'function wireHandoff(')+
    between('function wireHandoff(', "await action('reply'").split(" bind('addReply'")[0]+'}\n'+
    between('function dirty()', 'function leave()')+
    between("window.addEventListener('message'",'function count()');
  vm.runInNewContext(src,ctx);
  return {ctx,opt,id};
}
for(const [x,y] of [[1999,11999],[2000,12000],[2001,12000],[2000,12001]]){
  const {ctx,id}=setup(),request='요'.repeat(x),source='행'.repeat(y);
  ctx.msg({source:ctx.parent,origin:ctx.location.origin,data:{type:'eco-seed',seed:{request,source}}});
  const refused=x>2000||y>12000;
  check(x+'/'+y,refused?(!id('source').value && !id('request').value && id('limits').className==='warn'):
    (id('request').value===request && id('source').value===source));
}
const {ctx,opt,id}=setup(),j={request:'alpha@example.org',source:'beta@example.org',steps:[{label:'role',text:'sample'}]};
const html=ctx.handoffView(j);
check('previous reply opt-in',/data-share="step0"/.test(html)&&!/data-share="step0"[^>]*checked/.test(html));
ctx.wireHandoff(j);
id('teamMask').onclick();
check('dirty',ctx.dirty());
opt.checked=true;opt.onchange();
check('mask after rebuild',!id('teamPrompt').value.includes('@') && id('teamPrompt').value.includes('[메일]'));
id('teamPrompt').value+='\ncharlie@example.org';
id('teamPrompt').oninput();
try{id('copyTeam').onclick()}catch{}
check('first copy blocked',!ctx.copied && !id('teamPrompt').value.includes('@'));
id('copyTeam').onclick();
check('second copy clean',!!ctx.copied&&!ctx.copied.includes('@'));
console.log('JS', n-fail, '/', n);process.exitCode=Number(fail>0);
