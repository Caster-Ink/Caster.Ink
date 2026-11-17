"""Machine settings: where this computer keeps the library, the model weights and ComfyUI.

They live in %APPDATA%\\Caster.Ink\\settings.json, outside the app folder and outside the library, so the library
folder itself can be one of them. CASTER_SETTINGS_DIR replaces that folder (the tests use it, so they never touch
the real file). The main process writes the file on first launch (ensure_file); a missing or broken file reads as
all defaults.

Linux (decided 2026-11-16): the file is in $XDG_CONFIG_HOME/Caster.Ink, or ~/.config/Caster.Ink when that variable
isn't set. ComfyUI isn't looked for there (the Comfy Desktop lookups are Windows layouts): its folder is chosen in
Settings, and its Python then defaults to .venv/bin/python inside it, or venv/bin/python when only that exists.

A value is either "default" or a full path. "default" is worked out each time it is read, so a default library
keeps following the app folder (in an installed copy: the install folder, see data_root) until someone picks
another one in Settings. Only comfy_model_paths_file may also
be "" (don't pass a model-paths file to ComfyUI).

Library settings (remembered switches, export folder, export height) are a different thing: they stay in
library\\settings.json and move with the library.
"""
import json
import os
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

APP_DIR_NAME = "Caster.Ink"
FILE_NAME = "settings.json"
DEFAULT = "default"
VERSION = 1

PATH_KEYS = ("library_dir", "models_dir", "comfy_dir", "comfy_python", "comfy_models_dir", "comfy_model_paths_file")
OPTIONAL_KEYS = ("comfy_model_paths_file",)  # may be "" = not used
# Memory (Settings page, 2026-11-16): Safe mode keeps a cast's cutout apart from the loaded 3D models (service.py).
# safe_mode_always: every cast uses it from the start. auto_safe_retry: which casts retry in Safe mode by themselves
# after running out of memory: "batches" (made by Add batch) or "all" (batches and single casts).
MEMORY_DEFAULTS = {"safe_mode_always": False, "auto_safe_retry": "batches"}
AUTO_SAFE_RETRY = ("batches", "all")
# Window (Linux only, 2026-11-16): true = the desktop's own title bar instead of Caster's top bar, for a desktop where
# the frameless window misbehaves. Read when the window is made, so a change applies at the next start. On Windows
# this setting doesn't exist: it is not written to the file, not read, and saving it is refused.
WINDOW_DEFAULTS = {"linux_system_title_bar": False}
# First run (2026-11-16): which version of the licence text was accepted before the model download, and when
# ({"version": 1, "at": "2026-11-16T20:15:00"}). Not in a fresh file: the key appears when the licences are accepted.
LICENCES_KEY = "licences_accepted"

_ROOT = Path(__file__).resolve().parents[1]  # the app folder (config.ROOT; not imported to keep this module standalone)
_lock = threading.Lock()
_LINUX = sys.platform.startswith("linux")  # the tests set this to check the Linux paths on Windows too


