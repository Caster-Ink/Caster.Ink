// Builds site/public/demo/ (generated, not edited by hand):
//   ui/          caster/ui copied unchanged from this commit, so the demo always matches the app
//   index.html   caster/ui/index.html with paths moved under /demo/ and app.js swapped for demo.js
//   sw.js, demo.js, demo.css, tours.json   from site/demo-src/
//   meshopt_decoder.js   from the meshoptimizer package, so compressed models load without any outside request
//   tapes/       recordings/<name>/ (made with `python -m caster --record`) converted to tape.json + blobs,
//                with local paths replaced. The build stops if any local path is left.
//                Models shown in the viewer are compressed (meshopt geometry, WebP textures, no simplification);
//                files the visitor downloads (exports) stay exactly as Caster.Ink wrote them.
//                Prepared upload files (the image to drop in, the edited shape) are published with their SHA-1.
import { execFileSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const SITE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const REPO = path.resolve(SITE, "..");
const UI = path.join(REPO, "caster", "ui");
const SRC = path.join(SITE, "demo-src");
const OUT = path.join(SITE, "public", "demo");
const CACHE = path.join(SITE, ".cache", "glb");
const GLTF_CLI = path.join(SITE, "node_modules", "@gltf-transform", "cli", "bin", "cli.js");
const MESHOPT_DECODER = path.join(SITE, "node_modules", "meshoptimizer", "meshopt_decoder.cjs");
const NEUTRAL_LIBRARY = "C:\\Users\\you\\Caster.Ink\\library";
const UPLOAD_LABELS = [
  { test: (p) => p === "/api/runs/image", target: "image", label: "Use the prepared image" },
  { test: (p) => p.endsWith("/shape-import"), target: "shape", label: "Use the edited shape" },
  { test: (p) => /\/views\/(back|left|right)$/.test(p), target: "view", label: "Use the prepared view" },
];

const sha1 = (buf) => crypto.createHash("sha1").update(buf).digest("hex");

function must(text, find, replace, what) {
  if (!text.includes(find)) throw new Error(`build-demo: ${what} not found in caster/ui/index.html. Did the app's page change?`);
  return text.split(find).join(replace);
}

function buildPage() {
  let html = fs.readFileSync(path.join(UI, "index.html"), "utf8");
  html = must(html, `"/ui/`, `"/demo/ui/`, "the /ui/ paths");
  html = must(html, `<script src="/demo/ui/app.js"></script>`, `<script src="/demo/demo.js"></script>`, "the app.js script tag");
  html = must(html, `<link rel="stylesheet" href="/demo/ui/style.css">`,
    `<link rel="stylesheet" href="/demo/ui/style.css">\n  <link rel="stylesheet" href="/demo/demo.css">`, "the style.css link");
  html = must(html, "<title>Caster.Ink</title>", "<title>Caster.Ink demo</title>", "the title");
  fs.writeFileSync(path.join(OUT, "index.html"), html);
}

/* Replace the recording machine's library folder everywhere, then refuse anything that still looks local. */
function scrub(value, libRoot) {
  if (typeof value === "string") return libRoot ? value.split(libRoot).join(NEUTRAL_LIBRARY) : value;
  if (Array.isArray(value)) return value.map((v) => scrub(v, libRoot));
  if (value && typeof value === "object") return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, scrub(v, libRoot)]));
  return value;
}

