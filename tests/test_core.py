from pathlib import Path
import json
import zipfile

import numpy as np
from PIL import Image, ImageDraw
import pytest

from musicocr.inputs import parse_pages, jobs_for, crop_job, safe_slug
from musicocr.preprocess import deskew
from musicocr.score import inspect_xml, compare_xml, read_xml, normalize_chords


def score(body, implicit="no"):
    return f'''<score-partwise version="4.0"><part-list><score-part id="P1"><part-name>Piano</part-name>
    </score-part></part-list><part id="P1"><measure number="1" implicit="{implicit}"><attributes>
    <divisions>12</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
    {body}</measure></part></score-partwise>'''


def note(duration=48, step="C", staff=1, chord=False):
    return f'''<note>{'<chord/>' if chord else ''}<pitch><step>{step}</step><octave>4</octave></pitch>
    <duration>{duration}</duration><voice>{staff}</voice><staff>{staff}</staff></note>'''


def test_chords_and_simultaneous_hands_are_not_counted_sequentially():
    xml = score(note() + note(step="E", chord=True) + "<backup><duration>48</duration></backup>" + note(staff=2))
    result = inspect_xml(xml)
    assert result["notes"] == 3
    assert result["issues"] == []
    assert {e[3] for e in result["events"]} == {"0"}


def test_overfull_short_pickup_and_negative_cursor():
    assert inspect_xml(score(note(60)))["issues"][0]["kind"] == "overfull_measure"
    assert inspect_xml(score(note(12)))["issues"][0]["kind"] == "short_measure"
    assert inspect_xml(score(note(12), "yes"))["issues"] == []
    assert any(i["kind"] == "negative_cursor" for i in inspect_xml(score("<backup><duration>12</duration></backup>" + note()))["issues"])


def test_triplets_keep_exact_fractional_onsets():
    xml = score(note(4) * 12)
    result = inspect_xml(xml)
    assert result["issues"] == []
    assert result["events"][1][3:5] == ("1/3", "1/3")


def test_balanced_measures_can_still_have_wrong_notes():
    a, b = score(note()), score(note(step="D"))
    assert not inspect_xml(a)["issues"] and not inspect_xml(b)["issues"]
    assert compare_xml(a, a)["f1"] == 1
    assert compare_xml(a, b)["f1"] == 0


def test_comparison_counts_duplicate_events():
    a, b = score(note()), score(note() + note(chord=True))
    assert compare_xml(a, b)["f1"] == pytest.approx(2 / 3)


def test_chord_encoding_repair_preserves_all_musical_events():
    xml = score(note() + '<backup><duration>48</duration></backup>' + note(step="E"))
    fixed, repairs = normalize_chords(xml)
    assert len(repairs) == 1
    assert compare_xml(xml, fixed)["f1"] == 1
    assert inspect_xml(fixed)["issues"] == []
    assert not normalize_chords(fixed)[1]


def test_chord_repair_does_not_merge_staffs_or_distinct_durations():
    xml = score(note() + '<backup><duration>48</duration></backup>' + note(step="E", staff=2))
    assert not normalize_chords(xml)[1]
    xml = score(note() + '<backup><duration>48</duration></backup>' + note(24, step="E"))
    assert not normalize_chords(xml)[1]


def test_mxl_uses_declared_rootfile(tmp_path):
    path = tmp_path / "test.mxl"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("other.xml", "not music")
        z.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="score.xml"/></rootfiles></container>')
        z.writestr("score.xml", score(note()))
    assert inspect_xml(read_xml(path))["notes"] == 1


@pytest.mark.parametrize("spec", ["0", "2-1", "1-4", "foo", "1,", "-1"])
def test_bad_pages(spec):
    with pytest.raises(ValueError):
        parse_pages(spec, 3)


def test_page_order_dedup_and_crop():
    assert parse_pages("3,1-2,2", 3) == [1, 2, 3]
    im = Image.new("RGB", (100, 200))
    assert crop_job(im, {"crop": [0, 100, 200, 300], "source_size": [200, 400]}).size == (100, 100)
    assert "/" not in safe_slug("../../outside")


def test_duplicate_manifest_slug_is_rejected(tmp_path):
    class Source:
        count = 1
    p = tmp_path / "regions.json"
    p.write_text(json.dumps([{"page": 1, "title": "same"}, {"page": 1, "title": "same"}]))
    with pytest.raises(ValueError, match="Duplicate"):
        jobs_for(Source(), [1], p)


def test_deskew_corrects_rotation_without_erasing_staff_lines():
    image = Image.new("L", (1000, 500), 255)
    draw = ImageDraw.Draw(image)
    for top in (100, 300):
        for y in range(top, top + 50, 10):
            draw.line((70, y, 930, y), fill=0, width=2)
    tilted = image.rotate(-2, expand=True, fillcolor=255)
    corrected, info = deskew(tilted)
    assert info["rotation_degrees"] == pytest.approx(2, abs=0.2)
    _, after = deskew(corrected)
    assert abs(after["rotation_degrees"]) < 0.2
    assert (np.asarray(corrected) < 100).sum() > 0.8 * (np.asarray(image) < 100).sum()
