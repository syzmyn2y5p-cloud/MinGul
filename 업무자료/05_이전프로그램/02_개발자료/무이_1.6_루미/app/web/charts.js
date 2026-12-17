// 차트: 선·기둥·가로막대(순위·누적·양방향). 색은 app.css의 --c1~--c4(밝은·어두운 화면 각각 검증한 값)만 쓴다.
// 규칙: 축은 하나, 얇은 표식, 격자는 가는 실선, 범례는 계열이 둘 이상일 때, 모든 차트에 '표로 보기'와 마우스 설명.
const SERIES = ['var(--c1)','var(--c2)','var(--c3)','var(--c4)'];
const NS = 'http://www.w3.org/2000/svg';
function sv(tag, attrs, text){ const e = document.createElementNS(NS, tag); for (const k in attrs||{}) e.setAttribute(k, attrs[k]); if (text!=null) e.textContent = text; return e; }
function tw(s, size){ size = size||11.5; let w = 0; for (const ch of String(s)) w += ch.charCodeAt(0) > 0x2000 ? size : /[0-9]/.test(ch) ? size*0.58 : /[.,:· ]/.test(ch) ? size*0.32 : size*0.62; return w; }
function niceTicks(lo, hi, n){
  if (hi<=lo) hi = lo+1;
  const raw = (hi-lo)/(n||4), mag = Math.pow(10, Math.floor(Math.log10(raw))), nm = raw/mag;
  const step = (nm<1.5?1:nm<3?2:nm<7?5:10)*mag, out = [];
  for (let v = Math.floor(lo/step)*step; v <= hi+step*0.999; v += step) out.push(+v.toFixed(8));
  return out;
}
const cnum = (v,d) => v==null ? '-' : Number(v).toLocaleString('ko-KR',{minimumFractionDigits:d||0,maximumFractionDigits:d==null?2:d});

// ---------------------------------------------------------------- 마우스 설명(하나를 같이 씀)
let TIP = null;
function tipShow(ev, head, rows){
  if (!TIP){ TIP = document.createElement('div'); TIP.className = 'charttip'; document.body.appendChild(TIP); }
  TIP.textContent = '';
  const h = document.createElement('div'); h.className = 'h'; h.textContent = head; TIP.appendChild(h);
  for (const r of rows){
    const row = document.createElement('div'); row.className = 'r';
    const nm = document.createElement('span'); if (r.color){ const k = document.createElement('i'); k.style.background = r.color; nm.appendChild(k); }
    nm.appendChild(document.createTextNode(r.name)); const b = document.createElement('b'); b.textContent = r.value;
    row.appendChild(nm); row.appendChild(b); TIP.appendChild(row);
  }
  TIP.style.display = 'block';
  const w = TIP.offsetWidth, hh = TIP.offsetHeight;
  let x = ev.clientX + 14, y = ev.clientY + 14;
  if (x + w > window.innerWidth - 8) x = ev.clientX - w - 14;
  if (y + hh > window.innerHeight - 8) y = ev.clientY - hh - 14;
  TIP.style.left = Math.max(8,x)+'px'; TIP.style.top = Math.max(8,y)+'px';
}
function tipHide(){ if (TIP) TIP.style.display = 'none'; }

