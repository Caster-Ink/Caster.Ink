"""The GPU worker: a child process that runs one job at a time.

- One process serves one engine family ("concepts" or "cast"). Switching family means stopping this process
  and starting a new one, so GPU memory is always fully released between the two model stacks.
- After `idle_timeout` seconds without work the process exits by itself, which frees the GPU completely.
- Before it loads a model, it checks nvidia-smi. If something else is using the GPU it reports "gpu_busy"
  and does nothing; the user decides (Continue sends the job again with gpu_override=True).
- After a failed job the process exits, so the next job starts from a clean state.

`serve()` is the loop. It runs in a real process (WorkerClient mode="process") or, for tests, in a thread
(mode="thread") with fake engines.
"""
import multiprocessing as mp
import os
import queue
import threading
import time
import traceback

from .engines.base import JobCancelled, JobContext


def serve(family, make_engine, cmd_q, evt_q, cancel_event, gpu_probe, idle_timeout, sampler_factory=None):
    state = {"engine": None}
    evt_q.put({"type": "started", "family": family, "pid": os.getpid()})
    try:
        _serve_loop(family, make_engine, cmd_q, evt_q, cancel_event, gpu_probe, idle_timeout, sampler_factory, state)
    finally:
        if state["engine"] is not None:
            state["engine"].close()  # e.g. the private ComfyUI: stopped on every way out of the loop


def _serve_loop(family, make_engine, cmd_q, evt_q, cancel_event, gpu_probe, idle_timeout, sampler_factory, state):
    engine = None
    while True:
        try:
            cmd = cmd_q.get(timeout=idle_timeout)
        except queue.Empty:
            evt_q.put({"type": "exit", "reason": "idle"})
            return
        if cmd["type"] == "stop":
            evt_q.put({"type": "exit", "reason": "stopped"})
            return
        job = cmd["job"]
        jid = job["id"]
        # cancel_event is cleared by the parent in WorkerClient.submit(), before the job is sent. Clearing it
        # here would lose a Cancel pressed between "job marked running" and "worker picked it up".
        ctx = JobContext(lambda e, jid=jid: evt_q.put({**e, "job_id": jid}), cancel_event)
        sampler = None
        try:
            load_s = 0.0
            if engine is None or not engine.loaded:
                if not job.get("gpu_override"):
                    reason = gpu_probe()
                    if reason:
                        evt_q.put({"type": "gpu_busy", "job_id": jid, "reason": reason})
                        continue
                if sampler_factory:
                    sampler = sampler_factory()
                    sampler.start()
                t = time.time()
                engine = state["engine"] = engine or make_engine(family)
                engine.load(ctx)
                load_s = round(time.time() - t, 1)
            elif sampler_factory:
                sampler = sampler_factory()
                sampler.start()
            t = time.time()
            result = engine.run(job["params"], ctx)
            result.setdefault("times_s", {})
            result["times_s"]["load"] = load_s
            result["times_s"]["job_total"] = round(time.time() - t + load_s, 1)
            if sampler:
                result["peak_gpu_mib"] = sampler.stop()
                sampler = None
            evt_q.put({"type": "done", "job_id": jid, "result": result})
        except JobCancelled:
            evt_q.put({"type": "cancelled", "job_id": jid})
        except Exception as e:
            info = getattr(e, "info", None)  # framing.CutoutMemoryError: its message reads on its own, no type name
            evt_q.put({"type": "failed", "job_id": jid, "error": str(e) if info else f"{type(e).__name__}: {e}",
                       "info": info, "traceback": traceback.format_exc()})
            evt_q.put({"type": "exit", "reason": "after failure"})
            return
        finally:
            if sampler:
                sampler.stop()


def worker_main(family, fake, cmd_q, evt_q, cancel_event, idle_timeout, fake_delay=0.0):
    """Entry point of the real child process (spawned, so it starts from a fresh interpreter)."""
    from . import config
    config.ensure_streams(f"gpu worker ({family})")  # progress bars write to stderr
    config.setup_env()
    from . import gpu
    from .engines import make_engine
    probe = (lambda: None) if fake else (lambda: gpu.busy_reason(gpu.snapshot(), own_pids={os.getpid()}))
    sampler = None if fake else gpu.PeakSampler
    opts = {"delay": fake_delay} if fake else {}
    serve(family, lambda fam: make_engine(fam, fake=fake, **opts), cmd_q, evt_q, cancel_event, probe,
          idle_timeout, sampler)


