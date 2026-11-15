"""Even out the lighting of extra views: way A, the app's Qwen relight (views.relight_workflow / RELIGHT_PROMPT) on a view.

GPU run. Uses the app's own QwenEngine, so the input is the view's _nobg on white (as the front relight does) and the
output gets the same cutout as every made view. ComfyUI is started in a job object with a per-process memory cap.
Reads the view cutouts from a view_light results folder (made by spike/view_light_check.py, copies of the run),
writes <view>_A.png and <view>_A_nobg.png into that same folder, plus relight_A.json.
Usage: .venv\\Scripts\\python.exe spike\\view_relight_check.py <results_folder> [--views back,left] [--seed 1378257329]
"""
import argparse
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from caster.engines import comfy, qwen  # noqa: E402
from caster.engines.base import JobContext  # noqa: E402

CAP_BYTES = 26 * 2**30  # ComfyUI committed about 21 GB during views (measured 2026-11-09); the cap stops it at 26 GB


class CappedComfyServer(comfy.ComfyServer):
    def start(self, timeout: float = 240) -> None:
        original = comfy.start_in_job
        comfy.start_in_job = lambda args, **kw: original(args, memory_limit=CAP_BYTES, **kw)
        try:
            super().start(timeout)
        finally:
            comfy.start_in_job = original


def watch_gpu(stop: threading.Event, peak: list):
    while not stop.is_set():
        try:
            used = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                  capture_output=True, text=True, timeout=10).stdout.strip()
            peak[0] = max(peak[0], int(used.splitlines()[0]))
        except Exception:
            pass
        stop.wait(5)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--views", default="back,left")
    ap.add_argument("--seed", type=int, default=1378257329)  # the seed the run's front relight used
    args = ap.parse_args()
    folder = Path(args.folder)
    names = [v for v in args.views.split(",") if v]
    for v in names:
        if not (folder / f"{v}_nobg.png").is_file():
            raise SystemExit(f"missing {folder / f'{v}_nobg.png'}")

    qwen.preflight()  # ComfyUI, model files, and at least 18 GB free RAM
    print(f"free RAM {comfy.available_ram_gb():.1f} GB, cap per process {CAP_BYTES / 2**30:.0f} GB", flush=True)
    log = lambda e: print(f"  {e.get('stage')} {e.get('detail') or ''}", flush=True)  # noqa: E731
    ctx = JobContext(log, threading.Event())
    engine = qwen.QwenEngine(server=CappedComfyServer())
    stop, peak = threading.Event(), [0]
    threading.Thread(target=watch_gpu, args=(stop, peak), daemon=True).start()
    report = {"seed": args.seed, "cap_gb": CAP_BYTES / 2**30, "views": {}}
    t0 = time.time()
    try:
        engine.load(ctx)
        report["load_s"] = round(time.time() - t0, 1)
        for v in names:
            task = {"kind": "relight", "image": f"{v}_nobg.png", "seed": args.seed, "out": f"{v}_A.png", "nobg": f"{v}_A_nobg.png"}
            made = engine.run({"run_dir": str(folder), "tasks": [task]}, ctx)
            report["views"][v] = made["views"]["front"]  # the engine files every relight under "front"
            print(f"{v}: {report['views'][v]['seconds']} s", flush=True)
    finally:
        engine.close()
        stop.set()
        report["total_s"] = round(time.time() - t0, 1)
        report["peak_gpu_mib"] = peak[0]
        (folder / "relight_A.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
        print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
