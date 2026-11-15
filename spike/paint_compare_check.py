"""Match front light, before/after on the painted model: paint the same shape again with the views as Qwen made them.

GPU run. Copies (read-only) from a finished library run: shape_clean.glb, model.glb (painted with the light-matched
views, kept as model_matched.glb) and the view cutouts, into spike/results/<stamp>_paint_compare/. Then runs the app's
own HunyuanEngine texture step there with colour_views = the unmatched cutouts, and saves model_unmatched.glb.
The paint's multiview model always uses seed 0 (vendor multiview_utils.py), and the shape is the same file, so the only
input that differs between the two models is the back/left colour views.

The engine runs in a child process inside a Windows Job Object with a per-process memory cap (CAP_GB), so running out
of memory fails the child instead of starving the machine. The parent records peak commit (psutil) and peak GPU.
Usage: .venv\\Scripts\\python.exe spike\\paint_compare_check.py <library_run_dir>
"""
import argparse
import json
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

CAP_GB = 24


def child(folder: Path) -> None:
    from caster import config
    config.setup_env()
    from caster.engines.base import JobContext
    from caster.engines.hunyuan import MV_SHAPE_MODEL, HunyuanEngine

    params = json.loads((folder / "params.json").read_text(encoding="utf-8"))
    log = lambda e: print(f"  {e.get('stage')} {e.get('detail') or ''}", flush=True)  # noqa: E731
    ctx = JobContext(log, threading.Event())
    engine = HunyuanEngine(profile=params["profile"], shape_model=MV_SHAPE_MODEL, family="cast_mv")
    t = time.time()
    engine.load(ctx)
    load_s = round(time.time() - t, 1)
    result = engine._run_texture({**params, "run_dir": str(folder)}, ctx)
    (folder / "model.glb").replace(folder / "model_unmatched.glb")
    (folder / "child.json").write_text(json.dumps({"load_s": load_s, **result}, indent=1), encoding="utf-8")


def watch(proc_pid: int, stop: threading.Event, peaks: dict) -> None:
    import psutil
    while not stop.is_set():
        try:
            p = psutil.Process(proc_pid)
            commit = sum(q.memory_info().private for q in [p, *p.children(recursive=True)])
            peaks["commit_gb"] = max(peaks["commit_gb"], commit / 2**30)
        except Exception:
            pass
        try:
            used = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                  capture_output=True, text=True, timeout=10).stdout.strip()
            peaks["gpu_mib"] = max(peaks["gpu_mib"], int(used.splitlines()[0]))
        except Exception:
            pass
        stop.wait(5)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir", nargs="?")
    ap.add_argument("--child", help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.child:
        child(Path(args.child))
        return

    from caster.engines import comfy
    run = Path(args.run_dir)
    recipe = json.loads((run / "recipe.json").read_text(encoding="utf-8"))
    texture_job = [j for j in recipe["jobs"] if j.get("params", {}).get("step") == "texture"][-1] \
        if "jobs" in recipe else None
    views = recipe["views"]
    unmatched = {name: (e.get("unmatched") or e)["nobg"] for name, e in views.items() if name != "front"}
    folder = ROOT / "spike" / "results" / f"{time.strftime('%Y%m%d-%H%M%S')}_paint_compare"
    (folder / "views").mkdir(parents=True)
    shutil.copy2(run / "shape_clean.glb", folder / "shape_clean.glb")
    shutil.copy2(run / "model.glb", folder / "model_matched.glb")
    for rel in {"views/front_nobg.png", *unmatched.values(),
                *(e["nobg"] for n, e in views.items() if n != "front")}:
        shutil.copy2(run / rel, folder / rel)
    profile = (texture_job or {}).get("params", {}).get("profile", 4)
    params = {"step": "texture", "front": "views/front_nobg.png", "colour_views": unmatched, "profile": profile}
    (folder / "params.json").write_text(json.dumps(params, indent=1), encoding="utf-8")
    print(f"folder {folder}\ncolour_views {unmatched}", flush=True)

    free = comfy.available_ram_gb()
    print(f"free RAM {free:.1f} GB, cap {CAP_GB} GB", flush=True)
    log = open(folder / "child.log", "w", encoding="utf-8")
    t0 = time.time()
    proc, job = comfy.start_in_job([sys.executable, "-u", __file__, "--child", str(folder)],
                                   memory_limit=CAP_GB * 2**30, cwd=str(ROOT), stdout=log, stderr=subprocess.STDOUT)
    stop, peaks = threading.Event(), {"commit_gb": 0.0, "gpu_mib": 0}
    threading.Thread(target=watch, args=(proc.pid, stop, peaks), daemon=True).start()
    try:
        code = proc.wait()
    finally:
        stop.set()
        job.close()
        log.close()
    report = {"exit_code": code, "total_s": round(time.time() - t0, 1), "cap_gb": CAP_GB, "free_ram_gb_before": round(free, 1),
              "peak_commit_gb": round(peaks["commit_gb"], 1), "peak_gpu_mib": peaks["gpu_mib"], "colour_views": unmatched}
    if (folder / "child.json").is_file():
        report["child"] = json.loads((folder / "child.json").read_text(encoding="utf-8"))
    (folder / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
