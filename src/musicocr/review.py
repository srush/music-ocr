"""Agent-assisted visual review, revision-bound corrections and checked exports.

The program assembles evidence and validates edits. A reviewer must actually read
the scan; agreement, proposed fingers and passing checks never mark a score checked.
"""
from __future__ import annotations

from collections import Counter
from fractions import Fraction
import hashlib
import html
import json
from pathlib import Path
import shutil
import tempfile
import xml.etree.ElementTree as ET

from .annotations import annotation_summary
from .models import sha256
from .report import render_score, shell
from .score import compare_xml, inspect_xml, read_xml

CHECKS = ["pitches", "rhythms", "rests", "clefs_keys_accidentals", "voices_chords",
          "ties_slurs_articulations", "fingerings"]


def dump(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def xml_text(root):
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode")


def measure_hash(measure):
    return hashlib.sha256(ET.canonicalize(ET.tostring(measure, encoding="unicode"), strip_text=True).encode()).hexdigest()


def measure_map(root):
    return {f"p{p}-m{m}": measure for p, part in enumerate(root.findall("part"), 1)
            for m, measure in enumerate(part.findall("measure"), 1)}


def inventory(xml):
    """Note-addressed events including rests, gaps, fingerings and notation evidence."""
    result = {}
    for p, part in enumerate(ET.fromstring(xml).findall("part"), 1):
        divisions = Fraction(1)
        for m, measure in enumerate(part.findall("measure"), 1):
            rows, cursor, last, n = [], Fraction(0), Fraction(0), 0
            for child in measure:
                if child.tag == "attributes":
                    divisions = Fraction(child.findtext("divisions", str(divisions)))
                    if divisions <= 0:
                        raise ValueError("MusicXML divisions must be positive")
                elif child.tag in ("backup", "forward"):
                    duration = Fraction(child.findtext("duration", "0")) / divisions
                    if child.tag == "forward":
                        rows.append({"kind": "gap", "onset": str(cursor), "duration": str(duration),
                                     "staff": child.findtext("staff", "1"), "voice": child.findtext("voice", "1")})
                    cursor += (-1 if child.tag == "backup" else 1) * duration
                elif child.tag == "note":
                    n += 1
                    grace = child.find("grace") is not None
                    chord = child.find("chord") is not None
                    duration = Fraction(child.findtext("duration", "0")) / divisions
                    onset = last if chord else cursor
                    if not chord:
                        last = onset
                        if not grace:
                            cursor += duration
                    pitch = child.find("pitch")
                    spelled = None if pitch is None else [pitch.findtext("step"),
                        str(Fraction(pitch.findtext("alter", "0"))), pitch.findtext("octave")]
                    rows.append({"id": f"p{p}-m{m}-n{n}", "kind": "grace" if grace else "note" if pitch is not None else "rest",
                                 "staff": child.findtext("staff", "1"), "voice": child.findtext("voice", "1"),
                                 "onset": str(onset), "duration": str(duration), "pitch": spelled,
                                 "chord": chord, "fingerings": [ET.tostring(f, encoding="unicode") for f in child.findall("notations/technical/fingering")],
                                 "notations": [ET.tostring(x, encoding="unicode") for x in child.findall("notations")],
                                 "tie": [dict(x.attrib) for x in child.findall("tie")],
                                 "accidental": child.findtext("accidental")})
            result[f"p{p}-m{m}"] = rows
    return result


def event_key(row):
    return (row["kind"], row["staff"], row["onset"], row["duration"], tuple(row.get("pitch") or []))


def counter(rows, kinds=("note", "rest", "grace")):
    return Counter(event_key(row) for row in rows if row["kind"] in kinds)


def notation_counter(rows):
    # A disagreement is evidence to inspect, not an instruction to transfer marks.
    return Counter((event_key(r), json.dumps(r.get("tie", []), sort_keys=True),
                    "".join(ET.canonicalize(x, strip_text=True) for x in r.get("notations", [])))
                   for r in rows if r["kind"] in ("note", "grace"))


def safe_file(folder, name):
    path = (folder / name).resolve()
    if not path.is_relative_to(folder.resolve()) or not path.is_file():
        raise ValueError(f"Missing or unsafe review file: {name}")
    return path


def verify_files(folder, files):
    for name, digest in files.items():
        if sha256(safe_file(folder, name)) != digest:
            raise ValueError(f"Review input changed: {name}. Prepare a new packet.")


def measure_crops(reading_path, structure, scan, out, count):
    """Conservative single-part mapping; keep full scan when detector alignment fails."""
    from PIL import Image
    if not reading_path.exists():
        return {}
    symbols = json.loads(reading_path.read_text()).get("symbols", [])
    sizes = structure.get("system_staves", [])
    if not sizes or any(not isinstance(n, int) or n < 1 for n in sizes):
        return {}
    grouped, offset = [], 0
    for size in sizes:
        by_staff = []
        for staff in range(offset, offset + size):
            boxes = {s["bar"]: s["box"] for s in symbols if s.get("cls") == "measure"
                     and s.get("staff") == staff and s.get("bar", -1) >= 0}
            by_staff.append(boxes)
        if not by_staff[0] or any(set(b) != set(by_staff[0]) for b in by_staff):
            return {}
        bars = sorted(by_staff[0])
        if bars != list(range(len(bars))):
            return {}
        for bar in bars:
            boxes = [b[bar] for b in by_staff]
            grouped.append([min(b[0] for b in boxes), min(b[1] for b in boxes),
                            max(b[2] for b in boxes), max(b[3] for b in boxes)])
        offset += size
    if len(grouped) != count:
        return {}
    with Image.open(scan) as image:
        pad = max(40, 6 * structure.get("staff_spacing", 10))
        results = {}
        (out / "crops").mkdir()
        for m, (x0, y0, x1, y1) in enumerate(grouped, 1):
            box = [max(0, int(x0-24)), max(0, int(y0-pad)), min(image.width, int(x1+24)), min(image.height, int(y1+pad))]
            name = f"crops/p1-m{m}.png"
            image.crop(box).save(out / name)
            results[f"p1-m{m}"] = {"file": name, "box": box, "mapping": "model-derived; confirm against full scan"}
        return results


def prepare_reviews(first: Path, second: Path, out: Path):
    """Prepare self-contained packets from identical-image runs; first is the base."""
    runs = [json.loads((p / "manifest.json").read_text()) for p in (first, second)]
    if runs[0]["configuration"]["source_sha256"] != runs[1]["configuration"]["source_sha256"]:
        raise ValueError("Runs have different source files")
    if out.exists():
        raise ValueError("Review directory exists; choose a new directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    alternate = {r["id"]: r for r in runs[1]["results"]}
    summary = {"packets": [], "failures": []}
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".review-") as tmp:
        stage = Path(tmp)
        for a in runs[0]["results"]:
            slug = a["id"]
            if not slug or Path(slug).name != slug or slug in (".", ".."):
                raise ValueError("Invalid score ID")
            if a["status"] == "failed":
                summary["failures"].append({"id": slug, "error": a.get("error", "Base recognition failed")})
                continue
            folder = stage / slug
            folder.mkdir()
            source = safe_file(first, f"images/{slug}.png")
            base_path = safe_file(first, f"{slug}.musicxml")
            if a.get("musicxml_sha256") and sha256(base_path) != a["musicxml_sha256"]:
                raise ValueError(f"Base run was edited: {slug}")
            shutil.copyfile(source, folder / "source.png")
            shutil.copyfile(base_path, folder / "base.musicxml")
            base = read_xml(base_path)
            base_root = ET.fromstring(base)
            base_measures = measure_map(base_root)
            base_rows = inventory(base)
            b = alternate.get(slug)
            other, other_measures, other_rows = None, {}, {}
            if b and b["status"] != "failed":
                if sha256(source) != sha256(safe_file(second, f"images/{slug}.png")):
                    raise ValueError(f"Input images differ for {slug}")
                other_path = safe_file(second, f"{slug}.musicxml")
                if b.get("musicxml_sha256") and sha256(other_path) != b["musicxml_sha256"]:
                    raise ValueError(f"Alternate run was edited: {slug}")
                shutil.copyfile(other_path, folder / "alternate.musicxml")
                other = read_xml(other_path)
                other_measures = measure_map(ET.fromstring(other))
                other_rows = inventory(other)
            alignment = (list(base_measures) == list(other_measures) and
                         all(v.get("number") == other_measures[k].get("number") for k, v in base_measures.items()))
            validations = [inspect_xml(base), inspect_xml(other) if other else {"issues": []}]
            crops = measure_crops(first / f"{slug}.reading.json", a.get("structure", {}), source, folder,
                                  len(base_measures)) if len(base_root.findall("part")) == 1 else {}
            records, decisions = [], []
            for key, measure in base_measures.items():
                ar, br = base_rows[key], other_rows.get(key, [])
                ac, bc = counter(ar), counter(br)
                reasons = []
                if not alignment:
                    reasons.append("model_alignment_unconfirmed")
                if ac != bc:
                    reasons.append("note_or_rest_disagreement")
                if notation_counter(ar) != notation_counter(br):
                    reasons.append("notation_or_fingering_disagreement")
                if any(r["kind"] == "gap" for r in ar + br):
                    reasons.append("explicit_timing_gap")
                if any(v > 1 for v in counter(ar, ("note",)).values()) or any(v > 1 for v in counter(br, ("note",)).values()):
                    reasons.append("duplicate_note_events")
                part_number, measure_number = (int(v[1:]) for v in key.split("-"))
                warnings = [[issue for issue in validation["issues"]
                             if issue.get("part", part_number) == part_number
                             and issue.get("measure", measure_number) == measure_number] for validation in validations]
                if any(warnings):
                    reasons.append("structural_warning")
                suggestions = []
                if alignment:
                    for row in ar:
                        matches = [r for r in br if event_key(r) == event_key(row)]
                        if row["kind"] == "note" and not row["fingerings"] and ac[event_key(row)] == 1 and len(matches) == 1 and matches[0].get("fingerings"):
                            suggestions.append({"note_id": row["id"], "fingerings_xml": matches[0]["fingerings"],
                                                "status": "unverified_proposal"})
                record = {"id": key, "printed_number": measure.get("number"), "base_sha256": measure_hash(measure),
                          "reasons": reasons, "crop": crops.get(key), "base_events": ar, "alternate_events": br,
                          "base_measure_xml": ET.tostring(measure, encoding="unicode"),
                          "alternate_measure_xml": ET.tostring(other_measures[key], encoding="unicode") if key in other_measures else None,
                          "fingering_proposals": suggestions, "structural_warnings": warnings}
                records.append(record)
                decisions.append({"id": key, "base_sha256": record["base_sha256"], "status": "pending", "checks": [],
                                  "evidence": "", "replacement_xml": None, "reason": ""})
            files = {p.relative_to(folder).as_posix(): sha256(p) for p in folder.rglob("*") if p.is_file()}
            packet = {"version": 1, "id": slug, "title": a["title"], "page": a["page"], "state": "needs_scan_review",
                      "source_sha256": runs[0]["configuration"]["source_sha256"], "files": files,
                      "engines": [r.get("engine") for r in runs], "models": [r["configuration"].get("models") for r in runs],
                      "alignment_confirmed_by_structure_only": alignment, "required_checks": CHECKS,
                      "base_validation": inspect_xml(base), "alternate_error": b.get("error") if b else "No alternate result",
                      "measures": records}
            packet["base_validation"].pop("events")
            dump(folder / "packet.json", packet)
            dump(folder / "decisions.json", {"version": 1, "packet_sha256": sha256(folder / "packet.json"),
                 "reviewer": "", "metadata": {}, "measures": decisions})
            write_packet_page(folder, packet)
            (folder / "REVIEW.txt").write_text(
                "Read source.png and every measure crop, including measures where models agree. Crops and alignment are model-derived.\n"
                "Check pitches, durations, rests, clefs/key/accidentals, voices/chords, ties/slurs/articulations and printed fingers.\n"
                "Use packet.json's measure XML and exact rational event positions. Edit decisions.json: reviewer, status=checked or uncertain,\n"
                "checks (all required checks for checked measures), and concrete scan evidence. If changing a measure, supply its complete\n"
                "replacement_xml plus reason, retaining its number, attributes and unaffected notation. Preserve inherited divisions.\n"
                "Finger proposals are unverified; never accept solely because models agree. Do not invent unreadable marks.\n"
                "Apply with musicocr review apply PACKET --decisions decisions.json --out CANDIDATE. Inspect candidate/index.html.\n"
                "After visually checking the final engraving, use musicocr review finalize CANDIDATE --reviewer NAME --out FINAL.\n"
                "Uncertain measures and validation failures block finalization. This is assistant review, not an independent accuracy guarantee.\n")
            summary["packets"].append({"id": slug, "measures": len(records), "flagged_measures": sum(bool(r["reasons"]) for r in records)})
        dump(stage / "review.json", summary)
        links = ''.join(f'<li><a href="{html.escape(p["id"], quote=True)}/index.html">{html.escape(p["id"])}</a>: '
                        f'{p["measures"]} measures to check, {p["flagged_measures"]} flagged</li>' for p in summary["packets"])
        (stage / "index.html").write_text(shell("Review queue", f'<h1>Check and correct the scores</h1><p>All measures require visual review, including agreements.</p><ul>{links}</ul><p>Recognition failures: {html.escape(str(summary["failures"]))}</p>'))
        shutil.copytree(stage, out)
    return {"review": str(out.resolve()), **summary}


def write_packet_page(folder, packet):
    cards = []
    for record in packet["measures"]:
        crop = record.get("crop")
        picture = f'<img src="{crop["file"]}" alt="Model-located crop {record["id"]}">' if crop else '<p>Use the full scan above; no reliable measure crop was found.</p>'
        data = {k: record[k] for k in ("base_events", "alternate_events", "fingering_proposals", "structural_warnings")}
        cards.append(f'<section class="panel"><h2>{record["id"]} / printed {html.escape(str(record["printed_number"]))}</h2>'
                     f'<p>{html.escape(", ".join(record["reasons"]) or "Models agree; visual check still required")}</p>{picture}'
                     f'<details><summary>Events and proposed fingerings</summary><pre>{html.escape(json.dumps(data, indent=2))}</pre></details></section>')
    body = f'<h1>{html.escape(packet["title"])}</h1><p>Needs scan review. Measure crops and finger proposals are model-derived.</p>' \
           '<p><a href="packet.json">Machine-readable evidence</a> · <a href="decisions.json">Decision template</a> · <a href="REVIEW.txt">Agent instructions</a></p>' \
           '<section class="panel"><h2>Complete source</h2><img src="source.png" alt="Complete input scan"></section>' + ''.join(cards)
    (folder / "index.html").write_text(shell(packet["title"], body))


def apply_review(packet_dir: Path, decisions: Path, out: Path):
    packet = json.loads((packet_dir / "packet.json").read_text())
    data = json.loads(decisions.read_text())
    if data.get("version") != 1 or data.get("packet_sha256") != sha256(packet_dir / "packet.json"):
        raise ValueError("Decisions belong to a different review packet")
    verify_files(packet_dir, packet["files"])
    if out.exists():
        raise ValueError("Candidate directory exists; choose a new directory")
    if not str(data.get("reviewer", "")).strip():
        raise ValueError("A reviewer name is required")
    base = read_xml(packet_dir / "base.musicxml")
    root = ET.fromstring(base)
    measures = measure_map(root)
    items = data.get("measures", [])
    keys = [r.get("id") for r in items]
    if len(set(keys)) != len(keys) or set(keys) != set(measures):
        raise ValueError("Provide exactly one decision for every base measure")
    changes, unresolved = [], []
    for item in items:
        key = item["id"]
        old = measures[key]
        if item.get("base_sha256") != measure_hash(old):
            raise ValueError(f"Measure revision mismatch: {key}")
        if item.get("status") not in ("checked", "uncertain", "pending"):
            raise ValueError(f"Invalid review status: {key}")
        if item["status"] == "checked":
            if set(item.get("checks", [])) != set(CHECKS) or not str(item.get("evidence", "")).strip():
                raise ValueError(f"Checked measure needs all checks and scan evidence: {key}")
        else:
            unresolved.append(key)
        replacement = item.get("replacement_xml")
        if replacement is not None:
            if not str(item.get("reason", "")).strip():
                raise ValueError(f"Correction needs a reason: {key}")
            new = ET.fromstring(replacement)
            if new.tag != "measure" or new.attrib != old.attrib:
                raise ValueError(f"Replacement must preserve the measure element and attributes: {key}")
            part = next(p for p in root.findall("part") if old in list(p))
            part.insert(list(part).index(old), new)
            part.remove(old)
            changes.append({"id": key, "reason": item["reason"], "before_sha256": measure_hash(old), "after_sha256": measure_hash(new)})
    metadata = data.get("metadata", {})
    if set(metadata) - {"composer", "title"}:
        raise ValueError("Supported metadata fields: composer, title")
    if metadata.get("title"):
        work = root.find("work")
        if work is None:
            work = ET.Element("work"); root.insert(0, work)
        title = work.find("work-title")
        if title is None:
            title = ET.SubElement(work, "work-title")
        title.text = metadata["title"]
    if metadata.get("composer"):
        ident = root.find("identification")
        if ident is None:
            ident = ET.Element("identification")
            root.insert(next(i for i, c in enumerate(root) if c.tag == "part-list"), ident)
        creator = ident.find("creator[@type='composer']")
        if creator is None:
            creator = ET.Element("creator", type="composer"); ident.insert(0, creator)
        creator.text = metadata["composer"]
    xml = xml_text(root)
    validation = inspect_xml(xml); validation.pop("events")
    preview, svgs, error = render_score(xml)
    if error:
        validation["issues"].append({"kind": "preview_failed", "message": error})
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".candidate-") as tmp:
        stage = Path(tmp)
        (stage / "score.musicxml").write_text(xml)
        shutil.copyfile(packet_dir / "source.png", stage / "source.png")
        shutil.copyfile(packet_dir / "packet.json", stage / "packet.json")
        shutil.copyfile(decisions, stage / "decisions.json")
        for i, svg in enumerate(svgs, 1):
            (stage / f"score-{i}.svg").write_text(svg)
        audit = {"version": 1, "state": "needs_final_visual_check", "reviewer": data["reviewer"],
                 "packet_sha256": data["packet_sha256"], "unresolved_measures": unresolved,
                 "validation": validation, "changes": changes, "note_event_change": compare_xml(base, xml),
                 "annotations": annotation_summary(xml), "base_annotations": annotation_summary(base),
                 "files": {p.name: sha256(p) for p in stage.iterdir() if p.is_file()}}
        dump(stage / "audit.json", audit)
        body = f'<h1>Check the corrected engraving</h1><p>{len(changes)} changed measures · {len(unresolved)} unresolved measures · '
        body += f'{len(validation["issues"])} validation issues. This candidate is not finalized.</p>'
        body += '<p><a href="score.musicxml">Candidate MusicXML</a> · <a href="audit.json">Change audit</a></p>'
        body += '<p>' + ' · '.join(f'<a href="score-{i}.svg">Full-size engraving {i}</a>' for i in range(1, len(svgs)+1)) + '</p>'
        body += f'<div class="grid"><section class="panel"><h2>Source</h2><img src="source.png" alt="Source"></section><section class="panel"><h2>Corrected score</h2>{preview}</section></div>'
        body += f'<details><summary>Checks and corrections</summary><pre>{html.escape(json.dumps(audit, indent=2))}</pre></details>'
        (stage / "index.html").write_text(shell("Corrected score review", body))
        shutil.copytree(stage, out)
    return {"candidate": str(out.resolve()), "unresolved": unresolved, "validation": validation, "changes": len(changes)}