function checkClean(tape, name) {
  const text = JSON.stringify(tape);
  const user = os.userInfo().username;
  const leftovers = [...text.matchAll(/[A-Za-z]:\\\\(?!Users\\\\you\\\\Caster\.Ink\\\\library)[^"]{0,60}/g)].map((m) => m[0]);
  if (user && text.includes(user)) leftovers.push(`the user name "${user}"`);
  if (leftovers.length) throw new Error(`build-demo: tape "${name}" still contains local details: ${[...new Set(leftovers)].slice(0, 5).join(" | ")}`);
}

/* Compressed copy of a GLB for the viewer, cached by the original's SHA-1 so rebuilds don't redo the work. */
function compressedGlb(source) {
  const key = path.basename(source, ".glb");
  const cached = path.join(CACHE, `${key}.opt.glb`);
  if (!fs.existsSync(cached)) {
    fs.mkdirSync(CACHE, { recursive: true });
    const tmp = `${cached}.tmp.glb`;
    execFileSync(process.execPath, [GLTF_CLI, "optimize", source, tmp,
      "--compress", "meshopt", "--texture-compress", "webp", "--simplify", "false"], { stdio: "pipe" });
    fs.renameSync(tmp, cached);
  }
  return cached;
}

/* The file part of a recorded multipart upload (field "file"): its bytes and file name. */
function uploadedFile(blobPath, contentType) {
  const boundary = /boundary=("?)([^";]+)\1/.exec(contentType || "");
  if (!boundary) return null;
  const body = fs.readFileSync(blobPath);
  const sep = Buffer.from(`--${boundary[2]}`);
  let at = body.indexOf(sep);
  while (at !== -1) {
    const next = body.indexOf(sep, at + sep.length);
    if (next === -1) break;
    const part = body.subarray(at + sep.length + 2, next - 2);  // drop the CRLF after the boundary and before the next
    const split = part.indexOf("\r\n\r\n");
    const head = part.subarray(0, split).toString("latin1");
    if (/name="file"/.test(head)) {
      const name = (/filename="([^"]*)"/.exec(head) || [])[1] || "upload";
      return { bytes: part.subarray(split + 4), name };
    }
    at = next;
  }
  return null;
}

/* Recorded timestamps ("2026-11-15T12:58:12", local, no zone; the format sw.js reads) at or after `fromMs`, moved
   by `ms`. Older ones (other casts' creation dates, say) stay as recorded. */
const ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$/;
const pad2 = (n) => String(n).padStart(2, "0");
function shiftIso(value, ms, fromMs) {
  if (typeof value === "string") {
    if (!ISO.test(value)) return value;
    const t = new Date(value).getTime();
    if (t < fromMs) return value;
    const d = new Date(t + ms);
    return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}T${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
  }
  if (Array.isArray(value)) return value.map((v) => shiftIso(v, ms, fromMs));
  if (value && typeof value === "object") return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, shiftIso(v, ms, fromMs)]));
  return value;
}

/* `error` fields that contain `text`, set to null (the error belonged to the stretch that was cut). */
function clearError(value, text) {
  if (Array.isArray(value)) return value.map((v) => clearError(v, text));
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.entries(value).map(([k, v]) =>
      [k, k === "error" && typeof v === "string" && v.includes(text) ? null : clearError(v, text)]));
  }
  return value;
}

/* tapes.json "cut": [{ "fromT": 437.0 | "fromFirst": "text", "through": "POST /path", "clearError": "text",
                        "fillDetail": "<run id>", "why": "..." }]
   Drops every exchange from tape time `fromT` (or from the first answer that contains `fromFirst`) up to and
   including the first `through` request, then moves everything later back by the gap (tape time and recorded
   timestamps), so playback runs on without a hole. For a recorded failure that was retried: the visitor sees the
   attempt that worked. `fillDetail`: see fillRunDetail. */
function applyCuts(raw, cuts, name, started) {
  let entries = raw;
  for (const cut of cuts || []) {
    const a = cut.fromT !== undefined ? entries.findIndex((e) => e.t >= cut.fromT)
      : entries.findIndex((e) => e.resp !== undefined && JSON.stringify(e.resp).includes(cut.fromFirst));
    const b = entries.findIndex((e) => `${e.method} ${e.path}` === cut.through);
    if (a < 1 || b < 0 || b < a) throw new Error(`build-demo: tape "${name}": cut from "${cut.fromFirst}" through ${cut.through} not found in order`);
    const gap = entries[b].t - entries[a - 1].t;
    const fromMs = new Date(started).getTime() + entries[a - 1].t * 1000;
    const later = entries.slice(b + 1).map((e) => {
      let resp = shiftIso(e.resp, -gap * 1000, fromMs);
      if (cut.clearError) resp = clearError(resp, cut.clearError);
      return { ...e, t: e.t - gap, resp };
    });
    console.log(`build-demo: tape ${name}: cut ${b - a + 1} exchanges (${gap.toFixed(0)} s of tape) through ${cut.through}`);
    entries = [...entries.slice(0, a), ...later];
    if (cut.fillDetail) entries = fillRunDetail(entries, cut.fillDetail, entries[a - 1].t, name);
  }
  return entries;
}

