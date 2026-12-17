"""OEE MATH: the formulas behind every Availability, Performance, Quality and OEE number.

Everything is computed from sums (seconds and counts), so it adds up correctly across
minutes, shifts, days, machines, lines and plants:

  Planned production time = run + down          (planned stops and unscheduled time excluded)
  Availability            = run / (run + down)
  Performance             = ideal_seconds / run  (ideal_seconds = parts made x ideal cycle time)
  Quality                 = good / (good + reject)
  OEE                     = A x P x Q

Common changes:
  - Count planned stops AGAINST availability: in metrics(), use
        planned = run + down + planned_stop_seconds
  - Stop capping Performance at 100%: delete the "min(p, 1.0)" line.
  - Show more decimals: change _r() at the bottom (4 = 0.1234 = 12.34%).
"""
from __future__ import annotations

from typing import Iterable, Optional

SUM_FIELDS = (
    "good",
    "reject",
    "ideal_seconds",
    "run_seconds",
    "down_seconds",
    "planned_stop_seconds",
    "unscheduled_seconds",
    "offline_seconds",
)


def _ratio(a: float, b: float) -> Optional[float]:
    return a / b if b > 0 else None


def metrics(totals: dict) -> dict:
    t = {k: float(totals.get(k) or 0) for k in SUM_FIELDS}
    total = t["good"] + t["reject"]
    planned = t["run_seconds"] + t["down_seconds"]
    a = _ratio(t["run_seconds"], planned)
    p = _ratio(t["ideal_seconds"], t["run_seconds"])
    if p is not None:
        p = min(p, 1.0)  # counts above rated speed usually mean the ideal rate is set too low
    q = _ratio(t["good"], total)
    oee = a * p * q if None not in (a, p, q) else (0.0 if planned > 0 and total == 0 else None)
    return {
        "good": int(t["good"]),
        "reject": int(t["reject"]),
        "total": int(total),
        "run_seconds": round(t["run_seconds"], 1),
        "down_seconds": round(t["down_seconds"], 1),
        "planned_stop_seconds": round(t["planned_stop_seconds"], 1),
        "unscheduled_seconds": round(t["unscheduled_seconds"], 1),
        "offline_seconds": round(t["offline_seconds"], 1),
        "planned_seconds": round(planned, 1),
        "ideal_seconds": round(t["ideal_seconds"], 1),
        "availability": _r(a),
        "performance": _r(p),
        "quality": _r(q),
        "oee": _r(oee),
    }


def sum_rows(rows: Iterable[dict]) -> dict:
    out = {k: 0.0 for k in SUM_FIELDS}
    for r in rows:
        for k in SUM_FIELDS:
            out[k] += float(r.get(k) or 0)
    return out


def _r(v: Optional[float]) -> Optional[float]:
    return None if v is None else round(v, 4)
