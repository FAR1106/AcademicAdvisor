"""Architecture A - Prompt-Only baseline.

Qwen3:4B with a system prompt, the question and optional history. It receives no
catalog access object at all, so it cannot query MySQL, ChromaDB or an adapter.
"""
from __future__ import annotations

from typing import AsyncIterator

from models.common import AdvisorRequest, now_iso, stream_generation, trimmed_history
from models.prompts import PROMPT_ONLY_SYSTEM
from shared.config import get_settings
from shared.utilities import StageTimer

ARCHITECTURE = "prompt_only"


async def answer(req: AdvisorRequest) -> AsyncIterator[dict]:
    timer = StageTimer()
    arrival = now_iso()
    model = get_settings().base_model_name
    with timer.stage("prompt_ms"):
        messages = [{"role": "system", "content": PROMPT_ONLY_SYSTEM.format(institution=req.institution_name)},
                    *trimmed_history(req.history), {"role": "user", "content": req.question.strip()}]
    base = {"architecture": ARCHITECTURE, "model": model, "request_arrival": arrival, "sources": [],
            "dataset_version_id": None, "adapter_version_id": None}
    yield {**base, "type": "meta"}
    async for event in stream_generation(model, messages, req, timer, base):
        yield event