class WorkerClient:
    """Parent-side handle: starts/stops the worker, sends jobs, collects events."""

    def __init__(self, mode: str = "process", fake: bool = False, idle_timeout: float = 60.0,
                 make_engine=None, gpu_probe=None, fake_delay: float = 0.0):
        self.mode = mode
        self.fake = fake
        self.fake_delay = fake_delay
        self.idle_timeout = idle_timeout
        self._make_engine = make_engine  # thread mode only
        self._gpu_probe = gpu_probe or (lambda: None)  # thread mode only
        self.family = None
        self.state = "stopped"  # stopped | idle | busy
        self.current_job = None
        self.pid = None
        self.starts = 0
        self._proc = None
        self._cmd = self._evt = self._cancel = None
        self._pending = []  # events synthesised by the client itself

    def _start(self, family):
        if self.mode == "process":
            ctx = mp.get_context("spawn")
            self._cmd, self._evt, self._cancel = ctx.Queue(), ctx.Queue(), ctx.Event()
            self._proc = ctx.Process(target=worker_main, name=f"caster-worker-{family}", daemon=True,
                                     args=(family, self.fake, self._cmd, self._evt, self._cancel,
                                           self.idle_timeout, self.fake_delay))
            self._proc.start()
            self.pid = self._proc.pid
        else:
            self._cmd, self._evt, self._cancel = queue.Queue(), queue.Queue(), threading.Event()
            self._proc = threading.Thread(target=serve, daemon=True, name=f"caster-worker-{family}",
                                          args=(family, self._make_engine, self._cmd, self._evt, self._cancel,
                                                self._gpu_probe, self.idle_timeout))
            self._proc.start()
            self.pid = os.getpid()
        self.family = family
        self.state = "idle"
        self.starts += 1

    def submit(self, job: dict) -> None:
        if self.state != "stopped" and self.family != job["kind"]:
            self.stop()
        if self.state == "stopped":
            self._start(job["kind"])
        self.current_job = job["id"]
        self.state = "busy"
        self._cancel.clear()  # a stale Cancel from the previous job must not hit this one
        self._cmd.put({"type": "job", "job": job})

    def cancel_current(self) -> None:
        if self._cancel is not None:
            self._cancel.set()

    def poll(self, timeout: float = 0.2) -> list:
        events, self._pending = self._pending, []
        if self._evt is None:
            time.sleep(timeout)
            return events
        try:
            events.append(self._evt.get(timeout=timeout))
            while True:
                events.append(self._evt.get_nowait())
        except queue.Empty:
            pass
        for e in events:
            if e["type"] in ("done", "failed", "cancelled", "gpu_busy") and e.get("job_id") == self.current_job:
                self.current_job = None
                self.state = "idle"
            elif e["type"] == "exit":
                if self.current_job is not None:  # exited (idle timeout) before it picked up our job
                    events.append({"type": "requeue", "job_id": self.current_job})
                # "stopped" must mean the GPU memory is really free: the process sends "exit" and only then
                # tears down CUDA (seen 2026-11-07: 1,763 MiB still held right after the exit message).
                if self._proc is not None:
                    self._proc.join(timeout=30)
                self._reset()
        if self.mode == "process" and self._proc is not None and not self._proc.is_alive() and self.state != "stopped":
            code = self._proc.exitcode
            if self.current_job is not None:
                events.append({"type": "failed", "job_id": self.current_job,
                               "error": f"The GPU worker process ended unexpectedly (exit code {code})."})
            self._reset()
        return events

    def _reset(self):
        self.state = "stopped"
        self.current_job = None
        self.family = None
        self.pid = None

    def stop(self, timeout: float = 30.0) -> None:
        """Stop this worker (only the process Caster started). Waits for a running job's current stage."""
        if self._proc is None:
            return
        try:
            # Ask a running job to stop at its next stage boundary first (seen 2026-11-07: closing mid-job
            # otherwise waited the full 30 s). The service has already stopped listening, so the job stays
            # "running" in queue.json and is queued again on the next start.
            self.cancel_current()
            self._cmd.put({"type": "stop"})
            self._proc.join(timeout=timeout)
            if self.mode == "process" and self._proc.is_alive():
                self._proc.terminate()  # our own child process only
                self._proc.join(timeout=10)
        finally:
            # drain remaining events so a later poll() doesn't see stale ones from this worker
            if self._evt is not None:
                try:
                    while True:
                        e = self._evt.get_nowait()
                        if e["type"] in ("done", "failed", "cancelled", "gpu_busy"):
                            self._pending.append(e)
                except queue.Empty:
                    pass
            self._proc = None
            self._evt = None
            self._reset()

    def info(self) -> dict:
        return {"state": self.state, "family": self.family, "pid": self.pid, "current_job": self.current_job}