def verify_playback(xml, midi_path):
    """Check pitch/onset multiplicity after MusicXML import, including repeated music.

    MIDI has no fingerings or spelled pitch. Articulation may legitimately shorten
    sounding durations. Grace notes/ornaments may add attacks: require separate
    review rather than silently asserting an exact match in those cases.
    """
    import warnings
    from music21 import converter, midi
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        score = converter.parseData(xml, format="musicxml")
    if caught:
        raise ValueError("Playback import warnings: " + "; ".join(str(w.message) for w in caught))
    # Compare the importer to the XML itself before using its repeat/tie semantics.
    xml_notes, part_offsets = Counter(), {}
    for key, rows in inventory(xml).items():
        part = key.split("-", 1)[0]
        start = part_offsets.get(part, Fraction(0))
        for row in rows:
            if row["kind"] == "note":
                step, alter, octave = row["pitch"]
                if Fraction(alter).denominator != 1:
                    raise ValueError("Microtonal playback needs a separate MIDI verification method")
                pitch = 12 * (int(octave) + 1) + {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[step] + int(alter)
                xml_notes[(start + Fraction(row["onset"]), pitch)] += 1
        part_offsets[part] = start + max((Fraction(r["onset"]) + Fraction(r["duration"]) for r in rows if r["kind"] != "grace"), default=Fraction(0))
    imported = Counter((Fraction(n.offset), int(p.midi)) for n in score.flatten().notes
                       if not n.duration.isGrace for p in n.pitches)
    if imported != xml_notes:
        raise ValueError("MusicXML import changed pitches, onsets or note multiplicity")
    root = ET.fromstring(xml)
    if root.find(".//repeat") is not None or root.find(".//ending") is not None:
        score = score.expandRepeats()
    expected = Counter()
    # Strip ties exactly as MIDI does, avoiding a new attack on a continuation.
    for note in score.stripTies(inPlace=False).flatten().notes:
        for pitch in note.pitches:
            expected[(Fraction(note.offset), int(pitch.midi))] += 1
    mf = midi.MidiFile(); mf.open(str(midi_path))
    try:
        mf.read()
    finally:
        mf.close()
    actual = Counter()
    for track in mf.tracks:
        tick = 0
        for event in track.events:
            if isinstance(event, midi.DeltaTime):
                tick += event.time
            elif event.isNoteOn():
                actual[(Fraction(tick, mf.ticksPerQuarterNote), event.pitch)] += 1
    # Rational offsets not exactly representable by MIDI ticks get half a tick tolerance.
    quantized = Counter()
    for (onset, pitch), count in expected.items():
        quantized[(Fraction(round(onset * mf.ticksPerQuarterNote), mf.ticksPerQuarterNote), pitch)] += count
    if quantized != actual:
        raise ValueError(f"MIDI pitch/onset mismatch: {sum((quantized-actual).values())} missing, {sum((actual-quantized).values())} extra attacks")
    return {"xml_import_pitch_onset_match": True, "pitch_onset_match": True, "note_attacks": sum(actual.values()),
            "scope": "MIDI pitches, onsets and multiplicity after import/repeat expansion/tie merging; not articulation duration or fingering playback."}


def finalize_review(candidate: Path, out: Path, *, reviewer: str, default_tempo=80):
    """Explicit reviewer attestation: only call after inspecting the final engraving."""
    from .piano_marvel import prepare_bundle
    audit = json.loads((candidate / "audit.json").read_text())
    verify_files(candidate, audit["files"])
    if audit["unresolved_measures"]:
        raise ValueError("Unresolved measures block finalization: " + ", ".join(audit["unresolved_measures"]))
    if not reviewer.strip():
        raise ValueError("Name the reviewer who inspected the final engraving")
    xml = read_xml(candidate / "score.musicxml")
    validation = inspect_xml(xml)
    if validation["issues"] or audit["validation"]["issues"]:
        raise ValueError("Resolve validation issues before finalizing")
    if out.exists():
        raise ValueError("Final directory exists; choose a new directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".final-") as tmp:
        stage = Path(tmp)
        result = prepare_bundle(candidate / "score.musicxml", stage / "piano-marvel", scan=candidate / "source.png", default_tempo=default_tempo)
        if result["failures"]:
            raise ValueError("Bundle preparation failed: " + str(result["failures"]))
        bundle = json.loads((stage / "piano-marvel/bundle.json").read_text())
        item = bundle["items"][0]
        if item["validation"]["issues"]:
            raise ValueError("Playback/export warnings require correction: " + str(item["validation"]["issues"]))
        exported = read_xml(stage / "piano-marvel" / item["files"]["musicxml"])
        if inventory(xml) != inventory(exported):
            raise ValueError("Bundle changed note/rest events or notation attachments")
        playback = verify_playback(exported, stage / "piano-marvel" / item["files"]["midi"])
        for name in ["score.musicxml", "source.png", "packet.json", "decisions.json", "audit.json"]:
            shutil.copyfile(candidate / name, stage / name)
        # Render the finalized (unchanged) notation; the bundle adds only a practice tempo if absent.
        preview, svgs, error = render_score(xml)
        if error:
            raise ValueError(error)
        for i, svg in enumerate(svgs, 1):
            (stage / f"score-{i}.svg").write_text(svg)
        verified = {"version": 1, "state": "reviewed", "scan_reviewer": audit["reviewer"], "engraving_reviewer": reviewer,
                    "review_basis": "Reviewer attestation and automated checks; not an independent accuracy guarantee.",
                    "candidate_audit_sha256": sha256(candidate / "audit.json"), "playback": playback,
                    "validation": {k: v for k, v in validation.items() if k != "events"},
                    "annotations": annotation_summary(xml), "practice_tempo_bpm": item["tempo"],
                    "files": {p.relative_to(stage).as_posix(): sha256(p) for p in stage.rglob("*") if p.is_file()}}
        dump(stage / "verification.json", verified)
        body = '<h1>Reviewed score</h1><p>Every measure was checked against the scan and the final engraving was inspected.</p>'
        body += '<p><a href="score.musicxml">Corrected MusicXML</a> · <a href="piano-marvel/piano-marvel.zip">Piano Marvel bundle</a> · <a href="verification.json">Verification</a> · <a href="audit.json">Correction audit</a></p>'
        body += '<p>' + ' · '.join(f'<a href="score-{i}.svg">Full-size engraving {i}</a>' for i in range(1, len(svgs)+1)) + '</p>'
        body += '<p>Fingerings are in MusicXML; MIDI carries playback. The bundle is prepared locally. Reviewer checks are not an independent accuracy guarantee.</p>'
        body += f'<div class="grid"><section class="panel"><img src="source.png" alt="Source scan"></section><section class="panel">{preview}</section></div>'
        (stage / "index.html").write_text(shell("Reviewed score", body))
        shutil.copytree(stage, out)
    return {"final": str(out.resolve()), "state": "reviewed", "notes": validation["notes"],
            "fingerings": verified["annotations"]["fingerings"], "playback": playback}


def start_review(source: Path, out: Path, **options):
    from .pipeline import convert
    if out.exists():
        raise ValueError("Workflow directory exists; use prepare on existing runs or choose a new directory")
    out.mkdir(parents=True)
    for engine in ("copista", "legato"):
        convert(source, out / engine, engine=engine, **options)
    return prepare_reviews(out / "copista", out / "legato", out / "review")
