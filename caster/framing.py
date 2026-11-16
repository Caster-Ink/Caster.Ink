"""Background removal (rembg, CPU) and the crop check for concept images (moved from spike/framing.py;
thresholds validated 2026-11-07 on 12 images).

The crop check fails a take if the object touches an edge, fills the frame (close-up), or barely exists (a
full-frame close-up can be read as all background).

Two removers (decided 2026-11-12, spike/cutout_check.py on 216 white-background concepts):
- Casts (the cutout that becomes the 3D model, the cutout review, extra views) use BiRefNet-lite. u2net dropped the
  whole plant of a potted cactus and is unstable (a slightly different crop flips what it keeps); BiRefNet-lite
  kept it, removed more backdrop panels and has cleaner edges. It takes about 8 s per image on this CPU (u2net 0.5 s).
- The crop check on concept takes keeps u2net, because it runs once per take and speed matters there.
A missing model file is downloaded by rembg on first use (from rembg's GitHub release), as u2net always was.

BiRefNet-lite runs in a short-lived process of its own (caster/cutout_worker.py), with a memory cap: onnxruntime
keeps the memory of its largest run, about 7-8 GB more after every cutout (measured 2026-11-13), and in a
long-running process that made casts fail with "not enough memory". u2net stays in-process (about 2 GB after 3).

Out of memory (2026-11-16): a cutout can fail two ways, and the message says which. Either the remover hit its own
cap (Windows reports that on the job's completion port), or Windows itself ran low because other processes held the
memory (seen 2026-11-15: the 3D models were loaded at the same time). CutoutMemoryError carries the numbers.

Linux (2026-11-16, caster/procs_linux.py; tested in Docker only): the cap gives no signal there, so "which limit"
comes from the failed request's size or is a "probably" guess. And when Linux itself runs low it usually kills a
process outright instead of refusing memory: a remover that was killed while the kernel's out-of-memory kill count
rose is reported as "probably Linux ran low". The messages say "Linux" where the Windows ones say "Windows".
"""
import os
import re
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import numpy as np
from PIL import Image

MIN_MARGIN_FRAC = 0.02
MAX_FILL_FRAC = 0.92
MIN_AREA_FRAC = 0.05
ALPHA_THRESHOLD = 128

FRAMING_REMOVER = "u2net"
CAST_REMOVER = "birefnet-general-lite"
CUTOUT_MEMORY_LIMIT = 12 * 2**30  # one BiRefNet-lite cutout of a 1024 px image measured 8.5 GB
CUTOUT_TIMEOUT_S = 600            # about 8 s per image on this CPU, plus a first-use download of 214 MB
MEMORY_SAMPLE_S = 0.25            # how often system commit free is read while the remover runs
MEMORY_MARKERS = ("not enough memory", "bad_alloc", "bad allocation", "MemoryError", "Failed to allocate")
# onnxruntime's wording (seen 2026-11-15): "... Failed to allocate memory for requested buffer of size 822083584"
_REQUEST_RE = re.compile(r"requested buffer of size (\d+)")
MODELS_LOADED_GB = 1.0            # a "3D models" process holding more than this counts as "loaded" in the message
TOP_PROGRAMS = 3
REPORT_INVITE = "https://discord.gg/gP2xAhxF53"  # where failure reports go, for now (the user's choice, 2026-11-16)
# Left out by the service where Safe mode can't help (the cast was already in it, or an extra-view job's cutout).
ALWAYS_SAFE_HINT = " If this keeps happening, turn on Always cast in safe mode in Settings."
_NOT_PROGRAMS = {"system idle process", "system", "registry", "memory compression", "secure system"}
_LINUX = sys.platform.startswith("linux")
# "The system ran low": the value stored in an error's info["limit"], and the name the message uses.
SYSTEM_LIMIT, SYSTEM_NAME = ("linux", "Linux") if _LINUX else ("windows", "Windows")
SYSTEM_LIMITS = ("windows", "linux")

