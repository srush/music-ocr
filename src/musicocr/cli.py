from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET


def parser():
    ap = argparse.ArgumentParser(description="Local PDF/image → MusicXML with Copista or LEGATO-2, fingering and visual review.")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="Check PyTorch and actual GPU computation")
    sub.add_parser("download-models", help="Download and verify pinned Hugging Face weights")
    run = sub.add_parser("convert", help="Recognize a PDF/image and write MusicXML plus an HTML review")
    run.add_argument("source", type=Path)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--pages", help="One-based PDF pages, e.g. 2-5,8 (default: all)")
    run.add_argument("--regions", type=Path, help="JSON exercise regions for pages with multiple pieces")
    run.add_argument("--dpi", type=int, default=240)
    run.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    run.add_argument("--engine", choices=["copista", "legato"], default="copista")
    run.add_argument("--preprocess", choices=["deskew", "raw"], default="deskew")
    run.add_argument("--compare-raw", action="store_true", help="Also read unrotated images and report disagreement")
    run.add_argument("--expected-staves", type=int, help="Flag systems with a different staff count (piano: 2)")
    run.add_argument("--threads", type=int, default=4)
    run.add_argument("--resume", action="store_true", help="Reuse completed outputs only if source/settings/models match")
    check = sub.add_parser("validate", help="Check MusicXML rhythm/structure; does not prove transcription accuracy")
    check.add_argument("score", type=Path)
    compare = sub.add_parser("compare", help="Compare exact note events against a verified reference")
    compare.add_argument("reference", type=Path)
    compare.add_argument("candidate", type=Path)
    runs = sub.add_parser("compare-runs", help="Compare two runs on identical images; agreement is not accuracy")
    runs.add_argument("first", type=Path)
    runs.add_argument("second", type=Path)
    runs.add_argument("--out", type=Path, required=True)
    review = sub.add_parser("review", help="Run agent-assisted scan review, corrections and checked export")
    review_sub = review.add_subparsers(dest="review_command", required=True)
    start = review_sub.add_parser("start", help="Run both OCR models and create visual review packets")
    start.add_argument("source", type=Path)
    start.add_argument("--out", type=Path, required=True)
    start.add_argument("--pages")
    start.add_argument("--regions", type=Path)
    start.add_argument("--dpi", type=int, default=240)
    start.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    start.add_argument("--preprocess", choices=["deskew", "raw"], default="deskew")
    start.add_argument("--expected-staves", type=int, default=2)
    start.add_argument("--threads", type=int, default=4)
    prepare = review_sub.add_parser("prepare", help="Build review packets from existing runs (first is the base)")
    prepare.add_argument("first", type=Path)
    prepare.add_argument("second", type=Path)
    prepare.add_argument("--out", type=Path, required=True)
    apply = review_sub.add_parser("apply", help="Apply revision-bound measure decisions and render a candidate")
    apply.add_argument("packet_dir", type=Path)
    apply.add_argument("--decisions", type=Path, required=True)
    apply.add_argument("--out", type=Path, required=True)
    finalize = review_sub.add_parser("finalize", help="After inspecting the candidate engraving, validate and package")
    finalize.add_argument("candidate", type=Path)
    finalize.add_argument("--out", type=Path, required=True)
    finalize.add_argument("--reviewer", required=True, help="Who actually inspected the final engraving")
    finalize.add_argument("--default-tempo", type=int, default=80)
    fingers = sub.add_parser("fingerings", help="Create an offline finger-number and hand-reminder editor")
    fingers.add_argument("score", type=Path)
    fingers.add_argument("--out", type=Path, required=True)
    fingers.add_argument("--scan", type=Path)
    annotate = sub.add_parser("annotate", help="Apply a downloaded annotation JSON to its original score")
    annotate.add_argument("score", type=Path)
    annotate.add_argument("--annotations", type=Path, required=True)
    annotate.add_argument("--out", type=Path, required=True)
    pm = sub.add_parser("piano-marvel", help="Prepare XML/MIDI/PDF bundles and assist with uploads")
    pm_sub = pm.add_subparsers(dest="pm_command", required=True)
    bundle = pm_sub.add_parser("prepare", help="Prepare one MusicXML or a whole conversion output directory")
    bundle.add_argument("source", type=Path)
    bundle.add_argument("--out", type=Path, required=True)
    bundle.add_argument("--annotations", type=Path)
    bundle.add_argument("--scan", type=Path)
    bundle.add_argument("--pdf", type=Path)
    bundle.add_argument("--composer", default="")
    bundle.add_argument("--difficulty", type=int, default=4)
    bundle.add_argument("--genre", default="Scales & Exercises")
    bundle.add_argument("--default-tempo", type=int, default=80, help="Quarter-note BPM used only if the XML has no tempo")
    upload = pm_sub.add_parser("upload", help="Fill the real upload form in a visible browser")
    upload.add_argument("directory", type=Path)
    upload.add_argument("--profile", type=Path, default=Path(".musicocr-browser"))
    upload.add_argument("--only", help="Upload only this bundle score ID")
    upload.add_argument("--submit", action="store_true", help="Click Save automatically for each selected score")
    upload.add_argument("--timeout", type=int, default=600)
    upload.add_argument("--retry-pending", action="store_true", help="Retry an unconfirmed upload after checking the site for duplicates")
    return ap


