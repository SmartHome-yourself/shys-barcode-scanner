"""Erzeugt Icon und Logo im SmartHome-yourself-Stil (SVG mit Text als Pfaden + PNG via Headless-Chrome).

Aufruf: python scripts/build_assets.py [--font-dir PFAD]
Benötigt: fontTools, Pillow, google-chrome/chromium.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"

GELB = "#F9B013"
HELLBLAU = "#00AEE7"
BLAU = "#2E6EB4"
DUNKELBLAU = "#002039"

# Strichcode: (Breite, Lücke danach) in Icon-Einheiten (viewBox 512)
BARS = [(10, 8), (6, 8), (16, 8), (6, 12), (10, 8), (6, 8), (20, 8), (6, 12),
        (12, 8), (6, 8), (16, 8), (8, 12), (6, 8), (14, 8), (6, 0)]
LIGHT_BARS = {2, 6, 10}  # diese Balken in Hellblau


def icon_body() -> str:
    """Icon-Inhalt im 512er-Koordinatensystem (ohne <svg>-Hülle)."""
    total = sum(w + g for w, g in BARS)
    x = 256 - total / 2
    bars = []
    for i, (w, g) in enumerate(BARS):
        color = HELLBLAU if i in LIGHT_BARS else "#FFFFFF"
        bars.append(f'<rect x="{x:.1f}" y="160" width="{w}" height="192" rx="2" fill="{color}"/>')
        x += w + g
    s = 22  # Eckenlänge Sucher
    a, b = 104, 408
    corners = (
        f"M{a} {a + 52}V{a + s}a{s} {s} 0 0 1 {s} -{s}H{a + 52}"
        f"M{b - 52} {a}H{b - s}a{s} {s} 0 0 1 {s} {s}V{a + 52}"
        f"M{b} {b - 52}V{b - s}a{s} {s} 0 0 1 -{s} {s}H{b - 52}"
        f"M{a + 52} {b}H{a + s}a{s} {s} 0 0 1 -{s} -{s}V{b - 52}"
    )
    return f"""
  <defs>
    <linearGradient id="shysBg" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#053059"/>
      <stop offset="1" stop-color="{DUNKELBLAU}"/>
    </linearGradient>
    <filter id="shysGlow" x="-20%" y="-300%" width="140%" height="700%">
      <feGaussianBlur stdDeviation="9"/>
    </filter>
  </defs>
  <rect x="16" y="16" width="480" height="480" rx="108" fill="url(#shysBg)" stroke="{BLAU}" stroke-width="12"/>
  <path d="{corners}" fill="none" stroke="{HELLBLAU}" stroke-width="16" stroke-linecap="round" stroke-linejoin="round"/>
  {''.join(bars)}
  <rect x="92" y="246" width="328" height="20" rx="10" fill="{GELB}" opacity="0.55" filter="url(#shysGlow)"/>
  <rect x="96" y="249" width="320" height="14" rx="7" fill="{GELB}"/>
  <rect x="120" y="254" width="272" height="4" rx="2" fill="#FFE3A3"/>"""


def icon_svg() -> str:
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512">'
            '<title>SHYS Barcode Scanner</title>' + icon_body() + "\n</svg>\n")


class Font:
    def __init__(self, path: Path, wght: int) -> None:
        font = TTFont(str(path))
        if "fvar" in font:
            axes = {a.axisTag: a for a in font["fvar"].axes}
            loc = {"wght": wght}
            if "wdth" in axes:
                loc["wdth"] = 100
            font = instancer.instantiateVariableFont(font, loc)
        self.font = font
        self.gs = font.getGlyphSet()
        self.cmap = font.getBestCmap()
        self.upm = font["head"].unitsPerEm
        self.hmtx = font["hmtx"]

    def width(self, text: str, size: float, tracking: float = 0) -> float:
        adv = sum(self.hmtx[self.cmap[ord(c)]][0] for c in text)
        return adv * size / self.upm + tracking * (len(text) - 1)

    def getbbox(self, text: str, size: float, tracking: float = 0) -> tuple[float, float, float, float]:
        """Enge Tintbegrenzung wie Pillow font.getbbox(text) / ImageDraw.textbbox.

        Koordinaten relativ zum Ursprung (0, Grundlinie), y nach oben.
        Linke Kante des ersten Zeichens bis rechte Kante des letzten Zeichens.
        """
        scale = size / self.upm
        pen_x = 0.0
        x_min = y_min = float("inf")
        x_max = y_max = float("-inf")
        for i, char in enumerate(text):
            name = self.cmap[ord(char)]
            pen = BoundsPen(self.gs)
            self.gs[name].draw(pen)
            if pen.bounds is not None:
                gx0, gy0, gx1, gy1 = pen.bounds
                x_min = min(x_min, pen_x + gx0 * scale)
                x_max = max(x_max, pen_x + gx1 * scale)
                y_min = min(y_min, gy0 * scale)
                y_max = max(y_max, gy1 * scale)
            pen_x += self.hmtx[name][0] * scale + (tracking if i < len(text) - 1 else 0)
        if x_min == float("inf"):
            return (0.0, 0.0, 0.0, 0.0)
        return (x_min, y_min, x_max, y_max)

    def path(self, text: str, x: float, y: float, size: float, tracking: float = 0) -> str:
        scale = size / self.upm
        pen = SVGPathPen(self.gs, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip("."))
        for c in text:
            name = self.cmap[ord(c)]
            self.gs[name].draw(TransformPen(pen, (scale, 0, 0, -scale, x, y)))
            x += self.hmtx[name][0] * scale + tracking
        return pen.getCommands()


def logo_svg(cond: Font, body: Font) -> str:
    w, h = 900, 240
    tx = 236
    avail = w - tx - 36
    size = 66.0
    t1, t2 = "SHYS ", "BARCODE SCANNER"
    while cond.width(t1 + t2, size, 1) > avail:
        size -= 1
    p1 = cond.path(t1, tx, 120, size, 1)
    p2 = cond.path(t2, tx + cond.width(t1, size, 1) + 1, 120, size, 1)
    # Gelber Unterstrich exakt über die sichtbare Breite von „SHYS“
    # (font.getbbox: linke Kante des ersten S bis rechte Kante des letzten S).
    xmin, _ymin, xmax, _ymax = cond.getbbox("SHYS", size, 1)
    underline_x = round(tx + xmin)
    underline_w = max(1, round(tx + xmax) - underline_x)
    sub = "SmartHome yourself · Home Assistant Integration"
    ssize = 26.0
    while body.width(sub, ssize, 0.4) > avail:
        ssize -= 0.5
    p3 = body.path(sub, tx, 182, ssize, 0.4)
    scale = 184 / 512
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">
  <title>SHYS Barcode Scanner – SmartHome yourself · Home Assistant Integration</title>
  <defs>
    <linearGradient id="cardBg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#062d52"/>
      <stop offset="1" stop-color="{DUNKELBLAU}"/>
    </linearGradient>
  </defs>
  <rect x="2" y="2" width="{w - 4}" height="{h - 4}" rx="32" fill="url(#cardBg)" stroke="{BLAU}" stroke-width="4"/>
  <g transform="translate(28 28) scale({scale:.6f})">{icon_body()}
  </g>
  <path d="{p1}" fill="{GELB}"/>
  <path d="{p2}" fill="#FFFFFF"/>
  <rect x="{underline_x}" y="140" width="{underline_w}" height="6" rx="3" fill="{GELB}"/>
  <path d="{p3}" fill="{HELLBLAU}"/>
</svg>
"""


