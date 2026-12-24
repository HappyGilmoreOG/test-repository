"""Controller communication and PID loop adapters.

Two layers:

* A *connection* (``TagIO``) that can read/write tags and list PID loops.
  :class:`LogixConnection` talks to a real ControlLogix / CompactLogix over
  EtherNet/IP using pycomm3. :class:`~pid_autotuner.simulator.SimulatedController`
  implements the same interface for offline use.
* A *loop adapter* that exposes a uniform API: read status, take manual
  control, drive the output, restore the original state.
  :class:`PIDELoop` / :class:`PIDLoop` know the members and mode rules of the
  Logix instructions. :class:`CustomLoop` works from tags the user picks
  (PV, SP, output, manual bit...), for loops whose PID is hidden inside an
  AOI or built some other way.
* A *gain store* that says where the loop's gains live:
  :class:`NativeGainStore` (the PIDE / PID instruction's own gain members) or
  :class:`TagGainStore` (three ordinary tags, e.g. HMI / recipe tags that the
  logic copies into the PID - writing to the PID itself would be overwritten).

All PV / CV values returned by adapters are in **percent of span** so the
tuning maths can work on a normalised basis. Engineering-unit values are kept
alongside for display.
"""

from __future__ import annotations

import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

from .tuning import (
    GAIN_FORMATS,
    INSTR_PID,
    INSTR_PIDE,
    GainFormat,
    PIDGains,
    gains_from_values,
    gains_to_values,
    logix_format,
)

LOOP_TYPES = (INSTR_PIDE, INSTR_PID)

# Name of each instruction's data type in the controller's tag database.
# Studio 5000 calls the PIDE structure PID_ENHANCED, so a PIDE tag's type is
# never "PIDE" when read from a real controller.
TYPE_ALIASES = {"PID_ENHANCED": INSTR_PIDE, "PIDE": INSTR_PIDE, "PID": INSTR_PID}
# Fallback: recognise the structures by members only they have.
_SIGNATURES = (
    (INSTR_PIDE, {"PV", "SP", "CV", "PGain", "IGain", "DGain", "CVProg", "ProgManualReq",
                  "ProgProgReq", "DependIndepend", "PVEUMax", "CVHLimit"}),
    (INSTR_PID, {"PV", "SP", "KP", "KI", "KD", "SO", "SWM", "OUT", "MAXS", "MINS", "MAXO", "PE"}),
)


class ControllerError(RuntimeError):
    pass


class TagIO(Protocol):
    def read(self, tags: list[str]) -> dict[str, Any]: ...
    def write(self, values: dict[str, Any]) -> None: ...
    def list_loops(self) -> list[tuple[str, str]]: ...
    def browse_tags(self) -> list[tuple[str, str]]: ...
    def tag_type(self, tag: str) -> str | None: ...
    def now(self) -> float: ...
    def sleep(self, seconds: float) -> None: ...
    def close(self) -> None: ...
    @property
    def description(self) -> str: ...
    @property
    def key(self) -> str: ...  # identifies the controller, for saved loop setups


def _raw_type_name(entry: dict) -> str:
    dtype = entry.get("data_type_name") or entry.get("data_type")
    if isinstance(dtype, dict):
        dtype = dtype.get("name")
    return str(dtype or "?")


def _type_name(entry: dict) -> str:
    """Data type name, with PIDE / PID structures reported as "PIDE" / "PID"."""
    raw = _raw_type_name(entry)
    alias = TYPE_ALIASES.get(raw.upper())
    if alias:
        return alias
    dtype = entry.get("data_type")
    if isinstance(dtype, dict):
        members = set(dtype.get("internal_tags") or ())
        for instr, needed in _SIGNATURES:
            if needed <= members:
                return instr
    return raw


