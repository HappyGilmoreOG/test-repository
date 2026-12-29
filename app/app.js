// Page behavior: form, results, saving. State is one plain object: {tool, name, id, v:{toolId:{field:value}}}.
{
const $ = i => document.getElementById(i), KEY = 'plant-sizing-1', clone = o => JSON.parse(JSON.stringify(o));
const fields = T => T.groups.flatMap(g => g[1]);
const defaults = T => ({ ...Object.fromEntries(fields(T).map(f => [f[0], f[3]])), ...(T.rows ? { rows: clone(T.rows.def) } : {}) });
const byId = id => TOOLS.find(x => x.id === id);
let S = fill({}), out = {}, lib = [], lastPick = '';
const LIQ_TOOLS = ['pipe', 'pump', 'hx', 'valve', 'boiler', 'comp'];
function fill(s) {
  if (s.v?.pump && !s.v.pump.rows) s.v.pump.rows = [];                 // saved before pump equipment existed: its drop is in the single field
  if (s.v?.hx && !s.v.hx.use) s.v.hx.use = 'any';                       // saved before the purpose choice existed
  const v = {}; TOOLS.forEach(T => v[T.id] = { ...defaults(T), ...(s.v?.[T.id] || {}) }); TOOLS.forEach(T => { if (T.rows) v[T.id].rows = v[T.id].rows.map(r => Equip.migrate(T.id, r)); }); return { tool: byId(s.tool) ? s.tool : 'pipe', name: s.name || '', id: s.id || '', saved: s.saved || '', v }; }
const store = () => { try { localStorage.setItem(KEY, JSON.stringify(S)); } catch {} };
const hasRows = (T, v) => T.rows && (!T.rows.show || T.rows.show(v));
const vis = (f, v) => !f[4].show || f[4].show(v), lab = (f, v) => typeof f[1] === 'function' ? f[1](v) : f[1], rowIn = (T, r, v) => Equip.inputs(T.id, r).filter(q => !(T.rows.hide?.(v, r) || []).includes(q[0])), unit = (f, v) => typeof f[2] === 'function' ? f[2](v) : f[2], opts = (f, v) => typeof f[4].opts === 'function' ? f[4].opts(v) : f[4].opts;
const num = x => typeof x === 'number' ? x : x == null || String(x).trim() === '' ? NaN : +String(x).replace(/,/g, '');

// ---------- run one tool with checked inputs ----------
function compute(id) {
  const T = byId(id), v = S.v[id], c = { ...v }, bad = [];
  for (const f of fields(T)) {
    if (f[4].opts) { if (vis(f, v) && !opts(f, v).some(o => o[0] === String(v[f[0]]))) bad.push([f[0], `${lab(f, v)}: pick a choice from the list.`]); continue; }
    const n = num(v[f[0]]); c[f[0]] = n;
    if (!vis(f, v)) { if (!isFinite(n)) c[f[0]] = f[3]; continue; }
    if (!(n >= f[4].min && n <= f[4].max) || (f[4].int && n % 1)) bad.push([f[0], `${lab(f, v)}: enter ${f[4].int ? 'a whole number' : 'a number'} from ${nf(f[4].min)} to ${nf(f[4].max)}.`]);
  }
  if (T.rows && !hasRows(T, v)) c.rows = []; else if (T.rows) c.rows = v.rows.map((r, i) => {
    const o = { ...r };
    Equip.inputs(id, r).forEach(([k, l, , q]) => {
      if (q.blank && !String(r[k]).trim()) { o[k] = q.none === undefined ? 0 : q.none; return; }
      const n = num(r[k]); if (Array.isArray(q)) { if (isFinite(n)) o[k] = n; return; }
      o[k] = n; if (!(n >= q.min && n <= q.max) || (q.int && n % 1)) bad.push(['r' + i + k, `${r.name || 'Row ' + (i + 1)}, ${l}: enter ${q.int ? 'a whole number' : 'a number'} from ${nf(q.min)} to ${nf(q.max)}.`]);
    });
    return o;
  });
  if (T.rows && !bad.length) c.rows = c.rows.map((r, i) => { const o = Equip.toEngine(id, r, c); if (o.e) bad.push(['r' + i + (o.k || 'b'), `${r.name || 'Row ' + (i + 1)}: ${o.e}.`]); return o; });
  if (bad.length) return { bad };
  try { return T.run(c); } catch (e) { console.error(e); return { err: 'These inputs could not be calculated. Check for a value that does not fit the others.' }; }
}

// ---------- results ----------
let legend = [];
const terms = a => a.map(g => `<dt>${esc(g.term)}</dt><dd>${esc(g.text)}</dd>`).join('');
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
  if (T.rows) { const got = fail ? [] : T.rows.from(out.raw); S.v[S.tool].rows.forEach((r, i) => { const e = $('o-r' + i); if (e) e.textContent = got[i] ? 'Adds ' + T.rows.out(got[i]) : ''; }); }
  document.querySelectorAll('#form .bad').forEach(e => e.classList.remove('bad'));
  (out.bad || []).forEach(([k]) => { const e = $('i-' + k); e?.closest('.f,label')?.classList.add('bad'); });
  legend = glossaryFor([T.name, ...['ttl', 'big', 'sub', 'figs', 'form', 'checks', 'tables', 'basis'].map(k => $(k).innerText)].join('\n')); $('gl').innerHTML = terms(legend);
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
  const sel = (id, o, val, k) => {                                      // choices may carry a group name
    const one = ([x, l]) => `<option value="${esc(x)}"${String(val) === x ? ' selected' : ''}>${esc(l)}</option>`, g = new Map(); o.forEach(q => g.set(q[2], [...(g.get(q[2]) || []), q]));
    const gone = o.some(q => q[0] === String(val)) ? '' : `<option value="${esc(val)}" selected>Choose again</option>`;
    return `<select id="${id}" ${k}>${gone}${[...g].map(([n, q]) => n ? `<optgroup label="${n}">${q.map(one).join('')}</optgroup>` : q.map(one).join('')).join('')}</select>`; };
  const pulls = (T.pulls || []).map((p, i) => `<button type="button" data-pull="${i}">${p[0]}</button>`).join('');
  const rows = hasRows(T, v) ? `<fieldset><legend>${T.rows.h}</legend>${T.rows.help ? `<p class="help">${typeof T.rows.help === 'function' ? T.rows.help(v) : T.rows.help}</p>` : ''}<div class="add"><label for="eqpick">Pick equipment to add</label>${picker(S.tool)}<button type="button" class="go" data-add>Add</button></div><div class="acts"><button type="button" data-mine>Create my own equipment</button></div>${v.rows.map((r, i) => `<div class="row"><label class="l">${esc(Equip.item(S.tool, r).label)}<input id="i-r${i}name" data-r="${i}" data-k="name" maxlength="60" value="${esc(r.name)}"></label>${rowIn(T, r, v).map(([k, l, , q]) => `<label>${l}${Array.isArray(q) ? sel('i-r' + i + k, q, r[k], `data-r="${i}" data-k="${k}"`) : `<input id="i-r${i}${k}" data-r="${i}" data-k="${k}"${q.blank ? ' placeholder="Optional"' : ''} inputmode="${q.min < 0 ? 'text' : 'decimal'}" value="${esc(r[k])}">`}</label>`).join('')}<output id="o-r${i}"></output><button type="button" data-del="${i}" aria-label="Remove ${esc(r.name)}">Remove</button></div>`).join('')}</fieldset>` : '';
  $('form').innerHTML = (pulls ? `<div class="acts">${pulls}</div>` : '') + (T.rows?.after ? '' : rows) + T.groups.map(([h, fs], gi) => { const q = fs.filter(f => vis(f, v)), tail = T.rows?.after === gi + 1 ? rows : ''; return (q.length ? `<fieldset><legend>${typeof h === 'function' ? h(v) : h}</legend>${q.map(f => {
    const id = 'i-' + f[0], hint = f[4].hint ? `<small>${f[4].hint}</small>` : '';
    return f[4].opts ? `<div class="f w"><label for="${id}">${lab(f, v)}${hint}</label>${sel(id, opts(f, v), v[f[0]], `data-f="${f[0]}"`)}</div>` : `<div class="f"><label for="${id}">${lab(f, v)}${hint}</label><div class="u"><input id="${id}" data-f="${f[0]}" inputmode="${f[4].min < 0 ? 'text' : 'decimal'}" value="${esc(v[f[0]])}"><span>${unit(f, v)}</span></div></div>`; }).join('')}</fieldset>` : '') + tail; }).join('') + '<div class="acts">' + (LIQ_TOOLS.includes(S.tool) ? '<button type="button" data-liq>Create my own liquid</button>' : '') + '<button type="button" data-reset>Reset this tool to the example</button></div>';
  if (a && a.startsWith('i-')) $(a)?.focus();
  show();
}
// A choice that is no longer in its list goes back to automatic, or to a middling size
const fixOpts = v => fields(byId(S.tool)).forEach(q => { if (q[4].opts) { const o = opts(q, v); if (o.length && !o.some(x => x[0] === String(v[q[0]]))) v[q[0]] = o[0][0] === 'auto' ? 'auto' : o[Math.min(3, o.length - 1)][0]; } });
$('form').addEventListener('submit', e => e.preventDefault());
$('form').addEventListener('input', e => {
  if (e.target.id === 'eqpick') { lastPick = e.target.value; return; }
  const d = e.target.dataset, v = S.v[S.tool], isSel = e.target.tagName === 'SELECT';
  if (d.f) {
    const before = { t: S.tool, v: clone(v) }; v[d.f] = e.target.value;
    if (isSel) { const f = fields(byId(S.tool)).find(x => x[0] === d.f); if (f[4].note) say(f[4].note, before); else if ($('msg').querySelector('button')) say(''); if (f[4].set) Object.assign(v, f[4].set(e.target.value)); fixOpts(v); }
    else if ($('msg').querySelector('button')) say('');                 // undo would lose newer edits
  } else if (d.k) v.rows[+d.r][d.k] = e.target.value;
  isSel ? form() : show();
});
let undo = null;
const say = (s, act) => { $('msg').textContent = s; if (act) { const b = document.createElement('button'); b.type = 'button'; b.textContent = 'Undo'; b.style.marginLeft = '10px'; b.onclick = () => { S.v[act.t] = act.v; undo = null; say(''); form(); }; $('msg').append(b); } };
$('form').addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b) return; const T = byId(S.tool), v = S.v[S.tool], d = b.dataset, old = { t: S.tool, v: clone(v) };
  if ('add' in d) { const p = $('eqpick').value; if (!p) { say('Pick a type from the list first.'); return $('eqpick').focus(); } const m = p.startsWith('my:') && lib.find(x => x.id === p.slice(3)); v.rows.push(m ? Equip.make(S.tool, 'my', clone(m)) : Equip.make(S.tool, p)); lastPick = p; form(); $('i-r' + (v.rows.length - 1) + 'name').select(); say(''); }
  else if ('mine' in d) openMine(S.tool);
  else if ('liq' in d) openMine('liquid');
  else if (d.del) { const [r] = v.rows.splice(+d.del, 1); form(); say(`Removed ${r.name || 'row'}.`, old); }
  else if ('reset' in d) { S.v[S.tool] = defaults(T); form(); say(`${T.name} is back to the example.`, old); }
  else if (d.pull) {
    const [, src, fn] = T.pulls[+d.pull];
    if (src === '*') {
      const got = MOTOR_SRC.flatMap(([id, f]) => { const r = compute(id); return r.raw ? (f(r.raw) || []).map(x => ({ ...x, use: Math.round(x.use), src: id })) : []; });
      // A re-pull updates what it added before; the matching example rows give way too.
      v.rows = v.rows.filter(r => !r.src && !(JSON.stringify(T.rows.def).includes(JSON.stringify(r)) && /^(Ammonia|Air) compressors$/.test(r.name))).concat(got); form(); say(`Brought in ${got.length} motor groups from the pump, compressed air, ammonia compressor and glycol tools.`, old);
    } else { const r = compute(src), n = r.raw && fn(r.raw, v); if (!n) return say(r.raw ? src === 'valve' ? 'Choose “New system, work it out” on Control valve first.' : src === 'pipe' ? 'Pipe is not sized for a liquid. Check that tool first.' : `${byId(src).name} has no load of that kind.` : `${byId(src).name} has no result yet. Check that tool first.`); Object.assign(v, n); fixOpts(v); form(); say(`Filled in from ${byId(src).name}.`, old); }
  }
});

