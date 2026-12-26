"""SHIFT CALENDAR: which shift is running at a given moment, and shift/day start and end times.

In plain English:
  Shifts come from the configuration (start, end, days). A shift that ends after midnight
  belongs to the day it STARTS, so Monday's night shift (22:00-06:00) is reported on Monday.
  A "production day" runs from the first shift's start to the last shift's end.
  With no shifts configured, every day is one 24-hour "All day" shift from midnight.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Optional

from .config import PlantConfig, Shift


@dataclass(frozen=True)
class ShiftWindow:
    name: str
    start: float  # epoch seconds
    end: float
    day: dt.date  # production day = local date the shift starts


def _window(shift: Shift, day: dt.date, tz) -> ShiftWindow:
    s = dt.datetime.combine(day, dt.time.fromisoformat(shift.start), tz)
    e = dt.datetime.combine(day, dt.time.fromisoformat(shift.end), tz)
    if e <= s:
        e += dt.timedelta(days=1)
    return ShiftWindow(shift.name, s.timestamp(), e.timestamp(), day)


def _all_day(day: dt.date, tz) -> ShiftWindow:
    s = dt.datetime.combine(day, dt.time(0), tz)
    e = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(0), tz)
    return ShiftWindow("All day", s.timestamp(), e.timestamp(), day)


def shifts_for_day(cfg: PlantConfig, day: dt.date) -> list[ShiftWindow]:
    tz = cfg.tz
    if not cfg.shifts:
        return [_all_day(day, tz)]
    out = [_window(s, day, tz) for s in cfg.shifts if day.weekday() in s.days]
    return sorted(out, key=lambda w: w.start)


def shift_at(cfg: PlantConfig, ts: float) -> Optional[ShiftWindow]:
    """The shift running at ts, or None when the plant is not scheduled."""
    local = dt.datetime.fromtimestamp(ts, cfg.tz).date()
    for day in (local - dt.timedelta(days=1), local):
        for w in shifts_for_day(cfg, day):
            if w.start <= ts < w.end:
                return w
    return None


def current_or_last_shift(cfg: PlantConfig, ts: float) -> ShiftWindow:
    """The running shift, else the most recent one (for 'this shift' dashboards between shifts)."""
    w = shift_at(cfg, ts)
    if w:
        return w
    local = dt.datetime.fromtimestamp(ts, cfg.tz).date()
    for back in range(0, 8):
        day = local - dt.timedelta(days=back)
        past = [w for w in shifts_for_day(cfg, day) if w.end <= ts]
        if past:
            return past[-1]
    return _all_day(local, cfg.tz)


def day_bounds(cfg: PlantConfig, day: dt.date) -> tuple[float, float]:
    """Start/end of a production day: first shift start to last shift end (or local midnight)."""
    ws = shifts_for_day(cfg, day)
    if not ws or not cfg.shifts:
        w = _all_day(day, cfg.tz)
        return w.start, w.end
    return min(w.start for w in ws), max(w.end for w in ws)


def local_day(cfg: PlantConfig, ts: float) -> dt.date:
    w = shift_at(cfg, ts)
    return w.day if w else dt.datetime.fromtimestamp(ts, cfg.tz).date()
