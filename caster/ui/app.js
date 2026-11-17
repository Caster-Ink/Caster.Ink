"use strict";
/* Caster UI: plain JavaScript, no build step. Talks to the local API (caster/api.py), polling once per second. */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const state = {
  tab: "create", info: null, styles: [], style: "freeform", status: null,
  current: null, run: null, selectedTake: null, view: "model",
  stageSeen: {}, renderKeys: {}, lib: [], libLoadedAt: 0, detailId: null, confirmFn: null,
  openGroups: new Set(),  // finished runs whose earlier queue rows are shown (until the app is closed)
};

const STAGES = {
  concepts: ["loading concept model", "drawing", "checking framing"],
  cast: ["loading 3D models", "removing background", "shape", "cleaning shells", "reducing faces", "texture", "saving"],
  cast_mv: ["loading 3D models", "shape", "cleaning shells", "reducing faces", "texture", "saving"],
  views: ["starting ComfyUI", "relighting", "making views", "making windows solid"],
};
const VIEW_LABEL = { back: "Back", left: "Left side", right: "Right side" };
const STAGE_LABEL = {
  "loading concept model": "Loading the concept model", drawing: "Drawing concepts", "checking framing": "Checking framing",
  "loading 3D models": "Loading the 3D models", "removing background": "Removing the background", shape: "Building the shape",
  "cleaning shells": "Removing loose pieces", "reducing faces": "Reducing faces", texture: "Painting textures", saving: "Saving",
  "starting ComfyUI": "Starting ComfyUI", relighting: "Evening out the lighting", "making views": "Making views", "making windows solid": "Making windows solid",
};
const RUN_STATE = {
  new: ["New", ""], queued: ["Queued", "tag-busy"], drawing: ["Drawing concepts", "tag-busy"],
  waiting_pick: ["Pick a concept", "tag-warn"], casting: ["Casting", "tag-busy"], waiting_gpu: ["Waiting for GPU", "tag-warn"],
  done: ["Done", "tag-ok"], failed: ["Failed", "tag-bad"], cancelled: ["Cancelled", ""],
  preparing: ["Making the cutout", "tag-busy"], waiting_cutout: ["Review the cutout", "tag-warn"], waiting_shells: ["Review the pieces", "tag-warn"],
  waiting_views: ["Review the views", "tag-warn"],
};
const WAITING_FOR_YOU = { waiting_pick: ["Concepts", "Pick"], waiting_cutout: ["Cutout", "Review"], waiting_shells: ["Pieces", "Review"], waiting_views: ["Views", "Review"] };
const ACTIVE = ["queued", "running", "gpu_busy"];

/* ---------------- helpers ---------------- */
async function api(method, path, body) {
  const opts = { method, headers: {} };
  if (body instanceof FormData) opts.body = body;
  else if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  const r = await fetch(path, opts);
  let data = null;
  try { data = await r.json(); } catch { /* empty body */ }
  if (!r.ok) {
    const d = data && data.detail;
    throw new Error(typeof d === "string" ? d : Array.isArray(d) ? d.map((x) => x.msg).join("; ") : `${r.status} ${r.statusText}`);
  }
  return data;
}
const get = (p) => api("GET", p);
const post = (p, b = {}) => api("POST", p, b);

let toastTimer = null;
function toast(msg, bad = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.toggle("bad", bad);
  t.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add("hidden"), bad ? 6000 : 3000);
}
/* Copy buttons: any element with data-copy (the text) and data-what (e.g. "Seed") copies on click. */
function copyBtn(value, what) {
  return `<button type="button" class="copy-btn" data-copy="${esc(value)}" data-what="${esc(what)}" ` +
    `title="Copy ${esc(what.toLowerCase())}" aria-label="Copy ${esc(what.toLowerCase())}">⧉</button>`;
}
function setCopy(sel, value, what) {  // for copy buttons written in index.html
  const b = $(sel);
  if (!b) return;  // an index.html from before this button existed (seen with a cached page): just no button
  b.dataset.copy = value || "";
  b.dataset.what = what;
  b.classList.toggle("hidden", !value);
}
async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch (e) { /* fall back below */ }
  const ta = document.createElement("textarea");
  ta.value = text; ta.setAttribute("readonly", ""); ta.style.position = "fixed"; ta.style.opacity = "0";
  document.body.appendChild(ta); ta.select();
  let ok = false;
  try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
  ta.remove();
  return ok;
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-copy]");
  if (!b) return;
  e.preventDefault(); e.stopPropagation();  // capture phase: the tile or card underneath doesn't also react
  const ok = await copyText(b.dataset.copy);
  toast(ok ? `${b.dataset.what} copied` : `Couldn't copy the ${b.dataset.what.toLowerCase()}`, !ok);
}, true);

async function act(fn, okMsg) {
  try { const r = await fn(); if (okMsg) toast(okMsg); return r; } catch (e) { toast(e.message, true); return null; }
}
function changed(key, value) {
  const s = JSON.stringify(value);
  if (state.renderKeys[key] === s) return false;
  state.renderKeys[key] = s;
  return true;
}
function fmtSecs(s) {
  if (s == null || isNaN(s)) return "–";
  s = Math.round(s);
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60), r = s % 60;
  return r ? `${m} min ${r} s` : `${m} min`;
}
function fmtClock(s) { s = Math.max(0, Math.round(s)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; }
function fmtDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}
function styleName(id) { return (state.styles.find((s) => s.id === id) || {}).name || id; }
function stateTag(s) { const [t, c] = RUN_STATE[s] || [s, ""]; return `<span class="tag ${c}">${esc(t)}</span>`; }
function fileUrl(run, rel, bust = "") {
  const parts = String(rel).split("/").map(encodeURIComponent).join("/");
  return `/files/${encodeURIComponent(run.id)}/${parts}${bust ? `?v=${encodeURIComponent(bust)}` : ""}`;
}
function runTitle(r) { return r.prompt || (r.upload_name ? `Uploaded image: ${r.upload_name}` : r.source === "recast" ? "Re-cast" : "Uploaded image"); }
function activeJob(run) { return (run.jobs || []).find((j) => ACTIVE.includes(j.state)); }
function fact(k, v, wide = false, copyWhat = null) {
  return `<div class="fact${wide ? " wide" : ""}${copyWhat ? " copyable" : ""}"><div class="fact-k">${esc(k)}${copyWhat ? copyBtn(v, copyWhat) : ""}</div>` +
    `<div class="fact-v selectable">${esc(v)}</div></div>`;
}

