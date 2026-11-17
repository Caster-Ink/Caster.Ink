"""The real desktop window on Linux: PyQt6 and QtWebEngine, started without a screen (Qt's "offscreen" mode) with
fake engines, in a process of its own (tests/linux/window_driver.py). Runs in the Docker container
(tests/linux/run.ps1); skipped on Windows and where PyQt6 isn't installed.

What this can't show: anything a real desktop does (dragging, snapping, tiling, the look). That is the tester's
hand check."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the Linux window")
DRIVER = Path(__file__).resolve().parent / "linux" / "window_driver.py"


def _start_window(tmp_path, settings: dict = None) -> dict:
    pytest.importorskip("PyQt6.QtWebEngineWidgets")
    settings_dir = tmp_path / "settings"
    settings_dir.mkdir()
    if settings is not None:
        (settings_dir / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    out = tmp_path / "result.json"
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "CASTER_SETTINGS_DIR": str(settings_dir)}
    done = subprocess.run([sys.executable, str(DRIVER), str(out), str(tmp_path / "library")], env=env, timeout=200,
                          capture_output=True, text=True)
    assert out.is_file(), f"the window process wrote no result (exit code {done.returncode}):\n{done.stderr[-3000:]}"
    result = json.loads(out.read_text(encoding="utf-8"))
    assert "error" not in result, f"{result['error']}\n{done.stderr[-3000:]}"
    assert done.returncode == 0, done.stderr[-3000:]
    return result


def test_the_window_opens_with_casters_own_top_bar(tmp_path):
    r = _start_window(tmp_path)
    assert r["loaded"] is True and r["title"]
    assert r["frameless"] is True
    assert r["own_bar"] is True and r["buttons_shown"] is True and r["has_window_methods"] == "function"
    # the page's calls reach Qt on Qt's own thread and come back with an answer
    assert r["state"] == "normal"
    assert r["start_move"] in ("true", "false") and r["start_resize"] in ("true", "false")
    # a maximize that didn't come from the page's own button is still reported to the page
    assert r["page_told_maximized"] is True and r["state_maximized"] == "maximized"
    assert r["page_told_restored"] is False
    # Settings shows the Linux-only switch, off
    assert r["switch_shown"] is True and r["switch_checked"] is False
    assert r["stopped_after_close"] is True  # closing the window stopped the server and the worker


def test_with_the_switch_on_the_window_has_the_desktops_frame_and_no_buttons_of_its_own(tmp_path):
    r = _start_window(tmp_path, {"linux_system_title_bar": True})
    assert r["loaded"] is True
    assert r["frameless"] is False
    assert not r["own_bar"] and r["buttons_shown"] is False and r["has_window_methods"] == "undefined"
    assert r["switch_shown"] is True and r["switch_checked"] is True
    assert r["stopped_after_close"] is True
