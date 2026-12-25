import { buildExamHwpx, sortProblems } from './exam-hwpx.mjs?v=20261226a';
import { sheetHtml, singleHtml } from './paper.mjs?v=20261226a';

const $ = id => document.getElementById(id);
const AREA = 'math';
const LS = `gichul:${AREA}:v1`, LS_OLD = 'gichul-atlas:v1';
const DATA = `/data/${AREA}/`;
const ORG = { kice: '평가원', edu: '교육청' };
const BANDS = [[0, 2.5, '2점대'], [2.5, 3.5, '3점대'], [3.5, 4.5, '4점대']];
const bandOf = p => (p < 2.5 ? 0 : p < 3.5 ? 1 : 2);
const fmtPts = p => (Number.isInteger(p) ? String(p) : String(p));

let problems = [], curriculum = null, byId = new Map();
let order = [];           // selected ids in tray order
let sortKey = 'new';
const F = { q: '', subject: '', units: [], bands: [], pts: [], rmin: 0, rmax: 100, rnull: true, ymin: 0, ymax: 9999, orgs: [] };
let years = [];

const save = () => { try { localStorage.setItem(LS, JSON.stringify({ order, F, title: $('title').value, ans: $('ans').checked })); } catch {} };
const load = () => {
  try {
    let v = localStorage.getItem(LS);
    if (v == null) { // 예전 키(gichul-atlas:v1)에서 한 번 옮겨 온다
      const old = localStorage.getItem(LS_OLD);
      if (old != null) { localStorage.setItem(LS, old); localStorage.removeItem(LS_OLD); v = old; }
    }
    return JSON.parse(v || 'null');
  } catch { return null; }
};

// ---- URL <-> filters (과목은 pushState, 나머지는 replaceState)
const DEF = { q: '', subject: '', units: [], bands: [], pts: [], rmin: 0, rmax: 100, rnull: true, ymin: 0, ymax: 9999, orgs: [] };
function toQuery() {
  const u = new URLSearchParams();
  if (F.subject) u.set('subject', F.subject);
  F.units.forEach(x => u.append('unit', x));
  F.bands.forEach(x => u.append('band', x));
  F.pts.forEach(x => u.append('pts', x));
  F.orgs.forEach(x => u.append('org', x));
  if (F.q) u.set('q', F.q);
  if (F.rmin !== DEF.rmin) u.set('rmin', F.rmin);
  if (F.rmax !== DEF.rmax) u.set('rmax', F.rmax);
  if (!F.rnull) u.set('rnull', '0');
  if (years.length && F.ymin !== years[0]) u.set('ymin', F.ymin);
  if (years.length && F.ymax !== years[years.length - 1]) u.set('ymax', F.ymax);
  const s = u.toString(); return s ? '?' + s : '';
}
function fromQuery(search) {
  const u = new URLSearchParams(search), n = (k, d) => { const v = parseFloat(u.get(k)); return Number.isFinite(v) ? v : d; };
  return { q: u.get('q') || '', subject: u.get('subject') || '', units: u.getAll('unit'),
    bands: u.getAll('band').map(Number).filter(x => x >= 0 && x < BANDS.length), pts: u.getAll('pts').map(Number).filter(Number.isFinite),
    rmin: n('rmin', 0), rmax: n('rmax', 100), rnull: u.get('rnull') !== '0', ymin: n('ymin', 0), ymax: n('ymax', 9999), orgs: u.getAll('org') };
}
function syncUrl(push) {
  const url = location.pathname + toQuery();
  if (url === location.pathname + location.search) return;
  try { push ? history.pushState(null, '', url) : history.replaceState(null, '', url); } catch {}
}

