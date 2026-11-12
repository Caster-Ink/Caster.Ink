"""Desktop window: runs the API server in a background thread and shows the UI in a pywebview window
(Edge WebView2). Closing the window stops the server, then the GPU worker.

The window has no visible frame (see install_native_frame): the page draws its own top bar, window buttons and
resize edges, and calls
WindowControls (below) through pywebview's js_api. In --browser / --headless there is no pywebview object in
the page, so those controls stay hidden there."""
import threading
import time

import ctypes
from ctypes import wintypes

import uvicorn

from . import config

APP_ID = "Caster.Ink"

# Win32: start Windows' own move or sizing loop as if the user had pressed on the title bar or a window border.
WM_NCLBUTTONDOWN = 0x00A1
HTCAPTION = 2
HIT_CODES = {"w": 10, "e": 11, "n": 12, "nw": 13, "ne": 14, "s": 15, "sw": 16, "se": 17}  # HTLEFT ... HTBOTTOMRIGHT

GWL_STYLE = -16
WS_MAXIMIZEBOX, WS_MINIMIZEBOX, WS_THICKFRAME, WS_SYSMENU, WS_CAPTION = 0x10000, 0x20000, 0x40000, 0x80000, 0xC00000
NATIVE_FRAME_STYLES = WS_CAPTION | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
WM_NCDESTROY, WM_NCCALCSIZE = 0x0082, 0x0083
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x0001, 0x0002, 0x0004, 0x0010, 0x0020
MONITOR_DEFAULTTONEAREST = 2
ABM_GETSTATE, ABM_GETTASKBARPOS, ABM_GETAUTOHIDEBAREX = 0x04, 0x05, 0x0B
ABS_AUTOHIDE = 0x01

# Private DLL handles: setting argtypes on the shared ctypes.windll.user32 would also change pywebview's own calls
# (it passes None to SetWindowPos; that broke window dragging on 2026-11-10).
user32 = ctypes.WinDLL("user32")
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                wintypes.UINT]
user32.IsZoomed.argtypes = [wintypes.HWND]

SUBCLASSPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                                  ctypes.c_size_t, ctypes.c_size_t)
comctl32 = ctypes.WinDLL("comctl32")
comctl32.SetWindowSubclass.argtypes = [wintypes.HWND, SUBCLASSPROC, ctypes.c_size_t, ctypes.c_size_t]
comctl32.RemoveWindowSubclass.argtypes = [wintypes.HWND, SUBCLASSPROC, ctypes.c_size_t]
comctl32.DefSubclassProc.restype = ctypes.c_ssize_t
comctl32.DefSubclassProc.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]


class NCCALCSIZE_PARAMS(ctypes.Structure):
    _fields_ = [("rgrc", wintypes.RECT * 3), ("lppos", ctypes.c_void_p)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD)]


class APPBARDATA(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uCallbackMessage", wintypes.UINT),
                ("uEdge", wintypes.UINT), ("rc", wintypes.RECT), ("lParam", wintypes.LPARAM)]


user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
shell32 = ctypes.WinDLL("shell32")
shell32.SHAppBarMessage.restype = ctypes.c_size_t
shell32.SHAppBarMessage.argtypes = [wintypes.DWORD, ctypes.POINTER(APPBARDATA)]


