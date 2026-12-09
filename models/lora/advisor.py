"""Architecture C - PEFT-LoRA.

The trained LoRA adapter is merged into a copy of the base GGUF and registered with
Ollama (see models/lora/gguf_merge.py), so inference runs on the same runtime and
quantisation as the other architectures. No retrieval and no catalog access.
"""
from __future__ import annotations

from typing import AsyncIterator

from models.common import AdvisorRequest, now_iso, stream_generation, trimmed_history
from models.prompts import LORA_SYSTEM
from shared.utilities import StageTimer

ARCHITECTURE = "lora"
NO_ADAPTER = ("No trained LoRA adapter is available for your institution yet. "
              "An administrator needs to train one before this architecture can be used.")


async def answer(req: AdvisorRequest) -> AsyncIterator[dict]:
    timer = StageTimer()
    base = {"architecture": ARCHITECTURE, "model": req.adapter.ollama_model_name if req.adapter else None,
            "request_arrival": now_iso(), "sources": [], "dataset_version_id": None,
            "adapter_version_id": req.adapter.adapter_id if req.adapter else None,
            "adapter_trained_dataset_version_id": req.adapter.trained_dataset_version_id if req.adapter else None}
    if req.adapter is None:
        yield {**base, "type": "error", "message": NO_ADAPTER, "timings": {"total_ms": timer.elapsed_ms()}}
        return
    with timer.stage("prompt_ms"):
        messages = [{"role": "system", "content": LORA_SYSTEM.format(institution=req.institution_name)},
                    *trimmed_history(req.history), {"role": "user", "content": req.question.strip()}]
    yield {**base, "type": "meta"}
    async for event in stream_generation(req.adapter.ollama_model_name, messages, req, timer, base):
        yield event
