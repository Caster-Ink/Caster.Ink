"""The first-run screen's backend: the licences to accept, what the models folder lacks, and the download.

The screen shows when a required model from caster/models_manifest.json is missing (downloads.status). Nothing is
downloaded before the licences are accepted; the acceptance is stored in the machine settings
(machine.accept_licences). The download itself runs in its own process (downloads.Downloader).

Modes: "real" (the app), "fake" (--fake --fake-setup: the screen with a pretend download, for working on the UI),
"off" (--fake, and the tests: the screen never shows).

LICENCES is the text on the screen. Changing it means raising LICENCES_VERSION, which asks everyone again.
The wording was approved by the owner on 2026-11-16: don't change it without asking.
"""
import copy
import shutil
import time
from pathlib import Path

from . import config, desktop, downloads, machine

LICENCES_VERSION = 1
LICENCES = [
    {"id": "hunyuan",
     "title": "Tencent Hunyuan 3D 2.0 Community License",
     "covers": "Hunyuan3D-2mini, Hunyuan3D-2.0 and Hunyuan3D-2mv (shape and texture), and the Hunyuan3D code "
               "Caster.Ink runs them with",
     "points": [
         "It does not apply in the European Union, the United Kingdom or South Korea. Use there isn't licensed.",
         "It has more terms than this one. Read the full text before you use or share anything made with it.",
     ],
     "link": "https://huggingface.co/tencent/Hunyuan3D-2/blob/main/LICENSE"},
    {"id": "openrail",
     "title": "CreativeML Open RAIL++-M License",
     "covers": "SDXL base 1.0 and SDXL-Lightning (concept images)",
     "points": [
         "It lists uses that aren't allowed (its Attachment A).",
         "If you share the model, you must pass those restrictions on.",
     ],
     "link": "https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/blob/main/LICENSE.md"},
    {"id": "permissive",
     "title": "MIT License and Apache License 2.0",
     "covers": "SDXL VAE (fp16 fix) and BiRefNet-lite (MIT); u2net (Apache-2.0)",
     "points": ["Permissive licences: keep their copyright notices when you share the files."],
     "link": "https://github.com/danielgatis/rembg#models"},
]
ACCEPT_LINE = "I have read these licences and I agree to follow them."
_NOWHERE = Path(__file__).resolve().parent / "no-such-folder" / "models"  # fake mode: a models folder that isn't there
NOTE = ("Caster.Ink downloads these models from huggingface.co and github.com to this computer. They are not part "
        "of Caster.Ink and keep their own licences. Licences can change: each link shows the current text.")


class FakeDownloader:
    """Stands in for downloads.Downloader with --fake --fake-setup: counts up over `seconds`, fetches nothing."""

    def __init__(self, seconds: float):
        self.seconds = max(0.1, seconds)
        self.total = 0
        self._elapsed = 0.0
        self._since = None

    def _run_time(self) -> float:
        return self._elapsed + (time.monotonic() - self._since if self._since is not None else 0.0)

    def start(self, total: int) -> None:
        self.total = total
        if self._since is None and self._run_time() < self.seconds:
            self._since = time.monotonic()

    def running(self) -> bool:
        return self._since is not None and self._run_time() < self.seconds

    def pause(self) -> None:
        if self._since is not None:
            self._elapsed = min(self.seconds, self._run_time())
            self._since = None

    def done(self) -> bool:
        return self.total > 0 and self._run_time() >= self.seconds

    def status(self) -> dict:
        frac = min(1.0, self._run_time() / self.seconds)
        state = "done" if self.done() else "running" if self._since is not None else "paused" if self._elapsed else "idle"
        return {"state": state, "done_bytes": int(self.total * frac), "total_bytes": self.total,
                "file": None if state in ("idle", "done") else "pretend-model.safetensors", "error": None}

    def close(self) -> None:
        self._since = None


