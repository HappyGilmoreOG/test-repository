"""Process identification, tuning rules and closed-loop simulation.

Conventions used throughout this module
---------------------------------------
* PV and CV are expressed in **percent of span** (0-100 %). Logix PID and PIDE
  instructions both compute on a percent basis, so gains derived here can be
  written straight to the controller.
* The controller is described in ISA / "dependent" (standard) form::

      CV = Kc * ( E + 1/Ti * integral(E dt) + Td * dE/dt )

  with ``Kc`` unitless (%CV / %PV), ``Ti`` and ``Td`` in **seconds**.
  ``Ti = inf`` means no integral action, ``Td = 0`` means no derivative.
* Process models are first-order-plus-dead-time (FOPDT)::

      G(s) = K * exp(-theta*s) / (tau*s + 1)

  with ``K`` in %PV / %CV (sign = process direction), ``tau`` and ``theta``
  in seconds.

Conversion to the native gain formats of the Logix instructions lives in
:func:`to_logix` / :func:`from_logix`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

# --------------------------------------------------------------------------
# Data classes
# --------------------------------------------------------------------------


@dataclass
class FOPDT:
    """First order plus dead time model (percent units, seconds)."""

    K: float
    tau: float
    theta: float
    fit_quality: float | None = None  # R^2 of the fit, if applicable
    source: str = ""

    def describe(self) -> str:
        q = f", fit R² = {self.fit_quality:.3f}" if self.fit_quality is not None else ""
        return (
            f"Gain K = {self.K:.3f} %PV/%CV, lag τ = {self.tau:.1f} s, "
            f"dead time θ = {self.theta:.1f} s{q}"
        )

    @property
    def controllability(self) -> float:
        """theta / tau ratio. > 1 means dead-time dominant (hard to control)."""
        return self.theta / self.tau if self.tau > 0 else math.inf


@dataclass
class PIDGains:
    """Controller gains in ISA / dependent form (Kc unitless, Ti/Td seconds)."""

    Kc: float
    Ti: float = math.inf
    Td: float = 0.0

    @property
    def kind(self) -> str:
        if math.isinf(self.Ti) and self.Td == 0:
            return "P"
        if self.Td == 0:
            return "PI"
        return "PID"


@dataclass
class TuningProposal:
    method: str
    gains: PIDGains
    description: str
    recommended: bool = False
    uses_lambda: bool = False


@dataclass
class RelayResult:
    Ku: float
    Pu: float
    amplitude: float  # PV half peak-to-peak, %
    relay_amplitude: float  # d, %CV
    hysteresis: float  # %PV
    cycles_used: int
    dead_time_estimate: float | None
    model: FOPDT | None
    warnings: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------
# Relay (Åström-Hägglund) analysis
# --------------------------------------------------------------------------


def analyze_relay(
    t: np.ndarray,
    pv: np.ndarray,
    cv: np.ndarray,
    sp: float,
    relay_amplitude: float,
    hysteresis: float,
    skip_cycles: int = 1,
    baseline: tuple[float, float] | None = None,
    cycle_start: float | None = None,
) -> RelayResult:
    """Analyse a relay-feedback experiment.

    ``pv`` and ``sp`` in %PV, ``cv`` in %CV, ``t`` in seconds.
    ``relay_amplitude`` is the mean of the up/down relay amplitudes.
    ``baseline`` = (pv0, cv0), the steady state before the test. When given,
    the FOPDT model is refined with an output-error fit of the whole record,
    which (with an asymmetric relay) identifies gain and lag independently.
    ``cycle_start``: only relay switches after this time are used for the
    oscillation analysis (e.g. after the relay levels were changed); the model
    fit always uses the whole record.
    Returns ultimate gain/period and, when possible, an FOPDT estimate.
    """
    t = np.asarray(t, float)
    pv = np.asarray(pv, float)
    cv = np.asarray(cv, float)
    warnings: list[str] = []

    # Relay switching instants (both directions)
    dcv = np.diff(cv)
    switch_idx = np.nonzero(np.abs(dcv) > relay_amplitude * 0.5)[0] + 1
    if cycle_start is not None:
        switch_idx = switch_idx[t[switch_idx] > cycle_start + 1e-9]
    if len(switch_idx) < 4:
        raise ValueError("Not enough relay switches recorded to analyse the test.")
    switch_t = t[switch_idx]
    up = dcv[switch_idx - 1] > 0  # True = CV switched up

    # Discard the first `skip_cycles` cycles (each cycle = 2 switches)
    start = min(2 * skip_cycles, len(switch_idx) - 3)
    switch_idx = switch_idx[start:]
    switch_t = switch_t[start:]
    up = up[start:]

    # Period from same-direction switches
    periods = []
    for direction in (True, False):
        ts = switch_t[up == direction]
        if len(ts) >= 2:
            periods.extend(np.diff(ts))
    if not periods:
        raise ValueError("Could not determine oscillation period.")
    Pu = float(np.median(periods))
    if len(periods) > 2 and np.std(periods) / Pu > 0.15:
        warnings.append("Oscillation period varied more than 15 % between cycles.")

    # PV extremes and dead-time between each switch and the following extremum
    peaks, troughs, delays = [], [], []
    for i in range(len(switch_idx) - 1):
        a, b = switch_idx[i], switch_idx[i + 1]
        seg = pv[a:b + 1]
        if len(seg) < 2:
            continue
        # CV switched up -> PV was falling and will reach a trough
        if up[i]:
            k = int(np.argmin(seg))
            troughs.append(seg[k])
        else:
            k = int(np.argmax(seg))
            peaks.append(seg[k])
        delays.append(t[a + k] - t[a])

    if not peaks or not troughs:
        raise ValueError("Could not find PV peaks and troughs.")
    peak, trough = float(np.median(peaks)), float(np.median(troughs))
    amp = (peak - trough) / 2.0
    if amp <= 0:
        raise ValueError("PV did not oscillate.")

    mid = (peak + trough) / 2.0
    if baseline is None and abs(mid - sp) > 0.5 * amp:
        warnings.append(
            "Oscillation was not centred on the setpoint (loop may not have been at "
            "steady state, or the output bias was off). Results are less accurate."
        )

    eff = math.sqrt(max(amp ** 2 - hysteresis ** 2, (0.1 * amp) ** 2))
    Ku = 4.0 * relay_amplitude / (math.pi * eff)

    theta = float(np.median(delays)) if delays else None
    model = None
    if theta is not None and theta > 0:
        model = fopdt_from_relay_exact(amp, Pu, theta, relay_amplitude, hysteresis)
        if model is None:
            model = fopdt_from_ultimate(Ku, Pu, theta, hysteresis / amp if amp > 0 else 0.0)
        if baseline is not None:
            refined = fit_fopdt_output_error(
                t, pv, cv, baseline[0], baseline[1], model, theta, fit_bias=True
            )
            q = refined.fit_quality if refined is not None else None
            plausible = (
                refined is not None
                and q is not None
                and refined.K > 0  # PV mirrored for direct-acting loops, so K must be > 0
                and refined.tau < 20 * Pu
                and refined.theta < Pu
            )
            if plausible and q > 0.5:
                refined.source = "relay test"
                model = refined
                if q < 0.85:
                    warnings.append(
                        f"The model only fits the test data moderately (R² = {q:.2f}), so "
                        "treat the proposed gains as a starting point. Repeat the test with "
                        "the loop steady for a better result."
                    )
        if model is None:
            warnings.append(
                "Process does not look first-order-plus-dead-time; only ultimate "
                "gain/period based rules are offered."
            )

    return RelayResult(
        Ku=Ku,
        Pu=Pu,
        amplitude=amp,
        relay_amplitude=relay_amplitude,
        hysteresis=hysteresis,
        cycles_used=len(periods),
        dead_time_estimate=theta,
        model=model,
        warnings=warnings,
    )


def simulate_fopdt(
    t: np.ndarray, u: np.ndarray, K: float, tau: float, theta: float, u0: float
) -> np.ndarray:
    """Open-loop FOPDT response (deviation from steady state) to an arbitrary
    sampled input ``u`` (zero-order hold), starting at steady state at ``u0``."""
    from scipy.signal import lfilter

    t = np.asarray(t, float)
    steps = np.diff(t)
    steps = steps[steps > 0]
    dt = float(np.median(steps)) if len(steps) else 1.0
    grid = np.arange(t[0], t[-1] + dt / 2, dt)
    # input on the uniform grid (zero-order hold), then a fractional delay of
    # theta so the fit is smooth in theta
    idx = np.searchsorted(t, grid, side="right") - 1
    ug = np.asarray(u, float)[np.clip(idx, 0, None)] - u0
    n, f = divmod(max(theta, 0.0) / dt, 1.0)
    n = int(n)
    pad = np.concatenate([np.zeros(n + 1), ug])
    m = len(ug)
    ud = (1 - f) * pad[1:m + 1] + f * pad[0:m]
    a = math.exp(-dt / max(tau, 1e-9))
    y = lfilter([0.0, (1 - a) * K], [1.0, -a], ud)
    return np.interp(t, grid, y)


def fit_fopdt_output_error(
    t: np.ndarray,
    pv: np.ndarray,
    cv: np.ndarray,
    pv0: float,
    cv0: float,
    guess: FOPDT | None = None,
    theta_guess: float | None = None,
    fit_bias: bool = False,
) -> FOPDT | None:
    """Fit K, tau, theta by simulating the model with the recorded CV and
    minimising the error to the recorded PV (output-error identification).

    With ``fit_bias`` the steady-state output ``cv0`` is also estimated
    (within ±25 % of the CV excursion). Use it for relay data, where the
    averaged pre-test output is only an estimate of the true steady state and
    small errors in it would otherwise bias the gain.
    """
    from scipy.optimize import least_squares

    t = np.asarray(t, float)
    pv = np.asarray(pv, float)
    cv = np.asarray(cv, float)
    if len(t) < 20:
        return None
    y = pv - pv0
    span = t[-1] - t[0]
    # Coarse global search: for each (tau, theta) the best K is linear least squares.
    taus = np.geomspace(max(span / 500, 1e-2), 5 * span, 24)
    thetas = np.linspace(0.0, span / 4, 30)
    if theta_guess is not None:
        thetas = np.append(thetas, theta_guess)
    if guess is not None:
        taus = np.append(taus, guess.tau)
        thetas = np.append(thetas, guess.theta)
    excursion = max(float(np.max(np.abs(cv - cv0))), 1e-6)
    yr = max(float(np.ptp(y)), 1e-6)
    ones = np.full_like(cv, cv0 + 1.0)
    grid = []
    for th in thetas:
        for ta in taus:
            g = simulate_fopdt(t, cv, 1.0, ta, th, cv0)
            if float(g @ g) < 1e-12:
                continue
            if fit_bias:
                # y = K*g - (K*b)*s + x0*e is linear in (K, K*b, x0): solve exactly
                s_ = simulate_fopdt(t, ones, 1.0, ta, th, cv0)
                e_ = np.exp(-(t - t[0]) / ta)
                A = np.column_stack([g, s_, e_])
                c, *_ = np.linalg.lstsq(A, y, rcond=None)
                K = float(c[0])
                b = float(-c[1] / K) if abs(K) > 1e-9 else 0.0
                b = min(max(b, -0.25 * excursion), 0.25 * excursion)
                x0 = min(max(float(c[2]), -yr), yr)
                err = float(np.sum((A @ c - y) ** 2))
                grid.append((err, [K, ta, th, b, x0]))
            else:
                K = float(g @ y) / float(g @ g)
                err = float(np.sum((K * g - y) ** 2))
                grid.append((err, [K, ta, th]))
    grid.sort(key=lambda r: r[0])
    starts = [x for _, x in grid[:4]]
    lo = [-np.inf, 1e-3, 0.0]
    hi = [np.inf, 20 * span, span / 2]
    if fit_bias:
        # extra parameters: steady-state output offset, and an initial PV
        # deviation that decays with the process lag (loop not fully settled)
        lo += [-0.25 * excursion, -yr]
        hi += [0.25 * excursion, yr]
        # keep start points strictly inside the bounds
        starts = [x[:3] + [min(max(x[3], lo[3] * 0.999), hi[3] * 0.999),
                           min(max(x[4], lo[4] * 0.999), hi[4] * 0.999)] for x in starts]

    def resid(p):
        if not fit_bias:
            return simulate_fopdt(t, cv, p[0], p[1], p[2], cv0) - y
        decay = p[4] * np.exp(-(t - t[0]) / max(p[1], 1e-9))
        return simulate_fopdt(t, cv, p[0], p[1], p[2], cv0 + p[3]) + decay - y

    best = None
    for x0 in starts:
        try:
            sol = least_squares(resid, x0, bounds=(lo, hi))
        except ValueError:
            continue
        if best is None or sol.cost < best.cost:
            best = sol
    if best is None:
        return None
    ss_tot = float(np.sum((y - y.mean()) ** 2)) or 1e-12
    r2 = 1.0 - 2 * best.cost / ss_tot
    K, tau, theta = (float(v) for v in best.x[:3])
    return FOPDT(K=K, tau=tau, theta=theta, fit_quality=r2)


def fopdt_from_relay_exact(
    amp: float, period: float, theta: float, d: float, eps: float
) -> FOPDT | None:
    """Exact FOPDT identification from a symmetric relay oscillation.

    For an FOPDT process under relay feedback (amplitude ``d``, hysteresis
    ``eps``) the limit cycle can be solved analytically::

        a      = K d - (K d - eps) exp(-theta/tau)
        P/2    = theta + tau ln((a + K d) / (K d - eps))

    Given the measured amplitude ``a``, period ``P`` and dead time, solve for
    ``K`` and ``tau``. Unlike the describing-function approximation this is
    exact for FOPDT processes, including lag-dominant ones.
    """
    from scipy.optimize import least_squares

    half = period / 2 - theta
    if half <= 0 or amp <= 0 or d <= 0:
        return None

    def resid(p):
        K, tau = math.exp(p[0]), math.exp(p[1])
        Kd = K * d
        if Kd <= eps:
            return [1e3, 1e3]
        r1 = (Kd - (Kd - eps) * math.exp(-theta / tau) - amp) / amp
        r2 = (tau * math.log((amp + Kd) / (Kd - eps)) - half) / period
        return [r1, r2]

    best = None
    for tau0 in (half, 3 * half, 10 * half, 30 * half):
        K0 = max(amp / (d * (1 - math.exp(-theta / tau0))), 1.01 * eps / d + 1e-9)
        sol = least_squares(resid, [math.log(K0), math.log(tau0)])
        if best is None or sol.cost < best.cost:
            best = sol
    if best is None or best.cost > 1e-6:
        return None
    K, tau = math.exp(best.x[0]), math.exp(best.x[1])
    return FOPDT(K=K, tau=tau, theta=theta, source="relay test")


def ultimate_from_model(model: FOPDT) -> tuple[float, float]:
    """Ultimate gain and period of an FOPDT model (phase crossover)."""
    K, tau, theta = abs(model.K), model.tau, max(model.theta, 1e-9)
    lo, hi = 1e-9, math.pi / theta
    for _ in range(100):
        w = (lo + hi) / 2
        if w * theta + math.atan(w * tau) < math.pi:
            lo = w
        else:
            hi = w
    return math.sqrt(1 + (w * tau) ** 2) / K, 2 * math.pi / w


def fopdt_from_ultimate(Ku: float, Pu: float, theta: float, hyst_ratio: float = 0.0) -> FOPDT | None:
    """Back-calculate an FOPDT model from ultimate gain, period and dead time.

    At the oscillation frequency the process phase is -pi (+ the extra phase
    lead the hysteresis introduces). For an FOPDT process:
        phase = -w*theta - atan(w*tau),  |G| = K / sqrt(1 + (w*tau)^2) = 1/Ku
    """
    w = 2 * math.pi / Pu
    phi = math.pi - math.asin(min(max(hyst_ratio, 0.0), 0.99)) - w * theta
    if not (0.02 < phi < math.pi / 2 - 0.02):
        return None
    tau = math.tan(phi) / w
    K = math.sqrt(1 + (w * tau) ** 2) / Ku
    return FOPDT(K=K, tau=tau, theta=theta, source="relay test")


# --------------------------------------------------------------------------
# Step (bump) test analysis
# --------------------------------------------------------------------------


def fopdt_step(t: np.ndarray, K: float, tau: float, theta: float, du: float) -> np.ndarray:
    t = np.asarray(t, float)
    y = np.zeros_like(t)
    m = t > theta
    y[m] = K * du * (1 - np.exp(-(t[m] - theta) / max(tau, 1e-9)))
    return y


def analyze_step(t: np.ndarray, pv: np.ndarray, cv: np.ndarray, step_time: float) -> FOPDT:
    """Fit an FOPDT model to an open-loop step response.

    ``step_time`` is the instant the CV was stepped. Uses a two-point estimate
    as a starting point followed by least-squares refinement.
    """
    from scipy.optimize import least_squares

    t = np.asarray(t, float)
    pv = np.asarray(pv, float)
    cv = np.asarray(cv, float)

    pre = t < step_time
    post = t >= step_time
    if pre.sum() < 2 or post.sum() < 10:
        raise ValueError("Not enough data before/after the step.")

    pv0 = float(np.mean(pv[pre]))
    cv0 = float(np.mean(cv[pre]))
    cv1 = float(np.median(cv[post]))
    du = cv1 - cv0
    if abs(du) < 1e-6:
        raise ValueError("The output was not stepped.")

    tt = t[post] - step_time
    yy = pv[post] - pv0
    n_tail = max(3, len(yy) // 10)
    dy_final = float(np.mean(yy[-n_tail:]))
    if abs(dy_final) < 1e-9:
        raise ValueError("The PV did not respond to the step.")

    # Two-point (Smith) method for initial guess
    def time_at(frac: float) -> float:
        idx = np.nonzero((yy / dy_final) >= frac)[0]
        return float(tt[idx[0]]) if len(idx) else float(tt[-1]) * frac

    t28, t63 = time_at(0.283), time_at(0.632)
    tau0 = max(1.5 * (t63 - t28), 1e-3)
    theta0 = max(t63 - tau0, 0.0)
    K0 = dy_final / du

    def resid(p):
        K, tau, theta = p
        return fopdt_step(tt, K, tau, theta, du) - yy

    span_t = max(tt[-1], 1e-3)
    lo = [-np.inf, 1e-3, 0.0]
    hi = [np.inf, 50 * span_t, span_t]
    x0 = [K0, min(max(tau0, lo[1] * 2), hi[1] / 2), min(theta0, span_t * 0.9)]
    sol = least_squares(resid, x0, bounds=(lo, hi))
    K, tau, theta = (float(v) for v in sol.x)

    ss_res = float(np.sum(sol.fun ** 2))
    ss_tot = float(np.sum((yy - yy.mean()) ** 2)) or 1e-12
    r2 = 1.0 - ss_res / ss_tot
    return FOPDT(K=K, tau=tau, theta=theta, fit_quality=r2, source="step test")


# --------------------------------------------------------------------------
# Tuning rules
# --------------------------------------------------------------------------


def default_lambda(model: FOPDT) -> float:
    """A robust default closed-loop time constant.

    3*theta (a common robust SIMC/Lambda choice), but no slower than the
    open-loop lag, no faster than the dead time, and at least tau/4 so loops
    with almost no measured dead time are not tuned too hard.
    """
    tau, theta = model.tau, max(model.theta, 0.0)
    return max(theta, min(tau, 3 * theta), 0.25 * tau, 1e-3)


def lambda_from_speed(model: FOPDT, speed: float) -> float:
    """Map a 0 (conservative) .. 1 (aggressive) slider to a closed-loop time constant.

    0.5 gives :func:`default_lambda`. Aggressive end goes down to ``theta``
    (the practical limit), conservative end to 3x the default.
    """
    speed = min(max(speed, 0.0), 1.0)
    default = default_lambda(model)
    slow = 3.0 * default
    fast = max(model.theta, 0.2 * model.tau, 1e-3)
    if speed <= 0.5:
        a = speed / 0.5
        return slow * (default / slow) ** a
    a = (speed - 0.5) / 0.5
    return default * (fast / default) ** a


def rules_from_model(model: FOPDT, lam: float | None = None) -> list[TuningProposal]:
    """Model-based tuning rules. ``lam`` = desired closed-loop time constant (s)."""
    K = abs(model.K)
    tau, theta = model.tau, max(model.theta, 1e-6)
    if K <= 0 or tau <= 0:
        return []
    lam = default_lambda(model) if lam is None else lam
    out: list[TuningProposal] = []

    # Lambda tuning (PI) - the process-industry standard
    out.append(
        TuningProposal(
            "Lambda (PI)",
            PIDGains(Kc=tau / (K * (lam + theta)), Ti=tau),
            "Smooth, non-oscillatory response with closed-loop time constant λ. "
            "Industry standard for process loops.",
            recommended=True,
            uses_lambda=True,
        )
    )
    # SIMC (Skogestad)
    out.append(
        TuningProposal(
            "SIMC (PI)",
            PIDGains(Kc=tau / (K * (lam + theta)), Ti=min(tau, 4 * (lam + theta))),
            "Like Lambda, but shorter integral time on slow/lag-dominant processes "
            "for better disturbance rejection.",
            uses_lambda=True,
        )
    )
    # IMC PID
    out.append(
        TuningProposal(
            "IMC (PID)",
            PIDGains(
                Kc=(2 * tau + theta) / (K * (2 * lam + theta)),
                Ti=tau + theta / 2,
                Td=tau * theta / (2 * tau + theta),
            ),
            "Internal-model-control PID. Faster than PI on processes with "
            "significant dead time; derivative may amplify noise.",
            uses_lambda=True,
        )
    )
    # AMIGO PI (Åström & Hägglund) - no tuning knob, robust
    kc = (0.15 + (0.35 - theta * tau / (theta + tau) ** 2) * tau / theta) / K
    ti = 0.35 * theta + 13 * theta * tau ** 2 / (tau ** 2 + 12 * theta * tau + 7 * theta ** 2)
    out.append(
        TuningProposal(
            "AMIGO (PI)",
            PIDGains(Kc=kc, Ti=ti),
            "Robust rule from Åström & Hägglund. Good disturbance rejection, "
            "moderate overshoot. Not affected by the speed slider.",
        )
    )
    return out


def rules_from_ultimate(Ku: float, Pu: float) -> list[TuningProposal]:
    """Classic rules based on ultimate gain and period (relay test)."""
    return [
        TuningProposal(
            "Tyreus-Luyben (PI)",
            PIDGains(Kc=Ku / 3.2, Ti=2.2 * Pu),
            "Conservative ultimate-gain rule, well suited to process loops.",
        ),
        TuningProposal(
            "Tyreus-Luyben (PID)",
            PIDGains(Kc=Ku / 2.2, Ti=2.2 * Pu, Td=Pu / 6.3),
            "Conservative ultimate-gain PID.",
        ),
        TuningProposal(
            "Ziegler-Nichols (PI)",
            PIDGains(Kc=0.45 * Ku, Ti=Pu / 1.2),
            "Classic quarter-amplitude-decay tuning. Aggressive and oscillatory - "
            "rarely appropriate for process loops.",
        ),
        TuningProposal(
            "ZN no-overshoot (PID)",
            PIDGains(Kc=0.2 * Ku, Ti=Pu / 2, Td=Pu / 3),
            "Ziegler-Nichols variant designed for little or no overshoot.",
        ),
    ]


def all_rules(
    model: FOPDT | None, relay: RelayResult | None, lam: float | None = None
) -> list[TuningProposal]:
    out: list[TuningProposal] = []
    if model is not None:
        out += rules_from_model(model, lam)
    if relay is not None:
        # Prefer exact ultimate values from the identified model: the
        # describing-function estimate can be 20-50 % off on lag-dominant loops.
        Ku, Pu = ultimate_from_model(model) if model is not None else (relay.Ku, relay.Pu)
        r = rules_from_ultimate(Ku, Pu)
        if model is None:
            r[0].recommended = True
        out += r
    return out


# --------------------------------------------------------------------------
# Logix gain conversion
# --------------------------------------------------------------------------

INSTR_PIDE = "PIDE"
INSTR_PID = "PID"


def to_logix(gains: PIDGains, instruction: str, dependent: bool) -> dict[str, float]:
    """Convert ISA gains (s) to native Logix values.

    PIDE (Function Block):
        independent: PGain = Kc,  IGain = Kc/Ti [1/min],  DGain = Kc*Td [min]
        dependent:   PGain = Kc,  IGain = Ti [min],       DGain = Td [min]
    PID (ladder):
        independent: KP = Kc,     KI = Kc/Ti [1/s],       KD = Kc*Td [s]
        dependent:   KP = Kc,     KI = Ti [min/repeat],   KD = Td [min]
    An IGain/KI of 0 disables integral action in every form.
    """
    Kc, Ti, Td = gains.Kc, gains.Ti, gains.Td
    no_i = math.isinf(Ti) or Ti <= 0
    if instruction == INSTR_PIDE:
        if dependent:
            return {"PGain": Kc, "IGain": 0.0 if no_i else Ti / 60, "DGain": Td / 60}
        return {"PGain": Kc, "IGain": 0.0 if no_i else Kc / (Ti / 60), "DGain": Kc * Td / 60}
    if instruction == INSTR_PID:
        if dependent:
            return {"KP": Kc, "KI": 0.0 if no_i else Ti / 60, "KD": Td / 60}
        return {"KP": Kc, "KI": 0.0 if no_i else Kc / Ti, "KD": Kc * Td}
    raise ValueError(f"Unknown instruction {instruction!r}")


def from_logix(values: dict[str, float], instruction: str, dependent: bool) -> PIDGains:
    """Inverse of :func:`to_logix`."""
    if instruction == INSTR_PIDE:
        p, i, d = values["PGain"], values["IGain"], values["DGain"]
        if dependent:
            return PIDGains(Kc=p, Ti=math.inf if i <= 0 else i * 60, Td=d * 60)
        Ti = math.inf if i <= 0 or p == 0 else 60 * p / i
        Td = 0.0 if p == 0 else 60 * d / p
        return PIDGains(Kc=p, Ti=Ti, Td=Td)
    if instruction == INSTR_PID:
        p, i, d = values["KP"], values["KI"], values["KD"]
        if dependent:
            return PIDGains(Kc=p, Ti=math.inf if i <= 0 else i * 60, Td=d * 60)
        Ti = math.inf if i <= 0 or p == 0 else p / i
        Td = 0.0 if p == 0 else d / p
        return PIDGains(Kc=p, Ti=Ti, Td=Td)
    raise ValueError(f"Unknown instruction {instruction!r}")


# --------------------------------------------------------------------------
# Generic gain formats (for gains stored in ordinary tags)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class GainFormat:
    """How three numbers (P, I, D) stored somewhere represent PID gains.

    ``dependent``: P = Kc, I and D are times (or repeats). Otherwise
    ("independent"): P = Kc, I = Kc/Ti, D = Kc*Td.
    ``time_unit_s``: seconds per time unit used by I and D (60 = minutes).
    ``reset``: dependent form only - I is given as repeats per time unit
    (1/Ti) instead of a time.
    """

    key: str
    label: str
    units: tuple[str, str, str]
    dependent: bool
    time_unit_s: float
    reset: bool = False


GAIN_FORMATS: dict[str, GainFormat] = {
    f.key: f
    for f in (
        GainFormat("DEP_MIN", "Kc, Ti [min], Td [min] – dependent / ISA",
                   ("", "min", "min"), True, 60.0),
        GainFormat("DEP_SEC", "Kc, Ti [s], Td [s] – dependent / ISA",
                   ("", "s", "s"), True, 1.0),
        GainFormat("DEP_RPM", "Kc, reset [repeats/min], Td [min]",
                   ("", "repeats/min", "min"), True, 60.0, reset=True),
        GainFormat("IND_MIN", "Kp, Ki [1/min], Kd [min] – independent (like PIDE)",
                   ("", "1/min", "min"), False, 60.0),
        GainFormat("IND_SEC", "Kp, Ki [1/s], Kd [s] – independent (like ladder PID)",
                   ("", "1/s", "s"), False, 1.0),
    )
}


def logix_format(instruction: str, dependent: bool) -> GainFormat:
    """The gain format a native PIDE / PID instruction uses (see :func:`to_logix`)."""
    if instruction == INSTR_PIDE:
        return GAIN_FORMATS["DEP_MIN" if dependent else "IND_MIN"]
    if instruction == INSTR_PID:
        return GAIN_FORMATS["DEP_MIN" if dependent else "IND_SEC"]
    raise ValueError(f"Unknown instruction {instruction!r}")


def gains_to_values(gains: PIDGains, fmt: GainFormat) -> tuple[float, float, float]:
    """ISA gains (Kc, Ti s, Td s) -> the three stored numbers (P, I, D).
    An I value of 0 means "no integral action" in every format."""
    Kc, Ti, Td = gains.Kc, gains.Ti, gains.Td
    no_i = math.isinf(Ti) or Ti <= 0
    ti_u, td_u = Ti / fmt.time_unit_s, Td / fmt.time_unit_s
    if fmt.dependent:
        i = 0.0 if no_i else (1.0 / ti_u if fmt.reset else ti_u)
        return Kc, i, td_u
    return Kc, 0.0 if no_i else Kc / ti_u, Kc * td_u


def gains_from_values(p: float, i: float, d: float, fmt: GainFormat) -> PIDGains:
    """Inverse of :func:`gains_to_values`."""
    u = fmt.time_unit_s
    if fmt.dependent:
        if i <= 0:
            Ti = math.inf
        else:
            Ti = (1.0 / i if fmt.reset else i) * u
        return PIDGains(Kc=p, Ti=Ti, Td=d * u)
    Ti = math.inf if i <= 0 or p == 0 else p / i * u
    Td = 0.0 if p == 0 else d / p * u
    return PIDGains(Kc=p, Ti=Ti, Td=Td)


# --------------------------------------------------------------------------
# Closed-loop simulation (for previewing proposed gains)
# --------------------------------------------------------------------------


@dataclass
class Margins:
    """Classical stability margins of a PID tuning on an FOPDT model.

    ``delay_margin_s``: how much *extra* dead time the loop tolerates before
    it starts to oscillate (phase margin / crossover frequency). The most
    useful number for loops whose dead time varies (e.g. with flow).
    """

    gain_margin: float  # how many times the gain can grow before oscillation
    phase_margin_deg: float
    delay_margin_s: float
    crossover_rad_s: float

    def max_dead_time(self, model: "FOPDT") -> float:
        return model.theta + self.delay_margin_s


def stability_margins(model: FOPDT, gains: PIDGains, d_filter: float = 0.1) -> Margins:
    """Frequency-response margins of controller x process.

    Controller: ideal PID, Kc (1 + 1/(Ti s) + Td s / (d_filter Td s + 1)).
    Process: |K| e^(-theta s) / (tau s + 1). (Sign is handled by the
    controller's action, so the process gain is taken as positive.)
    """
    K = abs(model.K)
    tau, theta = max(model.tau, 1e-6), max(model.theta, 0.0)
    base = 1.0 / (tau + theta + 1e-9)
    w = base * np.logspace(-4, 4, 40000)
    s = 1j * w
    c = 1.0 + (0.0 if math.isinf(gains.Ti) or gains.Ti <= 0 else 1.0 / (gains.Ti * s))
    if gains.Td > 0:
        c = c + gains.Td * s / (d_filter * gains.Td * s + 1.0)
    L = gains.Kc * c * K * np.exp(-theta * s) / (tau * s + 1.0)
    mag = np.abs(L)
    ph = np.unwrap(np.angle(L))
    # gain crossover: first drop of |L| through 1
    down = np.where((mag[:-1] >= 1.0) & (mag[1:] < 1.0))[0]
    if len(down) == 0:
        pm, wc, dm = math.inf, 0.0, math.inf
    else:
        i = down[0]
        f = (mag[i] - 1.0) / (mag[i] - mag[i + 1])
        wc = float(w[i] + f * (w[i + 1] - w[i]))
        phc = float(ph[i] + f * (ph[i + 1] - ph[i]))
        pm = math.degrees(phc) + 180.0
        pm = (pm + 180.0) % 360.0 - 180.0
        dm = max(math.radians(pm), 0.0) / wc
    # phase crossover: first time the phase passes -180 deg
    cross = np.where((ph[:-1] > -math.pi) & (ph[1:] <= -math.pi))[0]
    if len(cross) == 0:
        gm = math.inf
    else:
        i = cross[0]
        f = (ph[i] + math.pi) / (ph[i] - ph[i + 1])
        gm = 1.0 / float(mag[i] + f * (mag[i + 1] - mag[i]))
    return Margins(gm, pm, dm, wc)


def dead_time_advice(model: FOPDT) -> str | None:
    """Plain-language advice for loops with significant dead time."""
    r = model.controllability
    if r < 0.5:
        return None
    text = (
        f"Dead time is {r:.1f}× the lag. The loop can't respond faster than the dead time "
        f"(≈{model.theta:.3g} s), so keep the response speed at or left of the middle, "
        "prefer a PI tuning (Lambda), and keep derivative off – it amplifies noise and "
        "helps little here. Check the robustness figure below: if the dead time can grow "
        "(lower flow, longer transport), choose a tuning that tolerates the longest "
        "dead time you expect."
    )
    if r >= 1.0:
        text += (
            " For long dead times, Logix's IMC (Internal Model Control) function block, or "
            "a Smith predictor built with the DEDT instruction, can control tighter than "
            "any PID setting."
        )
    return text


@dataclass
class SimResult:
    t: np.ndarray
    sp: np.ndarray
    pv: np.ndarray
    cv: np.ndarray
    overshoot_pct: float
    settling_time: float
    iae: float


def simulate_closed_loop(
    model: FOPDT,
    gains: PIDGains,
    sp_step: float = 5.0,
    disturbance: float = 5.0,
    cv0: float = 50.0,
    duration: float | None = None,
) -> SimResult:
    """Velocity-form PID (as Logix uses) controlling the FOPDT model.

    Scenario: setpoint step of ``sp_step`` % at t=0, load disturbance of
    ``disturbance`` % (process-input units) at half time.
    """
    tau, theta, K = max(model.tau, 1e-6), max(model.theta, 0.0), model.K
    if duration is None:
        duration = 12 * (tau + theta)
    dt = max(min(tau, theta if theta > 0 else tau) / 25, duration / 6000)
    n = int(duration / dt) + 1
    t = np.arange(n) * dt
    delay = int(round(theta / dt))

    sign = 1.0 if K >= 0 else -1.0  # reverse/direct action chosen to match process
    Kc, Ti, Td = gains.Kc, gains.Ti, gains.Td
    has_i = not (math.isinf(Ti) or Ti <= 0)
    tf = max(Td / 8, dt)  # derivative filter time constant

    sp = np.full(n, sp_step)
    dist = np.where(t >= duration / 2, disturbance, 0.0)
    pv = np.zeros(n)
    cv = np.zeros(n)
    u_hist = np.zeros(n + delay + 1)
    a = math.exp(-dt / tau)
    y = 0.0
    integ = 0.0
    pv_f = 0.0
    pv_f_prev = 0.0
    for k in range(n):
        pv[k] = y
        e = sign * (sp[k] - y)
        pv_f += dt / (tf + dt) * (y - pv_f)
        d_term = -sign * Kc * Td * (pv_f - pv_f_prev) / dt if Td > 0 else 0.0
        pv_f_prev = pv_f
        p_term = Kc * e
        if has_i:
            trial = integ + Kc * dt / Ti * e
            out = cv0 + p_term + trial + d_term
            # conditional integration (anti-windup), like a clamped velocity form
            if 0.0 <= out <= 100.0 or (out > 100.0 and e < 0) or (out < 0.0 and e > 0):
                integ = trial
        u = min(max(cv0 + p_term + integ + d_term, 0.0), 100.0)
        cv[k] = u
        u_hist[k + delay] = (u - cv0) + dist[k]
        y = a * y + (1 - a) * K * u_hist[k]
    # Metrics on the setpoint-step half
    half = t < duration / 2
    pv_h = pv[half]
    overshoot = max(0.0, (pv_h.max() - sp_step) / abs(sp_step) * 100) if sp_step else 0.0
    band = 0.05 * abs(sp_step) if sp_step else 0.05
    outside = np.nonzero(np.abs(pv_h - sp_step) > band)[0]
    settling = float(t[outside[-1]]) if len(outside) else 0.0
    if len(outside) and outside[-1] >= len(pv_h) - 2:
        settling = math.inf
    iae = float(np.sum(np.abs(sp - pv)) * dt)
    return SimResult(t, sp, pv, cv, overshoot, settling, iae)
