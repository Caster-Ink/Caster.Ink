"""The launcher of an installed Caster.Ink. The Start menu shortcut runs it with the private Python:

    <install folder>\\python\\pythonw.exe <install folder>\\launch.pyw

It reads current.txt (the version to start), sets CASTER_HOME to the install folder (so the library, models and
logs sit beside the version folders, see caster/machine.py data_root) and starts that version with the Python that
has the packages (env\\). It uses the standard library only: the private Python has no packages of its own.

If the packages aren't completely installed (setup was interrupted or had no internet), it says so in a message
box and starts nothing.
"""
import ctypes
import os
import subprocess
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent


def tell(text: str) -> None:
    ctypes.windll.user32.MessageBoxW(None, text, "Caster.Ink", 0x30)  # MB_ICONWARNING, an OK button


def main() -> int:
    try:
        version = (APP / "current.txt").read_text(encoding="utf-8").strip()
    except OSError:
        tell(f"Caster.Ink can't find {APP / 'current.txt'}.\n\nRun the Caster.Ink setup program again.")
        return 1
    code = APP / "versions" / version
    python = APP / "env" / "Scripts" / "pythonw.exe"
    if not (code / "caster").is_dir():
        tell(f"Caster.Ink {version} isn't in {code}.\n\nRun the Caster.Ink setup program again.")
        return 1
    if not python.is_file() or not (APP / "env" / ".complete").is_file():
        tell("Caster.Ink's Python packages aren't completely installed.\n\n"
             "Run the Caster.Ink setup program again, with the internet connected. It continues where it stopped.\n\n"
             f"Details: {APP / 'logs' / 'install.log'}")
        return 1
    env = dict(os.environ, CASTER_HOME=str(APP))
    subprocess.Popen([str(python), "-m", "caster", *sys.argv[1:]], cwd=str(code), env=env)
    return 0


if __name__ == "__main__":
    sys.exit(main())
