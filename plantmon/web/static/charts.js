// Small dependency-free SVG charts (works offline on an isolated plant network).
"use strict";

const SVGNS = "http://www.w3.org/2000/svg";
function s(tag, attrs = {}) {
  const n = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) n.setAttribute(k, v);
  return n;
}
function cssVar(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }

let _tip;
function tooltip() {
  if (!_tip) { _tip = el("div", { class: "tooltip hidden" }); document.body.append(_tip); }
  return _tip;
}
// rows: [{color, value, label, line}]
function showTip(ev, title, rows) {
  const t = clear(tooltip());
  t.append(el("div", { class: "t-title" }, title));
  for (const r of rows) {
    t.append(el("div", { class: "t-row" }, r.color ? el("i", { style: { background: r.color } }) : null, el("b", {}, r.value), el("span", { class: "muted" }, r.label || "")));
  }
  t.classList.remove("hidden");
  const x = ev.clientX + 14, y = ev.clientY + 14;
  const w = t.offsetWidth, h = t.offsetHeight;
  t.style.left = Math.min(x, innerWidth - w - 8) + "px";
  t.style.top = Math.min(y, innerHeight - h - 8) + "px";
}
function hideTip() { tooltip().classList.add("hidden"); }

function niceMax(v) {
  if (!(v > 0)) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}
function ticks(min, max, n = 4) {
  const step = (max - min) / n;
  return Array.from({ length: n + 1 }, (_, i) => min + i * step);
}
function shortNum(v) {
  const a = Math.abs(v);
  if (a >= 1e6) return (v / 1e6).toFixed(1).replace(/\.0$/, "") + "M";
  if (a >= 1e4) return (v / 1e3).toFixed(0) + "k";
  if (a >= 1e3) return (v / 1e3).toFixed(1).replace(/\.0$/, "") + "k";
  return Number.isInteger(v) ? String(v) : v.toFixed(1);
}

// Stacked bar chart. opts: {labels:[], series:[{name, color, values:[]}], height, yLabel, tipTitle(i)}
function barChart(container, opts) {
  clear(container);
  const W = Math.max(container.clientWidth, 300), H = opts.height || 220;
  const m = { l: 44, r: 8, t: 10, b: 26 };
  const n = opts.labels.length;
  const totals = opts.labels.map((_, i) => opts.series.reduce((a, sr) => a + (sr.values[i] || 0), 0));
  const ymax = niceMax(Math.max(0, ...totals));
  const y = (v) => H - m.b - (v / ymax) * (H - m.t - m.b);
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img", "aria-label": opts.ariaLabel || "bar chart" });
  for (const t of ticks(0, ymax)) {
    svg.append(s("line", { x1: m.l, x2: W - m.r, y1: y(t), y2: y(t), class: t === 0 ? "baseline" : "gridline" }));
    const lab = s("text", { x: m.l - 6, y: y(t) + 4, "text-anchor": "end" }); lab.textContent = shortNum(t); svg.append(lab);
  }
  const band = (W - m.l - m.r) / Math.max(n, 1);
  const bw = Math.max(2, Math.min(band - 4, 40));
  const every = Math.ceil(n / Math.max(1, Math.floor((W - m.l) / 60)));
  opts.labels.forEach((label, i) => {
    const x = m.l + i * band + (band - bw) / 2;
    let base = 0;
    const g = s("g");
    opts.series.forEach((sr, si) => {
      const v = sr.values[i] || 0;
      if (v <= 0) return;
      const top = si === opts.series.length - 1 || opts.series.slice(si + 1).every((o) => !(o.values[i] > 0));
      const y0 = y(base), y1 = y(base + v);
      const hgt = Math.max(0, y0 - y1 - (base > 0 ? 2 : 0)); // 2px surface gap between stacked fills
      const r = top ? Math.min(4, bw / 2, hgt) : 0;
      const path = s("path", { d: roundTop(x, y1, bw, hgt, r), fill: sr.color, class: "mark" });
      g.append(path);
      base += v;
    });
    const hit = s("rect", { x: m.l + i * band, y: m.t, width: band, height: H - m.t - m.b, class: "hit", tabindex: 0 });
    const show = (ev) => {
      g.querySelectorAll(".mark").forEach((p) => p.classList.add("hover"));
      showTip(ev, opts.tipTitle ? opts.tipTitle(i) : label,
        opts.series.map((sr) => ({ color: sr.color, value: fmt.num(sr.values[i] || 0, sr.decimals || 0), label: sr.name })));
    };
    hit.addEventListener("pointermove", show);
    hit.addEventListener("focus", (ev) => { const b = hit.getBoundingClientRect(); show({ clientX: b.x + b.width / 2, clientY: b.y + 20 }); });
    const off = () => { g.querySelectorAll(".mark").forEach((p) => p.classList.remove("hover")); hideTip(); };
    hit.addEventListener("pointerleave", off);
    hit.addEventListener("blur", off);
    svg.append(g, hit);
    if (i % every === 0) {
      const t = s("text", { x: m.l + i * band + band / 2, y: H - 8, "text-anchor": "middle" });
      t.textContent = label; svg.append(t);
    }
  });
  container.append(svg);
  if (opts.series.length > 1) {
    container.append(el("div", { class: "legend" }, opts.series.map((sr) => el("span", {}, el("i", { style: { background: sr.color } }), sr.name))));
  }
}
function roundTop(x, y, w, h, r) {
  if (h <= 0) return "";
  return `M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h} Z`;
}

