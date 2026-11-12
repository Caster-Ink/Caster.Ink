"""Milestone 5 dry run, CPU only. Reads the library and changes nothing in it.

Part 1: what the shell rule would remove from every finished cast's shape.glb.
Part 2: the cutout clean-up on every prompt run's picked concept; before/after sheets in spike/results.

Usage (from the project folder):  .venv\\Scripts\\python.exe spike\\cleanup_dryrun.py [shells|cutouts]
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from caster import config  # noqa: E402

config.setup_env()
from caster import cutout, meshcheck  # noqa: E402
from caster.framing import remove_background  # noqa: E402

LIB = ROOT / "library"
OUT = ROOT / "spike" / "results"
MAGENTA = (255, 0, 255)


def done_runs():
    for d in sorted(p for p in LIB.iterdir() if (p / "recipe.json").is_file()):
        r = json.loads((d / "recipe.json").read_text(encoding="utf-8"))
        if r["state"] == "done":
            yield d, r


def label(r):
    return (r.get("prompt") or r.get("upload_name") or "image")[:30]


def shells_part():
    print(f"{'run':<31}{'faces':>9}{'pieces':>8}{'kept':>6}{'biggest removed':>17}{'smallest kept':>15}"
          f"{'watertight':>18}{'degenerate':>11}{'seconds':>9}")
    for d, r in done_runs():
        s = trimesh.load(d / r["files"]["shape"])
        mesh = trimesh.util.concatenate(list(s.geometry.values())) if hasattr(s, "geometry") else s
        t = time.time()
        out, rep = meshcheck.clean(mesh)
        secs = time.time() - t
        gone = [p["frac"] for p in rep["pieces"] if not p["kept"]]
        kept = [p["frac"] for p in rep["pieces"] if p["kept"]]
        before = meshcheck._merged(mesh).is_watertight
        print(f"{label(r):<31}{rep['faces_before']:>9}{rep['pieces_before']:>8}{rep['pieces_kept']:>6}"
              f"{(f'{max(gone):.3%}' if gone else '-'):>17}{min(kept):>15.2%}"
              f"{f'{before} -> {out.is_watertight}':>18}{rep['degenerate_removed']:>11}{secs:>9.1f}")


def on_colour(rgba, colour=MAGENTA):
    bg = Image.new("RGBA", rgba.size, colour + (255,))
    bg.alpha_composite(rgba)
    return bg.convert("RGB")


def cutouts_part():
    tiles, rows = [], []
    for d, r in done_runs():
        if r["source"] != "prompt":
            continue
        src = Image.open(d / r["input"]).convert("RGB")
        t = time.time()
        raw = remove_background(src)
        t_remove = time.time() - t
        t = time.time()
        cleaned, rep = cutout.clean(raw, source=src)
        t_clean = time.time() - t
        rows.append(f"{label(r):<31} soft {rep['soft_px']:>6}  strand px removed {rep['strand_px_removed']:>6}"
                    f"{' (SKIPPED: thin object)' if rep['strands_skipped'] else '':<23} islands {rep['islands_removed']:>3}"
                    f"  edge px {rep['edge_px']:>6}, decontaminated {rep['edge_px_decontaminated']:>6}"
                    f"  kept {rep['kept_px']:>7}  remove {t_remove:.2f} s  clean {t_clean:.2f} s")
        tiles.append((label(r), raw, cleaned, d, r))
    print("\n".join(rows))

    # every run: raw and cleaned next to each other
    size = 340
    sheet = Image.new("RGB", (size * 4, (size + 22) * ((len(tiles) + 1) // 2)), (20, 20, 24))
    draw = ImageDraw.Draw(sheet)
    for i, (name, raw, cleaned, _, _) in enumerate(tiles):
        x, y = (i % 2) * size * 2, (i // 2) * (size + 22)
        sheet.paste(on_colour(raw).resize((size, size)), (x, y + 22))
        sheet.paste(on_colour(cleaned).resize((size, size)), (x + size, y + 22))
        draw.text((x + 4, y + 5), f"{name}  (left: before, right: cleaned)", fill=(235, 235, 235))
    sheet.save(OUT / "m5_cutouts_all.jpg", quality=90)

    # the cat, zoomed in
    name, raw, cleaned, d, r = next(t for t in tiles if "black cat" in t[0])
    boxes = [("tail", (130, 150, 370, 500)), ("whiskers", (380, 340, 830, 560)), ("paw", (240, 780, 720, 990))]
    w = 620
    heights = [round(w * (b[3] - b[1]) / (b[2] - b[0])) for _, b in boxes]
    cat = Image.new("RGB", (w * 2 + 10, sum(heights) + 10 * len(boxes)), (20, 20, 24))
    y = 0
    for (_, box), h in zip(boxes, heights):
        cat.paste(on_colour(raw).crop(box).resize((w, h), Image.LANCZOS), (0, y))
        cat.paste(on_colour(cleaned).crop(box).resize((w, h), Image.LANCZOS), (w + 10, y))
        y += h + 10
    cat.save(OUT / "m5_cat_detail.jpg", quality=92)

    # is the old remover (bgcolor white) really mixing edges toward white?
    old = np.asarray(Image.open(d / r["files"]["nobg"]).convert("RGBA")).astype(float)
    new = np.asarray(raw).astype(float)
    soft = (new[..., 3] > 10) & (new[..., 3] < 245)
    print(f"\ncat edge pixels ({int(soft.sum())}): mean brightness in the old saved cutout "
          f"{old[..., :3][soft].mean():.0f}, in rembg without bgcolor {new[..., :3][soft].mean():.0f}")
    print(f"cat colour under fully transparent pixels: old {old[..., :3][old[..., 3] == 0].mean():.0f}, "
          f"cleaned {np.asarray(cleaned)[..., :3][np.asarray(cleaned)[..., 3] == 0].mean():.0f}")


what = sys.argv[1] if len(sys.argv) > 1 else "all"
if what in ("all", "shells"):
    shells_part()
if what in ("all", "cutouts"):
    cutouts_part()
