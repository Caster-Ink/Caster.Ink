"""Install Caster.Ink's Python packages into <install folder>\\env. The setup program runs this once the files are
copied; running it again continues or repairs (uv skips what is already there).

    <install folder>\\python\\python.exe install_packages.py <install folder>

Standard library only. It uses the bundled uv to
  1. make env\\ from the private Python,
  2. install the exact versions in the version folder's requirements.lock (torch from the CUDA 12.4 index),
  3. install the two prebuilt Hunyuan3D modules from the version folder's wheels\\.
Everything uv prints goes to logs\\install.log; the latest line is also in logs\\install-status.txt, which the
setup program shows. At the end it writes env\\.complete (the launcher looks for it) or logs\\install-failed.txt.
"""
import hashlib
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

TORCH_INDEX = "https://download.pytorch.org/whl/cu124"


def main(argv) -> int:
    app = Path(argv[1]).resolve()
    logs = app / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    log_file, status_file, failed = logs / "install.log", logs / "install-status.txt", logs / "install-failed.txt"
    complete = app / "env" / ".complete"
    for old in (failed, complete):
        old.unlink(missing_ok=True)

    def status(line: str) -> None:
        tmp = status_file.with_name(status_file.name + ".tmp")
        tmp.write_text(line[:200], encoding="utf-8")
        try:
            os.replace(tmp, status_file)
        except OSError:
            pass  # the setup program is reading it right now: the next line gets through

    with open(log_file, "a", encoding="utf-8", errors="replace", buffering=1) as log:
        def say(line: str) -> None:
            log.write(line + "\n")
            status(line)

        def run(what: str, args: list) -> None:
            say(f"== {what}")
            log.write("   " + " ".join(args) + "\n")
            proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                    encoding="utf-8", errors="replace", env=env,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            for line in proc.stdout:
                line = line.strip()
                if line:
                    say(line)
            if proc.wait() != 0:
                raise RuntimeError(f"{what} failed (exit code {proc.returncode})")

        try:
            say(f"=== {time.strftime('%Y-%m-%d %H:%M:%S')} installing packages into {app / 'env'}")
            version = (app / "current.txt").read_text(encoding="utf-8").strip()
            code = app / "versions" / version
            lock = code / "requirements.lock"
            uv = str(app / "uv" / "uv.exe")
            private_python = str(app / "python" / "python.exe")
            env_python = str(app / "env" / "Scripts" / "python.exe")
            # uv keeps its downloads in the install folder, never fetches a Python of its own, and trusts the
            # system's certificates (networks that inspect HTTPS).
            env = dict(os.environ, UV_CACHE_DIR=str(app / "uv-cache"), UV_PYTHON_DOWNLOADS="never",
                       UV_NO_PROGRESS="1", UV_NO_CONFIG="1")
            env.pop("VIRTUAL_ENV", None)
            run("Making the Python environment",
                [uv, "venv", "--python", private_python, "--allow-existing", str(app / "env")])
            run("Downloading and installing the Python packages (about 3.2 GB)",
                # --no-deps: the lock file lists every package of the tested environment, so nothing else is added
                [uv, "pip", "install", "--python", env_python, "--system-certs", "--require-hashes", "--no-deps",
                 "-r", str(lock), "--extra-index-url", TORCH_INDEX, "--index-strategy", "unsafe-best-match"])
            wheels = sorted(str(w) for w in (code / "wheels").glob("*.whl"))
            run("Installing the Hunyuan3D modules",
                [uv, "pip", "install", "--python", env_python, "--system-certs", "--no-deps", "--reinstall", *wheels])
            complete.write_text(hashlib.sha256(lock.read_bytes()).hexdigest(), encoding="utf-8")
            # uv's cache isn't needed once env\ is complete. Removing it here (with the long-path prefix) also
            # keeps the uninstaller from leaving its deepest files behind in a long install folder (seen
            # 2026-11-16: 22 files with paths over 260 characters stayed).
            say("== Removing the download cache")
            shutil.rmtree("\\\\?\\" + str(app / "uv-cache"), ignore_errors=True)
            say("Done.")
            return 0
        except Exception as e:  # noqa: BLE001  (whatever went wrong, the setup program must hear about it)
            say(f"FAILED: {e}")
            failed.write_text(f"{e}\nDetails: {log_file}\n", encoding="utf-8")
            return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