def free_bytes(path: Path):
    """Free space on the drive `path` is (or will be) on, or None when it can't be read."""
    for folder in [Path(path), *Path(path).parents]:
        if folder.exists():
            try:
                return shutil.disk_usage(folder).free
            except OSError:
                return None
    return None


class Setup:
    def __init__(self, mode: str = "off", fake_seconds: float = 20.0, work_dir: Path = None):
        if mode not in ("real", "fake", "off"):
            raise ValueError(f"unknown setup mode: {mode}")
        self.mode = mode
        self.optional = ()  # the optional models chosen on the screen
        work_dir = Path(work_dir) if work_dir else config.DATA / "runtime" / "download"
        self.downloader = FakeDownloader(fake_seconds) if mode == "fake" else downloads.Downloader(work_dir)

    def models_dir(self) -> Path:
        return machine.resolve().models_dir  # the stored one: a folder just chosen on this screen counts at once

    def _models(self, optional) -> dict:
        if self.mode != "fake":
            return downloads.status(self.models_dir(), optional)
        s = copy.deepcopy(downloads.status(_NOWHERE, optional))  # a folder that isn't there: everything is missing
        s["models_dir"] = str(self.models_dir())
        if self.downloader.done():
            s["ready"], s["missing_bytes"] = True, 0
            for m in s["models"]:
                if not m["optional"] or m["id"] in optional:
                    m.update(missing_bytes=0, missing_files=[], complete=True)
        return s

    def describe(self) -> dict:
        if self.mode == "off":
            return {"needed": False}
        models = self._models(self.optional)
        required_ready = models["ready"] if not self.optional else self._models(())["ready"]
        accepted = machine.licences_accepted() or {}
        models_dir = self.models_dir()
        return {
            "needed": not required_ready,
            "fake": self.mode == "fake",
            "accepted": accepted.get("version") == LICENCES_VERSION,
            "accepted_at": accepted.get("at") if accepted.get("version") == LICENCES_VERSION else None,
            "licences": LICENCES, "accept_line": ACCEPT_LINE, "note": NOTE,
            "models_dir": str(models_dir),
            "restart_needed": self.mode == "real" and Path(models_dir) != Path(config.MODELS),
            "free_bytes": free_bytes(models_dir),
            "optional": list(self.optional),
            "models": models,
            "download": self.downloader.status(),
        }

    def accept(self) -> dict:
        self._on()
        machine.accept_licences(LICENCES_VERSION)
        return self.describe()

    def start(self, optional=()) -> dict:
        """Start the download, or continue a paused or failed one. Refused before the licences are accepted."""
        self._on()
        if (machine.licences_accepted() or {}).get("version") != LICENCES_VERSION:
            raise ValueError("Accept the licences first.")
        optional = tuple(optional or ())
        downloads.wanted(optional)  # refuses an id that isn't an optional model
        models = self._models(optional)
        free = free_bytes(self.models_dir())
        if self.mode == "real" and free is not None and free < models["missing_bytes"]:
            raise ValueError(f"Not enough free space for the models folder: {_gb(free)} GB free, "
                             f"{_gb(models['missing_bytes'])} GB still to download. Free some space or choose "
                             f"another folder.")
        self.optional = optional
        if self.mode == "fake":
            self.downloader.start(models["bytes"])
        else:
            self.downloader.start(self.models_dir(), optional)
        return self.describe()

    def pause(self) -> dict:
        self._on()
        self.downloader.pause()
        return self.describe()

    def open_licence(self, licence_id: str) -> str:
        """Open one licence's page in the default browser. Only the addresses in LICENCES can be opened."""
        for licence in LICENCES:
            if licence["id"] == licence_id:
                desktop.open_path(licence["link"])
                return licence["link"]
        raise ValueError(f"no licence called {licence_id}")

    def _on(self) -> None:
        if self.mode == "off":
            raise ValueError("The first-run screen is switched off in this mode.")

    def close(self) -> None:
        self.downloader.close()


def _gb(n: int) -> str:
    return f"{n / 2**30:.1f}"
