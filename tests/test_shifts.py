import datetime as dt

from plantmon.config import parse_config
from plantmon.shifts import current_or_last_shift, day_bounds, shift_at

BASE = """
plant_id: p
plant_name: P
timezone: America/Chicago
connections: [{ id: s, type: simulator }]
equipment: []
shifts:
  - { name: Day, start: "06:00", end: "18:00", days: [0,1,2,3,4] }
  - { name: Night, start: "18:00", end: "06:00", days: [0,1,2,3,4] }
"""


def ts(y, mo, d, h, mi=0, tz="America/Chicago"):
    from zoneinfo import ZoneInfo
    return dt.datetime(y, mo, d, h, mi, tzinfo=ZoneInfo(tz)).timestamp()


def test_overnight_shift_belongs_to_start_day():
    cfg = parse_config(BASE)
    w = shift_at(cfg, ts(2026, 12, 15, 2))  # Tue 02:00 -> Monday's night shift
    assert w.name == "Night" and w.day == dt.date(2026, 12, 14)


def test_weekend_unscheduled():
    cfg = parse_config(BASE)
    assert shift_at(cfg, ts(2026, 12, 19, 12)) is None  # Saturday noon
    # Friday night shift runs into Saturday morning
    assert shift_at(cfg, ts(2026, 12, 19, 5)).name == "Night"
    last = current_or_last_shift(cfg, ts(2026, 12, 19, 12))
    assert last.name == "Night" and last.day == dt.date(2026, 12, 18)


def test_day_bounds():
    cfg = parse_config(BASE)
    a, b = day_bounds(cfg, dt.date(2026, 12, 14))
    assert a == ts(2026, 12, 14, 6) and b == ts(2026, 12, 15, 6)
