"""The model manifest and the downloader (caster/downloads.py). No network: files come from a fake opener, and the
download process is replaced by a small script. Everything is written in pytest's temporary folder."""
import fnmatch
import hashlib
import io
import re
import sys

import pytest

from caster import downloads
from caster.engines import concept
from conftest import wait_for

HEX40, HEX64 = re.compile(r"^[0-9a-f]{40}$"), re.compile(r"^[0-9a-f]{64}$")


# ---- the real manifest --------------------------------------------------------------------------

def by_id():
    return {m["id"]: m for m in downloads.load_manifest()["models"]}


def test_every_model_is_pinned_and_every_file_has_a_size_and_hash():
    models = downloads.load_manifest()["models"]
    assert len({m["id"] for m in models}) == len(models)
    for m in models:
        assert m["files"] and m["title"] and m["licence"]
        if "repo" in m:
            assert HEX40.match(m["revision"]), m["id"]
        else:
            assert m["folder"] == "u2net" and all(f["url"].startswith("https://") for f in m["files"])
        for f in m["files"]:
            assert f["size"] > 0 and HEX64.match(f["sha256"]) and "\\" not in f["path"]


def test_the_manifest_has_what_the_concept_engine_asks_for():
    base = [f["path"] for f in by_id()["sdxl-base"]["files"]]
    for pattern in concept.BASE_PATTERNS:
        assert any(fnmatch.fnmatch(p, pattern) for p in base), pattern
    assert all(any(fnmatch.fnmatch(p, pat) for pat in concept.BASE_PATTERNS) for p in base)  # and nothing else
    assert by_id()["sdxl-base"]["repo"] == concept.BASE
    assert [f["path"] for f in by_id()["sdxl-lightning"]["files"]] == [concept.LIGHTNING[1]]
    assert by_id()["sdxl-vae"]["repo"] == concept.VAE
    assert downloads.revision(concept.BASE) == by_id()["sdxl-base"]["revision"]
    assert downloads.revision("nobody/unlisted") is None


def test_the_manifest_has_the_hunyuan_files_and_leaves_out_the_unused_ones():
    from caster.engines import hunyuan
    models = by_id()
    mini = [f["path"] for f in models["hunyuan3d-2mini"]["files"]]
    folder = hunyuan.SHAPE_MODEL[1]
    assert models["hunyuan3d-2mini"]["repo"] == hunyuan.SHAPE_MODEL[0]
    assert sorted(mini) == [f"{folder}/config.yaml", f"{folder}/model.fp16.safetensors"]  # not the .ckpt
    paint = [f["path"] for f in models["hunyuan3d-2"]["files"]]
    assert models["hunyuan3d-2"]["repo"] == hunyuan.TEXTURE_MODEL
    assert "hunyuan3d-paint-v2-0/unet/diffusion_pytorch_model.bin" in paint
    assert "hunyuan3d-paint-v2-0/unet/diffusion_pytorch_model.safetensors" not in paint
    assert any(p.startswith("hunyuan3d-delight-v2-0/") for p in paint)
    mv = models["hunyuan3d-2mv"]
    assert mv["optional"] and mv["repo"] == hunyuan.MV_SHAPE_MODEL[0]
    assert all(f["path"].startswith(hunyuan.MV_SHAPE_MODEL[1] + "/") for f in mv["files"])  # not the turbo folder
    assert [m["id"] for m in models.values() if m["optional"]] == ["hunyuan3d-2mv"]


def test_the_manifest_has_the_two_background_removers_the_app_uses():
    from caster import framing
    models = by_id()
    assert [f["path"] for f in models["u2net"]["files"]] == [framing.FRAMING_REMOVER + ".onnx"]
    assert [f["path"] for f in models["birefnet-general-lite"]["files"]] == [framing.CAST_REMOVER + ".onnx"]


# ---- a small manifest and a fake server ---------------------------------------------------------

def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


