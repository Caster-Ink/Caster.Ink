"""Extra views: fake engines and a fake ComfyUI. CPU only, except the Job Object test, which starts a sleeping Python."""
import ctypes
import io
import sys
import types

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from caster import machine, views
from caster.api import create_app
from caster.engines import base, comfy, paint, qwen
from conftest import wait_for


def png():
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 40, 40)).save(buf, "PNG")
    return buf.getvalue()


def state(svc, rid):
    return svc.lib.read(rid)["state"]


def until(svc, rid, wanted):
    wait_for(lambda: state(svc, rid) == wanted, what=f"state {wanted}, last {state(svc, rid)}")


def upload(svc, **options):
    return svc.create_from_image(png(), "thing.png", options={"extra_views": True, **options})["id"]


def job_kinds(svc, rid):
    return [(j["kind"], j["params"].get("step")) for j in svc.run(rid)["jobs"]]


# ---- the view table ---------------------------------------------------------------------------

def test_qwen_left_is_2mv_right_and_azimuth_270():
    assert "left side view" in views.VIEWS["right"]["prompt"] and views.VIEWS["right"]["index"] == 3
    assert "right side view" in views.VIEWS["left"]["prompt"] and views.VIEWS["left"]["index"] == 1
    assert "back view" in views.VIEWS["back"]["prompt"] and views.VIEWS["back"]["index"] == 2


def test_workflows_use_the_right_add_ons():
    relight, view = views.relight_workflow("a.png", 1, "p"), views.view_workflow("a.png", "back", 1, "p")
    assert "109" not in relight and relight["102"]["inputs"]["model"] == ["108", 0]
    assert view["109"]["inputs"]["lora_name"] == views.ANGLE_LORA and view["102"]["inputs"]["model"] == ["109", 0]
    assert view["106"]["inputs"]["steps"] == 4 and view["106"]["inputs"]["cfg"] == 1
    assert view["112"]["inputs"]["prompt"] == views.VIEWS["back"]["prompt"]


# ---- flow -------------------------------------------------------------------------------------

def test_extra_views_off_is_unchanged(make_service):
    svc = make_service()
    rid = svc.create_from_image(png(), "a.png")["id"]
    until(svc, rid, "done")
    assert job_kinds(svc, rid) == [("cast", "shape"), ("cast", "texture")]
    assert svc.lib.read(rid).get("views") is None


def test_review_on_stops_after_relighting_before_making_views(make_service):
    svc = make_service()
    rid = upload(svc)
    until(svc, rid, "waiting_views")
    r = svc.lib.read(rid)
    assert list(r["views"]) == ["front"]
    assert [t["kind"] for t in svc.run(rid)["jobs"][0]["params"]["tasks"]] == ["relight"]


def test_full_flow_with_review(make_service):
    svc = make_service()
    rid = upload(svc)
    until(svc, rid, "waiting_views")
    svc.make_views(rid)
    wait_for(lambda: len(svc.lib.read(rid)["views"]) == 4 and state(svc, rid) == "waiting_views", what="views made")
    svc.continue_from_views(rid)
    until(svc, rid, "done")
    assert job_kinds(svc, rid) == [("views", None), ("views", None), ("cast_mv", "shape"), ("cast_mv", "texture")]
    jobs = svc.run(rid)["jobs"]
    assert set(jobs[2]["params"]["views"]) == {"back", "left", "right"}
    assert jobs[2]["params"]["image"] == "views/front_nobg.png" and jobs[2]["params"]["cutout_ready"] is True
    assert jobs[3]["params"]["front"] == "views/front_nobg.png" and set(jobs[3]["params"]["colour_views"]) == {"back", "left", "right"}


def test_review_off_runs_through(make_service):
    svc = make_service()
    rid = upload(svc, review_views=False)
    until(svc, rid, "done")
    tasks = svc.run(rid)["jobs"][0]["params"]["tasks"]
    assert [t.get("view", t["kind"]) for t in tasks] == ["relight", "back", "left", "right"]


def test_view_set_is_respected(make_service):
    svc = make_service()
    rid = upload(svc, review_views=False, view_set=["back", "right"])
    until(svc, rid, "done")
    assert set(svc.run(rid)["jobs"][-1]["params"]["colour_views"]) == {"back", "right"}


