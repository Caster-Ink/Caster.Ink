"""Background removal (rembg, CPU) and the crop check for concept images (moved from spike/framing.py;
thresholds validated 2026-11-07 on 12 images).

The crop check fails a take if the object touches an edge, fills the frame (close-up), or barely exists (a
full-frame close-up can be read as all background).

Two removers (decided 2026-11-12, spike/cutout_check.py on 216 white-background concepts):
- Casts (the cutout that becomes the 3D model, the cutout review, extra views) use BiRefNet-lite. u2net dropped the
  whole plant of a potted cactus and is unstable (a slightly different crop flips what it keeps); BiRefNet-lite
  kept it, removed more backdrop panels and has cleaner edges. It takes about 8 s per image on this CPU (u2net 0.5 s).
- The crop check on concept takes keeps u2net, because it runs once per take and speed matters there.
A missing model file is downloaded by rembg on first use (from rembg's GitHub release), as u2net always was.

BiRefNet-lite runs in a short-lived process of its own (caster/cutout_worker.py), with a memory cap: onnxruntime
keeps the memory of its largest run, about 7-8 GB more after every cutout (measured 2026-11-13), and in a
long-running process that made casts fail with "not enough memory". u2net stays in-process (about 2 GB after 3).
"""
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import numpy as np
from PIL import Image

MIN_MARGIN_FRAC = 0.02
MAX_FILL_FRAC = 0.92
MIN_AREA_FRAC = 0.05
ALPHA_THRESHOLD = 128

FRAMING_REMOVER = "u2net"
CAST_REMOVER = "birefnet-general-lite"
CUTOUT_MEMORY_LIMIT = 12 * 2**30  # one BiRefNet-lite cutout of a 1024 px image measured 8.5 GB
CUTOUT_TIMEOUT_S = 600            # about 8 s per image on this CPU, plus a first-use download of 214 MB

_sessions = {}
_sessions_lock = threading.Lock()


def remove_background(img: Image.Image, model: str = FRAMING_REMOVER) -> Image.Image:
    from rembg import new_session, remove
    with _sessions_lock:  # the cutout review runs in a thread: load each model once
        session = _sessions.get(model)
        if session is None:
            session = _sessions[model] = new_session(model)
    return remove(img.convert("RGB"), session=session)


def _child_command(model: str, src: Path, out: Path) -> list:
    return [sys.executable, "-m", "caster.cutout_worker", model, str(src), str(out)]


def cast_cutout(img: Image.Image) -> Image.Image:
    """The background remover for anything that becomes (part of) a 3D model. Runs in its own process, which ends
    afterwards (so its memory is returned) and can't use more than CUTOUT_MEMORY_LIMIT."""
    from .engines.comfy import start_in_job
    with tempfile.TemporaryDirectory(prefix="caster-cutout-") as tmp:
        src, out = Path(tmp) / "in.png", Path(tmp) / "out.png"
        img.convert("RGB").save(src)
        proc, job = start_in_job(_child_command(CAST_REMOVER, src, out), memory_limit=CUTOUT_MEMORY_LIMIT,
                                 cwd=str(Path(__file__).resolve().parents[1]), stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            code = proc.wait(timeout=CUTOUT_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"the background remover took longer than {CUTOUT_TIMEOUT_S} s and was stopped")
        finally:
            job.close()  # kills the child if it is still running; it is in a job of its own
            if proc.poll() is None:
                proc.wait(timeout=30)  # let it finish dying so its files can be deleted
        err = Path(str(out) + ".err")
        if code != 0 or not out.is_file():
            detail = err.read_text(encoding="utf-8").strip().splitlines()[-1] if err.is_file() else f"exit code {code}"
            if any(s in detail for s in ("not enough memory", "bad_alloc", "bad allocation", "MemoryError", "Failed to allocate")):
                raise RuntimeError(f"the background remover needed more than {CUTOUT_MEMORY_LIMIT / 2**30:.1f} GB of "
                                   f"memory and was stopped ({detail})")
            raise RuntimeError(f"the background remover failed: {detail}")
        with Image.open(out) as result:
            result.load()
        return result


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
