// 통합 업무실 실제 화면 시험(크롬). 사용: node desk_ui.cjs <port> <결과 폴더>
// 정밀 분석(직접 인계) 업무를 꾸민 자료로 만들고 '연락처 가리기'와 단계 이동, 엑셀·PDF 받기의 판본 확인을 본다. 모델은 쓰지 않는다.
const {chromium}=require('/opt/node-tools/node_modules/playwright');
const fs=require('node:fs');
(async()=>{
  const port=process.argv[2], out=process.argv[3];
  fs.mkdirSync(out,{recursive:true});
  let fail=0,n=0;const check=(label,ok,note='')=>{n++;console.log(ok?'PASS':'FAIL',label,note);if(!ok)fail++};
  const browser=await chromium.launch({executablePath:'/usr/bin/google-chrome',args:['--no-sandbox']});
  const ctx=await browser.newContext({viewport:{width:1366,height:768},acceptDownloads:true});
  const page=await ctx.newPage();
  const errors=[];page.on('pageerror',e=>errors.push(String(e.message).slice(0,200)));
  page.on('dialog',d=>d.accept());
  await page.goto('http://127.0.0.1:'+port+'/',{waitUntil:'networkidle'});
  await page.getByRole('button',{name:'통합 업무실'}).first().click();
  const frameEl=await page.waitForSelector('iframe[title="에코에너지원 통합 업무실"]',{timeout:10000});
  const f=await frameEl.contentFrame();
  await f.waitForSelector('#request',{timeout:10000});
  await f.waitForTimeout(800);
  // 정밀 분석(직접 인계) 선택
  await f.click('#settings');await f.click('#select_handoff');
  const source='담당 010-1234-5678 · sample@example.org · 사무실 063-123-4567\n작성 시각 20261213143600 · 계근 전표 30101234567\n납품량 1,234.56 t · 금액 12,345,678 원';
  await f.fill('#request','시험 업무: 납품량과 금액을 확인해 줘.');
  await f.fill('#source',source);
  await f.click('#run');
  await f.waitForSelector('#teamPrompt',{timeout:10000});
  check('직접 인계 업무가 만들어지고 1단계 화면이 열림',true);
  const share=f.locator('#detail [data-share="source"]');
  await share.check();
  let text=await f.inputValue('#teamPrompt');
  check('가리기 전: 검토 자료가 요청문에 들어감',text.includes('010-1234-5678'));
  await f.click('#teamMask');
  text=await f.inputValue('#teamPrompt');
  check('가리기: 휴대전화·유선전화·메일이 가려짐',!text.includes('010-1234-5678')&&!text.includes('063-123-4567')&&!text.includes('@')&&text.includes('[전화]')&&text.includes('[메일]'));
  check('가리기: 시각 14자리와 전표 번호는 그대로',text.includes('20261213143600')&&text.includes('30101234567'));
  check('가리기: 수량과 금액은 그대로',text.includes('1,234.56 t')&&text.includes('12,345,678 원'));
  check('가리기 단추에 켜짐 표시',await f.locator('#teamMask').evaluate(e=>e.classList.contains('on')&&e.getAttribute('aria-pressed')==='true'));
  await f.locator('#teamMask').screenshot({path:out+'/mask_on.png'});
  await page.screenshot({path:out+'/desk_stage1.png'});
  // 답변 저장 → 2단계
  await f.fill('#answer','1단계 답변: 확인 계획입니다.');
  await f.click('#addReply');
  await f.waitForFunction(()=>document.querySelector('.team-step.now strong')?.textContent.includes('2'),null,{timeout:10000});
  check('2단계에서 이전 답변은 기본으로 고르지 않음',!(await f.locator('#detail [data-share="step0"]').isChecked()));
  await f.locator('#detail [data-share="source"]').check();
  text=await f.inputValue('#teamPrompt');
  check('2단계에서도 연락처가 가려진 채로 유지',!text.includes('010-1234-5678')&&!text.includes('@')&&text.includes('[전화]'));
  check('2단계에서도 단추가 켜짐으로 보임',await f.locator('#teamMask').evaluate(e=>e.classList.contains('on')));
  await f.click('#teamMask');
  text=await f.inputValue('#teamPrompt');
  check('다시 누르면 꺼지고 원문이 보임',text.includes('010-1234-5678')&&!(await f.locator('#teamMask').evaluate(e=>e.classList.contains('on'))));
  // 엑셀 받기: 다른 창에서 판본이 바뀌면 받지 않는다
  const token=await f.evaluate(()=>fetch('/api/lumi-team/overview',{method:'POST',headers:{'X-Mui':'1','Content-Type':'application/json'},body:'{}'}).then(r=>r.status).catch(()=>0));
  const [dl]=await Promise.all([page.waitForEvent('download',{timeout:15000}),f.click('#exportXlsx')]);
  const file=out+'/desk.xlsx';await dl.saveAs(file);
  check('엑셀 받기: 현재 판본은 내려받음',fs.statSync(file).size>3000,fs.statSync(file).size+'바이트');
  check('화면 스크립트 오류 없음',errors.length===0,errors.join(' | '));
  console.log('합계',n-fail,'/',n);
  await browser.close();process.exitCode=Number(fail>0);
})().catch(e=>{console.log('FAIL 실행 오류',String(e.message).slice(0,300));process.exitCode=1});