def flatten_tags(
    tags: dict[str, dict], max_depth: int = 6, max_array: int = 32, limit: int = 200_000
) -> list[tuple[str, str]]:
    """Flatten pycomm3's tag database into (full tag path, data type) pairs.

    Every readable *atomic* value is listed (REAL, DINT, BOOL, ...), including
    members of UDTs and AOIs and program-scope tags (``Program:Name.Tag``).
    PIDE / PID structures are listed themselves (so loops nested inside UDTs and
    AOIs can be found) and also expanded. Small arrays are expanded element by
    element; members whose names start with ``ZZZZ``/``__`` (hidden BOOL hosts)
    and tags with no external access are skipped.
    """
    out: list[tuple[str, str]] = []

    def visible(name: str) -> bool:
        return not (name.startswith("ZZZZZZZZZZ") or name.startswith("__"))

    def walk(path: str, entry: dict, depth: int):
        if len(out) >= limit:
            return
        tname = _type_name(entry)
        dtype = entry.get("data_type")
        is_struct = entry.get("tag_type") == "struct" or isinstance(dtype, dict)
        if not is_struct:
            out.append((path, tname))
            return
        if tname in LOOP_TYPES:
            out.append((path, tname))
        if not isinstance(dtype, dict) or depth >= max_depth or dtype.get("string"):
            if isinstance(dtype, dict) and dtype.get("string"):
                out.append((path, tname))  # STRING-like: list, don't expand
            return
        members = dtype.get("internal_tags") or {}
        public = dtype.get("attributes")
        for mname, mentry in members.items():
            if not visible(mname) or (public and mname not in public):
                continue
            n = int(mentry.get("array") or 0)
            if n:
                for i in range(min(n, max_array)):
                    walk(f"{path}.{mname}[{i}]", mentry, depth + 1)
            else:
                walk(f"{path}.{mname}", mentry, depth + 1)

    for name, entry in tags.items():
        if entry.get("external_access") == "None" or not visible(name):
            continue
        dims = [d for d in (entry.get("dimensions") or [0]) if d]
        if dims:
            # expand the first elements of 1-D arrays only
            if len(dims) == 1:
                for i in range(min(dims[0], max_array)):
                    walk(f"{name}[{i}]", entry, 1)
            continue
        walk(name, entry, 0)
    out.sort(key=lambda x: x[0].lower())
    return out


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
        self._all = flatten_tags(self._drv.tags or {})
        self._types: dict[str, str] = dict(self._all)
        self._loops = [(n, t) for n, t in self._all if t in LOOP_TYPES]

    @property
    def description(self) -> str:
        return self._desc

    @property
    def key(self) -> str:
        return f"logix:{self.path}"

    def list_loops(self) -> list[tuple[str, str]]:
        return list(self._loops)

    def browse_tags(self) -> list[tuple[str, str]]:
        return list(self._all)

    def has_tag(self, tag: str) -> bool | None:
        """True / False if the tag database says so; None if it can't tell."""
        if tag in self._types:
            return True
        base = tag.rsplit(".", 1)[0]
        if base in self._types:  # parent was browsed and expanded: member is absent
            return False
        return None

    def diagnostics(self) -> str:
        """Plain-text dump of the tag database, for troubleshooting discovery."""
        info = self._drv.info or {}
        lines = [f"Controller: {self._desc}"]
        lines += [f"  {k}: {v}" for k, v in info.items() if k not in ("programs", "tasks", "modules")]
        lines.append(f"Programs: {', '.join(info.get('programs', {}) or []) or '(none)'}")
        tags = self._drv.tags or {}
        lines.append(f"Top-level tags read: {len(tags)}  |  loops found: {len(self._loops)}  "
                     f"|  browsable values: {len(self._all)}")
        lines.append("")
        lines.append("tag\traw type\tshown as\tdims\texternal access\tmembers")
        for name, e in sorted(tags.items()):
            dtype = e.get("data_type")
            members = ""
            if isinstance(dtype, dict):
                members = ",".join(list(dtype.get("internal_tags") or {})[:60])
            lines.append(f"{name}\t{_raw_type_name(e)}\t{_type_name(e)}\t{e.get('dimensions')}\t"
                         f"{e.get('external_access')}\t{members}")
        return "\n".join(lines)

    def tag_type(self, tag: str) -> str | None:
        if tag in self._types:
            return self._types[tag]
        try:  # not in the browsed list (e.g. a deep member): ask the driver
            with self._lock:
                info = self._drv.get_tag_info(tag)
        except Exception:
            info = None
        return _type_name(info) if info else None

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
    kind: str  # "PIDE", "PID" or "Custom"
    reverse_acting: bool  # True: E = SP - PV (increasing CV raises PV)
    pv_min: float
    pv_max: float
    cv_min: float  # output clamp, %
    cv_max: float

    @property
    def pv_span(self) -> float:
        return (self.pv_max - self.pv_min) or 100.0