/* ---------------- tabs ---------------- */
function showTab(name) {
  state.tab = name;
  $$(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  $("#settings-btn").classList.toggle("active", name === "settings");
  $$(".screen").forEach((s) => s.classList.toggle("active", s.id === `screen-${name}`));
  if (name === "library") refreshLibrary(true);
  if (name === "queue") refreshQueue();
  if (name === "create") refreshRun();
  if (name === "settings") refreshSettings(true);
}

/* ---------------- settings (machine settings in %APPDATA%\Caster.Ink, see caster/settings_page.py) ----------------
   A path row shows what's in use now. Typing marks the row "dirty": the poll then leaves its box alone until it is
   saved (Enter or Save) or reverted (Esc). Change… opens Windows' dialog (desktop window only) and saves at once. */
const SET_KEYS = ["library_dir", "models_dir", "comfy_dir", "comfy_python", "comfy_models_dir", "comfy_model_paths_file"];
const setRow = (key) => $(`.set-row[data-key="${key}"]`);

async function refreshSettings(force = false) {
  const d = await get("/api/machine-settings");
  state.machine = d;
  if (!changed("settings", d) && !force) return;
  renderSettings(d);
}

function statusLines(el, lines) {
  el.innerHTML = lines.map(([cls, html]) => `<div class="${cls}">${html}</div>`).join("");
}

function renderSettings(d) {
  $("#set-file").textContent = d.file;
  const dialogs = !!(state.info && state.info.dialogs);
  const libBusy = d.library.busy;
  for (const key of SET_KEYS) {
    const row = setRow(key), input = $(".set-path", row);
    const stored = d.stored[key];
    if (!input.dataset.dirty && document.activeElement !== input) input.value = d.resolved[key] || "";
    input.placeholder = stored === "" ? "Not used"
      : key === "comfy_model_paths_file" ? "None (only Comfy Desktop makes one)" : "Not found: choose it, or type the path";
    $(".set-tag", row).innerHTML = stored === "default" ? '<span class="tag">Default</span>'
      : stored === "" ? '<span class="tag">Not used</span>' : '<span class="tag tag-busy">Chosen</span>';
    $(".set-browse", row).classList.toggle("hidden", !dialogs);
    $(".set-default", row).disabled = stored === "default";
    const off = $(".set-off", row);
    if (off) off.disabled = stored === "";
    $(".set-save", row).classList.toggle("hidden", !input.dataset.dirty);
    const locked = key === "library_dir" && !!libBusy;
    $$("button", row).forEach((b) => { if (locked) b.disabled = true; else if (!b.matches(".set-default, .set-off")) b.disabled = false; });
    input.disabled = locked;
  }

  const lib = [["info", `In use now: <code>${esc(d.library.in_use)}</code>`]];
  if (d.resolved.library_dir && d.resolved.library_dir !== d.library.in_use)
    lib.push(["info", "This start used <code>--library</code>, so the folder above is in use for now."]);
  if (libBusy) lib.push(["warn", `Can't change now: ${esc(libBusy)}.`]);
  statusLines($("#set-library-status"), lib);

  const m = d.models, models = [];
  if (m.missing.length) models.push(["warn", `Not found in this folder: ${m.missing.map((x) => `<code>${esc(x)}</code>`).join(", ")}`]);
  else models.push(["ok", "All model folders found."]);
  if (m.restart_needed) models.push(["info", `Takes effect at the next start. In use now: <code>${esc(m.in_use)}</code>`]);
  statusLines($("#set-models-status"), models);

  const p = d.comfy.problems;
  statusLines($("#set-comfy-status"), p.length ? p.map((x) => ["warn", esc(x)]) : [["ok", "Ready for Extra views and Solid windows."]]);

  const mem = d.memory || {};
  $("#set-safe-always").checked = !!mem.safe_mode_always;
  $("#set-auto-retry").value = mem.auto_safe_retry || "batches";

  const win = d.window;  // sent on Linux only: the switch to the desktop's own title bar
  $("#set-window").classList.toggle("hidden", !win);
  if (win) $("#set-system-title-bar").checked = !!win.linux_system_title_bar;

  $("#set-log").textContent = d.log_file;
  $("#set-version").textContent = state.info ? `Caster.Ink ${state.info.version}` : "";
}

async function saveSetting(key, value) {
  const before = state.info && state.info.library;
  const d = await act(() => post("/api/machine-settings", { changes: { [key]: value } }), "Saved");
  if (!d) return;
  delete $(".set-path", setRow(key)).dataset.dirty;
  state.machine = d;
  changed("settings", d);
  renderSettings(d);
  if (key === "library_dir" && d.library.in_use !== before) libraryChanged(d.library.in_use);
}

async function saveMemory(key, value) {
  const d = await act(() => post("/api/machine-settings", { changes: { [key]: value } }), "Saved");
  if (!d) { if (state.machine) renderSettings(state.machine); return; }  // refused: show what is really stored
  state.machine = d;
  changed("settings", d);
  renderSettings(d);
}

function libraryChanged(root) {
  // Everything shown so far belongs to the old library.
  if (state.info) state.info.library = root;
  closeDetail();
  state.lib = []; state.libLoadedAt = 0; state.stageSeen = {};
  setCurrent(null);
  toast(`Now using the library in ${root}`);
}

function bindSettings() {
  $("#settings-btn").addEventListener("click", () => showTab("settings"));
  $("#set-safe-always").addEventListener("change", (e) => saveMemory("safe_mode_always", e.target.checked));
  $("#set-auto-retry").addEventListener("change", (e) => saveMemory("auto_safe_retry", e.target.value));
  $("#set-system-title-bar").addEventListener("change", (e) => saveMemory("linux_system_title_bar", e.target.checked));
  const screen = $("#screen-settings");
  screen.addEventListener("click", async (e) => {
    const open = e.target.closest("[data-open]");
    if (open) { await act(() => post("/api/open", { what: open.dataset.open })); return; }
    const b = e.target.closest("button"), row = b && b.closest(".set-row");
    if (!row) return;
    const key = row.dataset.key, input = $(".set-path", row);
    if (b.matches(".set-save")) saveSetting(key, input.value);
    else if (b.matches(".set-default")) saveSetting(key, "default");
    else if (b.matches(".set-off")) saveSetting(key, "");
    else if (b.matches(".set-browse")) {
      const r = await act(() => post("/api/machine-settings/pick", { key }));
      if (r && r.path) saveSetting(key, r.path);
    }
  });
  screen.addEventListener("input", (e) => {
    const input = e.target.closest(".set-path"); if (!input) return;
    input.dataset.dirty = "1";
    $(".set-save", input.closest(".set-row")).classList.remove("hidden");
  });
  screen.addEventListener("keydown", (e) => {
    const input = e.target.closest(".set-path"); if (!input) return;
    const key = input.closest(".set-row").dataset.key;
    if (e.key === "Enter") { e.preventDefault(); saveSetting(key, input.value); }
    else if (e.key === "Escape") {
      delete input.dataset.dirty;
      input.blur();
      if (state.machine) renderSettings(state.machine);
    }
  });
}

/* ---------------- first run (caster/setup_page.py) ----------------
   Shown when a model is missing. Once it is showing it stays until "Start using Caster.Ink" is pressed, also after
   the download has finished. The optional models ticked here are kept in state.setupOptional. */
const fmtGB = (bytes) => `${(bytes / 2 ** 30).toFixed(1)} GB`;

async function refreshSetup() {
  const d = await get("/api/setup/status");
  if (d.needed && !state.setupOpen) {
    state.setupOpen = true;
    state.setupOptional = new Set(d.optional || []);
  }
  state.setup = d;
  document.body.classList.toggle("in-setup", !!state.setupOpen);
  $("#setup").classList.toggle("hidden", !state.setupOpen);
  if (state.setupOpen) renderSetup(d);
  return d;
}

function setupWanted(d) {  // what the ticked choice adds up to: {bytes, missing}
  let bytes = 0, missing = 0;
  for (const m of d.models.models) {
    if (m.optional && !state.setupOptional.has(m.id)) continue;
    bytes += m.bytes; missing += m.missing_bytes;
  }
  return { bytes, missing };
}

function renderSetup(d) {
  const dl = d.download, busy = dl.state === "running";
  // 1. licences: drawn once, then only the accepted state changes
  if (changed("setup-licences", [d.licences, d.note, d.accept_line])) {
    $("#setup-note").textContent = d.note;
    $("#setup-agree-text").textContent = d.accept_line;
    $("#setup-licences").innerHTML = d.licences.map((l) => `
      <div class="setup-licence">
        <div class="setup-licence-head"><strong>${esc(l.title)}</strong>
          <button type="button" class="link" data-licence="${esc(l.id)}" title="Opens in your default browser">Read the licence</button></div>
        <div class="covers">Covers: ${esc(l.covers)}</div>
        <ul>${l.points.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>
      </div>`).join("");
  }
  const tag = $("#setup-accepted");
  tag.classList.toggle("hidden", !d.accepted);
  tag.textContent = d.accepted ? `Accepted ${fmtDate(d.accepted_at)}` : "";
  $("#setup-agree-line").classList.toggle("hidden", d.accepted);
  $("#setup-accept").classList.toggle("hidden", d.accepted);
  $("#setup-accept").disabled = !$("#setup-agree").checked;
  $("#setup-download").classList.toggle("setup-locked", !d.accepted);

  // 2. the models
  const ready = d.models.ready && dl.state !== "running";
  if (changed("setup-models", [d.models.models, [...state.setupOptional], busy])) {
    $("#setup-models").innerHTML = d.models.models.map((m) => {
      const name = `<strong>${esc(m.title)}</strong> <span class="use">${esc(m.use)}</span>`;
      const pick = m.optional
        ? `<label><input type="checkbox" data-optional="${esc(m.id)}" ${state.setupOptional.has(m.id) ? "checked" : ""} ${busy ? "disabled" : ""}>
             <span>${name} <span class="tag">Optional</span></span></label>`
        : `<div>${name}</div>`;
      const chosen = !m.optional || state.setupOptional.has(m.id);
      const st = m.complete ? '<span class="tag tag-ok">On this computer</span>'
        : !chosen ? '<span class="tag">Not chosen</span>'
        : m.missing_bytes < m.bytes ? '<span class="tag tag-busy">Partly there</span>' : '<span class="tag">To download</span>';
      return `<div class="setup-model">${pick}<div class="size">${fmtGB(m.bytes)}</div><div class="state">${st}</div></div>`;
    }).join("");
  }

  const folder = $("#setup-folder");
  if (!folder.dataset.dirty && document.activeElement !== folder) folder.value = d.models_dir;
  folder.disabled = busy;
  $("#setup-folder-browse").classList.toggle("hidden", !(state.info && state.info.dialogs));
  $("#setup-folder-browse").disabled = busy;
  $("#setup-folder-save").classList.toggle("hidden", !folder.dataset.dirty);

  const want = setupWanted(d), lines = [];
  // while a download runs or is paused, the progress line below has the numbers (it counts half-fetched files too)
  if (!ready && !["running", "paused"].includes(dl.state)) {
    lines.push(["info", `To download: ${fmtGB(want.missing)} of ${fmtGB(want.bytes)}.`]);
    if (d.free_bytes != null) {
      const short = d.free_bytes < want.missing;
      lines.push([short ? "warn" : "info", `Free space on that drive: ${fmtGB(d.free_bytes)}${short ? ". That is not enough: free some space or choose another folder." : "."}`]);
    }
  }
  if (d.fake) lines.push(["warn", "Fake engines: this is a pretend download. Nothing is fetched or written."]);
  statusLines($("#setup-space"), lines);

  // progress: while a download runs or is paused, the process's own numbers; otherwise what is on disk
  const active = ["running", "paused", "error"].includes(dl.state) && dl.total_bytes > 0;
  const done = active ? dl.done_bytes : want.bytes - want.missing, total = active ? dl.total_bytes : want.bytes;
  $("#setup-progress").classList.toggle("hidden", !(active || ready));
  $("#setup-bar").style.width = `${total ? Math.min(100, (done / total) * 100) : 0}%`;
  $("#setup-progress-label").textContent = ready ? "All models are on this computer."
    : `${dl.state === "paused" ? "Paused" : dl.state === "error" ? "Stopped" : "Downloading"}: ${fmtGB(done)} of ${fmtGB(total)}`;
  $("#setup-progress-file").textContent = busy && dl.file ? dl.file : "";

  const err = $("#setup-error");
  err.classList.toggle("hidden", dl.state !== "error");
  err.textContent = dl.state === "error" ? `${dl.error}\nWhat was downloaded so far is kept. Try again continues from there.` : "";

  const start = $("#setup-start");
  start.classList.toggle("hidden", busy || ready);
  start.textContent = dl.state === "paused" ? "Resume" : dl.state === "error" ? "Try again" : `Download ${fmtGB(want.missing)}`;
  start.disabled = !d.accepted || (d.free_bytes != null && d.free_bytes < want.missing && !d.fake);
  $("#setup-pause").classList.toggle("hidden", !busy);
  const go = $("#setup-continue");
  go.classList.toggle("hidden", !ready || d.restart_needed);
  $("#setup-hint").textContent = ready && d.restart_needed
    ? "The models are in a folder chosen after this start. Close Caster.Ink and start it again to use them."
    : busy ? "You can close Caster.Ink while this runs. The next start continues from where it stopped." : "";
}

async function saveSetupFolder(path) {
  const r = await act(() => post("/api/machine-settings", { changes: { models_dir: path } }), "Models folder saved");
  if (!r) return;
  delete $("#setup-folder").dataset.dirty;
  await refreshSetup();
}

function bindSetup() {
  const root = $("#setup");
  $("#setup-agree").addEventListener("change", (e) => { $("#setup-accept").disabled = !e.target.checked; });
  $("#setup-accept").addEventListener("click", async () => { if (await act(() => post("/api/setup/accept"))) refreshSetup(); });
  $("#setup-start").addEventListener("click", async () => {
    if (await act(() => post("/api/setup/download", { optional: [...state.setupOptional] }))) refreshSetup();
  });
  $("#setup-pause").addEventListener("click", async () => { if (await act(() => post("/api/setup/pause"))) refreshSetup(); });
  $("#setup-continue").addEventListener("click", () => {
    state.setupOpen = false;
    document.body.classList.remove("in-setup");
    root.classList.add("hidden");
    updateTokens();  // the token counter needs the concept model's tokenizer, which is there now
  });
  root.addEventListener("click", async (e) => {
    const l = e.target.closest("[data-licence]");
    if (l) await act(() => post("/api/setup/open-licence", { id: l.dataset.licence }));
  });
  root.addEventListener("change", (e) => {
    const box = e.target.closest("[data-optional]");
    if (!box) return;
    if (box.checked) state.setupOptional.add(box.dataset.optional); else state.setupOptional.delete(box.dataset.optional);
    if (state.setup) renderSetup(state.setup);
  });
  const folder = $("#setup-folder");
  folder.addEventListener("input", () => { folder.dataset.dirty = "1"; $("#setup-folder-save").classList.remove("hidden"); });
  folder.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); saveSetupFolder(folder.value); }
    else if (e.key === "Escape") { delete folder.dataset.dirty; folder.blur(); if (state.setup) renderSetup(state.setup); }
  });
  $("#setup-folder-save").addEventListener("click", () => saveSetupFolder(folder.value));
  $("#setup-folder-browse").addEventListener("click", async () => {
    const r = await act(() => post("/api/machine-settings/pick", { key: "models_dir" }));
    if (r && r.path) saveSetupFolder(r.path);
  });
}