// ---------------------------------------------------------------- 차트 카드(제목·단위·범례·표로 보기)
function chartCard(parent, o){
  // o: {title, unit, legend:[{name,color,line}], table:{head:[..], rows:[[..]]}, draw(el, width), html}
  const fig = document.createElement('figure'); fig.className = 'chartcard'; fig.style.margin = '0';
  const ch = document.createElement('div'); ch.className = 'ch';
  const tt = document.createElement('div'); const h = document.createElement('h3'); h.textContent = o.title; tt.appendChild(h);
  if (o.unit){ const u = document.createElement('div'); u.className = 'unit'; u.textContent = o.unit; tt.appendChild(u); }
  ch.appendChild(tt); fig.appendChild(ch);
  if (o.legend && o.legend.length >= 2){
    const lg = document.createElement('div'); lg.className = 'legend';
    for (const l of o.legend){ const s = document.createElement('span'); const i = document.createElement('i'); if (l.line) i.className = 'ln'; i.style.background = l.color; s.appendChild(i); s.appendChild(document.createTextNode(l.name)); lg.appendChild(s); }
    fig.appendChild(lg);
  }
  const body = document.createElement('div'); body.className = 'chart'; fig.appendChild(body);
  if (o.table){
    const btn = document.createElement('button'); btn.className = 'btn ghost small tv'; btn.innerHTML = icon('table')+'<span>표로 보기</span>'; ch.appendChild(btn);
    const tb = document.createElement('div'); tb.className = 'charttable scroll hidden';
    const t = document.createElement('table'); const hr = t.insertRow();
    o.table.head.forEach((x,i)=>{ const th = document.createElement('th'); th.textContent = x; if (i) th.className = 'n'; hr.appendChild(th); });
    for (const r of o.table.rows){ const tr = t.insertRow(); r.forEach((x,i)=>{ const td = tr.insertCell(); td.textContent = x==null?'-':x; if (i) td.className = 'n'; }); }
    tb.appendChild(t); fig.appendChild(tb);
    btn.onclick = ()=>{ const on = tb.classList.toggle('hidden'); body.classList.toggle('hidden', !on); btn.querySelector('span').textContent = on ? '표로 보기' : '차트로 보기'; };
  }
  parent.appendChild(fig);
  if (o.html){ body.innerHTML = o.html; return fig; }
  let last = 0;
  const render = ()=>{ const w = Math.max(300, Math.floor(body.clientWidth)); if (!w || w===last) return; last = w; body.textContent = ''; o.draw(body, w); };
  render();
  if (window.ResizeObserver) new ResizeObserver(()=>requestAnimationFrame(render)).observe(body);
  return fig;
}
function tableOf(d, digits){
  const value = v=>v==null ? null : v.toLocaleString('ko-KR', {
    minimumFractionDigits:digits||0, maximumFractionDigits:10
  });
  return {head:['항목', ...d.series.map(s=>s.name)],
    rows:d.cats.map((c,i)=>[c, ...d.series.map(s=>value(s.values[i]))])};
}

