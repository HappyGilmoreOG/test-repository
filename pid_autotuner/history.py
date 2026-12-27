"""Tuning history: one entry each time gains are written to a controller.

Stored as JSON in ``~/.logix_autotuner/history.json`` (same folder as the
saved loop setups; override with ``LOGIX_AUTOTUNER_HOME``), newest last, at
most :data:`MAX_ENTRIES`. An entry looks like::

    {
      "time": "2026-12-27T14:05:09",
      "action": "tuned",                 # or "restored" (original gains put back)
      "controller": "logix:192.168.1.10/0",
      "controller_desc": "192.168.1.10/0 (1769-L33ER ...)",
      "loop": "TIC_730_Glycol_Cooler",   # loop id: tag, or custom:<name>
      "instruction": "PIDE",
      "gains_location": "PIDE instruction ... (independent gains)",
      "test": "relay",                   # or "step"; None for a restore
      "method": "Lambda (PI)",           # tuning picked in the table, if any
      "model": {"K": 0.69, "tau_s": 7.8, "theta_s": 20.0},
      "before": {"Kc": 0.4, "Ti": 48.0, "Td": 0.0},   # standard form, seconds
      "after": {"Kc": 0.19, "Ti": 7.8, "Td": 0.0},
      "before_values": {"<tag>": value, ...},        # what was in the controller
      "after_values": {"<tag>": value, ...}          # what was written
    }
"""

from __future__ import annotations

import json
import math
import os
from datetime import datetime
from pathlib import Path

MAX_ENTRIES = 500


def _path() -> Path:
    home = os.environ.get("LOGIX_AUTOTUNER_HOME")
    folder = Path(home) if home else Path.home() / ".logix_autotuner"
    return folder / "history.json"


def _clean(v):
    """JSON has no infinity: an 'off' integral time (inf) is stored as None."""
    if isinstance(v, float) and (math.isinf(v) or math.isnan(v)):
        return None
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items()}
    return v


def entries() -> list[dict]:
    """All entries, newest first. A missing or damaged file gives []."""
    p = _path()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [e for e in reversed(data) if isinstance(e, dict)]


def add(entry: dict) -> dict:
    """Append an entry (``time`` is filled in if missing) and return it."""
    e = _clean(dict(entry))
    e.setdefault("time", datetime.now().isoformat(timespec="seconds"))
    data = list(reversed(entries()))
    data.append(e)
    data = data[-MAX_ENTRIES:]
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(p)
    return e


def clear() -> None:
    try:
        _path().unlink()
    except FileNotFoundError:
        pass


def gains_dict(g) -> dict:
    """PIDGains -> {"Kc", "Ti", "Td"} (Ti None = integral off)."""
    return _clean({"Kc": g.Kc, "Ti": g.Ti, "Td": g.Td})


def describe_gains(d: dict | None) -> str:
    if not d:
        return "?"
    ti = d.get("Ti")
    ti_s = "off" if ti is None else f"{ti:.3g} s"
    out = f"Kc {d.get('Kc', float('nan')):.3g}, Ti {ti_s}"
    if d.get("Td"):
        out += f", Td {d['Td']:.3g} s"
    return out


def controller_name(e: dict) -> str:
    key = e.get("controller", "")
    if key == "simulator":
        return "Simulator"
    return key.split(":", 1)[1] if key.startswith("logix:") else key
