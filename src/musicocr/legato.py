"""Optional adapter for the released LEGATO-2 pipeline (no vendored weights)."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import xml.etree.ElementTree as ET

from .models import REPO, sha256

CODE_REVISION = "5dd07d9f494d63036c8bc77a3adefc79a2c27b8e"
MODEL_REPOSITORY = "guang-yang/legato-2"
MODEL_REVISION = "b45b36b9ed254c62b771da5d0bfd463f8fa87113"
CODE = REPO / "vendor" / "legato"
WEIGHTS = REPO / "vendor" / "legato-2-model"
FILES = {
    "config.json": "467d2f9452021187a050f34119c3403aeaf7651392f1a99b5ee5447b41061d24",
    "generation_config.json": "3b754bd7886dc018142cea646512d6bd0c481a671d49afd58c5bf706f3803cd6",
    "model.safetensors": "46ba615d6edf6eeb52e131bdfea8bf67407df6c21e89ad2ac99eb2311e20902b",
    "preprocessor_config.json": "48e495ebf89d7f9ef7fbb59336a149bf31f2af690965e82364ca3fe287673eaa",
    "segmenter.pt": "25ffc9df07be2fa67d1a14263481232e85ca090b8629ba0b40422651e0c8b3cb",
    "special_tokens_map.json": "a08b39880c0afa61450a4000c4b31aab4173568b83c50716701ebfadea14d289",
    "tokenizer.json": "fc0a39771fa05dc1568aaec41d2b6eb3d1b32960527793ac6f8852e5224508c8",
    "tokenizer_config.json": "46d218a7df6a9e1f571e01360257a06cd91f1f2f5a361059d1c7d1408ee5a047",
}


def verify_models() -> dict:
    if not CODE.is_dir():
        raise ValueError("LEGATO code missing. Run bash scripts/setup-legato.sh first.")
    revision = subprocess.check_output(["git", "-C", str(CODE), "rev-parse", "HEAD"], text=True).strip()
    if revision != CODE_REVISION:
        raise ValueError("LEGATO checkout differs from the pinned v2.0 release")
    for name, digest in FILES.items():
        if not (WEIGHTS / name).is_file() or sha256(WEIGHTS / name) != digest:
            raise ValueError(f"Missing or changed LEGATO file {name}. Run bash scripts/setup-legato.sh.")
    return {"repository": MODEL_REPOSITORY, "revision": MODEL_REVISION,
            "backend_commit": CODE_REVISION, "sha256": FILES,
            "precision": "float32", "beam_size": 1, "repetition_penalty": 1.1,
            "max_length": 2048, "yolo_conf": 0.7, "yolo_imgsz": 640,
            "xml_conversion": "upstream abc2xml; no MuseScore rewrite; not published OMR-NED"}


def download_models():
    from huggingface_hub import snapshot_download
    snapshot_download(MODEL_REPOSITORY, revision=MODEL_REVISION, local_dir=WEIGHTS)
    return verify_models()


def abc_to_xml(abc: str) -> tuple[str, str]:
    # abc2xml supports local-file includes. Model-generated text must not open files.
    if any(line.lstrip().startswith(("%%abc-include", "I:abc-include")) for line in abc.splitlines()):
        raise ValueError("ABC contains a file-include directive; conversion refused")
    with tempfile.TemporaryDirectory(prefix="musicocr-abc-") as name:
        root = Path(name)
        (root / "score.abc").write_text(abc, encoding="utf-8")
        proc = subprocess.run([sys.executable, "-W", "ignore", str(CODE / "utils" / "abc2xml.py"),
                               str(root / "score.abc"), "-o", str(root)], capture_output=True, text=True, timeout=60)
        output = root / "score.xml"
        if proc.returncode or not output.exists():
            raise ValueError(f"LEGATO ABC did not convert to MusicXML: {proc.stderr[-800:]}")
        xml = output.read_text()
        if not ET.fromstring(xml).findall("part"):
            raise ValueError("LEGATO produced no musical parts")
        return xml, proc.stderr


class Engine:
    def __init__(self, device: str, threads: int = 4):
        import torch
        sys.path.insert(0, str(CODE))
        config = REPO / "tmp" / "ultralytics"
        config.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("YOLO_CONFIG_DIR", str(config))
        from legato.pipeline import Legato2
        torch.set_num_threads(threads)
        self.omr = Legato2.from_pretrained(str(WEIGHTS), device=device, fp16=False)

    def transcribe(self, image):
        abc, segments, paths = self.omr(image, return_segments=True)
        if not paths or not abc.strip():
            raise ValueError("LEGATO detected no systems or returned empty ABC")
        xml, diagnostics = abc_to_xml(abc)
        root = ET.fromstring(xml)
        staves = sum(max([int(x.text) for x in p.findall(".//attributes/staves")] or [1]) for p in root.findall("part"))
        reading = SimpleNamespace(tok={}, layout=SimpleNamespace(syms=[]), abc=abc, segments=segments)
        return xml, reading, {"systems": len(paths), "system_staves": [staves] * len(paths),
                              "staff_count_source": "exported MusicXML; not per-system detection",
                              "conversion_diagnostics": diagnostics,
                              "confidence": "LEGATO does not expose calibrated per-note confidence here"}


def uncertainties(reading):
    return []
