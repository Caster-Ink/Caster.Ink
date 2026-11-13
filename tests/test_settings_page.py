"""Settings page API: machine settings in a temporary CASTER_SETTINGS_DIR, fake engines, no dialogs."""
import pytest
from fastapi.testclient import TestClient

from caster import config, machine
from caster.api import create_app


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CASTER_SETTINGS_DIR", str(tmp_path / "settings"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    return tmp_path


def test_describe_shows_defaults_in_use_and_comfy_not_found(home, make_service):
    svc = make_service(library=home / "lib")
    d = TestClient(create_app(svc)).get("/api/machine-settings").json()
    assert d["file"] == str(home / "settings" / "settings.json")
    assert d["stored"]["library_dir"] == "default"
    assert d["library"] == {"in_use": str(home / "lib"), "busy": ""}
    assert d["models"]["in_use"] == str(config.MODELS) and d["models"]["restart_needed"] is False
    assert d["comfy"]["problems"] == ["ComfyUI wasn't found. Choose its folder in Settings"]


def test_library_switch_applies_at_once_and_is_saved(home, make_service):
    svc = make_service(library=home / "old")
    c = TestClient(create_app(svc))
    rid = c.post("/api/runs/prompt", json={"prompt": "oak barrel"}).json()["id"]
    from conftest import wait_for
    wait_for(lambda: not svc.library_busy(), what="concepts to finish")
    d = c.post("/api/machine-settings", json={"changes": {"library_dir": str(home / "new")}}).json()
    assert d["library"]["in_use"] == str(home / "new") and (home / "new").is_dir()
    assert machine.load()["library_dir"] == str(home / "new")
    assert c.get("/api/runs").json() == []  # the new library is empty; nothing was moved
    assert (home / "old" / rid).is_dir()
    assert c.get("/api/info").json()["library"] == str(home / "new")


def test_library_switch_is_refused_while_a_job_is_queued(home, make_service):
    svc = make_service(library=home / "old", start=False)  # no dispatcher: the job stays queued
    c = TestClient(create_app(svc))
    c.post("/api/runs/prompt", json={"prompt": "crate"})
    r = c.post("/api/machine-settings", json={"changes": {"library_dir": str(home / "new")}})
    assert r.status_code == 400 and "queued or running" in r.json()["detail"]
    assert not (home / "new").exists()  # refused before anything was created
    assert machine.load()["library_dir"] == "default"  # and nothing was saved


def test_relative_paths_and_unknown_keys_are_refused(home, make_service):
    c = TestClient(create_app(make_service(library=home / "lib")))
    r = c.post("/api/machine-settings", json={"changes": {"library_dir": "lib2"}})
    assert r.status_code == 400 and "full path" in r.json()["detail"]
    r = c.post("/api/machine-settings", json={"changes": {"colour": "blue"}})
    assert r.status_code == 400


def test_models_folder_change_is_saved_and_needs_a_restart(home, make_service):
    c = TestClient(create_app(make_service(library=home / "lib")))
    r = c.post("/api/machine-settings", json={"changes": {"models_dir": str(home / "nowhere")}})
    assert r.status_code == 400 and "doesn't exist" in r.json()["detail"]
    (home / "weights").mkdir()
    d = c.post("/api/machine-settings", json={"changes": {"models_dir": str(home / "weights")}}).json()
    assert d["models"]["restart_needed"] is True
    assert "u2net/u2net.onnx" in d["models"]["missing"]
    assert "u2net/birefnet-general-lite.onnx" in d["models"]["missing"]
    assert d["models"]["in_use"] == str(config.MODELS)  # this process keeps the old one


def test_back_to_default_library(home, make_service, monkeypatch):
    # Never the real default (the app's own library folder): opening it rewrites its queue.json.
    monkeypatch.setattr(machine, "default_library", lambda: home / "app-default")
    svc = make_service(library=home / "lib")
    c = TestClient(create_app(svc))
    machine.save(library_dir=str(home / "lib"))
    d = c.post("/api/machine-settings", json={"changes": {"library_dir": "default"}})
    assert d.status_code == 200 and machine.load()["library_dir"] == "default"
    assert d.json()["library"]["in_use"] == str(home / "app-default")


def test_pick_needs_the_desktop_window(home, make_service):
    c = TestClient(create_app(make_service(library=home / "lib")))
    r = c.post("/api/machine-settings/pick", json={"key": "library_dir"})
    assert r.status_code == 400 and "type the path" in r.json()["detail"]
    assert c.get("/api/info").json()["dialogs"] is False


def test_pick_uses_the_right_dialog(home, make_service):
    app = create_app(make_service(library=home / "lib"))
    calls = []
    app.state.pick_dialog = lambda kind, start: calls.append((kind, start)) or str(home / "picked")
    c = TestClient(app)
    assert c.post("/api/machine-settings/pick", json={"key": "models_dir"}).json() == {"path": str(home / "picked")}
    c.post("/api/machine-settings/pick", json={"key": "comfy_python"})
    c.post("/api/machine-settings/pick", json={"key": "comfy_model_paths_file"})
    assert [k for k, _ in calls] == ["folder", "python", "yaml"]
    assert c.post("/api/machine-settings/pick", json={"key": "nope"}).status_code == 400
