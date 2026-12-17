"""Running identification tests against a live loop.

Both tests follow the same safety pattern:

1. Snapshot the loop and take it to manual at its current output (bumpless).
2. Drive the output while sampling PV.
3. Abort immediately if the PV leaves the user's safe band, the loop is
   taken out of manual by someone else, communication fails, the time limit
   is reached, or the user presses Abort.
4. **Always** restore the loop's original mode (in a ``finally`` block).

The runners are plain Python (no GUI dependency) and report progress through
callbacks, so they can be unit tested and driven from a worker thread.
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from .logix import ControllerError, LoopAdapter
from .tuning import FOPDT, RelayResult, analyze_relay, analyze_step

SampleCallback = Callable[[float, float, float, float], None]  # t, pv%, sp%, cv%
StatusCallback = Callable[[str], None]


class TestAborted(RuntimeError):
    __test__ = False  # not a pytest test class

    pass


@dataclass
class SafetyLimits:
    pv_low_eu: float
    pv_high_eu: float
    max_duration_s: float = 1800.0


@dataclass
class RelayParams:
    amplitude_pct: float = 5.0  # CV swing either side of the starting output
    # Down-swing = amplitude * asymmetry. An asymmetric relay lets the test
    # identify process gain and lag separately (a symmetric one cannot on
    # lag-dominant processes). 1.0 = symmetric.
    asymmetry: float = 0.5
    hysteresis_pct: float | None = None  # None = automatic from measured noise
    cycles: int = 4
    baseline_s: float = 10.0
    poll_s: float = 0.1


@dataclass
class StepParams:
    step_pct: float = 5.0
    baseline_s: float = 20.0
    max_after_step_s: float = 600.0
    stop_when_settled: bool = True
    poll_s: float = 0.2


@dataclass
class TestData:
    t: list[float] = field(default_factory=list)
    pv: list[float] = field(default_factory=list)
    sp: list[float] = field(default_factory=list)
    cv: list[float] = field(default_factory=list)

    def add(self, t, pv, sp, cv):
        self.t.append(t)
        self.pv.append(pv)
        self.sp.append(sp)
        self.cv.append(cv)

    def arrays(self):
        return (np.array(self.t), np.array(self.pv), np.array(self.sp), np.array(self.cv))

    def to_csv(self, path: str, loop: LoopAdapter | None = None):
        with open(path, "w") as f:
            f.write("time_s,pv_pct,sp_pct,cv_pct")
            f.write(",pv_eu,sp_eu\n" if loop else "\n")
            for t, pv, sp, cv in zip(self.t, self.pv, self.sp, self.cv):
                row = f"{t:.3f},{pv:.4f},{sp:.4f},{cv:.4f}"
                if loop:
                    row += f",{loop.to_eu(pv):.4f},{loop.to_eu(sp):.4f}"
                f.write(row + "\n")


@dataclass
class TestOutcome:
    kind: str  # "relay" or "step"
    data: TestData
    model: FOPDT | None = None
    relay: RelayResult | None = None
    step_time: float | None = None  # step test: when the output was stepped
    baseline_end: float = 0.0  # end of the pre-test baseline window, s
    warnings: list[str] = field(default_factory=list)


class _Runner:
    def __init__(
        self,
        loop: LoopAdapter,
        limits: SafetyLimits,
        on_sample: SampleCallback | None = None,
        on_status: StatusCallback | None = None,
        stop_event: threading.Event | None = None,
    ):
        self.loop = loop
        self.io = loop.io
        self.limits = limits
        self.on_sample = on_sample or (lambda *a: None)
        self.on_status = on_status or (lambda s: None)
        self.stop = stop_event or threading.Event()
        self.data = TestData()
        self.t0 = 0.0
        self.cv_lo = max(loop.config.cv_min, 0.0)
        self.cv_hi = min(loop.config.cv_max, 100.0)

    def clamp(self, cv: float) -> float:
        return min(max(cv, self.cv_lo), self.cv_hi)

    def sample(self, require_manual: bool = True):
        if self.stop.is_set():
            raise TestAborted("Aborted by user.")
        try:
            st = self.loop.read_status()
        except Exception as exc:
            raise TestAborted(f"Communication error: {exc}") from exc
        t = self.io.now() - self.t0
        if self.t0 and t > self.limits.max_duration_s:
            raise TestAborted("Maximum test duration reached.")
        if not (self.limits.pv_low_eu <= st.pv_eu <= self.limits.pv_high_eu):
            raise TestAborted(
                f"PV {st.pv_eu:.2f} left the safe band "
                f"[{self.limits.pv_low_eu:g}, {self.limits.pv_high_eu:g}]."
            )
        if require_manual and not st.in_manual:
            raise TestAborted(f"Loop was taken out of manual externally (mode: {st.mode}).")
        self.data.add(t, st.pv_pct, st.sp_pct, st.cv_pct)
        self.on_sample(t, st.pv_pct, st.sp_pct, st.cv_pct)
        return t, st

    def wait_until(self, t_next: float):
        dt = t_next - self.io.now()
        if dt > 0:
            # sleep in small slices so abort is responsive
            end = t_next
            while (rem := end - self.io.now()) > 0:
                if self.stop.is_set():
                    raise TestAborted("Aborted by user.")
                self.io.sleep(min(rem, 0.1))

    def restore(self):
        try:
            self.loop.restore()
            self.on_status("Loop returned to its original mode.")
        except Exception as exc:  # pragma: no cover - comms failure during restore
            self.on_status(f"WARNING: could not restore loop mode: {exc}. CHECK THE LOOP.")
            raise


def run_relay_test(
    loop: LoopAdapter,
    params: RelayParams,
    limits: SafetyLimits,
    on_sample: SampleCallback | None = None,
    on_status: StatusCallback | None = None,
    stop_event: threading.Event | None = None,
) -> TestOutcome:
    r = _Runner(loop, limits, on_sample, on_status, stop_event)
    io = loop.io
    sign = 1.0 if loop.config.reverse_acting else -1.0

    # 1. Baseline in the current mode to measure noise and output bias
    r.on_status("Measuring baseline noise…")
    r.t0 = io.now()
    pvs, cvs = [], []
    t_next = io.now()
    while io.now() - r.t0 < params.baseline_s:
        _, st = r.sample(require_manual=False)
        pvs.append(st.pv_pct)
        cvs.append(st.cv_pct)
        t_next += params.poll_s
        r.wait_until(t_next)
    sp = float(np.median(r.data.sp))
    bias = float(np.mean(cvs))
    noise = float(np.std(np.diff(pvs))) if len(pvs) > 2 else 0.0
    hyst = params.hysteresis_pct if params.hysteresis_pct is not None else max(3 * noise, 0.1)
    d = params.amplitude_pct
    asym = min(max(params.asymmetry, 0.2), 1.0)
    d_up = r.clamp(bias + d) - bias
    d_dn = bias - r.clamp(bias - d * asym)
    if min(d_up, d_dn) < 0.5:
        raise TestAborted("Output is too close to its limits for a relay test.")
    pv_base = float(np.mean(pvs))
    r.on_status(f"Bias {bias:.1f} %, relay +{d_up:.1f}/−{d_dn:.1f} %, hysteresis {hyst:.2f} %PV")

    # 2. Relay experiment
    loop.take_manual(bias)
    outcome = TestOutcome("relay", r.data, baseline_end=params.baseline_s)
    try:
        # Kick the relay immediately so it starts even if PV is inside the hysteresis band
        cv = bias + d_up if sign * (sp - r.data.pv[-1]) >= 0 else bias - d_dn
        loop.set_cv(cv)
        t_next = io.now()
        switches = 0
        needed = 2 * (params.cycles + 1)
        while switches < needed:
            t, st = r.sample()
            e = sign * (sp - st.pv_pct)
            new = cv
            if e > hyst:
                new = bias + d_up
            elif e < -hyst:
                new = bias - d_dn
            if new != cv:
                switches += 1
                cv = new
                loop.set_cv(cv)
                r.on_status(f"Relay switch {switches}/{needed} at t = {t:.1f} s")
            t_next += params.poll_s
            r.wait_until(t_next)
        loop.set_cv(bias)
    finally:
        r.restore()

    t, pv, _, cvarr = r.data.arrays()
    mask = t >= params.baseline_s
    # Analysis assumes a positive process gain; mirror PV for direct-acting loops.
    outcome.relay = analyze_relay(
        t[mask], sign * pv[mask], cvarr[mask], sign * sp, (d_up + d_dn) / 2, hyst,
        baseline=(sign * pv_base, bias),
    )
    outcome.model = outcome.relay.model
    outcome.warnings = list(outcome.relay.warnings)
    if outcome.model is not None:
        outcome.model.K *= sign
        if outcome.model.controllability < 0.3:
            outcome.warnings.append(
                "Lag-dominant process: a relay test measures gain/lag ratio and dead time "
                "well, but gain and lag individually less precisely. Tuning is still valid; "
                "run a step test if you need an accurate process gain."
            )
    return outcome


def run_step_test(
    loop: LoopAdapter,
    params: StepParams,
    limits: SafetyLimits,
    on_sample: SampleCallback | None = None,
    on_status: StatusCallback | None = None,
    stop_event: threading.Event | None = None,
) -> TestOutcome:
    r = _Runner(loop, limits, on_sample, on_status, stop_event)
    io = loop.io
    st0 = loop.read_status()
    cv0 = st0.cv_pct
    cv1 = r.clamp(cv0 + params.step_pct)
    if abs(cv1 - cv0) < 0.5:
        raise TestAborted("Output is too close to its limit to make this step.")

    loop.take_manual(cv0)
    outcome = TestOutcome("step", r.data)
    try:
        r.on_status("Holding output steady (baseline)…")
        r.t0 = io.now()
        t_next = r.t0
        while io.now() - r.t0 < params.baseline_s:
            r.sample()
            t_next += params.poll_s
            r.wait_until(t_next)

        loop.set_cv(cv1)
        t_next = io.now()
        step_time = io.now() - r.t0
        outcome.step_time = outcome.baseline_end = step_time
        r.on_status(f"Output stepped {cv0:.1f} → {cv1:.1f} %. Waiting for PV to settle…")
        while True:
            t, _ = r.sample()
            elapsed = t - step_time
            if elapsed >= params.max_after_step_s:
                r.on_status("Step time limit reached.")
                break
            if params.stop_when_settled and _settled(r.data, step_time):
                r.on_status(f"PV settled after {elapsed:.0f} s.")
                break
            t_next += params.poll_s
            r.wait_until(t_next)
        loop.set_cv(cv0)
    finally:
        r.restore()

    t, pv, _, cv = r.data.arrays()
    outcome.model = analyze_step(t, pv, cv, step_time)
    if outcome.model.fit_quality is not None and outcome.model.fit_quality < 0.9:
        outcome.warnings.append(
            f"Model fit is poor (R² = {outcome.model.fit_quality:.2f}). The process may be "
            "noisy, integrating, or was disturbed during the test."
        )
    pre = pv[t < step_time]
    noise = float(np.std(pre)) if len(pre) > 2 else 0.0
    if abs(outcome.model.K * (cv1 - cv0)) < 5 * noise:
        outcome.warnings.append("PV change was small compared to noise; use a bigger step.")
    return outcome


def _settled(data: TestData, step_time: float) -> bool:
    t = np.asarray(data.t)
    pv = np.asarray(data.pv)
    post = t >= step_time
    tt, yy = t[post], pv[post]
    if len(tt) < 30 or tt[-1] - tt[0] < 15:
        return False
    pre = pv[~post]
    change = abs(yy[-1] - (pre.mean() if len(pre) else yy[0]))
    elapsed = tt[-1] - tt[0]
    win = tt >= tt[-1] - elapsed / 4  # last quarter of the response
    if win.sum() < 10:
        return False
    # Compare means of the two halves of the window -> drift
    w = yy[win]
    half = len(w) // 2
    drift = abs(w[half:].mean() - w[:half].mean())
    noise = np.std(np.diff(pre)) if len(pre) > 3 else 0.0
    return change > 3 * noise and drift < max(0.02 * change, 2 * noise)


def suggest_limits(loop: LoopAdapter, band_pct: float = 15.0) -> SafetyLimits:
    """Default safe band: current PV ± band_pct of span, clipped to the range."""
    st = loop.read_status()
    span = loop.config.pv_span
    lo = max(loop.config.pv_min, st.pv_eu - band_pct / 100 * span)
    hi = min(loop.config.pv_max, st.pv_eu + band_pct / 100 * span)
    if math.isclose(lo, hi):
        hi = lo + span
    return SafetyLimits(pv_low_eu=lo, pv_high_eu=hi)


__all__ = [
    "ControllerError",
    "RelayParams",
    "SafetyLimits",
    "StepParams",
    "TestAborted",
    "TestOutcome",
    "run_relay_test",
    "run_step_test",
    "suggest_limits",
]
