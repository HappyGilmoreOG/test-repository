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
from pid_autotuner.tuning import PIDGains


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
    assert m.K / m.tau == pytest.approx(0.8 / 40, rel=0.1)
    assert m.K == pytest.approx(0.8, rel=0.2)
    assert m.theta == pytest.approx(8.0, abs=1.0)
    assert loop.read_status().mode == "Auto (Operator)"


def test_relay_test_direct_acting_ladder_pid(sim):
    loop = make_loop(sim, "PIC_300_Header_Press")
    assert not loop.config.reverse_acting
    out = run_relay_test(loop, RelayParams(amplitude_pct=5, cycles=3), suggest_limits(loop, 30))
    assert out.model is not None and out.model.K < 0
    assert out.model.K == pytest.approx(-0.6, rel=0.2)
    assert out.model.tau == pytest.approx(15.0, rel=0.25)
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
    assert native == pytest.approx({"KP": 1.5, "KI": 0.5, "KD": 0.0})
    assert loop.config.gains.Ti == pytest.approx(30.0)
