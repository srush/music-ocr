from __future__ import annotations

from collections import Counter
from fractions import Fraction
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile


def read_xml(path: Path) -> str:
    if path.suffix.lower() == ".mxl":
        with zipfile.ZipFile(path) as z:
            container = ET.fromstring(z.read("META-INF/container.xml"))
            rootfile = next(e for e in container.iter() if e.tag.rsplit("}", 1)[-1] == "rootfile")
            return z.read(rootfile.attrib["full-path"]).decode("utf-8")
    return path.read_text(encoding="utf-8-sig")


def title_xml(xml: str, title: str) -> str:
    root = ET.fromstring(xml)
    work = root.find("work")
    if work is None:
        work = ET.Element("work")
        root.insert(0, work)
    wt = work.find("work-title")
    if wt is None:
        wt = ET.SubElement(work, "work-title")
    wt.text = title
    movement = root.find("movement-title")
    if movement is not None:
        movement.text = title
    ET.indent(root)
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode")


def normalize_chords(xml: str) -> tuple[str, list[dict]]:
    """Encode adjacent, equal-duration simultaneous pitches as a MusicXML chord.

    Some backend results use note/backup/note with the SAME staff and voice.
    Replace only that exact pattern; preserve every pitch, onset and duration.
    Do not infer missing pitches, alter rhythm, or merge distinct voices.
    """
    root = ET.fromstring(xml)
    repairs = []
    for part_index, part in enumerate(root.findall("part"), 1):
        for measure_index, measure in enumerate(part.findall("measure"), 1):
            i = 1
            while i + 1 < len(measure):
                before, back, after = measure[i - 1], measure[i], measure[i + 1]
                if (before.tag == after.tag == "note" and back.tag == "backup"
                        and all(n.find("pitch") is not None and n.find("grace") is None for n in (before, after))
                        and after.find("chord") is None
                        and before.findtext("duration") == back.findtext("duration") == after.findtext("duration")
                        and before.findtext("voice", "1") == after.findtext("voice", "1")
                        and before.findtext("staff", "1") == after.findtext("staff", "1")
                        and ET.tostring(before.find("pitch")) != ET.tostring(after.find("pitch"))):
                    after.insert(0, ET.Element("chord"))
                    measure.remove(back)
                    repairs.append({"kind": "simultaneous_notes_encoded_as_chord", "part": part_index,
                                    "measure": measure_index, "staff": after.findtext("staff", "1")})
                i += 1
    ET.indent(root)
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode"), repairs


def inspect_xml(xml: str) -> dict:
    """Check actual cursors and simultaneous voices, not the sum of every note."""
    root = ET.fromstring(xml)
    if root.tag != "score-partwise":
        raise ValueError("Expected score-partwise MusicXML")
    issues, events = [], []
    measures = notes = hidden_rests = 0
    for part_index, part in enumerate(root.findall("part"), 1):
        divisions, meter = Fraction(1), None
        for measure_index, measure in enumerate(part.findall("measure"), 1):
            measures += 1
            cursor = last_onset = furthest = Fraction(0)
            intervals = {}
            for child in measure:
                if child.tag == "attributes":
                    divisions = Fraction(child.findtext("divisions", str(divisions)))
                    if divisions <= 0:
                        raise ValueError("MusicXML divisions must be positive")
                    time = child.find("time")
                    if time is not None and time.find("senza-misura") is None:
                        pairs = list(zip(time.findall("beats"), time.findall("beat-type")))
                        meter = sum((sum(Fraction(x) for x in b.text.split("+")) * 4 / Fraction(t.text)
                                     for b, t in pairs), Fraction(0)) if pairs else None
                elif child.tag in ("backup", "forward"):
                    duration = Fraction(child.findtext("duration", "0")) / divisions
                    cursor += duration * (-1 if child.tag == "backup" else 1)
                    furthest = max(cursor, furthest)
                    if cursor < 0:
                        issues.append({"kind": "negative_cursor", "part": part_index, "measure": measure_index})
                elif child.tag == "note":
                    if child.find("grace") is not None:
                        continue
                    duration = Fraction(child.findtext("duration", "0")) / divisions
                    chord = child.find("chord") is not None
                    onset = last_onset if chord else cursor
                    staff, voice = child.findtext("staff", "1"), child.findtext("voice", "1")
                    if duration <= 0:
                        issues.append({"kind": "nonpositive_duration", "part": part_index, "measure": measure_index})
                    if not chord:
                        last_onset = onset
                        cursor += duration
                        spans = intervals.setdefault((staff, voice), [])
                        if any(onset < end and onset + duration > start for start, end in spans):
                            issues.append({"kind": "voice_overlap", "part": part_index, "measure": measure_index,
                                           "staff": staff, "voice": voice})
                        spans.append((onset, onset + duration))
                    furthest = max(furthest, onset + duration)
                    pitch = child.find("pitch")
                    if pitch is not None:
                        notes += 1
                        events.append((part_index, measure_index, staff, str(onset), str(duration),
                                       pitch.findtext("step"), str(Fraction(pitch.findtext("alter", "0"))), pitch.findtext("octave")))
                    elif child.find("rest") is not None and child.get("print-object") == "no":
                        hidden_rests += 1
            if meter and furthest > meter:
                issues.append({"kind": "overfull_measure", "part": part_index, "measure": measure_index,
                               "duration": str(furthest), "expected": str(meter)})
            elif meter and furthest < meter and measure.get("implicit") != "yes":
                issues.append({"kind": "short_measure", "part": part_index, "measure": measure_index,
                               "duration": str(furthest), "expected": str(meter)})
    if not notes:
        issues.append({"kind": "no_pitched_notes"})
    return {"parts": len(root.findall("part")), "measures": measures, "notes": notes,
            "hidden_rests": hidden_rests, "issues": issues, "events": events}


def compare_xml(reference: str, candidate: str) -> dict:
    """Exact note event comparison, not OMR-NED; ignores engraving, rests and voice labels."""
    ref = Counter(inspect_xml(reference)["events"])
    cand = Counter(inspect_xml(candidate)["events"])
    matched = sum((ref & cand).values())
    nr, nc = sum(ref.values()), sum(cand.values())
    precision, recall = matched / nc if nc else 0.0, matched / nr if nr else 0.0
    return {"metric": "exact_note_event_f1", "reference_notes": nr, "candidate_notes": nc,
            "matched": matched, "precision": precision, "recall": recall,
            "f1": 2 * matched / (nr + nc) if nr + nc else 0.0,
            "missing": sum((ref - cand).values()), "extra": sum((cand - ref).values()),
            "scope": "Exact part, measure, staff, onset, duration, spelled pitch. "
                     "Not a perceptual metric; excludes rests, grace notes, ties and engraving."}
