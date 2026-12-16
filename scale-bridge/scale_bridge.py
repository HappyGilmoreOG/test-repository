#!/usr/bin/env python3
"""
Scale Bridge for Bottle Fill Checks
===================================

Web browsers cannot open a raw TCP connection to an Ethernet scale, so this small
program sits in between: it talks to the scale over TCP and offers the readings to
the Bottle Fill Checks page as plain HTTP on this computer.

All scale settings (IP address, port, protocol, command ...) are entered in the
page under "Products & settings > Scale connection". The page sends them here and
they are saved next to this file in scale_bridge_config.json.

Run it:      double-click scale_bridge.py   (or: python scale_bridge.py)
Options:     python scale_bridge.py --help

Only the Python standard library is used (Python 3.8 or newer), so there is nothing
else to install.
"""

import argparse
import json
import os
import re
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

VERSION = "1.0"
HERE = os.path.dirname(os.path.abspath(sys.argv[0] if getattr(sys, "frozen", False) else __file__))
CONFIG_PATH = os.path.join(HERE, "scale_bridge_config.json")

TERMINATORS = {"CR": b"\r", "LF": b"\n", "CRLF": b"\r\n", "NONE": b""}
PROTOCOLS = ("mt-sics", "sma", "continuous", "custom")

DEFAULT_CONFIG = {
    "host": "",                 # scale IP address
    "port": 4001,               # scale TCP port
    "protocol": "mt-sics",      # mt-sics | sma | continuous | custom
    "command": "SI",            # command that asks for a weight (request protocols)
    "terminator": "CRLF",       # line ending sent after the command
    "timeout_ms": 1500,         # how long to wait for an answer
    "value_regex": "",          # optional: regex whose group 1 is the weight
    "stable_regex": "",         # optional: regex that matches only stable readings
    "stable_ms": 800,           # continuous output: weight must hold this long to count as stable
}

UNIT_ALIASES = {"g": "g", "kg": "kg", "lb": "lb", "lbs": "lb", "oz": "oz"}
NUM_UNIT_RE = re.compile(r"([-+]?\s*\d+(?:\.\d+)?)\s*(kg|g|lbs?|oz)\b", re.I)
NUM_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")


# --------------------------------------------------------------------------- config
def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg.update({k: v for k, v in json.load(f).items() if k in DEFAULT_CONFIG})
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except OSError as e:
        print(f"Warning: could not save config: {e}")


def validate_config(data):
    """Return (config, error)."""
    if not isinstance(data, dict):
        return None, "Config must be a JSON object."
    cfg = dict(DEFAULT_CONFIG)
    cfg.update({k: v for k, v in data.items() if k in DEFAULT_CONFIG})
    cfg["host"] = str(cfg["host"]).strip()
    if not cfg["host"]:
        return None, "Enter the scale's IP address."
    if not re.fullmatch(r"[A-Za-z0-9.\-:]+", cfg["host"]):
        return None, "The scale address contains invalid characters."
    try:
        cfg["port"] = int(cfg["port"])
        cfg["timeout_ms"] = int(cfg["timeout_ms"])
        cfg["stable_ms"] = int(cfg["stable_ms"])
    except (TypeError, ValueError):
        return None, "Port, timeout and stable time must be whole numbers."
    if not 1 <= cfg["port"] <= 65535:
        return None, "Port must be between 1 and 65535."
    if not 100 <= cfg["timeout_ms"] <= 15000:
        return None, "Timeout must be between 100 and 15000 ms."
    if not 100 <= cfg["stable_ms"] <= 10000:
        return None, "Stable time must be between 100 and 10000 ms."
    if cfg["protocol"] not in PROTOCOLS:
        return None, "Unknown protocol."
    if cfg["terminator"] not in TERMINATORS:
        return None, "Unknown line ending."
    cfg["command"] = str(cfg["command"])
    for key in ("value_regex", "stable_regex"):
        cfg[key] = str(cfg[key] or "")
        if cfg[key]:
            try:
                rx = re.compile(cfg[key])
            except re.error as e:
                return None, f"{key.replace('_', ' ')} is not a valid pattern: {e}"
            if key == "value_regex" and rx.groups < 1:
                return None, "The value pattern needs a group in ( ) around the number."
    return cfg, None


# --------------------------------------------------------------------------- parsing
def norm_unit(u):
    return UNIT_ALIASES.get((u or "").strip().lower()) if u else None


def to_float(s):
    return float(s.replace(" ", ""))


