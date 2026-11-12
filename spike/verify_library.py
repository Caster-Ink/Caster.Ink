"""Milestone 4 check: every finished run in the library has a consistent recipe and a usable textured GLB.

Usage (from the project folder):  .venv\\Scripts\\python.exe spike\\verify_library.py [library_dir]
Read-only: it never changes the library.
"""
import json
import sys
from pathlib import Path

import trimesh

ROOT = Path(__file__).resolve().parents[1]
lib = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "library"
problems_total = 0
rows = []
for d in sorted(p for p in lib.iterdir() if (p / "recipe.json").is_file()):
    r = json.loads((d / "recipe.json").read_text(encoding="utf-8"))
    problems = []
    if r["state"] == "done":
        for key in {"shape", "model", "nobg", "thumb", *r["files"]}:  # the four basics, plus whatever the run lists
            if not (d / r["files"].get(key, "__missing__")).is_file():
                problems.append(f"file '{key}' missing")
        for name, v in (r.get("views") or {}).items():
            for key in ("file", "nobg"):
                if not (d / v[key]).is_file():
                    problems.append(f"view '{name}' file '{key}' missing")
        c = r.get("cast") or {}
        if r.get("input") != c.get("image"):
            problems.append(f"input {r.get('input')} != cast image {c.get('image')}")
        if r["source"] == "prompt":
            picked = next((t for t in r["concepts"]["takes"] if t["take"] == r["picked_take"]), None)
            if picked is None or picked["file"] != r["input"]:
                problems.append("picked take does not match input")
        try:
            scene = trimesh.load(d / r["files"]["model"])
            geom = list(scene.geometry.values())[0] if hasattr(scene, "geometry") else scene
            tex = getattr(getattr(geom.visual, "material", None), "baseColorTexture", None)
            has_uv = getattr(geom.visual, "uv", None) is not None
            if not has_uv:
                problems.append("model has no UVs")
            if tex is None:
                problems.append("model has no base-color texture")
            glb = f"{len(geom.faces)} faces, uv={has_uv}, tex={None if tex is None else tex.size}"
        except Exception as e:
            problems.append(f"model.glb unreadable: {e}")
            glb = "?"
        t = c.get("times_s", {})
        rows.append(f"{r['state']:<5} {r['source']:<6} {(r['prompt'] or r.get('upload_name') or '')[:38]:<38} "
                    f"seed {c.get('seed')} cast {t.get('job_total')} s (load {t.get('load')}) "
                    f"peak {c.get('peak_gpu_mib')} MiB | {glb}" + (f" | PROBLEMS: {problems}" if problems else ""))
    else:
        rows.append(f"{r['state']:<5} {r['source']:<6} {(r['prompt'] or r.get('upload_name') or '')[:38]:<38} "
                    f"(not finished{': ' + (r.get('error') or '')[:60] if r.get('error') else ''})")
    problems_total += len(problems)
print("\n".join(rows))
print(f"\n{len(rows)} runs, {problems_total} problems")
sys.exit(1 if problems_total else 0)
