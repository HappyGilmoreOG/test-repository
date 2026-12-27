"""Tuning history file."""

import math

from pid_autotuner import history
from pid_autotuner.tuning import PIDGains


def test_history_add_list_clear(tmp_path, monkeypatch):
    monkeypatch.setenv("LOGIX_AUTOTUNER_HOME", str(tmp_path))
    assert history.entries() == []
    history.add({"loop": "A", "controller": "simulator",
                 "before": history.gains_dict(PIDGains(0.4, math.inf, 0.0)),
                 "after": history.gains_dict(PIDGains(0.2, 8.0, 0.0))})
    history.add({"loop": "B", "controller": "logix:10.0.0.5/0"})
    es = history.entries()
    assert [e["loop"] for e in es] == ["B", "A"]  # newest first
    assert es[1]["before"]["Ti"] is None  # inf (integral off) stored as null
    assert history.describe_gains(es[1]["before"]) == "Kc 0.4, Ti off"
    assert history.describe_gains(es[1]["after"]) == "Kc 0.2, Ti 8 s"
    assert history.controller_name(es[0]) == "10.0.0.5/0"
    assert "time" in es[0]
    history.clear()
    assert history.entries() == []


def test_history_limit_and_damaged_file(tmp_path, monkeypatch):
    monkeypatch.setenv("LOGIX_AUTOTUNER_HOME", str(tmp_path))
    monkeypatch.setattr(history, "MAX_ENTRIES", 3)
    for i in range(5):
        history.add({"loop": str(i)})
    assert [e["loop"] for e in history.entries()] == ["4", "3", "2"]
    (tmp_path / "history.json").write_text("not json")
    assert history.entries() == []  # damaged file doesn't crash the app
    history.add({"loop": "x"})
    assert len(history.entries()) == 1
