"""Allen-Bradley over EtherNet/IP, via pycomm3.

LogixReader: ControlLogix, CompactLogix, GuardLogix, Micro800 (symbolic tag names,
             program tags as "Program:MainProgram.Tag", UDT members, array elements).
SLCReader:   SLC 500, MicroLogix, PLC-5 (data-table addresses such as N7:0, B3:0/1, F8:2).

Only read services are used. The connection is kept open and re-established on error.
"""
from __future__ import annotations

import logging
import threading
from typing import Any

from ..config import Connection
from .base import Driver, DriverError

log = logging.getLogger(__name__)


class _ABBase(Driver):
    driver_cls: Any = None

    def __init__(self, conn: Connection):
        self.conn = conn
        self._plc = None
        self._lock = threading.Lock()

    def _open(self):
        if self._plc is not None:
            return self._plc
        plc = self._make()
        plc.socket_timeout = self.conn.timeout_s
        try:
            plc.open()
        except Exception as e:  # pycomm3 raises CommError and friends
            raise DriverError(f"{self.conn.id}: cannot connect to {self.conn.path}: {e}") from e
        self._plc = plc
        log.info("connected to %s (%s)", self.conn.id, self.conn.path)
        return plc

    def _make(self):  # pragma: no cover - needs hardware
        raise NotImplementedError

    def read(self, tags: list[str]) -> dict[str, Any]:
        if not tags:
            return {}
        with self._lock:
            plc = self._open()
            try:
                results = plc.read(*tags)
            except Exception as e:
                self._drop()
                raise DriverError(f"{self.conn.id}: read failed: {e}") from e
        if not isinstance(results, list):
            results = [results]
        out: dict[str, Any] = {}
        bad = 0
        for tag, r in zip(tags, results):
            if r is None or r.error:
                out[tag] = None
                bad += 1
                log.debug("%s: %s -> %s", self.conn.id, tag, getattr(r, "error", "no result"))
            else:
                out[tag] = r.value
        if bad == len(tags):
            # Nothing came back: treat as a communication loss and reconnect next time.
            self._drop()
            raise DriverError(f"{self.conn.id}: no tags could be read (check tag names and PLC)")
        return out

    def _drop(self):
        try:
            if self._plc is not None:
                self._plc.close()
        except Exception:
            pass
        self._plc = None

    def close(self):
        with self._lock:
            self._drop()


class LogixReader(_ABBase):
    def _make(self):  # pragma: no cover - needs hardware
        from pycomm3 import LogixDriver

        return LogixDriver(self.conn.path, init_program_tags=True)


class SLCReader(_ABBase):
    def _make(self):  # pragma: no cover - needs hardware
        from pycomm3 import SLCDriver

        return SLCDriver(self.conn.path)
