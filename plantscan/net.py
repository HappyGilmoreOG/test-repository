"""Address ranges, ping, the ARP table, and small socket helpers."""

from __future__ import annotations

import ctypes
import gzip
import ipaddress
import re
import socket
import subprocess
import sys
from functools import lru_cache
from importlib import resources

MAX_ADDRESSES = 4096
PRIVATE_MAC = "(randomized or virtual address)"
WINDOWS = sys.platform == "win32"
_NO_WINDOW = 0x08000000 if WINDOWS else 0


def parse_targets(text: str) -> list[str]:
    """'192.168.1.0/24, 10.0.0.5, 10.0.0.10-50, 10.0.0.1-10.0.1.20' -> addresses."""
    found: dict[int, None] = {}
    for part in filter(None, re.split(r"[,;\s]+", re.sub(r"\s*-\s*", "-", text.strip()))):
        try:
            if "/" in part:
                net = ipaddress.IPv4Network(part, strict=False)
                first, last = int(net[0]), int(net[-1])
                if net.prefixlen < 31:  # skip network and broadcast addresses
                    first, last = first + 1, last - 1
            elif "-" in part:
                a, b = part.split("-", 1)
                if "." not in b:
                    b = a.rsplit(".", 1)[0] + "." + b
                first, last = int(ipaddress.IPv4Address(a)), int(ipaddress.IPv4Address(b))
            else:
                first = last = int(ipaddress.IPv4Address(part))
        except ValueError:
            raise ValueError(f"'{part}' is not an address or range I understand.") from None
        if last < first:
            raise ValueError(f"'{part}' runs backwards.")
        if last - first >= MAX_ADDRESSES or len(found) + last - first >= MAX_ADDRESSES:
            raise ValueError(f"That is more than {MAX_ADDRESSES} addresses. Scan it in smaller pieces.")
        found.update(dict.fromkeys(range(first, last + 1)))
    if not found:
        raise ValueError("Enter an address range to scan.")
    return [str(ipaddress.IPv4Address(n)) for n in found]


def ping(ip: str) -> bool:
    cmd = ["ping", "-n", "1", "-w", "800", ip] if WINDOWS else ["ping", "-c", "1", "-W", "1", ip]
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=5, creationflags=_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return False
    # Windows returns success for "Destination host unreachable"; only a real
    # reply has a TTL.
    return out.returncode == 0 and b"ttl=" in out.stdout.lower()


def parse_arp(text: str) -> dict[str, str]:
    table = {}
    for line in text.splitlines():
        ip = re.search(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", line)
        mac = re.search(r"\b([0-9a-fA-F]{2}(?:[:-][0-9a-fA-F]{2}){5})\b", line)
        if ip and mac:
            value = mac[1].upper().replace("-", ":")
            # Ignore unanswered, broadcast and multicast entries.
            if value != "00:00:00:00:00:00" and not int(value[:2], 16) & 1:
                table[ip[1]] = value
    return table


def arp_table() -> dict[str, str]:
    try:
        if WINDOWS:
            out = subprocess.run(["arp", "-a"], capture_output=True, timeout=10,
                                 creationflags=_NO_WINDOW).stdout
            return parse_arp(out.decode("ascii", "replace"))
        with open("/proc/net/arp", encoding="ascii") as f:
            return parse_arp(f.read())
    except (OSError, subprocess.TimeoutExpired):
        return {}


def send_arp(ip: str) -> str | None:
    """Ask the local network directly who has this address. A device cannot
    refuse to answer, and Windows keeps asking for about 3 seconds, long enough
    for a sleeping phone. Returns the MAC, "" for nobody, or None when this
    cannot be asked (not on our network, or not on Windows)."""
    if not WINDOWS:
        return None
    mac, size = (ctypes.c_ubyte * 8)(), ctypes.c_ulong(8)
    number = ctypes.c_ulong(int.from_bytes(socket.inet_aton(ip), "little"))
    error = ctypes.windll.iphlpapi.SendARP(number, ctypes.c_ulong(0), mac, ctypes.byref(size))
    if error == 0 and size.value == 6:
        return ":".join(f"{b:02X}" for b in mac[:6])
    return "" if error in (31, 1168) else None  # nobody answered


@lru_cache(maxsize=1)
def _mac_vendors() -> dict[str, str]:
    raw = (resources.files("plantscan") / "data" / "mac_vendors.tsv.gz").read_bytes()
    lines = gzip.decompress(raw).decode("utf-8").splitlines()
    return dict(line.split("\t", 1) for line in lines if "\t" in line)


def mac_vendor(mac: str) -> str:
    digits = mac.replace(":", "").upper()
    if len(digits) != 12:
        return ""
    if int(digits[:2], 16) & 2:
        return PRIVATE_MAC
    return next((v for n in (9, 7, 6) if (v := _mac_vendors().get(digits[:n]))), "")


def tcp_state(ip: str, port: int, timeout: float) -> str:
    """'open', 'closed' (host is there but refuses) or 'silent'."""
    try:
        socket.create_connection((ip, port), timeout).close()
        return "open"
    except ConnectionRefusedError:
        return "closed"
    except OSError:
        return "silent"


def recv_exact(sock: socket.socket, count: int) -> bytes:
    data = b""
    while len(data) < count:
        chunk = sock.recv(count - len(data))
        if not chunk:
            raise ConnectionError("connection closed")
        data += chunk
    return data


def udp_ask(ip: str, port: int, payload: bytes, timeout: float) -> bytes:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        s.connect((ip, port))  # only accept replies from this device
        s.send(payload)
        return s.recv(65535)
