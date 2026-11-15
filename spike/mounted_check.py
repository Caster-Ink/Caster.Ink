"""How often does the white-edge start mount objects on a frame, plaque or board? Uses the GPU.

Usage (from the project folder):
    .venv\\Scripts\\python.exe spike\\mounted_check.py --dry                  (CPU only: take count, mask numbers)
    .venv\\Scripts\\python.exe spike\\mounted_check.py                        (step 1: noise vs white_edges)
    .venv\\Scripts\\python.exe spike\\mounted_check.py --ways edge_half,edge_soft,edge_word,flat_30 --subjects war_hammer,sword
    .venv\\Scripts\\python.exe spike\\mounted_check.py --styles realistic,hand_painted,voxel,dark_fantasy,clay --subjects war_hammer,sword --seeds 1000,1002 --app-check
    (--ways, --subjects, --styles and --seeds are comma lists; step 1 = the default: Freeform, all subjects, seeds
    1000/1002/1003/1004, noise and white_edges. Files of other styles are named <style>_<subject>_<way>_seed<n>.png.)
  --app-check  also draws the war hammer, seeds 1000 and 1002, through the app's own ConceptEngine.run with the start
               styles.concept_start("freeform") gives now, and compares the images pixel for pixel with step 1's
               noise takes (20261113-175306_mounted). Checks the Freeform -> noise change end to end on the GPU.

Found 2026-11-13 (spike/hammer_start_check.py): Freeform hammers came out on frames/plaques/blocks 12 of 12 with the
app's white-edge start, and as standalone hammers 4 of 4 with plain noise. This draws a chosen set of subjects in
Freeform (long, thin or flat things suspected; barrel, chest and cactus as controls) with seeds 1000, 1002, 1003,
1004 (1001 is left out: it draws a sheet of several objects whatever the prompt).

Ways (starting latents = noise + amp * mask * white / sigma_max, as in caster/engines/concept.py):
  noise        plain noise: what the pipeline draws with no latents passed (baseline)
  white_edges  the app's start: square hole 0.5, feather 0.15, amp 1 (caster.engines.concept.WHITE_EDGES)
  edge_half    the same mask at amp 0.5: less white, so maybe less of a square for the model to copy
  edge_soft    hole 0.25, feather 0.75, amp 1: a long gentle rise from the middle to the border, no sharp step
  edge_word    white_edges, plus ", standalone, not mounted on a board or frame" after the subject
               (risk: CLIP is poor at "not", so naming the frame may draw more frames)
  flat_30      no hole: white at amp 0.3 over the whole image (added after step 1, see below)

Step 1 result (2026-11-13, 20261113-175306_mounted): white_edges mounted 36 of 36 long/thin/flat takes, 0 of 16
for shield, barrel, chest, cactus; plain noise mounted none. The white_edges object area is about 0.33 for nearly
every subject, mounted or not: the model fills the centre hole whatever the subject.

Every take gets the app's crop check, the background measure, a u2net cutout on magenta (what the framing check
sees), and shape numbers of the cutout mask, to see if a mounted take could be detected:
  solidity     object area / convex hull area (a plaque is a solid blob; a diagonal hammer alone is not)
  rect         object area / bounding-box area
Sheets: images.png and cutouts.png, rows = subject, columns = way x seed. Mounted / not mounted is judged by eye
afterwards; nothing here decides it.

Memory: the process puts itself in a Windows job object capped at CAP_GB, so it fails with an out-of-memory error
instead of starving the machine. The job's peak commit is written to the .json.
It stops before loading anything if the GPU looks busy (caster/gpu.py busy_reason).
"""
import json
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "spike"))
RESULTS = ROOT / "spike" / "results"
CAP_GB = 22  # 14 was too low (2026-11-13): load alone committed 11.73 GB, then the first move to the GPU hit the cap

from caster import config  # noqa: E402

config.setup_env()

from caster import gpu, styles  # noqa: E402