_sessions = {}
_sessions_lock = threading.Lock()


def remove_background(img: Image.Image, model: str = FRAMING_REMOVER) -> Image.Image:
    from rembg import new_session, remove
    with _sessions_lock:  # the cutout review runs in a thread: load each model once
        session = _sessions.get(model)
        if session is None:
            session = _sessions[model] = new_session(model)
    return remove(img.convert("RGB"), session=session)


def _child_command(model: str, src: Path, out: Path) -> list:
    return [sys.executable, "-m", "caster.cutout_worker", model, str(src), str(out)]


class CutoutMemoryError(RuntimeError):
    """The background remover ran out of memory. `info` holds which limit, the numbers and the biggest users; str() is
    the message: a short first line (the queue row), then the full explanation (the cast's page)."""

    def __init__(self, message: str, info: dict):
        super().__init__(message)
        self.info = info


def _gb(n_bytes) -> float:
    return round(n_bytes / 2**30, 1)


def which_limit(cap_signal, peak_b: int, request_b, cap_b: int, lowest_free_b: float):
    """(limit, certain) with limit "cap" (the remover's own cap) or SYSTEM_LIMIT: "windows" (Windows ran low), on
    Linux "linux".

    1. Windows' own signal from the job (True/False; None when the job had no completion port, and always on Linux).
    2. The failed request's size from the error text: if what the remover had plus what it asked for still fits under
       the cap, the cap can't have refused it.
    3. Neither: a best guess (the user's choice, 2026-11-16), the limit that had less room left."""
    if cap_signal is True:
        return "cap", True
    if request_b is not None:
        return ("cap" if peak_b + request_b > cap_b else SYSTEM_LIMIT), True
    if cap_signal is False:
        return SYSTEM_LIMIT, True
    return ("cap" if cap_b - peak_b < lowest_free_b else SYSTEM_LIMIT), False


def memory_users(roles: dict, remover_peak_b: int = 0) -> dict:
    """Who held the memory just now: Caster's own processes by role (a role's child processes count toward it), and
    the TOP_PROGRAMS biggest other programs (processes of the same name added up). Commit charge, in GB.

    On Linux the number is each process's memory in RAM (RSS; the user's choice, 2026-11-16): there is no private
    commit figure. Memory shared between processes is counted in each, so a many-process program reads high."""
    try:
        import psutil
        procs = {}
        for p in psutil.process_iter(["pid", "ppid", "name", "create_time"]):
            try:
                mi = p.memory_info()
            except (psutil.Error, OSError):
                continue
            procs[p.info["pid"]] = (p.info["ppid"], p.info["name"] or "?", p.info["create_time"] or 0,
                                    mi.rss if _LINUX else (getattr(mi, "private", None) or mi.vms))
    except Exception as e:  # never let the snapshot hide the real error
        return {"caster": [["background remover", _gb(remover_peak_b)]], "others": [], "snapshot_error": str(e)}

    def role_of(pid):
        seen = set()
        while pid not in seen:
            if pid in roles:
                return roles[pid]
            if pid not in procs:
                return None
            seen.add(pid)
            parent = procs[pid][0]
            if parent in procs and procs[parent][2] > procs[pid][2]:  # a reused pid: younger than its "child"
                return None
            pid = parent
        return None

    caster, others = {}, {}
    for pid, (_, name, _, commit) in procs.items():
        role = role_of(pid)
        if role:
            caster[role] = caster.get(role, 0) + commit
        elif pid not in (0, 4) and name.lower() not in _NOT_PROGRAMS:
            key = name[:-4] if name.lower().endswith(".exe") else name
            others[key] = others.get(key, 0) + commit
    if remover_peak_b:
        caster["background remover"] = remover_peak_b
    top = sorted(others.items(), key=lambda kv: -kv[1])[:TOP_PROGRAMS]
    return {"caster": [[r, _gb(b)] for r, b in sorted(caster.items(), key=lambda kv: -kv[1])],
            "others": [[n, _gb(b)] for n, b in top]}


