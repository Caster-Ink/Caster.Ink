"""Real-model test: ways to make the concept framing stronger (objects small, on pure white). Uses the GPU.

Usage (from the project folder):
    .venv\\Scripts\\python.exe spike\\framing_strength_check.py --dry   (CPU only: prints prompts and token counts)
    .venv\\Scripts\\python.exe spike\\framing_strength_check.py

It stops before loading anything if the GPU looks busy (same rule as the app: caster/gpu.py busy_reason).
Every subject is drawn with seeds 1000-1003 in each way below (freeform style, 1024 px, 4 steps, guidance 0):
  current      today's framing line (caster/styles.json)
  reword_a     a shorter rewording with common catalogue phrases
  reword_b     a second rewording ("packshot", "seamless backdrop", "margins")
  weighted     today's line with "small in the frame" and "pure white background" weighted 1.3
  white_100    today's line, but the take starts from a white image at img2img strength 1.0 (4 steps)
  white_075    the same at strength 0.75 (3 steps, more of the white kept)
Each take gets Caster's crop check (framing.py) plus the background measure from framing_order_check.py.
Writes PNGs, one contact sheet per subject (rows = ways, columns = seeds) and a results JSON to
spike/results/<time>_framing_strength/. The JSON is rewritten after every take, so a crash keeps what was done.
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

from caster import config  # noqa: E402

config.setup_env()

from caster import gpu, styles, tokens  # noqa: E402
from framing_order_check import LONG, background  # noqa: E402

SEEDS = [1000, 1001, 1002, 1003]
STYLE = "freeform"
SUBJECTS = {
    "barrel_short": "a weathered oak barrel bound with three blackened iron hoops",
    "well": "a stone well with a wooden roof",
    "fox": "a fox sitting down",
    "barrel_long": LONG,
}
WAYS = {
    "current": {"framing": None, "weighting": False, "white": None},
    "reword_a": {"framing": "isolated on white background, the whole object in view, small and centered in a large "
                            "empty white frame, studio product shot, three-quarter view, soft even lighting",
                 "weighting": False, "white": None},
    "reword_b": {"framing": "studio packshot on a seamless pure white backdrop, the entire object visible with wide "
                            "white margins on all sides, centered, three-quarter view, even lighting",
                 "weighting": False, "white": None},
    "weighted": {"framing": "the entire object fully visible and (small in the frame:1.3), wide shot with lots of "
                            "empty white space around it, isolated on a (pure white background:1.3), centered, "
                            "three-quarter view, flat even lighting",
                 "weighting": True, "white": None},
    "white_100": {"framing": None, "weighting": False, "white": 1.0},
    "white_075": {"framing": None, "weighting": False, "white": 0.75},
}


def prompts():
    data = styles.load()
    style = next(s for s in data["styles"] if s["id"] == STYLE)
    out = {}
    for subject, words in SUBJECTS.items():
        for way, w in WAYS.items():
            framing = w["framing"] or data["framing"]
            out[(subject, way)] = f"{style['lead']}{words.strip()}{style['tail']}, {framing}"
    return out


def main():
    dry = "--dry" in sys.argv[1:]
    texts = prompts()
    counts = {}
    for (subject, way), text in texts.items():
        c = tokens.count(text, WAYS[way]["weighting"])
        counts[f"{subject}/{way}"] = {"tokens": c["tokens"], "chunks": c["chunks"], "clamped": c["clamped"]}
    if dry:
        for way, w in WAYS.items():
            print(f"{way}: {w}")
        for k, v in counts.items():
            print(f"{k}: {v}")
        print(f"takes: {len(texts) * len(SEEDS)}")
        return 0

    reason = gpu.busy_reason(gpu.snapshot())
    if reason:
        print(f"[framing-strength] not started: the GPU is {reason}. Nothing was loaded.", flush=True)
        return 2

    import torch
    from PIL import Image, ImageDraw
    from caster.engines.concept import ConceptEngine
    from caster.framing import check_framing, remove_background

    RESULTS.mkdir(parents=True, exist_ok=True)
    tag = time.strftime("%Y%m%d-%H%M%S") + "_framing_strength"
    out_dir = RESULTS / tag
    out_dir.mkdir()
    out = RESULTS / f"{tag}.json"
    result = {"tag": tag, "ok": False, "seeds": SEEDS, "ways": WAYS,
              "prompts": {f"{s}/{w}": t for (s, w), t in texts.items()}, "token_counts": counts, "takes": [],
              "times_s": {}}

    def save():
        out.write_text(json.dumps(result, indent=2))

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
        from diffusers import StableDiffusionXLImg2ImgPipeline
        img_pipe = StableDiffusionXLImg2ImgPipeline.from_pipe(pipe)  # same components, no second copy
        white = Image.new("RGB", (1024, 1024), "white")
        result["times_s"]["load"] = round(time.time() - s, 1)
        print(f"[framing-strength] load: {result['times_s']['load']} s", flush=True)

        n, total = 0, len(texts) * len(SEEDS)
        for subject in SUBJECTS:
            for way, w in WAYS.items():
                emb, pooled = eng._encode(texts[(subject, way)], w["weighting"])  # what ConceptEngine.run does
                for seed in SEEDS:
                    n += 1
                    t = time.time()
                    gen = torch.Generator("cpu").manual_seed(seed)
                    with torch.no_grad():
                        if w["white"] is None:
                            img = pipe(prompt_embeds=emb, pooled_prompt_embeds=pooled, num_inference_steps=4,
                                       guidance_scale=0.0, width=1024, height=1024, generator=gen).images[0]
                        else:
                            img = img_pipe(prompt_embeds=emb, pooled_prompt_embeds=pooled, image=white,
                                           strength=w["white"], num_inference_steps=4, guidance_scale=0.0,
                                           generator=gen).images[0]
                    secs = round(time.time() - t, 1)
                    path = out_dir / f"{subject}_{way}_seed{seed}.png"
                    img.save(path)
                    rgba = remove_background(img)
                    take = {"subject": subject, "way": way, "seed": seed, "seconds": secs, "file": str(path),
                            "framing": check_framing(rgba), "background": background(img, rgba)}
                    result["takes"].append(take)
                    save()
                    f, b = take["framing"], take["background"]
                    fill = f.get("fill")
                    print(f"[framing-strength] {n}/{total} {subject} {way} seed {seed}: {secs} s, crop {f['reason']}, "
                          f"fill {fill['w'] if fill else '-'}x{fill['h'] if fill else '-'}, "
                          f"near-white {b['near_white']}, bg mean {b['mean_rgb']}, peak {sampler.peak} MiB",
                          flush=True)
                del emb, pooled
        result["ok"] = True
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"
        result["traceback"] = traceback.format_exc()
        print(result["traceback"], flush=True)
    finally:
        result["peak_gpu_used_mib"] = sampler.stop()
        result["summary"] = summary(result["takes"])
        save()

    # contact sheets (CPU): rows = ways, columns = seeds
    size = 256
    for subject in SUBJECTS:
        sheet = Image.new("RGB", (size * len(SEEDS), size * len(WAYS)), "white")
        draw = ImageDraw.Draw(sheet)
        for r, way in enumerate(WAYS):
            for c, seed in enumerate(SEEDS):
                p = out_dir / f"{subject}_{way}_seed{seed}.png"
                if p.exists():
                    sheet.paste(Image.open(p).resize((size, size)), (c * size, r * size))
            draw.text((4, r * size + 4), way, fill="red")
        sheet.save(out_dir / f"sheet_{subject}.png")

    for way, s in result["summary"].items():
        print(f"[framing-strength] {way}: {s}", flush=True)
    print(f"[framing-strength] ok={result['ok']} peak={result['peak_gpu_used_mib']} MiB  results: {out}", flush=True)
    return 0 if result["ok"] else 1


def summary(takes):
    out = {}
    for way in WAYS:
        mine = [t for t in takes if t["way"] == way]
        if not mine:
            continue
        fills = [t["framing"]["fill"]["w"] for t in mine if t["framing"].get("fill")]
        whites = [t["background"]["near_white"] for t in mine if t["background"]["near_white"] is not None]
        means = [sum(t["background"]["mean_rgb"]) / 3 for t in mine if t["background"]["mean_rgb"]]
        out[way] = {"crop_pass": f"{sum(t['framing']['ok'] for t in mine)}/{len(mine)}",
                    "mean_fill_w": round(sum(fills) / len(fills), 3) if fills else None,
                    "mean_near_white": round(sum(whites) / len(whites), 3) if whites else None,
                    "mean_bg_brightness": round(sum(means) / len(means), 1) if means else None,
                    "seconds_per_take": round(sum(t["seconds"] for t in mine) / len(mine), 1)}
    return out


if __name__ == "__main__":
    sys.exit(main())
