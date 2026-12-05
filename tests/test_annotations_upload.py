import json
from pathlib import Path
import xml.etree.ElementTree as ET

from PIL import Image
import pytest

from musicocr.annotations import apply_annotations, fingerprint, note_rows, editor
from musicocr.piano_marvel import prepare_bundle, load_bundle
from musicocr.score import compare_xml

XML = '''<score-partwise version="4.0"><part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
<part id="P1"><measure number="1"><attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time><staves>2</staves></attributes>
<note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>whole</type><staff>1</staff>
<notations><slur type="start" number="1"/><technical><fingering placement="above" substitution="yes">1</fingering></technical></notations>
<lyric number="1"><text>Original lyric</text></lyric></note>
<note><chord/><pitch><step>E</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>whole</type><staff>1</staff></note>
<backup><duration>4</duration></backup>
<note><pitch><step>C</step><octave>3</octave></pitch><duration>4</duration><voice>2</voice><type>whole</type><staff>2</staff></note>
</measure></part></score-partwise>'''


def annotations(edits):
    return {"version": 1, "source_sha256": fingerprint(XML), "edits": edits}


def test_note_addressing_preserves_chords_music_and_other_annotations():
    data = annotations([{"id": "p1-m1-n2", "finger": "3"},
                        {"id": "p1-m1-n3", "finger": "5", "reminder": "LH: hold C"}])
    changed = apply_annotations(XML, data)
    assert compare_xml(XML, changed)["f1"] == 1
    root = ET.fromstring(changed)
    assert root.find(".//slur").get("type") == "start"
    original = root.find(".//fingering")
    assert original.text == "1" and original.get("substitution") == "yes"
    assert root.findtext(".//lyric[@number='1']/text") == "Original lyric"
    assert root.findtext(".//lyric[@name='musicocr-hand-reminder']/text") == "LH: hold C"
    assert [r["finger"] for r in note_rows(changed)] == ["1", "3", "5"]


def test_remove_finger_without_removing_other_notations():
    changed = apply_annotations(XML, annotations([{"id": "p1-m1-n1", "finger": ""}]))
    assert ET.fromstring(changed).find(".//fingering") is None
    assert ET.fromstring(changed).find(".//slur") is not None


def test_annotations_are_bound_to_score_revision():
    with pytest.raises(ValueError, match="different score"):
        apply_annotations(XML.replace("<step>E", "<step>F"), annotations([]))
    for edits in [[{"id": "missing", "finger": "2"}], [{"id": "p1-m1-n1", "finger": "8"}]]:
        with pytest.raises(ValueError):
            apply_annotations(XML, annotations(edits))


def test_bundle_keeps_fingerings_and_generates_matching_midi(tmp_path):
    from music21 import converter
    source = tmp_path / "score.musicxml"
    source.write_text(XML)
    image = tmp_path / "scan.png"
    Image.new("RGB", (800, 200), "white").save(image)
    out = tmp_path / "bundle"
    result = prepare_bundle(source, out, scan=image)
    assert result["prepared"] == 1 and not result["failures"]
    bundle = load_bundle(out)
    item = bundle["items"][0]
    xml = (out / item["files"]["musicxml"]).read_text()
    assert compare_xml(XML, xml)["f1"] == 1
    assert ET.fromstring(xml).find(".//fingering").get("substitution") == "yes"
    playback = converter.parse(out / item["files"]["midi"], quantizePost=False)
    actual = [(n.offset, n.quarterLength, p.midi) for n in playback.flatten().notes for p in n.pitches]
    assert sorted(actual) == [(0, 4, 48), (0, 4, 60), (0, 4, 64)]
    assert (out / item["files"]["pdf"]).read_bytes().startswith(b"%PDF")
    (out / item["files"]["musicxml"]).write_text(xml.replace("<step>E", "<step>F"))
    with pytest.raises(ValueError, match="changed or missing"):
        load_bundle(out)


def test_bundle_blocks_path_escape_and_reports_invalid_score(tmp_path):
    source = tmp_path / "score.musicxml"
    source.write_text(XML)
    out = tmp_path / "bundle"
    prepare_bundle(source, out)
    bundle = json.loads((out / "bundle.json").read_text())
    bundle["items"][0]["files"]["musicxml"] = "../score.musicxml"
    (out / "bundle.json").write_text(json.dumps(bundle))
    with pytest.raises(ValueError, match="changed or missing"):
        load_bundle(out)
    source.write_text("<invalid>")
    result = prepare_bundle(source, tmp_path / "broken")
    assert result["prepared"] == 0 and len(result["failures"]) == 1


def test_editor_escapes_embedded_xml_and_keeps_original(tmp_path):
    source = tmp_path / "score.musicxml"
    dangerous = XML.replace("Original lyric", "&lt;/script&gt;&lt;script&gt;alert(1)&lt;/script&gt;")
    source.write_text(dangerous)
    result = editor(source, tmp_path / "editor")
    page = Path(result["editor"]).read_text()
    assert "</script><script>alert(1)" not in page
    assert source.read_text() == dangerous


def test_legato_rejects_abc_file_includes():
    from musicocr.legato import abc_to_xml
    with pytest.raises(ValueError, match="file-include"):
        abc_to_xml("X:1\n%%abc-include /private/file\nK:C\nC4|")
