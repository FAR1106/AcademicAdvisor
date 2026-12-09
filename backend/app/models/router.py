"""Architecture status, model configuration and LoRA adapter management."""
from __future__ import annotations

import subprocess
import sys

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.auth.dependencies import forbid_demo, require_college_admin, require_member
from backend.app.core import audit
from backend.app.database.connection import get_db
from backend.app.database.models import AdapterVersion, DatasetVersion, User
from backend.app.models import service
from models.common import ollama_status_from_thread
from shared.config import ARCHITECTURES, BASE_DIR, get_settings

router = APIRouter(prefix="/models", tags=["models"])


class ConfigBody(BaseModel):
    default_architecture: str | None = None
    temperature: float | None = Field(default=None, ge=0, le=1.5)
    max_generation_tokens: int | None = Field(default=None, ge=128, le=4096)
    context_length: int | None = Field(default=None, ge=1024, le=16384)
    retrieval_top_k: int | None = Field(default=None, ge=1, le=12)


class TrainBody(BaseModel):
    max_courses: int = Field(default=240, ge=20, le=5000)
    epochs: float = Field(default=2, gt=0, le=10)


@router.get("/status")
def status(user: User = Depends(require_member), db: Session = Depends(get_db)) -> dict:
    return service.institution_status(db, user.institution, ollama_status_from_thread())


@router.patch("/configuration")
def update_configuration(body: ConfigBody, user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> dict:
    cfg = service.model_config(db, user.institution_id)
    changes = body.model_dump(exclude_none=True)
    if "default_architecture" in changes and changes["default_architecture"] not in ARCHITECTURES:
        raise HTTPException(422, "Unknown architecture")
    for key, value in changes.items():
        setattr(cfg, key, value)
    audit.record(db, "model.configuration_updated", institution_id=user.institution_id, user_id=user.id, details=changes)
    db.commit()
    return changes


@router.get("/adapters")
def adapters(user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> list[dict]:
    versions = {v.id: v.version_number for v in db.scalars(select(DatasetVersion).where(DatasetVersion.institution_id == user.institution_id))}
    rows = db.scalars(select(AdapterVersion).where(AdapterVersion.institution_id == user.institution_id)
                      .order_by(AdapterVersion.version_number.desc())).all()
    return [service.adapter_view(a, user.institution.published_version_id, versions) for a in rows]


@router.post("/adapters/train", status_code=202)
def train_adapter(body: TrainBody, user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> dict:
    """Queue real LoRA training on the published dataset. Runs as a separate process; can take hours on CPU."""
    forbid_demo(user, "Adapter training is not available in a demo session.")
    inst = user.institution
    if not inst.published_version_id:
        raise HTTPException(409, "Publish a dataset before training an adapter")
    busy = db.scalar(select(AdapterVersion.id).where(AdapterVersion.status.in_(("queued", "training", "merging"))))
    if busy:
        raise HTTPException(409, "Another adapter is already being trained on this machine")
    s = get_settings()
    number = (db.scalar(select(func.max(AdapterVersion.version_number)).where(AdapterVersion.institution_id == inst.id)) or 0) + 1
    adapter = AdapterVersion(institution_id=inst.id, version_number=number, base_model=s.base_model_name, hf_base_model=s.hf_base_model,
                             trained_dataset_version_id=inst.published_version_id, status="queued",
                             config={"max_courses": body.max_courses, "epochs": body.epochs})
    db.add(adapter)
    db.flush()
    audit.record(db, "adapter.training_requested", institution_id=inst.id, user_id=user.id, entity_type="adapter_version",
                 entity_id=adapter.id, details=adapter.config)
    db.commit()
    log_path = BASE_DIR / "results" / "raw" / f"lora_training_adapter_{adapter.id}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    with open(log_path, "ab") as log:
        subprocess.Popen([sys.executable, "-m", "models.lora.train", "--adapter-id", str(adapter.id)], cwd=str(BASE_DIR),
                         stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
    return {"adapter_id": adapter.id, "status": "queued", "log": str(log_path.relative_to(BASE_DIR))}


@router.post("/adapters/{adapter_id}/activate")
def activate(adapter_id: int, user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> dict:
    adapter = db.scalar(select(AdapterVersion).where(AdapterVersion.id == adapter_id, AdapterVersion.institution_id == user.institution_id))
    if adapter is None:
        raise HTTPException(404, "Adapter not found")
    if adapter.status != "ready":
        raise HTTPException(409, "Only an adapter that finished training and merging can be activated")
    for other in db.scalars(select(AdapterVersion).where(AdapterVersion.institution_id == user.institution_id, AdapterVersion.is_active.is_(True))):
        other.is_active = False
    adapter.is_active = True
    audit.record(db, "adapter.activated", institution_id=user.institution_id, user_id=user.id, entity_type="adapter_version", entity_id=adapter.id)
    db.commit()
    return {"active_adapter_id": adapter.id}