def test_auto_pick_batch_never_stops(make_service):
    svc = make_service()
    rid = svc.add_batch(["a thing"], auto_pick=True, options={"extra_views": True, "review_views": True})["runs"][0]
    until(svc, rid, "done")


def test_relight_off_uses_the_cutout_as_front(make_service):
    svc = make_service()
    rid = upload(svc, relight_front=False)
    until(svc, rid, "waiting_views")
    assert svc.lib.read(rid)["views"]["front"]["source"] == "original"
    assert svc.run(rid)["jobs"] == []  # nothing has used the GPU
    assert (svc.lib.dir(rid) / "views" / "front_nobg.png").is_file()


def test_own_image_fills_a_slot_and_qwen_skips_it(make_service):
    svc = make_service()
    rid = upload(svc)
    until(svc, rid, "waiting_views")
    svc.upload_view(rid, "back", png())
    assert svc.lib.read(rid)["views"]["back"]["source"] == "upload"
    svc.make_views(rid)
    wait_for(lambda: len(svc.lib.read(rid)["views"]) == 4 and state(svc, rid) == "waiting_views", what="views made")
    last = svc.run(rid)["jobs"][-1]["params"]["tasks"]
    assert [t["view"] for t in last] == ["left", "right"]
    assert svc.lib.read(rid)["views"]["back"]["source"] == "upload"


def test_redo_replaces_only_that_view(make_service):
    svc = make_service()
    rid = upload(svc)
    until(svc, rid, "waiting_views")
    svc.make_views(rid)
    wait_for(lambda: len(svc.lib.read(rid)["views"]) == 4 and state(svc, rid) == "waiting_views", what="views made")
    before = svc.lib.read(rid)["views"]
    svc.make_views(rid, ["back"])
    wait_for(lambda: svc.lib.read(rid)["views"]["back"]["seed"] != before["back"]["seed"] and state(svc, rid) == "waiting_views", what="redo")
    after = svc.lib.read(rid)["views"]
    assert after["left"] == before["left"] and after["right"] == before["right"]


def test_solid_windows_option_edits_side_views_only(make_service):
    svc = make_service()
    rid = upload(svc, review_views=False, solid_windows=True)
    until(svc, rid, "done")
    tasks = svc.run(rid)["jobs"][0]["params"]["tasks"]
    assert [(t["kind"], t.get("view")) for t in tasks] == [("relight", None), ("view", "back"), ("view", "left"), ("solid", "left"), ("view", "right"), ("solid", "right")]
    have = svc.lib.read(rid)["views"]
    assert have["left"]["solid"] is True and have["right"]["solid"] is True and have["back"]["solid"] is False
    assert have["left"]["source"] == "qwen" and "seed" in have["left"]


def test_solid_windows_off_by_default(make_service):
    svc = make_service()
    rid = upload(svc, review_views=False)
    until(svc, rid, "done")
    assert all(t["kind"] != "solid" for t in svc.run(rid)["jobs"][0]["params"]["tasks"])


def test_make_glass_solid_on_one_view_keeps_its_source(make_service):
    svc = make_service()
    rid = upload(svc)
    until(svc, rid, "waiting_views")
    svc.upload_view(rid, "right", png())
    svc.solid_view(rid, "right")
    wait_for(lambda: svc.lib.read(rid)["views"]["right"].get("solid") is True and state(svc, rid) == "waiting_views", what="solid edit")
    assert svc.lib.read(rid)["views"]["right"]["source"] == "upload"
    assert [t["kind"] for t in svc.run(rid)["jobs"][-1]["params"]["tasks"]] == ["solid"]


def test_redo_after_solid_clears_the_flag(make_service):
    svc = make_service()
    rid = upload(svc, solid_windows=False)
    until(svc, rid, "waiting_views")
    svc.make_views(rid)
    wait_for(lambda: len(svc.lib.read(rid)["views"]) == 4 and state(svc, rid) == "waiting_views", what="views")
    svc.solid_view(rid, "left")
    wait_for(lambda: svc.lib.read(rid)["views"]["left"].get("solid") is True and state(svc, rid) == "waiting_views", what="solid")
    svc.make_views(rid, ["left"])
    wait_for(lambda: svc.lib.read(rid)["views"]["left"].get("solid") is False and state(svc, rid) == "waiting_views", what="redo")


