"""Pinned upstream code and weights. Never download a moving main branch."""
from __future__ import annotations

import hashlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BACKEND_COMMIT = "2be4a9d88c15fd6b36fe7c97e0fa816f08804570"
MODEL_REPO = "kobimusic/copista-28m"
MODEL_REVISION = "44464d11234a22ba23634ec8eb1e31e3b012021a"
FILES = {
    "evidence-2m.pt": "7a3eb0362b44016e941680c5df1e133239576592ab134057c3dbac8e9f3b8838",
    "small/v7_obj-recall-30m_best.pt": "9f1db282271fb1064461387da4a2e15de14b099c49b619c21429cdc45be85cfe",
}


def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def model_dir() -> Path:
    import copisteria.paths
    return copisteria.paths.MODELS


def verify_models() -> dict:
    root = model_dir()
    for name, digest in FILES.items():
        path = root / name
        if not path.is_file():
            raise FileNotFoundError(f"Missing {path}. Run musicocr download-models first.")
        if sha256(path) != digest:
            raise ValueError(f"Model checksum mismatch: {path}. Restore the pinned model with download-models.")
    return {"repository": MODEL_REPO, "revision": MODEL_REVISION, "sha256": FILES,
            "backend_commit": BACKEND_COMMIT}


def download_models() -> dict:
    from huggingface_hub import hf_hub_download
    root = model_dir()
    for name, digest in FILES.items():
        path = root / name
        if path.is_file() and sha256(path) == digest:
            continue
        hf_hub_download(MODEL_REPO, filename=name, revision=MODEL_REVISION,
                        local_dir=root, force_download=True)
    for name in ("LICENSE", "NOTICE"):
        hf_hub_download(MODEL_REPO, filename=name, revision=MODEL_REVISION,
                        local_dir=root / "license")
    return verify_models()
