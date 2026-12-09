"""AcademicAdvisor API. Run with: python -m uvicorn backend.main:app --reload --port 8000"""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager

import httpx

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api.router import api_router
from backend.app.database.connection import check_database, session_scope
from backend.app.database.init_db import ensure_super_admin, seed_roles
from models.common import model_installed, ollama_status
from shared.config import get_settings

settings = get_settings()
logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("academicadvisor")


@asynccontextmanager
async def lifespan(app: FastAPI):
    ok, info = check_database()
    if ok:
        log.info("Database connected: %s", info)
        try:
            with session_scope() as db:
                seed_roles(db)
                ensure_super_admin(db)
        except Exception as exc:
            log.error("Database is reachable but not initialised (run 'alembic upgrade head'): %s", str(exc).splitlines()[0])
        try:
            from backend.app.datasets.service import resume_interrupted_indexing

            resume_interrupted_indexing()
        except Exception as exc:
            log.error("Could not resume interrupted indexing: %s", exc)
    else:
        log.error("Database is not reachable: %s", info)
    status = await ollama_status()
    if not status["reachable"]:
        log.error("Ollama is not reachable at %s", settings.ollama_base_url)
    else:
        for name in (settings.base_model_name, settings.embedding_model_name):
            if not model_installed(status["models"], name):
                log.error("Ollama model '%s' is not installed. Run: ollama pull %s", name, name)
        if ok and settings.preload_models:
            # Load the models into memory now so the first student question does not pay the load time
            # (measured: Hybrid 10.0 s cold vs 3.6 s warm). Runs in the background; startup is not delayed.
            asyncio.create_task(preload_models(status["models"]))
    yield


async def preload_models(installed: list[str]) -> None:
    from sqlalchemy import select

    from backend.app.database.models import AdapterVersion, Institution

    try:
        with session_scope() as db:
            adapters = list(db.scalars(select(AdapterVersion.ollama_model_name).join(Institution, Institution.id == AdapterVersion.institution_id)
                                       .where(AdapterVersion.is_active.is_(True), AdapterVersion.status == "ready",
                                              Institution.status == "approved")))
    except Exception as exc:
        log.warning("Model preload skipped: %s", exc)
        return
    chat_models = [m for m in dict.fromkeys([*adapters, settings.base_model_name]) if m and model_installed(installed, m)]
    async with httpx.AsyncClient(base_url=settings.ollama_base_url, timeout=180) as client:
        for model in chat_models:
            try:
                started = time.perf_counter()
                await client.post("/api/generate", json={"model": model, "keep_alive": settings.ollama_keep_alive,
                                                         "options": {"num_ctx": settings.context_length}})
                log.info("Preloaded %s in %.1f s", model, time.perf_counter() - started)
            except httpx.HTTPError as exc:
                log.warning("Could not preload %s: %s", model, exc)
        try:
            await client.post("/api/embed", json={"model": settings.embedding_model_name, "input": ["warm-up"],
                                                  "keep_alive": settings.ollama_keep_alive})
        except httpx.HTTPError as exc:
            log.warning("Could not preload %s: %s", settings.embedding_model_name, exc)


app = FastAPI(title="AcademicAdvisor API", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=False,
                   allow_methods=["GET", "POST", "PATCH", "DELETE"], allow_headers=["Authorization", "Content-Type"])
app.include_router(api_router, prefix="/api")


@app.get("/health", tags=["health"])
async def health() -> dict:
    """Unauthenticated liveness and dependency check. Exposes no tenant data."""
    db_ok, _ = check_database()
    status = await ollama_status()
    return {
        "status": "ok" if db_ok and status["reachable"] else "degraded",
        "database": db_ok,
        "ollama": status["reachable"],
        "base_model": status["reachable"] and model_installed(status["models"], settings.base_model_name),
        "embedding_model": status["reachable"] and model_installed(status["models"], settings.embedding_model_name),
    }
