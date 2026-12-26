"""INSTALLABLE APP SUPPORT: lets people install the dashboards as an app on a PC, phone or tablet.

In plain English:
  Browsers offer "Install this site as an app" (Edge/Chrome on a PC) or "Add to Home Screen"
  (phones and tablets) when a site provides:
    - a manifest: the app's name, icon and colors   -> /manifest.webmanifest
    - a service worker: a small script the browser keeps for the site   -> /sw.js
  The installed app is the same website in its own window with its own icon, so there is
  nothing extra to update: it always shows the live site.

  The service worker only keeps the page styling, scripts and icons for faster start-up,
  and shows a friendly "can't reach the server" page when the network is down.
  It never stores plant data (nothing under /api/ is cached).

Common changes:
  - App name or colors: the arguments to add_pwa_routes() in plant_app.py / corporate_app.py,
    and THEME below.
  - Icons: tools/make_icons.py
"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse, Response

from . import __version__

WEB = Path(__file__).parent / "web"
THEME = "#10243e"  # title bar color of the installed app (same navy as the top bar)


def add_pwa_routes(app: FastAPI, name: str, short_name: str, description: str) -> None:
    """Public (no sign-in) routes the browser needs before anyone signs in."""

    @app.get("/manifest.webmanifest", include_in_schema=False)
    def manifest():
        return JSONResponse(
            {
                "id": "/",
                "name": name,
                "short_name": short_name,
                "description": description,
                "start_url": "/",
                "scope": "/",
                "display": "standalone",
                "background_color": "#f4f5f7",
                "theme_color": THEME,
                "icons": [
                    {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
                    {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
                    {"src": "/static/icons/icon-maskable-512.png", "sizes": "512x512", "type": "image/png",
                     "purpose": "maskable"},
                ],
            },
            media_type="application/manifest+json",
        )

    @app.get("/sw.js", include_in_schema=False)
    def service_worker():
        # Served from the site root so it can cover every page. The version is stamped in so
        # browsers fetch fresh styling/scripts after an upgrade.
        js = (WEB / "static" / "sw.js").read_text(encoding="utf-8").replace("__VERSION__", __version__)
        return Response(js, media_type="text/javascript", headers={"Cache-Control": "no-cache"})

    @app.get("/offline", include_in_schema=False)
    def offline():
        return FileResponse(WEB / "static" / "offline.html")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return FileResponse(WEB / "static" / "icons" / "favicon.ico")
