"""How often does rembg drop large parts of the object? (2026-11-12, after the W2 cactus: u2net kept only the pot.)

CPU only (onnxruntime here has no CUDA provider). Reads existing concept images, keeps those with a near-white
background (white-edge start), runs the background remover, and measures what was removed that is clearly not
white background: coloured or dark pixels with alpha < 128. Backdrop panels and discs that some styles draw are
also "not white" and rembg is right to remove them, so the numbers only rank images; failures are confirmed by eye
on the sheets (source | cutout on magenta | removed not-white in red).

    python spike/cutout_check.py [--model u2net] [--limit N] [--list FILE]

Results: spike/results/<time>_cutout_<model>/report.json and sheet_*.png.
"""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SOURCES = [
    ROOT / "library",
    ROOT / "recordings",
    *[ROOT / "spike" / "results" / n for n in (
        "20261111-191428_framing_order", "20261111-192050_framing_short", "20261112-125003_framing_strength",
        "20261112-134615_framing_latent", "20261112-142212_start_exact", "20261112-143201_start_styles",
        "20261112-150822_framing_round3", "style_draft", "style_test", "prompt_test", "style_word_test")],
]
SKIP_WORDS = ("_cut", "sheet", "cutouts", "images", "nobg", "thumb", "mask", "view", "solid")
BORDER_PX = 16
NEAR_WHITE = 225          # min channel at or above this is near-white
WHITE_BORDER_MIN = 0.60   # share of the border that must be near-white for the image to count as "white background"
SAT_MIN = 30              # max-min channel spread: above this a pixel is coloured
DARK_MAX = 150            # min channel below this is dark (not a light shadow)
OPEN_PX = 4               # ignore removed strips thinner than about twice this (edge fringe)


def candidates():
    seen, out = set(), []
    for base in SOURCES:
        for p in sorted(base.rglob("*.png")):
            name = p.name.lower()
            if any(w in name for w in SKIP_WORDS) or "\\site\\" in str(p):
                continue
            if not (name.startswith("take_") or name == "input.png" or "seed" in name or base.name.startswith("20261")
                    or base.name.startswith("style") or base.name == "prompt_test"):
                continue
            h = hashlib.md5(p.read_bytes()).hexdigest()
            if h in seen:
                continue
            seen.add(h)
            out.append(p)
    return out


def white_border_share(rgb):
    b = BORDER_PX
    band = np.concatenate([rgb[:b].reshape(-1, 3), rgb[-b:].reshape(-1, 3),
                           rgb[:, :b].reshape(-1, 3), rgb[:, -b:].reshape(-1, 3)])
    return float((band.min(1) >= NEAR_WHITE).mean())


def measure(rgb, alpha):
    mn, mx = rgb.min(-1).astype(int), rgb.max(-1).astype(int)
    coloured = (mx - mn) > SAT_MIN
    dark = mn < DARK_MAX
    notwhite = coloured | dark
    kept = alpha >= 128
    dropped = (notwhite & ~kept).astype(np.uint8)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * OPEN_PX + 1,) * 2)
    dropped = cv2.morphologyEx(dropped, cv2.MORPH_OPEN, k)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(dropped, connectivity=8)
    areas = stats[1:, cv2.CC_STAT_AREA] if n > 1 else np.array([0])
    biggest = int(areas.max())
    kept_n = int(kept.sum())
    col_dropped = int((dropped.astype(bool) & coloured).sum())
    return {
        "kept_frac": round(kept_n / alpha.size, 4),
        "notwhite_frac": round(float(notwhite.mean()), 4),
        "dropped_frac_of_notwhite": round(float(dropped.sum()) / max(1, int(notwhite.sum())), 4),
        "biggest_dropped_vs_kept": round(biggest / max(1, kept_n), 4),
        "coloured_dropped_vs_kept": round(col_dropped / max(1, kept_n), 4),
    }, dropped.astype(bool)


def tile(rgb, alpha, dropped, label, size=256):
    src = Image.fromarray(rgb)
    mag = np.zeros_like(rgb)
    mag[...] = (255, 0, 255)
    a = (alpha.astype(np.float32) / 255)[..., None]
    cut = Image.fromarray((rgb * a + mag * (1 - a)).astype(np.uint8))
    ov = rgb.copy()
    ov[dropped] = (ov[dropped] * 0.3 + np.array([255, 0, 0]) * 0.7).astype(np.uint8)
    row = Image.new("RGB", (size * 3, size + 18), "white")
    for i, im in enumerate((src, cut, Image.fromarray(ov))):
        row.paste(im.resize((size, size), Image.LANCZOS), (i * size, 18))
    ImageDraw.Draw(row).text((4, 3), label[:110], fill="black")
    return row