/* ---------------- status bar + GPU banner ---------------- */
function stageText(job) {
  const p = job.progress || {};
  const label = STAGE_LABEL[p.stage] || (job.state === "queued" ? "Queued" : "Starting the GPU worker");
  return p.detail && ["drawing", "making views", "making windows solid"].includes(p.stage) ? `${label} (${p.detail})` : label;
}
async function pollStatus() {
  const s = await get("/api/status");
  state.status = s;
  const pill = $("#status-pill"), text = $(".pill-text", pill);
  pill.className = "pill";
  const cur = s.current;
  const banner = $("#gpu-banner");
  if (cur && cur.state === "gpu_busy") {
    pill.classList.add("warn");
    text.textContent = "Waiting: the GPU is in use by something else";
    $("#gpu-reason").textContent = `(${cur.gpu_reason})`;
    banner.dataset.job = cur.id;
    banner.classList.remove("hidden");
  } else {
    banner.classList.add("hidden");
    if (cur) {
      pill.classList.add("busy");
      text.textContent = `${cur.kind === "concepts" ? "Concepts" : cur.kind === "views" ? "Extra views" : "Casting"} · ${stageText(cur)} · ${cur.label || ""}`;
    } else if (s.paused) {
      pill.classList.add("warn");
      text.textContent = `Queue paused${s.queued ? ` · ${s.queued} waiting` : ""}`;
    } else if (s.worker.state === "stopped") {
      pill.classList.add("idle");
      text.textContent = "Ready · GPU free";
    } else {
      pill.classList.add("idle");
      text.textContent = `Ready · ${{ concepts: "concept", views: "views" }[s.worker.family] || "3D"} model loaded (frees the GPU after a minute idle)`;
    }
  }
  // Automatic Safe-mode retries: a toast for each one that happened since this page was opened.
  const notices = s.notices || [];
  if (state.noticeSeen === undefined) state.noticeSeen = notices.reduce((m, x) => Math.max(m, x.id), 0);
  for (const x of notices) if (x.id > state.noticeSeen) { toast(x.text); state.noticeSeen = x.id; }
  const n = s.queued + (cur ? 1 : 0);
  const count = $("#queue-count");
  count.textContent = n;
  count.classList.toggle("hidden", n === 0);
}

/* ---------------- create ---------------- */
function renderStyles() {
  $("#style-chips").innerHTML = state.styles.map((s) =>
    `<button class="chip${s.id === state.style ? " active" : ""}" data-style="${esc(s.id)}">${esc(s.name)}</button>`).join("");
  $("#batch-style").innerHTML = state.styles.map((s) => `<option value="${esc(s.id)}">${esc(s.name)}</option>`).join("");
  if (state.batchStyle) $("#batch-style").value = state.batchStyle;  // rebuilding the list must not reset the batch style
}

/* ---------------- remembered choices ----------------
   Saved by the server in library\settings.json: pywebview's private mode clears browser storage at every start.
   Extra views, Solid windows and Auto-pick are not remembered; they start off every time (decided 2026-11-10). */
const REMEMBERED = { review_cutout: "review-cutout", review_shells: "review-shells", strands: "strands",
  review_views: "review-views", relight: "relight", two_views: "two-views", weighting: "weighting" };
const CHOICE_PREFIX = { create: "opt", batch: "batch" };

function applyChoices(saved) {
  const known = (id) => state.styles.some((s) => s.id === id);  // a style may have been removed from styles.json
  for (const [group, prefix] of Object.entries(CHOICE_PREFIX)) {
    const c = (saved || {})[group] || {};
    for (const [key, id] of Object.entries(REMEMBERED)) if (typeof c[key] === "boolean") $(`#${prefix}-${id}`).checked = c[key];
    if (known(c.style)) { if (group === "create") state.style = c.style; else state.batchStyle = c.style; }
  }
}
function rememberChoice(group, key, value) {
  post("/api/settings/choices", { group, choices: { [key]: value } })
    .catch((e) => toast(`Couldn't remember that choice: ${e.message}`, true));
}
function bindChoices() {
  for (const [group, prefix] of Object.entries(CHOICE_PREFIX))
    for (const [key, id] of Object.entries(REMEMBERED))
      $(`#${prefix}-${id}`).addEventListener("change", (e) => rememberChoice(group, key, e.target.checked));
  $("#batch-style").addEventListener("change", (e) => { state.batchStyle = e.target.value; rememberChoice("batch", "style", e.target.value); });
}

/* ---------------- prompt token counter ----------------
   The server splits the concept prompt into the chunks of 75 tokens the model reads (caster/tokens.py) and says
   where each chunk falls in the typed text. Create shows that as tints behind the prompt box; batch shows one
   counter row per line. Both use tokenText(), so they always word things the same way. */
function tokenWarn(r) { return r.over || !!(r.framing && r.framing.cut); }
function tokenText(r) {
  let s = `${r.tokens}/${r.limit} tokens`;
  if (r.chunks > 1) s += ` · ${r.chunks} chunks`;
  const f = r.framing;
  if (f && f.cut) s += " · framing cut off";
  else if (f && f.first && f.last > 1) s += f.first === f.last ? ` · framing in chunk ${f.first}` : ` · framing in chunks ${f.first}–${f.last}`;
  if (r.clamped) s += " · weights clamped to 0–2";
  if (r.over) s += `. Cut off: “${r.dropped}”`;
  return tokenWarn(r) ? `⚠ ${s}` : s;
}

// The tints behind #prompt: a copy of the text, laid out the same, with invisible text and coloured backgrounds.
function paintMarks(text, r) {
  const box = $("#prompt-marks");
  box.replaceChildren();
  const pieces = [];
  if (r && (r.chunks > 1 || r.cut_at !== null)) {
    (r.ranges || []).forEach((g, i) => { if (g && i > 0) pieces.push([g[0], g[1], `chunk-${i + 1}`]); });  // chunk 1 stays untinted
    if (r.cut_at !== null) pieces.push([r.cut_at, text.length, "chunk-cut"]);
  }
  pieces.sort((a, b) => a[0] - b[0]);
  let at = 0;
  for (const [start, end, cls] of pieces) {
    if (start > at) box.append(text.slice(at, start));
    const m = document.createElement("mark");
    m.className = cls;
    m.textContent = text.slice(Math.max(start, at), end);
    box.append(m);
    at = Math.max(at, end);
  }
  box.append(text.slice(at) + "​");  // keeps a trailing empty line as tall as the textarea's
  syncMarks();
}
function syncMarks() {
  const ta = $("#prompt"), box = $("#prompt-marks");
  const scrollbar = ta.offsetWidth - ta.clientWidth - 2;  // 2 = the 1 px borders; the rest is the scrollbar, if shown
  box.style.paddingRight = `${12 + Math.max(0, scrollbar)}px`;
  box.scrollTop = ta.scrollTop;
}

let tokenTimer = null, tokenAsked = 0;
function updateTokens() {
  clearTimeout(tokenTimer);
  const sent = $("#prompt").value;
  paintMarks(sent, null);  // no tints until the answer for this exact text arrives
  tokenTimer = setTimeout(async () => {
    const asked = ++tokenAsked;
    let r;
    try { r = await post("/api/tokens", { prompt: sent, style: state.style, weighting: $("#opt-weighting").checked }); } catch { return; }
    if (asked !== tokenAsked || $("#prompt").value !== sent) return;  // a newer request has gone out
    const el = $("#token-count");
    el.classList.toggle("over", tokenWarn(r));
    el.textContent = tokenText(r);
    paintMarks(sent, r);
  }, 150);
}

let batchTimer = null, batchAsked = 0;
function updateBatchCounts() {
  clearTimeout(batchTimer);
  batchTimer = setTimeout(async () => {
    const asked = ++batchAsked;
    const text = $("#batch-prompts").value;
    let r;
    try { r = await post("/api/tokens/batch", { text, style: $("#batch-style").value, weighting: $("#batch-weighting").checked }); } catch { return; }
    if (asked !== batchAsked) return;
    $("#batch-counts").replaceChildren(...r.lines.map((line) => {
      const row = document.createElement("div");
      row.className = "token-count" + (tokenWarn(line) ? " over" : "");
      row.textContent = `Line ${line.line}: ${tokenText(line)}`;
      return row;
    }));
  }, 150);
}

// Copies the one quick reference (#weighting-help) into each Weighting line, where CSS shows it on hover or focus.
function addWeightingHelp() {
  $$(".weighting-line").forEach((label) => {
    const input = label.querySelector("input");
    const bubble = document.createElement("div");
    bubble.className = "info-bubble";
    bubble.id = `${input.id}-help`;
    bubble.setAttribute("role", "tooltip");
    bubble.append($("#weighting-help").content.cloneNode(true));
    label.append(bubble);
    input.setAttribute("aria-describedby", bubble.id);
  });
}

async function draw() {
  const prompt = $("#prompt").value.trim();
  if (!prompt) { toast("Type what you want to make first.", true); $("#prompt").focus(); return; }
  const r = await act(() => post("/api/runs/prompt", { prompt, style: state.style, options: castOptions() }));
  if (r) { setCurrent(r.id); }
}
function castOptions(prefix = "opt") {
  const on = (name) => $(`#${prefix}-${name}`).checked;
  return {
    review_cutout: on("review-cutout"), review_shells: on("review-shells"), remove_strands: on("strands"),
    extra_views: on("extra-views"), review_views: on("review-views"), relight_front: on("relight"), solid_windows: on("solid"),
    view_set: on("two-views") ? ["back", "right"] : ["back", "left", "right"],
    weighting: on("weighting"),
  };
}
async function upload(file) {
  if (!file) return;
  const fd = new FormData();
  fd.append("file", file, file.name);
  fd.append("options", JSON.stringify(castOptions()));
  const r = await act(() => api("POST", "/api/runs/image", fd), "Image added. Casting starts when the GPU is free.");
  if (r) { setCurrent(r.id); showTab("create"); }
}
function setCurrent(id) {
  state.current = id;
  state.selectedTake = null;
  state.view = "model";
  state.renderKeys = {};
  refreshRun();
}

async function refreshRun() {
  if (!state.current) {
    $("#stage-empty").classList.remove("hidden");
    $("#stage-run").classList.add("hidden");
    return;
  }
  let run;
  try { run = await get(`/api/runs/${encodeURIComponent(state.current)}`); }
  catch (e) { state.current = null; return refreshRun(); }  // deleted meanwhile
  state.run = run;
  $("#stage-empty").classList.add("hidden");
  $("#stage-run").classList.remove("hidden");

  $("#run-title").textContent = runTitle(run);
  setCopy("#run-title-copy", run.prompt, "Prompt");  // uploaded images have no prompt: no button
  $("#run-meta").textContent = [run.prompt ? styleName(run.style) : "", fmtDate(run.created), { recast: "re-cast", edited: "edited shape" }[run.source] || ""].filter(Boolean).join(" · ");
  const [stateText, stateCls] = RUN_STATE[run.state] || [run.state, ""];
  $("#run-state").className = `tag ${stateCls}`;
  $("#run-state").textContent = stateText;
  $("#run-note").classList.toggle("hidden", !run.note || run.state !== "waiting_pick");
  $("#run-note").textContent = run.note || "";
  $("#run-error").classList.toggle("hidden", run.state !== "failed");
  $("#run-error").textContent = run.error || "";
  $("#run-safe").classList.toggle("hidden", !run.safe_mode);
  $("#run-safe-note").classList.toggle("hidden", !run.safe_note);
  $("#run-safe-note").textContent = run.safe_note || "";
  renderRunErrorActions(run);

  const job = activeJob(run);
  renderProgress(job);
  renderConcepts(run, job);
  renderCutout(run);
  renderViews(run, job);
  renderShells(run);
  renderResult(run);
}