/* After a cut, the cast's own page (/api/runs/<id>) may have no recorded answer until much later (the page wasn't
   open then), so it would keep showing the state from before the cut. Its state is in the Library list (/api/runs)
   and its running job (stage, start time) in /api/status, both polled throughout. So after the cut this adds page
   answers built from those:
   - at each status poll while the cast's job runs: the latest page answer, with the list's state and that job;
   - when the list's state changes to one a recorded page answer has (the final "done" one, say): that answer. */
function fillRunDetail(entries, runId, fromT, name) {
  const detailPath = `/api/runs/${runId}`;
  const details = entries.filter((e) => e.method === "GET" && e.path === detailPath && e.status === 200 && e.resp);
  const out = [];
  let listState = null, base = null, added = 0;
  const add = (t, resp) => {
    out.push({ t: t + 0.0005, method: "GET", path: detailPath, query: "", status: 200, type: "application/json", resp });
    added += 1;
  };
  for (const e of entries) {
    out.push(e);
    if (e.t <= fromT || e.method !== "GET") continue;
    if (e.path === detailPath && e.resp) { base = e.resp; continue; }  // a recorded page answer: build on it
    if (!base) base = [...details].reverse().find((d) => d.t <= e.t)?.resp || details[0]?.resp;
    if (e.path === "/api/runs" && Array.isArray(e.resp)) {
      const row = e.resp.find((r) => r.id === runId);
      if (!row || row.state === listState) continue;
      listState = row.state;
      const same = details.find((d) => d.t > fromT && d.resp.state === row.state) || details.find((d) => d.resp.state === row.state);
      if (same && !["casting", "queued"].includes(row.state)) { base = same.resp; add(e.t, base); }
    } else if (e.path === "/api/status" && e.resp && e.resp.current && e.resp.current.run_id === runId && base) {
      const job = e.resp.current;
      const jobs = [...(base.jobs || []).filter((j) => j.id !== job.id), job];
      add(e.t, { ...base, state: listState || base.state, jobs });
    }
  }
  console.log(`build-demo: tape ${name}: added ${added} page answer(s) for ${runId} after the cut`);
  return out;
}

/* tapes.json "hideRuns": ["<run id or id prefix>", ...]: casts left out of the Library list (/api/runs) in this
   tape, for casts that existed when it was recorded but aren't part of the site any more. Their queue history goes
   too (see dropForeignJobs). */
function hideRuns(entries, prefixes, name) {
  if (!prefixes || !prefixes.length) return entries;
  const hidden = (id) => prefixes.some((p) => String(id).startsWith(p));
  const gone = new Set();
  const out = entries.map((e) => {
    if (e.method !== "GET" || e.path !== "/api/runs" || !Array.isArray(e.resp)) return e;
    return { ...e, resp: e.resp.filter((r) => (hidden(r.id) ? (gone.add(r.id), false) : true)) };
  });
  console.log(`build-demo: tape ${name}: ${gone.size} cast(s) hidden from the Library list`);
  return out;
}

/* The queue file keeps the history of casts that were deleted before (or during) the recording. In the demo they
   would be rows whose "Open" leads nowhere, so /api/queue answers keep only jobs of casts that this tape's Library
   list (/api/runs) shows at some point. */