// ---------------------------------------------------------------- 선 (시간 흐름)
function drawLine(el, W, d){
  // d: {cats, series:[{name, values}], target:{value,label}, digits, endName}
  const n = d.cats.length, vals = d.series.flatMap(s=>s.values.filter(v=>v!=null)).concat(d.target?[d.target.value]:[]);
  if (!vals.length){ el.textContent = '입력한 값이 없습니다.'; return; }
  const tk = niceTicks(0, Math.max(...vals)*1.04, 4), top = tk[tk.length-1];
  const endLab = s=>{ let i = s.values.length-1; while (i>=0 && s.values[i]==null) i--; return {i, text:(d.series.length>1 ? s.name+' ' : '') + cnum(s.values[i], d.digits)}; };
  const ends = d.series.map(endLab);
  const m = {l:10 + Math.max(...tk.map(t=>tw(cnum(t)))), r:14 + Math.max(...ends.map(e=>e.i===n-1 ? tw(e.text) : 0), d.target ? tw(d.target.label)-30 : 0), t:14, b:26};
  const H = 250, pw = W-m.l-m.r, ph = H-m.t-m.b;
  const X = i => m.l + (n===1 ? pw/2 : pw*i/(n-1)), Y = v => m.t + ph*(1 - v/top);
  const s = sv('svg', {viewBox:`0 0 ${W} ${H}`, width:W, height:H, role:'img'});
  for (const t of tk){ s.appendChild(sv('line', {class:t===0?'axis':'grid', x1:m.l, x2:W-m.r, y1:Y(t), y2:Y(t)})); s.appendChild(sv('text', {x:m.l-7, y:Y(t)+4, 'text-anchor':'end'}, cnum(t))); }
  const stepX = Math.ceil((Math.max(...d.cats.map(c=>tw(c)))+10) / (pw/Math.max(1,n-1)));
  d.cats.forEach((c,i)=>{ if (i % stepX === 0 || i===n-1 && (n-1) % stepX >= stepX/2) s.appendChild(sv('text', {x:X(i), y:H-8, 'text-anchor':'middle'}, c)); });
  if (d.target){ s.appendChild(sv('line', {x1:m.l, x2:W-m.r, y1:Y(d.target.value), y2:Y(d.target.value), stroke:'var(--mut)', 'stroke-width':1.2}));
    s.appendChild(sv('text', {x:m.l+6, y:Y(d.target.value)-6, class:'dl'}, d.target.label)); }
  const dots = [], placed = [];
  d.series.forEach((se,k)=>{
    let p = '', pen = false;
    se.values.forEach((v,i)=>{ if (v==null){ pen = false; return; } p += (pen?'L':'M')+X(i).toFixed(1)+' '+Y(v).toFixed(1); pen = true; });
    s.appendChild(sv('path', {class:'mark', d:p, fill:'none', stroke:SERIES[k], 'stroke-width':2, 'stroke-linejoin':'round', 'stroke-linecap':'round'}));
    const e = ends[k];
    if (e.i>=0){
      const cx = X(e.i), cy = Y(se.values[e.i]);
      s.appendChild(sv('circle', {class:'mark', cx, cy, r:4, fill:SERIES[k], stroke:'var(--surface)', 'stroke-width':2}));
      const right = e.i===n-1, ly = cy+4, lx = right ? cx+9 : cx;
      if (!placed.some(q=>Math.abs(q.y-ly)<13 && Math.abs(q.x-lx)<60)){      // 겹치면 범례·마우스 설명에 맡긴다
        s.appendChild(sv('text', {x:lx, y:right?ly:cy-10, class:'dl', 'text-anchor':right?'start':'middle'}, e.text)); placed.push({x:lx, y:ly});
      }
    }
    dots.push(se.values.map((v,i)=>{ if (v==null) return null; const c = sv('circle', {cx:X(i), cy:Y(v), r:4, fill:SERIES[k], stroke:'var(--surface)', 'stroke-width':2, visibility:'hidden'}); s.appendChild(c); return c; }));
  });
  const cross = sv('line', {y1:m.t, y2:m.t+ph, stroke:'var(--c-axis)', 'stroke-width':1, visibility:'hidden'}); s.appendChild(cross);
  const hit = sv('rect', {class:'hit', x:m.l-8, y:m.t, width:pw+16, height:ph+m.b, tabindex:0});
  let cur = -1;
  const show = (i, ev)=>{
    if (i!==cur){ dots.forEach(col=>col.forEach((c,j)=>c && c.setAttribute('visibility', j===i?'visible':'hidden'))); cross.setAttribute('x1', X(i)); cross.setAttribute('x2', X(i)); cross.setAttribute('visibility','visible'); cur = i; }
    tipShow(ev, d.cats[i], d.series.map((se,k)=>({color:SERIES[k], name:se.name, value:se.values[i]==null?'-':cnum(se.values[i], d.digits)})).concat(d.target?[{name:d.target.name||'목표', value:cnum(d.target.value)}]:[]));
  };
  const hide = ()=>{ cur = -1; dots.forEach(col=>col.forEach(c=>c && c.setAttribute('visibility','hidden'))); cross.setAttribute('visibility','hidden'); tipHide(); };
  hit.addEventListener('pointermove', ev=>{ const r = s.getBoundingClientRect(); const i = Math.max(0, Math.min(n-1, Math.round((ev.clientX-r.left-m.l)/(pw/Math.max(1,n-1))))); show(i, ev); });
  hit.addEventListener('pointerleave', hide);
  hit.addEventListener('keydown', ev=>{ if (ev.key==='ArrowRight'||ev.key==='ArrowLeft'){ const i = Math.max(0, Math.min(n-1, (cur<0?0:cur)+(ev.key==='ArrowRight'?1:-1))); const r = s.getBoundingClientRect(); show(i, {clientX:r.left+X(i), clientY:r.top+m.t+20}); ev.preventDefault(); } });
  hit.addEventListener('blur', hide);
  s.appendChild(hit); el.appendChild(s);
}

