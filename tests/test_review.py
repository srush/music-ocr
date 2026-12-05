import json
from pathlib import Path
import xml.etree.ElementTree as ET

from PIL import Image
import pytest

from musicocr.models import sha256
from musicocr.review import (CHECKS, apply_review, finalize_review, inventory,
                             prepare_reviews, verify_playback)
from musicocr.score import compare_xml


def note(step="C", duration=4, finger=None, voice=1):
    return f'''<note><pitch><step>{step}</step><octave>4</octave></pitch><duration>{duration}</duration>
    <voice>{voice}</voice><type>{'whole' if duration == 4 else 'half'}</type><staff>1</staff>
    {f'<notations><technical><fingering>{finger}</fingering></technical></notations>' if finger else ''}</note>'''


def score(body):
    return f'''<score-partwise version="4.0"><part-list><score-part id="P1"><part-name>Piano</part-name>
    </score-part></part-list><part id="P1"><measure number="1"><attributes><divisions>1</divisions>
    <time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>G</sign><line>2</line></clef></attributes>
    {body}</measure></part></score-partwise>'''


def run(folder, xml, engine):
    folder.mkdir()
    (folder / "images").mkdir()
    Image.new("RGB", (640, 240), "white").save(folder / "images/exercise.png")
    (folder / "exercise.musicxml").write_text(xml)
    (folder / "manifest.json").write_text(json.dumps({"engine": engine,
        "configuration": {"source_sha256": "same-source", "models": {"revision": "test"}},
        "results": [{"id": "exercise", "title": "Test exercise", "page": 1, "status": "review_required",
                     "musicxml_sha256": sha256(folder / "exercise.musicxml"), "structure": {}}]}))


def packet(tmp_path, base=None, alternate=None):
    run(tmp_path / "base", base or score(note()), "copista")
    run(tmp_path / "alternate", alternate or score(note(finger=1)), "legato")
    prepare_reviews(tmp_path / "base", tmp_path / "alternate", tmp_path / "packets")
    return tmp_path / "packets/exercise"


def checked(folder, replacement=None):
    path = folder / "decisions.json"
    decisions = json.loads(path.read_text())
    decisions["reviewer"] = "Test reviewer"
    for item in decisions["measures"]:
        item.update(status="checked", checks=CHECKS, evidence="Checked all symbols against the test scan.")
        if replacement:
            item.update(replacement_xml=replacement, reason="Restore the note and printed finger from the scan.")
    path.write_text(json.dumps(decisions))
    return path


def test_packet_preserves_base_and_never_promotes_proposed_fingers(tmp_path):
    folder = packet(tmp_path)
    data = json.loads((folder / "packet.json").read_text())
    m = data["measures"][0]
    assert len(m["fingering_proposals"]) == 1
    assert m["fingering_proposals"][0]["status"] == "unverified_proposal"
    assert "fingering" not in (folder / "base.musicxml").read_text()
    assert json.loads((folder / "decisions.json").read_text())["measures"][0]["status"] == "pending"


def test_duplicate_voices_and_timing_gaps_are_flagged_not_auto_corrected(tmp_path):
    base = score(note(duration=2) + '<forward><duration>2</duration></forward>')
    alternate = score(note(duration=2, finger=1) + '<backup><duration>2</duration></backup>' + note(duration=2, finger=2, voice=2))
    folder = packet(tmp_path, base, alternate)
    m = json.loads((folder / "packet.json").read_text())["measures"][0]
    assert "duplicate_note_events" in m["reasons"]
    assert "explicit_timing_gap" in m["reasons"]
    assert not m["fingering_proposals"]
    assert (folder / "base.musicxml").read_text() == base


def test_fingering_transfer_requires_exact_pitch_and_onset(tmp_path):
    folder = packet(tmp_path, score(note("C")), score(note("D", finger=2)))
    m = json.loads((folder / "packet.json").read_text())["measures"][0]
    assert "note_or_rest_disagreement" in m["reasons"]
    assert not m["fingering_proposals"]


def test_structural_problems_flagged_even_when_models_agree(tmp_path):
    xml = score(note(duration=6))
    folder = packet(tmp_path, xml, xml)
    m = json.loads((folder / "packet.json").read_text())["measures"][0]
    assert "structural_warning" in m["reasons"]
    assert "note_or_rest_disagreement" not in m["reasons"]
    assert m["structural_warnings"][0][0]["kind"] == "overfull_measure"


def test_changed_images_and_edited_runs_rejected_without_partial_packets(tmp_path):
    folder = packet(tmp_path)
    Image.new("RGB", (640, 240), "black").save(tmp_path / "alternate/images/exercise.png")
    with pytest.raises(ValueError, match="Input images differ"):
        prepare_reviews(tmp_path / "base", tmp_path / "alternate", tmp_path / "bad")
    assert not (tmp_path / "bad").exists()
    (folder / "base.musicxml").write_text(score(note("D")))
    with pytest.raises(ValueError, match="input changed"):
        apply_review(folder, checked(folder), tmp_path / "candidate")


