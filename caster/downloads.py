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
running again continues it. A download host can have several server addresses of very different speed, so the
downloader picks the address itself and moves a slow download to a faster one (see Addresses). Every finished file is checked against the manifest's size and SHA-256 before it gets
its real name. Nothing here runs unless something calls run(): the app itself stays offline (config.setup_env).

The download runs in its own process (caster/download_worker.py), started by Downloader below through
start_in_job, so it stops when Caster.Ink closes and can be stopped (paused) at any time.
"""
import hashlib
import http.client
import json
import os
import random
import socket
import ssl
import subprocess
import sys
import time
import urllib.parse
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


class Addresses:
    """Which of a host's server addresses to download from.

    Measured 2026-11-16: Hugging Face's download host had 13 addresses, and from the development network two of
    them gave about 1.5 MB/s while the other eleven gave 11-19 MB/s. A program normally keeps reaching the same
    address for a while, so a whole 20 GB download was either fast or slow. So the downloader connects to an address
    it picks itself, measures each connection every WINDOW_S seconds, tries up to PROBE addresses of a host, and
    moves to a faster one (continuing the file where it stopped). What it learned lasts for the process, so later
    files start on the best address."""

    WINDOW_S = 8.0               # how long a connection is measured before a decision
    PROBE = 3                    # addresses of one host that get measured before settling
    FASTER = 1.5                 # move to a measured address only if it was this many times faster
    MIN_REMAINING = 32 * 2**20   # don't bother moving for the last few megabytes of a file

    def __init__(self):
        self.rates = {}    # host -> {address: bytes per second, as last measured}
        self._next = {}    # host -> the address the next connection should use

    def choose(self, host: str, addresses: list) -> str:
        wanted = self._next.pop(host, None)
        if wanted in addresses:
            return wanted
        known = {a: r for a, r in self.rates.get(host, {}).items() if a in addresses}
        if known:
            return max(known, key=known.get)
        return random.choice(addresses)

    def measured(self, host: str, address: str, rate: float, addresses: list, remaining: int) -> bool:
        """Record this connection's speed. True means: close it and connect again (choose() then gives the new
        address)."""
        known = self.rates.setdefault(host, {})
        first = address not in known
        known[address] = rate
        if first:
            print(f"[download] {host} at {address}: {rate / 2**20:.1f} MB/s", flush=True)
        if remaining < self.MIN_REMAINING:
            return False
        untried = [a for a in addresses if a not in known]
        if untried and len(known) < self.PROBE:
            target = random.choice(untried)
        else:
            target = max(known, key=known.get)
            if target == address or known[target] < self.FASTER * rate:
                return False
        print(f"[download] {host}: moving from {address} ({rate / 2**20:.1f} MB/s) to {target}", flush=True)
        self._next[host] = target
        return True


_addresses = Addresses()
_clock = time.monotonic


class _Response:
    """One open download: .status, .read(n), and where it comes from (.host, .peer, .addresses)."""

    def __init__(self, response, connection, host, peer, addresses):
        self._response, self._connection = response, connection
        self.status, self.host, self.peer, self.addresses = response.status, host, peer, addresses

    def read(self, n: int) -> bytes:
        return self._response.read(n)

    def close(self) -> None:
        self._connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _resolve(host: str, port: int) -> list:
    found = []
    for info in socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP):
        if info[4][0] not in found:
            found.append(info[4][0])
    return found


def _open(url: str, start: int):
    """GET `url` from byte `start`, following redirects, on a server address picked by `_addresses`."""
    headers = {"User-Agent": USER_AGENT}
    if start:
        headers["Range"] = f"bytes={start}-"
    for _ in range(6):
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or not parts.hostname:
            raise DownloadError(f"not an https address: {url}")
        host, port = parts.hostname, parts.port or 443
        addresses = _resolve(host, port)
        peer = _addresses.choose(host, addresses)
        raw = socket.create_connection((peer, port), timeout=60)
        try:
            sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host)  # checked against the name
        except BaseException:
            raw.close()
            raise
        connection = http.client.HTTPSConnection(host, port, timeout=60)
        connection.sock = sock
        connection.request("GET", (parts.path or "/") + ("?" + parts.query if parts.query else ""), headers=headers)
        response = connection.getresponse()
        if response.status in (301, 302, 303, 307, 308) and response.getheader("Location"):
            url = urllib.parse.urljoin(url, response.getheader("Location"))
            connection.close()
            continue
        if response.status >= 400:
            connection.close()
            raise DownloadError(f"{host} answered {response.status} {response.reason}")
        return _Response(response, connection, host, peer, addresses)
    raise DownloadError(f"too many redirects for {url}")


def fetch(url: str, dest: Path, size: int, sha256: str, opener=None, progress=None) -> None:
    """Download one file to `dest`, continuing a .part file left by an earlier run, and check it.

    `opener(url, start)` returns a response with .status and .read(n); start > 0 asks for the rest of the file from
    that byte on. A response that also says where it comes from (.host, .peer, .addresses) is measured, and a slow
    one is closed and reopened on another address (see Addresses). `progress(n)` is called with each number of new
    bytes. Raises DownloadError; a file that doesn't match the manifest is deleted first, so the next run starts it
    again."""
    opener = opener or _open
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
        while have < size:
            move = False
            response = opener(url, have)
            with response:
                if have and getattr(response, "status", 206) != 206:  # the server sent the whole file again
                    have, digest = 0, hashlib.sha256()
                peer = getattr(response, "peer", None)
                window_start, window_bytes = _clock(), 0
                with open(part, "ab" if have else "wb") as f:
                    while True:
                        block = response.read(CHUNK)
                        if not block:
                            break
                        f.write(block)
                        digest.update(block)
                        have += len(block)
                        window_bytes += len(block)
                        if progress:
                            progress(len(block))
                        now = _clock()
                        if peer and now - window_start >= _addresses.WINDOW_S:
                            if _addresses.measured(response.host, peer, window_bytes / (now - window_start),
                                                   response.addresses, size - have):
                                move = True
                                break
                            window_start, window_bytes = now, 0
            if not move:
                break  # the server finished (or cut the file short: the check below catches that)
    except DownloadError:
        raise
    except (OSError, http.client.HTTPException) as e:  # no connection, a timeout, a broken transfer
        raise DownloadError(f"couldn't download {dest.name}: {e}") from e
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