/* A failed cast's buttons (2026-11-16). Retry: the failed step again. Retry in safe mode: only after running out of
   memory where Safe mode can help (caster/service.py _memory_failure sets error_info.safe_possible). The report and
   the Discord invite: only when Safe mode was already tried and still failed. */
function renderRunErrorActions(run) {
  const failed = run.state === "failed", info = run.error_info || {};
  const canRetry = failed && !!(run.failed_job || run.failed_step);
  const safe = failed && !!info.safe_possible, report = failed && !!info.report;
  $("#run-error-actions").classList.toggle("hidden", !(canRetry || safe || report));
  $("#run-retry").classList.toggle("hidden", !canRetry);
  $("#run-retry-safe").classList.toggle("hidden", !safe);
  $("#run-open-memory").classList.toggle("hidden", !safe);
  $("#run-report").classList.toggle("hidden", !report);
  $("#run-report").textContent = report ? `Show the report in Explorer: ${info.report}` : "";
  $("#run-invite").classList.toggle("hidden", !report);
}
async function retryRun(safe) {
  const id = state.current;
  if (await act(() => post(`/api/runs/${encodeURIComponent(id)}/retry`, { safe }), safe ? "Retrying in safe mode" : "Retrying")) refreshRun();
}
function openMemorySettings() {
  showTab("settings");
  setTimeout(() => $("#set-memory").scrollIntoView({ block: "start", behavior: "smooth" }), 100);
}

function renderProgress(job) {
  const box = $("#progress");
  if (!job) { box.classList.add("hidden"); return; }
  box.classList.remove("hidden");
  const est = (state.info && state.info.estimates_s) || {};
  const tasks = job.params.tasks || [];
  const viewCount = tasks.filter((t) => t.kind === "view").length;
  const solidCount = tasks.filter((t) => t.kind === "solid").length;
  const stages = (STAGES[job.kind] || []).filter((s) => job.kind !== "views" || (s === "relighting" ? tasks.some((t) => t.kind === "relight") : s === "making views" ? viewCount > 0 : s === "making windows solid" ? solidCount > 0 : true));
  const p = job.progress || {};
  const now = Date.now();
  let seen = state.stageSeen[job.id];
  if (job.state === "running" && (!seen || seen.stage !== p.stage)) seen = state.stageSeen[job.id] = { stage: p.stage, t: now };
  const idx = stages.indexOf(p.stage);

  let label, timeText = "", fraction = 0;
  if (job.state === "queued") {
    label = "Queued. It starts when the GPU is free.";
  } else if (job.state === "gpu_busy") {
    label = "Waiting: something else is using the GPU (see the banner above).";
  } else {
    label = stageText(job);
    const n = (job.params.seeds || []).length || 4;
    const e = est[job.kind] || {};
    const secs = job.kind === "concepts"
      ? { "loading concept model": e.load, drawing: (e.per_take || 9) * n, "checking framing": e.framing }
      : job.kind === "views"
      ? { "starting ComfyUI": e.load, relighting: e.relight, "making views": (e.per_view || 340) * viewCount, "making windows solid": (e.per_solid || 325) * solidCount }
      : { "loading 3D models": e.load, "removing background": e.remove_background, shape: e.shape, "cleaning shells": e.shell_clean, "reducing faces": e.face_reduce, texture: e.texture, saving: 2 };
    const total = stages.reduce((a, s) => a + (secs[s] || 0), 0);
    const inStage = seen ? (now - seen.t) / 1000 : 0;
    let left = Math.max(0, (secs[p.stage] || 0) - inStage);
    stages.slice(idx + 1).forEach((s) => { left += secs[s] || 0; });
    const elapsed = job.started ? (now - new Date(job.started).getTime()) / 1000 : 0;
    timeText = `${fmtClock(elapsed)} elapsed · ${left > 5 ? `about ${fmtSecs(left)} left` : "almost done"}`;
    fraction = p.fraction != null ? p.fraction : total ? 1 - left / total : 0;
  }
  $("#progress-label").textContent = label;
  $("#progress-time").textContent = timeText;
  $("#progress-bar").style.width = `${Math.round(Math.min(1, Math.max(0, fraction)) * 100)}%`;
  $("#progress-stages").innerHTML = stages.map((s, i) => {
    const cls = job.state !== "running" ? "" : i < idx ? "done" : i === idx ? "now" : "";
    return `<li class="${cls}">${esc(STAGE_LABEL[s] || s)}</li>`;
  }).join("");
  const cancel = $("#cancel-job");
  cancel.dataset.job = job.id;
  cancel.textContent = job.state === "running" ? "Cancel (after this stage)" : "Cancel";
}

function renderConcepts(run, job) {
  const takes = (run.concepts && run.concepts.takes) || [];
  const show = run.source === "prompt" && takes.length > 0 && !["casting", "done", "preparing", "waiting_cutout", "waiting_shells", "waiting_views"].includes(run.state);
  $("#concepts-wrap").classList.toggle("hidden", !show);
  if (!show) return;
  if (state.selectedTake == null || !takes.some((t) => t.take === state.selectedTake)) {
    const lastRound = takes.slice(-4);
    state.selectedTake = (lastRound.find((t) => t.framing && t.framing.ok) || lastRound[0]).take;
  }
  if (changed("concepts", [run.id, takes.length, state.selectedTake])) {
    $("#concepts").innerHTML = takes.map((t) => {
      const ok = t.framing && t.framing.ok;
      // The copy button sits beside the tile's button (a button can't hold another button).
      return `<div class="take-cell copyable"><button class="take${t.take === state.selectedTake ? " selected" : ""}" data-take="${t.take}" title="${esc(ok ? "Whole object in frame" : (t.framing || {}).reason)}">
        <img src="${fileUrl(run, t.file)}" alt="Concept take ${t.take}" loading="lazy">
        <span class="take-badge ${ok ? "ok" : "warn"}">${ok ? "✓ good framing" : `⚠ ${esc((t.framing || {}).reason || "unchecked")}`}</span>
        <span class="take-foot"><span>Take ${t.take}</span><span>seed ${t.seed}</span></span></button>${copyBtn(t.seed, "Seed")}</div>`;
    }).join("");
  }
  $("#cast-btn").disabled = !!job || state.selectedTake == null;
  $("#redraw-btn").disabled = !!job;
}

/* ---------------- cutout review ---------------- */
const cut = { runId: null, orig: null, first: null, undo: [], mode: "erase", drawing: false, last: null, edited: false };
const cutCanvas = () => $("#cut-canvas");

function loadImage(src) {
  return new Promise((ok, fail) => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => fail(new Error("could not load the image")); i.src = src; });
}
function asCanvas(img) {
  const c = document.createElement("canvas");
  c.width = img.naturalWidth; c.height = img.naturalHeight;
  c.getContext("2d").drawImage(img, 0, 0);
  return c;
}
function renderCutout(run) {
  const show = ["preparing", "waiting_cutout"].includes(run.state);
  $("#cutout-wrap").classList.toggle("hidden", !show);
  if (!show) { cut.runId = null; return; }
  const ready = run.state === "waiting_cutout";
  const review = !!(run.options && run.options.review_cutout);  // without the review the cutout is only being prepared
  $("#cutout-title").textContent = review ? "Review the cutout" : "Making the cutout";
  $("#cutout-hint").textContent = review ? "Nothing has used the GPU yet. The shape is built from exactly what you see here."
    : run.safe_mode ? "Safe mode: the cutout is made once the 3D models are out of memory, then the cast goes on by itself."
    : "The cast goes on by itself once the cutout is ready.";
  $("#cutout-busy").classList.toggle("hidden", ready);
  $("#cutout-work").classList.toggle("hidden", !ready);
  if (ready && cut.runId !== run.id) { cut.runId = run.id; loadCutout(run); }
}
async function loadCutout(run) {
  const info = await act(() => get(`/api/runs/${encodeURIComponent(run.id)}/cutout`));
  if (!info) { cut.runId = null; return; }
  const [image, source] = await Promise.all([loadImage(fileUrl(run, info.image, Date.now())), loadImage(fileUrl(run, info.source))]);
  const c = cutCanvas();
  c.width = image.naturalWidth; c.height = image.naturalHeight;
  c.getContext("2d", { willReadFrequently: true }).drawImage(image, 0, 0);
  cut.first = asCanvas(image);
  cut.orig = asCanvas(source);
  cut.undo = []; cut.edited = false;
  updateCutButtons();
  resetCutView();
}
function updateCutButtons() {
  $("#cut-undo").disabled = cut.undo.length === 0;
  $("#cut-reset").disabled = !cut.edited;
}
function cutPoint(e) {
  const c = cutCanvas(), r = c.getBoundingClientRect();
  return { x: (e.clientX - r.left) * c.width / r.width, y: (e.clientY - r.top) * c.height / r.height };
}
function cutStroke(a, b) {
  const ctx = cutCanvas().getContext("2d");
  ctx.save();
  ctx.lineCap = "round"; ctx.lineJoin = "round"; ctx.lineWidth = Number($("#cut-size").value);
  if (cut.mode === "erase") { ctx.globalCompositeOperation = "destination-out"; ctx.strokeStyle = "#000"; }
  else { ctx.globalCompositeOperation = "source-over"; ctx.strokeStyle = ctx.createPattern(cut.orig, "no-repeat"); }
  ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x + 0.01, b.y); ctx.stroke();
  ctx.restore();
}
const cutView = { z: 1, x: 0, y: 0, pan: null, space: false };
const CUT_ZOOM_MAX = 16;

function applyCutView() {
  const stage = $("#cut-stage"), w = stage.clientWidth, h = stage.clientHeight, v = cutView;
  v.x = Math.min(0, Math.max(w - w * v.z, v.x));  // the image always covers the stage: no scrolling off into nothing
  v.y = Math.min(0, Math.max(h - h * v.z, v.y));
  const c = cutCanvas();
  c.style.transform = `translate(${v.x}px, ${v.y}px) scale(${v.z})`;
  c.classList.toggle("pixelated", v.z >= 3);  // at high zoom, show the actual pixels being edited
  $("#cut-zoom-label").textContent = `${Math.round(v.z * 100)}%`;
  $("#cut-zoom-out").disabled = v.z <= 1;
  $("#cut-zoom-in").disabled = v.z >= CUT_ZOOM_MAX;
}
function zoomCut(factor, sx, sy) {
  const stage = $("#cut-stage"), v = cutView;
  if (sx === undefined) { sx = stage.clientWidth / 2; sy = stage.clientHeight / 2; }  // buttons zoom around the middle
  const z = Math.min(CUT_ZOOM_MAX, Math.max(1, v.z * factor)), k = z / v.z;
  v.x = sx - (sx - v.x) * k;  // the point under the cursor stays under the cursor
  v.y = sy - (sy - v.y) * k;
  v.z = z;
  applyCutView();
}
function resetCutView() { Object.assign(cutView, { z: 1, x: 0, y: 0, pan: null }); applyCutView(); }
function setCutSpace(on) {
  cutView.space = on;
  $("#cut-stage").classList.toggle("pan-ready", on);
  if (on) $("#cut-ring").classList.add("hidden");
}
const cutReviewOpen = () => !$("#cutout-work").classList.contains("hidden") && !$("#cutout-wrap").classList.contains("hidden") && state.tab === "create";

