# MusicOCR

Local sheet music → MusicXML with two pretrained OCR engines, visual review,
finger-number editing and Piano Marvel upload tools. Runs on CPU or NVIDIA GPU.
No LLM API is required. This project does not train a new model.

**Review the music before practicing from it.** Valid XML, balanced measures and
agreement between models do not prove that the notes are correct. Cross-staff
notation, silent held notes, octave lines and complex rhythms remain difficult.

## Install

Python 3.12+, Git and an NVIDIA driver for CUDA mode:

```bash
git clone https://github.com/srush/music-ocr.git
cd music-ocr
MUSICOCR_PYTHON=python3.12 bash scripts/setup.sh      # NVIDIA, CUDA 12.6
# MUSICOCR_PYTHON=python3.12 bash scripts/setup.sh cpu
.venv/bin/musicocr doctor
```

Setup installs pinned [copisteria](https://github.com/kobimusic/copisteria) code
and about 124 MB of [Copista-28m](https://huggingface.co/kobimusic/copista-28m)
weights into `vendor/`. PyTorch CUDA dependencies use several GB. Model revisions
and checksums are verified. `requirements-tested.txt` records the tested Linux
environment, including optional extras; it is not a portable install recipe.

Both engines have run on an RTX 2080 Ti (11 GB). Copista uses float32 there, and
native bfloat16 on supported newer NVIDIA GPUs. LEGATO uses float32. `--device
cuda` fails explicitly if the GPU is unavailable; `auto` falls back to CPU.
Sandboxed agents may need GPU access outside their sandbox.

## Convert and review

```bash
.venv/bin/musicocr convert score.pdf --pages 2-5 --device cuda --out output/score
```

Open `output/score/index.html`. Each score shows the scan beside the engraved
result, MusicXML downloads and structural warnings. Copista provides uncertain
symbol boxes; LEGATO does not expose equivalent confidence scores here.
`musicxml.zip` contains successful exports.

Without a region manifest, each PDF page becomes a separate score. The converter
does not infer exercise boundaries or stitch pieces across pages. Page numbers
start at 1. Covers and empty pages are reported as failures.

The example manifest identifies 60 exercises in *A Dozen a Day, Book 2*:

```bash
.venv/bin/musicocr convert /path/to/book-2.pdf \
  --regions examples/dozen-a-day-book-2.regions.json \
  --expected-staves 2 --device cuda --out output/book-copista
```

The PDF and converted book are not included. The manifest holds titles and crop
coordinates, not note ground truth. For another score:

```json
{"exercises": [{"id": "exercise-01", "title": "Exercise 1", "page": 3,
  "crop": [0, 600, 2000, 1800], "source_size": [2000, 2600]}]}
```

Crops use `[left, top, right, bottom]` in the reference image dimensions. Retain
clefs, key/time signatures, ledger lines and printed finger numbers.

## Try LEGATO-2

[LEGATO-2](https://huggingface.co/guang-yang/legato-2) reads systems sequentially
and outputs ABC notation. Unlike Copista, it predicts finger numbers and text.
It can omit numbers, invent them or attach them to the wrong note.

Accept the model's Hugging Face access conditions, then:

```bash
.venv/bin/hf auth login
bash scripts/setup-legato.sh
.venv/bin/musicocr convert /path/to/book-2.pdf --engine legato \
  --regions examples/dozen-a-day-book-2.regions.json \
  --expected-staves 2 --device cuda --out output/book-legato
.venv/bin/musicocr compare-runs output/book-copista output/book-legato \
  --out output/comparison
```

Optional setup downloads about 2 GB. The adapter uses release v2.0, greedy
decoding, repetition penalty 1.1, max length 2048 and YOLO confidence 0.7 at image
size 640. ABC is converted using upstream abc2xml; we omit the MuseScore rewrite
used in the paper. Our metrics are **not OMR-NED**. The models and dependencies
have different licenses; see [THIRD_PARTY.md](THIRD_PARTY.md).

## Keep finger numbers and hand-position reminders

```bash
.venv/bin/musicocr fingerings output/book-legato/05-group-1-05.musicxml \
  --out output/finger-editor
```

Open `output/finger-editor/index.html`. The scan is found in the conversion's
`images/` folder, or supply `--scan image.png`. Correct the printed numbers beside
the matching notes; add reminders such as “LH: hold C with 5.” Download edited
MusicXML, or download the annotation JSON and apply it:

```bash
.venv/bin/musicocr annotate original.musicxml --annotations score.annotations.json \
  --out output/score-fingered.musicxml
```

Edits preserve other notation, pitches, timing and untouched fingerings, including
substitution/alternate attributes. Annotation files are bound to the exact input
revision. The editor saves drafts in the browser and works without a server.
Its engraving shows the starting score; reopen an exported file to render updated
markings. Copista itself **does not recognize fingerings**.

## Piano Marvel

Prepare matching XML and MIDI, with an original-scan PDF when available:

```bash
.venv/bin/musicocr piano-marvel prepare output/book-legato \
  --composer 'Edna-Mae Burnam' --out output/piano-marvel

# Optional visible-browser upload helper
.venv/bin/python -m pip install -e '.[upload]'
.venv/bin/python -m playwright install chromium
.venv/bin/musicocr piano-marvel upload output/piano-marvel
```

Log in in the opened browser. The helper fills metadata and files, then waits for
you to review and click Save. `--only ID` selects one score; `--submit` clicks Save
automatically. An upload journal records confirmed results and prevents automatic
retries of unconfirmed submissions. See [the upload guide](docs/piano-marvel.md).

Finger numbers remain in MusicXML; MIDI carries playback. Hand reminders use
note-attached lyric text, following Piano Marvel's documented workflow. The PDF
retains the printed source, including numbers OCR missed.

## Other commands

```bash
.venv/bin/musicocr validate score.musicxml
.venv/bin/musicocr compare verified.musicxml recognized.musicxml
.venv/bin/musicocr convert score.pdf --compare-raw --out output/stability
.venv/bin/musicocr convert score.pdf --out output/score --resume
```

`--compare-raw` compares original-image and deskewed readings; agreement is not
accuracy. Resume requires the same source, models, code and options. It refuses
to overwrite edited MusicXML. Choose a new folder after changing configuration.

Exports include `ID.musicxml`, unrepaired `ID.model.musicxml`, `ID.html`,
`ID.reading.json`, engraved SVG pages, the input PNG and a provenance manifest.
LEGATO also saves `ID.abc`. The only musical encoding repair converts an exact
same-voice/staff/duration `note/backup/note` pattern into a chord without changing
note events. Other problems remain warnings.

## Have the assistant check and fix the score

The review pipeline turns the manual correction process into a repeatable local
workflow. It runs both models, prepares enlarged measure crops and disagreements,
records the assistant's scan-based corrections, renders a candidate, then checks
the MusicXML and MIDI before preparing a Piano Marvel bundle.

```bash
.venv/bin/musicocr review start score.pdf --pages 8 --regions exercise.regions.json \
  --device cuda --out output/review-job

# Or reuse existing runs:
.venv/bin/musicocr review prepare output/copista output/legato --out output/review-packets
```

Ask the assistant to complete the review, corrections and finalization. Every
measure must be checked, including ones where the models agree. Finger proposals
remain unverified until read from the scan. The CLI itself does not perform visual
judgment or call an LLM API. No additional API key is needed.

`review apply` records revision-bound measure edits and produces a candidate;
after inspecting it, `review finalize` validates and packages the result. Uncertain
measures, modified inputs and validation failures block finalization. Original
model outputs stay unchanged. See [the review workflow](docs/review-pipeline.md)
for commands, decision format, verification scope and limitations.

## Evidence and tests

On the 60-exercise book, Copista exported 60 scores in 112.75 seconds and LEGATO
exported 59 in 943.28 seconds on an RTX 2080 Ti. Their exact note-event agreement
on the 59 paired exports was 70.78%; this is **agreement, not accuracy**. LEGATO
proposed 1,339 finger markings, which have not all been checked.

On one scan-checked development exercise, “Walking” (114 pitched events), Copista
matched 114, LEGATO-2 matched 113 and Audiveris 5.11 with English OCR matched 55.
LEGATO recovered 12 of 17 printed finger numbers at the correct positions and
emitted 3 extra/wrongly attached numbers. Copista emitted no finger numbers.
These references were read by the assistant, not independently adjudicated;
this does not establish general superiority. [Comparison details](docs/comparison.md).

The note metric matches part, measure, staff, onset, duration and spelled pitch.
It excludes rests, voice labels, ties, slurs and engraving. Fingers are scored
separately.

```bash
.venv/bin/python -m pytest -q
# Optional local browser tests; no live uploads:
MUSICOCR_BROWSER_EXECUTABLE=/usr/bin/google-chrome \
  .venv/bin/python -m pytest tests/test_browser_tools.py -q
```

Source code: Apache-2.0. Third-party code/models retain their own licenses.
Downloads, source PDFs, converted scores, login profiles and tokens are excluded
from Git.