// Line chart for a tag trend. opts: {points:[[ts, v, lo?, hi?]], start, end, units, low, high, name}
function lineChart(container, opts) {
  clear(container);
  const W = Math.max(container.clientWidth, 300), H = opts.height || 240;
  const m = { l: 50, r: 12, t: 12, b: 26 };
  const pts = opts.points;
  const color = cssVar("--series-1");
  const vals = pts.flatMap((p) => [p[1], p[2] ?? p[1], p[3] ?? p[1]]);
  if (opts.low != null) vals.push(opts.low);
  if (opts.high != null) vals.push(opts.high);
  let lo = vals.length ? Math.min(...vals) : 0, hi = vals.length ? Math.max(...vals) : 1;
  if (hi === lo) { hi += 1; lo -= 1; }
  const pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
  const x = (t) => m.l + ((t - opts.start) / (opts.end - opts.start)) * (W - m.l - m.r);
  const y = (v) => H - m.b - ((v - lo) / (hi - lo)) * (H - m.t - m.b);
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img", "aria-label": `${opts.name} trend` });
  for (const t of ticks(lo, hi)) {
    svg.append(s("line", { x1: m.l, x2: W - m.r, y1: y(t), y2: y(t), class: "gridline" }));
    const lab = s("text", { x: m.l - 6, y: y(t) + 4, "text-anchor": "end" }); lab.textContent = shortNum(+t.toFixed(2)); svg.append(lab);
  }
  svg.append(s("line", { x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b, class: "baseline" }));
  const span = opts.end - opts.start;
  for (const t of ticks(opts.start, opts.end, Math.max(2, Math.min(6, Math.floor(W / 140))))) {
    const lab = s("text", { x: x(t), y: H - 8, "text-anchor": "middle" });
    lab.textContent = span > 2 * 86400 ? new Date(t * 1000).toLocaleDateString([], { timeZone: PM.tz, month: "short", day: "numeric" }) : fmt.time(t);
    svg.append(lab);
  }
  for (const [lim, name] of [[opts.low, "Low"], [opts.high, "High"]]) {
    if (lim == null) continue;
    svg.append(s("line", { x1: m.l, x2: W - m.r, y1: y(lim), y2: y(lim), stroke: cssVar("--critical"), "stroke-width": 1.5, "stroke-dasharray": "6 4" }));
    const t = s("text", { x: W - m.r, y: y(lim) - 4, "text-anchor": "end" }); t.textContent = `${name} limit ${lim}`; svg.append(t);
  }
  if (pts.length && pts[0].length > 2) { // min/max band when downsampled
    const d = pts.map((p, i) => `${i ? "L" : "M"}${x(p[0])},${y(p[3])}`).join("") + pts.slice().reverse().map((p) => `L${x(p[0])},${y(p[2])}`).join("") + "Z";
    svg.append(s("path", { d, fill: color, opacity: 0.15 }));
  }
  if (pts.length) {
    // hold-last-value steps: samples are stored on change
    let d = "";
    pts.forEach((p, i) => { d += i ? `H${x(p[0])}V${y(p[1])}` : `M${x(p[0])},${y(p[1])}`; });
    d += `H${x(Math.min(opts.end, Date.now() / 1000))}`;
    svg.append(s("path", { d, fill: "none", stroke: color, "stroke-width": 2, "stroke-linejoin": "round" }));
  }
  const cross = s("line", { y1: m.t, y2: H - m.b, class: "baseline", visibility: "hidden" });
  const dot = s("circle", { r: 4, fill: color, stroke: cssVar("--surface"), "stroke-width": 2, visibility: "hidden" });
  svg.append(cross, dot);
  const hit = s("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b, class: "hit" });
  hit.addEventListener("pointermove", (ev) => {
    if (!pts.length) return;
    const b = svg.getBoundingClientRect();
    const px = ((ev.clientX - b.left) / b.width) * W;
    const t = opts.start + ((px - m.l) / (W - m.l - m.r)) * (opts.end - opts.start);
    let i = pts.findIndex((p) => p[0] > t) - 1;
    if (i < 0) i = pts[0][0] > t ? -1 : pts.length - 1;
    if (i < 0) return hideTip();
    const p = pts[i];
    cross.setAttribute("x1", px); cross.setAttribute("x2", px); cross.setAttribute("visibility", "visible");
    dot.setAttribute("cx", px); dot.setAttribute("cy", y(p[1])); dot.setAttribute("visibility", "visible");
    const rows = [{ color, value: `${fmt.num(p[1], 2)} ${opts.units || ""}`, label: opts.name }];
    if (p.length > 2) rows.push({ value: `${fmt.num(p[2], 2)} – ${fmt.num(p[3], 2)}`, label: "min – max" });
    showTip(ev, fmt.datetime(t), rows);
  });
  hit.addEventListener("pointerleave", () => { cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); hideTip(); });
  svg.append(hit);
  container.append(svg);
}

