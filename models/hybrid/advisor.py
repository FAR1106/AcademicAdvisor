"""Architecture D - Hybrid: retrieval plus the LoRA-adapted model.

Retrieved records are placed in the prompt and the system prompt tells the model to
follow them over what the adapter learned. The dataset version used for retrieval and
the dataset version the adapter was trained on are reported separately.
"""
from __future__ import annotations

from typing import AsyncIterator

from models.common import AdvisorRequest, CatalogAccess, now_iso
from models.lora.advisor import NO_ADAPTER
from models.prompts import HYBRID_SYSTEM
from models.rag.advisor import grounded_answer

ARCHITECTURE = "hybrid"


async def answer(req: AdvisorRequest, catalog: CatalogAccess) -> AsyncIterator[dict]:
    if req.adapter is None:
        yield {"type": "error", "architecture": ARCHITECTURE, "model": None, "request_arrival": now_iso(), "sources": [],
               "dataset_version_id": req.dataset_version_id, "adapter_version_id": None, "message": NO_ADAPTER,
               "timings": {"total_ms": 0}}
        return
    extra = {"adapter_version_id": req.adapter.adapter_id,
             "adapter_trained_dataset_version_id": req.adapter.trained_dataset_version_id,
             "adapter_current": req.adapter.trained_dataset_version_id == req.dataset_version_id}
    async for event in grounded_answer(req, catalog, architecture=ARCHITECTURE, model=req.adapter.ollama_model_name,
                                       system_prompt=HYBRID_SYSTEM, extra=extra):
        yield event
