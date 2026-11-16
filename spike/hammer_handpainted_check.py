"""Does the first library hammer's recipe (Hand-painted, short prompt) still give clean hammers? Uses the GPU.

Usage (from the project folder):
    .venv\\Scripts\\python.exe spike\\hammer_handpainted_check.py

The user's first hammer (library run 20261107-202129-a-dwarven-war-hammer-with-runes, 2026-11-07) was drawn in the
Hand-painted style from "a dwarven war hammer with runes on the head", seeds 834346431-834346434, plain noise.
This draws that prompt again with the same seeds (row 1) and a version that asks for a straight handle (row 2),
through the app's own ConceptEngine.run with today's styles.json. Today's framing text differs a little from
2026-11-07 ("flat even lighting" instead of "soft even studio lighting"), so row 1 won't match the old takes pixel
for pixel. Writes spike/results/<time>_hammer_handpainted/<label>/seed<N>.png, sheet.png and a .json. It stops
before loading anything if the GPU looks busy (caster/gpu.py busy_reason).
"""
import json
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
RESULTS = ROOT / "spike" / "results"
STYLE = "hand_painted"
WORDINGS = [
    ("first", "a dwarven war hammer with runes on the head"),
    ("straight", "a dwarven war hammer with runes on the head and a straight handle"),
]
SEEDS = [834346431 + i for i in range(4)]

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
        print(f"[handpainted-check] not started: the GPU is {reason}. Nothing was loaded.", flush=True)
        return 2

    from PIL import Image, ImageDraw
    from caster.engines.concept import ConceptEngine

    tag = time.strftime("%Y%m%d-%H%M%S") + "_hammer_handpainted"
    out_dir = RESULTS / tag
    out_dir.mkdir(parents=True)
    out = RESULTS / f"{tag}.json"
    data = styles.load()
    result = {"tag": tag, "style": STYLE, "seeds": SEEDS, "wordings": [], "ok": False}
    sampler = gpu.PeakSampler()
    sampler.start()
    try:
        eng = ConceptEngine()
        eng.load(Ctx())
        for label, subject in WORDINGS:
            prompt = styles.full_prompt(subject, STYLE, data)
            r = eng.run({"run_dir": str(out_dir / label), "full_prompt": prompt, "seeds": SEEDS, "weighting": False,
                         "files": [f"seed{x}.png" for x in SEEDS], "size": 1024, "start": "noise"}, Ctx())
            row = {"label": label, "subject": subject, "prompt": prompt, "takes": []}
            for take in r["takes"]:
                row["takes"].append({"seed": take["seed"], "seconds": take["seconds"], "framing": take["framing"]})
                print(f"[handpainted-check] {label} seed {take['seed']}: {take['seconds']} s, crop "
                      f"{take['framing']['reason']}, peak {sampler.peak} MiB", flush=True)
            result["wordings"].append(row)
        size = 320
        sheet = Image.new("RGB", (size * len(SEEDS), size * len(WORDINGS)), "white")
        draw = ImageDraw.Draw(sheet)
        for row, (label, _) in enumerate(WORDINGS):
            for col, seed in enumerate(SEEDS):
                sheet.paste(Image.open(out_dir / label / f"seed{seed}.png").convert("RGB").resize((size, size)),
                            (col * size, row * size))
            draw.rectangle([0, row * size, 100, row * size + 22], fill="black")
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
        print(f"[handpainted-check] ok={result['ok']} peak={result['peak_gpu_used_mib']} MiB  results: {out}",
              flush=True)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