def maximized_rect(hwnd):
    """Where the page of a maximized window should sit: the monitor's work area, minus 1 px on any edge that has an
    auto-hiding taskbar. Without that gap the auto-hidden taskbar doesn't come up over a maximized Caster.Ink
    (the user's hand test, 2026-11-10)."""
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    if not user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST), ctypes.byref(info)):
        return None
    w, m = info.rcWork, info.rcMonitor
    left, top, right, bottom = w.left, w.top, w.right, w.bottom
    edges = set()
    for edge in range(4):  # ABE_LEFT, ABE_TOP, ABE_RIGHT, ABE_BOTTOM
        abd = APPBARDATA(cbSize=ctypes.sizeof(APPBARDATA), uEdge=edge, rc=m)
        if shell32.SHAppBarMessage(ABM_GETAUTOHIDEBAREX, ctypes.byref(abd)):
            edges.add(edge)
    # On this Windows 11 machine the call above finds nothing although the taskbar auto-hides (2026-11-10), so
    # also ask for the main taskbar's state and position.
    abd = APPBARDATA(cbSize=ctypes.sizeof(APPBARDATA))
    if shell32.SHAppBarMessage(ABM_GETSTATE, ctypes.byref(abd)) & ABS_AUTOHIDE:
        abd = APPBARDATA(cbSize=ctypes.sizeof(APPBARDATA))
        if shell32.SHAppBarMessage(ABM_GETTASKBARPOS, ctypes.byref(abd)):
            r = abd.rc
            if r.left < m.right and r.right > m.left and r.top < m.bottom and r.bottom > m.top:  # on this monitor
                edges.add(abd.uEdge)
    if 0 in edges:
        left += 1
    if 1 in edges:
        top += 1
    if 2 in edges:
        right -= 1
    if 3 in edges:
        bottom -= 1
    return left, top, right, bottom


_subclass_procs = []  # keeps the ctypes callbacks alive for as long as Windows may call them


def install_native_frame(hwnd: int) -> None:
    """Make the frameless window a normal Windows window again, minus the visible frame.

    pywebview's frameless mode removes the caption and resize-border styles, and without them Windows doesn't snap
    the window (Win+arrow keys did nothing, 2026-11-10). So the styles go back on, and WM_NCCALCSIZE is answered so
    that the whole window stays page (no title bar, no border). When maximized, the page is fitted to the monitor's
    work area, because Windows places a maximized window's (now invisible) frame off-screen. Must run on the
    window's UI thread."""

    def proc(h, msg, wparam, lparam, _uid, _ref):
        try:
            if msg == WM_NCCALCSIZE:
                if wparam and user32.IsZoomed(h):
                    target = maximized_rect(h)
                    if target:
                        params = ctypes.cast(lparam, ctypes.POINTER(NCCALCSIZE_PARAMS)).contents
                        params.rgrc[0] = wintypes.RECT(*target)
                return 0  # otherwise the client area is the whole window
            if msg == WM_NCDESTROY:
                comctl32.RemoveWindowSubclass(h, callback, 1)
        except Exception as e:  # never let an exception escape into Windows' message dispatch
            print(f"[caster.ink] window frame: {e!r}", flush=True)
        return comctl32.DefSubclassProc(h, msg, wparam, lparam)

    callback = SUBCLASSPROC(proc)
    _subclass_procs.append(callback)
    if not comctl32.SetWindowSubclass(hwnd, callback, 1, 0):
        print("[caster.ink] window frame: SetWindowSubclass failed; keeping pywebview's frameless window", flush=True)
        return
    style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
    user32.SetWindowLongPtrW(hwnd, GWL_STYLE, style | NATIVE_FRAME_STYLES)
    user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)


class WindowControls:
    """Called from the page (window.pywebview.api.*). Attributes start with _ so pywebview doesn't expose them."""

    def __init__(self, window):
        self._window = window

    def _on_ui_thread(self, fn):
        from System import Func, Type  # pythonnet, loaded by pywebview's WinForms backend
        result = []
        self._window.native.Invoke(Func[Type](lambda: result.append(fn())))
        return result[0] if result else None

    def _maximized(self) -> bool:
        return self._on_ui_thread(lambda: str(self._window.native.WindowState)) == "Maximized"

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
        # Same path as the native close button: Form.Close(), then webview.start() returns and run_window's
        # finally block stops the server and the GPU worker.
        self._window.destroy()

    def _hand_to_windows(self, hit_code: int, when_maximized: bool):
        """Hand the press that is under way to Windows, as if it had landed on the window's title bar or border:
        Windows then runs its own move or sizing loop (snapping, restoring a maximized window under the cursor,
        the minimum size)."""

        def go():
            if not when_maximized and str(self._window.native.WindowState) == "Maximized":
                return False
            hwnd = self._window.native.Handle.ToInt64()
            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.ReleaseCapture()  # take the mouse back from the WebView
            user32.PostMessageW(hwnd, WM_NCLBUTTONDOWN, hit_code, (pt.y & 0xFFFF) << 16 | (pt.x & 0xFFFF))
            return True

        return self._on_ui_thread(go)

    def start_resize(self, edge: str):
        code = HIT_CODES.get(edge)
        return False if code is None else self._hand_to_windows(code, when_maximized=False)

    def start_move(self):
        # Also when maximized: Windows restores the window under the cursor itself, like a native title bar.
        return self._hand_to_windows(HTCAPTION, when_maximized=True)


