"""Saved loop setups, so tags only have to be picked once per controller.

Stored as JSON in ``~/.logix_autotuner/loops.json`` (override the folder with
the ``LOGIX_AUTOTUNER_HOME`` environment variable). Layout::

    {
      "<controller key>": {
        "custom": {"<loop name>": {...CustomLoopSpec...}},
        "gain_overrides": {"<PIDE/PID tag>": {...gain store spec...}}
      }
    }

The controller key is e.g. ``logix:192.168.1.10/0`` or ``simulator``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .logix import CustomLoopSpec


def _path() -> Path:
    home = os.environ.get("LOGIX_AUTOTUNER_HOME")
    folder = Path(home) if home else Path.home() / ".logix_autotuner"
    return folder / "loops.json"


def _load_all() -> dict:
    p = _path()
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_all(data: dict) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(p)  # atomic: never leaves a half-written file


def _section(data: dict, key: str) -> dict:
    sec = data.setdefault(key, {})
    sec.setdefault("custom", {})
    sec.setdefault("gain_overrides", {})
    return sec


def custom_loops(key: str) -> dict[str, CustomLoopSpec]:
    sec = _load_all().get(key, {}).get("custom", {})
    out = {}
    for name, d in sec.items():
        try:
            out[name] = CustomLoopSpec.from_dict(d)
        except TypeError:
            continue  # skip a damaged entry rather than failing to start
    return out


def save_custom_loop(key: str, spec: CustomLoopSpec, old_name: str | None = None) -> None:
    data = _load_all()
    sec = _section(data, key)
    if old_name and old_name != spec.name:
        sec["custom"].pop(old_name, None)
    sec["custom"][spec.name] = spec.to_dict()
    _save_all(data)


def delete_custom_loop(key: str, name: str) -> None:
    data = _load_all()
    _section(data, key)["custom"].pop(name, None)
    _save_all(data)


def gain_override(key: str, tag: str) -> dict | None:
    return _load_all().get(key, {}).get("gain_overrides", {}).get(tag)


def save_gain_override(key: str, tag: str, spec: dict | None) -> None:
    """Save where a PIDE/PID loop's gains are written (None = back to native)."""
    data = _load_all()
    sec = _section(data, key)
    if spec is None or (spec.get("kind") == "native" and spec.get("tag") == tag):
        sec["gain_overrides"].pop(tag, None)
    else:
        sec["gain_overrides"][tag] = spec
    _save_all(data)