def test_solid_needs_an_existing_view(make_service):
    svc = make_service()
    rid = upload(svc)
    until(svc, rid, "waiting_views")
    with pytest.raises(ValueError, match="no such view"):
        svc.solid_view(rid, "left")


def test_solid_workflow_has_no_angle_add_on():
    wf = views.solid_windows_workflow("a.png", 1, "p")
    assert "109" not in wf and wf["112"]["inputs"]["prompt"] == views.SOLID_WINDOWS_PROMPT


def test_continue_needs_at_least_one_view(make_service):
    svc = make_service()
    rid = upload(svc)
    until(svc, rid, "waiting_views")
    with pytest.raises(ValueError, match="at least one"):
        svc.continue_from_views(rid)


def test_clear_a_view(make_service):
    svc = make_service()
    rid = upload(svc)
    until(svc, rid, "waiting_views")
    svc.upload_view(rid, "left", png())
    svc.clear_view(rid, "left")
    assert "left" not in svc.lib.read(rid)["views"]


def test_cancel_during_views_returns_to_the_panel(make_service):
    svc = make_service(views={"delay": 0.4})
    rid = upload(svc, review_views=False)
    wait_for(lambda: [j for j in svc.run(rid)["jobs"] if j["state"] == "running"], what="views job running")
    svc.cancel_job(svc.run(rid)["jobs"][0]["id"])
    until(svc, rid, "waiting_views")


def test_qwen_failure_marks_the_run_failed(make_service):
    svc = make_service(views={"fail": True})
    rid = upload(svc)
    until(svc, rid, "failed")
    assert "fake Qwen failure" in svc.lib.read(rid)["error"]


def test_shell_review_with_extra_views_still_textures_from_views(make_service):
    svc = make_service()
    rid = upload(svc, review_views=False, review_shells=True)
    until(svc, rid, "waiting_shells")
    svc.submit_shells(rid)
    until(svc, rid, "done")
    last = svc.run(rid)["jobs"][-1]
    assert last["kind"] == "cast_mv" and last["params"]["colour_views"]


def test_cutout_review_comes_before_views(make_service):
    svc = make_service()
    rid = upload(svc, review_cutout=True)
    until(svc, rid, "waiting_cutout")
    svc.submit_cutout(rid)
    until(svc, rid, "waiting_views")


def test_old_recipe_without_options_still_casts(make_service):
    svc = make_service(start=False)
    r = svc.lib.new_run(source="image")
    assert "options" not in svc.lib.read(r["id"])
    assert svc.lib.read(r["id"]).get("views") is None


# ---- Match front light ------------------------------------------------------------------------

def views_made(svc, rid):
    svc.make_views(rid)
    wait_for(lambda: len(svc.lib.read(rid)["views"]) == 4 and state(svc, rid) == "waiting_views", what="views made")


def test_match_light_writes_new_files_and_undo_restores_the_entry(make_service):
    svc = make_service()
    rid = upload(svc)
    until(svc, rid, "waiting_views")
    views_made(svc, rid)
    run_dir = svc.lib.dir(rid)
    before = svc.lib.read(rid)["views"]["back"]
    own = (run_dir / before["nobg"]).read_bytes()
    entry = svc.match_view_light(rid, "back")["views"]["back"]
    assert entry["light_matched"] is True
    assert (entry["file"], entry["nobg"]) == ("views/back_lit.png", "views/back_lit_nobg.png")
    assert entry["unmatched"] == {"file": before["file"], "nobg": before["nobg"]}
    assert (run_dir / entry["file"]).is_file() and (run_dir / entry["nobg"]).is_file()
    assert (run_dir / before["nobg"]).read_bytes() == own  # the view's own file is untouched
    front = np.asarray(Image.open(run_dir / "views" / "front_nobg.png").convert("RGBA"))
    lit = np.asarray(Image.open(run_dir / entry["nobg"]).convert("RGBA"))
    assert np.array_equal(lit[..., 3], np.asarray(Image.open(run_dir / before["nobg"]).convert("RGBA"))[..., 3])
    assert abs(lit[..., :3][lit[..., 3] >= 128].mean() - front[..., :3][front[..., 3] >= 128].mean()) < 2
    assert svc.match_view_light(rid, "back")["views"]["back"] == entry  # matching twice changes nothing
    assert svc.match_view_light(rid, "back", on=False)["views"]["back"] == before
    others = svc.lib.read(rid)["views"]
    assert "light_matched" not in others["left"] and "light_matched" not in others["right"]