def memory_message(info: dict) -> str:
    cap, peak, low = info["cap_gb"], info["peak_gb"], info["lowest_free_gb"]
    probably = "" if info["certain"] else "probably "
    if info["limit"] == "cap":
        lines = [f"Out of memory during the cutout: {probably}the background remover reached its {cap:.1f} GB cap."]
    else:
        lines = [f"Out of memory during the cutout: {probably}{SYSTEM_NAME} ran low on memory."]
    numbers = f"The remover used {peak:.1f} of its {cap:.1f} GB; {SYSTEM_NAME} had {low:.1f} GB free at the lowest."
    if info.get("request_mb"):
        numbers += f" It had just asked for {info['request_mb']} MB more."
    lines.append(numbers)
    users = info.get("users") or {}
    models = next((gb for role, gb in users.get("caster", []) if role == "3D models"), 0)
    if info["limit"] == "cap":
        lines.append(f"Likely cause: this image needed more than the remover's {cap:.1f} GB. Safe mode wouldn't help, "
                     "because it frees memory elsewhere, not inside the remover.")
    elif models >= MODELS_LOADED_GB:
        lines.append(f"Likely cause: Caster's 3D models were loaded at the same time ({models:.1f} GB).")
    else:
        lines.append("Likely cause: other programs were using most of the memory.")
    if users.get("others") or users.get("caster"):
        parts = []
        if users.get("others"):
            parts.append("Using the most memory: " + ", ".join(f"{n} {gb:.1f} GB" for n, gb in users["others"]) + ".")
        if users.get("caster"):
            parts.append("Caster: " + ", ".join(f"{r} {gb:.1f} GB" for r, gb in users["caster"]) + ".")
        lines.append(" ".join(parts))
    if info["limit"] == "cap":
        lines.append("What to do: try a different image, or Retry.")
    else:
        lines.append("What to do: close programs you don't need, then Retry." + ALWAYS_SAFE_HINT)
    return "\n".join(lines)


