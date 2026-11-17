"""How the desktop window is set up (caster/app.py run_window, the Linux switch to the desktop's own title bar;
decided 2026-11-16). pywebview and the server are replaced by stand-ins: no window is opened, and the Linux parts
run on any system. The window controls themselves are in tests/test_window.py."""
import sys
import types

import pytest

from caster import app as app_mod
from caster import export, machine, settings_page, window_linux

WINDOWS = sys.platform == "win32"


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


# ---- the switch to the desktop's own title bar -------------------------------------------------------

def test_linux_window_has_casters_top_bar_by_default(linux_settings):
    options = window_linux.window_options()
    assert options["frameless"] is True and options["easy_drag"] is False
    assert isinstance(options["controls"], window_linux.WindowControls)


def test_linux_switch_gives_a_framed_window_without_window_controls(linux_settings):
    machine.save(linux_system_title_bar=True)
    assert window_linux.window_options() == {"frameless": False, "easy_drag": False, "controls": None}


def test_linux_setting_is_stored_checked_and_starts_off(linux_settings):
    assert machine.blank()["linux_system_title_bar"] is False
    assert machine.window_settings() == {"linux_system_title_bar": False}
    machine.save(linux_system_title_bar=True)
    assert machine.load()["linux_system_title_bar"] is True
    with pytest.raises(ValueError, match="linux_system_title_bar must be true or false"):
        machine.save(linux_system_title_bar="yes")
    assert machine.window_settings() == {"linux_system_title_bar": True}  # the refused value changed nothing


def test_windows_has_no_such_setting(windows_settings):
    assert "linux_system_title_bar" not in machine.blank()
    with pytest.raises(ValueError, match="unknown machine setting"):
        machine.save(linux_system_title_bar=True)
    # even a settings file that came from a Linux machine doesn't switch anything on
    machine.settings_file().parent.mkdir(parents=True)
    machine.settings_file().write_text('{"linux_system_title_bar": true}', encoding="utf-8")
    assert "linux_system_title_bar" not in machine.load()
    assert machine.window_settings() == {"linux_system_title_bar": False}


def test_settings_page_offers_the_switch_on_linux_only(linux_settings, make_service, monkeypatch):
    svc = make_service(library=linux_settings / "lib")
    assert settings_page.describe(svc)["window"] == {"linux_system_title_bar": False}
    assert settings_page.apply(svc, {"linux_system_title_bar": True})["window"] == {"linux_system_title_bar": True}
    monkeypatch.setattr(machine, "_LINUX", False)
    assert "window" not in settings_page.describe(svc)
    with pytest.raises(ValueError, match="unknown setting"):
        settings_page.apply(svc, {"linux_system_title_bar": False})


# ---- run_window, with pywebview and the server replaced -----------------------------------------------

class FakeEvent:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, fn):
        self.handlers.append(fn)
        return self


@pytest.fixture
def fake_webview(monkeypatch):
    """A stand-in pywebview and server: records how the window is made and started."""
    seen = {"dialogs": [], "js": []}

    def create_window(title, url, **kw):
        window = types.SimpleNamespace(
            events=types.SimpleNamespace(before_show=FakeEvent(), maximized=FakeEvent(), restored=FakeEvent()),
            create_file_dialog=lambda kind, **k: seen["dialogs"].append((kind, k)) or ("/picked",),
            evaluate_js=lambda js: seen["js"].append(js))
        seen.update(title=title, url=url, create=kw, window=window)
        return window

    webview = types.SimpleNamespace(create_window=create_window, start=lambda **kw: seen.update(start=kw),
                                    FileDialog=types.SimpleNamespace(SAVE="save", OPEN="open", FOLDER="folder"))
    monkeypatch.setitem(sys.modules, "webview", webview)
    server = types.SimpleNamespace(started=True, run=lambda: None, should_exit=False)
    monkeypatch.setattr(app_mod, "uvicorn", types.SimpleNamespace(Server=lambda config: server, Config=lambda *a, **k: None))
    seen["server"] = server
    return seen


