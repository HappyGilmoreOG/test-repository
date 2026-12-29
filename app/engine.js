// Sizing calculations. Pure functions, US units, no page access. Tested by test/engine.test.js.
const Eng = (() => {
const P = typeof PROPS !== 'undefined' ? PROPS : require('./props.js');
const G = 32.174, PI = Math.PI;

// ---------- interpolation ----------
function interp(rows, x, col, xc = 0, log = false) {
  let i = 1;
  while (i < rows.length - 1 && rows[i][xc] < x) i++;
  const a = rows[i - 1], b = rows[i], f = (x - a[xc]) / (b[xc] - a[xc]);
  return log ? Math.exp(Math.log(a[col]) + f * (Math.log(b[col]) - Math.log(a[col]))) : a[col] + f * (b[col] - a[col]);
}
const atm = ft => 14.696 * (1 - 6.8754e-6 * ft) ** 5.2559;            // psia at elevation
const pick = (list, x) => list.find(n => n >= x - 1e-9);

// ---------- ammonia ----------
const nh3 = t => ({ t, p: interp(P.nh3, t, 1, 0, true), rl: interp(P.nh3, t, 2), rv: interp(P.nh3, t, 3, 0, true),
  hf: interp(P.nh3, t, 4), hg: interp(P.nh3, t, 5), sg: interp(P.nh3, t, 6),
  ml: interp(P.nh3, t, 7, 0, true), mv: interp(P.nh3, t, 8) });
function nh3T(p) {                                                     // saturation temperature, degF
  let lo = -60, hi = 140;
  for (let i = 0; i < 40; i++) { const m = (lo + hi) / 2; nh3(m).p < p ? lo = m : hi = m; }
  return (lo + hi) / 2;
}
function nh3v(p, sh) {                                                 // vapour at psia and degF superheat
  const ps = P.nh3p, ds = P.nh3d;
  let i = 1, j = 1;
  while (i < ps.length - 1 && ps[i] < p) i++;
  while (j < ds.length - 1 && ds[j] < sh) j++;
  const f = Math.log(p / ps[i - 1]) / Math.log(ps[i] / ps[i - 1]), g = (sh - ds[j - 1]) / (ds[j] - ds[j - 1]);
  const at = k => {
    const c = (a, b) => k === 2 ? P.nh3v[a][b][k] * ps[a] : P.nh3v[a][b][k];     // p*v is near linear
    return (1 - f) * ((1 - g) * c(i - 1, j - 1) + g * c(i - 1, j)) + f * ((1 - g) * c(i, j - 1) + g * c(i, j));
  };
  return { h: at(0), s: at(1), v: at(2) / p, t: nh3T(p) + sh };
}
function compress(p1, sh, p2, eff) {                                   // isentropic work and power per lb
  const a = nh3v(p1, sh);
  let lo = 0, hi = 400;
  for (let i = 0; i < 40; i++) { const m = (lo + hi) / 2; nh3v(p2, m).s < a.s ? lo = m : hi = m; }
  const b = nh3v(p2, lo), w = (b.h - a.h) / eff;
  return { h1: a.h, v1: a.v, h2: a.h + w, w, t2s: b.t };
}

// ---------- liquids ----------
const MILK = [[35, 64.5, .93, 3.3], [68, 64.2, .93, 2.0], [100, 63.7, .93, 1.3], [140, 63.0, .94, .8], [165, 62.5, .94, .65], [200, 61.6, .95, .5]];
// Dairy tables are typical values: degF, lb/ft3, Btu/lb-F, cP. Cream and mixes thin with shear, so viscosity is approximate.
const RAW = [[35, 64.5, .93, 3.0], [68, 64.2, .93, 1.9], [100, 63.7, .93, 1.25], [140, 63.0, .94, .8], [165, 62.5, .94, .65], [200, 61.6, .95, .5]];
const SKIM = [[35, 64.8, .95, 2.8], [68, 64.5, .95, 1.7], [100, 64.0, .95, 1.1], [140, 63.4, .96, .7], [165, 62.9, .96, .57], [200, 62.0, .96, .45]];
const TWO = [[35, 64.65, .94, 3.0], [68, 64.35, .94, 1.85], [100, 63.85, .94, 1.2], [140, 63.2, .95, .75], [165, 62.7, .95, .61], [200, 61.8, .955, .48]];
const CREAM = [[35, 62.9, .82, 35], [68, 62.0, .85, 15], [100, 61.2, .8, 8], [140, 60.2, .8, 5], [165, 59.6, .8, 4], [200, 58.6, .81, 3]];
const MIX = [[35, 68.7, .78, 200], [68, 68.3, .78, 80], [100, 67.6, .79, 40], [140, 66.7, .8, 20], [165, 66.1, .8, 14], [200, 65.2, .81, 10]];
const FLUIDS = { water: ['Water', P.water, 'Water and glycol'], pg30: ['30% propylene glycol', P.pg30, 'Water and glycol'], pg40: ['40% propylene glycol', P.pg40, 'Water and glycol'],
  pg50: ['50% propylene glycol', P.pg50, 'Water and glycol'], eg30: ['30% ethylene glycol', P.eg30, 'Water and glycol'],
  raw: ['Raw milk', RAW, 'Raw milk'], skim: ['Skim milk', SKIM, 'Finished product'], two: ['2% milk', TWO, 'Finished product'], milk: ['Whole milk', MILK, 'Finished product'], cream: ['Heavy cream, 40% fat', CREAM, 'Finished product'], mix: ['Ice cream mix', MIX, 'Finished product'],
  sugar: ['Liquid sugar', null, 'Sugar and slurry'], slurry: ['Slurry', null, 'Sugar and slurry'], custom: ['Other liquid', null, 'Other'] };
// Choice lists shared by every tool. setLiquids() refills them in place when the person adds a liquid of their own.
const LIQUIDS = [], LIQ_EQUIP = [], MINE = {};
function setLiquids(items = [], used = () => false) {
  Object.keys(MINE).forEach(k => delete MINE[k]); items.forEach(x => MINE['my-' + x.id] = x);
  const std = Object.entries(FLUIDS).map(([k, x]) => [k, x[0], x[2]]), mine = Object.entries(MINE).filter(([k, x]) => !x.del || used(k)).map(([k, x]) => [k, x.name, 'My liquids']);
  LIQUIDS.splice(0, LIQUIDS.length, ...std.slice(0, -1), ...mine, ...std.slice(-1));
  LIQ_EQUIP.splice(0, LIQ_EQUIP.length, ...std.slice(0, -1).map(([k, l, g]) => [k, k === 'sugar' ? 'Liquid sugar, 67.5 °Brix' : k === 'slurry' ? 'Slurry, 20% solids' : l, g]), ...mine);
}
setLiquids();
function sucrose(B, t) {                                               // degrees Brix, degF
  const c = (t - 32) / 1.8, w = u => interp(P.water, Math.max(u, 35), 1), x = B / (1900 - 18 * B), phi = (30 - c) / (91 + c);
  return { rho: (1 + B / (258.6 - B / 258.2 * 227.1)) * 62.32 * w(t) / w(68), cp: 1 - (.632 - .001 * c) * B / 100,
    mu: 10 ** (22.46 * x - .114 + phi * (1.1 + 43.1 * x ** 1.25)) };    // Mathlouthi and Genotelle
}
function liquid(id, t, c = {}) {
  const pv = interp(P.water, Math.max(t, 35), 4, 0, true), m = MINE[id];
  if (m) return { rho: m.sg * 62.37, cp: m.cp, mu: m.mu, pv: m.pv, ok: true };
  if (id === 'custom') return { rho: c.sg * 62.37, cp: c.cp, mu: c.mu, pv: c.pv ?? 0, ok: true };
  if (id === 'sugar') return { ...sucrose(c.brix ?? 67.5, t), pv, ok: t >= 32 && t <= 212 };
  if (id === 'slurry') { const s = (c.sol ?? 20) / 100, w = interp(P.water, Math.max(t, 35), 1); return { rho: 1 / (s / ((c.ssg ?? 1.5) * 62.37) + (1 - s) / w), cp: 1 - .65 * s, mu: c.smu ?? 50, pv, ok: t >= 32 }; }
  const r = FLUIDS[id][1];
  return { rho: interp(r, t, 1), cp: interp(r, t, 2), mu: interp(r, t, 3, 0, true), pv, ok: t >= r[0][0] - 3 && t <= r[r.length - 1][0] + 3 };
}
const steam = psia => ({ t: interp(P.steam, psia, 1), hf: interp(P.steam, psia, 2), hg: interp(P.steam, psia, 3),
  rv: interp(P.steam, psia, 4), mv: interp(P.steam, psia, 5), rl: interp(P.steam, psia, 6) });
const airMu = t => .0181 * ((t + 460) / 528) ** .7;

// ---------- pipe ----------
const zip = (n, d) => d.map((x, i) => [n[i], x]);
const NPS = [.5, .75, 1, 1.25, 1.5, 2, 2.5, 3, 4, 6, 8, 10, 12, 14, 16, 18, 20, 24];
const S40 = [.622, .824, 1.049, 1.38, 1.61, 2.067, 2.469, 3.068, 4.026, 6.065, 7.981, 10.02, 12, 13.25, 15.25, 17.25, 19.25, 23.25];
const S80 = [.546, .742, .957, 1.278, 1.5, 1.939, 2.323, 2.9, 3.826, 5.761, 7.625, 9.562, 11.374];
const PIPES = {
  s40: ['Steel, Sch 40 (Std from 12 in)', .00015, zip(NPS, S40)],
  s80: ['Steel, Sch 80', .00015, zip(NPS, S80)],
  s10: ['Stainless, Sch 10S', .00015, zip(NPS, [.674, .884, 1.097, 1.442, 1.682, 2.157, 2.635, 3.26, 4.26, 6.357, 8.329, 10.42, 12.39])],
  san: ['Sanitary tube (OD size)', .000005, zip([1, 1.5, 2, 2.5, 3, 4, 6], [.87, 1.37, 1.87, 2.37, 2.87, 3.834, 5.782])],
  cul: ['Copper tube, type L', .000005, zip([.5, .75, 1, 1.25, 1.5, 2, 2.5, 3, 4, 6], [.545, .785, 1.025, 1.265, 1.505, 1.985, 2.465, 2.945, 3.905, 5.845])],
  nh3: ['Steel, Sch 80 to 1½ in, Sch 40 above', .00015, zip(NPS, S80.slice(0, 5).concat(S40.slice(5)))]
};
function friction(Re, rr) {                                            // Churchill, all regimes, Darcy f
  const A = (2.457 * Math.log(1 / ((7 / Re) ** .9 + .27 * rr))) ** 16, B = (37530 / Re) ** 16;
  return 8 * ((8 / Re) ** 12 + 1 / (A + B) ** 1.5) ** (1 / 12);
}
function line(lbh, rho, mu, id, eps) {                                 // mass flow, lb/ft3, cP, inches -> ft/s, psi/100 ft
  const v = lbh / 3600 / rho / (PI / 4 * (id / 12) ** 2);
  const Re = rho * v * id / 12 / (mu * 6.7197e-4), f = friction(Re, eps / (id / 12));
  return { v, Re, f, dp: f * 1200 / id * rho * v * v / (2 * G * 144) };
}
function sizes(mat, calc, vMax, dMax) {                                // calc(id, eps) -> {v, drop}
  const [, eps, list] = PIPES[mat];
  const rows = list.map(([n, id]) => { const r = calc(id, eps); return { n, id, ...r, ok: r.v <= vMax && r.drop <= dMax }; });
  return { rows, best: rows.find(r => r.ok) };
}
const FIT = [['el', '90° elbows, long radius', 16], ['tee', 'Tees, branch flow', 60], ['bf', 'Butterfly valves', 45], ['chk', 'Check valves', 100], ['gl', 'Globe valves', 340]];

function pipe(v) {
  let lbh, rho, mu, pr;
  if (v.svc === 'liquid') { pr = liquid(v.fluid, v.temp, v); rho = pr.rho; mu = pr.mu; lbh = v.gpm * 8.0208 * rho; }
  else if (v.svc === 'steam') { pr = steam(v.psig + 14.696); rho = pr.rv; mu = pr.mv; lbh = v.lbh; }
  else { rho = (v.psig + 14.696) * 28.96 / (10.7316 * (v.temp + 459.67)); mu = airMu(v.temp); lbh = v.scfm * 60 * .0744; }
  const leq = id => v.len + FIT.reduce((s, [k, , ld]) => s + (v[k] || 0) * ld * id / 12, 0);
  const s = sizes(v.mat, (id, eps) => { const r = line(lbh, rho, mu, id, eps), L = leq(id); return { ...r, drop: r.dp, L, tot: r.dp * L / 100 }; }, v.vmax, v.dmax);
  return { ...s, lbh, rho, mu, pr, p1: v.psig + 14.696 };
}

// ---------- pump ----------
const MOTORS = [.5, .75, 1, 1.5, 2, 3, 5, 7.5, 10, 15, 20, 25, 30, 40, 50, 60, 75, 100, 125, 150, 200, 250, 300, 350, 400, 450, 500, 600, 700, 800, 900, 1000, 1250, 1500, 1750, 2000, 2500, 3000];
function pump(v) {
  const f = liquid(v.fluid, v.temp, v), eps = PIPES[v.mat][1], idOf = n => (PIPES[v.mat][2].find(x => x[0] === +n) || PIPES[v.mat][2][0])[1];
  const psi2ft = 144 / f.rho, ds = idOf(v.sSize), dd = idOf(v.dSize);
  const leg = (q, d, L, el, val) => { const r = line(q * 8.0208 * f.rho, f.rho, f.mu, d, eps), le = L + (el * 16 + val * 45) * d / 12; return { ...r, h: r.dp * le / 100 * psi2ft }; };
  const stat = v.zd - v.zs + (v.pd - v.ps) * psi2ft;
  const at = q => {
    if (q <= 0) return { h: stat };
    const s = leg(q, ds, v.sLen, v.sEl, v.sVal), d = leg(q, dd, v.dLen, v.dEl, v.dVal), eq = v.eq * (q / v.gpm) ** 2 * psi2ft;
    return { s, d, eq, h: stat + s.h + d.h + eq };
  };
  const o = at(v.gpm), tdh = o.h * (1 + v.margin / 100);
  const npsha = (atm(v.elev) + v.ps - f.pv) * psi2ft + v.zs - o.s.h;
  const whp = v.gpm * tdh * f.rho / 62.37 / 3960, bhp = whp / (v.eff / 100);
  return { f, stat, ...o, tdh, npsha, whp, bhp, motor: pick(MOTORS, bhp * 1.15), psi: tdh / psi2ft,
    curve: Array.from({ length: 25 }, (_, i) => { const q = v.gpm * 1.4 * i / 24; return [q, at(q).h * (1 + v.margin / 100)]; }) };
}

function pumpPower(v) {                                                // head already known
  const f = liquid(v.fluid, v.temp, v), whp = v.gpm * v.head * f.rho / 62.37 / 3960, bhp = whp / (v.eff / 100);
  return { f, whp, bhp, motor: pick(MOTORS, bhp * 1.15), psi: v.head * f.rho / 144 };
}

// ---------- heat exchanger ----------
function shellF(R, P, n) {                                             // LMTD correction, n one-pass shells in series
  const eq = Math.abs(R - 1) < 1e-3, E = ((1 - P * R) / (1 - P)) ** (1 / n), p = eq ? P / (n - P * (n - 1)) : (E - 1) / (E - R), S = Math.sqrt(R * R + 1);
  const a = 2 - p * (R + 1 - S), b = 2 - p * (R + 1 + S);
  return b <= 0 ? NaN : eq ? (S * p / (1 - p)) / Math.log(a / b) : S / (R - 1) * Math.log((1 - p) / (1 - p * R)) / Math.log(a / b);
}
function hx(v) {
  const err = m => ({ err: m }), steamHot = v.hf === 'steam', evap = v.cf === 'nh3', cu = () => v;
  let h1 = v.h1, h2 = v.h2, c1 = v.c1, c2 = v.c2, Q, st, am;
  if (steamHot) { st = steam(v.hp + 14.696); h1 = h2 = st.t; }
  if (evap) { am = nh3(v.ct); c1 = c2 = v.ct; }
  if (steamHot && evap) return err('Pick a liquid for at least one side.');
  let solve = steamHot ? (v.solve === 'c2' ? 'c2' : 'x') : evap ? (v.solve === 'h2' ? 'h2' : 'x') : v.solve;
  // capacity rate, Btu/h-F, with properties at mean temperature
  const C = (id, gpm, a, b) => { const p = liquid(id, (a + b) / 2, cu()); return gpm * 8.0208 * p.rho * p.cp; };
  let hg = v.hg, cg = v.cg;
  if (steamHot || evap) {
    if (solve === 'c2' || solve === 'h2') return err('With steam or evaporating ammonia, enter both temperatures of the liquid side.');
    if (steamHot) Q = C(v.cf, cg, c1, c2) * (c2 - c1); else Q = C(v.hf, hg, h1, h2) * (h1 - h2);
  } else if (solve === 'c2' || solve === 'cg') {
    Q = C(v.hf, hg, h1, h2) * (h1 - h2);
    if (solve === 'c2') { c2 = c1; for (let i = 0; i < 30; i++) c2 = c1 + Q / C(v.cf, cg, c1, Math.min(c2, 280)); }
    else cg = Q / (C(v.cf, 1, c1, c2) * (c2 - c1));
  } else {
    Q = C(v.cf, cg, c1, c2) * (c2 - c1);
    if (solve === 'h2') { h2 = h1; for (let i = 0; i < 30; i++) h2 = h1 - Q / C(v.hf, hg, h1, Math.max(h2, -20)); }
    else hg = Q / (C(v.hf, 1, h1, h2) * (h1 - h2));
  }
  if (!(Q > 0) || !isFinite(Q)) return err('The temperatures do not transfer heat: hot must cool down and cold must warm up.');
  const d1 = h1 - c2, d2 = h2 - c1;
  if (d1 <= 0 || d2 <= 0) return err(`Temperature cross: the ${d1 <= 0 ? 'cold outlet would be at or above the hot inlet' : 'hot outlet would be at or below the cold inlet'}. Raise a flow or relax a temperature.`);
  const lmtd = Math.abs(d1 - d2) < .01 ? (d1 + d2) / 2 : (d1 - d2) / Math.log(d1 / d2);
  let F = 1, shells = 1;
  if (v.type === 'st' && !steamHot && !evap) {                          // even tube passes; adds shells in series until F reaches 0.8
    const R = (h1 - h2) / (c2 - c1), p = (c2 - c1) / (h1 - c1);
    for (shells = 1; shells <= 8; shells++) { F = shellF(R, p, shells); if (F >= .8) break; }
    if (shells > 8) return err('Outlet temperatures are too close for shell and tube, even with 8 shells in series. Use a plate unit or relax a temperature.');
  }
  const area = Q / (v.U * F * lmtd) * (1 + v.over / 100);
  return { Q, h1, h2, c1, c2, hg, cg, lmtd, F, shells, area, plates: Math.ceil(area / v.plate) + 2, app: Math.min(d1, d2),
    ntu: Math.max(h1 - h2, c2 - c1) / (F * lmtd), visc: Math.max(steamHot ? 0 : liquid(v.hf, (h1 + h2) / 2, v).mu, evap ? 0 : liquid(v.cf, (c1 + c2) / 2, v).mu), stLb: st && Q / (st.hg - st.hf), tr: Q / 12000, nhLb: am && Q / (am.hg - am.hf), am };
}

// Plate unit with a regeneration section: product leaving warms (or cools) product coming in, and the
// heating and cooling sections do the rest. use: 'htst' (heat then cool), 'heat' or 'cool'.
function hxRegen(v) {
  const on = v.rg === 'yes', x = on ? v.reg / 100 : 0, over = 1 + v.over / 100, secs = [];
  const htst = v.use === 'htst', heat = v.use === 'heat';
  const f = htst ? v.pf : heat ? v.cf : v.hf, q = htst ? v.pg : heat ? v.cg : v.hg, a = htst ? v.pa : heat ? v.c1 : v.h1, b = htst ? v.pb : heat ? v.c2 : v.h2;
  if ((htst || heat) && b <= a) return { err: 'The product must leave the heating section warmer than it came in.' };
  if (!htst && !heat && b >= a) return { err: 'The product must leave the cooling section colder than it came in.' };
  const p = liquid(f, (a + b) / 2, v), C = q * 8.0208 * p.rho * p.cp, D = Math.abs(b - a), t1 = a + x * (b - a), t2 = b - x * (b - a);
  const add = (name, r, from, to) => { if (r.err) return { err: `${name}: ${r.err}` }; secs.push({ name, Q: r.Q, area: r.area, n: Math.ceil(r.area / v.plate), from, to, r }); };
  if (on) { const Q = C * D * x, dt = (1 - x) * D; secs.push({ name: 'Regeneration', Q, area: Q / (v.Ur * dt) * over, n: Math.ceil(Q / (v.Ur * dt) * over / v.plate), from: a, to: t1, dt }); }
  const base = { ...v, type: 'phe' };
  let e;
  if (htst) {
    e = add('Heating', hx({ ...base, U: v.Uh, hf: v.mh, hg: v.mhg, h1: v.mht, hp: v.mhp, cf: f, cg: q, c1: t1, c2: b, solve: v.mh === 'steam' ? 'x' : 'h2' }), t1, b); if (e) return e;
    if (v.pc >= t2) return { err: `Regeneration already brings the product down to ${t2.toFixed(0)} °F. Lower the final temperature or the regeneration.` };
    e = add('Cooling', hx({ ...base, U: v.Uc, hf: f, hg: q, h1: t2, h2: v.pc, cf: v.mc, cg: v.mcg, c1: v.mct, ct: v.mct, solve: v.mc === 'nh3' ? 'x' : 'c2' }), t2, v.pc); if (e) return e;
  } else {
    e = heat ? add('Heating', hx({ ...base, c1: t1 }), t1, b) : add('Cooling', hx({ ...base, h1: t1 }), t1, b); if (e) return e;
  }
  const sec = n => secs.find(z => z.name === n), out = htst ? v.pc : t2;
  // holding tube: length of the chosen sanitary tube that holds the product for the time entered
  const tube = htst && PIPES.san[2].find(z => z[0] === +v.ht), hold = tube && q / 7.4805 / 60 * v.hs / (PI / 4 * (tube[1] / 12) ** 2);
  return { secs, sec, x, f, q, a, b, t1, t2, out, D, p, hold, area: secs.reduce((z, i) => z + i.area, 0), plates: secs.reduce((z, i) => z + i.n, 0) + 2 };
}

// ---------- boiler ----------
const BOILERS = [10, 15, 20, 30, 40, 50, 60, 70, 80, 100, 125, 150, 200, 250, 300, 350, 400, 500, 600, 700, 800, 900, 1000, 1200, 1500, 1800, 2000, 2200, 2500];
function boiler(v) {
  const st = steam(v.psig + 14.696), hfg = st.hg - st.hf;
  const loads = v.rows.map(r => { const mbh = (r.kind === 'liq' ? r.qty * 8.0208 * 62.0 * r.dt : r.kind === 'mbh' ? r.qty * 1000 : r.qty * hfg) * r.use / 100; return { ...r, btu: mbh, lb: mbh / hfg }; });
  const proc = loads.reduce((s, r) => s + r.lb, 0), net = proc * (1 + v.loss / 100) * (1 + v.grow / 100);
  // deaerator steam: heats returned condensate and make-up to feedwater temperature
  const bd = v.bd / 100, hfw = v.tfw - 32, hmix = v.ret / 100 * (v.tret - 32) + (1 - v.ret / 100) * (v.tmu - 32);
  // Water balance: feedwater = gross/(1-bd); return is a share of net steam.
  let gross = net, fw = 0, mu = 0, da = 0;
  for (let i = 0; i < 60; i++) {
    fw = gross / (1 - bd); const back = net * v.ret / 100;
    mu = Math.max(fw - back - da, 0);
    da = Math.max((back * (v.tfw - v.tret) + mu * (v.tfw - v.tmu)) / (st.hg - hfw), 0);
    gross = net + da;
  }
  const out = gross * (st.hg - hfw) + fw * bd * (st.hf - hfw), bhp = out / 33475, each = bhp / v.n;
  return { st, loads, proc, net, da, gross, fw, mu, bdlb: fw * bd, out, bhp, each, size: pick(BOILERS, each), fuel: out / (v.eff / 100),
    fwgpm: fw / 500 * 1.03, mugpm: mu / 500, tank: fw / 500 * 10,
    head: sizes('s40', (id, e) => { const r = line(gross, st.rv, st.mv, id, e); return { ...r, drop: r.dp }; }, 100, 1).best, hmix };
}

// ---------- compressed air ----------
const TANKS = [60, 80, 120, 200, 240, 400, 660, 1060, 1550, 2200, 3000, 3800, 5000, 7500, 10000];
function air(v) {
  const pa = atm(v.elev), pv = interp(P.water, Math.max(v.tin, 35), 4, 0, true) * v.rh / 100;
  const avg = v.rows.reduce((s, r) => s + r.scfm * r.n * r.use / 100, 0), conn = v.rows.reduce((s, r) => s + r.scfm * r.n, 0);
  const demand = avg * (1 + v.grow / 100) / (1 - v.leak / 100), acfm = demand * 14.5 / (pa - pv) * (v.tin + 459.67) / 527.67;
  const ps = v.psig + v.trt, r = (ps + pa) / pa;
  const bhp = pa * 144 * acfm / 33000 * 3.5 * (r ** (1 / 3.5) - 1) / (v.eff / 100);
  const gal = v.sec / 60 * v.ev * pa / v.dp * 7.4805;
  const rho = (v.psig + pa) * 28.96 / (10.7316 * 559.67);
  return { avg, conn, demand, leak: demand * v.leak / 100, acfm, bhp, each: bhp / v.n, motor: pick(MOTORS, bhp / v.n * 1.05), acEach: acfm / v.n, ps, r, gal, tank: pick(TANKS, gal),
    kw: bhp * .7457 / .94, cost: bhp * .7457 / .94 * v.hrs * v.kwh, spec: bhp * .7457 / .94 / acfm * 100,
    head: sizes('s40', (id, e) => { const q = line(demand * 60 * .0744, rho, airMu(100), id, e); return { ...q, drop: q.dp }; }, 25, .5).best };
}

// ---------- ammonia compressors ----------
// Cooler or freezer room, Btu/h. a: floor ft², cf: volume ft³ (0 = assume a 20 ft ceiling), t: room °F, o: °F around it, d: door traffic
const airH = (t, rh) => { const c = (t - 32) / 1.8, p = .088649 * Math.exp((c < 0 ? 22.587 : 17.502) * c / ((c < 0 ? 273.86 : 240.97) + c)) * rh, w = .622 * p / (14.696 - p); return .24 * t + w * (1061 + .444 * t); };
const TRAFFIC = { lo: [.6, .5], mid: [1, 1.5], hi: [2, 4] };              // multiplier on air changes; lift trucks and people, Btu/h per ft²
function room(a, cf, t, o, d) {
  const V = cf || a * 20, H = V / a, [ax, trucks] = TRAFFIC[d], dt = o - t;
  const shell = (4 * Math.sqrt(a) * H / 30 + a / 35) * dt + a / 20 * Math.max(60 - t, 0);
  const ach = Math.max(17.5 * (V / 1000) ** -.55, 1) * ax;         // air changes a day
  const air = V * ach / 24 * .075 * 530 / (460 + t) * Math.max(airH(o, .5) - airH(t, .85), 0);
  const inside = a * (3.412 + trucks), sum = shell + air + inside, fans = sum * .15;  // 1 W/ft² of lights; fans and defrost
  return { V, H, ach, shell, air, inside, fans, tr: (sum + fans) * 24 / 20 / 12000 };  // equipment runs 20 h a day
}

// Storage tank, Btu/h for one tank. a: fill temperature (null = already cold), b: holding, h: hours to cool, o: °F around it
function tank(f, gal, a, b, h, o, ins, c) {
  const p = liquid(f, a == null ? b : (a + b) / 2, c), D = (2 * gal / 7.4805 / PI) ** (1 / 3), area = 2.5 * PI * D * D;   // upright, twice as tall as wide
  const gain = area * (ins === 'yes' ? .08 : 1.6) * Math.max(o - b, 0), agit = gal / 10000 * 2544.4;                       // 1 hp of agitation per 10,000 gal
  const pull = a == null ? 0 : gal / 7.4805 * p.rho * p.cp * (a - b) / h;
  return { D, area, gain, agit, pull, tr: (gain + agit + pull) / 12000 };
}
// Glycol loop that carries tr to the ammonia chiller; its pump and piping heat end up there too
function glycol(v, tr) {
  const p = liquid(v.gf, (v.gs + v.gr) / 2), gpm = tr * 12000 / (8.0208 * p.rho * p.cp * (v.gr - v.gs)), bhp = gpm * v.gh * p.rho / 62.37 / 3960 / (v.ge / 100);
  const pump = bhp * 2544.4 / 12000, pipe = tr * v.gp / 100;
  return { gpm, bhp, pump, pipe, load: tr, tr: tr + pump + pipe, motor: pick(MOTORS, bhp * 1.1) };
}

// Whole glycol system. v adds: th ammonia °F, U, over, nc chillers, np/nsb pumps, mat, len, vmax, dmax, dp equipment psi, min tank minutes, pct; loads: [{name, tr, n}]
function glycolSys(v, tr) {
  const g = glycol(v, tr), p = liquid(v.gf, (v.gs + v.gr) / 2), tin = v.gs + (v.gr - v.gs) * g.tr / tr;       // pump and pipe heat arrive with the return
  const a = tin - v.th, b = v.gs - v.th, lmtd = (a - b) / Math.log(a / b), area = g.tr * 12000 / (v.U * lmtd) * (1 + v.over / 100);
  const all = gpm => sizes(v.mat, (id, eps) => { const r = line(gpm * 8.0208 * p.rho, p.rho, p.mu, id, eps); return { ...r, drop: r.dp }; }, v.vmax, v.dmax), size = gpm => all(gpm).best;
  const m = all(g.gpm), main = +v.size ? m.rows.find(x => x.n === +v.size) : m.best, head = main && (main.dp * v.len / 100 + v.dp) * 144 / p.rho;
  const work = g.gpm * v.min, tank = work / .75, inPipe = main ? PI / 4 * (main.id / 12) ** 2 * v.len * 7.4805 : 0, fill = (work + inPipe) * 1.1;
  const each = g.bhp / v.np;
  return { ...g, tin, lmtd, area, areaEach: area / v.nc, gpmEach: g.gpm / v.np, bhpEach: each, motorEach: pick(MOTORS, each * 1.1), main, mainAuto: m.best, head, work, tank, inPipe, fill, conc: fill * v.pct / 100,
    branches: (v.loads || []).map(l => { const q = g.gpm * l.tr / tr / Math.max(l.n || 1, 1); return { ...l, gpm: q, line: size(q) }; }) };
}

function comp(v) {
  const c = nh3(v.tc), pc = c.p, eff = v.eff / 100, stages = [];
  const Q = l => v.rows.filter(r => r.lvl === l).reduce((s, r) => s + r.tr * r.use / 100, 0) * (1 + v.grow / 100);
  const QL = Q('lo'), QH = Q('hi'), lo = nh3(v.tl), hi = nh3(v.th), two = v.arr === 'two' && QL > 0;
  const mk = (name, tr, m, ts, p2, n) => {                              // m lb/min
    const ps = nh3(ts - v.sl).p, k = compress(ps, v.sh, p2, eff), bhp = m * k.w / 42.416;
    const s = { name, tr, m, ts, ps, p2, cfm: m * k.v1, swept: m * k.v1 / (v.ve / 100), bhp, ratio: p2 / ps, n, each: bhp / n, motor: pick(MOTORS, bhp / n * 1.1), k, bt: tr ? bhp / tr : 0 };
    stages.push(s); return s;
  };
  let thr = 0;
  if (two) {
    const m1 = QL * 200 / (lo.hg - hi.hf), a = mk('Booster', QL, m1, v.tl, nh3(v.th + v.sl).p, v.nl);
    const heat = QL * 200 + a.bhp * 42.416 + QH * 200;                 // everything the high stage must lift, Btu/min
    mk('High stage', heat / 200, heat / (hi.hg - c.hf), v.th, pc, v.nh);
  } else {
    if (QL) mk('Low suction', QL, QL * 200 / (lo.hg - c.hf), v.tl, pc, v.nl);
    if (QH) mk('High suction', QH, QH * 200 / (hi.hg - c.hf), v.th, pc, v.nh);
  }
  const bhp = stages.reduce((s, x) => s + x.bhp, 0);
  thr = (QL + QH) * 12000 + bhp * 2544.4;
  return { QL, QH, two, stages, bhp, thr, tr: QL + QH, cop: (QL + QH) * 12000 / (bhp * 2544.4), pc, lo, hi, c };
}

// ---------- evaporative condenser ----------
function hsat(t) {                                                     // saturated air enthalpy, Btu/lb dry air, sea level
  const pw = interp(P.water, t, 4, 0, true), W = .62198 * pw / (14.696 - pw);
  return .24 * t + W * (1061 + .444 * t);
}
const hrf = (tc, wb) => (hsat(96.3) - hsat(78)) / (hsat(tc) - hsat(wb));
function cond(v) {
  const f = v.hrf > 0 ? v.hrf : hrf(v.tc, v.wb), need = v.thr * 1000 * (1 + v.over / 100), base = need * f;
  const evap = v.thr * 1000 / 1045 / 500, bleed = evap / (v.coc - 1);
  return { f, need, base, tons: base / 14700, each: base / v.n, evap, bleed, mu: evap + bleed, c: nh3(v.tc), app: v.tc - v.wb,
    lb: v.thr * 1000 / (nh3v(nh3(v.tc).p, 80).h - nh3(v.tc).hf) / 60,
    alt: [80, 85, 90, 95, 100, 105].filter(t => t >= v.wb + 5).map(t => ({ t, f: hrf(t, v.wb), base: need * hrf(t, v.wb), p: nh3(t).p })) };
}

// ---------- ammonia vessels ----------
const DIAS = [16, 20, 24, 30, 36, 42, 48, 54, 60, 66, 72, 78, 84, 90, 96, 102, 108, 114, 120, 126, 132, 138, 144];
function vessel(v) {
  if (v.kind === 'hpr') {
    const rl = nh3(v.tr).rl, vol = v.lb / rl / (v.fill / 100);
    const d = pick(DIAS, (4 * vol / PI / v.ld) ** (1 / 3) * 12);
    if (!d) return { err: 'Larger than one 144 in vessel. Split the charge between receivers.' };
    const L = Math.max(Math.ceil(vol / (PI / 4 * (d / 12) ** 2) * 2) / 2, 1);
    return { hpr: true, vol, rl, d, L, relief: .5 * d / 12 * L, gal: vol * 7.4805 };
  }
  const s = nh3(v.t), feed = nh3(v.tf), m = v.tr_ * 200 / (s.hg - feed.hf), cfm = m / s.rv;   // vapour incl. flash gas
  const vs = v.K * Math.sqrt((s.rl - s.rv) / s.rv) * 60;                                    // ft/min
  const evap = v.tr_ * 200 / (s.hg - s.hf), gpm = v.kind === 'rec' ? evap * v.n / s.rl * 7.4805 : 0;
  const ball = (v.kind === 'rec' ? gpm : m / s.rl * 7.4805) * v.min / 7.4805;               // ft3
  const base = { s, m, cfm, vs, evap, gpm, ball };
  if (v.ori === 'v') {
    const dmin = Math.sqrt(4 * cfm / vs / PI) * 12, d = DIAS.find(x => x >= dmin && (ball + v.surge) / (PI / 4 * (x / 12) ** 2) <= v.hmax);
    if (!d) return { err: 'Larger than one 144 in vertical vessel. Use a horizontal vessel or split the load.' };
    const A = PI / 4 * (d / 12) ** 2, low = 1.5, hb = ball / A, hs = v.surge / A, sep = v.sep / 12, top = 1;
    const L = Math.ceil((low + hb + hs + sep + top) * 2) / 2;
    return { ...base, dmin, d, L, hb, hs, sep, low, top, va: cfm / A, use: cfm / A / vs, relief: .5 * d / 12 * L, vol: A * L };
  }
  for (const d of DIAS) {                                              // horizontal: vapour space above high level
    const D = d / 12, R = D / 2, hl = D * v.lvl / 100, al = R * R * Math.acos((R - hl) / R) - (R - hl) * Math.sqrt(2 * R * hl - hl * hl), av = PI * R * R - al, drop = D - hl;
    // Travel is limited to 5 times the fall so long vessels are not credited with very high axial velocity.
    const wet = (ball + v.surge) / .9 / al;                            // 10 % of the liquid space stays as heel
    let L = Math.max(D * 2, wet);
    const need = cfm / av * drop / vs; if (need > L) L = need;
    if (cfm / av > 5 * vs || L > v.ld * D) continue;
    L = Math.ceil(L * 2) / 2;
    return { ...base, d, L, hor: true, hl, va: cfm / av, allow: Math.min(vs * L / drop, 5 * vs), use: cfm / av / Math.min(vs * L / drop, 5 * vs), relief: .5 * D * L, vol: PI * R * R * L, gov: wet >= need ? 'liquid volume' : 'droplet separation' };
  }
  return { err: 'Larger than one 144 in vessel at this length limit. Split the load or allow a longer vessel.' };
}

// ---------- ammonia lines ----------
const NLINES = {                                                       // label, max ft/s, max drop per 100 ft, drop unit
  suc: ['Dry suction', 65, .5, 'F'], wet: ['Wet return (overfeed)', 50, .5, 'F'], dis: ['Discharge / hot gas', 75, .5, 'F'],
  liq: ['High-pressure liquid', 5, 2, 'psi'], drn: ['Condenser drain', 1.67, .5, 'psi'], pum: ['Pumped liquid supply', 5, 2, 'psi'] };
function nline(v) {
  const U = NLINES[v.kind][3], feed = nh3(v.tf), s = nh3(v.kind === 'dis' || v.kind === 'liq' || v.kind === 'drn' ? v.tc : v.ts), ev = nh3(v.ts);
  const Q = v.tr * 12000;
  let lbh, rho, mu, x, two;
  if (v.kind === 'suc') { lbh = Q / (ev.hg - feed.hf); const q = nh3v(ev.p, v.sh); rho = 1 / q.v; mu = ev.mv * (1 + v.sh / 460) ** .9; }
  else if (v.kind === 'dis') { lbh = Q / (ev.hg - feed.hf); rho = 1 / nh3v(s.p, Math.max(v.td - v.tc, 0)).v; mu = s.mv * ((v.td + 460) / (v.tc + 460)) ** .9; }
  else if (v.kind === 'liq' || v.kind === 'drn') { lbh = Q / (ev.hg - feed.hf); rho = s.rl; mu = s.ml; }
  else { lbh = Q / (ev.hg - ev.hf) * v.n; if (v.kind === 'pum') { rho = ev.rl; mu = ev.ml; } else { two = true; x = 1 / v.n; rho = 1 / (x / ev.rv + (1 - x) / ev.rl); mu = ev.mv; } }
  const calc = (id, eps) => {
    let r;
    if (two) {                                                          // Mueller-Steinhagen & Heck
      const A = line(lbh, ev.rl, ev.ml, id, eps).dp, B = line(lbh, ev.rv, ev.mv, id, eps).dp;
      r = { v: lbh / 3600 / rho / (PI / 4 * (id / 12) ** 2), dp: (A + 2 * (B - A) * x) * (1 - x) ** (1 / 3) + B * x ** 3 };
    } else r = line(lbh, rho, mu, id, eps);
    const dt = s.t - nh3T(Math.max(s.p - r.dp, 5.54)), tot = r.dp * v.len / 100;
    return { ...r, dt, tot, totF: s.t - nh3T(Math.max(s.p - tot, 5.54)), drop: U === 'F' ? dt : r.dp };
  };
  return { ...sizes('nh3', calc, v.vmax, v.dmax), lbh, rho, s, U, x, gpm: lbh / rho / 8.0208, cfm: lbh / rho / 60 };
}

// ---------- control valves ----------
const zc = o => Object.entries(o).map(([k, x]) => [+k, x]).sort((a, b) => a[0] - b[0]);
const VALVES = {                                                       // label, FL, xT, typical full-open Cv by size, travel curve, group. Not from one maker.
  globe: ['Globe, equal percentage', .9, .7, zc({ .5: 4, .75: 8, 1: 15, 1.5: 34, 2: 58, 2.5: 95, 3: 135, 4: 220, 6: 400, 8: 800 }), 'eq', 'Globe and angle'],
  globel: ['Globe, linear', .9, .7, zc({ .5: 4.5, .75: 9, 1: 17, 1.5: 38, 2: 65, 2.5: 105, 3: 145, 4: 235, 6: 430, 8: 850 }), 'lin', 'Globe and angle'],
  angle: ['Angle, equal percentage', .9, .72, zc({ 1: 17, 1.5: 38, 2: 65, 3: 150, 4: 240, 6: 450, 8: 880 }), 'eq', 'Globe and angle'],
  trim: ['Globe, low-noise or anti-cavitation trim', .97, .8, zc({ 1: 7, 1.5: 17, 2: 30, 3: 70, 4: 120, 6: 250, 8: 450 }), 'lin', 'Globe and angle'],
  needle: ['Needle, small flows', .95, .8, zc({ .5: .8, .75: 1.8, 1: 3 }), 'lin', 'Globe and angle'],
  vball: ['Segmented (V-port) ball', .75, .4, zc({ 1: 25, 1.5: 75, 2: 140, 3: 320, 4: 550, 6: 1100, 8: 1900 }), 'eq', 'Rotary'],
  ball: ['Full-port ball', .74, .15, zc({ .5: 20, .75: 45, 1: 85, 1.5: 230, 2: 420, 3: 1100, 4: 2100, 6: 5000, 8: 9500 }), 'eq', 'Rotary'],
  plug: ['Eccentric plug', .85, .6, zc({ 1: 14, 1.5: 30, 2: 50, 3: 115, 4: 195, 6: 400, 8: 750 }), 'lin', 'Rotary'],
  bfly: ['Butterfly, standard', .65, .35, zc({ 2: 90, 3: 230, 4: 450, 6: 1100, 8: 2000, 10: 3200, 12: 4600 }), 'eq', 'Rotary'],
  hpbf: ['Butterfly, high performance', .67, .35, zc({ 3: 190, 4: 380, 6: 900, 8: 1750, 10: 2900, 12: 4200 }), 'eq', 'Rotary'],
  sseat: ['Sanitary seat, control plug', .9, .7, zc({ 1: 12, 1.5: 30, 2: 55, 2.5: 90, 3: 130, 4: 220 }), 'eq', 'Sanitary'],
  sdia: ['Sanitary diaphragm, weir', .8, .5, zc({ .5: 3, .75: 6, 1: 12, 1.5: 30, 2: 55, 2.5: 80, 3: 120, 4: 210 }), 'lin', 'Sanitary'],
  sbf: ['Sanitary butterfly', .65, .35, zc({ 1: 20, 1.5: 55, 2: 110, 2.5: 190, 3: 290, 4: 550 }), 'eq', 'Sanitary'],
  pinch: ['Pinch, for slurry', .7, .3, zc({ 1: 20, 1.5: 55, 2: 105, 3: 260, 4: 480, 6: 1150 }), 'eq', 'Slurry'] };
const valveData = v => v.style === 'own' ? ['', v.oFL, v.oxT, [[+v.osize, v.ocv]], v.ochar] : VALVES[v.style];
// Pressure left for a control valve in a pumped liquid system, psi
function valveDrop(v) {
  const k = liquid(v.fluid, v.temp, v).rho / 144, lift = v.hz * k, loss = v.pl + v.el, rest = v.pe + lift + loss;
  const dp = v.pm === 'design' ? Math.max(loss * v.sh / (100 - v.sh), 5) : v.hd * k - rest;
  if (dp <= 0) return { err: `The pump makes ${(v.hd * k).toFixed(1)} psi but the system needs ${rest.toFixed(1)} psi before the valve gets any. Use more pump head or cut the losses.` };
  return { k, lift, loss, dp, pump: rest + dp, ft: (rest + dp) / k, share: dp / (dp + loss) * 100 };
}

function valve(v) {
  const [, FL, xT, list, curve] = valveData(v), p1 = v.p1 + 14.696, p2 = v.p2 + 14.696, dp = p1 - p2;
  if (dp <= 0) return { err: 'Outlet pressure must be below inlet pressure.' };
  let cv, choked, flash, cav, rho1, rho2, lbh, pv, dpm, x;
  if (v.svc === 'liquid' || v.svc === 'nh3l') {
    let pcr, gpm;
    if (v.svc === 'liquid') { const f = liquid(v.fluid, v.temp, v); rho1 = f.rho; pv = f.pv; pcr = 3200; gpm = v.gpm; }
    else {
      const s = nh3(v.temp); rho1 = s.rl; pv = s.p; pcr = 1644;
      if (p1 < pv - .3) return { err: `At ${v.temp} °F ammonia boils below ${(pv - 14.696).toFixed(0)} psig, so the inlet would not be liquid. Raise inlet pressure or lower the temperature.` };
      const e = nh3(nh3T(p2)); gpm = v.tr * 12000 / (e.hg - s.hf) / rho1 / 8.0208;
    }
    if (pv >= p1 + .3) return { err: 'The liquid would already be boiling at the valve inlet.' };
    dpm = Math.max(FL * FL * (p1 - (.96 - .28 * Math.sqrt(pv / pcr)) * pv), .01);
    choked = dp >= dpm; flash = p2 < pv; cav = !flash && dp > .7 * dpm;
    cv = gpm * Math.sqrt(rho1 / 62.37 / Math.min(dp, dpm)); lbh = gpm * 8.0208 * rho1; rho2 = flash ? null : rho1;
  } else {
    let k;
    if (v.svc === 'steam') { rho1 = steam(p1).rv; k = 1.3; lbh = v.lbh; }
    else if (v.svc === 'air') { rho1 = p1 * 28.96 / (10.7316 * (v.temp + 459.67)); k = 1.4; lbh = v.scfm * 60 * .0744; }
    else { rho1 = 1 / nh3v(p1, Math.max(v.temp - nh3T(p1), 0)).v; k = 1.31; lbh = v.lbh; }
    const xc = k / 1.4 * xT; x = dp / p1; choked = x >= xc; const xe = Math.min(x, xc);
    cv = lbh / (63.3 * (1 - xe / (3 * xc)) * Math.sqrt(xe * p1 * rho1)); rho2 = rho1 * p2 / p1; dpm = xc * p1;
  }
  const trav = (c, max) => c >= max ? 100 : Math.max(100 * (curve === 'lin' ? (c / max - .02) / .98 : 1 + Math.log(c / max) / Math.log(50)), 0);
  const rows = list.map(([n, c]) => { const t = trav(cv, c), lo = trav(cv * v.turn / 100, c), id = PIPES.s40[2].find(z => z[0] === n)[1];
    return { n, c, t, lo, over: cv > c, vel: rho2 ? lbh / 3600 / rho2 / (PI / 4 * (id / 12) ** 2) : null, ok: cv <= c && t <= 85 }; });
  return { cv, choked, flash, cav, dp, dpm, x, lbh, rho1, pv, rows, best: rows.find(r => r.ok) };
}

// ---------- electrical load (NEC three-phase method) ----------
// Motor full-load current, NEC Table 430.250 [hp, 208 V, 230 V, 460 V, 575 V]
const FLC = [[.5, 2.4, 2.2, 1.1, .9], [.75, 3.5, 3.2, 1.6, 1.3], [1, 4.6, 4.2, 2.1, 1.7], [1.5, 6.6, 6, 3, 2.4], [2, 7.5, 6.8, 3.4, 2.7], [3, 10.6, 9.6, 4.8, 3.9], [5, 16.7, 15.2, 7.6, 6.1], [7.5, 24.2, 22, 11, 9], [10, 30.8, 28, 14, 11], [15, 46.2, 42, 21, 17], [20, 59.4, 54, 27, 22], [25, 74.8, 68, 34, 27], [30, 88, 80, 40, 32], [40, 114, 104, 52, 41], [50, 143, 130, 65, 52], [60, 169, 154, 77, 62], [75, 211, 192, 96, 77], [100, 273, 248, 124, 99], [125, 343, 312, 156, 125], [150, 396, 360, 180, 144], [200, 528, 480, 240, 192], [250, 0, 0, 302, 242], [300, 0, 0, 361, 289], [350, 0, 0, 414, 336], [400, 0, 0, 477, 382], [450, 0, 0, 515, 412], [500, 0, 0, 590, 472]];
const VOLTS = { 208: [1, 208], 240: [2, 230], 480: [3, 460], 600: [4, 575] };
function flc(hp, sys) {
  const [c, vm] = VOLTS[sys], row = FLC.find(r => r[0] >= hp - 1e-9);
  return row && row[c] ? row[c] : hp * 746 / (Math.sqrt(3) * vm * .94 * .85);   // beyond the table: from efficiency and power factor
}
// Copper, 75 degC, NEC Table 310.16; R and X ohm/1000 ft in steel conduit, Chapter 9 Table 9
const WIRE = [['14 AWG', 20, 3.1, .073], ['12 AWG', 25, 2, .068], ['10 AWG', 35, 1.2, .063], ['8 AWG', 50, .78, .065], ['6 AWG', 65, .49, .064], ['4 AWG', 85, .31, .06], ['3 AWG', 100, .25, .059], ['2 AWG', 115, .2, .057], ['1 AWG', 130, .16, .057], ['1/0', 150, .12, .055], ['2/0', 175, .1, .054], ['3/0', 200, .079, .052], ['4/0', 230, .063, .051], ['250 kcmil', 255, .054, .052], ['300 kcmil', 285, .045, .051], ['350 kcmil', 310, .039, .05], ['400 kcmil', 335, .035, .049], ['500 kcmil', 380, .029, .048], ['600 kcmil', 420, .025, .048]];
const OCPD = [15, 20, 25, 30, 35, 40, 45, 50, 60, 70, 80, 90, 100, 110, 125, 150, 175, 200, 225, 250, 300, 350, 400, 450, 500, 600, 700, 800, 1000, 1200, 1600, 2000, 2500, 3000, 4000, 5000, 6000];
const XFMR = [15, 30, 45, 75, 112.5, 150, 225, 300, 500, 750, 1000, 1500, 2000, 2500, 3000, 3750, 5000];
const NEMA = ['00', '0', '1', '2', '3', '4', '5', '6', '7'], NEMAHP = { 208: [1.5, 3, 7.5, 10, 25, 40, 75, 150], 240: [1.5, 3, 7.5, 15, 30, 50, 100, 200, 300], 480: [2, 5, 10, 25, 50, 100, 200, 400, 600], 600: [2, 5, 10, 25, 50, 100, 200, 400, 600] };
function wire(amps, adj = 1) {                                         // smallest single run up to 500 kcmil, then parallel sets
  for (let n = 1; n <= 20; n++) {
    const w = WIRE.find((x, i) => x[1] * adj * n >= amps && (n === 1 || i >= 9) && i <= 17);
    if (w) return { n, w, amp: w[1] * adj * n, label: (n > 1 ? n + ' sets of ' : '') + w[0] };
  }
}
const vdrop = (I, ft, w, V, pf) => Math.sqrt(3) * I * ft / 1000 * (w.w[2] * pf + w.w[3] * Math.sqrt(1 - pf * pf)) / w.n / V * 100;
function elec(v) {
  const V = +v.volt, R3 = Math.sqrt(3), adj = v.adj / 100;
  const rows = v.rows.map(r => {
    const mot = r.kind !== 'kw', a = mot ? flc(r.size, V) : r.size * 1000 / (R3 * V * v.pfo / 100), run = Math.min(r.run, r.n);
    const pf = r.kind === 'vfd' ? .95 : r.kind === 'mot' ? .85 : v.pfo / 100, kw = (mot ? r.size * .746 / .94 : r.size) * run * r.use / 100;
    const w = wire(a * 1.25, adj), ni = NEMAHP[V].findIndex(h => h >= r.size);
    return { ...r, mot, a, run, pf, kw, kva: kw / pf, kvar: kw * Math.tan(Math.acos(pf)), min: a * 1.25, w,
      br: mot ? pick(OCPD, a * 2.5) : pick(OCPD, a * 1.25), dis: a * 1.15, nema: r.kind === 'mot' ? ni < 0 ? 'Soft start' : 'NEMA ' + NEMA[ni] : r.kind === 'vfd' ? 'Drive' : 'None' };
  });
  const on = rows.filter(r => r.run > 0), big = on.filter(r => r.mot).reduce((m, r) => !m || r.a > m.a ? r : m, null);
  const motA = on.filter(r => r.mot).reduce((s, r) => s + r.a * r.run, 0), othA = on.filter(r => !r.mot).reduce((s, r) => s + r.a * r.run, 0);
  const amps = motA + (big ? .25 * big.a : 0) + othA * 1.25;           // 430.24, other load taken as continuous
  const kw = rows.reduce((s, r) => s + r.kw, 0), kvar = rows.reduce((s, r) => s + r.kvar, 0), kva = Math.hypot(kw, kvar), g = 1 + v.grow / 100;
  const xf = pick(XFMR, kva * g), w = wire(amps, adj), pf = kva ? kw / kva : 1, designA = Math.max(amps, kva * g * 1000 / (R3 * V)), gear = pick(OCPD.filter(x => x >= 100), amps * g);
  const xfA = xf && xf * 1000 / (R3 * V);
  const cap = Math.max(kw * (Math.tan(Math.acos(pf)) - Math.tan(Math.acos(v.pft / 100))), 0);
  // 430.62: largest branch device plus the other running currents, rounded down
  const maxOc = big && OCPD.filter(x => x <= big.br + motA - big.a + othA * 1.25).pop();
  return { rows, big, motA, othA, amps, kw, kva, kvar, pf, xf, xfA, w, gear, cap, maxOc, designA,
    vd: w && vdrop(kva * 1000 / (R3 * V), v.len, w, V, pf), isc: xf && xfA / (v.z / 100) / 1000,
    start: big && xf ? big.a * (big.kind === 'vfd' ? 1 : 6) * R3 * V / 1000 / xf * v.z : 0 };
}

return { flc, wire, vdrop, elec, nh3, nh3T, nh3v, compress, liquid, LIQUIDS, LIQ_EQUIP, setLiquids, steam, FLUIDS, PIPES, FIT, friction, line, pipe, pump, pumpPower, shellF, hx, hxRegen, room, airH, tank, glycol, glycolSys, boiler, air, comp, hrf, cond, vessel, NLINES, nline, VALVES, valve, valveDrop, atm };
})();
if (typeof module !== 'undefined') module.exports = Eng;
