"""Seed data that the application needs in order to run: the three roles and,
when configured, the first platform super admin."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.auth.security import hash_password
from backend.app.database.models import ROLE_NAMES, ROLE_SUPER_ADMIN, Role, User, utcnow
from shared.config import get_settings

_ROLE_DESCRIPTIONS = {
    "super_admin": "Platform super admin: approves and manages institutions",
    "college_admin": "College admin: manages one institution's students, datasets and models",
    "student": "Student: asks questions and browses their institution's catalog",
}


def seed_roles(db: Session) -> None:
    existing = set(db.scalars(select(Role.name)))
    for name in ROLE_NAMES:
        if name not in existing:
            db.add(Role(name=name, description=_ROLE_DESCRIPTIONS[name]))
    db.commit()


def ensure_super_admin(db: Session, email: str | None = None, password: str | None = None, full_name: str = "Platform Admin") -> User | None:
    """Create the super admin from SUPERADMIN_EMAIL / SUPERADMIN_PASSWORD if it does not exist yet."""
    s = get_settings()
    email = (email or s.superadmin_email).strip().lower()
    password = password or s.superadmin_password
    if not email or not password:
        return None
    user = db.scalar(select(User).where(User.email == email))
    if user is not None:
        return user
    if len(password) < 8:
        raise ValueError("SUPERADMIN_PASSWORD must be at least 8 characters")
    role = db.scalar(select(Role).where(Role.name == ROLE_SUPER_ADMIN))
    user = User(institution_id=None, role_id=role.id, email=email, full_name=full_name, password_hash=hash_password(password),
                email_verified_at=utcnow())
    db.add(user)
    db.commit()
    return user