def cast_cutout(img: Image.Image, roles: dict = None, memory: dict = None) -> Image.Image:
    """The background remover for anything that becomes (part of) a 3D model. Runs in its own process, which ends
    afterwards (so its memory is returned) and can't use more than CUTOUT_MEMORY_LIMIT.

    `roles` ({pid: role}) names Caster's own processes for the out-of-memory message. `memory`, if given, is filled
    with this cutout's numbers (peak_gb, lowest_free_gb, cap_gb), also when it fails."""
    from .engines.comfy import available_commit_gb, oom_kills, start_in_job
    with tempfile.TemporaryDirectory(prefix="caster-cutout-") as tmp:
        src, out = Path(tmp) / "in.png", Path(tmp) / "out.png"
        img.convert("RGB").save(src)
        kills_before = oom_kills()  # Linux: the kernel's out-of-memory kill count; None on Windows
        lowest = [available_commit_gb()]
        stop = threading.Event()

        def sample():
            while not stop.wait(MEMORY_SAMPLE_S):
                lowest[0] = min(lowest[0], available_commit_gb())

        proc, job = start_in_job(_child_command(CAST_REMOVER, src, out), memory_limit=CUTOUT_MEMORY_LIMIT,
                                 cwd=str(Path(__file__).resolve().parents[1]), stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        sampler = threading.Thread(target=sample, daemon=True, name="caster-cutout-memory")
        sampler.start()
        code = None
        try:
            code = proc.wait(timeout=CUTOUT_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            pass
        finally:
            stop.set()
            sampler.join(timeout=2)
            lowest[0] = min(lowest[0], available_commit_gb())
            peak = job.peak_process_commit()  # read before close(): the job's numbers go with it
            cap_signal = job.hit_memory_limit()
            job.close()  # kills the child if it is still running; it is in a job of its own
            if proc.poll() is None:
                proc.wait(timeout=30)  # let it finish dying so its files can be deleted
        numbers = {"peak_gb": _gb(peak), "lowest_free_gb": round(lowest[0], 1), "cap_gb": _gb(CUTOUT_MEMORY_LIMIT)}
        if memory is not None:
            memory.update(numbers)
        if code is None:
            raise RuntimeError(f"the background remover took longer than {CUTOUT_TIMEOUT_S} s and was stopped")
        err = Path(str(out) + ".err")
        if code < 0 and not err.is_file():
            # Linux only (a Windows exit code is never negative): a signal that Caster didn't send ended the remover
            # before it could write its error. That is what Linux does when the machine runs low, but the signal
            # alone doesn't prove it, so the kernel's kill count decides (the user's choice, 2026-11-16). The count
            # doesn't name the process it killed, hence "probably".
            kills_after = oom_kills()
            if kills_before is not None and kills_after is not None and kills_after > kills_before:
                info = {"kind": "cutout_memory", "limit": SYSTEM_LIMIT, "certain": False, **numbers, "request_mb": None,
                        "cap_signal": cap_signal, "users": memory_users(dict(roles or {}), peak),
                        "detail": f"killed by signal {-code}; out-of-memory kills went from {kills_before} to {kills_after}"}
                raise CutoutMemoryError(memory_message(info), info)
            raise RuntimeError(f"the background remover was killed (signal {-code})")
        if code != 0 or not out.is_file():
            detail =err.read_text(encoding="utf-8").strip().splitlines()[-1] if err.is_file() else f"exit code {code}"
            if cap_signal or any(s in detail for s in MEMORY_MARKERS):
                m = _REQUEST_RE.search(detail)
                request_b = int(m.group(1)) if m else None
                limit, certain = which_limit(cap_signal, peak, request_b, CUTOUT_MEMORY_LIMIT, lowest[0] * 2**30)
                info = {"kind": "cutout_memory", "limit": limit, "certain": certain, **numbers,
                        "request_mb": round(request_b / 1e6) if request_b else None, "cap_signal": cap_signal,
                        "detail": detail, "users": memory_users(dict(roles or {}), peak)}
                raise CutoutMemoryError(memory_message(info), info)
            raise RuntimeError(f"the background remover failed: {detail}")
        with Image.open(out) as result:
            result.load()
        return result


def own_roles(own_role: str) -> dict:
    """{pid: role} for a cutout started from a worker process: this process and the app that started it."""
    return {os.getpid(): own_role, os.getppid(): "app"}


def check_framing(rgba: Image.Image) -> dict:
    alpha = np.asarray(rgba.getchannel("A"))
    h, w = alpha.shape
    mask = alpha >= ALPHA_THRESHOLD
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return {"ok": False, "reason": "no clear object", "object_area": 0.0}
    left, right, top, bottom = xs.min(), w - 1 - xs.max(), ys.min(), h - 1 - ys.max()
    min_margin = min(left, right, top, bottom) / max(w, h)
    fill_w = (xs.max() - xs.min() + 1) / w
    fill_h = (ys.max() - ys.min() + 1) / h
    area = float(mask.mean())
    reasons = []
    if area < MIN_AREA_FRAC:
        reasons.append("no clear object")
    if min_margin < MIN_MARGIN_FRAC:
        reasons.append("touches edge")
    if fill_w > MAX_FILL_FRAC and fill_h > MAX_FILL_FRAC:
        reasons.append("fills frame (close-up)")
    return {
        "ok": not reasons,
        "reason": ", ".join(reasons) or "ok",
        "margins_px": {"left": int(left), "right": int(right), "top": int(top), "bottom": int(bottom)},
        "fill": {"w": round(float(fill_w), 3), "h": round(float(fill_h), 3)},
        "object_area": round(area, 3),
    }
