// Takes the screenshots for the docs (site/public/docs-img/*.png; their own folder, so the server can refuse it in the
// regions where the Hunyuan3D licence doesn't apply). Run from site/:  npm run shots
// (which rebuilds the demo first), or  node scripts/shoot-docs.mjs [name ...]  to remake only some.
//
// - Demo screens: the site's dev server plays the recorded tapes; each shot walks that tape's tour (tours.json) to a
//   step and takes the picture with the demo bar and the hint box hidden.
// - Screens the demo doesn't have (the setup screen, Settings): the app itself with fake engines, started here with a
//   throwaway settings folder (CASTER_SETTINGS_DIR) and data folder (CASTER_HOME), so the real settings, library and
//   models are never read or written.
// - Privacy: every folder path in the app's answers is rewritten to a neutral example under Users\you, and a shot is
//   refused (the script stops) when the page still shows this computer's user name, the project folder or the
//   throwaway folder.
// This script starts its own servers on ports 4331-4333 and stops exactly those at the end.
import { execFileSync, spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { homedir, tmpdir, userInfo } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const SITE_DIR = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const REPO = resolve(SITE_DIR, "..");
const OUT = join(SITE_DIR, "public", "docs-img");
const WIN = process.platform === "win32";
const PYTHON = process.env.CASTER_PYTHON || join(REPO, ".venv", WIN ? "Scripts\\python.exe" : "bin/python");
const ASTRO = join(SITE_DIR, "node_modules", "astro", "bin", "astro.mjs");
const PORT = { site: 4331, setup: 4332, app: 4333 };
const VIEWPORT = { width: 1400, height: 880 };
const TOURS = JSON.parse(readFileSync(join(SITE_DIR, "demo-src", "tours.json"), "utf8"));

// name: the file (<name>.png). tape + step: the demo tape and the tour step (0-based) to stop at, before acting on it.
// app: "setup" (--fake --fake-setup) or "app" (--fake). model: wait for this model-viewer to load. clip: only this
// element. wait: extra milliseconds before the shot. viewport: another window size. before: run on the page first.
const SHOTS = [
  { name: "setup", app: "setup", prep: async (p) => { await p.waitForSelector("#setup:not(.hidden) .setup-licence"); } },
  { name: "settings", app: "app", prep: async (p) => { await p.click("#settings-btn"); await p.waitForSelector("#set-comfy-status div"); } },
  { name: "concepts", tape: "prompt-to-model", step: 4 },
  { name: "cast-progress", tape: "prompt-to-model", step: 5, wait: 2500 },
  { name: "cast-result", tape: "prompt-to-model", step: 6, model: "#viewer" },
  { name: "review-cutout", tape: "image-to-model", step: 4 },
  { name: "review-pieces", tape: "image-to-model", step: 6, model: "#shell-viewer" },
  { name: "extra-views", tape: "extra-views", step: 10 },
  { name: "queue", tape: "batch", step: 3 },
  { name: "library", tape: "free-roam", step: 1 },
  { name: "library-detail", tape: "free-roam", step: 2, model: "#detail-visual model-viewer", clip: "#detail .sheet",
    viewport: { width: 1400, height: 1250 }, before: (p) => p.evaluate(() => { document.querySelector("#detail .sheet").scrollTop = 0; }) },
  { name: "print-check", tape: "free-roam", step: 3, clip: "#x-panel", viewport: { width: 1400, height: 1250 } },
];

/* ---------------- servers ---------------- */

const children = [];
function start(name, cmd, args, env = {}) {
  const child = spawn(cmd, args, { cwd: REPO, env: { ...process.env, ...env }, stdio: ["ignore", "pipe", "pipe"], windowsHide: true });
  const log = [];
  for (const s of [child.stdout, child.stderr]) s.on("data", (d) => log.push(String(d)));
  child.on("exit", (code) => { child.exited = true; if (code) log.push(`[exited ${code}]`); });
  children.push({ name, child, log });
  return child;
}
async function waitFor(url, name, ms = 120000) {
  const until = Date.now() + ms;
  while (Date.now() < until) {
    try { if ((await fetch(url)).ok) return; } catch { /* not up yet */ }
    const c = children.find((x) => x.name === name);
    if (c && c.child.exited) throw new Error(`${name} stopped while starting:\n${c.log.join("").slice(-2000)}`);
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error(`${name} didn't answer at ${url} within ${ms / 1000} s`);
}
async function stopAll() {
  for (const { name, child } of children) {
    if (child.exited) continue;
    if (name !== "site") {  // the app stops its own GPU worker on a clean shutdown
      try { await fetch(`http://127.0.0.1:${PORT[name]}/api/shutdown`, { method: "POST" }); } catch { /* already gone */ }
      await new Promise((r) => setTimeout(r, 1500));
    }
    if (!child.exited) child.kill();
  }
}

/** The site's dev server: its own on PORT.site, or, since Astro allows one dev server per folder, the one already
 * running for this folder (which it then leaves running). Returns its address. */
async function ensureSite() {
  start("site", process.execPath, [ASTRO, "dev", "--root", SITE_DIR, "--port", String(PORT.site)]);
  try {
    await waitFor(`http://localhost:${PORT.site}/demo/`, "site");
    return `http://localhost:${PORT.site}`;
  } catch (e) {
    const m = e.message.match(/already running[\s\S]*?URL:\s*(http:\/\/\S+)/);
    if (!m) throw e;
    const base = m[1].replace(/\/$/, "");
    await waitFor(`${base}/demo/`, "existing site");
    console.log(`  using the dev server already running at ${base}`);
    return base;
  }
}

/* ---------------- privacy ---------------- */

const tmp = mkdtempSync(join(tmpdir(), "caster-docs-shots-"));
// Built from pieces, so this file itself has no drive path in it (tests/test_no_local_paths.py scans it).
const NEUTRAL_HOME = WIN ? ["C:", "Users", "you"].join("\\") : "/home/you";
// Longest first, so a folder inside another is replaced by its own example.
// Each app gets its own folders under tmp (two apps writing one settings file at once collide).
const appDirs = (which) => ({ home: join(tmp, which, "home"), settings: join(tmp, which, "settings") });
const REPLACE = [
  ...["setup", "app"].flatMap((which) => [
    [appDirs(which).settings, WIN ? `${NEUTRAL_HOME}\\AppData\\Roaming\\Caster.Ink` : `${NEUTRAL_HOME}/.config/Caster.Ink`],
    [appDirs(which).home, WIN ? `${NEUTRAL_HOME}\\AppData\\Local\\Programs\\Caster.Ink` : `${NEUTRAL_HOME}/Caster.Ink`],
  ]),
  [tmp, WIN ? `${NEUTRAL_HOME}\\AppData\\Local\\Temp` : "/tmp"],
  [REPO, WIN ? `${NEUTRAL_HOME}\\Caster.Ink` : `${NEUTRAL_HOME}/Caster.Ink`],
  ...comfyInstalls().map((dir) => [dir, join(dirname(dir), "my-comfyui").replace(homedir(), NEUTRAL_HOME)]),
  [homedir(), NEUTRAL_HOME],
].sort((a, b) => b[0].length - a[0].length);

// Names that would identify this computer's owner: the login name, the git user name, and Comfy Desktop's install
// folder names (Settings shows ComfyUI's path, and Comfy Desktop names that folder after its user).
function comfyInstalls() {
  const root = join(process.env.LOCALAPPDATA || join(homedir(), "AppData", "Local"), "Comfy-Desktop", "ComfyUI-Installs");
  try { return readdirSync(root, { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => join(root, d.name)); } catch { return []; }
}
function gitUser() {
  try { return execFileSync("git", ["config", "user.name"], { cwd: REPO, encoding: "utf8" }).trim(); } catch { return ""; }
}
const escapeRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const NAMES = [userInfo().username, gitUser(), ...comfyInstalls().map((d) => d.split(/[\\/]/).pop())]
  .filter((n) => n && n.length >= 3);
const FORBIDDEN = [...NAMES.map((n) => new RegExp(`(^|[^A-Za-z0-9])${escapeRe(n)}([^A-Za-z0-9]|$)`, "i")),
  ...[REPO, tmp, homedir()].map((p) => new RegExp(escapeRe(p), "i"))];

function neutral(value) {
  if (typeof value === "string") {
    let s = value;
    for (const [from, to] of REPLACE) s = s.split(from).join(to).split(from.replace(/\\/g, "/")).join(to.replace(/\\/g, "/"));
    return s;
  }
  if (Array.isArray(value)) return value.map(neutral);
  if (value && typeof value === "object") return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, neutral(v)]));
  return value;
}
/** Rewrites every path in the app's JSON answers before the page sees them. */
async function neutralAnswers(page) {
  await page.route(/\/api\//, async (route) => {
    try {
      const res = await route.fetch();
      const type = res.headers()["content-type"] || "";
      if (!type.includes("json")) return await route.fulfill({ response: res });
      await route.fulfill({ response: res, json: neutral(await res.json()) });
    } catch { /* the page closed while this request was on its way: nothing to answer */ }
  });
}
async function checkPage(page, name) {
  const text = await page.evaluate(() => [document.body.innerText,
    ...[...document.querySelectorAll("input, textarea")].map((e) => e.value),
    ...[...document.querySelectorAll("[title]")].map((e) => e.title)].join("\n"));
  const hit = FORBIDDEN.find((re) => re.test(text));
  if (hit) throw new Error(`${name}: refused to save, the page still shows something local (${hit}).`);
}

