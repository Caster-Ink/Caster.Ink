import json

from fastapi.testclient import TestClient

from caster.api import create_app
from caster.record import RecordMiddleware, Recorder
from conftest import wait_for
from test_service_api import png_bytes


def recording_client(svc, folder):
    app = create_app(svc)
    app.add_middleware(RecordMiddleware, recorder=Recorder(folder))
    return TestClient(app)


def read_tape(folder):
    return [json.loads(line) for line in (folder / "tape.jsonl").read_text(encoding="utf-8").splitlines()]


def test_records_json_exchanges_in_order(make_service, tmp_path):
    rec = tmp_path / "rec"
    c = recording_client(make_service(), rec)
    rid = c.post("/api/runs/prompt", json={"prompt": "oak barrel", "seed": 100}).json()["id"]
    wait_for(lambda: c.get(f"/api/runs/{rid}").json()["state"] == "waiting_pick", what="concepts")

    tape = read_tape(rec)
    first = tape[0]
    assert (first["method"], first["path"], first["status"]) == ("POST", "/api/runs/prompt", 200)
    assert first["req"] == {"prompt": "oak barrel", "seed": 100}
    assert first["resp"]["id"] == rid
    assert tape[-1]["resp"]["state"] == "waiting_pick"
    assert [e["t"] for e in tape] == sorted(e["t"] for e in tape)
    assert json.loads((rec / "meta.json").read_text())["format"] == 1


def test_files_become_blobs_stored_once(make_service, tmp_path):
    rec = tmp_path / "rec"
    c = recording_client(make_service(), rec)
    rid = c.post("/api/runs/prompt", json={"prompt": "crate"}).json()["id"]
    wait_for(lambda: c.get(f"/api/runs/{rid}").json()["state"] == "waiting_pick")
    served = [c.get(f"/files/{rid}/concepts/take_1.png").content for _ in range(2)]

    entries = [e for e in read_tape(rec) if e["path"].startswith("/files/")]
    assert len(entries) == 2 and entries[0]["blob"] == entries[1]["blob"]
    assert entries[0]["blob"].endswith(".png") and entries[0]["resp"] is None
    assert (rec / "blobs" / entries[0]["blob"]).read_bytes() == served[0]
    assert len(list((rec / "blobs").iterdir())) == 1


def test_uploads_and_errors_are_recorded(make_service, tmp_path):
    rec = tmp_path / "rec"
    c = recording_client(make_service(), rec)
    c.post("/api/runs/image", files={"file": ("photo.png", png_bytes(), "image/png")})
    c.get("/api/runs/no-such-run")

    upload, missing = read_tape(rec)
    assert upload["req_blob"] and upload["req_type"].startswith("multipart/form-data")
    assert missing["status"] == 404 and "not found" in missing["resp"]["detail"]


def test_ui_docs_and_settings_are_not_recorded(make_service, tmp_path):
    rec = tmp_path / "rec"
    c = recording_client(make_service(), rec)
    c.get("/api/openapi.json")
    c.get("/api/machine-settings")
    c.get("/api/status")
    assert [e["path"] for e in read_tape(rec)] == ["/api/status"]


def test_the_library_folder_is_scrubbed_as_it_is_written(make_service, tmp_path):
    rec, lib = tmp_path / "rec", tmp_path / "library"
    app = create_app(make_service(library=lib))
    app.add_middleware(RecordMiddleware, recorder=Recorder(rec, library=lib))
    c = TestClient(app)
    c.get("/api/info")
    rid = c.post("/api/runs/prompt", json={"prompt": "crate"}).json()["id"]
    wait_for(lambda: c.get(f"/api/runs/{rid}").json()["state"] == "waiting_pick")
    c.get("/api/queue")
    text = (rec / "tape.jsonl").read_text(encoding="utf-8")
    assert json.dumps(str(lib))[1:-1] not in text and str(tmp_path) not in text
    assert read_tape(rec)[0]["resp"]["library"] == "C:\\Users\\you\\Caster.Ink\\library"