function moveCutRing(e) {
  const stage = $("#cut-stage"), r = stage.getBoundingClientRect(), ring = $("#cut-ring");
  const c = cutCanvas();
  const d = Number($("#cut-size").value) * c.getBoundingClientRect().width / c.width;
  ring.style.width = ring.style.height = `${d}px`;
  ring.style.left = `${e.clientX - r.left}px`; ring.style.top = `${e.clientY - r.top}px`;
  ring.classList.remove("hidden");
}
async function submitCutout() {
  const id = state.current;
  $("#cut-go").disabled = true;
  try {
    let body;
    if (cut.edited) {
      const blob = await new Promise((ok) => cutCanvas().toBlob(ok, "image/png"));
      body = new FormData();
      body.append("file", blob, "cutout.png");
    }
    if (await act(() => api("POST", `/api/runs/${encodeURIComponent(id)}/cutout`, body))) await refreshRun();
  } finally { $("#cut-go").disabled = false; }
}

/* ---------------- extra views ---------------- */
const viewsPanel = { uploadFor: null, bust: 0 };

function viewSlots(run) {
  const have = run.views || {};
  const set = (run.options && run.options.view_set) || ["back", "left", "right"];
  return Object.keys(VIEW_LABEL).filter((v) => set.includes(v) || have[v]);
}
function renderViews(run, job) {
  const show = run.state === "waiting_views";
  $("#views-wrap").classList.toggle("hidden", !show);
  if (!show) return;
  $("#views-error").classList.toggle("hidden", !run.views_error);  // an upload's cutout ran out of memory
  $("#views-error-text").textContent = run.views_error || "";
  const have = run.views || {};
  const slots = viewSlots(run);
  if (changed("views", [run.id, have, slots])) {
    viewsPanel.bust = Date.now();
    const front = have.front;
    const frontCard = `<div class="view-card"><div class="view-head"><span>Front</span><span class="hint">${front ? (front.source === "qwen" ? "relit" : "original") : ""}</span></div>
      <div class="view-img${front ? "" : " empty"}">${front ? `<img src="${fileUrl(run, front.file, viewsPanel.bust)}" alt="Front">` : "Relit when you make the views"}</div></div>`;
    $("#views-grid").innerHTML = frontCard + slots.map((name) => {
      const v = have[name];
      const img = v ? `<img src="${fileUrl(run, v.file, viewsPanel.bust)}" alt="${esc(VIEW_LABEL[name])}">` : "Empty. Drop an image here, or Qwen makes it.";
      return `<div class="view-card" data-view="${name}"><div class="view-head"><span>${esc(VIEW_LABEL[name])}</span><span class="hint">${v ? `${v.source === "upload" ? "your image" : "Qwen"}${v.solid ? " · solid glass" : ""}${v.light_matched ? " · light matched" : ""}` : ""}</span></div>
        <div class="view-img${v ? "" : " empty"}">${img}</div>
        <div class="view-actions">
          <button class="btn btn-sm" data-act="upload">Use my image</button>
          ${v ? `<button class="btn btn-sm" data-act="redo">Redo</button>${v.light_matched
            ? `<button class="btn btn-sm" data-act="unlight" title="Puts this view's own image back.">Undo light match</button>`
            : `<button class="btn btn-sm" data-act="light" title="Makes this view as bright as the front, with the same overall colour. Details stay as they are. Under a second.">Match front light</button>`}${v.solid ? "" : `<button class="btn btn-sm" data-act="solid" title="Stops see-through openings. About 5.4 minutes.">Make glass solid</button>`}<button class="btn btn-sm btn-quiet" data-act="clear">Clear</button>` : ""}
        </div></div>`;
    }).join("");
  }
  const empty = slots.filter((v) => !have[v]).length;
  const make = $("#views-make");
  const solidOn = run.options && run.options.solid_windows;
  const emptySides = solidOn ? slots.filter((v) => !have[v] && v !== "back").length : 0;
  make.textContent = empty ? `Make ${empty} view${empty === 1 ? "" : "s"} (about ${fmtSecs(340 * empty + 325 * emptySides + 40)})` : "All views made";
  make.disabled = !!job || empty === 0;
  $("#views-go").disabled = !!job || !have.front || slots.every((v) => !have[v]);
}
async function uploadView(name, file) {
  if (!file) return;
  if (!/^image\/(png|jpeg|webp)$/.test(file.type)) { toast("Use a PNG, JPG or WebP image.", true); return; }
  const fd = new FormData();
  fd.append("file", file, file.name);
  toast("Cutting out your image…");
  if (await act(() => api("POST", `/api/runs/${encodeURIComponent(state.current)}/views/${name}`, fd), "Added.")) refreshRun();
}

/* ---------------- shell review ---------------- */
const sh = { runId: null, pieces: [], keep: new Set(), hidden: 0, down: null };
const KEEP_COLOUR = [0.68, 0.68, 0.70, 1], REMOVE_COLOUR = [0.85, 0.12, 0.10, 1];

function renderShells(run) {
  const show = run.state === "waiting_shells";
  $("#shells-wrap").classList.toggle("hidden", !show);
  if (!show) { sh.runId = null; return; }
  if (sh.runId !== run.id) { sh.runId = run.id; loadShells(run); }
}
async function loadShells(run) {
  $("#sh-summary").textContent = "Loading the pieces…";
  $("#sh-list").innerHTML = "";
  const info = await act(() => get(`/api/runs/${encodeURIComponent(run.id)}/shells`));
  if (!info) { sh.runId = null; return; }
  sh.pieces = info.pieces; sh.hidden = info.hidden;
  sh.keep = new Set(info.pieces.filter((p) => p.kept).map((p) => p.id));
  $("#sh-threshold").value = +(info.min_face_frac * 100).toFixed(3);
  renderShellList();
  $("#shell-viewer").setAttribute("src", fileUrl(run, info.preview, Date.now()));
}
function renderShellList() {
  const fmtPct = (f) => (f >= 0.01 ? (f * 100).toFixed(1) : (f * 100).toFixed(3)) + "%";
  $("#sh-list").innerHTML = sh.pieces.map((p) => {
    const kept = sh.keep.has(p.id);
    return `<button class="sh-row${kept ? "" : " removed"}" data-piece="${p.id}"><span>${kept ? "Keep" : "Remove"} · piece ${p.id + 1}</span><span>${Number(p.faces).toLocaleString()} faces · ${fmtPct(p.frac)}</span></button>`;
  }).join("");
  $("#sh-summary").textContent = `Keeping ${sh.keep.size} of ${sh.pieces.length + sh.hidden} pieces.${sh.hidden ? ` ${sh.hidden} tiny pieces aren't listed and will be removed.` : ""}`;
  paintShells();
}
function paintShells() {
  const model = $("#shell-viewer").model;
  if (!model) return;
  for (const p of sh.pieces) {
    const m = model.materials.find((x) => x.name === `piece_${p.id}`);
    if (m) m.pbrMetallicRoughness.setBaseColorFactor(sh.keep.has(p.id) ? KEEP_COLOUR : REMOVE_COLOUR);
  }
}
function togglePiece(id) {
  if (sh.keep.has(id)) {
    if (sh.keep.size === 1) { toast("Keep at least one piece.", true); return; }
    sh.keep.delete(id);
  } else sh.keep.add(id);
  renderShellList();
}

function renderResult(run) {
  const done = run.state === "done" && run.files && run.files.model;
  $("#result-wrap").classList.toggle("hidden", !done);
  if (!done) return;
  const rel = state.view === "shape" ? run.files.shape : run.files.model;
  const src = fileUrl(run, rel, run.cast && run.cast.seed);
  const viewer = $("#viewer");
  if (viewer.getAttribute("src") !== src) viewer.setAttribute("src", src);
  $$(".seg").forEach((b) => b.classList.toggle("active", b.dataset.view === state.view));
  if (changed("facts", run.id + run.state)) $("#result-facts").innerHTML = factsHtml(run);
}

function factsHtml(run) {
  const c = run.cast || {};
  const t = c.times_s || {};
  const conceptSecs = ((run.concepts && run.concepts.rounds) || []).reduce((a, r) => a + ((r.times_s || {}).job_total || 0), 0);
  const out = [];
  if (conceptSecs) out.push(fact("Concepts", fmtSecs(conceptSecs)));
  if (t.job_total != null) out.push(fact("Cast", fmtSecs(t.job_total)));
  if (t.texture != null) out.push(fact("Texture stage", fmtSecs(t.texture)));
  const madeViews = Object.keys(run.views || {}).filter((v) => v !== "front");
  if (madeViews.length) out.push(fact("Extra views", madeViews.map((v) => VIEW_LABEL[v]).join(", ")));
  if (c.faces_model != null) out.push(fact("Faces", Number(c.faces_model).toLocaleString()));
  if (c.seed != null) out.push(fact("Seed", c.seed, false, "Seed"));
  if (run.picked_take != null) out.push(fact("Picked take", run.picked_take));
  if (c.peak_gpu_mib != null) out.push(fact("Peak GPU", `${Number(c.peak_gpu_mib).toLocaleString()} MiB`));
  if (run.prompt) out.push(fact("Style", styleName(run.style)));
  return out.join("");
}

/* ---------------- library ---------------- */
let searchTimer = null;
async function refreshLibrary(force = false) {
  if (!force && Date.now() - state.libLoadedAt < 3000) return;
  const q = $("#lib-search").value.trim();
  state.lib = await get(`/api/runs${q ? `?q=${encodeURIComponent(q)}` : ""}`);
  state.libLoadedAt = Date.now();
  $("#lib-count").textContent = `${state.lib.length} cast${state.lib.length === 1 ? "" : "s"}`;
  $("#lib-empty").classList.toggle("hidden", state.lib.length > 0 || !!q);
  if (!changed("lib", state.lib)) return;
  $("#lib-grid").innerHTML = state.lib.map((r) => {
    const img = r.preview
      ? `<img src="${fileUrl(r, r.preview, r.state)}" alt="" loading="lazy">`
      : `<span class="noimg">No image yet</span>`;
    return `<button class="card" data-run="${esc(r.id)}">
      <div class="card-img">${img}</div>
      <div class="card-body"><div class="card-title">${esc(runTitle(r))}</div>
      <div class="card-meta"><span>${esc([r.prompt ? styleName(r.style) : "Image", fmtDate(r.created)].join(" · "))}</span>${stateTag(r.state)}</div></div></button>`;
  }).join("");
}