def sheets(rows, out_dir, prefix, per=8):
    for i in range(0, len(rows), per):
        chunk = rows[i:i + per]
        w, h = chunk[0].size
        sheet = Image.new("RGB", (w * 2, h * ((len(chunk) + 1) // 2)), "white")
        for j, r in enumerate(chunk):
            sheet.paste(r, ((j % 2) * w, (j // 2) * h))
        sheet.save(out_dir / f"{prefix}_{i // per + 1:02d}.png")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="u2net")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--list", help="a report.json from an earlier run: use the same images")
    ap.add_argument("--crop", action="store_true", help="run the remover on a crop around the not-white area")
    args = ap.parse_args()

    from caster import config
    config.setup_env()
    from rembg import new_session, remove

    if args.list:
        files = [ROOT / r["file"] for r in json.loads(Path(args.list).read_text())["images"]]
    else:
        files = candidates()
    out_dir = ROOT / "spike" / "results" / f"{time.strftime('%Y%m%d-%H%M%S')}_cutout_{args.model}{'_crop' if args.crop else ''}"
    out_dir.mkdir(parents=True)
    session = new_session(args.model, providers=["CPUExecutionProvider"])

    results, rows = [], {}
    for p in files:
        rgb = np.array(Image.open(p).convert("RGB"))
        wb = white_border_share(rgb)
        if not args.list and wb < WHITE_BORDER_MIN:
            continue
        t = time.time()
        mn, mx = rgb.min(-1).astype(int), rgb.max(-1).astype(int)
        if args.crop and (((mx - mn) > SAT_MIN) | (mn < DARK_MAX)).any():  # give the remover only the area around everything that isn't near-white, plus a margin
            mn, mx = rgb.min(-1).astype(int), rgb.max(-1).astype(int)
            ys, xs = np.nonzero(((mx - mn) > SAT_MIN) | (mn < DARK_MAX))
            h, w = rgb.shape[:2]
            pad = int(0.08 * max(h, w))
            x0, y0 = max(0, xs.min() - pad), max(0, ys.min() - pad)
            x1, y1 = min(w, xs.max() + pad + 1), min(h, ys.max() + pad + 1)
            alpha = np.zeros((h, w), np.uint8)
            alpha[y0:y1, x0:x1] = np.array(remove(Image.fromarray(rgb[y0:y1, x0:x1]), session=session,
                                                  only_mask=True).convert("L"))
        else:
            alpha = np.array(remove(Image.fromarray(rgb), session=session, only_mask=True).convert("L"))
        secs = round(time.time() - t, 2)
        m, dropped = measure(rgb, alpha)
        rel = str(p.relative_to(ROOT))
        results.append({"file": rel, "white_border": round(wb, 3), "seconds": secs, **m})
        rows[rel] = tile(rgb, alpha, dropped, f"{m['biggest_dropped_vs_kept']:.2f} {m['coloured_dropped_vs_kept']:.2f}  {rel}")
        print(f"{secs:5.1f}s  big {m['biggest_dropped_vs_kept']:.3f}  col {m['coloured_dropped_vs_kept']:.3f}  {rel}",
              flush=True)
        if args.limit and len(results) >= args.limit:
            break

    results.sort(key=lambda r: -r["biggest_dropped_vs_kept"])
    times = [r["seconds"] for r in results[1:]] or [0]  # the first image includes the model load
    (out_dir / "report.json").write_text(json.dumps({
        "model": args.model, "count": len(results), "median_seconds": float(np.median(times)),
        "settings": {"NEAR_WHITE": NEAR_WHITE, "WHITE_BORDER_MIN": WHITE_BORDER_MIN, "SAT_MIN": SAT_MIN,
                     "DARK_MAX": DARK_MAX, "OPEN_PX": OPEN_PX},
        "images": results}, indent=1))
    sheets([rows[r["file"]] for r in results], out_dir, "sheet")
    print(f"{len(results)} images, median {np.median(times):.2f} s each -> {out_dir}")


if __name__ == "__main__":
    main()
