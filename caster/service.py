"""The service: ties together the library, the job queue and the GPU worker.

A background thread collects worker events and starts the next queued job whenever the worker is free.
All public methods are safe to call from the API threads.
"""
import io
import json
import random
import shutil
import threading
import uuid
from datetime import datetime
from pathlib import Path

from PIL import Image

from . import cutout as cutout_mod
from . import export as export_mod
from . import meshcheck
from . import styles as styles_mod
from . import views as views_mod
from .jobqueue import ACTIVE as ACTIVE_JOB_STATES
from .jobqueue import JobQueue
from .library import Library, slugify

TAKES = 4
CONCEPT_SIZE = 1024
CAST_DEFAULTS = {"profile": 4, "steps": 30, "octree": 256}
OPTION_DEFAULTS = {"review_cutout": False, "review_shells": False, "remove_strands": True,
                   "extra_views": False, "review_views": True, "relight_front": True, "solid_windows": False, "view_set": list(views_mod.DEFAULT_SET),
                   "weighting": False}  # prompt weighting operators; off reads the prompt as plain text
SHELL_PREVIEW = "shells_preview.glb"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def trimesh_export_obj(mesh) -> str:
    from trimesh.exchange.obj import export_obj
    return export_obj(mesh, include_texture=False, digits=6)


def _new_seed() -> int:
    return random.randrange(1, 2**31 - 1)


def _clean_options(options: dict = None) -> dict:
    out = dict(OPTION_DEFAULTS)
    for key, value in (options or {}).items():
        if key == "view_set":
            chosen = [v for v in views_mod.DEFAULT_SET if v in (value or [])]
            out[key] = chosen or list(views_mod.DEFAULT_SET)
        elif key in OPTION_DEFAULTS:
            out[key] = bool(value)
    return out


def _options_of(recipe: dict) -> dict:
    return _clean_options(recipe.get("options"))  # recipes from before the review steps have none


def _without_light_match(entry: dict) -> dict:
    """A view entry without the light-match fields ("Match front light" in the views review)."""
    return {k: v for k, v in entry.items() if k not in ("light_matched", "unmatched")}


# Create and batch switches remembered between starts, under "choices" in library\settings.json. Extra views, Solid
# windows and Auto-pick are left out on purpose: they add a lot of time or skip the review stops, so they start off
# every time (the user's choice, 2026-11-10).
REMEMBERED_SWITCHES = ("review_cutout", "review_shells", "strands", "review_views", "relight", "two_views", "weighting")
CHOICE_GROUPS = ("create", "batch")


