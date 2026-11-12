"""Milestone 6 check, CPU only. Reads the library and writes only to the output folder given.

For every finished cast: printability report at 100 mm, then STL and zipped OBJ written and read back.
Also renders front and side views of some STLs as they would sit on the print bed.

Usage (from the project folder):  .venv\\Scripts\\python.exe spike\\export_check.py <output_dir>
"""
import json
import sys
import time
import zipfile
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from caster import export, meshcheck  # noqa: E402

LIB = ROOT / "library"
OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)
HEIGHT = 100.0
RENDER = ("20261108-114144-image", "20261108-115014", "dwarven", "rowboat")
TILE = 420

problems = 0
tiles = []
header = f"{'run':<31}{'size w x d x h mm':>22}{'tight':>6}{'norm':>5}{'degen':>6}{'selfX':>7}{'pieces':>7}{'base mm2':>9}{'base %':>7}" \
         f"{'chk s':>7}{'stl s':>6}{'obj s':>6}"
print(header)


def flag(report, cid):
    return next(c for c in report["checks"] if c["id"] == cid)


def render(stl, view):
    """Shaded render on the print bed. view: 'front' looks along +Y, 'side' looks along -X. Z is up on screen."""
    v, f = stl.vertices, stl.faces
    across, depth = (v[:, 0], v[:, 1]) if view == "front" else (v[:, 1], -v[:, 0])
    scale = TILE * 0.8 / max(np.ptp(across), np.ptp(v[:, 2]), 1e-6)
    cx = (across.max() + across.min()) / 2
    light = np.array([0.0, -1.0, 0.0]) if view == "front" else np.array([1.0, 0.0, 0.0])
    shade = 60 + 180 * np.clip(stl.face_normals @ light, 0, 1)
    img = Image.new("RGB", (TILE, TILE), (24, 26, 32))
    d = ImageDraw.Draw(img)
    bed_y = TILE * 0.92
    d.line([(10, bed_y), (TILE - 10, bed_y)], fill=(224, 138, 60), width=2)
    for i in np.argsort(-depth[f].mean(1)):  # far to near; depth grows away from the viewer
        pts = [(float((across[j] - cx) * scale + TILE / 2), float(bed_y - v[j, 2] * scale)) for j in f[i]]
        s = int(shade[i])
        d.polygon(pts, fill=(s, s, s))
    return img


for d in sorted(p for p in LIB.iterdir() if (p / "recipe.json").is_file()):
    r = json.loads((d / "recipe.json").read_text(encoding="utf-8"))
    if r["state"] != "done":
        continue
    name = (r.get("prompt") or r.get("upload_name") or "image")[:30]
    mesh = meshcheck.load_mesh(d / r["files"]["model"])
    rep = meshcheck.print_check(mesh, HEIGHT)
    t = time.time()
    stl_path = export.write_stl(mesh, HEIGHT, OUT / f"{d.name}.stl")
    t_stl = time.time() - t
    t = time.time()
    zip_path = export.write_obj_zip(mesh, HEIGHT, OUT / f"{d.name}.zip")
    t_obj = time.time() - t

    bad = []
    stl = trimesh.load(stl_path)
    if abs(stl.extents[2] - HEIGHT) > 0.01:
        bad.append(f"stl height {stl.extents[2]}")
    if abs(stl.bounds[0][2]) > 1e-3:
        bad.append(f"stl bottom at {stl.bounds[0][2]}")
    if not stl.is_watertight:
        bad.append("stl not watertight")
    unpack = OUT / "unpack" / d.name
    with zipfile.ZipFile(zip_path) as z:
        if len(z.namelist()) != 3:
            bad.append(f"zip has {z.namelist()}")
        z.extractall(unpack)
    obj = trimesh.load(unpack / "model.obj")
    if abs(obj.extents[1] - HEIGHT) > 0.01:
        bad.append(f"obj height {obj.extents[1]}")
    if getattr(obj.visual.material, "image", None) is None:
        bad.append("obj has no texture")
    problems += len(bad)

    s = rep["size_mm"]
    base = flag(rep, "flat_base")
    print(f"{name:<31}{f'''{s['width']:.0f} x {s['depth']:.0f} x {s['height']:.0f}''':>22}"
          f"{flag(rep, 'watertight')['status']:>6}{flag(rep, 'normals')['status']:>5}{flag(rep, 'degenerate')['count']:>6}"
          f"{flag(rep, 'self_intersections')['count']:>7}{flag(rep, 'shells')['count']:>7}{base['base_mm2']:>9.0f}"
          f"{base['footprint_share']:>7.0%}{rep['seconds']:>7.2f}{t_stl:>6.2f}{t_obj:>6.2f}"
          + (f"  PROBLEMS: {bad}" if bad else ""))
    if any(key in d.name for key in RENDER):
        tiles.append((name, render(stl, "front"), render(stl, "side")))

print(f"\n{problems} problems in the exported files")
sheet = Image.new("RGB", (TILE * 2 * 2, (TILE + 22) * ((len(tiles) + 1) // 2)), (20, 20, 24))
draw = ImageDraw.Draw(sheet)
for i, (name, front, side) in enumerate(tiles):
    x, y = (i % 2) * TILE * 2, (i // 2) * (TILE + 22)
    draw.text((x + 6, y + 5), f"{name}  (left: front, right: side)", fill=(235, 235, 235))
    sheet.paste(front, (x, y + 22))
    sheet.paste(side, (x + TILE, y + 22))
sheet.save(OUT / "stl_views.jpg", quality=90)
sys.exit(1 if problems else 0)
