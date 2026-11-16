"""Out of memory in the cutout (decided 2026-11-16): the honest message, Retry / Retry in safe mode, the automatic
Safe-mode retry, the failure report, and Safe mode itself (the cutout never runs while the 3D models are loaded).
CPU only: fake engines in a thread-mode worker; out-of-memory errors are made up (engines.fake.fake_memory_error)."""
import io
import shutil
import sys
import threading

import pytest
from PIL import Image

from caster import machine, service as service_mod, settings_page
from caster.engines import make_engine
from caster.engines.fake import FakeCastEngine, fake_cutout, fake_memory_error
from caster.framing import ALWAYS_SAFE_HINT, REPORT_INVITE
from caster.service import Service
from caster.worker import WorkerClient
from conftest import wait_for

# The made-up errors name the system the tests run on: "Windows" on Windows (the texts below are then exactly the
# ones written here before the Linux work, 2026-11-16), "Linux" on Linux.
SYSTEM = "Windows" if sys.platform == "win32" else "Linux"


def png(size=(96, 96)):
    buf = io.BytesIO()
    Image.new("RGB", size, (120, 40, 40)).save(buf, "PNG")
    return buf.getvalue()


def until(svc, rid, wanted, timeout=10.0):
    wait_for(lambda: svc.lib.read(rid)["state"] == wanted, timeout=timeout,
             what=f"state {wanted}, last {svc.lib.read(rid)['state']}")


def settings(always=False, auto="batches"):
    return lambda: {"safe_mode_always": always, "auto_safe_retry": auto}


def upload(svc, **options):
    return svc.create_from_image(png(), "thing.png", options=options)["id"]


def shape_jobs(svc, rid):
    return [j for j in svc.run(rid)["jobs"] if j["params"].get("step") == "shape"]


@pytest.fixture
def make(tmp_path):
    """A service whose fake 3D engine records when it is loaded, and whose cutter records whether the 3D models were
    loaded at that moment. `oom`: the in-engine cutout runs out of memory ("windows" or "cap")."""
    made = []

    def _make(library=None, start=True, oom=None, cutter=None, idle_timeout=30.0, delay=0.0, **memory):
        loaded = {"cast": False}
        seen = {"cutouts": [], "shapes": []}

        class Cast(FakeCastEngine):
            def load(self, ctx):
                super().load(ctx)
                loaded["cast"] = True

            def close(self):
                loaded["cast"] = False

            def run(self, params, ctx):
                if params.get("step") == "shape":
                    seen["shapes"].append((params["run_dir"], bool(params.get("cutout_ready"))))
                return super().run(params, ctx)

        def engines(family):
            if family in ("cast", "cast_mv"):
                return Cast(delay=delay, oom=oom or "", oom_match="")
            return make_engine(family, fake=True)

        def cut(img):
            seen["cutouts"].append(loaded["cast"])
            return (cutter or fake_cutout)(img)

        worker = WorkerClient(mode="thread", idle_timeout=idle_timeout, make_engine=engines)
        svc = Service(library or tmp_path / "library", worker, start=start, poll_interval=0.02,
                      trash=lambda p: shutil.rmtree(p), cutter=cut, memory_settings=settings(**memory),
                      report_dir=tmp_path / "reports")
        svc.seen, svc.loaded = seen, loaded
        made.append(svc)
        return svc

    yield _make
    for svc in made:
        svc.shutdown()


# ---- Safe mode -------------------------------------------------------------------------------
def test_always_safe_cast_makes_its_cutout_first_and_is_tagged(make):
    svc = make(always=True)
    rid = upload(svc)
    until(svc, rid, "done")
    r = svc.lib.read(rid)
    assert r["safe_mode"]["why"] == "always"
    assert svc.seen["cutouts"] == [False]
    jobs = svc.run(rid)["jobs"]
    assert [j["params"]["step"] for j in jobs] == ["shape", "texture"]
    assert all(j["params"].get("safe_mode") for j in jobs)  # the Queue's tag
    assert jobs[0]["params"]["cutout_ready"] is True


