"""Linux: kill a process group when the process that started it is gone (started by procs_linux.start_in_job).

    python _group_watch.py GROUP_ID LEADER_START_TIME

It reads its stdin, a pipe whose other end only the starting process holds. When that process closes the pipe or ends
in any way (a hard kill included), the read returns and this kills the group, then exits. It is run by path and uses
the standard library only, so it starts fast and never loads the app.

A group id is the pid of the process the group started with. Before killing, `kill_group` checks that this pid
doesn't belong to a different process by now (a reused pid): it compares the start time Linux keeps for every process.
"""
import os
import signal
import sys


def start_time(pid: int):
    """The kernel's start time of a process (clock ticks since boot, as text), or None when there is no such process."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
            return f.read().rsplit(")", 1)[1].split()[19]  # field 22; the name (field 2) may contain spaces and ")"
    except (OSError, IndexError):
        return None


def kill_group(group_id: int, leader_start_time: str) -> bool:
    """SIGKILL every process in the group. False (and nothing is killed) when the group's pid now belongs to another
    process. A group that is already empty is not an error."""
    now = start_time(group_id)
    if now is not None and now != leader_start_time:
        return False
    try:
        os.killpg(group_id, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    return True


def main(argv) -> int:
    group_id, leader_start_time = int(argv[1]), argv[2]
    try:
        while sys.stdin.buffer.read(4096):  # nothing is ever written: this returns when the pipe closes
            pass
    except OSError:
        pass
    kill_group(group_id, leader_start_time)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
