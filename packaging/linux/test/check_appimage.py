"""Step 4 of the AppImage plan: the built AppImage in a plain Ubuntu 22.04, without a GPU and without network access
to the model hosts. Run by packaging/linux/test/run.ps1 with the AppImage's own Python:

    <unpacked AppImage>/AppRun --caster-python check_appimage.py <unpacked AppImage>/AppRun REPORT.json

Each check starts the AppImage's AppRun as a separate process, the way a user's start would. Results go to
REPORT.json (and the screen). Every process this script starts, it stops; it stops nothing else.
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

APPRUN, REPORT = sys.argv[1], Path(sys.argv[2])
HOME = Path.home()
HERE = Path(__file__).resolve().parent
DRIVER = HERE.parents[2] / "tests" / "linux" / "window_driver.py"  # HERE is packaging/linux/test
report = {}


def save():
    REPORT.write_text(json.dumps(report, indent=1), encoding="utf-8")


def check(name):
    def wrap(fn):
        t = time.time()
        try:
            report[name] = fn()
        except Exception as e:  # one failed check doesn't stop the others
            report[name] = {"error": repr(e)}
        report[name] = {**report[name], "seconds": round(time.time() - t, 1)} if isinstance(report[name], dict) else report[name]
        print(f"\n=== {name}\n{json.dumps(report[name], indent=1)}", flush=True)
        save()
        return fn
    return wrap


def apprun(*args, env=None, **kw):
    return [APPRUN, *args], {**os.environ, **(env or {})}


def http(port, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method="POST" if body is not None else "GET",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def wait_up(port, proc, timeout=180):
    end = time.time() + timeout
    while time.time() < end:
        if proc.poll() is not None:
            raise RuntimeError(f"the app ended at start (exit code {proc.returncode})")
        try:
            return http(port, "/api/status")
        except OSError:
            time.sleep(0.5)
    raise RuntimeError(f"no answer on port {port} within {timeout} s")


APP_WORDS = ('run_module("caster"', "caster.download_worker", "caster.cutout_worker", "caster.worker", "_group_watch")


def app_procs():
    """pids of Caster's own processes: the app, its workers, its group watchers (not this script, not pid 1)."""
    return sorted({pid for w in APP_WORDS for pid in procs(w)})


def procs(word):
    """pids whose command line contains `word` (read from /proc; this container only). Leaves out pid 1 (the
    container's start command) and this script."""
    found = []
    for p in Path("/proc").iterdir():
        if p.name.isdigit() and int(p.name) not in (1, os.getpid()):
            try:
                cmd = (p / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
            except OSError:
                continue
            if word in cmd:
                found.append(int(p.name))
    return found


def start(name, *args):
    """Start AppRun with `args`; its output goes to a log file (a pipe nobody reads could fill up and stall it)."""
    log = Path("/tmp") / f"{name}.log"
    cmd, env = apprun(*args)
    proc = subprocess.Popen(cmd, env=env, stdout=open(log, "w"), stderr=subprocess.STDOUT)
    proc.log = log
    return proc


def tail(proc, n=1500):
    try:
        return proc.log.read_text(errors="replace")[-n:]
    except OSError:
        return ""


def stop(proc):
    proc.send_signal(signal.SIGTERM)
    try:
        return proc.wait(timeout=60)
    except subprocess.TimeoutExpired:
        proc.kill()
        return f"killed after 60 s (SIGTERM didn't end it)"


@check("imports: torch and both compiled extensions, and which libcudart is used")
def imports():
    code = ("import json, torch, custom_rasterizer_kernel, mesh_processor, custom_rasterizer\n"
            "maps = open('/proc/self/maps').read().split('\\n')\n"
            "cudart = sorted({l.split()[-1] for l in maps if 'libcudart' in l})\n"
            "print(json.dumps({'torch': torch.__version__, 'cuda_available': torch.cuda.is_available(),"
            " 'libcudart': cudart, 'kernel': custom_rasterizer_kernel.__file__}))\n")
    cmd, env = apprun("--caster-python", "-c", code)
    done = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=300)
    if done.returncode != 0:
        return {"ok": False, "exit": done.returncode, "stderr": done.stderr[-2000:]}
    out = json.loads(done.stdout.strip().splitlines()[-1])
    out["libcudart_inside_appimage"] = bool(out["libcudart"]) and all(p.startswith(str(Path(APPRUN).parent))
                                                                         for p in out["libcudart"])
    out["ok"] = out["libcudart_inside_appimage"]
    return out


@check("start: --fake --headless, the API answers")
def fake_start():
    proc = start("fake", "--fake", "--headless", "--port", "8761")
    t = time.time()
    status = wait_up(8761, proc)
    up = round(time.time() - t, 1)
    runs = http(8761, "/api/runs")
    setup = http(8761, "/api/setup/status")
    code = stop(proc)
    left = app_procs()
    return {"ok": setup == {"needed": False} and isinstance(runs, list) and not left, "seconds_to_answer": up,
            "status_keys": sorted(status)[:12], "runs": len(runs), "setup": setup, "exit_after_sigterm": code,
            "caster_processes_left": left, "output_tail": tail(proc)}


