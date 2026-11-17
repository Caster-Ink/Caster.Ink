"""Make a PDF of the roadmap (docs/roadmap.yaml) in a light version of Caster.Ink's look.

    .venv\\Scripts\\python.exe docs\\roadmap_pdf.py                 (writes docs\\roadmap.pdf)
    .venv\\Scripts\\python.exe docs\\roadmap_pdf.py --out OTHER.pdf

Two steps: the YAML becomes an HTML page with Caster.Ink's colour tokens, then headless Microsoft Edge prints that page
to PDF. Edge runs with a temporary profile of its own and ends when the PDF is written; it doesn't touch any Edge
window that is already open. Windows only (it needs Edge). Needs pyyaml (in the dev extras).
"""
import argparse
import base64
import html
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
ROADMAP = ROOT / "docs" / "roadmap.yaml"
LOGO = ROOT / "caster" / "ui" / "caster-ink-logo.png"
OUT = ROOT / "docs" / "roadmap.pdf"
EDGE_PATHS = (
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
)
EDGE_TIMEOUT_S = 120

PHASE_NOTES = {
    "now": "Checks of finished work, and the next fixes",
    "before-launch": "Needed before the repo goes public",
    "launch": "Repo public, site live, first release",
    "after-launch": "Planned for after the launch",
    "parked": "Ideas with no phase yet",
    "done": "Checked off",
}
STATUS_LABEL = {"open": "Open", "in-progress": "In progress", "waiting": "Waiting", "done": "Done"}
NEEDS_LABEL = {"gpu-ok": "GPU OK", "hand-test": "Hand test", "decision": "Decision", "download-ok": "Download OK"}
GROUPS_NOW = {  # sub-headings inside "Now", shown above the item that starts each group (in the YAML's order)
    "w2-real-recordings": "Needs a GPU run",
    "window-real-window-checks": "Needs a hand test in the real window",
    "pyproject-missing-deps": "Small fix",
    "linux-build": "Linux",
    "windows-installer": "Windows installer",
}

