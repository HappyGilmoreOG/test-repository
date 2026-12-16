"""PLC drivers. Every driver is read-only: the dashboards never write to a PLC."""
from ..config import Connection
from .base import Driver, DriverError


def make_driver(conn: Connection, tags: list[str], profile: dict | None = None) -> Driver:
    if conn.type == "ab_logix":
        from .ab import LogixReader
        return LogixReader(conn)
    if conn.type == "ab_slc":
        from .ab import SLCReader
        return SLCReader(conn)
    if conn.type == "simulator":
        from .simulator import Simulator
        return Simulator(conn, tags, profile)
    raise ValueError(f"unknown connection type {conn.type}")


__all__ = ["Driver", "DriverError", "make_driver"]
