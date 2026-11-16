/* Caster.Ink website demo, page side. scripts/build-demo.mjs puts this script where index.html had app.js.

   - On a phone-sized screen: shows the finished models to spin, plus a note to try the full demo on a computer.
     The app and the pretend server aren't started at all.
   - Otherwise: starts the pretend server (sw.js), adds the demo bar (workflow picker, prepared-input buttons),
     loads the app's own app.js, saves exports as real downloads, and runs the tour (hint box) from tours.json. */
"use strict";

(function () {
  const VERSION = "__DEMO_VERSION__";  // stamped by build-demo.mjs, the same value as in sw.js
  // Compressed models need the meshopt decoder. model-viewer reads this when each element is created, and this
  // script runs before the model-viewer module, so it applies to every model on the page.
  self.ModelViewerElement = { meshoptDecoderLocation: "/demo/meshopt_decoder.js" };

  const params = new URLSearchParams(location.search);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const appToast = (msg, bad) => (typeof window.toast === "function" ? window.toast(msg, bad) : alert(msg));

  /* ---------------- phone fallback ---------------- */

  async function phoneFallback() {
    document.body.classList.add("demo-phone");
    const box = document.createElement("main");
    box.className = "demo-phone-box";
    box.innerHTML = `
      <h1>Caster.Ink</h1>
      <p class="demo-phone-note">The full demo is made for a computer screen. Here are finished models to spin
        with your finger. Try the full demo on a computer to click through how they're made.</p>
      <div class="demo-phone-list"></div>
      <a class="demo-back" href="/" target="_top">Back to caster.ink</a>`;
    document.body.prepend(box);
    const list = box.querySelector(".demo-phone-list");
    try {
      const index = await (await fetch("/demo/tapes/index.json")).json();
      const seen = new Set();  // by file name, which is the model's hash: the same model in two tapes shows once
      for (const t of index) {
        const key = t.model && t.model.split("/").pop();
        if (!t.model || t.mode === "roam" || seen.has(key)) continue;
        seen.add(key);
        list.insertAdjacentHTML("beforeend", `<figure>
          <model-viewer src="/demo/${esc(t.model)}" camera-controls touch-action="pan-y" auto-rotate
            alt="${esc(t.modelTitle)}"></model-viewer><figcaption>${esc(t.modelTitle)}</figcaption></figure>`);
      }
    } catch (e) {
      list.textContent = `The models couldn't load: ${e.message}`;
    }
  }

  /* ---------------- demo bar ---------------- */

  const bar = document.createElement("div");
  bar.className = "demo-bar";
  bar.setAttribute("role", "note");
  bar.innerHTML = `
    <span class="demo-tag">Demo</span>
    <label class="demo-pick-label hidden">Workflow <select class="demo-pick"></select></label>
    <span class="demo-text">Everything here is pre-made, nothing runs on your computer.</span>
    <span class="demo-real hidden"></span>
    <span class="demo-inputs"></span>
    <button type="button" class="demo-hints hidden">Show hints</button>
    <a class="demo-back" href="/" target="_top">Back to caster.ink</a>`;

  const fail = (msg) => { bar.classList.add("demo-bad"); bar.querySelector(".demo-text").textContent = msg; };

  function ask(worker, message) {
    return new Promise((resolve, reject) => {
      const ch = new MessageChannel();
      ch.port1.onmessage = (e) => (e.data.ok ? resolve(e.data.info) : reject(new Error(e.data.error)));
      worker.postMessage(message, [ch.port2]);
    });
  }

  function inputButton(label, onClick) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "demo-fill";
    b.textContent = label;
    b.addEventListener("click", () => onClick().catch((e) => appToast(`Demo: ${e.message}`, true)));
    bar.querySelector(".demo-inputs").append(b);
  }

  /** Puts a prepared file into one of the app's own file inputs, as if the visitor had chosen it. */
  async function giveFile(tapeId, upload) {
    const r = await fetch(`/demo/tapes/${encodeURIComponent(tapeId)}/${upload.file}`);
    if (!r.ok) throw new Error("the prepared file is missing");
    const blob = await r.blob();
    const file = new File([blob], upload.name, { type: blob.type || "application/octet-stream" });
    const inputId = { image: "file-input", shape: "s-file", view: "view-file" }[upload.target];
    if (upload.target === "view") {
      // app.js keeps which view slot the next file is for in viewsPanel.uploadFor
      const view = upload.path.split("/").pop();
      if (typeof viewsPanel !== "undefined") viewsPanel.uploadFor = view;  // eslint-disable-line no-undef
    }
    if (upload.target === "shape" && !document.querySelector("#detail:not(.hidden)")) {
      throw new Error("open the cast in the Library first, then use this button.");
    }
    const input = document.getElementById(inputId);
    const dt = new DataTransfer();
    dt.items.add(file);
    input.files = dt.files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function setupBar(info) {
    const pick = bar.querySelector(".demo-pick");
    pick.innerHTML = info.tapes.map((t) => `<option value="${esc(t.id)}"${t.id === info.id ? " selected" : ""}>${esc(t.title)}</option>`).join("");
    if (info.tapes.length > 1) bar.querySelector(".demo-pick-label").classList.remove("hidden");
    pick.addEventListener("change", () => {
      const next = new URLSearchParams(location.search);
      next.set("tape", pick.value);
      location.search = next.toString();  // a fresh page: the pretend server starts that workflow from its beginning
    });

    if (info.realTime) {
      const real = bar.querySelector(".demo-real");
      real.textContent = info.mode === "roam" ? info.realTime : `Waits are shortened. Real time: ${info.realTime}.`;
      real.classList.remove("hidden");
    }
    if (info.prompt) {
      inputButton("Use the prepared prompt", async () => {
        const box = document.getElementById("prompt");
        box.value = info.prompt;
        box.dispatchEvent(new Event("input", { bubbles: true }));
        const style = document.querySelector(`#style-chips [data-style="${CSS.escape(info.style || "")}"]`);
        if (style) style.click();
        box.focus();
      });
    }
    if (info.batch) {
      inputButton("Use the prepared prompts", async () => {
        document.querySelector('.tab[data-tab="queue"]').click();
        const box = document.getElementById("batch-prompts");
        box.value = info.batch.prompts.join("\n");
        box.dispatchEvent(new Event("input", { bubbles: true }));
        const style = document.getElementById("batch-style");
        style.value = info.batch.style;
        style.dispatchEvent(new Event("change", { bubbles: true }));
        const auto = document.getElementById("batch-auto");
        if (auto.checked !== Boolean(info.batch.auto_pick)) auto.click();
      });
    }
    for (const u of info.uploads) inputButton(u.label, () => giveFile(info.id, u));
  }

  /* ---------------- downloads ---------------- */

  async function download(url, name) {
    const r = await fetch(url);
    if (!r.ok) { appToast("Demo: this file wasn't recorded, so it can't be downloaded.", true); return; }
    const href = URL.createObjectURL(await r.blob());
    const a = document.createElement("a");
    a.href = href;
    a.download = name;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(href), 60000);
  }

  /* ---------------- tour (hint box) ----------------
     tours.json: { "<tape id>": [ { "target": "<CSS selector>", "text": "...", "next": <when to go on> } ] }
     "next" is "click" (the visitor clicks the target), "button" (the visitor presses Next in the box),
     or { "exists": "<CSS selector>" } (something appears, for example the concepts after drawing). */

  const visible = (el) => el && el.getClientRects().length > 0 && getComputedStyle(el).visibility !== "hidden";
  const firstVisible = (sel) => [...document.querySelectorAll(sel)].find(visible) || null;

  function startTour(rawSteps, info) {
    if (!rawSteps || !rawSteps.length) return;
    // {take} and {run} stand for this recording's values (the take that was cast, the cast sent to Blender).
    const fill = (s) => (typeof s === "string" ? s.replace(/\{(take|run)\}/g, (_, k) => info.fill[k]) : s);
    const steps = rawSteps.map((st) => ({
      ...st, target: fill(st.target), text: fill(st.text),
      next: st.next && st.next.exists ? { ...st.next, exists: fill(st.next.exists) } : st.next,
    }));
    let i = 0, closed = false, lit = null;
    const box = document.createElement("div");
    box.className = "demo-tip";
    box.setAttribute("role", "status");
    document.body.append(box);
    const hintsBtn = bar.querySelector(".demo-hints");

    function render() {
      const step = steps[i];
      const last = i === steps.length - 1;
      const roam = info.tapes.find((t) => t.mode === "roam");
      box.innerHTML = `
        <div class="demo-tip-head"><span>Step ${i + 1} of ${steps.length}</span>
          <button type="button" class="demo-tip-close" aria-label="Close the hints">×</button></div>
        <div class="demo-tip-text">${step.text}</div>
        <div class="demo-tip-foot">
          ${step.next === "button" && !last ? `<button type="button" class="demo-tip-next">Next</button>` : ""}
          ${last && roam && roam.id !== info.id ? `<a class="demo-tip-roam" href="?tape=${esc(roam.id)}">${esc(roam.title)}</a>` : ""}
        </div>`;
      box.querySelector(".demo-tip-close").addEventListener("click", () => {
        closed = true; box.classList.add("hidden"); hintsBtn.classList.remove("hidden"); place();
      });
      const nextBtn = box.querySelector(".demo-tip-next");
      if (nextBtn) nextBtn.addEventListener("click", advance);
      place();
    }
    let shownAt = Date.now();
    function advance() { if (i < steps.length - 1) { i += 1; shownAt = Date.now(); render(); } }

    function place() {
      if (lit) { lit.classList.remove("demo-target"); lit = null; }
      if (closed) return;
      const step = steps[i];
      const target = step.target ? firstVisible(step.target) : null;
      if (target) { target.classList.add("demo-target"); lit = target; }
      const r = target ? target.getBoundingClientRect() : null;
      const w = box.offsetWidth, h = box.offsetHeight, m = 12;
      let x = window.innerWidth - w - 20, y = window.innerHeight - h - 20;  // no target: bottom right
      if (r) {
        x = Math.min(Math.max(m, r.left), window.innerWidth - w - m);
        y = r.bottom + m + h < window.innerHeight ? r.bottom + m : Math.max(m, r.top - h - m);
      }
      box.style.left = `${Math.round(x)}px`;
      box.style.top = `${Math.round(y)}px`;
    }

    hintsBtn.addEventListener("click", () => { closed = false; box.classList.remove("hidden"); hintsBtn.classList.add("hidden"); render(); });
    document.addEventListener("click", (e) => {
      const step = steps[i];
      if (!closed && step.next === "click" && step.target && e.target.closest && e.target.closest(step.target)) setTimeout(advance, 50);
    }, true);
    setInterval(() => {
      const step = steps[i];
      // "minMs": the step stays at least this long, so a check can't match what was on screen before the change.
      const settled = Date.now() - shownAt >= (step.next && step.next.minMs ? step.next.minMs : 0);
      if (step.next && step.next.exists && settled && firstVisible(step.next.exists)) advance();
      place();
    }, 300);
    window.addEventListener("resize", place);
    render();
  }

  /* ---------------- start ---------------- */

  async function start() {
    if (!("serviceWorker" in navigator)) return fail("This demo needs a browser that supports Service Workers.");
    // A new build has a new worker URL, so the browser installs it even if an older demo was seen before.
    await navigator.serviceWorker.register(`/demo/sw.js?v=${VERSION}`, { scope: "/demo/" });
    const reg = await navigator.serviceWorker.ready;
    if (!navigator.serviceWorker.controller) {  // first visit: wait until the worker takes over this page
      await new Promise((ok) => navigator.serviceWorker.addEventListener("controllerchange", ok, { once: true }));
    }
    navigator.serviceWorker.addEventListener("message", (e) => {
      if (e.data && e.data.type === "download") download(e.data.url, e.data.name);
    });
    const info = await ask(reg.active, { type: "start", tape: params.get("tape") });
    if (info.version !== VERSION) {
      // An older worker answered. The new one takes over on the next load; reload once (not in a loop).
      let tried = false;
      try { tried = sessionStorage.getItem("demo-reload") === VERSION; sessionStorage.setItem("demo-reload", VERSION); } catch { /* private mode */ }
      if (!tried) { location.reload(); return; }
      return fail("The demo was updated. Please reload the page.");
    }
    setupBar(info);

    let tours = {};
    try { tours = await (await fetch("/demo/tours.json")).json(); } catch { /* no tours: the demo still works */ }

    const app = document.createElement("script");
    app.src = "/demo/ui/app.js";
    // The listener goes on before the script is added, so its load event can't be missed.
    if (params.get("hints") !== "off") app.addEventListener("load", () => setTimeout(() => startTour(tours[info.id], info), 800));
    document.body.append(app);
  }

  /* ---------------- region ----------------
     The demo's models are made with Hunyuan3D, whose licence doesn't cover the EU, the UK and South Korea. The
     hosting server says the visitor's country at REGION.geoUrl; unknown or restricted: nothing of the demo loads. */
  const REGION = __DEMO_REGION__;  // stamped by build-demo.mjs from site/src/data/region.json

  async function regionAllowed() {
    try {
      const r = await fetch(REGION.geoUrl, { cache: "no-store" });
      if (!r.ok) return false;
      const cc = String((await r.json()).country || "").toUpperCase();
      return /^[A-Z]{2}$/.test(cc) && !REGION.restricted.includes(cc);
    } catch { return false; }
  }

  function regionBlocked() {
    document.body.classList.add("demo-phone");  // same layout as the phone view: the app itself stays hidden
    const box = document.createElement("main");
    box.className = "demo-phone-box";
    box.innerHTML = `<h1>Caster.Ink</h1><p class="demo-phone-note">${esc(REGION.note)}</p>
      <a class="demo-back" href="/" target="_top">Back to caster.ink</a>`;
    document.body.prepend(box);
  }

  regionAllowed().then((ok) => {
    if (!ok) return regionBlocked();
    if (matchMedia("(max-width: 767px)").matches) {
      phoneFallback();
    } else {
      document.body.prepend(bar);
      start().catch((e) => fail(`The demo couldn't start: ${e.message}`));
    }
  });
})();
