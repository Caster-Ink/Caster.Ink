"""Round 2 of the framing test: white only at the edges of the starting noise, plus a speed check. Uses the GPU.

Usage (from the project folder):
    .venv\\Scripts\\python.exe spike\\framing_latent_check.py --dry   (CPU only: makes the white latent, checks the noise)
    .venv\\Scripts\\python.exe spike\\framing_latent_check.py

No img2img pipeline and no VAE encode on the GPU. The latent of a plain white 1024 px image is made once on the CPU
(float32 copy of the same fp16-fix VAE) and saved to spike/results/white_latent_1024.pt. Each take then calls the
normal txt2img pipeline with its own starting latents:
    latents = noise + m * white / sigma_max
The pipeline multiplies by sigma_max (Euler, trailing spacing), giving sigma_max*noise + m*white: the same as
img2img's add_noise at strength 1.0 where m = 1. noise is drawn exactly as the pipeline draws it for that seed, so
m = 0 everywhere gives exactly the `current` takes of round 1 (reused as the baseline, not redrawn).
Ways (today's framing line, freeform style, seeds 1000-1003, 4 subjects):
  white_full   m = 1 everywhere (round 1's white_100, without img2img)
  white_half   m = 0.5 everywhere
  edge_50      m = 0 in the centre 50 % (square), rising to 1 over the next 15 % of the half-width, 1 beyond
  edge_70      the same with a 70 % centre
Speed check, at the end: 4 takes of round 1's img2img path (strength 1.0), then 4 plain txt2img takes, to see whether
img2img is what made round 1 slow. Every take records seconds, the whole-card peak (nvidia-smi), this process's
own CUDA peak (torch), and Windows' per-process GPU memory counters (dedicated and shared) for every process on
the NVIDIA adapter, so a shared-memory spill or another program on the card shows up.
"""
import json
import subprocess
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "spike"))
RESULTS = ROOT / "spike" / "results"
WHITE_LATENT = RESULTS / "white_latent_1024.pt"
ROUND1 = RESULTS / "20261112-125003_framing_strength"

from caster import config  # noqa: E402

config.setup_env()

from caster import gpu, styles  # noqa: E402
from framing_order_check import background  # noqa: E402
from framing_strength_check import SEEDS, SUBJECTS, STYLE  # noqa: E402

WAYS = {
    "white_full": {"kind": "uniform", "m": 1.0},
    "white_half": {"kind": "uniform", "m": 0.5},
    "edge_50": {"kind": "edge", "hole": 0.5},
    "edge_70": {"kind": "edge", "hole": 0.7},
}
FEATHER = 0.15
SHAPE = (1, 4, 128, 128)  # 1024 px / 8


def white_latent():
    import torch
    if WHITE_LATENT.exists():
        return torch.load(WHITE_LATENT)
    from diffusers import AutoencoderKL
    from huggingface_hub import snapshot_download
    from caster.engines.concept import VAE
    path = snapshot_download(VAE, allow_patterns=["config.json", "diffusion_pytorch_model.safetensors"])
    vae = AutoencoderKL.from_pretrained(path, torch_dtype=torch.float32)
    with torch.no_grad():
        x = torch.ones(1, 3, 1024, 1024)  # pure white in the VAE's -1..1 range
        lat = vae.encode(x).latent_dist.mean * vae.config.scaling_factor
    torch.save(lat, WHITE_LATENT)
    return lat


def mask(way):
    import torch
    w = WAYS[way]
    if w["kind"] == "uniform":
        return torch.full((1, 1, 128, 128), w["m"])
    u = torch.linspace(-1, 1, 128)
    d = torch.maximum(u.abs()[None, :], u.abs()[:, None])  # square distance from the centre, 0..1
    return ((d - w["hole"]) / FEATHER).clamp(0, 1)[None, None]


def noise(seed):
    import torch
    from diffusers.utils.torch_utils import randn_tensor
    # exactly what StableDiffusionXLPipeline.prepare_latents draws for this seed (CPU generator, fp16)
    return randn_tensor(SHAPE, generator=torch.Generator("cpu").manual_seed(seed), device=torch.device("cpu"),
                        dtype=torch.float16)


def counters():
    """Windows per-process GPU memory (MiB), every adapter: [{pid, luid, kind, mib}]. Empty list if unavailable."""
    ps = ("(Get-Counter '\\GPU Process Memory(*)\\Shared Usage','\\GPU Process Memory(*)\\Dedicated Usage')"
          ".CounterSamples | Where-Object { $_.CookedValue -gt 20MB } | ForEach-Object { $_.Path + '|' + "
          "[int]($_.CookedValue / 1MB) }")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                             timeout=30).stdout
    except Exception:
        return []
    rows = []
    for line in out.splitlines():
        if "|" not in line:
            continue
        path, mib = line.rsplit("|", 1)
        inst = path.split("(", 1)[1].split(")", 1)[0]  # pid_123_luid_0x..._0x..._phys_0
        parts = inst.split("_")
        rows.append({"pid": int(parts[1]), "luid": "_".join(parts[3:5]), "kind": path.rsplit("\\", 1)[1],
                     "mib": int(mib)})
    return rows


