"""Download only the Hunyuan3D weights the step 1 test needs, into models\\ in the project folder.

Usage (from the project folder):  .venv\\Scripts\\python.exe spike\\download_models.py
"""
import os
import time
from pathlib import Path

import truststore

truststore.inject_into_ssl()  # this network intercepts HTTPS; trust the Windows certificate store

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("HF_HOME", str(ROOT / "models" / "hf"))

from huggingface_hub import snapshot_download  # noqa: E402  (must come after HF_HOME is set)

WANTED = [
    ("tencent/Hunyuan3D-2mini", "hunyuan3d-dit-v2-mini/*"),
    ("tencent/Hunyuan3D-2", "hunyuan3d-delight-v2-0/*"),
    ("tencent/Hunyuan3D-2", "hunyuan3d-paint-v2-0/*"),
]

for repo, pattern in WANTED:
    t = time.time()
    path = snapshot_download(repo_id=repo, allow_patterns=[pattern])
    folder = Path(path) / pattern.rstrip("/*")
    size = sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())
    print(f"[download] {repo} {pattern}: {size / 2**30:.2f} GiB in {time.time() - t:.0f} s", flush=True)

total = sum(f.stat().st_size for f in (ROOT / "models").rglob("*") if f.is_file())
print(f"[download] models folder total: {total / 2**30:.2f} GiB", flush=True)
