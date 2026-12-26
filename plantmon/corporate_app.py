"""CORPORATE WEB APP: the overview server that shows every plant.

In plain English:
  Plants send ("push") their data here every minute to /api/ingest, using a plant key.
  This server stores each plant's latest live status and its daily totals, and shows them
  on the pages in web/corporate/. It never connects to a plant or a PLC itself.

Common changes:
  - A plant shows "Not reporting" too soon or too late: STALE_S below (seconds).
  - Add a figure to the all-plants page: overview() below, and web/corporate/index.html.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import logging
import secrets
import time
from collections import defaultdict
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .auth import Auth, sha
from .db import CORPORATE_SCHEMA, Database
from .oee import metrics, sum_rows
from .plant_app import WEB, _page
from .pwa import add_pwa_routes

log = logging.getLogger(__name__)
STALE_S = 300  # a plant not heard from in 5 minutes is shown as offline


class PlantIn(BaseModel):
    plant_id: str = Field(..., pattern=r"^[A-Za-z0-9_-]+$", max_length=64)
    plant_name: str = Field(..., min_length=1, max_length=200)
    url: str = ""


def create_corporate_app(db_path: Path, admin_password: Optional[str] = None, secure_cookies: bool = False) -> FastAPI:
    db = Database(db_path, CORPORATE_SCHEMA)
    auth = Auth(db, secure_cookies)
    generated = auth.ensure_admin(admin_password)
    if generated:
        log.warning("Created user 'admin' with password: %s  (change it after signing in)", generated)

    app = FastAPI(title="Plant Monitor - Corporate", version=__version__)
    app.state.auth = auth
    app.include_router(auth.router())
    viewer = Depends(auth.current_user)
    admin = Depends(auth.admin_user)

    app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")
    add_pwa_routes(app, "Plant Monitor Corporate", "Plants", "OEE, downtime and production across all plants")
    for page in ("login", "index", "plant", "reports", "admin"):
        app.add_api_route(f"/{page}" if page != "index" else "/", _page("corporate", page), include_in_schema=False)

    # ------------------------------------------------------------------ ingest (plant -> corporate)
    @app.post("/api/ingest")
    def ingest(payload: dict, x_plant_key: str = Header(...)):
        pid = str(payload.get("plant_id", ""))
        p = db.one("SELECT key_hash FROM plants WHERE plant_id=?", (pid,))
        if not p or not secrets.compare_digest(p["key_hash"], sha(x_plant_key)):
            raise HTTPException(401, "Unknown plant or wrong key")
        rollups = payload.pop("rollups", []) or []
        try:
            rows = [(pid, str(r["equipment_id"]), str(r["day"]), str(r["equipment_name"]), str(r["line"]),
                     int(r["good"]), int(r["reject"]), float(r["ideal_seconds"]), float(r["run_seconds"]),
                     float(r["down_seconds"]), float(r["planned_stop_seconds"]), int(r.get("down_events", 0)),
                     json.dumps(r.get("top_reasons", []))) for r in rollups]
            dt.date.fromisoformat(rows[0][2]) if rows else None
        except (KeyError, TypeError, ValueError) as e:
            raise HTTPException(400, f"Malformed rollup: {e}")
        with db.connect() as c:
            c.execute("UPDATE plants SET last_seen_ts=?, last_status=? WHERE plant_id=?",
                      (time.time(), json.dumps(payload), pid))
            c.executemany(
                """INSERT INTO daily_rollups(plant_id,equipment_id,day,equipment_name,line,good,reject,ideal_seconds,
                   run_seconds,down_seconds,planned_stop_seconds,down_events,top_reasons)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(plant_id,equipment_id,day) DO UPDATE SET
                   equipment_name=excluded.equipment_name, line=excluded.line, good=excluded.good,
                   reject=excluded.reject, ideal_seconds=excluded.ideal_seconds, run_seconds=excluded.run_seconds,
                   down_seconds=excluded.down_seconds, planned_stop_seconds=excluded.planned_stop_seconds,
                   down_events=excluded.down_events, top_reasons=excluded.top_reasons""",
                rows,
            )
        return {"ok": True, "rollups": len(rollups)}

    # ------------------------------------------------------------------ overview
    def _plants() -> list[dict]:
        now = time.time()
        out = []
        for p in db.query("SELECT plant_id, plant_name, url, last_seen_ts, last_status FROM plants ORDER BY plant_name"):
            st = json.loads(p["last_status"]) if p["last_status"] else None
            online = bool(p["last_seen_ts"] and now - p["last_seen_ts"] < STALE_S)
            eqs = (st or {}).get("equipment", [])
            counts = defaultdict(int)
            for e in eqs:
                counts[e["state"] if online else "offline"] += 1
            out.append({
                "plant_id": p["plant_id"], "plant_name": p["plant_name"], "url": p["url"],
                "last_seen_ts": p["last_seen_ts"], "online": online,
                "shift": (st or {}).get("shift"), "shift_total": (st or {}).get("shift_total"),
                "state_counts": counts, "equipment_count": len(eqs),
            })
        return out

    @app.get("/api/overview")
    def overview(user: dict = viewer):
        today = dt.date.today()
        start = (today - dt.timedelta(days=6)).isoformat()
        rows = db.query("SELECT * FROM daily_rollups WHERE day >= ?", (start,))
        by_plant = defaultdict(list)
        for r in rows:
            by_plant[r["plant_id"]].append(r)
        plants = _plants()
        for p in plants:
            p["week"] = metrics(sum_rows(by_plant.get(p["plant_id"], [])))
        week_total = metrics(sum_rows(rows))
        return {"ts": time.time(), "plants": plants, "week_total": week_total}

    @app.get("/api/plants/{pid}")
    def plant_detail(pid: str, days: int = Query(14, ge=1, le=400), user: dict = viewer):
        p = db.one("SELECT plant_id, plant_name, url, last_seen_ts, last_status FROM plants WHERE plant_id=?", (pid,))
        if not p:
            raise HTTPException(404, "No such plant")
        start = (dt.date.today() - dt.timedelta(days=days - 1)).isoformat()
        rows = db.query("SELECT * FROM daily_rollups WHERE plant_id=? AND day >= ? ORDER BY day", (pid, start))
        by_day = defaultdict(list)
        by_eq = defaultdict(list)
        reasons = defaultdict(lambda: {"count": 0, "duration_s": 0.0})
        for r in rows:
            by_day[r["day"]].append(r)
            by_eq[r["equipment_id"]].append(r)
            for t in json.loads(r["top_reasons"]):
                reasons[t["reason"]]["count"] += t["count"]
                reasons[t["reason"]]["duration_s"] += t["duration_s"]
        status = json.loads(p["last_status"]) if p["last_status"] else None
        return {
            "plant_id": pid, "plant_name": p["plant_name"], "url": p["url"], "last_seen_ts": p["last_seen_ts"],
            "online": bool(p["last_seen_ts"] and time.time() - p["last_seen_ts"] < STALE_S),
            "status": status,
            "days": [{"day": d, **metrics(sum_rows(rs))} for d, rs in sorted(by_day.items())],
            "equipment": [{"equipment_id": eid, "name": rs[-1]["equipment_name"], "line": rs[-1]["line"],
                           **metrics(sum_rows(rs))} for eid, rs in by_eq.items()],
            "total": metrics(sum_rows(rows)),
            "top_reasons": sorted(({"reason": k, **v} for k, v in reasons.items()), key=lambda x: -x["duration_s"])[:10],
        }

    @app.get("/api/reports/compare")
    def compare(frm: str = Query(..., alias="from"), to: str = Query(...), group: str = Query("plant", pattern="^(plant|day|line)$"),
                format: str = "json", user: dict = viewer):
        rows = db.query(
            """SELECT r.*, p.plant_name FROM daily_rollups r JOIN plants p USING(plant_id)
               WHERE day >= ? AND day <= ? ORDER BY day""", (frm, to))
        acc = defaultdict(list)
        for r in rows:
            key = {"plant": (r["plant_name"],), "day": (r["day"], r["plant_name"]),
                   "line": (r["plant_name"], r["line"])}[group]
            acc[key].append(r)
        out = []
        for k, rs in acc.items():
            out.append({"key": " / ".join(k), "plant": rs[0]["plant_name"],
                        "day": rs[0]["day"] if group == "day" else "", "line": rs[0]["line"] if group == "line" else "",
                        "down_events": sum(r["down_events"] for r in rs), **metrics(sum_rows(rs))})
        out.sort(key=lambda r: r["key"])
        if format == "csv":
            cols = ["plant", "day", "line", "good", "reject", "run_seconds", "down_seconds", "down_events",
                    "availability", "performance", "quality", "oee"]
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(cols)
            for r in out:
                w.writerow([r.get(c) for c in cols])
            return Response(buf.getvalue(), media_type="text/csv",
                            headers={"Content-Disposition": 'attachment; filename="plant_comparison.csv"'})
        return out

    # ------------------------------------------------------------------ admin: plants
    @app.get("/api/admin/plants")
    def list_plants(user: dict = admin):
        return db.query("SELECT plant_id, plant_name, url, created_ts, last_seen_ts FROM plants ORDER BY plant_name")

    @app.post("/api/admin/plants")
    def add_plant(body: PlantIn, user: dict = admin):
        """Registers a plant and returns its key once. Put the key in that plant's config (corporate.plant_key)."""
        key = "pk_" + secrets.token_urlsafe(32)
        exists = db.one("SELECT 1 AS x FROM plants WHERE plant_id=?", (body.plant_id,))
        with db.connect() as c:
            if exists:
                c.execute("UPDATE plants SET plant_name=?, url=?, key_hash=? WHERE plant_id=?",
                          (body.plant_name, body.url, sha(key), body.plant_id))
            else:
                c.execute("INSERT INTO plants(plant_id,plant_name,key_hash,url,created_ts) VALUES (?,?,?,?,?)",
                          (body.plant_id, body.plant_name, sha(key), body.url, time.time()))
        auth.audit(user, "issue_plant_key" if exists else "add_plant", body.plant_id)
        return {"plant_id": body.plant_id, "plant_key": key}

    @app.delete("/api/admin/plants/{pid}")
    def delete_plant(pid: str, user: dict = admin):
        with db.connect() as c:
            c.execute("DELETE FROM daily_rollups WHERE plant_id=?", (pid,))
            c.execute("DELETE FROM plants WHERE plant_id=?", (pid,))
        auth.audit(user, "delete_plant", pid)
        return {"ok": True}

    return app
