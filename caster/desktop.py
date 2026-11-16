"""Hand a folder, a file or a web link to the desktop: Windows itself, or xdg-open on Linux.

Linux (decided 2026-11-16): "reveal" opens the folder that holds the file, without selecting the file. Checked with a
stand-in xdg-open only, not yet on a real Linux desktop.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

_WINDOWS = sys.platform == "win32"


def open_path(target) -> None:
    """Open a folder (in the file manager), a file (in its default program) or a URL (in the default browser)."""
    if _WINDOWS:
        os.startfile(target)
        return
    opener = shutil.which("xdg-open")
    if opener is None:
        raise ValueError(f"xdg-open wasn't found, so Caster can't open {target}. Install xdg-utils, or open it yourself.")
    # Not waited for: xdg-open can stay alive as long as the program it started.
    subprocess.Popen([opener, str(target)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def reveal(path) -> None:
    """Show a file in the file manager: selected in File Explorer on Windows, its folder opened on Linux."""
    if _WINDOWS:
        subprocess.run(["explorer", f"/select,{path}"], check=False)
        return
    open_path(Path(path).parent)
