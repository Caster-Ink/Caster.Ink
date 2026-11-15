import io

from fastapi.testclient import TestClient
from PIL import Image

from caster.api import create_app
from conftest import wait_for


def client(svc):
    return TestClient(create_app(svc))


def run_state(c, run_id):
    return c.get(f"/api/runs/{run_id}").json()["state"]


def png_bytes(mode="RGB"):
    buf = io.BytesIO()
    Image.new(mode, (64, 64), (10, 200, 30) if mode == "RGB" else (10, 200, 30, 255)).save(buf, "PNG")
    return buf.getvalue()


def test_prompt_pick_cast_flow(make_service):
    c = client(make_service())
    r = c.post("/api/runs/prompt", json={"prompt": "oak barrel", "style": "toon", "seed": 100}).json()
    rid = r["id"]
    wait_for(lambda: run_state(c, rid) == "waiting_pick", what="concepts")
    run = c.get(f"/api/runs/{rid}").json()
    assert [t["seed"] for t in run["concepts"]["takes"]] == [100, 101, 102, 103]
    assert run["concepts"]["full_prompt"].startswith("cartoon toon-shaded 3D model of oak barrel")
    assert c.get(f"/files/{rid}/concepts/take_1.png").status_code == 200

    c.post(f"/api/runs/{rid}/pick", json={"take": 3, "seed": 7})
    wait_for(lambda: run_state(c, rid) == "done", what="cast")
    run = c.get(f"/api/runs/{rid}").json()
    assert run["picked_take"] == 3 and run["input"] == "concepts/take_3.png"
    assert run["cast"]["seed"] == 7
    for f in ("shape", "model", "thumb"):
        assert c.get(f"/files/{rid}/{run['files'][f]}").status_code == 200


def test_redraw_appends_takes(make_service):
    c = client(make_service())
    rid = c.post("/api/runs/prompt", json={"prompt": "crate"}).json()["id"]
    wait_for(lambda: run_state(c, rid) == "waiting_pick")
    c.post(f"/api/runs/{rid}/redraw")
    wait_for(lambda: len(c.get(f"/api/runs/{rid}").json()["concepts"]["takes"]) == 8, what="redraw")
    takes = c.get(f"/api/runs/{rid}").json()["concepts"]["takes"]
    assert [t["take"] for t in takes] == list(range(1, 9))
    assert takes[4]["file"] == "concepts/take_5.png"


def test_image_upload_casts_directly(make_service):
    c = client(make_service())
    r = c.post("/api/runs/image", files={"file": ("photo.png", png_bytes(), "image/png")}).json()
    assert r["source"] == "image"
    wait_for(lambda: run_state(c, r["id"]) == "done", what="cast from upload")
    assert c.get(f"/api/runs/{r['id']}").json()["input"] == "input.png"


def test_bad_upload_is_rejected(make_service):
    c = client(make_service())
    resp = c.post("/api/runs/image", files={"file": ("x.png", b"not an image", "image/png")})
    assert resp.status_code == 400
    assert c.get("/api/runs").json() == []


def test_batch_auto_pick_skips_takes_that_fail_the_crop_check(make_service):
    svc = make_service(concepts={"fail_takes": {1}})
    c = client(svc)
    b = c.post("/api/batches", json={"prompts": ["a", "b", "", "c"], "auto_pick": True}).json()
    assert len(b["runs"]) == 3  # empty line ignored
    wait_for(lambda: all(run_state(c, r) == "done" for r in b["runs"]), timeout=20, what="batch")
    for rid in b["runs"]:
        assert c.get(f"/api/runs/{rid}").json()["picked_take"] == 2
    kinds = [j["kind"] for j in c.get("/api/queue").json()["jobs"]]
    assert kinds == ["concepts"] * 3 + ["cast"] * 6  # one switch between model families; a shape and a texture step each


def test_batch_pick_myself_waits(make_service):
    c = client(make_service())
    b = c.post("/api/batches", json={"prompts": ["a", "b"], "auto_pick": False}).json()
    wait_for(lambda: all(run_state(c, r) == "waiting_pick" for r in b["runs"]), what="concepts")
    assert all(j["kind"] == "concepts" for j in c.get("/api/queue").json()["jobs"])


