"""Runs a scan: find what is alive, then ask each device what it is."""

from __future__ import annotations

import copy
import threading
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass

from . import announce, industrial, net, office
from .model import UNKNOWN, Device

# Tried only when ping and ARP find nothing, for devices behind a router that
# blocks ping.
WAKE_PORTS = (44818, 502, 102, 445, 3389, 80)


@dataclass
class Options:
    workers: int = 32
    timeout: float = 1.0
    snmp_community: str = "public"
    # This computer's own addresses on the networks being scanned.
    own_addresses: tuple[str, ...] = ()


def identify(dev: Device, options: Options, heard: announce.Heard | None = None) -> Device:
    """One device, one question at a time, industrial protocols first."""
    try:
        industrial.probe(dev, options.timeout)
    except Exception as err:  # noqa: BLE001 - a malformed reply must not end the scan
        dev.add("Note", f"Unreadable reply ({type(err).__name__})")
    office.dns_name(dev)
    if not dev.ot_identified or dev.kind == "HMI":
        office.probe(dev, options.timeout, options.snmp_community, heard)
    elif dev.kind == "Network switch" and options.snmp_community:
        try:
            office.snmp(dev, options.timeout, options.snmp_community)
        except Exception:  # noqa: BLE001, S110
            pass
    if dev.mac and not dev.mac_vendor:
        dev.mac_vendor = net.mac_vendor(dev.mac)
    office.classify(dev)
    dev.fill(vendor=dev.mac_vendor)
    return dev


def scan(targets: list[str], options: Options, stop: threading.Event,
         on_device: Callable[[Device], None], on_progress: Callable[[str, int, int], None]) -> int:
    """Calls on_device when a device is found and again once identified."""

    def run(label: str, work: Callable, items: list) -> list:
        results = []
        with ThreadPoolExecutor(options.workers) as pool:
            jobs = [pool.submit(lambda i=i: None if stop.is_set() else work(i)) for i in items]
            for done, job in enumerate(as_completed(jobs), 1):
                results.append(job.result())
                on_progress(label, done, len(items))
        return results

    def alive(ip: str) -> tuple[str, bool]:
        return ip, net.ping(ip)

    def knock(ip: str) -> tuple[str, bool]:
        mac = net.send_arp(ip)
        if mac:
            late[ip] = mac
        if mac is not None:
            return ip, False  # counted below, with the other late answers
        for port in WAKE_PORTS:
            if stop.is_set():
                break
            if net.tcp_state(ip, port, min(options.timeout, 0.6)) != "silent":
                return ip, True
        return ip, False

    late: dict[str, str] = {}
    heard: dict[str, announce.Heard] = {}
    swept = threading.Event()
    listener = threading.Thread(target=lambda: heard.update(announce.listen(
        options.own_addresses, stop=stop, done=swept)))
    listener.start()
    found = {r[0] for r in run("Looking for devices", alive, targets) if r and r[1]}
    arp = net.arp_table()
    found |= set(arp) & set(targets)
    quiet = [ip for ip in targets if ip not in found]
    if quiet and not stop.is_set():
        found |= {r[0] for r in run("Checking quiet addresses", knock, quiet) if r and r[1]}
        # Slow answers to the pings and knocks have arrived by now.
        arp = net.arp_table() | late
        owners = Counter(arp[ip] for ip in quiet if ip in arp)
        # Some routers answer for every address; those are not devices.
        found |= {ip for ip in quiet if ip in arp and owners[arp[ip]] <= 10}
    swept.set()
    listener.join()
    found |= set(heard) & set(targets)

    devices = [Device(ip, mac=arp.get(ip, ""), mac_vendor=net.mac_vendor(arp.get(ip, "")))
               for ip in targets if ip in found]
    for dev in devices:
        on_device(copy.deepcopy(dev))
    run("Identifying", lambda d: on_device(identify(d, options, heard.get(d.ip))), devices)

    def again(dev: Device) -> None:
        office.second_look(dev, heard.get(dev.ip) or announce.Heard())
        if dev.kind not in (UNKNOWN, office.SAMSUNG):
            dev.details = [d for d in dev.details if d[0] != "Why"]
        dev.fill(vendor=dev.mac_vendor)
        on_device(copy.deepcopy(dev))

    puzzles = [d for d in devices if d.kind in (UNKNOWN, office.SAMSUNG) and not d.ot_identified]
    if puzzles and options.own_addresses:
        run("Second look at unidentified devices", again, puzzles)
    return len(devices)
