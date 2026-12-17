// 화면 점검. 사용: node ui_scan.cjs <port> <결과 폴더> [너비]
// 각 메뉴를 열어 화면을 저장하고, 가로로 넘치는 요소와 회사명 '(주)' 줄바꿈을 센다. 화면의 글자(업무 자료)는 출력하지 않는다.
const {chromium}=require('/opt/node-tools/node_modules/playwright');
const fs=require('node:fs');
(async()=>{
  const port=process.argv[2], out=process.argv[3], width=Number(process.argv[4]||1366);
  fs.mkdirSync(out,{recursive:true});
  const browser=await chromium.launch({executablePath:'/usr/bin/google-chrome',args:['--no-sandbox']});
  const page=await browser.newPage({viewport:{width,height:768}});
  const errors=[];
  page.on('pageerror',e=>errors.push(String(e.message).slice(0,160)));
  page.on('console',m=>{if(m.type()==='error')errors.push('console: '+m.text().slice(0,160))});
  await page.goto('http://127.0.0.1:'+port+'/',{waitUntil:'networkidle'});
  await page.waitForTimeout(1500);
  const items=await page.$$eval('#nav button.nav',els=>els.map((e,i)=>({i,view:e.dataset.go||''})));
  const report=[];
  const probe=async name=>{
    const r=await page.evaluate(()=>{
      const vw=document.documentElement.clientWidth;
      let over=0,clipped=0,orphan=0,tiny=0;
      const seen=new Set();
      for(const el of document.querySelectorAll('body *')){
        const cs=getComputedStyle(el);
        if(cs.display==='none'||cs.visibility==='hidden'||!el.offsetParent)continue;
        const b=el.getBoundingClientRect();
        if(b.width===0||b.height===0)continue;
        if(b.right>vw+2&&b.left<vw&&!seen.has(el.parentElement)){over++;seen.add(el)}
        if(el.children.length===0&&el.scrollWidth>el.clientWidth+2&&cs.overflow!=='visible'&&cs.textOverflow!=='ellipsis'&&el.tagName!=='TEXTAREA'&&el.tagName!=='INPUT'&&el.tagName!=='SELECT')clipped++;
        if(el.children.length===0&&/^\(주\)|\(주\)$/.test((el.textContent||'').trim())){
          const range=document.createRange();range.selectNodeContents(el);
          const rects=[...range.getClientRects()];
          if(rects.length>1&&(rects[0].width<30||rects.at(-1).width<30))orphan++;
        }
        if(el.children.length===0&&(el.textContent||'').trim()&&parseFloat(cs.fontSize)<11)tiny++;
      }
      return {vw,scrollW:document.documentElement.scrollWidth,over,clipped,orphan,tiny};
    });
    report.push({name,...r});
    await page.screenshot({path:out+'/'+String(report.length).padStart(2,'0')+'.png'});
  };
  await probe('처음 화면');
  for(const it of items){
    try{
      const els=await page.$$('#nav button.nav');
      if(!els[it.i])continue;
      await els[it.i].scrollIntoViewIfNeeded();
      await els[it.i].click({timeout:3000});
      await page.waitForTimeout(1200);
      await probe(it.view+' '+(it.i+1));
    }catch(e){report.push({name:it.view+' '+(it.i+1),error:String(e.message).slice(0,80)})}
  }
  fs.writeFileSync(out+'/report.json',JSON.stringify({width,menus:items.length,report,errors:[...new Set(errors)]},null,1));
  console.log('너비',width,'· 메뉴',items.length,'개 · 화면',report.length,'장 · 스크립트 오류',new Set(errors).size,'건');
  for(const r of report)console.log(r.name,r.error?('오류 '+r.error):`가로 넘침 ${r.scrollW>r.vw+2?'있음':'없음'} · 화면 밖 요소 ${r.over} · 잘린 글자 칸 ${r.clipped} · (주) 홀로 줄바꿈 ${r.orphan} · 11px 미만 글자 ${r.tiny}`);
  await browser.close();
})();
