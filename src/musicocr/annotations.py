"""Explicit, note-addressed fingering edits; never guess fingers from pitch."""
from __future__ import annotations

import hashlib
import html
import json
from pathlib import Path
import re
import shutil
import xml.etree.ElementTree as ET

from .score import read_xml
from .report import shell, render_score

REMINDER_NAME = "musicocr-hand-reminder"


def fingerprint(xml: str) -> str:
    return hashlib.sha256(xml.encode()).hexdigest()


def indexed_notes(root):
    for p, part in enumerate(root.findall("part"), 1):
        for m, measure in enumerate(part.findall("measure"), 1):
            for n, note in enumerate(measure.findall("note"), 1):
                if note.find("pitch") is not None:
                    yield f"p{p}-m{m}-n{n}", note, p, m, measure.get("number", str(m))


def note_rows(xml: str) -> list[dict]:
    rows = []
    for key, note, part, measure, printed in indexed_notes(ET.fromstring(xml)):
        pitch = note.find("pitch")
        alter = pitch.findtext("alter", "0")
        accidental = {"0": "", "1": "#", "-1": "b", "2": "##", "-2": "bb"}.get(alter, f"({alter})")
        rows.append({"id": key, "part": part, "measure": measure, "printed_measure": printed,
                     "staff": note.findtext("staff", "1"), "voice": note.findtext("voice", "1"),
                     "pitch": pitch.findtext("step", "") + accidental + pitch.findtext("octave", ""),
                     "finger": " / ".join(f.text or "" for f in note.findall("notations/technical/fingering")),
                     "reminder": note.findtext(f"lyric[@name='{REMINDER_NAME}']/text", "")})
    return rows


def annotation_summary(xml: str) -> dict:
    root = ET.fromstring(xml)
    return {"fingerings": len(root.findall(".//technical/fingering")),
            "hand_reminders": len(root.findall(f".//lyric[@name='{REMINDER_NAME}']")),
            "recognition": "Existing fingerings are preserved; counts do not verify numbers or attachments against the scan."}


def apply_annotations(xml: str, data: dict) -> str:
    if data.get("version") != 1 or data.get("source_sha256") != fingerprint(xml):
        raise ValueError("Annotations belong to a different score revision. Reopen the fingering editor for this file.")
    root = ET.fromstring(xml)
    targets = {key: note for key, note, *_ in indexed_notes(root)}
    edits = data.get("edits")
    if not isinstance(edits, list):
        raise ValueError("Annotations must contain an edits list")
    seen = set()
    for edit in edits:
        key = edit.get("id")
        if key not in targets or key in seen:
            raise ValueError(f"Unknown or duplicate note address: {key}")
        seen.add(key)
        note = targets[key]
        if "finger" in edit:
            finger = str(edit["finger"]).strip()
            if finger and not re.fullmatch(r"[1-5](?:\s*[-/]\s*[1-5])*", finger):
                raise ValueError(f"{key}: use fingers 1–5, optionally joined by '-' or '/'")
            for technical in note.findall("notations/technical"):
                for old in technical.findall("fingering"):
                    technical.remove(old)
            if finger:
                notations = note.find("notations")
                if notations is None:
                    notations = ET.Element("notations")
                    index = next((i for i, c in enumerate(note) if c.tag in ("lyric", "play", "listen")), len(note))
                    note.insert(index, notations)
                technical = notations.find("technical")
                if technical is None:
                    technical = ET.SubElement(notations, "technical")
                placement = edit.get("placement", "below" if note.findtext("staff", "1") == "2" else "above")
                if placement not in ("above", "below"):
                    raise ValueError("Fingering placement must be above or below")
                ET.SubElement(technical, "fingering", placement=placement).text = finger
        if "reminder" in edit:
            reminder = str(edit["reminder"]).strip()
            if len(reminder) > 160:
                raise ValueError("Hand reminders must be 160 characters or less")
            for old in note.findall(f"lyric[@name='{REMINDER_NAME}']"):
                note.remove(old)
            if reminder:
                # Piano Marvel documents lyric text as its supported way to import reminders.
                lyric = ET.Element("lyric", name=REMINDER_NAME, number="99")
                ET.SubElement(lyric, "syllabic").text = "single"
                ET.SubElement(lyric, "text").text = reminder
                index = next((i for i, c in enumerate(note) if c.tag in ("play", "listen")), len(note))
                note.insert(index, lyric)
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode")


def editor(score: Path, out: Path, scan: Path | None = None) -> dict:
    xml = read_xml(score)
    rows = note_rows(xml)
    if not rows:
        raise ValueError("No pitched notes to annotate")
    if out.exists() and any(out.iterdir()):
        raise ValueError("Use an empty editor output directory to preserve previous work")
    out.mkdir(parents=True, exist_ok=True)
    if scan is None:
        candidate = score.parent / "images" / (score.stem + ".png")
        if candidate.exists():
            scan = candidate
    source = "<p>No scan supplied. Use --scan image.png to show the printed finger numbers.</p>"
    if scan:
        from PIL import Image
        with Image.open(scan) as image:
            image.convert("RGB").save(out / "source.png")
        source = '<img src="source.png" alt="Original score and printed fingering reminders">'
    preview, _, error = render_score(xml)
    payload = json.dumps({"xml": xml, "source_sha256": fingerprint(xml), "rows": rows,
                          "filename": score.stem}, ensure_ascii=True).replace("<", "\\u003c").replace("&", "\\u0026")
    body = f'''<p class="eyebrow">MusicOCR / Fingering editor</p><h1>Keep your finger reminders.</h1>
<p>Read the numbers from the scan and enter them on the matching notes. A blank field leaves an unedited
note unchanged. Clearing an existing value removes it. Notes are in MusicXML order, including chord members.</p>
<p>1 = thumb · 2 = index · 3 = middle · 4 = ring · 5 = little finger.
Hand reminders such as “LH: hold C with 5” are stored as note-attached lyric text for Piano Marvel.</p>
<div class="grid"><section class="panel"><h2>Printed source</h2>{source}</section>
<section class="panel"><h2>Score before edits</h2>{preview}</section></div>
<p><button id="download-xml">Download edited MusicXML</button>
<button id="download-json">Download annotation file</button> <span id="status" role="status"></span></p>
<p class="muted">Edits are saved automatically in this browser when local storage is available.
Download a file to keep them permanently. The engraving above shows the starting score.</p>
<label>Filter measure <input id="measure-filter" type="number" min="1" placeholder="All"></label>
<div class="panel"><table><thead><tr><th>Part / measure</th><th>Staff / voice</th><th>Note</th>
<th>Finger</th><th>Hand-position reminder</th></tr></thead><tbody id="notes"></tbody></table></div>
<script id="score-data" type="application/json">{payload}</script><script src="fingerings.js"></script>'''
    (out / "index.html").write_text(shell("Fingering editor", body), encoding="utf-8")
    shutil.copyfile(Path(__file__).parent / "static" / "fingerings.js", out / "fingerings.js")
    return {"editor": str((out / "index.html").resolve()), "notes": len(rows), "preview_error": error}
