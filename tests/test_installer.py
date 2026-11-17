"""The installer's Python pieces (installer/): the launcher, the module-wheel packer and the lock file.
Nothing is installed, started or downloaded: the launcher's message box and process start are replaced."""
import base64
import hashlib
import importlib.machinery
import importlib.util
import re
import zipfile
from pathlib import Path

import pytest

INSTALLER = Path(__file__).resolve().parents[1] / "installer"


def load(name: str, file: str):
    # The loader is named: Python on Linux doesn't take ".pyw" as a source file, so it would find no loader for
    # launch.pyw by itself (checked 2026-11-17: Linux SOURCE_SUFFIXES is ['.py'], Windows ['.py', '.pyw']).
    path = str(INSTALLER / file)
    spec = importlib.util.spec_from_file_location(name, path,
                                                  loader=importlib.machinery.SourceFileLoader(name, path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def launcher(tmp_path, monkeypatch):
    """launch.pyw with a pretend install folder; what it would say and start is collected instead."""
    launch = load("caster_launch", "launch.pyw")
    said, started = [], []
    monkeypatch.setattr(launch, "APP", tmp_path)
    monkeypatch.setattr(launch, "tell", said.append)
    monkeypatch.setattr(launch.subprocess, "Popen", lambda args, **kw: started.append((args, kw)))
    return launch, said, started


def installed(app: Path, complete: bool = True) -> None:
    (app / "current.txt").write_text("0.1.0\n", encoding="utf-8")
    (app / "versions" / "0.1.0" / "caster").mkdir(parents=True)
    (app / "env" / "Scripts").mkdir(parents=True)
    (app / "env" / "Scripts" / "pythonw.exe").write_text("")
    if complete:
        (app / "env" / ".complete").write_text("x")


def test_the_launcher_starts_the_current_version_with_caster_home(launcher, tmp_path):
    launch, said, started = launcher
    installed(tmp_path)
    assert launch.main() == 0 and not said
    (args, kw), = started
    assert args[:3] == [str(tmp_path / "env" / "Scripts" / "pythonw.exe"), "-m", "caster"]
    assert kw["cwd"] == str(tmp_path / "versions" / "0.1.0")
    assert kw["env"]["CASTER_HOME"] == str(tmp_path)


def test_the_launcher_says_so_when_the_packages_are_not_complete(launcher, tmp_path):
    launch, said, started = launcher
    installed(tmp_path, complete=False)
    assert launch.main() == 1 and not started
    assert "packages aren't completely installed" in said[0] and "install.log" in said[0]


def test_the_launcher_says_so_when_the_install_folder_is_broken(launcher, tmp_path):
    launch, said, started = launcher
    assert launch.main() == 1 and "current.txt" in said[0]
    (tmp_path / "current.txt").write_text("9.9.9", encoding="utf-8")
    assert launch.main() == 1 and "9.9.9" in said[1] and not started


def test_a_packed_wheel_is_a_valid_wheel(tmp_path):
    wheels = load("caster_wheels", "make_module_wheels.py")
    site = tmp_path / "site"
    (site / "custom_rasterizer").mkdir(parents=True)
    (site / "custom_rasterizer" / "__init__.py").write_text("x = 1\n")
    (site / "custom_rasterizer" / "render.py").write_text("y = 2\n")
    (site / "custom_rasterizer_kernel.cp310-win_amd64.pyd").write_bytes(b"kernel" * 100)
    (site / "mesh_processor.cp310-win_amd64.pyd").write_bytes(b"mesh" * 100)
    assert wheels.main(["x", str(site), str(tmp_path / "out")]) == 0
    names = sorted(p.name for p in (tmp_path / "out").iterdir())
    assert names == ["custom_rasterizer-0.1-cp310-cp310-win_amd64.whl", "mesh_processor-0.0.0-cp310-cp310-win_amd64.whl"]
    with zipfile.ZipFile(tmp_path / "out" / names[0]) as z:
        files = set(z.namelist())
        assert {"custom_rasterizer/__init__.py", "custom_rasterizer/render.py",
                "custom_rasterizer_kernel.cp310-win_amd64.pyd", "custom_rasterizer-0.1.dist-info/METADATA",
                "custom_rasterizer-0.1.dist-info/WHEEL", "custom_rasterizer-0.1.dist-info/RECORD"} == files
        assert "Tag: cp310-cp310-win_amd64" in z.read("custom_rasterizer-0.1.dist-info/WHEEL").decode()
        for line in z.read("custom_rasterizer-0.1.dist-info/RECORD").decode().splitlines():
            name, digest, size = line.split(",")
            if name.endswith("RECORD"):
                continue
            data = z.read(name)
            want = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            assert digest == f"sha256={want}" and int(size) == len(data)
    first = (tmp_path / "out" / names[0]).read_bytes()
    wheels.main(["x", str(site), str(tmp_path / "again")])
    assert (tmp_path / "again" / names[0]).read_bytes() == first  # the same input gives the same bytes


def test_the_wheel_packer_refuses_an_environment_without_the_modules(tmp_path):
    wheels = load("caster_wheels2", "make_module_wheels.py")
    with pytest.raises(SystemExit, match="not found"):
        wheels.main(["x", str(tmp_path), str(tmp_path / "out")])


def test_the_lock_file_pins_every_package_with_a_hash_and_matches_pyproject():
    text = (INSTALLER / "requirements.lock").read_text(encoding="utf-8")
    blocks = re.split(r"\n(?=[A-Za-z0-9_.\-]+==)", text)
    pins = {}
    for block in blocks:
        m = re.match(r"([A-Za-z0-9_.\-]+)==(\S+)", block)
        if m:
            assert "--hash=sha256:" in block, m.group(1)
            pins[m.group(1).lower().replace("_", "-")] = m.group(2)
    assert len(pins) > 90
    # the versions pyproject.toml pins are the ones in the lock file
    for name, version in {"torch": "2.5.1+cu124", "torchvision": "0.20.1+cu124", "diffusers": "0.32.2",
                          "transformers": "4.49.0", "accelerate": "1.4.0", "peft": "0.14.0", "mmgp": "3.2.7",
                          "pywebview": "6.2.1", "pythonnet": "3.1.0"}.items():
        assert pins[name] == version, name
    assert "custom-rasterizer" not in pins and "mesh-processor" not in pins  # those come as wheels
    assert "download.pytorch.org/whl/cu124" in text and "file:" not in text
