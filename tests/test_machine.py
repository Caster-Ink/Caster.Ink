"""Machine settings (%APPDATA%\\Caster.Ink\\settings.json), with CASTER_SETTINGS_DIR and LOCALAPPDATA/APPDATA
pointed at pytest's temporary folder.

The Windows-layout tests and the Linux-layout tests both run on either system: machine._LINUX picks the layout, and
the paths are only joined and looked up in pytest's temporary folder."""
import json
from pathlib import Path

import pytest

from caster import machine


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CASTER_SETTINGS_DIR", str(tmp_path / "settings"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setattr(machine, "_LINUX", False)  # the Windows layout, on any system
    return tmp_path


@pytest.fixture
def linux_home(home, monkeypatch):
    monkeypatch.setattr(machine, "_LINUX", True)  # the Linux layout, on any system
    return home


def comfy_desktop(home: Path, *installs: str) -> list:
    """Fake Comfy Desktop installs, each with ComfyUI\\main.py and a .venv Python."""
    dirs = []
    for name in installs:
        d = home / "local" / "Comfy-Desktop" / "ComfyUI-Installs" / name / "ComfyUI"
        (d / ".venv" / "Scripts").mkdir(parents=True)
        (d / "main.py").write_text("")
        (d / ".venv" / "Scripts" / "python.exe").write_text("")
        dirs.append(d)
    return dirs


def test_no_file_reads_as_defaults_next_to_the_app(home):
    assert not machine.settings_file().exists()
    r = machine.resolve()
    root = Path(machine.__file__).resolve().parents[1]
    assert r.library_dir == root / "library" and r.models_dir == root / "models"
    assert r.comfy_dir is None and r.comfy_python is None and r.comfy_model_paths_file is None
    assert not machine.settings_file().exists()  # reading never creates the file


def test_first_launch_writes_default_markers_once(home):
    assert machine.ensure_file() is True
    data = json.loads(machine.settings_file().read_text(encoding="utf-8"))
    assert data == {"version": 1, **{k: "default" for k in machine.PATH_KEYS},
                    "safe_mode_always": False, "auto_safe_retry": "batches"}
    machine.save(library_dir=str(home / "mine"))
    assert machine.ensure_file() is False  # an existing file is never overwritten
    assert machine.load()["library_dir"] == str(home / "mine")


def test_save_round_trip_and_back_to_default(home):
    machine.save(library_dir=str(home / "lib"), models_dir=str(home / "weights"))
    r = machine.resolve()
    assert r.library_dir == home / "lib" and r.models_dir == home / "weights"
    machine.save(library_dir="default", models_dir="")  # "" on a required path means default too
    data = machine.load()
    assert data["library_dir"] == "default" and data["models_dir"] == "default"


def test_unknown_key_is_refused(home):
    with pytest.raises(ValueError, match="unknown machine setting"):
        machine.save(colour="blue")


def test_broken_or_odd_file_falls_back_to_defaults(home):
    machine.settings_file().parent.mkdir(parents=True)
    machine.settings_file().write_text("{not json", encoding="utf-8")
    assert machine.load() == machine.blank()
    machine.settings_file().write_text(json.dumps({"library_dir": 5, "models_dir": "  ", "extra": 1}), encoding="utf-8")
    assert machine.load() == machine.blank()


def test_one_comfy_desktop_install_is_found_with_its_shared_models_and_paths_file(home):
    (comfy,) = comfy_desktop(home, "eevee")
    shared = home / "local" / "Comfy-Desktop" / "ComfyUI-Shared" / "models"
    shared.mkdir(parents=True)
    yaml_dir = home / "roaming" / "Comfy Desktop" / "instance-model-paths"
    yaml_dir.mkdir(parents=True)
    (yaml_dir / "abc123.yaml").write_text("")
    r = machine.resolve()
    assert r.comfy_dir == comfy
    assert r.comfy_python == comfy / ".venv" / "Scripts" / "python.exe"
    assert r.comfy_models_dir == shared
    assert r.comfy_model_paths_file == yaml_dir / "abc123.yaml"


def test_two_comfy_desktop_installs_are_not_guessed(home):
    comfy_desktop(home, "a", "b")
    assert machine.resolve().comfy_dir is None


def test_a_chosen_portable_comfyui_uses_its_own_python_and_models(home):
    comfy = home / "ComfyUI_windows_portable" / "ComfyUI"
    comfy.mkdir(parents=True)
    (comfy / "main.py").write_text("")
    (comfy.parent / "python_embeded").mkdir()
    (comfy.parent / "python_embeded" / "python.exe").write_text("")
    machine.save(comfy_dir=str(comfy))
    r = machine.resolve()
    assert r.comfy_python == comfy.parent / "python_embeded" / "python.exe"
    assert r.comfy_models_dir == comfy / "models"
    assert r.comfy_model_paths_file is None  # not a Comfy Desktop install: no model-paths file


def test_model_paths_file_can_be_switched_off(home):
    comfy_desktop(home, "eevee")
    yaml_dir = home / "roaming" / "Comfy Desktop" / "instance-model-paths"
    yaml_dir.mkdir(parents=True)
    (yaml_dir / "x.yaml").write_text("")
    machine.save(comfy_model_paths_file="")
    assert machine.resolve().comfy_model_paths_file is None


# ---- Linux layout (decided 2026-11-16) ----------------------------------------------------------

def test_linux_settings_folder_follows_xdg_config_home(linux_home, monkeypatch):
    monkeypatch.delenv("CASTER_SETTINGS_DIR")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(linux_home / "xdg"))
    assert machine.settings_dir() == linux_home / "xdg" / "Caster.Ink"
    monkeypatch.delenv("XDG_CONFIG_HOME")
    assert machine.settings_dir() == Path.home() / ".config" / "Caster.Ink"
    monkeypatch.setenv("CASTER_SETTINGS_DIR", str(linux_home / "settings"))  # the override still wins
    assert machine.settings_dir() == linux_home / "settings"


def test_linux_never_guesses_a_comfyui(linux_home):
    comfy_desktop(linux_home, "eevee")  # a Windows-layout install lying around is not picked up
    r = machine.resolve()
    assert r.comfy_dir is None and r.comfy_python is None and r.comfy_models_dir is None
    assert r.comfy_model_paths_file is None


def test_linux_chosen_comfyui_uses_its_venv_python_and_models(linux_home):
    comfy = linux_home / "ComfyUI"
    (comfy / "venv" / "bin").mkdir(parents=True)
    (comfy / "venv" / "bin" / "python").write_text("")
    machine.save(comfy_dir=str(comfy))
    r = machine.resolve()
    assert r.comfy_python == comfy / "venv" / "bin" / "python"  # only venv exists
    assert r.comfy_models_dir == comfy / "models" and r.comfy_model_paths_file is None
    (comfy / ".venv" / "bin").mkdir(parents=True)
    (comfy / ".venv" / "bin" / "python").write_text("")
    assert machine.resolve().comfy_python == comfy / ".venv" / "bin" / "python"  # .venv comes first
    assert machine.default_comfy_python(linux_home / "empty") == linux_home / "empty" / ".venv" / "bin" / "python"