def test_normal_cast_is_unchanged(make):
    svc = make()
    rid = upload(svc)
    until(svc, rid, "done")
    assert svc.seen["cutouts"] == []  # the cutout ran inside the engine, as before
    assert svc.lib.read(rid).get("safe_mode") is None
    assert not shape_jobs(svc, rid)[0]["params"].get("safe_mode")


def test_safe_cutout_waits_until_the_3d_models_are_out_of_memory(make):
    svc = make(idle_timeout=30.0)
    first = upload(svc)
    until(svc, first, "done")
    assert svc.loaded["cast"] is True and svc.worker.state == "idle"  # still loaded: a recast within a minute
    svc._memory_settings = settings(always=True)
    rid = upload(svc)
    until(svc, rid, "done")
    assert svc.seen["cutouts"] == [False]  # the 3D worker was stopped before the cutout
    assert svc.worker.starts == 2           # and loaded again for the shape


def test_a_cast_in_progress_finishes_its_texture_before_the_worker_stops(make):
    svc = make(start=False, delay=0.2)
    a = upload(svc)
    states_at_cutout = []
    svc._cutter = lambda img: (states_at_cutout.append([j["state"] for j in svc.run(a)["jobs"]]), fake_cutout(img))[1]
    svc.start()
    wait_for(lambda: any(j["state"] == "running" for j in svc.run(a)["jobs"]), what="a's shape running")
    svc._memory_settings = settings(always=True)
    b = upload(svc)
    until(svc, a, "done")
    until(svc, b, "done")
    assert states_at_cutout == [["done", "done"]]  # a's shape and texture both finished first


def test_concepts_still_run_during_a_safe_cutout(make):
    release = threading.Event()
    svc = make(always=True, cutter=lambda img: (release.wait(10), fake_cutout(img))[1])
    rid = upload(svc)
    wait_for(lambda: svc._safe_running == rid, what="safe cutout running")
    other = svc.create_from_prompt("a teapot")["id"]
    until(svc, other, "waiting_pick")  # the concepts job ran while the cutout was being made
    release.set()
    until(svc, rid, "done")


def test_a_safe_cast_left_preparing_is_picked_up_on_the_next_start(make, tmp_path):
    lib = tmp_path / "lib"
    first = make(library=lib, start=False, always=True)
    rid = upload(first)
    assert first.lib.read(rid)["state"] == "preparing" and first._safe_wait == [rid]
    second = make(library=lib, always=True)
    until(second, rid, "done")


# ---- running out of memory: the message and the buttons ---------------------------------------
def test_single_cast_out_of_memory_stops_with_both_buttons(make):
    svc = make(oom="windows")
    rid = upload(svc)
    until(svc, rid, "failed")
    r = svc.lib.read(rid)
    first, *rest = r["error"].split("\n")
    assert first == f"Out of memory during the cutout: {SYSTEM} ran low on memory."
    assert "3D models were loaded at the same time (18.7 GB)" in r["error"]
    assert "chrome 2.1 GB, obs64 1.8 GB, Discord 0.9 GB" in r["error"]
    assert ALWAYS_SAFE_HINT.strip() in r["error"]
    assert r["error_info"]["safe_possible"] is True and r["failed_job"]
    assert not svc.status()["notices"]  # a single cast doesn't retry by itself by default
    job = svc.jobs.get(r["failed_job"])
    assert job["error"].split("\n")[0] == first  # the queue row's line, without a Python type name


def test_retry_in_safe_mode_continues_from_the_cutout(make):
    svc = make(oom="windows")
    rid = upload(svc)
    until(svc, rid, "failed")
    old = svc.lib.read(rid)["failed_job"]
    svc.retry_run(rid, safe=True)
    until(svc, rid, "done")
    r = svc.lib.read(rid)
    assert r["safe_mode"]["why"] == "retry"
    assert svc.jobs.get(old)["superseded"] is True
    with pytest.raises(ValueError, match="already retried"):
        svc.retry_job(old)
    assert shape_jobs(svc, rid)[-1]["params"]["cutout_ready"] is True


