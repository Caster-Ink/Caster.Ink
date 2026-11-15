"""Even out the lighting of extra views: way B, a CPU brightness/colour match to the relit front.

Reads a run's views (read only), copies them into spike/results/<stamp>_view_light/ and writes there:
  - stats.json: mean/spread of the object pixels (alpha >= 128 in the _nobg image) per view, in Lab
  - <view>_B1_nobg.png: brightness only. Lab L of the object pixels moved to the front's mean and spread; colour (a, b) untouched
  - <view>_B2_nobg.png: brightness and colour. Lab L, a and b each moved to the front's mean and spread
  - sheet.png: one row per view: original, (A if present), B1, B2, front
Way A (Qwen relight) is a separate GPU run: --relit <view>=<path> adds its _nobg images to the sheet.
No GPU. Usage: .venv\\Scripts\\python.exe spike\\view_light_check.py <run_dir> [--relit back=path ...]
"""
import argparse
import json
import shutil
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from skimage import color

ROOT = Path(__file__).resolve().parents[1]
VIEWS = ("back", "left", "right")
TILE = 384


def load(path: Path):
    rgba = np.asarray(Image.open(path).convert("RGBA")).astype(np.float64) / 255
    return rgba[..., :3], rgba[..., 3], rgba[..., 3] >= 0.5


def lab_stats(rgb, mask):
    lab = color.rgb2lab(rgb)[mask]
    return {"mean": lab.mean(0).round(2).tolist(), "std": lab.std(0).round(2).tolist(),
            "rgb_mean": (rgb[mask].mean(0) * 255).round(1).tolist()}


def match(rgb, mask, ref_rgb, ref_mask, channels):
    """Moves the chosen Lab channels of the object pixels to the reference's mean and spread."""
    lab = color.rgb2lab(rgb)
    ref = color.rgb2lab(ref_rgb)[ref_mask]
    obj = lab[mask]
    for c in channels:
        m, s = obj[:, c].mean(), obj[:, c].std()
        rm, rs = ref[:, c].mean(), ref[:, c].std()
        obj[:, c] = (obj[:, c] - m) * (rs / max(s, 1e-6)) + rm
    obj[:, 0] = obj[:, 0].clip(0, 100)
    lab[mask] = obj
    out = color.lab2rgb(lab).clip(0, 1)
    return np.where(mask[..., None], out, rgb)


def save_rgba(path: Path, rgb, alpha):
    arr = np.dstack([rgb, alpha]) * 255
    Image.fromarray(arr.round().astype(np.uint8), "RGBA").save(path)


def tile(path: Path, label: str):
    im = Image.open(path).convert("RGBA")
    bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
    bg.alpha_composite(im)
    t = bg.convert("RGB").resize((TILE, TILE), Image.LANCZOS)
    canvas = Image.new("RGB", (TILE, TILE + 28), "white")
    canvas.paste(t, (0, 28))
    ImageDraw.Draw(canvas).text((8, 6), label, fill="black")
    return canvas


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir", help="a run folder that has views/ (front_nobg.png and the extra views)")
    ap.add_argument("--relit", action="append", default=[], help="view=path to a relit _nobg image (way A)")
    ap.add_argument("--out", help="write into this results folder instead of a new one")
    args = ap.parse_args()
    run = Path(args.run_dir)
    out = Path(args.out) if args.out else ROOT / "spike/results" / (time.strftime("%Y%m%d-%H%M%S") + "_view_light")
    out.mkdir(parents=True, exist_ok=True)
    relit = dict(item.split("=", 1) for item in args.relit)

    for name in ("front",) + VIEWS:  # copies, so nothing in the run folder is touched
        for suffix in ("", "_nobg"):
            src = run / "views" / f"{name}{suffix}.png"
            if src.is_file() and not (out / src.name).exists():
                shutil.copy2(src, out / src.name)

    f_rgb, _, f_mask = load(out / "front_nobg.png")
    stats = {"front": lab_stats(f_rgb, f_mask)}
    rows = []
    for v in VIEWS:
        if not (out / f"{v}_nobg.png").is_file():
            continue
        rgb, alpha, mask = load(out / f"{v}_nobg.png")
        stats[v] = lab_stats(rgb, mask)
        for tag, channels in (("B1", (0,)), ("B2", (0, 1, 2))):
            t = time.time()
            res = match(rgb, mask, f_rgb, f_mask, channels)
            save_rgba(out / f"{v}_{tag}_nobg.png", res, alpha)
            stats[f"{v}_{tag}"] = {**lab_stats(res, mask), "seconds": round(time.time() - t, 2)}
        row = [tile(out / f"{v}_nobg.png", f"{v}: original  L={stats[v]['mean'][0]:.0f}")]
        if v in relit:
            a_rgb, _, a_mask = load(Path(relit[v]))
            stats[f"{v}_A"] = lab_stats(a_rgb, a_mask)
            row.append(tile(Path(relit[v]), f"{v}: A Qwen relight  L={stats[f'{v}_A']['mean'][0]:.0f}"))
        row += [tile(out / f"{v}_B1_nobg.png", f"{v}: B1 brightness only  L={stats[f'{v}_B1']['mean'][0]:.0f}"),
                tile(out / f"{v}_B2_nobg.png", f"{v}: B2 brightness+colour  L={stats[f'{v}_B2']['mean'][0]:.0f}"),
                tile(out / "front_nobg.png", f"front (relit)  L={stats['front']['mean'][0]:.0f}")]
        rows.append(row)

    cols = max(len(r) for r in rows)
    sheet = Image.new("RGB", (cols * TILE, len(rows) * (TILE + 28)), "white")
    for y, row in enumerate(rows):
        for x, t in enumerate(row):
            sheet.paste(t, (x * TILE, y * (TILE + 28)))
    sheet.save(out / "sheet.png")
    (out / "stats.json").write_text(json.dumps(stats, indent=1), encoding="utf-8")
    print(out)
    for k, s in stats.items():
        print(f"{k:10s} L/a/b mean {s['mean']}  std {s['std']}")


if __name__ == "__main__":
    main()
