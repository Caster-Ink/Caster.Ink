"""The review stops: cast split in two steps, cutout review, shell review. CPU only, fake engines."""
import io
import json

import numpy as np
import trimesh
from fastapi.testclient import TestClient
from PIL import Image

from caster import meshcheck
from caster.api import create_app
from conftest import wait_for


def png(size=(128, 128)):
    buf = io.BytesIO()
    Image.new("RGB", size, (120, 40, 40)).save(buf, "PNG")
    return buf.getvalue()


def state(svc, rid):
    return svc.lib.read(rid)["state"]


def until(svc, rid, wanted):
    wait_for(lambda: state(svc, rid) == wanted, what=f"state {wanted}, last {state(svc, rid)}")


def steps(svc, rid):
    return [j["params"].get("step") for j in svc.run(rid)["jobs"]]


def upload(svc, **options):
    return svc.create_from_image(png(), "thing.png", options=options)["id"]


def test_without_reviews_a_cast_runs_shape_then_texture(make_service):
    svc = make_service()
    rid = upload(svc)
    until(svc, rid, "done")
    assert steps(svc, rid) == ["shape", "texture"]
    r = svc.lib.read(rid)
    assert r["cast"]["seed"] and r["cast"]["image"] == "input.png" and r["cast"]["shells"]["pieces_before"] == 3
    for name in ("shape", "shape_clean", "shells", "model", "nobg", "thumb"):
        assert (svc.lib.dir(rid) / r["files"][name]).is_file(), name


def test_texture_step_runs_before_the_next_cast(make_service):
    svc = make_service(start=False)
    a, b = upload(svc), upload(svc)
    svc.start()
    until(svc, a, "done")
    until(svc, b, "done")
    order = [(j["run_id"], j["params"]["step"]) for j in svc.queue()["jobs"]]
    assert order == [(a, "shape"), (a, "texture"), (b, "shape"), (b, "texture")]


def test_cutout_review_stops_and_continues(make_service):
    svc = make_service()
    rid = upload(svc, review_cutout=True)
    until(svc, rid, "waiting_cutout")
    assert steps(svc, rid) == []  # nothing has touched the GPU
    info = svc.cutout_info(rid)
    assert info["image"] == "input_nobg.png" and info["source"] == "input.png"
    svc.submit_cutout(rid)
    until(svc, rid, "done")
    shape = svc.run(rid)["jobs"][0]["params"]
    assert shape["cutout_ready"] is True and shape["image"] == "input_nobg.png"
    assert svc.lib.read(rid)["cast"]["image"] == "input.png"


def test_edited_cutout_is_saved_with_hard_edges_and_used(make_service):
    svc = make_service()
    rid = upload(svc, review_cutout=True)
    until(svc, rid, "waiting_cutout")
    alpha = np.zeros((128, 128), dtype=np.uint8)
    alpha[10:30, 10:30] = 200
    alpha[60:62, 60:62] = 255  # a tiny island the user chose to keep
    edited = Image.fromarray(np.dstack([np.zeros((128, 128, 3), dtype=np.uint8), alpha]), "RGBA")
    buf = io.BytesIO()
    edited.save(buf, "PNG")
    svc.submit_cutout(rid, buf.getvalue())
    until(svc, rid, "done")
    saved = np.array(Image.open(svc.lib.dir(rid) / "input_nobg.png"))
    assert set(np.unique(saved[..., 3])) == {0, 255}
    assert saved[20, 20, 3] == 255 and saved[61, 61, 3] == 255 and saved[100, 100, 3] == 0
    assert tuple(saved[20, 20, :3]) == (120, 40, 40)  # colours come from the original image
    assert svc.lib.read(rid)["cutout"]["edited_by_hand"] is True


def test_edited_cutout_is_rejected_if_empty_or_the_wrong_size(make_service):
    import pytest
    svc = make_service()
    rid = upload(svc, review_cutout=True)
    until(svc, rid, "waiting_cutout")
    for image, message in ((Image.new("RGBA", (128, 128), (0, 0, 0, 0)), "empty"),
                           (Image.new("RGBA", (64, 64), (0, 0, 0, 255)), "expected")):
        buf = io.BytesIO()
        image.save(buf, "PNG")
        with pytest.raises(ValueError, match=message):
            svc.submit_cutout(rid, buf.getvalue())
    assert state(svc, rid) == "waiting_cutout"


def test_shell_review_stops_and_automatic_choice_continues(make_service):
    svc = make_service()
    rid = upload(svc, review_shells=True)
    until(svc, rid, "waiting_shells")
    assert steps(svc, rid) == ["shape"]
    info = svc.shell_info(rid)
    assert [p["kept"] for p in info["pieces"]] == [True, False, False] and info["hidden"] == 0
    assert (svc.lib.dir(rid) / info["preview"]).is_file()
    svc.submit_shells(rid)
    until(svc, rid, "done")
    assert steps(svc, rid) == ["shape", "texture"]
    assert not (svc.lib.dir(rid) / info["preview"]).exists()  # the preview is only needed during the review
    assert len(meshcheck.shells(meshcheck.load_mesh(svc.lib.dir(rid) / "model.glb"))) == 1


def test_shell_review_with_hand_picked_pieces(make_service):
    svc = make_service()
    rid = upload(svc, review_shells=True)
    until(svc, rid, "waiting_shells")
    svc.submit_shells(rid, [0, 1])
    until(svc, rid, "done")
    pieces = meshcheck.shells(meshcheck.load_mesh(svc.lib.dir(rid) / "model.glb"))
    assert len(pieces) == 2
    report = json.loads((svc.lib.dir(rid) / "shells.json").read_text(encoding="utf-8"))
    assert [p["kept"] for p in report["pieces"]] == [True, True, False]
    assert svc.lib.read(rid)["cast"]["shells"]["pieces_kept"] == 2


