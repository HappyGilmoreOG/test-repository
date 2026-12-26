"""REPORT QUERIES: the numbers behind the dashboards and the Reports page.

In plain English:
  The collector stores one row per machine per minute (production_minutes) plus a list of
  state changes (state_events). Everything here reads those tables and adds them up:
    summary()          OEE for a time range, per machine, per line and in total
    production()       the same, split by shift, day or hour (Reports > Production)
    downtime_events()  the list of stops in a time range (Reports > Downtime)
    pareto()           downtime grouped by reason, biggest first
    timeline()         coloured state bar on the machine page
    trend()            history of one process value, averaged when the range is long
    daily_rollups()    per-day totals sent to the corporate server

Common changes:
  - Add a column to a report: add the value in production() (the dict built at the end),
    then show it in web/plant/reports.html (the table(...) call in runProduction) and,
    for CSV export, in plant_app.py (the column list in rep_production).
  - Make long trends smoother or more detailed: max_points in trend().
"""
from __future__ import annotations

import bisect
import datetime as dt
import time
from collections import defaultdict
from typing import Optional

from .config import PlantConfig
from .db import Database
from .oee import SUM_FIELDS, metrics, sum_rows
from .shifts import ShiftWindow, day_bounds, shifts_for_day


def _eq_filter(eq_ids: Optional[list[str]]) -> tuple[str, list]:
    if not eq_ids:
        return "", []
    return f" AND equipment_id IN ({','.join('?' * len(eq_ids))})", list(eq_ids)


