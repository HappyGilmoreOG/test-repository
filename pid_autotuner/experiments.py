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
class StabilityCriteria:
    """When the loop is steady enough to start a test.

    Limits are in % of PV span (output: % of output). ``None`` means
    automatic: 3x the measured sample-to-sample noise, with a small minimum.
    """

    window_s: float | None = None  # watch this long; None = the test's default
    sp_band_pct: float | None = None  # |mean(PV - SP)| below this (loop in auto)
    pv_drift_pct: float | None = None  # PV change between window halves below this
    cv_drift_pct: float | None = None  # output change between window halves below this
    max_wait_s: float | None = None  # None = 10 % of the maximum test duration
    start_anyway: bool = True  # not steady in time: start with a warning, else cancel
    # PV deadband around setpoint (% of span). When set and the loop is in auto,
    # the loop counts as steady as soon as every PV sample in the window is within
    # ±deadband of setpoint - wobble and drift inside the band are ignored.
    # In manual (no setpoint to hold) the checks above apply.
    pv_deadband_pct: float | None = None


AUTO_FLOOR = {"sp": 0.15, "pv": 0.3, "cv": 0.5}  # minimum automatic limits, %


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
    # how long to watch, what counts as steady and how long to wait for it
    poll_s: float = 0.1
    stability: StabilityCriteria = field(default_factory=StabilityCriteria)