def run_window(app, service, port: int, title: str = "Caster.Ink") -> None:
    import webview

    # Without its own identity Windows treats the taskbar button as pythonw.exe. Must be set before the window opens.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    app.state.server = server
    thread = threading.Thread(target=server.run, daemon=True, name="caster-server")
    thread.start()
    for _ in range(200):  # up to 20 s
        if server.started:
            break
        time.sleep(0.1)
    else:
        raise RuntimeError("the local server did not start")

    # Dragging uses WindowControls.start_move (Windows' own move loop, so snapping works), not pywebview's
    # .pywebview-drag-region, which moves the window from JavaScript and doesn't snap (2026-11-10).
    controls = WindowControls(None)
    window = webview.create_window(title, f"http://127.0.0.1:{port}/", width=1440, height=920, min_size=(1080, 720),
                                   background_color="#14161a", frameless=True, easy_drag=False, js_api=controls)
    controls._window = window

    def before_show():
        # Runs on the window's UI thread, after pywebview made the window frameless and before it appears.
        from System.Windows.Forms import FormStartPosition, Screen
        form = window.native
        # Caption and resize-border styles back on, frame hidden (also restores the minimize box, without which
        # clicking the taskbar button doesn't minimize).
        install_native_frame(form.Handle.ToInt64())
        # Switching to frameless shrinks the window by the old border and loses the centring (seen 2026-11-10:
        # 1424x881 at 260,260, running off the bottom of a 1080-high screen), so size and place it here.
        scale = getattr(form, "DeviceDpi", 96) / 96
        work = Screen.FromHandle(form.Handle).WorkingArea
        w, h = min(round(1440 * scale), work.Width), min(round(920 * scale), work.Height)
        form.StartPosition = FormStartPosition.Manual
        form.SetBounds(work.X + (work.Width - w) // 2, work.Y + (work.Height - h) // 2, w, h)

    def tell_page(state: str):
        try:
            window.evaluate_js(f"window.casterWindowState && window.casterWindowState('{state}')")
        except Exception:  # the page may not be loaded yet, or the window is closing
            pass

    window.events.before_show += before_show
    # Also covers Win+Up / Win+Down and snapping, not just the page's own buttons.
    window.events.maximized += lambda: tell_page("maximized")
    window.events.restored += lambda: tell_page("normal")

    def save_dialog(name: str, fmt: str, start_dir: str):
        from .export import DIALOG_FILTER
        chosen = window.create_file_dialog(webview.FileDialog.SAVE, directory=start_dir or "", save_filename=name,
                                           file_types=(DIALOG_FILTER[fmt],))
        if isinstance(chosen, (list, tuple)):
            chosen = chosen[0] if chosen else None
        return chosen or None

    app.state.save_dialog = save_dialog

    def pick_dialog(kind: str, start_dir: str):
        """Settings page: kind "folder", "python" (python.exe) or "yaml" (a model-paths file)."""
        if kind == "folder":
            chosen = window.create_file_dialog(webview.FileDialog.FOLDER, directory=start_dir or "")
        else:
            types = ("Python (python.exe)",) if kind == "python" else ("Model paths file (*.yaml;*.yml)",)
            chosen = window.create_file_dialog(webview.FileDialog.OPEN, directory=start_dir or "", file_types=types)
        if isinstance(chosen, (list, tuple)):
            chosen = chosen[0] if chosen else None
        return chosen or None

    app.state.pick_dialog = pick_dialog
    try:
        # pywebview's docstring says GTK/QT only, but its Windows backend applies this too. A missing file is ignored.
        webview.start(icon=str(config.ICON))  # blocks until the window is closed
    finally:
        print("[caster.ink] window closed: stopping the server and the GPU worker", flush=True)
        server.should_exit = True
        thread.join(timeout=10)
        service.shutdown()