FILES = {
    "a/config.json": b"{}" * 10,
    "a/weights.bin": bytes(range(256)) * 40,
    "extra/big.bin": b"x" * 5000,
    "cut.onnx": b"onnx" * 300,
}
REV = "1" * 40
MANIFEST = {"version": 1, "models": [
    {"id": "one", "title": "One", "use": "test", "licence": "MIT", "optional": False, "repo": "org/one",
     "revision": REV, "files": [{"path": p, "size": len(FILES[p]), "sha256": sha(FILES[p])}
                                for p in ("a/config.json", "a/weights.bin")]},
    {"id": "extra", "title": "Extra", "use": "test", "licence": "MIT", "optional": True, "repo": "org/extra",
     "revision": REV, "files": [{"path": "extra/big.bin", "size": 5000, "sha256": sha(FILES["extra/big.bin"])}]},
    {"id": "cut", "title": "Cut", "use": "test", "licence": "MIT", "optional": False, "folder": "u2net",
     "files": [{"path": "cut.onnx", "url": "https://example.invalid/cut-v1.onnx", "size": 1200,
                "sha256": sha(FILES["cut.onnx"])}]},
]}
URLS = {
    f"https://huggingface.co/org/one/resolve/{REV}/a/config.json": "a/config.json",
    f"https://huggingface.co/org/one/resolve/{REV}/a/weights.bin": "a/weights.bin",
    f"https://huggingface.co/org/extra/resolve/{REV}/extra/big.bin": "extra/big.bin",
    "https://example.invalid/cut-v1.onnx": "cut.onnx",
}


class Response(io.BytesIO):
    def __init__(self, data, status):
        super().__init__(data)
        self.status = status


class Server:
    """Stands in for the network: remembers what was asked, honours Range unless told not to."""

    def __init__(self, files=None, honour_range=True):
        self.files = dict(FILES if files is None else files)
        self.honour_range = honour_range
        self.asked = []

    def __call__(self, url, start):
        self.asked.append((URLS[url], start))
        data = self.files[URLS[url]]
        if start and self.honour_range:
            return Response(data[start:], 206)
        return Response(data, 200)


def test_an_empty_folder_misses_everything_required(tmp_path):
    s = downloads.status(tmp_path, manifest=MANIFEST)
    required = len(FILES["a/config.json"]) + len(FILES["a/weights.bin"]) + 1200
    assert s["ready"] is False and s["bytes"] == required and s["missing_bytes"] == required
    assert [m["id"] for m in s["models"]] == ["one", "extra", "cut"]
    assert s["models"][0]["missing_files"] == ["a/config.json", "a/weights.bin"]
    assert not any(tmp_path.iterdir())  # looking creates nothing


def test_run_fetches_the_required_files_into_the_cache_layout_and_writes_refs_main(tmp_path):
    server, seen = Server(), []
    after = downloads.run(tmp_path, opener=server, report=lambda d, t, n: seen.append((d, t, n)), manifest=MANIFEST)
    repo = tmp_path / "hf" / "hub" / "models--org--one"
    assert (repo / "snapshots" / REV / "a" / "weights.bin").read_bytes() == FILES["a/weights.bin"]
    assert (repo / "refs" / "main").read_text(encoding="utf-8") == REV
    assert (tmp_path / "u2net" / "cut.onnx").read_bytes() == FILES["cut.onnx"]
    assert after["ready"] and after["missing_bytes"] == 0
    assert not (tmp_path / "hf" / "hub" / "models--org--extra").exists()  # optional, not asked for
    assert not list(tmp_path.rglob("*.part"))
    assert [name for name, _ in server.asked] == ["a/config.json", "a/weights.bin", "cut.onnx"]
    done = [d for d, _, _ in seen]
    assert done == sorted(done) and done[-1] == after["bytes"] and {t for _, t, _ in seen} == {after["bytes"]}


def test_a_second_run_downloads_nothing(tmp_path):
    downloads.run(tmp_path, opener=Server(), manifest=MANIFEST)
    again = Server()
    assert downloads.run(tmp_path, opener=again, manifest=MANIFEST)["ready"]
    assert again.asked == []


