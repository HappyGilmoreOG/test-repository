"""Plant configuration: connections, lines, equipment, shifts.

A plant is described by one YAML file. Admins edit it in the browser
(Admin > Configuration) or on disk; it is validated before it is saved.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Literal, Optional
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator


class Connection(BaseModel):
    """One PLC (or the simulator)."""

    id: str
    type: Literal["ab_logix", "ab_slc", "simulator"] = "ab_logix"
    # ab_logix: ControlLogix / CompactLogix / Micro800 over EtherNet/IP.
    # ab_slc:   SLC 500 / MicroLogix / PLC-5 over EtherNet/IP (file addresses like N7:0).
    host: str = ""
    # Backplane slot of the processor (ControlLogix). Ignored for CompactLogix/Micro800
    # when route is given. route overrides slot entirely, e.g. "1/0" or "bp/0/enet/10.1.1.2/bp/0".
    slot: int = 0
    route: Optional[str] = None
    poll_ms: int = Field(1000, ge=100, le=60000)
    timeout_s: float = Field(5.0, gt=0, le=60)

    @field_validator("id")
    @classmethod
    def _id_ok(cls, v: str) -> str:
        return _check_id(v)

    @model_validator(mode="after")
    def _host_needed(self):
        if self.type != "simulator" and not self.host:
            raise ValueError(f"connection '{self.id}': host (PLC IP address) is required")
        return self

    @property
    def path(self) -> str:
        if self.route:
            return f"{self.host}/{self.route}"
        if self.type == "ab_slc":
            return self.host
        return f"{self.host}/{self.slot}"


class Signals(BaseModel):
    """PLC tags that drive OEE and downtime for one machine."""

    running: str  # BOOL, true while the machine is producing
    good_count: Optional[str] = None  # cumulative counter (DINT), good parts
    reject_count: Optional[str] = None  # cumulative counter, rejected parts
    total_count: Optional[str] = None  # cumulative counter, all parts (good = total - reject)
    fault_code: Optional[str] = None  # INT/DINT, nonzero while faulted; mapped via fault_codes
    planned_stop: Optional[str] = None  # BOOL, true during CIP, changeover, breaks... not downtime

    @model_validator(mode="after")
    def _counts(self):
        if not (self.good_count or self.total_count):
            raise ValueError("signals need good_count or total_count")
        return self


class ProcessTag(BaseModel):
    """Any extra value to display, trend and historize (temperatures, pressures, speeds...)."""

    name: str
    address: str
    units: str = ""
    low: Optional[float] = None  # alarm limits shown on the dashboard
    high: Optional[float] = None
    deadband: float = 0.0  # store a new sample only when it moves more than this


class Equipment(BaseModel):
    id: str
    name: str
    line: str = "Line 1"
    connection: str
    ideal_rate: float = Field(..., gt=0, description="Ideal (rated) speed, units per minute")
    unit_name: str = "units"
    signals: Signals
    fault_codes: dict[int, str] = {}
    tags: list[ProcessTag] = []
    # Stops shorter than this are still downtime for availability, but are logged
    # as "Minor stop" instead of their fault reason.
    minor_stop_seconds: int = Field(0, ge=0)

    @field_validator("id")
    @classmethod
    def _id_ok(cls, v: str) -> str:
        return _check_id(v)


class Shift(BaseModel):
    name: str
    start: str  # "HH:MM", plant local time
    end: str  # may be past midnight, e.g. 22:00 -> 06:00
    days: list[int] = [0, 1, 2, 3, 4, 5, 6]  # Monday=0, by the day the shift starts

    @field_validator("start", "end")
    @classmethod
    def _hhmm(cls, v: str) -> str:
        dt.time.fromisoformat(v)
        return v


class CorporateLink(BaseModel):
    url: str  # e.g. https://ops.example.com
    plant_key: str  # issued by the corporate server's admin page
    interval_s: int = Field(60, ge=10)
    verify_tls: bool = True


class Retention(BaseModel):
    tag_samples_days: int = Field(90, ge=1)  # raw process-tag history
    production_days: int = Field(1825, ge=1)  # per-minute production and downtime events


class PlantConfig(BaseModel):
    plant_id: str
    plant_name: str
    timezone: str = "America/Chicago"
    connections: list[Connection]
    equipment: list[Equipment]
    shifts: list[Shift] = []  # empty = scheduled 24/7
    corporate: Optional[CorporateLink] = None
    retention: Retention = Retention()

    @field_validator("plant_id")
    @classmethod
    def _id_ok(cls, v: str) -> str:
        return _check_id(v)

    @field_validator("timezone")
    @classmethod
    def _tz_ok(cls, v: str) -> str:
        ZoneInfo(v)
        return v

    @model_validator(mode="after")
    def _refs(self):
        conns = [c.id for c in self.connections]
        if len(set(conns)) != len(conns):
            raise ValueError("connection ids must be unique")
        eq = [e.id for e in self.equipment]
        if len(set(eq)) != len(eq):
            raise ValueError("equipment ids must be unique")
        for e in self.equipment:
            if e.connection not in conns:
                raise ValueError(f"equipment '{e.id}' uses unknown connection '{e.connection}'")
        return self

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def equipment_by_id(self, eid: str) -> Optional[Equipment]:
        return next((e for e in self.equipment if e.id == eid), None)


def _check_id(v: str) -> str:
    if not v or not all(c.isalnum() or c in "-_" for c in v):
        raise ValueError(f"id '{v}' may only use letters, digits, - and _")
    return v


def parse_config(text: str) -> PlantConfig:
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise ValueError("configuration must be a YAML mapping")
    return PlantConfig.model_validate(data)


def load_config(path: Path) -> PlantConfig:
    return parse_config(Path(path).read_text())
