from plantmon.oee import metrics, sum_rows


def test_textbook_oee():
    # 8h shift, 1h down, 7h run; ideal 60/min; made 21000 of which 420 rejects
    m = metrics({"run_seconds": 7 * 3600, "down_seconds": 3600, "good": 20580, "reject": 420,
                 "ideal_seconds": 21000 * 1.0})
    assert m["availability"] == 0.875
    assert round(m["performance"], 4) == round(21000 / 25200, 4)
    assert m["quality"] == 0.98
    assert m["oee"] == round(0.875 * (21000 / 25200) * 0.98, 4)


def test_planned_stops_do_not_hurt_availability():
    m = metrics({"run_seconds": 3600, "down_seconds": 0, "planned_stop_seconds": 1800, "good": 60, "ideal_seconds": 60})
    assert m["availability"] == 1.0


def test_empty_and_no_output():
    assert metrics({})["oee"] is None
    m = metrics({"down_seconds": 600})
    assert m["availability"] == 0.0 and m["oee"] == 0.0


def test_performance_capped():
    assert metrics({"run_seconds": 60, "ideal_seconds": 120, "good": 1})["performance"] == 1.0


def test_sum_rows():
    s = sum_rows([{"good": 1, "run_seconds": 2}, {"good": 3, "down_seconds": 4}])
    assert s["good"] == 4 and s["run_seconds"] == 2 and s["down_seconds"] == 4
