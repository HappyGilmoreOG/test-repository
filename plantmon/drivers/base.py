from __future__ import annotations

from typing import Any


class DriverError(Exception):
    pass


class Driver:
    """Reads a batch of tags. Returns {tag: value}; a tag that failed maps to None.
    Raises DriverError when the PLC cannot be reached at all."""

    def read(self, tags: list[str]) -> dict[str, Any]:  # pragma: no cover - interface
        raise NotImplementedError

    def close(self) -> None:
        pass