# --------------------------------------------------------------------------
# Gain stores: where a loop's gains are read from and written to
# --------------------------------------------------------------------------


class GainStore:
    """Base class. Subclasses provide :meth:`names` and :meth:`format`."""

    def __init__(self, io: TagIO):
        self.io = io

    def names(self) -> list[str]:  # full tag paths, in P, I, D order
        raise NotImplementedError

    def format(self) -> GainFormat:
        raise NotImplementedError

    def describe(self) -> str:
        raise NotImplementedError

    def spec(self) -> dict:
        raise NotImplementedError

    def units(self) -> dict[str, str]:
        return dict(zip(self.names(), self.format().units))

    def refresh(self) -> None:
        """Re-read anything cached from the controller (e.g. the gain form)."""

    def read_values(self) -> dict[str, float]:
        self.refresh()
        names = self.names()
        vals = self.io.read(names)
        return {n: float(vals[n]) for n in names}

    def read(self) -> PIDGains:
        return self.values_to_gains(self.read_values())

    def values_to_gains(self, values: dict[str, float]) -> PIDGains:
        v = [float(values[n]) for n in self.names()]
        v += [0.0] * (3 - len(v))  # optional D tag not configured
        return gains_from_values(v[0], v[1], v[2], self.format())

    def to_values(self, gains: PIDGains) -> dict[str, float]:
        vals = gains_to_values(gains, self.format())
        return dict(zip(self.names(), vals))

    def write(self, gains: PIDGains) -> dict[str, float]:
        self.refresh()  # convert using the form the controller has *now*
        values = self.to_values(gains)
        self.write_values(values)
        return values

    def write_values(self, values: dict[str, float]) -> None:
        """Write and read back to verify."""
        self.io.write({k: float(v) for k, v in values.items()})
        back = self.io.read(list(values))
        for k, v in values.items():
            if abs(float(back[k]) - v) > 1e-4 * max(1.0, abs(v)):
                raise ControllerError(f"{k} read back as {back[k]}, expected {v}")


class NativeGainStore(GainStore):
    """Gains of a PIDE / PID instruction (PGain/IGain/DGain or KP/KI/KD).
    The gain form (dependent / independent) is read from the instruction."""

    _members = {INSTR_PIDE: ("PGain", "IGain", "DGain"), INSTR_PID: ("KP", "KI", "KD")}

    def __init__(self, io: TagIO, pid_tag: str, instruction: str | None = None):
        super().__init__(io)
        self.pid_tag = pid_tag
        self.instruction = instruction or io.tag_type(pid_tag)
        if self.instruction not in LOOP_TYPES:
            raise ControllerError(f"{pid_tag} is not a PIDE or PID instruction tag.")
        self._dep: bool | None = None

    def names(self) -> list[str]:
        return [f"{self.pid_tag}.{m}" for m in self._members[self.instruction]]

    def refresh(self) -> None:
        if self.instruction == INSTR_PIDE:
            t = f"{self.pid_tag}.DependIndepend"
            self._dep = bool(self.io.read([t])[t])
        else:
            t = f"{self.pid_tag}.PE"
            self._dep = not bool(self.io.read([t])[t])

    def dependent(self) -> bool:
        """Gain form (cached; refreshed by every read and before every write)."""
        if self._dep is None:
            self.refresh()
        return self._dep

    def format(self) -> GainFormat:
        return logix_format(self.instruction, self.dependent())

    def describe(self) -> str:
        form = "dependent" if self.dependent() else "independent"
        return f"{self.instruction} instruction {self.pid_tag} ({form} gains)"

    def spec(self) -> dict:
        return {"kind": "native", "tag": self.pid_tag, "instruction": self.instruction}


