"""The Linux process and memory layer (caster/procs_linux.py, caster/_group_watch.py; decided 2026-11-16).

The reading of /proc text is plain logic and runs on any system. The tests with real processes run on Linux only
(in the Docker test container, tests/linux/run.ps1): they start small sleeping Pythons and stop only those."""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from caster import procs_linux
from conftest import wait_for

linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="real Linux processes")

MEMINFO = """MemTotal:       32000000 kB
MemFree:         1000000 kB
MemAvailable:    6000000 kB
SwapTotal:       4000000 kB
SwapFree:        3000000 kB
CommitLimit:    20000000 kB
Committed_AS:   18500000 kB
HugePages_Total:       0
"""


# ---- plain logic: any system ---------------------------------------------------------------------

def test_free_memory_in_the_usual_modes_is_available_ram_plus_free_swap():
    assert procs_linux.commit_free_kb(MEMINFO, "0\n") == 9000000
    assert procs_linux.commit_free_kb(MEMINFO, "1") == 9000000


def test_free_memory_in_strict_mode_is_what_is_left_of_the_commit_limit():
    assert procs_linux.commit_free_kb(MEMINFO, "2\n") == 1500000
    over = MEMINFO.replace("Committed_AS:   18500000", "Committed_AS:   21000000")
    assert procs_linux.commit_free_kb(over, "2") == 0  # never negative


def test_missing_meminfo_lines_read_as_zero():
    assert procs_linux.commit_free_kb("MemTotal: 5 kB\n", "0") == 0


def test_the_kernels_kill_count_is_read_from_vmstat():
    assert procs_linux.parse_oom_kills("nr_free_pages 12\noom_kill 7\npgfault 99\n") == 7
    assert procs_linux.parse_oom_kills("nr_free_pages 12\n") is None  # older kernels have no such line


# ---- real processes: Linux only -------------------------------------------------------------------

def _alive(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"  # a zombie is dead, just not collected yet
    except OSError:
        return False


# A child that starts a grandchild, writes both pids, and sleeps. Both stay in the child's process group.
FAMILY = """
import os, subprocess, sys, time
from pathlib import Path
grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
Path(sys.argv[1]).write_text(f"{os.getpid()} {grandchild.pid}")
time.sleep(120)
"""


def _pids(marker: Path) -> list:
    wait_for(lambda: marker.exists() and len(marker.read_text().split()) == 2, timeout=30, what="the family to start")
    return [int(p) for p in marker.read_text().split()]


@linux_only
def test_close_kills_the_child_and_what_it_started(tmp_path):
    marker = tmp_path / "pids.txt"
    proc, job = procs_linux.start_in_job([sys.executable, "-c", FAMILY, str(marker)])
    child, grandchild = _pids(marker)
    assert child == proc.pid and _alive(child) and _alive(grandchild)
    watcher = job._watcher
    job.close()
    wait_for(lambda: not _alive(child) and not _alive(grandchild), timeout=10, what="the family to be killed")
    proc.wait(timeout=10)
    assert watcher.poll() is not None  # the watcher has ended too
    job.close()  # a second close does nothing


@linux_only
def test_the_watcher_kills_the_family_when_the_starting_process_is_killed_hard(tmp_path):
    """A stand-in for Caster starts the family through start_in_job and is then killed with SIGKILL, so it can't
    clean up. The watcher notices and kills the child and the grandchild."""
    marker = tmp_path / "pids.txt"
    root = Path(__file__).resolve().parents[1]
    starter_code = (
        "import sys, time\n"
        f"sys.path.insert(0, {str(root)!r})\n"
        "from caster import procs_linux\n"
        f"proc, job = procs_linux.start_in_job([sys.executable, '-c', {FAMILY!r}, {str(marker)!r}])\n"
        "time.sleep(120)\n")
    starter = subprocess.Popen([sys.executable, "-c", starter_code])
    try:
        child, grandchild = _pids(marker)
        assert _alive(child) and _alive(grandchild)
        os.kill(starter.pid, signal.SIGKILL)  # a process this test started
        starter.wait(timeout=10)
        wait_for(lambda: not _alive(child) and not _alive(grandchild), timeout=10, what="the watcher to kill the family")
    finally:
        if starter.poll() is None:
            starter.kill()
            starter.wait(timeout=10)


@linux_only
def test_a_group_whose_pid_belongs_to_another_process_is_left_alone(tmp_path):
    """The guard against a reused pid: with a start time that doesn't match, nothing is killed."""
    from caster import _group_watch
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], start_new_session=True)
    try:
        real = _group_watch.start_time(sleeper.pid)
        assert real is not None
        assert _group_watch.kill_group(sleeper.pid, str(int(real) + 1)) is False
        time.sleep(0.3)
        assert _alive(sleeper.pid)
        assert _group_watch.kill_group(sleeper.pid, real) is True
        sleeper.wait(timeout=10)
    finally:
        if sleeper.poll() is None:
            sleeper.kill()
            sleeper.wait(timeout=10)
    assert _group_watch.kill_group(sleeper.pid, real) is True  # an empty group is not an error


@linux_only
def test_the_cap_refuses_memory_inside_the_child_and_the_peak_is_sampled(tmp_path):
    """RLIMIT_DATA for real: under a 300 MB cap the child can take 100 MB but not 400 MB more, and it lives to say
    so. The sampled peak shows the 100 MB it held."""
    out = tmp_path / "out.txt"
    code = ("import sys, time\nfrom pathlib import Path\n"
            "time.sleep(0.3)\n"  # the cap is set just after the start
            "held = bytearray(100 * 2**20)\ntime.sleep(1.0)\n"
            "try:\n    more = bytearray(400 * 2**20)\n    Path(sys.argv[1]).write_text('allocated')\n"
            "except MemoryError:\n    Path(sys.argv[1]).write_text('refused')\n")
    proc, job = procs_linux.start_in_job([sys.executable, "-c", code, str(out)], memory_limit=300 * 2**20)
    try:
        assert proc.wait(timeout=30) == 0
        assert out.read_text() == "refused"
        peak = job.peak_process_commit()
        assert 100 * 2**20 <= peak <= 300 * 2**20
        assert job.hit_memory_limit() is None  # Linux gives no signal
    finally:
        job.close()


@linux_only
def test_free_memory_numbers_are_read_from_this_machine():
    ram, commit = procs_linux.available_ram_gb(), procs_linux.available_commit_gb()
    assert ram > 0 and commit > 0
    kills = procs_linux.oom_kills()
    assert kills is None or kills >= 0
