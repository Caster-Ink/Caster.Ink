"""Round 3 of the framing test: softer white starts, to stop backdrop panels behind objects. Uses the GPU.

Usage (from the project folder):
    .venv\\Scripts\\python.exe spike\\framing_round3_check.py --dry   (CPU only: mask numbers, take count)
    .venv\\Scripts\\python.exe spike\\framing_round3_check.py

It stops before loading anything if the GPU looks busy (same rule as the app: caster/gpu.py busy_reason).
The style check (spike/start_check.py --styles) found panels, boxes or discs behind most stylised foxes with the
app's edge_50 start, and rembg kept the panel in 5 of 18 cutouts. This draws the cases that went wrong:
  fox in 8 styles (freeform, hand_painted, toon, low_poly, chibi, sci_fi, dark_fantasy, clay) and
  well in 2 styles (freeform, chibi) as a check that a fix doesn't hurt what worked; seeds 1000 and 1001.
Ways (starting latents = noise + amplitude * mask * white / sigma_max, as in engines/concept.py):
  noise        plain noise, as before 2026-11-12 (baseline)
  edge_50      the app's current start: not redrawn, reused from earlier runs (same seed gives the same image)
  round_soft   round mask: 0 inside radius 0.55, smooth rise to 1 by radius 1.0 (corners stay 1); amplitude 1
  round_70     the same mask at amplitude 0.7
  corners      round mask, 0 inside radius 0.85, smooth rise to 1 by 1.15: white mostly in the corners
Every take gets the crop check, the background measure, and a cutout (rembg, as Caster's cast uses) saved on
magenta, so panels kept by the cutout are visible. Sheets: cutouts.png and images.png, rows = subject/style,
columns = way x seed.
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
STYLE_CHECK = RESULTS / "20261112-143201_start_styles"   # edge_50, non-freeform styles
ROUND2 = RESULTS / "20261112-134615_framing_latent"      # edge_50, freeform

from caster import config  # noqa: E402

config.setup_env()

from caster import gpu, styles  # noqa: E402
from framing_order_check import background  # noqa: E402
from framing_strength_check import SUBJECTS  # noqa: E402

SEEDS = [1000, 1001]
CASES = [("fox", s) for s in ("freeform", "hand_painted", "toon", "low_poly", "chibi", "sci_fi", "dark_fantasy",
                              "clay")] + [("well", "freeform"), ("well", "chibi")]
WAYS = {
    "noise": None,
    "edge_50": "reuse",
    "round_soft": {"r0": 0.55, "r1": 1.0, "amp": 1.0},
    "round_70": {"r0": 0.55, "r1": 1.0, "amp": 0.7},
    "corners": {"r0": 0.85, "r1": 1.15, "amp": 1.0},
}


def round_mask(n, r0, r1, amp):
    import torch
    u = torch.linspace(-1, 1, n)
    r = torch.sqrt(u[None, :] ** 2 + u[:, None] ** 2)
    t = ((r - r0) / (r1 - r0)).clamp(0, 1)
    return (amp * t * t * (3 - 2 * t))[None, None]  # smoothstep: no hard edge for the model to copy


def reused(subject, style, seed):
    if style == "freeform":
        return ROUND2 / f"{subject}_edge_50_seed{seed}.png"
    return STYLE_CHECK / f"{style}_{subject}" / f"seed{seed}.png"


def on_magenta(rgba):
    from PIL import Image
    bg = Image.new("RGBA", rgba.size, (255, 0, 255, 255))
    bg.alpha_composite(rgba)
    return bg.convert("RGB")


def main():
    dry = "--dry" in sys.argv[1:]
    drawn = [w for w, v in WAYS.items() if v != "reuse"]
    if dry:
        for way, v in WAYS.items():
            if isinstance(v, dict):
                m = round_mask(128, **v)
                print(f"{way}: mean {float(m.mean()):.3f}, centre {float(m[0, 0, 64, 64]):.3f}, mid-edge "
                      f"{float(m[0, 0, 64, 0]):.3f}, corner {float(m[0, 0, 0, 0]):.3f}")
        missing = [str(reused(s, st, x)) for s, st in CASES for x in SEEDS if not reused(s, st, x).exists()]
        print(f"reused edge_50 images missing: {missing or 'none'}")
        print(f"takes to draw: {len(drawn) * len(CASES) * len(SEEDS)}")
        return 0

    reason = gpu.busy_reason(gpu.snapshot())
    if reason:
        print(f"[round3] not started: the GPU is {reason}. Nothing was loaded.", flush=True)
        return 2

    import torch
    from PIL import Image, ImageDraw
    from caster.engines.concept import ConceptEngine, start_noise, white_latent
    from caster.framing import check_framing, remove_background

    data = styles.load()
    tag = time.strftime("%Y%m%d-%H%M%S") + "_framing_round3"
    out_dir = RESULTS / tag
    out_dir.mkdir(parents=True)
    out = RESULTS / f"{tag}.json"
    result = {"tag": tag, "ok": False, "seeds": SEEDS, "ways": WAYS, "takes": [], "times_s": {}}
    sampler = gpu.PeakSampler()
    sampler.start()
    try:
        s = time.time()

        class Ctx:
            def progress(self, *a, **k):
                pass

            def check_cancel(self):
                pass

        eng = ConceptEngine()
        eng.load(Ctx())
        pipe = eng.pipe
        pipe.scheduler.set_timesteps(4)
        sigma = float(pipe.scheduler.init_noise_sigma)
        white = white_latent()
        result["times_s"]["load"] = round(time.time() - s, 1)
        print(f"[round3] load: {result['times_s']['load']} s, sigma_max {sigma:.3f}", flush=True)

        n, total = 0, len(drawn) * len(CASES) * len(SEEDS)
        for subject, style in CASES:
            emb, pooled = eng._encode(styles.full_prompt(SUBJECTS[subject], style, data), False)
            for way, v in WAYS.items():
                for seed in SEEDS:
                    name = f"{subject}_{style}_{way}_seed{seed}"
                    secs = None
                    if v == "reuse":
                        img = Image.open(reused(subject, style, seed)).convert("RGB")
                    else:
                        n += 1
                        latents = None
                        if v is not None:
                            start = white * round_mask(128, **v) / sigma
                            latents = (start_noise(seed, 1024).float() + start).to(torch.float16)
                        t = time.time()
                        with torch.no_grad():
                            img = pipe(prompt_embeds=emb, pooled_prompt_embeds=pooled, latents=latents,
                                       num_inference_steps=4, guidance_scale=0.0, width=1024, height=1024,
                                       generator=torch.Generator("cpu").manual_seed(seed)).images[0]
                        secs = round(time.time() - t, 1)
                    img.save(out_dir / f"{name}.png")
                    rgba = remove_background(img)
                    on_magenta(rgba).save(out_dir / f"{name}_cut.png")
                    take = {"subject": subject, "style": style, "way": way, "seed": seed, "seconds": secs,
                            "framing": check_framing(rgba), "background": background(img, rgba)}
                    result["takes"].append(take)
                    out.write_text(json.dumps(result, indent=2))
                    if secs is not None:
                        print(f"[round3] {n}/{total} {subject} {style} {way} seed {seed}: {secs} s, crop "
                              f"{take['framing']['reason']}, near-white {take['background']['near_white']}, "
                              f"peak {sampler.peak} MiB", flush=True)
            del emb, pooled
        result["ok"] = True
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"
        result["traceback"] = traceback.format_exc()
        print(result["traceback"], flush=True)
    finally:
        result["peak_gpu_used_mib"] = sampler.stop()
        out.write_text(json.dumps(result, indent=2))

    size = 160
    cols = [(w, x) for w in WAYS for x in SEEDS]
    for kind, suffix in (("cutouts", "_cut"), ("images", "")):
        sheet = Image.new("RGB", (size * len(cols), size * len(CASES) + 16), "white")
        draw = ImageDraw.Draw(sheet)
        for c, (way, seed) in enumerate(cols):
            draw.text((c * size + 3, 2), f"{way} {seed}", fill="black")
        for r, (subject, style) in enumerate(CASES):
            for c, (way, seed) in enumerate(cols):
                p = out_dir / f"{subject}_{style}_{way}_seed{seed}{suffix}.png"
                if p.exists():
                    sheet.paste(Image.open(p).resize((size, size)), (c * size, 16 + r * size))
            draw.text((3, 16 + r * size + 3), f"{subject} {style}", fill="black")
        sheet.save(out_dir / f"{kind}.png")

    for way in WAYS:
        mine = [t for t in result["takes"] if t["way"] == way]
        if mine:
            whites = [t["background"]["near_white"] for t in mine if t["background"]["near_white"] is not None]
            print(f"[round3] {way}: crop {sum(t['framing']['ok'] for t in mine)}/{len(mine)}, mean near-white "
                  f"{sum(whites) / len(whites):.3f}", flush=True)
    print(f"[round3] ok={result['ok']} peak={result['peak_gpu_used_mib']} MiB  results: {out}", flush=True)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
