"""Matching MusicXML/MIDI packages and a visible Piano Marvel upload assistant."""
from __future__ import annotations

import html
import json
from pathlib import Path
import shutil
import tempfile
import time
import warnings
import xml.etree.ElementTree as ET
import zipfile

from .annotations import annotation_summary, apply_annotations
from .models import sha256
from .report import shell
from .score import inspect_xml, read_xml

UPLOAD_URL = "https://pianomarvel.com/uploads"


def add_default_tempo(xml: str, bpm: int) -> str:
    root = ET.fromstring(xml)
    if root.find(".//sound[@tempo]") is None and root.find(".//metronome") is None:
        measure = root.find("part/measure")
        if measure is None:
            raise ValueError("Score has no measures")
        direction = ET.Element("direction")
        metronome = ET.SubElement(ET.SubElement(direction, "direction-type"), "metronome")
        ET.SubElement(metronome, "beat-unit").text = "quarter"
        ET.SubElement(metronome, "per-minute").text = str(bpm)
        ET.SubElement(direction, "sound", tempo=str(bpm))
        index = next((i for i, c in enumerate(measure) if c.tag not in ("print", "attributes")), len(measure))
        measure.insert(index, direction)
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode")


def scan_pdf(image_path: Path, pdf_path: Path):
    from PIL import Image
    from reportlab.pdfgen import canvas
    from reportlab.lib.utils import ImageReader
    with Image.open(image_path) as im:
        width, height = im.size
        page_w = 595.28
        page_h = max(160, (page_w - 36) * height / width + 36)
        c = canvas.Canvas(str(pdf_path), pagesize=(page_w, page_h))
        c.setTitle("Original scan — printed fingering and performance instructions")
        c.drawImage(ImageReader(im), 18, 18, width=page_w - 36, height=page_h - 36, preserveAspectRatio=True, anchor="c")
        c.save()


def _inputs(source: Path):
    if source.is_file():
        yield source, {}, source.parent / "images" / f"{source.stem}.png"
    elif source.is_dir():
        manifest_path = source / "manifest.json"
        if manifest_path.exists():
            for result in json.loads(manifest_path.read_text())["results"]:
                if result["status"] != "failed":
                    slug = result["id"]
                    if Path(slug).name != slug:
                        raise ValueError("Invalid score ID in manifest")
                    yield source / f"{slug}.musicxml", result, source / "images" / f"{slug}.png"
        else:
            for path in sorted(source.iterdir()):
                if path.suffix.lower() in (".musicxml", ".xml", ".mxl") and not path.stem.endswith((".model", ".raw")):
                    yield path, {}, source / "images" / f"{path.stem}.png"
    else:
        raise FileNotFoundError(source)


