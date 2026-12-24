"""Custom loops (user-picked tags), gain stores, tag browsing and saved setups."""

import pytest

from pid_autotuner.experiments import RelayParams, run_relay_test, suggest_limits
from pid_autotuner.logix import (
    ControllerError,
    CustomLoop,
    CustomLoopSpec,
    TagGainStore,
    flatten_tags,
    make_loop,
)
from pid_autotuner.simulator import SimulatedController
from pid_autotuner.tuning import FOPDT, PIDGains, all_rules, simulate_closed_loop

AOI = "Program:HTST.TIC420_Heat"


def htst_spec(**over) -> CustomLoopSpec:
    d = dict(
        name="TIC420 HTST heat",
        pv_tag=f"{AOI}.PV",
        sp_tag=f"{AOI}.SP",
        cv_tag=f"{AOI}.Out",
        manual_tag=f"{AOI}.AutoMode",
        manual_value=0,  # AutoMode = 0 means manual
        manual_cv_tag=f"{AOI}.ManualOut",
        pv_min=0.0,
        pv_max=250.0,
        gains={"kind": "tags", "p": "HMI_TIC420_Kc", "i": "HMI_TIC420_Ti",
               "d": "HMI_TIC420_Td", "format": "DEP_MIN"},
    )
    d.update(over)
    return CustomLoopSpec(**d)


@pytest.fixture
def sim():
    s = SimulatedController(speed=20.0, seed=3)
    yield s
    s.close()


def test_custom_loop_status_and_gains(sim):
    loop = CustomLoop(sim, htst_spec())
    st = loop.read_status()
    assert st.mode == "Auto" and not st.in_manual
    assert st.sp_eu == pytest.approx(165.0)
    g = loop.gains()  # Kc 0.4, Ti 3 min
    assert g.Kc == pytest.approx(0.4) and g.Ti == pytest.approx(180.0)


def test_relay_test_on_custom_loop_identifies_process_and_restores(sim):
    loop = CustomLoop(sim, htst_spec())
    out = run_relay_test(loop, RelayParams(cycles=3), suggest_limits(loop, 30))
    m = out.model  # simulator: K=1.0, tau=20, theta=4 (lag-dominant)
    assert m is not None
    # relay tests measure K/tau and theta precisely, K and tau individually
    # less so (see test_relay_test_direct_acting_ladder_pid)
    assert m.K / m.tau == pytest.approx(1.0 / 20.0, rel=0.12)
    assert m.theta == pytest.approx(4.0, abs=0.8)
    rec = next(p for p in all_rules(m, out.relay, None) if p.recommended)
    r = simulate_closed_loop(FOPDT(1.0, 20.0, 4.0), rec.gains, cv0=40, duration=400)
    assert r.overshoot_pct < 15 and r.settling_time < 160
    assert sim.read([f"{AOI}.AutoMode"])[f"{AOI}.AutoMode"] == 1  # back in auto


def test_gain_tags_written_in_chosen_format(sim):
    loop = CustomLoop(sim, htst_spec())
    written = loop.write_gains(PIDGains(Kc=1.2, Ti=90.0, Td=6.0))
    assert written == pytest.approx({"HMI_TIC420_Kc": 1.2, "HMI_TIC420_Ti": 1.5, "HMI_TIC420_Td": 0.1})
    assert loop.gains().Ti == pytest.approx(90.0)


def test_native_loop_can_write_gains_to_other_tags(sim):
    spec = {"kind": "tags", "p": "HMI_TIC420_Kc", "i": "HMI_TIC420_Ti", "d": "", "format": "IND_SEC"}
    loop = make_loop(sim, "PIC_300_Header_Press", gain_spec=spec)
    assert isinstance(loop.gain_store, TagGainStore)
    written = loop.write_gains(PIDGains(Kc=2.0, Ti=40.0))
    assert written == pytest.approx({"HMI_TIC420_Kc": 2.0, "HMI_TIC420_Ti": 0.05})
    # the PID instruction's own gains are untouched
    assert sim.read(["PIC_300_Header_Press.KP"])["PIC_300_Header_Press.KP"] == 0.8