class TagGainStore(GainStore):
    """Gains held in three ordinary tags (D optional), in a chosen format."""

    def __init__(self, io: TagIO, p_tag: str, i_tag: str, d_tag: str = "", fmt: str = "DEP_MIN"):
        super().__init__(io)
        if not p_tag or not i_tag:
            raise ControllerError("Proportional and integral gain tags are required.")
        if fmt not in GAIN_FORMATS:
            raise ControllerError(f"Unknown gain format {fmt!r}")
        self.p_tag, self.i_tag, self.d_tag, self.fmt = p_tag, i_tag, d_tag, fmt

    def names(self) -> list[str]:
        return [self.p_tag, self.i_tag] + ([self.d_tag] if self.d_tag else [])

    def format(self) -> GainFormat:
        return GAIN_FORMATS[self.fmt]

    def to_values(self, gains: PIDGains) -> dict[str, float]:
        p, i, d = gains_to_values(gains, self.format())
        out = {self.p_tag: p, self.i_tag: i}
        if self.d_tag:
            out[self.d_tag] = d
        return out

    def describe(self) -> str:
        return f"gain tags {', '.join(self.names())} ({self.format().label})"

    def spec(self) -> dict:
        return {"kind": "tags", "p": self.p_tag, "i": self.i_tag, "d": self.d_tag, "format": self.fmt}


def gain_store_from_spec(io: TagIO, spec: dict) -> GainStore:
    if spec.get("kind") == "native":
        return NativeGainStore(io, spec["tag"], spec.get("instruction"))
    if spec.get("kind") == "tags":
        return TagGainStore(io, spec["p"], spec["i"], spec.get("d", ""), spec.get("format", "DEP_MIN"))
    raise ControllerError(f"Bad gain store spec: {spec!r}")