def minute_rows(db: Database, start: float, end: float, eq_ids=None) -> list[dict]:
    f, p = _eq_filter(eq_ids)
    return db.query(
        f"SELECT * FROM production_minutes WHERE minute_ts >= ? AND minute_ts < ?{f} ORDER BY minute_ts",
        [int(start // 60 * 60), end, *p],
    )


def summary(db: Database, cfg: PlantConfig, start: float, end: float, eq_ids=None) -> dict:
    """OEE per machine and for the whole selection over [start, end)."""
    f, p = _eq_filter(eq_ids)
    rows = db.query(
        f"""SELECT equipment_id, {', '.join(f'SUM({k}) AS {k}' for k in SUM_FIELDS)}
            FROM production_minutes WHERE minute_ts >= ? AND minute_ts < ?{f} GROUP BY equipment_id""",
        [int(start // 60 * 60), end, *p],
    )
    by = {r["equipment_id"]: r for r in rows}
    eqs = [e for e in cfg.equipment if not eq_ids or e.id in eq_ids]
    per = []
    for e in eqs:
        m = metrics(by.get(e.id, {}))
        m.update(id=e.id, name=e.name, line=e.line, unit_name=e.unit_name)
        per.append(m)
    lines = defaultdict(list)
    for e in eqs:
        lines[e.line].append(by.get(e.id, {}))
    return {
        "start": start,
        "end": end,
        "equipment": per,
        "lines": [{"line": ln, **metrics(sum_rows(rs))} for ln, rs in lines.items()],
        "total": metrics(sum_rows(by.get(e.id, {}) for e in eqs)),
    }


def _windows(cfg: PlantConfig, start: float, end: float) -> list[ShiftWindow]:
    d0 = dt.datetime.fromtimestamp(start, cfg.tz).date() - dt.timedelta(days=1)
    d1 = dt.datetime.fromtimestamp(end, cfg.tz).date()
    ws = []
    d = d0
    while d <= d1:
        ws += shifts_for_day(cfg, d)
        d += dt.timedelta(days=1)
    return sorted(ws, key=lambda w: w.start)


def production(db: Database, cfg: PlantConfig, start: float, end: float, group: str = "shift", eq_ids=None) -> list[dict]:
    """Production and OEE grouped by shift, day or hour (and machine)."""
    rows = minute_rows(db, start, end, eq_ids)
    names = {e.id: e for e in cfg.equipment}
    ws = _windows(cfg, start, end)
    starts = [w.start for w in ws]
    acc: dict[tuple, dict] = {}
    for r in rows:
        ts = r["minute_ts"] + 30
        if group == "hour":
            h = dt.datetime.fromtimestamp(r["minute_ts"], cfg.tz).replace(minute=0, second=0, microsecond=0)
            key, label, pstart = (h.timestamp(),), h.strftime("%Y-%m-%d %H:00"), h.timestamp()
        else:
            i = bisect.bisect_right(starts, ts) - 1
            w = ws[i] if i >= 0 and ws[i].start <= ts < ws[i].end else None
            if w is None:
                day = dt.datetime.fromtimestamp(ts, cfg.tz).date()
                if group == "shift":
                    if not (r["run_seconds"] or r["down_seconds"] or r["good"] or r["reject"]):
                        continue  # nothing happened outside any shift
                    key, label, pstart = (day.isoformat(), "Unscheduled"), f"{day} Unscheduled", day_bounds(cfg, day)[0]
                else:
                    key, label, pstart = (day.isoformat(),), day.isoformat(), day_bounds(cfg, day)[0]
            elif group == "shift":
                key, label, pstart = (w.day.isoformat(), w.name), f"{w.day} {w.name}", w.start
            else:
                key, label, pstart = (w.day.isoformat(),), w.day.isoformat(), day_bounds(cfg, w.day)[0]
        k = (*key, r["equipment_id"])
        a = acc.get(k)
        if a is None:
            a = acc[k] = {"period": label, "period_start": pstart, "equipment_id": r["equipment_id"], **{f: 0.0 for f in SUM_FIELDS}}
        for f in SUM_FIELDS:
            a[f] += r[f] or 0
    out = []
    for a in sorted(acc.values(), key=lambda a: (a["period_start"], a["equipment_id"])):
        e = names.get(a["equipment_id"])
        out.append({
            "period": a["period"],
            "period_start": a["period_start"],
            "equipment_id": a["equipment_id"],
            "equipment": e.name if e else a["equipment_id"],
            "line": e.line if e else "",
            **metrics(a),
        })
    return out


def downtime_events(db: Database, cfg: PlantConfig, start: float, end: float, eq_ids=None,
                    states=("down",), min_seconds: float = 0) -> list[dict]:
    f, p = _eq_filter(eq_ids)
    now = time.time()
    rows = db.query(
        f"""SELECT * FROM state_events WHERE start_ts < ? AND COALESCE(end_ts, ?) > ?
            AND state IN ({','.join('?' * len(states))}){f} ORDER BY start_ts""",
        [end, now, start, *states, *p],
    )
    names = {e.id: e for e in cfg.equipment}
    out = []
    for r in rows:
        s, e = max(r["start_ts"], start), min(r["end_ts"] or now, end)
        dur = e - s
        if dur < min_seconds:
            continue
        eq = names.get(r["equipment_id"])
        out.append({
            "id": r["id"],
            "equipment_id": r["equipment_id"],
            "equipment": eq.name if eq else r["equipment_id"],
            "line": eq.line if eq else "",
            "state": r["state"],
            "start_ts": r["start_ts"],
            "end_ts": r["end_ts"],
            "duration_s": round(dur, 1),
            "fault_code": r["fault_code"],
            "reason": r["reason"] or ("Planned stop" if r["state"] == "planned_stop" else "Unassigned"),
            "open": r["end_ts"] is None,
        })
    return out


def pareto(events: list[dict]) -> list[dict]:
    acc: dict[str, dict] = {}
    for e in events:
        a = acc.setdefault(e["reason"], {"reason": e["reason"], "count": 0, "duration_s": 0.0})
        a["count"] += 1
        a["duration_s"] += e["duration_s"]
    total = sum(a["duration_s"] for a in acc.values()) or 1
    out = sorted(acc.values(), key=lambda a: -a["duration_s"])
    cum = 0.0
    for a in out:
        a["duration_s"] = round(a["duration_s"], 1)
        cum += a["duration_s"]
        a["share"] = round(a["duration_s"] / total, 4)
        a["cumulative"] = round(cum / total, 4)
    return out


def timeline(db: Database, start: float, end: float, eq_id: str) -> list[dict]:
    now = time.time()
    rows = db.query(
        """SELECT state, start_ts, end_ts, reason FROM state_events
           WHERE equipment_id=? AND start_ts < ? AND COALESCE(end_ts, ?) > ? ORDER BY start_ts""",
        (eq_id, end, now, start),
    )
    return [{"state": r["state"], "start": max(r["start_ts"], start), "end": min(r["end_ts"] or now, end),
             "reason": r["reason"]} for r in rows]


def trend(db: Database, eq_id: str, tag: str, start: float, end: float, max_points: int = 600) -> list[list]:
    """Tag history, averaged into at most max_points buckets so long ranges stay fast."""
    n = db.one("SELECT COUNT(*) AS n FROM tag_samples WHERE equipment_id=? AND tag=? AND ts>=? AND ts<?",
               (eq_id, tag, start, end))["n"]
    if n <= max_points:
        rows = db.query("SELECT ts, value FROM tag_samples WHERE equipment_id=? AND tag=? AND ts>=? AND ts<? ORDER BY ts",
                        (eq_id, tag, start, end))
        return [[r["ts"], r["value"]] for r in rows]
    bucket = (end - start) / max_points
    rows = db.query(
        """SELECT MIN(ts) AS ts, AVG(value) AS value, MIN(value) AS lo, MAX(value) AS hi FROM tag_samples
           WHERE equipment_id=? AND tag=? AND ts>=? AND ts<? GROUP BY CAST((ts-?)/? AS INTEGER) ORDER BY ts""",
        (eq_id, tag, start, end, start, bucket),
    )
    return [[r["ts"], round(r["value"], 4), r["lo"], r["hi"]] for r in rows]


def hourly_counts(db: Database, start: float, end: float, eq_id: Optional[str] = None) -> list[dict]:
    f, p = _eq_filter([eq_id] if eq_id else None)
    rows = db.query(
        f"""SELECT (minute_ts/3600)*3600 AS hour, SUM(good) AS good, SUM(reject) AS reject,
            SUM(ideal_seconds) AS ideal_seconds, SUM(run_seconds) AS run_seconds, SUM(down_seconds) AS down_seconds
            FROM production_minutes WHERE minute_ts >= ? AND minute_ts < ?{f} GROUP BY hour ORDER BY hour""",
        [int(start // 60 * 60), end, *p],
    )
    return rows


def daily_rollups(db: Database, cfg: PlantConfig, days: int = 7) -> list[dict]:
    """Per machine per production day, for the corporate server."""
    today = dt.datetime.now(cfg.tz).date()
    start = day_bounds(cfg, today - dt.timedelta(days=days - 1))[0]
    end = time.time()
    rows = production(db, cfg, start, end, "day")
    events = downtime_events(db, cfg, start, end)
    reasons: dict[tuple, list] = defaultdict(list)
    ws = _windows(cfg, start, end)
    starts = [w.start for w in ws]
    for ev in events:
        i = bisect.bisect_right(starts, ev["start_ts"]) - 1
        if i >= 0 and ws[i].start <= ev["start_ts"] < ws[i].end:
            day = ws[i].day
        else:
            day = dt.datetime.fromtimestamp(ev["start_ts"], cfg.tz).date()
        reasons[(ev["equipment_id"], day.isoformat())].append(ev)
    out = []
    for r in rows:
        if r["period"] == "Unscheduled":
            continue
        evs = reasons.get((r["equipment_id"], r["period"]), [])
        out.append({
            "equipment_id": r["equipment_id"], "equipment_name": r["equipment"], "line": r["line"],
            "day": r["period"], "good": r["good"], "reject": r["reject"], "ideal_seconds": r["ideal_seconds"],
            "run_seconds": r["run_seconds"], "down_seconds": r["down_seconds"],
            "planned_stop_seconds": r["planned_stop_seconds"], "down_events": len(evs),
            "top_reasons": pareto(evs)[:5],
        })
    return out