def test_auto_pick_with_no_passing_take_waits_for_the_user(make_service):
    c = client(make_service(concepts={"fail_takes": {1, 2, 3, 4}}))
    rid = c.post("/api/batches", json={"prompts": ["a"], "auto_pick": True}).json()["runs"][0]
    wait_for(lambda: run_state(c, rid) == "waiting_pick")
    assert "no take passed" in c.get(f"/api/runs/{rid}").json()["note"]


def test_gpu_busy_waits_for_continue(make_service):
    calls = []

    def probe():
        calls.append(1)
        return "in use by game.exe (PID 42)"

    c = client(make_service(gpu_probe=probe))
    rid = c.post("/api/runs/prompt", json={"prompt": "x"}).json()["id"]
    wait_for(lambda: run_state(c, rid) == "waiting_gpu", what="gpu_busy")
    job = c.get(f"/api/runs/{rid}").json()["jobs"][0]
    assert job["state"] == "gpu_busy" and "game.exe" in job["gpu_reason"]
    assert c.get("/api/status").json()["current"]["id"] == job["id"]
    c.post(f"/api/jobs/{job['id']}/gpu-continue")
    wait_for(lambda: run_state(c, rid) == "waiting_pick", what="continue")
    assert len(calls) == 1  # Continue skips the check for that job


def test_gpu_busy_cancel(make_service):
    c = client(make_service(gpu_probe=lambda: "busy"))
    rid = c.post("/api/runs/prompt", json={"prompt": "x"}).json()["id"]
    wait_for(lambda: run_state(c, rid) == "waiting_gpu")
    jid = c.get(f"/api/runs/{rid}").json()["jobs"][0]["id"]
    assert c.post(f"/api/jobs/{jid}/cancel").json()["state"] == "cancelled"
    assert run_state(c, rid) == "cancelled"


def test_cancel_running_job_between_stages(make_service):
    c = client(make_service(concepts={"delay": 0.3}))
    rid = c.post("/api/runs/prompt", json={"prompt": "x"}).json()["id"]
    jid = c.get(f"/api/runs/{rid}").json()["jobs"][0]["id"]
    wait_for(lambda: c.get(f"/api/runs/{rid}").json()["jobs"][0]["state"] == "running")
    c.post(f"/api/jobs/{jid}/cancel")
    wait_for(lambda: c.get(f"/api/runs/{rid}").json()["jobs"][0]["state"] == "cancelled", what="cancel")


def test_engine_failure_marks_job_and_run_failed_and_retry_works(make_service):
    svc = make_service(concepts={"crash": True})
    c = client(svc)
    rid = c.post("/api/runs/prompt", json={"prompt": "x"}).json()["id"]
    wait_for(lambda: run_state(c, rid) == "failed")
    run = c.get(f"/api/runs/{rid}").json()
    assert "fake engine crash" in run["error"]
    assert c.post(f"/api/jobs/{run['jobs'][0]['id']}/retry").json()["state"] == "queued"


def test_pause_resume_and_move(make_service):
    c = client(make_service())
    c.post("/api/queue/pause")
    ids = [c.post("/api/runs/prompt", json={"prompt": p}).json()["id"] for p in ("a", "b", "c")]
    jobs = c.get("/api/queue").json()["jobs"]
    c.post(f"/api/jobs/{jobs[2]['id']}/move", json={"index": 0})
    assert c.get("/api/queue").json()["jobs"][0]["run_id"] == ids[2]
    assert all(run_state(c, i) == "queued" for i in ids)  # paused: nothing ran
    c.post("/api/queue/resume")
    wait_for(lambda: all(run_state(c, i) == "waiting_pick" for i in ids))


def test_queue_survives_restart(make_service, tmp_path):
    lib = tmp_path / "shared"
    svc = make_service(library=lib)
    c = client(svc)
    c.post("/api/queue/pause")
    rid = c.post("/api/runs/prompt", json={"prompt": "kept"}).json()["id"]
    svc.shutdown()
    svc2 = make_service(library=lib)  # "reopen the app"
    c2 = client(svc2)
    assert c2.get("/api/status").json()["paused"] is True
    c2.post("/api/queue/resume")
    wait_for(lambda: run_state(c2, rid) == "waiting_pick", what="resumed after restart")


