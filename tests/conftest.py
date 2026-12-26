# -*- coding: utf-8 -*-
import textwrap

import pytest

from plantmon.config import parse_config
from plantmon.db import PLANT_SCHEMA, Database

CFG = textwrap.dedent("""
    plant_id: t1
    plant_name: Test Plant
    timezone: America/Chicago
    connections:
      - { id: sim, type: simulator }
    shifts: []
    equipment:
      - id: m1
        name: Machine 1
        line: Line A
        connection: sim
        ideal_rate: 60
        minor_stop_seconds: 10
        signals: { running: M1.Running, good_count: M1.GoodCount, reject_count: M1.RejectCount, fault_code: M1.FaultCode, planned_stop: M1.PlannedStop }
        fault_codes: { 1: Jam, 2: Starved }
        tags:
          - { name: Temp, address: M1.Temp, units: "°F", high: 50, deadband: 0.5 }  # non-ASCII on purpose: catches encoding bugs on Windows
      - id: m2
        name: Machine 2
        line: Line B
        connection: sim
        ideal_rate: 30
        signals: { running: M2.Running, total_count: M2.TotalCount, reject_count: M2.RejectCount }
""")


@pytest.fixture
def cfg_text():
    return CFG


@pytest.fixture
def cfg():
    return parse_config(CFG)


@pytest.fixture
def db(tmp_path):
    return Database(tmp_path / "t.db", PLANT_SCHEMA)
