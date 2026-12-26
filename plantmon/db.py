"""DATABASE (the historian): one SQLite file per app, e.g. data/plant.db.

In plain English:
  SQLite is a database stored in a single file; nothing else needs to be installed.
  The tables are created below (PLANT_SCHEMA / CORPORATE_SCHEMA) the first time the app starts.
    tag_samples         process value history (time, machine, tag, value)
    production_minutes  per machine per minute: good, rejects, seconds running/down/...
    state_events        every state change: start, end, state, fault code, reason
    users, sessions, audit_log    sign-in and the record of admin changes
  All times are stored as seconds since 1970 (UTC); pages convert them to plant time.

  To look at the data yourself, open the .db file with "DB Browser for SQLite" (free),
  or connect Excel/Power BI with an SQLite ODBC driver. Read-only is safest while the app runs.

Common changes:
  - Add a column: add it to the CREATE TABLE text below AND, for an existing database, run
    ALTER TABLE ... ADD COLUMN ... once (CREATE TABLE IF NOT EXISTS won't change a table
    that already exists).
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

PLANT_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY,
    pw_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('operator','supervisor','admin')),
    display_name TEXT NOT NULL DEFAULT '',
    created_ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    username TEXT NOT NULL REFERENCES users(username) ON DELETE CASCADE,
    expires_ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    ts REAL NOT NULL, username TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT ''
);

-- Raw history of process tags and OEE signals (stored on change + heartbeat).
CREATE TABLE IF NOT EXISTS tag_samples (
    ts REAL NOT NULL, equipment_id TEXT NOT NULL, tag TEXT NOT NULL, value REAL
);
CREATE INDEX IF NOT EXISTS ix_tag_samples ON tag_samples(equipment_id, tag, ts);
CREATE INDEX IF NOT EXISTS ix_tag_samples_ts ON tag_samples(ts);

-- One row per machine per minute: the basis of every OEE and production number.
CREATE TABLE IF NOT EXISTS production_minutes (
    equipment_id TEXT NOT NULL,
    minute_ts INTEGER NOT NULL,
    shift TEXT,
    good INTEGER NOT NULL DEFAULT 0,
    reject INTEGER NOT NULL DEFAULT 0,
    ideal_seconds REAL NOT NULL DEFAULT 0,   -- total_count * ideal cycle time
    run_seconds REAL NOT NULL DEFAULT 0,
    down_seconds REAL NOT NULL DEFAULT 0,
    planned_stop_seconds REAL NOT NULL DEFAULT 0,
    unscheduled_seconds REAL NOT NULL DEFAULT 0,
    offline_seconds REAL NOT NULL DEFAULT 0,  -- no PLC communication
    PRIMARY KEY (equipment_id, minute_ts)
);
CREATE INDEX IF NOT EXISTS ix_prod_minute ON production_minutes(minute_ts);

-- State changes: running / down / planned_stop / unscheduled / offline.
CREATE TABLE IF NOT EXISTS state_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    equipment_id TEXT NOT NULL,
    state TEXT NOT NULL,
    start_ts REAL NOT NULL,
    end_ts REAL,
    fault_code INTEGER,
    reason TEXT
);
CREATE INDEX IF NOT EXISTS ix_events ON state_events(equipment_id, start_ts);
CREATE INDEX IF NOT EXISTS ix_events_open ON state_events(end_ts);
"""

CORPORATE_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY,
    pw_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('operator','supervisor','admin')),
    display_name TEXT NOT NULL DEFAULT '',
    created_ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    username TEXT NOT NULL REFERENCES users(username) ON DELETE CASCADE,
    expires_ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    ts REAL NOT NULL, username TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS plants (
    plant_id TEXT PRIMARY KEY,
    plant_name TEXT NOT NULL,
    key_hash TEXT NOT NULL,
    url TEXT NOT NULL DEFAULT '',          -- link to the plant's own dashboard
    created_ts REAL NOT NULL,
    last_seen_ts REAL,
    last_status TEXT                        -- latest live snapshot (JSON)
);
-- Daily rollups per machine, pushed by each plant (idempotent upserts, backfills after outages).
CREATE TABLE IF NOT EXISTS daily_rollups (
    plant_id TEXT NOT NULL,
    equipment_id TEXT NOT NULL,
    day TEXT NOT NULL,
    equipment_name TEXT NOT NULL,
    line TEXT NOT NULL,
    good INTEGER NOT NULL, reject INTEGER NOT NULL,
    ideal_seconds REAL NOT NULL, run_seconds REAL NOT NULL, down_seconds REAL NOT NULL,
    planned_stop_seconds REAL NOT NULL,
    down_events INTEGER NOT NULL DEFAULT 0,
    top_reasons TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (plant_id, equipment_id, day)
);
CREATE INDEX IF NOT EXISTS ix_rollups_day ON daily_rollups(day);
"""


class Database:
    """Thread-safe enough for our use: one connection per thread, short transactions."""

    def __init__(self, path: Path | str, schema: str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._write_lock = threading.Lock()
        with self.connect() as c:
            c.executescript(schema)

    def _conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA foreign_keys=ON")
            self._local.conn = c
        return c

    @contextmanager
    def connect(self):
        """A transaction: commits on success, rolls back on error."""
        c = self._conn()
        with self._write_lock:
            try:
                yield c
                c.commit()
            except Exception:
                c.rollback()
                raise

    def query(self, sql: str, params=()) -> list[dict]:
        return [dict(r) for r in self._conn().execute(sql, params).fetchall()]

    def one(self, sql: str, params=()):
        r = self._conn().execute(sql, params).fetchone()
        return dict(r) if r else None