def test_recast_creates_new_run_and_keeps_old(make_service):
    c = client(make_service())
    rid = c.post("/api/runs/prompt", json={"prompt": "x"}).json()["id"]
    wait_for(lambda: run_state(c, rid) == "waiting_pick")
    c.post(f"/api/runs/{rid}/pick", json={"take": 1})
    wait_for(lambda: run_state(c, rid) == "done")
    new = c.post(f"/api/runs/{rid}/recast", json={"seed": 99}).json()
    assert new["parent"] == rid and new["source"] == "recast"
    wait_for(lambda: run_state(c, new["id"]) == "done")
    assert c.get(f"/api/runs/{new['id']}").json()["cast"]["seed"] == 99
    assert run_state(c, rid) == "done"


def test_delete_run_and_404(make_service):
    c = client(make_service())
    rid = c.post("/api/runs/prompt", json={"prompt": "x"}).json()["id"]
    wait_for(lambda: run_state(c, rid) == "waiting_pick")
    assert c.delete(f"/api/runs/{rid}").status_code == 200
    assert c.get(f"/api/runs/{rid}").status_code == 404
    assert c.post("/api/runs/nope/pick", json={"take": 1}).status_code == 404


def test_validation_errors(make_service):
    c = client(make_service())
    assert c.post("/api/runs/prompt", json={"prompt": "  "}).status_code == 400
    assert c.post("/api/runs/prompt", json={"prompt": "x", "style": "nope"}).status_code == 400
    rid = c.post("/api/runs/prompt", json={"prompt": "x"}).json()["id"]
    wait_for(lambda: run_state(c, rid) == "waiting_pick")
    assert c.post(f"/api/runs/{rid}/pick", json={"take": 9}).status_code == 400


def test_weighting_option_reaches_the_concept_job(make_service):
    svc = make_service(start=False)  # jobs stay queued, so their params can be read
    one = svc.create_from_prompt("(oak:1.3) barrel", options={"weighting": True})
    assert one["options"]["weighting"] is True
    batch = svc.add_batch(["a", "b"], options={"weighting": True})
    plain = svc.create_from_prompt("crate")
    params = {j["run_id"]: j["params"] for j in svc.jobs.jobs if j["kind"] == "concepts"}
    assert params[one["id"]]["weighting"] is True
    assert all(params[rid]["weighting"] is True for rid in batch["runs"])
    assert params[plain["id"]]["weighting"] is False


def test_recipes_from_before_weighting_read_as_off():
    from caster.service import _options_of
    assert _options_of({})["weighting"] is False
    assert _options_of({"options": {"review_cutout": True}})["weighting"] is False


def white_edges_on(svc, style_id="realistic"):
    """No shipped style uses the white-edge start since 2026-11-13 (it mounted long objects on boards), but a user
    can still set it in styles.json. This turns it on for one style in this service's own copy of the styles."""
    next(s for s in svc.styles["styles"] if s["id"] == style_id)["start"] = "white_edges"


def test_new_prompt_runs_in_a_white_edge_style_use_the_white_edge_start(make_service):
    svc = make_service(start=False)  # jobs stay queued, so their params can be read
    white_edges_on(svc)
    one = svc.create_from_prompt("crate", style="realistic")
    batch = svc.add_batch(["a", "b"], style="realistic")
    assert one["concept_start"] == "white_edges"
    params = {j["run_id"]: j["params"] for j in svc.jobs.jobs if j["kind"] == "concepts"}
    assert params[one["id"]]["start"] == "white_edges"
    assert all(params[rid]["start"] == "white_edges" for rid in batch["runs"])
    assert all(svc.lib.read(rid)["concept_start"] == "white_edges" for rid in batch["runs"])


def test_freeform_runs_use_plain_noise(make_service):
    """Freeform went back to plain noise on 2026-11-13 (all styles did): white edges mounted long objects on boards
    (spike/mounted_check.py). Freeform is also the default style, for single runs and batches."""
    svc = make_service(start=False)
    one = svc.create_from_prompt("a war hammer")
    batch = svc.add_batch(["a sword", "a spear"])
    params = {j["run_id"]: j["params"] for j in svc.jobs.jobs if j["kind"] == "concepts"}
    assert one["style"] == "freeform" and one["concept_start"] == "noise"
    assert params[one["id"]]["start"] == "noise"
    assert all(params[rid]["start"] == "noise" for rid in batch["runs"])
    assert all(svc.lib.read(rid)["concept_start"] == "noise" for rid in batch["runs"])