def test_an_optional_model_is_fetched_only_when_asked_for(tmp_path):
    after = downloads.run(tmp_path, optional=("extra",), opener=Server(), manifest=MANIFEST)
    assert (tmp_path / "hf" / "hub" / "models--org--extra" / "snapshots" / REV / "extra" / "big.bin").is_file()
    assert after["ready"] and after["bytes"] == sum(len(v) for v in FILES.values())
    with pytest.raises(ValueError, match="not an optional model"):
        downloads.wanted(("one",), MANIFEST)


def test_a_part_file_is_continued_from_where_it_stopped(tmp_path):
    data = FILES["a/weights.bin"]
    dest = tmp_path / "w.bin"
    (tmp_path / "w.bin.part").write_bytes(data[:3000])
    server, got = Server(), []
    downloads.fetch(next(u for u, p in URLS.items() if p == "a/weights.bin"), dest, len(data), sha(data),
                    opener=server, progress=got.append)
    assert server.asked == [("a/weights.bin", 3000)] and sum(got) == len(data) - 3000
    assert dest.read_bytes() == data and not (tmp_path / "w.bin.part").exists()


def test_a_server_that_ignores_the_range_starts_the_file_again(tmp_path):
    data = FILES["a/weights.bin"]
    dest = tmp_path / "w.bin"
    (tmp_path / "w.bin.part").write_bytes(data[:3000])
    downloads.fetch(next(u for u, p in URLS.items() if p == "a/weights.bin"), dest, len(data), sha(data),
                    opener=Server(honour_range=False))
    assert dest.read_bytes() == data


def test_a_file_that_does_not_match_is_deleted_and_reported(tmp_path):
    wrong = Server({**FILES, "a/weights.bin": b"z" * len(FILES["a/weights.bin"])})  # right size, other content
    with pytest.raises(downloads.DownloadError, match="doesn't match"):
        downloads.run(tmp_path, opener=wrong, manifest=MANIFEST)
    snapshot = tmp_path / "hf" / "hub" / "models--org--one" / "snapshots" / REV
    assert (snapshot / "a" / "config.json").is_file()  # the file before it stays
    assert not (snapshot / "a" / "weights.bin").exists() and not list(tmp_path.rglob("*.part"))
    assert not (tmp_path / "hf" / "hub" / "models--org--one" / "refs" / "main").exists()  # the repo isn't complete
    short = Server({**FILES, "a/weights.bin": b"z" * 10})
    with pytest.raises(downloads.DownloadError, match="10 bytes instead of"):
        downloads.run(tmp_path, opener=short, manifest=MANIFEST)


def test_refs_main_pointing_elsewhere_is_not_ready_and_gets_repointed(tmp_path):
    downloads.run(tmp_path, opener=Server(), manifest=MANIFEST)
    ref = tmp_path / "hf" / "hub" / "models--org--one" / "refs" / "main"
    ref.write_text("2" * 40, encoding="utf-8")
    assert downloads.status(tmp_path, manifest=MANIFEST)["ready"] is False
    server = Server()
    assert downloads.run(tmp_path, opener=server, manifest=MANIFEST)["ready"] and server.asked == []
    assert ref.read_text(encoding="utf-8") == REV


# ---- server addresses of different speed --------------------------------------------------------

class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class FromAddress(io.BytesIO):
    """A response that says where it comes from. Every read takes `seconds` on the pretend clock."""

    def __init__(self, data, status, clock, seconds, peer, addresses):
        super().__init__(data)
        self.status, self.host, self.peer, self.addresses = status, "cdn.example.invalid", peer, addresses
        self._clock, self._seconds = clock, seconds

    def read(self, n=-1):
        block = super().read(n)
        if block:
            self._clock.t += self._seconds
        return block


