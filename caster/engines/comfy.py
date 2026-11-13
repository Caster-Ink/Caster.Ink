"""A private ComfyUI: the user's eevee install, started on its own port with its own settings, input, output and temp folders.

Nothing here touches the user's ComfyUI settings or folders. The process and everything it starts go in a Windows Job Object that
kills them when the job is closed, so they can't outlive the GPU worker, even if the worker crashes.
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from .. import config

CREATE_SUSPENDED = 0x00000004
CREATE_NO_WINDOW = 0x08000000
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x100
EXTENDED_LIMIT_INFORMATION = 9


class _Basic(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", wt.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wt.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wt.DWORD), ("SchedulingClass", wt.DWORD)]


class _Extended(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", _Basic), ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


class KillOnCloseJob:
    """Windows Job Object: every process in it is killed when `close()` runs or this process dies.

    `memory_limit` (bytes, optional): each process in the job can commit at most this much; allocations beyond it
    fail inside that process (it gets an out-of-memory error) instead of starving the whole machine."""

    def __init__(self, memory_limit: int = None):
        k = self._k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wt.HANDLE
        k.CreateJobObjectW.argtypes = [wt.LPVOID, wt.LPCWSTR]
        k.SetInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, wt.LPVOID, wt.DWORD]
        k.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
        k.CloseHandle.argtypes = [wt.HANDLE]
        self.handle = k.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        info = _Extended()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if memory_limit:
            info.BasicLimitInformation.LimitFlags |= JOB_OBJECT_LIMIT_PROCESS_MEMORY
            info.ProcessMemoryLimit = int(memory_limit)
        if not k.SetInformationJobObject(self.handle, EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())

    def add(self, process_handle) -> None:
        if not self._k.AssignProcessToJobObject(self.handle, wt.HANDLE(int(process_handle))):
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self) -> None:
        if self.handle:
            self._k.CloseHandle(self.handle)
            self.handle = None


def start_in_job(args, memory_limit: int = None, **kwargs):
    """Start a process suspended, put it in a new job, then let it run, so anything it starts is in the job too."""
    proc = subprocess.Popen(args, creationflags=CREATE_SUSPENDED | CREATE_NO_WINDOW, **kwargs)
    job = KillOnCloseJob(memory_limit)
    try:
        job.add(proc._handle)
        ntdll = ctypes.WinDLL("ntdll")
        ntdll.NtResumeProcess.argtypes = [wt.HANDLE]
        ntdll.NtResumeProcess(wt.HANDLE(int(proc._handle)))
    except Exception:
        job.close()
        proc.kill()
        raise
    return proc, job


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def available_ram_gb() -> float:
    class Status(ctypes.Structure):
        _fields_ = [("dwLength", wt.DWORD), ("dwMemoryLoad", wt.DWORD), ("ullTotalPhys", ctypes.c_uint64), ("ullAvailPhys", ctypes.c_uint64),
                    ("ullTotalPageFile", ctypes.c_uint64), ("ullAvailPageFile", ctypes.c_uint64), ("ullTotalVirtual", ctypes.c_uint64),
                    ("ullAvailVirtual", ctypes.c_uint64), ("ullAvailExtendedVirtual", ctypes.c_uint64)]
    status = Status()
    status.dwLength = ctypes.sizeof(Status)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return status.ullAvailPhys / 2**30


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
