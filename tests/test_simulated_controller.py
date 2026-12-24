"""End-to-end tests of the test runners against the simulated controller."""

import threading

import pytest

from pid_autotuner.experiments import (
    RelayParams,
    StepParams,
    TestAborted,
    run_relay_test,
    run_step_test,
    suggest_limits,
)
from pid_autotuner.logix import make_loop
from pid_autotuner.simulator import SimulatedController
from pid_autotuner.tuning import FOPDT, PIDGains, all_rules, simulate_closed_loop


@pytest.fixture
def sim():
    s = SimulatedController(speed=20.0, seed=1)
    yield s
    s.close()


@pytest.mark.parametrize("speed", [1.0, 5.0, 20.0])
def test_simulated_time_advances_at_every_speed(speed):
    import time

    s = SimulatedController(speed=speed)
    try:
        time.sleep(1.0)
        assert s.now() == pytest.approx(speed * 1.0, rel=0.25, abs=0.25)
    finally:
        s.close()


def test_discovery(sim):
    loops = dict(sim.list_loops())
    assert loops["TIC_101_Reactor_Temp"] == "PIDE"
    assert loops["PIC_300_Header_Press"] == "PID"


def test_step_test_pide_identifies_process_and_restores_auto(sim):
    loop = make_loop(sim, "FIC_205_Feed_Flow")
    assert loop.read_status().mode.startswith("Auto")
    out = run_step_test(loop, StepParams(step_pct=8, baseline_s=10), suggest_limits(loop, 40))
    m = out.model
    assert m.K == pytest.approx(1.2, rel=0.1)
    assert m.tau == pytest.approx(3.0, rel=0.25)
    assert m.theta == pytest.approx(1.0, abs=0.4)
    st = loop.read_status()
    assert st.mode == "Auto (Operator)"
    reqs = sim.read([f"FIC_205_Feed_Flow.{k}" for k in ("ProgProgReq", "ProgManualReq", "ProgAutoReq")])
    assert not any(reqs.values())


def test_relay_test_pide(sim):
    loop = make_loop(sim, "TIC_101_Reactor_Temp")
    out = run_relay_test(loop, RelayParams(amplitude_pct=5, cycles=3), suggest_limits(loop, 30))
    # simulator process: K=0.8, tau=40, theta=8. A relay test pins down
    # K/tau and theta well; K and tau individually less so on lag-dominant loops.
    m = out.model
    assert m is not None
    assert m.K / m.tau == pytest.approx(0.8 / 40, rel=0.12)
    assert m.theta == pytest.approx(8.0, abs=1.5)
    rec = next(p for p in all_rules(m, out.relay, None) if p.recommended)
    r = simulate_closed_loop(FOPDT(0.8, 40.0, 8.0), rec.gains, cv0=45, duration=800)
    assert r.overshoot_pct < 15 and r.settling_time < 320
    assert loop.read_status().mode == "Auto (Operator)"


def test_relay_test_direct_acting_ladder_pid(sim):
    loop = make_loop(sim, "PIC_300_Header_Press")
    assert not loop.config.reverse_acting
    out = run_relay_test(loop, RelayParams(amplitude_pct=5, cycles=3), suggest_limits(loop, 30))
    m = out.model
    assert m is not None and m.K < 0
    # This process is lag-dominant (theta/tau = 0.2). A relay test pins down
    # the gain/lag ratio and the dead time precisely, but gain and lag
    # individually much less so - with coarse timers (Windows, 20x simulated
    # speed) K and tau each vary by +-50 % between runs while K/tau stays within
    # a few %. So check what the test measures, and that the tuning built from
    # it works on the true process.
    assert abs(m.K) / m.tau == pytest.approx(0.6 / 15.0, rel=0.12)
    assert m.theta == pytest.approx(3.0, abs=0.8)
    rec = next(p for p in all_rules(FOPDT(abs(m.K), m.tau, m.theta), out.relay, None)
               if p.recommended)
    r = simulate_closed_loop(FOPDT(0.6, 15.0, 3.0), rec.gains, cv0=50, duration=300)
    assert r.overshoot_pct < 15 and r.settling_time < 120
    assert loop.read_status().mode == "Auto"


def test_abort_restores_mode(sim):
    loop = make_loop(sim, "FIC_205_Feed_Flow")
    stop = threading.Event()

    def on_status(msg):
        if "stepped" in msg:
            stop.set()

    with pytest.raises(TestAborted):
        run_step_test(loop, StepParams(baseline_s=2), suggest_limits(loop, 40), on_status=on_status, stop_event=stop)
    assert loop.read_status().mode == "Auto (Operator)"


