import math

import numpy as np
import pytest

from pid_autotuner.tuning import (
    FOPDT,
    INSTR_PID,
    INSTR_PIDE,
    PIDGains,
    all_rules,
    analyze_relay,
    analyze_step,
    fopdt_from_ultimate,
    fopdt_step,
    from_logix,
    lambda_from_speed,
    simulate_closed_loop,
    to_logix,
)


def _ultimate(K, tau, theta):
    # solve pi = w*theta + atan(w*tau)
    lo, hi = 1e-6, math.pi / theta
    for _ in range(200):
        w = (lo + hi) / 2
        if w * theta + math.atan(w * tau) < math.pi:
            lo = w
        else:
            hi = w
    Ku = math.sqrt(1 + (w * tau) ** 2) / K
    return Ku, 2 * math.pi / w


def test_fopdt_from_ultimate_roundtrip():
    Ku, Pu = _ultimate(1.5, 20.0, 4.0)
    m = fopdt_from_ultimate(Ku, Pu, 4.0)
    assert m.K == pytest.approx(1.5, rel=1e-3)
    assert m.tau == pytest.approx(20.0, rel=1e-3)


def test_step_fit_recovers_model():
    t = np.arange(0, 300, 0.5)
    du = 5.0
    y = 30 + fopdt_step(t - 20, 0.8, 35.0, 6.0, du)
    y += np.random.default_rng(0).normal(0, 0.05, len(t))
    cv = np.where(t >= 20, 55.0, 50.0)
    m = analyze_step(t, y, cv, 20.0)
    assert m.K == pytest.approx(0.8, rel=0.03)
    assert m.tau == pytest.approx(35.0, rel=0.08)
    assert m.theta == pytest.approx(6.0, abs=1.0)
    assert m.fit_quality > 0.98


def test_output_error_fit_with_asymmetric_relay_input():
    from pid_autotuner.tuning import fit_fopdt_output_error, simulate_fopdt

    t = np.arange(0, 400, 0.2)
    # a crude asymmetric square wave input
    cv = 50 + np.where((t // 37) % 2 == 0, 6.0, -3.0)
    pv = 40 + simulate_fopdt(t, cv, 0.8, 40.0, 8.0, 50.0)
    m = fit_fopdt_output_error(t, pv, cv, 40.0, 50.0)
    assert m.K == pytest.approx(0.8, rel=0.02)
    assert m.tau == pytest.approx(40.0, rel=0.02)
    assert m.theta == pytest.approx(8.0, abs=0.3)


def test_relay_analysis_on_simulated_fopdt():
    K, tau, theta, d, h = 1.0, 10.0, 2.0, 5.0, 0.0
    dt = 0.01
    n = int(200 / dt)
    delay = int(theta / dt)
    y, u_hist, t, pv, cv = 0.0, [0.0] * (delay + 1), [], [], []
    u = d
    for k in range(n):
        if y > h:
            u = -d
        elif y < -h:
            u = d
        u_hist.append(u)
        y += dt / tau * (K * u_hist[-delay - 1] - y)
        t.append(k * dt)
        pv.append(y)
        cv.append(u)
    res = analyze_relay(np.array(t), np.array(pv), np.array(cv), 0.0, d, h)
    Ku, Pu = _ultimate(K, tau, theta)
    # describing-function approximation is within ~10-20 % for FOPDT
    assert res.Ku == pytest.approx(Ku, rel=0.25)
    assert res.Pu == pytest.approx(Pu, rel=0.15)
    assert res.dead_time_estimate == pytest.approx(theta, abs=0.05)
    assert res.model is not None


@pytest.mark.parametrize("instr", [INSTR_PIDE, INSTR_PID])
@pytest.mark.parametrize("dependent", [True, False])
def test_logix_conversion_roundtrip(instr, dependent):
    g = PIDGains(Kc=2.5, Ti=42.0, Td=3.0)
    back = from_logix(to_logix(g, instr, dependent), instr, dependent)
    assert back.Kc == pytest.approx(2.5)
    assert back.Ti == pytest.approx(42.0)
    assert back.Td == pytest.approx(3.0)


def test_logix_units():
    g = PIDGains(Kc=2.0, Ti=120.0, Td=30.0)
    assert to_logix(g, INSTR_PIDE, False) == pytest.approx({"PGain": 2.0, "IGain": 1.0, "DGain": 1.0})
    assert to_logix(g, INSTR_PIDE, True) == pytest.approx({"PGain": 2.0, "IGain": 2.0, "DGain": 0.5})
    assert to_logix(g, INSTR_PID, False) == pytest.approx({"KP": 2.0, "KI": 2 / 120, "KD": 60.0})
    assert to_logix(g, INSTR_PID, True) == pytest.approx({"KP": 2.0, "KI": 2.0, "KD": 0.5})
    # no integral
    assert to_logix(PIDGains(1.0), INSTR_PIDE, False)["IGain"] == 0.0


def test_lambda_slider_monotonic():
    m = FOPDT(1.0, 30.0, 5.0)
    lams = [lambda_from_speed(m, s) for s in np.linspace(0, 1, 11)]
    assert all(a >= b for a, b in zip(lams, lams[1:]))
    assert lams[-1] >= m.theta


def test_all_rules_give_stable_loops():
    m = FOPDT(0.8, 40.0, 8.0)
    for p in all_rules(m, None):
        sim = simulate_closed_loop(m, p.gains)
        assert np.isfinite(sim.pv).all()
        # Must reach the setpoint (integral action) before the disturbance
        half = sim.t < sim.t[-1] / 2
        assert abs(sim.pv[half][-1] - 5.0) < 0.5, p.method


def test_lambda_is_non_oscillatory():
    m = FOPDT(1.2, 3.0, 1.0)
    lam = [p for p in all_rules(m, None) if p.method.startswith("Lambda")][0]
    sim = simulate_closed_loop(m, lam.gains)
    assert sim.overshoot_pct < 5


def test_simulate_fopdt_tolerates_duplicate_timestamps():
    from pid_autotuner.tuning import simulate_fopdt

    t = np.repeat(np.arange(0, 50, 0.5), 2)  # every sample twice (coarse OS timer)
    cv = np.where(t > 5, 55.0, 50.0)
    y = simulate_fopdt(t, cv, 1.0, 10.0, 2.0, 50.0)
    assert np.isfinite(y).all()
    assert y[-1] == pytest.approx(5.0 * (1 - np.exp(-(49.5 - 7) / 10)), rel=0.05)


def test_stability_margins_predict_dead_time_limit():
    """The delay margin says how much extra dead time a tuning survives:
    just below it the loop settles, just above it it oscillates."""
    from pid_autotuner.tuning import (
        FOPDT,
        all_rules,
        dead_time_advice,
        simulate_closed_loop,
        stability_margins,
    )

    for m in (FOPDT(1.0, 20, 4), FOPDT(0.8, 10, 15)):
        g = all_rules(m, None, None)[0].gains
        mg = stability_margins(m, g)
        assert mg.gain_margin > 2 and 45 < mg.phase_margin_deg < 90

        def tail_swing(theta):
            r = simulate_closed_loop(FOPDT(m.K, m.tau, theta), g, duration=60 * (m.tau + theta))
            tail = r.pv[int(0.85 * len(r.pv)):]
            return float(tail.max() - tail.min())

        assert tail_swing(m.theta + 0.85 * mg.delay_margin_s) < 2
        assert tail_swing(m.theta + 1.15 * mg.delay_margin_s) > 10
    assert dead_time_advice(FOPDT(1, 20, 2)) is None
    assert "DEDT" in dead_time_advice(FOPDT(1, 10, 15))