def prepare_bundle(source: Path, out: Path, *, annotations: Path | None = None,
                   scan: Path | None = None, pdf: Path | None = None, composer: str = "",
                   difficulty: int = 4, genre: str = "Scales & Exercises", default_tempo: int = 80) -> dict:
    from music21 import converter, midi, tempo
    if not 1 <= difficulty <= 18 or not 30 <= default_tempo <= 240:
        raise ValueError("Difficulty must be 1–18 and default tempo 30–240")
    inputs = list(_inputs(source))
    if not inputs:
        raise ValueError("No MusicXML files found")
    if len(inputs) != 1 and any((annotations, scan, pdf)):
        raise ValueError("--annotations, --scan and --pdf apply to one score at a time")
    if out.exists():
        raise ValueError("Bundle output already exists; choose a new directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    manifest = {"version": 1, "items": [], "failures": [], "upload_url": UPLOAD_URL}
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".piano-marvel-") as tmp:
        stage = Path(tmp)
        used = set()
        for path, result, detected_scan in inputs:
            slug = path.stem
            if slug in used:
                raise ValueError(f"Duplicate score basename: {slug}")
            used.add(slug)
            folder = stage / slug
            folder.mkdir()
            try:
                xml = read_xml(path)
                if annotations:
                    xml = apply_annotations(xml, json.loads(annotations.read_text()))
                xml = add_default_tempo(xml, default_tempo)
                validation = inspect_xml(xml)
                validation.pop("events")
                if not validation["notes"]:
                    raise ValueError("No pitched notes")
                root = ET.fromstring(xml)
                title = root.findtext("work/work-title") or root.findtext("movement-title") or result.get("title") or slug
                creator = composer or root.findtext("identification/creator[@type='composer']", "")
                xml_path, midi_path = folder / f"{slug}.musicxml", folder / f"{slug}.mid"
                # Keep the original XML tree, including fingering, lyrics and directions.
                # music21 is only used to derive the companion playback file.
                xml_path.write_text(xml, encoding="utf-8")
                with warnings.catch_warnings(record=True) as playback_warnings:
                    warnings.simplefilter("always")
                    score = converter.parseData(xml, format="musicxml")
                validation["issues"].extend(
                    {"kind": "playback_import_warning", "message": message}
                    for message in sorted({str(w.message) for w in playback_warnings})
                )
                marks = list(score.recurse().getElementsByClass(tempo.MetronomeMark))
                bpm = marks[0].getQuarterBPM() if marks else default_tempo
                has_repeats = root.find(".//repeat") is not None or root.find(".//ending") is not None
                playback = score.expandRepeats() if has_repeats else score
                mf = midi.translate.streamToMidiFile(playback, addStartDelay=False)
                mf.open(str(midi_path), "wb")
                try:
                    mf.write()
                finally:
                    mf.close()
                files = {"musicxml": f"{slug}/{xml_path.name}", "midi": f"{slug}/{midi_path.name}"}
                selected_scan = scan or (detected_scan if detected_scan.exists() else None)
                if pdf or selected_scan:
                    pdf_path = folder / f"{slug}.source.pdf"
                    if pdf:
                        shutil.copyfile(pdf, pdf_path)
                    else:
                        scan_pdf(selected_scan, pdf_path)
                    files["pdf"] = f"{slug}/{pdf_path.name}"
                item = {"id": slug, "title": title, "composer": creator, "difficulty": difficulty,
                        "genre": genre, "tempo": round(bpm or default_tempo), "files": files,
                        "sha256": {kind: sha256(stage / name) for kind, name in files.items()},
                        "source_sha256": sha256(path), "annotations": annotation_summary(xml),
                        "validation": validation, "status": "prepared"}
                manifest["items"].append(item)
            except Exception as exc:
                shutil.rmtree(folder)
                manifest["failures"].append({"id": slug, "error": str(exc)})
        (stage / "bundle.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        rows = []
        for item in manifest["items"]:
            links = " · ".join(f'<a download href="{html.escape(name, quote=True)}">{kind.upper()}</a>' for kind, name in item["files"].items())
            rows.append(f'<tr><td>{html.escape(item["title"])}</td><td>{item["annotations"]["fingerings"]}</td>'
                        f'<td>{len(item["validation"]["issues"])}</td><td>{links}</td></tr>')
        errors = "".join(f'<li>{html.escape(f["id"])}: {html.escape(f["error"])}</li>' for f in manifest["failures"])
        body = f'''<p class="eyebrow">MusicOCR / Piano Marvel</p><h1>Your upload files.</h1>
<p>{len(rows)} prepared scores · {len(manifest['failures'])} failures. Review the notation before uploading.
The XML carries fingerings; MIDI carries playback. The optional PDF keeps the original printed reminders.</p>
<p><a href="{UPLOAD_URL}" target="_blank" rel="noopener">Open Piano Marvel uploads</a> ·
<a download href="piano-marvel.zip">Download all files</a></p>
<p>Use <code>musicocr piano-marvel upload /path/to/this/bundle</code> to fill in the upload form.
The assistant opens a visible browser and waits for you to click Save for each score.</p>
<div class="panel"><table><tr><th>Score</th><th>Finger numbers</th><th>Warnings</th><th>Files</th></tr>{''.join(rows)}</table></div><ul>{errors}</ul>'''
        (stage / "index.html").write_text(shell("Piano Marvel upload bundle", body), encoding="utf-8")
        with zipfile.ZipFile(stage / "piano-marvel.zip", "w", zipfile.ZIP_DEFLATED) as archive:
            for item in manifest["items"]:
                for name in item["files"].values():
                    archive.write(stage / name, name)
            archive.write(stage / "bundle.json", "bundle.json")
        shutil.copytree(stage, out)
    return {"bundle": str(out.resolve()), "prepared": len(manifest["items"]), "failures": manifest["failures"]}


def load_bundle(directory: Path) -> dict:
    root = directory.resolve()
    manifest = json.loads((root / "bundle.json").read_text())
    if manifest.get("version") != 1 or not manifest.get("items"):
        raise ValueError("Not a prepared Piano Marvel bundle")
    ids = set()
    for item in manifest["items"]:
        if item["id"] in ids or not {"musicxml", "midi"} <= item["files"].keys():
            raise ValueError("Duplicate ID or missing XML/MIDI in bundle")
        ids.add(item["id"])
        for kind, filename in item["files"].items():
            path = (root / filename).resolve()
            if not path.is_relative_to(root) or not path.is_file() or sha256(path) != item["sha256"][kind]:
                raise ValueError(f"Bundle file changed or missing: {filename}. Prepare a new bundle so XML and MIDI match.")
    return manifest


def fill_form(page, directory: Path, item: dict):
    page.locator("#new-song-button").click()
    frame = page.frame_locator('iframe[src*="/uploads/editSong/"]')
    frame.locator("#PieceTitle").fill(item["title"])
    frame.locator("#PieceComposer").fill(item["composer"])
    frame.locator("#PieceDifficulty").select_option(str(item["difficulty"]))
    frame.locator("#PieceDefaultTempo").fill(str(item["tempo"]))
    frame.locator("#genres").select_option(label=item["genre"])
    for kind, field in (("musicxml", "xml_file"), ("midi", "midi_file"), ("pdf", "pdf_file")):
        if kind in item["files"]:
            frame.locator(f'input[name="data[Piece][{field}]"]').set_input_files(str((directory / item["files"][kind]).resolve()))
    return frame


def _journal(path: Path, state: dict):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, indent=2), encoding="utf-8")
    temporary.replace(path)