class LoopAdapter:
    """Common base for loop adapters."""

    instruction = ""
    members_used: tuple[str, ...] = ()  # instruction members this adapter reads/writes

    def __init__(self, io: TagIO, tag: str, gain_store: GainStore | None = None):
        self.io = io
        self.tag = tag
        self.permit_tag, self.permit_value, self._permit_old = "", 1, None
        self.cv_write_tag, self._cv_write_old = "", None
        self._check_members()
        self.config = self.read_config()
        self._snapshot: dict[str, Any] | None = None
        self.gain_store = gain_store or self.default_gain_store()
        self.gain_store.refresh()

    def default_gain_store(self) -> GainStore:
        return NativeGainStore(self.io, self.tag, self.instruction)

    def _check_members(self) -> None:
        """Name every missing member at once (instead of failing on the first
        read), when the connection knows the tag's members."""
        has = getattr(self.io, "has_tag", None)
        if not self.members_used or has is None or not has(self.tag):
            return
        missing = [m for m in self.members_used if has(f"{self.tag}.{m}") is False]
        if missing:
            raise ControllerError(
                f"{self.tag} is missing the {self.instruction} member(s) "
                f"{', '.join(missing)} that the autotuner needs. Please send the "
                "'Save tag list…' file so this can be fixed."
            )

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

    # ---- manual control: the permission bit wraps each adapter's own logic
    def set_manual_permit(self, tag: str = "", value: int = 1) -> None:
        """Optional BOOL to set before taking manual and put back afterwards,
        for programs that only allow manual while it is set."""
        self.permit_tag, self.permit_value = tag, int(value)

    PERMIT_SETTLE_S = 0.5  # give the logic a few scans to see the bit

    # Member the output is written to in manual (PIDE: CVProg, PID: SO)
    native_cv_member = ""

    def set_manual_output_tag(self, tag: str = "") -> None:
        """Write the manual output (in %) to this tag instead of the
        instruction's own member - e.g. the tag wired to a PIDE's CVProg pin in
        a function block sheet, which would otherwise overwrite our writes."""
        self.cv_write_tag = tag

    @property
    def manual_output_tag(self) -> str:
        return self.cv_write_tag or f"{self.tag}.{self.native_cv_member}"

    def _write_cv(self, cv_pct: float) -> None:
        self.io.write({self.manual_output_tag: float(cv_pct)})

    def take_manual(self, cv_pct: float) -> None:
        tag = self.permit_tag
        if self.cv_write_tag:  # leave it as found afterwards
            self._cv_write_old = self.io.read([self.cv_write_tag])[self.cv_write_tag]
        if tag:
            self._permit_old = self.io.read([tag])[tag]
            self.io.write({tag: self.permit_value})
            self.io.sleep(self.PERMIT_SETTLE_S)
        try:
            self._take_manual(cv_pct)
        except Exception:
            self._restore_extras()
            raise

    def restore(self) -> None:
        try:
            self._restore()
        finally:
            self._restore_extras()

    def _restore_extras(self) -> None:
        try:
            if self.cv_write_tag and self._cv_write_old is not None:
                old, self._cv_write_old = self._cv_write_old, None
                self.io.write({self.cv_write_tag: old})
        finally:
            self._restore_permit()

    def _restore_permit(self) -> None:
        tag = self.permit_tag
        if tag and self._permit_old is not None:
            old, self._permit_old = self._permit_old, None
            self.io.write({tag: old})

    def _take_manual(self, cv_pct: float) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    def set_cv(self, cv_pct: float) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    def _restore(self) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    # gains (delegated to the gain store)
    def gains(self) -> PIDGains:
        return self.gain_store.read()

    def write_gains(self, gains: PIDGains) -> dict[str, float]:
        """Write gains (ISA form) wherever this loop keeps them; verified."""
        return self.gain_store.write(gains)

    def write_native_gains(self, values: dict[str, float]) -> None:
        """Write raw stored values back, e.g. to restore the original gains."""
        self.gain_store.write_values(values)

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
    native_cv_member = "CVProg"
    members_used = (
        "PV", "SP", "CV", "CVProg", "Manual", "Auto", "CasRat", "ProgOper", "Override", "Hand",
        "ProgProgReq", "ProgOperReq", "ProgAutoReq", "ProgManualReq", "ProgCasRatReq",
        "ProgValueReset", "ControlAction", "PVEUMax", "PVEUMin", "CVHLimit", "CVLLimit",
        "PGain", "IGain", "DGain", "DependIndepend",
    )
    _req = ("ProgProgReq", "ProgOperReq", "ProgAutoReq", "ProgManualReq", "ProgCasRatReq")

    def read_config(self) -> LoopConfig:
        v = self._read("ControlAction", "PVEUMax", "PVEUMin", "CVHLimit", "CVLLimit")
        return LoopConfig(
            kind=self.instruction,
            reverse_acting=not bool(v["ControlAction"]),
            pv_min=float(v["PVEUMin"]),
            pv_max=float(v["PVEUMax"]),
            cv_min=float(v["CVLLimit"]),
            cv_max=float(v["CVHLimit"]),
        )

    def read_status(self) -> LoopStatus:
        v = self._read("PV", "SP", "CV", "Manual", "Auto", "CasRat", "ProgOper", "Override", "Hand")
        if v["Hand"]:
            mode = "Hand"
        elif v["Override"]:
            mode = "Override"
        elif v["Manual"]:
            mode = "Manual"
        elif v["CasRat"]:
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

    def _take_manual(self, cv_pct: float) -> None:
        snap = self._read("Manual", "Auto", "CasRat", "ProgOper", "CV", "ProgValueReset", *self._req)
        if snap["ProgValueReset"]:
            raise ControllerError(
                f"{self.tag}.ProgValueReset is set, so the instruction clears program "
                "requests every scan and the autotuner cannot take manual control."
            )
        self._snapshot = snap
        self._write_cv(cv_pct)
        self._write(ProgOperReq=0, ProgAutoReq=0, ProgProgReq=1, ProgManualReq=1)
        ok = self._wait_for(lambda: self.read_status().in_manual)
        # Release the request bits; PIDE keeps the mode it has transitioned to.
        self._write(ProgProgReq=0, ProgManualReq=0)
        if not ok:
            self._restore()
            raise ControllerError(
                "The loop did not switch to Program-Manual. Check for Hand/Override mode "
                "or logic that is forcing the mode. If your program only allows manual "
                "while a bit is on, set it under 'Manual control…'."
            )

    def set_cv(self, cv_pct: float) -> None:
        self._write_cv(cv_pct)

    def _restore(self) -> None:
        snap = self._snapshot
        if snap is None:
            return
        try:
            if snap["Auto"] or snap["CasRat"]:
                # Leave CVProg where it is: PIDE transitions bumplessly to auto.
                req = "ProgCasRatReq" if snap["CasRat"] else "ProgAutoReq"
                self._write(ProgProgReq=1, ProgManualReq=0, **{req: 1})
                self._wait_for(lambda: not self.read_status().extra["Manual"])
                self._write(**{req: 0})
            else:
                self._write_cv(float(snap["CV"]))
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
    native_cv_member = "SO"
    members_used = ("PV", "SP", "OUT", "SO", "SWM", "MO", "CA", "PE", "MAXS", "MINS",
                    "MAXO", "MINO", "KP", "KI", "KD")

    def read_config(self) -> LoopConfig:
        v = self._read("CA", "MAXS", "MINS", "MAXO", "MINO")
        pv_min, pv_max = float(v["MINS"]), float(v["MAXS"])
        if pv_max == pv_min:
            pv_min, pv_max = 0.0, 100.0
        cv_min, cv_max = float(v["MINO"]), float(v["MAXO"])
        if cv_max <= cv_min:
            cv_min, cv_max = 0.0, 100.0
        return LoopConfig(
            kind=self.instruction,
            reverse_acting=not bool(v["CA"]),
            pv_min=pv_min,
            pv_max=pv_max,
            cv_min=cv_min,
            cv_max=cv_max,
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

    def _take_manual(self, cv_pct: float) -> None:
        self._snapshot = self._read("SWM", "SO", "OUT")
        self._write_cv(cv_pct)
        self._write(SWM=1)
        if not self._wait_for(lambda: self.read_status().in_manual):
            self._restore()
            raise ControllerError(
                "The loop did not switch to software manual. If your program only allows "
                "manual while a bit is on, set it under 'Manual control…'.")

    def set_cv(self, cv_pct: float) -> None:
        self._write_cv(cv_pct)

    def _restore(self) -> None:
        snap = self._snapshot
        if snap is None:
            return
        try:
            if snap["SWM"]:
                self._write_cv(float(snap["SO"]))
            else:
                self._write(SWM=0)
                self._write_cv(float(snap["SO"]))
        finally:
            self._snapshot = None


@dataclass
class CustomLoopSpec:
    """A loop defined by tags the user picks (saved as JSON).

    Output values are in engineering units; ``cv_min``/``cv_max`` are the
    output values that correspond to 0 % and 100 % (e.g. 0/100, or 0/27648
    for a raw analog output).
    """

    name: str
    pv_tag: str
    sp_tag: str
    cv_tag: str  # where the loop's output can be read
    manual_tag: str  # BOOL that puts the loop in manual
    manual_value: int = 1  # value of manual_tag that means "manual" (0 for an "Auto" bit)
    manual_cv_tag: str = ""  # where to write the output in manual ("" = cv_tag)
    manual_status_tag: str = ""  # optional BOOL that confirms manual ("" = manual_tag)
    pv_min: float = 0.0
    pv_max: float = 100.0
    cv_min: float = 0.0
    cv_max: float = 100.0
    reverse_acting: bool = True
    gains: dict = field(default_factory=dict)  # gain store spec

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "CustomLoopSpec":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in known})

    def tags(self) -> list[str]:
        """Every tag the loop uses (for checking they can be read)."""
        out = [self.pv_tag, self.sp_tag, self.cv_tag, self.manual_tag]
        out += [t for t in (self.manual_cv_tag, self.manual_status_tag) if t]
        return out