def render(svg_path: Path, out: Path, size: tuple[int, int], chrome: str) -> None:
    w, h = size
    with tempfile.TemporaryDirectory() as tmp:
        html = Path(tmp) / "page.html"
        html.write_text(
            "<!doctype html><html><head><style>html,body{margin:0;padding:0;background:transparent;overflow:hidden}"
            f"img{{display:block;width:{w}px;height:{h}px}}</style></head>"
            f'<body><img src="{svg_path.as_uri()}"></body></html>'
        )
        shot = Path(tmp) / "shot.png"
        subprocess.run(
            [chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
             "--force-device-scale-factor=1", "--default-background-color=00000000",
             f"--window-size={w},{h}", f"--screenshot={shot}", html.as_uri()],
            check=True, capture_output=True, timeout=60,
        )
        img = Image.open(shot).convert("RGBA").crop((0, 0, w, h))
        img.save(out, optimize=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--font-dir", default="/workspace/projekte/video-editor/fonts")
    args = ap.parse_args()
    fonts = Path(args.font_dir)
    chrome = next(p for p in ("google-chrome", "chromium", "chromium-browser") if shutil.which(p))
    cond = Font(fonts / "RobotoCondensed-VariableFont_wght.ttf", 700)
    body = Font(fonts / "Roboto-VariableFont_wdth,wght.ttf", 500)

    ASSETS.mkdir(exist_ok=True)
    brand = ROOT / "custom_components" / "shys_barcode_scanner" / "brand"
    brand.mkdir(exist_ok=True)
    (ASSETS / "icon.svg").write_text(icon_svg())
    (ASSETS / "logo.svg").write_text(logo_svg(cond, body))
    render(ASSETS / "icon.svg", ASSETS / "icon.png", (512, 512), chrome)
    render(ASSETS / "icon.svg", ASSETS / "icon@2x.png", (512, 512), chrome)
    render(ASSETS / "icon.svg", ASSETS / "icon-256.png", (256, 256), chrome)
    render(ASSETS / "logo.svg", ASSETS / "logo.png", (900, 240), chrome)
    render(ASSETS / "logo.svg", ASSETS / "logo@2x.png", (1800, 480), chrome)
    # HA-Vorgaben (brands): Icon 256 / 512, Logo quer, kürzeste Seite 128–256 bzw. 256–512
    # (bevorzugt die jeweilige Obergrenze). Seitenverhältnis des Banner-Logos 900:240 = 15:4.
    render(ASSETS / "icon.svg", brand / "icon.png", (256, 256), chrome)
    render(ASSETS / "icon.svg", brand / "icon@2x.png", (512, 512), chrome)
    render(ASSETS / "logo.svg", brand / "logo.png", (960, 256), chrome)
    render(ASSETS / "logo.svg", brand / "logo@2x.png", (1920, 512), chrome)
    for folder in (ASSETS, brand):
        for f in sorted(folder.glob("*.png")):
            print(f"{folder.name}/{f.name}", Image.open(f).size)


if __name__ == "__main__":
    main()
