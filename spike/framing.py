"""Crop check for concept images: is the whole object in frame, with some empty margin?

Removes the background (rembg, runs on the CPU), then measures the object's bounding box.
A take fails if the object touches or nearly touches an image edge (it is probably cut off), or if it
fills almost the whole frame (a close-up). Later this moves into caster/ and the GUI flags failed takes.

Usage (from the project folder):  .venv\\Scripts\\python.exe spike\\framing.py img1.png img2.png ...
"""
import os
import sys
from pathlib import Path

import truststore

truststore.inject_into_ssl()  # rembg downloads its model over HTTPS on first use

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("U2NET_HOME", str(ROOT / "models" / "u2net"))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

MIN_MARGIN_FRAC = 0.02   # object must stay at least 2% of the image size away from every edge
MAX_FILL_FRAC = 0.92     # object bounding box may cover at most 92% of width and of height
MIN_AREA_FRAC = 0.05     # below this, background removal found no clear object (a full-frame close-up
                         # can be read as all background: 2026-11-07 v2 take 2 kept 0.8%)
ALPHA_THRESHOLD = 128

_session = None


def remove_background(img: Image.Image) -> Image.Image:
    global _session
    from rembg import new_session, remove
    if _session is None:
        _session = new_session("u2net")
    return remove(img.convert("RGB"), session=_session)


def check_framing(rgba: Image.Image) -> dict:
    alpha = np.asarray(rgba.getchannel("A"))
    h, w = alpha.shape
    ys, xs = np.nonzero(alpha >= ALPHA_THRESHOLD)
    if len(xs) == 0:
        return {"ok": False, "reason": "no object found"}
    left, right, top, bottom = xs.min(), w - 1 - xs.max(), ys.min(), h - 1 - ys.max()
    min_margin = min(left, right, top, bottom) / max(w, h)
    fill_w = (xs.max() - xs.min() + 1) / w
    fill_h = (ys.max() - ys.min() + 1) / h
    area = float((alpha >= ALPHA_THRESHOLD).mean())
    reasons = []
    if area < MIN_AREA_FRAC:
        reasons.append("no clear object")
    if min_margin < MIN_MARGIN_FRAC:
        reasons.append("touches edge")
    if fill_w > MAX_FILL_FRAC and fill_h > MAX_FILL_FRAC:
        reasons.append("fills frame (close-up)")
    return {
        "ok": not reasons,
        "reason": ", ".join(reasons) or "ok",
        "margins_px": {"left": int(left), "right": int(right), "top": int(top), "bottom": int(bottom)},
        "fill": {"w": round(float(fill_w), 3), "h": round(float(fill_h), 3)},
        "object_area": round(area, 3),
    }


if __name__ == "__main__":
    for p in sys.argv[1:]:
        r = check_framing(remove_background(Image.open(p)))
        print(f"{Path(p).name}: {'PASS' if r['ok'] else 'FAIL'} ({r['reason']}) "
              f"margins={r.get('margins_px')} fill={r.get('fill')} area={r.get('object_area')}", flush=True)
