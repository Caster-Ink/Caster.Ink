/* Caster.Ink website demo: starts the pretend server (sw.js), adds the demo bar, then loads the app's own app.js.
   scripts/build-demo.mjs puts this script where index.html had app.js. */
"use strict";

(function () {
  const bar = document.createElement("div");
  bar.className = "demo-bar";
  bar.setAttribute("role", "note");
  bar.innerHTML = `
    <span class="demo-tag">Demo</span>
    <span class="demo-text">Everything here is pre-made, nothing runs on your computer.</span>
    <span class="demo-real hidden"></span>
    <button type="button" class="demo-fill hidden">Use the prepared prompt</button>
    <a class="demo-back" href="/" target="_top">Back to caster.ink</a>`;
  document.body.prepend(bar);

  const fail = (msg) => { bar.classList.add("demo-bad"); bar.querySelector(".demo-text").textContent = msg; };

  function ask(worker, message) {
    return new Promise((resolve, reject) => {
      const ch = new MessageChannel();
      ch.port1.onmessage = (e) => (e.data.ok ? resolve(e.data.info) : reject(new Error(e.data.error)));
      worker.postMessage(message, [ch.port2]);
    });
  }

  async function start() {
    if (!("serviceWorker" in navigator)) return fail("This demo needs a browser that supports Service Workers.");
    await navigator.serviceWorker.register("/demo/sw.js", { scope: "/demo/" });
    const reg = await navigator.serviceWorker.ready;
    if (!navigator.serviceWorker.controller) {  // first visit: wait until the worker takes over this page
      await new Promise((ok) => navigator.serviceWorker.addEventListener("controllerchange", ok, { once: true }));
    }
    const tape = new URLSearchParams(location.search).get("tape");
    const info = await ask(reg.active, { type: "start", tape });

    if (info.realTime) {
      const real = bar.querySelector(".demo-real");
      real.textContent = `Waits are shortened. Real time: ${info.realTime}.`;
      real.classList.remove("hidden");
    }
    if (info.prompt) {
      const fill = bar.querySelector(".demo-fill");
      fill.classList.remove("hidden");
      fill.addEventListener("click", () => {
        const box = document.getElementById("prompt");
        box.value = info.prompt;
        box.dispatchEvent(new Event("input", { bubbles: true }));
        const style = document.querySelector(`[data-style="${CSS.escape(info.style || "")}"]`);
        if (style) style.click();
        box.focus();
      });
    }

    const app = document.createElement("script");
    app.src = "/demo/ui/app.js";
    document.body.append(app);
  }

  start().catch((e) => fail(`The demo couldn't start: ${e.message}`));
})();
