"""Hardware detection for LoRA training. Nothing is assumed: each backend is probed."""
from __future__ import annotations

import platform

import psutil


def detect() -> dict:
    """Report what is actually usable on this machine for PyTorch training."""
    info: dict = {"python": platform.python_version(), "machine": platform.machine(), "processor": platform.processor(),
                  "cpu_cores": psutil.cpu_count(logical=False), "cpu_threads": psutil.cpu_count(),
                  "ram_gb": round(psutil.virtual_memory().total / 1e9, 1), "torch": None, "cuda": False, "xpu": False,
                  "xpu_device": None, "xpu_bf16": False}
    try:
        import torch
    except ImportError:
        info["error"] = "PyTorch is not installed (pip install -r requirements-lora.txt)"
        return info
    info["torch"] = torch.__version__
    info["cuda"] = bool(torch.cuda.is_available())
    if info["cuda"]:
        info["cuda_device"] = torch.cuda.get_device_name(0)
    if hasattr(torch, "xpu") and torch.xpu.is_available():
        info["xpu"] = True
        info["xpu_device"] = torch.xpu.get_device_name(0)
        try:  # verify bf16 really computes on the device instead of trusting a capability flag
            a = torch.randn(64, 64, device="xpu", dtype=torch.bfloat16)
            info["xpu_bf16"] = bool(torch.isfinite((a @ a).float()).all().item())
        except Exception as exc:
            info["xpu_bf16_error"] = str(exc)[:200]
    return info


def select_device(preferred: str = "auto") -> tuple[str, str, dict]:
    """Returns (device, dtype name, detection report). Falls back to CPU float32."""
    info = detect()
    if preferred == "cpu":
        return "cpu", "float32", info
    if preferred in ("auto", "cuda") and info["cuda"]:
        return "cuda", "bfloat16", info
    if preferred in ("auto", "xpu") and info["xpu"]:
        return "xpu", "bfloat16" if info["xpu_bf16"] else "float32", info
    return "cpu", "float32", info


if __name__ == "__main__":
    import json
    import sys

    device, dtype, report = select_device()
    if "--summary" in sys.argv:
        print(f"  torch {report['torch']} | CUDA {report['cuda']} | XPU {report['xpu_device'] or False} | "
              f"selected device={device} dtype={dtype}")
    else:
        print(json.dumps({"selected_device": device, "selected_dtype": dtype, **report}, indent=2))
