import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# Before any caster import: tests must never read or write the real %APPDATA%\Caster.Ink\settings.json.
os.environ["CASTER_SETTINGS_DIR"] = tempfile.mkdtemp(prefix="caster-machine-")

from caster.engines import make_engine  # noqa: E402
from caster.engines.fake import fake_cutout  # noqa: E402
from caster.service import Service  # noqa: E402
from caster.worker import WorkerClient  # noqa: E402


def wait_for(cond, timeout=10.0, interval=0.05, what="condition"):
    end = time.time() + timeout
    while time.time() < end:
        value = cond()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError(f"timed out waiting for {what}")


@pytest.fixture
def make_service(tmp_path):
    """Service with a thread-mode worker running fake engines. Deletes go to shutil.rmtree, not the
    Recycle Bin, and only inside pytest's temporary folder."""
    created = []

    def _make(library=None, gpu_probe=None, idle_timeout=2.0, start=True, **fake_opts):
        worker = WorkerClient(mode="thread", idle_timeout=idle_timeout, gpu_probe=gpu_probe,
                              make_engine=lambda fam: make_engine(fam, fake=True, **fake_opts.get(fam, {})))
        svc = Service(library or tmp_path / "library", worker, start=start, poll_interval=0.02,
                      trash=lambda p: shutil.rmtree(p), cutter=fake_cutout)
        created.append(svc)
        return svc

    yield _make
    for svc in created:
        svc.shutdown()
