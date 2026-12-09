"""Advising chat: streaming answers and conversation history."""
from __future__ import annotations

import asyncio
import json
import time
from typing import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.auth.dependencies import require_member
from backend.app.catalog.service import PublishedCatalog
from backend.app.database.connection import get_db, session_scope
from backend.app.database.models import ChatMessage, ChatSession, User, utcnow
from backend.app.models import service as model_service
from models import registry
from shared.config import ARCHITECTURES

router = APIRouter(prefix="/chat", tags=["chat"])

# One generation at a time: a single local model cannot serve concurrent requests any faster,
# and running them together multiplies everyone's latency.
_generation_slots: dict[int, asyncio.Semaphore] = {}


def _slot() -> asyncio.Semaphore:
    loop_id = id(asyncio.get_running_loop())
    if loop_id not in _generation_slots:
        _generation_slots[loop_id] = asyncio.Semaphore(1)
    return _generation_slots[loop_id]


class ChatBody(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    architecture: str
    session_id: int | None = None


class RenameBody(BaseModel):
    title: str = Field(min_length=1, max_length=200)


def _session(db: Session, user: User, session_id: int) -> ChatSession:
    session = db.scalar(select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == user.id,
                                                  ChatSession.institution_id == user.institution_id))
    if session is None:
        raise HTTPException(404, "Conversation not found")
    return session


def message_view(m: ChatMessage) -> dict:
    return {"id": m.id, "role": m.role, "content": m.content, "architecture": m.architecture, "model_name": m.model_name,
            "dataset_version_id": m.dataset_version_id, "adapter_version_id": m.adapter_version_id, "sources": m.sources or [],
            "timings": m.timings, "validation": m.validation, "error": m.error, "created_at": m.created_at.isoformat() + "Z"}


def _line(event: dict) -> bytes:
    return (json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8")


@router.post("/stream")
async def stream(body: ChatBody, user: User = Depends(require_member), db: Session = Depends(get_db)) -> StreamingResponse:
    """Streams newline-delimited JSON events: session, meta, thinking, token..., then done or error."""
    if body.architecture not in ARCHITECTURES:
        raise HTTPException(422, "Unknown architecture")
    question = body.question.strip()
    if not question:
        raise HTTPException(422, "Question is empty")
    institution = user.institution
    arrived = time.perf_counter()

    if body.session_id is not None:
        session = _session(db, user, body.session_id)
    else:
        session = ChatSession(institution_id=institution.id, user_id=user.id, title=question[:80], architecture=body.architecture)
        db.add(session)
        db.flush()
    history = [{"role": m.role, "content": m.content} for m in session.messages if not m.error and m.content]
    db.add(ChatMessage(session_id=session.id, institution_id=institution.id, role="user", content=question, architecture=body.architecture))
    session.updated_at = utcnow()
    session.architecture = body.architecture
    request = model_service.build_request(db, institution, question, history)
    db.commit()
    session_id, institution_id = session.id, institution.id
    catalog = None
    if body.architecture in registry.USES_RETRIEVAL and request.dataset_version_id is not None:
        catalog = PublishedCatalog(institution_id, request.dataset_version_id)
    elif body.architecture in registry.USES_RETRIEVAL:
        catalog = PublishedCatalog(institution_id, 0)  # never queried: the pipeline reports the missing dataset first

    async def events() -> AsyncIterator[bytes]:
        final: dict | None = None
        yield _line({"type": "session", "session_id": session_id})
        slot = _slot()
        try:
            if slot.locked():
                yield _line({"type": "queued"})
            async with slot:
                queue_ms = round((time.perf_counter() - arrived) * 1000, 2)
                async for event in registry.run(body.architecture, request, catalog):
                    if event["type"] in ("done", "error"):
                        event.setdefault("timings", {})["queue_ms"] = queue_ms
                        if event["timings"].get("total_ms") is not None:
                            event["timings"]["total_with_queue_ms"] = round(event["timings"]["total_ms"] + queue_ms, 2)
                        final = event
                    yield _line(event)
        except asyncio.CancelledError:
            final = final or {"type": "error", "message": "The request was cancelled before the answer finished.",
                              "architecture": body.architecture, "timings": {}}
            raise
        except Exception as exc:  # never fall back to an invented answer
            final = {"type": "error", "message": f"Unexpected error while generating the answer: {exc}",
                     "architecture": body.architecture, "timings": {}}
            yield _line(final)
        finally:
            if final is not None:
                ok = final["type"] == "done"
                with session_scope() as sdb:
                    msg = ChatMessage(
                        session_id=session_id, institution_id=institution_id, role="assistant",
                        content=final.get("answer", "") if ok else "", architecture=body.architecture, model_name=final.get("model"),
                        dataset_version_id=final.get("dataset_version_id"), adapter_version_id=final.get("adapter_version_id"),
                        sources=final.get("sources"), timings=final.get("timings"),
                        validation={**(final.get("validation") or {}), "warnings": final.get("warnings", [])},
                        error=None if ok else final.get("message", "Unknown error"))
                    sdb.add(msg)

    return StreamingResponse(events(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/sessions")
def sessions(user: User = Depends(require_member), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(ChatSession).where(ChatSession.user_id == user.id, ChatSession.institution_id == user.institution_id)
                      .order_by(ChatSession.updated_at.desc()).limit(200)).all()
    return [{"id": s.id, "title": s.title, "architecture": s.architecture, "created_at": s.created_at.isoformat() + "Z",
             "updated_at": s.updated_at.isoformat() + "Z"} for s in rows]


@router.get("/sessions/{session_id}")
def session_detail(session_id: int, user: User = Depends(require_member), db: Session = Depends(get_db)) -> dict:
    s = _session(db, user, session_id)
    return {"id": s.id, "title": s.title, "architecture": s.architecture, "created_at": s.created_at.isoformat() + "Z",
            "messages": [message_view(m) for m in s.messages]}


@router.patch("/sessions/{session_id}")
def rename(session_id: int, body: RenameBody, user: User = Depends(require_member), db: Session = Depends(get_db)) -> dict:
    s = _session(db, user, session_id)
    s.title = body.title.strip()
    db.commit()
    return {"id": s.id, "title": s.title}


@router.delete("/sessions/{session_id}", status_code=204)
def delete(session_id: int, user: User = Depends(require_member), db: Session = Depends(get_db)) -> None:
    db.delete(_session(db, user, session_id))
    db.commit()
