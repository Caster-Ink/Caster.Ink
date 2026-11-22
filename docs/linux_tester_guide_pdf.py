"""Make the Linux tester guide (docs/linux_tester_guide.html) as a fillable PDF, in the roadmap PDF's light look.

    .venv\\Scripts\\python.exe docs\\linux_tester_guide_pdf.py                 (writes docs\\linux-tester-guide.pdf)
    .venv\\Scripts\\python.exe docs\\linux_tester_guide_pdf.py --out OTHER.pdf

Three steps:
1. The content's {{result ...}} boxes become HTML, with two tiny marker words at the corners of every field (white on
   white, 1 px), and the page gets the styles and the logo.
2. Headless Microsoft Edge prints it, the same way as docs/roadmap_pdf.py (whose colour tokens, Edge lookup and wait
   it reuses). Windows only (it needs Edge).
3. PyMuPDF finds the marker words, removes them, and puts form fields there: one radio-button group per check (one
   choice; every group ends with "Not done", see NOT_DONE) and one multi-line text field for the notes.

Needs pymupdf in the venv. It is not in pyproject.toml (the owner's choice, 2026-11-22): install it by hand.
"""
import argparse
import base64
import datetime
import html
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import roadmap_pdf  # noqa: E402  (same folder)

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "linux_tester_guide.html"
OUT = ROOT / "docs" / "linux-tester-guide.pdf"

LINE_PX = 16  # height of one notes line
MARK = "Qzx"  # marker words are MARK + field number + "a" (top-left corner) or "b" (bottom-right corner)
# Added as the last option of every result box. Acrobat Reader doesn't clear a radio button on a second click (seen by
# the owner, 2026-11-22), so a wrong click is undone by choosing this instead (the owner's choice).
NOT_DONE = "Not done"
RESULT_RE = re.compile(r"\{\{result\s+(\w+)\s*\|([^|}]*)\|([^|}]*)\|\s*(\d+)\s*\}\}")
ON_RGB = (0.722, 0.392, 0.110)  # --accent-2, the dot of a chosen radio button
TEXT_RGB = (0.114, 0.106, 0.094)  # --text

# roadmap_pdf.CSS gives the colour tokens, the page set-up and .head; these rules are the guide's own.
CSS = roadmap_pdf.CSS + """
h2 { font-size: 13pt; font-weight: 600; margin: 16px 0 8px; break-after: avoid; }
h2.part { padding: 5px 0 5px 10px; border-left: 3px solid var(--accent); }
h2.docs { break-before: page; }
h3 { font-size: 10.5pt; font-weight: 600; margin: 10px 0 4px; color: var(--accent-2); break-after: avoid; }
p { margin: 5px 0; }
ol, ul { margin: 4px 0; padding-left: 18px; }
li { margin: 2px 0; }
.tight li { margin: 1px 0; }
code { font-family: var(--mono); font-size: 8.5pt; background: var(--panel-2); padding: 0 3px; border-radius: 3px; }
pre { font-family: var(--mono); font-size: 8.5pt; background: #1d1b18; color: #f3ede5; padding: 6px 10px;
  border-radius: var(--radius-sm); margin: 5px 0; white-space: pre-wrap; break-inside: avoid; }
.small { font-size: 8.5pt; color: var(--text-2); }
.lead { color: var(--text-2); }
.intro { margin: 12px 0 4px; padding: 8px 12px; background: var(--bg-2); border: 1px solid var(--line);
  border-radius: var(--radius); }
.label { font-size: 7.5pt; font-weight: 700; text-transform: uppercase; letter-spacing: .5px; color: var(--accent-2);
  margin-bottom: 3px; }
.cols { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.box, .order { background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius); padding: 8px 12px;
  break-inside: avoid; }
.order { margin-top: 10px; }
.order ol { list-style: none; padding-left: 0; columns: 2; column-gap: 20px; }
.order b { display: inline-block; width: 16px; color: var(--accent-2); }
table.kv { border-collapse: collapse; width: 100%; font-size: 9pt; }
table.kv td { padding: 2px 6px 2px 0; vertical-align: top; }
table.kv td:first-child { white-space: nowrap; padding-right: 10px; }
.check { background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius); padding: 8px 12px;
  margin-bottom: 8px; break-inside: avoid; }
.ck-head { display: flex; align-items: baseline; gap: 8px; margin-bottom: 3px; }
.ck-id { font-family: var(--mono); font-weight: 700; font-size: 9pt; background: var(--accent); color: var(--accent-ink);
  padding: 1px 7px; border-radius: 999px; }
.ck-title { font-weight: 600; font-size: 10.5pt; }
.grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 0 10px; }
.check.sm p { font-size: 9pt; }
.res { margin-top: 6px; padding: 6px 9px 7px; background: #ffffff; border: 1px dashed var(--line);
  border-radius: var(--radius-sm); font-size: 8.5pt; }
.res-row { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 14px; }
.res-label { color: var(--text-3); font-weight: 700; font-size: 7.5pt; text-transform: uppercase; letter-spacing: .5px; }
.opt { display: inline-flex; align-items: center; gap: 5px; font-weight: 600; color: var(--text-2); }
.radio { position: relative; display: inline-block; width: 11px; height: 11px; border: 1px solid var(--text-3);
  border-radius: 50%; background: #ffffff; }
.res .lines { color: var(--text-3); margin-top: 5px; }
.notes { position: relative; margin-top: 4px; border: 1px solid var(--line); border-radius: 3px; background: var(--bg-2); }
/* The marker words: invisible on the page, found again in the PDF by step 3 and removed there. */
.mk { position: absolute; font: 1px/1px Arial, sans-serif; color: #ffffff; white-space: nowrap; }
.mk.a { left: 0; top: 0; }
.mk.b { right: 0; bottom: 0; }
"""


