"""Step 1 test: does Hunyuan3D-2GP shape (+ texture) fit on this GPU?

Usage (from the project folder):
    .venv\\Scripts\\python.exe spike\\run_test.py --stage shape --profile 4
    .venv\\Scripts\\python.exe spike\\run_test.py --stage full  --profile 4

Mirrors the model setup in vendor/Hunyuan3D-2GP/gradio_app.py (mmgp offload profiles).
Writes a GLB and a results JSON to spike/results/. Records wall time per stage and peak
GPU memory as seen by nvidia-smi (sampled every 0.5 s, whole card, not only torch).
"""
import argparse
import json
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

import truststore

truststore.inject_into_ssl()  # this network intercepts HTTPS; trust the Windows certificate store

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT / "vendor" / "Hunyuan3D-2GP"
RESULTS = ROOT / "spike" / "results"
os.environ.setdefault("HF_HOME", str(ROOT / "models" / "hf"))      # same cache as download_models.py
os.environ.setdefault("U2NET_HOME", str(ROOT / "models" / "u2net"))  # rembg background-removal model
sys.path.insert(0, str(REPO))


def gpu_used_mib():
    out = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
        capture_output=True, text=True, check=True,
    ).stdout.strip().splitlines()[0]
    return int(out)


class PeakSampler(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.peak = 0
        self._halt = threading.Event()  # not "_stop": that name is a threading.Thread internal

    def run(self):
        while not self._halt.is_set():
            try:
                self.peak = max(self.peak, gpu_used_mib())
            except Exception:
                pass
            time.sleep(0.5)

    def stop(self):
        self._halt.set()
        self.join(timeout=5)


def replace_property_getter(instance, property_name, new_getter):
    # Copied from gradio_app.py: forces pipeline._execution_device to "cuda" under mmgp.
    original_class = type(instance)
    original_property = getattr(original_class, property_name)
    custom_class = type(f"Custom{original_class.__name__}", (original_class,), {})
    setattr(custom_class, property_name, property(new_getter, original_property.fset))
    instance.__class__ = custom_class
    return instance


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["shape", "full"], required=True)
    ap.add_argument("--profile", type=int, default=4)
    ap.add_argument("--image", default=str(REPO / "assets" / "demo.png"))
    ap.add_argument("--steps", type=int, default=30)
    ap.add_argument("--octree", type=int, default=256)
    ap.add_argument("--seed", type=int, default=1234)
    args = ap.parse_args()

    RESULTS.mkdir(parents=True, exist_ok=True)
    tag = time.strftime("%Y%m%d-%H%M%S") + f"_{args.stage}_p{args.profile}"
    result = {"tag": tag, "args": vars(args), "times_s": {}, "ok": False,
              "gpu_used_before_mib": gpu_used_mib()}
    sampler = PeakSampler()
    sampler.start()
    t0 = time.time()

    def mark(name, start):
        result["times_s"][name] = round(time.time() - start, 1)
        print(f"[caster-test] {name}: {result['times_s'][name]} s, peak so far {sampler.peak} MiB", flush=True)

    try:
        import torch
        from mmgp import offload
        from PIL import Image

        torch.set_default_device("cpu")
        from hy3dgen.rembg import BackgroundRemover
        from hy3dgen.shapegen import FaceReducer, Hunyuan3DDiTFlowMatchingPipeline
        from hy3dgen.shapegen.pipelines import export_to_trimesh

        s = time.time()
        shape_pipe = Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(
            "tencent/Hunyuan3D-2mini", subfolder="hunyuan3d-dit-v2-mini",
            use_safetensors=True, device="cuda",
        )
        replace_property_getter(shape_pipe, "_execution_device", lambda self: "cuda")
        pipe = offload.extract_models("i23d_worker", shape_pipe)
        tex_pipe = None
        if args.stage == "full":
            from hy3dgen.texgen import Hunyuan3DPaintPipeline
            tex_pipe = Hunyuan3DPaintPipeline.from_pretrained("tencent/Hunyuan3D-2")
            pipe.update(offload.extract_models("texgen_worker", tex_pipe))
            tex_pipe.models["multiview_model"].pipeline.vae.use_slicing = True
        kwargs = {}
        if args.profile < 5:
            kwargs["pinnedMemory"] = "i23d_worker/model"
        if args.profile not in (1, 3):
            kwargs["budgets"] = {"*": 2200}
        offload.profile(pipe, profile_no=args.profile, verboseLevel=1, **kwargs)
        mark("load_models", s)

        image = Image.open(args.image)
        if image.mode == "RGB":
            s = time.time()
            image = BackgroundRemover()(image.convert("RGB"))
            mark("remove_background", s)
        else:
            image = image.convert("RGBA")

        s = time.time()
        gen = torch.Generator().manual_seed(args.seed)
        outputs = shape_pipe(image=image, num_inference_steps=args.steps, guidance_scale=5.0,
                             generator=gen, octree_resolution=args.octree,
                             num_chunks=200000, output_type="mesh")
        mesh = export_to_trimesh(outputs)[0]
        mark("shape", s)
        result["shape_faces"] = int(mesh.faces.shape[0])
        shape_path = RESULTS / f"{tag}_shape.glb"
        mesh.export(shape_path)
        result["shape_glb"] = str(shape_path)

        if tex_pipe is not None:
            s = time.time()
            mesh = FaceReducer()(mesh)
            mark("face_reduce", s)
            result["reduced_faces"] = int(mesh.faces.shape[0])
            s = time.time()
            textured = tex_pipe(mesh, image)
            mark("texture", s)
            tex_path = RESULTS / f"{tag}_textured.glb"
            textured.export(tex_path)
            result["textured_glb"] = str(tex_path)

        result["ok"] = True
    except Exception as e:  # record the failure (for example CUDA out of memory) instead of losing it
        result["error"] = f"{type(e).__name__}: {e}"
        result["traceback"] = traceback.format_exc()
        print(result["traceback"], flush=True)
    finally:
        result["times_s"]["total"] = round(time.time() - t0, 1)
        sampler.stop()
        result["peak_gpu_used_mib"] = sampler.peak
        try:
            import torch
            if torch.cuda.is_available():
                result["torch_max_allocated_mib"] = round(torch.cuda.max_memory_allocated() / 2**20)
        except Exception:
            pass
        out = RESULTS / f"{tag}.json"
        out.write_text(json.dumps(result, indent=2))
        print(f"[caster-test] ok={result['ok']} peak={sampler.peak} MiB  results: {out}", flush=True)


if __name__ == "__main__":
    main()
