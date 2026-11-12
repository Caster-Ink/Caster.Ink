"""nvidia-smi helpers: who is using the GPU, and peak memory sampling."""
import subprocess
import threading
import time
from pathlib import Path

# More than this many MiB in use before Caster loads a model counts as "something else is using the GPU".
# Basis: an idle GPU on this laptop reads 0 MiB; a display or app on it read 76-178 MiB on 2026-11-07.
BUSY_MIB = 150

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # no console flash when run from the GUI


def _smi(args: list) -> str:
    return subprocess.run(["nvidia-smi", *args], capture_output=True, text=True, timeout=15,
                          check=True, creationflags=_NO_WINDOW).stdout


def snapshot() -> dict:
    try:
        line = _smi(["--query-gpu=name,memory.used,memory.total", "--format=csv,noheader,nounits"]).splitlines()[0]
        name, used, total = [p.strip() for p in line.split(",")]
        procs = []
        for row in _smi(["--query-compute-apps=pid,process_name,used_memory",
                         "--format=csv,noheader,nounits"]).splitlines():
            parts = [p.strip() for p in row.split(",")]
            if len(parts) >= 2 and parts[0].isdigit():
                mib = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else None
                procs.append({"pid": int(parts[0]), "name": Path(parts[1]).name, "mib": mib})
        return {"available": True, "name": name, "used_mib": int(used), "total_mib": int(total), "processes": procs}
    except Exception as e:  # nvidia-smi missing or failing
        return {"available": False, "error": f"{type(e).__name__}: {e}"}


def busy_reason(snap: dict, own_pids=()) -> "str | None":
    """Why the GPU looks busy, or None. Unknown state (no nvidia-smi) does not block."""
    if not snap.get("available"):
        return None
    others = [p for p in snap["processes"] if p["pid"] not in own_pids]
    if others:
        return "in use by " + ", ".join(f"{p['name']} (PID {p['pid']})" for p in others)
    if snap["used_mib"] > BUSY_MIB:
        return f"{snap['used_mib']} MiB in use by something nvidia-smi can't name"
    return None


class PeakSampler(threading.Thread):
    """Samples whole-card memory.used every 0.5 s and keeps the maximum."""

    def __init__(self):
        super().__init__(daemon=True)
        self.peak = 0
        self._halt = threading.Event()  # not "_stop": that name is a threading.Thread internal

    def run(self):
        while not self._halt.is_set():
            snap = snapshot()
            if snap.get("available"):
                self.peak = max(self.peak, snap["used_mib"])
            time.sleep(0.5)

    def stop(self) -> int:
        self._halt.set()
        self.join(timeout=5)
        return self.peak
