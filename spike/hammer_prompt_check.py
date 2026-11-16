"""Does rewording the hammer prompt give a single hammer with a thick, block-shaped head? Uses the GPU.

Usage (from the project folder):
    .venv\\Scripts\\python.exe spike\\hammer_prompt_check.py
    .venv\\Scripts\\python.exe spike\\hammer_prompt_check.py "another subject to try"

Draws the subject (Freeform, plain "noise" start, weighting on) with the same four seeds as
spike/hammer_start_check.py, through the app's own ConceptEngine.run. Nothing is drawn for the old prompt: its
takes for these seeds are already in spike/results/20261113-173048_hammer_start/noise/ and become row 1 of the
sheet. Writes spike/results/<time>_hammer_prompt/ with the takes, sheet.png (row 1 old prompt, row 2 new prompt)
and a .json with the full prompt, the weighted token chunks, times and the GPU peak. It stops before loading
anything if the GPU looks busy (caster/gpu.py busy_reason).
"""
import json
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
RESULTS = ROOT / "spike" / "results"
OLD_SUBJECT = "a heavy two-handed dwarven war hammer with a long wooden handle"
NEW_SUBJECT = "a dwarven war hammer with a (thick block-shaped iron head:1.3) and a long wooden handle"
SEEDS = [1804303097, 1804303098, 1804303099, 1804303100]
OLD_TAKES = RESULTS / "20261113-173048_hammer_start" / "noise"

from caster import config  # noqa: E402

config.setup_env()

from caster import gpu, styles, tokens  # noqa: E402


class Ctx:
    def progress(self, *a, **k):
        pass

    def check_cancel(self):
        pass


def main():
    subject = sys.argv[1] if len(sys.argv) > 1 else NEW_SUBJECT
    reason = gpu.busy_reason(gpu.snapshot())
    if reason:
        print(f"[prompt-check] not started: the GPU is {reason}. Nothing was loaded.", flush=True)
        return 2

    from PIL import Image, ImageDraw
    from caster.engines.concept import ConceptEngine

    tag = time.strftime("%Y%m%d-%H%M%S") + "_hammer_prompt"
    out_dir = RESULTS / tag
    out_dir.mkdir(parents=True)
    out = RESULTS / f"{tag}.json"
    prompt = styles.full_prompt(subject, "freeform", styles.load())
    prep = tokens.prepare(prompt, True)
    result = {"tag": tag, "subject": subject, "old_subject": OLD_SUBJECT, "prompt": prompt, "seeds": SEEDS,
              "weights": prep["weights"], "takes": [], "ok": False}
    print(f"[prompt-check] prompt: {prompt}", flush=True)
    print(f"[prompt-check] weights per chunk: {prep['weights']}", flush=True)
    sampler = gpu.PeakSampler()
    sampler.start()
    try:
        eng = ConceptEngine()
        eng.load(Ctx())
        r = eng.run({"run_dir": str(out_dir), "full_prompt": prompt, "seeds": SEEDS, "weighting": True,
                     "files": [f"seed{x}.png" for x in SEEDS], "size": 1024, "start": "noise"}, Ctx())
        for take in r["takes"]:
            result["takes"].append({"seed": take["seed"], "seconds": take["seconds"], "framing": take["framing"]})
            print(f"[prompt-check] seed {take['seed']}: {take['seconds']} s, crop {take['framing']['reason']}, "
                  f"peak {sampler.peak} MiB", flush=True)
        size = 320
        sheet = Image.new("RGB", (size * 4, size * 2), "white")
        draw = ImageDraw.Draw(sheet)
        for row, (folder, label) in enumerate(((OLD_TAKES, "old prompt"), (out_dir, "new prompt"))):
            for col, seed in enumerate(SEEDS):
                sheet.paste(Image.open(folder / f"seed{seed}.png").convert("RGB").resize((size, size)),
                            (col * size, row * size))
            draw.rectangle([0, row * size, 130, row * size + 22], fill="black")
            draw.text((6, row * size + 5), label, fill="white")
        sheet.save(out_dir / "sheet.png")
        result["ok"] = True
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"
        result["traceback"] = traceback.format_exc()
        print(result["traceback"], flush=True)
    finally:
        result["peak_gpu_used_mib"] = sampler.stop()
        out.write_text(json.dumps(result, indent=2))
        print(f"[prompt-check] ok={result['ok']} peak={result['peak_gpu_used_mib']} MiB  results: {out}", flush=True)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
