from __future__ import annotations

import html
import json
from pathlib import Path

STYLE = """
:root{font-family:system-ui,sans-serif;color:#172b2a;background:#f5f4ee}
body{margin:0}main{max-width:1440px;margin:auto;padding:30px}h1{font-size:30px;margin:8px 0}
.eyebrow{letter-spacing:.12em;font-size:12px;color:#4b6863;text-transform:uppercase}
.muted{color:#58706c}a{color:#176751}p{line-height:1.5}.pill{display:inline-block;background:#f8e8bc;
color:#684a08;border-radius:20px;padding:5px 12px;font-size:12px}.grid{display:grid;grid-template-columns:1fr 1fr;gap:20px}
.panel{background:white;border:1px solid #d8dfd7;border-radius:12px;padding:18px;overflow:auto}
.panel img,.panel svg{width:100%;height:auto}.scan{position:relative}.scan>svg{position:absolute;inset:0;pointer-events:none}
.scan rect{fill:#e5a03822;stroke:#b5660f;stroke-width:2}table{border-collapse:collapse;width:100%}
th,td{text-align:left;padding:12px;border-bottom:1px solid #dce3dc}th{font-size:12px;color:#58706c}
code{font-size:12px}details{margin:12px 0}pre{white-space:pre-wrap;font-size:12px}
@media(max-width:800px){.grid{grid-template-columns:1fr}main{padding:16px}}
"""


def shell(title: str, body: str) -> str:
    return f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">' \
           f'<title>{html.escape(title)}</title><style>{STYLE}</style><main>{body}</main></html>'


def render_score(xml: str) -> tuple[str, list[str], str | None]:
    import verovio
    tk = verovio.toolkit()
    tk.setOptions({"pageWidth": 2100, "pageHeight": 2970, "scale": 40,
                   "adjustPageHeight": True, "footer": "none", "header": "auto"})
    try:
        if not tk.loadData(xml):
            raise ValueError("Verovio could not load the MusicXML")
        svgs = [tk.renderToSVG(p) for p in range(1, tk.getPageCount() + 1)]
        if not svgs:
            raise ValueError("No engraved pages")
        return "".join(svgs), svgs, None
    except Exception as e:
        return f"<p>Preview unavailable: {html.escape(str(e))}</p>", [], str(e)


def review(out: Path, job: dict, xml: str, result: dict, image_size: tuple[int, int]) -> str | None:
    slug = job["id"]
    score, svgs, error = render_score(xml)
    for i, svg in enumerate(svgs, 1):
        (out / f"{slug}-score-{i}.svg").write_text(svg)
    rects = []
    for f in result["uncertainties"]:
        x0, y0, x1, y1 = f["box"]
        rects.append(f'<rect x="{x0}" y="{y0}" width="{x1-x0}" height="{y1-y0}"/>')
    w, h = image_size
    issues = result["validation"]["issues"]
    warning = ""
    if issues:
        locations = sorted({i["measure"] for i in issues if "measure" in i})
        warning = f'<p class="pill">{len(issues)} timing/layout warnings' + \
                  (f' · check measures {", ".join(map(str, locations))}' if locations else '') + '</p>'
    agreement = ""
    if "raw_agreement" in result:
        similarity = result["raw_agreement"]["f1"]
        agreement = f'<p>Raw/deskewed note-event agreement: {similarity:.1%}. ' \
                    f'<a href="{slug}.raw.musicxml">Alternate raw-scan MusicXML</a>. ' \
                    'Agreement does not establish accuracy.</p>'
    details = html.escape(json.dumps({"structure": result["structure"],
                                      "validation": result["validation"], "encoding_repairs": result.get("encoding_repairs", []),
                                      "uncertain_symbols": result["uncertainties"]}, indent=2))
    annotation_message = ("LEGATO predicts finger numbers, but may omit, invent or attach them to the wrong note."
                          if result.get("engine") == "legato" else "Copista does not read printed finger numbers.")
    confidence_message = ("This engine does not expose per-note confidence. All notes need review."
                          if result.get("engine") == "legato" else
                          "Orange boxes mark low model confidence. Unmarked notes may also be wrong.")
    body = f'''<a href="index.html">← All results</a><p class="eyebrow">MusicOCR / source page {job['page']}</p>
<h1>{html.escape(job['title'])}</h1><span class="pill">Review required</span>
<p>{result['validation']['notes']} notes · {result['validation']['measures']} measures ·
{len(result['uncertainties'])} review hints · <a download href="{slug}.musicxml">Download MusicXML</a></p>{warning}{agreement}
<p class="muted">{confidence_message}
Check pitches, rhythms, clefs and octave lines against the scan before using the score.</p>
<p class="muted">{annotation_message} Keep the source scan and use
<code>musicocr fingerings SCORE.musicxml --out output/fingerings</code> to add them and hand-position reminders.</p>
<div class="grid"><section class="panel"><h2>Source</h2><div class="scan"><img src="images/{slug}.png" alt="Source music">
<svg viewBox="0 0 {w} {h}">{''.join(rects)}</svg></div></section>
<section class="panel"><h2>Recognized score</h2>{score}</section></div>
<details><summary>Recognition and validation details</summary><pre>{details}</pre></details>'''
    (out / f"{slug}.html").write_text(shell(job["title"], body))
    return error


def index(out: Path, manifest: dict):
    rows = []
    for r in manifest["results"]:
        slug = r["id"]
        if r["status"] == "failed":
            rows.append(f'<tr><td>{html.escape(r["title"])}</td><td>{r["page"]}</td><td colspan="4">'
                        f'Failed: {html.escape(r["error"])}</td></tr>')
        else:
            rows.append(f'<tr><td><a href="{slug}.html">{html.escape(r["title"])}</a></td><td>{r["page"]}</td>'
                        f'<td>{r["validation"]["notes"]}</td><td>{len(r["validation"]["issues"])}</td><td>{len(r["uncertainties"])}</td>'
                        f'<td><a download href="{slug}.musicxml">MusicXML</a></td></tr>')
    completed = [r for r in manifest["results"] if r["status"] != "failed"]
    flagged = sum(bool(r["validation"]["issues"]) for r in completed)
    body = f'''<p class="eyebrow">MusicOCR / {html.escape(manifest.get('engine', 'copista'))} / {html.escape(manifest['device'])}</p>
<h1>From paper to playable music.</h1><p class="muted">{html.escape(Path(manifest['source']).name)}</p>
<p>Open a score to compare it with the scan. All machine transcriptions need review;
valid MusicXML and high model confidence do not establish musical accuracy.</p>
<p>{len(completed)} exports · {flagged} scores with timing/layout warnings · {len(manifest['results']) - len(completed)} failures</p>
<p><a download href="musicxml.zip">Download all MusicXML</a> · <a href="manifest.json">Run details</a></p>
<div class="panel"><table><thead><tr><th>Score</th><th>PDF page</th><th>Notes</th><th>Timing/layout warnings</th><th>Review hints</th><th>Export</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div>'''
    (out / "index.html").write_text(shell("MusicOCR results", body))
