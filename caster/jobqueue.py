"""The job queue, saved to library/queue.json so it survives closing the app.

A job is one GPU task: kind "concepts" (draw concept images) or "cast" (params["step"] is "shape" or "texture").
States: queued -> running -> done | failed | cancelled.  "gpu_busy" = waiting for the user to choose
Continue or Cancel because something else was using the GPU. Named jobqueue (not queue) so it doesn't
shadow Python's standard-library queue module.
"""
import json
import threading
import uuid
from datetime import datetime
from pathlib import Path

from .library import _atomic_write_json, _read_json

ACTIVE = ("queued", "running", "gpu_busy")
FINISHED = ("done", "failed", "cancelled")
KEEP_FINISHED = 100  # finished jobs kept in the list for the Queue screen


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class JobQueue:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.RLock()
        self.paused = False
        self.jobs = []
        if self.path.exists():
            data = _read_json(self.path)
            self.paused = data.get("paused", False)
            self.jobs = data.get("jobs", [])
            for j in self.jobs:  # the app was closed mid-job: run it again
                if j["state"] in ("running", "gpu_busy"):
                    j.update(state="queued", progress=None, gpu_reason=None)
            self._save()

    def _save(self) -> None:
        finished = [j for j in self.jobs if j["state"] in FINISHED]
        if len(finished) > KEEP_FINISHED:
            drop = {j["id"] for j in finished[:len(finished) - KEEP_FINISHED]}
            self.jobs = [j for j in self.jobs if j["id"] not in drop]
        _atomic_write_json(self.path, {"paused": self.paused, "jobs": self.jobs})

    def add(self, kind: str, run_id: str, params: dict, batch_id: str = None, label: str = "") -> dict:
        with self._lock:
            job = {"id": uuid.uuid4().hex[:12], "kind": kind, "run_id": run_id, "params": params,
                   "batch_id": batch_id, "label": label, "state": "queued", "created": _now(),
                   "started": None, "finished": None, "progress": None, "error": None,
                   "gpu_reason": None, "gpu_override": False, "attempts": 0}
            self.jobs.append(job)
            self._save()
            return dict(job)

    def get(self, job_id: str) -> dict:
        with self._lock:
            for j in self.jobs:
                if j["id"] == job_id:
                    return j
        raise KeyError(job_id)

    def update(self, job_id: str, persist: bool = True, **fields) -> dict:
        with self._lock:
            job = self.get(job_id)
            job.update(fields)
            if persist:
                self._save()
            return dict(job)

    def next_runnable(self, skip=None):
        """The first queued job, or None. `skip(job)` -> True leaves a job waiting (Safe mode holds back 3D jobs)."""
        with self._lock:
            if self.paused or any(j["state"] in ("running", "gpu_busy") for j in self.jobs):
                return None
            return next((dict(j) for j in self.jobs if j["state"] == "queued" and not (skip and skip(j))), None)

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            self.paused = paused
            self._save()

    def move(self, job_id: str, index: int) -> None:
        """Move a queued job to a position among the queued jobs (0 = runs next)."""
        with self._lock:
            job = self.get(job_id)
            if job["state"] != "queued":
                raise ValueError("only queued jobs can be moved")
            self.jobs.remove(job)
            queued = [j for j in self.jobs if j["state"] == "queued"]
            index = max(0, min(index, len(queued)))
            anchor = queued[index] if index < len(queued) else None
            self.jobs.insert(self.jobs.index(anchor) if anchor else len(self.jobs), job)
            self._save()

    def retry(self, job_id: str) -> dict:
        with self._lock:
            job = self.get(job_id)
            if job["state"] not in ("failed", "cancelled"):
                raise ValueError("only failed or cancelled jobs can be retried")
            self.jobs.remove(job)
            job.update(state="queued", error=None, progress=None, started=None, finished=None,
                       gpu_reason=None, gpu_override=False)
            self.jobs.append(job)
            self._save()
            return dict(job)

    def active_for_run(self, run_id: str) -> list:
        with self._lock:
            return [dict(j) for j in self.jobs if j["run_id"] == run_id and j["state"] in ACTIVE]

    def snapshot(self) -> dict:
        with self._lock:
            return {"paused": self.paused, "jobs": [dict(j) for j in self.jobs]}
