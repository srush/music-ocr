#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ! -x .venv/bin/python ]]; then
  echo 'Run scripts/setup.sh first to install MusicOCR and PyTorch.' >&2
  exit 1
fi
commit=5dd07d9f494d63036c8bc77a3adefc79a2c27b8e
if [[ ! -d vendor/legato ]]; then
  git clone --branch v2.0 https://github.com/guang-yng/legato.git vendor/legato
  git -C vendor/legato checkout "$commit"
fi
if [[ "$(git -C vendor/legato rev-parse HEAD)" != "$commit" ]]; then
  echo 'Unexpected LEGATO revision. Preserve local changes and restore the pinned release.' >&2
  exit 1
fi
.venv/bin/python -m pip install -e '.[legato]'
echo 'Accept model access at https://huggingface.co/guang-yang/legato-2 and run .venv/bin/hf auth login if required.'
.venv/bin/python -c 'from musicocr.legato import download_models; print(download_models())'
