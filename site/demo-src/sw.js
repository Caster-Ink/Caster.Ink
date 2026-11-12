/* Caster.Ink website demo: the pretend server.

   This Service Worker controls the /demo/ page. The real app UI (copied unchanged from caster/ui) asks for
   /api/... and /files/... as it would from the local Caster.Ink server, and this worker answers from a tape
   recorded with `python -m caster --record` (converted by scripts/build-demo.mjs).

   A tape is split into segments by the visitor's actions (POSTs such as "draw concepts" and "cast this take").
   Within a segment, time runs forward at a compressed speed, so a 4-minute cast plays in seconds. The tape never
   runs past the next action: the app waits at "Pick a concept" until the visitor picks. */

"use strict";

const PASSIVE_POSTS = ["/api/tokens", "/api/settings/choices"];  // answered from the tape, never move it forward
const MATCH_KEYS = [  // which request fields must match the recorded action for it to count
  { test: (p) => p === "/api/runs/prompt", keys: ["prompt", "style"] },
  { test: (p) => p.endsWith("/pick"), keys: ["take"] },
];

let session = null;

/* ---------------- time ---------------- */

/** How far into a segment the tape has played, in tape seconds.
    wallSeconds: real seconds since the visitor's action that started this segment.
    gapSeconds: how long this segment took when it was recorded (for example 240 s for a cast).
    The result is clamped to 0..gapSeconds by the caller, so returning more than gapSeconds just means "finished".
    Recorded gaps (fake engines are much shorter): concepts about 60 s, cast about 240 s, extra views up to 31 min. */
function tapeOffset(wallSeconds, gapSeconds) {
  // 30 times faster than recorded, but every wait lasts 4 to 12 s: a cast (240 s) plays in 8 s,
  // concepts (60 s) in 4 s, extra views (31 min) in 12 s.
  const SPEED = 30, MIN_S = 4, MAX_S = 12;
  const playSeconds = Math.min(MAX_S, Math.max(MIN_S, gapSeconds / SPEED));
  return (wallSeconds / playSeconds) * gapSeconds;
}

function tapeNow(s) {
  const end = s.done < s.actions.length ? s.actions[s.done].t - 0.001 : s.lastT;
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

const tapeUrl = (id, rel) => new URL(`tapes/${encodeURIComponent(id)}/${rel}`, self.registration.scope).href;
const isAction = (e) => e.method !== "GET" && !PASSIVE_POSTS.includes(e.path) && e.status >= 200 && e.status < 300;

async function startSession(id) {
  if (!id) id = (await (await fetch(new URL("tapes/index.json", self.registration.scope))).json())[0].id;
  const tape = await (await fetch(tapeUrl(id, "tape.json"))).json();
  const actions = tape.entries.filter(isAction);
  session = { id, tape, actions, done: 0, actionWall: Date.now(), lastT: tape.entries.at(-1).t };
  return { id, title: tape.title, prompt: tape.prompt, style: tape.style, realTime: tape.realTime };
}

/* ---------------- answers ---------------- */

const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

async function reply(s, e) {
  if (e.blob) {
    const r = await fetch(tapeUrl(s.id, `blobs/${e.blob}`));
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

function mismatch(next, body) {
  if (!next) return "This demo's prepared path is finished. Reload the page to start again.";
  if (next.path === "/api/runs/prompt") {
    return `This demo has prepared results for one prompt: “${next.req.prompt}” (style: ${next.req.style}). ` +
      "Use “Use the prepared prompt” in the bar at the top.";
  }
  if (next.path.endsWith("/pick")) return `In this demo, take ${next.req.take} was cast. Pick take ${next.req.take} to go on.`;
  return "That step isn't part of this demo's prepared path.";
}

function matches(next, method, path, body) {
  if (!next || next.method !== method || next.path !== path) return false;
  const rule = MATCH_KEYS.find((m) => m.test(path));
  if (!rule) return true;
  const norm = (v) => (typeof v === "string" ? v.trim().toLowerCase() : v);
  return rule.keys.every((k) => norm((body || {})[k]) === norm((next.req || {})[k]));
}

async function handle(request) {
  if (!session) await startSession(null);  // the browser stopped this worker and it lost its state
  const s = session;
  const url = new URL(request.url);
  const path = decodeURIComponent(url.pathname);
  const query = url.search.slice(1);

  if (request.method === "GET") {
    const e = findGet(s, path, query);
    return e ? reply(s, e) : json({ detail: "This part of the app isn't in this demo yet." }, 404);
  }

  let body = null;
  if ((request.headers.get("Content-Type") || "").startsWith("application/json")) {
    try { body = await request.json(); } catch { /* empty */ }
  }
  if (PASSIVE_POSTS.includes(path)) {
    // The token counter and remembered switches: the newest recorded answer, whatever was sent.
    const now = tapeNow(s);
    const same = s.tape.entries.filter((x) => x.path === path);
    const e = same.filter((x) => x.t <= now).at(-1) || same[0];
    return e ? json(e.resp, e.status) : json({});
  }
  const next = s.actions[s.done];
  if (!matches(next, request.method, path, body)) return json({ detail: mismatch(next, body) }, 400);
  s.done += 1;
  s.actionWall = Date.now();
  return reply(s, next);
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
  event.respondWith(handle(event.request).catch((err) => json({ detail: `Demo error: ${err}` }, 500)));
});
