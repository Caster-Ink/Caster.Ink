/* Caster.Ink website demo: the pretend server.

   This Service Worker controls the /demo/ page. The real app UI (copied unchanged from caster/ui) asks for
   /api/... and /files/... as it would from the local Caster.Ink server, and this worker answers from a tape
   recorded with `python -m caster --record` (converted by scripts/build-demo.mjs).

   Two kinds of tape:
   - "guided": split into segments by the visitor's actions (POSTs such as "draw concepts" and "cast this take").
     Within a segment, time runs forward at a compressed speed, so a 4-minute cast plays in seconds. The tape
     never runs past the next action: the app waits at "Pick a concept" until the visitor picks.
   - "roam" (free roam): no order and no clock. Every request gets the newest recorded answer that matches it.

   Requests that need what was recorded (the prompt, the take, an uploaded file, an export height...) are compared
   with the recording; anything else gets a short explanation, which the app shows in its own error toast. */

"use strict";

const VERSION = "__DEMO_VERSION__";  // stamped by build-demo.mjs; demo.js checks it so an old worker can't linger
const PASSIVE_POSTS = ["/api/tokens", "/api/tokens/batch", "/api/settings/choices"];  // never move a tape forward
// GETs the app makes that the tapes are older than (2026-12-03: the first-run setup check, caster/setup_page.py).
// A recorded answer wins; these only stop a 404 in the visitor's console.
const FIXED_GETS = { "/api/setup/status": { needed: false } };
const sorted = (v) => (Array.isArray(v) ? [...v].sort() : v);
const MATCH_KEYS = [  // which request fields must match the recording
  { test: (p) => p === "/api/runs/prompt", keys: ["prompt", "style"] },
  { test: (p) => p.endsWith("/pick"), keys: ["take"] },
  { test: (p) => p === "/api/batches", keys: ["prompts", "style", "auto_pick"] },
  { test: (p) => p.endsWith("/shape-export"), keys: ["format"] },
  { test: (p) => p.endsWith("/export"), keys: ["format", "height_mm"] },
  { test: (p) => p.endsWith("/shells"), keys: ["keep"] },
  { test: (p) => p.endsWith("/views/make"), keys: ["views"] },
  { test: (p) => p.endsWith("/move"), keys: ["index"] },
];
// Uploads where the file itself must be the prepared one (compared by SHA-1). The cutout POST isn't here: the app
// makes that file from the visitor's brush strokes, and the recorded result is what follows.
const CHECKED_UPLOADS = (p) => p === "/api/runs/image" || p.endsWith("/shape-import") || /\/views\/(back|left|right)$/.test(p);
const IS_DOWNLOAD = (p) => p.endsWith("/export") || p.endsWith("/shape-export");
const NOT_IN_DEMO = [  // app actions that only make sense on a real computer
  { test: (m, p) => p.endsWith("/open-folder"), text: "In the app, this opens the cast's folder in File Explorer. The demo has no folders." },
  { test: (m, p) => m === "DELETE" && /^\/api\/runs\/[^/]+$/.test(p), text: "In the app, this moves the cast to the Recycle Bin. The demo keeps everything." },
  { test: (m, p) => p.endsWith("/gpu-continue"), text: "In the app, this starts the job even though something else is using the GPU." },
  { test: (m, p) => /\/views\/[^/]+\/light$/.test(p), text: "In the app, this makes the view as bright as the front, with the same overall colour (under a second). It wasn't used in this recording." },
];

let session = null;

/* ---------------- time ---------------- */

/** How far into a segment the tape has played, in tape seconds: 30 times faster than recorded, but every wait
    lasts 4 to 12 s. A cast (240 s) plays in 8 s, concepts (60 s) in 4 s, extra views (31 min) in 12 s.
    The caller clamps the result to the segment. */
function tapeOffset(wallSeconds, gapSeconds) {
  const SPEED = 30, MIN_S = 4, MAX_S = 12;
  const playSeconds = Math.min(MAX_S, Math.max(MIN_S, gapSeconds / SPEED));
  return (wallSeconds / playSeconds) * gapSeconds;
}

/* A segment ends half a second before the next action: the recorder stamps an exchange when its answer is done,
   so a poll that ran while the action was being handled (and already shows its result) can be stamped just
   before it. The app polls about once a second, so this falls back to the poll before the click. */
const ACTION_MARGIN_S = 0.5;

function tapeNow(s) {
  if (s.mode === "roam") return s.lastT;
  const end = s.done < s.actions.length ? s.actions[s.done].t - ACTION_MARGIN_S : s.lastT;
  if (s.done === 0) return end;  // before the first action: the app's starting state
  const start = s.actions[s.done - 1].t;
  const wall = (Date.now() - s.actionWall) / 1000;
  return start + Math.max(0, Math.min(end - start, tapeOffset(wall, end - start)));
}