@dataclass
class StepParams:
    step_pct: float = 5.0
    baseline_s: float = 20.0
    max_after_step_s: float = 600.0
    stop_when_settled: bool = True
    poll_s: float = 0.2
    stability: StabilityCriteria = field(default_factory=StabilityCriteria)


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
        self._cmd: tuple[float, float] | None = None  # (commanded CV %, time)

    def clamp(self, cv: float) -> float:
        return min(max(cv, self.cv_lo), self.cv_hi)

    # How long the output may take to reach a commanded value, and how close
    # it must get. Catches a wrong manual bit / polarity / output tag, or logic
    # that overrides the output, before the test can do anything misleading.
    FOLLOW_TIMEOUT_S = 10.0
    FOLLOW_TOL_PCT = 1.0

    def take_manual(self, cv: float):
        self.loop.take_manual(cv)
        self._cmd = (cv, self.io.now())

    def command(self, cv: float):
        self.loop.set_cv(cv)
        self._cmd = (cv, self.io.now())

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
        if self._cmd is not None:
            # Checked on every sample, not just once: a read right after a write
            # can show the written value before the logic overwrites it.
            want, t_cmd = self._cmd
            late = self.io.now() - t_cmd > self.FOLLOW_TIMEOUT_S
            if late and abs(st.cv_pct - want) > self.FOLLOW_TOL_PCT:
                raise TestAborted(
                    f"The output did not follow the value written to "
                    f"{getattr(self.loop, 'manual_output_tag', 'the output tag')}: commanded "
                    f"{want:.1f} %, output reads {st.cv_pct:.1f} %. "
                    + (
                        "Something is overwriting that tag - usually the PIDE's CVProg (or "
                        "the PID's SO) is wired from another tag in the logic. Select the "
                        "loop, click 'Manual control…' and choose the tag that feeds it."
                        if self.loop.instruction in ("PIDE", "PID") else
                        "The loop is probably not really in manual - check the manual tag, "
                        "its polarity, the manual output tag and the output range, or logic "
                        "overriding the output."
                    )
                    + " (An output rate limit slower than the test can also cause this.)"
                )
        # Skip samples with no new timestamp (controller/clock not updated yet)
        if not self.data.t or t > self.data.t[-1]:
            self.data.add(t, st.pv_pct, st.sp_pct, st.cv_pct)
            self.on_sample(t, st.pv_pct, st.sp_pct, st.cv_pct)
        return t, st

    def next_tick(self, t_next: float, period: float) -> float:
        """Wait for the next sampling instant. If we've fallen behind (slow
        comms, coarse OS timer), resynchronise instead of bursting samples."""
        t_next = max(t_next + period, self.io.now())
        self.wait_until(t_next)
        return t_next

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

    # 1. Baseline in the current mode: wait until the loop is steady, then
    #    measure noise and the output bias over the last `baseline_s` seconds.
    window = params.stability.window_s or params.baseline_s
    steady = _wait_until_stable(r, params.stability, window, params.poll_s)
    baseline_end = r.data.t[-1]
    tt, pva, _, cva = r.data.arrays()
    win = tt >= baseline_end - window
    pvs, cvs = pva[win], cva[win]
    sp = float(np.median(np.asarray(r.data.sp)[win]))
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
    warnings: list[str] = []
    if not steady:
        warnings.append(
            "The loop was still moving when the test started, so results are less "
            "accurate. For best results, start the test with the loop steady at setpoint."
        )
    r.on_status(f"Bias {bias:.1f} %, relay +{d_up:.1f}/−{d_dn:.1f} %, hysteresis {hyst:.2f} %PV")

    # 2. Relay experiment
    r.take_manual(bias)
    outcome = TestOutcome("relay", r.data, baseline_end=baseline_end)
    cycle_start = baseline_end  # switches before this are not used for Ku/Pu
    try:
        # Kick the relay immediately so it starts even if PV is inside the hysteresis band
        cv = bias + d_up if sign * (sp - r.data.pv[-1]) >= 0 else bias - d_dn
        r.command(cv)
        t_next = io.now()
        switches = 0
        needed = 2 * (params.cycles + 1)
        last_switch_t = io.now() - r.t0
        longest_half = 0.0
        first_wait = max(60.0, 0.1 * limits.max_duration_s)
        widenings = 0
        bias_fixes = 0
        cycle_t0 = None  # time of the last upward switch (start of a cycle)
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
                longest_half = max(longest_half, t - last_switch_t) if switches > 1 else 0.0
                last_switch_t = t
                if new > cv:  # upward switch = end of one full cycle
                    if cycle_t0 is not None and bias_fixes < 5:
                        # The PV oscillates around SP, so the average output over a
                        # full cycle estimates the true steady-state output. If the
                        # bias was off (loop not steady at the start), re-centre.
                        u_avg = _time_average(r.data, cycle_t0, t)
                        if abs(u_avg - bias) > 0.25 * min(d_up, d_dn):
                            bias_fixes += 1
                            bias = u_avg
                            d_up = r.clamp(bias + params.amplitude_pct) - bias
                            d_dn = bias - r.clamp(bias - params.amplitude_pct * asym)
                            if min(d_up, d_dn) < 0.5:
                                raise TestAborted("Output is too close to its limits for a relay test.")
                            new = bias + d_up
                            switches = 1
                            cycle_start = t
                            longest_half = 0.0
                            r.on_status(f"Re-centred relay on the measured steady output {bias:.1f} %")
                            if not any("re-centred" in w for w in warnings):
                                warnings.append(
                                    "The relay was re-centred during the test because the loop "
                                    "wasn't at steady state when it started. The test took "
                                    "longer but the result is still valid."
                                )
                    cycle_t0 = t
                cv = new
                r.command(cv)
                r.on_status(f"Relay switch {switches}/{needed} at t = {t:.1f} s")
            else:
                # Stalled: the PV isn't crossing the setpoint, so the output on
                # this side isn't enough to reverse it (bias was off). Widen it.
                stall = 3 * longest_half if longest_half > 0 else first_wait
                if t - last_switch_t > stall:
                    widenings += 1
                    if widenings > 4:
                        raise TestAborted(
                            "The PV stopped crossing the setpoint even after the output swing "
                            "was widened. Check that the loop can reach its setpoint."
                        )
                    if cv > bias:
                        d_up = r.clamp(bias + d_up * 1.5) - bias
                        cv = bias + d_up
                    else:
                        d_dn = bias - r.clamp(bias - d_dn * 1.5)
                        cv = bias - d_dn
                    r.command(cv)
                    switches = 0  # count full cycles at the new levels
                    cycle_start = t
                    cycle_t0 = None
                    last_switch_t = t
                    longest_half = 0.0
                    r.on_status(
                        f"PV not crossing setpoint – widening output swing to "
                        f"+{d_up:.1f}/−{d_dn:.1f} % and continuing."
                    )
                    if not any("widened" in w for w in warnings):
                        warnings.append(
                            "The relay swing was widened during the test because the PV "
                            "stopped crossing the setpoint (the loop probably wasn't at "
                            "steady state)."
                        )
            t_next = r.next_tick(t_next, params.poll_s)
        r.command(bias)
    finally:
        r.restore()

    t, pv, _, cvarr = r.data.arrays()
    mask = t >= baseline_end
    # Analysis assumes a positive process gain; mirror PV for direct-acting loops.
    outcome.relay = analyze_relay(
        t[mask], sign * pv[mask], cvarr[mask], sign * sp, (d_up + d_dn) / 2, hyst,
        baseline=(sign * pv_base, bias),
        cycle_start=cycle_start,
    )
    outcome.model = outcome.relay.model
    outcome.warnings = warnings + list(outcome.relay.warnings)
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
    # Wait for the loop to be steady in its current mode before touching it.
    pre_steady = True
    if params.stability.max_wait_s != 0 or not params.stability.start_anyway:
        pre_steady = _wait_until_stable(r, params.stability,
                                        params.stability.window_s or 10.0, params.poll_s)
        r.data = TestData()  # the test data starts when manual is taken
        st0 = loop.read_status()
    cv0 = st0.cv_pct
    cv1 = r.clamp(cv0 + params.step_pct)
    if abs(cv1 - cv0) < 0.5:
        raise TestAborted("Output is too close to its limit to make this step.")

    r.take_manual(cv0)
    outcome = TestOutcome("step", r.data)
    try:
        r.on_status("Holding output steady (baseline)…")
        if not r.t0:
            r.t0 = io.now()
        hold_start = t_next = io.now()
        while io.now() - hold_start < params.baseline_s:
            r.sample()
            t_next = r.next_tick(t_next, params.poll_s)
        hold_steady = _is_steady(r.data, params.baseline_s, check_cv=False)

        r.command(cv1)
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
            t_next = r.next_tick(t_next, params.poll_s)
        r.command(cv0)
    finally:
        r.restore()

    t, pv, _, cv = r.data.arrays()
    outcome.model = analyze_step(t, pv, cv, step_time)
    if not pre_steady:
        outcome.warnings.append(
            "The loop wasn't steady (by your start conditions) when the test started, so "
            "results are less accurate.")
    if not hold_steady:
        outcome.warnings.append(
            "The PV was still moving before the step, so the model may be off. Run the "
            "test again with the process steady, or use a longer hold before the step."
        )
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


