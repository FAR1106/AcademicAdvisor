"""Research and evaluation endpoints (college administrators, own institution only)."""
from __future__ import annotations

import asyncio
import threading

import psutil
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.auth.dependencies import forbid_demo, require_college_admin
from backend.app.core import audit
from backend.app.database.connection import get_db
from backend.app.database.models import AdapterVersion, DatasetVersion, EvaluationResult, EvaluationRun, User, utcnow
from evaluation import benchmark, metrics
from models.common import ollama_status_from_thread
from shared.config import ARCHITECTURES

router = APIRouter(prefix="/evaluation", tags=["evaluation"])


class RunBody(BaseModel):
    architectures: list[str] = Field(default_factory=lambda: list(ARCHITECTURES))
    per_category: int = Field(default=3, ge=1, le=10)


class ReviewBody(BaseModel):
    correctness: float | None = Field(default=None, ge=0, le=1)
    hallucination: bool | None = None
    notes: str | None = Field(default=None, max_length=2000)


def _run(db: Session, user: User, run_id: int) -> EvaluationRun:
    run = db.scalar(select(EvaluationRun).where(EvaluationRun.id == run_id, EvaluationRun.institution_id == user.institution_id))
    if run is None:
        raise HTTPException(404, "Evaluation run not found")
    return run


def _result_view(r: EvaluationResult) -> dict:
    return {"id": r.id, "question_id": r.question_id, "category": r.category, "architecture": r.architecture, "model_name": r.model_name,
            "question": r.question, "reference_answer": r.reference_answer, "generated_answer": r.generated_answer,
            "metrics": r.metrics or {}, "timings": r.timings or {}, "retrieved": r.retrieved or [], "resources": r.resources or {},
            "error": r.error, "human_correctness": r.human_correctness, "human_hallucination": r.human_hallucination,
            "human_notes": r.human_notes, "reviewed_at": r.reviewed_at.isoformat() + "Z" if r.reviewed_at else None,
            "created_at": r.created_at.isoformat() + "Z"}


def _live_summary(run: EvaluationRun, results: list[EvaluationResult]) -> dict:
    """Summary recomputed from stored rows, so human review scores and partial runs are always reflected."""
    rows = [{"architecture": r.architecture, "category": r.category, "metrics": r.metrics or {}, "timings": r.timings or {},
             "resources": r.resources or {}, "error": r.error, "human_correctness": r.human_correctness,
             "human_hallucination": r.human_hallucination} for r in results]
    summary = metrics.summarise(rows, run.architectures)
    for arch, stored in (run.summary or {}).items():
        if stored.get("status") == "PENDING" and summary.get(arch, {}).get("status") == "PENDING":
            summary[arch] = stored  # keeps the reason
    if run.status in ("pending", "running"):
        for arch in run.architectures:
            if summary[arch]["status"] == "PENDING":
                summary[arch]["reason"] = "not run yet"
    return summary


def _run_view(run: EvaluationRun, versions: dict[int, int], adapters: dict[int, int]) -> dict:
    return {"id": run.id, "status": run.status, "architectures": run.architectures, "question_count": run.question_count,
            "completed_items": run.completed_items, "total_items": run.total_items,
            "dataset_version_number": versions.get(run.dataset_version_id), "adapter_version_number": adapters.get(run.adapter_version_id),
            "per_category": (run.config or {}).get("per_category"), "results_file": (run.config or {}).get("results_file"),
            "error": run.error, "created_at": run.created_at.isoformat() + "Z",
            "completed_at": run.completed_at.isoformat() + "Z" if run.completed_at else None}


def _lookups(db: Session, institution_id: int) -> tuple[dict[int, int], dict[int, int]]:
    versions = dict(db.execute(select(DatasetVersion.id, DatasetVersion.version_number).where(DatasetVersion.institution_id == institution_id)).all())
    adapters = dict(db.execute(select(AdapterVersion.id, AdapterVersion.version_number).where(AdapterVersion.institution_id == institution_id)).all())
    return versions, adapters


@router.get("/questions")
def preview_questions(per_category: int = Query(default=3, ge=1, le=10), user: User = Depends(require_college_admin),
                      db: Session = Depends(get_db)) -> dict:
    try:
        questions = benchmark.questions_for(db, user.institution, per_category)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return {"count": len(questions), "questions": questions}


