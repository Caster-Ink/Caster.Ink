"""Extra views: Qwen-Image-Edit 2511 through a private ComfyUI. Job kind "views".

A job is a list of tasks. "relight" evens out the lighting of the front image; "view" makes a back or side view from the relit front.
Measured 2026-11-09 on the RTX 2060 6 GB: 323-351 s per image, peak 5,361 MiB, about 21 GB of RAM.
"""
import time
import uuid
from pathlib import Path

from PIL import Image

from .. import config, cutout, views
from ..framing import cast_cutout, own_roles
from . import comfy
from .base import Engine, JobCancelled

IMAGE_LIMIT_S = 25 * 60
MIN_FREE_RAM_GB = 18  # measured: 21.7 GB free when idle was enough, while ComfyUI used about 21 GB and swapped the rest


def preflight() -> None:
    """Plain errors for anything missing, before ComfyUI is started."""
    problems = comfy_problems(config.comfy_paths())
    free = comfy.available_ram_gb()
    if free < MIN_FREE_RAM_GB:
        problems.append(f"not enough free memory: {free:.1f} GB free, about {MIN_FREE_RAM_GB} GB needed. Close other programs and retry")
    if problems:
        raise RuntimeError("Can't make extra views: " + "; ".join(problems) + ".")


def comfy_problems(paths) -> list:
    """What's missing for Extra views and Solid windows, without the memory check (the Settings page shows this too)."""
    problems = []
    d = paths.comfy_dir
    if d is None:
        return ["ComfyUI wasn't found. Choose its folder in Settings"]
    if not (d / "main.py").is_file():
        problems.append(f"ComfyUI wasn't found at {d} (no main.py there)")
    if paths.comfy_python is None or not paths.comfy_python.is_file():
        problems.append(f"ComfyUI's Python wasn't found at {paths.comfy_python}")
    if paths.comfy_model_paths_file is not None and not paths.comfy_model_paths_file.is_file():
        problems.append(f"the model-paths file wasn't found at {paths.comfy_model_paths_file}")
    if not (d / "custom_nodes" / "ComfyUI-GGUF").is_dir():
        problems.append("the ComfyUI-GGUF custom node isn't installed")
    models = paths.comfy_models_dir
    for folder, names in views.MODEL_FILES.items():
        for name in names:
            if models is None or not (models / folder / name).is_file():
                problems.append(f"model file missing: {folder}\\{name}")
    return problems


def white_background(path: Path) -> Image.Image:
    rgba = Image.open(path).convert("RGBA")
    white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    white.alpha_composite(rgba)
    return white.convert("RGB")


class QwenEngine(Engine):
    family = "views"

    def __init__(self, server=None, image_limit: float = IMAGE_LIMIT_S, poll: float = 2.0):
        super().__init__()
        self.server = server
        self._checks = server is None  # a test supplies its own server, and has no ComfyUI to check for
        self.image_limit = image_limit
        self.poll = poll

    def load(self, ctx):
        ctx.progress("starting ComfyUI", None)
        if self._checks:
            preflight()
            self.server = comfy.ComfyServer()
        self.server.start()
        self.loaded = True

    def close(self):
        if self.server is not None:
            self.server.stop()
        self.loaded = False

    def _generate(self, workflow, ctx) -> Path:
        prompt_id = self.server.submit(workflow)
        started = time.time()
        while True:
            try:
                ctx.check_cancel()
            except JobCancelled:
                self.server.interrupt()  # a view takes over 5 minutes: stop it now, not at the next boundary
                raise
            self.server.check_alive()
            if time.time() - started > self.image_limit:
                raise RuntimeError(f"Making one image went past the {self.image_limit / 60:.0f} minute limit.")
            output = self.server.result(prompt_id)
            if output is not None:
                return output
            time.sleep(self.poll)

    def run(self, params, ctx):
        run_dir = Path(params["run_dir"])
        made = {}
        tasks = params["tasks"]
        for i, task in enumerate(tasks):
            ctx.check_cancel()
            kind = task["kind"]
            relight = kind == "relight"
            stage = {"relight": "relighting", "view": "making views", "solid": "making windows solid"}[kind]
            ctx.progress(stage, i / len(tasks), None if relight else views.VIEWS[task["view"]]["label"])
            t = time.time()
            name = f"{uuid.uuid4().hex}.png"
            source = white_background(run_dir / task["image"])
            source.save(self.server.input_dir / name)
            prefix = uuid.uuid4().hex
            if relight:
                workflow = views.relight_workflow(name, task["seed"], prefix)
            elif kind == "solid":
                workflow = views.solid_windows_workflow(name, task["seed"], prefix)
            else:
                workflow = views.view_workflow(name, task["view"], task["seed"], prefix)
            try:
                output = self._generate(workflow, ctx)
                image = Image.open(output).convert("RGB")
                image.load()
                output.unlink()
            finally:
                (self.server.input_dir / name).unlink(missing_ok=True)
            out, nobg = run_dir / task["out"], run_dir / task["nobg"]
            out.parent.mkdir(parents=True, exist_ok=True)
            image.save(out)
            cleaned, _ = cutout.clean(cast_cutout(image, roles=own_roles("extra-view models")), source=image)
            cleaned.save(nobg)
            key = "front" if relight else task["view"]
            seconds = round(time.time() - t, 1)
            if kind == "solid":  # the same view, edited: where it came from stays as it was
                made[key] = {**made.get(key, {}), "file": task["out"], "nobg": task["nobg"], "solid": True, "solid_seconds": seconds}
            else:
                made[key] = {"source": "qwen", "file": task["out"], "nobg": task["nobg"], "seed": task["seed"], "seconds": seconds, "solid": False}
        return {"views": made, "times_s": {}}
