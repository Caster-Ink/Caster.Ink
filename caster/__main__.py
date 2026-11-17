"""Start Caster.

    python -m caster                       desktop window (normal use)
    python -m caster --fake                desktop window with fake engines (no GPU, no models)
    python -m caster --headless            API + UI server only; prints its URL; stop with POST /api/shutdown
    python -m caster --browser             like --headless, and opens the UI in your default browser
    python -m caster --record DIR          any of the above, saving every API exchange to DIR for the website demo
"""
import argparse
import socket
import sys
from pathlib import Path


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main(argv=None):
    from . import config
    config.ensure_streams("caster.ink main", rotate=True)  # before argparse/uvicorn: both write to the streams
    ap = argparse.ArgumentParser(prog="caster")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--headless", action="store_true", help="serve without opening a window")
    mode.add_argument("--browser", action="store_true", help="serve and open the UI in the default browser")
    ap.add_argument("--port", type=int, default=0, help="0 = pick a free port")
    ap.add_argument("--library", type=Path, default=None,
                    help="use this library folder for this run only (default: the one chosen in Settings)")
    ap.add_argument("--fake", action="store_true", help="fake engines: no GPU, no models")
    ap.add_argument("--fake-delay", type=float, default=0.0,
                    help="with --fake: seconds each fake stage (and the fake cutout) takes, to see the progress display")
    ap.add_argument("--fake-setup", action="store_true",
                    help="with --fake: show the first-run screen (licences, a pretend model download)")
    ap.add_argument("--idle-timeout", type=float, default=60.0,
                    help="seconds without work before the GPU worker exits and frees the GPU")
    ap.add_argument("--record", type=Path, default=None, metavar="DIR",
                    help="save every /api and /files exchange to DIR (tape.jsonl + blobs/), for the website demo")
    args = ap.parse_args(argv)
    from . import machine
    if machine.ensure_file():  # first launch: every path starts at "default"
        print(f"[caster.ink] created the machine settings at {machine.settings_file()}", flush=True)
    if args.library is None:
        args.library = config.library_dir()

    config.setup_env()
    import uvicorn

    from .api import create_app
    from .service import Service
    from .worker import WorkerClient

    cutter = None
    if args.fake:
        from .engines.fake import fake_cutout as cutter
        if args.fake_delay:  # pause like a real cutout, so the queue's "Cutout" row can be seen
            import time
            instant_cutter = cutter

            def cutter(img):
                time.sleep(args.fake_delay)
                return instant_cutter(img)
    service = Service(args.library, WorkerClient(mode="process", fake=args.fake, idle_timeout=args.idle_timeout,
                                                 fake_delay=args.fake_delay), cutter=cutter)
    from .setup_page import Setup
    # The first-run screen: in the real app whenever a model is missing; with fake engines only when asked for.
    setup = Setup("fake" if args.fake and args.fake_setup else "off" if args.fake else "real",
                  fake_seconds=max(args.fake_delay * 10, 20.0))
    app = create_app(service, ui_dir=config.UI_DIR, fake=args.fake, setup=setup)
    if args.record:
        from .record import RecordMiddleware, Recorder
        app.add_middleware(RecordMiddleware, recorder=Recorder(args.record, library=args.library))
        print(f"[caster.ink] recording to {args.record}", flush=True)
    port = args.port or free_port()
    url = f"http://127.0.0.1:{port}/"
    print(f"[caster.ink] serving on {url}  (library: {args.library}, fake={args.fake})", flush=True)

    if not (args.headless or args.browser):
        from .app import run_window
        run_window(app, service, port)
        return 0

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    app.state.server = server  # lets POST /api/shutdown stop the server cleanly
    if args.browser:
        import threading
        import webbrowser
        threading.Timer(1.5, webbrowser.open, args=(url,)).start()
    try:
        server.run()
    finally:
        print("[caster.ink] shutting down: stopping the GPU worker", flush=True)
        service.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
