"""Linux: child processes that can't outlive the process that started them, a per-process memory cap, and the
machine's free memory. The same names as caster/procs_windows.py; engines/comfy.py imports the right one.

Decided 2026-11-16 (the user's answers; tested in Docker only, kernel 6.18, not yet on a real Linux desktop):
- Tree: the child starts in its own process group; `close()` kills the group. A small watcher process
  (caster/_group_watch.py) kills the group when this process ends in any way. No systemd needed. A process that
  deliberately leaves the group would escape.
- Cap: RLIMIT_DATA on the child (its data: heap and private writable memory). An allocation over the cap fails
  inside the child, which can still write its error, as on Windows. It counts memory promised to the process, so it
  is close to Windows' commit cap, not to memory actually in RAM. Linux sends no signal that the cap was hit.
- Peak: the child's VmData, sampled, because the kernel keeps no peak for it.
- Free: depends on the overcommit mode (see `commit_free_kb`).
"""
import subprocess
import sys
import threading
from pathlib import Path

from ._group_watch import kill_group, start_time

SYSTEM = ("linux", "Linux")  # (the value stored for "the system ran low", the name shown in messages)
SAMPLE_S = 0.25              # how often the child's VmData is read
_WATCHER = Path(__file__).with_name("_group_watch.py")


def _vm_data(pid: int) -> int:
    """VmData of a process in bytes, 0 when it can't be read (the process has ended)."""
    try:
        with open(f"/proc/{pid}/status", encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("VmData:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return 0


class KillOnCloseJob:
    """A started process and everything it starts (its process group): all killed when `close()` runs or this
    process dies. With `memory_limit` (bytes) each process in it can't have more data than that."""

    def __init__(self, proc: subprocess.Popen, memory_limit: int = None):
        self.pid = self.group_id = proc.pid  # start_new_session: the child leads a new group with its own pid
        self._started = start_time(proc.pid)
        self._closed = False
        self._peak = 0
        self._halt = threading.Event()
        self._sampler = None
        # stdin is a pipe only this process holds: the watcher's read returns when this process is gone. The other
        # end is not inherited by processes started later (Python's default), which is what makes that true.
        self._watcher = subprocess.Popen([sys.executable, str(_WATCHER), str(self.group_id), str(self._started)],
                                         stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         start_new_session=True, cwd="/")
        if memory_limit:
            self._sampler = threading.Thread(target=self._sample, daemon=True, name="caster-job-memory")
            self._sampler.start()

    def _sample(self) -> None:
        while True:
            self._peak = max(self._peak, _vm_data(self.pid))
            if self._halt.wait(SAMPLE_S):
                return

    def peak_process_commit(self) -> int:
        """The most data (VmData, bytes) the started process had at any sample. A spike shorter than SAMPLE_S can
        be missed; processes it started are not counted."""
        self._peak = max(self._peak, _vm_data(self.pid))
        return self._peak

    def hit_memory_limit(self):
        """Always None: Linux doesn't report that a process hit its RLIMIT_DATA. The caller falls back to the size of
        the failed request, or a best guess."""
        return None

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._halt.set()
        if self._started is not None:
            kill_group(self.group_id, self._started)
        try:
            self._watcher.stdin.close()  # the watcher kills the group once more (nothing left) and exits
        except OSError:
            pass
        try:
            self._watcher.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._watcher.kill()  # a process this job started itself
            self._watcher.wait()


def start_in_job(args, memory_limit: int = None, **kwargs):
    """Start a process in a new process group with a watcher, so anything it starts is stopped with it.

    The memory limit is set from here right after the start (Python warns against running code between fork and
    exec in a program with threads). It lands a few milliseconds after the child starts, applies to every allocation
    from then on, and is inherited by anything the child starts after that."""
    import resource  # Unix only; imported here so this module's parsing can be tested on Windows too
    proc = subprocess.Popen(args, start_new_session=True, **kwargs)
    try:
        if memory_limit:
            try:
                resource.prlimit(proc.pid, resource.RLIMIT_DATA, (int(memory_limit), int(memory_limit)))
            except ProcessLookupError:
                if proc.poll() is None:
                    raise
        job = KillOnCloseJob(proc, memory_limit)
    except Exception:
        proc.kill()
        raise
    return proc, job


def _meminfo(text: str) -> dict:
    """/proc/meminfo as {name: kB}."""
    out = {}
    for line in text.splitlines():
        name, _, rest = line.partition(":")
        parts = rest.split()
        if parts and parts[0].isdigit():
            out[name.strip()] = int(parts[0])
    return out


def commit_free_kb(meminfo_text: str, overcommit_mode: str) -> int:
    """What the machine can still give, in kB: the Linux stand-in for Windows' "commit free".

    Mode 2 (strict): CommitLimit - Committed_AS, the point where allocations are refused. Modes 0 and 1 (the usual
    ones): MemAvailable + SwapFree, the point where Linux starts killing processes instead."""
    m = _meminfo(meminfo_text)
    if overcommit_mode.strip() == "2":
        return max(0, m.get("CommitLimit", 0) - m.get("Committed_AS", 0))
    return m.get("MemAvailable", 0) + m.get("SwapFree", 0)


def _read(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def available_ram_gb() -> float:
    return _meminfo(_read("/proc/meminfo")).get("MemAvailable", 0) / 2**20


def available_commit_gb() -> float:
    """See `commit_free_kb`. These are the whole machine's numbers: inside a memory-limited container or cgroup the
    real room can be smaller."""
    try:
        mode = _read("/proc/sys/vm/overcommit_memory")
    except OSError:
        mode = "0"
    return commit_free_kb(_read("/proc/meminfo"), mode) / 2**20


def parse_oom_kills(vmstat_text: str):
    for line in vmstat_text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == "oom_kill" and parts[1].isdigit():
            return int(parts[1])
    return None


def oom_kills():
    """How many processes the kernel has killed for lack of memory since boot (/proc/vmstat, Linux 4.13 and later),
    or None when it can't be read. It doesn't say which processes."""
    try:
        return parse_oom_kills(_read("/proc/vmstat"))
    except OSError:
        return None