def test_plain_retry_runs_the_failed_job_again(make):
    svc = make(oom="cap")
    rid = upload(svc)
    until(svc, rid, "failed")
    jid = svc.lib.read(rid)["failed_job"]
    svc.retry_run(rid)
    wait_for(lambda: svc.jobs.get(jid)["attempts"] == 2 and svc.jobs.get(jid)["state"] == "failed", what="second attempt")


def test_cap_failure_offers_no_safe_mode(make):
    svc = make(oom="cap", auto="all")
    rid = upload(svc)
    until(svc, rid, "failed")
    r = svc.lib.read(rid)
    assert r["error"].startswith("Out of memory during the cutout: the background remover reached its 12.0 GB cap.")
    assert "Safe mode wouldn't help" in r["error"]
    assert r["error_info"]["safe_possible"] is False and r.get("safe_mode") is None
    with pytest.raises(ValueError, match="can't help"):
        svc.retry_run(rid, safe=True)


def test_extra_views_job_cutout_gets_the_message_without_safe_mode(make):
    svc = make(start=False, auto="all")
    rid = upload(svc)
    job = svc.jobs.add("views", rid, {"run_dir": str(svc.lib.dir(rid)), "tasks": []})
    err = fake_memory_error("windows")
    with svc.lock:
        svc._handle({"type": "failed", "job_id": job["id"], "error": str(err), "info": err.info, "traceback": "tb"})
    r = svc.lib.read(rid)
    assert r["state"] == "failed" and r["error_info"]["safe_possible"] is False
    assert ALWAYS_SAFE_HINT.strip() not in r["error"]


def test_failed_cutout_outside_the_queue_can_be_retried(make):
    calls = []

    def flaky(img):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("disk hiccup")
        return fake_cutout(img)
    svc = make(cutter=flaky)
    rid = upload(svc, review_cutout=True)
    until(svc, rid, "failed")
    assert svc.lib.read(rid)["failed_step"] == "cutout"
    svc.retry_run(rid)
    until(svc, rid, "waiting_cutout")


# ---- the automatic Safe-mode retry --------------------------------------------------------------
def test_batch_cast_retries_in_safe_mode_by_itself(make):
    svc = make(oom="windows")
    out = svc.add_batch(["oom chest"], auto_pick=True)
    rid = out["runs"][0]
    until(svc, rid, "done")
    r = svc.lib.read(rid)
    assert r["safe_mode"]["why"] == "auto_retry"
    assert r["safe_note"].startswith(f"Ran into \u201cOut of memory during the cutout: {SYSTEM} ran low on memory.\u201d")
    assert "retried in safe mode by itself at" in r["safe_note"]
    notices = svc.status()["notices"]
    assert [n["run_id"] for n in notices] == [rid]
    shapes = shape_jobs(svc, rid)
    assert shapes[0]["superseded"] is True and shapes[-1]["params"]["cutout_ready"] is True


def test_single_cast_retries_by_itself_with_the_setting_and_goes_first(make):
    svc = make(start=False, auto="all")
    x, y = upload(svc), upload(svc)
    jx = shape_jobs(svc, x)[0]
    err = fake_memory_error("windows")
    with svc.lock:
        svc.jobs.update(jx["id"], state="running")
        svc._handle({"type": "failed", "job_id": jx["id"], "error": str(err), "info": err.info, "traceback": "tb"})
    assert svc._safe_wait == [x]
    svc._cutter = fake_cutout
    svc.start()
    until(svc, x, "done")
    until(svc, y, "done")
    order = [run_dir for run_dir, _ in svc.seen["shapes"]]
    assert order.index(str(svc.lib.dir(x))) < order.index(str(svc.lib.dir(y)))  # the retry ran right away


