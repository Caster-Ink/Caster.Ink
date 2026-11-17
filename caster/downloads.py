"""The model downloader: what the models folder should hold, what is missing, and fetching it.

caster/models_manifest.json (written by installer/make_models_manifest.py) lists every model file Caster.Ink loads:
its Hugging Face repo and exact revision, or its download address, plus its size and SHA-256.

Layout in the models folder (the same one Hugging Face's own cache makes on Windows without symlinks, and the same
as the folder the app has always used):

    hf/hub/models--<org>--<name>/snapshots/<revision>/<file>
    hf/hub/models--<org>--<name>/refs/main          one line: <revision>
    u2net/<file>                                    the two background removers

refs/main is written here once all of a repo's files are in place. The vendored Hunyuan code asks the cache for a
repo without naming a revision, which loads the revision refs/main names (the user's choice, 2026-11-16).

Files are fetched with the standard library, straight to their place: a download in progress is <file>.part, and
running again continues it. Every finished file is checked against the manifest's size and SHA-256 before it gets
its real name. Nothing here runs unless something calls run(): the app itself stays offline (config.setup_env).

The download runs in its own process (caster/download_worker.py), started by Downloader below through
start_in_job, so it stops when Caster.Ink closes and can be stopped (paused) at any time.
"""
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

MANIFEST = Path(__file__).with_name("models_manifest.json")
HF_URL = "https://huggingface.co/{repo}/resolve/{revision}/{path}"
CHUNK = 2**20
STATUS_EVERY_S = 0.5
USER_AGENT = "Caster.Ink model downloader"

_manifest = None


class DownloadError(RuntimeError):
    """A download that can't finish: no connection, a refused request, or a file that doesn't match the manifest."""


def load_manifest(path: Path = None) -> dict:
    global _manifest
    if path is not None:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    if _manifest is None:
        _manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return _manifest


def revision(repo: str, manifest: dict = None):
    """The pinned revision of a Hugging Face repo, or None when the manifest doesn't list it."""
    for model in (manifest or load_manifest())["models"]:
        if model.get("repo") == repo:
            return model["revision"]
    return None


def wanted(optional=(), manifest: dict = None) -> list:
    """The models to have: every required one, plus the optional ones named in `optional`."""
    manifest = manifest or load_manifest()
    known = {m["id"] for m in manifest["models"] if m["optional"]}
    unknown = set(optional) - known
    if unknown:
        raise ValueError(f"not an optional model: {', '.join(sorted(unknown))}")
    return [m for m in manifest["models"] if not m["optional"] or m["id"] in optional]


def repo_dir(models_dir: Path, model: dict) -> Path:
    return Path(models_dir) / "hf" / "hub" / ("models--" + model["repo"].replace("/", "--"))


def file_path(models_dir: Path, model: dict, f: dict) -> Path:
    if "repo" in model:
        return repo_dir(models_dir, model) / "snapshots" / model["revision"] / f["path"]
    return Path(models_dir) / model["folder"] / f["path"]


def file_url(model: dict, f: dict) -> str:
    if "repo" in model:
        return HF_URL.format(repo=model["repo"], revision=model["revision"], path=f["path"])
    return f["url"]


def _present(path: Path, size: int) -> bool:
    try:
        return path.stat().st_size == size
    except OSError:
        return False


def _ref_ok(models_dir: Path, model: dict) -> bool:
    if "repo" not in model:
        return True
    try:
        return (repo_dir(models_dir, model) / "refs" / "main").read_text(encoding="utf-8").strip() == model["revision"]
    except OSError:
        return False


def status(models_dir: Path, optional=(), manifest: dict = None) -> dict:
    """What is there and what isn't. A file counts as there when it exists with the manifest's size (its SHA-256
    was checked when it was downloaded; hashing 20 GB on every start would take minutes). `ready` also needs each
    repo's refs/main to name the pinned revision."""
    manifest = manifest or load_manifest()
    chosen = {m["id"] for m in wanted(optional, manifest)}
    models, ready, total, missing = [], True, 0, 0
    for model in manifest["models"]:
        size = sum(f["size"] for f in model["files"])
        lacking = [f for f in model["files"] if not _present(file_path(models_dir, model, f), f["size"])]
        lacking_bytes = sum(f["size"] for f in lacking)
        complete = not lacking and _ref_ok(models_dir, model)
        models.append({"id": model["id"], "title": model["title"], "use": model["use"], "licence": model["licence"],
                       "optional": model["optional"], "bytes": size, "missing_bytes": lacking_bytes,
                       "missing_files": [f["path"] for f in lacking], "complete": complete})
        if model["id"] in chosen:
            total += size
            missing += lacking_bytes
            ready = ready and complete
    return {"models_dir": str(models_dir), "ready": ready, "bytes": total, "missing_bytes": missing, "models": models}


def _open(url: str, start: int):
    headers = {"User-Agent": USER_AGENT}
    if start:
        headers["Range"] = f"bytes={start}-"
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60)