STYLES = ["freeform"]
SEEDS = [1000, 1002, 1003, 1004]
STEP1 = RESULTS / "20261113-175306_mounted"
APP_CHECK_SEEDS = [1000, 1002]
SUBJECTS = {
    # suspected: long, thin or flat
    "war_hammer": "a heavy two-handed dwarven war hammer with a long wooden handle",
    "smith_hammer": "a blacksmith's hammer",
    "sword": "a longsword with a leather-wrapped grip",
    "spear": "a wooden spear with an iron tip",
    "axe": "a double-headed battle axe",
    "staff": "a wizard's wooden staff with a glowing crystal on top",
    "shovel": "a garden shovel",
    "bow": "a wooden longbow",
    "key": "an old iron key",
    "shield": "a round wooden shield with an iron rim",
    # controls: were fine with white_edges before
    "barrel": "a wooden barrel",
    "chest": "a wooden treasure chest with iron bands",
    "cactus": "a cactus in a clay pot",
}
WORD = ", standalone, not mounted on a board or frame"
WAYS = {
    "noise": None,
    "white_edges": {"hole": 0.5, "feather": 0.15, "amp": 1.0},
    "edge_half": {"hole": 0.5, "feather": 0.15, "amp": 0.5},
    "edge_soft": {"hole": 0.25, "feather": 0.75, "amp": 1.0},
    "edge_word": {"hole": 0.5, "feather": 0.15, "amp": 1.0, "word": WORD},
    # added after step 1: no hole at all, so no shape to copy; a little white everywhere (hole -1 = mask 1 everywhere)
    "flat_30": {"hole": -1.0, "feather": 0.001, "amp": 0.3},
}


def cap_this_process(limit_bytes):
    """Put this process in a kill-on-close job with a per-process commit limit. Returns the job."""
    import ctypes
    from caster.engines.comfy import KillOnCloseJob
    job = KillOnCloseJob(limit_bytes)
    job.add(ctypes.windll.kernel32.GetCurrentProcess())
    return job


def job_peak_commit(job):
    import ctypes
    from caster.engines.comfy import EXTENDED_LIMIT_INFORMATION, _Extended
    info = _Extended()
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.QueryInformationJobObject(job.handle, EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info), None)
    return round(info.PeakProcessMemoryUsed / 2**30, 2)


def mask_of(v, n=128):
    from caster.engines.concept import edge_mask
    return v["amp"] * edge_mask(n, v["hole"], v["feather"])


def shape(rgba):
    import cv2
    import numpy as np
    a = (np.asarray(rgba)[:, :, 3] >= 128).astype(np.uint8)
    area = int(a.sum())
    if area == 0:
        return {"solidity": None, "rect": None}
    pts = cv2.findNonZero(a)
    hull = cv2.convexHull(pts)
    x, y, w, h = cv2.boundingRect(pts)
    return {"solidity": round(area / max(cv2.contourArea(hull), 1.0), 3), "rect": round(area / (w * h), 3)}


def on_magenta(rgba):
    from PIL import Image
    bg = Image.new("RGBA", rgba.size, (255, 0, 255, 255))
    bg.alpha_composite(rgba)
    return bg.convert("RGB")


def file_stem(style, key, way, seed):
    """Freeform keeps step 1's and step 2's names; other styles get the style in front."""
    return f"{key}_{way}_seed{seed}" if style == "freeform" else f"{style}_{key}_{way}_seed{seed}"


def step1_refs():
    return [STEP1 / f"war_hammer_noise_seed{x}.png" for x in APP_CHECK_SEEDS]


