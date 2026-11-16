"""Shape + texture: Hunyuan3D-2mini shape and Hunyuan3D-2 paint, through Hunyuan3D-2GP's mmgp offload.

Same setup as spike/run_test.py (measured 2026-11-07 on the RTX 2060 6 GB, profile 4: shape 38.5 s,
texture 138.2 s, peak 5,401 MiB).
"""
import json
import sys
import time
from pathlib import Path

from PIL import Image

from .. import cutout, meshcheck
from ..config import VENDOR_HUNYUAN
from ..framing import CAST_REMOVER, cast_cutout, own_roles
from .base import Engine

SHAPE_MODEL = ("tencent/Hunyuan3D-2mini", "hunyuan3d-dit-v2-mini")
MV_SHAPE_MODEL = ("tencent/Hunyuan3D-2mv", "hunyuan3d-dit-v2-mv")  # several views; measured 2026-11-09: 145-190 s, peak 5,813 MiB
TEXTURE_MODEL = "tencent/Hunyuan3D-2"


def _replace_property_getter(instance, property_name, new_getter):
    # From Hunyuan3D-2GP gradio_app.py: forces pipeline._execution_device to "cuda" under mmgp.
    cls = type(instance)
    prop = getattr(cls, property_name)
    custom = type(f"Custom{cls.__name__}", (cls,), {property_name: property(new_getter, prop.fset)})
    instance.__class__ = custom
    return instance


