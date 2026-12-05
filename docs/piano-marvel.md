# Piano Marvel upload guide

[Piano Marvel documentation](https://pianomarvel.com/uploads/documentation)
requires matching XML and MIDI. It documents fingering imports and using lyric
text for additional notes/reminders. The upload form was inspected on 2026-12-05.

## Prepare files

```bash
musicocr piano-marvel prepare score.musicxml --out output/upload \
  --composer 'Composer Name' --difficulty 4 --genre 'Scales & Exercises' \
  --scan original.png
```

Accepts `.musicxml`, `.xml`, `.mxl`, a conversion output directory, or a directory
of score files. Raw/model alternate outputs are excluded when using a conversion
manifest. Choose a new destination each time.

- `--annotations file.json` applies edits from the fingering editor.
- `--scan image.png` makes a reference PDF of the printed reminders.
- `--pdf original.pdf` attaches an existing PDF instead.
- Those three options apply to a single score. Whole runs automatically use
  each exercise's saved image.
- `--default-tempo 80` supplies a quarter-note tempo only if none is present.
  Existing tempos remain. Difficulty is 1–18; the default is 4.

The bundle includes a download index, ZIP and `bundle.json`. MIDI is derived
from the same notation as the XML, expanding repeats with music21 when present.
The XML is not round-tripped through music21, protecting existing annotations.
Failures are reported individually and produce a nonzero command exit status.
Music21 import warnings are retained in the bundle's validation issues. These
can indicate that playback omitted an octave shift, pedal or dynamic marking;
check those warnings even when a MIDI file was produced.

This does not correct OCR mistakes. Check repeats, grace notes, silent-key
instructions and cross-staff notation. A reminder saying “hold silently” does
not itself mute a note in MIDI.

## Upload

```bash
python -m pip install -e '.[upload]'
python -m playwright install chromium
musicocr piano-marvel upload output/upload --only score
```

Log in normally in the dedicated visible Chromium session. Its default profile
is `.musicocr-browser/` (Git-ignored). The helper fills the actual upload form
and waits for Save. It does not copy credentials from your regular browser.

For reviewed scores, `--submit` saves automatically. Without `--only`, it processes
all bundle items. Hash checks detect changed files; regenerate the bundle after
editing XML so its MIDI remains synchronized.

`upload-state.json` records pending submissions and confirmed Piano Marvel links.
Completed entries are skipped. A timeout stays pending: check the site before
`--retry-pending`. This protects retries within a bundle, not duplicates from
another bundle or computer. Existing songs are not edited, deleted or shared.

## Limits

Local browser tests verify file attachment against the observed form structure.
No new live upload was performed while developing this helper; the account
already contains this book. Site changes may require selector updates. The
bundle's XML/MIDI/PDF files can also be uploaded manually on the official page.

Standard MusicXML [`fingering`](https://www.w3.org/2021/06/musicxml40/musicxml-reference/elements/fingering/)
elements retain note attachments. Hand reminders use a lyric named
`musicocr-hand-reminder` (verse 99), preserving existing lyrics. Confirm how the
numbers/reminders appear in Piano Marvel's player after import.
