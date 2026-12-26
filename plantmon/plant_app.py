"""PLANT WEB APP: the web server each plant runs.

In plain English:
  This file defines every web address (URL) the plant app answers:
    - the pages people open in a browser (/, /reports, /history, /setup, /admin...)
      which are the HTML files in web/plant/
    - the /api/... addresses those pages call to get their data, as JSON
  Each "@app.get(...)" or "@app.post(...)" line below is one address. The function under it
  runs when someone opens that address and returns the data.

  "user: dict = viewer" means: anyone signed in may call it (operator, supervisor, admin).
  "user: dict = admin"  means: only admins may call it.

Common changes:
  - Add a new page: put an .html file in web/plant/, add its name to the "for page in (...)"
    list below, and add a link in web/static/common.js (PLANT_LINKS).
  - Let supervisors do something only admins can do now: change "admin" to "viewer" on that
    endpoint, and check the role inside it (if user["role"] not in ("supervisor", "admin"): ...).
  - Change what the floor view shows: live() below, and web/plant/index.html.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import logging
import os
import shutil
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__, reports
from .auth import Auth
from .collector import Collector, purge_old
from .config import PlantConfig, config_to_yaml, load_config, parse_config
from .db import PLANT_SCHEMA, Database
from .drivers import DriverError, make_driver
from .pwa import add_pwa_routes
from .shifts import current_or_last_shift, day_bounds, shift_at
from .sync import CorporateSync

log = logging.getLogger(__name__)
WEB = Path(__file__).parent / "web"


class AppState:
    def __init__(self, config_path: Path, db: Database):
        self.config_path = config_path
        self.cfg: PlantConfig = load_config(config_path)
        self.db = db
        self.collector: Optional[Collector] = None
        self.sync = CorporateSync(self)
        self.lock = threading.Lock()

    def start(self):
        self.collector = Collector(self.cfg, self.db)
        self.collector.start()
        self.sync = CorporateSync(self)
        self.sync.start()

    def stop(self):
        self.sync.stop()
        if self.collector:
            self.collector.stop()

    def reload(self, cfg: PlantConfig):
        with self.lock:
            self.stop()
            self.cfg = cfg
            self.start()


class ConfigText(BaseModel):
    text: str


class ConfigForm(BaseModel):
    config: dict  # the whole configuration as the Setup page edits it


class TestConn(BaseModel):
    connection_id: str
    text: Optional[str] = None  # either the YAML text (Advanced tab)...
    config: Optional[dict] = None  # ...or the form data (Setup page)


def _range(state: AppState, start: Optional[float], end: Optional[float], frm: Optional[str], to: Optional[str],
           default: str = "shift") -> tuple[float, float]:
    cfg = state.cfg
    now = time.time()
    if frm or to:
        d0 = dt.date.fromisoformat(frm or to)
        d1 = dt.date.fromisoformat(to or frm)
        if d1 < d0:
            d0, d1 = d1, d0
        if (d1 - d0).days > 400:
            raise HTTPException(400, "Choose a range of 400 days or less")
        return day_bounds(cfg, d0)[0], min(day_bounds(cfg, d1)[1], now)
    if start is not None:
        return start, min(end or now, now)
    if default == "today":
        w = current_or_last_shift(cfg, now)
        return day_bounds(cfg, w.day)[0], now
    w = current_or_last_shift(cfg, now)
    return w.start, min(w.end, now)


def _csv(rows: list[dict], cols: list[str], name: str) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for r in rows:
        w.writerow([r.get(c) for c in cols])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})


def create_plant_app(config_path: Path, db_path: Path, admin_password: Optional[str] = None,
                     start_collector: bool = True, secure_cookies: bool = False,
                     port: Optional[int] = None) -> FastAPI:
    config_path = Path(config_path)
    db = Database(db_path, PLANT_SCHEMA)
    state = AppState(config_path, db)
    auth = Auth(db, secure_cookies)
    generated = auth.ensure_admin(admin_password)
    if generated:
        log.warning("Created user 'admin' with password: %s  (change it after signing in)", generated)

    stop_purge = threading.Event()

    def purge_loop():
        while not stop_purge.wait(3600):
            try:
                purge_old(db, state.cfg)
            except Exception:
                log.exception("purge")

    @asynccontextmanager
    async def lifespan(app):
        if start_collector:
            state.start()
            threading.Thread(target=purge_loop, daemon=True, name="purge").start()
        yield
        stop_purge.set()
        if start_collector:
            state.stop()

    app = FastAPI(title="Plant Monitor", version=__version__, lifespan=lifespan)
    app.state.plant = state
    app.state.auth = auth
    app.include_router(auth.router())
    viewer = Depends(auth.current_user)
    admin = Depends(auth.admin_user)

    # ------------------------------------------------------------------ pages
    app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")
    add_pwa_routes(app, "Plant Monitor", "Plant Monitor", "Live OEE, downtime and production for the plant floor")
    for page in ("login", "index", "equipment", "reports", "history", "setup", "admin"):
        app.add_api_route(f"/{page}" if page != "index" else "/", _page("plant", page), include_in_schema=False)

    # ------------------------------------------------------------------ live
    @app.get("/api/plant")
    def plant(user: dict = viewer):
        cfg = state.cfg
        return {
            "plant_id": cfg.plant_id, "plant_name": cfg.plant_name, "timezone": cfg.timezone, "version": __version__,
            "lines": list(dict.fromkeys(e.line for e in cfg.equipment)),
            "equipment": [{"id": e.id, "name": e.name, "line": e.line, "ideal_rate": e.ideal_rate,
                           "unit_name": e.unit_name, "tags": [t.model_dump() for t in e.tags]} for e in cfg.equipment],
            "shifts": [s.model_dump() for s in cfg.shifts],
        }

    @app.get("/api/live")
    def live(user: dict = viewer):
        now = time.time()
        w = current_or_last_shift(state.cfg, now)
        s = reports.summary(db, state.cfg, w.start, min(w.end, now))
        oee = {m["id"]: m for m in s["equipment"]}
        machines = []
        for m in (state.collector.live() if state.collector else []):
            m["shift"] = oee.get(m["id"])
            machines.append(m)
        return {
            "ts": now,
            "shift": {"name": w.name, "start": w.start, "end": w.end, "day": w.day.isoformat(),
                      "active": shift_at(state.cfg, now) is not None},
            "total": s["total"],
            "lines": s["lines"],
            "equipment": machines,
            "connections": state.collector.conn_status if state.collector else {},
        }

    def _eq(eid: str):
        e = state.cfg.equipment_by_id(eid)
        if not e:
            raise HTTPException(404, "No such equipment")
        return e

    @app.get("/api/equipment/{eid}/timeline")
    def eq_timeline(eid: str, start: Optional[float] = None, end: Optional[float] = None,
                    frm: Optional[str] = Query(None, alias="from"), to: Optional[str] = None, user: dict = viewer):
        _eq(eid)
        a, b = _range(state, start, end, frm, to)
        return {"start": a, "end": b, "segments": reports.timeline(db, a, b, eid)}

    @app.get("/api/equipment/{eid}/hourly")
    def eq_hourly(eid: str, start: Optional[float] = None, end: Optional[float] = None,
                  frm: Optional[str] = Query(None, alias="from"), to: Optional[str] = None, user: dict = viewer):
        _eq(eid)
        a, b = _range(state, start, end, frm, to)
        return reports.hourly_counts(db, a, b, eid)

    @app.get("/api/equipment/{eid}/trend")
    def eq_trend(eid: str, tag: str, start: Optional[float] = None, end: Optional[float] = None,
                 frm: Optional[str] = Query(None, alias="from"), to: Optional[str] = None, user: dict = viewer):
        e = _eq(eid)
        if tag not in [t.name for t in e.tags]:
            raise HTTPException(404, "No such tag")
        a, b = _range(state, start, end, frm, to)
        return {"start": a, "end": b, "points": reports.trend(db, eid, tag, a, b)}

    # ------------------------------------------------------------------ reports
    def _ids(equipment: Optional[str]) -> Optional[list[str]]:
        return [x for x in equipment.split(",") if x] if equipment else None

    @app.get("/api/reports/summary")
    def rep_summary(start: Optional[float] = None, end: Optional[float] = None,
                    frm: Optional[str] = Query(None, alias="from"), to: Optional[str] = None,
                    equipment: Optional[str] = None, user: dict = viewer):
        a, b = _range(state, start, end, frm, to)
        return reports.summary(db, state.cfg, a, b, _ids(equipment))

    @app.get("/api/reports/production")
    def rep_production(start: Optional[float] = None, end: Optional[float] = None,
                       frm: Optional[str] = Query(None, alias="from"), to: Optional[str] = None,
                       group: str = Query("shift", pattern="^(shift|day|hour)$"), equipment: Optional[str] = None,
                       format: str = "json", user: dict = viewer):
        a, b = _range(state, start, end, frm, to, "today")
        rows = reports.production(db, state.cfg, a, b, group, _ids(equipment))
        if format == "csv":
            return _csv(rows, ["period", "line", "equipment", "good", "reject", "total", "run_seconds", "down_seconds",
                               "planned_stop_seconds", "availability", "performance", "quality", "oee"],
                        f"production_{state.cfg.plant_id}")
        return rows

    @app.get("/api/reports/downtime")
    def rep_downtime(start: Optional[float] = None, end: Optional[float] = None,
                     frm: Optional[str] = Query(None, alias="from"), to: Optional[str] = None,
                     equipment: Optional[str] = None, include_planned: bool = False, min_seconds: float = 0,
                     format: str = "json", user: dict = viewer):
        a, b = _range(state, start, end, frm, to, "today")
        states = ("down", "planned_stop") if include_planned else ("down",)
        evs = reports.downtime_events(db, state.cfg, a, b, _ids(equipment), states, min_seconds)
        if format == "csv":
            tz = state.cfg.tz
            for e in evs:
                e["start"] = dt.datetime.fromtimestamp(e["start_ts"], tz).strftime("%Y-%m-%d %H:%M:%S")
                e["end"] = dt.datetime.fromtimestamp(e["end_ts"], tz).strftime("%Y-%m-%d %H:%M:%S") if e["end_ts"] else ""
            return _csv(evs, ["start", "end", "line", "equipment", "state", "duration_s", "fault_code", "reason"],
                        f"downtime_{state.cfg.plant_id}")
        return {"start": a, "end": b, "events": evs[-2000:], "event_count": len(evs), "pareto": reports.pareto(evs)}

    # ------------------------------------------------------------------ admin
    @app.get("/api/admin/config", response_class=PlainTextResponse)
    def get_config(user: dict = admin):
        return state.config_path.read_text(encoding="utf-8")

    @app.post("/api/admin/config/validate")
    def validate_config(body: ConfigText, user: dict = admin):
        try:
            cfg = parse_config(body.text)
        except Exception as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "equipment": len(cfg.equipment), "connections": len(cfg.connections),
                "connection_ids": [c.id for c in cfg.connections]}

    def _save(text: str, cfg: PlantConfig, user: dict, source: str) -> dict:
        """Write the new config file (keeping a timestamped backup) and restart data collection."""
        if cfg.plant_id != state.cfg.plant_id:
            raise HTTPException(400, "plant_id cannot be changed here (history is keyed by it)")
        p = state.config_path
        backup = p.with_name(f"{p.stem}.{time.strftime('%Y%m%d-%H%M%S')}{p.suffix}.bak")
        shutil.copy2(p, backup)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, p)  # atomic: the file is never half-written
        auth.audit(user, "save_config", f"from={source} backup={backup.name}")
        if start_collector:
            state.reload(cfg)
        else:
            state.cfg = cfg
        return {"ok": True, "backup": backup.name}

    @app.put("/api/admin/config")
    def save_config(body: ConfigText, user: dict = admin):
        try:
            cfg = parse_config(body.text)
        except Exception as e:
            raise HTTPException(400, str(e))
        return _save(body.text, cfg, user, "yaml")

    # The Setup page works on the configuration as plain data (JSON) instead of YAML text.
    @app.get("/api/admin/config/form")
    def get_config_form(user: dict = admin):
        return state.cfg.model_dump(mode="json")

    @app.post("/api/admin/config/form/validate")
    def validate_config_form(body: ConfigForm, user: dict = admin):
        try:
            cfg = PlantConfig.model_validate(body.config)
        except Exception as e:
            return {"ok": False, "error": _friendly(e)}
        return {"ok": True, "yaml": config_to_yaml(cfg)}

    @app.put("/api/admin/config/form")
    def save_config_form(body: ConfigForm, user: dict = admin):
        try:
            cfg = PlantConfig.model_validate(body.config)
        except Exception as e:
            raise HTTPException(400, _friendly(e))
        return _save(config_to_yaml(cfg), cfg, user, "setup page")

    @app.post("/api/admin/test-connection")
    def test_connection(body: TestConn, user: dict = admin):
        """Reads (never writes) every tag configured on one connection and reports each result."""
        try:
            cfg = PlantConfig.model_validate(body.config) if body.config is not None else parse_config(body.text or "")
        except Exception as e:
            raise HTTPException(400, _friendly(e))
        conn = next((c for c in cfg.connections if c.id == body.connection_id), None)
        if not conn:
            raise HTTPException(404, "No such connection")
        tags = []
        for e in cfg.equipment:
            if e.connection == conn.id:
                s = e.signals
                for label, t in (("running", s.running), ("good_count", s.good_count), ("reject_count", s.reject_count),
                                 ("total_count", s.total_count), ("fault_code", s.fault_code),
                                 ("planned_stop", s.planned_stop)):
                    if t:
                        tags.append((e.name, label, t))
                tags += [(e.name, pt.name, pt.address) for pt in e.tags]
        addrs = list(dict.fromkeys(t[2] for t in tags))
        profile = None
        if conn.type == "simulator":
            from .drivers.simulator import simulator_profile
            profile = simulator_profile([e for e in cfg.equipment if e.connection == conn.id])
        drv = make_driver(conn, addrs, profile)
        t0 = time.time()
        try:
            vals = drv.read(addrs)
        except DriverError as e:
            return {"ok": False, "error": str(e), "results": []}
        finally:
            drv.close()
        return {
            "ok": True, "ms": round((time.time() - t0) * 1000),
            "results": [{"equipment": eq, "signal": lb, "address": a, "value": vals.get(a), "ok": vals.get(a) is not None}
                        for eq, lb, a in tags],
        }

    @app.get("/api/admin/status")
    def admin_status(user: dict = admin):
        size = 0
        for suffix in ("", "-wal"):
            f = Path(str(db_path) + suffix)
            if f.exists():
                size += f.stat().st_size
        counts = {t: db.one(f"SELECT COUNT(*) AS n FROM {t}")["n"]
                  for t in ("tag_samples", "production_minutes", "state_events")}
        return {
            "version": __version__,
            "db_path": str(db_path), "db_bytes": size, "rows": counts,
            "connections": state.collector.conn_status if state.collector else {},
            "corporate": {"configured": state.cfg.corporate is not None,
                          "url": state.cfg.corporate.url if state.cfg.corporate else None, **state.sync.status},
            "retention": state.cfg.retention.model_dump(),
            "addresses": lan_addresses(port),
        }

    return app


def _friendly(e: Exception) -> str:
    """Turn a validation error into short lines a person can act on, e.g.
    'equipment > 2 > ideal_rate: Input should be greater than 0'."""
    errors = getattr(e, "errors", None)
    if callable(errors):
        try:
            return "\n".join(f"{' > '.join(str(x) for x in err['loc']) or 'config'}: {err['msg']}" for err in errors())
        except Exception:
            pass
    return str(e)


def lan_addresses(port: Optional[int]) -> list[str]:
    """Web addresses other PCs can use to reach this server (best effort)."""
    import socket

    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # no packet is sent; this just picks the main network card
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    ips.discard("127.0.0.1")
    names = [socket.gethostname()] + sorted(ips)
    return [f"http://{n}:{port}" for n in names] if port else names


def _page(kind: str, name: str):
    path = WEB / kind / f"{name}.html"

    def handler():
        return FileResponse(path, headers={"Cache-Control": "no-cache"})

    handler.__name__ = f"page_{kind}_{name}"
    return handler
