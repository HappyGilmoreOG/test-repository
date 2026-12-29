// End-user equipment for the boiler, air, ammonia and electrical tools.
// To add a type, add one entry: [id, label, group, inputs, load].
//   inputs: [key, label, default, choices or {min,max}]     load(r, v): demand of ONE unit; r = the row, v = the tool's other inputs
//   Return {lb} or {mbh} for boiler, {scfm} for air, {tr} for ammonia, {hp} or {kw} for electrical, or {e: 'message'}.
const Equip = (() => {
const E = typeof Eng !== 'undefined' ? Eng : require('./engine.js');
const T = { min: -60, max: 400 }, pos = { min: 0, max: 1e7 }, list = (a, u = '') => a.map(x => Array.isArray(x) ? [String(x[0]), x[1]] : [String(x), x.toLocaleString('en-US') + (u && ' ' + u)]);
const LIQ = E.LIQ_EQUIP;
const HOLE = [['.125', '⅛ in'], ['.1875', '3/16 in'], ['.25', '¼ in'], ['.375', '⅜ in'], ['.5', '½ in']];
const HP = list([.5, .75, 1, 1.5, 2, 3, 5, 7.5, 10, 15, 20, 25, 30, 40, 50, 60, 75, 100, 125, 150, 200, 250, 300, 350, 400, 450, 500, 600, 700, 800, 1000], 'hp');
const START = [['mot', 'Starter'], ['vfd', 'Drive']], LVL = ['lvl', 'Suction level', 'hi', [['hi', 'High'], ['lo', 'Low']]];
const COOL = d => ['sc', 'Cooled by', d, [['gly', 'Glycol'], ['nh3', 'Ammonia']]];
const lbh = (gpm, f, a, b) => gpm * 8.0208 * E.liquid(f, (a + b) / 2).rho, cp = (f, a, b) => E.liquid(f, (a + b) / 2).cp;
const area = d => Math.PI / 4 * d * d, warm = 'the outlet must be warmer than the inlet', cool = 'the outlet must be colder than the inlet';
const FOOD = {                                                       // label, freezing point, cp above, latent, cp below
  // milk products: latent = water share × 143.6; typical specific heats, so replace with lab data for final sizing
  icecream: ['Ice cream mix', 21, .78, 90, .45], raw: ['Raw milk', 31, .93, 126, .46], skim: ['Skim milk', 31, .95, 130, .47], two: ['2% milk', 31, .94, 128, .47], milk: ['Whole milk', 31, .93, 126, .46], choc: ['Chocolate milk', 30, .9, 118, .45], half: ['Half and half', 31, .89, 116, .44], cream: ['Heavy cream, 40% fat', 31, .78, 80, .4], sour: ['Sour cream', 30, .84, 102, .42], yog: ['Yogurt', 31, .93, 126, .46], cott: ['Cottage cheese', 30, .87, 113, .44], butter: ['Butter', 31, .55, 26, .35], cond: ['Condensed skim, 30% solids', 28, .85, 100, .41],
  meat: ['Meat', 28, .8, 100, .42], veg: ['Vegetables', 30, .92, 125, .47], cheese: ['Cheese', 14, .65, 55, .4], water: ['Water-based', 32, 1, 144, .5] };
const motor = (id, label, hp, kind) => [id, label, 'Motors', [['size', 'Motor size', String(hp), HP], ['kind', 'Control', kind, START]], r => ({ hp: r.size })];

const PSI = { min: 0, max: 2000 }, GPM = { min: .1, max: 1e5 }, sq = (r, v) => (v.gpm / r.q) ** 2, sg = v => E.liquid(v.fluid, v.temp, v).rho / 62.37;
const rated = (id, label, q, dp, word = 'Rated drop, psi') => [id, label, 'Equipment, from its data sheet', [['q', 'Rated flow, gpm', q, GPM], ['dp', word, dp, PSI]], (r, v) => ({ psi: r.dp * sq(r, v) }), { rated: 1 }];

// Process heat in Btu/h, by coil or exchanger (condensate returns) or by steam blown into water ending at temperature out
const HEATBY = ['by', 'Heated by', 'coil', [['coil', 'Coil or HX'], ['direct', 'Direct steam']]], LOSS = { min: 0, max: 200 };
const heat = (r, btu, out) => r.by === 'direct' ? { lbw: btu, out } : { mbh: btu / 1000 };

const exch = (id, label, loss) => [id, label, 'Equipment', [['f', 'Liquid', 'water', LIQ], ['gpm', 'Flow, gpm', 100, pos], ['a', 'In, °F', 60, T], ['b', 'Out, °F', 140, T], ['loss', 'Heat losses, %', loss, LOSS]],
  r => r.b > r.a ? { mbh: lbh(r.gpm, r.f, r.a, r.b) * cp(r.f, r.a, r.b) * (r.b - r.a) * (1 + (r.loss || 0) / 100) / 1000 } : { e: warm }];

const CAT = {
pump: [
  rated('phe', 'Plate heat exchanger', 150, 10), rated('tub', 'Tubular heat exchanger', 150, 15), rated('fil', 'Filter or strainer', 150, 5, 'Drop when dirty, psi'), rated('met', 'Flow meter', 150, 2), rated('spray', 'Spray ball or nozzle', 60, 25, 'Pressure it needs, psi'), rated('oth', 'Other, from a data sheet', 150, 5),
  ['cv', 'Valve, from its Cv', 'Other ways to find it', [['cv', 'Valve Cv', 60, { min: .01, max: 1e5 }]], (r, v) => ({ psi: sg(v) * (v.gpm / r.cv) ** 2 })],
  ['gauge', 'Measured with gauges', 'Other ways to find it', [['a', 'Gauge before, psig', 40, { min: -14.6, max: 3000 }], ['b', 'Gauge after, psig', 30, { min: -14.6, max: 3000 }], ['q', 'Flow at the time, gpm', 150, GPM], ['h', 'After gauge is higher by, ft', 0, { min: -500, max: 500 }]],
    (r, v) => { const d = r.a - r.b - r.h * sg(v) / 2.309; return d >= 0 ? { psi: d * sq(r, v) } : { e: 'the gauge after reads higher than the gauge before, so there is no drop to add' }; }],
  ['psi', 'Known drop at design flow', 'Other ways to find it', [['dp', 'Drop, psi', 5, PSI]], r => ({ psi: r.dp })]],
boiler: [
  ['past', 'Pasteurizer (HTST)', 'Equipment', [['f', 'Product', 'raw', LIQ], ['gpm', 'Flow, gpm', 100, pos], ['a', 'Product in, °F', 38, T], ['b', 'Pasteurizing, °F', 165, T], ['regen', 'Regeneration, %', 90, { min: 0, max: 98 }], ['loss', 'Heat losses, %', 5, LOSS], HEATBY],
    r => r.b > r.a ? heat(r, lbh(r.gpm, r.f, r.a, r.b) * cp(r.f, r.a, r.b) * (r.b - r.a) * (1 - r.regen / 100) * (1 + r.loss / 100), r.b) : { e: 'pasteurizing must be warmer than product in' }],
  ['cip', 'CIP skid', 'Equipment', [['gal', 'Solution, gal', 500, pos], ['a', 'From, °F', 60, T], ['b', 'Wash, °F', 165, T], ['min', 'Heat-up time, min', 20, { min: 1, max: 1440 }], ['gpm', 'Circulating, gpm', 120, pos], ['dt', 'Drop in circuit, °F', 10, { min: 0, max: 150 }], HEATBY],
    r => r.b > r.a ? heat(r, Math.max(lbh(r.gal / r.min, 'water', r.a, r.b) * (r.b - r.a), lbh(r.gpm, 'water', r.b, r.b) * r.dt), r.b) : { e: 'wash temperature must be warmer than the start' }],
  ['wash', 'Case washer', 'Equipment', [['gpm', 'Fresh water, gpm', 15, pos], ['a', 'Water in, °F', 60, T], ['b', 'Wash, °F', 140, T], ['loss', 'Case and vent losses, %', 25, LOSS], HEATBY],
    r => r.b > r.a ? heat(r, lbh(r.gpm, 'water', r.a, r.b) * (r.b - r.a) * (1 + r.loss / 100), r.b) : { e: 'wash temperature must be warmer than the water in' }],
  ['hose', 'Steam hose, live steam', 'Equipment', [['d', 'Nozzle opening', '.25', HOLE], ['p', 'Pressure at hose, psig', 60, { min: 15, max: 300 }]], r => ({ lb: 51.43 * area(r.d) * (r.p + 14.696) * .97 }), { open: 1 }],
  ['mix', 'Hose station, steam and water', 'Equipment', [['gpm', 'Hose size', '8', list([3, 5, 8, 10, 15, 20], 'gpm')], ['a', 'Cold water, °F', 55, T], ['b', 'Hose water, °F', 140, T]], r => r.b > r.a ? { lbw: lbh(r.gpm, 'water', r.a, r.b) * (r.b - r.a), out: r.b } : { e: warm }, { open: 1 }],
  exch('hx', 'Heat exchanger, generic', 0), exch('hxp', 'Heat exchanger, plate and frame', 2), exch('hxs', 'Heat exchanger, shell and tube', 5),
  ['heater', 'Room heater, steam unit heater', 'Equipment', [['mbh', 'Heater size', '100', list([25, 40, 60, 80, 100, 125, 150, 200, 250, 300, 400, 500], 'MBH')]], r => ({ mbh: r.mbh })],
  ['inj', 'Steam injection process', 'Equipment', [['f', 'Product', 'milk', LIQ], ['gpm', 'Flow, gpm', 30, pos], ['a', 'In, °F', 165, T], ['b', 'Out, °F', 200, T]], r => r.b > r.a ? { lbw: lbh(r.gpm, r.f, r.a, r.b) * cp(r.f, r.a, r.b) * (r.b - r.a), out: r.b } : { e: warm }, { open: 1 }],
  ['tank', 'Tank or kettle heat-up', 'Equipment', [['f', 'Liquid', 'water', LIQ], ['gal', 'Batch, gal', 1000, pos], ['a', 'From, °F', 60, T], ['b', 'To, °F', 160, T], ['min', 'Heat-up time, min', 45, { min: 1, max: 1440 }]], r => r.b > r.a ? { mbh: lbh(r.gal / r.min, r.f, r.a, r.b) * cp(r.f, r.a, r.b) * (r.b - r.a) / 1000 } : { e: warm }],
  ['coil', 'Air handler steam coil', 'Equipment', [['cfm', 'Airflow, cfm', 10000, pos], ['a', 'In, °F', 0, T], ['b', 'Out, °F', 70, T]], r => r.b > r.a ? { mbh: 1.08 * r.cfm * (r.b - r.a) / 1000 } : { e: warm }],
  ['lb', 'Other, known steam lb/h', 'Enter a known load', [['qty', 'Steam, lb/h', 1000, pos]], r => ({ lb: r.qty })],
  ['mbh', 'Other, known heat MBH', 'Enter a known load', [['qty', 'Heat, MBH', 500, pos]], r => ({ mbh: r.qty })],
  ['liq', 'Other, water flow and rise', 'Enter a known load', [['qty', 'Flow, gpm', 50, pos], ['dt', 'Rise, °F', 60, pos]], r => ({ mbh: r.qty * 8.0208 * 62 * r.dt / 1000 })]],
air: [
  ['cyl', 'Air cylinder', 'Equipment', [['d', 'Bore', '2', list([.75, 1, 1.5, 2, 2.5, 3.25, 4, 5, 6, 8], 'in')], ['s', 'Stroke, in', 6, pos], ['c', 'Cycles a minute', 20, pos], ['p', 'Pressure, psig', 80, { min: 5, max: 200 }]], r => ({ scfm: 2 * area(r.d) * r.s * r.c / 1728 * (r.p + 14.5) / 14.5 })],
  ['blow', 'Blow-off nozzle or open tube', 'Equipment', [['d', 'Opening', '.125', HOLE], ['p', 'Pressure, psig', 60, { min: 15, max: 200 }]], r => ({ scfm: .5318 * area(r.d) * (r.p + 14.5) / Math.sqrt(528) * .97 * 60 / .0744 })],
  ['gun', 'Blow gun or air hose', 'Equipment', [['q', 'Size', '20', [['10', 'Small, 10 scfm'], ['20', 'Medium, 20 scfm'], ['35', 'Large, 35 scfm']]]], r => ({ scfm: r.q })],
  ['knife', 'Air knife', 'Equipment', [['l', 'Length', '12', list([6, 12, 18, 24, 36, 48], 'in')], ['q', 'Use, scfm per in', 3, { min: 0, max: 100 }]], r => ({ scfm: r.l * r.q })],
  ['dia', 'Air diaphragm pump', 'Equipment', [['q', 'Pump size', '40', [['15', '½ in, 15 scfm'], ['40', '1 in, 40 scfm'], ['80', '1½ in, 80 scfm'], ['120', '2 in, 120 scfm'], ['180', '3 in, 180 scfm']]]], r => ({ scfm: r.q })],
  ['vac', 'Vacuum generator', 'Equipment', [['q', 'Size', '8', [['3', 'Small, 3 scfm'], ['8', 'Medium, 8 scfm'], ['16', 'Large, 16 scfm']]]], r => ({ scfm: r.q })],
  ['act', 'Process valve actuator', 'Equipment', [['v', 'Air volume, in³', 60, pos], ['c', 'Cycles an hour', 30, pos], ['p', 'Pressure, psig', 80, { min: 5, max: 200 }]], r => ({ scfm: r.v / 1728 * r.c / 60 * (r.p + 14.5) / 14.5 })],
  ['mot', 'Air motor', 'Equipment', [['hp', 'Size, hp', 1, pos], ['q', 'Use, scfm per hp', 35, pos]], r => ({ scfm: r.hp * r.q })],
  ['scfm', 'Other, known scfm', 'Enter a known load', [['scfm', 'Each, scfm', 25, pos]], r => ({ scfm: r.scfm })]],
comp: [
  ['evap', 'Evaporator or air unit', 'Equipment', [['tr', 'Unit size', '20', list([2, 3, 5, 7.5, 10, 15, 20, 25, 30, 40, 50, 75, 100], 'TR')], COOL('nh3'), LVL], r => ({ tr: r.tr })],
  ['chill', 'Product or other heat exchanger', 'Equipment', [['f', 'Liquid', 'raw', LIQ], ['gpm', 'Flow, gpm', 100, pos], ['a', 'In, °F', 60, T], ['b', 'Out, °F', 36, T], COOL('gly'), LVL], r => r.b < r.a ? { tr: lbh(r.gpm, r.f, r.a, r.b) * cp(r.f, r.a, r.b) * (r.a - r.b) / 12000 } : { e: cool }],
  ['tank', 'Storage tank or silo', 'Equipment', [['f', 'Liquid', 'raw', LIQ], ['gal', 'Gallons', 30000, { min: 1, max: 1e7 }], ['b', 'Hold at, °F', 36, T], ['a', 'Fills at, °F', '', { min: -60, max: 400, blank: 1, none: null }], ['h', 'Hours to cool', 8, { min: .1, max: 1000 }], ['o', 'Outside it, °F', 90, { min: -40, max: 130 }], ['ins', 'Insulated', 'yes', [['yes', 'Yes'], ['no', 'No']]], COOL('gly'), LVL], (r, v) => {
    if (r.a != null && r.a < r.b) return { e: 'the fill temperature must be at least the holding temperature. Leave it blank if the product arrives cold', k: 'a' };
    const q = E.tank(r.f, r.gal, r.a, r.b, r.h, r.o, r.ins, v); return { tr: q.tr, tank: q }; }],
  ['cool', 'Cooler or freezer room', 'Equipment', [['a', 'Floor, ft²', 10000, { min: 1, max: 1e7 }], ['t', 'Room temp, °F', 36, { min: -40, max: 65 }], ['cf', 'Cubic feet', '', { min: 0, max: 1e9, blank: 1 }], ['o', 'Outside it, °F', 90, { min: -20, max: 130 }], ['d', 'Door traffic', 'mid', [['lo', 'Light'], ['mid', 'Normal'], ['hi', 'Heavy']]], COOL('nh3'), LVL], r => {
    if (r.o <= r.t) return { e: 'the temperature outside it must be warmer than the room', k: 'o' };
    if (r.cf && (r.cf / r.a < 6 || r.cf / r.a > 150)) return { e: `${Math.round(r.cf).toLocaleString('en-US')} ft³ over that floor is a ${(r.cf / r.a).toFixed(1)} ft ceiling. Check the cubic feet`, k: 'cf' };
    const q = E.room(r.a, r.cf, r.t, r.o, r.d); return { tr: q.tr, room: q }; }],
  ['room', 'Cold room, by ft² per TR', 'Equipment', [['a', 'Floor, ft²', 10000, pos], ['q', 'ft² per TR', 300, { min: 10, max: 5000 }], COOL('nh3'), LVL], r => ({ tr: r.a / r.q })],
  ['freeze', 'Product cooling or freezing', 'Equipment', [['f', 'Product', 'raw', Object.entries(FOOD).map(([k, x]) => [k, x[0]])], ['m', 'Rate, lb/h', 5000, pos], ['a', 'In, °F', 45, T], ['b', 'Out, °F', 36, T], COOL('nh3'), LVL], r => {
    if (r.b >= r.a) return { e: cool }; const [, fp, c1, lat, c2] = FOOD[r.f];
    return { tr: r.m * (c1 * Math.max(r.a - Math.max(r.b, fp), 0) + (r.a >= fp && r.b < fp ? lat : 0) + c2 * Math.max(Math.min(r.a, fp) - r.b, 0)) / 12000 }; }],
  ['ice', 'Ice maker', 'Equipment', [['q', 'Size, tons a day', '10', list([1, 2, 5, 10, 20, 30, 50, 100], 'tons a day')], ['a', 'Water, °F', 60, { min: 33, max: 120 }], LVL], r => ({ tr: r.q * 2000 * (r.a - 32 + 144 + 5) * 1.15 / 288000 })],
  ['ahu', 'Air handler, dry cooling', 'Equipment', [['cfm', 'Airflow, cfm', 10000, pos], ['a', 'In, °F', 50, T], ['b', 'Out, °F', 38, T], COOL('nh3'), LVL], r => r.b < r.a ? { tr: 1.08 * r.cfm * (r.a - r.b) / 12000 } : { e: cool }],
  ['tr', 'Other, known TR', 'Enter a known load', [['tr', 'Each, TR', 50, pos], COOL('nh3'), LVL], r => ({ tr: r.tr })]],
elec: [
  motor('pump', 'Pump', 15, 'vfd'), motor('fan', 'Fan or blower', 10, 'vfd'), motor('conv', 'Conveyor', 2, 'vfd'), motor('mix', 'Agitator or mixer', 5, 'mot'), motor('homo', 'Homogenizer', 100, 'vfd'), motor('sep', 'Separator', 40, 'vfd'), motor('airc', 'Air compressor', 100, 'vfd'), motor('nh3c', 'Ammonia compressor', 300, 'mot'), motor('pack', 'Filler or packaging machine', 10, 'vfd'), motor('hyd', 'Hydraulic unit', 25, 'mot'),
  ['heat', 'Electric heater', 'Other electrical', [['q', 'Size', '15', list([3, 5, 7.5, 10, 15, 20, 30, 50, 75, 100], 'kW')]], r => ({ kw: r.q })],
  ['light', 'Lighting, by floor area', 'Other electrical', [['a', 'Floor, ft²', 20000, pos], ['q', 'W per ft²', .8, { min: 0, max: 50 }]], r => ({ kw: r.a * r.q / 1000 })],
  ['ac', 'Air conditioner', 'Other electrical', [['q', 'Size', '10', list([2, 3, 5, 7.5, 10, 15, 20, 30, 50], 'tons')], ['e', 'kW per ton', 1.2, { min: .3, max: 5 }]], r => ({ kw: r.q * r.e })],
  ['chg', 'Forklift charger', 'Other electrical', [['q', 'Size', '10', list([3, 5, 10, 15, 20, 30], 'kW')]], r => ({ kw: r.q })],
  ['panel', 'Control or receptacle panel', 'Other electrical', [['q', 'Load, kW', 10, pos]], r => ({ kw: r.q })],
  ['motor', 'Other motor, known hp', 'Enter a known load', [['size', 'Each, hp', 10, pos], ['kind', 'Control', 'mot', START]], r => ({ hp: r.size })],
  ['kw', 'Other, known kW', 'Enter a known load', [['size', 'Each, kW', 10, pos]], r => ({ kw: r.size })]]
};
const UNITS = { pump: [['psi', 'Pressure drop at design flow, psi']], boiler: [['lb', 'Steam, lb/h'], ['mbh', 'Heat, MBH']], air: [['scfm', 'Air, scfm']], comp: [['tr', 'Refrigeration, TR']], elec: [['mot', 'Motor on starter, hp'], ['vfd', 'Motor on drive, hp'], ['kw', 'Other, kW']] };
const SHORT = { psi: 'psi', lb: 'lb/h', mbh: 'MBH', scfm: 'scfm', tr: 'TR', mot: 'hp', vfd: 'hp', kw: 'kW' };
const OLD = { pump: () => 'psi', boiler: r => r.kind || 'lb', air: () => 'scfm', comp: () => 'tr', elec: r => r.kind === 'kw' ? 'kw' : 'motor' };

const isMine = r => r.eq === 'my' && r.def;
function item(tool, r) {                                               // -> {label, inputs, load, open}
  if (isMine(r)) return { label: r.def.name, inputs: [['sz', 'Size', '0', r.def.sizes.map((s, i) => [String(i), s[0]])], ...(tool === 'comp' ? [COOL('nh3'), LVL] : [])],
    load: x => { const q = r.def.sizes[+x.sz][1], u = r.def.unit; return u === 'mot' || u === 'vfd' ? { hp: q, kind: u } : { [u]: q }; } };
  const c = CAT[tool].find(x => x[0] === r.eq) || CAT[tool][CAT[tool].length - 1];
  return { label: c[1], inputs: c[3], load: c[4], open: c[5]?.open, rated: c[5]?.rated };
}
const inputs = (tool, r) => [...item(tool, r).inputs, ['n', tool === 'elec' ? 'Installed' : tool === 'pump' ? 'How many in line' : 'How many', 1, { min: 0, max: 10000, int: 1 }], ...(tool === 'elec' ? [['run', 'Running', 1, { min: 0, max: 10000, int: 1 }]] : []), ...(tool === 'pump' ? [] : [['use', { boiler: 'At peak, %', air: 'Time on, %', comp: 'At peak, %', elec: 'Loading, %' }[tool], 100, { min: 0, max: 200 }]])];
const make = (tool, eq, def) => { const r = def ? { eq: 'my', def } : { eq }; r.name = item(tool, r).label; inputs(tool, r).forEach(f => r[f[0]] = f[2]); if (def?.use != null) r.use = def.use; return r; };
// Rows saved before equipment types existed, and rows with a missing or unknown choice
function migrate(tool, r) {
  const o = r.eq && (isMine(r) || CAT[tool].some(x => x[0] === r.eq)) ? { ...r } : { ...r, eq: OLD[tool](r) };
  if (tool === 'comp' && o.sc == null) o.sc = 'nh3';                   // saved before glycol loops: keep the same result
  inputs(tool, o).forEach(([k, , d, q]) => { if (o[k] == null || (Array.isArray(q) && !q.some(x => x[0] === String(o[k])))) o[k] = d; });
  return o;
}
// One checked row -> the row the engine expects, or {e}
function toEngine(tool, r, v) {
  const L = item(tool, r).load(r, v); if (L.e) return L;
  const b = { name: r.name, use: r.use };
  if (tool === 'pump') return { name: r.name, psi: L.psi * r.n, rated: !!item(tool, r).rated };
  if (tool === 'air') return { ...b, scfm: L.scfm, n: r.n };
  if (tool === 'comp') return { ...b, lvl: r.lvl, tr: L.tr * r.n, eq: r.eq, f: r.f, a: r.a, b: r.eq === 'cool' ? r.t : r.b, n: r.n, room: L.room, tank: L.tank, sc: r.sc };
  if (tool === 'elec') return { ...b, kind: L.hp != null ? L.kind || r.kind : 'kw', size: L.hp ?? L.kw, n: r.n, run: r.run };
  if (L.lbw != null) {                                                 // direct contact: steam ends as water at outlet temperature
    const hg = E.steam(v.psig + 14.696).hg; return { ...b, kind: 'lb', qty: L.lbw / (hg - (L.out - 32)) * r.n, open: true }; }
  return { ...b, kind: L.lb != null ? 'lb' : 'mbh', qty: (L.lb ?? L.mbh) * r.n, open: !!item(tool, r).open };
}
const MILK = ['raw', 'skim', 'two', 'milk', 'choc', 'half', 'cream', 'sour', 'yog', 'cott', 'butter', 'cond'];
return { FOOD, MILK, CAT, UNITS, SHORT, item, inputs, make, migrate, toEngine };
})();
if (typeof module !== 'undefined') module.exports = Equip;
