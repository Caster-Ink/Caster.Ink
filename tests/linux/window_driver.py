"""Starts the real desktop window with fake engines, looks at it from the inside, writes what it saw as JSON, and
closes it. Run by tests/test_window_qt.py as a process of its own, in the Docker container, without a screen
(QT_QPA_PLATFORM=offscreen).

    python window_driver.py RESULT.json LIBRARY_DIR

It ends by itself: a hard limit of 150 s, whatever happens.
"""
import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

LIMIT_S = 150
out, library = Path(sys.argv[1]), sys.argv[2]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

limit = threading.Timer(LIMIT_S, lambda: os._exit(3))
limit.daemon = True
limit.start()

import webview  # noqa: E402

from caster import config  # noqa: E402
from caster.api import create_app  # noqa: E402
from caster.app import run_window  # noqa: E402
from caster.engines import make_engine  # noqa: E402
from caster.engines.fake import fake_cutout  # noqa: E402
from caster.service import Service  # noqa: E402
from caster.worker import WorkerClient  # noqa: E402

result = {}


def save():
    out.write_text(json.dumps(result), encoding="utf-8")


def js(code):
    return webview.windows[0].evaluate_js(code)


def until(code, wanted, timeout=20.0):
    """The page's answer to `code`, waited for until it is one of `wanted` (or the last answer after `timeout`)."""
    end = time.time() + timeout
    value = None
    while time.time() < end:
        value = js(code)
        if value in wanted:
            break
        time.sleep(0.2)
    return value


def ask_api(method, args=""):
    """Call a WindowControls method the way the page does and wait for its answer."""
    js(f"(function(){{ window.__answer = undefined; window.pywebview.api.{method}({args})"
       f".then(function(v){{ window.__answer = String(v); }}); return 1; }})()")
    return until("window.__answer", ("true", "false", "normal", "maximized"))


def drive():
    window = None
    try:
        while not webview.windows:
            time.sleep(0.1)
        window = webview.windows[0]
        result["loaded"] = bool(window.events.loaded.wait(60))
        result["title"] = js("document.title")
        from qtpy import QtCore
        result["frameless"] = bool(window.native.windowFlags() & QtCore.Qt.WindowType.FramelessWindowHint)
        # Caster's own top bar: the page switches its window buttons on when the window methods exist.
        result["own_bar"] = until("document.body.classList.contains('desktop')", (True,), timeout=10.0)
        result["buttons_shown"] = js("!document.getElementById('win-controls').classList.contains('hidden')")
        result["has_window_methods"] = js("typeof (window.pywebview.api || {}).toggle_maximize")
        if result["own_bar"]:
            result["state"] = ask_api("state")
            result["start_move"] = ask_api("start_move")           # no desktop here: only that it answers
            result["start_resize"] = ask_api("start_resize", "'se'")
            window.maximize()
            result["page_told_maximized"] = until("document.body.classList.contains('maximized')", (True,))
            result["state_maximized"] = ask_api("state")
            window.restore()
            result["page_told_restored"] = until("document.body.classList.contains('maximized')", (False,))
        # The Settings page: the Linux-only "Use the desktop's title bar" section.
        js("document.getElementById('settings-btn').click()")
        result["switch_shown"] = until("!document.getElementById('set-window').classList.contains('hidden')", (True,))
        result["switch_checked"] = js("document.getElementById('set-system-title-bar').checked")
    except Exception as e:
        result["error"] = repr(e)
    finally:
        save()
        if window is not None:
            window.destroy()


with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]

service = Service(library, WorkerClient(mode="thread", idle_timeout=2.0,
                                        make_engine=lambda family: make_engine(family, fake=True)),
                  poll_interval=0.05, cutter=fake_cutout)
app = create_app(service, ui_dir=config.UI_DIR, fake=True)
threading.Thread(target=drive, daemon=True, name="window-driver").start()
run_window(app, service, port)  # returns when the driver has closed the window
result["stopped_after_close"] = True
save()
os._exit(0)
