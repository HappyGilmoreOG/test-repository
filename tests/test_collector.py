from plantmon.collector import MachineTracker
from plantmon import reports

T0 = 1_800_000_000.0  # aligned to a minute


def vals(running=True, good=0, reject=0, fault=0, planned=False, temp=40.0):
    return {"M1.Running": running, "M1.GoodCount": good, "M1.RejectCount": reject, "M1.FaultCode": fault,
            "M1.PlannedStop": planned, "M1.Temp": temp}


def run(tracker, start, seconds, **kw):
    for i in range(seconds):
        tracker.update(start + i, vals(**kw(i)) if callable(kw) else vals(**kw))
    tracker.flush()


def test_run_down_counts_and_reasons(cfg, db):
    t = MachineTracker(cfg.equipment_by_id("m1"), cfg, db)
    good = 0
    # 120 s running at 1 part/s, then a 60 s jam, then 60 s running
    for i in range(241):
        now = T0 + i
        if i < 120 or i >= 180:
            good += 1
            t.update(now, vals(True, good))
        else:
            t.update(now, vals(False, good, fault=1 if i >= 122 else 0))
    t.flush()
    s = reports.summary(db, cfg, T0, T0 + 300, ["m1"])["equipment"][0]
    assert s["run_seconds"] == 180 and s["down_seconds"] == 60
    assert s["good"] == 180  # 181 reads, the first is the baseline
    assert s["availability"] == 0.75 and s["performance"] == 1.0
    evs = reports.downtime_events(db, cfg, T0, T0 + 240, ["m1"])
    assert len(evs) == 1 and evs[0]["reason"] == "Jam" and evs[0]["duration_s"] == 60  # code arrived 2 s late


def test_minor_stop_and_planned(cfg, db):
    t = MachineTracker(cfg.equipment_by_id("m1"), cfg, db)
    seq = [vals(True)] * 10 + [vals(False, fault=2)] * 5 + [vals(True)] * 10 + [vals(False, planned=True)] * 30 + [vals(True)] * 2
    for i, v in enumerate(seq):
        t.update(T0 + i, v)
    t.flush()
    evs = reports.downtime_events(db, cfg, T0, T0 + 100, ["m1"], states=("down", "planned_stop"))
    assert [(e["state"], e["reason"]) for e in evs] == [("down", "Minor stop"), ("planned_stop", "Planned stop")]
    s = reports.summary(db, cfg, T0, T0 + 100, ["m1"])["equipment"][0]
    assert s["planned_stop_seconds"] == 30 and s["down_seconds"] == 5


def test_counter_reset_and_glitch(cfg, db):
    t = MachineTracker(cfg.equipment_by_id("m1"), cfg, db)
    t.update(T0, vals(good=1000))
    t.update(T0 + 1, vals(good=1001))
    t.update(T0 + 2, vals(good=3))         # PLC counter reset -> counts 3
    t.update(T0 + 3, vals(good=900000))    # impossible jump -> ignored
    t.update(T0 + 4, vals(good=900001))
    t.flush()
    assert reports.summary(db, cfg, T0, T0 + 60, ["m1"])["equipment"][0]["good"] == 1 + 3 + 1


def test_total_count_minus_rejects(cfg, db):
    t = MachineTracker(cfg.equipment_by_id("m2"), cfg, db)
    t.update(T0, {"M2.Running": True, "M2.TotalCount": 100, "M2.RejectCount": 5})
    t.update(T0 + 10, {"M2.Running": True, "M2.TotalCount": 110, "M2.RejectCount": 7})
    t.flush()
    s = reports.summary(db, cfg, T0, T0 + 60, ["m2"])["equipment"][0]
    assert (s["good"], s["reject"]) == (8, 2)


def test_comm_loss_is_offline_not_downtime(cfg, db):
    t = MachineTracker(cfg.equipment_by_id("m1"), cfg, db)
    t.update(T0, vals(good=0))
    for i in range(1, 31):
        t.update(T0 + i, None, "timeout")
    t.update(T0 + 31, vals(good=20))  # counts made while offline are still credited
    t.flush()
    s = reports.summary(db, cfg, T0, T0 + 60, ["m1"])["equipment"][0]
    assert s["down_seconds"] == 0 and s["offline_seconds"] == 30 and s["good"] == 20


def test_process_tag_deadband(cfg, db):
    t = MachineTracker(cfg.equipment_by_id("m1"), cfg, db)
    for i, temp in enumerate([40.0, 40.2, 40.4, 41.0, 41.1]):
        t.update(T0 + i, vals(temp=temp))
    pts = reports.trend(db, "m1", "Temp", T0, T0 + 10)
    assert [p[1] for p in pts] == [40.0, 41.0]
    assert t.live()["tags"][0]["alarm"] is False


def test_restart_closes_open_events(cfg, db):
    t = MachineTracker(cfg.equipment_by_id("m1"), cfg, db)
    t.update(T0, vals(False, fault=1))
    t.update(T0 + 5, vals(False, fault=1))
    t.flush()
    MachineTracker(cfg.equipment_by_id("m1"), cfg, db)  # simulated restart
    assert db.one("SELECT COUNT(*) AS n FROM state_events WHERE end_ts IS NULL")["n"] == 0


def test_production_grouping(cfg, db):
    t = MachineTracker(cfg.equipment_by_id("m1"), cfg, db)
    for i in range(0, 7200, 10):
        t.update(T0 + i, vals(good=i // 10))
    t.flush()
    rows = reports.production(db, cfg, T0, T0 + 7200, "hour", ["m1"])
    assert sum(r["good"] for r in rows) == 719
    assert len(reports.production(db, cfg, T0, T0 + 7200, "day", ["m1"])) in (1, 2)
