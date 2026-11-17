"""The desktop window's code (caster/app.py, caster/window_linux.py; decided 2026-11-16), with stand-ins for
pywebview, Qt and the server: no window is opened, and the Linux parts run on any system.

The real Qt window is started in tests/test_window_qt.py (Linux, in the Docker container). The real Windows window
can only be checked by hand."""
import sys
import types

import pytest

from caster import app as app_mod
from caster import export, machine, settings_page, window_linux

WINDOWS = sys.platform == "win32"
TOP, LEFT, RIGHT, BOTTOM = 1, 2, 4, 8  # Qt's own values for its window edges


# ---- stand-ins -----------------------------------------------------------------------------------

class Handle:
    def __init__(self, log):
        self.log = log

    def startSystemMove(self):
        self.log.append("move")
        return True

    def startSystemResize(self, edges):
        self.log.append(("resize", edges))
        return True


class Native:
    def __init__(self, log, maximized=False, handle=True):
        self.log, self.maximized, self.handle = log, maximized, Handle(log) if handle else None

    def isMaximized(self):
        return self.maximized

    def windowHandle(self):
        return self.handle


class Window:
    def __init__(self, **native):
        self.log = []
        self.native = Native(self.log, **native)

    def minimize(self):
        self.log.append("minimize")

    def maximize(self):
        self.log.append("maximize")

    def restore(self):
        self.log.append("restore")

    def destroy(self):
        self.log.append("destroy")


@pytest.fixture
def qt(monkeypatch):
    """Qt replaced: a bridge that runs what it is sent at once, and Qt's edge values."""
    bridge = types.SimpleNamespace(call=types.SimpleNamespace(emit=lambda fn: fn()))
    monkeypatch.setattr(window_linux, "_make_bridge", lambda: bridge)
    edge = types.SimpleNamespace(TopEdge=TOP, LeftEdge=LEFT, RightEdge=RIGHT, BottomEdge=BOTTOM)
    monkeypatch.setattr(window_linux, "_qtcore", lambda: types.SimpleNamespace(Qt=types.SimpleNamespace(Edge=edge)))


@pytest.fixture
def linux_settings(tmp_path, monkeypatch):
    """Machine settings in pytest's folder, read the Linux way (the window switch exists there only)."""
    monkeypatch.setenv("CASTER_SETTINGS_DIR", str(tmp_path / "settings"))
    monkeypatch.setattr(machine, "_LINUX", True)
    return tmp_path


@pytest.fixture
def windows_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("CASTER_SETTINGS_DIR", str(tmp_path / "settings"))
    monkeypatch.setattr(machine, "_LINUX", False)
    return tmp_path


# ---- the Linux window controls ---------------------------------------------------------------------

def test_linux_buttons_use_pywebviews_own_calls(qt):
    w = Window()
    c = window_linux.WindowControls(w)
    assert c.state() == "normal"
    c.minimize()
    c.toggle_maximize()
    w.native.maximized = True
    assert c.state() == "maximized"
    c.toggle_maximize()
    c.close()
    assert w.log == ["minimize", "maximize", "restore", "destroy"]


def test_linux_drag_is_handed_to_the_desktop_also_when_maximized(qt):
    for maximized in (False, True):
        w = Window(maximized=maximized)
        assert window_linux.WindowControls(w).start_move() is True
        assert w.log == ["move"]


@pytest.mark.parametrize("edge, expected", [
    ("w", LEFT), ("e", RIGHT), ("n", TOP), ("s", BOTTOM),
    ("nw", TOP | LEFT), ("ne", TOP | RIGHT), ("sw", BOTTOM | LEFT), ("se", BOTTOM | RIGHT)])
def test_linux_resize_is_handed_to_the_desktop_from_the_right_edge(qt, edge, expected):
    w = Window()
    assert window_linux.WindowControls(w).start_resize(edge) is True
    assert w.log == [("resize", expected)]


def test_linux_resize_is_refused_when_maximized_or_for_an_unknown_edge(qt):
    w = Window(maximized=True)
    assert window_linux.WindowControls(w).start_resize("e") is False
    assert window_linux.WindowControls(Window()).start_resize("middle") is False
    assert w.log == []


def test_linux_controls_survive_a_window_without_a_handle_or_a_failing_call(qt, capsys):
    w = Window(handle=False)
    c = window_linux.WindowControls(w)
    assert c.start_move() is False and c.start_resize("e") is False
    w.native.isMaximized = lambda: 1 / 0  # a call that raises on Qt's thread
    assert c.state() == "normal"
    assert "ZeroDivisionError" in capsys.readouterr().out  # said in the log, not raised into Qt


def test_the_page_sees_only_the_six_window_methods():
    """pywebview offers the page every attribute that doesn't start with "_"."""
    public = sorted(n for n in dir(window_linux.WindowControls) if not n.startswith("_"))
    assert public == ["close", "minimize", "start_move", "start_resize", "state", "toggle_maximize"]
