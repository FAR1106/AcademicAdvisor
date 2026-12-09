"""Merge a trained PEFT-LoRA adapter into a copy of the Ollama base GGUF and register it.

Why merge: this Ollama build does not accept a LoRA adapter at run time on Windows, so
the adapter is folded into the weights it modifies. Only the tensors the adapter
targets are rewritten:

    W_merged = dequantise(W_base_gguf) + (alpha / r) * B @ A

Each rewritten tensor is stored as Q8_0. Every other tensor and all metadata are copied
byte-for-byte, so the result is the same base model plus the adapter delta.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path

import numpy as np

from shared.config import GGUF_DIR, get_settings

_HF_TO_GGUF = {"q_proj": "attn_q", "k_proj": "attn_k", "v_proj": "attn_v", "o_proj": "attn_output",
               "gate_proj": "ffn_gate", "up_proj": "ffn_up", "down_proj": "ffn_down"}
_KEY_RE = re.compile(r"layers\.(\d+)\.(?:self_attn|mlp)\.(\w+)\.lora_([AB])\.weight$")


def base_gguf_path(model: str) -> Path:
    """Path of the GGUF blob Ollama uses for a model (read from its Modelfile)."""
    out = subprocess.run(["ollama", "show", model, "--modelfile"], capture_output=True, text=True, encoding="utf-8", check=True).stdout
    for line in out.splitlines():
        if line.startswith("FROM ") and ("blobs" in line or line.strip().lower().endswith(".gguf")):
            return Path(line[5:].strip())
    raise RuntimeError(f"Could not find the GGUF file of Ollama model '{model}'")


def load_adapter_deltas(adapter_dir: Path) -> tuple[dict[str, np.ndarray], dict]:
    """GGUF tensor name -> low-rank delta (out_features, in_features) as float32."""
    from safetensors.numpy import load_file

    config = json.loads((adapter_dir / "adapter_config.json").read_text(encoding="utf-8"))
    scale = config["lora_alpha"] / config["r"]
    weights = load_file(str(adapter_dir / "adapter_model.safetensors"))
    pairs: dict[str, dict[str, np.ndarray]] = {}
    for key, value in weights.items():
        m = _KEY_RE.search(key)
        if not m:
            raise RuntimeError(f"Unexpected adapter tensor '{key}'")
        layer, module, which = m.groups()
        if module not in _HF_TO_GGUF:
            raise RuntimeError(f"No GGUF mapping for module '{module}'")
        pairs.setdefault(f"blk.{layer}.{_HF_TO_GGUF[module]}.weight", {})[which] = value.astype(np.float32)
    deltas = {}
    for name, ab in pairs.items():
        if set(ab) != {"A", "B"}:
            raise RuntimeError(f"Adapter is missing a LoRA matrix for {name}")
        deltas[name] = (ab["B"] @ ab["A"]) * scale
    return deltas, config


def merge_gguf(base_gguf: Path, adapter_dir: Path, out_path: Path) -> dict:
    import gguf
    from gguf import GGMLQuantizationType, GGUFReader, GGUFValueType, GGUFWriter, Keys
    from gguf.quants import dequantize, quantize

    deltas, config = load_adapter_deltas(adapter_dir)
    reader = GGUFReader(str(base_gguf))
    arch = reader.get_field(Keys.General.ARCHITECTURE).contents()
    writer = GGUFWriter(str(out_path), arch=arch, endianess=reader.endianess)
    alignment = reader.get_field(Keys.General.ALIGNMENT)
    if alignment is not None:
        writer.data_alignment = alignment.contents()
    for field in reader.fields.values():
        if field.name == Keys.General.ARCHITECTURE or field.name.startswith("GGUF."):
            continue
        value_type = field.types[0]
        sub_type = field.types[-1] if value_type == GGUFValueType.ARRAY else None
        writer.add_key_value(field.name, field.contents(), value_type, sub_type=sub_type)

    names = {t.name for t in reader.tensors}
    missing = sorted(set(deltas) - names)
    if missing:
        raise RuntimeError(f"Adapter targets tensors that are not in the base GGUF: {missing[:4]}")

    merged: dict[str, np.ndarray] = {}
    stats = []
    for tensor in reader.tensors:
        if tensor.name in deltas:
            delta = deltas[tensor.name]
            base = dequantize(tensor.data, tensor.tensor_type).astype(np.float32)
            if base.size != delta.size:
                raise RuntimeError(f"Shape mismatch for {tensor.name}: base {base.shape}, adapter delta {delta.shape}")
            base = base.reshape(delta.shape)
            data = quantize(base + delta, GGMLQuantizationType.Q8_0)
            merged[tensor.name] = data
            stats.append(float(np.linalg.norm(delta) / (np.linalg.norm(base) + 1e-12)))
            writer.add_tensor_info(tensor.name, data.shape, data.dtype, data.nbytes, GGMLQuantizationType.Q8_0)
        else:
            writer.add_tensor_info(tensor.name, tensor.data.shape, tensor.data.dtype, tensor.data.nbytes, tensor.tensor_type)

    writer.write_header_to_file()
    writer.write_kv_data_to_file()
    writer.write_ti_data_to_file()
    for tensor in reader.tensors:
        writer.write_tensor_data(merged.get(tensor.name, tensor.data))
    writer.close()
    return {"merged_tensors": len(merged), "total_tensors": len(reader.tensors), "stored_as": "Q8_0",
            "mean_relative_delta_norm": round(float(np.mean(stats)), 5), "max_relative_delta_norm": round(float(np.max(stats)), 5),
            "lora_rank": config["r"], "lora_alpha": config["lora_alpha"], "gguf_version": gguf.__version__ if hasattr(gguf, "__version__") else None,
            "output_bytes": out_path.stat().st_size, "base_bytes": base_gguf.stat().st_size}


def register_with_ollama(gguf_path: Path, base_model: str, name: str) -> None:
    """Create an Ollama model that uses the merged GGUF with the base model's template and parameters."""
    base_modelfile = subprocess.run(["ollama", "show", base_model, "--modelfile"], capture_output=True, text=True,
                                    encoding="utf-8", check=True).stdout
    lines, replaced = [], False
    for line in base_modelfile.splitlines():
        if line.startswith("FROM ") and not replaced:
            lines.append(f"FROM {gguf_path}")
            replaced = True
        elif not line.startswith("#"):
            lines.append(line)
    modelfile = gguf_path.with_suffix(".Modelfile")
    modelfile.write_text("\n".join(lines) + "\n", encoding="utf-8")
    result = subprocess.run(["ollama", "create", name, "-f", str(modelfile)], capture_output=True, text=True, encoding="utf-8")
    if result.returncode != 0:
        raise RuntimeError(f"ollama create failed: {(result.stderr or result.stdout)[-500:]}")


def merge_and_register(adapter_dir: Path, ollama_name: str) -> dict:
    settings = get_settings()
    GGUF_DIR.mkdir(parents=True, exist_ok=True)
    out_path = GGUF_DIR / f"{ollama_name}.gguf"
    started = time.time()
    base = base_gguf_path(settings.base_model_name)
    print(f"[merge] base GGUF {base.name[:20]}... -> {out_path.name}", flush=True)
    report = merge_gguf(base, adapter_dir, out_path)
    register_with_ollama(out_path, settings.base_model_name, ollama_name)
    out_path.unlink(missing_ok=True)  # Ollama keeps its own copy in its blob store
    report.update({"ollama_model_name": ollama_name, "seconds": round(time.time() - started, 1)})
    print(f"[merge] registered '{ollama_name}' in Ollama ({report['merged_tensors']} tensors merged, {report['seconds']}s)", flush=True)
    return report


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser(description="Merge a trained adapter into the base GGUF and register it with Ollama")
    p.add_argument("adapter_dir")
    p.add_argument("ollama_name")
    a = p.parse_args()
    print(json.dumps(merge_and_register(Path(a.adapter_dir), a.ollama_name), indent=2))