// ---------------------------------------------------------------- 기둥 (묶음 / 누적)
function drawCols(el, W, d){
  // d: {cats, series, stacked, digits}
  const n = d.cats.length, k = d.series.length;
  const tot = d.cats.map((_,i)=>d.series.some(s=>s.values[i]==null) ? null : d.series.reduce((a,s)=>a+s.values[i],0));
  const mx = d.stacked ? Math.max(...tot) : Math.max(...d.series.flatMap(s=>s.values.map(v=>v||0)));
  const tk = niceTicks(0, mx*1.08, 4), top = tk[tk.length-1];
  const m = {l:10 + Math.max(...tk.map(t=>tw(cnum(t)))), r:10, t:20, b:26}, H = 250, pw = W-m.l-m.r, ph = H-m.t-m.b, band = pw/n;
  const Y = v => m.t + ph*(1 - v/top);
  const s = sv('svg', {viewBox:`0 0 ${W} ${H}`, width:W, height:H, role:'img'});
  for (const t of tk){ s.appendChild(sv('line', {class:t===0?'axis':'grid', x1:m.l, x2:W-m.r, y1:Y(t), y2:Y(t)})); s.appendChild(sv('text', {x:m.l-7, y:Y(t)+4, 'text-anchor':'end'}, cnum(t))); }
  const bw = d.stacked || k===1 ? Math.min(24, band*0.56) : Math.min(24, (band*0.7 - 2*(k-1))/k);
  const bar = (x, y0, y1, color, roundTop)=>{            // y0 아래, y1 위 (픽셀)
    const h = y0-y1; if (h < 0.5) return null;
    const r = roundTop ? Math.min(4, h, bw/2) : 0;
    return sv('path', {class:'mark', fill:color, d:`M${x} ${y0}V${y1+r}${r?`a${r} ${r} 0 0 1 ${r} ${-r}`:''}H${x+bw-r}${r?`a${r} ${r} 0 0 1 ${r} ${r}`:''}V${y0}Z`});
  };
  const groups = [];
  d.cats.forEach((c,i)=>{
    const g = sv('g', {}); const cx = m.l + band*(i+0.5);
    if (d.stacked){
      let acc = 0; const live = tot[i]==null ? [] : d.series.map((se,j)=>({j, v:se.values[i]||0})).filter(x=>x.v>0);
      live.forEach((x,q)=>{ const y0 = Y(acc) - (q?2:0), y1 = Y(acc+x.v); acc += x.v; const b = bar(cx-bw/2, y0, y1, SERIES[x.j], q===live.length-1); if (b) g.appendChild(b); });   // 조각 사이 2px 틈
      if (tot[i]>0 && tw(cnum(tot[i], d.digits)) < band-2) g.appendChild(sv('text', {x:cx, y:Y(tot[i])-6, 'text-anchor':'middle', class:'v'}, cnum(tot[i], d.digits)));
    } else {
      const gw = bw*k + 2*(k-1);
      d.series.forEach((se,j)=>{ const v = se.values[i]; if (v==null) return; const b = bar(cx-gw/2 + j*(bw+2), Y(0), Y(v), SERIES[j], true); if (b) g.appendChild(b);
        if (k===1 && tw(cnum(v, d.digits)) < band-2) g.appendChild(sv('text', {x:cx, y:Y(v)-6, 'text-anchor':'middle', class:'v'}, cnum(v, d.digits))); });
    }
    s.appendChild(sv('text', {x:cx, y:H-8, 'text-anchor':'middle'}, c));
    const hit = sv('rect', {class:'hit', x:m.l+band*i, y:m.t, width:band, height:ph+m.b, tabindex:0});
    const rows = d.series.map((se,j)=>({color:SERIES[j], name:se.name, value:se.values[i]==null?'-':cnum(se.values[i], d.digits)})).concat(d.stacked && k>1 ? [{name:'합계', value:cnum(tot[i], d.digits)}] : []);
    const on = ev=>{ s.classList.add('dim'); g.querySelectorAll('.mark').forEach(x=>x.classList.add('hot')); const r = hit.getBoundingClientRect(); tipShow(ev.clientX!=null?ev:{clientX:r.left+r.width/2, clientY:r.top+30}, c, rows); };
    const off = ()=>{ s.classList.remove('dim'); g.querySelectorAll('.mark').forEach(x=>x.classList.remove('hot')); tipHide(); };
    hit.addEventListener('pointermove', on); hit.addEventListener('pointerleave', off); hit.addEventListener('focus', on); hit.addEventListener('blur', off);
    g.appendChild(hit); s.appendChild(g); groups.push(g);
  });
  el.appendChild(s);
}

