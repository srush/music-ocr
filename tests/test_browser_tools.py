"""Optional integration tests against local pages, never the live upload service.

MUSICOCR_BROWSER_EXECUTABLE=/usr/bin/google-chrome python -m pytest tests/test_browser_tools.py
"""
import json
import os
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from musicocr.annotations import editor, apply_annotations
from musicocr.piano_marvel import prepare_bundle, load_bundle, fill_form
from musicocr.score import compare_xml
from test_annotations_upload import XML

pytestmark = pytest.mark.skipif(not os.environ.get("MUSICOCR_BROWSER_EXECUTABLE"), reason="Optional browser integration tests")


@pytest.fixture
def page():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["MUSICOCR_BROWSER_EXECUTABLE"], headless=True)
        page = browser.new_page(accept_downloads=True)
        yield page
        browser.close()


def test_offline_editor_downloads_preserve_notes_and_match_python(page, tmp_path):
    source = tmp_path / "score.musicxml"
    source.write_text(XML)
    result = editor(source, tmp_path / "editor")
    page.goto(Path(result["editor"]).as_uri())
    page.get_by_label("p1-m1-n2 E4 finger", exact=True).fill("3")
    page.get_by_label("p1-m1-n3 C3 reminder", exact=True).fill("LH: hold C")
    with page.expect_download() as download:
        page.get_by_role("button", name="Download annotation file", exact=True).click()
    data = json.loads(Path(download.value.path()).read_text())
    with page.expect_download() as download:
        page.get_by_role("button", name="Download edited MusicXML", exact=True).click()
    xml = Path(download.value.path()).read_text()
    assert compare_xml(XML, xml)["f1"] == 1
    python_result = ET.fromstring(apply_annotations(XML, data))
    browser_result = ET.fromstring(xml)
    for query in (".//fingering", ".//lyric", ".//slur"):
        assert [ET.tostring(n) for n in python_result.findall(query)] == [ET.tostring(n) for n in browser_result.findall(query)]
    page.reload()
    assert page.get_by_label("p1-m1-n2 E4 finger", exact=True).input_value() == "3"


def test_upload_form_selects_matching_xml_midi_pdf(page, tmp_path):
    from PIL import Image
    source = tmp_path / "score.musicxml"
    source.write_text(XML)
    scan = tmp_path / "scan.png"
    Image.new("RGB", (500, 200), "white").save(scan)
    folder = tmp_path / "bundle"
    prepare_bundle(source, folder, composer="Test Composer", scan=scan)
    item = load_bundle(folder)["items"][0]
    # The selectors below were observed on Piano Marvel's real form on 2026-12-05.
    form = '''<input id="PieceTitle"><input id="PieceComposer"><input id="PieceDefaultTempo">
    <select id="PieceDifficulty"><option>4</option></select><select id="genres"><option>Scales &amp; Exercises</option></select>
    <input type="file" name="data[Piece][xml_file]"><input type="file" name="data[Piece][midi_file]">
    <input type="file" name="data[Piece][pdf_file]"><button>Save</button>'''
    root = '''<button id="new-song-button" onclick="document.querySelector('iframe').src='/uploads/editSong/'">New song</button><iframe></iframe>'''
    page.route("http://musicocr.test/**", lambda route: route.fulfill(content_type="text/html", body=form if "editSong" in route.request.url else root))
    page.goto("http://musicocr.test/uploads")
    frame = fill_form(page, folder, item)
    assert frame.locator("#PieceComposer").input_value() == "Test Composer"
    for kind, field in (("musicxml", "xml_file"), ("midi", "midi_file"), ("pdf", "pdf_file")):
        names = frame.locator(f'input[name="data[Piece][{field}]"]').evaluate("e => Array.from(e.files).map(f => f.name)")
        assert names == [Path(item["files"][kind]).name]