def test_wrong_manual_polarity_aborts_test_and_restores(sim):
    """With the polarity wrong the loop *reads* as manual but isn't: the output
    then doesn't follow what is written, which must abort the test."""
    from pid_autotuner.experiments import StepParams, TestAborted, run_step_test

    loop = CustomLoop(sim, htst_spec(manual_value=1))  # wrong: 1 means auto here
    with pytest.raises(TestAborted, match="did not follow"):
        run_step_test(loop, StepParams(step_pct=10, baseline_s=2), suggest_limits(loop, 30))
    assert sim.read([f"{AOI}.AutoMode"])[f"{AOI}.AutoMode"] == 1  # untouched / restored


def test_wrong_manual_output_tag_aborts(sim):
    from pid_autotuner.experiments import StepParams, TestAborted, run_step_test

    # writing the output directly is overwritten by the logic's manual handling
    loop = CustomLoop(sim, htst_spec(manual_cv_tag=f"{AOI}.Out"))
    with pytest.raises(TestAborted, match="did not follow"):
        run_step_test(loop, StepParams(step_pct=10, baseline_s=2), suggest_limits(loop, 30))
    assert sim.read([f"{AOI}.AutoMode"])[f"{AOI}.AutoMode"] == 1


def test_missing_tag_gives_clear_error(sim):
    loop = CustomLoop(sim, htst_spec(pv_tag=f"{AOI}.PVV"))
    with pytest.raises(ControllerError, match="PVV"):
        loop.read_status()


def test_profiles_roundtrip(tmp_path, monkeypatch):
    from pid_autotuner import profiles

    monkeypatch.setenv("LOGIX_AUTOTUNER_HOME", str(tmp_path))
    spec = htst_spec()
    profiles.save_custom_loop("simulator", spec)
    assert profiles.custom_loops("simulator")["TIC420 HTST heat"] == spec
    assert profiles.custom_loops("logix:10.0.0.1/0") == {}
    profiles.save_custom_loop("simulator", htst_spec(name="Renamed"), old_name=spec.name)
    assert list(profiles.custom_loops("simulator")) == ["Renamed"]
    override = {"kind": "tags", "p": "A", "i": "B", "d": "", "format": "DEP_SEC"}
    profiles.save_gain_override("simulator", "PIC_300_Header_Press", override)
    assert profiles.gain_override("simulator", "PIC_300_Header_Press") == override
    profiles.save_gain_override("simulator", "PIC_300_Header_Press", None)
    assert profiles.gain_override("simulator", "PIC_300_Header_Press") is None