def test_matched_views_feed_the_shape_and_the_paint(make_service):
    svc = make_service()
    rid = upload(svc)
    until(svc, rid, "waiting_views")
    views_made(svc, rid)
    svc.match_view_light(rid, "left")
    svc.continue_from_views(rid)
    until(svc, rid, "done")
    jobs = svc.run(rid)["jobs"]
    assert jobs[-2]["params"]["views"]["left"] == "views/left_lit_nobg.png"
    assert jobs[-1]["params"]["colour_views"]["left"] == "views/left_lit_nobg.png"
    assert jobs[-1]["params"]["colour_views"]["back"] == "views/back_nobg.png"


def test_match_light_is_refused_for_an_empty_slot_or_the_wrong_state(make_service):
    svc = make_service()
    rid = upload(svc)
    until(svc, rid, "waiting_views")
    with pytest.raises(ValueError, match="no such view"):
        svc.match_view_light(rid, "left")
    with pytest.raises(ValueError, match="no such view"):
        svc.match_view_light(rid, "front")
    svc.upload_view(rid, "left", png())
    svc.continue_from_views(rid)
    until(svc, rid, "done")
    with pytest.raises(ValueError, match="not waiting for a views review"):
        svc.match_view_light(rid, "left")


def test_redo_upload_and_solid_each_leave_the_view_unmatched(make_service):
    svc = make_service()
    rid = upload(svc)
    until(svc, rid, "waiting_views")
    views_made(svc, rid)
    for name in ("back", "left", "right"):
        svc.match_view_light(rid, name)
    svc.make_views(rid, ["back"])
    wait_for(lambda: "light_matched" not in svc.lib.read(rid)["views"]["back"] and state(svc, rid) == "waiting_views", what="redo")
    assert svc.lib.read(rid)["views"]["back"]["nobg"] == "views/back_nobg.png"
    svc.upload_view(rid, "left", png())
    left = svc.lib.read(rid)["views"]["left"]
    assert "light_matched" not in left and "unmatched" not in left and left["nobg"] == "views/left_nobg.png"
    svc.solid_view(rid, "right")
    wait_for(lambda: svc.lib.read(rid)["views"]["right"].get("solid") is True and state(svc, rid) == "waiting_views", what="solid")
    right = svc.lib.read(rid)["views"]["right"]
    assert "light_matched" not in right and "unmatched" not in right
    assert (right["file"], right["nobg"]) == ("views/right.png", "views/right_nobg.png")
    assert svc.run(rid)["jobs"][-1]["params"]["tasks"][0]["image"] == "views/right.png"  # the solid edit worked on the view's own image


def test_api_match_light_on_and_off(make_service):
    svc = make_service()
    c = TestClient(create_app(svc))
    rid = upload(svc)
    until(svc, rid, "waiting_views")
    views_made(svc, rid)
    on = c.post(f"/api/runs/{rid}/views/back/light", json={"on": True})
    assert on.status_code == 200 and on.json()["views"]["back"]["light_matched"] is True
    off = c.post(f"/api/runs/{rid}/views/back/light", json={"on": False})
    assert off.status_code == 200 and "light_matched" not in off.json()["views"]["back"]
    assert c.post(f"/api/runs/{rid}/views/nonsense/light", json={"on": True}).status_code == 400


def test_api_views_flow(make_service):
    svc = make_service()
    c = TestClient(create_app(svc))
    rid = upload(svc)
    until(svc, rid, "waiting_views")
    info = c.get(f"/api/runs/{rid}/views").json()
    assert [s["view"] for s in info["slots"]] == ["back", "left", "right"] and info["front"]["nobg"] == "views/front_nobg.png"
    assert c.post(f"/api/runs/{rid}/views/back", files={"file": ("b.png", png(), "image/png")}).status_code == 200
    assert c.post(f"/api/runs/{rid}/views/nonsense", files={"file": ("b.png", png(), "image/png")}).status_code == 400
    assert c.post(f"/api/runs/{rid}/views/continue").status_code == 200
    until(svc, rid, "done")
    assert c.get(f"/api/runs/{rid}/views").status_code == 400


