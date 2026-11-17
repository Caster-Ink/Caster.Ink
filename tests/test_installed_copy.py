"""An installed copy (decided 2026-11-16): the launcher sets CASTER_HOME to the install folder, and the default
library, models, logs and ComfyUI runtime folders sit there, beside the version folders. Without CASTER_HOME (a git
checkout) everything stays in the app folder. An installed copy has no git, so the commit comes from a VERSION file.

Nothing here touches the real settings file (CASTER_SETTINGS_DIR, see conftest.py) or creates the folders."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from caster import config, machine, service

APP = Path(machine.__file__).resolve().parents[1]


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("CASTER_SETTINGS_DIR", str(tmp_path / "settings"))
    return tmp_path


def test_without_caster_home_the_defaults_stay_in_the_app_folder(settings, monkeypatch):
    monkeypatch.delenv("CASTER_HOME", raising=False)
    assert machine.data_root() == APP
    r = machine.resolve()
    assert r.library_dir == APP / "library" and r.models_dir == APP / "models"
    monkeypatch.setenv("CASTER_HOME", "  ")  # empty or blank counts as not set
    assert machine.data_root() == APP


def test_caster_home_moves_the_default_library_and_models(settings, monkeypatch):
    home = settings / "install"
    monkeypatch.setenv("CASTER_HOME", str(home))
    assert machine.data_root() == home
    r = machine.resolve()
    assert r.library_dir == home / "library" and r.models_dir == home / "models"
    assert not home.exists()  # working out the defaults creates nothing


def test_a_folder_chosen_in_settings_still_wins_over_caster_home(settings, monkeypatch):
    monkeypatch.setenv("CASTER_HOME", str(settings / "install"))
    machine.save(library_dir=str(settings / "mine"))
    r = machine.resolve()
    assert r.library_dir == settings / "mine"
    assert r.models_dir == settings / "install" / "models"  # still on "default"


def _config_paths(env_changes: dict) -> list:
    """config reads its folders once per process, so they are read in a fresh one."""
    env = {**os.environ, **env_changes}
    for key in [k for k, v in env_changes.items() if v is None]:
        env.pop(key)
    code = ("from caster import config; "
            "print(config.ROOT); print(config.DATA); print(config.LOG_DIR); print(config.COMFY_RUNTIME); "
            "print(config.MODELS)")
    out = subprocess.run([sys.executable, "-c", code], cwd=str(APP), env=env, capture_output=True, text=True,
                         timeout=60, check=True)
    return [Path(line) for line in out.stdout.split("\n") if line.strip()]


def test_logs_and_comfy_runtime_follow_caster_home_in_a_new_process(settings):
    home = settings / "install"
    root, data, logs, runtime, models = _config_paths({"CASTER_HOME": str(home)})
    assert root == APP  # the code stays where it is
    assert data == home and logs == home / "logs" and runtime == home / "runtime" / "comfy"
    assert models == home / "models"
    assert not home.exists()  # importing config creates nothing


def test_logs_and_comfy_runtime_stay_in_the_app_folder_without_caster_home(settings):
    root, data, logs, runtime, models = _config_paths({"CASTER_HOME": None})
    assert root == APP and data == APP
    assert logs == APP / "logs" and runtime == APP / "runtime" / "comfy" and models == APP / "models"


def test_commit_comes_from_the_version_file_when_there_is_one(tmp_path, monkeypatch):
    version = tmp_path / "VERSION"
    monkeypatch.setattr(config, "VERSION_FILE", version)

    def no_git(*args, **kwargs):
        raise AssertionError("an installed copy must not ask git")
    version.write_text("version=0.1.0\ncommit=abc1234\n", encoding="utf-8")
    monkeypatch.setattr(service.subprocess, "run", no_git)
    assert service._commit() == "abc1234"
    version.write_text("version=0.1.0\n", encoding="utf-8")  # no commit line: unknown, and still no git
    assert service._commit() == "unknown"


def test_commit_asks_git_when_there_is_no_version_file(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "VERSION_FILE", tmp_path / "VERSION")  # not there
    asked = []

    class Done:
        stdout = "1234abc\n"

    def fake_git(cmd, **kwargs):
        asked.append(cmd)
        return Done()
    monkeypatch.setattr(service.subprocess, "run", fake_git)
    assert service._commit() == "1234abc"
    assert asked == [["git", "rev-parse", "--short", "HEAD"]]
