"""packaging/linux/AppRun, the AppImage's start script, run for real against a stand-in AppImage folder.

The folder has the real Python (linked in as python/bin/python3) and, in app/, a stand-in "caster" package whose
__main__ prints what it received: CASTER_HOME, its arguments, the working directory, the import path. Linux only:
AppRun is a shell script. In the Docker suite: tests/linux/run.ps1."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="AppRun is a Linux shell script")

APPRUN = Path(__file__).resolve().parents[1] / "packaging" / "linux" / "AppRun"

REPORT = """\
import json, os, sys
print(json.dumps({"home": os.environ.get("CASTER_HOME"), "argv": sys.argv[1:], "cwd": os.getcwd(),
                  "path0": sys.path[0], "pythonpath": os.environ.get("PYTHONPATH"),
                  "pythonhome": os.environ.get("PYTHONHOME")}))
"""


@pytest.fixture
def appdir(tmp_path):
    """A stand-in AppImage folder: AppRun, python/bin/python3 (the real Python), app/caster (the stand-in)."""
    root = tmp_path / "Caster.Ink.AppDir"
    (root / "python" / "bin").mkdir(parents=True)
    os.symlink(sys.executable, root / "python" / "bin" / "python3")
    (root / "app" / "caster").mkdir(parents=True)
    (root / "app" / "caster" / "__init__.py").write_text("", encoding="utf-8")
    (root / "app" / "caster" / "__main__.py").write_text(REPORT, encoding="utf-8")
    shutil.copy(APPRUN, root / "AppRun")
    (root / "AppRun").chmod(0o755)
    (tmp_path / "home").mkdir()
    (tmp_path / "elsewhere").mkdir()
    return root


def run(appdir: Path, *args, start: Path = None, **env_changes) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("CASTER_HOME", "PYTHONPATH", "PYTHONHOME")}
    env["HOME"] = str(appdir.parent / "home")
    env.update(env_changes)
    out = subprocess.run([str(start or appdir / "AppRun"), *args], cwd=str(appdir.parent / "elsewhere"), env=env,
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_caster_home_defaults_to_caster_ink_in_the_home_folder(appdir):
    seen = run(appdir)
    assert seen["home"] == str(appdir.parent / "home" / "Caster.Ink")


def test_caster_home_already_set_is_left_alone(appdir, tmp_path):
    seen = run(appdir, CASTER_HOME=str(tmp_path / "mine"))
    assert seen["home"] == str(tmp_path / "mine")


def test_arguments_reach_caster_unchanged(appdir):
    seen = run(appdir, "--fake", "--headless", "two words", "")
    assert seen["argv"] == ["--fake", "--headless", "two words", ""]


def test_the_working_directory_is_not_changed_and_the_app_folder_comes_first(appdir):
    seen = run(appdir)
    assert seen["cwd"] == str(appdir.parent / "elsewhere")  # relative paths in arguments keep their meaning
    assert seen["path0"] == str(appdir / "app")


def test_another_pythons_settings_are_removed(appdir, tmp_path):
    # Left in place, a PYTHONHOME pointing elsewhere would stop this Python from starting at all.
    seen = run(appdir, PYTHONHOME=str(tmp_path / "no-such-python"), PYTHONPATH=str(tmp_path / "other"))
    assert seen["pythonhome"] is None and seen["pythonpath"] is None


def test_started_through_a_link_it_still_finds_its_folder(appdir, tmp_path):
    link = tmp_path / "caster-link"
    os.symlink(appdir / "AppRun", link)
    seen = run(appdir, "--fake", start=link)
    assert seen["argv"] == ["--fake"]
    assert seen["path0"] == str(appdir / "app")


def test_the_hidden_python_option_runs_a_script_with_the_app_on_the_import_path(appdir, tmp_path):
    script = tmp_path / "probe.py"
    script.write_text("import json, os, caster, sys\n"
                      "print(json.dumps({'home': os.environ['CASTER_HOME'], 'argv': sys.argv[1:],"
                      " 'caster': os.path.dirname(caster.__file__)}))\n", encoding="utf-8")
    seen = run(appdir, "--caster-python", str(script), "a", "b c")
    assert seen["home"] == str(appdir.parent / "home" / "Caster.Ink")
    assert seen["argv"] == ["a", "b c"]
    assert seen["caster"] == str(appdir / "app" / "caster")