def test_flatten_pycomm3_tag_database():
    """Mimics the structure of pycomm3's LogixDriver.tags."""
    pide = {"name": "PIDE", "internal_tags": {
        "PV": {"tag_type": "atomic", "data_type": "REAL", "array": 0},
        "PGain": {"tag_type": "atomic", "data_type": "REAL", "array": 0},
    }, "attributes": ["PV", "PGain"]}
    aoi = {"name": "HTST_Loop", "internal_tags": {
        "ZZZZZZZZZZHTST_Loop0": {"tag_type": "atomic", "data_type": "SINT", "array": 0},
        "AutoMode": {"tag_type": "atomic", "data_type": "BOOL", "array": 0},
        "Ctrl": {"tag_type": "struct", "data_type": pide, "data_type_name": "PIDE", "array": 0},
        "Hist": {"tag_type": "atomic", "data_type": "REAL", "array": 3},
    }, "attributes": ["AutoMode", "Ctrl", "Hist"]}
    # what a real controller reports for a PIDE tag: type name PID_ENHANCED
    pide_real = dict(pide, name="PID_ENHANCED")
    odd = {"name": "SOMETHING_ELSE", "internal_tags": {m: {"tag_type": "atomic",
           "data_type": "REAL", "array": 0} for m in (
        "PV", "SP", "KP", "KI", "KD", "SO", "SWM", "OUT", "MAXS", "MINS", "MAXO", "PE")}}
    tags = {
        "FBD_PIDE_01": {"tag_type": "struct", "data_type": pide_real,
                        "data_type_name": "PID_ENHANCED", "dimensions": [0, 0, 0]},
        "Program:Main.LadderPID": {"tag_type": "struct", "data_type": odd,
                                   "data_type_name": "SOMETHING_ELSE", "dimensions": [0, 0, 0]},
        "Speed": {"tag_type": "atomic", "data_type": "REAL", "dimensions": [0, 0, 0]},
        "Program:HTST.TIC420": {"tag_type": "struct", "data_type": aoi,
                                "data_type_name": "HTST_Loop", "dimensions": [0, 0, 0]},
        "Arr": {"tag_type": "atomic", "data_type": "DINT", "dimensions": [2, 0, 0]},
        "Secret": {"tag_type": "atomic", "data_type": "DINT", "external_access": "None"},
    }
    flat = dict(flatten_tags(tags))
    assert flat["Speed"] == "REAL"
    assert flat["FBD_PIDE_01"] == "PIDE"  # PID_ENHANCED is the PIDE structure
    assert flat["Program:Main.LadderPID"] == "PID"  # recognised by its members
    assert flat["Program:HTST.TIC420.AutoMode"] == "BOOL"
    assert flat["Program:HTST.TIC420.Ctrl"] == "PIDE"  # nested loop is discoverable
    assert flat["Program:HTST.TIC420.Ctrl.PGain"] == "REAL"
    assert flat["Program:HTST.TIC420.Hist[2]"] == "REAL"
    assert flat["Arr[1]"] == "DINT"
    assert not any("ZZZZ" in k for k in flat)
    assert "Secret" not in flat


# ---- manual permission bit -------------------------------------------------
PERMIT = "Program:Past.TIC510_TuneEnable"


def test_loop_refuses_manual_without_permission_bit(sim):
    loop = make_loop(sim, "TIC_510_Pasteurizer")
    with pytest.raises(ControllerError, match="Manual control"):
        loop.take_manual(50.0)
    assert sim.read([PERMIT])[PERMIT] == 0
    assert loop.read_status().mode.startswith("Auto")


def test_permission_bit_set_for_test_and_put_back(sim):
    loop = make_loop(sim, "TIC_510_Pasteurizer")
    loop.set_manual_permit(PERMIT, 1)
    seen = []
    out = run_relay_test(loop, RelayParams(cycles=3), suggest_limits(loop, 30),
                         on_sample=lambda *a: seen.append(sim.read([PERMIT])[PERMIT]))
    assert out.model is not None  # simulator: K=0.9, tau=30, theta=5
    assert out.model.K / out.model.tau == pytest.approx(0.9 / 30.0, rel=0.12)
    # off while waiting in auto for the loop to settle, then on from taking
    # manual until the end of the test
    first_on = seen.index(1)
    assert all(v == 1 for v in seen[first_on:])
    assert sim.read([PERMIT])[PERMIT] == 0  # put back afterwards
    assert loop.read_status().mode.startswith("Auto")


def test_permission_bit_put_back_when_test_aborts(sim):
    from pid_autotuner.experiments import SafetyLimits, TestAborted

    loop = make_loop(sim, "TIC_510_Pasteurizer")
    loop.set_manual_permit(PERMIT, 1)
    st = loop.read_status()
    tight = SafetyLimits(st.pv_eu - 0.3, st.pv_eu + 0.3, 600)  # trips almost at once
    with pytest.raises(TestAborted):
        run_relay_test(loop, RelayParams(cycles=3), tight)
    assert sim.read([PERMIT])[PERMIT] == 0
    assert loop.read_status().mode.startswith("Auto")