CSS = """
:root {
  /* Light version of Caster.Ink's palette (the app itself is dark only, caster/ui/style.css): warm off-white panels,
     the app's text greys inverted, and darker copper and status colours so they stay readable on white. */
  --bg: #ffffff; --bg-2: #fbf8f4; --panel: #f7f3ee; --panel-2: #eee8e0; --line: #e0d8cd;
  --text: #1d1b18; --text-2: #55504a; --text-3: #8a847c;
  --accent: #e08a3c; --accent-2: #b8641c; --accent-ink: #1b1209;
  --ok: #2f8a55; --warn: #a3740c; --bad: #c0463a; --info: #3a6db0;
  --radius: 10px; --radius-sm: 6px;
  --font: "Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif;
  --mono: "Cascadia Mono", Consolas, monospace;
}
/* No page margins, so the page background fills the whole sheet. Side space comes from the body's padding, top and
   bottom space from the table's header and footer rows, which repeat on every printed page. */
@page { size: Letter; margin: 0; }
* { box-sizing: border-box; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
html { background: var(--bg); }
body { margin: 0; padding: 0 14mm; color: var(--text); font: 10pt/1.45 var(--font); background: var(--bg); }
table.pages { width: 100%; border-collapse: collapse; }
table.pages > thead td, table.pages > tfoot td { height: 13mm; padding: 0; }
table.pages > tbody td { padding: 0; }

.head { display: flex; align-items: center; gap: 12px; padding-bottom: 12px; border-bottom: 1px solid var(--line); }
.head img { width: 34px; height: 34px; }
.head h1 { margin: 0; font-size: 20pt; font-weight: 700; letter-spacing: .3px; }
.head h1 span { color: var(--accent-2); font-weight: 600; }
.head .meta { margin-left: auto; text-align: right; color: var(--text-3); font-size: 8.5pt; }

.overview { display: grid; grid-template-columns: repeat(6, 1fr); gap: 8px; margin: 14px 0 6px; }
.ov { background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius-sm); padding: 8px 10px; }
.ov b { display: block; font-size: 16pt; line-height: 1.1; color: var(--accent-2); }
.ov span { color: var(--text-2); font-size: 8.5pt; }

.legend { display: flex; flex-wrap: wrap; gap: 6px 14px; color: var(--text-3); font-size: 8pt; margin: 8px 0 4px; }
.legend > div { display: flex; align-items: center; gap: 6px; }

.phase { margin-top: 18px; }
.phase-head { display: flex; align-items: baseline; gap: 10px; padding: 6px 0 6px 10px; border-left: 3px solid var(--accent);
  margin-bottom: 8px; break-after: avoid; }
.phase-head h2 { margin: 0; font-size: 14pt; font-weight: 600; }
.phase-head .count { color: var(--accent-2); font-weight: 600; }
.phase-head .sub { color: var(--text-3); font-size: 9pt; }
.group { color: var(--text-3); font-size: 8pt; text-transform: uppercase; letter-spacing: .6px; margin: 10px 0 6px 2px;
  break-after: avoid; }

.card { background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius); padding: 9px 12px;
  margin-bottom: 7px; break-inside: avoid; }
.card.done { opacity: .85; }
.top { display: flex; align-items: flex-start; gap: 8px; }
.title { font-weight: 600; font-size: 10.5pt; flex: 1; }
.chips { display: flex; gap: 5px; flex-wrap: wrap; justify-content: flex-end; }
.pill { font-size: 7.5pt; font-weight: 700; letter-spacing: .4px; text-transform: uppercase; padding: 1px 8px;
  border-radius: 999px; white-space: nowrap; border: 1px solid transparent; }
.st-open { color: var(--info); border-color: rgba(58,109,176,.4); }
.st-in-progress { background: var(--accent); color: var(--accent-ink); }
.st-waiting { color: var(--warn); border-color: rgba(163,116,12,.45); }
.st-done { color: var(--ok); border-color: rgba(47,138,85,.45); }
.area { color: var(--text-2); background: var(--panel-2); border-color: var(--line); }
.id { font-family: var(--mono); font-size: 7.5pt; color: var(--text-3); margin-top: 1px; }
.notes { color: var(--text-2); margin-top: 5px; }
.facts { display: flex; flex-wrap: wrap; gap: 4px 14px; margin-top: 6px; font-size: 8.5pt; color: var(--text-3); }
.facts b { color: var(--text-2); font-weight: 600; }
.need { color: var(--accent-2); }
.qs { margin: 6px 0 0; padding: 7px 10px; background: var(--bg-2); border: 1px solid var(--line); border-radius: var(--radius-sm); }
.qs .label { font-size: 7.5pt; font-weight: 700; text-transform: uppercase; letter-spacing: .5px; color: var(--warn); }
.qs ul { margin: 3px 0 0; padding-left: 16px; color: var(--text); }
.qs li { margin: 1px 0; }
.foot { margin-top: 18px; padding-top: 8px; border-top: 1px solid var(--line); color: var(--text-3); font-size: 8pt; }
"""


def e(s) -> str:
    return html.escape(str(s))


def card(item: dict) -> str:
    st = item["status"]
    out = [f'<div class="card{" done" if st == "done" else ""}"><div class="top"><div class="title">{e(item["title"])}'
           f'<div class="id">{e(item["id"])}</div></div><div class="chips">'
           f'<span class="pill area">{e(item["area"])}</span>'
           f'<span class="pill st-{e(st)}">{e(STATUS_LABEL.get(st, st))}</span></div></div>']
    if item.get("notes"):
        out.append(f'<div class="notes">{e(item["notes"])}</div>')
    facts = []
    if item.get("needs"):
        facts.append("<b>Needs</b> " + ", ".join(f'<span class="need">{e(NEEDS_LABEL.get(n, n))}</span>' for n in item["needs"]))
    if item.get("after"):
        facts.append(f'<b>After</b> {e(item["after"])}')
    if item.get("depends_on"):
        facts.append("<b>Depends on</b> " + ", ".join(e(x) for x in item["depends_on"]))
    if item.get("links"):
        facts.append("<b>Related</b> " + ", ".join(e(x) for x in item["links"]))
    if item.get("done"):
        facts.append(f'<b>Done</b> {e(item["done"])}')
    if facts:
        out.append('<div class="facts">' + "".join(f"<div>{f}</div>" for f in facts) + "</div>")
    if item.get("open_questions"):
        lis = "".join(f"<li>{e(q)}</li>" for q in item["open_questions"])
        out.append(f'<div class="qs"><div class="label">Open questions</div><ul>{lis}</ul></div>')
    out.append("</div>")
    return "".join(out)


