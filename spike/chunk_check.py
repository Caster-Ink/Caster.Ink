"""Real-model check for the chunked prompt encoding (engines/concept.py ConceptEngine._encode). Uses the GPU.

Usage (from the project folder):
    .venv\\Scripts\\python.exe spike\\chunk_check.py

It stops before loading anything if the GPU looks busy (same rule as the app: caster/gpu.py busy_reason).
1. Exact match: for a short prompt, _encode (weighting off, and on with no operators) must give exactly what
   diffusers' own encode_prompt gives, so old recipes re-run the same.
2. Long prompt (~160 tokens): one 1024 px take the old way (cut at 77) and one chunked, same seed, with seconds.
3. Weighting: the same seed with and without (rusty:1.5).
Peak GPU memory is sampled from nvidia-smi (whole card), like spike/concept_test.py, so it compares with the
milestone 1 baseline: 8-11.5 s per take, 5,567 MiB peak.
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

SEED = 1000
SHORT = "a weathered oak barrel bound with blackened iron hoops"
LONG = ("a weathered oak barrel bound with three blackened iron hoops, the staves are dark brown and split at the top, "
        "small iron rivets along each hoop, a wooden spigot near the bottom with a brass tap, moss growing in the "
        "cracks on one side, a few drips of dark liquid running down from the tap, the lid is slightly lifted and "
        "tilted, rope wrapped twice around the middle and tied in a loose knot, chalk marks and a painted red "
        "number seven on the front, scratches and dents from years of use, standing on a small square of stone floor")
WEIGHTED = ("a (rusty:1.5) iron barrel", "a rusty iron barrel")


class Ctx:
    def progress(self, *a, **k):
        pass

    def check_cancel(self):
        pass


def main():
    reason = gpu.busy_reason(gpu.snapshot())
    if reason:
        print(f"[chunk-check] not started: the GPU is {reason}. Nothing was loaded.", flush=True)
        return 2

    import torch
    from caster.engines.concept import ConceptEngine

    data = styles.load()
    RESULTS.mkdir(parents=True, exist_ok=True)
    tag = time.strftime("%Y%m%d-%H%M%S") + "_chunks"
    result = {"tag": tag, "ok": False, "times_s": {}, "images": {}, "checks": {}}
    sampler = gpu.PeakSampler()
    sampler.start()
    try:
        s = time.time()
        eng = ConceptEngine()
        eng.load(Ctx())
        pipe = eng.pipe
        result["times_s"]["load"] = round(time.time() - s, 1)
        print(f"[chunk-check] load: {result['times_s']['load']} s, peak {sampler.peak} MiB", flush=True)

        # 1. exact match on a short prompt. encode_prompt isn't wrapped in no_grad by diffusers (only __call__ is):
        # without no_grad here, autograd keeps both encoders' activations on the GPU for as long as `ref` lives.
        # The first version of this script did that: about 380 MiB extra and 53-77 s takes (2026-11-11).
        full = styles.full_prompt(SHORT, "freeform", data)
        with torch.no_grad():
            ref, _, ref_pooled, _ = pipe.encode_prompt(prompt=full, device=pipe._execution_device,
                                                       num_images_per_prompt=1, do_classifier_free_guidance=False)
        for name, weighting in (("off", False), ("on_no_operators", True)):
            emb, pooled = eng._encode(full, weighting)
            same = emb.shape == ref.shape and torch.equal(emb, ref) and torch.equal(pooled, ref_pooled)
            diff = (emb.float() - ref.float()).abs().max().item() if emb.shape == ref.shape else None
            result["checks"][f"exact_{name}"] = {"equal": same, "max_abs_diff": diff, "shape": list(emb.shape)}
            print(f"[chunk-check] short prompt, weighting {name}: exactly equal = {same} (max diff {diff})", flush=True)
        del ref, ref_pooled, emb, pooled
        torch.cuda.empty_cache()

        def note(name, secs, path):
            result["images"][name] = str(path)
            result["times_s"][name] = secs
            print(f"[chunk-check] {name}: {secs} s, peak {sampler.peak} MiB -> {Path(path).name}", flush=True)

        def draw_old(name, prompt):  # the way Caster drew before chunking: diffusers cuts the prompt at 77
            t = time.time()
            with torch.no_grad():
                img = pipe(prompt=prompt, num_inference_steps=4, guidance_scale=0.0, width=1024, height=1024,
                           generator=torch.Generator("cpu").manual_seed(SEED)).images[0]
            path = RESULTS / f"{tag}_{name}.png"
            img.save(path)
            note(name, round(time.time() - t, 1), path)

        def draw_app(name, prompt, weighting):  # exactly what Caster runs now: ConceptEngine.run
            run_dir = RESULTS / f"{tag}_{name}"
            r = eng.run({"run_dir": str(run_dir), "full_prompt": prompt, "weighting": weighting,
                         "seeds": [SEED], "files": ["take_1.png"], "size": 1024}, Ctx())
            take = r["takes"][0]
            note(name, take["seconds"], run_dir / take["file"])
            result["checks"][f"framing_{name}"] = take["framing"]

        # 2. long prompt, old way and chunked
        long_full = styles.full_prompt(LONG, "freeform", data)
        count = tokens.count(long_full)
        result["checks"]["long_prompt"] = {"tokens": count["tokens"], "chunks": count["chunks"]}
        print(f"[chunk-check] long prompt: {count['tokens']} tokens, {count['chunks']} chunks", flush=True)
        draw_old("long_cut_at_77", long_full)
        draw_app("long_chunked", long_full, False)

        # 3. weighting
        draw_app("weighted_rusty_1_5", styles.full_prompt(WEIGHTED[0], "freeform", data), True)
        draw_app("unweighted_rusty", styles.full_prompt(WEIGHTED[1], "freeform", data), True)
        result["ok"] = True
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"
        result["traceback"] = traceback.format_exc()
        print(result["traceback"], flush=True)
    finally:
        result["peak_gpu_used_mib"] = sampler.stop()
        out = RESULTS / f"{tag}.json"
        out.write_text(json.dumps(result, indent=2))
        print(f"[chunk-check] ok={result['ok']} peak={result['peak_gpu_used_mib']} MiB  results: {out}", flush=True)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