@router.post("/runs", status_code=202)
def start_run(body: RunBody, user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> dict:
    forbid_demo(user, "Starting benchmark runs is not available in a demo session. Existing results can be viewed.")
    architectures = [a for a in ARCHITECTURES if a in body.architectures]
    if not architectures:
        raise HTTPException(422, "Choose at least one architecture")
    if db.scalar(select(EvaluationRun.id).where(EvaluationRun.status.in_(("pending", "running")))):
        raise HTTPException(409, "A benchmark is already running on this machine. Wait for it to finish.")
    try:
        questions = benchmark.questions_for(db, user.institution, body.per_category)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    run = benchmark.create_run(db, user.institution, architectures, questions, user.id, {"per_category": body.per_category, "source": "api"})
    audit.record(db, "evaluation.run_started", institution_id=user.institution_id, user_id=user.id, entity_type="evaluation_run",
                 entity_id=run.id, details={"architectures": architectures, "questions": len(questions)})
    db.commit()
    run_id = run.id
    threading.Thread(target=lambda: asyncio.run(benchmark.execute(run_id)), name=f"benchmark-{run_id}", daemon=True).start()
    versions, adapters = _lookups(db, user.institution_id)
    return _run_view(run, versions, adapters)


@router.get("/runs")
def runs(user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> list[dict]:
    versions, adapters = _lookups(db, user.institution_id)
    rows = db.scalars(select(EvaluationRun).where(EvaluationRun.institution_id == user.institution_id)
                      .order_by(EvaluationRun.id.desc()).limit(100)).all()
    out = []
    for run in rows:
        view = _run_view(run, versions, adapters)
        view["summary"] = run.summary
        out.append(view)
    return out


@router.get("/runs/{run_id}")
def run_detail(run_id: int, user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> dict:
    run = _run(db, user, run_id)
    results = db.scalars(select(EvaluationResult).where(EvaluationResult.run_id == run.id).order_by(EvaluationResult.id)).all()
    versions, adapters = _lookups(db, user.institution_id)
    return {**_run_view(run, versions, adapters), "summary": _live_summary(run, results), "results": [_result_view(r) for r in results]}


@router.post("/runs/{run_id}/cancel")
def cancel(run_id: int, user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> dict:
    run = _run(db, user, run_id)
    if run.status not in ("pending", "running"):
        raise HTTPException(409, "This run is not in progress")
    run.status = "cancelled"
    db.commit()
    return {"id": run.id, "status": run.status}


@router.post("/results/{result_id}/review")
def review(result_id: int, body: ReviewBody, user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> dict:
    """Human review of one answer. Stored separately from the automated metrics."""
    result = db.scalar(select(EvaluationResult).where(EvaluationResult.id == result_id, EvaluationResult.institution_id == user.institution_id))
    if result is None:
        raise HTTPException(404, "Result not found")
    result.human_correctness = body.correctness
    result.human_hallucination = body.hallucination
    result.human_notes = body.notes
    result.reviewed_by = user.id
    result.reviewed_at = utcnow()
    db.commit()
    return _result_view(result)


@router.get("/training")
def training_history(user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> list[dict]:
    """Training and validation loss of each adapter, as recorded during real training runs."""
    versions, _ = _lookups(db, user.institution_id)
    rows = db.scalars(select(AdapterVersion).where(AdapterVersion.institution_id == user.institution_id)
                      .order_by(AdapterVersion.version_number.desc())).all()
    out = []
    for a in rows:
        m = a.metrics or {}
        out.append({"adapter_id": a.id, "version_number": a.version_number, "status": a.status, "is_active": a.is_active,
                    "trained_dataset_version_number": versions.get(a.trained_dataset_version_id), "history": m.get("history", []),
                    "initial_validation_loss": m.get("initial_validation_loss"), "final_validation_loss": m.get("final_validation_loss"),
                    "final_train_loss": m.get("final_train_loss"), "training_seconds": m.get("training_seconds"),
                    "trainable_parameters": m.get("trainable_parameters"), "train_examples": m.get("train_examples"),
                    "validation_examples": m.get("validation_examples"), "training_courses": m.get("training_courses"),
                    "device": (a.config or {}).get("device"), "dtype": (a.config or {}).get("dtype"), "config": a.config or {}})
    return out


@router.get("/resources")
def resources(_: User = Depends(require_college_admin)) -> dict:
    """Live machine usage. GPU utilisation is only reported in benchmark results, where it is sampled."""
    mem = psutil.virtual_memory()
    status = ollama_status_from_thread()
    return {"cpu_percent": psutil.cpu_percent(interval=0.3), "cpu_threads": psutil.cpu_count(), "ram_total_gb": round(mem.total / 1e9, 1),
            "ram_used_gb": round(mem.used / 1e9, 1), "ram_percent": mem.percent, "ollama_reachable": status.get("reachable", False),
            "loaded_models": status.get("loaded", [])}