def e(s) -> str:
    return html.escape(str(s))


def expand_results(source: str):
    """Turn each {{result ID | options | label | lines}} into HTML. Returns the HTML and the list of fields, in
    marker-number order: ("radio", group name, option) or ("text", field name, lines)."""
    fields = []

    def marked(kind, name, extra) -> str:
        n = len(fields)
        fields.append((kind, name, extra))
        return f'<b class="mk a">{MARK}{n}a</b><b class="mk b">{MARK}{n}b</b>'

    def one(m) -> str:
        cid, opts, label, lines = m.group(1), [o.strip() for o in m.group(2).split(",") if o.strip()], m.group(3).strip(), int(m.group(4))
        if NOT_DONE not in opts:
            opts.append(NOT_DONE)
        out = ['<div class="res"><div class="res-row"><span class="res-label">Result</span>']
        for o in opts:
            out.append(f'<span class="opt"><i class="radio">{marked("radio", f"{cid} result", o)}</i>{e(o)}</span>')
        out.append("</div>")
        if label:
            out.append(f'<div class="lines">{e(label)}</div>')
        if lines:
            out.append(f'<div class="notes" style="height:{lines * LINE_PX + 4}px">{marked("text", f"{cid} notes", lines)}</div>')
        out.append("</div>")
        return "".join(out)

    return RESULT_RE.sub(one, source), fields