@check("first-run screen: real setup, models missing, download starts, pauses and resumes (no network to the hosts)")
def first_run():
    proc = start("real", "--headless", "--port", "8762")
    out = {}
    try:
        wait_up(8762, proc)
        s = http(8762, "/api/setup/status")
        out["needed"], out["models_dir"] = s["needed"], s["models_dir"]
        out["missing_gib"] = round(s["models"]["missing_bytes"] / 2**30, 2)
        out["refused_before_accept"] = None
        try:
            http(8762, "/api/setup/download", {"optional": []})
            out["refused_before_accept"] = False
        except urllib.error.HTTPError as e:
            out["refused_before_accept"] = e.code
        out["accepted"] = http(8762, "/api/setup/accept", {})["accepted"]
        rounds = []
        for n in (1, 2):
            started = http(8762, "/api/setup/download", {"optional": []})["download"]["state"]
            time.sleep(4)
            during = http(8762, "/api/setup/status")["download"]
            workers = procs("caster.download_worker")
            watchers = procs("_group_watch")
            paused = http(8762, "/api/setup/pause", {})["download"]["state"]
            time.sleep(1)
            rounds.append({"round": n, "state_after_start": started, "state_after_4s": during["state"],
                           "error": during.get("error"), "worker_pids_running": workers, "watcher_pids": watchers,
                           "state_after_pause": paused, "worker_pids_after_pause": procs("caster.download_worker")})
        out["rounds"] = rounds
        out["ok"] = (out["needed"] is True and out["refused_before_accept"] not in (None, False) and
                     all(r["state_after_4s"] == "running" and r["worker_pids_running"] and r["state_after_pause"] == "paused"
                         and not r["worker_pids_after_pause"] for r in rounds))
    finally:
        out["exit_after_sigterm"] = stop(proc)
        out["caster_processes_left"] = app_procs()
        out["output_tail"] = tail(proc, 2000)
    return out


def window(mode_settings):
    tmp = Path("/tmp/window-check") / ("desktop-bar" if mode_settings else "own-bar")
    shutil.rmtree(tmp, ignore_errors=True)
    # A copy two folders down: window_driver.py puts the folder two levels up first on the import path, and that must
    # not be a source checkout, so the AppImage's own caster is the one tested.
    drv = tmp / "a" / "b" / "window_driver.py"
    drv.parent.mkdir(parents=True)
    shutil.copy(DRIVER, drv)
    settings = tmp / "settings"
    settings.mkdir()
    if mode_settings:
        (settings / "settings.json").write_text(json.dumps(mode_settings), encoding="utf-8")
    cmd, env = apprun("--caster-python", str(drv), str(tmp / "result.json"), str(tmp / "library"),
                      env={"QT_QPA_PLATFORM": "offscreen", "CASTER_SETTINGS_DIR": str(settings)})
    done = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=240)
    result = json.loads((tmp / "result.json").read_text()) if (tmp / "result.json").is_file() else {}
    return {"exit": done.returncode, "result": result, "stderr_tail": done.stderr[-1500:] if done.returncode else ""}


@check("window, offscreen: Caster's own top bar")
def window_own():
    w = window(None)
    r = w["result"]
    w["ok"] = (w["exit"] == 0 and r.get("loaded") is True and r.get("frameless") is True and r.get("own_bar") is True
               and r.get("page_told_maximized") is True and r.get("switch_checked") is False)
    return w


@check("window, offscreen: the desktop's title bar (switch on)")
def window_desktop():
    w = window({"linux_system_title_bar": True})
    r = w["result"]
    w["ok"] = (w["exit"] == 0 and r.get("loaded") is True and r.get("frameless") is False and not r.get("own_bar")
               and r.get("switch_checked") is True)
    return w


@check("what was written in the home folder")
def home():
    files = sorted(str(p.relative_to(HOME)) for p in HOME.rglob("*") if p.is_file())
    allowed = ("Caster.Ink/", ".config/Caster.Ink/")
    # Accepted 2026-11-17 (the user's choice): the computer's own font and OpenGL libraries (fontconfig, Mesa; not
    # in the AppImage) keep caches in the standard cache folder, as for every desktop program.
    system_caches = (".cache/fontconfig/", ".cache/mesa_shader_cache/")
    outside = [f for f in files if not f.startswith(allowed + system_caches)
               and f not in (".bashrc", ".profile", ".bash_logout")]
    top = sorted({f.split("/")[0] + ("/" + f.split("/")[1] if f.startswith(".") and "/" in f else "") for f in files})
    return {"ok": not outside, "files": len(files), "top_level": top, "outside_the_two_folders": outside[:40]}


print("\n=== summary")
for name, r in report.items():
    print(f"{'OK  ' if isinstance(r, dict) and r.get('ok') else 'FAIL'}  {name}")
save()
