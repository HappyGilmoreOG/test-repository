// Page behavior: form, results, saving. State is one plain object: {tool, name, id, v:{toolId:{field:value}}}.
{
const $ = i => document.getElementById(i), KEY = 'plant-sizing-1', clone = o => JSON.parse(JSON.stringify(o));
const fields = T => T.groups.flatMap(g => g[1]);
const defaults = T => ({ ...Object.fromEntries(fields(T).map(f => [f[0], f[3]])), ...(T.rows ? { rows: clone(T.rows.def) } : {}) });
const byId = id => TOOLS.find(x => x.id === id);
let S = fill({}), out = {};
function fill(s) { const v = {}; TOOLS.forEach(T => v[T.id] = { ...defaults(T), ...(s.v?.[T.id] || {}) }); return { tool: byId(s.tool) ? s.tool : 'pipe', name: s.name || '', id: s.id || '', saved: s.saved || '', v }; }
const store = () => { try { localStorage.setItem(KEY, JSON.stringify(S)); } catch {} };
const vis = (f, v) => !f[4].show || f[4].show(v), unit = (f, v) => typeof f[2] === 'function' ? f[2](v) : f[2], opts = (f, v) => typeof f[4].opts === 'function' ? f[4].opts(v) : f[4].opts;
const num = x => typeof x === 'number' ? x : x == null || String(x).trim() === '' ? NaN : +String(x).replace(/,/g, '');

// ---------- run one tool with checked inputs ----------
function compute(id) {
  const T = byId(id), v = S.v[id], c = { ...v }, bad = [];
  for (const f of fields(T)) {
    if (f[4].opts) continue;
    const n = num(v[f[0]]); c[f[0]] = n;
    if (!vis(f, v)) { if (!isFinite(n)) c[f[0]] = f[3]; continue; }
    if (!(n >= f[4].min && n <= f[4].max) || (f[4].int && n % 1)) bad.push([f[0], `${f[1]}: enter ${f[4].int ? 'a whole number' : 'a number'} from ${nf(f[4].min)} to ${nf(f[4].max)}.`]);
  }
  if (T.rows) c.rows = v.rows.map((r, i) => { const o = { ...r }; T.rows.cols.forEach(([k, l, x]) => { if (k === 'name' || Array.isArray(x)) return; o[k] = num(r[k]); if (typeof x === 'function' && !x(r)) { if (!isFinite(o[k])) o[k] = 0; return; } if (!(o[k] >= 0 && o[k] < 1e7) || ((k === 'n' || k === 'run') && o[k] % 1) || (k === 'use' && o[k] > 200)) bad.push(['r' + i + k, `${r.name || 'Row ' + (i + 1)}, ${l.toLowerCase()}: enter a valid number.`]); }); return o; });
  if (bad.length) return { bad };
  try { return T.run(c); } catch (e) { console.error(e); return { err: 'These inputs could not be calculated. Check for a value that does not fit the others.' }; }
}

// ---------- results ----------
function show() {
  const T = byId(S.tool); out = compute(S.tool);
  const fail = out.bad || out.err, W = Math.max($('pic').clientWidth, 280);
  $('big').textContent = out.bad ? 'Check inputs' : out.err ? 'Not possible' : out.big; $('sub').textContent = out.err || (out.bad ? out.bad[0][1] : out.sub);
  $('strip').textContent = fail ? $('big').textContent + '. ' + $('sub').textContent : `${T.name}: ${out.big}`;
  $('figs').innerHTML = fail ? '' : out.figs.map(([l, v, u]) => `<div><dt>${esc(l)}</dt><dd>${esc(v)} <small>${esc(u)}</small></dd></div>`).join('');
  $('pic').innerHTML = fail ? '' : `<svg viewBox="0 0 ${W} 260" role="img" aria-label="Diagram of the ${esc(T.title.toLowerCase())}">${out.draw(W)}</svg>`;
  const mark = { ok: 'Good', wa: 'Note', no: 'Problem' };
  $('checks').innerHTML = (out.bad ? out.bad.map(b => ['no', b[1]]) : out.err ? [['no', out.err]] : out.checks).map(([k, s]) => `<li class="${k}"><b>${mark[k]}</b>${esc(s)}</li>`).join('');
  $('tables').innerHTML = fail ? '' : (out.curve ? '<h3>System curve</h3><div id="curve" class="scroll"></div>' : '') + out.tables.map(q => `<h3>${esc(q.cap)}</h3><div class="scroll" tabindex="0" role="region" aria-label="${esc(q.cap)}"><table><thead><tr>${q.head.map(h => `<th scope="col">${esc(h)}</th>`).join('')}</tr></thead><tbody>${q.rows.map((r, i) => `<tr${i === q.pick ? ' class="p"' : ''}>${r.map(c => `<td>${esc(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`).join('');
  if (!fail && out.curve) curve();
  document.querySelectorAll('#form .bad').forEach(e => e.classList.remove('bad'));
  (out.bad || []).forEach(([k]) => { const e = $('i-' + k); e?.closest('.f,label')?.classList.add('bad'); });
  store(); window.claude?.hot?.snapshot?.(() => S);
}
function curve() {
  const el = $('curve'), W = Math.max(el.clientWidth, 280), H = 220, [q0, h0] = out.point, C = out.curve, qm = C[C.length - 1][0], ys = C.map(p => p[1]), hi = Math.max(...ys) * 1.08, lo = Math.min(0, ...ys);
  const X = q => 46 + q / qm * (W - 62), Y = h => 186 - (h - lo) / (hi - lo) * 172, st = 10 ** Math.floor(Math.log10(hi / 2)), step = [1, 2, 5, 10].map(k => k * st).find(k => hi / k <= 5);
  let g = ''; for (let h = 0; h <= hi; h += step) g += `<path d="M46 ${Y(h)}H${W - 16}" stroke="var(--line)"/><text x="40" y="${Y(h) + 5}" text-anchor="end">${nf(h)}</text>`;
  const px = X(q0), py = Y(h0);
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" role="img" aria-label="Head needed against flow" style="display:block" fill="var(--mut)" font-size="14">${g}<path d="${C.map((p, i) => (i ? 'L' : 'M') + X(p[0]) + ' ' + Y(p[1])).join('')}" fill="none" stroke="var(--link)" stroke-width="3"/><circle cx="${px}" cy="${py}" r="7" fill="var(--hot)" stroke="var(--bg)" stroke-width="2"/><text x="${px - 12}" y="${py - 12}" text-anchor="end" fill="var(--ink)" font-weight="600">${nf(q0)} gpm, ${nf(h0)} ft</text><text x="46" y="210">0</text><text x="${W - 16}" y="210" text-anchor="end">${nf(qm)} gpm</text><text x="52" y="14">Head, ft</text></svg>`;
}

// ---------- form ----------
function form() {
  const T = byId(S.tool), v = S.v[S.tool], a = document.activeElement?.id;
  $('ttl').textContent = T.title; $('basis').innerHTML = T.basis.map(b => `<li>${esc(b)}</li>`).join('');
  document.querySelectorAll('#nav a').forEach(e => e.dataset.t === S.tool ? e.setAttribute('aria-current', 'page') : e.removeAttribute('aria-current'));
  const sel = (id, o, val, k) => `<select id="${id}" ${k}>${o.map(([x, l]) => `<option value="${x}"${String(val) === x ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
  const pulls = (T.pulls || []).map((p, i) => `<button type="button" data-pull="${i}">${p[0]}</button>`).join('');
  const rows = T.rows ? `<fieldset><legend>${T.rows.h}</legend>${v.rows.map((r, i) => `<div class="row">${T.rows.cols.map(([k, l, x]) => typeof x === 'function' && !x(r) ? '' : `<label class="${k === 'name' ? 'l' : ''}">${l}${Array.isArray(x) ? sel('i-r' + i + k, x, r[k], `data-r="${i}" data-k="${k}"`) : `<input id="i-r${i}${k}" data-r="${i}" data-k="${k}" ${k === 'name' ? 'maxlength="60"' : 'inputmode="decimal"'} value="${esc(r[k])}">`}</label>`).join('')}<button type="button" data-del="${i}" aria-label="Remove ${esc(r.name)}">Remove</button></div>`).join('')}<div class="acts"><button type="button" data-add>Add a row</button></div></fieldset>` : '';
  $('form').innerHTML = (pulls ? `<div class="acts">${pulls}</div>` : '') + rows + T.groups.map(([h, fs]) => { const q = fs.filter(f => vis(f, v)); return q.length ? `<fieldset><legend>${h}</legend>${q.map(f => {
    const id = 'i-' + f[0], hint = f[4].hint ? `<small>${f[4].hint}</small>` : '';
    return f[4].opts ? `<div class="f w"><label for="${id}">${f[1]}${hint}</label>${sel(id, opts(f, v), v[f[0]], `data-f="${f[0]}"`)}</div>` : `<div class="f"><label for="${id}">${f[1]}${hint}</label><div class="u"><input id="${id}" data-f="${f[0]}" inputmode="${f[4].min < 0 ? 'text' : 'decimal'}" value="${esc(v[f[0]])}"><span>${unit(f, v)}</span></div></div>`; }).join('')}</fieldset>` : ''; }).join('') + '<div class="acts"><button type="button" data-reset>Reset this tool to the example</button></div>';
  if (a && a.startsWith('i-')) $(a)?.focus();
  show();
}
$('form').addEventListener('submit', e => e.preventDefault());
$('form').addEventListener('input', e => {
  const d = e.target.dataset, v = S.v[S.tool], isSel = e.target.tagName === 'SELECT';
  if (d.f) {
    v[d.f] = e.target.value;
    if (isSel) { const f = fields(byId(S.tool)).find(x => x[0] === d.f); if (f[4].set) Object.assign(v, f[4].set(e.target.value)); fields(byId(S.tool)).forEach(q => { if (q[4].opts) { const o = opts(q, v); if (!o.some(x => x[0] === String(v[q[0]]))) v[q[0]] = o[Math.min(3, o.length - 1)][0]; } }); }
  } else if (d.k) v.rows[+d.r][d.k] = e.target.value;
  isSel ? form() : show();
});
let undo = null;
const say = (s, act) => { $('msg').textContent = s; if (act) { const b = document.createElement('button'); b.type = 'button'; b.textContent = 'Undo'; b.style.marginLeft = '10px'; b.onclick = () => { S.v[act.t] = act.v; undo = null; say(''); form(); }; $('msg').append(b); } };
$('form').addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b) return; const T = byId(S.tool), v = S.v[S.tool], d = b.dataset, old = { t: S.tool, v: clone(v) };
  if ('add' in d) { v.rows.push(clone(T.rows.add)); form(); $('i-r' + (v.rows.length - 1) + 'name').select(); }
  else if (d.del) { const [r] = v.rows.splice(+d.del, 1); form(); say(`Removed ${r.name || 'row'}.`, old); }
  else if ('reset' in d) { S.v[S.tool] = defaults(T); form(); say(`${T.name} is back to the example.`, old); }
  else if (d.pull) {
    const [, src, fn] = T.pulls[+d.pull];
    if (src === '*') {
      const got = MOTOR_SRC.flatMap(([id, f]) => { const r = compute(id); return r.raw ? (f(r.raw) || []).map(x => ({ ...x, use: Math.round(x.use), src: id })) : []; });
      // A re-pull updates what it added before; the matching example rows give way too.
      v.rows = v.rows.filter(r => !r.src && !(JSON.stringify(T.rows.def).includes(JSON.stringify(r)) && /^(Ammonia|Air) compressors$/.test(r.name))).concat(got); form(); say(`Brought in ${got.length} motor groups from the pump, compressed air and ammonia compressor tools.`, old);
    } else { const r = compute(src), n = r.raw && fn(r.raw); if (!n) return say(`${byId(src).name} has no result for this. Check that tool first.`); Object.assign(v, n); form(); say(`Filled in from ${byId(src).name}.`, old); }
  }
});

// ---------- navigation ----------
$('nav').innerHTML = TOOLS.map(T => `<a href="#${T.id}" data-t="${T.id}">${T.name}</a>`).join('');
const route = () => { const h = location.hash.slice(1); if (byId(h) && h !== S.tool) { S.tool = h; say(''); form(); document.querySelector('#nav [aria-current]')?.scrollIntoView({ block: 'nearest', inline: 'center' }); } };
$('nav').addEventListener('click', e => { const id = e.target.dataset.t; if (!id) return; e.preventDefault(); S.tool = id; try { history.replaceState(null, '', '#' + id); } catch {} say(''); form(); });
addEventListener('hashchange', route);
const seen = new IntersectionObserver(([e]) => $('strip').hidden = e.isIntersecting || e.boundingClientRect.top > 0); seen.observe($('big'));
let lastW = 0; const ro = new ResizeObserver(() => { const w = $('pic').clientWidth; if (w !== lastW) { lastW = w; show(); } }); ro.observe($('pic'));

// ---------- calc sheet ----------
function sheet() {
  const T = byId(S.tool), v = S.v[S.tool], L = [T.title, S.name && 'Project: ' + S.name, 'Date: ' + new Date().toLocaleDateString(), '', 'INPUTS'];
  if (T.rows) v.rows.forEach(r => L.push('  ' + T.rows.cols.filter(c => typeof c[2] !== 'function' || c[2](r)).map(([k, l, x]) => k === 'name' ? r.name : `${l}: ${Array.isArray(x) ? x.find(o => o[0] === r[k])?.[1] : r[k]}`).join(' | ')));
  fields(T).filter(f => vis(f, v)).forEach(f => L.push(`  ${f[1]}: ${f[4].opts ? opts(f, v).find(o => o[0] === String(v[f[0]]))?.[1] : v[f[0]] + ' ' + unit(f, v)}`));
  L.push('', 'RESULT', '  ' + out.big, '  ' + out.sub, ...out.figs.map(f => `  ${f[0]}: ${f[1]} ${f[2]}`));
  out.tables.forEach(q => L.push('', q.cap.toUpperCase(), q.head.join('\t'), ...q.rows.map((r, i) => r.join('\t') + (i === q.pick ? '\t<' : ''))));
  L.push('', 'CHECKS', ...out.checks.map(c => '  ' + { ok: 'Good', wa: 'Note', no: 'Problem' }[c[0]] + ': ' + c[1]), '', 'BASIS', ...T.basis.map(b => '  ' + b), '', 'Preliminary sizing. Confirm with manufacturer ratings and adopted codes.');
  return L.filter(x => x !== '' || true).filter(x => x !== false && x != null).join('\n');
}
$('copy').onclick = async () => { if (!out.big) return say('Fix the inputs first, then copy.'); try { await navigator.clipboard.writeText(sheet()); say('Calc sheet copied. Paste it into Word, Excel or email.'); } catch { say('Your browser blocked copying.'); } };

// ---------- saved projects (private to each signed-in person) ----------
let conn; const db = () => conn ??= (async () => { const d = await window.claude?.use?.('db'), u = await window.claude?.use?.('user'); if (!d || !u) return null; const id = await u.id(); return id ? { d, path: 'data/users/' + id } : null; })().catch(() => null).then(r => { if (!r) conn = null; return r; });
const limit = p => Promise.race([p, new Promise((_, n) => setTimeout(() => n(new Error('timeout')), 12000))]);
const NOSAVE = 'Saving needs you signed in to Claude. Your entries stay in this browser for now.';
$('pname').oninput = e => { S.name = e.target.value; store(); };
$('save').onclick = async () => {
  const name = S.name.trim(); if (!name) { say('Give the project a name first.'); return $('pname').focus(); }
  $('save').disabled = true; say('Saving…');
  try {
    const c = await limit(db()); if (!c) return say(NOSAVE);
    const id = S.id && S.saved === name ? S.id : 'p' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    await limit(c.d.doc(c.path + '/' + id).set({ name, at: Date.now(), state: JSON.stringify({ v: S.v, tool: S.tool }) }));
    S.id = id; S.saved = name; store(); say(`Saved “${name}” with all ${TOOLS.length} tools. Change the name to save a separate copy.`);
  } catch { say('Could not save. Check your connection and try again.'); } finally { $('save').disabled = false; }
};
$('open').onclick = async () => {
  $('dlg').showModal(); $('list').textContent = 'Loading…';
  try {
    const c = await limit(db()); if (!c) return $('list').textContent = NOSAVE;
    const s = await limit(c.d.collection(c.path).get()), docs = s.docs.map(x => ({ id: x.id, ...x.data() })).filter(x => x.state).sort((a, b) => b.at - a.at);
    $('list').textContent = docs.length ? '' : 'Nothing saved yet. Name your project at the top of the page and press Save.';
    docs.forEach(p => { const r = document.createElement('div'); r.className = 'pj'; r.innerHTML = `<span>${esc(p.name)}<small>${esc(new Date(p.at).toLocaleString())}</small></span><button>Open</button><button>Delete</button>`; const [o, x] = r.querySelectorAll('button');
      o.onclick = () => { S = fill({ ...JSON.parse(p.state), name: p.name, saved: p.name, id: p.id }); $('pname').value = S.name; $('dlg').close(); form(); say(`Opened “${p.name}”.`); };
      x.onclick = async () => { if (x.dataset.sure) { x.disabled = true; try { await limit(c.d.doc(c.path + '/' + p.id).delete()); r.remove(); if (S.id === p.id) { S.id = S.saved = ''; store(); } } catch { x.disabled = false; x.textContent = 'Try again'; } } else { x.dataset.sure = 1; x.textContent = 'Really delete?'; } };
      $('list').append(r); });
  } catch { $('list').textContent = 'Could not load your projects. Close this and try again.'; }
};
$('close').onclick = () => $('dlg').close();

// ---------- start ----------
function start(d) { let s = d && d.v ? d : null; if (!s) try { s = JSON.parse(localStorage.getItem(KEY)); } catch {} S = fill(s || {}); const h = location.hash.slice(1); if (byId(h)) S.tool = h; $('pname').value = S.name; form(); }
start();
window.claude?.hot?.ready?.(d => { if (d?.v) start(d); });
}