def test_every_shipped_style_uses_plain_noise(make_service):
    svc = make_service(start=False)
    ids = [s["id"] for s in svc.styles["styles"]]
    runs = {s: svc.create_from_prompt("fox", style=s) for s in ids}
    params = {j["run_id"]: j["params"] for j in svc.jobs.jobs if j["kind"] == "concepts"}
    for style in ids:
        assert runs[style]["concept_start"] == "noise" and params[runs[style]["id"]]["start"] == "noise"


def test_style_start_settings():
    from caster import styles
    data = styles.load()
    starts = {s["id"]: styles.concept_start(s["id"], data) for s in data["styles"]}
    assert starts == {k: "noise" for k in ("freeform", "realistic", "hand_painted", "toon", "low_poly", "voxel",
                                           "chibi", "sci_fi", "dark_fantasy", "clay")}
    assert all(s["start"] == "noise" for s in data["styles"])  # written out, so a user can see where to change it
    plain = {"styles": [{"id": "x", "lead": "", "tail": ""}, {"id": "y", "lead": "", "tail": "", "start": "grey"}]}
    assert styles.concept_start("x", plain) == "noise"
    import pytest
    with pytest.raises(ValueError, match="unknown start"):
        styles.concept_start("y", plain)


def test_takes_record_their_start_and_old_runs_redraw_with_plain_noise(make_service):
    svc = make_service()
    white_edges_on(svc)
    c = client(svc)
    rid = c.post("/api/runs/prompt", json={"prompt": "crate", "style": "realistic"}).json()["id"]
    wait_for(lambda: run_state(c, rid) == "waiting_pick")
    assert [t["start"] for t in c.get(f"/api/runs/{rid}").json()["concepts"]["takes"]] == ["white_edges"] * 4
    old = svc.lib.read(rid)  # make it look like a run from before 2026-11-12
    del old["concept_start"]
    svc.lib.write(rid, old)
    c.post(f"/api/runs/{rid}/redraw")
    wait_for(lambda: len(c.get(f"/api/runs/{rid}").json()["concepts"]["takes"]) == 8, what="redraw")
    takes = c.get(f"/api/runs/{rid}").json()["concepts"]["takes"]
    assert [t["start"] for t in takes[4:]] == ["noise"] * 4
    assert "concept_start" not in svc.lib.read(rid)


def test_runs_made_with_white_edges_keep_them_on_redraw_after_the_style_changed(make_service):
    """Runs from 2026-11-12 and 2026-11-13 have concept_start white_edges in their recipe; their Redraw keeps it,
    even though the style now says noise."""
    from caster import styles
    svc = make_service()
    white_edges_on(svc)
    c = client(svc)
    rid = c.post("/api/runs/prompt", json={"prompt": "a war hammer", "style": "realistic"}).json()["id"]
    wait_for(lambda: run_state(c, rid) == "waiting_pick")
    svc.styles = styles.load()  # the shipped styles: realistic is noise again
    assert styles.concept_start("realistic", svc.styles) == "noise"
    c.post(f"/api/runs/{rid}/redraw")
    wait_for(lambda: len(c.get(f"/api/runs/{rid}").json()["concepts"]["takes"]) == 8, what="redraw")
    takes = c.get(f"/api/runs/{rid}").json()["concepts"]["takes"]
    assert [t["start"] for t in takes] == ["white_edges"] * 8
    assert svc.lib.read(rid)["concept_start"] == "white_edges"


def test_pick_with_ui_options_keeps_the_concept_start(make_service):
    svc = make_service()
    white_edges_on(svc)
    c = client(svc)
    rid = c.post("/api/runs/prompt", json={"prompt": "crate", "style": "realistic"}).json()["id"]
    wait_for(lambda: run_state(c, rid) == "waiting_pick")
    c.post(f"/api/runs/{rid}/pick", json={"take": 1, "options": {"review_cutout": False}})
    wait_for(lambda: run_state(c, rid) == "done", what="cast")
    assert c.get(f"/api/runs/{rid}").json()["concept_start"] == "white_edges"


def test_worker_idles_out_and_restarts(make_service):
    svc = make_service(idle_timeout=0.3)
    c = client(svc)
    rid = c.post("/api/runs/prompt", json={"prompt": "x"}).json()["id"]
    wait_for(lambda: run_state(c, rid) == "waiting_pick")
    wait_for(lambda: svc.worker.state == "stopped", what="idle exit")
    c.post(f"/api/runs/{rid}/pick", json={"take": 1})
    wait_for(lambda: run_state(c, rid) == "done", what="restart after idle")
    assert svc.worker.starts >= 2