/* ---------------- shots ---------------- */

async function shoot(page, shot) {
  if (shot.model) {
    await page.waitForFunction((sel) => { const m = document.querySelector(sel); return m && m.loaded; }, shot.model, { timeout: 60000 });
    await page.evaluate((sel) => { const m = document.querySelector(sel); m.autoRotate = false; m.cameraOrbit = "35deg 72deg auto"; m.jumpCameraToGoal(); }, shot.model);
  }
  if (shot.before) await shot.before(page);
  const hide = await page.addStyleTag({ content: ".demo-bar, .demo-tip { display: none !important; } .demo-target { outline: none !important; } .toast { display: none !important; }" });
  await page.waitForTimeout(600 + (shot.wait || 0));
  await checkPage(page, shot.name);
  const file = join(OUT, `${shot.name}.png`);
  if (shot.clip) await page.locator(shot.clip).screenshot({ path: file });
  else await page.screenshot({ path: file });
  await checkPage(page, shot.name);  // again: the app redraws every second
  await hide.evaluate((el) => el.remove());
  console.log(`  ${shot.name}.png`);
}

const stepNow = (page) => page.evaluate(() => {
  const m = (document.querySelector(".demo-tip-head span") || {}).textContent?.match(/Step (\d+) of/);
  return m ? Number(m[1]) - 1 : -1;
});

