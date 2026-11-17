"""Desktop window: runs the API server in a background thread and shows the UI in a pywebview window
(Windows: Edge WebView2; Linux: Qt's Chromium). Closing the window stops the server, then the GPU worker.

The window has no visible frame: the page draws its own top bar, window buttons and resize edges, and calls
WindowControls through pywebview's js_api. In --browser / --headless there is no pywebview object in
the page, so those controls stay hidden there.

What differs per system is in caster/window_windows.py (the hidden native frame, Windows' own move and sizing
loops) and caster/window_linux.py (Qt; a Settings switch to the desktop's own title bar). This file holds what
both share."""
import sys
import threading
import time

import uvicorn

from . import config

if sys.platform == "win32":
    from . import window_windows as system_window
else:
    from . import window_linux as system_window


def run_window(app, service, port: int, title: str = "Caster.Ink") -> None:
    import webview

    system_window.before_start()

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
    options = system_window.window_options()
    controls = options["controls"]  # None on Linux when the desktop's own title bar is switched on
    window = webview.create_window(title, f"http://127.0.0.1:{port}/", width=1440, height=920, min_size=(1080, 720),
                                   background_color="#14161a", frameless=options["frameless"],
                                   easy_drag=options["easy_drag"], js_api=controls)
    if controls is not None:
        controls._window = window

    def before_show():
        system_window.before_show(window)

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
            types = (system_window.PYTHON_DIALOG_TYPE,) if kind == "python" else ("Model paths file (*.yaml;*.yml)",)
            chosen = window.create_file_dialog(webview.FileDialog.OPEN, directory=start_dir or "", file_types=types)
        if isinstance(chosen, (list, tuple)):
            chosen = chosen[0] if chosen else None
        return chosen or None

    app.state.pick_dialog = pick_dialog
    start_options = {"gui": system_window.GUI} if system_window.GUI else {}  # Windows: none, as before
    try:
        # pywebview's docstring says GTK/QT only, but its Windows backend applies this too. A missing file is ignored.
        webview.start(icon=str(config.ICON), **start_options)  # blocks until the window is closed
    finally:
        print("[caster.ink] window closed: stopping the server and the GPU worker", flush=True)
        server.should_exit = True
        thread.join(timeout=10)
        service.shutdown()
