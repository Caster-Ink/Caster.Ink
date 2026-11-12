"""Real-model check: where the framing text sits in a long prompt, and whether it still works. Uses the GPU.

Usage (from the project folder):
    .venv\\Scripts\\python.exe spike\\framing_order_check.py
    .venv\\Scripts\\python.exe spike\\framing_order_check.py --short   (control: a short prompt, all in chunk 1)

It stops before loading anything if the GPU looks busy (same rule as the app: caster/gpu.py busy_reason).
The same long prompt (~160 tokens, freeform style) is drawn with 4 seeds, three ways:
  old       the way Caster drew before chunking: diffusers cuts the prompt at 77, so the framing is lost
  chunked   what Caster does now: lead + words + tail + ", " + framing, in up to 3 chunks of 75
  first     framing moved to the front: framing + ", " + lead + words + tail, so it sits in chunk 1
Every take gets Caster's own crop check (framing.py) plus a background measure the crop check doesn't make:
the mean colour of the background pixels (where rembg's alpha < 128) and the share of them that are near-white
(every channel >= 230).
Writes PNGs and a results JSON to spike/results/.
"""
import json
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
RESULTS = ROOT / "spike" / "results"

from caster import config  # noqa: E402

config.setup_env()

from caster import gpu, styles, tokens  # noqa: E402

SEEDS = [1000, 1001, 1002, 1003]
STYLE = "freeform"
SHORT_ONLY = "--short" in sys.argv[1:]
SHORT = "a weathered oak barrel bound with three blackened iron hoops"
LONG = ("a weathered oak barrel bound with three blackened iron hoops, the staves are dark brown and split at the top, "
        "small iron rivets along each hoop, a wooden spigot near the bottom with a brass tap, moss growing in the "
        "cracks on one side, a few drips of dark liquid running down from the tap, the lid is slightly lifted and "
        "tilted, rope wrapped twice around the middle and tied in a loose knot, chalk marks and a painted red "
        "number seven on the front, scratches and dents from years of use, standing on a small square of stone floor")


def background(img, rgba):
    import numpy as np
    rgb = np.asarray(img.convert("RGB"), dtype=np.float32)
    alpha = np.asarray(rgba)[:, :, 3]
    bg = rgb[alpha < 128]
    if len(bg) == 0:
        return {"share_of_image": 0.0, "mean_rgb": None, "near_white": None}
    return {"share_of_image": round(len(bg) / alpha.size, 3),
            "mean_rgb": [round(float(c), 1) for c in bg.mean(axis=0)],
            "near_white": round(float((bg.min(axis=1) >= 230).mean()), 3)}


def main():
    reason = gpu.busy_reason(gpu.snapshot())
    if reason:
        print(f"[framing-order] not started: the GPU is {reason}. Nothing was loaded.", flush=True)
        return 2

    import torch
    from caster.engines.concept import ConceptEngine
    from caster.framing import check_framing, remove_background

    data = styles.load()
    style = next(s for s in data["styles"] if s["id"] == STYLE)
    if SHORT_ONLY:  # control: the whole prompt, framing included, fits in chunk 1
        prompts = {"short": styles.full_prompt(SHORT, STYLE, data)}
    else:
        prompts = {
            "old": styles.full_prompt(LONG, STYLE, data),
            "chunked": styles.full_prompt(LONG, STYLE, data),
            "first": f"{data['framing']}, {style['lead']}{LONG.strip()}{style['tail']}",
        }
    ways = list(prompts)
    encoded = [w for w in ways if w != "old"]
    RESULTS.mkdir(parents=True, exist_ok=True)
    tag = time.strftime("%Y%m%d-%H%M%S") + ("_framing_short" if SHORT_ONLY else "_framing_order")
    out_dir = RESULTS / tag
    out_dir.mkdir()
    result = {"tag": tag, "ok": False, "seeds": SEEDS, "prompts": prompts, "token_counts": {}, "takes": {},
              "times_s": {}}
    for way in encoded:
        c = tokens.count(prompts[way])
        result["token_counts"][way] = {"tokens": c["tokens"], "chunks": c["chunks"]}
    print(f"[framing-order] token counts: {result['token_counts']}", flush=True)

    sampler = gpu.PeakSampler()
    sampler.start()
    try:
        s = time.time()
        eng = ConceptEngine()

        class Ctx:
            def progress(self, *a, **k):
                pass

            def check_cancel(self):
                pass

        eng.load(Ctx())
        pipe = eng.pipe
        result["times_s"]["load"] = round(time.time() - s, 1)
        print(f"[framing-order] load: {result['times_s']['load']} s", flush=True)

        embeds = {}
        with torch.no_grad():
            for way in encoded:
                embeds[way] = eng._encode(prompts[way], False)  # exactly what ConceptEngine.run does

        for way in ways:
            result["takes"][way] = []
            for seed in SEEDS:
                t = time.time()
                gen = torch.Generator("cpu").manual_seed(seed)
                with torch.no_grad():
                    if way == "old":
                        img = pipe(prompt=prompts[way], num_inference_steps=4, guidance_scale=0.0,
                                   width=1024, height=1024, generator=gen).images[0]
                    else:
                        emb, pooled = embeds[way]
                        img = pipe(prompt_embeds=emb, pooled_prompt_embeds=pooled, num_inference_steps=4,
                                   guidance_scale=0.0, width=1024, height=1024, generator=gen).images[0]
                secs = round(time.time() - t, 1)
                path = out_dir / f"{way}_seed{seed}.png"
                img.save(path)
                rgba = remove_background(img)
                take = {"seed": seed, "seconds": secs, "file": str(path), "framing": check_framing(rgba),
                        "background": background(img, rgba)}
                result["takes"][way].append(take)
                f, b = take["framing"], take["background"]
                fill = f.get("fill")
                print(f"[framing-order] {way} seed {seed}: {secs} s, crop {f['reason']}, "
                      f"fill {fill['w'] if fill else '-'}x{fill['h'] if fill else '-'}, "
                      f"bg near-white {b['near_white']}, bg mean {b['mean_rgb']}, peak {sampler.peak} MiB",
                      flush=True)
        result["ok"] = True
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"
        result["traceback"] = traceback.format_exc()
        print(result["traceback"], flush=True)
    finally:
        result["peak_gpu_used_mib"] = sampler.stop()
        out = RESULTS / f"{tag}.json"
        out.write_text(json.dumps(result, indent=2))
        print(f"[framing-order] ok={result['ok']} peak={result['peak_gpu_used_mib']} MiB  results: {out}", flush=True)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