async function openDetail(id) {
  const run = await act(() => get(`/api/runs/${encodeURIComponent(id)}`));
  if (!run) return;
  state.detailId = id;
  $("#detail-title").textContent = runTitle(run);
  setCopy("#detail-title-copy", run.prompt, "Prompt");
  $("#detail-meta").innerHTML = `${esc(styleName(run.style))} · ${esc(fmtDate(run.created))} · ${stateTag(run.state)}`;
  const vis = $("#detail-visual");
  if (run.files && run.files.model) {
    vis.innerHTML = `<model-viewer src="${fileUrl(run, run.files.model, run.cast && run.cast.seed)}" camera-controls auto-rotate
      shadow-intensity="1" environment-image="neutral" tone-mapping="neutral" interaction-prompt="none"></model-viewer>`;
  } else if (run.files && run.files.thumb) {
    vis.innerHTML = `<img src="${fileUrl(run, run.files.thumb, run.state)}" alt="">`;
  } else {
    vis.innerHTML = `<span class="hint">No model yet</span>`;
  }
  const facts = factsHtml(run);
  const prompt = run.concepts && run.concepts.full_prompt ? fact("Full concept prompt", run.concepts.full_prompt, true, "Full concept prompt") : "";
  $("#detail-facts").innerHTML = facts + prompt;
  const takes = (run.concepts && run.concepts.takes) || [];
  $("#detail-takes").innerHTML = takes.map((t) =>
    `<img src="${fileUrl(run, t.file)}" class="${t.take === run.picked_take ? "picked" : ""}" alt="Take ${t.take}" title="Take ${t.take}${t.take === run.picked_take ? " (picked)" : ""}">`).join("");
  $("#d-recast-same").disabled = !run.input || !run.cast;
  $("#d-recast-new").disabled = !run.input;
  $("#d-recast-same").dataset.seed = (run.cast && run.cast.seed) || "";
  $("#x-panel").classList.toggle("hidden", !(run.state === "done" && run.files && run.files.model));
  $("#s-panel").classList.toggle("hidden", !(run.files && (run.files.shape_clean || run.files.shape) && run.files.nobg && run.input));
  const settings = await act(() => get("/api/settings"));
  if (settings) $("#x-height").value = settings.export_height_mm;
  resetExport();
  $("#detail").classList.remove("hidden");
}

/* ---------------- export for 3D printing ---------------- */
function resetExport() {
  $("#x-results").classList.add("hidden");
  $("#x-actions").classList.add("hidden");
  $("#x-check").disabled = false;
  $("#x-check").textContent = "Check printability";
}
async function runPrintCheck() {
  const id = state.detailId;
  const height = Number($("#x-height").value);
  resetExport();
  $("#x-check").disabled = true;
  $("#x-check").textContent = "Checking…";
  const report = await act(() => get(`/api/runs/${encodeURIComponent(id)}/printcheck?height_mm=${encodeURIComponent(height)}`));
  $("#x-check").disabled = false;
  $("#x-check").textContent = "Check printability";
  if (!report || state.detailId !== id) return;
  const s = report.size_mm;
  $("#x-results").innerHTML =
    `<div class="pc-size">Printed size: ${s.width} × ${s.depth} × ${s.height} mm (width × depth × height)</div>` +
    report.checks.map((c) => `<div class="pc-row"><span class="pc-mark ${c.status}">${c.status === "pass" ? "✓" : "⚠"}</span>
      <div><div class="pc-name">${esc(c.name)}</div><div class="pc-detail">${esc(c.detail)}</div></div></div>`).join("");
  $("#x-results").classList.remove("hidden");
  $("#x-go").textContent = report.ok ? "Export" : "Export anyway";
  $("#x-actions").classList.remove("hidden");
}
async function runExport() {
  const id = state.detailId;
  $("#x-go").disabled = true;
  const r = await act(() => post(`/api/runs/${encodeURIComponent(id)}/export`, { format: $("#x-format").value, height_mm: Number($("#x-height").value) }));
  $("#x-go").disabled = false;
  if (!r) return;
  if (r.saved_to) toast(`Saved to ${r.saved_to}`);
  else if (r.cancelled) toast("Save cancelled. A copy is in this cast's exports folder.");
  else toast(`Saved in this cast's exports folder: ${r.name}`);
}
function closeDetail() { $("#detail").classList.add("hidden"); $("#detail-visual").innerHTML = ""; state.detailId = null; }

function confirmBox(text, fn) {
  $("#confirm-text").textContent = text;
  state.confirmFn = fn;
  $("#confirm").classList.remove("hidden");
}

/* ---------------- queue ---------------- */
async function refreshQueue() {
  const [q, runs] = await Promise.all([get("/api/queue"), get("/api/runs")]);
  $("#pause-btn").textContent = q.paused ? "Resume queue" : "Pause queue";
  const now = q.jobs.filter((j) => j.state === "running" || j.state === "gpu_busy");
  const next = q.jobs.filter((j) => j.state === "queued");
  const preparing = runs.filter((r) => r.state === "preparing");  // cutout being made on the CPU: no queue job
  const finished = finishedGroups(q.jobs, runs);
  const pick = runs.filter((r) => WAITING_FOR_YOU[r.state]);
  $("#queue-summary").textContent = `${next.length} queued${q.paused ? " · paused: nothing new starts until you resume" : ""}`;
  if (!changed("queue", [q, pick.map((r) => [r.id, r.state]), preparing.map((r) => r.id), finished.map((g) => g.runId),
    [...state.openGroups]])) return;
  $("#q-now").innerHTML = preparing.map(cutoutRow).join("") + now.map((j) => jobRow(j, "now")).join("");
  $("#q-next").innerHTML = next.map((j, i) => jobRow(j, "next", i, next.length)).join("");
  $("#q-done").innerHTML = finished.map(finishedRow).join("");
  $("#q-pick").innerHTML = pick.map((r) => `<div class="job"><span class="job-kind">${WAITING_FOR_YOU[r.state][0]}</span>
      <div class="job-main"><div class="job-label">${esc(runTitle(r))}</div><div class="job-sub">${esc(styleName(r.style))} · ${esc(fmtDate(r.created))}</div></div>
      <div class="job-actions"><button class="btn btn-sm btn-primary" data-open="${esc(r.id)}">${WAITING_FOR_YOU[r.state][1]}</button></div></div>`).join("");
}
/* A run whose cutout is being made (state "preparing") has no queue job, so without this row it would only show up
   under Finished, through its concepts job. */
function cutoutRow(r) {
  const sub = r.safe_mode ? "safe mode · makes the cutout (CPU) once the 3D models are out of memory" : "making the cutout (CPU)";
  return `<div class="job"><span class="job-kind">Cutout</span>
    <div class="job-main"><div class="job-label">${esc(runTitle(r))}${r.safe_mode ? ' <span class="tag tag-safe">Safe mode</span>' : ""}</div><div class="job-sub">${sub}</div></div>
    <div class="job-actions"><button class="link" data-open="${esc(r.id)}">Open</button></div></div>`;
}

/* Finished rows, newest first, at most FINISHED_ROWS. All jobs of a run that is done (has its model) fold into one
   row: its newest job, with the earlier ones (concept rounds, shape step, views, failed attempts) behind a toggle. */
const FINISHED_ROWS = 30;
function finishedGroups(jobs, runs) {
  const doneRuns = new Set(runs.filter((r) => r.state === "done").map((r) => r.id));
  const groups = [], byRun = {};
  for (const j of jobs.filter((x) => ["done", "failed", "cancelled"].includes(x.state)).reverse()) {
    if (!doneRuns.has(j.run_id)) { groups.push({ runId: null, head: j, earlier: [] }); continue; }
    if (byRun[j.run_id]) { byRun[j.run_id].earlier.push(j); continue; }
    groups.push(byRun[j.run_id] = { runId: j.run_id, head: j, earlier: [] });
  }
  return groups.slice(0, FINISHED_ROWS);
}
function finishedRow(g) {
  if (!g.earlier.length) return jobRow(g.head, "done");
  const open = state.openGroups.has(g.runId), n = g.earlier.length;
  const toggle = `<button class="link job-toggle" data-toggle="${esc(g.runId)}" aria-expanded="${open}">` +
    `${open ? "▾" : "▸"} ${n} earlier step${n === 1 ? "" : "s"}</button>`;
  const earlier = open ? `<div class="job-earlier">${g.earlier.map((j) => jobRow(j, "done")).join("")}</div>` : "";
  return `<div class="job-group">${jobRow(g.head, "done", 0, 0, toggle)}${earlier}</div>`;
}

function jobRow(j, where, i = 0, n = 0, extra = "") {
  const kind = j.kind === "concepts" ? "Concepts" : j.kind === "views" ? "Views" : "Cast";
  const sub = [];
  if (j.kind === "concepts") sub.push(`${(j.params.seeds || []).length} takes`);
  else if (j.kind === "views") sub.push(`${(j.params.tasks || []).length} image${(j.params.tasks || []).length === 1 ? "" : "s"}`);
  else sub.push([j.params.step, `seed ${j.params.seed}`].filter(Boolean).join(" · "));
  if (j.batch_id) sub.push(`batch ${j.batch_id}${j.params.auto_pick ? " (auto-pick)" : ""}`);
  if (where === "now") sub.push(j.state === "gpu_busy" ? `waiting: GPU ${j.gpu_reason}` : stageText(j));
  if (j.state === "failed") sub.push(`${j.superseded ? "failed, retried in safe mode" : "failed"}: ${(j.error || "").split("\n")[0]}`);
  if (j.state === "cancelled") sub.push("cancelled");
  if (j.state === "done" && j.finished) sub.push(`finished ${fmtDate(j.finished)}`);
  const acts = extra ? [extra] : [];
  if (where === "next") {
    acts.push(`<button class="btn btn-sm" data-move="${j.id}" data-to="${i - 1}" ${i === 0 ? "disabled" : ""} title="Move up">↑</button>`);
    acts.push(`<button class="btn btn-sm" data-move="${j.id}" data-to="${i + 1}" ${i === n - 1 ? "disabled" : ""} title="Move down">↓</button>`);
  }
  if (where !== "done") acts.push(`<button class="btn btn-sm" data-cancel="${j.id}">Cancel</button>`);
  if ((j.state === "failed" || j.state === "cancelled") && !j.superseded) acts.push(`<button class="btn btn-sm" data-retry="${j.id}">Retry</button>`);
  acts.push(`<button class="link" data-open="${esc(j.run_id)}">Open</button>`);
  const safeTag = j.params.safe_mode ? ' <span class="tag tag-safe">Safe mode</span>' : "";
  return `<div class="job"><span class="job-kind">${kind}</span>
    <div class="job-main"><div class="job-label">${esc(j.label || "(untitled)")}${safeTag}</div><div class="job-sub">${esc(sub.join(" · "))}</div></div>
    <div class="job-actions">${acts.join("")}</div></div>`;
}