def _stability(
    data: TestData,
    window_s: float,
    crit: StabilityCriteria | None = None,
    check_cv: bool = True,
    at_setpoint: bool = False,
) -> tuple[bool, list[tuple[str, float, float]]]:
    """Is the loop steady over the last ``window_s``?

    Returns (steady, [(check, measured, limit), ...]) with check in
    "sp" (PV away from setpoint), "pv" (PV drift), "cv" (output drift); all
    values in %. Drift compares the means of the two halves of the window.
    Automatic limits are 3x the sample-to-sample noise (std of differences
    / sqrt 2, unaffected by slow drift) with a small minimum.
    """
    crit = crit or StabilityCriteria()
    t = np.asarray(data.t)
    if len(t) < 6 or t[-1] - t[0] < window_s * 0.9:
        return False, []
    win = t >= t[-1] - window_s
    pv = np.asarray(data.pv)[win]
    if len(pv) < 6:
        return False, []

    def noise(w):
        return float(np.std(np.diff(w))) / math.sqrt(2)

    def drift(w):
        h = len(w) // 2
        return float(abs(w[h:].mean() - w[:h].mean()))

    def limit(user, w, key):
        return user if user is not None else max(3 * noise(w), AUTO_FLOOR[key])

    items = []
    if at_setpoint and crit.pv_deadband_pct is not None:
        sp = np.asarray(data.sp)[win]
        worst = float(np.max(np.abs(pv - sp)))
        items.append(("db", worst, crit.pv_deadband_pct))
        return worst <= crit.pv_deadband_pct, items
    if at_setpoint:
        sp = np.asarray(data.sp)[win]
        items.append(("sp", abs(float(np.mean(pv - sp))), limit(crit.sp_band_pct, pv, "sp")))
    items.append(("pv", drift(pv), limit(crit.pv_drift_pct, pv, "pv")))
    if check_cv:
        cv = np.asarray(data.cv)[win]
        items.append(("cv", drift(cv), limit(crit.cv_drift_pct, cv, "cv")))
    return all(v < lim for _, v, lim in items), items


