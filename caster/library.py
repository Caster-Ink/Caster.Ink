"""The library: one folder per cast, with recipe.json as the record of what was made and how.

library/<run-id>/
    recipe.json          prompt, style, seeds, picked take, models, settings, timings, state
    concepts/take_N.png  concept images
    input.png            uploaded image (image runs and re-casts)
    input_nobg.png       the image after background removal (what the 3D model saw)
    shape.glb            untextured shape
    model.glb            textured model
    thumb.png            256 px thumbnail
    exports/             STL and zipped OBJ exports
"""
import json
import os
import re
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path

from PIL import Image

RECIPE = "recipe.json"
SETTINGS = "settings.json"
THUMB_SIZE = 256


def _atomic_write_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    for attempt in range(5):  # Windows: a reader (or antivirus) can briefly hold the file
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.1 * (attempt + 1))
    os.replace(tmp, path)


def _read_json(path: Path):
    """Read JSON, retrying briefly: on Windows a file that is being atomically replaced by os.replace()
    can't be opened for a moment (PermissionError). Found by repeated test runs, 2 of 8 failed."""
    for attempt in range(10):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except PermissionError:
            time.sleep(0.02 * (attempt + 1))
    return json.loads(path.read_text(encoding="utf-8"))


def slugify(text: str, max_len: int = 32) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:max_len].strip("-") or "cast"


class Library:
    def __init__(self, root: Path, trash=None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._trash = trash  # function(path) -> None; default: Windows Recycle Bin via send2trash

    # ---- runs -------------------------------------------------------------------------------
    def new_run(self, *, source: str, prompt: str = "", style: str = "freeform", parent: str = None,
                **extra) -> dict:
        with self._lock:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            base = f"{stamp}-{slugify(prompt or source)}"
            run_id, n = base, 2
            while (self.root / run_id).exists():
                run_id, n = f"{base}-{n}", n + 1
            (self.root / run_id).mkdir()
            recipe = {
                "id": run_id,
                "created": datetime.now().isoformat(timespec="seconds"),
                "source": source,  # "prompt" | "image" | "recast"
                "parent": parent,
                "prompt": prompt,
                "style": style,
                "state": "new",
                "concepts": {"takes": []},
                "picked_take": None,
                "input": None,
                "cast": None,
                "files": {},
                "error": None,
                "note": None,
                **extra,
            }
            self.write(run_id, recipe)
            return recipe

    def dir(self, run_id: str) -> Path:
        path = (self.root / run_id).resolve()
        if path.parent != self.root.resolve() or not (path / RECIPE).exists():
            raise KeyError(run_id)
        return path

    def read(self, run_id: str) -> dict:
        return _read_json(self.dir(run_id) / RECIPE)

    def write(self, run_id: str, recipe: dict) -> None:
        with self._lock:
            _atomic_write_json(self.root / run_id / RECIPE, recipe)

    def update(self, run_id: str, **fields) -> dict:
        with self._lock:
            recipe = self.read(run_id)
            recipe.update(fields)
            self.write(run_id, recipe)
            return recipe

    def list(self, q: str = None) -> list:
        out = []
        for d in self.root.iterdir():
            if not (d / RECIPE).is_file():
                continue
            try:
                r = _read_json(d / RECIPE)
            except (OSError, json.JSONDecodeError):
                continue
            if q and q.lower() not in (r.get("prompt") or "").lower():
                continue
            entry = {k: r.get(k) for k in ("id", "created", "source", "prompt", "style", "state", "files",
                                            "parent", "error", "upload_name", "safe_mode")}
            takes = (r.get("concepts") or {}).get("takes") or []
            entry["preview"] = (r.get("files") or {}).get("thumb") or (takes[0]["file"] if takes else None)
            out.append(entry)
        return sorted(out, key=lambda r: r["created"] or "", reverse=True)

    def delete(self, run_id: str) -> None:
        path = self.dir(run_id)
        if self._trash is not None:
            self._trash(path)
        else:
            from send2trash import send2trash
            send2trash(str(path))  # Recycle Bin, not a permanent delete

    # ---- settings (library\settings.json) -----------------------------------------------------
    def settings(self) -> dict:
        path = self.root / SETTINGS
        try:
            return _read_json(path) if path.is_file() else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def update_settings(self, **fields) -> dict:
        with self._lock:
            data = {**self.settings(), **fields}
            _atomic_write_json(self.root / SETTINGS, data)
            return data

    # ---- files ------------------------------------------------------------------------------
    def save_upload(self, run_id: str, data: bytes) -> str:
        """Store an uploaded image as input.png (converted to PNG, alpha kept)."""
        import io
        img = Image.open(io.BytesIO(data))
        img.load()
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
        img.save(self.dir(run_id) / "input.png")
        return "input.png"

    def copy_into(self, run_id: str, src: Path, name: str) -> str:
        shutil.copyfile(src, self.dir(run_id) / name)
        return name

    def make_thumb(self, run_id: str, rel_src: str) -> str:
        d = self.dir(run_id)
        img = Image.open(d / rel_src).convert("RGBA")
        img.thumbnail((THUMB_SIZE, THUMB_SIZE))
        canvas = Image.new("RGBA", (THUMB_SIZE, THUMB_SIZE), (255, 255, 255, 255))
        canvas.alpha_composite(img, ((THUMB_SIZE - img.width) // 2, (THUMB_SIZE - img.height) // 2))
        canvas.convert("RGB").save(d / "thumb.png")
        return "thumb.png"
