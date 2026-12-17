/* 화면에 추가된 업무 메뉴와 지표만 표시한다. 원장 값과 다운로드 데이터는 건드리지 않는다. */
(() => {
  'use strict';
  const tasks = {
    collect:[1,'doc'], cert:[2,'cert'], contracts:[3,'contract'], environment:[4,'leaf'],
    inbound:[5,'scale'], shipments:[6,'truck'], cash:[1,'trend'], history:[2,'archive'],
    eco:[3,'bars'], files:[4,'folder'],
    permits:[1,'doc'], issued:[2,'cert'], external:[3,'files'], manual:[4,'link'],
    alloc:[2,'scale'], archive:[3,'archive'], stats:[4,'bars'], certs:[2,'cert'],
    tickets:[5,'scale'], batches:[1,'archive'], holds:[3,'alert'], quality:[4,'flask'],
    prod:[2,'factory'], ship:[6,'truck'], tons:[1,'scale'], amount:[2,'trend'], count:[3,'contract'],
    pellet29:[4,'flask'], home:[1,'home'], reports:[2,'table'], agenda:[3,'calendar'], daily:[1,'calendar'],
    contract:[3,'contract'], contracts2:[3,'bars'], cashplan:[2,'trend'], bids332:[4,'contract'], awards332:[4,'contract'], intake:[5,'scale'], mgmt:[3,'bars'],
    presentation:[1,'screen'], browse:[4,'folder'], sources:[6,'files'], library:[2,'archive']
  };
  const metricStyles = [
    [/허가 건수|수집허가|수집 신청|과거 작성본/,1,'doc'],
    [/연결 발급량/,3,'link'],
    [/산출 중량|기존 신청량/,3,'bars'],
    [/납품 수량|도착 계량/,6,'truck'],
    [/청구/,5,'doc'],
    [/수집 면적/,6,'table'],
    [/침엽수/,4,'leaf'],
    [/활엽수/,2,'leaf'],
    [/허가\(승인\) 수량/,4,'scale'],
    [/허가 잔량|증명 잔량|남은 물량|제품 재고|입금|반영|^정상$/,2,'check'],
    [/허가 연결|연결 원본/,4,'link'],
    [/발급 건수|등록한 증명서|발전사 공급|조회 내역/,3,'contract'],
    [/허가량|증명 신청|생산량|수율|계약 수량/,4,'scale'],
    [/발급량|계약량|재적|총중량|계근|원재료 재고/,1,'scale'],
    [/계약액|현금 유입/,2,'trend'],
    [/수금|입고량|입력 행/,1,'table'],
    [/입고 전표에/,4,'link'],
    [/순중량|확정|생산|증명서/,2,'cert'],
    [/운송|출고|출하|공차중량/,6,'truck'],
    [/보류|미수|초과|확인 필요|안 붙은/,3,'alert'],
    [/중복|매입|과거 참고|참고분/,5,'files'],
    [/폴더|저장|보관함|등록증/,4,'folder']
  ];
  const fallback = [[1,'doc'],[2,'check'],[3,'bars'],[4,'archive'],[5,'files'],[6,'table']];
  const metrics = '.tile, .cc-summary > div, .report-kpi > div';
  const buttons = [
    '#nav button.nav', '.quick button', '.ledger-link', '.report-choices button', '.source-tabs button',
    '.tabs button', '.seg button', '.cc-segment button', '.case-tabs button', '.setnav button'
  ].join(', ');
  const targets = [metrics,buttons,'table'].join(', ');
  function styleMetric(label, index, warning) {
    if (warning) return [3,'alert'];
    const match = metricStyles.find(([re]) => re.test(label));
    return match ? match.slice(1) : fallback[index % fallback.length];
  }
  function styleButton(data, index) {
    const key = data.tab || data.kind || data.item || data.arg || data.v || data.measure
      || data.mode || data.view || data.openPage || data.go;
    return Object.hasOwn(tasks,key) ? tasks[key] : fallback[index % fallback.length];
  }
  function decorate(el) {
    const label = el.tagName === 'BUTTON' ? el : el.querySelector(':scope > .lab, :scope > span, :scope > small');
    if (!label) return;
    const index = Math.max(0,Array.prototype.indexOf.call(el.parentElement.children,el));
    const [tone,name] = el === label ? styleButton(el.dataset,index)
      : styleMetric(label.textContent,index,el.classList.contains('warnish'));
    el.dataset.c24 = String(tone);
    if (!label.querySelector('svg.i')) {
      label.insertAdjacentHTML('afterbegin','<span class="c24-icon" aria-hidden="true">'+icon(name)+'</span>');
    }
  }

  // 날짜·차수·차량번호처럼 숫자로만 적혀도 식별자인 항목은 가운데에 둔다.
  const identifier = /번호|발급일|일자|날짜|기준일|기준월|기성월|연도|년도|^년$|^월$|^일$|구분|업체|거래처|차량|코드|차수|회차|순번|업무|^행$|^ID$/i;
  const site = /소재지|주소|현장(명| · 파일명)?$|사업장명|필지|경로/;
  const measure = /금액|계약액|청구액|미수금|입금액|납품액|횟수|수량|중량|재적|수고|직경|면적|본수|물량|입고량|발급량|허가량|잔량|단가|비중|건수|\((?:t|kg|원|%|톤|건|㎥|㎡)\)|[㎥㎡]/i;
  const number = /^(?:초과\s*)?[+\-−]?\s*[\d,]+(?:\.\d+)?\s*(?:t|kg|원|톤|건|%|㎥|㎡|m²|m³)?$/i;
  // 회사·기관 이름은 금액과 별개로 필요한 만큼 너비를 확보한다.
  const orgName = /^(?:업체|업체명|거래처|거래처명|계약자|계약사|발주처|발전사|주문처|공급처|공급업체|납품처|고객사|회사|회사명|신청인|수집자|의뢰사|의뢰업체|생산자|사업자|공급사|공급자|매입처|매출처|수요처|운송사|시험기관|현장업체|비교회사|납품업체|수임인|수허가자|사업장)$/;
  function column(th) {
    const h = th.textContent.trim();
    if (h.replace(/\s+/g,'').split(/[·ㆍ・/]/).some(part => orgName.test(part))) {
      return /소재지|도착지/.test(h) ? 'org-site' : 'org';
    }
    if (site.test(h)) return 'site';
    if (measure.test(h)) return 'measure';
    if (identifier.test(h)) return 'id';
    return th.classList.contains('n') ? 'measure' : '';
  }
  function alignTable(table) {
    if (table.classList.contains('raw') || !table.rows.length) return;
    const columns = Array.from(table.rows[0].cells,column);
    for (const row of table.rows) {
      for (const cell of row.cells) {
        if (cell.tagName !== 'TD' || cell.colSpan > 1) continue;
        const role = columns[cell.cellIndex];
        if (role === 'org' || role === 'org-site') {
          const style = cell.childElementCount ? 'parts' : cell.textContent.trim().length <= 24 ? 'single' : 'wrap';
          if (cell.dataset.org30 !== style) cell.dataset.org30 = style;
        } else if (cell.dataset.org30) delete cell.dataset.org30;
        let align;
        if (role === 'site' || role === 'org-site') align = 'site';
        else if (role === 'id' || role === 'org') align = 'text';
        else if (cell.classList.contains('n') || cell.classList.contains('report-num')) {
          if (/^(?:연결 확인|확인 필요|수량 미확인|미확인|해당 없음|미연결)$/.test(cell.textContent.trim())) align = 'text';
        } else if (role === 'measure' && number.test(cell.textContent.trim())) align = 'number';
        if (align) cell.dataset.c24Align = align;
        else if (cell.dataset.c24Align) delete cell.dataset.c24Align;
      }
    }
  }

  // 페이지 이동·검색·필터로 추가된 부분만 처리한다. 그래프와 기존 이벤트는 그대로 둔다.
  function update(roots) {
    const tables = new Set();
    const visit = el => el.tagName === 'TABLE' ? tables.add(el) : decorate(el);
    for (const root of roots) {
      if (root.nodeType !== 1 || !root.isConnected || root.classList.contains('c24-icon')) continue;
      if (/^(TR|TBODY|THEAD|TD|TH)$/.test(root.tagName)) {
        const owner = root.closest('table');
        if (owner) tables.add(owner);
        continue;
      }
      if (root.matches(targets)) visit(root);
      root.querySelectorAll(targets).forEach(visit);
    }
    tables.forEach(alignTable);
  }
  if (typeof MutationObserver !== 'undefined' && document.body) {
    update([document.body]);
    new MutationObserver(changes => {
      const added = new Set();
      for (const change of changes) for (const node of change.addedNodes) if (node.nodeType === 1) added.add(node);
      if (added.size) update(added);
    }).observe(document.body,{childList:true,subtree:true});
  }
})();
