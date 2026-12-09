"""Sessions, refresh-token rotation, email verification codes and password resets."""
from __future__ import annotations

import hmac
import uuid
from datetime import timedelta

from fastapi import HTTPException, Request, Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.app.auth.security import create_access_token, keyed_hash, new_code, new_token
from backend.app.core import mailer
from backend.app.database.models import (EmailVerificationToken, PasswordResetToken, RefreshToken, User, UserSession,
                                         utcnow)
from shared.config import get_settings

REFRESH_COOKIE = "aa_refresh"
COOKIE_PATH = "/api/auth"
# A refresh token reused within this many seconds of being rotated is treated as a benign race
# (two tabs, or a double request on page load) instead of theft.
ROTATION_GRACE_SECONDS = 20


# ------------------------------------------------------------------ sessions


def _set_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(REFRESH_COOKIE, token, max_age=s.refresh_token_expire_days * 86400, httponly=True,
                        secure=s.cookie_secure, samesite="strict", path=COOKIE_PATH)


def clear_cookie(response: Response) -> None:
    s = get_settings()
    response.delete_cookie(REFRESH_COOKIE, path=COOKIE_PATH, secure=s.cookie_secure, httponly=True, samesite="strict")


def _issue_refresh(db: Session, session: UserSession) -> str:
    token = new_token()
    db.add(RefreshToken(session_id=session.id, token_hash=keyed_hash(token),
                        expires_at=utcnow() + timedelta(days=get_settings().refresh_token_expire_days)))
    return token


def start_session(db: Session, user: User, request: Request, response: Response, demo: bool = False) -> str:
    """Create a session, set the refresh cookie and return an access token."""
    s = get_settings()
    session = UserSession(id=str(uuid.uuid4()), user_id=user.id, is_demo=demo,
                          user_agent=(request.headers.get("user-agent") or "")[:300],
                          ip_address=request.client.host if request.client else None,
                          expires_at=utcnow() + timedelta(days=s.refresh_token_expire_days))
    db.add(session)
    db.flush()
    _set_cookie(response, _issue_refresh(db, session))
    user.last_login_at = utcnow()
    return create_access_token(user.id, user.role_name, user.institution_id, session.id)


def revoke_session(db: Session, session_id: str, reason: str) -> None:
    session = db.get(UserSession, session_id)
    if session and session.revoked_at is None:
        session.revoked_at, session.revoked_reason = utcnow(), reason


def revoke_all_sessions(db: Session, user_id: int, reason: str) -> None:
    db.execute(update(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
               .values(revoked_at=utcnow(), revoked_reason=reason))


def session_is_active(db: Session, session_id: str) -> bool:
    session = db.get(UserSession, session_id)
    return session is not None and session.revoked_at is None and session.expires_at > utcnow()


def rotate(db: Session, presented: str, response: Response) -> tuple[User, str]:
    """Exchange a refresh token for a new one plus an access token. Reuse of a rotated token revokes the session."""
    unauthorised = HTTPException(401, "Your session has ended. Please sign in again.")
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == keyed_hash(presented)))
    if row is None:
        raise unauthorised
    session = db.get(UserSession, row.session_id)
    now = utcnow()
    if session is None or session.revoked_at is not None or session.expires_at <= now or row.expires_at <= now:
        raise unauthorised
    if row.used_at is not None:
        if (now - row.used_at).total_seconds() > ROTATION_GRACE_SECONDS:
            session.revoked_at, session.revoked_reason = now, "refresh_token_reuse"
            db.commit()
            raise unauthorised
        # benign race: invalidate any unused successors and continue the same session
        db.execute(update(RefreshToken).where(RefreshToken.session_id == session.id, RefreshToken.used_at.is_(None))
                   .values(used_at=now))
    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise unauthorised
    row.used_at = row.used_at or now
    session.last_used_at = now
    _set_cookie(response, _issue_refresh(db, session))
    return user, create_access_token(user.id, user.role_name, user.institution_id, session.id)


# -------------------------------------------------------- email verification


def send_verification_code(db: Session, email: str, purpose: str, *, user_id: int | None = None,
                           request_id: int | None = None, name: str = "") -> str:
    """Invalidate earlier codes, create a new one and email it. Returns the delivery mode."""
    s = get_settings()
    now = utcnow()
    db.execute(update(EmailVerificationToken).where(EmailVerificationToken.email == email, EmailVerificationToken.purpose == purpose,
                                                    EmailVerificationToken.consumed_at.is_(None)).values(consumed_at=now))
    code = new_code()
    db.add(EmailVerificationToken(email=email, purpose=purpose, user_id=user_id, request_id=request_id, code_hash=keyed_hash(code),
                                  attempts=0, expires_at=now + timedelta(minutes=s.verification_code_minutes)))
    db.flush()
    what = "finish creating your student account" if purpose == "student_signup" else "submit your college registration for review"
    body = (f"Hello {name or 'there'},\n\nYour AcademicAdvisor verification code is: {code}\n\n"
            f"Enter it to {what}. The code expires in {s.verification_code_minutes} minutes.\n\n"
            "If you did not request this, you can ignore this email.\n")
    return mailer.send_email(email, f"Your AcademicAdvisor verification code: {code}", body)


