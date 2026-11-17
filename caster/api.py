"""HTTP API (JSON) served on 127.0.0.1 only. The GUI (milestone 3) talks to this."""
import json
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import gpu, settings_page


class PromptIn(BaseModel):
    prompt: str
    style: str = "freeform"
    seed: int | None = None
    options: dict | None = None


class PickIn(BaseModel):
    take: int
    seed: int | None = None
    options: dict | None = None


class RecastIn(BaseModel):
    seed: int | None = None
    options: dict | None = None


class BatchIn(BaseModel):
    prompts: list[str] = Field(min_length=1)
    style: str = "freeform"
    auto_pick: bool = False
    options: dict | None = None


class ShellsIn(BaseModel):
    keep: list[int] | None = None


class TokensIn(BaseModel):
    prompt: str = ""
    style: str = "freeform"
    weighting: bool = False


class BatchTokensIn(BaseModel):
    text: str = ""  # the whole batch box, one prompt per line
    style: str = "freeform"
    weighting: bool = False


class ShapeExportIn(BaseModel):
    format: str = "glb"


class MakeViewsIn(BaseModel):
    views: list[str] | None = None


class LightIn(BaseModel):
    on: bool = True


class MoveIn(BaseModel):
    index: int


class ChoicesIn(BaseModel):
    group: str
    choices: dict


class MachineIn(BaseModel):
    changes: dict


class MachineKeyIn(BaseModel):
    key: str


class OpenIn(BaseModel):
    what: str


class RetryIn(BaseModel):
    safe: bool = False


class SetupDownloadIn(BaseModel):
    optional: list[str] = []


class LicenceIn(BaseModel):
    id: str


class ExportIn(BaseModel):
    format: str
    height_mm: float


# Stage durations measured on this laptop (RTX 2060 6 GB, 2026-11-07), used by the UI for "about N left".
ESTIMATES_S = {
    "concepts": {"load": 30, "per_take": 9, "framing": 6},
    "cast": {"load": 50, "remove_background": 1, "shape": 39, "shell_clean": 5, "face_reduce": 16, "texture": 140},
    # measured 2026-11-09 (gnome, chapel, cat)
    "views": {"load": 30, "relight": 335, "per_view": 340, "per_solid": 325},
    "cast_mv": {"load": 50, "shape": 185, "shell_clean": 2, "face_reduce": 12, "texture": 148},
}


