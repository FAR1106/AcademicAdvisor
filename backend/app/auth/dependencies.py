"""Authentication and authorisation dependencies.

The token only identifies the user and the session. Role, institution, active status and
session validity are read from the database on every request, so signing out, a
deactivated account or a suspended institution takes effect immediately, and tenant scope
never comes from client-supplied values.
"""
from __future__ import annotations

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from backend.app.auth.security import decode_access_token
from backend.app.auth.service import session_is_active
from backend.app.database.connection import get_db
from backend.app.database.models import ROLE_COLLEGE_ADMIN, ROLE_STUDENT, ROLE_SUPER_ADMIN, Institution, User

_bearer = HTTPBearer(auto_error=False)


def _unauthorised(detail: str = "Not authenticated") -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer), db: Session = Depends(get_db)
) -> User:
    if creds is None or not creds.credentials:
        raise _unauthorised()
    try:
        payload = decode_access_token(creds.credentials)
        user_id, session_id = int(payload["sub"]), str(payload["sid"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise _unauthorised("Invalid or expired token")
    if not session_is_active(db, session_id):
        raise _unauthorised("Your session has ended. Please sign in again.")
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise _unauthorised("Account is not active")
    if user.role_name != ROLE_SUPER_ADMIN:
        inst = user.institution
        if inst is None or inst.status != "approved":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Your institution is not active on the platform")
    user.session_id = session_id  # type: ignore[attr-defined]  # for logout
    return user


def require_roles(*roles: str):
    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role_name not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission for this action")
        return user

    return checker


require_super_admin = require_roles(ROLE_SUPER_ADMIN)
require_college_admin = require_roles(ROLE_COLLEGE_ADMIN)
require_member = require_roles(ROLE_COLLEGE_ADMIN, ROLE_STUDENT)


def current_institution(user: User = Depends(require_member)) -> Institution:
    """The caller's own institution. All tenant-scoped queries are filtered by its id."""
    assert user.institution is not None
    return user.institution


DEMO_FORBIDDEN = "Demo accounts can only change data in the demo college."


def ensure_may_modify(user: User, institution: Institution | None) -> None:
    """Demo accounts may change only demo colleges; everyone else is unaffected."""
    if user.is_demo and (institution is None or not institution.is_demo):
        raise HTTPException(status.HTTP_403_FORBIDDEN, DEMO_FORBIDDEN)


def forbid_demo(user: User, message: str = "This action is not available in a demo session.") -> None:
    if user.is_demo:
        raise HTTPException(status.HTTP_403_FORBIDDEN, message)
