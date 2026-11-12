"""Milestone 1 test: do SDXL + SDXL-Lightning concept images fit on this GPU?

Usage (from the project folder):
    .venv\\Scripts\\python.exe spike\\concept_test.py --download-only
    .venv\\Scripts\\python.exe spike\\concept_test.py "a weathered oak barrel bound with blackened iron hoops"

Draws 4 takes one after another (different seeds) at 1024x1024 with 4 steps, using model CPU offload.
Writes PNGs and a results JSON to spike/results/. Peak GPU memory is sampled from nvidia-smi (whole card).
"""
import argparse
import json
import os
import time
import traceback
from pathlib import Path

import truststore

truststore.inject_into_ssl()  # this network intercepts HTTPS; trust the Windows certificate store

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "spike" / "results"
os.environ.setdefault("HF_HOME", str(ROOT / "models" / "hf"))

from run_test import PeakSampler, gpu_used_mib  # noqa: E402  (same folder; reuse the VRAM sampler)

BASE = "stabilityai/stable-diffusion-xl-base-1.0"
BASE_PATTERNS = [
    "model_index.json", "scheduler/*", "tokenizer/*", "tokenizer_2/*",
    "text_encoder/config.json", "text_encoder/model.fp16.safetensors",
    "text_encoder_2/config.json", "text_encoder_2/model.fp16.safetensors",
    "unet/config.json", "unet/diffusion_pytorch_model.fp16.safetensors",
]
LIGHTNING = ("ByteDance/SDXL-Lightning", "sdxl_lightning_4step_lora.safetensors")
VAE = "madebyollin/sdxl-vae-fp16-fix"
TEMPLATES = {
    # v1: first test (1 of 4 usable: two takes were cropped close-ups)
    "v1": ("{prompt}, single object, centered, full view, three-quarter view, "
           "plain white background, soft even studio lighting, highly detailed"),
    # v2: framing first; words that push toward close-ups ("highly detailed") removed
    "v2": ("product photo of {prompt}, the entire object fully visible and small in the frame, "
           "wide shot with lots of empty white space around it, isolated on a pure white background, "
           "centered, three-quarter view, soft even studio lighting"),
}
# No negative prompt: SDXL-Lightning runs at guidance 0, where the negative prompt has no effect.


def download():
    from huggingface_hub import hf_hub_download, snapshot_download
    t = time.time()
    base = snapshot_download(BASE, allow_patterns=BASE_PATTERNS)
    vae = snapshot_download(VAE, allow_patterns=["config.json", "diffusion_pytorch_model.safetensors"])
    lora = hf_hub_download(*LIGHTNING)
    size = sum(f.stat().st_size for d in (base, vae) for f in Path(d).rglob("*") if f.is_file())
    size += Path(lora).stat().st_size
    print(f"[concept-test] downloaded {size / 2**30:.2f} GiB in {time.time() - t:.0f} s", flush=True)
    return base, vae, lora


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("prompt", nargs="?", default="a weathered oak barrel bound with blackened iron hoops")
    ap.add_argument("--download-only", action="store_true")
    ap.add_argument("--takes", type=int, default=8)
    ap.add_argument("--template", choices=sorted(TEMPLATES), default="v2")
    ap.add_argument("--seed", type=int, default=1000)
    ap.add_argument("--size", type=int, default=1024)
    args = ap.parse_args()

    base, vae_path, lora = download()
    if args.download_only:
        return

    RESULTS.mkdir(parents=True, exist_ok=True)
    tag = time.strftime("%Y%m%d-%H%M%S") + "_concepts"
    result = {"tag": tag, "args": vars(args), "times_s": {}, "ok": False,
              "gpu_used_before_mib": gpu_used_mib(), "images": []}
    sampler = PeakSampler()
    sampler.start()
    t0 = time.time()
    try:
        import torch
        from diffusers import AutoencoderKL, EulerDiscreteScheduler, StableDiffusionXLPipeline

        s = time.time()
        vae = AutoencoderKL.from_pretrained(vae_path, torch_dtype=torch.float16)
        pipe = StableDiffusionXLPipeline.from_pretrained(base, vae=vae, torch_dtype=torch.float16,
                                                         variant="fp16", use_safetensors=True)
        pipe.load_lora_weights(lora)
        pipe.fuse_lora()
        pipe.unload_lora_weights()  # weights stay fused; drops the separate LoRA copies
        pipe.scheduler = EulerDiscreteScheduler.from_config(pipe.scheduler.config, timestep_spacing="trailing")
        pipe.enable_model_cpu_offload()
        pipe.enable_vae_tiling()
        result["times_s"]["load"] = round(time.time() - s, 1)
        print(f"[concept-test] load: {result['times_s']['load']} s, peak {sampler.peak} MiB", flush=True)

        full_prompt = TEMPLATES[args.template].format(prompt=args.prompt)
        result["full_prompt"] = full_prompt
        images = []
        for i in range(args.takes):
            s = time.time()
            seed = args.seed + i
            img = pipe(prompt=full_prompt, num_inference_steps=4, guidance_scale=0.0,
                       width=args.size, height=args.size,
                       generator=torch.Generator("cpu").manual_seed(seed)).images[0]
            path = RESULTS / f"{tag}_take{i + 1}.png"
            img.save(path)
            images.append(img)
            secs = round(time.time() - s, 1)
            result["times_s"][f"take{i + 1}"] = secs
            result["images"].append({"path": str(path), "seed": seed})
            print(f"[concept-test] take {i + 1}: {secs} s, peak {sampler.peak} MiB", flush=True)

        # Crop check after all GPU work, on the CPU.
        del pipe
        torch.cuda.empty_cache()
        from framing import check_framing, remove_background
        s = time.time()
        for entry, img in zip(result["images"], images):
            entry["framing"] = check_framing(remove_background(img))
            print(f"[concept-test] {Path(entry['path']).name}: "
                  f"{'PASS' if entry['framing']['ok'] else 'FAIL'} ({entry['framing']['reason']})", flush=True)
        result["times_s"]["crop_check_all"] = round(time.time() - s, 1)
        result["framing_pass"] = sum(e["framing"]["ok"] for e in result["images"])
        print(f"[concept-test] framing: {result['framing_pass']} of {args.takes} pass", flush=True)
        result["ok"] = True
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"
        result["traceback"] = traceback.format_exc()
        print(result["traceback"], flush=True)
    finally:
        result["times_s"]["total"] = round(time.time() - t0, 1)
        sampler.stop()
        result["peak_gpu_used_mib"] = sampler.peak
        out = RESULTS / f"{tag}.json"
        out.write_text(json.dumps(result, indent=2))
        print(f"[concept-test] ok={result['ok']} peak={sampler.peak} MiB  results: {out}", flush=True)


if __name__ == "__main__":
    main()
