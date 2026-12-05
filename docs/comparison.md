# Copista and LEGATO-2 comparison

Both are available through `musicocr convert --engine copista|legato`. Copista
remains the default. LEGATO predicts printed finger numbers, but the development
check does not establish a universally better engine.

## Same-image comparison

Convert the same source with identical region, DPI and preprocessing settings:

```bash
musicocr compare-runs output/book-copista output/book-legato --out output/comparison
```

The report verifies source and image hashes, then shows the source scan and both
engravings. Model agreement, structural warnings and finger counts are not
accuracy measurements.

## Full-book run on 2026-12-05

Both engines processed the same 60 exercise crops from *A Dozen a Day, Book 2*
on the RTX 2080 Ti. The comparison verified identical input-image hashes for all
59 pairs with successful exports.

| Measurement | Copista-28m | LEGATO-2 |
| --- | ---: | ---: |
| Successful MusicXML exports | 60 / 60 | 59 / 60 |
| Summed per-exercise pipeline time | 112.75 s | 943.28 s |
| Exported pitched events | 5,559 | 5,805 |
| Exported scores with timing/layout warnings | 15 | 20 |
| Predicted finger markings | 0 | 1,339 |

The 59 paired scores have **70.78% exact note-event agreement**; only four pairs
match exactly under this strict metric. There is no whole-book ground truth, so
this is not an accuracy score or evidence that either engine is generally better.
Measure boundaries, staff assignment and onset differences can cause many event
mismatches. The 1,339 LEGATO finger predictions have not all been checked.

LEGATO failed on Group II no. 4, “Chinning Yourself”: its output contained no
pitched notes. Failed attempts are included in the summed time. Timings include
per-exercise preprocessing, transcription, conversion and preview rendering;
these sequential development runs are not a controlled speed benchmark.

All 59 LEGATO exports parsed with music21 and produced XML/MIDI/source-PDF upload
bundles. Some imports warn about malformed pedal, wedge or octave-shift markings;
file creation does not establish correct playback or Piano Marvel compatibility.
The upload helper retains such warnings. No new live Piano Marvel upload was made.

Copista remains the default for speed and its result on the checked example.
LEGATO is useful as an alternate reading and for proposed finger markings, which
still need review. [Machine-readable measurements](benchmark-results.json).

## Scan-checked Walking example

Physical PDF page 5, Group I no. 5, eight measures and both hands. The assistant
read the pitches, durations and 17 finger numbers from the scan. This is one easy
development example, not a held-out or independently adjudicated benchmark.

| Engine | Exact pitched events / 114 | Note-event F1 | Correct finger attachments / 17 | Extra/wrong finger attachments |
| --- | ---: | ---: | ---: | ---: |
| Copista-28m | 114 | 1.000 | 0 | 0 |
| LEGATO-2 | 113 | 0.991 | 12 | 3 |
| Audiveris 5.11, English OCR | 55 | 0.487 | Not evaluated | Not evaluated |

LEGATO predicted 15 finger markings: 12 matched the printed number and position,
five printed markings were missing/misread, and three predictions were extra or
wrongly attached. Fingering F1 was 0.750.

The LEGATO pilot used float32 on an RTX 2080 Ti: 9.44 seconds of inference and
5.10 GB peak PyTorch allocation, excluding loading. Whole-pipeline times include
rendering, conversion and validation and are a different measurement.

```bash
python scripts/benchmark_walking.py \
  --candidate output/book-legato/05-group-1-05.musicxml \
  --baseline output/book-copista/05-group-1-05.musicxml \
  --out output/walking-check
python scripts/benchmark_fingerings.py \
  output/book-legato/05-group-1-05.musicxml \
  output/book-copista/05-group-1-05.musicxml
```

The note metric matches part, measure, staff, onset, duration and spelled pitch.
It excludes rests, voice labels, ties, grace notes, slurs and engraving. Fingering
evaluation matches measure, staff, onset and number within this piano exercise.
Neither metric is OMR-NED.

## Configuration

- Copista code: `2be4a9d88c15fd6b36fe7c97e0fa816f08804570`.
- Copista model: `44464d11234a22ba23634ec8eb1e31e3b012021a`.
- LEGATO v2.0 code: `5dd07d9f494d63036c8bc77a3adefc79a2c27b8e`.
- LEGATO model: `b45b36b9ed254c62b771da5d0bfd463f8fa87113`.
- LEGATO uses greedy decoding, repetition penalty 1.1, max length 2048, YOLO
  confidence 0.7 at size 640. Float32, PyTorch 2.9.1+cu126, Transformers 4.54.0 and
  Ultralytics 8.4.14. This is not the paper's exact software environment.
- Conversion uses upstream abc2xml without the paper's MuseScore rewrite.

Published descriptions: [Copista](https://huggingface.co/kobimusic/copista-28m),
[LEGATO-2](https://huggingface.co/guang-yang/legato-2),
[LEGATO code](https://github.com/guang-yng/legato/tree/v2.0).
