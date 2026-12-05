import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
import pytest

from musicocr.pipeline import convert

XML = '''<score-partwise><part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
<part id="P1"><measure number="1"><attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type>
</time></attributes><note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration></note></measure></part></score-partwise>'''


@pytest.fixture
def mocked_engine(monkeypatch, tmp_path):
    from musicocr import backend, pipeline
    calls = []
    class Engine:
        def __init__(self, *_): pass
        def transcribe(self, im):
            calls.append(im.size)
            return XML, SimpleNamespace(tok={}, layout=SimpleNamespace(syms=[])), {"system_staves": [1]}
    monkeypatch.setattr(backend, "Engine", Engine)
    monkeypatch.setattr(pipeline, "verify_models", lambda: {"revision": "test-only"})
    monkeypatch.setattr(pipeline, "select_device", lambda _: "cpu")
    monkeypatch.setattr(pipeline.report, "review", lambda out, job, *args: (out / f'{job["id"]}.html').write_text('preview') and None)
    source = tmp_path / "source.png"
    Image.new("L", (600, 400), 255).save(source)
    return source, tmp_path / "out", calls


def test_resume_verifies_output_and_rejects_changed_source(mocked_engine):
    source, out, calls = mocked_engine
    first = convert(source, out)
    assert first["results"][0]["status"] == "review_required"
    convert(source, out, resume=True)
    assert len(calls) == 1
    (out / "page-001.musicxml").write_text("corrupted")
    with pytest.raises(ValueError, match="Preserving"):
        convert(source, out, resume=True)
    assert len(calls) == 1
    Image.new("L", (610, 400), 255).save(source)
    with pytest.raises(ValueError, match="differ"):
        convert(source, out, resume=True)


def test_existing_run_requires_explicit_resume(mocked_engine):
    source, out, _ = mocked_engine
    convert(source, out)
    with pytest.raises(ValueError, match="already"):
        convert(source, out)


def test_failure_is_reported_and_excluded_from_bundle(mocked_engine, monkeypatch):
    from musicocr import backend
    source, out, _ = mocked_engine
    def fail(*args):
        raise RuntimeError("test model failure")
    monkeypatch.setattr(backend.Engine, "transcribe", fail)
    result = convert(source, out)
    assert result["results"][0]["status"] == "failed"
    assert "test model failure" in (out / "index.html").read_text()
    import zipfile
    with zipfile.ZipFile(out / "musicxml.zip") as z:
        assert z.namelist() == []


def test_legato_dispatch_preserves_predicted_fingers_and_abc(mocked_engine, monkeypatch):
    from musicocr import legato
    source, out, _ = mocked_engine
    xml = XML.replace('</note>', '<notations><technical><fingering>2</fingering></technical></notations></note>')
    class Legato:
        def __init__(self, *_): pass
        def transcribe(self, image):
            reading = SimpleNamespace(tok={}, layout=SimpleNamespace(syms=[]), abc='X:1\nK:C\n!2!C8|', segments=['system'])
            return xml, reading, {"system_staves": [1]}
    monkeypatch.setattr(legato, 'Engine', Legato)
    monkeypatch.setattr(legato, 'verify_models', lambda: {"revision": "test-only"})
    result = convert(source, out, engine='legato')
    assert result['engine'] == 'legato'
    assert result['results'][0]['annotations']['fingerings'] == 1
    assert '!2!' in (out / 'page-001.abc').read_text()
    assert '<fingering>2</fingering>' in (out / 'page-001.musicxml').read_text()


def test_run_comparison_requires_identical_images(mocked_engine):
    from musicocr.comparison import compare_runs
    import shutil
    source, first, _ = mocked_engine
    convert(source, first)
    second = first.parent / 'second'
    shutil.copytree(first, second)
    result = compare_runs(first, second, first.parent / 'comparison')
    assert result['micro_note_agreement_f1'] == 1
    assert result['compared'] == 1
    Image.new('RGB', (100,100), 'black').save(second / 'images' / 'page-001.png')
    with pytest.raises(ValueError, match='Input images differ'):
        compare_runs(first, second, first.parent / 'bad-comparison')