def build_html(source: str, logo_png: bytes, date: str):
    logo_uri = "data:image/png;base64," + base64.b64encode(logo_png).decode()
    body, fields = expand_results(source.replace("{{LOGO}}", logo_uri).replace("{{DATE}}", date))
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Caster.Ink Linux tester guide</title>
<style>{CSS}</style></head><body>
<table class="pages"><thead><tr><td></td></tr></thead><tfoot><tr><td></td></tr></tfoot><tbody><tr><td>
{body}
<div class="foot">Made from docs/linux_tester_guide.html. Check ids match docs/roadmap.yaml (linux-build, linux-appimage).</div>
</td></tr></tbody></table>
</body></html>"""
    return page, fields


def print_pdf(page: str, out: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="tester-guide-pdf-", ignore_cleanup_errors=True) as tmp:
        src = Path(tmp) / "guide.html"
        src.write_text(page, encoding="utf-8")
        cmd = [str(roadmap_pdf.find_edge()), "--headless=new", "--disable-gpu", "--no-first-run",
               "--no-pdf-header-footer", f"--user-data-dir={Path(tmp) / 'edge-profile'}", f"--print-to-pdf={out}",
               src.as_uri()]
        before = out.stat().st_mtime if out.is_file() else None
        subprocess.run(cmd, timeout=roadmap_pdf.EDGE_TIMEOUT_S, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        roadmap_pdf._wait_for_pdf(out, before, Path(tmp) / "edge-profile" / "lockfile")
    if not out.is_file() or out.stat().st_mtime == before:
        raise SystemExit(f"Edge did not write {out}")


def find_markers(doc, count: int) -> dict:
    """{field number: (page number, Rect)} from the marker words; every field must be found exactly once."""
    corners = {}
    word = re.compile(rf"^{MARK}(\d+)([ab])$")
    for pno, page in enumerate(doc):
        for x0, y0, x1, y1, w, *_ in page.get_text("words"):
            m = word.match(w)
            if m:
                key = (int(m.group(1)), m.group(2))
                if key in corners:
                    raise SystemExit(f"marker {w} found twice")
                corners[key] = (pno, pymupdf.Rect(x0, y0, x1, y1))
    found = {}
    for n in range(count):
        a, b = corners.get((n, "a")), corners.get((n, "b"))
        if not a or not b or a[0] != b[0]:
            raise SystemExit(f"field {n}: its markers are missing or on different pages ({a}, {b})")
        found[n] = (a[0], pymupdf.Rect(a[1].x0, a[1].y0, b[1].x1, b[1].y1), a[1], b[1])
    if len(corners) != 2 * count:
        raise SystemExit(f"found {len(corners)} marker words, expected {2 * count}")
    return found


def remove_markers(doc, found: dict) -> None:
    by_page = {}
    for pno, _rect, a, b in found.values():
        by_page.setdefault(pno, []).extend([a, b])
    for pno, rects in by_page.items():
        page = doc[pno]
        for r in rects:
            page.add_redact_annot(r, fill=False)
        # Text only: the drawn boxes (line art) and images stay.
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)


def pdf_name(s: str) -> str:
    """A PDF name object for an option: letters and digits, anything else as one underscore ("No such panel" ->
    /No_such_panel). Only exported form data shows it; plain names avoid #xx escapes that some readers show raw."""
    return "/" + re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")


def pdf_string(s: str) -> str:
    return "(" + s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ")"


def add_text_field(page, rect, name: str, lines: int) -> None:
    w = pymupdf.Widget()
    w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    w.field_name = name
    w.rect = rect + (2, 1, -2, -1)
    if lines > 1:
        w.field_flags = pymupdf.PDF_TX_FIELD_IS_MULTILINE
    w.text_font = "Helv"
    w.text_fontsize = 8.5
    w.text_color = TEXT_RGB
    w.border_width = 0
    w.border_color = None
    w.fill_color = None
    page.add_widget(w)