class HunyuanEngine(Engine):
    family = "cast"

    def __init__(self, profile: int = 4, shape_model=SHAPE_MODEL, family: str = "cast"):
        super().__init__()
        self.profile = profile
        self.shape_model = shape_model
        self.family = family

    def load(self, ctx):
        if str(VENDOR_HUNYUAN) not in sys.path:
            sys.path.insert(0, str(VENDOR_HUNYUAN))
        import torch
        from mmgp import offload

        ctx.progress("loading 3D models", None)
        torch.set_default_device("cpu")
        from hy3dgen.shapegen import FaceReducer, Hunyuan3DDiTFlowMatchingPipeline
        from hy3dgen.shapegen.pipelines import export_to_trimesh
        from hy3dgen.texgen import Hunyuan3DPaintPipeline

        shape = Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(
            self.shape_model[0], subfolder=self.shape_model[1], use_safetensors=True, device="cuda")
        _replace_property_getter(shape, "_execution_device", lambda self: "cuda")
        pipe = offload.extract_models("i23d_worker", shape)
        texture = Hunyuan3DPaintPipeline.from_pretrained(TEXTURE_MODEL)
        pipe.update(offload.extract_models("texgen_worker", texture))
        texture.models["multiview_model"].pipeline.vae.use_slicing = True
        kwargs = {}
        if self.profile < 5:
            kwargs["pinnedMemory"] = "i23d_worker/model"
        if self.profile not in (1, 3):
            kwargs["budgets"] = {"*": 2200}
        offload.profile(pipe, profile_no=self.profile, verboseLevel=0, **kwargs)

        self.torch = torch
        self.shape, self.texture = shape, texture
        self.face_reducer = FaceReducer()
        self.export_to_trimesh = export_to_trimesh
        self.loaded = True

    def run(self, params, ctx):
        step = params.get("step")
        if step == "shape":
            return self._run_shape(params, ctx)
        if step == "texture":
            return self._run_texture(params, ctx)
        # no step: a job queued by a version from before casts were split in two
        shape = self._run_shape(params, ctx)
        texture = self._run_texture(params, ctx)
        return {**shape, **texture, "files": {**shape["files"], **texture["files"]},
                "times_s": {**shape["times_s"], **texture["times_s"]}}

    def _run_shape(self, params, ctx):
        run_dir = Path(params["run_dir"])
        times = {}
        files = {"shape": "shape.glb", "shape_clean": "shape_clean.glb", "nobg": "input_nobg.png", "shells": "shells.json"}
        image = Image.open(run_dir / params["image"])
        image.load()
        ctx.check_cancel()
        if params.get("cutout_ready"):  # the service made the cutout already (review step)
            image = image.convert("RGBA")
            cutout_report = None
        elif cutout.needs_background_removal(image):
            ctx.progress("removing background", 0.02, None)
            t = time.time()
            memory = {}
            raw = cast_cutout(image, roles=own_roles("3D models"), memory=memory)
            raw.save(run_dir / "input_nobg_raw.png")
            files["nobg_raw"] = "input_nobg_raw.png"
            times["remove_background"] = round(time.time() - t, 1)
            t = time.time()
            image, cutout_report = cutout.clean(raw, source=image, remove_strands=params.get("remove_strands", True))
            cutout_report["remover"] = CAST_REMOVER
            cutout_report["memory"] = memory
            times["cutout_clean"] = round(time.time() - t, 2)
        else:  # the image brought its own transparency: it is somebody's deliberate cutout, so leave it alone
            image = image.convert("RGBA")
            cutout_report = {"skipped": "the image already had transparency"}
        if not params.get("cutout_ready"):
            image.save(run_dir / "input_nobg.png")
        condition = image
        if params.get("views"):  # 2mv: a dict of views, with the view names as its tags
            condition = {"front": image, **{tag: Image.open(run_dir / rel).convert("RGBA") for tag, rel in params["views"].items()}}

        ctx.check_cancel()
        ctx.progress("shape", 0.05, None)
        t = time.time()
        gen = self.torch.Generator().manual_seed(int(params["seed"]))
        outputs = self.shape(image=condition, num_inference_steps=params.get("steps", 30), guidance_scale=5.0,
                             generator=gen, octree_resolution=params.get("octree", 256),
                             num_chunks=200000, output_type="mesh")
        mesh = self.export_to_trimesh(outputs)[0]
        times["shape"] = round(time.time() - t, 1)
        faces_shape = int(mesh.faces.shape[0])
        mesh.export(run_dir / "shape.glb")

        ctx.check_cancel()
        ctx.progress("cleaning shells", 0.22, None)
        t = time.time()
        # Reloaded from the file so piece ids match what the shell review later reads from the same file.
        mesh, shell_report = meshcheck.clean(meshcheck.load_mesh(run_dir / "shape.glb"),
                                             min_face_frac=params.get("min_shell_frac", meshcheck.MIN_FACE_FRAC))
        mesh.export(run_dir / "shape_clean.glb")
        (run_dir / "shells.json").write_text(json.dumps(shell_report, indent=1), encoding="utf-8")
        times["shell_clean"] = round(time.time() - t, 1)
        return {
            "files": files,
            "cutout": cutout_report,
            "shells": meshcheck.shell_summary(shell_report),  # the full list is in shells.json
            "faces_shape": faces_shape,
            "times_s": times,
        }

    def _run_texture(self, params, ctx):
        run_dir = Path(params["run_dir"])
        times = {}
        ctx.check_cancel()
        ctx.progress("reducing faces", 0.25, None)
        t = time.time()
        mesh = self.face_reducer(meshcheck.load_mesh(run_dir / "shape_clean.glb"))
        times["face_reduce"] = round(time.time() - t, 1)
        image = Image.open(run_dir / params.get("front", "input_nobg.png")).convert("RGBA")

        ctx.check_cancel()
        ctx.progress("texture", 0.3, "the longest stage, about 2-3 minutes on this laptop")
        t = time.time()
        if params.get("colour_views"):
            from ..views import VIEWS
            from .paint import paint_with_colour
            swaps = {VIEWS[name]["index"]: Image.open(run_dir / rel).convert("RGBA") for name, rel in params["colour_views"].items()}
            textured = paint_with_colour(self.texture, self.torch, mesh, image, swaps)
        else:
            textured = self.texture(mesh, image)
        times["texture"] = round(time.time() - t, 1)
        ctx.progress("saving", 0.98, None)
        textured.export(run_dir / "model.glb")
        return {
            "files": {"model": "model.glb"},
            "faces_model": int(mesh.faces.shape[0]),
            "times_s": times,
            "models": {"shape": "/".join(self.shape_model), "texture": TEXTURE_MODEL, "profile": self.profile,
                       "steps": params.get("steps", 30), "octree": params.get("octree", 256),
                       "guidance": 5.0},
        }