def test_permission_bit_put_back_when_manual_fails(sim):
    # wrong bit: loop still refuses manual -> error, and the bit is restored
    sim.flat["Unrelated_Bit"] = 0
    sim.flat_types["Unrelated_Bit"] = "BOOL"
    loop = make_loop(sim, "TIC_510_Pasteurizer")
    loop.set_manual_permit("Unrelated_Bit", 1)
    with pytest.raises(ControllerError):
        loop.take_manual(50.0)
    assert sim.read(["Unrelated_Bit"])["Unrelated_Bit"] == 0


def test_manual_control_profiles(tmp_path, monkeypatch):
    from pid_autotuner import profiles

    monkeypatch.setenv("LOGIX_AUTOTUNER_HOME", str(tmp_path))
    k, lid = "simulator", "TIC_510_Pasteurizer"
    profiles.save_manual_control(k, lid, {"permit_tag": PERMIT, "permit_value": 1, "cv_tag": ""})
    assert profiles.manual_control(k, lid) == {"permit_tag": PERMIT, "permit_value": 1}
    profiles.save_manual_control(k, lid, {"cv_tag": "SO_TAG"})
    assert profiles.manual_control(k, lid) == {"cv_tag": "SO_TAG"}
    profiles.save_manual_control(k, lid, None)
    assert profiles.manual_control(k, lid) == {}
    # follows a custom loop's rename and delete
    profiles.save_custom_loop(k, htst_spec())
    profiles.save_manual_control(k, "custom:TIC420 HTST heat", {"permit_tag": "X", "permit_value": 0})
    profiles.save_start_conditions(k, "custom:TIC420 HTST heat", {"deadband": 1.0})
    profiles.save_custom_loop(k, htst_spec(name="New"), old_name="TIC420 HTST heat")
    assert profiles.manual_control(k, "custom:New") == {"permit_tag": "X", "permit_value": 0}
    assert profiles.start_conditions(k, "custom:New") == {"deadband": 1.0}
    profiles.delete_custom_loop(k, "New")
    assert profiles.manual_control(k, "custom:New") == {}
    assert profiles.start_conditions(k, "custom:New") == {}


# ---- manual output tag (e.g. the tag wired to a PIDE's CVProg pin) ---------
SO = "Program:CIP.FIC620_SO"


def test_wired_cvprog_fails_with_default_output_member(sim):
    from pid_autotuner.experiments import StabilityCriteria, StepParams, TestAborted, run_step_test

    loop = make_loop(sim, "FIC_620_CIP_Supply")
    assert loop.manual_output_tag == "FIC_620_CIP_Supply.CVProg"
    quick = StabilityCriteria(window_s=3, max_wait_s=20)
    with pytest.raises(TestAborted, match="did not follow"):
        run_step_test(loop, StepParams(step_pct=10, baseline_s=3, stability=quick),
                      suggest_limits(loop, 30))
    assert loop.read_status().mode.startswith("Auto")


def test_manual_output_tag_lets_test_drive_wired_cvprog(sim):
    from pid_autotuner.experiments import StabilityCriteria, StepParams, run_step_test

    loop = make_loop(sim, "FIC_620_CIP_Supply")
    loop.set_manual_output_tag(SO)
    quick = StabilityCriteria(window_s=3, max_wait_s=20)
    out = run_step_test(loop, StepParams(step_pct=10, baseline_s=5, max_after_step_s=60,
                                         stability=quick), suggest_limits(loop, 30))
    m = out.model  # simulator: K=1.1, tau=8, theta=2
    assert m is not None
    assert m.K == pytest.approx(1.1, rel=0.2)
    assert m.theta == pytest.approx(2.0, abs=0.8)
    assert loop.read_status().mode.startswith("Auto")
