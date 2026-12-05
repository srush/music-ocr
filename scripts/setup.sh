#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON="${MUSICOCR_PYTHON:-python3}"
"$PYTHON" -c 'import sys; assert sys.version_info >= (3,12), "Python 3.12+ required; set MUSICOCR_PYTHON"'
"$PYTHON" -m venv .venv
if [[ "${1:-cuda}" == "cpu" ]]; then
  .venv/bin/python -m pip install 'torch==2.9.1' 'torchvision==0.24.1' --index-url https://download.pytorch.org/whl/cpu
else
  .venv/bin/python -m pip install 'torch==2.9.1' 'torchvision==0.24.1' --index-url https://download.pytorch.org/whl/cu126
fi
commit=2be4a9d88c15fd6b36fe7c97e0fa816f08804570
if [[ ! -d vendor/copisteria ]]; then
  mkdir -p vendor
  git clone https://github.com/kobimusic/copisteria.git vendor/copisteria
  git -C vendor/copisteria checkout "$commit"
fi
if [[ "$(git -C vendor/copisteria rev-parse HEAD)" != "$commit" ]]; then
  echo 'Unexpected copisteria revision. Preserve any local work and use the pinned revision.' >&2
  exit 1
fi
.venv/bin/python -m pip install -e vendor/copisteria -e '.[test]'
.venv/bin/musicocr download-models
.venv/bin/musicocr doctor