def settings_dir() -> Path:
    override = os.environ.get("CASTER_SETTINGS_DIR")
    if override:
        return Path(override)
    if _LINUX:
        return Path(os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")) / APP_DIR_NAME
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / APP_DIR_NAME


def settings_file() -> Path:
    return settings_dir() / FILE_NAME


def value_defaults() -> dict:
    """The settings that are values, not paths, with their defaults: memory on both systems, the window on Linux."""
    return {**MEMORY_DEFAULTS, **(WINDOW_DEFAULTS if _LINUX else {})}


def blank() -> dict:
    """What the first launch writes: every path at its default, and the memory settings at theirs."""
    return {"version": VERSION, **{k: DEFAULT for k in PATH_KEYS}, **value_defaults()}


def _clean_memory(key, value):
    """A memory (or, on Linux, window) setting's value, checked. Raises ValueError for a wrong one."""
    if key in ("safe_mode_always", "linux_system_title_bar"):
        if not isinstance(value, bool):
            raise ValueError(f"{key} must be true or false")
    elif value not in AUTO_SAFE_RETRY:
        raise ValueError(f"auto_safe_retry must be one of: {', '.join(AUTO_SAFE_RETRY)}")
    return value


def load() -> dict:
    """The stored values, with "default" for anything missing, empty or unreadable. Never raises."""
    data = blank()
    try:
        raw = json.loads(settings_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return data
    if not isinstance(raw, dict):
        return data
    for key in PATH_KEYS:
        value = raw.get(key)
        if not isinstance(value, str):
            continue
        value = value.strip()
        if value == "" and key not in OPTIONAL_KEYS:
            continue
        data[key] = value
    for key in value_defaults():
        try:
            data[key] = _clean_memory(key, raw[key])
        except (KeyError, ValueError):
            pass  # missing or broken: the default stays
    accepted = raw.get(LICENCES_KEY)
    if isinstance(accepted, dict) and isinstance(accepted.get("version"), int):
        data[LICENCES_KEY] = {"version": accepted["version"], "at": str(accepted.get("at") or "")}
    return data


def licences_accepted():
    """{"version", "at"} of the accepted licence text, or None when nothing was accepted on this computer."""
    return load().get(LICENCES_KEY)


def accept_licences(version: int) -> dict:
    """Record that this version of the licence text was accepted now. Returns what was stored."""
    import time
    with _lock:
        data = load()
        data[LICENCES_KEY] = {"version": int(version), "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        _write(data)
        return data[LICENCES_KEY]


def memory_settings() -> dict:
    data = load()
    return {k: data[k] for k in MEMORY_DEFAULTS}


def window_settings() -> dict:
    """Linux: what is stored. Windows: always the defaults (the setting doesn't exist there)."""
    data = load()
    return {k: data.get(k, default) for k, default in WINDOW_DEFAULTS.items()}


def ensure_file() -> bool:
    """First launch: write the file with every value at "default". Returns True when it was created."""
    path = settings_file()
    if path.is_file():
        return False
    with _lock:
        if path.is_file():
            return False
        _write(blank())
        return True


def save(**changes) -> dict:
    """Store new values (a full path, "default", or "" where allowed; a memory setting's own value) and return
    everything stored."""
    values = value_defaults()
    unknown = set(changes) - set(PATH_KEYS) - set(values)
    if unknown:
        raise ValueError(f"unknown machine setting: {', '.join(sorted(unknown))}")
    with _lock:
        data = load()
        for key, value in changes.items():
            if key in values:
                data[key] = _clean_memory(key, value)
                continue
            value = (value or "").strip() if isinstance(value, str) else value
            if value is None or (value == "" and key not in OPTIONAL_KEYS):
                value = DEFAULT
            if not isinstance(value, str):
                raise ValueError(f"{key} must be a folder or file path")
            data[key] = value
        _write(data)
        return data


def _write(data: dict) -> None:
    path = settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)  # atomic on the same drive: a crash leaves the old file or the new one, never half


# ---- defaults -----------------------------------------------------------------------------------

def data_root() -> Path:
    """The folder that holds the default library, models, logs and ComfyUI runtime folders.

    A git checkout: the app folder, as before. An installed copy (2026-11-16): its launcher sets CASTER_HOME to the
    install folder, so these folders sit beside the version folders and replacing a version never touches them."""
    home = (os.environ.get("CASTER_HOME") or "").strip()
    return Path(home) if home else _ROOT


def default_library() -> Path:
    return data_root() / "library"


def default_models() -> Path:
    return data_root() / "models"


def comfy_desktop_dir() -> Path:
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "Comfy-Desktop"


def detect_comfy_dir() -> Optional[Path]:
    """A Comfy Desktop install, when exactly one has a ComfyUI\\main.py. Several or none: no guess. Linux: never a
    guess."""
    if _LINUX:
        return None
    installs = comfy_desktop_dir() / "ComfyUI-Installs"
    try:
        found = sorted(d / "ComfyUI" for d in installs.iterdir() if (d / "ComfyUI" / "main.py").is_file())
    except OSError:
        return None
    return found[0] if len(found) == 1 else None


def _is_comfy_desktop(comfy_dir: Path) -> bool:
    if _LINUX:
        return False
    try:
        Path(comfy_dir).resolve().relative_to(comfy_desktop_dir().resolve())
        return True
    except ValueError:
        return False


def default_comfy_python(comfy_dir: Optional[Path]) -> Optional[Path]:
    """Comfy Desktop and manual installs keep a .venv inside ComfyUI; the portable build has python_embeded next to it."""
    if comfy_dir is None:
        return None
    if _LINUX:
        venv, plain = comfy_dir / ".venv" / "bin" / "python", comfy_dir / "venv" / "bin" / "python"
        return plain if not venv.is_file() and plain.is_file() else venv
    venv = comfy_dir / ".venv" / "Scripts" / "python.exe"
    portable = comfy_dir.parent / "python_embeded" / "python.exe"
    if not venv.is_file() and portable.is_file():
        return portable
    return venv


def default_comfy_models(comfy_dir: Optional[Path]) -> Optional[Path]:
    if comfy_dir is None:
        return None
    shared = comfy_desktop_dir() / "ComfyUI-Shared" / "models"
    if _is_comfy_desktop(comfy_dir) and shared.is_dir():
        return shared
    return comfy_dir / "models"


def default_comfy_model_paths(comfy_dir: Optional[Path]) -> Optional[Path]:
    """The model-paths file Comfy Desktop generates (its name contains an install id). Other installs: none."""
    if comfy_dir is None or not _is_comfy_desktop(comfy_dir):
        return None
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    found = sorted((Path(appdata) / "Comfy Desktop" / "instance-model-paths").glob("*.yaml"))
    return found[0] if found else None


# ---- resolved values ----------------------------------------------------------------------------

@dataclass(frozen=True)
class Resolved:
    library_dir: Path
    models_dir: Path
    comfy_dir: Optional[Path]           # the folder that holds ComfyUI's main.py
    comfy_python: Optional[Path]
    comfy_models_dir: Optional[Path]
    comfy_model_paths_file: Optional[Path]


def resolve(data: Optional[dict] = None) -> Resolved:
    """Turn stored values into paths, working out each "default" now."""
    data = load() if data is None else data

    def pick(key, default):
        value = data.get(key, DEFAULT)
        if value == DEFAULT:
            return default() if callable(default) else default
        if value == "":
            return None
        return Path(value)

    comfy_dir = pick("comfy_dir", detect_comfy_dir)
    return Resolved(
        library_dir=pick("library_dir", default_library),
        models_dir=pick("models_dir", default_models),
        comfy_dir=comfy_dir,
        comfy_python=pick("comfy_python", lambda: default_comfy_python(comfy_dir)),
        comfy_models_dir=pick("comfy_models_dir", lambda: default_comfy_models(comfy_dir)),
        comfy_model_paths_file=pick("comfy_model_paths_file", lambda: default_comfy_model_paths(comfy_dir)),
    )