def main():
    args = sys.argv[1:]
    dry = "--dry" in args
    ways = list(WAYS)[:2]
    if "--ways" in args:
        ways = args[args.index("--ways") + 1].split(",")
        bad = [w for w in ways if w not in WAYS]
        if bad:
            print(f"unknown ways: {bad}; known: {list(WAYS)}")
            return 2
    if "--subjects" in args:
        keep = args[args.index("--subjects") + 1].split(",")
        bad = [k for k in keep if k not in SUBJECTS]
        if bad:
            print(f"unknown subjects: {bad}; known: {list(SUBJECTS)}")
            return 2
        for k in list(SUBJECTS):
            if k not in keep:
                del SUBJECTS[k]
    if "--styles" in args:
        known = [s["id"] for s in styles.load()["styles"]]
        STYLES[:] = args[args.index("--styles") + 1].split(",")
        bad = [s for s in STYLES if s not in known]
        if bad:
            print(f"unknown styles: {bad}; known: {known}")
            return 2
    if "--seeds" in args:
        SEEDS[:] = [int(x) for x in args[args.index("--seeds") + 1].split(",")]
    app_check = "--app-check" in args
    rows = [(st, key) for st in STYLES for key in SUBJECTS]
    total = len(ways) * len(rows) * len(SEEDS)
    if dry:
        for way in ways:
            v = WAYS[way]
            if v:
                m = mask_of(v)
                print(f"{way}: mean {float(m.mean()):.3f}, centre {float(m[0, 0, 64, 64]):.3f}, "
                      f"mid-edge {float(m[0, 0, 64, 0]):.3f}, quarter {float(m[0, 0, 64, 16]):.3f}")
        print(f"ways {ways}; styles {STYLES}; subjects {list(SUBJECTS)}; seeds {SEEDS}; takes to draw: {total}"
              + (f" + {len(APP_CHECK_SEEDS)} for the app check (start now: "
                 f"{styles.concept_start('freeform', styles.load())})" if app_check else ""))
        missing = [str(p) for p in step1_refs() if not p.exists()] if app_check else []
        print(f"step 1 reference images missing: {missing or 'none'}")
        return 0

    reason = gpu.busy_reason(gpu.snapshot())
    if reason:
        print(f"[mounted] not started: the GPU is {reason}. Nothing was loaded.", flush=True)
        return 2
    job = cap_this_process(CAP_GB * 2**30)

    import torch
    from PIL import Image, ImageDraw
    from caster.engines.concept import ConceptEngine, start_noise, white_latent
    from caster.framing import check_framing, remove_background
    from framing_order_check import background

    data = styles.load()
    tag = time.strftime("%Y%m%d-%H%M%S") + "_mounted"
    out_dir = RESULTS / tag
    out_dir.mkdir(parents=True)
    out = RESULTS / f"{tag}.json"
    result = {"tag": tag, "ok": False, "styles": STYLES, "seeds": SEEDS, "subjects": SUBJECTS,
              "ways": {w: WAYS[w] for w in ways}, "cap_gb": CAP_GB, "takes": [], "times_s": {}}
    sampler = gpu.PeakSampler()
    sampler.start()
    try:
        s = time.time()

        class Ctx:
            def progress(self, *a, **k):
                pass

            def check_cancel(self):
                pass

        eng = ConceptEngine()
        eng.load(Ctx())
        pipe = eng.pipe
        pipe.scheduler.set_timesteps(4)
        sigma = float(pipe.scheduler.init_noise_sigma)
        white = white_latent()
        result["times_s"]["load"] = round(time.time() - s, 1)
        print(f"[mounted] load: {result['times_s']['load']} s, sigma_max {sigma:.3f}, "
              f"peak commit so far {job_peak_commit(job)} GB", flush=True)

        if app_check:
            start = styles.concept_start("freeform", data)
            run_dir = out_dir / "app_check"
            r = eng.run({"run_dir": str(run_dir), "full_prompt": styles.full_prompt(SUBJECTS["war_hammer"], "freeform", data),
                         "seeds": APP_CHECK_SEEDS, "files": [f"seed{x}.png" for x in APP_CHECK_SEEDS], "size": 1024,
                         "start": start}, Ctx())
            same = {}
            for take, ref in zip(r["takes"], step1_refs()):
                same[str(take["seed"])] = Image.open(run_dir / take["file"]).convert("RGB").tobytes() == \
                    Image.open(ref).convert("RGB").tobytes()
                print(f"[mounted] app check seed {take['seed']}: start recorded {take['start']}, {take['seconds']} s, "
                      f"same as step 1's noise take: {same[str(take['seed'])]}", flush=True)
            result["app_check"] = {"start_from_styles": start, "recorded": [t["start"] for t in r["takes"]],
                                   "same_as_step1_noise": same}
            out.write_text(json.dumps(result, indent=2))

        n = 0
        for style, key in rows:
            subject = SUBJECTS[key]
            for way in ways:
                v = WAYS[way]
                word = (v or {}).get("word", "")
                emb, pooled = eng._encode(styles.full_prompt(subject + word, style, data), False)
                for seed in SEEDS:
                    n += 1
                    name = file_stem(style, key, way, seed)
                    latents = None
                    if v is not None:
                        latents = (start_noise(seed, 1024).float() + white * mask_of(v) / sigma).to(torch.float16)
                    t = time.time()
                    with torch.no_grad():
                        img = pipe(prompt_embeds=emb, pooled_prompt_embeds=pooled, latents=latents,
                                   num_inference_steps=4, guidance_scale=0.0, width=1024, height=1024,
                                   generator=torch.Generator("cpu").manual_seed(seed)).images[0]
                    secs = round(time.time() - t, 1)
                    img.save(out_dir / f"{name}.png")
                    rgba = remove_background(img)
                    on_magenta(rgba).save(out_dir / f"{name}_cut.png")
                    take = {"style": style, "subject": key, "way": way, "seed": seed, "seconds": secs,
                            "framing": check_framing(rgba), "background": background(img, rgba), "shape": shape(rgba)}
                    result["takes"].append(take)
                    out.write_text(json.dumps(result, indent=2))
                    print(f"[mounted] {n}/{total} {style} {key} {way} seed {seed}: {secs} s, crop "
                          f"{take['framing']['reason']}, near-white {take['background']['near_white']}, "
                          f"solidity {take['shape']['solidity']}, peak {sampler.peak} MiB", flush=True)
                del emb, pooled
        result["ok"] = (not app_check) or (result["app_check"]["start_from_styles"] == "noise"
                                           and all(result["app_check"]["same_as_step1_noise"].values()))
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"
        result["traceback"] = traceback.format_exc()
        print(result["traceback"], flush=True)
    finally:
        result["peak_gpu_used_mib"] = sampler.stop()
        result["peak_commit_gb"] = job_peak_commit(job)
        out.write_text(json.dumps(result, indent=2))

    size = 160
    cols = [(w, x) for w in ways for x in SEEDS]
    for kind, suffix in (("cutouts", "_cut"), ("images", "")):
        sheet = Image.new("RGB", (size * len(cols), size * len(rows) + 16), "white")
        draw = ImageDraw.Draw(sheet)
        for c, (way, seed) in enumerate(cols):
            draw.text((c * size + 3, 2), f"{way} {seed}", fill="black")
        for r, (style, key) in enumerate(rows):
            for c, (way, seed) in enumerate(cols):
                p = out_dir / f"{file_stem(style, key, way, seed)}{suffix}.png"
                if p.exists():
                    sheet.paste(Image.open(p).resize((size, size)), (c * size, 16 + r * size))
            label = key if style == "freeform" else f"{style} {key}"
            draw.rectangle([0, 16 + r * size, 150, 16 + r * size + 14], fill="black")
            draw.text((3, 16 + r * size + 2), label, fill="white")
        sheet.save(out_dir / f"{kind}.png")

    for style, way in [(st, w) for st in STYLES for w in ways]:
        mine = [t for t in result["takes"] if t["way"] == way and t.get("style", "freeform") == style]
        if mine:
            whites = [t["background"]["near_white"] for t in mine if t["background"]["near_white"] is not None]
            print(f"[mounted] {style} {way}: crop {sum(t['framing']['ok'] for t in mine)}/{len(mine)}, mean near-white "
                  f"{sum(whites) / max(len(whites), 1):.3f}", flush=True)
    print(f"[mounted] ok={result['ok']} peak GPU {result['peak_gpu_used_mib']} MiB, peak commit "
          f"{result['peak_commit_gb']} GB (cap {CAP_GB})  results: {out}", flush=True)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