def parse_mt_sics(line):
    """Mettler Toledo MT-SICS:  'S S     123.45 g'  (S D = dynamic / moving)."""
    t = line.strip().split()
    if not t:
        return {"error": "Empty reply"}
    if t[0] in ("ES", "ET", "EL"):
        return {"error": {"ES": "Scale did not understand the command (ES). Check the command.",
                          "ET": "Transmission error (ET).",
                          "EL": "Logical error (EL): the scale cannot run this command now."}[t[0]]}
    if t[0] in ("S", "SI") and len(t) >= 2:
        if t[1] == "I":
            return {"error": "Scale busy (S I). Try again, or use SI instead of S."}
        if t[1] == "+":
            return {"error": "Scale overload (S +)."}
        if t[1] == "-":
            return {"error": "Scale underload (S -)."}
        if t[1] in ("S", "D") and len(t) >= 3:
            try:
                return {"value": to_float(t[2]), "unit": norm_unit(t[3] if len(t) > 3 else None),
                        "stable": t[1] == "S"}
            except ValueError:
                pass
    return {"error": "Could not read an MT-SICS weight from the reply."}


def parse_sma(line):
    """SMA standard (Rice Lake, Cardinal, Avery and others):
       <LF><status><range><gross/net><motion><reserved><weight><unit><CR>"""
    s = line.strip("\r\n")
    if len(s) >= 6 and s[2].upper() in "GTN":
        status, motion = s[0], s[3]
        if status == "E":
            return {"error": "Scale reports an error (status E)."}
        if status == "O":
            return {"error": "Scale overload (status O)."}
        if status == "U":
            return {"error": "Scale underload (status U)."}
        m = re.search(r"([-+]?\s*\d+(?:\.\d+)?)\s*([A-Za-z]*)", s[5:])
        if m:
            return {"value": to_float(m.group(1)), "unit": norm_unit(m.group(2)),
                    "stable": motion.upper() != "M"}
    return parse_generic(line, None)


def parse_generic(line, cfg):
    value, unit = None, None
    rx = (cfg or {}).get("value_regex")
    if rx:
        m = re.search(rx, line)
        if m:
            try:
                value = to_float(m.group(1))
            except (ValueError, IndexError):
                pass
            if m.re.groups >= 2:
                unit = norm_unit(m.group(2))
    else:
        m = NUM_UNIT_RE.search(line)
        if m:
            value, unit = to_float(m.group(1)), norm_unit(m.group(2))
        else:
            nums = NUM_RE.findall(line)
            if nums:
                value = float(nums[-1])
    if value is None:
        return {"error": "No number found in the scale's reply. Set a value pattern under Advanced."}
    stable = None
    srx = (cfg or {}).get("stable_regex")
    if srx:
        stable = bool(re.search(srx, line))
    return {"value": value, "unit": unit, "stable": stable}


def parse_reply(line, cfg):
    if cfg["protocol"] == "mt-sics" and not cfg["value_regex"]:
        r = parse_mt_sics(line)
    elif cfg["protocol"] == "sma" and not cfg["value_regex"]:
        r = parse_sma(line)
    else:
        r = parse_generic(line, cfg)
    if cfg["stable_regex"] and "value" in r:
        r["stable"] = bool(re.search(cfg["stable_regex"], line))
    return r