def add_radio_groups(doc, groups: dict) -> None:
    """One radio field per check, written as PDF objects directly: a parent field with a kid widget per option, each
    with an "on" look (a filled dot) and an "off" look (nothing: the circle is drawn on the page)."""
    cat = doc.pdf_catalog()
    new_fields = []
    for name, kids in groups.items():
        parent = doc.get_new_xref()
        kid_xrefs = []
        for pno, rect, option in kids:
            page = doc[pno]
            w, h = rect.width, rect.height
            r, cx, cy, k = min(w, h) * 0.28, w / 2, h / 2, 0.5523 * min(w, h) * 0.28
            dot = (f"q {ON_RGB[0]} {ON_RGB[1]} {ON_RGB[2]} rg {cx + r:.2f} {cy:.2f} m "
                   f"{cx + r:.2f} {cy + k:.2f} {cx + k:.2f} {cy + r:.2f} {cx:.2f} {cy + r:.2f} c "
                   f"{cx - k:.2f} {cy + r:.2f} {cx - r:.2f} {cy + k:.2f} {cx - r:.2f} {cy:.2f} c "
                   f"{cx - r:.2f} {cy - k:.2f} {cx - k:.2f} {cy - r:.2f} {cx:.2f} {cy - r:.2f} c "
                   f"{cx + k:.2f} {cy - r:.2f} {cx + r:.2f} {cy - k:.2f} {cx + r:.2f} {cy:.2f} c f Q")
            looks = []
            for content in (dot, ""):
                x = doc.get_new_xref()
                doc.update_object(x, f"<< /Type /XObject /Subtype /Form /BBox [0 0 {w:.2f} {h:.2f}] /Resources << >> >>")
                doc.update_stream(x, content.encode())
                looks.append(x)
            pr = rect * page.transformation_matrix  # to PDF coordinates (origin bottom-left)
            pr.normalize()
            kid = doc.get_new_xref()
            doc.update_object(kid, (
                f"<< /Type /Annot /Subtype /Widget /Rect [{pr.x0:.2f} {pr.y0:.2f} {pr.x1:.2f} {pr.y1:.2f}] /F 4 "
                f"/P {page.xref} 0 R /Parent {parent} 0 R /AS /Off "
                f"/AP << /N << {pdf_name(option)} {looks[0]} 0 R /Off {looks[1]} 0 R >> >> >>"))
            kid_xrefs.append(kid)
            kind, annots = doc.xref_get_key(page.xref, "Annots")
            items = annots.strip("[]") if kind == "array" else ""
            doc.xref_set_key(page.xref, "Annots", f"[{items} {kid} 0 R]")
        # Radio flag (bit 16) only, not NoToggleToOff. Readers that honour it let a second click clear the choice;
        # Acrobat Reader doesn't (tested 2026-11-22), hence the "Not done" option.
        kids_ref = " ".join(f"{k} 0 R" for k in kid_xrefs)
        doc.update_object(parent, f"<< /FT /Btn /Ff 32768 /T {pdf_string(name)} /V /Off /Kids [{kids_ref}] >>")
        new_fields.append(parent)
    kind, fields = doc.xref_get_key(cat, "AcroForm/Fields")
    if kind != "array":
        raise SystemExit("the PDF has no form yet (the text fields should have made one)")
    doc.xref_set_key(cat, "AcroForm/Fields", "[" + fields.strip("[]") + " " + " ".join(f"{p} 0 R" for p in new_fields) + "]")


def make_fillable(src: Path, out: Path, fields: list) -> None:
    doc = pymupdf.open(src)
    found = find_markers(doc, len(fields))
    remove_markers(doc, found)
    groups = {}
    for n, (kind, name, extra) in enumerate(fields):
        pno, rect, _a, _b = found[n]
        if kind == "text":
            add_text_field(doc[pno], rect, name, extra)
        else:
            groups.setdefault(name, []).append((pno, rect, extra))
    add_radio_groups(doc, groups)
    doc.save(out, garbage=3, deflate=True)
    doc.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=OUT, help="where to write the PDF (default: docs/linux-tester-guide.pdf)")
    args = ap.parse_args(argv)
    page, fields = build_html(SOURCE.read_text(encoding="utf-8"), roadmap_pdf.LOGO.read_bytes(),
                              datetime.date.today().isoformat())
    out = args.out.resolve()
    with tempfile.TemporaryDirectory(prefix="tester-guide-fill-", ignore_cleanup_errors=True) as tmp:
        printed = Path(tmp) / "printed.pdf"
        print_pdf(page, printed)
        make_fillable(printed, out, fields)
    radios = sum(1 for f in fields if f[0] == "radio")
    print(f"wrote {out} ({out.stat().st_size:,} bytes; {len(fields) - radios} text fields, "
          f"{len({f[1] for f in fields if f[0] == 'radio'})} choice groups with {radios} buttons)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