class CustomLoop(LoopAdapter):
    """A loop made from user-chosen tags (PV, SP, output, manual bit...).

    To test it, the tool sets the manual bit and writes the output tag
    (``manual_cv_tag``, defaulting to the output tag itself); afterwards it
    puts the manual bit back as it was. The user's logic must honour the
    manual bit by holding the output at the value written.
    """

    instruction = "Custom"

    def __init__(self, io: TagIO, spec: CustomLoopSpec, gain_store: GainStore | None = None):
        if spec.pv_max == spec.pv_min:
            raise ControllerError("PV range: maximum must differ from minimum.")
        if spec.cv_max == spec.cv_min:
            raise ControllerError("Output range: maximum must differ from minimum.")
        self.spec = spec
        super().__init__(io, spec.name, gain_store)

    def default_gain_store(self) -> GainStore:
        if not self.spec.gains:
            raise ControllerError("No gain location configured for this loop.")
        return gain_store_from_spec(self.io, self.spec.gains)

    @property
    def _out_tag(self) -> str:
        return self.spec.manual_cv_tag or self.spec.cv_tag

    @property
    def manual_output_tag(self) -> str:
        return self._out_tag

    @property
    def _status_tag(self) -> str:
        return self.spec.manual_status_tag or self.spec.manual_tag

    def cv_to_pct(self, cv_eu: float) -> float:
        s = self.spec
        return (cv_eu - s.cv_min) / (s.cv_max - s.cv_min) * 100.0

    def cv_to_eu(self, cv_pct: float) -> float:
        s = self.spec
        return s.cv_min + cv_pct / 100.0 * (s.cv_max - s.cv_min)

    def read_config(self) -> LoopConfig:
        s = self.spec
        return LoopConfig(
            kind="Custom",
            reverse_acting=s.reverse_acting,
            pv_min=float(s.pv_min),
            pv_max=float(s.pv_max),
            cv_min=0.0,
            cv_max=100.0,
        )

    def read_status(self) -> LoopStatus:
        s = self.spec
        v = self.io.read([s.pv_tag, s.sp_tag, s.cv_tag, self._status_tag])
        manual = bool(v[self._status_tag]) == bool(s.manual_value)
        pv, sp = float(v[s.pv_tag]), float(v[s.sp_tag])
        return LoopStatus(
            pv_eu=pv,
            sp_eu=sp,
            cv_pct=self.cv_to_pct(float(v[s.cv_tag])),
            pv_pct=self.to_pct(pv),
            sp_pct=self.to_pct(sp),
            mode="Manual" if manual else "Auto",
            in_manual=manual,
            extra={"Manual": manual},
        )

    def _take_manual(self, cv_pct: float) -> None:
        s = self.spec
        snap = self.io.read([s.manual_tag, self._out_tag])
        self._snapshot = snap
        self.io.write({self._out_tag: float(self.cv_to_eu(cv_pct))})
        self.io.write({s.manual_tag: int(s.manual_value)})
        if not self._wait_for(lambda: self.read_status().in_manual):
            self._restore()
            raise ControllerError(
                f"The loop did not switch to manual after writing {s.manual_tag} = "
                f"{int(s.manual_value)}. Check the manual tag and its polarity."
            )

    def set_cv(self, cv_pct: float) -> None:
        self.io.write({self._out_tag: float(self.cv_to_eu(cv_pct))})

    def _restore(self) -> None:
        snap = self._snapshot
        if snap is None:
            return
        s = self.spec
        try:
            was_manual = bool(snap[s.manual_tag]) == bool(s.manual_value)
            if was_manual:
                self.io.write({self._out_tag: snap[self._out_tag]})
            else:
                self.io.write({s.manual_tag: snap[s.manual_tag]})
        finally:
            self._snapshot = None


def make_loop(
    io: TagIO,
    tag: str,
    instruction: str | None = None,
    gain_spec: dict | None = None,
) -> LoopAdapter:
    """Open a PIDE / PID loop. ``gain_spec`` overrides where gains are written."""
    instruction = instruction or io.tag_type(tag)
    store = gain_store_from_spec(io, gain_spec) if gain_spec else None
    if instruction == INSTR_PIDE:
        return PIDELoop(io, tag, store)
    if instruction == INSTR_PID:
        return PIDLoop(io, tag, store)
    raise ControllerError(
        f"{tag} is not a PIDE or PID tag (type: {instruction}). "
        "Use 'New custom loop' to pick its tags instead."
    )