// Machine state timeline. opts: {start, end, segments:[{state,start,end,reason}]}
const STATE_COLOR = { running: "--good", down: "--critical", planned_stop: "--planned", unscheduled: "--idle", offline: "--offline" };
function timelineChart(container, opts) {
  clear(container);
  const W = Math.max(container.clientWidth, 300), H = 54;
  const m = { l: 0, r: 0, t: 4, b: 20 };
  const x = (t) => m.l + ((t - opts.start) / (opts.end - opts.start)) * (W - m.l - m.r);
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img", "aria-label": "machine state timeline" });
  svg.append(s("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b, fill: cssVar("--grid"), rx: 4 }));
  for (const sg of opts.segments) {
    const x0 = x(sg.start), x1 = x(sg.end);
    const r = s("rect", { x: x0, y: m.t, width: Math.max(1, x1 - x0), height: H - m.t - m.b, fill: cssVar(STATE_COLOR[sg.state] || "--offline") });
    r.addEventListener("pointermove", (ev) => showTip(ev, `${fmt.time(sg.start)} – ${fmt.time(sg.end)}`,
      [{ color: cssVar(STATE_COLOR[sg.state]), value: STATE_LABEL[sg.state] || sg.state, label: fmt.dur(sg.end - sg.start) },
       ...(sg.reason ? [{ value: sg.reason, label: "" }] : [])]));
    r.addEventListener("pointerleave", hideTip);
    svg.append(r);
  }
  for (const t of ticks(opts.start, opts.end, Math.max(2, Math.min(8, Math.floor(W / 110))))) {
    const lab = s("text", { x: Math.min(Math.max(x(t), 20), W - 20), y: H - 5, "text-anchor": "middle" }); lab.textContent = fmt.time(t); svg.append(lab);
  }
  container.append(svg);
  const used = [...new Set(opts.segments.map((sg) => sg.state))];
  container.append(el("div", { class: "legend" }, used.map((st) => el("span", {}, el("i", { style: { background: cssVar(STATE_COLOR[st]) } }), STATE_LABEL[st] || st))));
}

// Downtime pareto as an HTML bar list (reason, bar, value) - labels are always visible.
function paretoList(container, rows, max = 10) {
  clear(container);
  if (!rows.length) { container.append(el("div", { class: "muted" }, "No downtime in this period.")); return; }
  const top = rows.slice(0, max);
  const peak = Math.max(...top.map((r) => r.duration_s)) || 1;
  const g = el("div", { class: "pareto" });
  for (const r of top) {
    g.append(
      el("div", {}, r.reason),
      el("div", {}, el("div", { class: "bar", style: { width: (r.duration_s / peak) * 100 + "%" } })),
      el("div", { class: "muted" }, `${fmt.dur(r.duration_s)} · ${r.count}× · ${fmt.pct(r.share, 0)}`));
  }
  container.append(g);
}
