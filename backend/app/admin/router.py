"""College administrator endpoints: dashboard, students, institution settings, audit log."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.auth.dependencies import require_college_admin
from backend.app.core import audit
from backend.app.database.connection import get_db
from backend.app.database.models import (ROLE_STUDENT, AuditLog, ChatMessage, DatasetVersion, Institution, Role, User)
from backend.app.auth.dependencies import ensure_may_modify
from backend.app.auth.service import revoke_all_sessions
from backend.app.institutions.router import institution_view
from backend.app.institutions.service import clean_domains, domains_taken, name_taken
from backend.app.models import service as model_service
from models.common import ollama_status_from_thread

router = APIRouter(prefix="/admin", tags=["admin"])


class StudentUpdate(BaseModel):
    is_active: bool


class SettingsBody(BaseModel):
    name: str | None = Field(default=None, min_length=3, max_length=200)
    allowed_email_domains: list[str] | None = None
    require_student_id: bool | None = None

    @field_validator("allowed_email_domains")
    @classmethod
    def _domains(cls, v):
        return clean_domains(v) if v is not None else v


def _audit_view(a: AuditLog, names: dict[int, str]) -> dict:
    return {"id": a.id, "action": a.action, "entity_type": a.entity_type, "entity_id": a.entity_id, "details": a.details,
            "user": names.get(a.user_id), "created_at": a.created_at.isoformat() + "Z"}


def _audit(db: Session, institution_id: int, limit: int) -> list[dict]:
    rows = db.scalars(select(AuditLog).where(AuditLog.institution_id == institution_id).order_by(AuditLog.id.desc()).limit(limit)).all()
    ids = {r.user_id for r in rows if r.user_id}
    names = dict(db.execute(select(User.id, User.full_name).where(User.id.in_(ids))).all()) if ids else {}
    return [_audit_view(r, names) for r in rows]


@router.get("/dashboard")
def dashboard(user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> dict:
    inst = user.institution
    students = db.scalar(select(func.count()).select_from(User).join(Role).where(User.institution_id == inst.id, Role.name == ROLE_STUDENT)) or 0
    active = db.scalar(select(func.count()).select_from(User).join(Role).where(
        User.institution_id == inst.id, Role.name == ROLE_STUDENT, User.is_active.is_(True))) or 0
    latest = db.scalar(select(DatasetVersion).where(DatasetVersion.institution_id == inst.id).order_by(DatasetVersion.version_number.desc()))
    published = db.get(DatasetVersion, inst.published_version_id) if inst.published_version_id else None
    status = model_service.institution_status(db, inst, ollama_status_from_thread())
    questions = db.scalar(select(func.count()).select_from(ChatMessage).where(ChatMessage.institution_id == inst.id, ChatMessage.role == "user")) or 0
    return {
        "institution": institution_view(inst),
        "students": {"total": students, "active": active},
        "questions_asked": questions,
        "dataset": {
            "published_version_number": published.version_number if published else None,
            "course_count": published.course_count if published else 0,
            "validation_status": published.validation_status if published else None,
            "published_at": published.published_at.isoformat() + "Z" if published and published.published_at else None,
            "last_upload": {"version_number": latest.version_number, "filename": latest.source_filename,
                            "uploaded_at": latest.upload_timestamp.isoformat() + "Z", "publication_status": latest.publication_status,
                            "validation_status": latest.validation_status} if latest else None,
        },
        "index": status["index"],
        "architectures": status["architectures"],
        "active_adapter": status["active_adapter"],
        "ollama": {"reachable": status["ollama"].get("reachable", False), "loaded": status["ollama"].get("loaded", [])},
        "recent_activity": _audit(db, inst.id, 12),
    }


@router.get("/students")
def students(search: str | None = Query(default=None, max_length=100), user: User = Depends(require_college_admin),
             db: Session = Depends(get_db)) -> list[dict]:
    q = select(User).join(Role).where(User.institution_id == user.institution_id, Role.name == ROLE_STUDENT)
    if search and search.strip():
        like = f"%{search.strip()}%"
        q = q.where(User.full_name.like(like) | User.email.like(like))
    rows = db.scalars(q.order_by(User.created_at.desc()).limit(500)).all()
    return [{"id": u.id, "full_name": u.full_name, "email": u.email, "is_active": u.is_active,
             "email_verified": u.email_verified_at is not None,
             "student_number": u.student_profile.student_number if u.student_profile else None,
             "created_at": u.created_at.isoformat() + "Z",
             "last_login_at": u.last_login_at.isoformat() + "Z" if u.last_login_at else None} for u in rows]


@router.patch("/students/{student_id}")
def update_student(student_id: int, body: StudentUpdate, user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> dict:
    student = db.scalar(select(User).join(Role).where(User.id == student_id, User.institution_id == user.institution_id,
                                                      Role.name == ROLE_STUDENT))
    if student is None:
        raise HTTPException(404, "Student not found")
    ensure_may_modify(user, user.institution)
    student.is_active = body.is_active
    if not body.is_active:
        revoke_all_sessions(db, student.id, "deactivated")
    audit.record(db, "student.activated" if body.is_active else "student.deactivated", institution_id=user.institution_id,
                 user_id=user.id, entity_type="user", entity_id=student.id)
    db.commit()
    return {"id": student.id, "is_active": student.is_active}


@router.get("/institution")
def get_institution(user: User = Depends(require_college_admin)) -> dict:
    return institution_view(user.institution)


@router.patch("/institution")
def update_institution(body: SettingsBody, user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> dict:
    inst = db.get(Institution, user.institution_id)
    ensure_may_modify(user, inst)
    if body.name:
        if name_taken(db, body.name, exclude_id=inst.id):
            raise HTTPException(409, "Another institution already uses this name")
        inst.name = body.name.strip()
    if body.allowed_email_domains is not None:
        taken = domains_taken(db, body.allowed_email_domains, exclude_institution_id=inst.id)
        if taken:
            raise HTTPException(409, f"These domains belong to another college: {', '.join(taken)}")
        inst.allowed_email_domains = body.allowed_email_domains
    if body.require_student_id is not None:
        inst.configuration = {**(inst.configuration or {}), "require_student_id": body.require_student_id}
    audit.record(db, "institution.settings_updated", institution_id=inst.id, user_id=user.id, entity_type="institution",
                 entity_id=inst.id, details=body.model_dump(exclude_none=True))
    db.commit()
    return institution_view(inst)


@router.get("/audit")
def audit_log(limit: int = Query(default=100, ge=1, le=500), user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> list[dict]:
    return _audit(db, user.institution_id, limit)