def _is_steady(
    data: TestData, window_s: float, check_cv: bool = True, at_setpoint: bool = False,
    crit: StabilityCriteria | None = None,
) -> bool:
    return _stability(data, window_s, crit, check_cv, at_setpoint)[0]


def describe_stability(items, pv_span: float, pv_unit: str = "") -> str:
    """Human-readable version of :func:`_stability`'s checks, PV in eng. units."""
    names = {"sp": "PV off setpoint", "pv": "PV drift", "cv": "output drift",
             "db": "PV furthest from setpoint"}
    parts = []
    for key, v, lim in items:
        if key == "cv":
            val, lim_s = f"{v:.2f} %", f"{lim:.2f} %"
        else:
            val = f"{v * pv_span / 100:.3g}{pv_unit}"
            lim_s = f"{lim * pv_span / 100:.3g}{pv_unit}"
        if key == "db":
            mark = "✔" if v <= lim else "✖"
            parts.append(f"{mark} {names[key]} {val} (deadband ±{lim_s})")
            continue
        mark = "✔" if v < lim else "✖"
        parts.append(f"{mark} {names[key]} {val} (limit {lim_s})")
    return ",  ".join(parts)


def _wait_until_stable(r: "_Runner", crit: StabilityCriteria, window_s: float,
                       poll_s: float) -> bool:
    """Sample in the loop's current mode until it meets ``crit``. Returns True
    if steady; False if the wait ran out and ``crit.start_anyway``; raises
    TestAborted if it ran out otherwise. ``r.t0`` is set here."""
    io = r.io
    max_wait = crit.max_wait_s if crit.max_wait_s is not None else 0.1 * r.limits.max_duration_s
    r.on_status("Watching the loop to check it's steady…")
    r.t0 = io.now()
    t_next = io.now()
    last_report = -1e9
    while True:
        t, st = r.sample(require_manual=False)
        if t >= window_s:
            ok, items = _stability(r.data, window_s, crit, at_setpoint=not st.in_manual)
            if ok:
                r.on_status("Loop is steady – starting the test.")
                return True
            if t >= window_s + max_wait:
                if crit.start_anyway:
                    r.on_status("Loop didn't settle in time – starting anyway.")
                    return False
                raise TestAborted(
                    f"The loop didn't become steady within {max_wait / 60:.3g} min. "
                    + describe_stability(items, r.loop.config.pv_span)
                    + ". Wait for the process to settle, or relax the start conditions.")
            if t - last_report >= 2.0:  # don't flood the status line
                left = window_s + max_wait - t
                r.on_status(f"Waiting for the loop to settle ({left:.0f} s left): "
                            + describe_stability(items, r.loop.config.pv_span))
                last_report = t
        t_next = r.next_tick(t_next, poll_s)


def _time_average(data: TestData, t0: float, t1: float) -> float:
    """Time-weighted average CV over [t0, t1) (CV is piecewise constant)."""
    t = np.asarray(data.t)
    cv = np.asarray(data.cv)
    m = (t >= t0) & (t < t1)
    tt, cc = t[m], cv[m]
    if len(tt) < 2:
        return float(np.mean(cc)) if len(cc) else 0.0
    dt = np.diff(np.append(tt, t1))
    return float(np.sum(cc * dt) / np.sum(dt))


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