class Cdn:
    """A download host with several addresses: `seconds_per_read` says how long one block takes on each."""

    def __init__(self, data, clock, book, seconds_per_read):
        self.data, self.clock, self.book, self.speed = data, clock, book, seconds_per_read
        self.opened = []

    def __call__(self, url, start):
        peer = self.book.choose("cdn.example.invalid", list(self.speed))
        self.opened.append((peer, start))
        return FromAddress(self.data[start:], 206 if start else 200, self.clock, self.speed[peer], peer, list(self.speed))


@pytest.fixture
def addresses(monkeypatch):
    """A fresh address book, a pretend clock, and blocks of 1000 bytes instead of 1 MiB."""
    book, clock = downloads.Addresses(), Clock()
    book.MIN_REMAINING = 5000
    monkeypatch.setattr(downloads, "_addresses", book)
    monkeypatch.setattr(downloads, "_clock", clock)
    monkeypatch.setattr(downloads, "CHUNK", 1000)
    monkeypatch.setattr(downloads.random, "choice", lambda items: items[0])  # the first one, so the test is repeatable
    return book, clock


def test_a_slow_address_is_left_for_a_faster_one_and_the_file_is_still_whole(tmp_path, addresses):
    book, clock = addresses
    data = bytes(range(256)) * 400  # 102,400 bytes = 103 blocks
    cdn = Cdn(data, clock, book, {"slow": 10.0, "fast-1": 1.0, "fast-2": 1.2})
    downloads.fetch("https://x.invalid/f", tmp_path / "f.bin", len(data), sha(data), opener=cdn)
    assert (tmp_path / "f.bin").read_bytes() == data
    peers = [p for p, _ in cdn.opened]
    # up to three addresses get measured; it then stays on fast-2, which is nearly as fast as fast-1 (a move
    # needs the other address to be 1.5 times faster), and never goes back to the slow one
    assert peers == ["slow", "fast-1", "fast-2"]
    assert [s for _, s in cdn.opened] == sorted(s for _, s in cdn.opened) and cdn.opened[1][1] > 0  # each continues
    assert book.rates["cdn.example.invalid"]["slow"] < book.rates["cdn.example.invalid"]["fast-1"]


def test_the_next_file_starts_on_the_best_address_already_known(tmp_path, addresses):
    book, clock = addresses
    data = b"q" * 60_000
    cdn = Cdn(data, clock, book, {"slow": 10.0, "fast-1": 1.0, "fast-2": 1.2})
    downloads.fetch("https://x.invalid/a", tmp_path / "a.bin", len(data), sha(data), opener=cdn)
    cdn.opened.clear()
    downloads.fetch("https://x.invalid/b", tmp_path / "b.bin", len(data), sha(data), opener=cdn)
    assert [p for p, _ in cdn.opened] == ["fast-1"]


def test_addresses_of_equal_speed_are_not_swapped_back_and_forth(tmp_path, addresses):
    book, clock = addresses
    data = b"q" * 200_000
    cdn = Cdn(data, clock, book, {"a": 1.0, "b": 1.1, "c": 0.9, "d": 1.0})
    downloads.fetch("https://x.invalid/f", tmp_path / "f.bin", len(data), sha(data), opener=cdn)
    assert len(cdn.opened) == 3  # the three probes, and no move after that: none is 1.5 times faster
    assert (tmp_path / "f.bin").read_bytes() == data


def test_a_host_with_one_address_is_never_reopened_and_the_end_of_a_file_is_left_alone(tmp_path, addresses):
    book, clock = addresses
    data = b"q" * 50_000
    one = Cdn(data, clock, book, {"only": 10.0})
    downloads.fetch("https://x.invalid/f", tmp_path / "f.bin", len(data), sha(data), opener=one)
    assert len(one.opened) == 1
    assert book.measured("h", "a", 1.0, ["a", "b"], remaining=book.MIN_REMAINING - 1) is False  # nearly done: stay
    assert book.measured("h", "a", 1.0, ["a", "b"], remaining=book.MIN_REMAINING) is True       # else try "b"
    assert book.choose("h", ["a", "b"]) == "b"