def upload_bundle(directory: Path, *, profile: Path, only: str | None = None,
                  submit: bool = False, timeout: int = 600, retry_pending: bool = False) -> dict:
    try:
        from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
    except ImportError as exc:
        raise RuntimeError('Install the upload extra: pip install -e ".[upload]"; python -m playwright install chromium') from exc
    manifest = load_bundle(directory)
    selected = [x for x in manifest["items"] if only is None or x["id"] == only]
    if not selected:
        raise ValueError(f"Score not found in bundle: {only}")
    if timeout < 1:
        raise ValueError("Timeout must be positive")
    state_path = directory / "upload-state.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    with sync_playwright() as pw:
        context = pw.chromium.launch_persistent_context(str(profile.resolve()), headless=False)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(UPLOAD_URL)
            print("Log in to Piano Marvel in the opened browser if needed.", flush=True)
            page.locator("#new-song-button").wait_for(timeout=timeout * 1000)
            for item in selected:
                prior = state.get(item["id"], {})
                if prior.get("status") == "uploaded":
                    print(f"Already uploaded: {item['title']}", flush=True)
                    continue
                if prior.get("status") == "pending" and not retry_pending:
                    raise ValueError(f"{item['id']} may already have uploaded. Check Piano Marvel before --retry-pending.")
                links = page.locator('#uploads-list a[href*="/uploads/pieceRedirect/"]')
                before = set(links.evaluate_all("es => es.map(e => e.getAttribute('href'))"))
                frame = fill_form(page, directory, item)
                state[item["id"]] = {"status": "pending", "title": item["title"]}
                _journal(state_path, state)
                if submit:
                    frame.get_by_role("button", name="Save", exact=True).click()
                else:
                    print(f"Review {item['title']} in the browser and click Save. Waiting up to {timeout}s…", flush=True)
                deadline = time.monotonic() + timeout
                found = None
                while time.monotonic() < deadline:
                    current = links.evaluate_all("es => es.map(e => ({url:e.getAttribute('href'), text:e.closest('.piece').innerText}))")
                    candidates = [x for x in current if x["url"] not in before and x["text"].split('\t')[0].strip() == item["title"]]
                    if len(candidates) == 1:
                        found = candidates[0]["url"]
                        break
                    page.wait_for_timeout(500)
                if found is None:
                    raise RuntimeError("Upload not confirmed in My Uploads. Check the site; pending state prevents automatic duplicates.")
                state[item["id"]] = {"status": "uploaded", "title": item["title"], "url": "https://pianomarvel.com" + found}
                _journal(state_path, state)
                print(f"Uploaded: {item['title']}", flush=True)
                # Successful saves may leave the edit modal open. Reload the library
                # before opening the next new-song form, without touching old uploads.
                page.goto(UPLOAD_URL)
                page.locator("#new-song-button").wait_for(timeout=timeout * 1000)
        except PlaywrightTimeout as exc:
            raise RuntimeError("Piano Marvel form timed out. Log in or check for a changed site layout; upload state has been retained.") from exc
        finally:
            context.close()
    return {"state": str(state_path.resolve()), "uploaded": sum(x.get("status") == "uploaded" for x in state.values())}