function dropForeignJobs(entries, name) {
  const known = new Set();
  for (const e of entries) {
    if (e.method === "GET" && e.path === "/api/runs" && Array.isArray(e.resp)) for (const r of e.resp) known.add(r.id);
  }
  const dropped = new Set();
  const out = entries.map((e) => {
    if (e.path !== "/api/queue" || !e.resp || !Array.isArray(e.resp.jobs)) return e;
    const jobs = e.resp.jobs.filter((j) => {
      const keep = !j.run_id || known.has(j.run_id);
      if (!keep) dropped.add(j.run_id);
      return keep;
    });
    return { ...e, resp: { ...e.resp, jobs } };
  });
  if (dropped.size) console.log(`build-demo: tape ${name}: queue history of ${dropped.size} deleted cast(s) left out`);
  return out;
}

/* tape.jsonl lines. Skipped: lines that are only NUL bytes (left by a crash while recording) and 304 answers
   (a browser re-check of a file it already had: no content, and the demo always serves the whole file). */
function readTapeLines(file, name) {
  const lines = fs.readFileSync(file, "utf8").split("\n");
  const out = [];
  let nul = 0, notModified = 0;
  for (const line of lines) {
    if (!line.trim()) continue;
    if (/^\0+$/.test(line.replace(/\r$/, ""))) { nul += 1; continue; }
    const e = JSON.parse(line);
    if (e.status === 304) { notModified += 1; continue; }
    out.push(e);
  }
  if (nul) console.log(`build-demo: tape ${name}: skipped ${nul} line(s) of NUL bytes (left by a crash during recording)`);
  if (notModified) console.log(`build-demo: tape ${name}: left out ${notModified} "304 Not Modified" answer(s)`);
  return out;
}

function buildTape(cfg) {
  const rec = path.join(REPO, "recordings", cfg.recording);
  const meta = JSON.parse(fs.readFileSync(path.join(rec, "meta.json"), "utf8"));
  const raw = dropForeignJobs(hideRuns(applyCuts(readTapeLines(path.join(rec, "tape.jsonl"), cfg.id), cfg.cut, cfg.id, meta.started),
    cfg.hideRuns, cfg.id), cfg.id);
  const info = raw.find((e) => e.path === "/api/info" && e.resp);
  const libRoot = info && info.resp.library;
  const draw = raw.find((e) => e.method === "POST" && e.path === "/api/runs/prompt" && e.status === 200);
  const batch = raw.find((e) => e.method === "POST" && e.path === "/api/batches" && e.status === 200);
  const dir = path.join(OUT, "tapes", cfg.id);
  fs.mkdirSync(path.join(dir, "blobs"), { recursive: true });

  // Prepared uploads: publish the file itself (not the whole multipart body) and remember its SHA-1.
  const uploads = [];
  const entries = raw.map((e) => {
    const out = scrub({ t: e.t, method: e.method, path: e.path, query: e.query, status: e.status, type: e.type,
                        req: e.req, resp: e.resp, blob: e.blob }, libRoot);
    const kind = UPLOAD_LABELS.find((u) => u.test(e.path));
    if (kind && e.req_blob && e.status >= 200 && e.status < 300) {
      const file = uploadedFile(path.join(rec, "blobs", e.req_blob), e.req_type);
      if (file) {
        out.upload_sha1 = sha1(file.bytes);
        const rel = `uploads/${out.upload_sha1}${path.extname(file.name).toLowerCase()}`;
        fs.mkdirSync(path.join(dir, "uploads"), { recursive: true });
        fs.writeFileSync(path.join(dir, rel), file.bytes);
        if (!uploads.some((u) => u.sha1 === out.upload_sha1)) {
          uploads.push({ target: kind.target, label: kind.label, file: rel, name: file.name, sha1: out.upload_sha1, path: e.path });
        }
      }
    }
    return out;
  });

  // Files: viewer models compressed, everything else (images, exports) copied as recorded.
  let bytes = 0, before = 0;
  const written = new Set();
  for (const e of entries) {
    if (!e.blob) continue;
    const source = path.join(rec, "blobs", e.blob);
    const forViewer = e.blob.endsWith(".glb") && e.path.startsWith("/files/") && !e.path.includes("/exports/");
    const name = forViewer ? e.blob.replace(/\.glb$/, ".opt.glb") : e.blob;
    if (!written.has(name)) {
      fs.copyFileSync(forViewer ? compressedGlb(source) : source, path.join(dir, "blobs", name));
      written.add(name);
      bytes += fs.statSync(path.join(dir, "blobs", name)).size;
      before += fs.statSync(source).size;
    }
    e.blob = name;
  }

  const lastModel = [...entries].reverse().find((e) => e.blob && /\/model\.glb$/.test(e.path));
  const tape = {
    id: cfg.id, title: cfg.title, mode: cfg.mode || "guided", realTime: cfg.realTime, started: meta.started,
    prompt: draw ? draw.req.prompt : null, style: draw ? draw.req.style || "freeform" : null,
    batch: batch ? { prompts: batch.req.prompts, style: batch.req.style, auto_pick: batch.req.auto_pick } : null,
    uploads, entries,
  };
  checkClean(tape, cfg.id);
  fs.writeFileSync(path.join(dir, "tape.json"), JSON.stringify(tape));
  console.log(`build-demo: tape ${cfg.id}: ${entries.length} exchanges, ${written.size} files, ` +
    `${(before / 1e6).toFixed(1)} MB recorded -> ${(bytes / 1e6).toFixed(1)} MB published, ${uploads.length} prepared upload(s)`);
  return {
    id: cfg.id, title: cfg.title, mode: tape.mode, realTime: cfg.realTime, blurb: cfg.blurb || "",
    model: lastModel ? `tapes/${cfg.id}/blobs/${lastModel.blob}` : null, modelTitle: cfg.modelTitle || cfg.title,
  };
}