# ---- Qwen engine against a fake ComfyUI --------------------------------------------------------

class FakeServer:
    def __init__(self, tmp, polls_needed=1, fail=False, dies=False):
        self.input_dir, self.output_dir = tmp / "in", tmp / "out"
        self.input_dir.mkdir()
        self.output_dir.mkdir()
        self.polls_needed, self.fail, self.dies = polls_needed, fail, dies
        self.started = self.stopped = self.interrupted = False
        self.workflows = []
        self.polls = 0

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def check_alive(self):
        if self.dies:
            raise RuntimeError("ComfyUI stopped unexpectedly")

    def interrupt(self):
        self.interrupted = True

    def submit(self, workflow):
        self.workflows.append(workflow)
        self.polls = 0
        return str(len(self.workflows))

    def result(self, prompt_id):
        self.polls += 1
        if self.fail:
            raise RuntimeError("ComfyUI job failed")
        if self.polls < self.polls_needed:
            return None
        path = self.output_dir / f"{prompt_id}.png"
        Image.new("RGB", (64, 64), (90, 90, 90)).save(path)
        return path


class Ctx:
    def __init__(self, cancel_after=None):
        self.calls, self.cancel_after, self.stages = 0, cancel_after, []

    def progress(self, stage, *a):
        self.stages.append(stage)

    def check_cancel(self):
        self.calls += 1
        if self.cancel_after is not None and self.calls > self.cancel_after:
            raise base.JobCancelled()


def qwen_params(tmp):
    Image.new("RGBA", (64, 64), (10, 10, 10, 255)).save(tmp / "input_nobg.png")
    (tmp / "views").mkdir()
    Image.new("RGB", (64, 64), "white").save(tmp / "views" / "front.png")
    return {"run_dir": str(tmp), "tasks": [
        {"kind": "relight", "image": "input_nobg.png", "out": "views/front.png", "nobg": "views/front_nobg.png", "seed": 5},
        {"kind": "view", "view": "back", "image": "views/front.png", "out": "views/back.png", "nobg": "views/back_nobg.png", "seed": 6}]}


@pytest.fixture
def no_rembg(monkeypatch):
    from caster.engines.fake import fake_cutout
    monkeypatch.setattr(qwen, "cast_cutout", lambda img, **kw: fake_cutout(img))  # roles=: the out-of-memory message's process names


def test_qwen_engine_makes_files_and_tidies_up(tmp_path, no_rembg):
    (tmp_path / "s").mkdir()
    server = FakeServer(tmp_path / "s")
    run = tmp_path / "run"
    run.mkdir()
    engine = qwen.QwenEngine(server=server, poll=0)
    ctx = Ctx()
    engine.load(ctx)
    result = engine.run(qwen_params(run), ctx)
    assert set(result["views"]) == {"front", "back"} and result["views"]["back"]["seed"] == 6
    for name in ("front", "front_nobg", "back", "back_nobg"):
        assert (run / "views" / f"{name}.png").is_file(), name
    assert list(server.input_dir.iterdir()) == [] and list(server.output_dir.iterdir()) == []
    assert "109" not in server.workflows[0] and "109" in server.workflows[1]
    engine.close()
    assert server.stopped


def test_qwen_cancel_interrupts_the_running_image(tmp_path, no_rembg):
    (tmp_path / "s").mkdir()
    server = FakeServer(tmp_path / "s", polls_needed=10**6)
    run = tmp_path / "run"
    run.mkdir()
    engine = qwen.QwenEngine(server=server, poll=0)
    with pytest.raises(base.JobCancelled):
        engine.run(qwen_params(run), Ctx(cancel_after=3))
    assert server.interrupted


