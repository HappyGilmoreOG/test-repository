"""Controller communication and PID loop adapters.

Two layers:

* A *connection* (``TagIO``) that can read/write tags and list PID loops.
  :class:`LogixConnection` talks to a real ControlLogix / CompactLogix over
  EtherNet/IP using pycomm3. :class:`~pid_autotuner.simulator.SimulatedController`
  implements the same interface for offline use.
* A *loop adapter* (:class:`PIDELoop`, :class:`PIDLoop`) that knows the member
  names and mode-switching rules of one Logix instruction type and exposes a
  uniform API: read status, take manual control, drive the output, restore the
  original state, read/write gains.

All PV / CV values returned by adapters are in **percent of span** so the
tuning maths can work on a normalised basis. Engineering-unit values are kept
alongside for display.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from .tuning import INSTR_PID, INSTR_PIDE, PIDGains, from_logix, to_logix


class ControllerError(RuntimeError):
    pass


class TagIO(Protocol):
    def read(self, tags: list[str]) -> dict[str, Any]: ...
    def write(self, values: dict[str, Any]) -> None: ...
    def list_loops(self) -> list[tuple[str, str]]: ...
    def tag_type(self, tag: str) -> str | None: ...
    def now(self) -> float: ...
    def sleep(self, seconds: float) -> None: ...
    def close(self) -> None: ...
    @property
    def description(self) -> str: ...


# --------------------------------------------------------------------------
# Real controller
# --------------------------------------------------------------------------


class LogixConnection:
    """EtherNet/IP connection to a Logix controller (pycomm3).

    ``path`` is a pycomm3 path, e.g. ``"192.168.1.10"`` (CompactLogix) or
    ``"192.168.1.10/3"`` (ControlLogix CPU in slot 3).
    """

    def __init__(self, path: str, timeout: float = 5.0):
        try:
            from pycomm3 import LogixDriver
        except ImportError as exc:  # pragma: no cover - environment specific
            raise ControllerError("pycomm3 is not installed: pip install pycomm3") from exc
        self.path = path
        self._lock = threading.RLock()
        self._drv = LogixDriver(path, init_tags=True, init_program_tags=True)
        self._drv.socket_timeout = timeout
        if not self._drv.open():
            raise ControllerError(f"Could not connect to controller at {path}")
        info = self._drv.info or {}
        self._desc = f"{info.get('product_name', 'Logix controller')} @ {path}"
        self._types: dict[str, str] = {}
        self._loops = self._discover()

    @property
    def description(self) -> str:
        return self._desc

    def _discover(self) -> list[tuple[str, str]]:
        loops = []
        for name, tag in (self._drv.tags or {}).items():
            dtype = tag.get("data_type_name") or tag.get("data_type")
            if isinstance(dtype, dict):
                dtype = dtype.get("name")
            if dtype in (INSTR_PIDE, INSTR_PID) and not tag.get("dimensions", [0])[0]:
                loops.append((name, dtype))
                self._types[name] = dtype
        loops.sort()
        return loops

    def list_loops(self) -> list[tuple[str, str]]:
        return list(self._loops)

    def tag_type(self, tag: str) -> str | None:
        if tag in self._types:
            return self._types[tag]
        try:
            with self._lock:
                info = self._drv.get_tag_info(tag.split(".")[0])
        except Exception:
            info = None
        if info:
            dtype = info.get("data_type_name") or info.get("data_type")
            if isinstance(dtype, dict):
                dtype = dtype.get("name")
            return dtype
        return None

    def read(self, tags: list[str]) -> dict[str, Any]:
        with self._lock:
            res = self._drv.read(*tags)
        if not isinstance(res, list):
            res = [res]
        out = {}
        for tag, r in zip(tags, res):
            if r.error:
                raise ControllerError(f"Read {tag} failed: {r.error}")
            out[tag] = r.value
        return out

    def write(self, values: dict[str, Any]) -> None:
        with self._lock:
            res = self._drv.write(*values.items())
        if not isinstance(res, list):
            res = [res]
        errs = [f"{r.tag}: {r.error}" for r in res if r.error]
        if errs:
            raise ControllerError("Write failed: " + "; ".join(errs))

    def now(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(max(seconds, 0.0))

    def close(self) -> None:
        with self._lock:
            try:
                self._drv.close()
            except Exception:
                pass


# --------------------------------------------------------------------------
# Loop adapters
# --------------------------------------------------------------------------


@dataclass
class LoopStatus:
    pv_eu: float
    sp_eu: float
    cv_pct: float
    pv_pct: float
    sp_pct: float
    mode: str  # "Auto", "Manual", ...
    in_manual: bool
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class LoopConfig:
    instruction: str
    dependent: bool
    reverse_acting: bool  # True: E = SP - PV (increasing CV raises PV)
    pv_min: float
    pv_max: float
    cv_min: float  # output clamp, %
    cv_max: float
    native_gains: dict[str, float]

    @property
    def gains(self) -> PIDGains:
        return from_logix(self.native_gains, self.instruction, self.dependent)

    @property
    def form_name(self) -> str:
        return "Dependent (ISA)" if self.dependent else "Independent"

    @property
    def pv_span(self) -> float:
        return (self.pv_max - self.pv_min) or 100.0


class LoopAdapter:
    """Common base for PIDE / PID adapters."""

    instruction = ""
    gain_members: tuple[str, str, str] = ("", "", "")

    def __init__(self, io: TagIO, tag: str):
        self.io = io
        self.tag = tag
        self.config = self.read_config()
        self._snapshot: dict[str, Any] | None = None

    # helpers
    def m(self, member: str) -> str:
        return f"{self.tag}.{member}"

    def _read(self, *members: str) -> dict[str, Any]:
        vals = self.io.read([self.m(x) for x in members])
        return {x: vals[self.m(x)] for x in members}

    def _write(self, **members: Any) -> None:
        self.io.write({self.m(k): v for k, v in members.items()})

    def to_pct(self, pv_eu: float) -> float:
        return (pv_eu - self.config.pv_min) / self.config.pv_span * 100.0

    def to_eu(self, pv_pct: float) -> float:
        return self.config.pv_min + pv_pct / 100.0 * self.config.pv_span

    # interface
    def read_config(self) -> LoopConfig:  # pragma: no cover - abstract
        raise NotImplementedError

    def read_status(self) -> LoopStatus:  # pragma: no cover - abstract
        raise NotImplementedError

    def take_manual(self, cv_pct: float) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    def set_cv(self, cv_pct: float) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    def restore(self) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    def write_gains(self, gains: PIDGains) -> dict[str, float]:
        native = to_logix(gains, self.instruction, self.config.dependent)
        self._write(**native)
        back = self._read(*native.keys())
        for k, v in native.items():
            if abs(float(back[k]) - v) > 1e-4 * max(1.0, abs(v)):
                raise ControllerError(f"Gain {k} read back as {back[k]}, expected {v}")
        self.config = self.read_config()
        return native

    def write_native_gains(self, native: dict[str, float]) -> None:
        self._write(**native)
        self.config = self.read_config()

    def _wait_for(self, predicate, timeout: float = 3.0) -> bool:
        end = self.io.now() + timeout
        while self.io.now() < end:
            if predicate():
                return True
            self.io.sleep(0.05)
        return predicate()


class PIDELoop(LoopAdapter):
    """Enhanced PID (PIDE) function block instruction.

    Manual control is taken through the *Program* interface:
    ``ProgProgReq`` (program control), ``ProgManualReq`` and ``CVProg``.
    Original request bits and mode are restored afterwards.
    """

    instruction = INSTR_PIDE
    gain_members = ("PGain", "IGain", "DGain")
    _req = ("ProgProgReq", "ProgOperReq", "ProgAutoReq", "ProgManualReq", "ProgCasRatReq")

    def read_config(self) -> LoopConfig:
        v = self._read(
            "PGain", "IGain", "DGain", "DependIndepend", "ControlAction",
            "PVEUMax", "PVEUMin", "CVHLimit", "CVLLimit",
        )
        return LoopConfig(
            instruction=self.instruction,
            dependent=bool(v["DependIndepend"]),
            reverse_acting=not bool(v["ControlAction"]),
            pv_min=float(v["PVEUMin"]),
            pv_max=float(v["PVEUMax"]),
            cv_min=float(v["CVLLimit"]),
            cv_max=float(v["CVHLimit"]),
            native_gains={k: float(v[k]) for k in self.gain_members},
        )

    def read_status(self) -> LoopStatus:
        v = self._read("PV", "SP", "CV", "Manual", "Auto", "Cascade", "ProgOper", "Override", "Hand")
        if v["Hand"]:
            mode = "Hand"
        elif v["Override"]:
            mode = "Override"
        elif v["Manual"]:
            mode = "Manual"
        elif v["Cascade"]:
            mode = "Cascade"
        else:
            mode = "Auto"
        mode += " (Program)" if v["ProgOper"] else " (Operator)"
        return LoopStatus(
            pv_eu=float(v["PV"]),
            sp_eu=float(v["SP"]),
            cv_pct=float(v["CV"]),
            pv_pct=self.to_pct(float(v["PV"])),
            sp_pct=self.to_pct(float(v["SP"])),
            mode=mode,
            in_manual=bool(v["Manual"]) and bool(v["ProgOper"]),
            extra={"Manual": bool(v["Manual"]), "ProgOper": bool(v["ProgOper"])},
        )

    def take_manual(self, cv_pct: float) -> None:
        snap = self._read("Manual", "Auto", "Cascade", "ProgOper", "CV", "ProgValueReset", *self._req)
        if snap["ProgValueReset"]:
            raise ControllerError(
                f"{self.tag}.ProgValueReset is set, so the instruction clears program "
                "requests every scan and the autotuner cannot take manual control."
            )
        self._snapshot = snap
        self._write(CVProg=float(cv_pct))
        self._write(ProgOperReq=0, ProgAutoReq=0, ProgProgReq=1, ProgManualReq=1)
        ok = self._wait_for(lambda: self.read_status().in_manual)
        # Release the request bits; PIDE keeps the mode it has transitioned to.
        self._write(ProgProgReq=0, ProgManualReq=0)
        if not ok:
            self.restore()
            raise ControllerError(
                "The loop did not switch to Program-Manual. Check for Hand/Override mode "
                "or logic that is forcing the mode."
            )

    def set_cv(self, cv_pct: float) -> None:
        self._write(CVProg=float(cv_pct))

    def restore(self) -> None:
        snap = self._snapshot
        if snap is None:
            return
        try:
            if snap["Auto"] or snap["Cascade"]:
                # Leave CVProg where it is: PIDE transitions bumplessly to auto.
                req = "ProgCasRatReq" if snap["Cascade"] else "ProgAutoReq"
                self._write(ProgProgReq=1, ProgManualReq=0, **{req: 1})
                self._wait_for(lambda: not self.read_status().extra["Manual"])
                self._write(**{req: 0})
            else:
                self._write(CVProg=float(snap["CV"]))
            if not snap["ProgOper"]:
                self._write(ProgProgReq=0, ProgOperReq=1)
                self._wait_for(lambda: not self.read_status().extra["ProgOper"])
            # Put request bits back exactly as found
            self._write(**{k: int(bool(snap[k])) for k in self._req})
        finally:
            self._snapshot = None


class PIDLoop(LoopAdapter):
    """Ladder logic PID instruction.

    Manual control uses software manual (``SWM``) with ``SO`` as the output.
    """

    instruction = INSTR_PID
    gain_members = ("KP", "KI", "KD")

    def read_config(self) -> LoopConfig:
        v = self._read("KP", "KI", "KD", "PE", "CA", "MAXS", "MINS", "MAXO", "MINO")
        pv_min, pv_max = float(v["MINS"]), float(v["MAXS"])
        if pv_max == pv_min:
            pv_min, pv_max = 0.0, 100.0
        cv_min, cv_max = float(v["MINO"]), float(v["MAXO"])
        if cv_max <= cv_min:
            cv_min, cv_max = 0.0, 100.0
        return LoopConfig(
            instruction=self.instruction,
            dependent=not bool(v["PE"]),
            reverse_acting=not bool(v["CA"]),
            pv_min=pv_min,
            pv_max=pv_max,
            cv_min=cv_min,
            cv_max=cv_max,
            native_gains={k: float(v[k]) for k in self.gain_members},
        )

    def read_status(self) -> LoopStatus:
        v = self._read("PV", "SP", "OUT", "SWM", "MO")
        manual = bool(v["SWM"]) or bool(v["MO"])
        mode = "Software Manual" if v["SWM"] else ("Manual" if v["MO"] else "Auto")
        return LoopStatus(
            pv_eu=float(v["PV"]),
            sp_eu=float(v["SP"]),
            cv_pct=float(v["OUT"]),
            pv_pct=self.to_pct(float(v["PV"])),
            sp_pct=self.to_pct(float(v["SP"])),
            mode=mode,
            in_manual=bool(v["SWM"]),
            extra={"Manual": manual},
        )

    def take_manual(self, cv_pct: float) -> None:
        self._snapshot = self._read("SWM", "SO", "OUT")
        self._write(SO=float(cv_pct))
        self._write(SWM=1)
        if not self._wait_for(lambda: self.read_status().in_manual):
            self.restore()
            raise ControllerError("The loop did not switch to software manual.")

    def set_cv(self, cv_pct: float) -> None:
        self._write(SO=float(cv_pct))

    def restore(self) -> None:
        snap = self._snapshot
        if snap is None:
            return
        try:
            if snap["SWM"]:
                self._write(SO=float(snap["SO"]))
            else:
                self._write(SWM=0)
                self._write(SO=float(snap["SO"]))
        finally:
            self._snapshot = None


def make_loop(io: TagIO, tag: str, instruction: str | None = None) -> LoopAdapter:
    instruction = instruction or io.tag_type(tag)
    if instruction == INSTR_PIDE:
        return PIDELoop(io, tag)
    if instruction == INSTR_PID:
        return PIDLoop(io, tag)
    raise ControllerError(f"{tag} is not a PIDE or PID tag (type: {instruction}).")