def test_pv_limit_aborts(sim):
    loop = make_loop(sim, "FIC_205_Feed_Flow")
    lim = suggest_limits(loop, 2)  # very tight band
    with pytest.raises(TestAborted, match="safe band"):
        run_step_test(loop, StepParams(step_pct=20, baseline_s=2), lim)
    assert loop.read_status().mode == "Auto (Operator)"


def test_write_gains(sim):
    loop = make_loop(sim, "PIC_300_Header_Press")
    native = loop.write_gains(PIDGains(Kc=1.5, Ti=30.0, Td=0.0))
    tag = "PIC_300_Header_Press"
    assert native == pytest.approx({f"{tag}.KP": 1.5, f"{tag}.KI": 0.5, f"{tag}.KD": 0.0})
    assert loop.gains().Ti == pytest.approx(30.0)


def test_retest_right_after_writing_gains(sim):
    """Second test started while the loop is still recovering from the first
    test and a gain change (previously gave 'no process model' or hung)."""
    loop = make_loop(sim, "PIC_300_Header_Press")
    first = run_relay_test(loop, RelayParams(cycles=3), suggest_limits(loop, 30))
    loop.write_gains(all_rules(first.model, None)[0].gains)
    second = run_relay_test(loop, RelayParams(cycles=3), suggest_limits(loop, 30))
    m = second.model
    assert m is not None
    assert m.K < 0
    # lag-dominant: check what a relay test measures (see test above)
    assert abs(m.K) / m.tau == pytest.approx(0.6 / 15.0, rel=0.12)
    assert m.theta == pytest.approx(3.0, abs=0.8)
    assert loop.read_status().mode == "Auto"


def test_is_steady_detects_drift_and_offset():
    import numpy as np

    from pid_autotuner.experiments import TestData, _is_steady

    rng = np.random.default_rng(0)
    t = np.arange(101) * 0.1

    def data(pv, cv, sp=55.0):
        d = TestData()
        for ti, p, c in zip(t, pv, cv):
            d.add(ti, p, sp, c)
        return d

    noise = rng.normal(0, 0.05, len(t))
    assert _is_steady(data(55 + noise, 50 + rng.normal(0, 0.3, len(t))), 10, at_setpoint=True)
    assert not _is_steady(data(55 + noise, 54 - 0.24 * t), 10)  # output ramping
    assert not _is_steady(data(55.6 + noise, 50 + 0 * t), 10, at_setpoint=True)  # off setpoint


# Member names of the real instructions (Rockwell 1756-RM006 PIDE, 1756-RM003
# PID). The simulator and the adapters must only use these - a made-up name
# ("Cascade" instead of "CasRat") once passed every simulator test but failed
# on a real controller.
REAL_PIDE_MEMBERS = {
    "PV", "PVFault", "PVEUMax", "PVEUMin", "SPProg", "SPOper", "SPCascade", "SPHLimit",
    "SPLLimit", "CVFault", "CVInitReq", "CVInitValue", "CVProg", "CVOper", "CVOverride",
    "CVPrevious", "CVSetPrevious", "CVManLimiting", "CVEUMax", "CVEUMin", "CVHLimit",
    "CVLLimit", "CVROCLimit", "FF", "HandFB", "ControlAction", "DependIndepend", "PGain",
    "IGain", "DGain", "ProgProgReq", "ProgOperReq", "ProgCasRatReq", "ProgAutoReq",
    "ProgManualReq", "ProgOverrideReq", "ProgHandReq", "OperProgReq", "OperOperReq",
    "OperCasRatReq", "OperAutoReq", "OperManualReq", "ProgValueReset", "CVEU", "CV", "SP",
    "PVPercent", "SPPercent", "E", "EPercent", "ProgOper", "CasRat", "Auto", "Manual",
    "Override", "Hand",
}
REAL_PID_MEMBERS = {
    "EN", "CT", "CL", "PVT", "DOE", "SWM", "CA", "MO", "PE", "NDF", "NOBC", "NOZC", "INI",
    "SPOR", "OLL", "OLH", "EWD", "DVNA", "DVPA", "PVLA", "PVHA", "SP", "KP", "KI", "KD",
    "BIAS", "MAXS", "MINS", "DB", "SO", "MAXO", "MINO", "UPD", "PV", "ERR", "OUT", "PVH",
    "PVL", "DVP", "DVN", "PVDB", "DVDB", "MAXI", "MINI", "TIE", "MAXCV", "MINCV",
}


def test_member_names_match_real_instructions(sim):
    from pid_autotuner.logix import PIDELoop, PIDLoop

    assert set(PIDELoop.members_used) <= REAL_PIDE_MEMBERS
    assert set(PIDLoop.members_used) <= REAL_PID_MEMBERS
    for lp in sim.loops.values():
        real = REAL_PIDE_MEMBERS if lp.instruction == "PIDE" else REAL_PID_MEMBERS
        assert set(lp.m) <= real, set(lp.m) - real