def test_qwen_time_limit_and_failures(tmp_path, no_rembg):
    for i, (kwargs, limit, message) in enumerate([({"polls_needed": 10**6}, 0.0, "minute limit"), ({"fail": True}, 60, "job failed"), ({"dies": True}, 60, "unexpectedly")]):
        s = tmp_path / f"s{i}"
        s.mkdir()
        run = tmp_path / f"run{i}"
        run.mkdir()
        engine = qwen.QwenEngine(server=FakeServer(s, **kwargs), poll=0, image_limit=limit)
        with pytest.raises(RuntimeError, match=message):
            engine.run(qwen_params(run), Ctx())


def test_preflight_names_what_is_missing(tmp_path, monkeypatch):
    nope = tmp_path / "nope"
    monkeypatch.setattr(qwen.config, "comfy_paths", lambda: machine.Resolved(
        library_dir=tmp_path, models_dir=tmp_path, comfy_dir=nope, comfy_python=nope / "python.exe",
        comfy_models_dir=nope, comfy_model_paths_file=None))
    monkeypatch.setattr(comfy, "available_ram_gb", lambda: 1.0)
    with pytest.raises(RuntimeError) as e:
        qwen.preflight()
    text = str(e.value)
    assert "ComfyUI wasn't found" in text and "GGUF" in text and views.UNET in text and "not enough free memory" in text


def test_worker_closes_the_engine_on_every_way_out():
    import queue

    from caster.worker import serve
    closed = []

    class E(base.Engine):
        def run(self, params, ctx):
            if params.get("boom"):
                raise RuntimeError("boom")
            return {}

        def close(self):
            closed.append(1)

    for job in ({"params": {}}, {"params": {"boom": True}}):
        cmd, evt = queue.Queue(), queue.Queue()
        cmd.put({"type": "job", "job": {"id": "j", "kind": "x", **job}})
        cmd.put({"type": "stop"})
        serve("x", lambda f: E(), cmd, evt, types.SimpleNamespace(is_set=lambda: False, clear=lambda: None), lambda: None, 1.0)
    assert len(closed) == 2


def _alive(pid):
    if sys.platform != "win32":
        import psutil
        try:  # a killed process stays listed as a zombie until its parent collects it: that counts as dead
            return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
        except psutil.NoSuchProcess:
            return False
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    k.GetExitCodeProcess(h, ctypes.byref(code))
    k.CloseHandle(h)
    return code.value == 259  # STILL_ACTIVE


def test_job_object_kills_the_whole_process_tree(tmp_path):
    marker = tmp_path / "pid.txt"
    code = f"import os,time,pathlib; pathlib.Path(r'{marker}').write_text(str(os.getpid())); time.sleep(120)"
    proc, job = comfy.start_in_job([sys.executable, "-c", code])
    wait_for(lambda: marker.exists() and marker.read_text(), timeout=30, what="child started")
    child = int(marker.read_text())  # with a venv, this is the real Python that the launcher started
    assert _alive(child)
    job.close()
    wait_for(lambda: not _alive(child), timeout=10, what="child killed")
    proc.wait(timeout=10)


# ---- the colour step --------------------------------------------------------------------------

def test_colour_swap_takes_broad_colour_and_keeps_detail():
    size = 256
    mesh = np.zeros((size, size), bool)
    mesh[40:216, 40:216] = True
    gen = np.full((size, size, 3), 200, np.uint8)
    gen[100:104, :] = 130  # fine detail in the texture model's view
    qwen_rgb = np.full((size, size, 3), 90, np.uint8)
    out = np.array(paint.colour_swap(Image.fromarray(gen), qwen_rgb, mesh, mesh, sigma=20)).astype(int)
    assert abs(out[150, 128, 0] - 90) <= 12  # broad colour moved to Qwen's
    assert out[150, 128, 0] - out[102, 128, 0] > 45  # the detail line survived
    assert out[10, 10, 0] == 200  # outside the mesh: untouched


def test_align_matches_the_mesh_outline():
    mask = np.zeros((128, 128), bool)
    mask[20:100, 30:90] = True
    arr = np.zeros((64, 64, 4), np.uint8)
    arr[10:50, 20:40] = (250, 0, 0, 255)
    rgb, alpha = paint.align(Image.fromarray(arr, "RGBA"), mask)
    assert paint.bbox(alpha) == paint.bbox(mask) and rgb[60, 60, 0] > 200


def test_on_white_flattens_transparency():
    img = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
    assert paint.on_white(img).getpixel((4, 4)) == (255, 255, 255)
