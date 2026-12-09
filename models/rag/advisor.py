"""Architecture B - Retrieval-Augmented Generation with the unmodified base model."""
from __future__ import annotations

import asyncio
from typing import AsyncIterator

from models.common import AdvisorRequest, CatalogAccess, now_iso, stream_generation, trimmed_history
from models.prompts import RAG_SYSTEM, grounded_user_message
from models.rag.retriever import retrieve
from shared.config import get_settings
from shared.response_processing import ungrounded_codes
from shared.utilities import StageTimer, code_key, find_course_codes

ARCHITECTURE = "rag"
NO_DATASET = "Your institution has not published a course dataset yet, so catalog questions cannot be answered."
RETRIEVAL_FAILED = ("The catalog search is temporarily unavailable, so this question could not be checked against the "
                    "catalog. This does not mean the course does not exist. Please try again.")


async def grounded_answer(req: AdvisorRequest, catalog: CatalogAccess, *, architecture: str, model: str,
                          system_prompt: str, extra: dict | None = None) -> AsyncIterator[dict]:
    """Shared retrieve-then-generate flow used by RAG and Hybrid."""
    timer = StageTimer()
    base = {"architecture": architecture, "model": model, "request_arrival": now_iso(), "sources": [],
            "dataset_version_id": req.dataset_version_id, "adapter_version_id": None, **(extra or {})}
    if req.dataset_version_id is None:
        yield {**base, "type": "error", "message": NO_DATASET, "timings": {"total_ms": timer.elapsed_ms()}}
        return

    result = await asyncio.to_thread(retrieve, req, catalog, timer)
    base["sources"] = result.sources
    if result.retrieval_error and not result.records:
        yield {**base, "type": "error", "message": RETRIEVAL_FAILED,
               "timings": {**timer.stages, "total_ms": timer.elapsed_ms()}, "detail": result.retrieval_error}
        return
    yield {**base, "type": "meta"}

    with timer.stage("prompt_ms"):
        note = None
        if result.retrieval_error:
            note = "Only exact course-code matches are shown; the wider catalog search was unavailable."
        user = grounded_user_message(req.question.strip(), result.records, result.not_found, req.dataset_version_number, note)
        messages = [{"role": "system", "content": system_prompt.format(institution=req.institution_name)},
                    *trimmed_history(req.history), {"role": "user", "content": user}]

    async for event in stream_generation(model, messages, req, timer, base):
        if event["type"] == "done":
            # Post-generation grounding check: codes in the answer should come from the records or the question.
            allowed = result.context_keys | {code_key(c) for c in find_course_codes(req.question)}
            for text in result.records:
                allowed |= {code_key(c) for c in find_course_codes(text)}
            flagged = ungrounded_codes(event["answer"], allowed)
            event["validation"] = {"grounded": not flagged, "ungrounded_codes": flagged,
                                   "not_in_catalog": result.not_found, "retrieval_degraded": bool(result.retrieval_error)}
            if flagged:
                event["warnings"] = event.get("warnings", []) + [
                    "The answer mentions course codes that are not in the retrieved catalog records: " + ", ".join(flagged) + "."]
        yield event


async def answer(req: AdvisorRequest, catalog: CatalogAccess) -> AsyncIterator[dict]:
    async for event in grounded_answer(req, catalog, architecture=ARCHITECTURE, model=get_settings().base_model_name,
                                       system_prompt=RAG_SYSTEM):
        yield event