def fetch(url: str, dest: Path, size: int, sha256: str, opener=_open, progress=None) -> None:
    """Download one file to `dest`, continuing a .part file left by an earlier run, and check it.

    `opener(url, start)` returns a response with .status and .read(n); start > 0 asks for the rest of the file from
    that byte on. `progress(n)` is called with each number of new bytes. Raises DownloadError; a file that doesn't
    match the manifest is deleted first, so the next run starts it again."""
    dest = Path(dest)
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    have = part.stat().st_size if part.is_file() else 0
    if have > size:
        part.unlink()
        have = 0
    digest = hashlib.sha256()
    if have:
        with open(part, "rb") as f:
            for block in iter(lambda: f.read(CHUNK), b""):
                digest.update(block)
    try:
        if have < size:
            response = opener(url, have)
            with response:
                if have and getattr(response, "status", 206) != 206:  # the server sent the whole file again
                    have, digest = 0, hashlib.sha256()
                with open(part, "ab" if have else "wb") as f:
                    while True:
                        block = response.read(CHUNK)
                        if not block:
                            break
                        f.write(block)
                        digest.update(block)
                        have += len(block)
                        if progress:
                            progress(len(block))
    except urllib.error.HTTPError as e:
        raise DownloadError(f"{url} answered {e.code} {e.reason}") from e
    except (urllib.error.URLError, OSError) as e:
        reason = getattr(e, "reason", None) or e
        raise DownloadError(f"couldn't download {dest.name}: {reason}") from e
    if have != size or digest.hexdigest() != sha256:
        part.unlink(missing_ok=True)
        what = f"{have:,} bytes instead of {size:,}" if have != size else "its SHA-256 is different"
        raise DownloadError(f"{dest.name} doesn't match the file Caster.Ink was tested with ({what}); it was deleted")
    os.replace(part, dest)


def _write_ref(models_dir: Path, model: dict) -> None:
    ref = repo_dir(models_dir, model) / "refs" / "main"
    ref.parent.mkdir(parents=True, exist_ok=True)
    ref.write_text(model["revision"], encoding="utf-8")


def run(models_dir: Path, optional=(), opener=None, report=None, manifest: dict = None) -> dict:
    """Fetch everything that is missing, then point each repo's refs/main at its pinned revision.

    `report(done_bytes, total_bytes, file)` is called as bytes arrive; done_bytes includes what was already there
    (finished files and the bytes of a .part file). Returns status() as it is afterwards."""
    manifest = manifest or load_manifest()
    opener = opener or _open  # looked up now, so the tests can replace the network
    models_dir = Path(models_dir)
    todo, total, done = [], 0, 0
    for model in wanted(optional, manifest):
        for f in model["files"]:
            total += f["size"]
            path = file_path(models_dir, model, f)
            if _present(path, f["size"]):
                done += f["size"]
            else:
                todo.append((model, f, path))
    state = {"done": done}
    for model, f, path in todo:
        part = path.with_name(path.name + ".part")
        before = state["done"]
        kept = min(part.stat().st_size, f["size"]) if part.is_file() else 0
        state["done"] = before + kept

        def progress(n, name=f["path"]):
            state["done"] += n
            if report:
                report(state["done"], total, name)
        if report:
            report(state["done"], total, f["path"])
        try:
            fetch(file_url(model, f), path, f["size"], f["sha256"], opener=opener, progress=progress)
        except DownloadError:
            state["done"] = before  # the .part file may be gone or shorter: the next run counts again
            raise
        state["done"] = before + f["size"]
    for model in wanted(optional, manifest):
        if "repo" in model and not _ref_ok(models_dir, model):
            _write_ref(models_dir, model)
    return status(models_dir, optional, manifest)


# ---- the app's side: start, pause and watch the download process --------------------------------

def write_status(path: Path, **data) -> None:
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    for _ in range(20):  # the app may be reading the old file at this moment (Windows refuses the swap then)
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.05)
    os.replace(tmp, path)


def _child_command(status_file: Path, models_dir: Path, optional) -> list:
    return [sys.executable, "-m", "caster.download_worker", str(status_file), str(models_dir), *optional]


class Downloader:
    """One download at a time, in its own process. state: idle | running | paused | done | error."""

    def __init__(self, work_dir: Path):
        self.status_file = Path(work_dir) / "download-status.json"
        self._proc = self._job = None
        self._last = {"state": "idle", "done_bytes": 0, "total_bytes": 0, "file": None, "error": None}

    def start(self, models_dir: Path, optional=()) -> None:
        from .engines.comfy import start_in_job
        if self.running():
            return
        self._close()
        self.status_file.parent.mkdir(parents=True, exist_ok=True)
        write_status(self.status_file, state="running", done_bytes=self._last["done_bytes"],
                     total_bytes=self._last["total_bytes"], file=None, error=None)
        self._proc, self._job = start_in_job(
            _child_command(self.status_file, Path(models_dir), tuple(optional)),
            cwd=str(Path(__file__).resolve().parents[1]), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)

    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def pause(self) -> None:
        """Stop the download process. What it fetched so far stays (.part files), and start() continues it."""
        if not self.running():
            return
        self._close()
        self._last = {**self.status(), "state": "paused"}
        write_status(self.status_file, **self._last)

    def _close(self) -> None:
        if self._job is not None:
            self._job.close()  # ends the process if it is still running
        if self._proc is not None:
            try:
                self._proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                pass
        self._proc = self._job = None

    def status(self) -> dict:
        try:
            self._last = {**self._last, **json.loads(self.status_file.read_text(encoding="utf-8"))}
        except (OSError, ValueError):
            pass  # not written yet, or being swapped right now: the last one read stands
        if self._last["state"] == "running" and not self.running():
            # the process ended without saying done or error (killed, or it crashed before it could write)
            code = None if self._proc is None else self._proc.returncode
            self._last = {**self._last, "state": "error",
                          "error": f"the download stopped by itself (exit code {code}); Resume continues it"}
        return dict(self._last)

    def close(self) -> None:
        self._close()
