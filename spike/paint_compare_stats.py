"""Compare the baked textures of model_unmatched.glb and model_matched.glb in a paint_compare folder (CPU, read-only).

Checks that both models share the mesh and UV layout, then measures Lab L of the texture, overall and per side of the
model (texels grouped by the direction of the face normal they belong to), and writes diff.png (where they differ).
Usage: .venv\\Scripts\\python.exe spike\\paint_compare_stats.py <paint_compare_folder>
"""
import json
import sys
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image
from skimage import color

folder = Path(sys.argv[1])


def load(name):
    scene = trimesh.load(folder / name, force="scene")
    mesh = list(scene.geometry.values())[0]
    tex = mesh.visual.material.baseColorTexture
    return mesh, np.asarray(tex.convert("RGB"))


ma, ta = load("model_unmatched.glb")
mb, tb = load("model_matched.glb")
same_mesh = ma.vertices.shape == mb.vertices.shape and np.allclose(ma.vertices, mb.vertices)
same_uv = ma.visual.uv.shape == mb.visual.uv.shape and np.allclose(ma.visual.uv, mb.visual.uv)
print("same mesh", same_mesh, "same uv", same_uv, "texture", ta.shape, tb.shape)

# Texel -> side: rasterise each face's normal direction into the UV atlas (nearest face centre is enough here).
h, w = ta.shape[:2]
side = np.full((h, w), -1, np.int8)
names = ["+x", "-x", "+y", "-y", "+z", "-z"]
normals = ma.face_normals
axis = np.abs(normals).argmax(1)
sign = np.take_along_axis(normals, axis[:, None], 1)[:, 0] < 0
label = axis * 2 + sign
uv = ma.visual.uv
for f, lab in zip(ma.faces, label):
    p = uv[f] * [w - 1, h - 1]
    p[:, 1] = (h - 1) - p[:, 1]
    x0, y0 = np.floor(p.min(0)).astype(int)
    x1, y1 = np.ceil(p.max(0)).astype(int)
    if x1 - x0 > 64 or y1 - y0 > 64:
        continue
    yy, xx = np.mgrid[y0:y1 + 1, x0:x1 + 1]
    a, b, c = p
    d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
    if abs(d) < 1e-9:
        continue
    l1 = ((b[1] - c[1]) * (xx - c[0]) + (c[0] - b[0]) * (yy - c[1])) / d
    l2 = ((c[1] - a[1]) * (xx - c[0]) + (a[0] - c[0]) * (yy - c[1])) / d
    inside = (l1 >= -0.01) & (l2 >= -0.01) & (1 - l1 - l2 >= -0.01)
    yy, xx = yy[inside], xx[inside]
    ok = (yy >= 0) & (yy < h) & (xx >= 0) & (xx < w)
    side[yy[ok], xx[ok]] = lab

la = color.rgb2lab(ta / 255.0)
lb = color.rgb2lab(tb / 255.0)
report = {"same_mesh": bool(same_mesh), "same_uv": bool(same_uv), "sides": {}}
for i, n in enumerate(names):
    m = side == i
    if m.sum() < 100:
        continue
    report["sides"][n] = {"texels": int(m.sum()),
                          "L_unmatched": round(float(la[..., 0][m].mean()), 1),
                          "L_matched": round(float(lb[..., 0][m].mean()), 1),
                          "a_unmatched": round(float(la[..., 1][m].mean()), 1), "a_matched": round(float(lb[..., 1][m].mean()), 1),
                          "b_unmatched": round(float(la[..., 2][m].mean()), 1), "b_matched": round(float(lb[..., 2][m].mean()), 1)}
used = side >= 0
dl = lb[..., 0] - la[..., 0]
report["all"] = {"texels": int(used.sum()), "L_unmatched": round(float(la[..., 0][used].mean()), 1),
                 "L_matched": round(float(lb[..., 0][used].mean()), 1),
                 "share_changed_over_2L": round(float((np.abs(dl[used]) > 2).mean()), 3)}
# diff.png: grey = same, brighter in matched = orange, darker in matched = blue
vis = np.full((h, w, 3), 40, np.uint8)
vis[used] = 90
up, down = used & (dl > 2), used & (dl < -2)
vis[up] = (np.clip(120 + dl[up][:, None] * 6, 0, 255) * [1, 0.6, 0.2]).astype(np.uint8)
vis[down] = (np.clip(120 - dl[down][:, None] * 6, 0, 255) * [0.2, 0.5, 1]).astype(np.uint8)
Image.fromarray(vis).save(folder / "diff.png")
Image.fromarray(np.concatenate([ta, tb], 1)).save(folder / "textures_unmatched_matched.png")
(folder / "texture_stats.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
print(json.dumps(report, indent=1))
