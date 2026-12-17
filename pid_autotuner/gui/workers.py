"""Background threads so controller I/O never freezes the GUI."""

from __future__ import annotations

import threading
import traceback

from PySide6.QtCore import QThread, Signal

from ..experiments import TestAborted, run_relay_test, run_step_test
from ..logix import LoopAdapter, LoopStatus


class CallWorker(QThread):
    """Run a single blocking callable off the GUI thread."""

    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs

    def run(self):
        try:
            self.done.emit(self.fn(*self.args, **self.kwargs))
        except Exception as exc:  # noqa: BLE001 - report everything to the user
            self.failed.emit(str(exc) or exc.__class__.__name__)


class StatusPoller(QThread):
    """Polls a loop's status periodically while no test is running."""

    status = Signal(float, object)  # t, LoopStatus
    error = Signal(str)

    def __init__(self, period_s: float = 0.5):
        super().__init__()
        self.period_s = period_s
        self._loop: LoopAdapter | None = None
        self._paused = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def set_loop(self, loop: LoopAdapter | None):
        with self._lock:
            self._loop = loop

    def pause(self, paused: bool):
        if paused:
            self._paused.set()
        else:
            self._paused.clear()

    def stop(self):
        self._stop.set()
        self.wait(2000)

    def run(self):
        while not self._stop.is_set():
            with self._lock:
                loop = self._loop
            if loop is not None and not self._paused.is_set():
                try:
                    st: LoopStatus = loop.read_status()
                    self.status.emit(loop.io.now(), st)
                except Exception as exc:  # noqa: BLE001
                    self.error.emit(str(exc))
            self._stop.wait(self.period_s)


class TestWorker(QThread):
    sample = Signal(float, float, float, float)
    message = Signal(str)
    finished_ok = Signal(object)  # TestOutcome
    aborted = Signal(str)

    def __init__(self, kind: str, loop: LoopAdapter, params, limits):
        super().__init__()
        self.kind, self.loop, self.params, self.limits = kind, loop, params, limits
        self.stop_event = threading.Event()

    def abort(self):
        self.stop_event.set()

    def run(self):
        fn = run_relay_test if self.kind == "relay" else run_step_test
        try:
            outcome = fn(
                self.loop,
                self.params,
                self.limits,
                on_sample=lambda *a: self.sample.emit(*a),
                on_status=self.message.emit,
                stop_event=self.stop_event,
            )
            self.finished_ok.emit(outcome)
        except TestAborted as exc:
            self.aborted.emit(str(exc))
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self.aborted.emit(f"{exc.__class__.__name__}: {exc}")
