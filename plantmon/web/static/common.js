/*
  SHARED HELPERS used by every page.

    api(path)        fetch data from the server; sends you to the sign-in page if needed
    el(tag, ...)     build a piece of the page, e.g. el("div", {class: "card"}, "Hello")
    fmt.*            number/percent/duration/time formatting used everywhere
    shell(...)       draws the top menu bar; the menu links are PLANT_LINKS / CORP_LINKS below
    table(cols, rows) builds a table; each col is {label, key, num, fmt}

  Text from the server is always inserted as plain text (never as HTML), so a machine name
  like "<b>Filler</b>" shows literally instead of changing the page.
*/
"use strict";

const PM = {
  tz: undefined, // plant timezone, set by pages that know it
  user: null,
};

async function api(path, opts = {}) {
  const o = { credentials: "same-origin", headers: {}, ...opts };
  if (o.body && typeof o.body !== "string") {
    o.headers["Content-Type"] = "application/json";
    o.body = JSON.stringify(o.body);
  }
  const r = await fetch(path, o);
  if (r.status === 401 && !path.startsWith("/api/login")) {
    location.href = "/login?next=" + encodeURIComponent(location.pathname + location.search);
    throw new Error("Not signed in");
  }
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) {
    let msg = data && data.detail ? data.detail : data;
    if (Array.isArray(msg)) msg = msg.map((d) => `${(d.loc || []).join(".")}: ${d.msg}`).join("\n");
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

// el("div", {class: "x", onclick: fn}, "text", child, ...)
function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (k === "class") n.className = v;
    else if (k === "style" && typeof v === "object") Object.assign(n.style, v);
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) {
    if (k == null || k === false) continue;
    n.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return n;
}
const $ = (s, root = document) => root.querySelector(s);
function clear(n) { while (n.firstChild) n.removeChild(n.firstChild); return n; }

// ── formatting ──
const fmt = {
  pct: (v, d = 1) => (v == null ? "–" : (v * 100).toFixed(d) + "%"),
  num: (v, d = 0) => (v == null ? "–" : Number(v).toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d })),
  dur(s) {
    if (s == null) return "–";
    s = Math.max(0, Math.round(s));
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    if (h) return `${h}h ${String(m).padStart(2, "0")}m`;
    if (m) return `${m}m ${String(sec).padStart(2, "0")}s`;
    return `${sec}s`;
  },
  time: (ts) => (ts == null ? "–" : new Date(ts * 1000).toLocaleTimeString([], { timeZone: PM.tz, hour: "2-digit", minute: "2-digit" })),
  datetime: (ts) => (ts == null ? "–" : new Date(ts * 1000).toLocaleString([], { timeZone: PM.tz, month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" })),
  ago(ts) {
    if (!ts) return "never";
    const s = Date.now() / 1000 - ts;
    if (s < 90) return `${Math.round(s)}s ago`;
    if (s < 5400) return `${Math.round(s / 60)} min ago`;
    if (s < 172800) return `${Math.round(s / 3600)} h ago`;
    return `${Math.round(s / 86400)} days ago`;
  },
  bytes(b) {
    const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0;
    while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; }
    return `${b.toFixed(i ? 1 : 0)} ${u[i]}`;
  },
};
const STATE_LABEL = { running: "Running", down: "Down", planned_stop: "Planned stop", unscheduled: "Not scheduled", offline: "No data" };
function badge(state, text) { return el("span", { class: `badge ${state}` }, text || STATE_LABEL[state] || state); }

// Date in the plant's timezone as YYYY-MM-DD.
function plantDate(offsetDays = 0) {
  const d = new Date(Date.now() + offsetDays * 86400000);
  const p = new Intl.DateTimeFormat("en-CA", { timeZone: PM.tz, year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(d);
  const g = (t) => p.find((x) => x.type === t).value;
  return `${g("year")}-${g("month")}-${g("day")}`;
}

// ── page shell ──
async function shell(brand, links, active) {
  const me = await api("/api/me");
  PM.user = me;
  const nav = el("nav", {}, links
    .filter((l) => !l.admin || me.role === "admin")
    .map((l) => el("a", { href: l.href, class: l.href === active ? "active" : null }, l.label)));
  const bar = el("header", { class: "topbar" },
    el("div", { class: "brand" }, brand),
    nav,
    el("div", { class: "user" }, `${me.display_name || me.username} · ${me.role}`,
      el("button", { class: "secondary", style: { color: "inherit", borderColor: "rgba(255,255,255,.3)", padding: "4px 10px" },
        onclick: async () => { await api("/api/logout", { method: "POST" }); location.href = "/login"; } }, "Sign out")));
  document.body.prepend(bar);
  return me;
}
// Top menu of the plant app. "admin: true" hides a link from operators and supervisors.
const PLANT_LINKS = [
  { href: "/", label: "Floor" },
  { href: "/reports", label: "Reports" },
  { href: "/history", label: "History" },
  { href: "/setup", label: "Setup", admin: true },
  { href: "/admin", label: "Admin", admin: true },
];
const CORP_LINKS = [
  { href: "/", label: "All plants" },
  { href: "/reports", label: "Compare" },
  { href: "/admin", label: "Admin", admin: true },
];

function showMsg(box, text, ok = false) {
  box.className = "msg " + (ok ? "ok" : "err");
  box.textContent = text;
  box.classList.remove("hidden");
}

function download(url) { const a = el("a", { href: url, download: "" }); document.body.append(a); a.click(); a.remove(); }

// Simple table builder: cols = [{label, key | get(row), num, fmt}]
function table(cols, rows) {
  return el("div", { class: "table-wrap" }, el("table", {},
    el("thead", {}, el("tr", {}, cols.map((c) => el("th", { class: c.num ? "num" : null }, c.label)))),
    el("tbody", {}, rows.map((r) => el("tr", {}, cols.map((c) => {
      const v = c.get ? c.get(r) : r[c.key];
      return el("td", { class: c.num ? "num" : null }, c.fmt ? c.fmt(v, r) : v);
    }))))));
}

// Installable app: register the service worker (see plantmon/pwa.py). Harmless where unsupported.
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));
}
