"""Which hammer wording usually gives one hammer with a thick, block-shaped head? Uses the GPU.

Usage (from the project folder):
    .venv\\Scripts\\python.exe spike\\hammer_wording_check.py

Draws each wording below (Freeform, plain "noise" start, weighting off) with the same 8 seeds, through the app's
own ConceptEngine.run, loading the model once. The old prompt is drawn again as row 1, so every row has the same
8 seeds. Seeds 1-4 are the ones spike/hammer_start_check.py and hammer_prompt_check.py used. Writes
spike/results/<time>_hammer_wording/<label>/seed<N>.png, sheet.png (one row per wording) and a .json with the
full prompts, times, crop checks and the GPU peak. It stops before loading anything if the GPU looks busy
(caster/gpu.py busy_reason).
"""
import json
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
RESULTS = ROOT / "spike" / "results"
WORDINGS = [
    ("old", "a heavy two-handed dwarven war hammer with a long wooden handle"),
    ("sledgehammer", "a dwarven sledgehammer with a thick rectangular steel head and a long wooden handle"),
    ("square_head", "a large dwarven war hammer with a heavy square iron head and a long wooden handle"),
    ("maul", "a massive dwarven maul with a chunky block-shaped iron head and a long wooden handle"),
]
SEEDS = [1804303097 + i for i in range(8)]

from caster import config  # noqa: E402

config.setup_env()

from caster import gpu, styles  # noqa: E402


class Ctx:
    def progress(self, *a, **k):
        pass

    def check_cancel(self):
        pass


def main():
    reason = gpu.busy_reason(gpu.snapshot())
    if reason:
        print(f"[wording-check] not started: the GPU is {reason}. Nothing was loaded.", flush=True)
        return 2

    from PIL import Image, ImageDraw
    from caster.engines.concept import ConceptEngine

    tag = time.strftime("%Y%m%d-%H%M%S") + "_hammer_wording"
    out_dir = RESULTS / tag
    out_dir.mkdir(parents=True)
    out = RESULTS / f"{tag}.json"
    data = styles.load()
    result = {"tag": tag, "seeds": SEEDS, "wordings": [], "ok": False}
    sampler = gpu.PeakSampler()
    sampler.start()
    try:
        eng = ConceptEngine()
        eng.load(Ctx())
        for label, subject in WORDINGS:
            prompt = styles.full_prompt(subject, "freeform", data)
            r = eng.run({"run_dir": str(out_dir / label), "full_prompt": prompt, "seeds": SEEDS, "weighting": False,
                         "files": [f"seed{x}.png" for x in SEEDS], "size": 1024, "start": "noise"}, Ctx())
            row = {"label": label, "subject": subject, "prompt": prompt, "takes": []}
            for take in r["takes"]:
                row["takes"].append({"seed": take["seed"], "seconds": take["seconds"], "framing": take["framing"]})
                print(f"[wording-check] {label} seed {take['seed']}: {take['seconds']} s, crop "
                      f"{take['framing']['reason']}, peak {sampler.peak} MiB", flush=True)
            result["wordings"].append(row)
        size = 240
        sheet = Image.new("RGB", (size * len(SEEDS), size * len(WORDINGS)), "white")
        draw = ImageDraw.Draw(sheet)
        for row, (label, _) in enumerate(WORDINGS):
            for col, seed in enumerate(SEEDS):
                sheet.paste(Image.open(out_dir / label / f"seed{seed}.png").convert("RGB").resize((size, size)),
                            (col * size, row * size))
            draw.rectangle([0, row * size, 120, row * size + 22], fill="black")
            draw.text((6, row * size + 5), label, fill="white")
        for col in range(len(SEEDS)):
            draw.rectangle([col * size + size - 26, 0, col * size + size, 22], fill="black")
            draw.text((col * size + size - 18, 5), str(col + 1), fill="white")
        sheet.save(out_dir / "sheet.png")
        result["ok"] = True
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"
        result["traceback"] = traceback.format_exc()
        print(result["traceback"], flush=True)
    finally:
        result["peak_gpu_used_mib"] = sampler.stop()
        out.write_text(json.dumps(result, indent=2))
        print(f"[wording-check] ok={result['ok']} peak={result['peak_gpu_used_mib']} MiB  results: {out}", flush=True)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