// ---------- abbreviations ----------
const findTerms = () => { const q = $('gq').value.trim().toLowerCase(), a = [...GLOSSARY].sort((x, y) => (y.term.toLowerCase() === q) - (x.term.toLowerCase() === q) || x.term.localeCompare(y.term)), hit = a.filter(g => g.term.toLowerCase().includes(q)), more = q.length > 2 ? a.filter(g => !hit.includes(g) && g.text.toLowerCase().includes(q)) : []; $('gall').innerHTML = terms([...hit, ...more]) || '<dd style="grid-column:1/-1">No match. Try a shorter word.</dd>'; };
$('gq').oninput = findTerms; $('abbr').onclick = () => { $('gq').value = ''; findTerms(); $('gdlg').showModal(); }; $('gclose').onclick = () => $('gdlg').close();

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
  if (hasRows(T, v)) v.rows.forEach((r, i) => L.push(`  ${r.name} (${Equip.item(S.tool, r).label}) | ` + rowIn(T, r, v).filter(([k, , , q]) => !q.blank || String(r[k]).trim()).map(([k, l, , q]) => `${l}: ${Array.isArray(q) ? q.find(o => o[0] === String(r[k]))?.[1] : r[k]}`).join(' | ') + ' | Adds ' + T.rows.out(T.rows.from(out.raw)[i])));
  fields(T).filter(f => vis(f, v)).forEach(f => L.push(`  ${lab(f, v)}: ${f[4].opts ? opts(f, v).find(o => o[0] === String(v[f[0]]))?.[1] : v[f[0]] + ' ' + unit(f, v)}`));
  L.push('', 'RESULT', '  ' + out.big, '  ' + out.sub, ...out.figs.map(f => `  ${f[0]}: ${lab(f, v)} ${f[2]}`));
  out.tables.forEach(q => L.push('', q.cap.toUpperCase(), q.head.join('\t'), ...q.rows.map((r, i) => r.join('\t') + (i === q.pick ? '\t<' : ''))));
  L.push('', 'CHECKS', ...out.checks.map(c => '  ' + { ok: 'Good', wa: 'Note', no: 'Problem' }[c[0]] + ': ' + c[1]), '', 'BASIS', ...T.basis.map(b => '  ' + b), '', 'ABBREVIATIONS', ...legend.map(g => `  ${g.term}: ${g.text}`), '', 'Preliminary sizing. Confirm with manufacturer ratings and adopted codes.');
  return L.filter(x => x !== '' || true).filter(x => x !== false && x != null).join('\n');
}
$('copy').onclick = async () => { if (!out.big) return say('Fix the inputs first, then copy.'); try { await navigator.clipboard.writeText(sheet()); say('Calc sheet copied. Paste it into Word, Excel or email.'); } catch { say('Your browser blocked copying.'); } };