# --------------------------------------------------------------------------- scale link
class ScaleLink:
    def __init__(self):
        self.lock = threading.RLock()
        self.cfg = load_config()
        self.sock = None
        self.key = None
        self.buf = b""
        self.last_error = None
        self.cont_stop = threading.Event()
        self.cont_thread = None
        self.latest = None          # continuous mode: last reading dict
        self.history = []           # continuous mode: [(time, value)]
        self._start_continuous_if_needed()

    # ---- configuration
    def configure(self, cfg):
        self._stop_continuous()
        with self.lock:
            self.cfg = cfg
            self._close()
            self.last_error = None
        save_config(cfg)
        self._start_continuous_if_needed()

    def _start_continuous_if_needed(self):
        if self.cfg["protocol"] == "continuous" and self.cfg["host"]:
            self.cont_stop.clear()
            self.latest, self.history = None, []
            self.cont_thread = threading.Thread(target=self._continuous_loop, daemon=True)
            self.cont_thread.start()

    def _stop_continuous(self):
        if self.cont_thread:
            self.cont_stop.set()
            with self.lock:
                self._close()
            self.cont_thread.join(timeout=3)
            self.cont_thread = None

    # ---- socket helpers
    def _timeout(self):
        return self.cfg["timeout_ms"] / 1000.0

    def _connect(self):
        key = (self.cfg["host"], self.cfg["port"])
        if self.sock and self.key == key:
            return
        self._close()
        if not self.cfg["host"]:
            raise ConnectionError("No scale address set. Enter it in the page's Scale connection settings.")
        try:
            s = socket.create_connection(key, timeout=self._timeout())
        except socket.timeout:
            raise ConnectionError(f"Could not reach the scale at {key[0]}:{key[1]} (timed out). "
                                  "Check the IP address, port, cable and network.")
        except OSError as e:
            raise ConnectionError(f"Could not connect to the scale at {key[0]}:{key[1]}: {e.strerror or e}")
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock, self.key, self.buf = s, key, b""

    def _close(self):
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock, self.key, self.buf = None, None, b""

    def _drain(self):
        """Throw away anything the scale sent that we did not ask for."""
        self.buf = b""
        self.sock.setblocking(False)
        try:
            while True:
                d = self.sock.recv(4096)
                if not d:
                    raise ConnectionError("Scale closed the connection")
        except (BlockingIOError, InterruptedError):
            pass
        finally:
            self.sock.setblocking(True)

    def _read_line(self, deadline):
        while True:
            self.buf = self.buf.lstrip(b"\r\n\x00")
            m = re.search(rb"[\r\n]", self.buf)
            if m:
                line, self.buf = self.buf[:m.start()], self.buf[m.end():]
                return line.decode("latin-1")
            remaining = deadline - time.time()
            if remaining <= 0:
                raise TimeoutError("No reply from the scale in time. Check the protocol, command and line ending.")
            self.sock.settimeout(remaining)
            try:
                chunk = self.sock.recv(4096)
            except socket.timeout:
                raise TimeoutError("No reply from the scale in time. Check the protocol, command and line ending.")
            if not chunk:
                raise ConnectionError("The scale closed the connection.")
            self.buf += chunk

    # ---- request / response protocols
    def request(self, command):
        with self.lock:
            for attempt in (1, 2):
                try:
                    self._connect()
                    self._drain()
                    self.sock.sendall(command.encode("latin-1") + TERMINATORS[self.cfg["terminator"]])
                    line = self._read_line(time.time() + self._timeout())
                    self.last_error = None
                    return line
                except TimeoutError as e:
                    self._close()
                    self.last_error = str(e)
                    raise
                except (OSError, ConnectionError) as e:
                    self._close()
                    if attempt == 2:
                        self.last_error = str(e)
                        raise ConnectionError(str(e))
                    # a kept-open connection may have gone stale: reconnect once

    # ---- continuous output protocol
    def _continuous_loop(self):
        while not self.cont_stop.is_set():
            try:
                with self.lock:
                    self._connect()
                line = self._read_line(time.time() + max(self._timeout(), 2.0))
                r = parse_reply(line, self.cfg)
                now = time.time()
                r["raw"], r["ts"] = line, now
                if "value" in r:
                    self.history.append((now, r["value"]))
                    window = self.cfg["stable_ms"] / 1000.0
                    self.history = [(t, v) for t, v in self.history if now - t <= max(window * 2, 2.0)]
                    if r.get("stable") is None:
                        recent = [v for t, v in self.history if now - t <= window]
                        held = self.history and now - self.history[0][0] >= window
                        r["stable"] = bool(held and len(recent) >= 3 and max(recent) - min(recent) < 1e-9)
                self.latest = r
                self.last_error = None
            except Exception as e:  # keep running whatever happens; report it to the page
                self.last_error = str(e)
                with self.lock:
                    self._close()
                self.cont_stop.wait(1.0)

    # ---- public
    def read_weight(self):
        cfg = self.cfg
        if cfg["protocol"] == "continuous":
            r = self.latest
            if not r or time.time() - r["ts"] > max(2.0, cfg["timeout_ms"] / 1000.0 * 2):
                return {"ok": False, "error": self.last_error or "No data received from the scale yet. "
                        "Is the scale set to continuous output on this port?",
                        "raw": r["raw"] if r else None}
            out = dict(r)
        else:
            line = self.request(cfg["command"])
            out = parse_reply(line, cfg)
            out["raw"], out["ts"] = line, time.time()
        if "error" in out:
            return {"ok": False, "error": out["error"], "raw": out.get("raw")}
        out["ok"] = True
        return out

    def raw(self, command):
        if self.cfg["protocol"] == "continuous":
            r = self.latest
            return {"ok": bool(r), "raw": r["raw"] if r else None,
                    "note": "Continuous mode: showing the latest line the scale sent (commands are not sent)."}
        return {"ok": True, "raw": self.request(command)}


