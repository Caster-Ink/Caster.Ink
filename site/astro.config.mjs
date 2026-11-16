import { defineConfig } from "astro/config";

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

// The site builds to plain files in dist/, which get sent to the host as a folder.
export default defineConfig({
  site: "https://caster.ink",
  vite: { plugins: [demoIndexInDev, geoInDev] },
});