// ---------- my equipment: one list per person, used by every project ----------
// Items: {id, tool, name, unit, use, sizes:[[label, load]], at, del}. A row keeps its own copy, so old projects never lose it.
function picker(tool) {
  const g = {}; Equip.CAT[tool].forEach(([id, l, grp]) => (g[grp] ??= []).push([id, l]));
  const mine = lib.filter(x => x.tool === tool && !x.del).map(x => ['my:' + x.id, x.name]);
  const o = a => a.map(([k, l]) => `<option value="${esc(k)}"${k === lastPick ? ' selected' : ''}>${esc(l)}</option>`).join('');
  return `<select id="eqpick"><option value="">Choose a type</option>${mine.length ? `<optgroup label="My equipment">${o(mine)}</optgroup>` : ''}${Object.entries(g).map(([k, a]) => `<optgroup label="${k}">${o(a)}</optgroup>`).join('')}</select>`;
}
const LKEY = 'plant-sizing-equipment'; let editId = '', mode = 'boiler';
const LP = [['sg', 'Specific gravity', .3, 3], ['cp', 'Specific heat', .1, 2], ['mu', 'Viscosity', .05, 50000], ['pv', 'Vapor pressure', 0, 500]];
function loadLib() { try { const a = JSON.parse(localStorage.getItem(LKEY)); if (Array.isArray(a)) lib = a.filter(okItem); } catch {} liquids(); }
const okItem = x => x && x.id && (x.tool === 'liquid' ? [x.sg, x.cp, x.mu, x.pv].every(isFinite) : Array.isArray(x.sizes) && Equip.UNITS[x.tool]);
const liquids = () => Eng.setLiquids(lib.filter(x => x.tool === 'liquid'), k => JSON.stringify(S.v).includes(k));
const merge = more => { const m = new Map(lib.map(x => [x.id, x])); more.forEach(x => { if (okItem(x) && !(m.get(x.id)?.at >= x.at)) m.set(x.id, clone(x)); }); lib = [...m.values()]; liquids(); try { localStorage.setItem(LKEY, JSON.stringify(lib)); } catch {} };
let syncing = Promise.resolve(true);
const sync = () => syncing = syncing.then(async () => {                // read, merge newest of each item, write back if changed
  const c = await limit(db()); if (!c) return false;
  const ref = c.d.doc(c.path + '/equipment'), s = await limit(ref.get()); if (s.metadata?.fromCache) return false;
  const was = s.exists ? s.data().items : '[]', before = JSON.stringify(lib); merge(JSON.parse(was));
  if (JSON.stringify(lib) !== before && !$('form').contains(document.activeElement)) form();
  if (lib.length && JSON.stringify(lib) !== was) await limit(ref.set({ items: JSON.stringify(lib) }));
  return true;
}).catch(() => false);
const noteSync = async () => { $('mnote').textContent = 'Saving…'; $('mnote').textContent = await sync() ? 'Saved to your account.' : 'Saved in this browser only. Sign in to Claude to keep it on every device.'; };
function drawMine() {
  $('mt').textContent = mode === 'liquid' ? 'My liquids' : 'My equipment: ' + byId(mode).name; const a = lib.filter(x => x.tool === mode && !x.del);
  $('mlist').innerHTML = a.map(x => `<div class="pj"><span>${esc(x.name)}<small>${esc(x.tool === 'liquid' ? `Specific gravity ${x.sg}, specific heat ${x.cp}, ${x.mu} cP` : x.sizes.map(s => `${s[0]}: ${nf(s[1])} ${Equip.SHORT[x.unit]}`).join('; '))}</small></span><button data-ed="${esc(x.id)}">Edit</button><button data-rm="${esc(x.id)}">Delete</button></div>`).join('');
}
function clearMine() { editId = ''; $('mform').reset(); const lq = mode === 'liquid'; $('meq').hidden = lq; $('mliq').hidden = !lq; $('mnl').textContent = lq ? 'Liquid name' : 'Equipment name'; if (!lq) $('munit').innerHTML = Equip.UNITS[mode].map(([k, l]) => `<option value="${k}">${l}</option>`).join(''); $('merr').textContent = ''; $('msave').textContent = lq ? 'Save liquid' : 'Save equipment'; }
function openMine(m) { mode = m; clearMine(); drawMine(); $('mnote').textContent = ''; $('mdlg').showModal(); $('mname').focus(); }
$('mclear').onclick = clearMine; $('mclose').onclick = () => $('mdlg').close();
$('mlist').onclick = e => {
  const b = e.target.closest('button'); if (!b) return; const x = lib.find(q => q.id === (b.dataset.ed || b.dataset.rm)); if (!x) return;
  if (b.dataset.ed) { clearMine(); editId = x.id; $('mname').value = x.name; if (mode === 'liquid') LP.forEach(([k]) => $('ml-' + k).value = x[k]); else { $('munit').value = x.unit; $('msizes').value = x.sizes.map(s => `${s[0]} = ${s[1]}`).join('\n'); $('muse').value = x.use; } $('msave').textContent = 'Save changes'; $('mname').focus(); }
  else if (!b.dataset.sure) { b.dataset.sure = 1; b.textContent = 'Really delete?'; }
  else { merge([{ ...x, del: 1, at: Date.now() }]); if (editId === x.id) clearMine(); drawMine(); form(); noteSync(); }
};
$('mform').onsubmit = e => {
  e.preventDefault(); const name = $('mname').value.trim(), use = num($('muse').value), unit = $('munit').value, sizes = [], err = s => { $('merr').textContent = s; };
  if (!name) return err('Enter a name.');
  const base = { id: editId || 'e' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6), tool: mode, name, at: Date.now() };
  if (mode === 'liquid') {
    const x = { ...base }; for (const [k, l, lo, hi] of LP) { x[k] = num($('ml-' + k).value); if (!(x[k] >= lo && x[k] <= hi)) return err(`${l}: enter a number from ${nf(lo)} to ${nf(hi)}.`); }
    merge([x]); clearMine(); drawMine(); form(); return noteSync();
  }
  for (const l of $('msizes').value.split('\n').map(s => s.trim()).filter(Boolean)) {
    const i = l.lastIndexOf('='), n = num(l.slice(i + 1)); if (!(n > 0 && n < 1e7)) return err(`“${l}” needs a load above zero, such as: Small = 350`);
    sizes.push([(i < 0 ? '' : l.slice(0, i).trim()) || `${nf(n)} ${Equip.SHORT[unit]}`, n]);
  }
  if (!sizes.length) return err('Add at least one size.'); if (!(use >= 0 && use <= 200)) return err('Usual use must be from 0 to 200%.');
  const x = { ...base, unit, use, sizes };
  merge([x]);
  // An edit also updates rows already using this item in the open project.
  if (editId) S.v[S.tool].rows.forEach(r => { if (r.eq === 'my' && r.def.id === x.id) { if (r.name === r.def.name) r.name = name; const old = r.def.sizes[+r.sz]?.[0], k = sizes.findIndex(s => s[0] === old); r.sz = String(k < 0 ? Math.min(+r.sz, sizes.length - 1) : k); r.def = clone(x); } });
  lastPick = 'my:' + x.id; clearMine(); drawMine(); form(); noteSync();
};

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
    await limit(c.d.doc(c.path + '/' + id).set({ name, at: Date.now(), state: JSON.stringify({ v: S.v, tool: S.tool, liq: lib.filter(x => x.tool === 'liquid' && JSON.stringify(S.v).includes('my-' + x.id)) }) }));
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
      o.onclick = () => { const st = JSON.parse(p.state); merge(st.liq || []); S = fill({ ...st, name: p.name, saved: p.name, id: p.id }); $('pname').value = S.name; $('dlg').close(); liquids(); form(); say(`Opened “${p.name}”.`); };
      x.onclick = async () => { if (x.dataset.sure) { x.disabled = true; try { await limit(c.d.doc(c.path + '/' + p.id).delete()); r.remove(); if (S.id === p.id) { S.id = S.saved = ''; store(); } } catch { x.disabled = false; x.textContent = 'Try again'; } } else { x.dataset.sure = 1; x.textContent = 'Really delete?'; } };
      $('list').append(r); });
  } catch { $('list').textContent = 'Could not load your projects. Close this and try again.'; }
};
$('close').onclick = () => $('dlg').close();

// ---------- start ----------
function start(d) { let s = d && d.v ? d : null; if (!s) try { s = JSON.parse(localStorage.getItem(KEY)); } catch {} Eng.setLiquids(lib.filter(x => x.tool === 'liquid'), () => true); S = fill(s || {}); liquids(); const h = location.hash.slice(1); if (byId(h)) S.tool = h; $('pname').value = S.name; form(); }
loadLib(); start(); sync();
window.claude?.hot?.ready?.(d => { if (d?.v) start(d); });
}