def main(argv=None):
    ap = parser()
    args = ap.parse_args(argv)
    try:
        if args.command == "doctor":
            from .device import doctor
            value = doctor()
        elif args.command == "download-models":
            from .models import download_models
            value = download_models()
        elif args.command == "convert":
            from .pipeline import convert
            if not 72 <= args.dpi <= 600:
                ap.error("--dpi must be between 72 and 600")
            if args.threads < 1 or (args.expected_staves is not None and args.expected_staves < 1):
                ap.error("--threads and --expected-staves must be positive")
            options = vars(args).copy()
            options.pop("command")
            source = options.pop("source")
            manifest = convert(source, **options)
            failures = sum(r["status"] == "failed" for r in manifest["results"])
            print(f"\n{len(manifest['results']) - failures} exports, {failures} failures. Review: {args.out.resolve() / 'index.html'}")
            return 2 if failures else 0
        elif args.command == "validate":
            from .score import read_xml, inspect_xml
            value = inspect_xml(read_xml(args.score))
            value.pop("events")
        elif args.command == "compare":
            from .score import read_xml, compare_xml
            value = compare_xml(read_xml(args.reference), read_xml(args.candidate))
        elif args.command == "fingerings":
            from .annotations import editor
            value = editor(args.score, args.out, args.scan)
        elif args.command == "compare-runs":
            from .comparison import compare_runs
            value = compare_runs(args.first, args.second, args.out)
        elif args.command == "annotate":
            from .annotations import apply_annotations, annotation_summary
            from .score import read_xml
            if args.out.exists():
                raise ValueError("Output exists; choose a new file to preserve your score")
            xml = apply_annotations(read_xml(args.score), json.loads(args.annotations.read_text()))
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(xml, encoding="utf-8")
            value = {"output": str(args.out.resolve()), **annotation_summary(xml)}
        elif args.command == "review":
            from .review import start_review, prepare_reviews, apply_review, finalize_review
            options = vars(args).copy()
            options.pop("command")
            action = options.pop("review_command")
            if action == "start" and (not 72 <= args.dpi <= 600 or args.threads < 1 or args.expected_staves < 1):
                ap.error("--dpi must be 72-600; --threads and --expected-staves must be positive")
            value = {"start": start_review, "prepare": prepare_reviews, "apply": apply_review,
                     "finalize": finalize_review}[action](**options)
        elif args.command == "piano-marvel":
            from .piano_marvel import prepare_bundle, upload_bundle
            options = vars(args).copy()
            options.pop("command")
            options.pop("pm_command")
            value = prepare_bundle(**options) if args.pm_command == "prepare" else upload_bundle(**options)
        print(json.dumps(value, indent=2))
        if args.command == "piano-marvel" and value.get("failures"):
            return 2
        if args.command == "review" and (value.get("failures") or value.get("unresolved") or value.get("validation", {}).get("issues")):
            return 2
        return 2 if args.command == "validate" and value["issues"] else 0
    except (ValueError, OSError, RuntimeError, ImportError, ET.ParseError) as e:
        print(f"musicocr: {e}", file=sys.stderr)
        return 1
