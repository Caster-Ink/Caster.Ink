"""Which background remover each step uses (decided 2026-11-12): BiRefNet-lite for anything that becomes a 3D model,
u2net for the crop check on concept takes. rembg is replaced by a stand-in, so no model is loaded or downloaded.
cast_cutout's child process is replaced by small stand-in scripts, run as real processes in a real job object."""
import sys
import types
from pathlib import Path

import pytest
from PIL import Image

from caster import framing
from caster.engines import concept


@pytest.fixture
def fake_rembg(monkeypatch):
    """A stand-in rembg module that records which model each session was made for and which session cut what."""
    made, used = [], []

    def new_session(model):
        made.append(model)
        return types.SimpleNamespace(model=model)

    def remove(img, session):
        used.append(session.model)
        out = img.convert("RGBA")
        alpha = Image.new("L", out.size, 0)
        alpha.paste(255, (out.width // 4, out.height // 4, 3 * out.width // 4, 3 * out.height // 4))
        out.putalpha(alpha)
        return out

    monkeypatch.setitem(sys.modules, "rembg", types.SimpleNamespace(new_session=new_session, remove=remove))
    monkeypatch.setattr(framing, "_sessions", {})
    return made, used


def _fake_child(tmp_path, monkeypatch, body: str):
    """Make cast_cutout start `body` (a small Python script; argv = model, in, out) instead of the real remover.
    It still runs as a real child process in a real job object."""
    script = tmp_path / "child.py"
    script.write_text("import sys\nfrom pathlib import Path\nmodel, src, out = sys.argv[1:4]\n" + body, encoding="utf-8")
    seen = []

    def command(model, src, out):
        seen.append(model)
        return [sys.executable, str(script), model, str(src), str(out)]

    monkeypatch.setattr(framing, "_child_command", command)
    return seen


def test_cast_cutout_runs_birefnet_lite_in_a_child_process(tmp_path, monkeypatch):
    seen = _fake_child(tmp_path, monkeypatch, (
        "import os\nfrom PIL import Image\n"
        "img = Image.open(src).convert('RGBA'); img.putalpha(128); img.save(out)\n"
        "Path(out).with_name('pid.txt').write_text(str(os.getpid()))\n"))
    out = framing.cast_cutout(Image.new("RGB", (64, 48), "white"))
    assert seen == ["birefnet-general-lite"]
    assert out.mode == "RGBA" and out.size == (64, 48) and out.getpixel((5, 5))[3] == 128


def test_child_error_is_reported(tmp_path, monkeypatch):
    _fake_child(tmp_path, monkeypatch, "Path(out + '.err').write_text('Traceback...\\nValueError: broken model')\n"
                                       "sys.exit(1)\n")
    with pytest.raises(RuntimeError, match="background remover failed: ValueError: broken model"):
        framing.cast_cutout(Image.new("RGB", (8, 8), "white"))


def test_child_over_the_memory_cap_is_stopped(tmp_path, monkeypatch):
    """A real job-object cap: the child tries to take 400 MB under a 150 MB cap and gets a MemoryError."""
    monkeypatch.setattr(framing, "CUTOUT_MEMORY_LIMIT", 150 * 2**20)
    _fake_child(tmp_path, monkeypatch, (
        "import traceback\n"
        "try:\n    block = bytearray(400 * 2**20)\n"
        "except MemoryError:\n    Path(out + '.err').write_text(traceback.format_exc()); sys.exit(1)\n"))
    with pytest.raises(RuntimeError, match="more than 0.1 GB of memory"):
        framing.cast_cutout(Image.new("RGB", (8, 8), "white"))


def test_child_that_hangs_is_stopped(tmp_path, monkeypatch):
    monkeypatch.setattr(framing, "CUTOUT_TIMEOUT_S", 2)
    _fake_child(tmp_path, monkeypatch, "import time\nPath(out).with_name('started.txt').write_text('1')\ntime.sleep(60)\n")
    with pytest.raises(RuntimeError, match="longer than 2 s"):
        framing.cast_cutout(Image.new("RGB", (8, 8), "white"))


def test_cutout_worker_uses_the_model_it_is_given(fake_rembg, tmp_path):
    """The child's own code, run in-process with the stand-in rembg."""
    from caster import cutout_worker
    _, used = fake_rembg
    Image.new("RGB", (32, 32), "white").save(tmp_path / "in.png")
    assert cutout_worker.main(["x", "birefnet-general-lite", str(tmp_path / "in.png"), str(tmp_path / "out.png")]) == 0
    assert used == ["birefnet-general-lite"]
    assert Image.open(tmp_path / "out.png").mode == "RGBA"


def test_cutout_worker_writes_its_error(tmp_path):
    from caster import cutout_worker
    assert cutout_worker.main(["x", "u2net", str(tmp_path / "missing.png"), str(tmp_path / "out.png")]) == 1
    assert "missing.png" in (tmp_path / "out.png.err").read_text(encoding="utf-8")


def test_framing_check_default_stays_u2net(fake_rembg):
    _, used = fake_rembg
    framing.remove_background(Image.new("RGB", (64, 64), "white"))
    assert used == ["u2net"]


def test_each_model_is_loaded_once(fake_rembg):
    made, used = fake_rembg
    img = Image.new("RGB", (32, 32), "white")
    for _ in range(3):
        framing.remove_background(img, framing.CAST_REMOVER)
        framing.remove_background(img)
    assert sorted(made) == ["birefnet-general-lite", "u2net"]
    assert len(used) == 6


def test_concept_takes_are_checked_with_u2net(fake_rembg, tmp_path):
    """ConceptEngine.run with a stand-in pipeline: the crop check must cut with u2net, not the cast remover."""
    _, used = fake_rembg
    eng = concept.ConceptEngine()
    eng._encode = lambda prompt, weighting: (None, None)
    eng.pipe = lambda **kw: types.SimpleNamespace(images=[Image.new("RGB", (64, 64), "white")])

    class Ctx:
        def check_cancel(self):
            pass

        def progress(self, *a):
            pass

    result = eng.run({"run_dir": str(tmp_path), "full_prompt": "x", "seeds": [1, 2], "files": ["a.png", "b.png"],
                      "size": 64}, Ctx())
    assert used == ["u2net", "u2net"]
    assert all("framing" in t for t in result["takes"])
    assert Path(tmp_path / "a.png").is_file()


def test_cutout_review_uses_the_cast_remover(monkeypatch, make_service):
    """The service's own cutout step (cutout review, extra views) uses framing.cast_cutout when no stand-in is set."""
    seen = []
    monkeypatch.setattr(framing, "cast_cutout", lambda img: seen.append("cast") or img.convert("RGBA"))
    svc = make_service()
    svc._cutter = None
    svc._cut(Image.new("RGB", (8, 8), "white"))
    assert seen == ["cast"]
