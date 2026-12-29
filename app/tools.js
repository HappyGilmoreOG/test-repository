// Each tool: inputs, how results are shown, its drawing, and its calculation basis.
const FR = { .5: '½', .75: '¾', .25: '¼' };
const sz = n => { const i = Math.floor(n), f = FR[+(n - i).toFixed(2)]; return f ? (i || '') + f : String(n); };
const nf = (x, d) => x == null || !isFinite(x) ? '–' : x.toLocaleString('en-US', d != null ? { minimumFractionDigits: d, maximumFractionDigits: d } : { maximumFractionDigits: Math.abs(x) >= 100 ? 0 : Math.abs(x) >= 10 ? 1 : 2 });
const esc = s => String(s).replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
const gauge = p => p >= 14.696 ? nf(p - 14.696) + ' psig' : nf((14.696 - p) * 2.036) + ' in Hg vac';

// ---------- drawing ----------
const t = (x, y, s, a = 'middle', c = '') => `<text x="${x}" y="${y}" text-anchor="${a}" class="${c}">${esc(s)}</text>`;
const lab = (x, y, l, v, a) => t(x, y, l, a) + t(x, y + 19, v, a, 'v');
const ln = (d, w = 4, c = '#fff', x = '') => `<path d="${d}" fill="none" stroke="${c}" stroke-width="${w}" stroke-linejoin="round" ${x}/>`;
const box = (x, y, w, h, r = 6, f = '#ffffff22') => `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="${f}" stroke="#fff" stroke-width="3"/>`;
const HOT = '#ff7a29', SKY = '#8fc7ff';
const pumpSym = (x, y, r, f = HOT) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${f}" stroke="#fff" stroke-width="3"/><path d="M${x - r * .5} ${y - r * .6}L${x + r * .75} ${y}L${x - r * .5} ${y + r * .6}Z" fill="#fff"/>`;
function drawPipe(W, r) {                                              // side view with wall, flow arrows and end view
  const x0 = 6, x1 = W - 80, y = 130, h = 46, n = Math.max(3, Math.floor((x1 - x0) / 110));
  let s = `<rect x="${x0}" y="${y - h}" width="${x1 - x0}" height="${2 * h}" fill="${SKY}" opacity=".35"/>` + ln(`M${x0} ${y - h}H${x1}M${x0} ${y + h}H${x1}`, 9);
  for (let i = 0; i < n; i++) { const x = x0 + (i + .5) * (x1 - x0) / n; s += ln(`M${x - 26} ${y}H${x + 20}M${x + 9} ${y - 10}L${x + 22} ${y}L${x + 9} ${y + 10}`, 4); }
  s += `<ellipse cx="${x1}" cy="${y}" rx="19" ry="${h}" fill="${HOT}" stroke="#fff" stroke-width="9"/>`;
  return s + lab(x0, 34, r.l[0], r.l[1], 'start') + lab(W - 6, 34, r.r[0], r.r[1], 'end') + lab(x0, 218, r.b[0], r.b[1], 'start') + lab(W - 6, 218, r.c[0], r.c[1], 'end');
}
const lineTable = (r, unit, vu = 'ft/s') => ({ cap: 'All sizes', head: ['Size, in', 'Inside, in', 'Velocity, ' + vu, unit + '/100 ft', 'Total, ' + unit], rows: r.rows.map(x => [sz(x.n), nf(x.id, 3), nf(x.v, 1), x.drop > 99 ? '> 99' : nf(x.drop, 2), x.show > 99 ? '> 99' : nf(x.show, 2)]), pick: r.rows.indexOf(r.best) });
const near = r => { const i = r.rows.indexOf(r.best); return r.rows.slice(Math.max(0, i - 4), i + 5); };

// ---------- shared inputs ----------
const FL = Eng.LIQUIDS, isC = v => v.fluid === 'custom';
const custom = sh => [['sg', 'Specific gravity', '', 1.03, { min: .3, max: 3, show: sh }], ['mu', 'Viscosity', 'cP', 10, { min: .05, max: 20000, show: sh }], ['pv', 'Vapor pressure', 'psia', .5, { min: 0, max: 500, show: sh }]];
// Extra inputs for liquid sugar and slurry; on(v, id) says whether that liquid is chosen
const extra = (on, mu = true) => [['brix', 'Sugar content', '°Brix', 67.5, { min: 1, max: 78, show: v => on(v, 'sugar') }], ['sol', 'Slurry solids', '% by weight', 20, { min: 0, max: 80, show: v => on(v, 'slurry') }], ['ssg', 'Specific gravity of dry solids', '', 1.5, { min: .5, max: 8, show: v => on(v, 'slurry') }],
  ...(mu ? [['smu', 'Slurry viscosity', 'cP', 50, { min: .3, max: 50000, show: v => on(v, 'slurry'), hint: 'At working temperature and flow, from a test or the supplier' }]] : [])];
const FREEZES = ['water', 'raw', 'skim', 'two', 'milk', 'cream', 'mix', 'slurry'];
const mats = k => k.map(x => [x, Eng.PIPES[x][0]]);
const fluidCheck = (p, id) => p.ok === false ? [['wa', 'The temperature is outside the property table for this liquid, so its properties are extrapolated.']] : ['cream', 'mix', 'slurry'].includes(id) ? [['wa', 'This liquid usually thins as it moves, so its viscosity is approximate. Use a tested value for final sizing.']] : [];

const calc = v => v.mode !== 'known';                                  // pump: head worked out, or entered