/* Recorded timestamps ("2026-11-10T22:31:29", local, no zone) are moved so that the app's "elapsed" clock shows
   tape time: a shortened cast still reads "3:40 elapsed" at the end, which is how long it really took. */
const ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$/;
const pad = (n) => String(n).padStart(2, "0");
const localIso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;

function shiftTimes(value, shiftMs) {
  if (typeof value === "string") return ISO.test(value) ? localIso(new Date(new Date(value).getTime() + shiftMs)) : value;
  if (Array.isArray(value)) return value.map((v) => shiftTimes(v, shiftMs));
  if (value && typeof value === "object") {
    const out = {};
    for (const [k, v] of Object.entries(value)) out[k] = shiftTimes(v, shiftMs);
    return out;
  }
  return value;
}

/* ---------------- tapes ---------------- */

const scopeUrl = (rel) => new URL(rel, self.registration.scope).href;
const tapeUrl = (id, rel) => scopeUrl(`tapes/${encodeURIComponent(id)}/${rel}`);
const isAction = (e) => e.method !== "GET" && !PASSIVE_POSTS.includes(e.path) && e.status >= 200 && e.status < 300;

async function startSession(id) {
  const index = await (await fetch(scopeUrl("tapes/index.json"))).json();
  const meta = index.find((t) => t.id === id) || index[0];
  const tape = await (await fetch(tapeUrl(meta.id, "tape.json"))).json();
  session = {
    id: meta.id, tape, mode: tape.mode || "guided", actions: tape.entries.filter(isAction),
    done: 0, actionWall: Date.now(), lastT: tape.entries.at(-1).t,
  };
  // Values the tour's {take} and {run} placeholders stand for in this recording.
  const pick = session.actions.find((e) => e.path.endsWith("/pick"));
  const shapeExport = session.actions.find((e) => e.path.endsWith("/shape-export"));
  return { version: VERSION, id: meta.id, title: tape.title, mode: session.mode, prompt: tape.prompt, style: tape.style, batch: tape.batch,
           realTime: tape.realTime, uploads: tape.uploads || [], tapes: index,
           fill: { take: pick ? pick.req.take : "", run: shapeExport ? shapeExport.path.split("/")[3] : "" } };
}

/* ---------------- answers ---------------- */

const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const refuse = (text) => json({ detail: text }, 400);

async function reply(s, e) {
  if (e.blob) {
    const r = await fetch(tapeUrl(s.id, `blobs/${e.blob}`));
    if (!r.ok) return json({ detail: "This file is missing from the demo." }, 404);
    return new Response(await r.blob(), { status: e.status, headers: { "Content-Type": e.type || "application/octet-stream" } });
  }
  const shift = Date.now() - (new Date(s.tape.started).getTime() + tapeNow(s) * 1000);
  return json(shiftTimes(e.resp, shift), e.status);
}

/** The newest recording of this GET at or before tape time `now`; if it was first asked for later, the earliest one. */
function findGet(s, path, query) {
  const ignoreQuery = path.startsWith("/files/");  // ?v= there only busts the browser cache
  const now = tapeNow(s);
  let best = null, later = null;
  for (const e of s.tape.entries) {
    if (e.method !== "GET" || e.path !== path || (!ignoreQuery && e.query !== query)) continue;
    if (e.t <= now) best = e;
    else if (!later) later = e;
  }
  return best || later;
}

/** Library search (/api/runs?q=...): filter the recorded unfiltered list, since each search wasn't recorded. */
function searchRuns(s, query) {
  const q = (new URLSearchParams(query).get("q") || "").trim().toLowerCase();
  const all = findGet(s, "/api/runs", "");
  if (!all || !Array.isArray(all.resp)) return null;
  const hit = (r) => [r.prompt, r.upload_name, r.style].some((v) => String(v || "").toLowerCase().includes(q));
  return { ...all, resp: all.resp.filter(hit) };
}

function ruleFor(path) { return MATCH_KEYS.find((m) => m.test(path)); }

function sameRequest(e, body) {
  const rule = ruleFor(e.path);
  if (!rule) return true;
  const norm = (v) => JSON.stringify(sorted(typeof v === "string" ? v.trim().toLowerCase() : v));
  return rule.keys.every((k) => norm((body || {})[k]) === norm((e.req || {})[k]));
}

function describe(e) {
  const r = e.req || {};
  if (e.path === "/api/runs/prompt") return `the prompt “${r.prompt}” (style: ${r.style})`;
  if (e.path.endsWith("/pick")) return `take ${r.take}`;
  if (e.path.endsWith("/shape-export")) return `the shape as ${String(r.format).toUpperCase().replace("SHAPE_", "")}`;
  if (e.path.endsWith("/export")) return `${String(r.format).toUpperCase()} at ${r.height_mm} mm`;
  if (e.path.endsWith("/shells")) return `keeping piece${(r.keep || []).length === 1 ? "" : "s"} ${(r.keep || []).join(", ")}`;
  if (e.path === "/api/batches") return `the prepared batch of ${(r.prompts || []).length} prompts`;
  return null;
}

