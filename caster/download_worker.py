"""The model download, in its own process (started by downloads.Downloader).

    python -m caster.download_worker STATUS.json MODELS_DIR [optional model ids...]

It fetches what downloads.status() says is missing and writes its progress to STATUS.json about twice a second:
{"state": "running" | "done" | "error", "done_bytes", "total_bytes", "file", "error"}. Stopping this process is how
a download is paused; starting it again continues from the .part files.

The exit code is 0 when everything is in place, 1 otherwise (the reason is in STATUS.json).
"""
import sys
import time
import traceback
from pathlib import Path


def main(argv) -> int:
    status_file, models_dir, optional = Path(argv[1]), Path(argv[2]), tuple(argv[3:])
    from . import downloads
    last = {"t": 0.0, "done": 0, "total": 0, "file": None}

    def report(done, total, name):
        last.update(done=done, total=total, file=name)
        now = time.monotonic()
        if now - last["t"] >= downloads.STATUS_EVERY_S:
            last["t"] = now
            downloads.write_status(status_file, state="running", done_bytes=done, total_bytes=total, file=name,
                                   error=None)

    def finish(state, error=None):
        downloads.write_status(status_file, state=state, done_bytes=last["done"], total_bytes=last["total"],
                               file=None if state == "done" else last["file"], error=error)

    try:
        from . import config
        config.ensure_streams("download")
        try:
            import truststore
            truststore.inject_into_ssl()  # networks that inspect HTTPS: trust the system's certificate store
        except ImportError:
            pass
        after = downloads.run(models_dir, optional, report=report)
        last.update(done=after["bytes"] - after["missing_bytes"], total=after["bytes"])
        finish("done")
        return 0
    except downloads.DownloadError as e:
        finish("error", str(e))
        return 1
    except BaseException:
        finish("error", traceback.format_exc().strip().splitlines()[-1])
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