const TOOLS = [
{ id: 'pipe', name: 'Pipe', title: 'Pipe size for liquid, steam or air',
  groups: [['Service', [
    ['svc', 'What flows', '', 'liquid', { opts: [['liquid', 'Liquid'], ['steam', 'Saturated steam'], ['air', 'Compressed air']], set: x => ({ liquid: { vmax: 7, dmax: 3 }, steam: { vmax: 100, dmax: 1, mat: 's40' }, air: { vmax: 25, dmax: .3, mat: 's40' } })[x] }],
    ['fluid', 'Liquid', '', 'water', { opts: FL, show: v => v.svc === 'liquid' }], ...custom(v => v.svc === 'liquid' && isC(v)).slice(0, 2), ...extra((v, id) => v.svc === 'liquid' && v.fluid === id),
    ['gpm', 'Flow', 'gpm', 180, { min: .1, max: 50000, show: v => v.svc === 'liquid' }],
    ['lbh', 'Steam flow', 'lb/h', 8000, { min: 1, max: 1e6, show: v => v.svc === 'steam' }],
    ['scfm', 'Air flow', 'scfm', 900, { min: .5, max: 1e5, show: v => v.svc === 'air' }],
    ['temp', 'Temperature', '°F', 60, { min: -20, max: 300, show: v => v.svc !== 'steam' }],
    ['psig', 'Line pressure', 'psig', 100, { min: 0, max: 300, show: v => v.svc !== 'liquid' }]]],
  ['Pipe', [['mat', 'Material', '', 's40', { opts: mats(['s40', 's80', 's10', 'san', 'cul']) }], ['len', 'Straight length', 'ft', 350, { min: 0, max: 20000 }],
    ...Eng.FIT.map(([k, l], i) => [k, l, '', [10, 2, 2, 1, 0][i], { min: 0, max: 500 }])]],
  ['Limits', [['vmax', 'Highest velocity', 'ft/s', 7, { min: .5, max: 300, hint: 'Sanitary lines cleaned in place need at least 5 ft/s' }], ['dmax', 'Highest pressure loss', 'psi/100 ft', 3, { min: .01, max: 100 }]]]],
  pulls: [['Use boiler steam flow', 'boiler', r => ({ svc: 'steam', lbh: Math.round(r.gross), psig: r.v.psig, vmax: 100, dmax: 1, mat: 's40' })], ['Use compressed air flow', 'air', r => ({ svc: 'air', scfm: Math.round(r.demand), psig: r.v.psig, temp: 100, vmax: 25, dmax: .3, mat: 's40' })]],
  run(v) {
    const r = Eng.pipe(v), b = r.best, last = r.rows[r.rows.length - 1]; r.rows.forEach(x => x.show = x.tot);
    const ch = v.svc === 'liquid' ? fluidCheck(r.pr, v.fluid) : [];
    if (!b) ch.push(['no', `Even ${sz(last.n)} in is over the limits. Use parallel lines, another material or looser limits.`]);
    else {
      ch.push(['ok', `${sz(b.n)} in is the smallest size within both limits.`]);
      if (v.mat === 'san') ch.push(b.v >= 5 ? ['ok', 'Velocity is at least 5 ft/s, the usual minimum for cleaning in place.'] : ['wa', `Velocity is ${nf(b.v)} ft/s. Cleaning in place usually needs 5 ft/s, so the CIP supply must run faster than this flow.`]);
      if (v.svc === 'liquid' && v.fluid === 'slurry' && b.v < 5) ch.push(['wa', `Solids can settle at ${nf(b.v)} ft/s. Slurries usually need about 5 ft/s or more; check a smaller line or a higher loss limit.`]);
      if (b.Re < 4000) ch.push(['wa', `Flow is ${b.Re < 2300 ? 'laminar' : 'transitional'} (Reynolds ${nf(b.Re)}), so loss is sensitive to viscosity.`]);
      if (v.svc !== 'liquid' && b.tot > .1 * r.p1) ch.push(['no', 'Total loss is over 10% of line pressure. The constant-density method no longer holds; split the run or go larger.']);
    }
    return { big: b ? sz(b.n) + ' in pipe' : 'No size fits', sub: b ? `${nf(b.v)} ft/s with ${nf(b.tot)} psi lost over the whole run, fittings included.` : '', checks: ch, tables: [lineTable(r, 'psi')], raw: { ...r, v },
      figs: b ? [['Inside diameter', nf(b.id, 3), 'in'], ['Loss per 100 ft', nf(b.drop), 'psi'], ['Length with fittings', nf(b.L), 'ft'], ['Mass flow', nf(r.lbh), 'lb/h'], ['Density', nf(r.rho), 'lb/ft³']] : [],
      draw: W => drawPipe(W, { l: ['Flow', v.svc === 'liquid' ? nf(v.gpm) + ' gpm' : v.svc === 'steam' ? nf(v.lbh) + ' lb/h' : nf(v.scfm) + ' scfm'], r: ['Size', b ? sz(b.n) + ' in' : '–'], b: ['Velocity', b ? nf(b.v) + ' ft/s' : '–'], c: ['Total loss', b ? nf(b.tot) + ' psi' : '–'] }) };
  },
  basis: ['Darcy-Weisbach loss with the Churchill friction factor, which covers laminar to turbulent flow.', 'Fittings use equivalent length: elbow 16, branch tee 60, butterfly 45, check 100 and globe 340 pipe diameters.', 'Steam and air use density at line pressure. Elevation change is not included.', 'scfm means 14.5 psia, 68 °F, dry.'] },

{ id: 'pump', name: 'Pump', title: 'Pump duty and motor',
  rows: { after: 1, show: calc, h: 'Pressure drop through equipment', out: r => `${nf(r.psi)} psi, or ${nf(r.ft)} ft of head`, from: raw => raw.items,
    help: 'Add everything the liquid is pushed through. Find each drop in one of three ways: the maker’s data sheet (rated flow and drop), a valve’s Cv, or pressure gauges before and after it while running. The app adjusts each one to your flow.',
    def: [{ ...Equip.make('pump', 'phe'), name: 'Plate cooler' }, { ...Equip.make('pump', 'fil'), name: 'Line filter', dp: 4 }, { ...Equip.make('pump', 'met'), name: 'Flow meter', dp: 1 }] },
  groups: [['Duty', [['mode', 'Feet of head', '', 'calc', { opts: [['calc', 'Work it out for me'], ['known', 'I will enter it']] }], ['head', 'Feet of head needed', 'ft', 100, { min: .1, max: 10000, show: v => !calc(v), hint: 'Total dynamic head (TDH)' }],
    ['fluid', 'Liquid', '', 'raw', { opts: FL }], ...custom(isC), ...extra((v, id) => v.fluid === id), ['gpm', 'Flow', 'gpm', 150, { min: .5, max: 30000 }], ['temp', 'Temperature', '°F', 40, { min: -20, max: 210 }],
    ['zs', 'Suction liquid level above pump', 'ft', 4, { show: calc, min: -30, max: 200, hint: 'Negative if the pump lifts' }], ['zd', 'Discharge level above pump', 'ft', 28, { show: calc, min: -100, max: 1000 }],
    ['ps', 'Suction vessel pressure', 'psig', 0, { show: calc, min: -14.6, max: 500 }], ['pd', 'Discharge vessel pressure', 'psig', 0, { show: calc, min: -14.6, max: 1000 }], ['eq', 'Any other pressure drop', 'psi', 0, { show: calc, min: 0, max: 500, hint: 'Only what is not in the equipment list' }]]],
  ['Piping', [['mat', 'Material', '', 'san', { show: calc, opts: mats(['san', 's10', 's40', 's80', 'cul']), set: () => ({ sSize: '4', dSize: '3' }) }],
    ['sSize', 'Suction size', '', '4', { show: calc, opts: v => Eng.PIPES[v.mat][2].map(x => [String(x[0]), sz(x[0]) + ' in']) }], ['sLen', 'Suction length', 'ft', 15, { show: calc, min: 0, max: 5000 }], ['sEl', 'Suction elbows', '', 3, { show: calc, min: 0, max: 200 }], ['sVal', 'Suction valves', '', 1, { show: calc, min: 0, max: 100 }],
    ['dSize', 'Discharge size', '', '3', { show: calc, opts: v => Eng.PIPES[v.mat][2].map(x => [String(x[0]), sz(x[0]) + ' in']) }], ['dLen', 'Discharge length', 'ft', 220, { show: calc, min: 0, max: 50000 }], ['dEl', 'Discharge elbows', '', 12, { show: calc, min: 0, max: 500 }], ['dVal', 'Discharge valves', '', 3, { show: calc, min: 0, max: 100 }]]],
  ['Pump', [['eff', 'Pump efficiency', '%', 60, { min: 5, max: 95 }], ['margin', 'Head margin', '%', 10, { show: calc, min: 0, max: 100 }], ['npshr', 'NPSH the pump requires', 'ft', 8, { show: calc, min: 0, max: 100, hint: 'From the pump curve' }], ['elev', 'Site elevation', 'ft', 600, { show: calc, min: -500, max: 12000 }]]]],
  run(v) {
    if (!calc(v)) {
      const r = Eng.pumpPower(v), ch = fluidCheck(r.f, v.fluid);
      if (r.f.mu > 20) ch.push(['wa', 'Viscosity is above 20 cP. Water curves need a viscosity correction, or use a positive displacement pump.']);
      ch.push(['wa', 'Suction conditions are not checked here. Compare NPSH available with what the pump requires, or choose “Work it out for me”.']);
      return { big: r.motor ? sz(r.motor) + ' hp motor' : 'Over 3,000 hp', sub: `For ${nf(v.gpm)} gpm at ${nf(v.head)} ft of head (${nf(r.psi)} psi).`, checks: ch, raw: { ...r, v, items: [] }, tables: [],
        figs: [['Feet of head', nf(v.head), 'ft'], ['Same as pressure', nf(r.psi), 'psi'], ['Power at the shaft', nf(r.bhp), 'hp'], ['Power into the liquid', nf(r.whp), 'hp'], ['Specific gravity', nf(r.f.rho / 62.37, 3), '']],
        draw: W => { const c = W / 2, y = 150; return ln(`M6 ${y}H${c - 40}M${c + 40} ${y}H${W - 6}M${W - 18} ${y - 9}L${W - 6} ${y}L${W - 18} ${y + 9}`, 6) + pumpSym(c, y, 42) + lab(6, 100, 'Flow', nf(v.gpm) + ' gpm', 'start') + lab(W - 6, 100, 'Pressure added', nf(r.psi) + ' psi', 'end') + lab(c, 60, 'Feet of head', nf(v.head) + ' ft') + lab(c, 222, 'Power at the shaft', nf(r.bhp) + ' hp'); } };
    }
    const drop = v.rows.reduce((s, x) => s + x.psi, 0), r = Eng.pump({ ...v, eq: v.eq + drop }), k = 144 / r.f.rho, items = v.rows.map(x => ({ ...x, ft: x.psi * k })), m = r.npsha - v.npshr, ch = fluidCheck(r.f, v.fluid);
    if (r.tdh <= 0) return { err: 'Gravity and vessel pressure already move this flow. No pump head is needed.' };
    ch.push(m >= 3 ? ['ok', `Available NPSH beats the requirement by ${nf(m)} ft.`] : m >= 0 ? ['wa', `Available NPSH beats the requirement by only ${nf(m)} ft. Aim for 3 ft or more.`] : ['no', `The pump will cavitate: NPSH is short by ${nf(-m)} ft. Raise the level, enlarge the suction line or choose a lower-NPSH pump.`]);
    ch.push(r.s.v <= 6 ? ['ok', `Suction velocity is ${nf(r.s.v)} ft/s.`] : ['wa', `Suction velocity is ${nf(r.s.v)} ft/s. Keep it under about 6 ft/s.`]);
    ch.push(r.d.v <= 10 ? ['ok', `Discharge velocity is ${nf(r.d.v)} ft/s.`] : ['wa', `Discharge velocity is ${nf(r.d.v)} ft/s, which is high. Check a larger line.`]);
    if (r.f.mu > 20) ch.push(['wa', 'Viscosity is above 20 cP. Water curves need a viscosity correction, or use a positive displacement pump.']);
    if (r.f.mu > 20 && v.rows.some(x => x.rated)) ch.push(['wa', 'Data-sheet drops are usually for water. Ask the maker for the drop on this thicker liquid.']);
    return { big: `${nf(r.tdh, 0)} ft of head`, sub: `Ask your supplier for a pump that makes ${nf(v.gpm)} gpm at ${nf(r.tdh, 0)} ft of head (${nf(r.psi)} psi). It needs ${r.motor ? `a ${sz(r.motor)} hp motor` : 'more than 3,000 hp'}.`, checks: ch, raw: { ...r, v, items }, curve: r.curve.concat([]), point: [v.gpm, r.tdh],
      figs: [['Motor', r.motor ? sz(r.motor) : '–', 'hp'], ['Power at the shaft', nf(r.bhp), 'hp'], ['Pipe friction', nf(r.s.h + r.d.h), 'ft'], ['Equipment drop', nf(r.eq), 'ft'], ['Suction head available (NPSH)', nf(r.npsha), 'ft']],
      tables: [{ cap: 'How the feet of head add up', head: ['What the pump must overcome', 'Feet of head', 'psi'], rows: [['Lifting the liquid', v.zd - v.zs], ...(v.pd !== v.ps ? [['Vessel pressure difference', (v.pd - v.ps) * k]] : []), ['Suction pipe friction', r.s.h], ['Discharge pipe friction', r.d.h], ...items.map(x => [x.name, x.ft]), ...(v.eq ? [['Other pressure drop', v.eq * k]] : []), [`Safety margin, ${nf(v.margin)}%`, r.tdh - r.h], ['Total feet of head', r.tdh]].map(([a, b]) => [a, nf(b, 1), nf(b * r.f.rho / 144, 1)]), pick: 5 + (v.pd !== v.ps) + items.length + !!v.eq - 1 }],
      draw: W => { const xp = W * .4, xr = W - 96, y = 190, up = v.zs < 0, ty = up ? 178 : 96; return box(8, ty, 84, up ? 56 : 104) + `<rect x="11" y="${ty + 26}" width="78" height="${(up ? 56 : 104) - 29}" fill="${SKY}" opacity=".6"/>` + ln(`M92 ${y}H${xp - 24}`) + ln(`M${xp + 24} ${y}H${xr + 40}V88`) + box(xr, 26, 84, 62) + `<rect x="${xr + 3}" y="48" width="78" height="37" fill="${SKY}" opacity=".6"/>` + pumpSym(xp, y, 26) + lab(8, up ? 140 : 62, 'Suction level', nf(v.zs) + ' ft', 'start') + lab(xp, 118, 'Feet of head', nf(r.tdh) + ' ft') + lab(xp, 234, 'Brake power', nf(r.bhp) + ' hp') + lab(xr - 10, 44, 'Discharge level', nf(v.zd) + ' ft', 'end') + lab(W - 6, 222, 'Discharge line', nf(r.d.v) + ' ft/s', 'end'); } };
  },
  basis: ['If you enter feet of head yourself, it is used as is: shaft hp = gpm × feet × specific gravity ÷ (3,960 × efficiency). No margin is added.', 'Feet of head is how high the pump could push the liquid. It is lift + vessel pressure difference + pipe friction + equipment drop + margin, and is also called total dynamic head (TDH).', 'To change pressure to feet: psi × 2.31 ÷ specific gravity. The tool does this for you.', 'Equipment drop at your flow = rated drop × (your flow ÷ rated flow)². From a Cv: specific gravity × (flow ÷ Cv)². From gauges: before − after, corrected for gauge height.', 'For filters, use the drop at which you change or clean them. For equal units side by side, enter one row with the rated flow of all of them together.', 'NPSH available is absolute pressure at the site elevation, less vapor pressure and suction loss, plus suction level.', 'Motor is the next standard size above 115% of brake power.', 'Vapor pressure of milk, sugar, slurry and glycol is taken as that of water.', 'Milk, cream and mix use typical property tables. Liquid sugar uses sucrose correlations by °Brix. Slurry density and heat come from the solids you enter.'] },

{ id: 'hx', name: 'Heat exchanger', title: 'Heat exchanger duty and area',
  groups: [['Hot side', [['hf', 'Hot fluid', '', 'raw', { opts: () => [...FL, ['steam', 'Condensing steam', 'Utility']] }], ['hg', 'Hot flow', 'gpm', 100, { min: .1, max: 50000, show: v => v.hf !== 'steam' && sol(v) !== 'hg' }], ['h1', 'Hot inlet', '°F', 90, { min: -20, max: 300, show: v => v.hf !== 'steam' }], ['h2', 'Hot outlet', '°F', 38, { min: -20, max: 300, show: v => v.hf !== 'steam' && sol(v) !== 'h2' }], ['hp', 'Steam pressure at exchanger', 'psig', 15, { min: 0, max: 300, show: v => v.hf === 'steam' }]]],
  ['Cold side', [['cf', 'Cold fluid', '', 'pg30', { opts: () => [...FL, ['nh3', 'Evaporating ammonia', 'Utility']] }], ['cg', 'Cold flow', 'gpm', 250, { min: .1, max: 50000, show: v => v.cf !== 'nh3' && sol(v) !== 'cg' }], ['c1', 'Cold inlet', '°F', 28, { min: -20, max: 290, show: v => v.cf !== 'nh3' }], ['c2', 'Cold outlet', '°F', 50, { min: -20, max: 290, show: v => v.cf !== 'nh3' && sol(v) !== 'c2' }], ['ct', 'Ammonia temperature', '°F', 26, { min: -55, max: 100, show: v => v.cf === 'nh3' }]]],
  ['Exchanger', [['solve', 'Find', '', 'c2', { opts: [['c2', 'Cold outlet temperature'], ['cg', 'Cold flow'], ['h2', 'Hot outlet temperature'], ['hg', 'Hot flow']], show: v => v.hf !== 'steam' && v.cf !== 'nh3' }],
    ['type', 'Type', '', 'phe', { opts: [['phe', 'Plate and frame'], ['tub', 'Double or triple tube, counterflow'], ['st', 'Shell and tube, one shell pass']], set: x => ({ U: { phe: 550, tub: 250, st: 180 }[x] }) }],
    ['U', 'Overall U, fouled', 'Btu/h·ft²·°F', 550, { min: 1, max: 3000, hint: 'Typical: plate 400–900, tubular 150–400, shell and tube 100–300' }], ['over', 'Extra area', '%', 10, { min: 0, max: 200 }], ['plate', 'Area per plate', 'ft²', 5, { min: .1, max: 50, show: v => v.type === 'phe' }],
    ...extra((v, id) => v.hf === id || v.cf === id),
    ['sg', 'Other liquid: specific gravity', '', 1.03, { min: .3, max: 3, show: v => v.hf === 'custom' || v.cf === 'custom' }], ['cp', 'Other liquid: specific heat', 'Btu/lb·°F', .9, { min: .1, max: 2, show: v => v.hf === 'custom' || v.cf === 'custom' }]]]],
  run(v) {
    const r = Eng.hx({ ...v, solve: sol(v), mu: 1 }); if (r.err) return r;
    const ch = [], phe = v.type === 'phe';
    ch.push(r.app >= (phe ? 3 : 8) ? ['ok', `Closest approach is ${nf(r.app)} °F, practical for this type.`] : ['wa', `Closest approach is ${nf(r.app)} °F, which is tight for this type. Area climbs fast here.`]);
    if (r.visc > 20) ch.push(['wa', `One liquid is about ${nf(r.visc)} cP. U drops sharply with thick liquids, so get a U value from the maker before relying on this area.`]);
    if (r.F < .8) ch.push(['wa', `LMTD correction is ${nf(r.F)}. Below 0.80, use more shells or a counterflow unit.`]);
    if (r.am && v.ct < 32 && FREEZES.includes(v.hf)) ch.push(['no', 'Ammonia below 32 °F can freeze this liquid. Add back-pressure control and freeze protection, or use glycol.']);
    if (!r.am && r.c1 < 31 && FREEZES.includes(v.hf)) ch.push(['wa', 'Coolant is below 31 °F against a product that can freeze. Check wall temperature at low flow.']);
    if (FREEZES.includes(v.cf) && Math.min(r.c1, r.c2) < 32) ch.push(['no', 'The cold liquid is below its freezing point.']);
    if (r.h2 < 32 && FREEZES.includes(v.hf)) ch.push(['no', 'The hot liquid would leave below its freezing point.']);
    return { big: phe ? nf(r.plates) + ' plates' : nf(r.area) + ' ft²', sub: `${nf(r.Q / 1000)} MBH across ${nf(r.area)} ft²${phe ? ` at ${nf(v.plate)} ft² a plate` : ''}.`, checks: ch, raw: { ...r, v }, tables: [{ cap: 'Heat balance', head: ['Side', 'In, °F', 'Out, °F', 'Flow'], rows: [['Hot', nf(r.h1, 1), nf(r.h2, 1), r.stLb ? nf(r.stLb) + ' lb/h steam' : nf(r.hg) + ' gpm'], ['Cold', nf(r.c1, 1), nf(r.c2, 1), r.nhLb ? nf(r.nhLb) + ' lb/h NH₃' : nf(r.cg) + ' gpm']] }],
      figs: [['Duty', nf(r.Q / 1000), 'MBH'], ['Refrigeration equal', nf(r.tr), 'TR'], ['LMTD', nf(r.lmtd), '°F'], ['Correction F', nf(r.F, 2), ''], ['Transfer units', nf(r.ntu), 'NTU']],
      draw: W => { const T = [r.h1, r.h2, r.c1, r.c2], hi = Math.max(...T), lo = Math.min(...T), a = 74, b = W - 74, Y = q => 212 - (q - lo) / (hi - lo) * 160;
        const cr = (p, q) => { let d = ''; const g = (r.h1 - r.c2) / (r.h2 - r.c1), n = 24; for (let i = 0; i <= n; i++) { const x = i / n, f = Math.abs(g - 1) < .01 || g <= 0 ? x : (g ** -x - 1) / (1 / g - 1); d += (i ? 'L' : 'M') + (a + (b - a) * x) + ' ' + Y(p + (q - p) * f); } return d; };
        const H = cr(r.h1, r.h2), C = cr(r.c2, r.c1);
        return `<path d="${H}${C.replace('M', 'L').split('L').filter(Boolean).reverse().map(q => 'L' + q).join('')}Z" fill="#fff" opacity=".13"/>` + ln(`M${a} 30V228H${b}V30`, 1.5) + ln(H, 6, HOT) + ln(C, 6, SKY) + t(a - 8, Y(r.h1) + 6, nf(r.h1) + '°', 'end', 'v') + t(b + 8, Y(r.h2) + (Y(r.c1) - Y(r.h2) < 20 ? -4 : 6), nf(r.h2) + '°', 'start', 'v') + t(a - 8, Y(r.c2) + (Y(r.c2) - Y(r.h1) < 20 ? 18 : 6), nf(r.c2) + '°', 'end', 'v') + t(b + 8, Y(r.c1) + (Y(r.c1) - Y(r.h2) < 20 ? 16 : 6), nf(r.c1) + '°', 'start', 'v') + t(a + 4, 248, 'Hot side flows right', 'start') + t(b - 4, 20, 'Cold side flows left', 'end'); } };
  },
  basis: ['Heat balance on both liquids, with density and specific heat at mean temperature.', 'Area = duty ÷ (U × F × LMTD), plus your extra area. Counterflow has F = 1; one shell pass uses the standard 1-2 correction.', 'U is an input, not a rating. The manufacturer sets it from plate or tube geometry and allowed pressure loss.', 'Two end plates are added to the plate count. Steam is taken as saturated, giving up latent heat only.'] },

{ id: 'valve', name: 'Control valve', title: 'Control valve Cv and body size',
  groups: [['Service', [['svc', 'What flows', '', 'liquid', { opts: [['liquid', 'Liquid'], ['steam', 'Saturated steam'], ['air', 'Air'], ['nh3l', 'Ammonia liquid, expanding'], ['nh3v', 'Ammonia vapor']], set: x => ({ liquid: { p1: 45, p2: 33, temp: 60 }, steam: { p1: 100, p2: 60 }, air: { p1: 100, p2: 80, temp: 80 }, nh3l: { p1: 165, p2: 35, temp: 85 }, nh3v: { p1: 100, p2: 85, temp: 80, lbh: 4000 } })[x] }],
    ['fluid', 'Liquid', '', 'water', { opts: FL, show: v => v.svc === 'liquid' }], ...custom(v => v.svc === 'liquid' && isC(v)), ...extra((v, id) => v.svc === 'liquid' && v.fluid === id, false),
    ['gpm', 'Design flow', 'gpm', 150, { min: .1, max: 50000, show: v => v.svc === 'liquid' }], ['lbh', 'Design flow', 'lb/h', 5000, { min: 1, max: 1e6, show: v => v.svc === 'steam' || v.svc === 'nh3v' }], ['scfm', 'Design flow', 'scfm', 500, { min: 1, max: 1e5, show: v => v.svc === 'air' }], ['tr', 'Refrigeration load fed', 'TR', 200, { min: .5, max: 20000, show: v => v.svc === 'nh3l' }],
    ['temp', 'Inlet temperature', '°F', 60, { min: -50, max: 300, show: v => v.svc !== 'steam' }], ['p1', 'Inlet pressure', 'psig', 45, { min: -10, max: 330 }], ['p2', 'Outlet pressure at design flow', 'psig', 33, { min: -14, max: 320 }]]],
  ['Valve', [['style', 'Style', '', 'globe', { opts: [...Object.entries(Eng.VALVES).map(([k, x]) => [k, x[0], x[5]]), ['own', 'Enter my own valve data', 'From a data sheet']] }],
    ['osize', 'Valve size', '', '2', { opts: Eng.PIPES.s40[2].map(x => [String(x[0]), sz(x[0]) + ' in']), show: v => v.style === 'own' }], ['ocv', 'Full-open Cv', '', 60, { min: .001, max: 1e5, show: v => v.style === 'own' }], ['ochar', 'Travel curve', '', 'eq', { opts: [['eq', 'Equal percentage'], ['lin', 'Linear']], show: v => v.style === 'own' }],
    ['oFL', 'Pressure recovery, FL', '', .9, { min: .1, max: 1, show: v => v.style === 'own', hint: 'About 0.9 globe, 0.75 ball, 0.65 butterfly' }], ['oxT', 'Gas choking factor, xT', '', .7, { min: .05, max: 1, show: v => v.style === 'own', hint: 'About 0.7 globe, 0.4 V-ball, 0.35 butterfly' }], ['turn', 'Lowest flow to control', '% of design', 25, { min: 1, max: 100 }]]]],
  run(v) {
    const r = Eng.valve(v); if (r.err) return r;
    const b = r.best, ch = [], gas = ['steam', 'air', 'nh3v'].includes(v.svc), mine = v.style === 'own';
    if (!b) ch.push(['no', mine ? `This valve ${r.rows[0].over ? 'is too small: it cannot pass design flow' : `would be ${nf(r.rows[0].t, 0)}% open at design flow, over the 85% guide`}. Choose a higher Cv.` : 'No listed size keeps design flow under 85% travel. Use a larger valve, another style or two in parallel.']);
    else { ch.push(['ok', `${sz(b.n)} in runs at ${nf(b.t, 0)}% travel at design flow.`]); ch.push(b.lo >= 10 ? ['ok', `At ${v.turn}% flow it is at ${nf(b.lo, 0)}% travel, still controllable.`] : ['wa', `At ${v.turn}% flow it is nearly shut (${nf(b.lo, 0)}% travel). Use split range or reduced trim.`]); }
    if (['pinch', 'sdia', 'sbf'].includes(v.style) && v.svc !== 'liquid' && v.svc !== 'air') ch.push([v.svc === 'steam' ? 'wa' : 'no', v.svc === 'steam' ? 'This style seals with rubber or plastic. Check its steam temperature and pressure limits.' : 'This style is not suited to ammonia. Use a valve rated for ammonia refrigeration.']);
    if (v.svc === 'liquid' && v.fluid === 'slurry' && ['needle', 'trim', 'globe', 'globel'].includes(v.style)) ch.push(['wa', 'Solids can plug or wear this style. Consider a pinch, V-port ball or eccentric plug valve.']);
    if (v.style === 'ball') ch.push(['wa', 'A full-port ball gives coarse control. A V-port ball or globe usually controls better.']);
    if (r.choked) ch.push(['wa', gas ? 'Flow is choked: lowering outlet pressure further will not add flow. Check noise.' : 'Flow is choked: more pressure drop will not add flow.']);
    if (r.flash) ch.push(v.svc === 'nh3l' ? ['ok', 'Liquid flashes across the valve, as expected for expansion. Size the outlet line for two-phase flow.'] : ['no', 'Liquid flashes at the outlet pressure. Use hardened trim and a larger outlet line.']);
    if (r.cav) ch.push(['wa', 'Pressure drop is near choking, so cavitation is likely. Consider anti-cavitation trim.']);
    if (b && b.vel > (gas ? 300 : 30)) ch.push(['wa', `Outlet velocity in the body is ${nf(b.vel)} ft/s, which is high.`]);
    return { big: b ? sz(b.n) + ' in valve' : mine ? 'Cv too low' : 'No size fits', sub: `Design flow needs a Cv of ${nf(r.cv)} at ${nf(r.dp)} psi drop.`, checks: ch, raw: { ...r, v },
      figs: [['Required Cv', nf(r.cv), ''], ['Pressure drop', nf(r.dp), 'psi'], ['Drop where flow chokes', nf(r.dpm), 'psi'], ['Mass flow', nf(r.lbh), 'lb/h'], ...(b && b.vel ? [['Body velocity', nf(b.vel), 'ft/s']] : [])],
      tables: [{ cap: mine ? 'Your valve' : 'Sizes in this style', head: ['Size, in', 'Full-open Cv', 'Travel at design', `Travel at ${v.turn}%`], rows: r.rows.map(x => [sz(x.n), nf(x.c), x.over ? 'Too small' : nf(x.t, 0) + '%', x.over ? '–' : nf(x.lo, 0) + '%']), pick: r.rows.indexOf(b) }, { cap: 'Every style at this duty', head: ['Style', 'Size, in', 'Cv needed', 'Travel at design'], rows: Object.entries(Eng.VALVES).map(([k, x]) => { const q = Eng.valve({ ...v, style: k }); return [x[0], q.best ? sz(q.best.n) : 'None fits', nf(q.cv), q.best ? nf(q.best.t, 0) + '%' : '–']; }), pick: Object.keys(Eng.VALVES).indexOf(v.style) }],
      draw: W => { const c = W / 2, y = 165; return ln(`M0 ${y}H${W}`, 26, '#ffffff33') + ln(`M0 ${y - 15}H${c - 62}M${c + 62} ${y - 15}H${W}M0 ${y + 15}H${c - 62}M${c + 62} ${y + 15}H${W}`, 4) + `<path d="M${c - 60} ${y - 40}L${c + 60} ${y + 40}V${y - 40}L${c - 60} ${y + 40}Z" fill="${HOT}" stroke="#fff" stroke-width="4" stroke-linejoin="round"/>` + ln(`M${c} ${y}V84`, 5) + `<path d="M${c - 44} 84A44 38 0 0 1 ${c + 44} 84Z" fill="#fff"/>` + lab(4, 98, 'Inlet', nf(v.p1) + ' psig', 'start') + lab(W - 4, 98, 'Outlet', nf(v.p2) + ' psig', 'end') + lab(c, 230, 'Travel at design flow', b ? nf(b.t, 0) + '%' : '–') + t(c, 28, 'Cv ' + nf(r.cv), 'middle', 'v'); } };
  },
  basis: ['IEC 60534 / ISA 75.01 equations for liquid and gas, including choked flow. Pipe reducer effects are not included.', 'Selection keeps design flow at or under 85% travel, using the style’s equal-percentage or linear curve with 50:1 range.', 'Full-open Cv values are typical for the style, not from one maker. Recheck with the maker’s Cv, FL and xT, using “Enter my own valve data”.', 'The all-styles table compares flow capacity only. Material, seat, temperature, pressure and sanitary or ammonia approvals still decide what is suitable.', 'Ammonia expansion flow is load ÷ (vapor enthalpy at outlet pressure − liquid enthalpy at inlet temperature).'] },

{ id: 'boiler', name: 'Boiler', title: 'Steam load and boiler size',
  rows: { h: 'Steam equipment', out: r => nf(r.lb) + ' lb/h', from: raw => raw.loads,
    def: [{ ...Equip.make('boiler', 'past'), name: 'Pasteurizer', gpm: 180 }, { ...Equip.make('boiler', 'cip'), name: 'CIP skid' }, { ...Equip.make('boiler', 'wash'), name: 'Case washer' }, { ...Equip.make('boiler', 'inj'), name: 'Steam injection' }, { ...Equip.make('boiler', 'heater'), name: 'Dock heaters', n: 6 }, { ...Equip.make('boiler', 'mix'), name: 'Washdown hoses', n: 6, use: 50 }] },
  groups: [['Steam system', [['psig', 'Boiler pressure', 'psig', 110, { min: 0, max: 330 }], ['ret', 'Condensate returned', '%', 55, { min: 0, max: 100 }], ['tret', 'Return temperature', '°F', 180, { min: 33, max: 212 }], ['tmu', 'Make-up temperature', '°F', 55, { min: 33, max: 200 }], ['tfw', 'Feedwater temperature', '°F', 227, { min: 60, max: 260 }], ['bd', 'Blowdown', '% of feedwater', 4, { min: 0, max: 30 }], ['loss', 'Line losses', '%', 5, { min: 0, max: 50 }], ['grow', 'Growth allowance', '%', 15, { min: 0, max: 200 }]]],
  ['Boilers', [['n', 'Boilers carrying peak load', '', 1, { min: 1, max: 12, int: 1 }], ['sb', 'Standby boilers', '', 1, { min: 0, max: 6, int: 1 }], ['eff', 'Fuel efficiency', '%', 82, { min: 40, max: 99 }]]]],
  run(v) {
    const r = Eng.boiler(v), ch = [], tot = v.n + v.sb; if (!(r.proc > 0)) return { err: 'Add at least one steam load.' };
    ch.push(r.size ? [r.size / r.each < 1.05 ? 'wa' : 'ok', `${v.n} × ${nf(r.size)} hp covers peak with ${nf((r.size / r.each - 1) * 100, 0)}% spare.`] : ['no', 'Load per boiler is above 2,500 hp. Add boilers.']);
    ch.push(v.sb ? ['ok', `Peak is still covered with ${v.sb} boiler${v.sb > 1 ? 's' : ''} down.`] : ['wa', 'No standby. Losing one boiler cuts peak steam.']);
    const back = 100 - r.loads.filter(x => x.open).reduce((s, x) => s + x.lb, 0) / r.proc * 100;
    if (v.ret > back) ch.push(['no', `Hoses and direct injection use up their steam, so at most ${nf(back, 0)}% of condensate can come back. Lower the return from ${nf(v.ret)}%.`]);
    if (v.tfw < 212) ch.push(['wa', 'Feedwater is below 212 °F, so it is not deaerated. Plan for oxygen scavenger.']);
    if (v.tfw > r.st.t) return { err: 'Feedwater is hotter than the steam. Lower it or raise boiler pressure.' };
    return { big: r.size ? `${tot} × ${nf(r.size)} hp` : 'Add boilers', sub: `Peak load is ${nf(r.bhp)} boiler hp, ${nf(r.gross)} lb/h of steam at ${nf(v.psig)} psig.`, checks: ch, raw: { ...r, v },
      figs: [['Peak fuel input', nf(r.fuel / 1e6), 'MMBtu/h'], ['Feedwater flow', nf(r.fwgpm), 'gpm'], ['Make-up water', nf(r.mugpm), 'gpm'], ['Deaerator, 10 min', nf(r.tank), 'gal'], ['Steam header', r.head ? sz(r.head.n) : '–', 'in']],
      tables: [{ cap: 'Steam by user', head: ['User', 'MBH', 'lb/h', 'Share'], rows: r.loads.map(x => [x.name, nf(x.btu / 1000), nf(x.lb), nf(x.lb / r.proc * 100, 0) + '%']) }, { cap: 'Steam and water balance', head: ['Flow', 'lb/h'], rows: [['Users, losses and growth', r.net], ['Feedwater heating', r.da], ['Boiler output', r.gross], ['Blowdown', r.bdlb], ['Make-up water', r.mu]].map(x => [x[0], nf(x[1])]), pick: 2 }],
      draw: W => { const a = W * .3, w = W * .34; return box(a, 104, w, 94, 46, '#ffffff22') + (W > 440 ? `<circle cx="${a + 40}" cy="152" r="24" fill="${HOT}" stroke="#fff" stroke-width="3"/>` : '') + ln(`M${a + w * .6} 104V52H${W - 6}M${W - 18} 44L${W - 6} 52L${W - 18} 60`) + box(8, 128, W * .17, 64, 30) + ln(`M${8 + W * .17} 172H${a}`) + lab(W - 6, 82, 'Steam', nf(r.gross) + ' lb/h', 'end') + lab(8, 88, 'Deaerator', nf(v.tfw) + ' °F', 'start') + lab(a + w / 2 + (W > 440 ? 14 : 0), 148, 'Peak', nf(r.bhp) + ' hp') + lab(8, 222, 'Feedwater', nf(r.fwgpm) + ' gpm', 'start') + lab(W - 6, 222, 'Fuel', nf(r.fuel / 1e6) + ' MMBtu/h', 'end') + (W > 440 ? lab(W - 6, 146, 'Condensate return', nf(v.ret) + '%', 'end') : ''); } };
  },
  basis: ['One boiler horsepower is 33,475 Btu/h. Output includes heating feedwater, blowdown loss and the steam used by the deaerator.', 'Heat exchangers, tanks and coils: flow × specific heat × temperature rise, plus any losses you enter. Exchanger type changes the starting loss only; size its plates or tubes in the Heat exchanger tool. Direct injection and hose stations: that heat ÷ (steam enthalpy − water enthalpy at outlet).', 'Pasteurizer: heat not recovered by regeneration, plus losses. CIP skid: the larger of heating the solution in the time you set and making up the drop around the circuit. Case washer: heating fresh make-up water, plus losses. Use the maker’s steam figure when you have it.', 'Live steam hoses use Napier’s equation at the nozzle opening. Room heaters use the rated size you pick; correct it for your steam pressure and room temperature.', 'Peak assumes the listed percentages happen at the same time. Batch loads may need a shorter-interval check.', 'Header size keeps steam under 100 ft/s and 1 psi per 100 ft.', 'MBH means thousand Btu per hour.'] },

{ id: 'air', name: 'Compressed air', title: 'Air compressor, receiver and header',
  rows: { h: 'Air equipment', out: r => nf(r.scfm * r.n * r.use / 100) + ' scfm', from: raw => raw.v.rows,
    def: [{ ...Equip.make('air', 'cyl'), name: 'Case packer cylinders', n: 24, use: 80 }, { ...Equip.make('air', 'scfm'), name: 'Fillers', scfm: 60, n: 4, use: 80 }, { ...Equip.make('air', 'blow'), name: 'Bottle blow-offs', n: 6, use: 40 }, { ...Equip.make('air', 'dia'), name: 'Transfer pumps', n: 2, use: 30 }, { ...Equip.make('air', 'act'), name: 'Process valves', n: 120 }] },
  groups: [['Demand', [['leak', 'Leakage', '% of output', 15, { min: 0, max: 70 }], ['grow', 'Growth allowance', '%', 15, { min: 0, max: 200 }], ['psig', 'Pressure at the plant header', 'psig', 100, { min: 10, max: 200 }], ['trt', 'Dryer and filter loss', 'psi', 8, { min: 0, max: 40 }]]],
  ['Compressors', [['n', 'Compressors running at peak', '', 1, { min: 1, max: 12, int: 1 }], ['sb', 'Standby compressors', '', 1, { min: 0, max: 6, int: 1 }], ['eff', 'Overall adiabatic efficiency', '%', 75, { min: 30, max: 95, hint: 'Oil-flooded screw 70–80, oil-free 60–72' }], ['elev', 'Site elevation', 'ft', 600, { min: -500, max: 12000 }], ['tin', 'Hottest inlet air', '°F', 95, { min: -20, max: 130 }], ['rh', 'Humidity', '%', 60, { min: 0, max: 100 }]]],
  ['Receiver', [['ev', 'Shortfall during a surge', 'scfm', 200, { min: 0, max: 50000 }], ['sec', 'Surge lasts', 's', 45, { min: 1, max: 3600 }], ['dp', 'Pressure drop allowed', 'psi', 10, { min: 1, max: 100 }]]],
  ['Energy', [['hrs', 'Running hours a year', 'h', 6000, { min: 0, max: 8784 }], ['kwh', 'Electricity', '$/kWh', .09, { min: 0, max: 5 }]]]],
  run(v) {
    const r = Eng.air(v), ch = []; if (!(r.demand > 0)) return { err: 'Add at least one air user.' };
    ch.push(r.motor ? ['ok', `${sz(r.motor)} hp covers ${nf(r.each)} brake hp per machine.`] : ['no', 'Too large for one motor. Add compressors.']);
    ch.push(v.sb ? ['ok', 'Peak demand is covered with a compressor down.'] : ['wa', 'No standby compressor.']);
    if (v.leak > 10) ch.push(['wa', `Leaks take ${nf(r.leak)} scfm, about $${nf(r.cost * v.leak / 100)} a year. A maintained system runs near 10%.`]);
    if (r.conn > r.demand) ch.push(['wa', `If every user ran together, demand would be ${nf(r.conn)} scfm. Confirm that the receiver covers the overlap.`]);
    return { big: r.motor ? `${v.n + v.sb} × ${sz(r.motor)} hp` : 'Add compressors', sub: `${nf(r.demand)} scfm at ${nf(v.psig)} psig, with ${v.n} running and ${v.sb} on standby.`, checks: ch, raw: { ...r, v },
      figs: [['Inlet capacity each', nf(r.acEach), 'acfm'], ['Discharge pressure', nf(r.ps), 'psig'], ['Receiver', r.tank ? nf(r.tank) : nf(r.gal), 'gal'], ['Main header', r.head ? sz(r.head.n) : '–', 'in'], ['Energy cost', '$' + nf(r.cost), 'a year']],
      tables: [{ cap: 'Average demand', head: ['User', 'Connected, scfm', 'Average, scfm'], rows: [...v.rows.map(x => [x.name, nf(x.scfm * x.n), nf(x.scfm * x.n * x.use / 100)]), ['Growth', '', nf(r.avg * v.grow / 100)], ['Leaks', '', nf(r.leak)], ['Total', nf(r.conn), nf(r.demand)]], pick: v.rows.length + 2 }],
      draw: W => { const x1 = W * .5, x2 = W * .76, y = 172; return box(8, 118, W * .24, 90) + pumpSym(8 + W * .12, 163, 25) + ln(`M${8 + W * .24} ${y}H${x1 - 30}M${x1 + 30} ${y}H${x2 - 26}M${x2 + 26} ${y}H${W - 4}M${W - 16} ${y - 9}L${W - 4} ${y}L${W - 16} ${y + 9}`) + box(x1 - 30, 82, 60, 126, 28) + box(x2 - 26, 136, 52, 72) + ln(`M${x2 - 14} 158l28 28m0 -28l-28 28`, 3) + lab(8, 76, 'Compressor', nf(r.each) + ' hp', 'start') + lab(x1, 44, 'Receiver', nf(r.tank || r.gal) + ' gal') + t(x2, 232, 'Dryer') + lab(W - 4, 102, 'Header', nf(r.demand) + ' scfm', 'end'); } };
  },
  basis: ['scfm is at 14.5 psia, 68 °F, dry. It is converted to inlet acfm at your elevation, temperature and humidity.', 'Cylinders fill both sides each cycle. Nozzles use choked flow through a smooth opening, which is on the high side. Blow gun, diaphragm pump, air knife, vacuum and air motor figures are typical; use the maker’s data when you have it.', 'Power is adiabatic compression divided by overall efficiency. Motor electrical efficiency is taken as 94%.', 'Receiver volume = shortfall × time × atmospheric pressure ÷ allowed drop.', 'Correct the dryer rating for inlet pressure, inlet temperature and ambient.'] },

{ id: 'comp', name: 'NH₃ compressors', title: 'Ammonia compressor capacity and power',
  rows: { h: 'Refrigeration equipment', out: r => nf(r.tr * r.use / 100) + ' TR', from: raw => raw.v.rows,
    def: [{ ...Equip.make('comp', 'chill'), name: 'Milk cooling', gpm: 180 }, { ...Equip.make('comp', 'evap'), name: 'Cooler and dock units', n: 6, use: 90 }, { ...Equip.make('comp', 'evap'), name: 'Freezer units', tr: '15', lvl: 'lo', n: 4 }, { ...Equip.make('comp', 'freeze'), name: 'Hardening', m: 2500, a: 22 }] },
  groups: [['Conditions', [['arr', 'Low-temperature stage', '', 'two', { opts: [['two', 'Two-stage, booster and intercooler'], ['one', 'Single stage to condenser']] }], ['tl', 'Low suction', '°F', -25, { min: -55, max: 60 }], ['th', 'High suction', '°F', 22, { min: -45, max: 70 }], ['tc', 'Condensing', '°F', 95, { min: 50, max: 125 }], ['sl', 'Suction line penalty', '°F', 1.5, { min: 0, max: 8 }], ['sh', 'Superheat at compressor', '°F', 10, { min: 0, max: 80 }], ['grow', 'Growth allowance', '%', 10, { min: 0, max: 200 }]]],
  ['Machines', [['nl', 'Low-stage machines running', '', 1, { min: 1, max: 12, int: 1 }], ['nh', 'High-stage machines running', '', 2, { min: 1, max: 12, int: 1 }], ['eff', 'Isentropic efficiency, shaft', '%', 75, { min: 30, max: 95 }], ['ve', 'Volumetric efficiency', '%', 86, { min: 30, max: 100 }]]]],
  run(v) {
    const QL = v.rows.some(r => r.lvl === 'lo' && r.tr * r.use > 0);
    if (!v.rows.some(r => r.tr * r.use > 0)) return { err: 'Add at least one refrigeration load.' };
    if (QL && v.tl >= v.th) return { err: 'Low suction must be colder than high suction.' };
    if (v.th >= v.tc - 15) return { err: 'Condensing must be at least 15 °F above high suction.' };
    if (v.tl - v.sl < -58) return { err: 'Suction with line penalty is below −58 °F, outside the property table.' };
    const r = Eng.comp(v), ch = [];
    r.stages.forEach(s => {
      ch.push(s.motor ? ['ok', `${s.name}: ${s.n} × ${sz(s.motor)} hp at ${nf(s.ratio, 1)}:1 compression.`] : ['no', `${s.name}: over 3,000 hp per machine. Add machines.`]);
      if (s.ratio > 10) ch.push(['wa', `${s.name} compression ratio is ${nf(s.ratio, 1)}:1. Consider two stages or an economizer.`]);
      if (s.ps < 14.7) ch.push(['wa', `${s.name} suction is in a vacuum (${gauge(s.ps)}). Air can leak in, so include a purger.`]);
    });
    ch.push(['wa', 'No standby is counted. Check that remaining machines carry critical loads with the largest one down.']);
    return { big: nf(r.bhp) + ' brake hp', sub: `${nf(r.tr)} TR ${r.two ? 'in two stages' : 'in a single stage'}, rejecting ${nf(r.thr / 1000)} MBH to the condenser.`, checks: ch, raw: { ...r, v },
      figs: [['Low load', nf(r.QL), 'TR'], ['High load', nf(r.QH), 'TR'], ['System COP', nf(r.cop), ''], ['Power per ton', nf(r.bhp / r.tr), 'hp/TR'], ['Discharge pressure', nf(r.pc - 14.696), 'psig']],
      tables: [{ cap: 'Compressor schedule', head: ['Stage', 'TR', 'Suction', 'lb/min', 'Swept cfm', 'Brake hp', 'Motors'], rows: r.stages.map(s => [s.name, nf(s.tr), gauge(s.ps), nf(s.m), nf(s.swept), nf(s.bhp), s.motor ? `${s.n} × ${sz(s.motor)} hp` : '–']) }],
      draw: W => { const L = [['Condensing', v.tc, r.c.p, 46], ...(r.two || r.QH ? [['High suction', v.th, r.hi.p, r.QL ? 142 : 206]] : []), ...(r.QL ? [['Low suction', v.tl, r.lo.p, 224]] : [])];
        const x0 = Math.min(150, W * .4), y = n => L.find(q => q[0] === n)[3], P = r.stages.map((s, i) => { const lo = s.name === 'Booster' || s.name === 'Low suction', a = y(lo ? 'Low suction' : 'High suction'), b = s.name === 'Booster' ? y('High suction') : 46, x = x0 + (W - x0) * (r.stages.length > 1 ? (lo ? .22 : .62) : .4), m = (a + b) / 2; return ln(`M${x} ${a}V${b}`) + pumpSym(x, m, 23).replace('<path', `<path transform="rotate(-90 ${x} ${m})"`) + t(x + 32, m + 6, nf(s.bhp) + ' hp', 'start', 'v'); }).join('');
        return L.map(q => ln(`M${x0} ${q[3]}H${W}`, 5, q[0] === 'Condensing' ? HOT : SKY) + t(0, q[3] - 4, `${q[0]} ${q[1]}°F`, 'start') + t(0, q[3] + 15, gauge(q[2]), 'start', 'v')).join('') + P; } };
  },
  basis: ['Ammonia properties come from CoolProp. Mass flow uses liquid feed enthalpy, so flash gas is included.', 'Chillers use flow × specific heat × temperature drop. Freezing adds typical latent heat for the product. Cold rooms use the ft² per TR you enter; ice makers include 15% losses.', 'Two-stage: low-stage liquid is cooled to the high suction temperature, and the high stage lifts the booster load, booster power and high loads.', 'Brake hp = isentropic work ÷ shaft efficiency. Motor is the next standard size above 110%.', 'All shaft power is counted as heat to the condenser, as with thermosiphon oil cooling. Use the maker’s selection program for final ratings.'] },

{ id: 'cond', name: 'Condenser', title: 'Evaporative condenser for ammonia',
  groups: [['Heat and weather', [['thr', 'Heat to reject', 'MBH', 7600, { min: 1, max: 1e6 }], ['tc', 'Condensing', '°F', 95, { min: 75, max: 115 }], ['wb', 'Design wet bulb', '°F', 78, { min: 35, max: 90, hint: 'Use your site’s ASHRAE 0.4% or 1% value' }], ['over', 'Capacity margin', '%', 10, { min: 0, max: 100 }], ['hrf', 'Maker’s capacity factor', '', 0, { min: 0, max: 20, hint: 'Enter 0 to estimate it' }]]],
  ['Units and water', [['n', 'Units sharing the load', '', 2, { min: 1, max: 20, int: 1 }], ['coc', 'Cycles of concentration', '', 4, { min: 1.1, max: 20 }]]]],
  pulls: [['Use compressor heat rejection', 'comp', r => ({ thr: Math.round(r.thr / 1000), tc: r.v.tc })]],
  run(v) {
    if (v.tc - v.wb < 4) return { err: 'Condensing must be at least 4 °F above wet bulb.' };
    const r = Eng.cond(v), ch = [];
    ch.push(r.app >= 12 ? ['ok', `Condensing is ${nf(r.app)} °F above wet bulb, a normal range.`] : ['wa', `Condensing is only ${nf(r.app)} °F above wet bulb. The condenser gets very large; 15–20 °F is common.`]);
    ch.push(v.hrf ? ['ok', 'Using the maker’s capacity factor.'] : ['wa', 'Capacity factor is an estimate from saturated-air enthalpy. Replace it with the maker’s table value before you select a model.']);
    ch.push(v.n > 1 ? ['ok', `With one unit down, the rest carry ${nf((v.n - 1) / v.n * 100, 0)}% of required capacity.`] : ['wa', 'One unit means a full shutdown for service.']);
    return { big: `${v.n} × ${nf(r.each / 1000)} MBH`, sub: `Base-rated capacity per unit, ${nf(r.tons)} nominal evaporative tons in total.`, checks: ch, raw: { ...r, v },
      figs: [['Capacity factor', nf(r.f), ''], ['Condensing pressure', nf(r.c.p - 14.696), 'psig'], ['Evaporation', nf(r.evap), 'gpm'], ['Bleed', nf(r.bleed), 'gpm'], ['Ammonia condensed', nf(r.lb), 'lb/min']],
      tables: [{ cap: 'What another condensing temperature would need', head: ['Condensing', 'Pressure', 'Factor', 'Base MBH'], rows: r.alt.map(x => [x.t + ' °F', nf(x.p - 14.696) + ' psig', nf(x.f), nf(x.base / 1000)]), pick: r.alt.findIndex(x => x.t === v.tc) }],
      draw: W => { const w = Math.min(W * .4, 230), a = (W - w) / 2, coil = [0, 1, 2].map(i => `M${a + 16} ${120 + i * 22}H${a + w - 16}`).join(''); let sp = ''; for (let x = a + 28; x < a + w - 16; x += 26) sp += `M${x} 88l-7 18M${x} 88l7 18`; return box(a, 58, w, 172, 4) + `<rect x="${a + 2}" y="200" width="${w - 4}" height="28" fill="${SKY}" opacity=".7"/>` + ln(`M${a + 14} 86H${a + w - 14}`, 4) + ln(sp, 2, SKY) + ln(coil, 7, HOT) + ln(`M${a + w * .3} 58V40H${a + w * .7}V58`, 3) + ln(`M${a + w * .35} 49H${a + w * .65}`, 5) + ln(`M0 120H${a + 16}M${a + w - 16} 164H${W}`, 5, HOT) + lab(2, 78, 'Heat in', nf(v.thr) + ' MBH', 'start') + lab(W - 2, 122, 'Condensing', v.tc + ' °F', 'end') + lab(2, 208, 'Make-up', nf(r.mu) + ' gpm', 'start') + lab(W - 2, 208, 'Wet bulb', v.wb + ' °F', 'end'); } };
  },
  basis: ['Base rating is the common ammonia point of 96.3 °F condensing and 78 °F wet bulb, at 14,700 Btu/h per nominal ton.', 'The estimated factor scales capacity with the enthalpy difference between saturated air at condensing and at wet bulb, at sea level.', 'Evaporation uses 1,045 Btu/lb. Bleed = evaporation ÷ (cycles − 1). Drift is not included.'] },

{ id: 'vessel', name: 'NH₃ vessels', title: 'Ammonia separators, recirculators and receivers',
  groups: [['Vessel', [['kind', 'Purpose', '', 'rec', { opts: [['rec', 'Pumped recirculator'], ['acc', 'Suction accumulator or intercooler'], ['hpr', 'High-pressure receiver']] }], ['ori', 'Orientation', '', 'v', { opts: [['v', 'Vertical'], ['h', 'Horizontal']], show: v => v.kind !== 'hpr' }],
    ['tr_', 'Load', 'TR', 340, { min: 1, max: 10000, show: v => v.kind !== 'hpr' }], ['t', 'Vessel temperature', '°F', 22, { min: -55, max: 70, show: v => v.kind !== 'hpr' }], ['tf', 'Make-up liquid temperature', '°F', 95, { min: -50, max: 120, show: v => v.kind !== 'hpr' }], ['n', 'Overfeed rate', ': 1', 4, { min: 1, max: 12, show: v => v.kind === 'rec', hint: 'Liquid pumped per unit evaporated' }],
    ['lb', 'Ammonia to hold on pumpdown', 'lb', 6000, { min: 1, max: 1e6, show: v => v.kind === 'hpr' }], ['tr', 'Liquid temperature', '°F', 95, { min: 40, max: 125, show: v => v.kind === 'hpr' }], ['fill', 'Highest fill', '%', 80, { min: 10, max: 90, show: v => v.kind === 'hpr' }]]],
  ['Separation and liquid', [['K', 'Separation factor K', 'ft/s', .15, { min: .02, max: .5, show: v => v.kind !== 'hpr', hint: 'Lower is safer. 0.10–0.20 is a usual range at 24 in; reduce for pulsing or hot-gas return' }], ['sep', 'Height for separation', 'in', 24, { min: 6, max: 96, show: v => v.kind !== 'hpr' && v.ori === 'v' }], ['min', 'Working liquid', 'min of flow', 3, { min: 0, max: 60, show: v => v.kind !== 'hpr' }], ['surge', 'Surge volume', 'ft³', 40, { min: 0, max: 5000, show: v => v.kind !== 'hpr', hint: 'Liquid pushed back by defrost and load swings' }],
    ['hmax', 'Tallest liquid column', 'ft', 7, { min: 1, max: 40, show: v => v.kind !== 'hpr' && v.ori === 'v' }], ['lvl', 'High level', '% of diameter', 50, { min: 20, max: 75, show: v => v.kind !== 'hpr' && v.ori === 'h' }], ['ld', 'Length to diameter', '', 5, { min: 2, max: 10, show: v => v.kind === 'hpr' || v.ori === 'h' }]]]],
  pulls: [['Use high suction load', 'comp', r => { const s = r.stages.find(x => x.name.startsWith('High')); return s ? { tr_: Math.round(s.tr), t: r.v.th, tf: r.v.tc } : null; }], ['Use low suction load', 'comp', r => r.QL ? { tr_: Math.round(r.QL), t: r.v.tl, tf: r.two ? r.v.th : r.v.tc } : null]],
  run(v) {
    if (v.kind !== 'hpr' && v.tf < v.t) return { err: 'Make-up liquid must be at least as warm as the vessel.' };
    const r = Eng.vessel(v); if (r.err) return r;
    const ch = [], hor = r.hor || r.hpr;
    if (r.hpr) ch.push(['ok', `Holds ${nf(v.lb)} lb at no more than ${v.fill}% full.`]);
    else {
      ch.push(['ok', `Vapor uses ${nf(r.use * 100, 0)}% of the allowed separation velocity.`]);
      ch.push(r.hor ? ['ok', `Length is set by ${r.gov}.`] : ['ok', `Separation alone needs ${nf(r.dmin)} in. The next standard diameter that also holds the liquid is used.`]);
      if (v.kind === 'rec') ch.push(['wa', 'Confirm static head over the pump against its NPSH requirement, plus vortex-breaker allowance.']);
    }
    ch.push(['wa', `Each relief valve needs at least ${nf(r.relief)} lb/min of air at the vessel’s set pressure. Add capacity if combustibles are stored nearby.`]);
    const all = Math.max(r.d / 12, 1);
    return { big: `${r.d} in × ${sz(r.L)} ft`, sub: `${hor ? 'Horizontal' : 'Vertical'} shell, diameter by straight length, heads not included.`, checks: ch, raw: { ...r, v }, tables: r.hpr ? [] : [{ cap: r.hor ? 'Vessel volumes' : 'Height build-up', head: r.hor ? ['Part', 'ft³'] : ['Part', 'ft'], rows: (r.hor ? [['Working liquid', r.ball], ['Surge', v.surge], ['Shell', r.vol]] : [['Vapor outlet space', r.top], ['Separation', r.sep], ['Surge', r.hs], ['Working liquid', r.hb], ['Low level and pump suction', r.low]]).map(x => [x[0], nf(x[1], 1)]) }],
      figs: r.hpr ? [['Shell volume', nf(r.vol), 'ft³'], ['Water capacity', nf(r.gal), 'gal'], ['Liquid density', nf(r.rl), 'lb/ft³'], ['Relief capacity', nf(r.relief), 'lb/min air']] : [['Vapor flow', nf(r.cfm), 'cfm'], ['Vapor velocity', nf(r.va), 'ft/min'], ...(v.kind === 'rec' ? [['Pump flow', nf(r.gpm), 'gpm']] : []), ['Pressure', gauge(r.s.p).split(' ')[0], gauge(r.s.p).split(' ').slice(1).join(' ')], ['Relief capacity', nf(r.relief), 'lb/min air']],
      draw: W => {
        if (hor) { const w = Math.min(W - 20, 480), h = Math.min(150, w / (r.L / all) + 20, 140), x = (W - w) / 2, y = 130 - h / 2, f = r.hpr ? v.fill / 100 : v.lvl / 100; return `<clipPath id="vc"><rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${h * .35}"/></clipPath><rect clip-path="url(#vc)" x="${x}" y="${y + h * (1 - f)}" width="${w}" height="${h * f}" fill="${SKY}" opacity=".75"/>` + box(x, y, w, h, h * .35, 'none') + t(W / 2, y + h * (1 - f) + 22, 'High level', 'middle') + lab(W / 2, 222, 'Diameter × length', `${r.d} in × ${sz(r.L)} ft`) + lab(x, 22, r.hpr ? 'Charge held' : 'Vapor', r.hpr ? nf(v.lb) + ' lb' : nf(r.cfm) + ' cfm', 'start'); }
        const H = 236, k = H / r.L, w = Math.max(Math.min(all * k, W * (W < 440 ? .22 : .36)), 54), x = W * (W < 440 ? .43 : .5) - w / 2; let y = 12, s = ''; const bands = [['Vapor out', r.top, 'none'], ['Separation', r.sep, 'none'], ['Surge', r.hs, SKY, .35], ['Working liquid', r.hb, SKY, .7], ['Low level', r.low, SKY, 1]]; let prev = 0;
        bands.forEach(([n, h, c, o], i) => { const q = h * k; s += `<rect clip-path="url(#vc)" x="${x}" y="${y}" width="${w}" height="${q + .5}" fill="${c}" opacity="${o || 1}"/>`; const m = Math.max(y + q / 2 + 5, prev + 17); prev = m; s += t(x + w + 14, m, `${n}, ${nf(h, 1)} ft`, 'start'); y += q; });
        return `<clipPath id="vc"><rect x="${x}" y="12" width="${w}" height="${H}" rx="${w * .3}"/></clipPath>` + s + box(x, 12, w, H, w * .3, 'none') + lab(x - 14, 60, 'Diameter', r.d + ' in', 'end') + lab(x - 14, 130, 'Height', sz(r.L) + ' ft', 'end') + lab(x - 14, 200, 'Vapor', nf(r.cfm) + ' cfm', 'end');
      } };
  },
  basis: ['Allowed vapor velocity = K × √((liquid − vapor density) ÷ vapor density). Vapor flow includes flash gas from make-up liquid.', 'Horizontal vessels must let a droplet fall to the high level before it reaches the outlet, with vapor on one path end to end. Travel is credited up to five times the fall.', 'Relief capacity = 0.5 × diameter × length in feet, the ASHRAE 15 and IIAR 2 method for ammonia.', 'Shell thickness, nozzles and heads belong to the ASME Section VIII design.'] },

{ id: 'nline', name: 'NH₃ lines', title: 'Ammonia line size',
  groups: [['Line', [['kind', 'Service', '', 'suc', { opts: Object.entries(Eng.NLINES).map(([k, x]) => [k, x[0]]), set: x => ({ vmax: Eng.NLINES[x][1], dmax: Eng.NLINES[x][2] }) }], ['tr', 'Load carried', 'TR', 340, { min: .5, max: 20000 }], ['ts', 'Evaporating temperature', '°F', 22, { min: -50, max: 70 }], ['tc', 'Condensing temperature', '°F', 95, { min: 50, max: 125, show: v => ['dis', 'liq', 'drn'].includes(v.kind) }], ['tf', 'Liquid temperature feeding the load', '°F', 95, { min: -50, max: 125, show: v => !['wet', 'pum'].includes(v.kind) }], ['td', 'Discharge gas temperature', '°F', 170, { min: 60, max: 350, show: v => v.kind === 'dis' }], ['sh', 'Suction superheat', '°F', 10, { min: 0, max: 100, show: v => v.kind === 'suc' }], ['n', 'Overfeed rate', ': 1', 4, { min: 1.05, max: 12, show: v => ['wet', 'pum'].includes(v.kind) }], ['len', 'Length with fittings', 'ft', 250, { min: 1, max: 10000 }]]],
  ['Limits', [['dmax', 'Highest loss per 100 ft', v => Eng.NLINES[v.kind][3] === 'F' ? '°F' : 'psi', .5, { min: .01, max: 50 }], ['vmax', 'Highest velocity', 'ft/s', 65, { min: .5, max: 200 }]]]],
  run(v) {
    if (v.kind === 'dis' && v.td < v.tc) return { err: 'Discharge gas must be warmer than condensing.' };
    if (!['wet', 'pum'].includes(v.kind) && v.tf < v.ts) return { err: 'Feed liquid must be at least as warm as the evaporating temperature.' };
    const r = Eng.nline(v), b = r.best, u = r.U === 'F' ? '°F' : 'psi', liq = ['liq', 'drn', 'pum'].includes(v.kind); r.rows.forEach(x => x.show = r.U === 'F' ? x.totF : x.tot);
    const ch = [b ? ['ok', `${sz(b.n)} in is the smallest size within both limits.`] : ['no', 'Even 24 in is over the limits. Split the line.']];
    if (b && r.U === 'F') ch.push(b.totF <= 2 ? ['ok', `The whole line costs ${nf(b.totF)} °F of saturation temperature.`] : ['wa', `The whole line costs ${nf(b.totF)} °F of saturation temperature. Aim for 2 °F or less.`]);
    if (v.kind === 'wet') ch.push(['wa', 'Risers can hold up liquid and add far more loss than shown. Size vertical runs separately, or use a double riser.']);
    if (v.kind === 'liq') ch.push(['wa', 'Any rise costs about 0.25 psi per foot. Check that the liquid is subcooled enough not to flash.']);
    if (v.kind === 'drn') ch.push(['ok', 'The low velocity limit lets gas vent back over the liquid. Trap each coil outlet.']);
    return { big: b ? sz(b.n) + ' in line' : 'No size fits', sub: b ? `${Eng.NLINES[v.kind][0]} at ${nf(b.v)} ft/s, losing ${nf(b.show)} ${u} over ${nf(v.len)} ft.` : '', checks: ch, raw: { ...r, v }, tables: [lineTable({ rows: near(r), best: b }, u)],
      figs: b ? [['Mass flow', nf(r.lbh / 60), 'lb/min'], liq ? ['Volume flow', nf(r.gpm), 'gpm'] : ['Volume flow', nf(r.cfm), 'cfm'], ['Total loss', nf(b.tot), 'psi'], ['Density', nf(r.rho), 'lb/ft³'], ['Line pressure', gauge(r.s.p).split(' ')[0], gauge(r.s.p).split(' ').slice(1).join(' ')]] : [],
      draw: W => drawPipe(W, { l: ['Load', nf(v.tr) + ' TR'], r: ['Size', b ? sz(b.n) + ' in' : '–'], b: ['Velocity', b ? nf(b.v) + ' ft/s' : '–'], c: ['Total loss', b ? nf(b.show) + ' ' + u : '–'] }) };
  },
  pulls: [['Use high suction load', 'comp', r => { const s = r.stages.find(x => x.name.startsWith('High')); return s ? { tr: Math.round(s.tr), ts: r.v.th, tf: r.v.tc, tc: r.v.tc } : null; }], ['Use low suction load', 'comp', r => r.QL ? { tr: Math.round(r.QL), ts: r.v.tl, tf: r.two ? r.v.th : r.v.tc, tc: r.v.tc } : null]],
  basis: ['Vapor lines are limited by loss of saturation temperature, because that is what compressors pay for.', 'Wet return uses the Müller-Steinhagen and Heck two-phase method for horizontal pipe, with velocity for a uniform mix.', 'Pipe is Sch 80 to 1½ in, Sch 40 from 2 to 10 in and standard weight above.', 'Enter length with fittings already added, as equivalent feet.'] },

{ id: 'elec', name: 'Electrical load', title: 'Electrical load, feeder and transformer',
  rows: { h: 'Electrical equipment', out: r => nf(r.kva) + ' kVA running', from: raw => raw.rows,
    def: [{ ...Equip.make('elec', 'nh3c'), name: 'Ammonia compressors', n: 2, run: 2, use: 85 }, { ...Equip.make('elec', 'airc'), name: 'Air compressors', size: '125', n: 2, use: 90 }, { ...Equip.make('elec', 'fan'), name: 'Condenser fans', size: '25', n: 4, run: 4, use: 85 }, { ...Equip.make('elec', 'pump'), name: 'Process pumps', n: 8, run: 6, use: 75 }, { ...Equip.make('elec', 'light'), name: 'Lighting', a: 60000 }] },
  groups: [['Service', [['volt', 'Three-phase system', '', '480', { opts: [['208', '208 V'], ['240', '240 V'], ['480', '480 V'], ['600', '600 V']] }], ['grow', 'Growth allowance', '%', 20, { min: 0, max: 200 }], ['pfo', 'Power factor of other loads', '%', 92, { min: 40, max: 100 }], ['pft', 'Target power factor', '%', 95, { min: 70, max: 100 }], ['z', 'Transformer impedance', '%', 5.75, { min: 1, max: 12 }]]],
  ['Feeder', [['len', 'Length, one way', 'ft', 200, { min: 1, max: 5000 }], ['adj', 'Ampacity after derating', '%', 100, { min: 20, max: 100, hint: 'For hot rooms or more than three conductors in a raceway' }]]]],
  pulls: [['Add motors from the other tools', '*', null]],
  run(v) {
    const r = Eng.elec(v); if (!(r.kw > 0)) return { err: 'Add at least one running load.' };
    const ch = [];
    ch.push(r.xf ? ['ok', `${nf(r.xf)} kVA leaves ${nf((1 - r.kva / r.xf) * 100, 0)}% spare over running demand.`] : ['no', 'Demand is over 5,000 kVA. Split it between services.']);
    if (r.gear && r.xfA < r.amps) ch.push(['wa', `Transformer full-load current (${nf(r.xfA)} A) is below the feeder’s code minimum (${nf(r.amps)} A). It fits running demand, not nameplate load; confirm with your engineer.`]);
    ch.push(r.vd <= 3 ? ['ok', `Feeder voltage drop is ${nf(r.vd)}%.`] : ['wa', `Feeder voltage drop is ${nf(r.vd)}%. Keep it to 3% by adding sets or upsizing.`]);
    if (r.start) ch.push(r.start <= 10 ? ['ok', `Starting the largest motor dips voltage about ${nf(r.start)}%.`] : ['wa', `Starting the largest motor dips voltage about ${nf(r.start)}%. Use a drive or soft starter, or a larger transformer.`]);
    ch.push(['wa', `Gear must withstand at least ${nf(r.isc)} kA from the transformer, plus motor contribution. An arc-flash and short-circuit study sets the final rating.`]);
    if (+v.volt < 480 && v.rows.some(x => x.kind !== 'kw' && x.size > 200)) ch.push(['wa', 'Motors over 200 hp are outside the code table at this voltage. Consider 480 V.']);
    if (v.rows.some(x => x.run > x.n)) ch.push(['no', 'A row has more running than installed. Installed count is used.']);
    return { big: r.xf ? nf(r.xf) + ' kVA transformer' : 'Split the service', sub: `Running demand is ${nf(r.kva)} kVA (${nf(r.kw)} kW), before ${v.grow}% growth.`, checks: ch, raw: { ...r, v },
      figs: [['Feeder minimum', nf(r.amps), 'A'], ['Main gear', r.gear ? nf(r.gear) : '–', 'A'], ['Power factor', nf(r.pf * 100, 0), '%'], ['Correction to target', nf(r.cap), 'kVAR'], ['Fault current', nf(r.isc), 'kA']],
      tables: [{ cap: 'Branch circuits, each', head: ['Equipment', 'Full load, A', 'Copper wire', 'Largest breaker, A', 'Controller'], rows: r.rows.map(x => [x.name, nf(x.a), x.w ? x.w.label : '–', nf(x.br), x.nema]) }, { cap: 'Running demand', head: ['Equipment', 'kW', 'kVA'], rows: [...r.rows.map(x => [x.name, nf(x.kw), nf(x.kva)]), ['Total', nf(r.kw), nf(r.kva)]], pick: r.rows.length }, { cap: 'Main feeder', head: ['Item', 'Value'], rows: [['Copper, 75 °C', r.w ? r.w.label : '–'], ['Ampacity', r.w ? nf(r.w.amp) + ' A' : '–'], ['Largest feeder protection', r.maxOc ? nf(r.maxOc) + ' A' : '–'], ['Gear rating with growth', r.gear ? nf(r.gear) + ' A' : '–']] }],
      draw: W => { const c = W / 2, k = r.rows.slice(0, W < 440 ? 4 : 6), g = W / k.length; return ln(`M${c} 0V18M${c} 66V112`) + `<circle cx="${c}" cy="33" r="16" fill="none" stroke="#fff" stroke-width="4"/><circle cx="${c}" cy="52" r="16" fill="none" stroke="#fff" stroke-width="4"/>` + `<rect x="${c - 10}" y="80" width="20" height="20" fill="${HOT}" stroke="#fff" stroke-width="3"/>` + ln(`M4 114H${W - 4}`, 8) + lab(c - 30, 34, 'Transformer', nf(r.xf) + ' kVA', 'end') + lab(c + 30, 34, 'Feeder', nf(r.amps) + ' A', 'start') + k.map((x, i) => { const a = g * (i + .5); return ln(`M${a} 118V166`) + `<rect x="${a - 7}" y="132" width="14" height="14" fill="${HOT}" stroke="#fff" stroke-width="2"/><circle cx="${a}" cy="186" r="20" fill="#ffffff22" stroke="#fff" stroke-width="3"/>` + t(a, 192, x.mot ? 'M' : 'L', 'middle', 'v') + t(a, 228, x.run + ' × ' + sz(x.size)) + t(a, 246, x.mot ? 'hp' : 'kW'); }).join(''); } };
  },
  basis: ['Motor current comes from NEC Table 430.250, not the nameplate. Above the table it is estimated.', 'Equipment sizes are choices, not ratings. Match each one to its nameplate.', 'Feeder minimum = 125% of the largest motor plus all other running motors plus 125% of other load (430.24). Installed spares that do not run together are left out.', 'Branch wire is 125% of full-load current on 75 °C copper. Breaker is the largest inverse-time size at 250%, rounded up. Size a drive’s branch from its rated input current and manual.', 'Transformer is sized on running demand plus growth, assuming 94% motor efficiency. Voltage dip assumes six times full-load current for motors on starters.', 'Check everything against the NEC edition your site has adopted, including grounding, neutral and overload protection.'] }
];
function sol(v) { return v.hf === 'steam' || v.cf === 'nh3' ? 'x' : v.solve; }
// Motor rows built from the other tools' current results
const MOTOR_SRC = [['pump', r => r.motor && [{ name: 'Process pump', size: r.motor, n: 1, run: 1, use: r.bhp / r.motor * 100, kind: 'vfd', eq: 'motor' }]],
  ['air', r => r.motor && [{ name: 'Air compressors', size: r.motor, n: r.v.n + r.v.sb, run: r.v.n, use: r.each / r.motor * 100, kind: 'vfd', eq: 'motor' }]],
  ['comp', r => r.stages.filter(s => s.motor).map(s => ({ name: 'Ammonia ' + s.name.toLowerCase(), size: s.motor, n: s.n, run: s.n, use: s.each / s.motor * 100, kind: 'mot', eq: 'motor' }))]];