def on_my_adapter(rows, pid):
    luids = {r["luid"] for r in rows if r["pid"] == pid and r["kind"] == "dedicated usage"}
    mine = [r for r in rows if r["luid"] in luids]
    return {"own_dedicated": sum(r["mib"] for r in mine if r["pid"] == pid and r["kind"] == "dedicated usage"),
            "own_shared": sum(r["mib"] for r in mine if r["pid"] == pid and r["kind"] == "shared usage"),
            "others": [r for r in mine if r["pid"] != pid]}


def main():
    import os
    import torch
    dry = "--dry" in sys.argv[1:]
    data = styles.load()
    style = next(s for s in data["styles"] if s["id"] == STYLE)
    texts = {s: f"{style['lead']}{w.strip()}{style['tail']}, {data['framing']}" for s, w in SUBJECTS.items()}

    t = time.time()
    white = white_latent()
    print(f"[framing-latent] white latent {tuple(white.shape)}, per-channel mean "
          f"{[round(float(c), 3) for c in white.mean(dim=(0, 2, 3))]} ({round(time.time() - t, 1)} s)", flush=True)
    if dry:
        for way in WAYS:
            m = mask(way)
            print(f"[framing-latent] {way}: mask mean {round(float(m.mean()), 3)}, centre {float(m[0, 0, 64, 64])}, "
                  f"corner {float(m[0, 0, 0, 0])}", flush=True)
        a, b = noise(1000), noise(1000)
        print(f"[framing-latent] noise repeatable: {torch.equal(a, b)}, dtype {a.dtype}", flush=True)
        rows = counters()
        print(f"[framing-latent] GPU memory counters readable: {bool(rows)} ({len(rows)} rows)", flush=True)
        print(f"[framing-latent] takes: {len(WAYS) * len(SUBJECTS) * len(SEEDS)} + 8 speed-check takes", flush=True)
        return 0

    reason = gpu.busy_reason(gpu.snapshot())
    if reason:
        print(f"[framing-latent] not started: the GPU is {reason}. Nothing was loaded.", flush=True)
        return 2

    from PIL import Image, ImageDraw
    from caster.engines.concept import ConceptEngine
    from caster.framing import check_framing, remove_background

    pid = os.getpid()
    tag = time.strftime("%Y%m%d-%H%M%S") + "_framing_latent"
    out_dir = RESULTS / tag
    out_dir.mkdir(parents=True)
    out = RESULTS / f"{tag}.json"
    result = {"tag": tag, "ok": False, "pid": pid, "seeds": SEEDS, "ways": WAYS, "feather": FEATHER,
              "prompts": texts, "takes": [], "speed_check": [], "times_s": {}}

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
        pipe.scheduler.set_timesteps(4)
        sigma = float(pipe.scheduler.init_noise_sigma)
        result["sigma_max"] = sigma
        result["times_s"]["load"] = round(time.time() - s, 1)
        print(f"[framing-latent] load: {result['times_s']['load']} s, sigma_max {sigma:.3f}", flush=True)

        def draw(emb, pooled, seed, latents=None, img_pipe=None):
            torch.cuda.reset_peak_memory_stats()
            t = time.time()
            with torch.no_grad():
                if img_pipe is not None:
                    img = img_pipe(prompt_embeds=emb, pooled_prompt_embeds=pooled,
                                   image=Image.new("RGB", (1024, 1024), "white"), strength=1.0,
                                   num_inference_steps=4, guidance_scale=0.0,
                                   generator=torch.Generator("cpu").manual_seed(seed)).images[0]
                else:
                    img = pipe(prompt_embeds=emb, pooled_prompt_embeds=pooled, latents=latents,
                               num_inference_steps=4, guidance_scale=0.0, width=1024, height=1024,
                               generator=torch.Generator("cpu").manual_seed(seed)).images[0]
            secs = round(time.time() - t, 1)
            mem = {"card_peak_mib": sampler.peak,
                   "own_cuda_peak_mib": round(torch.cuda.max_memory_allocated() / 2**20),
                   **on_my_adapter(counters(), pid)}
            return img, secs, mem

        # check: m = 0 must give round 1's `current` take pixel for pixel, or the baseline row isn't comparable
        emb, pooled = eng._encode(texts["barrel_short"], False)
        img, secs, _ = draw(emb, pooled, SEEDS[0], latents=noise(SEEDS[0]))
        ref = Image.open(ROUND1 / f"barrel_short_current_seed{SEEDS[0]}.png").convert("RGB")
        same = img.convert("RGB").tobytes() == ref.tobytes()
        result["check_m0_equals_round1"] = same
        print(f"[framing-latent] check: m = 0 equals round 1's current take: {same} ({secs} s)", flush=True)
        del emb, pooled

        n, total = 0, len(SUBJECTS) * len(WAYS) * len(SEEDS) + 8
        for subject in SUBJECTS:
            emb, pooled = eng._encode(texts[subject], False)
            for way in WAYS:
                start = white * mask(way) / sigma
                for seed in SEEDS:
                    n += 1
                    latents = (noise(seed).float() + start).to(torch.float16)
                    img, secs, mem = draw(emb, pooled, seed, latents=latents)
                    path = out_dir / f"{subject}_{way}_seed{seed}.png"
                    img.save(path)
                    rgba = remove_background(img)
                    take = {"subject": subject, "way": way, "seed": seed, "seconds": secs, "file": str(path),
                            "framing": check_framing(rgba), "background": background(img, rgba), "memory": mem}
                    result["takes"].append(take)
                    save()
                    f, b = take["framing"], take["background"]
                    fill = f.get("fill")
                    print(f"[framing-latent] {n}/{total} {subject} {way} seed {seed}: {secs} s, crop {f['reason']}, "
                          f"fill {fill['w'] if fill else '-'}x{fill['h'] if fill else '-'}, near-white "
                          f"{b['near_white']}, card peak {mem['card_peak_mib']}, own {mem['own_cuda_peak_mib']}, "
                          f"shared {mem['own_shared']}, others {len(mem['others'])}", flush=True)
            del emb, pooled

        # speed check: round 1's img2img path, then plain txt2img again
        from diffusers import StableDiffusionXLImg2ImgPipeline
        img_pipe = StableDiffusionXLImg2ImgPipeline.from_pipe(pipe)
        emb, pooled = eng._encode(texts["barrel_short"], False)
        for label, use_img in (("img2img_white_100", True), ("txt2img_after", False)):
            for seed in SEEDS:
                n += 1
                img, secs, mem = draw(emb, pooled, seed, img_pipe=img_pipe if use_img else None)
                result["speed_check"].append({"label": label, "seed": seed, "seconds": secs, "memory": mem})
                save()
                print(f"[framing-latent] {n}/{total} speed {label} seed {seed}: {secs} s, card peak "
                      f"{mem['card_peak_mib']}, own {mem['own_cuda_peak_mib']}, shared {mem['own_shared']}, "
                      f"others {mem['others']}", flush=True)
        result["ok"] = True
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"
        result["traceback"] = traceback.format_exc()
        print(result["traceback"], flush=True)
    finally:
        result["peak_gpu_used_mib"] = sampler.stop()
        result["summary"] = summary(result["takes"])
        save()

    # contact sheets (CPU): row 1 = round 1's `current` (same noise, m = 0), then the ways here
    size = 256
    rows = ["current"] + list(WAYS)
    for subject in SUBJECTS:
        sheet = Image.new("RGB", (size * len(SEEDS), size * len(rows)), "white")
        draw_ = ImageDraw.Draw(sheet)
        for r, way in enumerate(rows):
            for c, seed in enumerate(SEEDS):
                p = (ROUND1 if way == "current" else out_dir) / f"{subject}_{way}_seed{seed}.png"
                if p.exists():
                    sheet.paste(Image.open(p).resize((size, size)), (c * size, r * size))
            draw_.text((4, r * size + 4), way, fill="red")
        sheet.save(out_dir / f"sheet_{subject}.png")

    for way, s in result["summary"].items():
        print(f"[framing-latent] {way}: {s}", flush=True)
    print(f"[framing-latent] ok={result['ok']} peak={result['peak_gpu_used_mib']} MiB  results: {out}", flush=True)
    return 0 if result["ok"] else 1


def summary(takes):
    out = {}
    for way in WAYS:
        mine = [t for t in takes if t["way"] == way]
        if not mine:
            continue
        fills = [t["framing"]["fill"]["w"] for t in mine if t["framing"].get("fill")]
        whites = [t["background"]["near_white"] for t in mine if t["background"]["near_white"] is not None]
        out[way] = {"crop_pass": f"{sum(t['framing']['ok'] for t in mine)}/{len(mine)}",
                    "mean_fill_w": round(sum(fills) / len(fills), 3) if fills else None,
                    "mean_near_white": round(sum(whites) / len(whites), 3) if whites else None,
                    "seconds_per_take": round(sum(t["seconds"] for t in mine) / len(mine), 1),
                    "max_shared_mib": max(t["memory"]["own_shared"] for t in mine)}
    return out


if __name__ == "__main__":
    sys.exit(main())