def test_a_response_without_an_address_is_downloaded_as_before(tmp_path, addresses):
    book, clock = addresses
    data = FILES["a/weights.bin"]
    server = Server()
    downloads.fetch(next(u for u, p in URLS.items() if p == "a/weights.bin"), tmp_path / "w.bin", len(data), sha(data),
                    opener=server)
    assert len(server.asked) == 1 and book.rates == {}


# ---- the download process, replaced by a small script -------------------------------------------

def script(body: str):
    def command(status_file, models_dir, optional):
        return [sys.executable, "-c", "import json, sys, time\n" + body, str(status_file)]
    return command


def test_downloader_reports_the_process_until_it_is_done(tmp_path, monkeypatch):
    monkeypatch.setattr(downloads, "_child_command", script(
        "json.dump({'state': 'done', 'done_bytes': 7, 'total_bytes': 7, 'file': None, 'error': None},"
        " open(sys.argv[1], 'w'))"))
    d = downloads.Downloader(tmp_path / "work")
    assert d.status()["state"] == "idle"
    d.start(tmp_path / "models")
    try:
        s = wait_for(lambda: d.status() if d.status()["state"] == "done" else None, what="the download to finish")
        assert s["done_bytes"] == 7 and s["error"] is None
    finally:
        d.close()


def test_downloader_pause_stops_the_process_and_start_runs_it_again(tmp_path, monkeypatch):
    monkeypatch.setattr(downloads, "_child_command", script(
        "json.dump({'state': 'running', 'done_bytes': 3, 'total_bytes': 9, 'file': 'x', 'error': None},"
        " open(sys.argv[1], 'w'))\ntime.sleep(60)"))
    d = downloads.Downloader(tmp_path / "work")
    d.start(tmp_path / "models")
    try:
        wait_for(lambda: d.status()["done_bytes"] == 3, what="the first progress")
        assert d.running()
        d.pause()
        assert not d.running()
        s = d.status()
        assert s["state"] == "paused" and s["done_bytes"] == 3 and s["total_bytes"] == 9
        d.start(tmp_path / "models")
        assert d.running() and d.status()["state"] == "running"
    finally:
        d.close()
    assert not d.running()


def test_a_process_that_dies_without_a_word_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(downloads, "_child_command", script("sys.exit(3)"))
    d = downloads.Downloader(tmp_path / "work")
    d.start(tmp_path / "models")
    try:
        s = wait_for(lambda: d.status() if d.status()["state"] == "error" else None, what="the error")
        assert "exit code 3" in s["error"]
    finally:
        d.close()


def test_the_worker_runs_the_download_and_writes_done(tmp_path, monkeypatch):
    from caster import download_worker
    monkeypatch.setattr(downloads, "_manifest", MANIFEST)
    monkeypatch.setattr(downloads, "_open", Server())
    status_file = tmp_path / "status.json"
    assert download_worker.main(["worker", str(status_file), str(tmp_path / "models")]) == 0
    d = downloads.Downloader(tmp_path)
    d.status_file = status_file
    s = d.status()
    assert s["state"] == "done" and s["done_bytes"] == s["total_bytes"] > 0
    assert downloads.status(tmp_path / "models", manifest=MANIFEST)["ready"]


def test_the_worker_writes_the_reason_when_a_download_fails(tmp_path, monkeypatch):
    from caster import download_worker
    monkeypatch.setattr(downloads, "_manifest", MANIFEST)
    monkeypatch.setattr(downloads, "_open", Server({**FILES, "a/config.json": b"?" * len(FILES["a/config.json"])}))
    status_file = tmp_path / "status.json"
    assert download_worker.main(["worker", str(status_file), str(tmp_path / "models")]) == 1
    d = downloads.Downloader(tmp_path)
    d.status_file = status_file
    s = d.status()
    assert s["state"] == "error" and "doesn't match" in s["error"]
