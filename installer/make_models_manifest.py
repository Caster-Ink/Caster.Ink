"""Write caster/models_manifest.json from a models folder that already works.

    python installer/make_models_manifest.py MODELS_DIR

For each model in SPEC below it reads the revision (the commit id in the folder's refs/main), then lists the files
Caster.Ink loads with their size and SHA-256. It only reads MODELS_DIR. Hashing about 26 GB takes a few minutes.

The manifest is what the downloader (caster/downloads.py) fetches and checks, and what pins every model to an exact
revision. Run this again only when a model changes on purpose; review the diff before committing it.

Files left out although they are in the Hugging Face repos (judged from the code that loads them):
- Hunyuan3D-2mini: model.fp16.ckpt (the shape pipeline is loaded with use_safetensors=True)
- Hunyuan3D-2 paint: unet/diffusion_pytorch_model.safetensors (the paint UNet is loaded from the .bin)
- Hunyuan3D-2mv: the hunyuan3d-dit-v2-mv-turbo folder (Caster.Ink uses hunyuan3d-dit-v2-mv)
"""
import fnmatch
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from caster.engines import concept  # noqa: E402  (constants only: no torch is imported)

REMBG = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/"  # where rembg itself fetches them from
OPENRAIL = "CreativeML Open RAIL++-M"
HUNYUAN = "Tencent Hunyuan 3D 2.0 Community License"

SPEC = [
    {"id": "sdxl-base", "title": "SDXL base 1.0", "use": "concept images", "licence": OPENRAIL,
     "repo": concept.BASE, "patterns": concept.BASE_PATTERNS},
    {"id": "sdxl-lightning", "title": "SDXL-Lightning (4 steps)", "use": "concept images", "licence": OPENRAIL,
     "repo": concept.LIGHTNING[0], "patterns": [concept.LIGHTNING[1]]},
    {"id": "sdxl-vae", "title": "SDXL VAE (fp16 fix)", "use": "concept images", "licence": "MIT",
     "repo": concept.VAE, "patterns": ["config.json", "diffusion_pytorch_model.safetensors"]},
    {"id": "hunyuan3d-2mini", "title": "Hunyuan3D-2mini", "use": "shape", "licence": HUNYUAN,
     "repo": "tencent/Hunyuan3D-2mini",
     "patterns": ["hunyuan3d-dit-v2-mini/config.yaml", "hunyuan3d-dit-v2-mini/model.fp16.safetensors"]},
    {"id": "hunyuan3d-2", "title": "Hunyuan3D-2.0 paint", "use": "texture", "licence": HUNYUAN,
     "repo": "tencent/Hunyuan3D-2", "patterns": ["hunyuan3d-delight-v2-0/*", "hunyuan3d-paint-v2-0/*"],
     "skip": ["hunyuan3d-paint-v2-0/unet/diffusion_pytorch_model.safetensors"]},
    {"id": "hunyuan3d-2mv", "title": "Hunyuan3D-2mv", "use": "shape from several views (Extra views)",
     "licence": HUNYUAN, "optional": True, "repo": "tencent/Hunyuan3D-2mv",
     "patterns": ["hunyuan3d-dit-v2-mv/config.yaml", "hunyuan3d-dit-v2-mv/model.fp16.safetensors"]},
    {"id": "u2net", "title": "u2net", "use": "crop check on concept images", "licence": "Apache-2.0",
     "folder": "u2net", "urls": {"u2net.onnx": REMBG + "u2net.onnx"}},
    {"id": "birefnet-general-lite", "title": "BiRefNet-lite", "use": "background removal for casts", "licence": "MIT",
     "folder": "u2net",
     "urls": {"birefnet-general-lite.onnx": REMBG + "BiRefNet-general-bb_swin_v1_tiny-epoch_232.onnx"}},
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(8 * 2**20)
            if not block:
                return h.hexdigest()
            h.update(block)


def entry(path: Path, name: str, **extra) -> dict:
    print(f"  {name}  {path.stat().st_size:,}", flush=True)
    return {"path": name, "size": path.stat().st_size, "sha256": sha256(path), **extra}


def hf_model(models: Path, spec: dict) -> dict:
    repo_dir = models / "hf" / "hub" / ("models--" + spec["repo"].replace("/", "--"))
    revision = (repo_dir / "refs" / "main").read_text(encoding="utf-8").strip()
    snapshot = repo_dir / "snapshots" / revision
    names = sorted(p.relative_to(snapshot).as_posix() for p in snapshot.rglob("*") if p.is_file())
    wanted = [n for n in names if any(fnmatch.fnmatch(n, pat) for pat in spec["patterns"])
              and n not in spec.get("skip", [])]
    exact = [pat for pat in spec["patterns"] if "*" not in pat]
    lacking = [pat for pat in exact if pat not in wanted]
    if lacking or not wanted:
        raise SystemExit(f"{spec['repo']}: not in {snapshot}: {lacking or spec['patterns']}")
    return {"repo": spec["repo"], "revision": revision, "files": [entry(snapshot / n, n) for n in wanted]}


def url_model(models: Path, spec: dict) -> dict:
    folder = models / spec["folder"]
    return {"folder": spec["folder"], "files": [entry(folder / n, n, url=u) for n, u in spec["urls"].items()]}


def main(argv) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    models = Path(argv[1])
    out = []
    for spec in SPEC:
        print(spec["id"], flush=True)
        body = hf_model(models, spec) if "repo" in spec else url_model(models, spec)
        out.append({"id": spec["id"], "title": spec["title"], "use": spec["use"], "licence": spec["licence"],
                    "optional": bool(spec.get("optional")), **body})
    target = ROOT / "caster" / "models_manifest.json"
    target.write_text(json.dumps({"version": 1, "models": out}, indent=1) + "\n", encoding="utf-8")
    total = sum(f["size"] for m in out if not m["optional"] for f in m["files"])
    extra = sum(f["size"] for m in out if m["optional"] for f in m["files"])
    print(f"wrote {target}: {total / 2**30:.2f} GiB needed, {extra / 2**30:.2f} GiB optional", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
