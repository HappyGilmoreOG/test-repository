"""A simulated Logix controller with a few PID loops.

Implements the same ``TagIO`` interface as :class:`LogixConnection` so the
whole application can be exercised without hardware. Each loop is an FOPDT
process controlled by an emulation of the PIDE or ladder PID instruction
(mode handling, gain forms, output limits). Simulated time can run faster than
real time (``speed``) for quick demos and tests.

There is also one loop whose PID is hidden inside an AOI-style structure
(``Program:HTST.TIC420_Heat``) with an "AutoMode" bit, and whose gains live in
separate HMI tags that the logic copies into the PID every scan - the case the
"custom loop" and "gain tags" features are for. A few unrelated plant tags make
the tag browser realistic.
"""

from __future__ import annotations

import math
import random
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from .logix import ControllerError
from .tuning import GAIN_FORMATS, INSTR_PID, INSTR_PIDE, from_logix, gains_from_values

CONTROL_DT = 0.1  # simulated controller task period, s


@dataclass
class SimProcess:
    K: float  # %PV / %CV
    tau: float
    theta: float
    noise: float = 0.05  # % of span, std dev
    x: float = 0.0  # deviation state, %
    pv_bias: float = 50.0  # % PV at u_bias
    u_bias: float = 50.0
    disturbance: float = 0.0  # % added to process input
    history: deque = field(default_factory=deque)

    def __post_init__(self):
        n = max(int(round(self.theta / CONTROL_DT)), 0)
        self.history = deque([self.u_bias] * (n + 1), maxlen=n + 1)

    def step(self, u: float, dt: float) -> float:
        self.history.append(u + self.disturbance)
        ud = self.history[0]
        a = math.exp(-dt / self.tau)
        self.x = a * self.x + (1 - a) * self.K * (ud - self.u_bias)
        return self.pv_bias + self.x

    def pv(self) -> float:
        return self.pv_bias + self.x + random.gauss(0.0, self.noise)


class _SimLoop:
    def __init__(self, name: str, instruction: str, proc: SimProcess, members: dict[str, Any]):
        self.name = name
        self.instruction = instruction
        self.proc = proc
        self.m = members
        self.e1 = 0.0
        self.pv1 = None
        self.pv2 = None
        # plant logic: force the loop back to auto unless this BOOL tag is 1
        self.force_auto_unless: str | None = None
        # FBD wiring: CVProg pin fed from this tag every scan (and the logic
        # makes the tag track CV while in auto, for bumpless transfer)
        self.cvprog_wired_from: str | None = None


