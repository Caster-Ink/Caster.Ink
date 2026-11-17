"""packaging/linux/requirements-linux.lock against installer/requirements.lock: the AppImage runs the same versions as
the Windows installer (answer C13, 2026-11-17). Text only: nothing is installed or downloaded."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def maker():
    path = ROOT / "packaging" / "linux" / "make_linux_lock.py"
    spec = importlib.util.spec_from_file_location("make_linux_lock", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_linux_lock_has_the_windows_versions_and_the_tested_qt_set():
    m = maker()
    windows = m.pins(m.WINDOWS_LOCK.read_text(encoding="utf-8"))
    linux = m.pins(m.LINUX_LOCK.read_text(encoding="utf-8"))
    assert m.compare(windows, linux) == []
    assert linux["torch"] == "2.5.1+cu124" and linux["pyqt6"] == "6.12.1"
    # one OpenCV only, so every build has the same cv2 folder (both variants write it)
    assert "opencv-python" not in linux and linux["opencv-python-headless"] == windows["opencv-python-headless"]


def test_every_linux_package_is_pinned_with_hashes():
    text = (ROOT / "packaging" / "linux" / "requirements-linux.lock").read_text(encoding="utf-8")
    blocks = [b for b in text.split("\n") if "==" in b and not b.startswith(("#", " "))]
    assert blocks, "no pins found"
    for line in blocks:
        start = text.index(line)
        following = text[start:].split("\n")[1]
        assert "--hash=sha256:" in following, f"no hash after {line}"


def test_compare_reports_a_changed_version_and_a_windows_only_package():
    m = maker()
    windows = {"torch": "2.5.1+cu124", "pythonnet": "3.1.0"}
    linux = {"torch": "2.6.0", "pythonnet": "3.1.0", **m.LINUX_ONLY}
    problems = m.compare(windows, linux)
    assert "torch: Windows 2.5.1+cu124, Linux 2.6.0" in problems
    assert "pythonnet: Windows only, but in the Linux lock" in problems
    assert "hf-xet: left out on purpose, but in the Linux lock" in m.compare(windows, {**linux, "hf-xet": "1.8.0"})


def test_names_are_compared_in_their_normal_form():
    m = maker()
    assert m.pins("PyQt6_WebEngine==6.140.1 \\\nTyping.Extensions==4.16.0\n") == {
        "pyqt6-webengine": "6.140.1", "typing-extensions": "4.16.0"}
