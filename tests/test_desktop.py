"""Opening folders, files and links (caster/desktop.py): the Windows calls and the Linux ones (xdg-open), each with
stand-ins for the modules desktop.py uses, so nothing is really opened and both run on any system."""
import subprocess
import types
from pathlib import Path

import pytest

from caster import desktop, service as service_mod, settings_page


@pytest.fixture
def linux(monkeypatch):
    """The Linux path with a stand-in xdg-open: returns the list of commands that would have been started."""
    started = []
    monkeypatch.setattr(desktop, "_WINDOWS", False)
    monkeypatch.setattr(desktop, "shutil", types.SimpleNamespace(
        which=lambda name: "/usr/bin/xdg-open" if name == "xdg-open" else None))
    monkeypatch.setattr(desktop, "subprocess", types.SimpleNamespace(
        DEVNULL=subprocess.DEVNULL, Popen=lambda args, **kw: started.append(args)))
    return started


@pytest.fixture
def windows(monkeypatch):
    """The Windows path with stand-ins for os.startfile and explorer."""
    calls = []
    monkeypatch.setattr(desktop, "_WINDOWS", True)
    monkeypatch.setattr(desktop, "os", types.SimpleNamespace(startfile=lambda target: calls.append(("startfile", target))))
    monkeypatch.setattr(desktop, "subprocess", types.SimpleNamespace(
        run=lambda args, **kw: calls.append(("run", args, kw))))
    return calls


def test_windows_opens_with_startfile_and_reveals_with_explorer_select(windows, tmp_path):
    desktop.open_path(tmp_path)
    desktop.reveal(tmp_path / "report.txt")
    assert windows == [("startfile", tmp_path),
                       ("run", ["explorer", f"/select,{tmp_path / 'report.txt'}"], {"check": False})]


def test_linux_opens_folders_files_and_links_with_xdg_open(linux, tmp_path):
    desktop.open_path(tmp_path)
    desktop.open_path("https://example.com/invite")
    assert linux == [["/usr/bin/xdg-open", str(tmp_path)], ["/usr/bin/xdg-open", "https://example.com/invite"]]


def test_linux_reveal_opens_the_folder_that_holds_the_file(linux, tmp_path):
    desktop.reveal(tmp_path / "reports" / "cast.txt")
    assert linux == [["/usr/bin/xdg-open", str(tmp_path / "reports")]]


def test_linux_without_xdg_open_says_so(monkeypatch, tmp_path):
    monkeypatch.setattr(desktop, "_WINDOWS", False)
    monkeypatch.setattr(desktop, "shutil", types.SimpleNamespace(which=lambda name: None))
    with pytest.raises(ValueError, match="xdg-open wasn't found"):
        desktop.open_path(tmp_path)


def test_the_apps_own_openers_go_through_desktop(linux, tmp_path):
    """service's two helpers and the Settings page's Open buttons use caster.desktop."""
    service_mod._open_in_browser("https://example.com/x")
    service_mod._reveal_in_explorer(Path(tmp_path) / "a" / "b.txt")
    library = tmp_path / "library"
    library.mkdir()
    svc = types.SimpleNamespace(lib=types.SimpleNamespace(root=library))
    assert settings_page.open_path(svc, "library") == str(library)
    assert linux == [["/usr/bin/xdg-open", "https://example.com/x"], ["/usr/bin/xdg-open", str(tmp_path / "a")],
                     ["/usr/bin/xdg-open", str(library)]]
