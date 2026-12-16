"""Pushes this plant's live status and daily rollups to the corporate server.

The plant connects out to corporate (HTTPS), so corporate never needs a route into the
plant network. Rollups for the last 7 days are re-sent every time, so the corporate view
fills itself back in after a network outage.
"""
from __future__ import annotations

import logging
import threading
import time

import httpx

from . import __version__
from .reports import daily_rollups, summary
from .shifts import current_or_last_shift

log = logging.getLogger(__name__)


def build_payload(app_state) -> dict:
    cfg, db, col = app_state.cfg, app_state.db, app_state.collector
    now = time.time()
    w = current_or_last_shift(cfg, now)
    s = summary(db, cfg, w.start, min(w.end, now))
    live = {x["id"]: x for x in col.live()} if col else {}
    equipment = []
    for m in s["equipment"]:
        lv = live.get(m["id"], {})
        equipment.append({
            "id": m["id"], "name": m["name"], "line": m["line"],
            "state": lv.get("state", "offline"), "since": lv.get("since"), "reason": lv.get("reason"),
            "shift": {k: m[k] for k in ("good", "reject", "availability", "performance", "quality", "oee",
                                         "run_seconds", "down_seconds")},
        })
    return {
        "plant_id": cfg.plant_id,
        "plant_name": cfg.plant_name,
        "timezone": cfg.timezone,
        "version": __version__,
        "ts": now,
        "shift": {"name": w.name, "start": w.start, "end": w.end, "day": w.day.isoformat()},
        "shift_total": s["total"],
        "equipment": equipment,
        "connections": col.conn_status if col else {},
        "rollups": daily_rollups(db, cfg, 7),
    }


class CorporateSync:
    def __init__(self, app_state):
        self.state = app_state
        self.status = {"ok": None, "last_ok": None, "error": None}
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        link = self.state.cfg.corporate
        if not link:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="corporate-sync", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)

    def push_once(self):
        link = self.state.cfg.corporate
        payload = build_payload(self.state)
        r = httpx.post(
            link.url.rstrip("/") + "/api/ingest",
            json=payload,
            headers={"X-Plant-Key": link.plant_key},
            timeout=20,
            verify=link.verify_tls,
        )
        r.raise_for_status()

    def _run(self):
        self._stop.wait(5)
        while not self._stop.is_set():
            try:
                self.push_once()
                self.status = {"ok": True, "last_ok": time.time(), "error": None}
            except Exception as e:
                self.status = {**self.status, "ok": False, "error": str(e)[:300]}
                log.warning("corporate sync failed: %s", e)
            self._stop.wait(self.state.cfg.corporate.interval_s)