def create_app(service, ui_dir: Path = None, fake: bool = False, setup=None) -> FastAPI:
    """`setup` is the first-run screen's backend (setup_page.Setup). Left out, the screen is off."""
    app = FastAPI(title="Caster.Ink", docs_url="/api/docs", redoc_url=None)
    if setup is None:
        from .setup_page import Setup
        setup = Setup("off")
    app.state.setup = setup

    @app.get("/api/info")
    def info():
        from . import __version__
        return {"version": __version__, "fake": fake, "library": str(service.lib.root), "estimates_s": ESTIMATES_S,
                "dialogs": getattr(app.state, "pick_dialog", None) is not None}

    @app.post("/api/runs/{run_id}/open-folder")
    def open_folder(run_id: str):
        from . import desktop
        path = call(service.lib.dir, run_id)
        call(desktop.open_path, path)  # opens Windows Explorer (on Linux: the file manager, through xdg-open)
        return {"opened": str(path)}

    def call(fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except KeyError as e:
            raise HTTPException(404, f"not found: {e}")
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/status")
    def status():
        return service.status()

    @app.post("/api/shutdown")
    def shutdown():
        """Clean stop for headless mode: the server exits, then __main__ stops the GPU worker."""
        server = getattr(app.state, "server", None)
        if server is None:
            raise HTTPException(400, "not running under the Caster.Ink launcher")
        server.should_exit = True
        return {"stopping": True}

    @app.get("/api/gpu")
    def gpu_info():
        return gpu.snapshot()

    @app.get("/api/styles")
    def styles():
        return service.styles

    # ---- runs --------------------------------------------------------------------------------
    @app.get("/api/runs")
    def runs(q: str = None):
        return service.lib.list(q)

    @app.get("/api/runs/{run_id}")
    def run(run_id: str):
        return call(service.run, run_id)

    @app.post("/api/runs/prompt")
    def from_prompt(body: PromptIn):
        return call(service.create_from_prompt, body.prompt, body.style, body.seed, options=body.options)

    @app.post("/api/runs/image")
    async def from_image(file: UploadFile = File(...), options: str = Form("{}")):
        data = await file.read()
        return call(service.create_from_image, data, file.filename or "", options=json.loads(options))

    @app.get("/api/runs/{run_id}/cutout")
    def cutout_info(run_id: str):
        return call(service.cutout_info, run_id)

    @app.post("/api/runs/{run_id}/cutout")
    async def submit_cutout(run_id: str, file: UploadFile | None = File(None)):
        data = await file.read() if file is not None else None
        return call(service.submit_cutout, run_id, data)

    @app.get("/api/runs/{run_id}/shells")
    def shell_info(run_id: str):
        return call(service.shell_info, run_id)

    @app.post("/api/runs/{run_id}/shells")
    def submit_shells(run_id: str, body: ShellsIn):
        return call(service.submit_shells, run_id, body.keep)

    @app.post("/api/runs/{run_id}/redraw")
    def redraw(run_id: str):
        return call(service.redraw, run_id)

    @app.post("/api/runs/{run_id}/pick")
    def pick(run_id: str, body: PickIn):
        return call(service.pick, run_id, body.take, body.seed, body.options)

    @app.post("/api/runs/{run_id}/recast")
    def recast(run_id: str, body: RecastIn):
        return call(service.recast, run_id, body.seed, body.options)

    @app.get("/api/runs/{run_id}/views")
    def views_info(run_id: str):
        return call(service.views_info, run_id)

    @app.post("/api/runs/{run_id}/views/make")
    def make_views(run_id: str, body: MakeViewsIn):
        return call(service.make_views, run_id, body.views)

    @app.post("/api/runs/{run_id}/views/continue")
    def continue_from_views(run_id: str):
        return call(service.continue_from_views, run_id)

    @app.post("/api/runs/{run_id}/views/{view}/solid")
    def solid_view(run_id: str, view: str):
        return call(service.solid_view, run_id, view)

    @app.post("/api/runs/{run_id}/views/{view}/light")
    def match_view_light(run_id: str, view: str, body: LightIn):
        return call(service.match_view_light, run_id, view, body.on)

    @app.post("/api/runs/{run_id}/views/{view}")
    async def upload_view(run_id: str, view: str, file: UploadFile = File(...)):
        data = await file.read()
        return await run_in_threadpool(call, service.upload_view, run_id, view, data)

    @app.delete("/api/runs/{run_id}/views/{view}")
    def clear_view(run_id: str, view: str):
        return call(service.clear_view, run_id, view)

    @app.post("/api/runs/{run_id}/views-error/dismiss")
    def dismiss_views_error(run_id: str):
        return call(service.dismiss_views_error, run_id)

    # ---- a failed cast: Retry, Retry in safe mode, the failure report -------------------------
    @app.post("/api/runs/{run_id}/retry")
    def retry_run(run_id: str, body: RetryIn):
        return call(service.retry_run, run_id, body.safe)

    @app.post("/api/runs/{run_id}/report/reveal")
    def reveal_report(run_id: str):
        return {"revealed": call(service.reveal_report, run_id)}

    @app.post("/api/open-invite")
    def open_invite():
        """The Discord invite in the failure message: opened in the default browser, never in Caster's window. Takes
        no address, so nothing else can be opened through it."""
        return {"opened": service.open_invite()}

    @app.post("/api/runs/{run_id}/shape-export")
    def shape_export(run_id: str, body: ShapeExportIn):
        return call(service.shape_export, run_id, body.format, getattr(app.state, "save_dialog", None))

    @app.post("/api/runs/{run_id}/shape-import")
    async def shape_import(run_id: str, file: UploadFile = File(...)):
        data = await file.read()
        return await run_in_threadpool(call, service.import_shape, run_id, data, file.filename or "")

    @app.post("/api/tokens")
    def prompt_tokens(body: TokensIn):
        return call(service.prompt_tokens, body.prompt, body.style, body.weighting)

    @app.post("/api/tokens/batch")
    def batch_tokens(body: BatchTokensIn):
        return call(service.batch_tokens, body.text, body.style, body.weighting)

    @app.get("/api/settings")
    def settings():
        return service.settings()

    @app.post("/api/settings/choices")
    def remember_choices(body: ChoicesIn):
        return call(service.remember_choices, body.group, body.choices)

    # ---- machine settings (Settings page; stored in %APPDATA%\Caster.Ink) ----------------------
    @app.get("/api/machine-settings")
    def machine_settings():
        return settings_page.describe(service)

    @app.post("/api/machine-settings")
    def save_machine_settings(body: MachineIn):
        return call(settings_page.apply, service, body.changes)

    @app.post("/api/machine-settings/pick")
    def pick_path(body: MachineKeyIn):
        """Windows' folder or file dialog for one setting. Returns {"path": None} when cancelled. Only the desktop
        window has dialogs: in --headless or --browser mode the path is typed in."""
        dialog = getattr(app.state, "pick_dialog", None)
        if dialog is None:
            raise HTTPException(400, "No dialog in browser mode: type the path into the box instead.")
        if body.key in settings_page.FOLDER_KEYS:
            kind = "folder"
        elif body.key in settings_page.FILE_KEYS:
            kind = "python" if body.key == "comfy_python" else "yaml"
        else:
            raise HTTPException(400, f"unknown setting: {body.key}")
        current = settings_page.describe(service)["resolved"].get(body.key) or ""
        start = current if kind == "folder" else str(Path(current).parent) if current else ""
        return {"path": dialog(kind, start)}

    @app.post("/api/open")
    def open_thing(body: OpenIn):
        return {"opened": call(settings_page.open_path, service, body.what)}

    # ---- first run: licences, then the model download (caster/setup_page.py) -------------------
    @app.get("/api/setup/status")
    def setup_status():
        return setup.describe()

    @app.post("/api/setup/accept")
    def setup_accept():
        return call(setup.accept)

    @app.post("/api/setup/download")
    def setup_download(body: SetupDownloadIn):
        """Starts the download, or continues a paused or failed one."""
        return call(setup.start, body.optional)

    @app.post("/api/setup/pause")
    def setup_pause():
        return call(setup.pause)

    @app.post("/api/setup/open-licence")
    def setup_open_licence(body: LicenceIn):
        """One of the licence pages on the first-run screen, opened in the default browser. Takes an id, not an
        address, so nothing else can be opened through it."""
        return {"opened": call(setup.open_licence, body.id)}

    @app.get("/api/runs/{run_id}/printcheck")
    def printcheck(run_id: str, height_mm: float):
        return call(service.print_check, run_id, height_mm)

    @app.post("/api/runs/{run_id}/export")
    def export_run(run_id: str, body: ExportIn):
        # A plain def: FastAPI runs it in a worker thread, so an open Save dialog doesn't block the API.
        return call(service.export, run_id, body.format, body.height_mm, getattr(app.state, "save_dialog", None))

    @app.delete("/api/runs/{run_id}")
    def delete(run_id: str):
        call(service.delete_run, run_id)
        return {"deleted": run_id, "where": "Recycle Bin"}

    # ---- queue -------------------------------------------------------------------------------
    @app.get("/api/queue")
    def queue():
        return service.queue()

    @app.post("/api/batches")
    def batch(body: BatchIn):
        return call(service.add_batch, body.prompts, body.style, body.auto_pick, body.options)

    @app.post("/api/queue/pause")
    def pause():
        service.set_paused(True)
        return service.status()

    @app.post("/api/queue/resume")
    def resume():
        service.set_paused(False)
        return service.status()

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel(job_id: str):
        call(service.cancel_job, job_id)
        return service.jobs.get(job_id)

    @app.post("/api/jobs/{job_id}/retry")
    def retry(job_id: str):
        return call(service.retry_job, job_id)

    @app.post("/api/jobs/{job_id}/move")
    def move(job_id: str, body: MoveIn):
        call(service.move_job, job_id, body.index)
        return service.queue()

    @app.post("/api/jobs/{job_id}/gpu-continue")
    def gpu_continue(job_id: str):
        call(service.gpu_continue, job_id)
        return service.jobs.get(job_id)

    # ---- files -------------------------------------------------------------------------------
    app.mount("/files", StaticFiles(directory=service.lib.root), name="files")
    if ui_dir and Path(ui_dir).is_dir():
        app.mount("/ui", StaticFiles(directory=ui_dir, html=True), name="ui")

        @app.get("/")
        def index():
            return FileResponse(Path(ui_dir) / "index.html")

    return app
