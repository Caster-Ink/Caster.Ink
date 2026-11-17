"""The first-run screen's backend and API (caster/setup_page.py): licences, what is missing, the download.
No network and no real download process: fake mode pretends, and real mode is only asked what is missing.
Machine settings go to pytest's temporary folder."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from caster import downloads, machine, setup_page
from caster.api import create_app
from conftest import wait_for
from test_downloads import MANIFEST, Server


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CASTER_SETTINGS_DIR", str(tmp_path / "settings"))
    return tmp_path


def client(make_service, setup):
    return TestClient(create_app(make_service(start=False), setup=setup))


def test_the_screen_is_off_unless_asked_for(home, make_service):
    c = TestClient(create_app(make_service(start=False)))  # as the other tests and plain --fake make it
    assert c.get("/api/setup/status").json() == {"needed": False}
    assert c.post("/api/setup/accept").status_code == 400
    assert machine.licences_accepted() is None


def test_fake_setup_goes_from_licences_to_a_finished_download(home, make_service):
    setup = setup_page.Setup("fake", fake_seconds=0.6)
    c = client(make_service, setup)
    s = c.get("/api/setup/status").json()
    assert s["needed"] and s["fake"] and not s["accepted"] and s["download"]["state"] == "idle"
    assert s["models"]["missing_bytes"] == s["models"]["bytes"] > 20 * 2**30  # everything is to download
    assert [lic["id"] for lic in s["licences"]] == ["hunyuan", "openrail", "permissive"]

    r = c.post("/api/setup/download", json={"optional": []})
    assert r.status_code == 400 and "Accept the licences first" in r.json()["detail"]

    s = c.post("/api/setup/accept").json()
    assert s["accepted"] and s["accepted_at"]
    assert machine.licences_accepted()["version"] == setup_page.LICENCES_VERSION

    s = c.post("/api/setup/download", json={"optional": []}).json()
    assert s["download"]["state"] == "running" and s["download"]["total_bytes"] == s["models"]["bytes"]
    s = c.post("/api/setup/pause").json()
    assert s["download"]["state"] == "paused" and s["needed"]
    paused_at = s["download"]["done_bytes"]
    time.sleep(0.2)
    assert c.get("/api/setup/status").json()["download"]["done_bytes"] == paused_at  # a paused download stands still
    c.post("/api/setup/download", json={"optional": []})
    s = wait_for(lambda: (lambda d: d if d["download"]["state"] == "done" else None)(c.get("/api/setup/status").json()),
                 what="the pretend download")
    assert not s["needed"] and s["models"]["ready"] and s["models"]["missing_bytes"] == 0


def test_an_optional_model_adds_its_size_and_an_unknown_one_is_refused(home, make_service):
    setup = setup_page.Setup("fake", fake_seconds=30)
    c = client(make_service, setup)
    c.post("/api/setup/accept")
    plain = c.get("/api/setup/status").json()["models"]["bytes"]
    s = c.post("/api/setup/download", json={"optional": ["hunyuan3d-2mv"]}).json()
    assert s["optional"] == ["hunyuan3d-2mv"] and s["download"]["total_bytes"] > plain + 4 * 2**30
    r = c.post("/api/setup/download", json={"optional": ["sdxl-base"]})
    assert r.status_code == 400 and "not an optional model" in r.json()["detail"]


def test_the_acceptance_is_kept_in_the_settings_file_and_survives_other_saves(home):
    assert machine.ensure_file() and machine.LICENCES_KEY not in json.loads(machine.settings_file().read_text("utf-8"))
    stored = machine.accept_licences(3)
    assert stored["version"] == 3 and stored["at"]
    machine.save(library_dir=str(home / "lib"), safe_mode_always=True)
    assert machine.licences_accepted() == stored
    raw = json.loads(machine.settings_file().read_text("utf-8"))
    raw[machine.LICENCES_KEY] = "yes"  # not what Caster.Ink writes: read as not accepted
    machine.settings_file().write_text(json.dumps(raw), encoding="utf-8")
    assert machine.licences_accepted() is None


def test_an_older_acceptance_asks_again(home, make_service):
    machine.accept_licences(setup_page.LICENCES_VERSION - 1)
    c = client(make_service, setup_page.Setup("fake"))
    assert c.get("/api/setup/status").json()["accepted"] is False
    assert c.post("/api/setup/download", json={}).status_code == 400


def test_real_mode_reports_what_the_chosen_models_folder_lacks(home, make_service, monkeypatch):
    monkeypatch.setattr(downloads, "_manifest", MANIFEST)
    models = home / "models"
    models.mkdir()
    machine.save(models_dir=str(models))
    setup = setup_page.Setup("real", work_dir=home / "work")
    c = client(make_service, setup)
    s = c.get("/api/setup/status").json()
    assert s["needed"] and not s["fake"] and s["models_dir"] == str(models)
    assert s["restart_needed"]  # chosen after this process read its models folder
    assert s["free_bytes"] > 0 and s["download"]["state"] == "idle"
    assert [m["id"] for m in s["models"]["models"]] == ["one", "extra", "cut"]

    downloads.run(models, opener=Server(), manifest=MANIFEST)  # as if the download had run
    s = c.get("/api/setup/status").json()
    assert not s["needed"] and s["models"]["ready"]


def test_real_mode_refuses_to_start_without_enough_free_space(home, make_service, monkeypatch):
    monkeypatch.setattr(downloads, "_manifest", MANIFEST)
    monkeypatch.setattr(setup_page, "free_bytes", lambda path: 10)
    started = []
    setup = setup_page.Setup("real", work_dir=home / "work")
    monkeypatch.setattr(setup.downloader, "start", lambda *a, **k: started.append(a))
    machine.accept_licences(setup_page.LICENCES_VERSION)
    c = client(make_service, setup)
    r = c.post("/api/setup/download", json={})
    assert r.status_code == 400 and "Not enough free space" in r.json()["detail"] and not started
    monkeypatch.setattr(setup_page, "free_bytes", lambda path: 10**9)
    assert c.post("/api/setup/download", json={}).status_code == 200
    assert started == [(machine.resolve().models_dir, ())]


def test_free_space_is_read_from_the_nearest_folder_that_exists(tmp_path):
    assert setup_page.free_bytes(tmp_path / "not" / "made" / "yet") == setup_page.free_bytes(tmp_path) > 0


def test_only_the_listed_licence_pages_can_be_opened(home, make_service, monkeypatch):
    opened = []
    monkeypatch.setattr(setup_page.desktop, "open_path", opened.append)
    c = client(make_service, setup_page.Setup("fake"))
    assert c.post("/api/setup/open-licence", json={"id": "openrail"}).status_code == 200
    assert opened == [next(lic["link"] for lic in setup_page.LICENCES if lic["id"] == "openrail")]
    assert c.post("/api/setup/open-licence", json={"id": "https://example.invalid"}).status_code == 400
    assert len(opened) == 1