/** Walks the tape's tour up to step `to`, doing what each step asks. */
async function walk(page, tour, to) {
  for (;;) {
    const i = await stepNow(page);
    if (i >= to) return;
    if (i < 0) { await page.waitForSelector(".demo-tip-head", { timeout: 60000 }); continue; }
    const step = tour[i];
    const waitOnly = step.next && step.next.exists && /^#(progress|q-now)/.test(step.target || "");
    if (step.next === "button") await page.click(".demo-tip-next");
    else if (!waitOnly) await page.click(".demo-target", { timeout: 60000 });
    await page.waitForFunction(([i]) => {
      const m = (document.querySelector(".demo-tip-head span") || {}).textContent?.match(/Step (\d+) of/);
      return m && Number(m[1]) - 1 > i;
    }, [i], { timeout: 240000, polling: 300 });
  }
}

/** --tours: walks every tape's tour to its last step, without screenshots, to check the demo still works. */
async function checkTours() {
  const site = await ensureSite();
  const browser = await chromium.launch();
  let failed = 0;
  try {
    for (const [tape, tour] of Object.entries(TOURS)) {
      const context = await browser.newContext({ viewport: VIEWPORT });
      const page = await context.newPage();
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      const t0 = Date.now();
      try {
        await page.goto(`${site}/demo/?tape=${encodeURIComponent(tape)}`);
        await walk(page, tour, tour.length - 1);
        console.log(`  ${tape}: all ${tour.length} steps in ${Math.round((Date.now() - t0) / 1000)} s${errors.length ? `, page errors: ${errors.join(" | ")}` : ""}`);
        if (errors.length) failed++;
      } catch (e) {
        failed++;
        console.log(`  ${tape}: stuck at step ${(await stepNow(page)) + 1} of ${tour.length}: ${e.message.split("\n")[0]}`);
      }
      await context.close();
    }
  } finally {
    await browser.close();
  }
  if (failed) throw new Error(`${failed} tour(s) didn't finish cleanly`);
}

async function main() {
  if (process.argv.includes("--tours")) return checkTours();
  const only = new Set(process.argv.slice(2));
  const shots = SHOTS.filter((s) => !only.size || only.has(s.name));
  if (!shots.length) throw new Error(`no shot called ${[...only].join(", ")}; known: ${SHOTS.map((s) => s.name).join(", ")}`);
  mkdirSync(OUT, { recursive: true });

  const needApp = new Set(shots.map((s) => s.app).filter(Boolean));
  const needSite = shots.some((s) => s.tape);
  for (const which of needApp) {
    const { home, settings } = appDirs(which);
    const args = ["-m", "caster", "--headless", "--fake", "--port", String(PORT[which]), "--library", join(home, "library")];
    if (which === "setup") args.push("--fake-setup");
    start(which, PYTHON, args, { CASTER_HOME: home, CASTER_SETTINGS_DIR: settings, PYTHONUNBUFFERED: "1" });
  }
  for (const which of needApp) await waitFor(`http://127.0.0.1:${PORT[which]}/api/status`, which);
  const site = needSite ? await ensureSite() : null;

  const browser = await chromium.launch();
  try {
    for (const shot of shots) {
      const context = await browser.newContext({ viewport: shot.viewport || VIEWPORT, colorScheme: "dark", reducedMotion: "reduce" });
      const page = await context.newPage();
      if (shot.app) {
        await neutralAnswers(page);
        await page.goto(`http://127.0.0.1:${PORT[shot.app]}/`);
        await page.waitForSelector("#status-pill .pill-text");
        await shot.prep(page);
      } else {
        await page.goto(`${site}/demo/?tape=${encodeURIComponent(shot.tape)}`);
        await walk(page, TOURS[shot.tape], shot.step);
      }
      await shoot(page, shot);
      await page.unrouteAll({ behavior: "ignoreErrors" });
      await context.close();
    }
  } finally {
    await browser.close();
  }
}

main()
  .then(() => console.log(process.argv.includes("--tours") ? "All tours finished." : `Saved in ${OUT}`))
  .catch((e) => { console.error(e.message || e); process.exitCode = 1; })
  .finally(async () => { await stopAll(); try { rmSync(tmp, { recursive: true, force: true }); } catch { /* a file still open */ } });
