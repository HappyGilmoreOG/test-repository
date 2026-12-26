"""Draws the Plant Monitor icons (app icon, browser tab icon, Windows .ico).

Run from the project folder after changing the colors or shapes below:
    python tools/make_icons.py
Needs Pillow:  pip install pillow
Writes:
    plantmon/web/static/icons/   icons for the installable web app and browser tabs
    packaging/windows/plantmon.ico   icon for the Windows installer and program
"""
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "plantmon" / "web" / "static" / "icons"
WIN = ROOT / "packaging" / "windows"

NAVY = (16, 36, 62)      # background: same as the app's top bar
WHITE = (240, 244, 250)
GREEN = (10, 172, 35)    # the "running" green


def draw(size: int, maskable: bool = False) -> Image.Image:
    """Three rising production bars on a navy tile. Drawn 4x larger, then shrunk for smooth edges."""
    s = size * 4
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if maskable:
        d.rectangle([0, 0, s, s], fill=NAVY)  # full bleed: the phone crops it to its own shape
        inset = s * 0.22                       # keep the drawing inside the safe zone
    else:
        d.rounded_rectangle([0, 0, s - 1, s - 1], radius=s * 0.22, fill=NAVY)
        inset = s * 0.2
    left, right = inset, s - inset
    bottom, top = s - inset, inset
    gap = (right - left) * 0.12
    w = (right - left - 2 * gap) / 3
    for i, (h, color) in enumerate([(0.45, WHITE), (0.7, WHITE), (1.0, GREEN)]):
        x0 = left + i * (w + gap)
        y0 = bottom - (bottom - top) * h
        d.rounded_rectangle([x0, y0, x0 + w, bottom], radius=w * 0.28, fill=color)
    return img.resize((size, size), Image.LANCZOS)


def main():
    WEB.mkdir(parents=True, exist_ok=True)
    WIN.mkdir(parents=True, exist_ok=True)
    draw(192).save(WEB / "icon-192.png")
    draw(512).save(WEB / "icon-512.png")
    draw(512, maskable=True).save(WEB / "icon-maskable-512.png")
    # Apple devices ignore transparency and round the corners themselves.
    draw(180, maskable=True).convert("RGB").save(WEB / "apple-touch-icon.png")
    draw(64).save(WEB / "favicon.png")
    big = draw(256)
    big.save(WIN / "plantmon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    big.save(WEB / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    print("icons written to", WEB, "and", WIN)


if __name__ == "__main__":
    main()
