"""Audit trail helper."""
from __future__ import annotations

from sqlalchemy.orm import Session

from backend.app.database.models import AuditLog


def record(db: Session, action: str, *, institution_id: int | None = None, user_id: int | None = None,
           entity_type: str | None = None, entity_id: int | None = None, details: dict | None = None) -> None:
    """Adds an audit entry to the session; the caller commits."""
    db.add(AuditLog(institution_id=institution_id, user_id=user_id, action=action, entity_type=entity_type,
                    entity_id=entity_id, details=details))
