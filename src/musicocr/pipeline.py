from __future__ import annotations

import hashlib
import json
from pathlib import Path
import time
import zipfile

from . import __version__, report
from .device import select_device
from .inputs import Source, crop_job, jobs_for, parse_pages
from .models import sha256, verify_models
from .preprocess import prepare
from .score import compare_xml, inspect_xml, title_xml, normalize_chords
from .annotations import annotation_summary


def atomic_json(path: Path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, default=str))
    temporary.replace(path)


def convert(source_path: Path, out: Path, *, pages=None, regions=None, dpi=240,
            device="auto", preprocess="deskew", compare_raw=False, expected_staves=None,
            threads=4, resume=False, engine="copista") -> dict:
    engine_name = engine
    if engine_name == "legato":
        from .legato import Engine, uncertainties, verify_models as verify_legato
        provenance = verify_legato()
    elif engine_name == "copista":
        from .backend import Engine, uncertainties
        provenance = verify_models()
    else:
        raise ValueError(f"Unknown recognition engine: {engine_name}")
    source_path, out = source_path.resolve(), out.resolve()
    if not source_path.is_file():
        raise FileNotFoundError(source_path)
    selected_device = select_device(device)
    source = Source(source_path, dpi)
    try:
        jobs = jobs_for(source, parse_pages(pages, source.count), regions)
        config = {"version": __version__, "source_sha256": sha256(source_path), "jobs": jobs,
                  "dpi": dpi, "device": selected_device, "preprocess": preprocess,
                  "compare_raw": compare_raw, "expected_staves": expected_staves, "models": provenance, "engine": engine_name}
        config["code_sha256"] = hashlib.sha256(b"".join(p.name.encode() + p.read_bytes()
            for p in sorted(Path(__file__).parent.glob("*.py")))).hexdigest()
        signature = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
        manifest_path = out / "manifest.json"
        old = {}
        if manifest_path.exists():
            old = json.loads(manifest_path.read_text())
            if not resume:
                raise ValueError("Output already has a run. Use --resume for the same settings or a new output directory.")
            if old.get("signature") != signature:
                raise ValueError("Resume settings/source/model differ from this run. Choose a new output directory.")
        elif out.exists() and any(out.iterdir()):
            raise ValueError("Output directory is not empty. Choose an empty directory.")
        (out / "images").mkdir(parents=True, exist_ok=True)
        manifest = {"source": str(source_path), "device": selected_device, "engine": engine_name, "signature": signature,
                    "configuration": config, "results": []}
        previous = {r["id"]: r for r in old.get("results", [])}
        engine = None
        cached_page, page_image = None, None
        for number, job in enumerate(jobs, 1):
            slug = job["id"]
            xml_path = out / f"{slug}.musicxml"
            prior = previous.get(slug)
            if (resume and prior and prior["status"] != "failed" and xml_path.exists()
                    and sha256(xml_path) != prior.get("musicxml_sha256")):
                raise ValueError(f"{xml_path} was changed after export. Preserving your edits; choose a new output directory.")
            if (resume and prior and prior["status"] != "failed" and xml_path.exists()
                    and sha256(xml_path) == prior.get("musicxml_sha256")
                    and (out / f"{slug}.html").exists() and (out / "images" / f"{slug}.png").exists()):
                manifest["results"].append(prior)
                print(f"[{number}/{len(jobs)}] {slug}: resumed", flush=True)
                continue
            print(f"[{number}/{len(jobs)}] {slug}: recognizing on {selected_device}", flush=True)
            start = time.monotonic()
            try:
                if cached_page != job["page"]:
                    page_image = source.render(job["page"])
                    cached_page = job["page"]
                original = crop_job(page_image, job)
                image, prep = prepare(original, preprocess)
                image.save(out / "images" / f"{slug}.png")
                if engine is None:
                    engine = Engine(selected_device, threads)
                xml, rd, structure = engine.transcribe(image)
                (out / f"{slug}.model.musicxml").write_text(xml)
                xml, repairs = normalize_chords(xml)
                xml = title_xml(xml, job["title"])
                validation = inspect_xml(xml)
                validation.pop("events")
                if validation["notes"] == 0:
                    raise ValueError("No pitched notes detected. This may be a cover/text page or a recognition failure.")
                if expected_staves and any(n != expected_staves for n in structure["system_staves"]):
                    validation["issues"].append({"kind": "unexpected_staff_count", "expected": expected_staves,
                                                 "observed": structure["system_staves"]})
                result = {**job, "engine": engine_name, "status": "review_required", "structure": structure,
                          "preprocessing": prep, "validation": validation, "uncertainties": uncertainties(rd),
                          "encoding_repairs": repairs}
                result["annotations"] = annotation_summary(xml)
                if engine_name == "legato":
                    result["annotations"]["recognition"] = "LEGATO predicts fingerings; check each number and note attachment against the scan."
                    (out / f"{slug}.abc").write_text(rd.abc, encoding="utf-8")
                if compare_raw and prep["rotation_degrees"]:
                    raw_xml, _, _ = engine.transcribe(original)
                    (out / f"{slug}.raw.musicxml").write_text(title_xml(raw_xml, job["title"] + " (raw scan)"))
                    result["raw_agreement"] = compare_xml(xml, raw_xml)
                xml_path.write_text(xml)
                result["musicxml_sha256"] = sha256(xml_path)
                error = report.review(out, job, xml, result, image.size)
                if error:
                    validation["issues"].append({"kind": "preview_failed", "message": error})
                result["seconds"] = round(time.monotonic() - start, 2)
                # Save every raw reading for diagnosis, including probabilities and box locations.
                atomic_json(out / f"{slug}.reading.json", {"tokens": rd.tok,
                            "symbols": [s.to_dict() for s in rd.layout.syms],
                            "abc_systems": getattr(rd, "segments", None)})
                print(f"  {validation['notes']} notes; {len(validation['issues'])} structural warnings; "
                      f"{len(result['uncertainties'])} review hints; {result['seconds']}s", flush=True)
            except Exception as e:
                result = {**job, "status": "failed", "error": f"{type(e).__name__}: {e}",
                          "seconds": round(time.monotonic() - start, 2)}
                print(f"  FAILED: {result['error']}", flush=True)
            manifest["results"].append(result)
            atomic_json(manifest_path, manifest)
            report.index(out, manifest)
        atomic_json(manifest_path, manifest)
        report.index(out, manifest)
        with zipfile.ZipFile(out / "musicxml.zip", "w", zipfile.ZIP_DEFLATED) as bundle:
            for r in manifest["results"]:
                if r["status"] != "failed":
                    bundle.write(out / f"{r['id']}.musicxml", f"{r['id']}.musicxml")
        return manifest
    finally:
        source.close()
