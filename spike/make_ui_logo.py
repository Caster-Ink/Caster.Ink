"""Make the small top-bar logo for the UI from the brand JPG (the JPG is only read, never changed).

    .venv\\Scripts\\python.exe spike\\make_ui_logo.py

Writes caster/ui/caster-ink-logo.png: square, transparent background.
- Inside the sphere (a fitted circle) the pixels stay fully opaque: the sphere's darkest facets are almost
  the same colour as the background, so a colour key alone would punch holes in it.
- Outside the sphere the known background colour is "unblended": alpha comes from how far a pixel is from the
  background, and the colour is recovered from that. The orange glow then fades to transparent, not to black.
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "branding" / "logo" / "caster.ink-logo.jpg"
OUT = ROOT / "caster" / "ui" / "caster-ink-logo.png"
SIZE = 64  # shown at 28 CSS px, so this is sharp up to about 225% display scaling
# Lightens the grey sphere so it reads against the dark top bar (asked for 2026-11-10). 1.0 = the original look;
# the previous PNG and script are kept in branding/logo/rollback-2026-11-10/. Only low-colour (grey) pixels inside
# the sphere change: the orange crescent, drip and glow stay as they are.
SPHERE_GAMMA = 1.3


def fit_sphere(rgb: np.ndarray, bg: np.ndarray):
    """Fit a circle to the left/top/bottom outline of the sphere (the right side is the orange crescent)."""
    diff = np.abs(rgb - bg).max(axis=2)
    on = diff > 6
    h, w = on.shape
    pts = []
    for y in range(h // 6, h - h // 6, 4):  # leftmost lit pixel per row
        xs = np.flatnonzero(on[y, : w // 2])
        if xs.size:
            pts.append((xs[0], y))
    for x in range(w // 4, w // 2, 4):  # topmost and bottommost lit pixel per column, left half only
        ys = np.flatnonzero(on[:, x])
        if ys.size:
            pts.append((x, ys[0]))
            pts.append((x, ys[-1]))
    p = np.array(pts, float)
    # algebraic least-squares circle: x^2 + y^2 + D x + E y + F = 0
    A = np.c_[p[:, 0], p[:, 1], np.ones(len(p))]
    b = -(p[:, 0] ** 2 + p[:, 1] ** 2)
    D, E, F = np.linalg.lstsq(A, b, rcond=None)[0]
    cx, cy = -D / 2, -E / 2
    r = np.sqrt(cx * cx + cy * cy - F)
    return cx, cy, r


def main() -> int:
    rgb = np.asarray(Image.open(SRC).convert("RGB")).astype(np.float64)
    h, w, _ = rgb.shape
    border = np.concatenate([rgb[:16].reshape(-1, 3), rgb[-16:].reshape(-1, 3), rgb[:, :16].reshape(-1, 3), rgb[:, -16:].reshape(-1, 3)])
    bg = np.median(border, axis=0)
    cx, cy, r = fit_sphere(rgb, bg)
    print(f"background {bg}, sphere centre ({cx:.1f}, {cy:.1f}) radius {r:.1f}")

    # sphere: antialiased disc, 1.5 px inside the fitted outline so no background fringe is kept
    yy, xx = np.mgrid[0:h, 0:w]
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    a_disc = np.clip((r - 1.5) - dist + 0.5, 0, 1)

    # everything else: unblend from the background colour
    a_un = np.clip(((rgb - bg) / (255 - bg)).max(axis=2), 0, 1)
    a_un[a_un < 0.02] = 0  # JPEG noise in the flat background
    alpha = np.maximum(a_disc, a_un)
    safe = np.where(alpha > 0, alpha, 1)[..., None]
    unblended = np.clip((rgb - bg * (1 - safe)) / safe, 0, 255)
    colour = np.where(a_disc[..., None] >= a_un[..., None], rgb, unblended)

    # lighten the sphere: weight = inside the disc x how grey the pixel is (orange has a large max-min spread)
    chroma = rgb.max(axis=2) - rgb.min(axis=2)
    weight = (a_disc * np.clip(1 - chroma / 40, 0, 1))[..., None]
    lifted = 255 * (colour / 255) ** (1 / SPHERE_GAMMA)
    colour = colour * (1 - weight) + lifted * weight

    rgba = np.dstack([colour, alpha * 255]).round().astype(np.uint8)
    im = Image.fromarray(rgba, "RGBA")

    # crop to the visible content, centred on a square canvas, then shrink with premultiplied alpha
    ys, xs = np.nonzero(alpha > 0.04)
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    side = max(x1 - x0, y1 - y0) + 8
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(im.crop((x0, y0, x1, y1)), ((side - (x1 - x0)) // 2, (side - (y1 - y0)) // 2))
    small = canvas.convert("RGBa").resize((SIZE, SIZE), Image.LANCZOS).convert("RGBA")
    small.save(OUT, optimize=True)
    print(f"wrote {OUT} ({SIZE}x{SIZE}, cropped from {x1 - x0}x{y1 - y0})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