class SimulatedController:
    def __init__(self, speed: float = 1.0, seed: int | None = None):
        if seed is not None:
            random.seed(seed)
        self.speed = speed
        self._lock = threading.RLock()
        self._t = 0.0
        self.loops: dict[str, _SimLoop] = {}
        # plain tags (not inside a PIDE/PID structure): name -> value / type
        self.flat: dict[str, Any] = {}
        self.flat_types: dict[str, str] = {}
        self.custom: list[_SimLoop] = []
        self._build()
        # settle the loops before anyone looks at them
        for _ in range(int(60 / CONTROL_DT)):
            self._tick()
        self._t = 0.0
        self._target = 0.0
        self._stop = threading.Event()
        self._last_wall = time.monotonic()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    # ------------------------------------------------------------------ setup
    def _build(self):
        self._add_pide(
            "TIC_101_Reactor_Temp",
            SimProcess(K=0.8, tau=40.0, theta=8.0, pv_bias=60.0, u_bias=45.0),
            pv_range=(0.0, 200.0),
            gains={"PGain": 5.5, "IGain": 13.2, "DGain": 0.0},  # too aggressive -> rings
            dependent=False,
        )
        self._add_pide(
            "FIC_205_Feed_Flow",
            SimProcess(K=1.2, tau=3.0, theta=1.0, noise=0.3, pv_bias=40.0, u_bias=35.0),
            pv_range=(0.0, 500.0),
            gains={"PGain": 0.15, "IGain": 1.0, "DGain": 0.0},  # sluggish
            dependent=False,
        )
        self._add_pid(
            "PIC_300_Header_Press",
            SimProcess(K=-0.6, tau=15.0, theta=3.0, pv_bias=55.0, u_bias=50.0),
            pv_range=(0.0, 150.0),
            gains={"KP": 0.8, "KI": 2.0, "KD": 0.0},  # dependent: KI = Ti in min
            dependent=True,
            direct=True,
        )
        self._add_custom_aoi_loop()
        # A loop whose program forbids manual unless a tuning-enable bit is on
        self._add_pide(
            "TIC_510_Pasteurizer",
            SimProcess(K=0.9, tau=30.0, theta=5.0, pv_bias=58.0, u_bias=50.0),
            pv_range=(0.0, 300.0),
            gains={"PGain": 0.5, "IGain": 0.6, "DGain": 0.0},
            dependent=False,
        )
        self.loops["TIC_510_Pasteurizer"].force_auto_unless = "Program:Past.TIC510_TuneEnable"
        self.flat["Program:Past.TIC510_TuneEnable"] = 0
        self.flat_types["Program:Past.TIC510_TuneEnable"] = "BOOL"
        # A PIDE whose CVProg input is wired from a separate "SO" tag
        self._add_pide(
            "FIC_620_CIP_Supply",
            SimProcess(K=1.1, tau=8.0, theta=2.0, noise=0.1, pv_bias=50.0, u_bias=45.0),
            pv_range=(0.0, 200.0),
            gains={"PGain": 0.3, "IGain": 2.0, "DGain": 0.0},
            dependent=False,
        )
        self.loops["FIC_620_CIP_Supply"].cvprog_wired_from = "Program:CIP.FIC620_SO"
        self.flat["Program:CIP.FIC620_SO"] = 45.0
        self.flat_types["Program:CIP.FIC620_SO"] = "REAL"
        # A cooler with long transport delay (dead time 2.5x the lag) and a noisy
        # PV around a 36 degree setpoint
        self._add_pide(
            "TIC_730_Glycol_Cooler",
            SimProcess(K=0.7, tau=8.0, theta=20.0, noise=0.4, pv_bias=36.0, u_bias=40.0),
            pv_range=(0.0, 100.0),
            gains={"PGain": 0.4, "IGain": 0.5, "DGain": 0.0},
            dependent=False,
        )
        for name, typ, val in (
            ("Line1_Running", "BOOL", 1),
            ("Tank1_Level", "REAL", 62.5),
            ("Tank1_Level_SP", "REAL", 60.0),
            ("Program:HTST.FlowDiversion", "BOOL", 0),
            ("Program:HTST.HoldTubeTemp", "REAL", 163.2),
            ("Program:CIP.SupplyTemp", "REAL", 158.0),
            ("Program:CIP.ReturnTemp", "REAL", 151.4),
            ("Program:CIP.Step", "DINT", 4),
        ):
            self.flat[name] = val
            self.flat_types[name] = typ

    def _add_custom_aoi_loop(self):
        """HTST heating loop: PID inside an AOI, gains in HMI tags (Kc, Ti min, Td min)."""
        base = "Program:HTST.TIC420_Heat"
        proc = SimProcess(K=1.0, tau=20.0, theta=4.0, pv_bias=66.0, u_bias=40.0)
        lo, hi = 0.0, 250.0
        sp = lo + proc.pv_bias / 100 * (hi - lo)
        tags = {
            f"{base}.PV": ("REAL", sp),
            f"{base}.SP": ("REAL", sp),
            f"{base}.Out": ("REAL", proc.u_bias),
            f"{base}.ManualOut": ("REAL", proc.u_bias),
            f"{base}.AutoMode": ("BOOL", 1),  # 1 = auto, 0 = manual
            f"{base}.Alarm": ("BOOL", 0),
            "HMI_TIC420_Kc": ("REAL", 0.4),  # sluggish
            "HMI_TIC420_Ti": ("REAL", 3.0),  # minutes
            "HMI_TIC420_Td": ("REAL", 0.0),  # minutes
        }
        for k, (typ, v) in tags.items():
            self.flat[k] = v
            self.flat_types[k] = typ
        lp = _SimLoop(base, "Custom", proc, {"base": base, "lo": lo, "hi": hi})
        self.custom.append(lp)

    def _add_pide(self, name, proc, pv_range, gains, dependent):
        lo, hi = pv_range
        sp = lo + proc.pv_bias / 100 * (hi - lo)
        m = {
            "PV": sp, "SP": sp, "CV": proc.u_bias, "CVProg": proc.u_bias, "CVOper": proc.u_bias,
            "PVEUMax": hi, "PVEUMin": lo, "CVHLimit": 100.0, "CVLLimit": 0.0,
            "DependIndepend": int(dependent), "ControlAction": 0,
            "Manual": 0, "Auto": 1, "CasRat": 0, "Override": 0, "Hand": 0, "ProgOper": 0,
            "ProgValueReset": 0, "ProgProgReq": 0, "ProgOperReq": 0, "ProgAutoReq": 0,
            "ProgManualReq": 0, "ProgCasRatReq": 0,
            **gains,
        }
        self.loops[name] = _SimLoop(name, INSTR_PIDE, proc, m)

    def _add_pid(self, name, proc, pv_range, gains, dependent, direct=False):
        lo, hi = pv_range
        sp = lo + proc.pv_bias / 100 * (hi - lo)
        m = {
            "PV": sp, "SP": sp, "OUT": proc.u_bias, "SO": proc.u_bias, "SWM": 0, "MO": 0,
            "PE": int(not dependent), "CA": int(direct),
            "MAXS": hi, "MINS": lo, "MAXO": 100.0, "MINO": 0.0,
            **gains,
        }
        self.loops[name] = _SimLoop(name, INSTR_PID, proc, m)

    # -------------------------------------------------------------- execution
    def _run(self):
        while not self._stop.is_set():
            time.sleep(0.005)
            now = time.monotonic()
            sim_dt = (now - self._last_wall) * self.speed
            self._last_wall = now
            with self._lock:
                # Accumulate wall time so fractions of a control step are
                # carried over rather than lost (otherwise slow speeds freeze).
                self._target += sim_dt
                while self._t + CONTROL_DT <= self._target + 1e-9:
                    self._tick()
                    self._t += CONTROL_DT

    def _tick(self):
        for lp in self.loops.values():
            if lp.instruction == INSTR_PIDE:
                self._exec_pide(lp)
            else:
                self._exec_pid(lp)
        for lp in self.custom:
            self._exec_custom(lp)

    def _exec_custom(self, lp: _SimLoop):
        f, b = self.flat, lp.m["base"]
        lo, hi = lp.m["lo"], lp.m["hi"]
        pv_pct = lp.proc.pv()
        f[f"{b}.PV"] = lo + pv_pct / 100 * (hi - lo)
        sp_pct = (f[f"{b}.SP"] - lo) / (hi - lo) * 100
        if f[f"{b}.AutoMode"]:
            # logic copies the HMI gain tags into the PID every scan
            gains = gains_from_values(
                f["HMI_TIC420_Kc"], f["HMI_TIC420_Ti"], f["HMI_TIC420_Td"], GAIN_FORMATS["DEP_MIN"]
            )
            out = f[f"{b}.Out"] + self._pid_increment(lp, gains, pv_pct, sp_pct, True)
            f[f"{b}.ManualOut"] = min(max(out, 0.0), 100.0)  # tracks for bumpless transfer
        else:
            out = f[f"{b}.ManualOut"]
            lp.e1 = sp_pct - pv_pct
        out = min(max(out, 0.0), 100.0)
        f[f"{b}.Out"] = out
        lp.pv2, lp.pv1 = lp.pv1, pv_pct
        lp.proc.step(out, CONTROL_DT)

    @staticmethod
    def _pid_increment(lp: _SimLoop, gains, pv_pct, sp_pct, reverse: bool) -> float:
        s = 1.0 if reverse else -1.0
        e = s * (sp_pct - pv_pct)
        pv1 = lp.pv1 if lp.pv1 is not None else pv_pct
        pv2 = lp.pv2 if lp.pv2 is not None else pv1
        i = 0.0 if math.isinf(gains.Ti) else CONTROL_DT / gains.Ti * e
        d = -s * gains.Td / CONTROL_DT * (pv_pct - 2 * pv1 + pv2)
        inc = gains.Kc * ((e - lp.e1) + i + d)
        lp.e1 = e
        return inc

    def _exec_pide(self, lp: _SimLoop):
        m = lp.m
        if m["ProgValueReset"]:
            for k in ("ProgProgReq", "ProgOperReq", "ProgAutoReq", "ProgManualReq", "ProgCasRatReq"):
                m[k] = 0
        # control (program/operator) transitions
        if m["ProgOperReq"]:
            m["ProgOper"] = 0
        elif m["ProgProgReq"]:
            m["ProgOper"] = 1
        # mode transitions (program requests only honoured in program control)
        if m["ProgOper"]:
            if m["ProgManualReq"]:
                m["Manual"], m["Auto"], m["CasRat"] = 1, 0, 0
            elif m["ProgAutoReq"]:
                m["Manual"], m["Auto"], m["CasRat"] = 0, 1, 0
            elif m["ProgCasRatReq"]:
                m["Manual"], m["Auto"], m["CasRat"] = 0, 0, 1
        # plant logic (like a rung writing ProgAutoReq every scan)
        if lp.force_auto_unless and not self.flat.get(lp.force_auto_unless):
            m["Manual"], m["Auto"], m["CasRat"] = 0, 1, 0

        span = (m["PVEUMax"] - m["PVEUMin"]) or 100.0
        pv_pct = lp.proc.pv()
        m["PV"] = m["PVEUMin"] + pv_pct / 100 * span
        sp_pct = (m["SP"] - m["PVEUMin"]) / span * 100

        if lp.cvprog_wired_from:
            m["CVProg"] = self.flat[lp.cvprog_wired_from]  # the wire wins every scan
        if m["Manual"]:
            cv = m["CVProg"] if m["ProgOper"] else m["CVOper"]
            lp.e1 = (1 if not m["ControlAction"] else -1) * (sp_pct - pv_pct)
        else:
            gains = from_logix(
                {k: m[k] for k in ("PGain", "IGain", "DGain")}, INSTR_PIDE, bool(m["DependIndepend"])
            )
            cv = m["CV"] + self._pid_increment(lp, gains, pv_pct, sp_pct, not m["ControlAction"])
            m["CVProg"] = m["CVOper"] = cv
            if lp.cvprog_wired_from:
                self.flat[lp.cvprog_wired_from] = cv  # logic: SO tracks CV in auto
        cv = min(max(cv, m["CVLLimit"]), m["CVHLimit"])
        m["CV"] = cv
        lp.pv2, lp.pv1 = lp.pv1, pv_pct
        lp.proc.step(cv, CONTROL_DT)

    def _exec_pid(self, lp: _SimLoop):
        m = lp.m
        span = (m["MAXS"] - m["MINS"]) or 100.0
        pv_pct = lp.proc.pv()
        m["PV"] = m["MINS"] + pv_pct / 100 * span
        sp_pct = (m["SP"] - m["MINS"]) / span * 100
        if m["SWM"] or m["MO"]:
            out = m["SO"]
            lp.e1 = (1 if not m["CA"] else -1) * (sp_pct - pv_pct)
        else:
            gains = from_logix({k: m[k] for k in ("KP", "KI", "KD")}, INSTR_PID, not m["PE"])
            out = m["OUT"] + self._pid_increment(lp, gains, pv_pct, sp_pct, not m["CA"])
        out = min(max(out, m["MINO"]), m["MAXO"])
        m["OUT"] = out
        lp.pv2, lp.pv1 = lp.pv1, pv_pct
        lp.proc.step(out, CONTROL_DT)

    # --------------------------------------------------------------- TagIO API
    @property
    def description(self) -> str:
        return f"Simulated controller ({self.speed:g}× speed)"

    @property
    def key(self) -> str:
        return "simulator"

    def _split(self, tag: str) -> tuple[_SimLoop, str]:
        base, _, member = tag.partition(".")
        if base not in self.loops:
            raise ControllerError(f"Read/write {tag} failed: tag does not exist")
        lp = self.loops[base]
        if member not in lp.m:
            raise ControllerError(f"Read/write {tag} failed: member does not exist")
        return lp, member

    def read(self, tags: list[str]) -> dict[str, Any]:
        with self._lock:
            out = {}
            for tag in tags:
                if tag in self.flat:
                    out[tag] = self.flat[tag]
                else:
                    lp, member = self._split(tag)
                    out[tag] = lp.m[member]
            return out

    def write(self, values: dict[str, Any]) -> None:
        with self._lock:
            for tag in values:  # check all first, like a real multi-write
                if tag not in self.flat:
                    self._split(tag)
            for tag, v in values.items():
                if tag in self.flat:
                    self.flat[tag] = v
                else:
                    lp, member = self._split(tag)
                    lp.m[member] = v

    def list_loops(self) -> list[tuple[str, str]]:
        return sorted((n, lp.instruction) for n, lp in self.loops.items())

    _BOOL_MEMBERS = {
        "DependIndepend", "ControlAction", "Manual", "Auto", "CasRat", "Override", "Hand",
        "ProgOper", "ProgValueReset", "ProgProgReq", "ProgOperReq", "ProgAutoReq",
        "ProgManualReq", "ProgCasRatReq", "SWM", "MO", "PE", "CA",
    }

    def browse_tags(self) -> list[tuple[str, str]]:
        out = []
        for name, lp in self.loops.items():
            out.append((name, lp.instruction))
            for m in lp.m:
                out.append((f"{name}.{m}", "BOOL" if m in self._BOOL_MEMBERS else "REAL"))
        out += list(self.flat_types.items())
        return sorted(out, key=lambda x: x[0].lower())

    def has_tag(self, tag: str) -> bool | None:
        if tag in self.flat or tag in self.loops:
            return True
        base, _, member = tag.partition(".")
        return base in self.loops and member in self.loops[base].m

    def diagnostics(self) -> str:
        return "Simulated controller\n" + "\n".join(f"{n}\t{t}" for n, t in self.browse_tags())

    def tag_type(self, tag: str) -> str | None:
        lp = self.loops.get(tag)
        if lp:
            return lp.instruction
        return self.flat_types.get(tag)

    def now(self) -> float:
        with self._lock:
            return self._t

    def sleep(self, seconds: float) -> None:
        time.sleep(max(seconds, 0.0) / self.speed)

    def close(self) -> None:
        self._stop.set()
