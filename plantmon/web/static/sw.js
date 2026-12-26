/*
  SERVICE WORKER for the installable app (see plantmon/pwa.py).
  - Page styling, scripts and icons (/static/...): served from a local copy, refreshed in the background.
  - Pages: always loaded live; if the server can't be reached, the "offline" page is shown.
  - Data (/api/...): never touched here, never stored. Always live from the server.
*/
const CACHE = "plantmon-__VERSION__";
const PRECACHE = ["/offline", "/static/app.css", "/static/common.js", "/static/charts.js",
  "/static/icons/icon-192.png", "/static/icons/favicon.png"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll(PRECACHE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  // Remove copies from older versions.
  event.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== location.origin || url.pathname.startsWith("/api/")) return; // live data: hands off

  if (req.mode === "navigate") {
    event.respondWith(fetch(req).catch(() => caches.match("/offline")));
    return;
  }
  if (url.pathname.startsWith("/static/")) {
    // Use the local copy straight away, and fetch a fresh one for next time.
    event.respondWith(caches.open(CACHE).then(async (cache) => {
      const cached = await cache.match(req);
      const fresh = fetch(req).then((res) => { if (res.ok) cache.put(req, res.clone()); return res; }).catch(() => cached);
      return cached || fresh;
    }));
  }
});
