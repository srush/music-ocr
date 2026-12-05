"""Same-image run comparisons. Agreement is explicitly not ground-truth accuracy."""
from __future__ import annotations

import html
import json
import os
from pathlib import Path
from urllib.parse import quote

from .models import sha256
from .report import shell
from .score import compare_xml, read_xml
from .annotations import annotation_summary


def compare_runs(first: Path, second: Path, out: Path) -> dict:
    runs = [json.loads((p / "manifest.json").read_text()) for p in (first, second)]
    if runs[0]["configuration"]["source_sha256"] != runs[1]["configuration"]["source_sha256"]:
        raise ValueError("Runs have different source files")
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty comparison directory")
    out.mkdir(parents=True, exist_ok=True)
    names = [r.get("engine", "copista") for r in runs]
    indexes = [{r["id"]: r for r in run["results"]} for run in runs]
    result = {"kind": "same_image_model_agreement", "engines": names,
              "warning": "Agreement and structural validity are not transcription accuracy. Only separately verified references measure accuracy.",
              "models": [r["configuration"]["models"] for r in runs], "scores": []}
    def link(path):
        return quote(os.path.relpath(path.resolve(), out.resolve()), safe="/.")
    rows = []
    for slug in sorted(indexes[0].keys() | indexes[1].keys()):
        a, b = (index.get(slug) for index in indexes)
        record = {"id": slug, "title": (a or b)["title"]}
        if not a or not b or a["status"] == "failed" or b["status"] == "failed":
            record["status"] = "unavailable"
            record["errors"] = [r.get("error", "Missing") if r else "Missing" for r in (a, b)]
            rows.append(f'<tr><td>{html.escape(record["title"])}</td><td colspan="4">Unavailable: {html.escape(str(record["errors"]))}</td></tr>')
        else:
            images = [p / "images" / f"{slug}.png" for p in (first, second)]
            if sha256(images[0]) != sha256(images[1]):
                raise ValueError(f"Input images differ for {slug}; a same-image comparison is required")
            xmls = [read_xml(p / f"{slug}.musicxml") for p in (first, second)]
            agreement = compare_xml(*xmls)
            record.update(status="compared", image_sha256=sha256(images[0]), agreement=agreement,
                          notes=[r["validation"]["notes"] for r in (a, b)],
                          warnings=[len(r["validation"]["issues"]) for r in (a, b)],
                          seconds=[r["seconds"] for r in (a, b)],
                          fingerings=[annotation_summary(x)["fingerings"] for x in xmls])
            panels = []
            for name, path, r in zip(names, (first, second), (a, b)):
                svg = ''.join(p.read_text() for p in sorted(path.glob(f"{slug}-score-*.svg")))
                panels.append(f'<section class="panel"><h2>{html.escape(name)}</h2><p>{r["validation"]["notes"]} notes · '
                              f'<a href="{link(path / (slug + ".musicxml"))}">MusicXML</a> · '
                              f'<a href="{link(path / (slug + ".html"))}">Full review</a></p>{svg}</section>')
            body = f'''<a href="index.html">← Comparison</a><h1>{html.escape(record['title'])}</h1>
<p>Note-event agreement: {agreement['f1']:.1%}. This measures agreement between models, not accuracy.</p>
<section class="panel"><h2>Same input scan</h2><img src="{link(images[0])}" alt="Source score"></section>
<div class="grid">{''.join(panels)}</div>'''
            (out / f"{slug}.html").write_text(shell(record["title"], body))
            rows.append(f'<tr><td><a href="{slug}.html">{html.escape(record["title"])}</a></td>'
                        f'<td>{agreement["f1"]:.1%}</td><td>{record["notes"][0]} / {record["notes"][1]}</td>'
                        f'<td>{record["warnings"][0]} / {record["warnings"][1]}</td>'
                        f'<td>{record["fingerings"][0]} / {record["fingerings"][1]}</td></tr>')
        result["scores"].append(record)
    compared = [x for x in result["scores"] if x["status"] == "compared"]
    matched = sum(x["agreement"]["matched"] for x in compared)
    total = sum(sum(x["notes"]) for x in compared)
    result["summary"] = {"compared": len(compared), "unavailable": len(rows) - len(compared),
                         "micro_note_agreement_f1": 2 * matched / total if total else 0,
                         "seconds": [sum(r["seconds"] for r in run["results"]) for run in runs],
                         "scores_with_warnings": [sum(bool(r.get("validation", {}).get("issues")) for r in run["results"]) for run in runs],
                         "fingering_counts": [sum(x["fingerings"][i] for x in compared) for i in (0, 1)]}
    (out / "comparison.json").write_text(json.dumps(result, indent=2))
    body = f'''<p class="eyebrow">MusicOCR / Same-image comparison</p><h1>{html.escape(names[0])} and {html.escape(names[1])}</h1>
<p>{len(compared)} paired exercises · note-event agreement {result['summary']['micro_note_agreement_f1']:.1%}.</p>
<p>Agreement is not accuracy. Inspect disagreements against the scan. More finger numbers do not mean more correct finger numbers.</p>
<p>Paired columns show {html.escape(names[0])} / {html.escape(names[1])}.</p>
<div class="panel"><table><tr><th>Exercise</th><th>Agreement</th><th>Notes</th><th>Warnings</th><th>Finger numbers</th></tr>{''.join(rows)}</table></div>'''
    (out / "index.html").write_text(shell("Model comparison", body))
    return {"report": str((out / "index.html").resolve()), **result["summary"]}
