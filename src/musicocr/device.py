from __future__ import annotations

import os
import subprocess


def select_device(requested: str) -> str:
    import torch
    if requested not in ("auto", "cpu", "cuda"):
        raise ValueError("Device must be auto, cpu, or cuda")
    if requested == "cpu":
        return "cpu"
    if torch.cuda.is_available():
        try:
            # Visibility alone does not prove that this PyTorch build supports the GPU.
            x = torch.ones((16, 16), device="cuda")
            (x @ x).sum().item()
            return "cuda"
        except RuntimeError as e:
            if requested == "cuda":
                raise RuntimeError(f"CUDA is visible but cannot run a tensor operation: {e}") from e
    if requested == "cuda":
        raise RuntimeError("CUDA is unavailable to this process. Run musicocr doctor in your terminal. "
                           "A sandbox may hide /dev/nvidia*. Install the CUDA PyTorch build if needed.")
    return "cpu"


def doctor() -> dict:
    import torch
    result = {"torch": torch.__version__, "torch_cuda": torch.version.cuda,
              "cuda_available": torch.cuda.is_available(), "nvidia_device_visible": os.path.exists("/dev/nvidia0")}
    try:
        probe = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
                               capture_output=True, text=True, timeout=10)
        result["nvidia_smi"] = (probe.stdout or probe.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        result["nvidia_smi"] = str(e)
    result["selected_device"] = select_device("auto")
    if result["selected_device"] == "cuda":
        result["gpu"] = torch.cuda.get_device_name(0)
        result["compute_capability"] = list(torch.cuda.get_device_capability(0))
        result["native_bf16"] = torch.cuda.get_device_capability(0)[0] >= 8
    if result["selected_device"] == "cpu":
        result["hint"] = "If nvidia-smi works in your terminal, run outside the Codex sandbox. " \
                         "If torch_cuda is null, install a CUDA build of PyTorch."
    return result