/* ---------------- events ---------------- */
function bind() {
  bindChoices();
  bindSettings();
  bindSetup();
  $("#run-retry").addEventListener("click", () => retryRun(false));
  $("#run-retry-safe").addEventListener("click", () => retryRun(true));
  $("#run-open-memory").addEventListener("click", openMemorySettings);
  $("#run-report").addEventListener("click", () => act(() => post(`/api/runs/${encodeURIComponent(state.current)}/report/reveal`)));
  // The invite opens in the default browser through the server (caster/service.py open_invite), never in this window.
  $("#run-invite").addEventListener("click", (e) => { e.preventDefault(); act(() => post("/api/open-invite"), "Opened in your browser"); });
  $("#views-error-dismiss").addEventListener("click", async () => {
    if (await act(() => post(`/api/runs/${encodeURIComponent(state.current)}/views-error/dismiss`))) refreshRun();
  });
  $$(".tab").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
  $("#style-chips").addEventListener("click", (e) => {
    const b = e.target.closest(".chip"); if (!b) return;
    state.style = b.dataset.style; renderStyles(); updateTokens();
    rememberChoice("create", "style", state.style);
  });
  $("#prompt").addEventListener("input", updateTokens);
  $("#prompt").addEventListener("scroll", syncMarks);
  new ResizeObserver(syncMarks).observe($("#prompt"));  // resizing can add or remove the scrollbar
  $("#opt-weighting").addEventListener("change", updateTokens);
  addWeightingHelp();
  $("#draw-btn").addEventListener("click", draw);
  $("#prompt").addEventListener("keydown", (e) => { if (e.key === "Enter" && e.ctrlKey) { e.preventDefault(); draw(); } });

  const dz = $("#dropzone");
  $("#file-input").addEventListener("change", (e) => { upload(e.target.files[0]); e.target.value = ""; });
  ["dragenter", "dragover"].forEach((ev) => document.addEventListener(ev, (e) => {
    e.preventDefault();  // stop the window from navigating to a dropped file
    if (state.tab === "create") dz.classList.add("over");
  }));
  ["dragleave", "drop"].forEach((ev) => document.addEventListener(ev, (e) => {
    e.preventDefault();
    if (ev === "dragleave" && e.relatedTarget) return;
    dz.classList.remove("over");
  }));
  document.addEventListener("drop", (e) => {
    const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    if (!f) return;
    if (!/^image\/(png|jpeg|webp)$/.test(f.type)) { toast("Drop a PNG, JPG or WebP image.", true); return; }
    upload(f);
  });

  $("#concepts").addEventListener("click", (e) => {
    const b = e.target.closest(".take"); if (!b) return;
    state.selectedTake = Number(b.dataset.take); refreshRun();
  });
  $("#cast-btn").addEventListener("click", () => act(() => post(`/api/runs/${encodeURIComponent(state.current)}/pick`, { take: state.selectedTake, options: castOptions() }))
    .then(refreshRun));

  $$('input[data-sub]').forEach((box) => box.addEventListener("change", () => $(`#${box.dataset.sub}`).classList.toggle("hidden", !box.checked)));
  const grid = $("#views-grid");
  const runPath = () => `/api/runs/${encodeURIComponent(state.current)}`;
  grid.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-act]"); if (!b) return;
    const name = b.closest(".view-card").dataset.view;
    if (b.dataset.act === "upload") { viewsPanel.uploadFor = name; $("#view-file").click(); return; }
    if (b.dataset.act === "redo") await act(() => post(`${runPath()}/views/make`, { views: [name] }), `Remaking the ${VIEW_LABEL[name].toLowerCase()} view.`);
    if (b.dataset.act === "solid") await act(() => post(`${runPath()}/views/${name}/solid`), `Making the glass solid in the ${VIEW_LABEL[name].toLowerCase()} view.`);
    if (b.dataset.act === "light") await act(() => post(`${runPath()}/views/${name}/light`, { on: true }), `Matched the ${VIEW_LABEL[name].toLowerCase()} view to the front's light.`);
    if (b.dataset.act === "unlight") await act(() => post(`${runPath()}/views/${name}/light`, { on: false }), `Put the ${VIEW_LABEL[name].toLowerCase()} view's own image back.`);
    if (b.dataset.act === "clear") await act(() => api("DELETE", `${runPath()}/views/${name}`));
    refreshRun();
  });
  $("#view-file").addEventListener("change", (e) => { uploadView(viewsPanel.uploadFor, e.target.files[0]); e.target.value = ""; });
  ["dragover", "dragenter"].forEach((ev) => grid.addEventListener(ev, (e) => {
    const c = e.target.closest(".view-card[data-view]"); if (!c) return;
    e.preventDefault(); e.stopPropagation(); c.classList.add("over");
  }));
  grid.addEventListener("dragleave", (e) => { const c = e.target.closest(".view-card"); if (c) c.classList.remove("over"); });
  grid.addEventListener("drop", (e) => {
    const c = e.target.closest(".view-card[data-view]"); if (!c) return;
    e.preventDefault(); e.stopPropagation();
    c.classList.remove("over");
    $("#dropzone").classList.remove("over");
    uploadView(c.dataset.view, e.dataTransfer.files[0]);
  });
  $("#views-make").addEventListener("click", async () => { await act(() => post(`${runPath()}/views/make`, {})); refreshRun(); });
  $("#views-go").addEventListener("click", async () => { await act(() => api("POST", `${runPath()}/views/continue`)); refreshRun(); });

  const canvas = cutCanvas();
  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    const stage = $("#cut-stage"), r = stage.getBoundingClientRect();
    zoomCut(e.deltaY < 0 ? 1.25 : 0.8, e.clientX - r.left - stage.clientLeft, e.clientY - r.top - stage.clientTop);
    moveCutRing(e);
  }, { passive: false });
  canvas.addEventListener("contextmenu", (e) => e.preventDefault());
  $("#cut-zoom-in").addEventListener("click", () => zoomCut(1.5));
  $("#cut-zoom-out").addEventListener("click", () => zoomCut(1 / 1.5));
  $("#cut-zoom-fit").addEventListener("click", resetCutView);
  document.addEventListener("keydown", (e) => {
    if (e.code !== "Space" || !cutReviewOpen() || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) && e.target.type !== "range" && e.target.type !== "checkbox") return;
    e.preventDefault();  // no page scroll, and no pressing whichever button has focus
    if (!e.repeat) setCutSpace(true);
  });
  document.addEventListener("keyup", (e) => { if (e.code === "Space" && cutView.space) { e.preventDefault(); setCutSpace(false); } });
  window.addEventListener("blur", () => setCutSpace(false));
  window.addEventListener("resize", () => { if (cutReviewOpen()) applyCutView(); });

  canvas.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    canvas.setPointerCapture(e.pointerId);
    if (cutView.space || e.button === 1 || e.button === 2) {
      cutView.pan = { x: e.clientX, y: e.clientY };
      $("#cut-stage").classList.add("panning");
      $("#cut-ring").classList.add("hidden");
      return;
    }
    const ctx = canvas.getContext("2d");
    cut.undo.push(ctx.getImageData(0, 0, canvas.width, canvas.height));
    if (cut.undo.length > 12) cut.undo.shift();
    cut.drawing = true; cut.edited = true; cut.last = cutPoint(e);
    cutStroke(cut.last, cut.last);
    updateCutButtons();
  });
  canvas.addEventListener("pointermove", (e) => {
    if (cutView.pan) {
      cutView.x += e.clientX - cutView.pan.x;
      cutView.y += e.clientY - cutView.pan.y;
      cutView.pan = { x: e.clientX, y: e.clientY };
      applyCutView();
      return;
    }
    if (!cutView.space) moveCutRing(e);
    if (!cut.drawing) return;
    const p = cutPoint(e);
    cutStroke(cut.last, p);
    cut.last = p;
  });
  ["pointerup", "pointercancel"].forEach((ev) => canvas.addEventListener(ev, () => {
    cut.drawing = false;
    cutView.pan = null;
    $("#cut-stage").classList.remove("panning");
  }));
  canvas.addEventListener("pointerleave", () => $("#cut-ring").classList.add("hidden"));
  $$(".cut-mode").forEach((b) => b.addEventListener("click", () => {
    cut.mode = b.dataset.mode;
    $$(".cut-mode").forEach((x) => x.classList.toggle("active", x === b));
  }));
  $("#cut-magenta").addEventListener("change", (e) => {
    $("#cut-stage").classList.toggle("magenta", e.target.checked);
    $("#cut-stage").classList.toggle("checker", !e.target.checked);
  });
  $("#cut-undo").addEventListener("click", () => {
    const snap = cut.undo.pop();
    if (snap) canvas.getContext("2d").putImageData(snap, 0, 0);
    if (!cut.undo.length) cut.edited = false;
    updateCutButtons();
  });
  $("#cut-reset").addEventListener("click", () => {
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(cut.first, 0, 0);
    cut.undo = []; cut.edited = false;
    updateCutButtons();
  });
  $("#cut-go").addEventListener("click", submitCutout);

  const shellViewer = $("#shell-viewer");
  shellViewer.addEventListener("load", paintShells);
  shellViewer.addEventListener("pointerdown", (e) => { sh.down = [e.clientX, e.clientY]; });
  shellViewer.addEventListener("click", (e) => {
    if (!sh.down || Math.hypot(e.clientX - sh.down[0], e.clientY - sh.down[1]) > 5) return;  // that was a drag to orbit
    const hit = shellViewer.materialFromPoint(e.clientX, e.clientY);
    const m = hit && /^piece_(\d+)$/.exec(hit.name || "");
    if (m) togglePiece(Number(m[1]));
  });
  $("#sh-list").addEventListener("click", (e) => { const b = e.target.closest(".sh-row"); if (b) togglePiece(Number(b.dataset.piece)); });
  $("#sh-threshold").addEventListener("input", (e) => {
    const limit = Number(e.target.value) / 100;
    if (Number.isNaN(limit) || !sh.pieces.length) return;
    sh.keep = new Set(sh.pieces.filter((p, i) => i === 0 || p.frac >= limit).map((p) => p.id));
    renderShellList();
  });
  $("#sh-go").addEventListener("click", async () => {
    const id = state.current;
    $("#sh-go").disabled = true;
    const ok = await act(() => post(`/api/runs/${encodeURIComponent(id)}/shells`, { keep: [...sh.keep] }));
    $("#sh-go").disabled = false;
    if (ok) await refreshRun();
  });
  $("#redraw-btn").addEventListener("click", () => act(() => post(`/api/runs/${encodeURIComponent(state.current)}/redraw`)).then(refreshRun));
  $("#cancel-job").addEventListener("click", (e) => act(() => post(`/api/jobs/${e.target.dataset.job}/cancel`)).then(refreshRun));
  $$(".seg").forEach((b) => b.addEventListener("click", () => { state.view = b.dataset.view; refreshRun(); }));
  $("#open-folder").addEventListener("click", () => act(() => post(`/api/runs/${encodeURIComponent(state.current)}/open-folder`)));
  $("#recast-btn").addEventListener("click", async () => {
    const r = await act(() => post(`/api/runs/${encodeURIComponent(state.current)}/recast`, { options: castOptions() }), "Re-casting as a new library entry. The original stays.");
    if (r) setCurrent(r.id);
  });
  $("#new-btn").addEventListener("click", () => { setCurrent(null); $("#prompt").focus(); });

  $("#gpu-continue").addEventListener("click", () => act(() => post(`/api/jobs/${$("#gpu-banner").dataset.job}/gpu-continue`)));
  $("#gpu-cancel").addEventListener("click", () => act(() => post(`/api/jobs/${$("#gpu-banner").dataset.job}/cancel`)));

  $("#lib-search").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(() => refreshLibrary(true), 250); });
  $("#lib-grid").addEventListener("click", (e) => { const c = e.target.closest(".card"); if (c) openDetail(c.dataset.run); });
  $("#detail-close").addEventListener("click", closeDetail);
  $("#detail").addEventListener("click", (e) => { if (e.target.id === "detail") closeDetail(); });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (!$("#confirm").classList.contains("hidden")) $("#confirm").classList.add("hidden");
    else if (!$("#detail").classList.contains("hidden")) closeDetail();
  });
  $("#d-open-create").addEventListener("click", () => { const id = state.detailId; closeDetail(); setCurrent(id); showTab("create"); });
  const recast = async (body) => {
    const r = await act(() => post(`/api/runs/${encodeURIComponent(state.detailId)}/recast`, { ...body, options: castOptions() }), "Re-cast queued as a new library entry.");
    if (r) { closeDetail(); setCurrent(r.id); showTab("create"); }
  };
  $("#d-recast-same").addEventListener("click", (e) => recast({ seed: Number(e.target.dataset.seed) }));
  $("#d-recast-new").addEventListener("click", () => recast({}));
  $("#d-folder").addEventListener("click", () => act(() => post(`/api/runs/${encodeURIComponent(state.detailId)}/open-folder`)));
  $("#x-check").addEventListener("click", runPrintCheck);
  $("#x-go").addEventListener("click", runExport);
  $("#x-height").addEventListener("input", resetExport);  // a result is only valid for the height it was checked at
  const exportShape = async (format) => {
    const r = await act(() => post(`/api/runs/${encodeURIComponent(state.detailId)}/shape-export`, { format }));
    if (!r) return;
    if (r.saved_to) toast(`Saved to ${r.saved_to}`);
    else if (r.cancelled) toast("Save cancelled. A copy is in this cast's exports folder.");
    else toast(`Saved in this cast's exports folder: ${r.name}`);
  };
  $("#s-glb").addEventListener("click", () => exportShape("glb"));
  $("#s-obj").addEventListener("click", () => exportShape("shape_obj"));
  $("#s-import").addEventListener("click", () => $("#s-file").click());
  $("#s-file").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    e.target.value = "";
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file, file.name);
    toast("Importing the shape…");
    const r = await act(() => api("POST", `/api/runs/${encodeURIComponent(state.detailId)}/shape-import`, fd), "Imported as a new Library entry. Painting starts when the GPU is free.");
    if (r) { closeDetail(); setCurrent(r.id); showTab("create"); }
  });
  $("#d-delete").addEventListener("click", () => {
    const id = state.detailId;
    confirmBox("Move this cast to the Recycle Bin? You can restore it from there.", async () => {
      const ok = await act(() => api("DELETE", `/api/runs/${encodeURIComponent(id)}`), "Moved to the Recycle Bin.");
      if (ok) { closeDetail(); if (state.current === id) setCurrent(null); refreshLibrary(true); }
    });
  });
  $("#confirm-no").addEventListener("click", () => $("#confirm").classList.add("hidden"));
  $("#confirm-yes").addEventListener("click", () => { $("#confirm").classList.add("hidden"); const fn = state.confirmFn; state.confirmFn = null; if (fn) fn(); });

  $("#batch-add").addEventListener("click", async () => {
    const prompts = $("#batch-prompts").value.split("\n").map((s) => s.trim()).filter(Boolean);
    if (!prompts.length) { toast("Add at least one prompt, one per line.", true); return; }
    const auto = $("#batch-auto").checked;
    const r = await act(() => post("/api/batches", { prompts, style: $("#batch-style").value, auto_pick: auto, options: castOptions("batch") }),
      `Added ${prompts.length} prompt${prompts.length === 1 ? "" : "s"} to the queue.`);
    if (r) { $("#batch-prompts").value = ""; updateBatchHint(); updateBatchCounts(); refreshQueue(); }
  });
  $("#batch-prompts").addEventListener("input", updateBatchHint);
  $("#batch-prompts").addEventListener("input", updateBatchCounts);
  $("#batch-style").addEventListener("change", updateBatchCounts);
  $("#batch-weighting").addEventListener("change", updateBatchCounts);
  ["#batch-extra-views", "#batch-two-views", "#batch-solid"].forEach((s) => $(s).addEventListener("change", updateBatchHint));
  $("#batch-auto").addEventListener("change", (e) => {
    ["#batch-review-cutout", "#batch-review-shells", "#batch-review-views"].forEach((s) => { $(s).disabled = e.target.checked; if (e.target.checked) $(s).checked = false; });
    updateBatchHint();
  });
  $("#pause-btn").addEventListener("click", async () => {
    const paused = state.status && state.status.paused;
    await act(() => post(paused ? "/api/queue/resume" : "/api/queue/pause"));
    await pollStatus(); refreshQueue();
  });
  $("#screen-queue").addEventListener("click", async (e) => {
    const t = e.target;
    if (t.dataset.cancel) await act(() => post(`/api/jobs/${t.dataset.cancel}/cancel`));
    else if (t.dataset.retry) await act(() => post(`/api/jobs/${t.dataset.retry}/retry`));
    else if (t.dataset.move) await act(() => post(`/api/jobs/${t.dataset.move}/move`, { index: Number(t.dataset.to) }));
    else if (t.dataset.open) { setCurrent(t.dataset.open); showTab("create"); return; }
    else if (t.dataset.toggle) {
      const id = t.dataset.toggle;
      if (state.openGroups.has(id)) state.openGroups.delete(id); else state.openGroups.add(id);
    }
    else return;
    refreshQueue();
  });
}

