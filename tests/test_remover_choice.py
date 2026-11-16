"""Which background remover each step uses (decided 2026-11-12): BiRefNet-lite for anything that becomes a 3D model,
u2net for the crop check on concept takes. rembg is replaced by a stand-in, so no model is loaded or downloaded.
cast_cutout's child process is replaced by small stand-in scripts, run as real processes in a real job object (on
Linux: a real process group with a real RLIMIT_DATA cap). Where the two systems differ, the test says so."""
import os
import sys
import types
from pathlib import Path

import pytest
from PIL import Image

from caster import framing
from caster.engines import comfy, concept

WINDOWS = sys.platform == "win32"


def test_the_system_is_named_after_the_system_it_runs_on():
    expected = ("windows", "Windows") if WINDOWS else ("linux", "Linux")
    assert (framing.SYSTEM_LIMIT, framing.SYSTEM_NAME) == expected
    assert framing.SYSTEM_LIMIT in framing.SYSTEM_LIMITS and "cap" not in framing.SYSTEM_LIMITS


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
    memory = {}
    out = framing.cast_cutout(Image.new("RGB", (64, 48), "white"), memory=memory)
    assert set(memory) == {"peak_gb", "lowest_free_gb", "cap_gb"} and memory["cap_gb"] == 12.0  # every cutout
    assert seen == ["birefnet-general-lite"]
    assert out.mode == "RGBA" and out.size == (64, 48) and out.getpixel((5, 5))[3] == 128


def test_child_error_is_reported(tmp_path, monkeypatch):
    _fake_child(tmp_path, monkeypatch, "Path(out + '.err').write_text('Traceback...\\nValueError: broken model')\n"
                                       "sys.exit(1)\n")
    with pytest.raises(RuntimeError, match="background remover failed: ValueError: broken model"):
        framing.cast_cutout(Image.new("RGB", (8, 8), "white"))


def test_child_over_the_memory_cap_is_stopped(tmp_path, monkeypatch):
    """A real cap (Windows: job object; Linux: RLIMIT_DATA): the child tries to take 400 MB under a 150 MB cap and
    gets a MemoryError."""
    monkeypatch.setattr(framing, "CUTOUT_MEMORY_LIMIT", 150 * 2**20)
    _fake_child(tmp_path, monkeypatch, (
        "import traceback\n"
        "try:\n    block = bytearray(400 * 2**20)\n"
        "except MemoryError:\n    Path(out + '.err').write_text(traceback.format_exc()); sys.exit(1)\n"))
    memory = {}
    with pytest.raises(framing.CutoutMemoryError, match="the background remover reached its 0.1 GB cap") as caught:
        framing.cast_cutout(Image.new("RGB", (8, 8), "white"), memory=memory)
    info = caught.value.info
    if WINDOWS:
        # Windows' own signal from the job's completion port (tested 2026-11-16): the cap is known for certain
        assert info["cap_signal"] is True and info["limit"] == "cap" and info["certain"] is True
    else:
        # Linux sends no signal, and this MemoryError names no size: the best guess, said with "probably"
        assert info["cap_signal"] is None and info["limit"] == "cap" and info["certain"] is False
        assert str(caught.value).startswith("Out of memory during the cutout: probably the background remover reached")
    assert "Safe mode wouldn't help" in str(caught.value)
    assert set(memory) == {"peak_gb", "lowest_free_gb", "cap_gb"} and memory["cap_gb"] == 0.1


def test_out_of_memory_under_the_cap_is_windows(tmp_path, monkeypatch):
    """A real child that fails with onnxruntime's wording but is nowhere near its cap: no cap signal, and what it had
    plus what it asked for fits under the cap, so Windows refused it (certain)."""
    _fake_child(tmp_path, monkeypatch, (
        "Path(out + '.err').write_text('Traceback...\\nonnxruntime ... AllocateRawInternal Failed to allocate memory "
        "for requested buffer of size 822083584')\nsys.exit(1)\n"))
    with pytest.raises(framing.CutoutMemoryError) as caught:
        framing.cast_cutout(Image.new("RGB", (8, 8), "white"), roles={os.getpid(): "app"})
    info = caught.value.info
    if WINDOWS:
        assert info["cap_signal"] is False and info["limit"] == "windows" and info["certain"] is True
    else:  # no signal on Linux: certain all the same, from the request's size
        assert info["cap_signal"] is None and info["limit"] == "linux" and info["certain"] is True
    assert info["request_mb"] == 822
    first = str(caught.value).split("\n")[0]
    assert first == ("Out of memory during the cutout: Windows ran low on memory." if WINDOWS else
                     "Out of memory during the cutout: Linux ran low on memory.")
    assert ["app"] == [r for r, _ in info["users"]["caster"] if r == "app"]
    assert len(info["users"]["others"]) <= framing.TOP_PROGRAMS


def test_which_limit():
    gb = 2**30
    system = "windows" if WINDOWS else "linux"
    assert framing.which_limit(True, 1 * gb, None, 12 * gb, 20 * gb) == ("cap", True)
    assert framing.which_limit(None, 11.5 * gb, 0.8 * gb, 12 * gb, 0.1 * gb) == ("cap", True)
    assert framing.which_limit(False, 8 * gb, 0.8 * gb, 12 * gb, 0.4 * gb) == (system, True)
    assert framing.which_limit(False, 11.9 * gb, None, 12 * gb, 4 * gb) == (system, True)
    # no signal and no size: the best guess, the limit with less room left
    assert framing.which_limit(None, 11.8 * gb, None, 12 * gb, 4 * gb) == ("cap", False)
    assert framing.which_limit(None, 8 * gb, None, 12 * gb, 0.3 * gb) == (system, False)
    # Linux never has a signal: the request's size still settles it for certain
    assert framing.which_limit(None, 8 * gb, 0.8 * gb, 12 * gb, 0.4 * gb) == (system, True)