# --------------------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "ScaleBridge/" + VERSION
    link = None
    allowed_origins = set()

    def log_message(self, fmt, *args):
        if self.server.verbose:
            super().log_message(fmt, *args)

    def _origin_ok(self):
        origin = self.headers.get("Origin")
        if origin is None or origin == "null":      # local tools / page opened from a file
            return True
        if origin in self.allowed_origins:
            return True
        host = urlparse(origin).hostname or ""
        return host in ("localhost", "127.0.0.1", "::1")

    def _send(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        origin = self.headers.get("Origin")
        if origin and self._origin_ok():
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 100_000:
            raise ValueError("Request too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def do_OPTIONS(self):
        self.send_response(204)
        if self._origin_ok():
            self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin") or "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Vary", "Origin")
        self.end_headers()

    def do_GET(self):
        if not self._origin_ok():
            return self._send(403, {"ok": False, "error": "This web page is not allowed to use the scale bridge."})
        path = urlparse(self.path).path
        if path == "/status":
            link = self.link
            return self._send(200, {"ok": True, "version": VERSION, "config": link.cfg,
                                    "last_error": link.last_error, "config_file": CONFIG_PATH})
        if path == "/weight":
            try:
                return self._send(200, self.link.read_weight())
            except (TimeoutError, ConnectionError, OSError) as e:
                return self._send(200, {"ok": False, "error": str(e)})
        if path == "/":
            return self._send(200, {"ok": True, "service": "Scale bridge for Bottle Fill Checks",
                                    "version": VERSION, "endpoints": ["/status", "/weight", "/config (POST)", "/raw (POST)"]})
        return self._send(404, {"ok": False, "error": "Not found"})

    def do_POST(self):
        if not self._origin_ok():
            return self._send(403, {"ok": False, "error": "This web page is not allowed to use the scale bridge."})
        path = urlparse(self.path).path
        try:
            data = self._body()
        except ValueError as e:
            return self._send(400, {"ok": False, "error": f"Bad request: {e}"})
        if path == "/config":
            cfg, err = validate_config(data)
            if err:
                return self._send(400, {"ok": False, "error": err})
            self.link.configure(cfg)
            print(f"Settings updated: {cfg['protocol']} scale at {cfg['host']}:{cfg['port']}")
            return self._send(200, {"ok": True, "config": cfg})
        if path == "/raw":
            cmd = str(data.get("command", ""))
            if len(cmd) > 200:
                return self._send(400, {"ok": False, "error": "Command too long."})
            try:
                return self._send(200, self.link.raw(cmd))
            except (TimeoutError, ConnectionError, OSError) as e:
                return self._send(200, {"ok": False, "error": str(e)})
        return self._send(404, {"ok": False, "error": "Not found"})


def main():
    ap = argparse.ArgumentParser(description="Bridge between an Ethernet scale and the Bottle Fill Checks page.")
    ap.add_argument("--listen-port", type=int, default=8765, help="HTTP port the page connects to (default 8765)")
    ap.add_argument("--listen-host", default="127.0.0.1",
                    help="Address to listen on (default 127.0.0.1 = this computer only)")
    ap.add_argument("--allow-origin", action="append", default=[],
                    help="Extra web origin allowed to use the bridge, e.g. http://qa-server:8080 (repeatable)")
    ap.add_argument("--verbose", action="store_true", help="Log every HTTP request")
    args = ap.parse_args()

    Handler.link = ScaleLink()
    Handler.allowed_origins = set(args.allow_origin)
    try:
        srv = ThreadingHTTPServer((args.listen_host, args.listen_port), Handler)
    except OSError as e:
        print(f"Could not start on port {args.listen_port}: {e}\n"
              "Is the bridge already running? Close the other window or use --listen-port.")
        sys.exit(1)
    srv.verbose = args.verbose
    srv.daemon_threads = True
    cfg = Handler.link.cfg
    print("=" * 64)
    print(f" Scale bridge {VERSION} running at http://{args.listen_host}:{args.listen_port}")
    print(f" Scale: {cfg['host'] or '(not set yet)'}:{cfg['port']}  protocol: {cfg['protocol']}")
    print(" Leave this window open while weighing. Press Ctrl+C to stop.")
    print(" Settings are entered in the page: Products & settings > Scale connection")
    print("=" * 64)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping.")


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
