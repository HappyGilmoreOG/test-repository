"""Finding, downloading and starting a newer version, from GitHub releases.

The repository also publishes other programs, so only releases tagged
scanner-v<version> count; GitHub's "latest" release is never used.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

from . import __version__

REPOSITORY = "https://github.com/HappyGilmoreOG/test-repository"
RELEASES_PAGE = f"{REPOSITORY}/releases"
_API = "https://api.github.com/repos/HappyGilmoreOG/test-repository/releases?per_page=100"


@dataclass
class Update:
    version: str
    url: str
    sha256: str


def _number(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in version.split("."))


def newest(releases: list[dict], current: str = __version__) -> Update | None:
    """The highest scanner version above the current one that has its installer."""
    found = []
    for release in releases:
        tag = re.fullmatch(r"scanner-v(\d+\.\d+\.\d+)", release.get("tag_name", ""))
        if not tag or release.get("draft") or _number(tag[1]) <= _number(current):
            continue
        for asset in release.get("assets", []):
            url, digest = asset.get("browser_download_url", ""), asset.get("digest") or ""
            if (asset.get("name") == f"PlantNetworkScanner-Setup-{tag[1]}.exe" and digest.startswith("sha256:")
                    and url.lower().startswith(f"{REPOSITORY}/releases/download/".lower())):
                found.append(Update(tag[1], url, digest.removeprefix("sha256:").lower()))
    return max(found, key=lambda u: _number(u.version), default=None)


def _open(url: str, timeout: float):
    return urllib.request.urlopen(  # noqa: S310 - fixed https addresses
        urllib.request.Request(url, headers={"User-Agent": "PlantNetworkScanner"}), timeout=timeout)


def check() -> Update | None:
    with _open(_API, 8) as reply:
        return newest(json.load(reply))


def download(update: Update, progress: Callable[[int, int], None]) -> str:
    """Saves the installer and checks it is exactly what GitHub published."""
    path = os.path.join(tempfile.mkdtemp(prefix="plantscan-"), f"PlantNetworkScanner-Setup-{update.version}.exe")
    digest, done = hashlib.sha256(), 0
    with _open(update.url, 30) as reply, open(path, "wb") as file:
        total = int(reply.headers.get("Content-Length") or 0)
        while chunk := reply.read(1 << 18):
            file.write(chunk)
            digest.update(chunk)
            done += len(chunk)
            progress(done, total)
    if digest.hexdigest() != update.sha256:
        os.remove(path)
        raise ValueError("The download was damaged. Please try again.")
    return path


def can_install() -> bool:
    """Only the installed Windows program can replace itself."""
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def install(path: str) -> None:
    """Runs the installer, which replaces this program and reopens it."""
    # The variable makes the reopened program start fresh, not as our child.
    subprocess.Popen([path, "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", "/update=1"],
                     close_fds=True, env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
