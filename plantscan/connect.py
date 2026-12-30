"""The ways to connect to a device: opens the right program, already pointed at it.

Nothing here signs in or stores a password; the program that opens asks for it.
"""

from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass

from .model import SERVER, UNKNOWN, WINDOWS, Device
from .office import SAMSUNG, SPLASHTOP, TV, VNC

VNC_VIEWERS = (r"TightVNC\tvnviewer.exe", r"RealVNC\VNC Viewer\vncviewer.exe", r"TigerVNC\vncviewer.exe",
               r"uvnc bvba\UltraVNC\vncviewer.exe", r"UltraVNC\vncviewer.exe")
SPLASHTOP_APPS = (r"Splashtop\Splashtop Remote\Client for ST*\strwinclt.exe",)
TV_MAKERS = r"Samsung Electronics|LG Electronics|LG Innotek|\bSony\b|Vizio|Hisense|\bTCL\b|Panasonic|Roku"
CAST_PANEL = "ms-settings-connectabledevices:devicediscovery"  # the same as Windows key + K


@dataclass
class Way:
    label: str
    kind: str  # rdp, vnc, splashtop, cast, web, folders, ssh
    target: str
    seen: bool = True  # the device showed this service during the scan


def ways(dev: Device) -> list[Way]:
    """What makes sense for this device, best first."""
    services = {value for label, value in dev.details if label == "Service"}
    computer = dev.kind in (WINDOWS, SERVER)
    found = []
    if "Remote Desktop" in services or computer:
        found.append(Way("Remote Desktop", "rdp", dev.ip, "Remote Desktop" in services))
    if VNC in services:
        found.append(Way("View screen (VNC)", "vnc", dev.ip))
    if SPLASHTOP in services or computer:
        found.append(Way("Splashtop", "splashtop", dev.name or dev.ip, SPLASHTOP in services))
    maybe_tv = dev.kind in (UNKNOWN, SAMSUNG) and re.search(TV_MAKERS, dev.mac_vendor)
    if dev.kind == TV or maybe_tv:
        found.append(Way("Show my screen on it (Windows Cast)", "cast", dev.ip, dev.kind == TV))
    for label, value in dev.details:
        if label == "Web page" and re.fullmatch(rf"https?://{re.escape(dev.ip)}:\d+/", value):
            found.append(Way(f"Web page  {value}", "web", value))
    if computer or dev.kind.startswith("File server"):
        found.append(Way("Shared folders", "folders", dev.ip))
    if any(label == "SSH" for label, _ in dev.details):
        found.append(Way("Command line (SSH)…", "ssh", dev.ip))
    return found


def find_program(relative: tuple[str, ...], command: str = "") -> str | None:
    roots = [os.environ.get(v) for v in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")]
    for root in filter(None, roots):
        for path in relative:
            if matches := sorted(glob.glob(os.path.join(glob.escape(root), path))):
                return matches[-1]
    return shutil.which(command) if command else None


def ssh_command(ip: str, user: str) -> list[str]:
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}", user):
        raise ValueError("That is not a valid user name.")
    # cmd /k keeps the window open, so an error can be read.
    return ["cmd", "/k", "ssh", f"{user}@{ip}"]


def open_way(way: Way, open_url: Callable[[str], object], copy: Callable[[str], object], user: str = "") -> str:
    """Opens it. Returns a line for the status bar; raises ValueError with advice."""
    if way.kind == "web":
        open_url(way.target)
        return f"Opened {way.target} in your browser"
    if sys.platform != "win32":
        raise ValueError("This kind of connection is only available on Windows.")
    if way.kind == "rdp":
        subprocess.Popen(["mstsc", f"/v:{way.target}"])
        return f"Opening Remote Desktop to {way.target}"
    if way.kind == "folders":
        subprocess.Popen(["explorer", rf"\\{way.target}"])
        return f"Opening the shared folders of {way.target}"
    if way.kind == "cast":
        open_url(CAST_PANEL)
        return "Pick the TV in the panel Windows opens. If it is missing, turn on screen sharing on the TV."
    if way.kind == "ssh":
        subprocess.Popen(ssh_command(way.target, user), creationflags=subprocess.CREATE_NEW_CONSOLE)
        return f"Opening SSH to {way.target}"
    if way.kind == "vnc":
        viewer = find_program(VNC_VIEWERS, "vncviewer")
        if not viewer:
            raise ValueError("This needs a VNC viewer, and none was found on this PC.\n\n"
                             "Install one, such as TightVNC or RealVNC Viewer, then try again.")
        subprocess.Popen([viewer, way.target])
        return f"Opening the screen of {way.target}"
    app = find_program(SPLASHTOP_APPS)
    if not app:
        raise ValueError("The Splashtop Business app was not found on this PC.")
    copy(way.target)
    subprocess.Popen([app])
    return f"Splashtop is opening. “{way.target}” is copied: paste it in Splashtop's search box."
