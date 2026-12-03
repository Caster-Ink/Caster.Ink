import { defineConfig } from "astro/config";
import starlight from "@astrojs/starlight";
import region from "./src/data/region.json" with { type: "json" };

// In `astro dev`, files in public/ are only served by their exact path, so /demo/ would 404 although
// public/demo/index.html exists. Real web servers (and the built dist/ folder) map /demo/ to index.html.
const demoIndexInDev = {
  name: "demo-index-in-dev",
  configureServer(server) {
    server.middlewares.use((req, _res, next) => {
      if (req.url === "/demo" || req.url === "/demo/" || req.url.startsWith("/demo/?")) {
        req.url = "/demo/index.html" + (req.url.includes("?") ? req.url.slice(req.url.indexOf("?")) : "");
      }
      next();
    });
  },
};

// The hosting server answers /geo.json with the visitor's country (src/data/region.json). In `astro dev` there's no
// such server, so this answers it: country "ZZ" (no real country, so not restricted), or DEV_COUNTRY to test, for
// example `$env:DEV_COUNTRY = "DE"` to see the demo hidden. Only in dev: the built folder has no geo.json, and
// without the server's answer the demo stays hidden.
const geoInDev = {
  name: "geo-in-dev",
  configureServer(server) {
    server.middlewares.use((req, res, next) => {
      if (req.url !== "/geo.json") return next();
      res.setHeader("Content-Type", "application/json");
      res.end(JSON.stringify({ country: process.env.DEV_COUNTRY || "ZZ" }));
    });
  },
};

// The docs screenshots show models made with Hunyuan3D, so, like the demo, they're shown only where its licence
// applies (owner's decision, 2026-12-03). They live in public/docs-img/ (not Astro's hashed /_astro/), so the server
// can refuse that folder by region too. This script, in every docs page's <head>: CSS keeps them invisible until
// /geo.json names an allowed country; otherwise (restricted, unknown, or no answer) each is replaced by a note.
const docsRegionScript = `(() => {
  const R = ${JSON.stringify({ geoUrl: region.geoUrl, restricted: region.restricted, shots: region.docsShots, note: region.docsNote })};
  const root = document.documentElement;
  const hide = () => document.querySelectorAll('.sl-markdown-content img[src^="' + R.shots + '"]').forEach((img) => {
    const p = document.createElement("p");
    p.className = "region-shot-note";
    p.textContent = R.note;
    img.replaceWith(p);
  });
  fetch(R.geoUrl, { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).catch(() => null).then((d) => {
    const cc = String((d && d.country) || "").toUpperCase();
    if (/^[A-Z]{2}$/.test(cc) && !R.restricted.includes(cc)) { root.dataset.region = "ok"; return; }
    root.dataset.region = "restricted";
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", hide); else hide();
  });
})();`;

// The user guide: Starlight serves src/content/docs/docs/ at /docs/. Sidebar groups follow the folders; each page's
// `sidebar.order` sets its place in the group.
const docs = starlight({
  title: "Caster.Ink docs",
  logo: { src: "./src/assets/caster-ink-logo.png", alt: "" },
  favicon: "/caster-ink-logo.png",
  customCss: ["./src/styles/docs.css"],
  head: [{ tag: "script", content: docsRegionScript }],
  components: {
    SocialIcons: "./src/components/docs/SiteNav.astro",
    Footer: "./src/components/docs/DocsFooter.astro",
    ThemeProvider: "./src/components/docs/DarkTheme.astro",
    ThemeSelect: "./src/components/docs/NoThemeSelect.astro",
  },
  // The rest of the site isn't Starlight, so a docs-styled "page not found" would be wrong for it.
  disable404Route: true,
  sidebar: [
    { label: "Start here", link: "/docs/" },
    { label: "Getting started", items: [{ autogenerate: { directory: "docs/getting-started" } }] },
    { label: "Using Caster.Ink", items: [{ autogenerate: { directory: "docs/using" } }] },
    { label: "Settings", link: "/docs/settings/" },
    { label: "Help", items: [{ autogenerate: { directory: "docs/help" } }] },
  ],
});

// The site builds to plain files in dist/, which get sent to the host as a folder.
export default defineConfig({
  site: "https://caster.ink",
  integrations: [docs],
  vite: { plugins: [demoIndexInDev, geoInDev] },
});
