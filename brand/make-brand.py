#!/usr/bin/env python3
"""Draws the Daytrail icon with Pillow and writes every size the app needs.

The icon: a rounded square in the ground colour (#0F0E0C) with a trail of four small squares rising
diagonally from the bottom-left in sand (#E3C08D) at increasing opacity (like heatmap cells), ending in a
solid sand dot at the top-right. It is drawn to read at 24 px.

Outputs (in brand/out/, and the web sizes copied into daytrail_server/web):
  icon-1024.png  favicon-32.png  favicon-16.png  apple-touch-icon.png (180)  icon-256.png  icon.svg
  android/ic_launcher_foreground.xml   (adaptive-icon foreground vector, 108dp canvas, 66dp safe zone)
Run:  python3 brand/make-brand.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

GROUND, SAND = (15, 14, 12), (227, 192, 141)
HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
WEB_APP = HERE.parent / "daytrail_server" / "web" / "app"
WEB_LANDING = HERE.parent / "daytrail_server" / "web" / "landing"

# Geometry on a 100 x 100 canvas: four squares climbing from the bottom-left, then the solid dot.
SQUARES = [(11, 72, 14, 0.22), (25, 58, 14, 0.42), (39, 44, 14, 0.64), (53, 30, 14, 0.86)]   # x, y (top-left), size, opacity
DOT = (79, 21, 10)                                                                           # cx, cy, r
RADIUS = 22                                                                                  # corner radius of the ground


def draw(size: int, ground: bool = True, margin: float = 0.0) -> Image.Image:
    """Render at 4x and scale down for clean edges. `margin` shrinks the artwork (adaptive icons)."""
    S = size * 4
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if ground:
        d.rounded_rectangle((0, 0, S - 1, S - 1), radius=int(S * RADIUS / 100), fill=GROUND + (255,))
    k = S * (1 - 2 * margin) / 100
    o = S * margin

    def box(x, y, w, h):
        return (o + x * k, o + y * k, o + (x + w) * k, o + (y + h) * k)

    for x, y, s, a in SQUARES:
        layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        ImageDraw.Draw(layer).rounded_rectangle(box(x, y, s, s), radius=int(k * 3), fill=SAND + (int(255 * a),))
        im = Image.alpha_composite(im, layer)
    d = ImageDraw.Draw(im)
    cx, cy, r = DOT
    d.ellipse(box(cx - r, cy - r, 2 * r, 2 * r), fill=SAND + (255,))
    return im.resize((size, size), Image.LANCZOS)


def svg(ground: bool = True) -> str:
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">']
    if ground:
        parts.append(f'<rect width="100" height="100" rx="{RADIUS}" fill="#0F0E0C"/>')
    for x, y, s, a in SQUARES:
        parts.append(f'<rect x="{x}" y="{y}" width="{s}" height="{s}" rx="3" fill="#E3C08D" fill-opacity="{a}"/>')
    cx, cy, r = DOT
    parts.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#E3C08D"/></svg>')
    return "\n".join(parts) + "\n"


def android_foreground() -> str:
    """Adaptive icon foreground: 108 x 108 dp, artwork kept inside the central 66 dp. Colours are ARGB."""
    scale = 66 / 100
    off = (108 - 66) / 2

    def fmt(v):
        return f"{off + v * scale:.2f}"

    def rect(x, y, s, a):
        r = 3 * scale
        x0, y0, x1, y1 = (off + x * scale), (off + y * scale), (off + (x + s) * scale), (off + (y + s) * scale)
        alpha = f"{int(255 * a):02X}"
        return (f'    <path android:fillColor="#{alpha}E3C08D" android:pathData="M{x0 + r:.2f},{y0:.2f}H{x1 - r:.2f}'
                f'Q{x1:.2f},{y0:.2f} {x1:.2f},{y0 + r:.2f}V{y1 - r:.2f}Q{x1:.2f},{y1:.2f} {x1 - r:.2f},{y1:.2f}H{x0 + r:.2f}'
                f'Q{x0:.2f},{y1:.2f} {x0:.2f},{y1 - r:.2f}V{y0 + r:.2f}Q{x0:.2f},{y0:.2f} {x0 + r:.2f},{y0:.2f}Z"/>')

    cx, cy, r = DOT
    ccx, ccy, rr = off + cx * scale, off + cy * scale, r * scale
    dot = (f'    <path android:fillColor="#FFE3C08D" android:pathData="M{ccx - rr:.2f},{ccy:.2f}a{rr:.2f},{rr:.2f} 0 1,0 {2 * rr:.2f},0'
           f'a{rr:.2f},{rr:.2f} 0 1,0 {-2 * rr:.2f},0Z"/>')
    body = "\n".join(rect(x, y, s, a) for x, y, s, a in SQUARES)
    return ('<?xml version="1.0" encoding="utf-8"?>\n<!-- Daytrail adaptive icon foreground. Background colour: #0F0E0C -->\n'
            '<vector xmlns:android="http://schemas.android.com/apk/res/android"\n    android:width="108dp" android:height="108dp"\n'
            '    android:viewportWidth="108" android:viewportHeight="108">\n' + body + "\n" + dot + "\n</vector>\n")


def main() -> None:
    OUT.mkdir(exist_ok=True)
    (HERE / "android").mkdir(exist_ok=True)
    draw(1024).save(OUT / "icon-1024.png")
    draw(256).save(OUT / "icon-256.png")
    draw(180).save(OUT / "apple-touch-icon.png")
    draw(32).save(OUT / "favicon-32.png")
    draw(16).save(OUT / "favicon-16.png")
    draw(512, ground=False, margin=0.17).save(OUT / "icon-foreground-512.png")
    (OUT / "icon.svg").write_text(svg())
    (HERE / "android" / "ic_launcher_foreground.xml").write_text(android_foreground())
    # 24 px check sheet: the icon must still read small
    sheet = Image.new("RGB", (200, 60), (15, 14, 12))
    for i, s in enumerate((16, 24, 32, 48)):
        sheet.paste(draw(s), (8 + i * 48, 8))
    sheet.save(OUT / "small-sizes-preview.png")
    for dest in (WEB_APP, WEB_LANDING):
        dest.mkdir(parents=True, exist_ok=True)
        draw(32).save(dest / "favicon.png")
        draw(256).save(dest / "icon-256.png")
        (dest / "icon.svg").write_text(svg())
    draw(180).save(WEB_APP / "apple-touch-icon.png")
    print("wrote", ", ".join(sorted(p.name for p in OUT.iterdir())))


if __name__ == "__main__":
    main()