def test_missing_members_are_all_named():
    from pid_autotuner.logix import ControllerError, PIDELoop

    class FakeIO:
        def has_tag(self, tag):
            return tag == "L" or (tag.startswith("L.") and tag not in ("L.CasRat", "L.Hand"))

    with pytest.raises(ControllerError, match="CasRat, Hand"):
        PIDELoop(FakeIO(), "L")


# ---- adjustable start conditions -------------------------------------------
def test_user_stability_limits():
    import numpy as np

    from pid_autotuner.experiments import StabilityCriteria, TestData, _stability

    t = np.arange(0, 10, 0.1)
    d = TestData(list(t), list(50.4 + 0 * t), list(50 + 0 * t), list(40 + 0 * t))  # 0.4 % off SP
    ok, items = _stability(d, 10, at_setpoint=True)  # automatic: 0.15 % floor -> not steady
    assert not ok and items[0][0] == "sp"
    ok, _ = _stability(d, 10, StabilityCriteria(sp_band_pct=0.5), at_setpoint=True)
    assert ok  # user allows +-0.5 %
    d2 = TestData(list(t), list(50 + 0.02 * t), list(50 + 0 * t), list(40 + 0 * t))  # slow drift
    assert _stability(d2, 10, at_setpoint=False)[0]  # 0.1 % drift < automatic 0.3 %
    assert not _stability(d2, 10, StabilityCriteria(pv_drift_pct=0.05))[0]  # stricter


def test_not_steady_cancel_vs_start_anyway(sim):
    from pid_autotuner.experiments import StabilityCriteria, StepParams, TestAborted, run_step_test

    loop = make_loop(sim, "FIC_205_Feed_Flow")
    never = StabilityCriteria(window_s=3, pv_drift_pct=0.0, max_wait_s=3, start_anyway=False)
    msgs = []
    with pytest.raises(TestAborted, match="didn't become steady"):
        run_step_test(loop, StepParams(step_pct=5, baseline_s=3, stability=never),
                      suggest_limits(loop, 30), on_status=msgs.append)
    assert any("PV drift" in m for m in msgs)  # status says what's not met
    assert loop.read_status().mode.startswith("Auto")  # never touched

    anyway = StabilityCriteria(window_s=3, pv_drift_pct=0.0, max_wait_s=3, start_anyway=True)
    out = run_step_test(loop, StepParams(step_pct=5, baseline_s=5, max_after_step_s=40,
                                         stability=anyway), suggest_limits(loop, 30))
    assert any("wasn't steady" in w for w in out.warnings)
    assert out.model is not None


def test_pv_deadband():
    """With a deadband, wobble inside ±band around SP counts as steady."""
    import numpy as np

    from pid_autotuner.experiments import StabilityCriteria, TestData, _stability, describe_stability

    t = np.arange(0, 10, 0.1)
    wobble = 50 + 0.4 * np.sin(t * 1.3) + 0.005 * t  # swings ±0.4 % and drifts a little
    d = TestData(list(t), list(wobble), list(50 + 0 * t), list(40 + 3 * np.sin(t)))
    strict = StabilityCriteria(sp_band_pct=0.01, pv_drift_pct=0.01)
    assert not _stability(d, 10, strict, at_setpoint=True)[0]  # normal checks: not steady
    strict.pv_deadband_pct = 0.5  # the deadband replaces those checks
    ok, items = _stability(d, 10, strict, at_setpoint=True)
    assert ok and [k for k, *_ in items] == ["db"]  # inside ±0.5 % -> steady
    ok, _ = _stability(d, 10, StabilityCriteria(pv_deadband_pct=0.3), at_setpoint=True)
    assert not ok  # one excursion outside the band is enough to wait
    text = describe_stability(items, pv_span=200, pv_unit="°")
    assert "deadband ±1°" in text and "✔" in text
    # in manual there's no setpoint to hold: the usual drift checks apply
    ok, items = _stability(d, 10, StabilityCriteria(pv_deadband_pct=0.5), at_setpoint=False)
    assert "db" not in [k for k, *_ in items]


def test_relay_test_starts_with_deadband(sim):
    from pid_autotuner.experiments import StabilityCriteria

    loop = make_loop(sim, "FIC_205_Feed_Flow")
    span = loop.config.pv_span
    crit = StabilityCriteria(window_s=3, pv_deadband_pct=10.0 / span * 100, max_wait_s=30,
                             start_anyway=False)  # ±10 PV units (noise is about ±4)
    msgs = []
    out = run_relay_test(loop, RelayParams(amplitude_pct=5, cycles=3, stability=crit),
                         suggest_limits(loop, 30), on_status=msgs.append)
    assert out.model is not None
    assert not any("wasn't steady" in w for w in out.warnings)
