#!/usr/bin/env python3
"""Small, explicitly scoped benchmark against a scan-checked reference.

Reference: PDF page 5, Group I no. 5 'Walking', eight measures. The pitches
and durations below were read from the source scan, not copied from OMR.
This evaluates notes/onsets/durations only. It does not score slurs/fingerings.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from musicocr.models import sha256
from musicocr.score import compare_xml, read_xml


def reference_xml() -> str:
    root = ET.Element("score-partwise", version="4.0")
    work = ET.SubElement(root, "work")
    ET.SubElement(work, "work-title").text = "Walking - scan-checked note reference"
    parts = ET.SubElement(root, "part-list")
    sp = ET.SubElement(parts, "score-part", id="P1")
    ET.SubElement(sp, "part-name").text = "Piano"
    part = ET.SubElement(root, "part", id="P1")
    for i in range(8):
        measure = ET.SubElement(part, "measure", number=str(i + 1))
        if i == 0:
            attrs = ET.SubElement(measure, "attributes")
            ET.SubElement(attrs, "divisions").text = "2"
            key = ET.SubElement(attrs, "key")
            ET.SubElement(key, "fifths").text = "0"
            time = ET.SubElement(attrs, "time")
            ET.SubElement(time, "beats").text = "4"
            ET.SubElement(time, "beat-type").text = "4"
            ET.SubElement(attrs, "staves").text = "2"
            for num, sign, line in [(1, "G", 2), (2, "F", 4)]:
                clef = ET.SubElement(attrs, "clef", number=str(num))
                ET.SubElement(clef, "sign").text = sign
                ET.SubElement(clef, "line").text = str(line)
        for staff, octave in [(1, 4), (2, 3)]:
            if staff == 2:
                backup = ET.SubElement(measure, "backup")
                ET.SubElement(backup, "duration").text = "8"
            if i < 6:
                peak = ["G", "G", "A", "A", "B", "B"][i]
                pitches = list("CDEF" + peak + "FED")
                durations = [1] * 8
                octaves = [octave] * 8
            elif i == 6:
                pitches = list("CDEFGAB")
                durations = [2, 1, 1, 1, 1, 1, 1]
                octaves = [octave] * 7
            else:
                pitches, durations, octaves = ["C", "C"], [4, 4], [octave + 1, octave]
            for step, dur, octv in zip(pitches, durations, octaves):
                note = ET.SubElement(measure, "note")
                pitch = ET.SubElement(note, "pitch")
                ET.SubElement(pitch, "step").text = step
                ET.SubElement(pitch, "octave").text = str(octv)
                ET.SubElement(note, "duration").text = str(dur)
                ET.SubElement(note, "voice").text = str(staff)
                ET.SubElement(note, "type").text = {1: "eighth", 2: "quarter", 4: "half"}[dur]
                ET.SubElement(note, "staff").text = str(staff)
    ET.indent(root)
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--candidate", type=Path, required=True)
    ap.add_argument("--baseline", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path("output/benchmark"))
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    ref = reference_xml()
    (a.out / "walking-reference.musicxml").write_text(ref)
    result = {"sample": "Group I no. 5 Walking, PDF page 5, eight measures, both hands",
              "reference_method": "Pitches and durations manually read from the scan by the assistant; not independently human-adjudicated.",
              "limitations": "One easy exercise, selected during development. Not a held-out benchmark. "
                             "No claim of whole-book accuracy or general superiority. Excludes engraving, ties, rests and fingerings.",
              "candidate": {"path": str(a.candidate), "sha256": sha256(a.candidate),
                            **compare_xml(ref, read_xml(a.candidate))},
              "baseline": {"path": str(a.baseline), "sha256": sha256(a.baseline),
                           **compare_xml(ref, read_xml(a.baseline))}}
    (a.out / "results.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