MAX_CODE_ATTEMPTS = 5


def check_verification_code(db: Session, email: str, purpose: str, code: str) -> EmailVerificationToken:
    """Return the matching unexpired code row (consumed), or raise 400 without revealing which part was wrong."""
    invalid = HTTPException(400, "The code is incorrect or has expired. Request a new code if needed.")
    row = db.scalar(select(EmailVerificationToken).where(EmailVerificationToken.email == email, EmailVerificationToken.purpose == purpose,
                                                         EmailVerificationToken.consumed_at.is_(None))
                    .order_by(EmailVerificationToken.id.desc()))
    if row is None or row.expires_at <= utcnow():
        raise invalid
    row.attempts += 1
    if row.attempts > MAX_CODE_ATTEMPTS:
        row.consumed_at = utcnow()
        db.commit()
        raise HTTPException(400, "Too many incorrect codes. Request a new code.")
    if not hmac.compare_digest(row.code_hash, keyed_hash(code.strip())):
        db.commit()
        raise invalid
    row.consumed_at = utcnow()
    return row


# ------------------------------------------------------------ password reset


INVITATION_DAYS = 7


def _issue_password_link(db: Session, user: User, invitation: bool) -> tuple[str, timedelta]:
    s = get_settings()
    now = utcnow()
    db.execute(update(PasswordResetToken).where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
               .values(used_at=now))
    token = new_token()
    lifetime = timedelta(days=INVITATION_DAYS) if invitation else timedelta(minutes=s.password_reset_minutes)
    db.add(PasswordResetToken(user_id=user.id, token_hash=keyed_hash(token), is_invitation=invitation, expires_at=now + lifetime))
    db.flush()
    return token, lifetime


def send_password_reset(db: Session, user: User) -> str:
    s = get_settings()
    token, _ = _issue_password_link(db, user, invitation=False)
    link = f"{s.app_base_url.rstrip('/')}/reset-password?token={token}"
    body = (f"Hello {user.full_name},\n\nUse this link to choose a new AcademicAdvisor password:\n\n{link}\n\n"
            f"The link expires in {s.password_reset_minutes} minutes and can be used once. "
            "If you did not ask for this, ignore this email; your password stays the same.\n")
    return mailer.send_email(user.email, "Reset your AcademicAdvisor password", body)


def send_admin_invitation(db: Session, user: User, institution_name: str, invited_by: str) -> str:
    """Invite a provisioned College Admin to choose their password. The account cannot be used before that."""
    s = get_settings()
    token, _ = _issue_password_link(db, user, invitation=True)
    link = f"{s.app_base_url.rstrip('/')}/reset-password?invite=1&token={token}"
    body = (f"Hello {user.full_name},\n\n{invited_by} has set you up as a College Administrator for {institution_name} "
            f"on AcademicAdvisor.\n\nChoose your password to activate the account:\n\n{link}\n\n"
            f"The link expires in {INVITATION_DAYS} days and can be used once. If you were not expecting this, ignore this email.\n")
    return mailer.send_email(user.email, f"You're invited to administer {institution_name} on AcademicAdvisor", body)


def consume_password_reset(db: Session, token: str) -> tuple[User, bool]:
    """Returns (user, was_invitation)."""
    row = db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == keyed_hash(token)))
    if row is None or row.used_at is not None or row.expires_at <= utcnow():
        raise HTTPException(400, "This link is invalid or has expired. Ask for a new one.")
    row.used_at = utcnow()
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        raise HTTPException(400, "This link is invalid or has expired. Ask for a new one.")
    return user, row.is_invitation


def notify_super_admins(db: Session, subject: str, body: str) -> int:
    """Email every active platform super admin (demo accounts excluded). Returns how many were notified."""
    from backend.app.database.models import ROLE_SUPER_ADMIN, Role

    admins = db.scalars(select(User).join(Role).where(Role.name == ROLE_SUPER_ADMIN, User.is_active.is_(True),
                                                      User.is_demo.is_(False))).all()
    sent = 0
    for admin in admins:
        try:
            mailer.send_email(admin.email, subject, body)
            sent += 1
        except mailer.EmailDeliveryError:
            pass  # the application is still visible on the dashboard
    return sent