function mismatch(s, next, method, path) {
  const known = NOT_IN_DEMO.find((n) => n.test(method, path));
  if (known) return known.text;
  if (s.mode === "roam") {
    const options = s.tape.entries.filter((e) => e.method === method && e.path === path && isAction(e)).map(describe).filter(Boolean);
    return options.length ? `This demo has results for ${[...new Set(options)].join(" and ")}.` : "That isn't recorded in this demo.";
  }
  if (!next) return "This workflow's prepared path is finished. Pick another workflow in the bar at the top, or reload to start again.";
  if (next.path === "/api/runs/prompt") return `This demo has prepared results for ${describe(next)}. Use “Use the prepared prompt” in the bar at the top.`;
  if (next.path.endsWith("/pick")) return `In this demo, ${describe(next)} was cast. Pick take ${next.req.take} to go on.`;
  if (next.method === method && next.path === path && describe(next)) return `This demo was recorded with ${describe(next)}.`;
  return "That step isn't part of this workflow's prepared path. The hint box shows the next step.";
}

async function readBody(request) {
  const type = request.headers.get("Content-Type") || "";
  if (type.startsWith("application/json")) {
    try { return { json: await request.json() }; } catch { return {}; }
  }
  if (type.startsWith("multipart/form-data")) {
    const form = await request.formData();
    const file = form.get("file");
    if (file instanceof Blob) {
      const digest = await crypto.subtle.digest("SHA-1", await file.arrayBuffer());
      return { fileSha1: [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("") };
    }
  }
  return {};
}

function uploadMatches(e, body) {
  if (!CHECKED_UPLOADS(e.path)) return true;
  return Boolean(e.upload_sha1) && body.fileSha1 === e.upload_sha1;
}

async function tellPage(clientId, message) {
  const client = clientId && (await self.clients.get(clientId));
  if (client) client.postMessage(message);
}

async function handle(request, clientId) {
  if (!session) await startSession(null);  // the browser stopped this worker and it lost its state
  const s = session;
  const url = new URL(request.url);
  const path = decodeURIComponent(url.pathname);
  const query = url.search.slice(1);

  if (request.method === "GET") {
    const e = path === "/api/runs" && query.startsWith("q=") ? searchRuns(s, query) : findGet(s, path, query);
    if (e) return reply(s, e);
    // Calls newer than the recordings, with the answer the real app gives when nothing is missing.
    if (path in FIXED_GETS) return json(FIXED_GETS[path]);
    if (path.endsWith("/printcheck")) {
      const heights = [...new Set(s.tape.entries.filter((x) => x.path === path)
        .map((x) => new URLSearchParams(x.query).get("height_mm")).filter(Boolean))];
      if (heights.length) return refuse(`In this demo, the print check was recorded at ${heights.join(" and ")} mm. Set that height to see it.`);
    }
    return json({ detail: "This part of the app isn't in this demo." }, 404);
  }

  const body = await readBody(request);
  if (PASSIVE_POSTS.includes(path)) {
    // The token counters and remembered switches: the newest recorded answer, whatever was sent.
    const now = tapeNow(s);
    const same = s.tape.entries.filter((x) => x.path === path);
    const e = same.filter((x) => x.t <= now).at(-1) || same[0];
    return e ? json(e.resp, e.status) : json({});
  }

  let e = null;
  if (s.mode === "roam") {
    e = s.tape.entries.filter((x) => isAction(x) && x.method === request.method && x.path === path)
      .reverse().find((x) => sameRequest(x, body.json) && uploadMatches(x, body)) || null;
  } else {
    const next = s.actions[s.done];
    if (next && next.method === request.method && next.path === path && sameRequest(next, body.json)) {
      if (!uploadMatches(next, body)) {
        return refuse("This demo only has results for the prepared file. Use the button for it in the bar at the top.");
      }
      e = next;
      s.done += 1;
      s.actionWall = Date.now();
    }
  }
  if (!e) return refuse(mismatch(s, s.actions[s.done], request.method, path));

  const answer = await reply(s, e);
  if (IS_DOWNLOAD(path) && e.resp && e.resp.name) {
    const runId = path.split("/")[3];
    await tellPage(clientId, { type: "download", url: `/files/${runId}/exports/${e.resp.name}`, name: e.resp.name });
  }
  return answer;
}

/* ---------------- worker wiring ---------------- */

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "start") {
    event.waitUntil(startSession(event.data.tape).then(
      (info) => event.ports[0].postMessage({ ok: true, info }),
      (err) => event.ports[0].postMessage({ ok: false, error: String(err) })));
  }
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;
  if (!url.pathname.startsWith("/api/") && !url.pathname.startsWith("/files/")) return;
  event.respondWith(handle(event.request, event.clientId).catch((err) => json({ detail: `Demo error: ${err}` }, 500)));
});
