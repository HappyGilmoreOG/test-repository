"""Command line:

  plantmon plant --config config/plant.yaml --db data/plant.db --port 8080
  plantmon corporate --db data/corporate.db --port 8090
  plantmon check-config config/plant.yaml
  plantmon gui                      (desktop control panel; also installed as "plantmon-gui")
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path


def main(argv=None):
    ap = argparse.ArgumentParser(prog="plantmon", description="Plant OEE, downtime and production monitoring")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("plant", help="run a plant's collector and dashboards")
    p.add_argument("--config", default=os.environ.get("PLANTMON_CONFIG", "config/plant.yaml"))
    p.add_argument("--db", default=os.environ.get("PLANTMON_DB", "data/plant.db"))
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=int(os.environ.get("PLANTMON_PORT", 8080)))

    c = sub.add_parser("corporate", help="run the corporate overview server")
    c.add_argument("--db", default=os.environ.get("PLANTMON_DB", "data/corporate.db"))
    c.add_argument("--host", default="0.0.0.0")
    c.add_argument("--port", type=int, default=int(os.environ.get("PLANTMON_PORT", 8090)))

    k = sub.add_parser("check-config", help="validate a plant configuration file")
    k.add_argument("config")

    sub.add_parser("gui", help="open the desktop control panel (start/stop, addresses, log)")

    d = sub.add_parser("seed-demo", help="fill a demo database with simulated history (simulator machines only)")
    d.add_argument("--config", default="config/demo-plant.yaml")
    d.add_argument("--db", default="data/demo.db")
    d.add_argument("--days", type=int, default=7)

    for s in (p, c):
        s.add_argument("--secure-cookies", action="store_true",
                       default=os.environ.get("PLANTMON_SECURE_COOKIES") == "1",
                       help="mark session cookies Secure (use when served over HTTPS)")
        s.add_argument("--log-level", default=os.environ.get("PLANTMON_LOG_LEVEL", "INFO"))

    a = ap.parse_args(argv)

    if a.cmd == "gui":
        from .launcher import main as gui_main

        gui_main([])
        return 0

    if a.cmd == "check-config":
        from .config import load_config

        try:
            cfg = load_config(Path(a.config))
        except Exception as e:
            print(f"INVALID: {e}")
            return 1
        print(f"OK: {cfg.plant_name}: {len(cfg.connections)} connection(s), {len(cfg.equipment)} machine(s)")
        return 0

    if a.cmd == "seed-demo":
        from .config import load_config
        from .db import PLANT_SCHEMA, Database
        from .drivers.simulator import seed_history

        cfg = load_config(Path(a.config))
        n = seed_history(cfg, Database(Path(a.db), PLANT_SCHEMA), a.days)
        print(f"Seeded {a.days} day(s) of simulated history ({n} samples) into {a.db}")
        return 0

    logging.basicConfig(level=a.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if os.environ.get("PLANTMON_EXIT_WITH_PARENT") == "1":
        _exit_with_parent()
    import uvicorn

    admin_pw = os.environ.get("PLANTMON_ADMIN_PASSWORD")
    if a.cmd == "plant":
        from .plant_app import create_plant_app

        app = create_plant_app(Path(a.config), Path(a.db), admin_pw, secure_cookies=a.secure_cookies, port=a.port)
    else:
        from .corporate_app import create_corporate_app

        app = create_corporate_app(Path(a.db), admin_pw, secure_cookies=a.secure_cookies)
    uvicorn.run(app, host=a.host, port=a.port, log_level=a.log_level.lower())
    return 0


def _exit_with_parent():
    """Started by the control panel: stop when the panel goes away. The panel holds our stdin open;
    when it exits for any reason the pipe closes, the read below returns, and we stop."""
    import threading

    def watch():
        try:
            while sys.stdin.read(1024):
                pass
        except Exception:
            pass
        logging.getLogger("plantmon").warning("Control panel closed: stopping.")
        os._exit(0)  # data is saved every poll; an open stop is closed properly at the next start

    if sys.stdin is not None:
        threading.Thread(target=watch, daemon=True, name="parent-watch").start()


if __name__ == "__main__":
    sys.exit(main())
