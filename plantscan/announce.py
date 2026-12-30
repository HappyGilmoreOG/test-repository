"""Asks 'who is here?' the way phones look for a TV to cast to (mDNS and SSDP).

TVs, streaming boxes and iPhones answer this even when they ignore a ping.
"""

from __future__ import annotations

import re
import select
import socket
import struct
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from urllib.parse import urlsplit

MDNS = ("224.0.0.251", 5353)
SSDP = ("239.255.255.250", 1900)
SERVICES = ("_googlecast", "_androidtvremote2", "_amzn-wplay", "_viziocast", "_airplay", "_apple-mobdev2")
DIAL = "urn:dial-multiscreen-org:service:dial:1"  # "I can play what your phone sends me"


@dataclass
class Heard:
    services: set[str] = field(default_factory=set)
    names: dict[str, str] = field(default_factory=dict)  # service -> the device's own name
    facts: dict[str, str] = field(default_factory=dict)  # such as md=model, fn=friendly name
    pages: list[str] = field(default_factory=list)  # UPnP description addresses
    dial: bool = False


def mdns_query() -> bytes:
    questions = b"".join(bytes((len(s),)) + s.encode() + b"\x04_tcp\x05local\0" + struct.pack(">HH", 12, 1)
                         for s in SERVICES)
    return struct.pack(">HHHHHH", 0, 0, len(SERVICES), 0, 0, 0) + questions


def _name(data: bytes, pos: int) -> tuple[list[str], int]:
    labels, end = [], None
    for _ in range(64):  # a malicious packet may point in circles
        size = data[pos]
        if size & 0xC0 == 0xC0:
            end = end or pos + 2
            pos = struct.unpack_from(">H", data, pos)[0] & 0x3FFF
        elif size == 0:
            return labels, end or pos + 1
        else:
            labels.append(data[pos + 1:pos + 1 + size].decode("utf-8", "replace"))
            pos += 1 + size
    raise ValueError("bad name")


def read_mdns(data: bytes, heard: Heard) -> None:
    _, flags, questions, *others = struct.unpack_from(">HHHHHH", data)
    if not flags & 0x8000:
        return
    pos = 12
    for _ in range(questions):
        pos = _name(data, pos)[1] + 4
    for _ in range(sum(others)):
        owner, pos = _name(data, pos)
        kind, _, _, size = struct.unpack_from(">HHIH", data, pos)
        pos += 10
        service = next((s for s in owner if s in SERVICES), None)
        if service and kind == 12:
            instance = _name(data, pos)[0]
            heard.services.add(service)
            if instance and instance[0] != service:
                heard.names[service] = instance[0]
        elif service and kind == 16:
            heard.services.add(service)
            at = pos
            while at < pos + size:
                key, _, value = data[at + 1:at + 1 + data[at]].decode("utf-8", "replace").partition("=")
                heard.facts.setdefault(f"{service}.{key.lower()}", value)
                at += 1 + data[at]
        pos += size


def ssdp_query(what: str) -> bytes:
    return (f'M-SEARCH * HTTP/1.1\r\nHOST: {SSDP[0]}:{SSDP[1]}\r\nMAN: "ssdp:discover"\r\nMX: 2\r\n'
            f"ST: {what}\r\n\r\n").encode()


def read_ssdp(data: bytes, ip: str, heard: Heard) -> None:
    text = data.decode("utf-8", "replace")
    if not text.startswith("HTTP/1.1 200"):
        return
    heard.dial = heard.dial or DIAL in text
    location = re.search(r"^location:\s*(\S+)", text, re.I | re.M)
    if location and location[1] not in heard.pages and len(heard.pages) < 4:
        try:
            page = urlsplit(location[1])
            # Only ever open a page on the very device that answered.
            if page.scheme == "http" and page.hostname == ip:
                heard.pages.append(location[1])
        except ValueError:
            pass


def _read(data: bytes, ip: str, heard: Heard) -> None:
    try:
        if data[:5] == b"HTTP/":
            read_ssdp(data, ip, heard)
        else:
            read_mdns(data, heard)
    except (ValueError, IndexError, struct.error):
        pass  # not a proper answer


def ask(ip: str, seconds: float, heard: Heard, mdns: int = MDNS[1], ssdp: int = SSDP[1]) -> None:
    """The same questions put to one device. A firewall that drops answers to a
    broadcast lets these through."""
    socks = []
    try:
        for port, packets in ((mdns, [mdns_query()]), (ssdp, [ssdp_query("upnp:rootdevice"), ssdp_query(DIAL)])):
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            socks.append(sock)
            try:
                sock.connect((ip, port))  # only accept replies from this device
                for packet in packets:
                    sock.send(packet)
            except OSError:
                continue
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            for sock in select.select(socks, [], [], left)[0]:
                try:
                    _read(sock.recv(9000), ip, heard)
                except OSError:  # refused: this one will never answer
                    socks.remove(sock)
                    sock.close()
            if not socks:
                break
    finally:
        for sock in socks:
            sock.close()


def listen(addresses: Iterable[str], seconds: float = 4.0, stop=None, done=None) -> dict[str, Heard]:
    """Ask on each of this computer's own addresses; collect the answers by
    sender, for at least `seconds` and until `done` is set."""
    sockets = []
    found: dict[str, Heard] = {}
    try:
        for address in addresses:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sockets.append(sock)
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(address))
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
                sock.bind((address, 0))
            except OSError:
                sockets.pop().close()
        begin, sent = time.monotonic(), 0
        while sockets and not (stop and stop.is_set()):
            now = time.monotonic() - begin
            if now >= seconds and (done is None or done.is_set()):
                break
            if now >= sent * 2:  # again and again: Wi-Fi drops some, and TVs doze
                sent += 1
                for sock in sockets:
                    for target, packet in ((MDNS, mdns_query()), (SSDP, ssdp_query("upnp:rootdevice")),
                                           (SSDP, ssdp_query(DIAL))):
                        try:
                            sock.sendto(packet, target)
                        except OSError:
                            pass
            for sock in select.select(sockets, [], [], 0.2)[0]:
                try:
                    data, (ip, _) = sock.recvfrom(9000)
                except OSError:
                    continue
                _read(data, ip, found.setdefault(ip, Heard()))
    finally:
        for sock in sockets:
            sock.close()
    return found
