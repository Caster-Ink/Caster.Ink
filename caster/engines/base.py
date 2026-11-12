"""Shared engine interface."""


class JobCancelled(Exception):
    pass


class JobContext:
    """Given to an engine while it runs a job: report progress, check for cancellation."""

    def __init__(self, emit, cancel_event):
        self._emit = emit
        self._cancel = cancel_event

    def progress(self, stage: str, fraction: float = None, detail: str = None) -> None:
        self._emit({"type": "progress", "stage": stage, "fraction": fraction, "detail": detail})

    def check_cancel(self) -> None:
        """Engines call this between stages. A stage that is already running can't be interrupted."""
        if self._cancel.is_set():
            raise JobCancelled()


class Engine:
    family = ""

    def __init__(self):
        self.loaded = False

    def load(self, ctx: JobContext) -> None:
        self.loaded = True

    def run(self, params: dict, ctx: JobContext) -> dict:
        raise NotImplementedError

    def close(self) -> None:
        """Called when the worker stops, on every path. Engines that start other processes stop them here."""
