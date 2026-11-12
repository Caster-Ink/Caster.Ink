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

// The site builds to plain files in dist/, which get sent to the host as a folder.
export default defineConfig({
  site: "https://caster.ink",
  vite: { plugins: [demoIndexInDev] },
});
