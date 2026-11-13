"""Compare two cutout_check runs on the same images: which images changed most, as side-by-side sheets.

    python spike/cutout_compare.py RUN_A RUN_B [--top 24] [--models a,b] [--crop-b]

Re-runs the remover for the listed images only (CPU), so the sheets show the actual cutouts. Each row: source,
cutout A on magenta, cutout B on magenta. Sorted by the change in "biggest removed not-white region".
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "spike"))
import cutout_check as cc  # noqa: E402


def cut(rgb, session, crop, remove):
    mn, mx = rgb.min(-1).astype(int), rgb.max(-1).astype(int)
    nw = ((mx - mn) > cc.SAT_MIN) | (mn < cc.DARK_MAX)
    if not crop or not nw.any():
        return np.array(remove(Image.fromarray(rgb), session=session, only_mask=True).convert("L"))
    ys, xs = np.nonzero(nw)
    h, w = rgb.shape[:2]
    pad = int(0.08 * max(h, w))
    x0, y0, x1, y1 = max(0, xs.min() - pad), max(0, ys.min() - pad), min(w, xs.max() + pad + 1), min(h, ys.max() + pad + 1)
    a = np.zeros((h, w), np.uint8)
    a[y0:y1, x0:x1] = np.array(remove(Image.fromarray(rgb[y0:y1, x0:x1]), session=session, only_mask=True).convert("L"))
    return a


def on_magenta(rgb, alpha, size):
    a = (alpha.astype(np.float32) / 255)[..., None]
    return Image.fromarray((rgb * a + np.array([255, 0, 255]) * (1 - a)).astype(np.uint8)).resize((size, size), Image.LANCZOS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_a")
    ap.add_argument("run_b")
    ap.add_argument("--top", type=int, default=24)
    args = ap.parse_args()
    ra = json.loads((Path(args.run_a) / "report.json").read_text())
    rb = json.loads((Path(args.run_b) / "report.json").read_text())
    crop_a, crop_b = Path(args.run_a).name.endswith("_crop"), Path(args.run_b).name.endswith("_crop")
    a = {r["file"]: r for r in ra["images"]}
    b = {r["file"]: r for r in rb["images"]}
    rows = sorted(a, key=lambda f: -abs(a[f]["biggest_dropped_vs_kept"] - b[f]["biggest_dropped_vs_kept"]))[:args.top]

    from caster import config
    config.setup_env()
    from rembg import new_session, remove
    sa = new_session(ra["model"], providers=["CPUExecutionProvider"])
    sb = sa if rb["model"] == ra["model"] else new_session(rb["model"], providers=["CPUExecutionProvider"])

    size = 256
    tiles = []
    for f in rows:
        rgb = np.array(Image.open(ROOT / f).convert("RGB"))
        row = Image.new("RGB", (size * 3, size + 18), "white")
        row.paste(Image.fromarray(rgb).resize((size, size), Image.LANCZOS), (0, 18))
        row.paste(on_magenta(rgb, cut(rgb, sa, crop_a, remove), size), (size, 18))
        row.paste(on_magenta(rgb, cut(rgb, sb, crop_b, remove), size), (2 * size, 18))
        label = f"{a[f]['biggest_dropped_vs_kept']:.2f} -> {b[f]['biggest_dropped_vs_kept']:.2f}  {f}"
        ImageDraw.Draw(row).text((4, 3), label[:110], fill="black")
        tiles.append(row)
    out = Path(args.run_b)
    cc.sheets(tiles, out, f"compare_vs_{Path(args.run_a).name}")
    print("sheets in", out)


if __name__ == "__main__":
    main()
