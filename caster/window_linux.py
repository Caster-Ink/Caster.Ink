"""The desktop window on Linux: pywebview's Qt backend (PyQt6, QtWebEngine = Chromium). The same names as
caster/window_windows.py; caster/app.py imports the right one.

Decided 2026-11-16 (the user's answers). Tested in Docker without a screen only, not yet on a real Linux desktop:
- Qt, not GTK: the page runs in Chromium, the engine family it was built and tested on.
- Caster's own top bar, as on Windows: a frameless window, and the page calls WindowControls (below). A drag or an
  edge resize is handed to the desktop (Qt's startSystemMove / startSystemResize), so the desktop's own snapping and
  tiling apply where it has them.
- A switch in Settings (machine.WINDOW_DEFAULTS, "Use the desktop's title bar") gives a normal framed window
  instead, for a desktop where the frameless one misbehaves. The page then gets no WindowControls, and it shows its
  own buttons and drag handling only when those exist (ui/app.js, initWindowChrome), as in --browser mode.

Not carried over from Windows, on purpose: the hidden native frame (WM_NCCALCSIZE) and the 1 px gap for an
auto-hiding taskbar answer Windows behaviour; on Linux the desktop places a maximized window. The start size and
place are left to pywebview and the desktop.
"""
import threading

from . import machine

APP_NAME = "Caster.Ink"
GUI = "qt"                                # passed to webview.start: Qt even where pywebview would pick GTK
# The Settings page's "choose ComfyUI's Python" dialog. pywebview accepts only "*", "*.ext" or "*.*" patterns
# (checked 2026-11-16: it refuses "python*"), and a Linux Python has no extension, so every file is offered.
PYTHON_DIALOG_TYPE = "Python (*)"
UI_TIMEOUT_S = 5.0
# The page's eight resize strips -> the window edges Qt should resize from.
EDGE_NAMES = {"w": ("LeftEdge",), "e": ("RightEdge",), "n": ("TopEdge",), "s": ("BottomEdge",),
              "nw": ("TopEdge", "LeftEdge"), "ne": ("TopEdge", "RightEdge"),
              "sw": ("BottomEdge", "LeftEdge"), "se": ("BottomEdge", "RightEdge")}


def _qtcore():
    from qtpy import QtCore  # the binding pywebview's Qt backend loaded
    return QtCore


def _make_bridge():
    """An object that lives on Qt's own thread and runs what it is sent there. The page's calls arrive on another
    thread, and Qt windows may only be touched from Qt's."""
    QtCore = _qtcore()

    class Bridge(QtCore.QObject):
        call = QtCore.Signal(object)

        def __init__(self):
            super().__init__()
            self.call.connect(self.run)  # a queued connection when sent from another thread

        @QtCore.Slot(object)
        def run(self, fn):
            fn()

    bridge = Bridge()
    bridge.moveToThread(QtCore.QCoreApplication.instance().thread())
    return bridge


class WindowControls:
    """Called from the page (window.pywebview.api.*). Attributes start with _ so pywebview doesn't expose them."""

    def __init__(self, window):
        self._window = window
        self._bridge = None
        self._lock = threading.Lock()

    def _on_ui_thread(self, fn):
        with self._lock:
            if self._bridge is None:
                self._bridge = _make_bridge()
        done, result = threading.Event(), []

        def run():
            try:
                result.append(fn())
            except Exception as e:  # never let an exception escape into Qt's event loop
                print(f"[caster.ink] window: {e!r}", flush=True)
            finally:
                done.set()

        self._bridge.call.emit(run)
        done.wait(UI_TIMEOUT_S)
        return result[0] if result else None

    def _maximized(self) -> bool:
        return bool(self._on_ui_thread(lambda: self._window.native.isMaximized()))

    def state(self):
        return "maximized" if self._maximized() else "normal"

    def minimize(self):
        self._window.minimize()

    def toggle_maximize(self):
        if self._maximized():
            self._window.restore()
        else:
            self._window.maximize()

    def close(self):
        # Same path as the desktop's close button: webview.start() returns and run_window's finally block stops
        # the server and the GPU worker.
        self._window.destroy()

    def start_move(self):
        """Hand the press that is under way to the desktop, as if it had landed on a title bar. Also when
        maximized: what happens then (most desktops restore the window under the cursor) is the desktop's choice."""

        def go():
            handle = self._window.native.windowHandle()
            return bool(handle and handle.startSystemMove())

        return bool(self._on_ui_thread(go))

    def start_resize(self, edge: str):
        names = EDGE_NAMES.get(edge)
        if names is None:
            return False

        def go():
            native = self._window.native
            if native.isMaximized():
                return False
            edges = None
            for name in names:
                flag = getattr(_qtcore().Qt.Edge, name)
                edges = flag if edges is None else edges | flag
            handle = native.windowHandle()
            return bool(handle and handle.startSystemResize(edges))

        return bool(self._on_ui_thread(go))


# ---- what caster/app.py's run_window asks of each system -----------------------------------------------------

def before_start() -> None:
    pass  # nothing to set before the window exists; the Windows file sets its taskbar identity here


def window_options() -> dict:
    """Caster's own top bar (frameless, with WindowControls), or the desktop's title bar when the Settings switch
    is on (a normal window; no WindowControls, so the page hides its own buttons)."""
    if machine.window_settings()["linux_system_title_bar"]:
        return {"frameless": False, "easy_drag": False, "controls": None}
    return {"frameless": True, "easy_drag": False, "controls": WindowControls(None)}


def before_show(window) -> None:
    """The name the desktop shows for the app. The launcher entry and its icon come with the packaged build."""
    try:
        app = _qtcore().QCoreApplication.instance()
        if app is not None:
            app.setApplicationName(APP_NAME)
    except Exception as e:  # a missing name must not stop the window
        print(f"[caster.ink] window: {e!r}", flush=True)