// ---------------------------------------------------------------- 가로 막대 (순위 / 누적 / 양방향)
function drawHBars(el, W, d){
  // d: {cats, series, stacked, diverging, colors:[..per row], digits, sign}
  const n = d.cats.length, k = d.series.length, rowH = 30, bh = 16;
  const tot = d.cats.map((_,i)=>{
    if (!d.stacked) return d.series[0].values[i];
    if (d.series.some(s=>s.values[i]==null)) return null;
    return d.series.reduce((a,s)=>a+s.values[i],0);
  });
  const lab = v => (d.sign && v>0 ? '+' : '') + cnum(v, d.digits);
  const lw = Math.min(W*0.42, Math.max(...d.cats.map(c=>tw(c, 12))) + 6), vw = Math.max(...tot.map(v=>tw(lab(v)))) + 10;
  const lo = d.diverging ? Math.min(0, ...tot) : 0, hi = Math.max(0, ...tot);
  const m = {l:lw + 8 + (lo<0 ? vw : 0), r:vw + 6, t:4, b:4}, pw = W-m.l-m.r, H = m.t + m.b + n*rowH;
  const X = v => m.l + pw*(v-lo)/((hi-lo)||1);
  const s = sv('svg', {viewBox:`0 0 ${W} ${H}`, width:W, height:H, role:'img'});
  s.appendChild(sv('line', {class:'axis', x1:X(0), x2:X(0), y1:m.t, y2:H-m.b}));
  d.cats.forEach((c,i)=>{
    const g = sv('g', {}), y = m.t + rowH*i + (rowH-bh)/2;
    const t = sv('text', {x:lw, y:y+bh/2+4, 'text-anchor':'end', class:'dl'}, c); g.appendChild(t);
    const seg = (x0, x1, color, roundEnd)=>{       // x0 = 기준선 쪽, x1 = 값 쪽
      const w = Math.abs(x1-x0); if (w < 0.5) return;
      const r = roundEnd ? Math.min(4, w, bh/2) : 0, dir = x1>=x0 ? 1 : -1;
      g.appendChild(sv('path', {class:'mark', fill:color, d:`M${x0} ${y}H${x1-dir*r}${r?`a${r} ${r} 0 0 ${dir>0?1:0} ${dir*r} ${r}`:''}V${y+bh-r}${r?`a${r} ${r} 0 0 ${dir>0?1:0} ${-dir*r} ${r}`:''}H${x0}Z`}));
    };
    if (d.stacked){
      let acc = 0; const live = tot[i]==null ? [] : d.series.map((se,j)=>({j, v:se.values[i]||0})).filter(x=>x.v>0);
      live.forEach((x,q)=>{ seg(X(acc) + (q?2:0), X(acc+x.v), SERIES[x.j], q===live.length-1); acc += x.v; });
    } else {
      const v = tot[i]; seg(X(0), X(v), d.colors ? d.colors[i] : d.diverging ? (v<0 ? 'var(--c-neg)' : 'var(--c1)') : SERIES[0], true);
    }
    const v = tot[i];
    g.appendChild(sv('text', {x:v<0 ? X(v)-6 : X(v)+6, y:y+bh/2+4, 'text-anchor':v<0?'end':'start', class:'v'}, lab(v)));
    const hit = sv('rect', {class:'hit', x:0, y:m.t+rowH*i, width:W, height:rowH, tabindex:0});
    const rows = d.stacked ? d.series.map((se,j)=>({color:SERIES[j], name:se.name, value:cnum(se.values[i], d.digits)})).concat([{name:d.totalName||'합계', value:cnum(v, d.digits)}])
                           : [{color:d.colors ? d.colors[i] : d.diverging ? (v<0?'var(--c-neg)':'var(--c1)') : SERIES[0], name:d.rowNote ? d.rowNote[i] : d.series[0].name, value:lab(v)}];
    const on = ev=>{ s.classList.add('dim'); g.querySelectorAll('.mark').forEach(x=>x.classList.add('hot')); const r = hit.getBoundingClientRect(); tipShow(ev.clientX!=null?ev:{clientX:r.left+r.width/2, clientY:r.top+rowH}, c, rows); };
    const off = ()=>{ s.classList.remove('dim'); g.querySelectorAll('.mark').forEach(x=>x.classList.remove('hot')); tipHide(); };
    hit.addEventListener('pointermove', on); hit.addEventListener('pointerleave', off); hit.addEventListener('focus', on); hit.addEventListener('blur', off);
    g.appendChild(hit); s.appendChild(g);
  });
  el.appendChild(s);
}

// ---------------------------------------------------------------- 진행 막대 목록 (계약 대비 납품처럼, 행마다 자기 한도가 있는 비율)
function meterRows(rows){
  // rows: [{name, sub, value, limit, unit, digits}]
  return rows.map(r=>{ const valid = r.value!=null && !!r.limit, p = valid ? r.value/r.limit*100 : 0;
    return `<div class="meterrow"><div class="nm"><b>${esc(r.name)}</b>${r.sub?`<span>${esc(r.sub)}</span>`:''}</div>
      <div class="meter ${p>100?'over':''}" title="${esc(r.name)} ${valid?cnum(p,1)+'%':'-'}"><i style="width:${Math.max(0,Math.min(100,p)).toFixed(1)}%"></i></div>
      <div class="fig"><b>${cnum(r.value, r.digits)}</b> / ${cnum(r.limit, r.digits)}${esc(r.unit||'')} · ${valid?cnum(p,1)+'%':'-'}</div></div>`; }).join('');
}
