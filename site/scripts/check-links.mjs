// Checks the built site (dist/) for broken internal links and images: every href/src that starts with "/" must
// resolve to a file in dist/, and every "#anchor" on a page must exist on the target page.
// Run after `astro build`:  node scripts/check-links.mjs
import { readFileSync, readdirSync, statSync, existsSync } from "node:fs";
import { join, relative, sep } from "node:path";

const dist = new URL("../dist/", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");
// Served by the hosting server or from outside the build, not by dist/ itself (server/nginx/caster-site.conf).
const EXTERNAL_OK = new Set(["/geo.json", "/supporters.json"]);
const EXTERNAL_PREFIXES = ["/downloads/", "/service/"];

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (name.endsWith(".html")) out.push(p);
  }
  return out;
}

const pages = walk(dist).filter((p) => !relative(dist, p).startsWith("demo" + sep));  // the demo is the app's own UI
const idsCache = new Map();
function idsOf(file) {
  if (!idsCache.has(file)) idsCache.set(file, new Set([...readFileSync(file, "utf8").matchAll(/\sid="([^"]+)"/g)].map((m) => m[1])));
  return idsCache.get(file);
}
function fileFor(path) {
  const clean = decodeURIComponent(path.split("?")[0]);
  const p = join(dist, clean);
  if (clean.endsWith("/")) return join(p, "index.html");
  if (existsSync(p) && statSync(p).isFile()) return p;
  if (existsSync(join(p, "index.html"))) return join(p, "index.html");
  return p;
}

const problems = [];
let checked = 0;
for (const page of pages) {
  const html = readFileSync(page, "utf8");
  const pageUrl = "/" + relative(dist, page).split(sep).join("/").replace(/index\.html$/, "");
  for (const m of html.matchAll(/\s(?:href|src)="([^"]+)"/g)) {
    const url = m[1];
    if (/^(https?:|mailto:|data:|javascript:)/.test(url) || url.startsWith("//")) continue;
    const [path, anchor] = url.split("#");
    if (path && !path.startsWith("/")) continue;  // relative URLs: none expected; Starlight and the pages use absolute ones
    if (EXTERNAL_OK.has(path) || EXTERNAL_PREFIXES.some((p) => path.startsWith(p))) continue;
    checked++;
    const target = path ? fileFor(path) : page;
    if (!existsSync(target)) { problems.push(`${pageUrl}: missing ${url}`); continue; }
    if (anchor && target.endsWith(".html") && !idsOf(target).has(decodeURIComponent(anchor)))
      problems.push(`${pageUrl}: no #${anchor} on ${path || "this page"}`);
  }
}

console.log(`${pages.length} pages, ${checked} internal links and images checked.`);
if (problems.length) {
  console.log(`${problems.length} problem(s):`);
  for (const p of [...new Set(problems)]) console.log("  " + p);
  process.exit(1);
}
console.log("No broken internal links.");
