#!/usr/bin/env python3
"""Scan-checked Walking finger numbers, including their note attachments.

Seventeen printed numbers, read manually from PDF page 5 by the assistant.
Development example, not independent human adjudication or a general benchmark.
"""
import argparse
from collections import Counter
from fractions import Fraction
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from musicocr.score import read_xml


def fingers(xml):
    result = Counter()
    for part in ET.fromstring(xml).findall("part"):
        divisions = Fraction(1)
        for mi, measure in enumerate(part.findall("measure"), 1):
            cursor = last = Fraction(0)
            for e in measure:
                if e.tag == "attributes" and e.find("divisions") is not None:
                    divisions = Fraction(e.findtext("divisions"))
                elif e.tag in ("backup", "forward"):
                    cursor += Fraction(e.findtext("duration")) / divisions * (-1 if e.tag == "backup" else 1)
                elif e.tag == "note":
                    onset = last if e.find("chord") is not None else cursor
                    if e.find("chord") is None:
                        last = onset
                        cursor += Fraction(e.findtext("duration", "0")) / divisions
                    for f in e.findall("notations/technical/fingering"):
                        result[(mi, e.findtext("staff", "1"), str(onset), f.text)] += 1
    return result


def reference():
    events = [(1, "1", "0", "1"), (7, "1", "3/2", "3"), (7, "1", "2", "1"),
              (8, "1", "0", "5"), (7, "2", "3", "3")]
    for measure in (3, 4, 5, 6):
        events.extend((measure, "1", onset, finger) for onset, finger in (("3/2", "4"), ("2", "5"), ("5/2", "4")))
    return Counter(events)


def evaluate(path):
    expected, actual = reference(), fingers(read_xml(path))
    matches = sum((expected & actual).values())
    return {"reference": sum(expected.values()), "predicted": sum(actual.values()), "matched": matches,
            "f1": 2 * matches / (sum(expected.values()) + sum(actual.values())),
            "missing_or_wrong_attachment": list((expected - actual).elements()),
            "extra_or_wrong_attachment": list((actual - expected).elements())}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("scores", type=Path, nargs="+")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    value = {p.name: evaluate(p) for p in args.scores}
    text = json.dumps(value, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)
    print(text)
