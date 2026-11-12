"""Crop check for concept images (moved from spike/framing.py; thresholds validated 2026-11-07 on 12 images).

Removes the background with rembg (CPU), then fails a take if the object touches an edge, fills the
frame (close-up), or barely exists (a full-frame close-up can be read as all background).
"""
import numpy as np
from PIL import Image

MIN_MARGIN_FRAC = 0.02
MAX_FILL_FRAC = 0.92
MIN_AREA_FRAC = 0.05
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
    mask = alpha >= ALPHA_THRESHOLD
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return {"ok": False, "reason": "no clear object", "object_area": 0.0}
    left, right, top, bottom = xs.min(), w - 1 - xs.max(), ys.min(), h - 1 - ys.max()
    min_margin = min(left, right, top, bottom) / max(w, h)
    fill_w = (xs.max() - xs.min() + 1) / w
    fill_h = (ys.max() - ys.min() + 1) / h
    area = float(mask.mean())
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
