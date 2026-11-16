"""Does the white-edge start make hammers come out on plaques and frames? Uses the GPU.

Usage (from the project folder):
    .venv\\Scripts\\python.exe spike\\hammer_start_check.py

Draws the website batch's hammer prompt (Freeform) with the batch's four seeds, once with the plain "noise" start
and once with "white_edges", through the app's own ConceptEngine.run. The white_edges takes must match the batch's
concepts pixel for pixel (recordings/w2/library/<hammer run>/concepts/take_N.png), which shows the test is the same
draw. Writes spike/results/<time>_hammer_start/ with the takes, sheet.png (row 1 noise, row 2 white_edges) and a
.json. It stops before loading anything if the GPU looks busy (caster/gpu.py busy_reason).
"""
import json
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
RESULTS = ROOT / "spike" / "results"
SUBJECT = "a heavy two-handed dwarven war hammer with a long wooden handle"
SEEDS = [1804303097, 1804303098, 1804303099, 1804303100]
BATCH_RUN = ROOT / "recordings" / "w2" / "library" / "20261113-171848-a-heavy-two-handed-dwarven-war-h"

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
        print(f"[hammer-check] not started: the GPU is {reason}. Nothing was loaded.", flush=True)
        return 2

    from PIL import Image, ImageDraw
    from caster.engines.concept import ConceptEngine

    tag = time.strftime("%Y%m%d-%H%M%S") + "_hammer_start"
    out_dir = RESULTS / tag
    out_dir.mkdir(parents=True)
    out = RESULTS / f"{tag}.json"
    prompt = styles.full_prompt(SUBJECT, "freeform", styles.load())
    result = {"tag": tag, "prompt": prompt, "seeds": SEEDS, "takes": [], "same_as_batch": {}, "ok": False}
    sampler = gpu.PeakSampler()
    sampler.start()
    try:
        eng = ConceptEngine()
        eng.load(Ctx())
        for start in ("noise", "white_edges"):
            r = eng.run({"run_dir": str(out_dir / start), "full_prompt": prompt, "seeds": SEEDS,
                         "files": [f"seed{x}.png" for x in SEEDS], "size": 1024, "start": start}, Ctx())
            for i, take in enumerate(r["takes"], start=1):
                result["takes"].append({"start": start, "seed": take["seed"], "seconds": take["seconds"],
                                        "framing": take["framing"]})
                if start == "white_edges":
                    ref = BATCH_RUN / "concepts" / f"take_{i}.png"
                    same = ref.exists() and Image.open(ref).convert("RGB").tobytes() == \
                        Image.open(out_dir / start / take["file"]).convert("RGB").tobytes()
                    result["same_as_batch"][str(take["seed"])] = same
                print(f"[hammer-check] {start} seed {take['seed']}: {take['seconds']} s, crop "
                      f"{take['framing']['reason']}, peak {sampler.peak} MiB", flush=True)
        size = 320
        sheet = Image.new("RGB", (size * 4, size * 2), "white")
        draw = ImageDraw.Draw(sheet)
        for row, start in enumerate(("noise", "white_edges")):
            for col, seed in enumerate(SEEDS):
                sheet.paste(Image.open(out_dir / start / f"seed{seed}.png").resize((size, size)), (col * size, row * size))
            draw.rectangle([0, row * size, 130, row * size + 22], fill="black")
            draw.text((6, row * size + 5), start, fill="white")
        sheet.save(out_dir / "sheet.png")
        result["ok"] = True
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"
        result["traceback"] = traceback.format_exc()
        print(result["traceback"], flush=True)
    finally:
        result["peak_gpu_used_mib"] = sampler.stop()
        out.write_text(json.dumps(result, indent=2))
        print(f"[hammer-check] ok={result['ok']} same_as_batch={result['same_as_batch']} "
              f"peak={result['peak_gpu_used_mib']} MiB  results: {out}", flush=True)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
