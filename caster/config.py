"""Paths and process-wide environment setup."""
import os
import sys
import time
from pathlib import Path

from . import machine

ROOT = Path(__file__).resolve().parents[1]  # the code: a git checkout, or an installed copy's versions\<n> folder
# Where logs and the ComfyUI runtime folder go. A git checkout: ROOT. An installed copy: the install folder
# (CASTER_HOME, set by the launcher), beside the version folders. Read once per process.
DATA = machine.data_root()
VENDOR_HUNYUAN = ROOT / "vendor" / "Hunyuan3D-2GP"
# Read once per process from the machine settings (%APPDATA%\Caster.Ink): a change takes effect at the next start.
MODELS = machine.resolve().models_dir
UI_DIR = Path(__file__).resolve().parent / "ui"
ICON = ROOT / "branding" / "logo" / "caster.ico"

# ComfyUI, used read-only through a private instance. Its settings, input and output stay untouched (see
# engines/comfy.py). Where it is comes from the machine settings: see comfy_paths().
COMFY_RUNTIME = DATA / "runtime" / "comfy"
LOG_DIR = DATA / "logs"
# An installed copy has no git: the build script writes this file ("version=0.1.0" and "commit=abc1234" lines).
VERSION_FILE = ROOT / "VERSION"
LOG_FILE = LOG_DIR / "caster.log"
LOG_ROTATE_BYTES = 5 * 1024 * 1024

_done = False


def library_dir() -> Path:
    """The library folder from the machine settings, read now (Settings can change it while Caster runs)."""
    return machine.resolve().library_dir


def comfy_paths() -> machine.Resolved:
    """ComfyUI's folder, Python, models folder and model-paths file, read now, so a change made in Settings
    applies to the next Extra views or Solid windows job. Any of the ComfyUI paths may be None (not found)."""
    return machine.resolve()


def ensure_streams(process_name: str, rotate: bool = False) -> None:
    """Give a console-less process (started with pythonw.exe, e.g. from the desktop shortcut) somewhere to write.

    Under pythonw, sys.stdout and sys.stderr are None, and uvicorn crashes on `sys.stdout.isatty()` (seen
    2026-11-07). When either is missing, both go to logs\\caster.log (appended, line-buffered). With a console
    nothing changes. `rotate=True` (main process only) renames a log over 5 MB to caster.old.log first.
    """
    if sys.stdout is not None and sys.stderr is not None:
        return
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    if rotate:
        try:
            if LOG_FILE.stat().st_size > LOG_ROTATE_BYTES:
                os.replace(LOG_FILE, LOG_DIR / "caster.old.log")
        except OSError:
            pass  # no log yet, or the old one is open somewhere: keep appending
    f = open(LOG_FILE, "a", encoding="utf-8", errors="replace", buffering=1)
    f.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} {process_name} pid {os.getpid()} ===\n")
    if sys.stdout is None:
        sys.stdout = f
    if sys.stderr is None:
        sys.stderr = f


def setup_env() -> None:
    """Call once per process before importing Hugging Face, diffusers or rembg.

    - Model caches live in the models folder from the machine settings (default: models\\ in the app folder),
      not the user profile.
    - Offline by default: all weights are already downloaded, so no network calls are made.
      Set CASTER_ONLINE=1 to allow downloads.
    - This network intercepts HTTPS, so Python must trust the Windows certificate store (truststore).
    """
    global _done
    if _done:
        return
    os.environ.setdefault("HF_HOME", str(MODELS / "hf"))
    os.environ.setdefault("U2NET_HOME", str(MODELS / "u2net"))
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    if os.environ.get("CASTER_ONLINE") != "1":
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
    try:
        import truststore
        truststore.inject_into_ssl()
    except ImportError:
        pass
    _done = True
