"""What we know about one device."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

PLC = "PLC"
SERVER = "Server"
WINDOWS = "Windows computer"
UNKNOWN = "Unknown"


def clean(text: str) -> str:
    """Device-supplied text, made safe to show on one line."""
    return re.sub(r"\s+", " ", re.sub(r"[^\x20-\x7e\u00a0-\uffff]", " ", text)).strip()[:200]


@dataclass
class Device:
    ip: str
    kind: str = UNKNOWN
    name: str = ""
    model: str = ""
    project: str = ""
    vendor: str = ""
    firmware: str = ""
    serial: str = ""
    mac: str = ""
    mac_vendor: str = ""
    # The device told us its model over an industrial protocol. Office-type
    # probes are then skipped: small PLCs have few connections to spare.
    ot_identified: bool = False
    details: list[tuple[str, str]] = field(default_factory=list)

    def add(self, label: str, value: object) -> None:
        value = clean(str(value))
        if value and (label, value) not in self.details:
            self.details.append((label, value))

    def fill(self, **values: str) -> None:
        """Set only the fields that are still empty."""
        for key, value in values.items():
            value = clean(value or "")
            if value and getattr(self, key) in ("", UNKNOWN):
                setattr(self, key, value)
