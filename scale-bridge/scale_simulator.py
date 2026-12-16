#!/usr/bin/env python3
"""
Scale simulator for testing and training, with no real scale needed.

It pretends to be an Ethernet scale: a bottle is put on, the weight settles, then the
bottle is taken off, over and over. It answers:
  MT-SICS commands  SI / S   ->  'S S     3966.2 g'   ('S D ...' while moving)
  SMA command       W        ->  '<LF> 1G      3966.2g  <CR>'  ('M' flag while moving)
or, with --continuous, it sends a weight line every 100 ms without being asked.

Run it:   double-click scale_simulator.py   (listens on 127.0.0.1:4001)
Then in the page set scale IP 127.0.0.1, port 4001.
"""

import argparse
import os
import sys
import random
import socket
import socketserver
import threading
import time

CYCLE = [("empty", 3.0), ("placing", 1.0), ("stable", 4.0), ("removing", 0.6)]


class FakeScale:
    def __init__(self, target_g, spread_g, unit):
        self.target, self.spread, self.unit = target_g, spread_g, unit
        self.t0 = time.time()
        self.bottle = self._new_bottle()
        self.lock = threading.Lock()
        self.cycle_no = 0

    def _new_bottle(self):
        return round(random.gauss(self.target, self.spread), 1)

    def reading(self):
        """Return (weight_in_unit, moving)."""
        with self.lock:
            total = sum(d for _, d in CYCLE)
            t = (time.time() - self.t0) % total
            n = int((time.time() - self.t0) // total)
            if n != self.cycle_no:
                self.cycle_no, self.bottle = n, self._new_bottle()
            for phase, dur in CYCLE:
                if t < dur:
                    break
                t -= dur
            if phase == "empty":
                g, moving = 0.0, False
            elif phase == "placing":
                g, moving = self.bottle * min(1, t / dur * 1.3) + random.uniform(-20, 20), True
            elif phase == "stable":
                g, moving = self.bottle, False
            else:
                g, moving = self.bottle * (1 - t / dur), True
        g = max(g, 0.0)
        if self.unit == "lb":
            return round(g / 453.59237, 3), moving
        if self.unit == "kg":
            return round(g / 1000, 4), moving
        return round(g, 1), moving

    def fmt(self, v):
        return f"{v:.3f}" if self.unit in ("lb", "kg") else f"{v:.1f}"


def make_handler(scale, continuous):
    class H(socketserver.BaseRequestHandler):
        def handle(self):
            peer = "%s:%s" % self.client_address
            print(f"client connected {peer}")
            sock = self.request
            try:
                if continuous:
                    while True:
                        v, moving = scale.reading()
                        sock.sendall(f"{scale.fmt(v):>10} {scale.unit}\r\n".encode())
                        time.sleep(0.1)
                buf = b""
                while True:
                    d = sock.recv(1024)
                    if not d:
                        break
                    buf += d
                    while True:
                        idx = min([i for i in (buf.find(b"\r"), buf.find(b"\n")) if i >= 0], default=-1)
                        if idx < 0:
                            break
                        cmd, buf = buf[:idx].decode(errors="replace").strip(), buf[idx + 1:]
                        if not cmd:
                            continue
                        v, moving = scale.reading()
                        up = cmd.upper()
                        if up in ("SI", "S"):
                            if up == "S" and moving:
                                reply = "S I"          # real scales wait; we say busy
                            else:
                                reply = f"S {'D' if moving else 'S'} {scale.fmt(v):>10} {scale.unit}"
                            sock.sendall((reply + "\r\n").encode())
                        elif up == "W":
                            status = "Z" if v == 0 else " "
                            unit = scale.unit.ljust(3)[:3]
                            reply = f"\n{status}1G{'M' if moving else ' '} {scale.fmt(v):>10}{unit}\r"
                            sock.sendall(reply.encode())
                        else:
                            sock.sendall(b"ES\r\n")
            except (ConnectionError, OSError):
                pass
            print(f"client disconnected {peer}")
    return H


def main():
    ap = argparse.ArgumentParser(description="Pretend Ethernet scale for testing.")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=4001)
    ap.add_argument("--continuous", action="store_true", help="stream weights instead of answering commands")
    ap.add_argument("--target", type=float, default=3968.0, help="average filled-bottle weight in grams")
    ap.add_argument("--spread", type=float, default=8.0, help="standard deviation in grams")
    ap.add_argument("--unit", choices=["g", "kg", "lb"], default="g")
    a = ap.parse_args()
    scale = FakeScale(a.target, a.spread, a.unit)
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    try:
        srv = socketserver.ThreadingTCPServer((a.host, a.port), make_handler(scale, a.continuous))
    except OSError as e:
        print(f"Could not start on port {a.port}: {e}\nIs the simulator already running?")
        sys.exit(1)
    srv.daemon_threads = True
    print(f"Simulated scale on {a.host}:{a.port} ({'continuous' if a.continuous else 'MT-SICS + SMA commands'}, {a.unit})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


def _pause_on_windows():
    """When started by double-clicking, Windows closes the window as soon as the
    program ends. Wait for Enter so any message can be read first."""
    if os.name == "nt":
        try:
            input("\nPress Enter to close this window...")
        except (EOFError, KeyboardInterrupt):
            pass


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        _pause_on_windows()
        raise
    except Exception:
        import traceback
        traceback.print_exc()
        _pause_on_windows()
        sys.exit(1)
