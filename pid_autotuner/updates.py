"""Checking for, downloading and installing new versions.

New versions are published as GitHub Releases of the project repository.
Each release carries the Windows installer (``...-Setup-<version>.exe``).
The app asks GitHub for the latest release; if it is newer than the running
version, it can download the installer and run it silently, which replaces
the installed program and starts it again. Saved loop setups are kept (they
live in the user's profile, not in the program folder).

Everything here is best-effort: no network (or GitHub blocked by a firewall)
simply means "couldn't check".
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable

from . import __version__

REPO = "happygilmoreog/test-repository"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
_API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
_UA = f"Logix-PID-Autotuner/{__version__}"


@dataclass
class UpdateInfo:
    version: str
    notes: str
    installer_url: str | None  # None if the release has no installer attached
    installer_name: str | None
    page_url: str


def parse_version(text: str) -> tuple[int, ...]:
    """'v1.2.10' -> (1, 2, 10). Non-numeric parts are ignored."""
    return tuple(int(x) for x in re.findall(r"\d+", text)[:4]) or (0,)


def is_newer(candidate: str, current: str = __version__) -> bool:
    return parse_version(candidate) > parse_version(current)


def is_installed_build() -> bool:
    """True when running from the installed program (not from source)."""
    return bool(getattr(sys, "frozen", False))


def _get(url: str, timeout: float):
    req = urllib.request.Request(url, headers={"User-Agent": _UA,
                                               "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 - fixed https URL


def check(timeout: float = 6.0) -> UpdateInfo | None:
    """Return info about a newer release, or None if this is the latest.
    Raises on network / server errors."""
    try:
        with _get(_API_LATEST, timeout) as r:
            rel = json.load(r)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:  # no release published yet
            return None
        raise
    version = str(rel.get("tag_name") or rel.get("name") or "0")
    if not is_newer(version):
        return None
    asset = next((a for a in rel.get("assets", [])
                  if a.get("name", "").lower().endswith(".exe")), None)
    return UpdateInfo(
        version=version.lstrip("vV"),
        notes=(rel.get("body") or "").strip(),
        installer_url=asset.get("browser_download_url") if asset else None,
        installer_name=asset.get("name") if asset else None,
        page_url=rel.get("html_url") or RELEASES_PAGE,
    )


def download(info: UpdateInfo, progress: Callable[[int, int], None] | None = None,
             timeout: float = 30.0) -> str:
    """Download the installer to a temp folder; returns its path."""
    if not info.installer_url:
        raise RuntimeError("This release has no installer attached.")
    folder = tempfile.mkdtemp(prefix="autotuner_update_")
    path = os.path.join(folder, info.installer_name or "setup.exe")
    with _get(info.installer_url, timeout) as r, open(path, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while chunk := r.read(256 * 1024):
            f.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    if total and done != total:
        raise RuntimeError("Download incomplete – please try again.")
    return path


def run_installer(path: str) -> None:
    """Start the installer silently (progress window only). It closes this
    app if it's still running, replaces the files and starts the new version."""
    flags = ["/SILENT", "/SP-", "/NOCANCEL", "/CLOSEAPPLICATIONS", "/NORESTART"]
    subprocess.Popen([path, *flags], close_fds=True)  # noqa: S603 - our own download