def test_a_safe_mode_run_that_fails_again_stops_with_a_report(make, monkeypatch):
    svc = make(oom="windows", cutter=lambda img: (_ for _ in ()).throw(fake_memory_error("windows")))
    out = svc.add_batch(["oom vase"], auto_pick=True)
    rid = out["runs"][0]
    until(svc, rid, "failed")
    r = svc.lib.read(rid)
    lines = r["error"].split("\n")
    assert lines[1] == "Safe mode was already tried for this cast."
    assert ALWAYS_SAFE_HINT.strip() not in r["error"]
    assert lines[-1] == f"Please send the report {r['error_info']['report']} to the developers on our Discord server: {REPORT_INVITE}"
    info = r["error_info"]
    assert info["safe_possible"] is False and info["safe_tried"] is True and r["failed_step"] == "cutout"
    report = (svc.report_dir / info["report"].split("\\")[-1].split("/")[-1])
    text = report.read_text(encoding="utf-8")
    assert rid in text and "auto_retry" in text and "Traceback:" in text and "822" in text
    opened = []
    monkeypatch.setattr(service_mod, "_reveal_in_explorer", lambda p: opened.append(("reveal", str(p))))
    monkeypatch.setattr(service_mod, "_open_in_browser", lambda u: opened.append(("browser", u)))
    svc.reveal_report(rid)
    svc.open_invite()
    assert opened == [("reveal", str(report.resolve())), ("browser", REPORT_INVITE)]


def test_already_safe_cast_does_not_retry_by_itself(make):
    svc = make(always=True, auto="all", cutter=lambda img: (_ for _ in ()).throw(fake_memory_error("windows")))
    rid = upload(svc)
    until(svc, rid, "failed")
    r = svc.lib.read(rid)
    assert r["safe_mode"]["why"] == "always" and r["error_info"]["safe_possible"] is False
    assert not svc.status()["notices"]


# ---- uploaded extra views, settings, API ---------------------------------------------------------
def test_uploaded_view_out_of_memory_stays_on_the_views_panel(make):
    svc = make(start=False)
    rid = upload(svc)
    svc.lib.update(rid, state="waiting_views")
    svc._cutter = lambda img: (_ for _ in ()).throw(fake_memory_error("windows"))
    with pytest.raises(ValueError, match=f"{SYSTEM} ran low"):
        svc.upload_view(rid, "back", png())
    assert svc.lib.read(rid)["views_error"].startswith("Out of memory during the cutout")
    svc.dismiss_views_error(rid)
    assert svc.lib.read(rid)["views_error"] is None


def test_memory_settings_are_saved_and_checked(make, tmp_path, monkeypatch):
    monkeypatch.setenv("CASTER_SETTINGS_DIR", str(tmp_path / "machine"))
    svc = make()
    assert settings_page.describe(svc)["memory"] == {"safe_mode_always": False, "auto_safe_retry": "batches"}
    d = settings_page.apply(svc, {"safe_mode_always": True, "auto_safe_retry": "all"})
    assert d["memory"] == {"safe_mode_always": True, "auto_safe_retry": "all"}
    assert machine.memory_settings() == {"safe_mode_always": True, "auto_safe_retry": "all"}
    with pytest.raises(ValueError):
        settings_page.apply(svc, {"auto_safe_retry": "sometimes"})
    with pytest.raises(ValueError):
        settings_page.apply(svc, {"safe_mode_always": "yes"})


def test_api_retry_and_invite_routes(make, monkeypatch):
    from fastapi.testclient import TestClient

    from caster.api import create_app
    svc = make(oom="windows")
    c = TestClient(create_app(svc))
    rid = upload(svc)
    until(svc, rid, "failed")
    opened = []
    monkeypatch.setattr(service_mod, "_open_in_browser", lambda u: opened.append(u))
    assert c.post("/api/open-invite").json() == {"opened": REPORT_INVITE} and opened == [REPORT_INVITE]
    assert c.post(f"/api/runs/{rid}/report/reveal").status_code == 400  # no report: Safe mode wasn't tried
    assert c.post(f"/api/runs/{rid}/retry", json={"safe": True}).status_code == 200
    until(svc, rid, "done")
    assert c.post(f"/api/runs/{rid}/retry", json={}).status_code == 400  # it isn't failed any more