function updateBatchHint() {
  const n = $("#batch-prompts").value.split("\n").filter((s) => s.trim()).length;
  const e = (state.info && state.info.estimates_s) || {};
  const per = ((e.concepts || {}).per_take || 9) * 4 + ((e.concepts || {}).framing || 6);
  const baseCast = ["remove_background", "shape", "face_reduce", "texture"].reduce((a, k) => a + ((e.cast || {})[k] || 0), 0);
  const two = $("#batch-two-views").checked;
  const cast = $("#batch-extra-views").checked ? (two ? 22 : 28) * 60 + ($("#batch-solid").checked ? (two ? 1 : 2) * 325 : 0) : baseCast;
  $("#batch-hint").textContent = !n ? "" : $("#batch-auto").checked
    ? `${n} prompt${n === 1 ? "" : "s"}: roughly ${fmtSecs(n * (per + cast) + 80)} in total on this laptop (estimate from measured stage times).`
    : `${n} prompt${n === 1 ? "" : "s"}: concepts take roughly ${fmtSecs(n * per + 30)}; each cast you pick adds about ${fmtSecs(cast)}.`;
}

/* ---------------- window chrome (desktop window only) ----------------
   The desktop window has no visible frame. caster/app.py passes WindowControls as pywebview's js_api; in --browser
   and --headless there is no window.pywebview, so the buttons and resize edges stay hidden. */
function casterWindowState(s) {
  const max = s === "maximized";
  document.body.classList.toggle("maximized", max);
  const b = $('[data-win="maximize"]');
  b.title = max ? "Restore" : "Maximize";
  b.setAttribute("aria-label", b.title);
}
window.casterWindowState = casterWindowState;  // app.py calls this on maximize / restore (also Win+Up, snapping)

function initWindowChrome() {
  const api = window.pywebview && window.pywebview.api;
  if (!api || !api.toggle_maximize || document.body.classList.contains("desktop")) return;
  document.body.classList.add("desktop");
  $("#win-controls").classList.remove("hidden");
  $(".rz-edges").classList.remove("hidden");
  casterWindowState("normal");
  api.state().then(casterWindowState).catch(() => {});

  $("#win-controls").addEventListener("click", (e) => {
    const b = e.target.closest("[data-win]"); if (!b) return;
    if (b.dataset.win === "minimize") api.minimize();
    else if (b.dataset.win === "maximize") api.toggle_maximize();
    else if (b.dataset.win === "close") api.close();
  });

  // Resize: hand the press to Windows' own sizing loop (it enforces the minimum size).
  $$(".rz").forEach((el) => el.addEventListener("mousedown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    api.start_resize(el.dataset.edge);
  }));

  const isDragArea = (el) => el && el.hasAttribute && el.hasAttribute("data-drag");
  $(".topbar").addEventListener("dblclick", (e) => { if (isDragArea(e.target)) api.toggle_maximize(); });

  // Drag: once the mouse has moved 4 px with the button held on an empty part of the top bar, hand the press to
  // Windows' own move loop. That gives snapping, and restoring a maximized window under the cursor. Waiting for
  // movement first keeps plain clicks and double-clicks on the top bar working.
  let press = null;
  $(".topbar").addEventListener("mousedown", (e) => {
    press = e.button === 0 && isDragArea(e.target) ? { x: e.screenX, y: e.screenY } : null;
  });
  window.addEventListener("mousemove", (e) => {
    if (!press) return;
    if (!(e.buttons & 1)) { press = null; return; }  // released somewhere the page didn't see
    if (Math.hypot(e.screenX - press.x, e.screenY - press.y) < 4) return;
    press = null;
    api.start_move();
  });
  window.addEventListener("mouseup", () => { press = null; });
}
window.addEventListener("pywebviewready", initWindowChrome);
if (window.pywebview && window.pywebview.api) initWindowChrome();  // in case the event fired before this script ran

/* ---------------- main loop ---------------- */
async function tick() {
  try {
    await pollStatus();
    if (state.setupOpen) await refreshSetup();  // the first-run screen covers the tabs: nothing under it is refreshed
    else if (state.tab === "create") await refreshRun();
    else if (state.tab === "library") await refreshLibrary();
    else if (state.tab === "queue") await refreshQueue();
    else if (state.tab === "settings") await refreshSettings();
  } catch (e) {
    const pill = $("#status-pill");
    pill.className = "pill bad";
    $(".pill-text", pill).textContent = "Can't reach Caster.Ink's local server";
  } finally {
    setTimeout(tick, 1000);
  }
}

async function init() {
  bind();
  try {
    state.info = await get("/api/info");
    $("#fake-badge").classList.toggle("hidden", !state.info.fake);
    try { await refreshSetup(); }  // shows the first-run screen when a model is missing
    catch (e) { console.warn("first-run check:", e.message); }  // the website demo's tapes have no such answer
    state.styles = (await get("/api/styles")).styles;
    try { applyChoices((await get("/api/settings")).choices); }
    catch (e) { toast(`Couldn't load your remembered choices: ${e.message}`, true); }  // the defaults still work
    renderStyles();
    updateTokens();
    const s = await get("/api/status");
    if (s.current) state.current = s.current.run_id;
  } catch (e) { toast(`Starting up: ${e.message}`, true); }
  tick();
}
init();
