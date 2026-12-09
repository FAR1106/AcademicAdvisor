"""Single entry point that routes a request to one of the four architectures."""
from __future__ import annotations

from typing import AsyncIterator

from models.common import AdvisorRequest, CatalogAccess
from models.hybrid import advisor as hybrid
from models.lora import advisor as lora
from models.prompt_only import advisor as prompt_only
from models.rag import advisor as rag
from shared.config import ARCHITECTURES

USES_RETRIEVAL = {"rag", "hybrid"}
USES_ADAPTER = {"lora", "hybrid"}


def run(architecture: str, req: AdvisorRequest, catalog: CatalogAccess | None = None) -> AsyncIterator[dict]:
    """Returns an async iterator of events: meta, thinking, token, then done or error."""
    if architecture not in ARCHITECTURES:
        raise ValueError(f"Unknown architecture '{architecture}'")
    if architecture == "prompt_only":
        return prompt_only.answer(req)
    if architecture == "lora":
        return lora.answer(req)
    if catalog is None:
        raise ValueError(f"The {architecture} architecture needs catalog access")
    return rag.answer(req, catalog) if architecture == "rag" else hybrid.answer(req, catalog)


async def collect(architecture: str, req: AdvisorRequest, catalog: CatalogAccess | None = None) -> dict:
    """Run to completion and return the final done/error event (used by the evaluation harness)."""
    final: dict = {"type": "error", "message": "No response", "timings": {}}
    async for event in run(architecture, req, catalog):
        if event["type"] in ("done", "error"):
            final = event
    return final
