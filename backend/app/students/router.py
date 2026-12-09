"""Catalog browsing for members of an institution (students and college admins)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.auth.dependencies import require_member
from backend.app.catalog import service
from backend.app.database.connection import get_db
from backend.app.database.models import ChatMessage, ChatSession, DatasetVersion, User

router = APIRouter(prefix="/catalog", tags=["catalog"])


def _published(user: User) -> int:
    version_id = user.institution.published_version_id
    if version_id is None:
        raise HTTPException(409, "Your institution has not published a course dataset yet")
    return version_id


@router.get("/summary")
def summary(user: User = Depends(require_member), db: Session = Depends(get_db)) -> dict:
    """Student dashboard data."""
    inst = user.institution
    version = db.get(DatasetVersion, inst.published_version_id) if inst.published_version_id else None
    sessions = db.scalars(select(ChatSession).where(ChatSession.user_id == user.id, ChatSession.institution_id == inst.id)
                          .order_by(ChatSession.updated_at.desc()).limit(5)).all()
    questions = db.scalar(select(func.count()).select_from(ChatMessage).join(ChatSession)
                          .where(ChatSession.user_id == user.id, ChatMessage.role == "user")) or 0
    return {
        "institution": {"id": inst.id, "name": inst.name},
        "dataset": {"available": version is not None, "version_number": version.version_number if version else None,
                    "course_count": version.course_count if version else 0,
                    "published_at": version.published_at.isoformat() + "Z" if version and version.published_at else None},
        "conversation_count": db.scalar(select(func.count()).select_from(ChatSession).where(ChatSession.user_id == user.id)) or 0,
        "question_count": questions,
        "recent_sessions": [{"id": s.id, "title": s.title, "architecture": s.architecture, "updated_at": s.updated_at.isoformat() + "Z"}
                            for s in sessions],
        "suggested_questions": service.suggested_questions(db, inst.id, version.id) if version else [],
    }


@router.get("/courses")
def courses(search: str | None = Query(default=None, max_length=100), department: str | None = Query(default=None, max_length=200),
            page: int = Query(default=1, ge=1), page_size: int = Query(default=25, ge=1, le=100),
            user: User = Depends(require_member), db: Session = Depends(get_db)) -> dict:
    return service.list_courses(db, user.institution_id, _published(user), search, department, page, page_size)


@router.get("/departments")
def departments(user: User = Depends(require_member), db: Session = Depends(get_db)) -> list[str]:
    return service.list_departments(db, user.institution_id, _published(user))


@router.get("/courses/{code}")
def course(code: str, user: User = Depends(require_member), db: Session = Depends(get_db)) -> dict:
    detail = service.course_detail(db, user.institution_id, _published(user), code)
    if detail is None:
        raise HTTPException(404, f"No course '{code}' in the active catalog")
    return detail