def test_probably_message_keeps_the_numbers():
    name = "Windows" if WINDOWS else "Linux"
    info = {"limit": framing.SYSTEM_LIMIT, "certain": False, "peak_gb": 8.0, "lowest_free_gb": 0.3, "cap_gb": 12.0,
            "request_mb": None, "users": {"caster": [["app", 0.5]], "others": [["chrome", 2.0]]}}
    text = framing.memory_message(info)
    assert text.split("\n")[0] == f"Out of memory during the cutout: probably {name} ran low on memory."
    assert f"The remover used 8.0 of its 12.0 GB; {name} had 0.3 GB free at the lowest." in text
    assert "other programs were using most of the memory" in text
    assert "Using the most memory: chrome 2.0 GB. Caster: app 0.5 GB." in text


def test_memory_users_names_caster_roles_apart_from_other_programs():
    users = framing.memory_users({os.getpid(): "app"}, remover_peak_b=3 * 2**30)
    roles = dict(users["caster"])
    assert roles["background remover"] == 3.0 and "app" in roles
    assert len(users["others"]) <= framing.TOP_PROGRAMS
    assert all(not name.lower().endswith(".exe") for name, _ in users["others"])


def test_memory_users_counts_ram_on_linux_and_private_commit_on_windows(monkeypatch):
    """A stand-in psutil with one other program: Linux reads its rss, Windows its private commit."""
    class P:
        info = {"pid": 4242, "ppid": 1, "name": "browser", "create_time": 5.0}

        def memory_info(self):
            return types.SimpleNamespace(rss=2 * 2**30, private=5 * 2**30, vms=9 * 2**30)

    fake = types.SimpleNamespace(process_iter=lambda attrs: [P()], Error=RuntimeError)
    monkeypatch.setitem(sys.modules, "psutil", fake)
    monkeypatch.setattr(framing, "_LINUX", True)
    assert framing.memory_users({})["others"] == [["browser", 2.0]]
    monkeypatch.setattr(framing, "_LINUX", False)
    assert framing.memory_users({})["others"] == [["browser", 5.0]]


class _KilledRemover:
    """Stand-ins for start_in_job's process and job: a remover that a signal ended before it wrote anything."""
    returncode = -9

    def wait(self, timeout=None):
        return self.returncode

    def poll(self):
        return self.returncode

    def peak_process_commit(self):
        return 6 * 2**30

    def hit_memory_limit(self):
        return None

    def close(self):
        pass


def _killed_remover(monkeypatch, kills: list):
    """cast_cutout with the stand-in remover; `kills` are the out-of-memory kill counts read before and after."""
    counts = iter(kills)
    monkeypatch.setattr(framing, "_child_command", lambda model, src, out: ["not started"])
    monkeypatch.setattr(comfy, "start_in_job", lambda *a, **kw: (_KilledRemover(), _KilledRemover()))
    monkeypatch.setattr(comfy, "oom_kills", lambda: next(counts))
    monkeypatch.setattr(framing, "SYSTEM_LIMIT", "linux")
    monkeypatch.setattr(framing, "SYSTEM_NAME", "Linux")
    return framing.cast_cutout(Image.new("RGB", (8, 8), "white"), roles={os.getpid(): "app"})


def test_killed_remover_with_a_risen_kill_count_is_probably_linux(monkeypatch):
    """Linux's way of running low: it kills the remover outright. The kernel's kill count rose meanwhile, so this is
    reported as a memory error, with "probably" because the count doesn't name the process."""
    with pytest.raises(framing.CutoutMemoryError) as caught:
        _killed_remover(monkeypatch, [3, 4])
    info = caught.value.info
    assert info["limit"] == "linux" and info["certain"] is False and info["peak_gb"] == 6.0
    assert "from 3 to 4" in info["detail"]
    text = str(caught.value)
    assert text.split("\n")[0] == "Out of memory during the cutout: probably Linux ran low on memory."
    assert "What to do: close programs you don't need, then Retry." in text


@pytest.mark.parametrize("kills", [[3, 3], [None, None], [3, None]])
def test_killed_remover_without_a_risen_kill_count_is_a_plain_failure(monkeypatch, kills):
    with pytest.raises(RuntimeError, match=r"the background remover was killed \(signal 9\)") as caught:
        _killed_remover(monkeypatch, kills)
    assert not isinstance(caught.value, framing.CutoutMemoryError)


@pytest.mark.skipif(WINDOWS, reason="a real signal: Linux only")
def test_a_really_killed_child_is_a_plain_failure_when_nothing_ran_out(tmp_path, monkeypatch):
    """A real child that kills itself with SIGKILL. No process was killed for memory, so it isn't called one."""
    _fake_child(tmp_path, monkeypatch, "import os, signal\nos.kill(os.getpid(), signal.SIGKILL)\n")
    with pytest.raises(RuntimeError, match=r"was killed \(signal 9\)"):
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
    monkeypatch.setattr(framing, "cast_cutout", lambda img, **kw: seen.append("cast") or img.convert("RGBA"))
    svc = make_service()
    svc._cutter = None
    svc._cut(Image.new("RGB", (8, 8), "white"))
    assert seen == ["cast"]