def _run(seen):
    stopped = []
    api = types.SimpleNamespace(state=types.SimpleNamespace())
    app_mod.run_window(api, types.SimpleNamespace(shutdown=lambda: stopped.append(1)), port=1234)
    assert stopped == [1] and seen["server"].should_exit is True  # closing the window stops server and worker
    return api


def test_run_window_on_linux_asks_for_qt_and_casters_top_bar(fake_webview, linux_settings, monkeypatch):
    monkeypatch.setattr(app_mod, "system_window", window_linux)
    api = _run(fake_webview)
    create = fake_webview["create"]
    assert fake_webview["title"] == "Caster.Ink" and fake_webview["url"] == "http://127.0.0.1:1234/"
    assert create["frameless"] is True and create["easy_drag"] is False and create["min_size"] == (1080, 720)
    assert isinstance(create["js_api"], window_linux.WindowControls)
    assert create["js_api"]._window is fake_webview["window"]
    assert fake_webview["start"]["gui"] == "qt"
    events = fake_webview["window"].events
    assert len(events.before_show.handlers) == len(events.maximized.handlers) == len(events.restored.handlers) == 1
    events.maximized.handlers[0]()
    assert "casterWindowState('maximized')" in fake_webview["js"][0]
    # the Settings page's dialog for ComfyUI's Python: a Linux Python has no ".exe"
    assert api.state.pick_dialog("python", "") == "/picked"
    assert fake_webview["dialogs"][-1][1]["file_types"] == ("Python (*)",)


def test_run_window_on_linux_with_the_switch_makes_a_framed_window(fake_webview, linux_settings, monkeypatch):
    monkeypatch.setattr(app_mod, "system_window", window_linux)
    machine.save(linux_system_title_bar=True)
    _run(fake_webview)
    assert fake_webview["create"]["frameless"] is False and fake_webview["create"]["js_api"] is None
    assert fake_webview["start"]["gui"] == "qt"


@pytest.mark.skipif(not WINDOWS, reason="the Windows window file loads Windows' own libraries")
def test_run_window_on_windows_makes_the_same_calls_as_before_the_move(fake_webview, monkeypatch):
    """What pywebview is asked for on Windows, as it was when all of this was in caster/app.py. The one change, made
    on purpose (2026-11-16): the file type of the "choose ComfyUI's Python" dialog."""
    from caster import window_windows
    assert app_mod.system_window is window_windows
    identity = []
    monkeypatch.setattr(window_windows, "before_start", lambda: identity.append(1))  # not for the test process
    api = _run(fake_webview)
    assert identity == [1]
    js_api = fake_webview["create"]["js_api"]
    assert fake_webview["create"] == {"width": 1440, "height": 920, "min_size": (1080, 720),
                                      "background_color": "#14161a", "frameless": True, "easy_drag": False,
                                      "js_api": js_api}
    assert isinstance(js_api, window_windows.WindowControls) and js_api._window is fake_webview["window"]
    assert list(fake_webview["start"]) == ["icon"]  # no "gui": pywebview picks its Windows backend itself
    api.state.pick_dialog("python", "")
    assert fake_webview["dialogs"][-1][1]["file_types"] == ("Python (*.exe)",)
    api.state.pick_dialog("yaml", "")
    assert fake_webview["dialogs"][-1][1]["file_types"] == ("Model paths file (*.yaml;*.yml)",)


def test_dialog_file_types_are_ones_pywebview_accepts():
    """pywebview checks a file type before it opens a dialog and refuses anything but "*", "*.ext" or "*.*"."""
    webview_util = pytest.importorskip("webview.util")
    file_types = [window_linux.PYTHON_DIALOG_TYPE, "Model paths file (*.yaml;*.yml)", *export.DIALOG_FILTER.values()]
    if WINDOWS:
        from caster import window_windows
        file_types.append(window_windows.PYTHON_DIALOG_TYPE)
    for file_type in file_types:
        webview_util.parse_file_type(file_type)  # raises ValueError for one it would refuse
    with pytest.raises(ValueError):
        webview_util.parse_file_type("Python (python.exe)")  # the text used on Windows until 2026-11-16
