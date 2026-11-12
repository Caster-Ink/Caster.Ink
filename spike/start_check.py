"""Real-model checks for the white-edge start in ConceptEngine.run (engines/concept.py). Uses the GPU.

Usage (from the project folder):
    .venv\\Scripts\\python.exe spike\\start_check.py            exact match: the app path vs the tested images
    .venv\\Scripts\\python.exe spike\\start_check.py --styles   the other 9 styles x well, fox x 2 seeds

It stops before loading anything if the GPU looks busy (same rule as the app: caster/gpu.py busy_reason).
Exact match: ConceptEngine.run on the short barrel, seeds 1000-1003, with start "white_edges" must give round 2's
edge_50 takes (spike/results/20261112-134615_framing_latent) pixel for pixel, and with "noise" round 1's current
takes (spike/results/20261112-125003_framing_strength).
Styles: every style except freeform, through ConceptEngine.run with "white_edges", with Caster's crop check, the
background measure and one contact sheet (rows = styles; columns = well 1000, well 1001, fox 1000, fox 1001).
"""
import json
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "spike"))
RESULTS = ROOT / "spike" / "results"
REF = {"white_edges": (RESULTS / "20261112-134615_framing_latent", "barrel_short_edge_50_seed{seed}.png"),
       "noise": (RESULTS / "20261112-125003_framing_strength", "barrel_short_current_seed{seed}.png")}

from caster import config  # noqa: E402

config.setup_env()

from caster import gpu, styles  # noqa: E402
from framing_order_check import background  # noqa: E402
from framing_strength_check import SEEDS, SUBJECTS  # noqa: E402


class Ctx:
    def progress(self, *a, **k):
        pass

    def check_cancel(self):
        pass


def main():
    by_style = "--styles" in sys.argv[1:]
    reason = gpu.busy_reason(gpu.snapshot())
    if reason:
        print(f"[start-check] not started: the GPU is {reason}. Nothing was loaded.", flush=True)
        return 2

    from PIL import Image, ImageDraw
    from caster.engines.concept import ConceptEngine
    from caster.framing import remove_background

    data = styles.load()
    tag = time.strftime("%Y%m%d-%H%M%S") + ("_start_styles" if by_style else "_start_exact")
    out_dir = RESULTS / tag
    out_dir.mkdir(parents=True)
    out = RESULTS / f"{tag}.json"
    result = {"tag": tag, "ok": False, "checks": {}, "takes": [], "times_s": {}}
    sampler = gpu.PeakSampler()
    sampler.start()
    try:
        s = time.time()
        eng = ConceptEngine()
        eng.load(Ctx())
        result["times_s"]["load"] = round(time.time() - s, 1)
        print(f"[start-check] load: {result['times_s']['load']} s", flush=True)

        def run(name, prompt, seeds, start):
            run_dir = out_dir / name
            r = eng.run({"run_dir": str(run_dir), "full_prompt": prompt, "seeds": seeds,
                         "files": [f"seed{x}.png" for x in seeds], "size": 1024, "start": start}, Ctx())
            return run_dir, r["takes"]

        if not by_style:
            prompt = styles.full_prompt(SUBJECTS["barrel_short"], "freeform", data)
            for start, (ref_dir, pattern) in REF.items():
                run_dir, takes = run(start, prompt, SEEDS, start)
                for take in takes:
                    ref = Image.open(ref_dir / pattern.format(seed=take["seed"])).convert("RGB").tobytes()
                    same = Image.open(run_dir / take["file"]).convert("RGB").tobytes() == ref
                    result["checks"][f"{start}_seed{take['seed']}"] = same
                    print(f"[start-check] {start} seed {take['seed']}: {take['seconds']} s, start recorded "
                          f"{take['start']}, same as the tested image: {same}, peak {sampler.peak} MiB", flush=True)
            result["ok"] = all(result["checks"].values())
        else:
            names = [s["id"] for s in data["styles"] if s["id"] != "freeform"]
            for style in names:
                for subject in ("well", "fox"):
                    prompt = styles.full_prompt(SUBJECTS[subject], style, data)
                    run_dir, takes = run(f"{style}_{subject}", prompt, SEEDS[:2], "white_edges")
                    for take in takes:
                        img = Image.open(run_dir / take["file"])
                        bg = background(img, remove_background(img))
                        f = take["framing"]
                        result["takes"].append({"style": style, "subject": subject, "seed": take["seed"],
                                                "seconds": take["seconds"], "file": str(run_dir / take["file"]),
                                                "framing": f, "background": bg})
                        out.write_text(json.dumps(result, indent=2))
                        print(f"[start-check] {style} {subject} seed {take['seed']}: {take['seconds']} s, crop "
                              f"{f['reason']}, near-white {bg['near_white']}, peak {sampler.peak} MiB", flush=True)
            size = 256
            sheet = Image.new("RGB", (size * 4, size * len(names)), "white")
            draw = ImageDraw.Draw(sheet)
            for r, style in enumerate(names):
                for c, (subject, seed) in enumerate([(s, x) for s in ("well", "fox") for x in SEEDS[:2]]):
                    p = out_dir / f"{style}_{subject}" / f"seed{seed}.png"
                    if p.exists():
                        sheet.paste(Image.open(p).resize((size, size)), (c * size, r * size))
                draw.text((4, r * size + 4), style, fill="red")
            sheet.save(out_dir / "sheet_styles.png")
            per = {}
            for t in result["takes"]:
                p = per.setdefault(t["style"], {"crop_pass": 0, "takes": 0, "near_white": []})
                p["crop_pass"] += t["framing"]["ok"]
                p["takes"] += 1
                if t["background"]["near_white"] is not None:
                    p["near_white"].append(t["background"]["near_white"])
            result["summary"] = {k: {"crop_pass": f"{v['crop_pass']}/{v['takes']}",
                                     "mean_near_white": round(sum(v["near_white"]) / len(v["near_white"]), 3)
                                     if v["near_white"] else None} for k, v in per.items()}
            for k, v in result["summary"].items():
                print(f"[start-check] {k}: {v}", flush=True)
            result["ok"] = True
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"
        result["traceback"] = traceback.format_exc()
        print(result["traceback"], flush=True)
    finally:
        result["peak_gpu_used_mib"] = sampler.stop()
        out.write_text(json.dumps(result, indent=2))
        print(f"[start-check] ok={result['ok']} peak={result['peak_gpu_used_mib']} MiB  results: {out}", flush=True)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