def build_html(data: dict, logo_png: bytes) -> str:
    logo_uri = "data:image/png;base64," + base64.b64encode(logo_png).decode()
    phases = data["phases"]
    total = sum(len(p["items"]) for p in phases)
    ov = "".join(f'<div class="ov"><b>{len(p["items"])}</b><span>{e(p["name"])}</span></div>' for p in phases)
    legend = "".join(f'<div><span class="pill st-{k}">{v}</span></div>' for k, v in STATUS_LABEL.items())
    body = []
    for p in phases:
        body.append(f'<section class="phase"><div class="phase-head"><h2>{e(p["name"])}</h2>'
                    f'<span class="count">{len(p["items"])}</span><span class="sub">{e(PHASE_NOTES.get(p["id"], ""))}</span></div>')
        for item in p["items"]:
            if p["id"] == "now" and item["id"] in GROUPS_NOW:
                body.append(f'<div class="group">{e(GROUPS_NOW[item["id"]])}</div>')
            body.append(card(item))
        body.append("</section>")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Caster.Ink Roadmap</title>
<style>{CSS}</style></head><body>
<table class="pages"><thead><tr><td></td></tr></thead><tfoot><tr><td></td></tr></tfoot><tbody><tr><td>
<div class="head"><img src="{logo_uri}" alt=""><h1>Caster.Ink <span>Roadmap</span></h1>
<div class="meta">Updated {e(data["updated"])}<br>{total} items</div></div>
<div class="overview">{ov}</div>
<div class="legend">{legend}<div>Waiting = waits on the owner (a GPU OK, a hand test or a decision)</div></div>
{"".join(body)}
<div class="foot">Made from docs/roadmap.yaml.</div>
</td></tr></tbody></table>
</body></html>"""


def find_edge() -> Path:
    for p in EDGE_PATHS:
        if p.is_file():
            return p
    raise SystemExit("Microsoft Edge was not found in " + " or ".join(str(p) for p in EDGE_PATHS))


def _wait_for_pdf(out: Path, before, lockfile: Path) -> None:
    """Wait until `out` is new and its size has stopped changing, then until Edge's profile lock is gone."""
    end = time.time() + EDGE_TIMEOUT_S
    last = None
    while time.time() < end:
        if out.is_file() and out.stat().st_mtime != before:
            size = out.stat().st_size
            if size and size == last:
                break
            last = size
        time.sleep(0.5)
    end = time.time() + 30
    while lockfile.exists() and time.time() < end:
        time.sleep(0.5)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=OUT, help="where to write the PDF (default: docs/roadmap.pdf)")
    args = ap.parse_args(argv)
    page = build_html(yaml.safe_load(ROADMAP.read_text(encoding="utf-8")), LOGO.read_bytes())
    out = args.out.resolve()
    with tempfile.TemporaryDirectory(prefix="roadmap-pdf-", ignore_cleanup_errors=True) as tmp:
        src = Path(tmp) / "roadmap.html"
        src.write_text(page, encoding="utf-8")
        cmd = [str(find_edge()), "--headless=new", "--disable-gpu", "--no-first-run", "--no-pdf-header-footer",
               f"--user-data-dir={Path(tmp) / 'edge-profile'}", f"--print-to-pdf={out}", src.as_uri()]
        before = out.stat().st_mtime if out.is_file() else None
        subprocess.run(cmd, timeout=EDGE_TIMEOUT_S, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # msedge.exe hands the work to a child process and returns at once (measured: 0.1 s), so wait here for the
        # PDF to be written and for Edge to let go of its profile before the temporary folder is deleted.
        _wait_for_pdf(out, before, Path(tmp) / "edge-profile" / "lockfile")
    if not out.is_file() or out.stat().st_mtime == before:
        print(f"Edge did not write {out}", file=sys.stderr)
        return 1
    print(f"wrote {out} ({out.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