def test_revision_binding_missing_decisions_and_missing_checks(tmp_path):
    folder = packet(tmp_path)
    path = checked(folder)
    original = json.loads(path.read_text())
    for changed, message in [({**original, "packet_sha256": "old"}, "different review packet"),
                             ({**original, "measures": []}, "every base measure")]:
        path.write_text(json.dumps(changed))
        with pytest.raises(ValueError, match=message):
            apply_review(folder, path, tmp_path / "candidate")
    original["measures"][0]["checks"] = ["pitches"]
    path.write_text(json.dumps(original))
    with pytest.raises(ValueError, match="all checks"):
        apply_review(folder, path, tmp_path / "candidate")


def test_uncertain_candidate_cannot_be_finalized(tmp_path):
    folder = packet(tmp_path)
    path = folder / "decisions.json"
    data = json.loads(path.read_text()); data["reviewer"] = "Test reviewer"
    data["measures"][0]["status"] = "uncertain"
    path.write_text(json.dumps(data))
    apply_review(folder, path, tmp_path / "candidate")
    with pytest.raises(ValueError, match="Unresolved"):
        finalize_review(tmp_path / "candidate", tmp_path / "final", reviewer="Test reviewer")
    assert not (tmp_path / "final").exists()


def test_gap_correction_fingerings_audit_and_verified_bundle(tmp_path):
    base = score(note(duration=2) + '<forward><duration>2</duration></forward>')
    fixed = score(note(duration=2, finger=1) + note("D", duration=2, finger=2))
    folder = packet(tmp_path, base, fixed)
    replacement = ET.tostring(ET.fromstring(fixed).find("part/measure"), encoding="unicode")
    apply_review(folder, checked(folder, replacement), tmp_path / "candidate")
    result = finalize_review(tmp_path / "candidate", tmp_path / "final", reviewer="Test reviewer")
    assert result["notes"] == 2 and result["fingerings"] == 2
    assert result["playback"]["xml_import_pitch_onset_match"]
    assert result["playback"]["note_attacks"] == 2
    assert compare_xml(fixed, (tmp_path / "final/score.musicxml").read_text())["f1"] == 1
    audit = json.loads((tmp_path / "final/audit.json").read_text())
    assert len(audit["changes"]) == 1 and audit["note_event_change"]["extra"] == 1
    assert (tmp_path / "final/piano-marvel/piano-marvel.zip").is_file()
    assert (folder / "base.musicxml").read_text() == base


def test_invalid_correction_and_tampered_candidate_do_not_finalize(tmp_path):
    folder = packet(tmp_path)
    invalid = ET.fromstring(score(note(duration=6))).find("part/measure")
    apply_review(folder, checked(folder, ET.tostring(invalid, encoding="unicode")), tmp_path / "candidate")
    with pytest.raises(ValueError, match="validation issues"):
        finalize_review(tmp_path / "candidate", tmp_path / "bad", reviewer="Test reviewer")
    (tmp_path / "candidate/score.musicxml").write_text(score(note()))
    with pytest.raises(ValueError, match="input changed"):
        finalize_review(tmp_path / "candidate", tmp_path / "bad", reviewer="Test reviewer")


def test_midi_verification_rejects_wrong_pitch(tmp_path):
    from musicocr.piano_marvel import prepare_bundle
    source = tmp_path / "score.musicxml"
    source.write_text(score(note("D")))
    prepare_bundle(source, tmp_path / "bundle")
    with pytest.raises(ValueError, match="MIDI pitch/onset mismatch"):
        verify_playback(score(note("C")), tmp_path / "bundle/score/score.mid")


def test_repeated_music_and_tied_notes_verify_as_played(tmp_path):
    from musicocr.piano_marvel import prepare_bundle
    first = note(duration=4).replace('<voice>', '<tie type="start"/><voice>')
    second = note(duration=4).replace('<voice>', '<tie type="stop"/><voice>')
    xml = score(first).replace('</measure>', '</measure><measure number="2">' + second + '</measure>')
    source = tmp_path / "score.musicxml"; source.write_text(xml)
    prepare_bundle(source, tmp_path / "ties")
    assert verify_playback(xml, tmp_path / "ties/score/score.mid")["note_attacks"] == 1
    repeat = score(note()).replace('<attributes>', '<barline location="left"><repeat direction="forward"/></barline><attributes>')
    repeat = repeat.replace('</measure>', '<barline location="right"><repeat direction="backward"/></barline></measure>')
    source.write_text(repeat)
    prepare_bundle(source, tmp_path / "repeats")
    assert verify_playback(repeat, tmp_path / "repeats/score/score.mid")["note_attacks"] == 2


def test_inventory_keeps_rational_rhythm_chords_rests_and_grace():
    body = '<note><grace/><pitch><step>D</step><octave>4</octave></pitch><staff>1</staff></note>'
    body += '<note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><staff>1</staff></note>'
    body += '<note><chord/><pitch><step>E</step><octave>4</octave></pitch><duration>1</duration><staff>1</staff></note>'
    body += '<note><rest/><duration>11</duration><staff>1</staff></note>'
    xml = score(body).replace('<divisions>1</divisions>', '<divisions>3</divisions>')
    rows = inventory(xml)["p1-m1"]
    assert rows[0]["kind"] == "grace"
    assert rows[1]["onset"] == rows[2]["onset"] == "0"
    assert rows[1]["duration"] == rows[2]["duration"] == "1/3"
    assert rows[3]["kind"] == "rest" and rows[3]["onset"] == "1/3"