def test_shell_review_needs_at_least_one_piece(make_service):
    import pytest
    svc = make_service()
    rid = upload(svc, review_shells=True)
    until(svc, rid, "waiting_shells")
    with pytest.raises(ValueError, match="at least one"):
        svc.submit_shells(rid, [])


def test_shell_preview_gives_each_piece_its_own_named_material(tmp_path):
    parts = [trimesh.creation.box(), trimesh.creation.icosphere(subdivisions=2)]
    parts[1].apply_translation((4, 0, 0))
    path = tmp_path / "p.glb"
    assert meshcheck.write_shell_preview(trimesh.util.concatenate(parts), path) == 2
    raw = path.read_bytes()  # GLB: a 12-byte header, then the JSON chunk's length, type and content
    length = int.from_bytes(raw[12:16], "little")
    names = sorted(m["name"] for m in json.loads(raw[20:20 + length])["materials"])
    assert names == ["piece_0", "piece_1"]


def test_both_reviews_in_one_cast(make_service):
    svc = make_service()
    rid = upload(svc, review_cutout=True, review_shells=True)
    until(svc, rid, "waiting_cutout")
    svc.submit_cutout(rid)
    until(svc, rid, "waiting_shells")
    svc.submit_shells(rid)
    until(svc, rid, "done")
    assert steps(svc, rid) == ["shape", "texture"]


def test_auto_pick_batch_never_stops_for_a_review(make_service):
    svc = make_service()
    batch = svc.add_batch(["one thing"], auto_pick=True, options={"review_cutout": True, "review_shells": True})
    rid = batch["runs"][0]
    until(svc, rid, "done")
    assert svc.lib.read(rid)["options"]["review_cutout"] is False


def test_pick_myself_batch_can_review(make_service):
    svc = make_service()
    rid = svc.add_batch(["one thing"], options={"review_shells": True})["runs"][0]
    until(svc, rid, "waiting_pick")
    svc.pick(rid, 1)
    until(svc, rid, "waiting_shells")


def test_cancelling_the_texture_step_returns_to_the_shell_review(make_service):
    svc = make_service(cast={"delay": 0.3})
    rid = upload(svc)
    wait_for(lambda: [j for j in svc.run(rid)["jobs"] if j["params"].get("step") == "texture"
                      and j["state"] == "running"], what="texture running")
    job = next(j for j in svc.run(rid)["jobs"] if j["params"].get("step") == "texture")
    svc.cancel_job(job["id"])
    until(svc, rid, "waiting_shells")
    svc.submit_shells(rid)
    until(svc, rid, "done")


def test_a_review_answer_is_refused_in_the_wrong_state(make_service):
    import pytest
    svc = make_service()
    rid = upload(svc)
    until(svc, rid, "done")
    for call in (lambda: svc.submit_cutout(rid), lambda: svc.submit_shells(rid), lambda: svc.cutout_info(rid),
                 lambda: svc.shell_info(rid)):
        with pytest.raises(ValueError, match="not waiting"):
            call()


def test_a_cutout_interrupted_by_closing_the_app_is_made_again(make_service, tmp_path):
    first = make_service(library=tmp_path / "lib", start=False)
    rid = first.create_from_image(png(), "x.png", options={"review_cutout": True})["id"]
    first.lib.update(rid, state="preparing")
    second = make_service(library=tmp_path / "lib")
    until(second, rid, "waiting_cutout")


def test_failed_cutout_marks_the_run_failed(make_service):
    svc = make_service()
    svc._cutter = lambda img: 1 / 0
    rid = upload(svc, review_cutout=True)
    until(svc, rid, "failed")
    assert "ZeroDivisionError" in svc.lib.read(rid)["error"]


def test_api_review_flow(make_service):
    svc = make_service()
    c = TestClient(create_app(svc))
    rid = c.post("/api/runs/image", files={"file": ("a.png", png(), "image/png")},
                 data={"options": json.dumps({"review_cutout": True, "review_shells": True})}).json()["id"]
    until(svc, rid, "waiting_cutout")
    assert c.get(f"/api/runs/{rid}/cutout").json()["image"] == "input_nobg.png"
    assert c.post(f"/api/runs/{rid}/cutout").status_code == 200
    until(svc, rid, "waiting_shells")
    assert len(c.get(f"/api/runs/{rid}/shells").json()["pieces"]) == 3
    assert c.post(f"/api/runs/{rid}/shells", json={"keep": [0]}).status_code == 200
    until(svc, rid, "done")
    assert c.post(f"/api/runs/{rid}/shells", json={"keep": [0]}).status_code == 400


def test_old_job_without_a_step_still_runs(make_service):
    svc = make_service(start=False)
    r = svc.lib.new_run(source="image")
    svc.lib.copy_into(r["id"], _png_file(svc), "input.png")
    svc.lib.update(r["id"], input="input.png", state="queued")
    svc.jobs.add("cast", r["id"], {"run_dir": str(svc.lib.dir(r["id"])), "image": "input.png", "seed": 5})
    svc.start()
    until(svc, r["id"], "done")
    assert svc.lib.read(r["id"])["files"]["model"] == "model.glb"


def _png_file(svc):
    path = svc.lib.root / "src.png"
    path.write_bytes(png())
    return path
