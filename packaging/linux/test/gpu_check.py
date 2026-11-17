"""Step 5 of the AppImage plan: a few seconds of GPU work, no models. Run with the AppImage's own Python in a
container that has the GPU passed in (packaging/linux/test/gpu.ps1):

    <unpacked AppImage>/AppRun --caster-python gpu_check.py REPORT.json

Checks: torch sees the GPU, and the compiled rasterizer draws one triangle on it (and, as a comparison, on the CPU).
"""
import json
import subprocess
import sys

import torch

out = {}
try:
    smi = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=30)
    out["nvidia_smi"] = (smi.stdout or smi.stderr).strip()
except OSError as e:
    out["nvidia_smi"] = f"not available: {e}"
out["torch"] = torch.__version__
out["cuda_available"] = torch.cuda.is_available()
if out["cuda_available"]:
    out["gpu"] = torch.cuda.get_device_name(0)
    out["compute_capability"] = ".".join(map(str, torch.cuda.get_device_capability(0)))
    from custom_rasterizer import rasterize

    # One triangle in clip coordinates (x, y, z, w): corners (-0.5,-0.5), (0.5,-0.5), (0,0.5), on a 64 x 64 image.
    # Its area is 1/8 of the picture, so about 512 of the 4096 pixels should be covered.
    corners = [[-0.5, -0.5, 0.5, 1.0], [0.5, -0.5, 0.5, 1.0], [0.0, 0.5, 0.5, 1.0]]
    results = {}
    for device in ("cuda", "cpu"):
        try:
            pos = torch.tensor([corners], dtype=torch.float32, device=device)
            tri = torch.tensor([[0, 1, 2]], dtype=torch.int32, device=device)
            findices, bary = rasterize(pos, tri, (64, 64))
            if device == "cuda":
                torch.cuda.synchronize()
            results[device] = findices.cpu()
            out[f"covered_pixels_{device}"] = int((findices > 0).sum())
        except Exception as e:
            out[f"error_{device}"] = repr(e)
    if "cuda" in results and "cpu" in results:
        out["gpu_and_cpu_agree"] = bool(torch.equal(results["cuda"], results["cpu"]))
    out["gpu_memory_peak_mib"] = round(torch.cuda.max_memory_allocated() / 2**20, 2)
out["ok"] = bool(out.get("cuda_available") and 400 <= out.get("covered_pixels_cuda", 0) <= 620)
print(json.dumps(out, indent=1))
with open(sys.argv[1], "w", encoding="utf-8") as f:
    json.dump(out, f, indent=1)
