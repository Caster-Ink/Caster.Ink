import io
import shutil

import pytest
from PIL import Image

from caster import styles
from caster.jobqueue import JobQueue
from caster.library import Library, slugify


def lib(tmp_path):
    return Library(tmp_path / "lib", trash=lambda p: shutil.rmtree(p))


def test_new_run_creates_folder_and_recipe(tmp_path):
    L = lib(tmp_path)
    r = L.new_run(source="prompt", prompt="A Weathered Oak Barrel!", style="toon")
    assert r["id"].endswith("-a-weathered-oak-barrel")
    assert (L.root / r["id"] / "recipe.json").is_file()
    assert L.read(r["id"])["style"] == "toon"


def test_run_ids_are_unique_within_one_second(tmp_path):
    L = lib(tmp_path)
    ids = {L.new_run(source="prompt", prompt="same")["id"] for _ in range(3)}
    assert len(ids) == 3


def test_list_search_and_delete(tmp_path):
    L = lib(tmp_path)
    a = L.new_run(source="prompt", prompt="oak barrel")
    L.new_run(source="prompt", prompt="sci-fi crate")
    assert [r["id"] for r in L.list("barrel")] == [a["id"]]
    assert len(L.list()) == 2
    L.delete(a["id"])
    assert len(L.list()) == 1
    with pytest.raises(KeyError):
        L.read(a["id"])


def test_dir_rejects_path_escape(tmp_path):
    L = lib(tmp_path)
    with pytest.raises(KeyError):
        L.dir("..")


def test_upload_and_thumbnail(tmp_path):
    L = lib(tmp_path)
    r = L.new_run(source="image")
    buf = io.BytesIO()
    Image.new("RGBA", (600, 300), (255, 0, 0, 128)).save(buf, "PNG")
    assert L.save_upload(r["id"], buf.getvalue()) == "input.png"
    L.make_thumb(r["id"], "input.png")
    assert Image.open(L.dir(r["id"]) / "thumb.png").size == (256, 256)


def test_slugify_fallback():
    assert slugify("!!!") == "cast"


def test_full_prompt_uses_style_and_framing():
    data = styles.load()
    p = styles.full_prompt("an oak barrel", "freeform", data)
    assert p.startswith("3D model of an oak barrel, the entire object fully visible")
    with pytest.raises(ValueError):
        styles.full_prompt("x", "nope", data)
    assert len(data["styles"]) == 10


def test_queue_persists_and_requeues_running_jobs(tmp_path):
    path = tmp_path / "queue.json"
    q = JobQueue(path)
    a = q.add("concepts", "run-a", {})
    b = q.add("cast", "run-b", {})
    q.update(a["id"], state="running")
    q.set_paused(True)
    q2 = JobQueue(path)  # simulates closing and reopening the app
    assert q2.paused is True
    assert [j["state"] for j in q2.jobs] == ["queued", "queued"]
    assert q2.next_runnable() is None  # paused
    q2.set_paused(False)
    assert q2.next_runnable()["id"] == a["id"]
    assert q2.get(b["id"])["kind"] == "cast"


def test_queue_move_and_retry(tmp_path):
    q = JobQueue(tmp_path / "queue.json")
    ids = [q.add("concepts", f"r{i}", {})["id"] for i in range(3)]
    q.move(ids[2], 0)
    assert q.next_runnable()["id"] == ids[2]
    q.update(ids[0], state="failed", error="boom")
    retried = q.retry(ids[0])
    assert retried["state"] == "queued" and retried["error"] is None
    with pytest.raises(ValueError):
        q.retry(ids[1])  # queued, not failed


def test_queue_blocks_while_a_job_waits_on_gpu(tmp_path):
    q = JobQueue(tmp_path / "queue.json")
    a = q.add("concepts", "r1", {})
    q.add("concepts", "r2", {})
    q.update(a["id"], state="gpu_busy")
    assert q.next_runnable() is None