// ---- HancomEQN -> readable text (preview only; the .hwpx keeps the real script)
function eqToHtml(s) {
  const esc = t => t.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  // quoted literals ("P", "는") are set aside first so their text is never rewritten; shown upright like rm
  const lits = [];
  let t = String(s).replace(/"([^"]*)"/g, (m, a) => { lits.push(a); return '\u0007' + (lits.length - 1) + '\u0008'; });
  t = t.replace(/\brm\b|\bit\b/g, ' ');
  const rep = [[/\bLEFT\b\s*/g, ''], [/\bRIGHT\b\s*/g, ''], [/\bLBRACE\b/g, '\u0005'], [/\bRBRACE\b/g, '\u0006'],
    [/\bcap\b/g, '∩'], [/\bcup\b/g, '∪'], [/\bsubset\b/g, '⊂'], [/\bin\b/g, '∈'], [/\bemptyset\b/g, '∅'],
    [/\bleq?\b|\ble\b/g, '≤'], [/\bgeq?\b|\bge\b/g, '≥'], [/\bneq?\b/g, '≠'], [/\btimes\b/g, '×'], [/\bpm\b/g, '±'],
    [/\binfty\b|\binf\b/g, '∞'], [/\balpha\b/g, 'α'], [/\bbeta\b/g, 'β'], [/\btheta\b/g, 'θ'], [/\bpi\b/g, 'π'],
    [/[`~]/g, ' ']];
  for (const [a, b] of rep) t = t.replace(a, b);
  // fractions: innermost first
  const grp = '\\{([^{}]*)\\}';
  for (let i = 0; i < 6; i++) {
    t = t.replace(new RegExp(grp + '\\s*over\\s*' + grp, 'g'), '($1)/($2)');
    t = t.replace(new RegExp('sqrt\\s*' + grp, 'g'), '√($1)');
    t = t.replace(new RegExp('\\^\\s*' + grp, 'g'), '\u0001$1\u0002');
    t = t.replace(new RegExp('_\\s*' + grp, 'g'), '\u0003$1\u0004');
  }
  t = t.replace(/\^\s*([-+]?\w)/g, '\u0001$1\u0002').replace(/_\s*(\w)/g, '\u0003$1\u0004');
  t = t.replace(/[{}]/g, ' ');                       // leftover grouping braces ({rm "P" it}) are invisible
  t = t.replace(/√\(\s*(\w+)\s*\)/g, '√$1');
  t = t.replace(/\(\s*([^()\/]*?)\s*\)\/\(\s*([^()\/]*?)\s*\)/g, (m, a, b) => (/^[\w.]+$/.test(a) && /^[\w.]+$/.test(b)) ? `${a}/${b}` : m);
  t = t.replace(/\s+/g, ' ').trim()
    .replace(/\s+([\u0001\u0003])/g, '$1')            // x ^{2} -> x²
    .replace(/([(\u0005])\s+/g, '$1').replace(/\s+([),\u0006])/g, '$1')
    .replace(/(^|[(,=<>≤≥∈⊂∩∪|\u0005]\s?)-\s+/g, '$1-')  // unary minus: "- 2" -> "-2"
    .replace(/(\d) (?=[A-Za-z√])/g, '$1')               // 2 x -> 2x, 2 √2 -> 2√2 (plain spaces are invisible in HancomEQN)
    .replace(/([A-Za-z\u0008]) \(/g, '$1(')                // n ( A ) -> n(A), A ( 1, 2 ) -> A(1, 2)
    .replace(/-/g, '−');
  t = esc(t).replace(/\u0001/g, '<sup>').replace(/\u0002/g, '</sup>').replace(/\u0003/g, '<sub>').replace(/\u0004/g, '</sub>')
    .replace(/\u0005/g, '{').replace(/\u0006/g, '}')
    .replace(/\u0007(\d+)\u0008/g, (m, i) => `<span class="rm">${esc(lits[+i])}</span>`);
  return `<span class="eq">${t}</span>`;
}
const esc = t => String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
// 수식: 원본 LaTeX 를 KaTeX 로 그려 분수·극한·적분이 교과서처럼 보이게 한다. (한글 파일에는 한글 수식 편집기 수식이 그대로 들어간다)
const texCache = new Map();
function eqHtml(r) {
  if (r.tex != null && window.katex) {
    let h = texCache.get(r.tex);
    if (h === undefined) {
      try { h = window.katex.renderToString('\\displaystyle ' + r.tex, { throwOnError: true, strict: 'ignore' }); } catch { h = null; }
      texCache.set(r.tex, h);
    }
    if (h) return `<span class="eqk">${h}</span>`;
  }
  return eqToHtml(r.eq);
}
// 문장 속 도형 기호: 폭은 글자 크기의 배수
function iconHtml(r) { return `<img class="runic" src="${DATA}${esc(r.img)}" alt="도형 기호" style="width:${r.w / 1000}em">`; }
function runsToHtml(runs) {
  return (runs || []).map(r => r.eq != null ? eqHtml(r) : r.img != null ? iconHtml(r) : (r.u ? `<u>${esc(r.t)}</u>` : esc(r.t ?? ''))).join('');
}
function runsPlain(runs) { return (runs || []).map(r => r.eq != null ? '' : (r.t ?? '')).join(''); }

// ---- filtering
// 문항이 놓이는 자리: 주 분류 + alsoIn(두 과목에 걸치는 문항)
const places = p => [{ subject: p.subject, unit: p.unit }, ...(p.alsoIn || [])];
const match = p => {
  const pl = places(p).filter(x => !F.subject || x.subject === F.subject);
  if (!pl.length) return false;
  if (F.units.length && !pl.some(x => F.units.includes(x.unit))) return false;
  if (F.bands.length && !F.bands.includes(bandOf(p.points))) return false;
  if (F.pts.length && !F.pts.includes(p.points)) return false;
  if (p.rate == null) { if (!F.rnull) return false; }
  else if (p.rate < F.rmin || p.rate > F.rmax) return false;
  if (p.src.year < F.ymin || p.src.year > F.ymax) return false;
  if (F.orgs.length && !F.orgs.includes(p.src.org)) return false;
  if (F.q) {
    p._hay ??= (p.source + ' ' + p.concepts.join(' ') + ' ' + places(p).map(x => x.unit).join(' ') + ' ' + runsPlain(p.stemRuns)).toLowerCase();
    if (!F.q.toLowerCase().split(/\s+/).every(w => p._hay.includes(w))) return false;
  }
  return true;
};
let shown = [];
const when = p => p.src.year * 100 + p.src.month;
const SORTS = {
  new: (a, b) => when(b) - when(a) || String(a.src.grade || '').localeCompare(String(b.src.grade || '')) || (a.src.subject || '').localeCompare(b.src.subject || '') || a.src.no - b.src.no,
  old: (a, b) => when(a) - when(b) || a.src.no - b.src.no,
  hard: (a, b) => b.points - a.points || (a.rate ?? 101) - (b.rate ?? 101) || when(b) - when(a) || a.src.no - b.src.no,
  easy: (a, b) => a.points - b.points || (b.rate ?? -1) - (a.rate ?? -1) || when(b) - when(a) || a.src.no - b.src.no,
};

// ---- UI building
function chip(container, name, value, label, checked, onChange, cls = '') {
  const l = document.createElement('label'); l.className = 'chip ' + cls;
  const i = document.createElement('input'); i.type = name === 'subject' ? 'radio' : 'checkbox'; i.name = name; i.checked = checked;
  const s = document.createElement('span'); s.textContent = label;
  i.addEventListener('change', () => onChange(i.checked, value, i));
  l.append(i, s); container.append(l); return i;
}
const toggle = (arr, v, on) => { const i = arr.indexOf(v); if (on && i < 0) arr.push(v); if (!on && i >= 0) arr.splice(i, 1); };

function buildFilters() {
  const fs = $('f-subject'); fs.textContent = '';
  chip(fs, 'subject', '', '전체', !F.subject, () => { F.subject = ''; F.units = []; buildUnits(); update(true); });
  const present = new Set(problems.flatMap(p => places(p).map(x => x.subject)));
  curriculum.subjects.filter(s => present.has(s.name)).forEach(s =>
    chip(fs, 'subject', s.name, s.name, F.subject === s.name, () => { F.subject = s.name; F.units = []; buildUnits(); update(true); }));
  buildUnits();

  const fb = $('f-band'); fb.textContent = '';
  BANDS.forEach(([, , lab], i) => chip(fb, 'band', i, lab, F.bands.includes(i), (on) => { toggle(F.bands, i, on); update(); }));
  const fp = $('f-pts'); fp.textContent = '';
  [...new Set(problems.map(p => p.points))].sort((a, b) => a - b).forEach(v =>
    chip(fp, 'pts', v, fmtPts(v) + '점', F.pts.includes(v), (on) => { toggle(F.pts, v, on); update(); }, 'sub'));

  const fo = $('f-org'); fo.textContent = '';
  Object.entries(ORG).forEach(([k, lab]) => chip(fo, 'org', k, lab, F.orgs.includes(k), (on) => { toggle(F.orgs, k, on); update(); }));

  years = [...new Set(problems.map(p => p.src.year))].sort((a, b) => a - b);
  for (const id of ['ymin', 'ymax']) {
    const sel = $(id); sel.textContent = '';
    years.forEach(y => sel.append(new Option(y + '년', y)));
  }
  if (!years.includes(F.ymin)) F.ymin = years[0];
  if (!years.includes(F.ymax)) F.ymax = years[years.length - 1];
  $('ymin').value = F.ymin; $('ymax').value = F.ymax;
  $('g-rate').hidden = !problems.some(p => p.rate != null);
  if ($('g-rate').hidden) Object.assign(F, { rmin: 0, rmax: 100, rnull: true });
  $('rmin').value = F.rmin; $('rmax').value = F.rmax; $('rnull').checked = F.rnull; $('q').value = F.q;
}
function buildUnits() {
  const g = $('g-unit'), c = $('f-unit'); c.textContent = '';
  const s = curriculum.subjects.find(s => s.name === F.subject);
  g.hidden = !s;
  if (s) s.units.forEach(u => chip(c, 'unit', u, u, F.units.includes(u), (on) => { toggle(F.units, u, on); update(); }, 'sub'));
}

function cardHtml(p) {
  const rate = p.rate == null ? '' : ` · 정답률 <b>${p.rate}%</b>`;
  const ch = (p.choiceRuns || []).map((r, i) => `<span><span class="n">${'①②③④⑤'[i]}</span>${runsToHtml(r)}</span>`).join('');
  const fig = p.figure ? `<div class="figure"><img src="${DATA}${esc(p.figure)}" alt="문항 그림" loading="lazy"></div>` : '';
  const img = p.image ? `<div class="figure"><img src="${DATA}${esc(p.image)}" alt="문항 이미지" loading="lazy"></div>` : '';
  return `<div class="phead">
      <input class="pick" type="checkbox" aria-label="${esc(p.source)} 선택" data-id="${esc(p.id)}">
      <div class="meta"><span class="src">${esc(p.source)}</span><span class="stats">${fmtPts(p.points)}점${rate} · ${esc(p.type)}</span></div>
    </div>
    <div class="tags">${places(p).map(x => `<span class="tag unit">${esc(x.subject)} · ${esc(x.unit)}</span>`).join('')}${p.concepts.map(c => `<span class="tag">${esc(c)}</span>`).join('')}</div>
    <div class="stem">${runsToHtml(p.stemRuns)}</div>${fig}${img}
    ${ch ? `<div class="choices">${ch}</div>` : ''}`;
}

// 카드는 화면에 필요한 만큼만 그리고, 끝에 가까워지면 더 그린다 (문항 수천 개를 한 번에 그리면 브라우저가 멈춘다)
const PAGE = 24;
let drawn = 0;
const sentinel = $('more');
function appendCards() {
  const frag = document.createDocumentFragment();
  for (const p of shown.slice(drawn, drawn + PAGE)) {
    const d = document.createElement('article'); d.className = 'pcard'; d.dataset.id = p.id; d.innerHTML = cardHtml(p);
    frag.append(d);
  }
  drawn = Math.min(drawn + PAGE, shown.length);
  $('grid').append(frag); syncSel();
  sentinel.hidden = drawn >= shown.length;
  sentinel.textContent = `문항 더 보기 (${drawn} / ${shown.length})`;
}
const moreIO = new IntersectionObserver(es => {
  if (!es[0].isIntersecting || drawn >= shown.length) return;
  appendCards(); moreIO.unobserve(sentinel); moreIO.observe(sentinel);   // 여전히 화면 안이면 한 번 더
}, { rootMargin: '800px' });
sentinel.addEventListener('click', appendCards);

function renderGrid() {
  const g = $('grid'); g.textContent = ''; drawn = 0; sentinel.hidden = true;
  if (!problems.length) { g.innerHTML = '<div class="empty">기출 문항을 옮기고 분류하는 중이에요. 매일 밤 새 문항이 추가돼요.</div>'; return; }
  if (!shown.length) { g.innerHTML = '<div class="empty">조건에 맞는 문항이 없습니다. 필터를 조금 넓혀 보세요.</div>'; return; }
  appendCards(); moreIO.unobserve(sentinel); moreIO.observe(sentinel);
}
function syncSel() {
  const set = new Set(order);
  document.querySelectorAll('.pcard').forEach(c => {
    const on = set.has(c.dataset.id); c.classList.toggle('sel', on); c.querySelector('.pick').checked = on;
    c.classList.toggle('view', typeof pv !== 'undefined' && pv.open && pv.mode === 'one' && c.dataset.id === pv.id);
  });
}

function setSel(id, on) {
  const i = order.indexOf(id);
  if (on && i < 0) order.push(id); else if (!on && i >= 0) order.splice(i, 1);
}
function autoSort() { order = sortProblems(order.map(id => byId.get(id))).map(p => p.id); }

function renderTray() {
  $('tn').textContent = order.length; $('dl').disabled = !order.length;
  $('dn').textContent = order.length; $('dockbar').hidden = !order.length; document.body.classList.toggle('has-dock', !!order.length);
  if (!order.length) closeSheet();
  const ul = $('tlist'); ul.textContent = '';
  if (!order.length) { ul.innerHTML = '<li class="tray-empty">왼쪽에서 문항을 골라 담아 보세요.</li>'; return; }
  order.forEach((id, i) => {
    const p = byId.get(id); const li = document.createElement('li'); li.className = 'titem'; li.draggable = true; li.dataset.i = i;
    li.innerHTML = `<span class="grip" aria-hidden="true">⋮⋮</span><span class="no">${i + 1}</span>
      <span class="t">${esc(p.source)}<small>${fmtPts(p.points)}점 · ${esc(p.unit)}</small></span>
      <button type="button" aria-label="${esc(p.source)} 빼기">×</button>`;
    li.querySelector('button').addEventListener('click', () => { setSel(id, false); refreshSel(); });
    ul.append(li);
  });
}
let dragFrom = null;
$('tlist').addEventListener('dragstart', e => { const li = e.target.closest('.titem'); if (!li) return; dragFrom = +li.dataset.i; li.classList.add('dragging'); e.dataTransfer.effectAllowed = 'move'; try { e.dataTransfer.setData('text/plain', String(dragFrom)); } catch {} });
$('tlist').addEventListener('dragover', e => { const li = e.target.closest('.titem'); if (!li || dragFrom == null) return; e.preventDefault(); document.querySelectorAll('.titem.over').forEach(x => x.classList.remove('over')); li.classList.add('over'); });
$('tlist').addEventListener('dragend', () => { dragFrom = null; document.querySelectorAll('.titem').forEach(x => x.classList.remove('over', 'dragging')); });
$('tlist').addEventListener('drop', e => {
  const li = e.target.closest('.titem'); if (!li || dragFrom == null) return; e.preventDefault();
  const to = +li.dataset.i; const [m] = order.splice(dragFrom, 1); order.splice(to, 0, m); dragFrom = null; refreshSel();
});

function refreshSel() { renderTray(); syncSel(); renderPv(); save(); }

// ---- 시험지 미리보기 (수능 시험지 모양, 한글 파일과 같은 구성)
const pv = { open: false, mode: 'sheet', id: null };
const pvCtx = () => ({ runs: runsToHtml, esc, data: DATA });
const wideScreen = () => matchMedia('(min-width: 901px)').matches;
function openPv(mode, id) {
  if (mode) pv.mode = mode;
  if (id !== undefined) pv.id = id;
  pv.open = true; renderPv();
}
function closePv() { pv.open = false; renderPv(); }
function renderPv() {
  const el = $('pv'); el.classList.toggle('open', pv.open); el.setAttribute('aria-hidden', String(!pv.open)); el.inert = !pv.open;
  document.body.classList.toggle('pv-open', pv.open);
  document.querySelectorAll('.pcard').forEach(c => c.classList.toggle('view', pv.open && pv.mode === 'one' && c.dataset.id === pv.id));
  $('pvN').textContent = order.length;
  $('pvTabOne').setAttribute('aria-selected', String(pv.mode === 'one')); $('pvTabSheet').setAttribute('aria-selected', String(pv.mode === 'sheet'));
  if (!pv.open) return;
  const body = $('pvBody'), foot = $('pvFoot');
  if (pv.mode === 'one') {
    const p = byId.get(pv.id);
    if (!p) { body.innerHTML = '<div class="pv-empty">왼쪽에서 문항을 누르면 시험지 모양으로 보여 드려요.</div>'; foot.textContent = ''; return; }
    const at = order.indexOf(p.id);
    body.innerHTML = singleHtml(p, at >= 0 ? at + 1 : 1, pvCtx()) + `<p class="pv-note">${at >= 0 ? `시험지 ${at + 1}번으로 담겨 있습니다.` : '아직 시험지에 담기지 않았습니다.'}</p>`;
    foot.innerHTML = `<button class="btn primary" id="pvToggle" type="button">${at >= 0 ? '시험지에서 빼기' : '시험지에 담기'}</button><button class="btn" id="pvGoSheet" type="button">시험지 보기</button>`;
    $('pvToggle').addEventListener('click', () => { setSel(p.id, at < 0); if (at < 0 && wideScreen()) { pv.mode = 'sheet'; refreshSel(); scrollPv(order.indexOf(p.id)); } else refreshSel(); });
    $('pvGoSheet').addEventListener('click', () => { pv.mode = 'sheet'; renderPv(); });
  } else {
    const keep = body.scrollTop;
    body.innerHTML = `<div class="pv-set"><input type="text" id="pvTitle" aria-label="시험지 제목" value="${esc($('title').value)}"><label class="check"><input type="checkbox" id="pvAns"${$('ans').checked ? ' checked' : ''}> 정답 포함</label></div>`
      + sheetHtml(order.map(id => byId.get(id)), { title: $('title').value.trim() || '수학 기출 문항지', includeAnswers: $('ans').checked, tools: true, ...pvCtx() });
    body.scrollTop = keep;
    foot.innerHTML = `<button class="btn" id="pvSort" type="button">자동 정렬</button><button class="btn primary" id="pvDl" type="button"${order.length ? '' : ' disabled'}>한글 파일 받기</button>`;
    $('pvSort').addEventListener('click', () => { autoSort(); refreshSel(); });
    $('pvDl').addEventListener('click', openSheet);
  }
}
function scrollPv(idx) {
  const b = document.querySelector(`#pvBody .pp-blk[data-pv="${idx}"]`); if (!b) return;
  b.scrollIntoView({ block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
  b.classList.remove('flash'); void b.offsetWidth; b.classList.add('flash');
}
function update(push = false) {
  shown = problems.filter(match).sort(SORTS[sortKey]);
  $('count').innerHTML = `<b>${shown.length}</b>개 문항 <span class="muted" style="font-weight:400">(전체 ${problems.length}개)</span>`;
  renderGrid(); save(); syncUrl(push);
}

// ---- events
$('grid').addEventListener('click', e => {
  const card = e.target.closest('.pcard'); if (!card) return;
  const id = card.dataset.id;
  if (e.target.classList.contains('pick')) {
    setSel(id, e.target.checked); refreshSel();
    // 담으면 오른쪽에 시험지가 쌓여 보인다 (좁은 화면에서는 '미리보기' 버튼으로)
    if (e.target.checked && wideScreen()) { openPv('sheet'); scrollPv(order.indexOf(id)); }
  } else { openPv('one', id); }
});
$('selAll').addEventListener('click', () => { const have = new Set(order); const ids = shown.map(p => p.id).filter(id => !have.has(id)); if (ids.length > 100 && !confirm(`${ids.length}문항을 모두 담을까요? 필터로 좁힌 뒤 담으면 시험지가 가벼워집니다.`)) return; if (ids.length) { order = sortProblems([...order, ...ids].map(id => byId.get(id))).map(p => p.id); } refreshSel(); });
$('selNone').addEventListener('click', () => { order = []; refreshSel(); });
$('autosort').addEventListener('click', () => { autoSort(); refreshSel(); });
$('title').addEventListener('input', () => { save(); if (pv.open && pv.mode === 'sheet') renderPv(); });
$('ans').addEventListener('change', () => { save(); if (pv.open && pv.mode === 'sheet') renderPv(); });
$('pvOpen').addEventListener('click', () => openPv('sheet')); $('dockPv').addEventListener('click', () => openPv('sheet'));
$('pvClose').addEventListener('click', closePv);
$('pvBody').addEventListener('click', e => {
  const btn = e.target.closest('.pp-tools button'); if (!btn) return;
  const id = btn.parentElement.dataset.id, i = order.indexOf(id); if (i < 0) return;
  const act = btn.dataset.act, keep = $('pvBody').scrollTop;
  if (act === 'del') order.splice(i, 1);
  else { const j = act === 'up' ? i - 1 : i + 1; if (j < 0 || j >= order.length) return; [order[i], order[j]] = [order[j], order[i]]; }
  refreshSel(); $('pvBody').scrollTop = keep;
});
$('pvBody').addEventListener('input', e => {   // 제목·정답 포함은 왼쪽 담기 패널과 같은 값
  if (e.target.id === 'pvTitle') { $('title').value = e.target.value; save(); }
});
$('pvBody').addEventListener('change', e => {
  if (e.target.id === 'pvAns') { $('ans').checked = e.target.checked; save(); renderPv(); }
  if (e.target.id === 'pvTitle') renderPv();
});
$('pvTabOne').addEventListener('click', () => { pv.mode = 'one'; renderPv(); });
$('pvTabSheet').addEventListener('click', () => { pv.mode = 'sheet'; renderPv(); });
let qTimer = 0;
$('q').addEventListener('input', e => { clearTimeout(qTimer); qTimer = setTimeout(() => { F.q = e.target.value.trim(); update(); }, 180); });
$('sort').addEventListener('change', e => { sortKey = SORTS[e.target.value] ? e.target.value : 'new'; try { localStorage.setItem(LS + ':sort', sortKey); } catch {} update(); });
document.addEventListener('keydown', e => { if (e.key === '/' && !e.target.closest('input, textarea, select')) { e.preventDefault(); document.querySelector('details.filters-wrap').open = true; $('q').focus(); } });
$('top').addEventListener('click', () => scrollTo({ top: 0, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }));
addEventListener('scroll', () => { $('top').hidden = scrollY < 1200; }, { passive: true });
const num = (id, key, d) => $(id).addEventListener('input', e => { const v = parseFloat(e.target.value); F[key] = Number.isFinite(v) ? v : d; update(); });
num('rmin', 'rmin', 0); num('rmax', 'rmax', 100);
$('rnull').addEventListener('change', e => { F.rnull = e.target.checked; update(); });
$('ymin').addEventListener('change', e => { F.ymin = +e.target.value; update(); });
$('ymax').addEventListener('change', e => { F.ymax = +e.target.value; update(); });
$('reset').addEventListener('click', () => {
  Object.assign(F, structuredClone(DEF));
  buildFilters(); update();
});

function setStatus(msg, err) { for (const id of ['status', 'sheetStatus']) { const s = $(id); s.textContent = msg; s.classList.toggle('err', !!err); } }
function openSheet() {
  if (!order.length) return;
  const title = $('title').value.trim() || '수학 기출 문항지';
  $('sheetN').textContent = order.length; $('sheetName').textContent = title; $('sheetAns').textContent = $('ans').checked ? '포함' : '미포함';
  $('sheetStatus').textContent = ''; $('sheetStatus').classList.remove('err');
  $('sheetList').innerHTML = order.map((id, i) => { const p = byId.get(id);
    return `<li><span class="no">${i + 1}</span><span>${esc(p.source)}<small>${fmtPts(p.points)}점 · ${esc(places(p).map(x => x.unit).join(' / '))}</small></span></li>`; }).join('');
  $('sheet').hidden = false; $('sheetOk').focus();
}
function closeSheet() { $('sheet').hidden = true; }
$('dockBtn').addEventListener('click', openSheet);
$('sheetClose').addEventListener('click', closeSheet); $('sheetCancel').addEventListener('click', closeSheet);
$('sheet').addEventListener('click', e => { if (e.target === $('sheet')) closeSheet(); });
document.addEventListener('keydown', e => { if (e.key !== 'Escape') return; if (!$('sheet').hidden) closeSheet(); else if (pv.open) closePv(); });
$('sheetOk').addEventListener('click', async () => { $('sheetOk').disabled = true; await doDownload(); $('sheetOk').disabled = false; if (!$('sheetStatus').classList.contains('err')) closeSheet(); });
$('dl').addEventListener('click', () => doDownload());
async function doDownload() {
  if (!order.length) return;
  const btn = $('dl'); btn.disabled = true; setStatus('만드는 중…');
  try {
    const [template, style] = await Promise.all([
      fetch('/templates/exam-2col.hwpx').then(r => { if (!r.ok) throw new Error('양식 파일을 불러오지 못했습니다'); return r.arrayBuffer(); }),
      fetch('/templates/exam-2col.json').then(r => { if (!r.ok) throw new Error('양식 정보를 불러오지 못했습니다'); return r.json(); }),
    ]);
    if (!window.JSZip) await new Promise((ok, no) => { const s = document.createElement('script'); s.src = '/js/vendor/jszip.min.js'; s.onload = ok; s.onerror = () => { s.remove(); no(new Error('JSZip을 불러오지 못했습니다. 인터넷 연결을 확인해 주세요')); }; document.head.append(s); });
    if (!window.JSZip) throw new Error('JSZip을 불러오지 못했습니다. 인터넷 연결을 확인해 주세요');
    const title = $('title').value.trim() || '수학 기출 문항지';
    const bytes = await buildExamHwpx({
      JSZip: window.JSZip, template, style, problems: order.map(id => byId.get(id)),
      loadImage: path => fetch(DATA + path).then(r => { if (!r.ok) throw new Error('그림을 불러오지 못했습니다'); return r.arrayBuffer(); }),
      options: { title, includeAnswers: $('ans').checked, sort: false },
    });
    const blob = new Blob([bytes], { type: 'application/x-hwpx' });
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob);
    a.download = title.replace(/[\\/:*?"<>|]+/g, '_') + '.hwpx'; a.style.display = 'none'; document.body.append(a); a.click();
    setTimeout(() => { a.remove(); URL.revokeObjectURL(a.href); }, 10000);
    setStatus('완료 — 파일을 내려받았습니다.');
  } catch (err) { console.error(err); setStatus('오류: ' + (err.message || err), true); }
  finally { btn.disabled = !order.length; }
}

// ---- init
(async () => {
  try {
    [problems, curriculum] = await Promise.all([fetch(DATA + 'problems.json').then(r => r.json()), fetch(DATA + 'curriculum.json').then(r => r.json())]);
  } catch (e) { $('grid').innerHTML = '<div class="empty">문항 데이터를 불러오지 못했습니다.</div>'; return; }
  byId = new Map(problems.map(p => [p.id, p]));
  try { const k = localStorage.getItem(LS + ':sort'); if (SORTS[k]) sortKey = k; } catch {}
  $('sort').value = sortKey;
  const s = load();
  if (s) {
    if (s.F && !location.search) Object.assign(F, s.F);
    if (Array.isArray(s.order)) order = s.order.filter(id => byId.has(id));
    if (s.title) $('title').value = s.title;
    if (typeof s.ans === 'boolean') $('ans').checked = s.ans;
  }
  if (!s || !s.order) order = [];
  if (location.search) Object.assign(F, fromQuery(location.search));
  $('grid').removeAttribute('aria-busy');
  buildFilters(); update(); renderTray(); syncSel(); renderPv();
  window.addEventListener('popstate', () => {
    Object.assign(F, structuredClone(DEF), fromQuery(location.search));
    buildFilters(); shown = problems.filter(match).sort(SORTS[sortKey]);
    $('count').innerHTML = `<b>${shown.length}</b>개 문항 <span class="muted" style="font-weight:400">(전체 ${problems.length}개)</span>`;
    renderGrid(); save();
  });
})();
