// Builds site/public/demo/ (generated, not edited by hand):
//   ui/          caster/ui copied unchanged from this commit, so the demo always matches the app
//   index.html   caster/ui/index.html with paths moved under /demo/ and app.js swapped for demo.js
//   sw.js, demo.js, demo.css   from site/demo-src/
//   tapes/       recordings/<name>/ (made with `python -m caster --record`) converted to tape.json + blobs,
//                with local paths replaced. The build stops if any local path is left.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const SITE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const REPO = path.resolve(SITE, "..");
const UI = path.join(REPO, "caster", "ui");
const SRC = path.join(SITE, "demo-src");
const OUT = path.join(SITE, "public", "demo");
const NEUTRAL_LIBRARY = "C:\\Users\\you\\Caster.Ink\\library";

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

function buildTape(cfg) {
  const rec = path.join(REPO, "recordings", cfg.recording);
  const meta = JSON.parse(fs.readFileSync(path.join(rec, "meta.json"), "utf8"));
  const raw = fs.readFileSync(path.join(rec, "tape.jsonl"), "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l));
  const info = raw.find((e) => e.path === "/api/info" && e.resp);
  const libRoot = info && info.resp.library;
  const draw = raw.find((e) => e.method === "POST" && e.path === "/api/runs/prompt" && e.status === 200);

  // Uploaded files (req_blob) are not needed for playback, so they are not published.
  const entries = raw.map(({ t, method, path: p, query, status, type, req, resp, blob }) =>
    scrub({ t, method, path: p, query, status, type, req, resp, blob }, libRoot));
  const tape = {
    id: cfg.id, title: cfg.title, realTime: cfg.realTime, started: meta.started,
    prompt: draw ? draw.req.prompt : null, style: draw ? draw.req.style || "freeform" : null, entries,
  };
  checkClean(tape, cfg.id);

  const dir = path.join(OUT, "tapes", cfg.id);
  fs.mkdirSync(path.join(dir, "blobs"), { recursive: true });
  fs.writeFileSync(path.join(dir, "tape.json"), JSON.stringify(tape));
  const blobs = new Set(entries.map((e) => e.blob).filter(Boolean));
  for (const b of blobs) fs.copyFileSync(path.join(rec, "blobs", b), path.join(dir, "blobs", b));
  const bytes = [...blobs].reduce((n, b) => n + fs.statSync(path.join(dir, "blobs", b)).size, 0);
  console.log(`build-demo: tape ${cfg.id}: ${entries.length} exchanges, ${blobs.size} files, ${(bytes / 1e6).toFixed(1)} MB`);
  return { id: cfg.id, title: cfg.title, realTime: cfg.realTime };
}

fs.rmSync(OUT, { recursive: true, force: true });
fs.mkdirSync(OUT, { recursive: true });
fs.cpSync(UI, path.join(OUT, "ui"), { recursive: true });
buildPage();
for (const f of ["sw.js", "demo.js", "demo.css"]) fs.copyFileSync(path.join(SRC, f), path.join(OUT, f));
const configs = JSON.parse(fs.readFileSync(path.join(SRC, "tapes.json"), "utf8"));
const index = configs.map(buildTape);
fs.writeFileSync(path.join(OUT, "tapes", "index.json"), JSON.stringify(index, null, 2));
console.log(`build-demo: wrote ${path.relative(SITE, OUT)} (${index.length} tape${index.length === 1 ? "" : "s"})`);
