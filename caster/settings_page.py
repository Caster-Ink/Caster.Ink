"""The Settings page's backend: what the machine settings are, whether each one works, and saving changes.

Library folder: applies at once (Service.switch_library), refused while jobs are queued or running.
Models folder: saved, applies at the next start (HF_HOME is set once per process, see config.setup_env).
ComfyUI: saved, applies to the next Extra views or Solid windows job (config.comfy_paths reads the file each time).
"""
import uuid
from pathlib import Path

from . import config, desktop, machine

# What the models folder should hold. Hugging Face models download on first use with CASTER_ONLINE=1; the two
# background removers (u2net/) are downloaded by rembg on first use (see framing.py).
MODEL_FOLDERS = (
    "hf/hub/models--stabilityai--stable-diffusion-xl-base-1.0",
    "hf/hub/models--ByteDance--SDXL-Lightning",
    "hf/hub/models--madebyollin--sdxl-vae-fp16-fix",
    "hf/hub/models--tencent--Hunyuan3D-2mini",
    "hf/hub/models--tencent--Hunyuan3D-2",
    "hf/hub/models--tencent--Hunyuan3D-2mv",
    "u2net/u2net.onnx",
    "u2net/birefnet-general-lite.onnx",
)
FOLDER_KEYS = ("library_dir", "models_dir", "comfy_dir", "comfy_models_dir")
FILE_KEYS = ("comfy_python", "comfy_model_paths_file")


def _s(p):
    return None if p is None else str(p)


def _defaults() -> dict:
    """Each path's default as it works out right now (shown next to "Use default")."""
    blank = machine.resolve(machine.blank())
    return {k: _s(getattr(blank, k)) for k in machine.PATH_KEYS}


def library_problem(path: Path) -> str:
    if not path.is_absolute():
        return "use a full path, starting with a drive letter"
    if path.exists() and not path.is_dir():
        return "that's a file, not a folder"
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".caster-write-test-{uuid.uuid4().hex}"
        probe.write_bytes(b"")
        probe.unlink()
    except OSError as e:
        return f"Caster.Ink can't write there ({e.strerror or e})"
    return ""


def models_missing(path: Path) -> list:
    return [name for name in MODEL_FOLDERS if not (path / name).exists()]


def describe(service) -> dict:
    from .engines import qwen
    stored = machine.load()
    resolved = machine.resolve(stored)
    models_next = resolved.models_dir
    # Linux only: the switch to the desktop's own title bar. On Windows there is no "window" entry at all, and the
    # page keeps that section hidden.
    window = {"window": machine.window_settings()} if machine._LINUX else {}
    return {
        **window,
        "file": str(machine.settings_file()),
        "stored": stored,
        "resolved": {k: _s(getattr(resolved, k)) for k in machine.PATH_KEYS},
        "defaults": _defaults(),
        "library": {"in_use": str(service.lib.root), "busy": service.library_busy()},
        "models": {"in_use": str(config.MODELS), "missing": models_missing(models_next),
                   "restart_needed": Path(models_next) != Path(config.MODELS)},
        "comfy": {"problems": qwen.comfy_problems(resolved)},
        "log_file": str(config.LOG_FILE),
        "memory": machine.memory_settings(),
    }


def apply(service, changes: dict) -> dict:
    """Save the given settings. The library is switched first, so a refused switch saves nothing."""
    values = machine.value_defaults()  # memory settings, and on Linux the window switch
    unknown = set(changes) - set(machine.PATH_KEYS) - set(values)
    if unknown:
        raise ValueError(f"unknown setting: {', '.join(sorted(unknown))}")
    memory = {k: v for k, v in changes.items() if k in values}
    changes = {k: v for k, v in changes.items() if k not in values}
    if memory:
        # checked by machine._clean_memory; memory applies to the next cast or failure, the window at the next start
        machine.save(**memory)
    clean = {}
    for key, value in changes.items():
        value = (value or "").strip().strip('"') if isinstance(value, str) else value
        if not isinstance(value, str):
            raise ValueError(f"{key} must be a path, or \"default\"")
        if value and value != machine.DEFAULT and not Path(value).is_absolute():
            raise ValueError("use a full path, starting with a drive letter")
        clean[key] = value or (machine.DEFAULT if key not in machine.OPTIONAL_KEYS else "")

    if "library_dir" in clean:
        target = machine.resolve({**machine.load(), "library_dir": clean["library_dir"]}).library_dir
        if Path(target).resolve() != Path(service.lib.root).resolve():
            busy = service.library_busy()
            if busy:  # checked before library_problem, which creates the folder
                raise ValueError(f"The library can't change now: {busy}.")
            problem = library_problem(Path(target))
            if problem:
                raise ValueError(f"Can't use that library folder: {problem}.")
            service.switch_library(target)
    if "models_dir" in clean and clean["models_dir"] != machine.DEFAULT:
        if not Path(clean["models_dir"]).is_dir():
            raise ValueError("That models folder doesn't exist.")
    machine.save(**clean)
    return describe(service)


def open_path(service, what: str) -> str:
    """Open the library folder in use, the log file or the settings file's folder in Windows (on Linux: through
    xdg-open)."""
    if what == "library":
        path = service.lib.root
    elif what == "log":
        path = config.LOG_FILE if config.LOG_FILE.is_file() else config.LOG_DIR
    elif what == "settings":
        path = machine.settings_dir()
    else:
        raise ValueError(f"nothing to open called {what}")
    if not Path(path).exists():
        raise ValueError(f"{path} doesn't exist yet")
    desktop.open_path(path)  # Explorer (on Linux: the file manager) for a folder, the default app for a file
    return str(path)
