"""A fake PLC for demos and training. Tag names are interpreted by their ending:
...Running (BOOL), ...GoodCount / ...RejectCount / ...TotalCount (counters),
...FaultCode, ...PlannedStop, anything else = a wandering analog value."""
from __future__ import annotations

import math
import random
import time
import zlib
from typing import Any

from ..config import Connection
from .base import Driver


class _Machine:
    def __init__(self, seed: int, ideal_rate: float | None = None):
        self.rng = random.Random(seed)
        self.rate = ideal_rate or (60 + seed % 120)  # parts per minute at full speed
        self.running = True
        self.fault = 0
        self.planned = False
        self.until = time.time() + self.rng.uniform(60, 600)
        self.good = self.rng.randint(0, 100000)
        self.reject = self.rng.randint(0, 500)
        self.last = time.time()
        self.carry = 0.0

    def step(self, now: float):
        dt = max(0.0, now - self.last)
        self.last = now
        if now >= self.until:
            if self.running:
                self.running = False
                r = self.rng.random()
                if r < 0.12:
                    self.planned, self.fault = True, 0
                    self.until = now + self.rng.uniform(300, 1200)
                else:
                    self.planned = False
                    self.fault = self.rng.choice([1, 1, 2, 3, 4, 5, 6])
                    self.until = now + self.rng.choice([20, 45, 90, 180, 420, 900])
            else:
                self.running, self.fault, self.planned = True, 0, False
                self.until = now + self.rng.uniform(300, 2400)
        if self.running:
            self.carry += dt * self.rate / 60 * self.rng.uniform(0.85, 0.97)
            n = int(self.carry)
            self.carry -= n
            rej = sum(1 for _ in range(n) if self.rng.random() < 0.015)
            self.good += n - rej
            self.reject += rej


class Simulator(Driver):
    def __init__(self, conn: Connection, tags: list[str], profile: dict | None = None):
        self.conn = conn
        profile = profile or {}
        self.rates = profile.get("rates", {})  # tag prefix -> ideal rate, so simulated speed matches the config
        self.ranges = profile.get("ranges", {})  # analog address -> (low, high) limits from the config
        self.machines: dict[str, _Machine] = {}
        self.t0 = time.time()

    def _machine(self, tag: str) -> _Machine:
        prefix = tag.rsplit(".", 1)[0] if "." in tag else tag
        m = self.machines.get(prefix)
        if m is None:
            m = self.machines[prefix] = _Machine(zlib.crc32(prefix.encode()) % 1000, self.rates.get(prefix))
        return m

    def read(self, tags: list[str], now: float | None = None) -> dict[str, Any]:
        now = now if now is not None else time.time()
        for m in self.machines.values():
            m.step(now)
        out: dict[str, Any] = {}
        for t in tags:
            m = self._machine(t)
            m.step(now)
            low = t.lower()
            if low.endswith("running"):
                out[t] = m.running
            elif low.endswith("goodcount"):
                out[t] = m.good
            elif low.endswith("rejectcount"):
                out[t] = m.reject
            elif low.endswith("totalcount"):
                out[t] = m.good + m.reject
            elif low.endswith("faultcode"):
                out[t] = m.fault
            elif low.endswith("plannedstop"):
                out[t] = m.planned
            else:
                h = zlib.crc32(t.encode()) % 100
                lo, hi = self.ranges.get(t, (None, None))
                if lo is not None and hi is not None:
                    base, amp = (lo + hi) / 2, (hi - lo) * 0.15
                elif hi is not None:
                    base, amp = hi * 0.9 if hi > 0 else hi - 5, max(abs(hi) * 0.03, 0.5)
                elif lo is not None:
                    base, amp = lo * 1.02 + 1, max(abs(lo) * 0.005, 0.3)
                else:
                    base, amp = 20 + h * 1.7, 3
                # slow drift over minutes, plus a little noise
                out[t] = round(base + amp * math.sin((now - self.t0) / (300 + 10 * h)) + random.uniform(-0.1, 0.1) * amp, 2)
        return out


def seed_history(cfg, db, days: int = 7, step_s: float = 5.0, end: float | None = None) -> int:
    """Fill the historian with simulated past data (demo/training only). Returns updates made."""
    from ..collector import MachineTracker

    end = end or time.time() - 120
    start = end - days * 86400
    n = 0
    for eq in cfg.equipment:
        conn = next(c for c in cfg.connections if c.id == eq.connection)
        if conn.type != "simulator":
            continue
        tracker = MachineTracker(eq, cfg, db, step_s)
        sim = Simulator(conn, [], simulator_profile([tracker]))
        tags = tracker.tag_list()
        for t in tags:  # create machines, then rewind their clocks
            sim._machine(t)
        for m in sim.machines.values():
            m.last = start
            m.until = start + m.rng.uniform(60, 600)
        sim.t0 = start
        now = start
        while now < end:
            tracker.update(now, sim.read(tags, now))
            n += 1
            if n % 500 == 0:
                tracker.flush()
            now += step_s
        tracker.flush()
        tracker._close_event(end)
    return n


def simulator_profile(trackers) -> dict:
    """Make simulated machines match the config: speed from ideal_rate (keyed by the tag prefix,
    e.g. 'F1' in 'F1.Running'), analog values within each tag's low/high limits."""
    rates, ranges = {}, {}
    for t in trackers:
        run = t.eq.signals.running
        rates[run.rsplit(".", 1)[0] if "." in run else run] = t.eq.ideal_rate
        for pt in t.eq.tags:
            ranges[pt.address] = (pt.low, pt.high)
    return {"rates": rates, "ranges": ranges}