class Service:
    def __init__(self, library_root, worker, start: bool = True, poll_interval: float = 0.2, trash=None, cutter=None):
        self.lib = Library(library_root, trash=trash)
        self._cutter = cutter  # background remover for the cutout review; None = the real one
        self.jobs = JobQueue(self.lib.root / "queue.json")
        self.styles = styles_mod.load()
        self.worker = worker
        self.lock = threading.RLock()
        self._choices_lock = threading.Lock()
        self.poll_interval = poll_interval
        self._halt = threading.Event()
        self._thread = None
        if start:
            self.start()

    # ---- lifecycle ----------------------------------------------------------------------------
    def start(self):
        self._thread = threading.Thread(target=self._loop, daemon=True, name="caster-dispatcher")
        self._thread.start()
        self._recover_cutouts()

    def shutdown(self):
        self._halt.set()
        if self._thread:
            self._thread.join(timeout=5)
        self.worker.stop()

    def _loop(self):
        while not self._halt.is_set():
            events = self.worker.poll(self.poll_interval)
            with self.lock:
                for e in events:
                    self._handle(e)
                self._dispatch()

    def _dispatch(self):
        if self.worker.state == "busy":
            return
        job = self.jobs.next_runnable()
        if job is None:
            return
        self.jobs.update(job["id"], state="running", started=_now(), progress=None, gpu_reason=None,
                         attempts=job["attempts"] + 1)
        self._set_run_state(job["run_id"], "drawing" if job["kind"] == "concepts" else "casting")
        self.worker.submit(self.jobs.get(job["id"]))

    # ---- worker events ------------------------------------------------------------------------
    def _handle(self, e: dict):
        jid = e.get("job_id")
        t = e["type"]
        if jid is None:
            return
        try:
            job = self.jobs.get(jid)
        except KeyError:
            return
        if t == "progress":
            self.jobs.update(jid, persist=False,
                             progress={k: e.get(k) for k in ("stage", "fraction", "detail")})
        elif t == "gpu_busy":
            self.jobs.update(jid, state="gpu_busy", gpu_reason=e["reason"], progress=None)
            self._set_run_state(job["run_id"], "waiting_gpu")
        elif t == "requeue":
            self.jobs.update(jid, state="queued", progress=None)
        elif t == "cancelled":
            self.jobs.update(jid, state="cancelled", finished=_now(), progress=None)
            self._after_stop(job)
        elif t == "failed":
            self.jobs.update(jid, state="failed", finished=_now(), progress=None, error=e.get("error"))
            self._safe_run_update(job["run_id"], state="failed", error=e.get("error"))
        elif t == "done":
            self.jobs.update(jid, state="done", finished=_now(), progress=None)
            if job["kind"] == "concepts":
                self._concepts_done(job, e["result"])
            elif job["kind"] == "views":
                self._views_done(job, e["result"])
            else:
                self._cast_done(job, e["result"])

    def _safe_run_update(self, run_id, **fields):
        try:
            return self.lib.update(run_id, **fields)
        except KeyError:  # run was deleted meanwhile
            return None

    def _set_run_state(self, run_id, state):
        self._safe_run_update(run_id, state=state)

    def _after_stop(self, job):
        try:
            r = self.lib.read(job["run_id"])
        except KeyError:
            return
        self._set_run_state(r["id"], self._after_cast_stop(job, r))

    def _after_cast_stop(self, job, r):
        """A cancelled texture step keeps its finished shape, and can be continued from the shell review.
        A cancelled views job, or a shape built from views, goes back to the views panel."""
        if job["params"].get("step") == "texture" and (r.get("files") or {}).get("shape_clean"):
            return "waiting_shells"
        if job["kind"] == "views" or job["kind"] == "cast_mv":
            return "waiting_views"
        return "waiting_pick" if r["concepts"]["takes"] else "cancelled"

    def _concepts_done(self, job, result):
        try:
            r = self.lib.read(job["run_id"])
        except KeyError:
            return
        start = len(r["concepts"]["takes"])
        new = [{**t, "take": start + i + 1} for i, t in enumerate(result["takes"])]
        concepts = {**r["concepts"], "takes": r["concepts"]["takes"] + new, "model": result.get("model"),
                    "size": result.get("size"), "full_prompt": job["params"]["full_prompt"]}
        concepts.setdefault("rounds", []).append({"times_s": result.get("times_s"),
                                                  "peak_gpu_mib": result.get("peak_gpu_mib")})
        r = self.lib.update(r["id"], concepts=concepts, state="waiting_pick", error=None)
        if job["params"].get("auto_pick"):
            good = next((t for t in new if t["framing"]["ok"]), None)
            if good:
                self._pick(r, good["take"], batch_id=job["batch_id"])
            else:
                self.lib.update(r["id"], note="Auto-pick: no take passed the crop check. Pick one yourself "
                                              "or redraw.")

    def _cast_done(self, job, result):
        step = job["params"].get("step")
        if step == "shape":
            return self._shape_done(job, result)
        try:
            r = self.lib.read(job["run_id"])
        except KeyError:
            return
        if step == "texture":
            before = r.get("cast") or {}
            old, new = before.get("times_s") or {}, result.get("times_s") or {}
            times = {**old, **new, "load": old.get("load", 0) + new.get("load", 0),
                     "job_total": round(old.get("job_total", 0) + new.get("job_total", 0), 1)}
            peaks = [p for p in (before.get("peak_gpu_mib"), result.get("peak_gpu_mib")) if p is not None]
            cast = {**before, **result, "times_s": times}
            if peaks:
                cast["peak_gpu_mib"] = max(peaks)
        else:  # a job from before casts were split in two
            cast = {"seed": job["params"]["seed"], "image": job["params"]["image"], **result}
        files = {**(r.get("files") or {}), **result["files"]}
        r = self.lib.update(r["id"], cast=cast, files=files, state="done", error=None)
        thumb = self.lib.make_thumb(r["id"], files["nobg"])
        self.lib.update(r["id"], files={**r["files"], "thumb": thumb})

    def _shape_done(self, job, result):
        try:
            r = self.lib.read(job["run_id"])
        except KeyError:
            return
        cast = {"seed": job["params"]["seed"], "image": r["input"], **result, "cutout": r.get("cutout") or result.get("cutout")}
        r = self.lib.update(r["id"], cast=cast, files={**(r.get("files") or {}), **result["files"]}, error=None)
        if _options_of(r)["review_shells"]:
            self.lib.update(r["id"], state="waiting_shells")
        else:
            self._texture_job(r, job["params"]["seed"], job.get("batch_id"))

    def _texture_job(self, recipe, seed, batch_id):
        """Queued to run next: the 3D models are still loaded, and the shape is half of this same cast."""
        self.lib.update(recipe["id"], state="queued")
        params = {"run_dir": str(self.lib.dir(recipe["id"])), "step": "texture", "seed": seed, "image": "input_nobg.png", **CAST_DEFAULTS}
        kind = "cast"
        filled = self._filled_views(recipe)
        if _options_of(recipe)["extra_views"] and filled:
            kind = "cast_mv"
            params.update(front=recipe["views"]["front"]["nobg"], colour_views=filled)
        job = self.jobs.add(kind, recipe["id"], params, batch_id=batch_id, label=recipe["prompt"] or "uploaded image")
        self.jobs.move(job["id"], 0)
        return job

    # ---- extra views --------------------------------------------------------------------------
    @staticmethod
    def _filled_views(recipe) -> dict:
        """{view name: its cutout file} for every extra view this cast has."""
        return {name: v["nobg"] for name, v in (recipe.get("views") or {}).items() if name != "front"}

    def _after_cutout(self, r):
        """The cutout exists: go on to the views, or straight to the shape."""
        if _options_of(r)["extra_views"]:
            return self._start_views(r)
        pending = r.get("pending_cast") or {}
        return self._shape_job(r, "input_nobg.png", pending.get("seed") or _new_seed(), pending.get("batch_id"), cutout_ready=True)

    def _start_views(self, r):
        opts = _options_of(r)
        if not opts["relight_front"]:
            r = self._use_original_front(r)
        return self._views_job(r, [] if opts["review_views"] else opts["view_set"])

    def _use_original_front(self, r):
        """With relighting off, the cutout on white is the front that the views are made from."""
        run_dir = self.lib.dir(r["id"])
        (run_dir / "views").mkdir(exist_ok=True)
        cut = Image.open(run_dir / "input_nobg.png").convert("RGBA")
        white = Image.new("RGBA", cut.size, (255, 255, 255, 255))
        white.alpha_composite(cut)
        white.convert("RGB").save(run_dir / "views" / "front.png")
        cut.save(run_dir / "views" / "front_nobg.png")
        front = {"source": "original", "file": "views/front.png", "nobg": "views/front_nobg.png"}
        return self.lib.update(r["id"], views={**(r.get("views") or {}), "front": front})

    def _views_job(self, r, names):
        """Queue a job for the views in `names`, plus relighting if that hasn't happened. With nothing to do, waits for the user."""
        tasks = []
        if "front" not in (r.get("views") or {}):
            tasks.append({"kind": "relight", "image": "input_nobg.png", "out": "views/front.png", "nobg": "views/front_nobg.png", "seed": _new_seed()})
        solid = _options_of(r)["solid_windows"]
        for name in names:
            tasks.append({"kind": "view", "view": name, "image": "views/front.png", "out": f"views/{name}.png", "nobg": f"views/{name}_nobg.png",
                          "seed": _new_seed()})
            if solid and name in views_mod.SIDE_VIEWS:
                tasks.append(self._solid_task(name))
        if not tasks:
            return self.lib.update(r["id"], state="waiting_views")
        self.lib.update(r["id"], state="queued")
        return self.jobs.add("views", r["id"], {"run_dir": str(self.lib.dir(r["id"])), "tasks": tasks},
                             batch_id=(r.get("pending_cast") or {}).get("batch_id"), label=r["prompt"] or "uploaded image")

    @staticmethod
    def _solid_task(name):
        return {"kind": "solid", "view": name, "image": f"views/{name}.png", "out": f"views/{name}.png", "nobg": f"views/{name}_nobg.png", "seed": _new_seed()}

    def _views_done(self, job, result):
        try:
            r = self.lib.read(job["run_id"])
        except KeyError:
            return
        have = dict(r.get("views") or {})
        for name, entry in result["views"].items():  # merged, so a solid-windows edit keeps what's known about the view it edited
            have[name] = {**_without_light_match(have.get(name, {})), **entry}  # a new image is not light-matched
        r = self.lib.update(r["id"], views=have, error=None)
        if _options_of(r)["review_views"]:
            self.lib.update(r["id"], state="waiting_views")
        else:
            self._views_to_shape(r)

    def _views_to_shape(self, r):
        pending = r.get("pending_cast") or {}
        return self._shape_job(r, r["views"]["front"]["nobg"], pending.get("seed") or _new_seed(), pending.get("batch_id"),
                               cutout_ready=True, views=self._filled_views(r))

    def _require_views_state(self, r):
        if r["state"] != "waiting_views":
            raise ValueError("this cast is not waiting for a views review")

    def views_info(self, run_id: str) -> dict:
        r = self.lib.read(run_id)
        self._require_views_state(r)
        have = r.get("views") or {}
        return {"front": have.get("front"), "view_set": _options_of(r)["view_set"],
                "slots": [{"view": name, "label": meta["label"], **(have.get(name) or {})} for name, meta in views_mod.VIEWS.items()]}

    def make_views(self, run_id: str, names: list = None) -> dict:
        """Make the named views (replacing them if they exist), or by default every empty slot in this cast's set."""
        with self.lock:
            r = self.lib.read(run_id)
            self._require_views_state(r)
            self._busy_check(run_id)
            have = r.get("views") or {}
            if names is None:
                names = [n for n in _options_of(r)["view_set"] if n not in have]
            unknown = [n for n in names if n not in views_mod.VIEWS]
            if unknown:
                raise ValueError(f"unknown view: {unknown[0]}")
            if not names and "front" in have:
                raise ValueError("every view is already filled")
            self._views_job(r, names)
            return self.lib.read(run_id)

    def solid_view(self, run_id: str, view: str) -> dict:
        """Make the glass in this one view solid, so the shape model doesn't carve openings through it."""
        with self.lock:
            r = self.lib.read(run_id)
            self._require_views_state(r)
            self._busy_check(run_id)
            if view not in views_mod.VIEWS or view not in (r.get("views") or {}):
                raise ValueError(f"no such view to edit: {view}")
            self.lib.update(run_id, state="queued")
            self.jobs.add("views", run_id, {"run_dir": str(self.lib.dir(run_id)), "tasks": [self._solid_task(view)]},
                          batch_id=(r.get("pending_cast") or {}).get("batch_id"), label=r["prompt"] or "uploaded image")
            return self.lib.read(run_id)

    def match_view_light(self, run_id: str, view: str, on: bool = True) -> dict:
        """Match this view's brightness and colour to the front (on), or put the view's own image back (off).

        The matched image goes in new files, views/<view>_lit.png and _lit_nobg.png; the view's own files are never
        changed, and its entry keeps them under "unmatched"."""
        from . import lightmatch
        with self.lock:
            r = self.lib.read(run_id)
            self._require_views_state(r)
            self._busy_check(run_id)
            have = dict(r.get("views") or {})
            if view not in views_mod.VIEWS or view not in have:
                raise ValueError(f"no such view to match: {view}")
            entry = have[view]
            if not on:
                have[view] = {**_without_light_match(entry), **entry.get("unmatched", {})}
                return self.lib.update(run_id, views=have)
            if entry.get("light_matched"):
                return r
            if "front" not in have:
                raise ValueError("there is no front image to match to yet")
        # outside the lock, like upload_view: under a second, but other calls needn't wait for it
        run_dir = self.lib.dir(run_id)
        matched = lightmatch.match_to_front(Image.open(run_dir / entry["nobg"]), Image.open(run_dir / have["front"]["nobg"]))
        file, nobg = f"views/{view}_lit.png", f"views/{view}_lit_nobg.png"
        matched.save(run_dir / nobg)
        lightmatch.on_white(matched).save(run_dir / file)
        with self.lock:
            r = self.lib.read(run_id)
            self._require_views_state(r)
            have = dict(r.get("views") or {})
            if have.get(view) != entry or "front" not in have:
                raise ValueError(f"the {view} view changed while it was being matched; try again")
            have[view] = {**entry, "file": file, "nobg": nobg, "light_matched": True,
                          "unmatched": {"file": entry["file"], "nobg": entry["nobg"]}}
            return self.lib.update(run_id, views=have)

    def upload_view(self, run_id: str, view: str, data: bytes) -> dict:
        """The user's own image for one view."""
        if view not in views_mod.VIEWS:
            raise ValueError(f"unknown view: {view}")
        r = self.lib.read(run_id)
        self._require_views_state(r)
        try:
            image = Image.open(io.BytesIO(data))
            image.load()
        except Exception as e:
            raise ValueError(f"not a readable image: {e}") from e
        if cutout_mod.needs_background_removal(image):
            cleaned, _ = cutout_mod.clean(self._cut(image), source=image, remove_strands=_options_of(r)["remove_strands"])
        else:
            cleaned = image.convert("RGBA")
        run_dir = self.lib.dir(run_id)
        (run_dir / "views").mkdir(exist_ok=True)
        white = Image.new("RGBA", cleaned.size, (255, 255, 255, 255))
        white.alpha_composite(cleaned)
        white.convert("RGB").save(run_dir / "views" / f"{view}.png")
        cleaned.save(run_dir / "views" / f"{view}_nobg.png")
        with self.lock:
            r = self.lib.read(run_id)
            self._require_views_state(r)
            entry = {"source": "upload", "file": f"views/{view}.png", "nobg": f"views/{view}_nobg.png"}
            return self.lib.update(run_id, views={**(r.get("views") or {}), view: entry})

    def clear_view(self, run_id: str, view: str) -> dict:
        with self.lock:
            r = self.lib.read(run_id)
            self._require_views_state(r)
            have = dict(r.get("views") or {})
            if view not in views_mod.VIEWS or view not in have:
                raise ValueError(f"no such view to clear: {view}")
            del have[view]
            return self.lib.update(run_id, views=have)

    def continue_from_views(self, run_id: str) -> dict:
        with self.lock:
            r = self.lib.read(run_id)
            self._require_views_state(r)
            self._busy_check(run_id)
            if "front" not in (r.get("views") or {}):
                raise ValueError("the front image hasn't been relit yet: make the views first")
            if not self._filled_views(r):
                raise ValueError("at least one extra view is needed")
            self._views_to_shape(r)
            return self.lib.read(run_id)

    def _cut(self, image):
        cutter = self._cutter
        if cutter is None:
            from .framing import cast_cutout as cutter
        return cutter(image)

    # ---- cutout preparation (CPU, in a background thread of this process) -----------------------
    def _spawn_cutout(self, run_id):
        threading.Thread(target=self._make_cutout, args=(run_id,), daemon=True, name="caster-cutout").start()

    def _make_cutout(self, run_id):
        try:
            r = self.lib.read(run_id)
            run_dir = self.lib.dir(run_id)
            image = Image.open(run_dir / r["input"])
            image.load()
            files = {}
            if cutout_mod.needs_background_removal(image):
                raw = self._cut(image)
                raw.save(run_dir / "input_nobg_raw.png")
                files["nobg_raw"] = "input_nobg_raw.png"
                cleaned, report = cutout_mod.clean(raw, source=image, remove_strands=_options_of(r)["remove_strands"])
                from .framing import CAST_REMOVER
                report["remover"] = CAST_REMOVER
            else:
                cleaned, report = image.convert("RGBA"), {"skipped": "the image already had transparency"}
            cleaned.save(run_dir / "input_nobg.png")
            files["nobg"] = "input_nobg.png"
            with self.lock:
                r = self.lib.read(run_id)
                r = self.lib.update(run_id, files={**r["files"], **files}, cutout=report, error=None)
                if _options_of(r)["review_cutout"]:
                    self.lib.update(run_id, state="waiting_cutout")
                else:  # extra views need the cutout first, even with no review
                    self._after_cutout(r)
        except KeyError:  # the run was deleted meanwhile
            pass
        except Exception as e:
            self._safe_run_update(run_id, state="failed", error=f"Making the cutout failed. {type(e).__name__}: {e}")

    def _recover_cutouts(self):
        """Closing the app during cutout preparation ends the thread: start it again."""
        for entry in self.lib.list():
            if entry["state"] == "preparing":
                self._spawn_cutout(entry["id"])

    # ---- public: reviews ----------------------------------------------------------------------
    def cutout_info(self, run_id: str) -> dict:
        r = self.lib.read(run_id)
        if r["state"] != "waiting_cutout":
            raise ValueError("this cast is not waiting for a cutout review")
        return {"image": r["files"]["nobg"], "source": r["input"], "report": r.get("cutout")}

    def submit_cutout(self, run_id: str, png: bytes = None) -> dict:
        """Continue to the shape step. `png` is the cutout as edited by hand; None keeps the automatic one."""
        with self.lock:
            r = self.lib.read(run_id)
            if r["state"] != "waiting_cutout":
                raise ValueError("this cast is not waiting for a cutout review")
            if png is not None:
                run_dir = self.lib.dir(run_id)
                source = Image.open(run_dir / r["input"]).convert("RGB")
                try:
                    edited = Image.open(io.BytesIO(png)).convert("RGBA")
                except Exception as e:
                    raise ValueError(f"not a readable image: {e}") from e
                if edited.size != source.size:
                    raise ValueError(f"the edited cutout is {edited.size}, expected {source.size}")
                if edited.getchannel("A").getextrema()[1] < cutout_mod.ALPHA_THRESHOLD:
                    raise ValueError("the cutout is empty: nothing would be left to cast")
                cleaned, report = cutout_mod.clean(edited, source=source, remove_strands=False, drop_islands=False)
                cleaned.save(run_dir / "input_nobg.png")
                r = self.lib.update(run_id, cutout={**report, "edited_by_hand": True})
            self._after_cutout(r)
            return self.lib.read(run_id)

    def shell_info(self, run_id: str) -> dict:
        r = self.lib.read(run_id)
        if r["state"] != "waiting_shells":
            raise ValueError("this cast is not waiting for a shell review")
        run_dir = self.lib.dir(run_id)
        report = json.loads((run_dir / r["files"]["shells"]).read_text(encoding="utf-8"))
        shown = meshcheck.PREVIEW_MAX_PIECES
        if not (run_dir / SHELL_PREVIEW).is_file():  # built on request (a few seconds), and deleted after the review
            meshcheck.write_shell_preview(meshcheck.load_mesh(run_dir / r["files"]["shape"]), run_dir / SHELL_PREVIEW, shown)
        return {"preview": SHELL_PREVIEW, "pieces": report["pieces"][:shown], "hidden": max(0, len(report["pieces"]) - shown),
                "rule": report["rule"], "min_face_frac": meshcheck.MIN_FACE_FRAC}

    def submit_shells(self, run_id: str, keep_ids: list = None) -> dict:
        """Continue to the texture step. `keep_ids` is the pieces to keep; None keeps the automatic choice."""
        with self.lock:
            r = self.lib.read(run_id)
            if r["state"] != "waiting_shells":
                raise ValueError("this cast is not waiting for a shell review")
            run_dir = self.lib.dir(run_id)
            if keep_ids is not None:
                if not keep_ids:
                    raise ValueError("keep at least one piece")
                old = json.loads((run_dir / r["files"]["shells"]).read_text(encoding="utf-8"))
                if sorted(keep_ids) != [p["id"] for p in old["pieces"] if p["kept"]]:
                    mesh, report = meshcheck.clean(meshcheck.load_mesh(run_dir / r["files"]["shape"]), keep_ids=keep_ids)
                    mesh.export(run_dir / r["files"]["shape_clean"])
                    (run_dir / r["files"]["shells"]).write_text(json.dumps(report, indent=1), encoding="utf-8")
                    r = self.lib.update(run_id, cast={**(r.get("cast") or {}), "shells": meshcheck.shell_summary(report)})
            (run_dir / SHELL_PREVIEW).unlink(missing_ok=True)
            self._texture_job(r, (r.get("cast") or {}).get("seed"), (r.get("pending_cast") or {}).get("batch_id"))
            return self.lib.read(run_id)

    # ---- public: create and act on runs -------------------------------------------------------
    def _concepts_job(self, recipe, seed_base, takes, auto_pick=False, batch_id=None):
        start = len(recipe["concepts"]["takes"])
        seeds = [seed_base + i for i in range(takes)]
        params = {"run_dir": str(self.lib.dir(recipe["id"])),
                  "full_prompt": styles_mod.full_prompt(recipe["prompt"], recipe["style"], self.styles),
                  "seeds": seeds, "files": [f"concepts/take_{start + i + 1}.png" for i in range(takes)],
                  "size": CONCEPT_SIZE, "auto_pick": auto_pick, "weighting": _options_of(recipe)["weighting"],
                  # runs from before 2026-11-12 have no concept_start: they keep plain noise, also on Redraw
                  "start": recipe.get("concept_start", "noise")}
        self._set_run_state(recipe["id"], "queued")
        return self.jobs.add("concepts", recipe["id"], params, batch_id=batch_id, label=recipe["prompt"])

    def _cast_job(self, recipe, image_rel, seed=None, batch_id=None):
        """Start a cast: stop for the cutout review if it is switched on, otherwise queue the shape step."""
        run_id = recipe["id"]
        seed = seed if seed is not None else _new_seed()
        self.lib.update(run_id, input=image_rel, state="queued")
        self.lib.make_thumb(run_id, image_rel)
        r = self.lib.update(run_id, files={**self.lib.read(run_id)["files"], "thumb": "thumb.png"},
                            pending_cast={"seed": seed, "batch_id": batch_id})
        opts = _options_of(r)
        if opts["review_cutout"] or opts["extra_views"]:
            self.lib.update(run_id, state="preparing")
            self._spawn_cutout(run_id)
            return None
        return self._shape_job(r, image_rel, seed, batch_id)

    def _shape_job(self, recipe, image_rel, seed, batch_id=None, cutout_ready=False, views=None):
        params = {"run_dir": str(self.lib.dir(recipe["id"])), "step": "shape", "image": image_rel, "seed": seed,
                  "remove_strands": _options_of(recipe)["remove_strands"], "cutout_ready": cutout_ready, **CAST_DEFAULTS}
        if views:
            params["views"] = views
        self.lib.update(recipe["id"], state="queued")
        return self.jobs.add("cast_mv" if views else "cast", recipe["id"], params, batch_id=batch_id, label=recipe["prompt"] or "uploaded image")

    def create_from_prompt(self, prompt: str, style: str = "freeform", seed: int = None, takes: int = TAKES,
                           auto_pick: bool = False, batch_id: str = None, options: dict = None) -> dict:
        prompt = (prompt or "").strip()
        if not prompt:
            raise ValueError("prompt is empty")
        styles_mod.full_prompt(prompt, style, self.styles)  # validates the style id
        with self.lock:
            # concept_start is a recipe field, not an option: pick and recast replace options from the UI
            r = self.lib.new_run(source="prompt", prompt=prompt, style=style, batch_id=batch_id,
                                 options=_clean_options(options),
                                 concept_start=styles_mod.concept_start(style, self.styles))
            self._concepts_job(r, seed if seed is not None else _new_seed(), takes, auto_pick, batch_id)
            return self.lib.read(r["id"])

    def create_from_image(self, data: bytes, name: str = "", seed: int = None, options: dict = None) -> dict:
        with self.lock:
            r = self.lib.new_run(source="image", prompt="", style="freeform", upload_name=name, options=_clean_options(options))
            try:
                rel = self.lib.save_upload(r["id"], data)
            except Exception as e:
                self.lib.delete(r["id"])
                raise ValueError(f"not a readable image: {e}") from e
            self._cast_job(r, rel, seed)
            return self.lib.read(r["id"])

    def redraw(self, run_id: str, takes: int = TAKES) -> dict:
        with self.lock:
            r = self.lib.read(run_id)
            if r["source"] != "prompt":
                raise ValueError("only prompt runs have concepts to redraw")
            self._busy_check(run_id)
            self._concepts_job(r, _new_seed(), takes)
            return self.lib.read(run_id)

    def pick(self, run_id: str, take: int, seed: int = None, options: dict = None) -> dict:
        with self.lock:
            r = self.lib.read(run_id)
            self._busy_check(run_id)
            if options is not None:
                r = self.lib.update(run_id, options=_clean_options(options))
            return self._pick(r, take, seed=seed)

    def _pick(self, r, take, seed=None, batch_id=None):
        t = next((t for t in r["concepts"]["takes"] if t["take"] == take), None)
        if t is None:
            raise ValueError(f"run has no take {take}")
        self.lib.update(r["id"], picked_take=take)
        return self._cast_job(r, t["file"], seed, batch_id=batch_id)

    def recast(self, run_id: str, seed: int = None, options: dict = None) -> dict:
        """New run from the same input image, with a new seed (or the given one). The old run stays."""
        with self.lock:
            old = self.lib.read(run_id)
            if not old.get("input"):
                raise ValueError("this run has no input image yet")
            r = self.lib.new_run(source="recast", prompt=old["prompt"], style=old["style"], parent=run_id,
                                 options=_clean_options(options))
            self.lib.copy_into(r["id"], self.lib.dir(run_id) / old["input"], "input.png")
            self._cast_job(r, "input.png", seed)
            return self.lib.read(r["id"])

    def _busy_check(self, run_id):
        if self.jobs.active_for_run(run_id):
            raise ValueError("this run already has a job queued or running")

    def delete_run(self, run_id: str) -> None:
        with self.lock:
            self.lib.dir(run_id)  # KeyError if missing
            if any(j["state"] == "running" for j in self.jobs.active_for_run(run_id)):
                raise ValueError("a job for this run is running; cancel it first")
            for j in self.jobs.active_for_run(run_id):
                self.jobs.update(j["id"], state="cancelled", finished=_now())
            self.lib.delete(run_id)

    def add_batch(self, prompts: list, style: str = "freeform", auto_pick: bool = False, options: dict = None) -> dict:
        prompts = [p.strip() for p in prompts if p and p.strip()]
        if not prompts:
            raise ValueError("no prompts")
        batch_id = uuid.uuid4().hex[:8]
        if auto_pick:  # an auto-pick batch runs unattended, so it never stops for a review
            options = {**(options or {}), "review_cutout": False, "review_shells": False, "review_views": False}
        with self.lock:
            runs = [self.create_from_prompt(p, style, auto_pick=auto_pick, batch_id=batch_id, options=options)["id"]
                    for p in prompts]
        return {"batch_id": batch_id, "runs": runs, "auto_pick": auto_pick}

    def prompt_tokens(self, prompt: str, style: str, weighting: bool = False) -> dict:
        """How many tokens the whole concept prompt uses (the user's words plus the style and framing text), how
        it is chunked, and where. Ranges are in the prompt as typed, leading spaces included."""
        from . import tokens
        prompt = prompt or ""
        return tokens.count(styles_mod.full_prompt(prompt, style, self.styles), weighting,
                            styles_mod.parts(prompt, style, self.styles))

    def batch_tokens(self, text: str, style: str, weighting: bool = False) -> dict:
        """The counter for each prompt in the batch box. Line numbers count every line in the box, blank ones
        too, so "Line 3" is the third line the user sees; blank lines get no row. Splits like app.js does."""
        styles_mod.full_prompt("", style, self.styles)  # validates the style id, even for an empty box
        lines = (text or "").replace("\r\n", "\n").split("\n")
        return {"lines": [{"line": n, **self.prompt_tokens(line, style, weighting)}
                          for n, line in enumerate(lines, start=1) if line.strip()]}

    # ---- public: printing ---------------------------------------------------------------------
    def _finished_model(self, run_id: str):
        """These run on the CPU in the calling thread and don't hold the service lock (a Save dialog can stay open)."""
        r = self.lib.read(run_id)
        if r["state"] != "done" or not (r.get("files") or {}).get("model"):
            raise ValueError("this cast has no finished model yet")
        return r, meshcheck.load_mesh(self.lib.dir(run_id) / r["files"]["model"])

    def settings(self) -> dict:
        return {"export_height_mm": export_mod.DEFAULT_HEIGHT_MM, **self.lib.settings()}

    def library_busy(self) -> str:
        """Why the library can't be switched now, or "" when it can."""
        if any(j["state"] in ACTIVE_JOB_STATES for j in self.jobs.snapshot()["jobs"]):
            return "jobs are queued or running. Let them finish, or cancel them in the Queue, then try again"
        if any(e["state"] == "preparing" for e in self.lib.list()):
            return "a cutout is still being prepared. Try again in a few seconds"
        return ""

    def switch_library(self, root) -> str:
        """Use another library folder from now on (Settings). Refused while anything is queued, running or being
        prepared, so no job or cutout thread can write into the old folder after the switch. The folder is created
        if it doesn't exist. Nothing is moved or copied."""
        root = Path(root)
        with self.lock:
            why = self.library_busy()
            if why:
                raise ValueError(f"The library can't change now: {why}.")
            lib = Library(root, trash=self.lib._trash)
            self.lib = lib
            self.jobs = JobQueue(lib.root / "queue.json")
        self._recover_cutouts()
        return str(self.lib.root)

    def remember_choices(self, group: str, choices: dict) -> dict:
        """Save some of the Create or batch switches (see REMEMBERED_SWITCHES) and the chosen style. Anything else
        is refused, so Extra views, Solid windows and Auto-pick can't be remembered by mistake."""
        if group not in CHOICE_GROUPS:
            raise ValueError(f"unknown group of choices: {group}")
        style_ids = {s["id"] for s in self.styles["styles"]}
        clean = {}
        for key, value in (choices or {}).items():
            if key == "style":
                if value not in style_ids:
                    raise ValueError(f"unknown style: {value}")
            elif key in REMEMBERED_SWITCHES:
                if not isinstance(value, bool):
                    raise ValueError(f"{key} must be true or false")
            else:
                raise ValueError(f"{key} is not remembered between starts")
            clean[key] = value
        with self._choices_lock:  # two quick changes (Create and batch) must not overwrite each other
            saved = self.lib.settings().get("choices") or {}
            saved[group] = {**(saved.get(group) or {}), **clean}
            self.lib.update_settings(choices=saved)
        return saved

    def print_check(self, run_id: str, height_mm: float) -> dict:
        height_mm = export_mod.check_height(height_mm)
        _, mesh = self._finished_model(run_id)
        return meshcheck.print_check(mesh, height_mm)

    # ---- public: the Blender round trip -------------------------------------------------------
    def _shape_file(self, r) -> str:
        files = r.get("files") or {}
        name = files.get("shape_clean") or files.get("shape")
        if not name:
            raise ValueError("this cast has no shape yet")
        return name

    def shape_export(self, run_id: str, fmt: str, choose_target=None) -> dict:
        """The cleaned shape, for editing in another program. Untextured, at the model's own scale, Y-up."""
        if fmt not in ("glb", "shape_obj"):
            raise ValueError(f"unknown shape format: {fmt}")
        r = self.lib.read(run_id)
        run_dir = self.lib.dir(run_id)
        source = run_dir / self._shape_file(r)
        slug = slugify(r.get("prompt") or Path(r.get("upload_name") or "cast").stem)
        suffix = ".glb" if fmt == "glb" else ".obj"
        name = f"{slug}_shape{suffix}"
        path = run_dir / "exports" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if fmt == "glb":
            shutil.copyfile(source, path)
        else:
            mesh = meshcheck.load_mesh(source)
            path.write_text(trimesh_export_obj(mesh), encoding="utf-8")
        saved_to, cancelled = None, False
        if choose_target is not None:
            target = choose_target(name, fmt, self.lib.settings().get("export_dir", ""))
            if target:
                target = Path(target)
                if target.suffix.lower() != suffix:
                    target = target.with_name(target.name + suffix)
                shutil.copyfile(path, target)
                saved_to = str(target)
                self.lib.update_settings(export_dir=str(target.parent))
            else:
                cancelled = True
        return {"path": str(path), "name": name, "saved_to": saved_to, "cancelled": cancelled}

    def import_shape(self, run_id: str, data: bytes, filename: str) -> dict:
        """A shape edited elsewhere becomes a new Library entry, linked to the original, that goes straight to texturing."""
        original = self.lib.read(run_id)
        source_dir = self.lib.dir(run_id)
        nobg = (original.get("files") or {}).get("nobg")
        if not nobg or not (source_dir / nobg).is_file() or not original.get("input"):
            raise ValueError("this cast has no cutout to paint from")
        mesh = meshcheck.parse_mesh(data, Path(filename).suffix)
        # Pieces in an edited shape are there on purpose, so none are removed; they are only counted.
        report_mesh, report = meshcheck.clean(mesh, keep_ids=list(range(len(meshcheck.shells(mesh)))))
        with self.lock:
            r = self.lib.new_run(source="edited", prompt=original["prompt"], style=original["style"], parent=run_id,
                                 upload_name=original.get("upload_name"), imported_from=filename, options=original.get("options"))
            new_dir = self.lib.dir(r["id"])
            input_name = self.lib.copy_into(r["id"], source_dir / original["input"], "input.png")
            self.lib.copy_into(r["id"], source_dir / nobg, "input_nobg.png")
            views = original.get("views")
            if views:
                shutil.copytree(source_dir / "views", new_dir / "views")
            mesh.export(new_dir / "shape.glb")
            report_mesh.export(new_dir / "shape_clean.glb")
            (new_dir / "shells.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
            seed = (original.get("cast") or {}).get("seed") or _new_seed()
            self.lib.make_thumb(r["id"], "input_nobg.png")
            r = self.lib.update(r["id"], input=input_name, views=views, state="queued",
                                files={"shape": "shape.glb", "shape_clean": "shape_clean.glb", "nobg": "input_nobg.png", "shells": "shells.json", "thumb": "thumb.png"},
                                cast={"seed": seed, "image": input_name, "shells": meshcheck.shell_summary(report), "faces_shape": report["faces_before"]})
            self._texture_job(r, seed, None)
            return self.lib.read(r["id"])

    def export(self, run_id: str, fmt: str, height_mm: float, choose_target=None) -> dict:
        """Writes the file to the run's exports folder. `choose_target(name, fmt, start_dir)` is the Save As dialog:
        it returns a path, or None if cancelled. Without one (browser or test mode) the exports folder is all."""
        height_mm = export_mod.check_height(height_mm)
        if fmt not in export_mod.FORMATS:
            raise ValueError(f"unknown export format: {fmt}")
        r, mesh = self._finished_model(run_id)
        slug = slugify(r.get("prompt") or Path(r.get("upload_name") or "cast").stem)
        name = f"{slug}_{height_mm:g}mm{'_obj' if fmt == 'obj' else ''}{export_mod.FORMATS[fmt]}"
        path = export_mod.write(fmt, mesh, height_mm, self.lib.dir(run_id) / "exports" / name)
        self.lib.update_settings(export_height_mm=height_mm)

        saved_to, cancelled = None, False
        if choose_target is not None:
            target = choose_target(name, fmt, self.lib.settings().get("export_dir", ""))
            if target:
                target = Path(target)
                if target.suffix.lower() != path.suffix:
                    target = target.with_name(target.name + path.suffix)
                shutil.copyfile(path, target)
                saved_to = str(target)
                self.lib.update_settings(export_dir=str(target.parent))
            else:
                cancelled = True
        entry = {"file": f"exports/{name}", "format": fmt, "height_mm": height_mm, "created": _now(), "saved_to": saved_to}
        with self.lib._lock:
            recipe = self.lib.read(run_id)
            exports = [e for e in recipe.get("exports") or [] if e["file"] != entry["file"]] + [entry]
            self.lib.update(run_id, exports=exports)
        return {"path": str(path), "name": name, "saved_to": saved_to, "cancelled": cancelled, "height_mm": height_mm}

    # ---- public: queue ------------------------------------------------------------------------
    def set_paused(self, paused: bool):
        with self.lock:
            self.jobs.set_paused(paused)

    def cancel_job(self, job_id: str):
        with self.lock:
            job = self.jobs.get(job_id)
            if job["state"] in ("queued", "gpu_busy"):
                self.jobs.update(job_id, state="cancelled", finished=_now())
                self._after_stop(job)
            elif job["state"] == "running":
                self.jobs.update(job_id, persist=False,
                                 progress={**(job.get("progress") or {}), "detail": "cancelling after this stage"})
                self.worker.cancel_current()
            else:
                raise ValueError(f"job is already {job['state']}")

    def retry_job(self, job_id: str):
        with self.lock:
            job = self.jobs.retry(job_id)
            self._set_run_state(job["run_id"], "queued")
            return job

    def move_job(self, job_id: str, index: int):
        with self.lock:
            self.jobs.move(job_id, index)

    def gpu_continue(self, job_id: str):
        """User chose Continue although something else is using the GPU."""
        with self.lock:
            job = self.jobs.get(job_id)
            if job["state"] != "gpu_busy":
                raise ValueError("job is not waiting on the GPU")
            self.jobs.update(job_id, state="queued", gpu_override=True, gpu_reason=None)
            self._set_run_state(job["run_id"], "queued")

    # ---- public: read ------------------------------------------------------------------------
    def status(self) -> dict:
        with self.lock:
            snap = self.jobs.snapshot()
            running = next((j for j in snap["jobs"] if j["state"] in ("running", "gpu_busy")), None)
            return {"paused": snap["paused"], "worker": self.worker.info(), "current": running,
                    "queued": sum(j["state"] == "queued" for j in snap["jobs"])}

    def queue(self) -> dict:
        return self.jobs.snapshot()

    def run(self, run_id: str) -> dict:
        r = self.lib.read(run_id)
        r["jobs"] = [j for j in self.jobs.snapshot()["jobs"] if j["run_id"] == run_id]
        return r
