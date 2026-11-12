"""Fake engines: no GPU, no models. Used by the tests and for GUI development (python -m caster --fake)."""
import json
import shutil
import time
from pathlib import Path

from PIL import Image, ImageDraw

from .base import Engine


class FakeConceptEngine(Engine):
    family = "concepts"

    def __init__(self, delay: float = 0.0, fail_takes=(), crash: bool = False):
        super().__init__()
        self.delay = delay
        self.fail_takes = set(fail_takes)  # 1-based take positions within a job that fail the crop check
        self.crash = crash

    def run(self, params, ctx):
        if self.crash:
            raise RuntimeError("fake engine crash")
        run_dir = Path(params["run_dir"])
        takes = []
        n = len(params["seeds"])
        for i, (seed, rel) in enumerate(zip(params["seeds"], params["files"]), start=1):
            ctx.check_cancel()
            ctx.progress("drawing", (i - 1) / n, f"take {i} of {n}")
            time.sleep(self.delay)
            img = Image.new("RGB", (256, 256), "white")
            hue = (seed * 47) % 255
            ImageDraw.Draw(img).ellipse([64, 48, 192, 208], fill=(hue, 120, 255 - hue))
            (run_dir / rel).parent.mkdir(parents=True, exist_ok=True)
            img.save(run_dir / rel)
            ok = i not in self.fail_takes
            takes.append({"file": rel, "seed": seed, "seconds": self.delay, "start": params.get("start", "noise"),
                          "framing": {"ok": ok, "reason": "ok" if ok else "touches edge"}})
        return {"takes": takes, "model": {"name": "fake"}}


class FakeCastEngine(Engine):
    family = "cast"

    def __init__(self, delay: float = 0.0, crash: bool = False):
        super().__init__()
        self.delay = delay
        self.crash = crash

    def run(self, params, ctx):
        if self.crash:
            raise RuntimeError("fake engine crash")
        step = params.get("step")
        if step == "shape":
            return self._shape(params, ctx)
        if step == "texture":
            return self._texture(params, ctx)
        shape, texture = self._shape(params, ctx), self._texture(params, ctx)  # a job with no step: old queue entry
        return {**shape, **texture, "files": {**shape["files"], **texture["files"]}}

    def _stages(self, stages, ctx):
        for stage in stages:
            ctx.check_cancel()
            ctx.progress(stage, None)
            time.sleep(self.delay)

    def _shape(self, params, ctx):
        import trimesh

        from .. import meshcheck
        self._stages(("removing background", "shape", "cleaning shells"), ctx)
        run_dir = Path(params["run_dir"])
        if not params.get("cutout_ready"):
            Image.open(run_dir / params["image"]).convert("RGBA").save(run_dir / "input_nobg.png")
        # a big box, a medium box and a speck: the speck is litter and the shell review has something to show
        parts = [trimesh.creation.box().subdivide(), trimesh.creation.icosphere(subdivisions=0, radius=0.3),
                 trimesh.creation.box(extents=(0.01, 0.01, 0.01))]
        parts[1].apply_translation((0, 1.2, 0))
        parts[2].apply_translation((1.5, 0, 0))
        trimesh.util.concatenate(parts).export(run_dir / "shape.glb")
        mesh, report = meshcheck.clean(meshcheck.load_mesh(run_dir / "shape.glb"), keep_ids=[0])
        mesh.export(run_dir / "shape_clean.glb")
        (run_dir / "shells.json").write_text(json.dumps(report), encoding="utf-8")
        return {"files": {"shape": "shape.glb", "shape_clean": "shape_clean.glb", "nobg": "input_nobg.png",
                          "shells": "shells.json"},
                "shells": meshcheck.shell_summary(report), "faces_shape": report["faces_before"], "times_s": {}}

    def _texture(self, params, ctx):
        self._stages(("reducing faces", "texture", "saving"), ctx)
        run_dir = Path(params["run_dir"])
        shutil.copyfile(run_dir / "shape_clean.glb", run_dir / "model.glb")
        return {"files": {"model": "model.glb"}, "faces_model": 0, "models": {"name": "fake"}, "times_s": {}}


class FakeViewsEngine(Engine):
    """Stands in for Qwen: writes a solid image and an ellipse cutout for each task."""
    family = "views"

    def __init__(self, delay: float = 0.0, fail: bool = False):
        super().__init__()
        self.delay = delay
        self.fail = fail

    def run(self, params, ctx):
        run_dir = Path(params["run_dir"])
        if self.fail:
            raise RuntimeError("fake Qwen failure")
        made = {}
        for task in params["tasks"]:
            ctx.check_cancel()
            ctx.progress({"relight": "relighting", "view": "making views", "solid": "making windows solid"}[task["kind"]], None)
            time.sleep(self.delay)
            image = Image.new("RGB", (256, 256), (40, 40, 50) if task["kind"] == "solid" else (90, 110, 130))
            (run_dir / task["out"]).parent.mkdir(parents=True, exist_ok=True)
            image.save(run_dir / task["out"])
            fake_cutout(image).save(run_dir / task["nobg"])
            key = "front" if task["kind"] == "relight" else task["view"]
            if task["kind"] == "solid":
                made[key] = {**made.get(key, {}), "file": task["out"], "nobg": task["nobg"], "solid": True, "solid_seconds": self.delay}
            else:
                made[key] = {"source": "qwen", "file": task["out"], "nobg": task["nobg"], "seed": task["seed"], "seconds": self.delay, "solid": False}
        return {"views": made, "times_s": {}}


def fake_cutout(img: Image.Image) -> Image.Image:
    """Stands in for the background remover: an opaque ellipse in the middle of the image."""
    out = img.convert("RGBA")
    alpha = Image.new("L", out.size, 0)
    w, h = out.size
    ImageDraw.Draw(alpha).ellipse([w // 5, h // 8, w - w // 5, h - h // 8], fill=255)
    out.putalpha(alpha)
    return out
