"""COLLECTOR: reads the PLCs and turns raw signals into machine history.

In plain English:
  Every second (or whatever poll_ms says) this reads all configured tags from each PLC,
  then for every machine it works out:
    - its STATE: running / down / planned stop / not scheduled / no data (see _state_from)
    - how many parts it made since the last read (see _delta)
    - when a stop started and ended, and why (the fault code), stored as a "state event"
    - how many seconds it spent in each state, added up per minute (production_minutes table)
  It also saves process values (temperatures etc.) to history when they change.

How it is organised:
  Collector       starts one background thread per PLC connection (_run)
  MachineTracker  holds the logic for ONE machine; update() is called after every PLC read

Common changes:
  - Change what counts as "down" vs "running"        -> MachineTracker._state_from
  - Change how counter jumps/resets are handled       -> MachineTracker._delta
  - Change the "Minor stop" rule                      -> MachineTracker._close_event
  - Record process values more or less often          -> HEARTBEAT_S below, or "deadband" per tag
  - Change how long the app waits after a PLC error   -> Collector._run (backoff)
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from .config import Equipment, PlantConfig
from .db import Database
from .drivers import DriverError, make_driver
from .shifts import shift_at

log = logging.getLogger(__name__)

RUNNING, DOWN, PLANNED, UNSCHEDULED, OFFLINE = "running", "down", "planned_stop", "unscheduled", "offline"
STATE_FIELD = {
    RUNNING: "run_seconds",
    DOWN: "down_seconds",
    PLANNED: "planned_stop_seconds",
    UNSCHEDULED: "unscheduled_seconds",
    OFFLINE: "offline_seconds",
}
HEARTBEAT_S = 60.0  # store a process-tag sample at least this often even when unchanged


@dataclass
class Bucket:
    good: int = 0
    reject: int = 0
    ideal_seconds: float = 0.0
    secs: dict = field(default_factory=lambda: {f: 0.0 for f in STATE_FIELD.values()})


def _num(v: Any) -> Optional[float]:
    if v is None:
        return None
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


class MachineTracker:
    """Pure-ish state machine for one machine; testable without a PLC."""

    def __init__(self, eq: Equipment, cfg: PlantConfig, db: Database, poll_s: float = 1.0):
        self.eq, self.cfg, self.db = eq, cfg, db
        self.max_gap = max(10 * poll_s, 30.0)
        self.last_ts: Optional[float] = None
        self.state: Optional[str] = None
        self.state_since: Optional[float] = None
        self.event_id: Optional[int] = None
        self.fault_code: Optional[int] = None
        self.reason: Optional[str] = None
        self.counters: dict[str, tuple[float, float]] = {}  # tag -> (value, ts)
        self.buckets: dict[int, Bucket] = {}
        self.last_sample: dict[str, tuple[float, float]] = {}  # tag -> (ts, value)
        self.values: dict[str, Any] = {}
        self.error: Optional[str] = None
        self._recover_open_event()

    # ------------------------------------------------------------------ signals
    def tag_list(self) -> list[str]:
        s = self.eq.signals
        tags = [t for t in (s.running, s.good_count, s.reject_count, s.total_count, s.fault_code, s.planned_stop) if t]
        tags += [t.address for t in self.eq.tags]
        return list(dict.fromkeys(tags))

    def _state_from(self, now: float, v: Optional[dict]) -> str:
        """Decide the machine's state from the latest PLC values. Rules are checked top to bottom;
        the first one that matches wins. Reorder or add rules here to change how time is classified."""
        # No answer from the PLC (or the running tag could not be read): we don't know.
        if v is None or v.get(self.eq.signals.running) is None:
            return OFFLINE
        # Outside every shift: not counted for or against OEE.
        if shift_at(self.cfg, now) is None:
            return UNSCHEDULED
        # Planned stop bit on (CIP, changeover, break): not downtime.
        ps = self.eq.signals.planned_stop
        if ps and v.get(ps):
            return PLANNED
        # Otherwise the running bit decides.
        return RUNNING if v.get(self.eq.signals.running) else DOWN

    def _delta(self, tag: Optional[str], v: dict, now: float) -> int:
        """How many parts a cumulative PLC counter added since the last good read.
        PLC counters only go up, so we store the last value and subtract."""
        if not tag:
            return 0
        cur = _num(v.get(tag))
        if cur is None:
            return 0
        prev = self.counters.get(tag)
        self.counters[tag] = (cur, now)
        if prev is None:
            return 0  # first read after start-up only sets the starting point
        d = cur - prev[0]
        elapsed = now - prev[1]
        if d < 0:  # counter reset or rollover in the PLC
            d = cur if cur < 1e6 else 0
        # Reject impossible jumps (bad read, counter preset) rather than corrupt the day's totals.
        # "Impossible" = more than 5x the ideal rate over the time since the last read, plus 50.
        # Raise the 5 if a machine legitimately runs far above its ideal_rate.
        limit = self.eq.ideal_rate / 60 * max(elapsed, 1.0) * 5 + 50
        if d > limit:
            log.warning("%s: ignoring counter jump of %s on %s", self.eq.id, d, tag)
            return 0
        return int(d)

    # ------------------------------------------------------------------ update
    def update(self, now: float, values: Optional[dict], error: Optional[str] = None) -> None:
        """Called after every PLC read with the values for this machine (None = PLC not answering).
        Steps: 1) add the seconds since the last read to the minute buckets, 2) add parts made,
        3) read the fault code, 4) open/close state events, 5) record process values."""
        self.error = error
        if values is not None:
            self.values = values
        new_state = self._state_from(now, values)

        # 1) attribute elapsed time to the state we were in
        if self.last_ts is not None and self.state is not None:
            elapsed = now - self.last_ts
            if elapsed > 0:
                st = self.state if elapsed <= self.max_gap else OFFLINE
                self._add_time(self.last_ts, now, STATE_FIELD[st])
        self.last_ts = now

        # 2) production counts
        if values is not None:
            s = self.eq.signals
            if s.total_count:
                total = self._delta(s.total_count, values, now)
                rej = self._delta(s.reject_count, values, now)
                good = max(total - rej, 0)
            else:
                good = self._delta(s.good_count, values, now)
                rej = self._delta(s.reject_count, values, now)
            if good or rej:
                b = self._bucket(now)
                b.good += good
                b.reject += rej
                b.ideal_seconds += (good + rej) * 60.0 / self.eq.ideal_rate

        # 3) fault code / reason
        code = None
        if values is not None and self.eq.signals.fault_code:
            n = _num(values.get(self.eq.signals.fault_code))
            code = int(n) if n else None

        # 4) state transitions -> events
        if new_state != self.state:
            self._close_event(now)
            self._open_event(now, new_state, code)
        elif new_state == DOWN and code and not self.fault_code:
            # fault code arrived after the stop began: the first real code is the reason
            self.fault_code, self.reason = code, self._reason(code)
            with self.db.connect() as c:
                c.execute("UPDATE state_events SET fault_code=?, reason=? WHERE id=?", (code, self.reason, self.event_id))

        # 5) process tag history
        if values is not None:
            self._sample_tags(now, values)

    def _reason(self, code: Optional[int]) -> str:
        if not code:
            return "Unassigned"
        return self.eq.fault_codes.get(code, f"Fault {code}")

    def _open_event(self, now: float, state: str, code: Optional[int]) -> None:
        self.state, self.state_since = state, now
        self.fault_code = code if state == DOWN else None
        self.reason = self._reason(code) if state == DOWN else None
        with self.db.connect() as c:
            cur = c.execute(
                "INSERT INTO state_events(equipment_id,state,start_ts,fault_code,reason) VALUES (?,?,?,?,?)",
                (self.eq.id, state, now, self.fault_code, self.reason),
            )
            self.event_id = cur.lastrowid

    def _close_event(self, now: float) -> None:
        if self.event_id is None:
            return
        reason = self.reason
        if self.state == DOWN and self.state_since and now - self.state_since < self.eq.minor_stop_seconds:
            reason = "Minor stop"
        with self.db.connect() as c:
            c.execute("UPDATE state_events SET end_ts=?, reason=? WHERE id=?", (now, reason, self.event_id))
        self.event_id = None

    def _recover_open_event(self) -> None:
        """After a restart, close events left open at the last time we have data for."""
        last = self.db.one(
            "SELECT MAX(minute_ts) AS m FROM production_minutes WHERE equipment_id=?", (self.eq.id,)
        )
        with self.db.connect() as c:
            for ev in c.execute(
                "SELECT id, start_ts FROM state_events WHERE equipment_id=? AND end_ts IS NULL", (self.eq.id,)
            ).fetchall():
                end = max(ev["start_ts"], min(time.time(), (last["m"] or ev["start_ts"]) + 60))
                c.execute("UPDATE state_events SET end_ts=? WHERE id=?", (end, ev["id"]))

    # ------------------------------------------------------------------ minutes
    def _bucket(self, ts: float) -> Bucket:
        m = int(ts // 60 * 60)
        b = self.buckets.get(m)
        if b is None:
            b = self.buckets[m] = Bucket()
        return b

    def _add_time(self, start: float, end: float, fieldname: str) -> None:
        t = start
        while t < end:
            boundary = (t // 60 + 1) * 60
            seg_end = min(end, boundary)
            self._bucket(t).secs[fieldname] += seg_end - t
            t = seg_end

    def flush(self) -> None:
        if not self.buckets:
            return
        rows = []
        for m, b in self.buckets.items():
            w = shift_at(self.cfg, m + 30)
            rows.append(
                (self.eq.id, m, w.name if w else None, b.good, b.reject, b.ideal_seconds,
                 b.secs["run_seconds"], b.secs["down_seconds"], b.secs["planned_stop_seconds"],
                 b.secs["unscheduled_seconds"], b.secs["offline_seconds"])
            )
        with self.db.connect() as c:
            c.executemany(
                """INSERT INTO production_minutes(equipment_id,minute_ts,shift,good,reject,ideal_seconds,
                   run_seconds,down_seconds,planned_stop_seconds,unscheduled_seconds,offline_seconds)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(equipment_id,minute_ts) DO UPDATE SET
                   good=good+excluded.good, reject=reject+excluded.reject,
                   ideal_seconds=ideal_seconds+excluded.ideal_seconds,
                   run_seconds=run_seconds+excluded.run_seconds,
                   down_seconds=down_seconds+excluded.down_seconds,
                   planned_stop_seconds=planned_stop_seconds+excluded.planned_stop_seconds,
                   unscheduled_seconds=unscheduled_seconds+excluded.unscheduled_seconds,
                   offline_seconds=offline_seconds+excluded.offline_seconds""",
                rows,
            )
        self.buckets.clear()

    # ------------------------------------------------------------------ history
    def _sample_tags(self, now: float, values: dict) -> None:
        rows = []
        for t in self.eq.tags:
            v = _num(values.get(t.address))
            if v is None:
                continue
            prev = self.last_sample.get(t.name)
            if prev is None or abs(v - prev[1]) > t.deadband or now - prev[0] >= HEARTBEAT_S:
                rows.append((now, self.eq.id, t.name, v))
                self.last_sample[t.name] = (now, v)
        if rows:
            with self.db.connect() as c:
                c.executemany("INSERT INTO tag_samples(ts,equipment_id,tag,value) VALUES (?,?,?,?)", rows)

    # ------------------------------------------------------------------ live view
    def live(self) -> dict:
        tags = []
        for t in self.eq.tags:
            v = _num(self.values.get(t.address)) if self.values else None
            alarm = v is not None and ((t.low is not None and v < t.low) or (t.high is not None and v > t.high))
            tags.append({"name": t.name, "value": v, "units": t.units, "low": t.low, "high": t.high, "alarm": alarm})
        return {
            "id": self.eq.id,
            "name": self.eq.name,
            "line": self.eq.line,
            "state": self.state or OFFLINE,
            "since": self.state_since,
            "fault_code": self.fault_code,
            "reason": self.reason,
            "error": self.error,
            "last_poll": self.last_ts,
            "ideal_rate": self.eq.ideal_rate,
            "unit_name": self.eq.unit_name,
            "tags": tags,
        }


class Collector:
    def __init__(self, cfg: PlantConfig, db: Database):
        self.cfg, self.db = cfg, db
        self.trackers: dict[str, MachineTracker] = {}
        self._threads: list[threading.Thread] = []
        self._stop = threading.Event()
        self.conn_status: dict[str, dict] = {}

    def start(self) -> None:
        self._stop.clear()
        for conn in self.cfg.connections:
            eqs = [e for e in self.cfg.equipment if e.connection == conn.id]
            if not eqs:
                continue
            trackers = [MachineTracker(e, self.cfg, self.db, conn.poll_ms / 1000) for e in eqs]
            for t in trackers:
                self.trackers[t.eq.id] = t
            th = threading.Thread(target=self._run, args=(conn, trackers), name=f"poll-{conn.id}", daemon=True)
            th.start()
            self._threads.append(th)

    def stop(self) -> None:
        self._stop.set()
        for th in self._threads:
            th.join(timeout=10)
        self._threads.clear()
        now = time.time()
        for t in self.trackers.values():
            t.flush()
            t._close_event(now)
        self.trackers.clear()

    def _run(self, conn, trackers: list[MachineTracker]) -> None:
        tags = list(dict.fromkeys(tag for t in trackers for tag in t.tag_list()))
        profile = None
        if conn.type == "simulator":
            from .drivers.simulator import simulator_profile
            profile = simulator_profile([t.eq for t in trackers])
        driver = make_driver(conn, tags, profile)
        period = conn.poll_ms / 1000
        backoff = period
        while not self._stop.is_set():
            started = time.time()
            try:
                values = driver.read(tags)
                err = None
                backoff = period
            except DriverError as e:
                values, err = None, str(e)
                backoff = min(backoff * 2, 30.0)
            except Exception as e:  # never let one bad poll kill the thread
                log.exception("poll %s", conn.id)
                values, err = None, f"{type(e).__name__}: {e}"
                backoff = min(backoff * 2, 30.0)
            now = time.time()
            self.conn_status[conn.id] = {"ok": err is None, "error": err, "ts": now, "host": conn.host, "type": conn.type}
            for t in trackers:
                try:
                    t.update(now, values, err)
                    t.flush()
                except Exception:
                    log.exception("tracker %s", t.eq.id)
            wait = (period if err is None else backoff) - (time.time() - started)
            self._stop.wait(max(wait, 0.05))
        driver.close()

    def live(self) -> list[dict]:
        return [self.trackers[e.id].live() for e in self.cfg.equipment if e.id in self.trackers]


def purge_old(db: Database, cfg: PlantConfig) -> None:
    now = time.time()
    with db.connect() as c:
        c.execute("DELETE FROM tag_samples WHERE ts < ?", (now - cfg.retention.tag_samples_days * 86400,))
        cut = now - cfg.retention.production_days * 86400
        c.execute("DELETE FROM production_minutes WHERE minute_ts < ?", (cut,))
        c.execute("DELETE FROM state_events WHERE end_ts IS NOT NULL AND end_ts < ?", (cut,))
