#!/usr/bin/env bash
# Optional reproducible baseline using an existing Audiveris installation.
set -euo pipefail
cd "$(dirname "$0")/.."
: "${AUDIVERIS_BIN:?Set AUDIVERIS_BIN to the installed Audiveris executable}"
: "${TESSDATA_PREFIX:?Set TESSDATA_PREFIX to a directory containing legacy-capable eng.traineddata}"
candidate=output/dozen-a-day-book-2/05-group-1-05.musicxml
image=output/dozen-a-day-book-2/images/05-group-1-05.png
mkdir -p output/benchmark/audiveris-reproduction tmp/audiveris-home
JAVA_TOOL_OPTIONS="-Duser.home=$PWD/tmp/audiveris-home -Djava.awt.headless=true" \
  "$AUDIVERIS_BIN" -batch -transcribe -export \
  -output "$PWD/output/benchmark/audiveris-reproduction" "$PWD/$image" \
  > output/benchmark/audiveris-reproduction.log 2>&1
.venv/bin/python scripts/benchmark_walking.py --candidate "$candidate" \
  --baseline output/benchmark/audiveris-reproduction/05-group-1-05.mxl
