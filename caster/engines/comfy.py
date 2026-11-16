"""A private ComfyUI: the user's eevee install, started on its own port with its own settings, input, output and temp folders.

Nothing here touches the user's ComfyUI settings or folders. The process and everything it starts are tied to the GPU
worker, so they can't outlive it, even if the worker crashes: on Windows a Job Object that kills them when it is closed
(caster/procs_windows.py), on Linux a process group with a watcher process (caster/procs_linux.py). The names below
are imported here so the rest of the app keeps using comfy.start_in_job, comfy.available_ram_gb and so on.
"""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from .. import config

if sys.platform == "win32":
    from ..procs_windows import (SYSTEM, KillOnCloseJob, available_commit_gb, available_ram_gb,  # noqa: F401
                                 oom_kills, start_in_job)
else:
    from ..procs_linux import (SYSTEM, KillOnCloseJob, available_commit_gb, available_ram_gb,  # noqa: F401
                               oom_kills, start_in_job)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ComfyServer:
    def __init__(self, runtime: Path = None):
        self.runtime = Path(runtime or config.COMFY_RUNTIME)
        self.input_dir = self.runtime / "input"
        self.output_dir = self.runtime / "output"
        self.proc = self.job = None
        self.port = None
        self._log = None

    def start(self, timeout: float = 240) -> None:
        for d in (self.input_dir, self.output_dir, self.runtime / "temp", self.runtime / "user"):
            d.mkdir(parents=True, exist_ok=True)
        self.port = free_port()
        # Avast sets SSLKEYLOGFILE; inheriting it crashes this Python at startup (OPENSSL_Applink, seen 2026-11-09)
        env = {k: v for k, v in os.environ.items() if k != "SSLKEYLOGFILE"}
        env["PYTHONIOENCODING"] = "utf-8"
        paths = config.comfy_paths()
        if paths.comfy_dir is None or paths.comfy_python is None:
            raise RuntimeError("ComfyUI wasn't found. Choose its folder in Settings.")
        # Same command as before the Settings page: main.py by path, run from the folder above ComfyUI.
        extra = ["--extra-model-paths-config", str(paths.comfy_model_paths_file)] if paths.comfy_model_paths_file else []
        self._log = open(self.runtime / "comfy.log", "w", encoding="utf-8", errors="replace")
        self.proc, self.job = start_in_job(
            [str(paths.comfy_python), "-s", str(paths.comfy_dir / "main.py"), "--port", str(self.port), "--disable-auto-launch",
             *extra, "--input-directory", str(self.input_dir),
             "--output-directory", str(self.output_dir), "--temp-directory", str(self.runtime / "temp"), "--user-directory", str(self.runtime / "user")],
            cwd=str(paths.comfy_dir.parent), stdout=self._log, stderr=subprocess.STDOUT, env=env)
        end = time.time() + timeout
        while time.time() < end:
            self.check_alive()
            try:
                self._call("/system_stats")
                return
            except (urllib.error.URLError, ConnectionError, TimeoutError):
                time.sleep(1)
        raise RuntimeError(f"ComfyUI did not start within {timeout // 60:.0f} minutes. See {self.runtime / 'comfy.log'}.")

    def check_alive(self) -> None:
        if self.proc is not None and self.proc.poll() is not None:
            raise RuntimeError(f"ComfyUI stopped unexpectedly (exit code {self.proc.returncode}). See {self.runtime / 'comfy.log'}.")

    def _call(self, path, data=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=None if data is None else json.dumps(data).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read()
        return json.loads(body) if body else None

    def submit(self, workflow: dict) -> str:
        try:
            return self._call("/prompt", {"prompt": workflow})["prompt_id"]
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"ComfyUI refused the workflow: {e.read().decode(errors='replace')[:1500]}") from e

    def result(self, prompt_id: str):
        """None while running. Otherwise the output image path, or RuntimeError if it failed."""
        h = self._call(f"/history/{prompt_id}")
        if prompt_id not in h:
            return None
        entry = h[prompt_id]
        if entry["status"].get("status_str") != "success":
            raise RuntimeError(f"ComfyUI job failed: {json.dumps(entry['status'])[:1500]}")
        return self.output_dir / entry["outputs"]["9"]["images"][0]["filename"]

    def interrupt(self) -> None:
        self._call("/interrupt", {})

    def stop(self) -> None:
        """Stops only the process this object started, and everything it started."""
        if self.job is not None:
            self.job.close()
            self.job = None
        if self.proc is not None:
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None
        if self._log is not None:
            self._log.close()
            self._log = None
