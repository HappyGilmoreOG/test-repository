"""Saved scans: one readable JSON file each, so they can be copied and shared."""

from __future__ import annotations

import ipaddress
import json
import os
import re
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from pathlib import Path

from .model import Device, clean

SUFFIX = ".plantscan.json"
_TEXT_FIELDS = [f.name for f in fields(Device) if f.name not in ("ip", "details", "ot_identified")]


@dataclass
class SavedScan:
    range: str
    taken: str  # local time, "2026-01-31 14:05"
    devices: list[Device]


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def file_name(name: str) -> str:
    """A name the user typed, as a file name Windows accepts."""
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", name).strip(" .")[:80].strip(" .")
    if not safe:
        raise ValueError("Enter a name for the scan.")
    if re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", safe, re.I):
        safe = "_" + safe
    return safe + SUFFIX


def save(path: Path, scan: SavedScan) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"format": 1, "range": scan.range, "taken": scan.taken, "devices": [asdict(d) for d in scan.devices]}
    # Write beside it, then swap, so a crash cannot ruin an existing scan.
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def load(path: Path) -> SavedScan:
    """Checks everything: the file may have come from somebody else."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["format"] != 1:
            raise ValueError("newer format")
        devices = []
        for entry in data["devices"]:
            dev = Device(str(ipaddress.IPv4Address(entry["ip"])))
            for field in _TEXT_FIELDS:
                setattr(dev, field, clean(str(entry.get(field, ""))))
            for label, value in entry.get("details", []):
                dev.add(clean(str(label)), value)
            devices.append(dev)
        return SavedScan(clean(str(data["range"])), clean(str(data["taken"])), devices)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError("This is not a saved scan, or it is damaged.") from None


def saved(folder: Path) -> list[Path]:
    return sorted(folder.glob("*" + SUFFIX), key=lambda p: p.name.lower()) if folder.is_dir() else []