fs.rmSync(OUT, { recursive: true, force: true });
fs.mkdirSync(OUT, { recursive: true });
fs.cpSync(UI, path.join(OUT, "ui"), { recursive: true });
buildPage();
// One version per build, in sw.js and demo.js, so a visitor never runs an old pretend server with a new page.
const VERSION = new Date().toISOString().replace(/\D/g, "").slice(0, 14);
// Where the demo's models are hidden (Hunyuan3D licence territory): the same file the site pages use.
const REGION = JSON.parse(fs.readFileSync(path.join(SITE, "src", "data", "region.json"), "utf8"));
const regionStamp = JSON.stringify({ geoUrl: REGION.geoUrl, restricted: REGION.restricted, note: REGION.note });
for (const f of ["sw.js", "demo.js", "demo.css", "tours.json"]) {
  if (!fs.existsSync(path.join(SRC, f))) continue;
  const text = fs.readFileSync(path.join(SRC, f), "utf8");
  fs.writeFileSync(path.join(OUT, f), f.endsWith(".js")
    ? text.replaceAll("__DEMO_VERSION__", VERSION).replaceAll("__DEMO_REGION__", regionStamp) : text);
}
fs.copyFileSync(MESHOPT_DECODER, path.join(OUT, "meshopt_decoder.js"));
// `--tapes tapes-fake.json` builds from the fake-engine test tapes instead of the real list in tapes.json.
const tapesArg = process.argv.indexOf("--tapes");
const tapesFile = tapesArg > -1 ? process.argv[tapesArg + 1] : "tapes.json";
const configs = JSON.parse(fs.readFileSync(path.join(SRC, tapesFile), "utf8"));
console.log(`build-demo: tapes from demo-src/${tapesFile}`);
const index = configs.map(buildTape);
fs.writeFileSync(path.join(OUT, "tapes", "index.json"), JSON.stringify(index, null, 2));
console.log(`build-demo: wrote ${path.relative(SITE, OUT)} (${index.length} tape${index.length === 1 ? "" : "s"})`);
