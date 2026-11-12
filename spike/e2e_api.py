"""Milestone 2 end-to-end check through the real API and a real worker process.

Usage (from the project folder):
    .venv\\Scripts\\python.exe spike\\e2e_api.py --fake --library <temp dir>     # no GPU, checks the plumbing
    .venv\\Scripts\\python.exe spike\\e2e_api.py                                 # real models, real library

Starts `python -m caster --headless`, then: prompt -> 4 concepts -> pick the first take that passes the
crop check -> cast -> checks model.glb -> waits for the worker to exit on idle and the GPU to be released ->
POST /api/shutdown. Prints everything it sees.
"""
import argparse
import json
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / ".venv" / "Scripts" / "python.exe"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Api:
    def __init__(self, port):
        self.base = f"http://127.0.0.1:{port}"

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())

    def get(self, path):
        return self.call("GET", path)

    def post(self, path, body=None):
        return self.call("POST", path, body if body is not None else {})


def log(msg):
    print(f"[e2e {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def wait_run(api, rid, states, timeout):
    end, last = time.time() + timeout, None
    while time.time() < end:
        r = api.get(f"/api/runs/{rid}")
        job = next((j for j in r["jobs"] if j["state"] in ("running", "gpu_busy")), None)
        seen = (r["state"], job and (job["progress"] or {}).get("stage"), job and job.get("gpu_reason"))
        if seen != last:
            log(f"run state={seen[0]} stage={seen[1]}" + (f" GPU: {seen[2]}" if seen[2] else ""))
            last = seen
        if r["state"] in states:
            return r
        if r["state"] == "waiting_gpu":
            raise SystemExit("stopped: something else is using the GPU (see above). Nothing was continued.")
        time.sleep(1)
    raise SystemExit(f"timed out after {timeout} s waiting for {states}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fake", action="store_true")
    ap.add_argument("--library", default=str(ROOT / "library"))
    ap.add_argument("--prompt", default="a weathered oak barrel bound with blackened iron hoops")
    ap.add_argument("--idle-timeout", type=float, default=20)
    ap.add_argument("--concepts-only", action="store_true",
                    help="stop after the concepts (checks GPU release on idle exit without a full cast)")
    args = ap.parse_args()

    port = free_port()
    cmd = [str(PY), "-m", "caster", "--headless", "--port", str(port), "--library", args.library,
           "--idle-timeout", str(args.idle_timeout)] + (["--fake"] if args.fake else [])
    log("starting: " + " ".join(cmd))
    server = subprocess.Popen(cmd, cwd=ROOT)
    api = Api(port)
    try:
        for _ in range(60):
            try:
                api.get("/api/status")
                break
            except OSError:
                time.sleep(0.5)
        log(f"server up, status={api.get('/api/status')}")
        t0 = time.time()
        rid = api.post("/api/runs/prompt", {"prompt": args.prompt, "style": "freeform", "seed": 1000})["id"]
        log(f"run {rid} created")
        r = wait_run(api, rid, ("waiting_pick", "failed"), 600)
        if r["state"] == "failed":
            raise SystemExit(f"concepts failed: {r['error']}")
        for t in r["concepts"]["takes"]:
            log(f"take {t['take']} seed {t['seed']}: {t['framing']['reason']}")
        log("concept round: " + json.dumps(r["concepts"]["rounds"]))
        if not args.concepts_only:
            good = next((t for t in r["concepts"]["takes"] if t["framing"]["ok"]), None)
            if good is None:
                raise SystemExit("no take passed the crop check; stopping here")
            api.post(f"/api/runs/{rid}/pick", {"take": good["take"], "seed": 1234})
            log(f"picked take {good['take']}")
            r = wait_run(api, rid, ("done", "failed"), 1200)
            if r["state"] == "failed":
                raise SystemExit(f"cast failed: {r['error']}")
            total = time.time() - t0
            log(f"done in {total:.0f} s wall time (prompt to model)")
            log("cast: " + json.dumps({k: r["cast"].get(k) for k in ("times_s", "peak_gpu_mib", "faces_shape",
                                                                       "faces_model", "seed")}))

            import trimesh
            scene = trimesh.load(Path(args.library) / rid / r["files"]["model"])
            geom = list(scene.geometry.values())[0] if hasattr(scene, "geometry") else scene
            tex = getattr(getattr(geom.visual, "material", None), "baseColorTexture", None)
            log(f"model.glb: {len(geom.faces)} faces, uv={getattr(geom.visual, 'uv', None) is not None}, "
                f"texture={None if tex is None else tex.size}")

        log(f"worker before idle exit: {api.get('/api/status')['worker']}")
        log(f"waiting up to {args.idle_timeout + 15:.0f} s for the worker to exit on idle")
        end = time.time() + args.idle_timeout + 15
        while time.time() < end and api.get("/api/status")["worker"]["state"] != "stopped":
            time.sleep(1)
        log(f"worker: {api.get('/api/status')['worker']}")
        log(f"GPU now: {api.get('/api/gpu')}")
    finally:
        try:
            api.post("/api/shutdown")
        except OSError:
            pass
        try:
            code = server.wait(timeout=60)
            log(f"server exited with code {code}")
        except subprocess.TimeoutExpired:
            log(f"server did not exit within 60 s; it is still running as PID {server.pid}")


if __name__ == "__main__":
    sys.exit(main())
