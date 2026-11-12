"""Record what the UI and the API say to each other, for the website demo (website plan, W1).

`python -m caster --record DIR` wraps the API in RecordMiddleware. Every /api and /files exchange is appended
to DIR/tape.jsonl with its time since the recording started. Files (images, models, uploads) are stored once
each in DIR/blobs/, named by their SHA-1. The website's demo plays a tape back in the browser.

Local paths are scrubbed as each line is written: the library folder given to the Recorder becomes
NEUTRAL_LIBRARY (the same text site/scripts/build-demo.mjs uses), so tapes can be committed. The Settings page's
routes are not recorded at all (they show the models and ComfyUI folders). build-demo.mjs still checks every tape
for anything local before it goes into site/.
"""
import hashlib
import json
import mimetypes
import threading
import time
from datetime import datetime
from pathlib import Path

RECORDED_PREFIXES = ("/api/", "/files/")
SKIPPED_PATHS = ("/api/docs", "/api/openapi.json", "/api/machine-settings", "/api/open")
NEUTRAL_LIBRARY = "C:\\Users\\you\\Caster.Ink\\library"


def scrub(value, library: str):
    """Replace the library folder in every string inside a JSON value."""
    if isinstance(value, str):
        return value.replace(library, NEUTRAL_LIBRARY) if library else value
    if isinstance(value, list):
        return [scrub(v, library) for v in value]
    if isinstance(value, dict):
        return {k: scrub(v, library) for k, v in value.items()}
    return value


class Recorder:
    def __init__(self, folder: Path, library: Path = None):
        self.folder = Path(folder)
        self.library = str(library) if library else ""
        self.blobs = self.folder / "blobs"
        self.blobs.mkdir(parents=True, exist_ok=True)
        self.tape = self.folder / "tape.jsonl"
        self.t0 = time.monotonic()
        self._lock = threading.Lock()
        meta = {"started": datetime.now().isoformat(timespec="seconds"), "format": 1}
        (self.folder / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    def blob(self, data: bytes, content_type: str = "", path: str = "") -> str:
        """Store bytes once, return the blob's file name."""
        ext = Path(path).suffix.lower() or mimetypes.guess_extension((content_type or "").split(";")[0].strip()) or ".bin"
        name = hashlib.sha1(data).hexdigest() + ext
        target = self.blobs / name
        if not target.exists():
            target.write_bytes(data)
        return name

    def add(self, entry: dict):
        entry = scrub({"t": round(time.monotonic() - self.t0, 3), **entry}, self.library)
        line = json.dumps(entry, ensure_ascii=False)
        with self._lock, self.tape.open("a", encoding="utf-8") as f:
            f.write(line + "\n")


def _is_json(content_type: str) -> bool:
    return (content_type or "").split(";")[0].strip() == "application/json"


def _body(data: bytes, content_type: str, recorder: Recorder, path: str = ""):
    """(json value, blob name): JSON bodies are kept inline, anything else becomes a blob."""
    if not data:
        return None, None
    if _is_json(content_type):
        try:
            return json.loads(data), None
        except ValueError:
            pass
    return None, recorder.blob(data, content_type, path)


class RecordMiddleware:
    """Plain ASGI middleware: copies the request body and the response as they pass, changes nothing."""

    def __init__(self, app, recorder: Recorder):
        self.app = app
        self.recorder = recorder

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith(RECORDED_PREFIXES) or path.startswith(SKIPPED_PATHS):
            await self.app(scope, receive, send)
            return

        req_chunks, resp_chunks, resp = [], [], {}

        async def receive_copy():
            message = await receive()
            if message["type"] == "http.request":
                req_chunks.append(message.get("body", b""))
            return message

        async def send_copy(message):
            if message["type"] == "http.response.start":
                resp["status"] = message["status"]
                resp["type"] = next((v.decode("latin-1") for k, v in message.get("headers", [])
                                     if k.lower() == b"content-type"), "")
            elif message["type"] == "http.response.body":
                resp_chunks.append(message.get("body", b""))
            await send(message)

        await self.app(scope, receive_copy, send_copy)

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        req_type = headers.get("content-type", "")
        req_json, req_blob = _body(b"".join(req_chunks), req_type, self.recorder)
        resp_json, resp_blob = _body(b"".join(resp_chunks), resp.get("type", ""), self.recorder, path)
        self.recorder.add({
            "method": scope["method"], "path": path, "query": scope.get("query_string", b"").decode("latin-1"),
            "status": resp.get("status"), "type": resp.get("type", ""),
            "req": req_json, "req_type": req_type if req_blob else None, "req_blob": req_blob,
            "resp": resp_json, "blob": resp_blob,
        })
