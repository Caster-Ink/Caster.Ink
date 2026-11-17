"""Make packaging/linux/requirements-linux.lock from the Windows lock (installer/requirements.lock).

    python packaging/linux/make_linux_lock.py [path to uv]

Same versions as the Windows installer (the user's answer C13, 2026-11-17): every pin of the Windows lock is kept,
except the packages that exist for Windows only, and the Qt window packages are added at the versions the Linux
window was tested with (tests/test_window_qt.py, in the tests/linux image). uv then works out the Linux files and
their hashes, and adds what Linux needs on top (torch's nvidia-* libraries, triton, ...). Run on any computer with
uv; it reads the package indexes (no packages are downloaded).

Checked afterwards: every package in both locks has the same version (tests/test_linux_lock.py checks it again).
"""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WINDOWS_LOCK = ROOT / "installer" / "requirements.lock"
LINUX_LOCK = HERE / "requirements-linux.lock"

# Windows only: pythonnet (the Edge window) and clr-loader (pythonnet's loader); msvc-runtime has Windows files only;
# pyreadline3 is the Windows stand-in for readline.
WINDOWS_ONLY = {"pythonnet", "clr-loader", "msvc-runtime", "pyreadline3"}
# Asked for by a package on Linux only, left out (the user's choice, 2026-11-17): huggingface_hub wants hf-xet on
# x86_64; Windows ("AMD64") never gets it, so without it huggingface_hub downloads by plain HTTP on both systems.
LEAVE_OUT = {"hf-xet"}
# In the Windows lock but left out on Linux (the user's choice, 2026-11-17): opencv-python and opencv-python-headless
# both install the same cv2 folder, so whichever is written last wins, and that differed between two builds (one
# AppImage build then failed: the window variant needs libxcb). Linux keeps only the headless one, same version.
LINUX_LEFT_OUT = {"opencv-python"}
# The Linux window (pyproject.toml's Linux lines), at the versions tests/test_window_qt.py ran with.
LINUX_ONLY = {"pyqt6": "6.12.1", "pyqt6-qt6": "6.12.0", "pyqt6-sip": "13.13.1", "pyqt6-webengine": "6.140.1",
              "pyqt6-webengine-qt6": "6.140.0", "qtpy": "2.4.3"}
# Ubuntu 22.04 (answer C4) has glibc 2.35: no file may need a newer one.
PLATFORM = "x86_64-manylinux_2_35"
INDEXES = ["--index-url", "https://pypi.org/simple", "--extra-index-url", "https://download.pytorch.org/whl/cu124",
           "--index-strategy", "unsafe-best-match"]

PIN = re.compile(r"^([A-Za-z0-9_.\-]+)==([^\s\\;]+)", re.M)


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def pins(text: str) -> dict:
    """{normalized name: version} of a lock file's text."""
    return {norm(n): v for n, v in PIN.findall(text)}


def wanted(windows: dict) -> dict:
    out = {n: v for n, v in windows.items() if n not in WINDOWS_ONLY | LINUX_LEFT_OUT}
    out.update(LINUX_ONLY)
    return out


def compare(windows: dict, linux: dict) -> list:
    """Problems: a shared package with another version, a Windows-only package present, a Linux-only one missing."""
    problems = [f"{n}: Windows {v}, Linux {linux[n]}" for n, v in windows.items() if n in linux and linux[n] != v]
    problems += [f"{n}: Windows only, but in the Linux lock" for n in WINDOWS_ONLY if n in linux]
    problems += [f"{n}: left out on purpose, but in the Linux lock" for n in LEAVE_OUT | LINUX_LEFT_OUT if n in linux]
    problems += [f"{n}: missing from the Linux lock" for n in wanted(windows) if n not in linux]
    problems += [f"{n}: {linux.get(n)} instead of the tested {v}" for n, v in LINUX_ONLY.items()
                 if n in linux and linux[n] != v]
    return problems


def main(argv) -> int:
    uv = argv[1] if len(argv) > 1 else "uv"
    windows = pins(WINDOWS_LOCK.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        inp = Path(tmp) / "in.txt"
        inp.write_text("".join(f"{n}=={v}\n" for n, v in sorted(wanted(windows).items())), encoding="utf-8")
        cmd = [uv, "pip", "compile", str(inp), "--python-version", "3.10", "--python-platform", PLATFORM,
               # --no-annotate: no "# via" lines; they named the temporary input file by its full path, which holds
               # the user's folder name (found in a published lock on 2026-11-17).
               "--generate-hashes", "--emit-index-url", "--no-header", "--no-annotate", "--system-certs", *INDEXES,
               *[a for n in sorted(LEAVE_OUT | LINUX_LEFT_OUT) for a in ("--no-emit-package", n)],
               "-o", str(Path(tmp) / "out.txt")]
        done = subprocess.run(cmd, capture_output=True, text=True)
        if done.returncode != 0:
            print(done.stderr)
            return done.returncode
        body = (Path(tmp) / "out.txt").read_text(encoding="utf-8")
    header = ("# Linux packages of the Caster.Ink AppImage, made by packaging/linux/make_linux_lock.py from\n"
              "# installer/requirements.lock (same versions; Windows-only packages, hf-xet and opencv-python left\n"
              "# out, opencv-python-headless kept; the Qt window added).\n"
              f"# Platform {PLATFORM}, Python 3.10. Installed by packaging/linux/build.sh with --no-deps.\n")
    LINUX_LOCK.write_text(header + body, encoding="utf-8", newline="\n")
    linux = pins(body)
    added = sorted(set(linux) - set(windows))
    print(f"{len(linux)} packages; added for Linux: {', '.join(f'{n}=={linux[n]}' for n in added)}")
    problems = compare(windows, linux)
    for p in problems:
        print("PROBLEM:", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
